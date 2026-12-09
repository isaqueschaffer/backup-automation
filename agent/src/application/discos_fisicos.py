"""Saúde física dos discos do servidor (SMART), só no Windows.

Lê pelo próprio Windows, sem instalar nada:
- `Get-PhysicalDisk`: modelo, tipo de mídia, barramento e o estado geral (Healthy/Warning/Unhealthy);
- `Get-StorageReliabilityCounter`: temperatura, horas ligado, desgaste do SSD e erros não corrigidos;
- `MSStorageDriver_FailurePredictStatus` (root\\wmi): o aviso de falha iminente do próprio SMART;
- `MSStorageDriver_FailurePredictData` (root\\wmi): a tabela crua de atributos SMART (discos SATA). Dela saem os setores
  realocados/pendentes/incorrigíveis, os erros de CRC (cabo/porta), comandos expirados e desligamentos bruscos (só
  informativos), a vida restante do SSD informada pelo fabricante e, quando o contador do Windows
  vem vazio, as horas ligado e a temperatura. O `Wear` do Windows só é confiável em NVMe (nos SATA vem 0);
- `Get-Partition`: quais letras (C:, D:) ficam em cada disco físico, para o painel agrupar as partições por disco.

A coleta é lenta (PowerShell, alguns segundos) e o SMART muda devagar, então roda numa thread a cada
INTERVALO_S e o ping só devolve o último resultado. Máquina virtual e controladora RAID escondem o SMART dos
discos físicos: aí o resultado sai com `disponivel=False` e o motivo, e o painel mostra só um aviso discreto.
Controladora Dell PERC / LSI MegaRAID com o utilitário (perccli/storcli/MegaCli) na pasta `ferramentas` do agente:
o disco virtual ganha o estado do RAID e os discos de verdade entram na lista (controladora_raid.py, agente >= 1.1.89).
Controladora LSI simples (SAS 6/iR), que o MegaCli não atende: com o smartmontools instalado, os discos de verdade são
lidos pelo smartctl (smartctl_discos.py, agente >= 1.1.90).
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
HORAS_HD_ATENCAO = 5 * 8760                    # HD ligado há mais de 5 anos: fim da vida útil típica (garantia/uso 24x7)
REALOCADOS_CRITICO, PENDENTES_CRITICO = 100, 10
# Atributos SMART com a vida restante do SSD (valor normalizado em %), na ordem de preferência:
# 231 SSD Life Left (Phison/Kingston/SandForce), 202 Percent Lifetime Remaining (Crucial/Micron), 169 Remaining Life
# (WD/ADATA), 233 Media Wearout Indicator (Intel), 177 Wear Leveling Count (Samsung), 173 Wear Leveling Count (outros)
ATRIBUTOS_VIDA_SSD = (231, 202, 169, 233, 177, 173)

_SCRIPT = r"""
$ErrorActionPreference = 'SilentlyContinue'
$pnp = @{}
foreach ($d in Get-CimInstance Win32_DiskDrive) { $pnp[[string]$d.Index] = [string]$d.PNPDeviceID }
$prev = @(Get-CimInstance -Namespace root\wmi -ClassName MSStorageDriver_FailurePredictStatus)
$dados = @(Get-CimInstance -Namespace root\wmi -ClassName MSStorageDriver_FailurePredictData)
$letras = @{}
foreach ($pt in Get-Partition) {
  $l = [string]$pt.DriveLetter
  if ($l -match '^[A-Za-z]$') { $k = [string]$pt.DiskNumber; if (-not $letras[$k]) { $letras[$k] = @() }; $letras[$k] += ($l.ToUpper() + ':') }
}
$discos = @()
foreach ($d in Get-PhysicalDisk) {
  $r = $d | Get-StorageReliabilityCounter
  $id = [string]$d.DeviceId
  $falha = $null
  $tabela = $null
  $p = $pnp[$id]
  if ($p) {
    foreach ($f in $prev) {
      if (([string]$f.InstanceName).ToUpper().StartsWith($p.ToUpper())) { $falha = [bool]$f.PredictFailure; break }
    }
    foreach ($f in $dados) {
      if (([string]$f.InstanceName).ToUpper().StartsWith($p.ToUpper())) { $tabela = @($f.VendorSpecific | ForEach-Object { [int]$_ }); break }
    }
  }
  $discos += [pscustomobject]@{
    id = $id; modelo = [string]$d.FriendlyName; serial = ([string]$d.SerialNumber).Trim()
    midia = [string]$d.MediaType; barramento = [string]$d.BusType; tamanho = [double]$d.Size
    saude = [string]$d.HealthStatus; operacional = (@($d.OperationalStatus) | ForEach-Object { [string]$_ }) -join ', '
    temperatura = $r.Temperature; temperatura_max = $r.TemperatureMax; horas_ligado = $r.PowerOnHours
    desgaste = $r.Wear; erros_leitura = $r.ReadErrorsUncorrected; erros_escrita = $r.WriteErrorsUncorrected
    falha_prevista = $falha; smart_lido = [bool]($r -ne $null -or $falha -ne $null)
    tabela_smart = $tabela; unidades = @($letras[$id])
  }
}
$modelo = [string](Get-CimInstance Win32_ComputerSystem).Model
[pscustomobject]@{ discos = $discos; modelo_maquina = $modelo } | ConvertTo-Json -Depth 4 -Compress
"""

_VIRTUAL = ("VIRTUAL", "VMWARE", "QEMU", "VBOX", "XEN", "MSFT VIRTUAL", "RED HAT", "PROXMOX")
# Volume de controladora LSI/Dell simples: o Windows pode informar barramento SAS (não RAID) e o nome tem "VIRTUAL"
_VOLUME_LSI = ("DELL VIRTUAL DISK", "LSILOGIC LOGICAL VOLUME", "LSI LOGICAL VOLUME")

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


def volume_lsi(d: dict) -> bool:
    modelo = " ".join((d.get("modelo") or "").upper().split())
    return any(v in modelo for v in _VOLUME_LSI)


def atributos_smart(tabela) -> dict:
    """{id do atributo: (valor normalizado, valor cru)} da tabela crua do SMART (VendorSpecific do
    MSStorageDriver_FailurePredictData: 2 bytes de versão e depois 30 entradas de 12 bytes: id, 2 de flags, valor
    atual, pior, 6 bytes do valor cru em little-endian e 1 reservado)."""
    saida = {}
    if not isinstance(tabela, list) or len(tabela) < 2 + 12:
        return saida
    for i in range(30):
        o = 2 + i * 12
        if o + 12 > len(tabela):
            break
        aid = tabela[o]
        if not isinstance(aid, int) or aid == 0:
            continue
        try:
            cru = int.from_bytes(bytes(b & 0xFF for b in tabela[o + 5:o + 11]), "little")
        except (TypeError, ValueError):
            continue
        saida[aid] = (tabela[o + 3], cru)
    return saida


def _contador(attrs: dict, aid: int) -> Optional[int]:
    """Valor cru de um contador de setores; valores absurdos (fabricante que codifica outra coisa) são ignorados."""
    if aid not in attrs:
        return None
    cru = attrs[aid][1] & 0xFFFFFFFF
    return cru if cru < 1_000_000 else None


def _aplicar_tabela(d: dict, tipo: str) -> None:
    """Completa o disco com o que só a tabela crua do SMART tem (e troca o `desgaste` falso dos SATA)."""
    prontos = d.pop("atributos", None)     # o smartctl já entrega os atributos separados
    attrs = prontos or atributos_smart(d.pop("tabela_smart", None))
    nvme = (d.get("barramento") or "").upper() == "NVME"
    vida = None
    if nvme and _num(d.get("desgaste")) is not None:
        vida = max(0, min(100, 100 - d["desgaste"]))
    elif tipo == "SSD":
        for aid in ATRIBUTOS_VIDA_SSD:
            if aid in attrs and 0 < attrs[aid][0] <= 100:
                vida = attrs[aid][0]
                break
    d["vida_restante"] = vida
    d["desgaste"] = (100 - vida) if vida is not None else None
    d["setores_realocados"] = _contador(attrs, 5)
    d["setores_pendentes"] = _contador(attrs, 197)
    d["setores_incorrigiveis"] = _contador(attrs, 198)
    # Contadores desde a fábrica, só informativos: não entram em `nivel` (senão um cabo trocado há um ano geraria
    # alerta e e-mail para sempre). 188 junta três contadores de 16 bits em alguns fabricantes: vale o primeiro.
    d["erros_crc"] = _contador(attrs, 199)
    d["comandos_expirados"] = (attrs[188][1] & 0xFFFF) if 188 in attrs else None
    d["erros_nao_corrigidos_smart"] = _contador(attrs, 187)
    bruscos = _contador(attrs, 174) if tipo == "SSD" else None     # 174: perda de energia inesperada (SSD)
    d["desligamentos_bruscos"] = bruscos if bruscos is not None else _contador(attrs, 192)
    if _num(d.get("horas_ligado")) is None and 9 in attrs:
        horas = attrs[9][1] & 0xFFFFFFFF
        d["horas_ligado"] = horas if horas < 1_000_000 else None
    if _num(d.get("temperatura")) is None:
        for aid in (194, 190):
            if aid in attrs and 0 < (attrs[aid][1] & 0xFF) < 150:
                d["temperatura"] = attrs[aid][1] & 0xFF
                break
    if attrs:
        d["smart_lido"] = True
    unidades = d.get("unidades")
    d["unidades"] = sorted({str(u) for u in unidades if u}) if isinstance(unidades, list) else []


def classificar(d: dict) -> dict:
    """Acrescenta `nivel` (ok/warn/err/indisponivel), `motivos` e `tipo` (HDD/SSD/"") a um disco lido."""
    motivos_err, motivos_warn = [], []
    tipo = _midia(d)
    _aplicar_tabela(d, tipo)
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

    vida = _num(d.get("vida_restante"))
    if vida is not None and tipo == "SSD":
        if 100 - vida >= DESGASTE_CRITICO:
            motivos_err.append(f"SSD com só {vida:.0f}% de vida útil restante")
        elif 100 - vida >= DESGASTE_ATENCAO:
            motivos_warn.append(f"SSD com {vida:.0f}% de vida útil restante")

    realocados, pendentes = d.get("setores_realocados"), d.get("setores_pendentes")
    incorrigiveis = d.get("setores_incorrigiveis")
    if realocados:
        (motivos_err if realocados >= REALOCADOS_CRITICO else motivos_warn).append(f"{realocados} setor(es) realocado(s)")
    if pendentes:
        (motivos_err if pendentes >= PENDENTES_CRITICO else motivos_warn).append(f"{pendentes} setor(es) pendente(s) de realocação")
    if incorrigiveis:
        motivos_warn.append(f"{incorrigiveis} setor(es) incorrigível(is)")

    horas = _num(d.get("horas_ligado"))
    if tipo == "HDD" and horas is not None and horas >= HORAS_HD_ATENCAO:
        motivos_warn.append(f"HD com {horas / 8760:.1f} anos ligado (vida útil típica: 5 anos)".replace(".", ","))

    erros = sum(_num(d.get(k)) or 0 for k in ("erros_leitura", "erros_escrita"))
    if erros > 0:
        motivos_warn.append(f"{erros:.0f} erro(s) de leitura/escrita não corrigido(s)")

    modelo = (d.get("modelo") or "").upper()
    raid = (d.get("barramento") or "").upper() == "RAID" or volume_lsi(d)
    virtual = not raid and any(v in modelo for v in _VIRTUAL)   # "Dell VIRTUAL DISK" é o volume da PERC, não VM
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


def montar(bruto: dict, raid: Optional[dict] = None, por_smartctl: Optional[list] = None) -> dict:
    """Do JSON do PowerShell (e da leitura da controladora RAID, se houver) ao bloco `discos_fisicos` da telemetria."""
    discos = bruto.get("discos") or []
    if isinstance(discos, dict):    # ConvertTo-Json devolve objeto, não lista, quando há um disco só
        discos = [discos]
    discos = [classificar(d) for d in discos if isinstance(d, dict)]
    modelo_maquina = (bruto.get("modelo_maquina") or "").upper()
    vm = any(v in modelo_maquina for v in _VIRTUAL) or (bool(discos) and all(d["virtual"] for d in discos))
    if raid and not vm:
        from src.application import controladora_raid
        discos = controladora_raid.aplicar(discos, raid)
    elif por_smartctl and not vm:
        from src.application import smartctl_discos
        discos = smartctl_discos.aplicar(discos, por_smartctl)
    com_smart = [d for d in discos if d["nivel"] != "indisponivel"]
    motivo = None
    if not com_smart:
        if vm:
            motivo = "Máquina virtual: o SMART dos discos físicos só é visível no host"
        elif any(d["raid"] for d in discos):
            motivo = "Controladora RAID esconde o SMART dos discos"
        else:
            motivo = "O Windows não informou o SMART dos discos"
    saida = {"disponivel": bool(com_smart), "motivo": motivo, "maquina_virtual": vm, "discos": discos}
    if raid and not vm:
        from src.application import controladora_raid
        saida["controladoras"] = controladora_raid.resumo_controladoras(raid)
    elif por_smartctl and not vm:
        saida["smartctl"] = True                # o painel avisa que o estado do RAID não é informado
    elif not vm and any(d["raid"] for d in discos):
        saida["sem_utilitario_raid"] = True     # o painel explica o que instalar
    return saida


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
    bruto = json.loads(saida[saida.find("{"):])
    raid = por_smartctl = None
    discos = bruto.get("discos")
    discos = [d for d in (discos if isinstance(discos, list) else [discos]) if isinstance(d, dict)]
    if any((d.get("barramento") or "").upper() == "RAID" or volume_lsi(d) for d in discos):
        try:
            from src.application import controladora_raid
            raid = controladora_raid.ler()
        except Exception as e:
            logging.warning(f"Falha ao ler a controladora RAID: {e}")
    if raid is None and any(volume_lsi(d) for d in discos):
        try:
            from src.application import smartctl_discos
            por_smartctl = smartctl_discos.ler()
        except Exception as e:
            logging.warning(f"Falha ao ler os discos pelo smartctl: {e}")
    return montar(bruto, raid, por_smartctl)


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
