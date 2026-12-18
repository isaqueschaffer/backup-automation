"""Inventário de hardware da máquina: sistema, fabricante, placa-mãe, BIOS, processador, memória e placas de vídeo.

No Windows lê pelo próprio sistema (CIM e o registro do DirectX), sem instalar nada. A leitura roda numa thread, uma
vez quando o serviço sobe e depois a cada INTERVALO_S; o ping só devolve o último resultado (`telemetry.hardware`).
No Linux (Mikrotik) sai só o pouco que o container enxerga.

Aqui vão os dados como o sistema informa. A interpretação (geração do processador, tipo DDR, o que é vídeo de
verdade) fica no servidor (`services/hardware.py`), para corrigir sem publicar agente novo."""
import json
import logging
import os
import platform
import subprocess
import sys
import threading
import time
from typing import Optional

INTERVALO_S = 24 * 3600
NOVA_TENTATIVA_S = 10 * 60
TIMEOUT_S = 90

_SCRIPT = r"""
$ErrorActionPreference = 'SilentlyContinue'
$ProgressPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
function Data($d) { if ($d) { $d.ToUniversalTime().ToString('yyyy-MM-dd') } else { $null } }
$cs = Get-CimInstance Win32_ComputerSystem | Select-Object -First 1
$so = Get-CimInstance Win32_OperatingSystem | Select-Object -First 1
$bios = Get-CimInstance Win32_BIOS | Select-Object -First 1
$placa = Get-CimInstance Win32_BaseBoard | Select-Object -First 1
$cpus = @(Get-CimInstance Win32_Processor | ForEach-Object { [pscustomobject]@{
  nome = [string]$_.Name; nucleos = $_.NumberOfCores; threads = $_.NumberOfLogicalProcessors; mhz = $_.MaxClockSpeed
} })
$pentes = @(Get-CimInstance Win32_PhysicalMemory | ForEach-Object { [pscustomobject]@{
  slot = [string]$_.DeviceLocator; banco = [string]$_.BankLabel; bytes = [double]$_.Capacity
  tipo_smbios = $_.SMBIOSMemoryType; formato = $_.FormFactor; velocidade = $_.Speed
  velocidade_configurada = $_.ConfiguredClockSpeed; fabricante = [string]$_.Manufacturer; modelo = [string]$_.PartNumber
} })
$arranjos = @(Get-CimInstance Win32_PhysicalMemoryArray | Where-Object { $_.Use -eq 3 } | ForEach-Object {
  [pscustomobject]@{ slots = $_.MemoryDevices
    maximo_kb = $(if ($_.MaxCapacityEx) { [double]$_.MaxCapacityEx } else { [double]$_.MaxCapacity }) }
})
$dx = @(Get-ChildItem 'HKLM:\SOFTWARE\Microsoft\DirectX' | ForEach-Object { Get-ItemProperty $_.PSPath } |
  Where-Object { $_.Description })
$videos = @(Get-CimInstance Win32_VideoController | ForEach-Object {
  $v = $_
  $d = $dx | Where-Object { $_.Description -eq $v.Name } | Select-Object -First 1
  [pscustomobject]@{ nome = [string]$v.Name; pnp = [string]$v.PNPDeviceID; driver_versao = [string]$v.DriverVersion
    driver_data = (Data $v.DriverDate); memoria_dedicada = $(if ($d) { [double]$d.DedicatedVideoMemory } else { $null })
    memoria_adaptador = [double]$v.AdapterRAM; largura = $v.CurrentHorizontalResolution
    altura = $v.CurrentVerticalResolution }
})
[pscustomobject]@{
  sistema = [pscustomobject]@{ nome = [string]$so.Caption; versao = [string]$so.Version
    arquitetura = [string]$so.OSArchitecture; instalado_em = (Data $so.InstallDate) }
  maquina = [pscustomobject]@{ fabricante = [string]$cs.Manufacturer; modelo = [string]$cs.Model
    memoria_bytes = [double]$cs.TotalPhysicalMemory }
  placa_mae = [pscustomobject]@{ fabricante = [string]$placa.Manufacturer; modelo = [string]$placa.Product }
  bios = [pscustomobject]@{ versao = [string]$bios.SMBIOSBIOSVersion; data = (Data $bios.ReleaseDate) }
  processadores = $cpus; pentes = $pentes; arranjos = $arranjos; videos = $videos
} | ConvertTo-Json -Depth 4 -Compress
"""

_LISTAS = ("processadores", "pentes", "arranjos", "videos")

_lock = threading.Lock()
_ultimo: Optional[dict] = None
_coletado_em: Optional[float] = None
_proxima_em = 0.0
_rodando = False


def montar(bruto: dict) -> dict:
    """Garante listas onde o ConvertTo-Json devolve um objeto só (um item) ou nada."""
    saida = dict(bruto)
    for chave in _LISTAS:
        v = saida.get(chave)
        saida[chave] = [v] if isinstance(v, dict) else [i for i in v if isinstance(i, dict)] if isinstance(v, list) else []
    return saida


def _coletar_windows() -> Optional[dict]:
    proc = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", _SCRIPT],
        capture_output=True, timeout=TIMEOUT_S, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000),
    )
    saida = proc.stdout.decode("utf-8-sig", errors="replace")
    if "{" not in saida:
        logging.warning(f"Inventário de hardware: PowerShell sem saída (código {proc.returncode}).")
        return None
    return montar(json.loads(saida[saida.find("{"):]))


def _ler_texto(caminho: str) -> str:
    try:
        with open(caminho, encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return ""


def coletar_linux() -> dict:
    """O que o container do Linux (Mikrotik) enxerga: kernel, arquitetura, processador e memória total."""
    modelo = ""
    for linha in _ler_texto("/proc/cpuinfo").splitlines():
        chave, _, valor = linha.partition(":")
        if chave.strip().lower() in ("model name", "hardware", "cpu model") and valor.strip():
            modelo = valor.strip()
            break
    total = 0
    for linha in _ler_texto("/proc/meminfo").splitlines():
        if linha.startswith("MemTotal:"):
            partes = linha.split()
            total = int(partes[1]) * 1024 if len(partes) > 1 and partes[1].isdigit() else 0
    nucleos = os.cpu_count()
    return montar({
        "sistema": {"nome": f"{platform.system()} {platform.release()}".strip(), "arquitetura": platform.machine()},
        "maquina": {"memoria_bytes": total},
        "processadores": [{"nome": modelo or platform.machine(), "nucleos": nucleos, "threads": nucleos}],
    })


def _rodar():
    global _ultimo, _coletado_em, _proxima_em, _rodando
    resultado = None
    try:
        resultado = _coletar_windows() if sys.platform == "win32" else coletar_linux()
    except Exception as e:
        logging.warning(f"Falha ao ler o inventário de hardware: {e}")
    with _lock:
        agora = time.time()
        if resultado is not None:
            _ultimo, _coletado_em, _proxima_em = resultado, agora, agora + INTERVALO_S
        else:
            _proxima_em = agora + NOVA_TENTATIVA_S
        _rodando = False


def obter() -> Optional[dict]:
    """Último inventário lido (None antes da primeira leitura). Dispara a releitura em segundo plano quando vence o
    intervalo; nunca segura o ping."""
    global _rodando
    with _lock:
        if time.time() >= _proxima_em and not _rodando:
            _rodando = True
            threading.Thread(target=_rodar, name="inventario-hardware", daemon=True).start()
        if _ultimo is None:
            return None
        return {**_ultimo, "lido_ha_min": int((time.time() - _coletado_em) // 60)}
