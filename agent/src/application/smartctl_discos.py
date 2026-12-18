"""Discos atrás de controladoras LSI/Dell simples (SAS 6/iR e parecidas), lidos pelo `smartctl` (smartmontools).

O Windows só mostra o volume ("Dell VIRTUAL DISK", às vezes com barramento SAS) e o MegaCli/perccli não atendem
essas placas. O smartctl enxerga os discos de verdade pela interface CSMI do driver (`/dev/csmi0,0`...). Traz o SMART
de cada disco, **não** o estado do RAID: o nível é deduzido pelo tamanho dos discos e só se sabe que o RAID perdeu um
disco quando sobra um disco respondendo num volume espelhado.

O agente não traz o programa: usa o instalado (`Program Files\\smartmontools`) ou o `smartctl.exe` copiado para a
pasta `ferramentas` do agente. Só leitura."""
import json
import logging
import os
import subprocess
from pathlib import Path
from typing import List, Optional

from src.application.discos_fisicos import classificar

TIMEOUT_S = 60
MAX_DISCOS = 16


def localizar() -> Optional[Path]:
    """Só pastas que exigem administrador para gravar (o serviço roda como SYSTEM); nunca o PATH."""
    pastas = []
    try:
        from src.core.config import DIR_AGENT
        pastas.append(Path(DIR_AGENT) / "ferramentas")
    except Exception:
        pass
    pastas.append(Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "smartmontools" / "bin")
    for pasta in pastas:
        caminho = pasta / "smartctl.exe"
        if caminho.is_file():
            return caminho
    return None


def _rodar(exe: Path, args: List[str]) -> dict:
    """Saída JSON do smartctl. O código de saída é um mapa de bits e vem diferente de zero em disco com problema,
    então vale o que estiver no JSON."""
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
    proc = subprocess.run([str(exe), "--json"] + args, capture_output=True, timeout=TIMEOUT_S, creationflags=flags)
    saida = proc.stdout.decode("utf-8", errors="replace")
    i = saida.find("{")
    return json.loads(saida[i:]) if i >= 0 else {}


def converter(nome: str, j: dict) -> dict:
    """Do JSON de `smartctl --json -i -H -A /dev/csmiX,N` a um disco no formato de discos_fisicos, já classificado."""
    porta = nome.rsplit(",", 1)[-1]
    atributos = {}
    for a in (j.get("ata_smart_attributes") or {}).get("table") or []:
        if isinstance(a, dict) and isinstance(a.get("id"), int):
            atributos[a["id"]] = (a.get("value") or 0, (a.get("raw") or {}).get("value") or 0)
    rotacao = j.get("rotation_rate")
    midia = "SSD" if rotacao == 0 else ("HDD" if rotacao else "Unspecified")
    passou = (j.get("smart_status") or {}).get("passed")
    respondeu = bool(j.get("model_name") or atributos or passou is not None)
    d = classificar({
        "id": f"csmi-{porta}", "modelo": j.get("model_name") or f"Disco na porta {porta}",
        "serial": str(j.get("serial_number") or "").strip(), "midia": midia, "barramento": "SATA",
        "tamanho": (j.get("user_capacity") or {}).get("bytes"), "saude": "",
        "temperatura": (j.get("temperature") or {}).get("current"),
        "horas_ligado": (j.get("power_on_time") or {}).get("hours"),
        "falha_prevista": passou is False, "smart_lido": respondeu, "atributos": atributos, "unidades": [],
    })
    if not respondeu:
        d.update(nivel="warn", motivos=["Disco não respondeu à leitura do SMART"])
    d.update(raid=False, virtual=False, na_controladora=True, slot=porta)
    return d


def ler() -> Optional[List[dict]]:
    """Discos atrás da controladora; None sem smartctl ou quando o driver não os expõe."""
    exe = localizar()
    if not exe:
        return None
    nomes = [str(d.get("name")) for d in _rodar(exe, ["--scan"]).get("devices") or []
             if str(d.get("name") or "").startswith("/dev/csmi")]
    if not nomes:
        logging.info("smartctl: nenhum disco atrás da controladora (sem /dev/csmi).")
        return None
    discos = []
    for nome in nomes[:MAX_DISCOS]:
        try:
            discos.append(converter(nome, _rodar(exe, ["-i", "-H", "-A", nome])))
        except Exception as e:
            logging.warning(f"smartctl: falha ao ler {nome}: {e}")
            discos.append(converter(nome, {}))
    return discos


def _perto(a, b) -> bool:
    return bool(a and b) and abs(a - b) / b < 0.03


def aplicar(discos: List[dict], membros: List[dict]) -> List[dict]:
    """Coloca os discos lidos logo depois do volume do Windows. Com um volume só, deduz RAID 1 ou 0 pelo tamanho e
    marca como crítico o espelho que ficou com um disco (essas controladoras exigem pelo menos dois por volume)."""
    volumes = [d for d in discos if d.get("raid")]
    if len(volumes) != 1:
        return discos + membros
    v = volumes[0]
    v.update(vd="smartctl/v0", raid_membros=len(membros))
    for m in membros:
        m["vd_membro"] = v["vd"]
    total = v.get("tamanho")
    tamanhos = [m.get("tamanho") or 0 for m in membros]
    if len(membros) == 2 and all(_perto(t, total) for t in tamanhos):
        v["raid_nivel"] = "RAID 1"
    elif len(membros) == 2 and _perto(sum(tamanhos), total):
        v["raid_nivel"] = "RAID 0"
    elif len(membros) == 1 and _perto(tamanhos[0], total):
        v.update(nivel="err", motivos=["Só 1 disco respondendo no RAID: o outro falhou ou foi removido"])
    posicao = discos.index(v) + 1
    return discos[:posicao] + membros + discos[posicao:]
