"""Saúde física dos discos do servidor (SMART), só no Windows.

Lê pelo próprio Windows, sem instalar nada:
- `Get-PhysicalDisk`: modelo, tipo de mídia, barramento e o estado geral (Healthy/Warning/Unhealthy);
- `Get-StorageReliabilityCounter`: temperatura, horas ligado, desgaste do SSD e erros não corrigidos;
- `MSStorageDriver_FailurePredictStatus` (root\\wmi): o aviso de falha iminente do próprio SMART.

A coleta é lenta (PowerShell, alguns segundos) e o SMART muda devagar, então roda numa thread a cada
INTERVALO_S e o ping só devolve o último resultado. Máquina virtual e controladora RAID escondem o SMART dos
discos físicos: aí o resultado sai com `disponivel=False` e o motivo, e o painel mostra só um aviso discreto.
A classificação (ok/warn/err) é feita aqui, num lugar só: o painel e a notificação DISCO_SERVIDOR usam `nivel`."""
import json
import logging
import subprocess
import sys
import threading
import time
from typing import Optional

INTERVALO_S = 30 * 60        # SMART muda devagar; ler a cada 30 min basta
TIMEOUT_S = 90               # Get-StorageReliabilityCounter pode demorar em discos lentos

# Temperatura (°C) de atenção e crítica por tipo de mídia (HDD esquenta menos que SSD/NVMe antes de sofrer)
LIMITES_TEMP = {"HDD": (55, 65), "SSD": (70, 80)}
DESGASTE_ATENCAO, DESGASTE_CRITICO = 80, 90    # % de vida útil consumida do SSD

_SCRIPT = r"""
$ErrorActionPreference = 'SilentlyContinue'
$pnp = @{}
foreach ($d in Get-CimInstance Win32_DiskDrive) { $pnp[[string]$d.Index] = [string]$d.PNPDeviceID }
$prev = @(Get-CimInstance -Namespace root\wmi -ClassName MSStorageDriver_FailurePredictStatus)
$discos = @()
foreach ($d in Get-PhysicalDisk) {
  $r = $d | Get-StorageReliabilityCounter
  $id = [string]$d.DeviceId
  $falha = $null
  $p = $pnp[$id]
  if ($p) {
    foreach ($f in $prev) {
      if (([string]$f.InstanceName).ToUpper().StartsWith($p.ToUpper())) { $falha = [bool]$f.PredictFailure; break }
    }
  }
  $discos += [pscustomobject]@{
    id = $id; modelo = [string]$d.FriendlyName; serial = ([string]$d.SerialNumber).Trim()
    midia = [string]$d.MediaType; barramento = [string]$d.BusType; tamanho = [double]$d.Size
    saude = [string]$d.HealthStatus; operacional = (@($d.OperationalStatus) | ForEach-Object { [string]$_ }) -join ', '
    temperatura = $r.Temperature; temperatura_max = $r.TemperatureMax; horas_ligado = $r.PowerOnHours
    desgaste = $r.Wear; erros_leitura = $r.ReadErrorsUncorrected; erros_escrita = $r.WriteErrorsUncorrected
    falha_prevista = $falha; smart_lido = [bool]($r -ne $null -or $falha -ne $null)
  }
}
$modelo = [string](Get-CimInstance Win32_ComputerSystem).Model
[pscustomobject]@{ discos = $discos; modelo_maquina = $modelo } | ConvertTo-Json -Depth 4 -Compress
"""

_VIRTUAL = ("VIRTUAL", "VMWARE", "QEMU", "VBOX", "XEN", "MSFT VIRTUAL", "RED HAT", "PROXMOX")

_lock = threading.Lock()
_ultimo: Optional[dict] = None
_coletado_em: Optional[float] = None
_proxima_em = 0.0           # quando ler de novo (falha = nova tentativa em 5 min)
_rodando = False


def _num(v):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _midia(d: dict) -> str:
    m = (d.get("midia") or "").upper()
    if m in ("SSD", "HDD"):
        return m
    if (d.get("barramento") or "").upper() == "NVME":
        return "SSD"
    return ""


def classificar(d: dict) -> dict:
    """Acrescenta `nivel` (ok/warn/err/indisponivel), `motivos` e `tipo` (HDD/SSD/"") a um disco lido."""
    motivos_err, motivos_warn = [], []
    tipo = _midia(d)
    saude = (d.get("saude") or "").lower()
    if d.get("falha_prevista") is True:
        motivos_err.append("SMART prevê falha do disco")
    if saude == "unhealthy":
        motivos_err.append("Windows marca o disco como não íntegro")
    elif saude == "warning":
        motivos_warn.append("Windows marca o disco com aviso")

    temp = _num(d.get("temperatura"))
    if temp is not None and 0 < temp < 150:
        atencao, critico = LIMITES_TEMP.get(tipo or "HDD")
        if temp >= critico:
            motivos_err.append(f"Temperatura de {temp:.0f} °C")
        elif temp >= atencao:
            motivos_warn.append(f"Temperatura de {temp:.0f} °C")
    else:
        d["temperatura"] = None

    desgaste = _num(d.get("desgaste"))
    if desgaste is not None and tipo == "SSD":
        if desgaste >= DESGASTE_CRITICO:
            motivos_err.append(f"SSD com {desgaste:.0f}% da vida útil consumida")
        elif desgaste >= DESGASTE_ATENCAO:
            motivos_warn.append(f"SSD com {desgaste:.0f}% da vida útil consumida")

    erros = sum(_num(d.get(k)) or 0 for k in ("erros_leitura", "erros_escrita"))
    if erros > 0:
        motivos_warn.append(f"{erros:.0f} erro(s) de leitura/escrita não corrigido(s)")

    modelo = (d.get("modelo") or "").upper()
    virtual = any(v in modelo for v in _VIRTUAL)
    raid = (d.get("barramento") or "").upper() == "RAID"
    if motivos_err:
        nivel = "err"
    elif motivos_warn:
        nivel = "warn"
    elif virtual or raid or not (d.get("smart_lido") or saude in ("healthy",)):
        nivel = "indisponivel"
    else:
        nivel = "ok"
    d.update(nivel=nivel, motivos=motivos_err + motivos_warn, tipo=tipo, virtual=virtual, raid=raid)
    return d


def montar(bruto: dict) -> dict:
    """Do JSON do PowerShell ao bloco `discos_fisicos` da telemetria."""
    discos = bruto.get("discos") or []
    if isinstance(discos, dict):    # ConvertTo-Json devolve objeto, não lista, quando há um disco só
        discos = [discos]
    discos = [classificar(d) for d in discos if isinstance(d, dict)]
    modelo_maquina = (bruto.get("modelo_maquina") or "").upper()
    vm = any(v in modelo_maquina for v in _VIRTUAL) or (bool(discos) and all(d["virtual"] for d in discos))
    com_smart = [d for d in discos if d["nivel"] != "indisponivel"]
    motivo = None
    if not com_smart:
        if vm:
            motivo = "Máquina virtual: o SMART dos discos físicos só é visível no host"
        elif any(d["raid"] for d in discos):
            motivo = "Controladora RAID esconde o SMART dos discos"
        else:
            motivo = "O Windows não informou o SMART dos discos"
    return {"disponivel": bool(com_smart), "motivo": motivo, "maquina_virtual": vm, "discos": discos}


def _coletar() -> Optional[dict]:
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
    proc = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", _SCRIPT],
        capture_output=True, timeout=TIMEOUT_S, creationflags=flags,
    )
    saida = proc.stdout.decode("utf-8", errors="replace").strip()
    if not saida:
        saida = proc.stdout.decode("cp850", errors="replace").strip()
    if not saida:
        logging.warning(f"SMART dos discos: PowerShell sem saída (código {proc.returncode}).")
        return None
    return montar(json.loads(saida[saida.find("{"):]))


def _rodar():
    global _ultimo, _coletado_em, _proxima_em, _rodando
    resultado = None
    try:
        resultado = _coletar()
    except Exception as e:
        logging.warning(f"Falha ao ler o SMART dos discos do servidor: {e}")
    with _lock:
        agora = time.time()
        if resultado is not None:
            _ultimo, _coletado_em, _proxima_em = resultado, agora, agora + INTERVALO_S
        else:
            _proxima_em = agora + 300
        _rodando = False


def obter() -> Optional[dict]:
    """Último estado dos discos físicos (None no Linux ou antes da primeira leitura). Dispara a releitura em
    segundo plano quando a anterior passou de INTERVALO_S; nunca segura o ping."""
    global _rodando
    if sys.platform != "win32":
        return None
    with _lock:
        if time.time() >= _proxima_em and not _rodando:
            _rodando = True
            threading.Thread(target=_rodar, name="smart-discos", daemon=True).start()
        if _ultimo is None:
            return None
        return {**_ultimo, "lido_ha_min": int((time.time() - _coletado_em) // 60)}
