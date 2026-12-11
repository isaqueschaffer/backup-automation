"""Telemetria das máquinas e dos gravadores, filtrada para o dashboard (que pode ser público: só a lista branca
de campos sai, cortada no tamanho)."""
from typing import Any, Dict, List, Optional

from services.discos_gravador import STATUS_SEM_DISCO

NIVEIS_DISCO_FISICO = ("ok", "warn", "err", "indisponivel")
# Posição sem disco não é problema (a que perdeu o disco chega como SUMIU: services/discos_gravador.py)
STATUS_DISCO_OK = ("OK", "REPOUSO") + STATUS_SEM_DISCO


def numero(v: Any) -> Optional[float]:
    """O próprio valor se for número (bool não conta); senão None."""
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _copiar_numeros(origem: Dict[str, Any], destino: Dict[str, Any], chaves) -> None:
    """Copia só as chaves com valor numérico."""
    for k in chaves:
        v = numero(origem.get(k))
        if v is not None:
            destino[k] = v


def telemetria_publica(raw: Any) -> Optional[Dict[str, Any]]:
    """Telemetria da máquina (CPU, RAM, disco, rede, GPU e SMART dos discos físicos)."""
    if not isinstance(raw, dict):
        return None
    out: Dict[str, Any] = {}
    _copiar_numeros(raw, out, (
        "cpu_percent", "ram_percent", "ram_used_gb", "ram_total_gb",
        "disk_percent", "disk_free_gb", "disk_total_gb",
        "gpu_percent", "gpu_memory_used", "gpu_memory_total", "gpu_temperature",
    ))

    if isinstance(raw.get("gpu_name"), str):
        out["gpu_name"] = raw["gpu_name"][:120]

    disks_raw = raw.get("disks")
    if isinstance(disks_raw, list):
        disks_out = []
        for d in disks_raw[:16]:
            if isinstance(d, dict):
                item_d: Dict[str, Any] = {}
                dev = d.get("device") or d.get("mountpoint")
                if dev:
                    item_d["device"] = str(dev)[:40]
                if isinstance(d.get("fstype"), str):
                    item_d["fstype"] = d["fstype"][:20]
                _copiar_numeros(d, item_d, ("percent", "total_gb", "used_gb", "free_gb"))
                disks_out.append(item_d)
        out["disks"] = disks_out

    nets_raw = raw.get("networks")
    if isinstance(nets_raw, list):
        nets_out = []
        for n in nets_raw[:16]:
            if isinstance(n, dict):
                item_n: Dict[str, Any] = {}
                if n.get("name"):
                    item_n["name"] = str(n["name"])[:80]
                _copiar_numeros(n, item_n, ("mbps_sent", "mbps_recv"))
                nets_out.append(item_n)
        out["networks"] = nets_out

    fisicos = discos_fisicos_publicos(raw.get("discos_fisicos"))
    if fisicos is not None:
        out["discos_fisicos"] = fisicos

    return out


def discos_fisicos_publicos(raw: Any) -> Optional[Dict[str, Any]]:
    """SMART dos discos físicos (agente >= 1.1.76; vida útil, setores e unidades >= 1.1.77; controladora RAID lida
    pelo perccli/MegaCli >= 1.1.89) para o dashboard, que pode ser público: sem nº de série nem ids."""
    if not isinstance(raw, dict) or not isinstance(raw.get("discos"), list):
        return None
    discos = []
    for d in raw["discos"][:40]:
        if not isinstance(d, dict):
            continue
        item: Dict[str, Any] = {
            "modelo": str(d.get("modelo") or "Disco")[:80],
            "tipo": str(d.get("tipo") or "")[:8],
            "nivel": d.get("nivel") if d.get("nivel") in NIVEIS_DISCO_FISICO else "indisponivel",
            "motivos": [str(m)[:120] for m in (d.get("motivos") or [])[:6] if isinstance(m, str)],
        }
        _copiar_numeros(d, item, ("temperatura", "horas_ligado", "desgaste", "tamanho", "vida_restante",
                                  "setores_realocados", "setores_pendentes", "setores_incorrigiveis"))
        _copiar_numeros(d, item, ("raid_membros", "erros_midia", "outros_erros"))
        for bk in ("raid", "virtual", "na_controladora"):
            if isinstance(d.get(bk), bool):
                item[bk] = d[bk]
        for ck in ("estado", "slot", "vd", "vd_membro", "raid_nivel", "raid_estado"):
            if isinstance(d.get(ck), str) and d[ck]:
                item[ck] = d[ck][:40]
        unidades = d.get("unidades")
        if isinstance(unidades, list):
            item["unidades"] = [str(u)[:8] for u in unidades[:26] if isinstance(u, str)]
        discos.append(item)
    motivo = raw.get("motivo")
    controladoras = []
    for c in (raw.get("controladoras") or [])[:4] if isinstance(raw.get("controladoras"), list) else []:
        if not isinstance(c, dict):
            continue
        bat = c.get("bateria") if isinstance(c.get("bateria"), dict) else None
        controladoras.append({
            "modelo": str(c.get("modelo") or "Controladora RAID")[:80],
            "ferramenta": str(c.get("ferramenta") or "")[:40] or None,
            "bateria": {"estado": str(bat.get("estado") or "")[:40], "ok": bool(bat.get("ok"))} if bat else None,
        })
    saida = {
        "disponivel": bool(raw.get("disponivel")),
        "motivo": str(motivo)[:160] if isinstance(motivo, str) else None,
        "discos": discos,
    }
    if controladoras:
        saida["controladoras"] = controladoras
    for marca in ("sem_utilitario_raid", "smartctl"):
        if raw.get(marca) is True:
            saida[marca] = True
    return saida


def setores_ruins(d: Dict[str, Any]) -> Optional[float]:
    """Soma realocados+pendentes+incorrigíveis (SMART do HD do gravador); None se o firmware não informou nenhum."""
    valores = [numero(d.get(k)) for k in ("setores_realocados", "setores_pendentes", "setores_incorrigiveis")]
    presentes = [v for v in valores if v is not None]
    return sum(presentes) if presentes else None


def disco_com_problema(d: Dict[str, Any]) -> bool:
    """HD de gravador com defeito/sumido ou com setor ruim. Disco cheio não conta: gravador com sobrescrita vive
    cheio. CRC e desligamentos bruscos são só informativos (contador desde a fábrica, como no disco do servidor)."""
    status = str(d.get("status") or "").upper()
    if status and status not in STATUS_DISCO_OK:
        return True
    return (setores_ruins(d) or 0) > 0


def telemetria_equipamento_publica(raw: Any) -> Optional[Dict[str, Any]]:
    """Telemetria do gravador (CPU, RAM, tempo ligado, HDs e rede); None se não houver nada aproveitável."""
    if not isinstance(raw, dict):
        return None

    cpu_percent = numero(raw.get("cpu_percent"))
    ram_percent = numero(raw.get("ram_percent"))
    uptime_seconds = numero(raw.get("uptime_seconds"))

    disks_out: List[Dict[str, Any]] = []
    disks_raw = raw.get("disks")
    if isinstance(disks_raw, list):
        for d in disks_raw[:32]:
            if not isinstance(d, dict):
                continue
            item_d: Dict[str, Any] = {}
            if d.get("device") is not None:
                item_d["device"] = str(d["device"])[:40]
            st = d.get("status")
            item_d["status"] = str(st).upper()[:30] if st is not None else None
            for nk in (
                "percent", "total_gb", "free_gb", "power_on_days", "temperature_c",
                "setores_realocados", "setores_pendentes", "setores_incorrigiveis",
                "erros_crc", "desligamentos_bruscos",
            ):
                item_d[nk] = numero(d.get(nk))
            disks_out.append(item_d)

    networks_out: List[Dict[str, Any]] = []
    networks_raw = raw.get("networks")
    if isinstance(networks_raw, list):
        for n in networks_raw[:8]:
            if not isinstance(n, dict):
                continue
            item_n: Dict[str, Any] = {}
            for k in ("name", "ip", "mac", "status"):
                if n.get(k) is not None:
                    item_n[k] = str(n[k])[:50]
            for k in ("speed_mbps", "recv_mbps", "sent_mbps"):
                item_n[k] = numero(n.get(k))
            networks_out.append(item_n)

    if cpu_percent is None and ram_percent is None and uptime_seconds is None and not disks_out and not networks_out:
        return None

    return {
        "cpu_percent": cpu_percent,
        "ram_percent": ram_percent,
        "ram_total_gb": numero(raw.get("ram_total_gb")),
        "ram_used_gb": numero(raw.get("ram_used_gb")),
        "uptime_seconds": uptime_seconds,
        "disks": disks_out,
        "networks": networks_out,
    }


def equipamento_tem_problema(t: Dict[str, Any]) -> bool:
    """Gravador com HD com problema ou CPU/RAM em 90% ou mais."""
    if any(isinstance(d, dict) and disco_com_problema(d) for d in t.get("disks") or []):
        return True
    return any((numero(t.get(k)) or 0) >= 90 for k in ("cpu_percent", "ram_percent"))
