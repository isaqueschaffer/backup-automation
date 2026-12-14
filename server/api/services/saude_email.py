"""Monta a seção "Saúde dos Equipamentos" para os e-mails de relatório de backup.

Reutiliza os sanitizadores/resumos existentes em `services/dashboards/` e `services/pabx.py`.
Todas as leituras ao banco acontecem dentro de `montar_saude_email` (antes de `encerrar_transacao`).
"""
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional
from uuid import UUID

from sqlalchemy.orm import Session

from models import Machine, NVR
from services import pabx as servico_pabx
from services.dashboards.status_equipamentos import (
    alarme_publico,
    antena_publico,
    hikcentral_publico,
    olt_publico,
)
from services.dashboards.telemetria import (
    disco_com_problema,
    numero,
    setores_ruins,
    telemetria_equipamento_publica,
    telemetria_publica,
)
from services.discos_gravador import STATUS_SEM_DISCO, SUMIU

LINHA = "─" * 40

ROTULO_TIPO = {
    "NVR": "NVR/DVR",
    "DIGIFORT": "Digifort",
    "DEFENSE": "Defense IA",
    "HIKCENTRAL": "HikCentral",
    "CAMERA": "Câmera",
    "OLT": "OLT",
    "ONU": "ONU",
    "MIKROTIK": "Mikrotik",
    "PABX": "PABX",
    "ANTENA": "Antena",
    "MIXED": "Misto",
}


def _b(texto: str) -> str:
    limpo = str(texto).replace("\x01", "").replace("\x02", "")
    return f"\x01{limpo}\x02"


def _limpar_marcas(texto: str) -> str:
    return texto.replace("\x01", "").replace("\x02", "")


def _parse_uuid(value: Any) -> Optional[UUID]:
    if isinstance(value, UUID):
        return value
    if not value:
        return None
    try:
        return UUID(str(value))
    except (ValueError, TypeError):
        return None


def _formatar_duracao(segundos: Any) -> Optional[str]:
    n = numero(segundos)
    if n is None or n < 0:
        return None
    total = int(n)
    if total < 60:
        return f"{total}s"
    if total < 3600:
        return f"{total // 60} min"
    if total < 86400:
        return f"{total // 3600}h {(total % 3600) // 60:02d}min"
    return f"{total // 86400}d {(total % 86400) // 3600}h"


def _formatar_data(valor: Any) -> Optional[str]:
    if not valor:
        return None
    texto = str(valor).strip()
    eh_utc_iso = texto.endswith("Z")
    base = texto[:19].replace(" ", "T")
    try:
        dt = datetime.strptime(base, "%Y-%m-%dT%H:%M:%S")
        if eh_utc_iso:
            dt = dt - timedelta(hours=3)
        return dt.strftime("%d/%m/%Y %H:%M")
    except ValueError:
        return texto


def _linhas_servidor(machine: Optional[Machine]) -> List[str]:
    """Bloco compacto de saúde do servidor (CPU, RAM, volumes, GPU e SMART)."""
    if machine is None:
        return []
    tele = telemetria_publica(machine.telemetry)
    if not tele:
        return []

    metricas: List[str] = []
    cpu = tele.get("cpu_percent")
    if cpu is not None:
        metricas.append(f"CPU: {cpu:.0f}%")

    ram = tele.get("ram_percent")
    if ram is not None:
        used, total = tele.get("ram_used_gb"), tele.get("ram_total_gb")
        if used is not None and total is not None:
            metricas.append(f"RAM: {ram:.0f}% ({used:.1f}/{total:.1f} GB)")
        else:
            metricas.append(f"RAM: {ram:.0f}%")

    gpu_pct = tele.get("gpu_percent")
    gpu_name = tele.get("gpu_name")
    gpu_temp = tele.get("gpu_temperature")
    if gpu_name or gpu_pct is not None or gpu_temp is not None:
        partes_gpu = []
        if gpu_pct is not None:
            partes_gpu.append(f"{gpu_pct:.0f}%")
        if gpu_temp is not None:
            partes_gpu.append(f"{gpu_temp:.0f}°C")
        rotulo_gpu = f"GPU ({gpu_name})" if gpu_name else "GPU"
        metricas.append(f"{rotulo_gpu}: {' · '.join(partes_gpu)}" if partes_gpu else rotulo_gpu)

    linhas: List[str] = []
    if metricas:
        linhas.append("  " + " | ".join(metricas))

    volumes = [
        f"{d['device']} {d['percent']:.0f}%"
        for d in (tele.get("disks") or [])
        if d.get("device") and d.get("percent") is not None
    ]
    if volumes:
        linhas.append("  Volumes: " + " · ".join(volumes))
    elif tele.get("disk_percent") is not None:
        linhas.append(f"  Disco: {tele['disk_percent']:.0f}%")

    df = tele.get("discos_fisicos")
    if isinstance(df, dict):
        discos = df.get("discos") or []
        alertas = [d for d in discos if d.get("nivel") in ("warn", "err")]
        ok_count = sum(1 for d in discos if d.get("nivel") == "ok")
        if alertas:
            for d in alertas:
                icone = "❌" if d.get("nivel") == "err" else "⚠️"
                unid = (
                    f" ({', '.join(d['unidades'])})"
                    if d.get("unidades")
                    else (f" (slot {d['slot']})" if d.get("slot") else "")
                )
                temp = f" · {d['temperatura']:.0f}°C" if d.get("temperatura") is not None else ""
                motivos = f": {'; '.join(d['motivos'])}" if d.get("motivos") else ""
                linhas.append(f"  {icone} SMART {d.get('modelo', 'Disco')}{unid}{temp}{motivos}")
            if ok_count:
                linhas.append(f"  ✅ Demais discos SMART saudáveis: {ok_count}")
        elif ok_count:
            linhas.append(f"  ✅ SMART: {ok_count} disco(s) saudável(is)")
        elif discos:
            linhas.append("  ℹ️ SMART: indisponível nos discos")
        elif df.get("disponivel") is False and df.get("motivo"):
            linhas.append(f"  ℹ️ SMART: {df['motivo']}")

        for ctrl in df.get("controladoras") or []:
            bat = ctrl.get("bateria")
            if isinstance(bat, dict) and not bat.get("ok"):
                estado = bat.get("estado") or "com alerta"
                linhas.append(f"  ⚠️ Controladora {ctrl.get('modelo', 'RAID')}: bateria {estado}")

    if not linhas:
        return []
    return [f"\n{_b('Servidor (Máquina):')}"] + [_limpar_marcas(ln) for ln in linhas]


def _linhas_nvr(raw_telemetria: Any) -> List[str]:
    tel = telemetria_equipamento_publica(raw_telemetria)
    if not tel:
        return ["  ℹ️ Sem dados de saúde registrados."]

    linhas: List[str] = []
    resumo: List[str] = []
    if tel.get("cpu_percent") is not None:
        resumo.append(f"CPU: {tel['cpu_percent']:.0f}%")
    if tel.get("ram_percent") is not None:
        resumo.append(f"RAM: {tel['ram_percent']:.0f}%")
    uptime = _formatar_duracao(tel.get("uptime_seconds"))
    if uptime:
        resumo.append(f"Ligado há: {uptime}")
    if resumo:
        linhas.append("  " + " | ".join(resumo))

    redes = []
    for n in tel.get("networks") or []:
        nome_rede = n.get("name") or "Rede"
        st = (n.get("status") or "").upper()
        trafego = []
        if n.get("recv_mbps") is not None:
            trafego.append(f"↓ {n['recv_mbps']:.1f}")
        if n.get("sent_mbps") is not None:
            trafego.append(f"↑ {n['sent_mbps']:.1f}")
        sufixo = f" ({' / '.join(trafego)} Mbps)" if trafego else ""
        rotulo_st = f" {st}" if st else ""
        redes.append(f"{nome_rede}:{rotulo_st}{sufixo}".strip())
    if redes:
        linhas.append("  Rede: " + " · ".join(redes))

    hds_linhas: List[str] = []
    vazias = 0
    for d in tel.get("disks") or []:
        st = (d.get("status") or "").upper()
        if st in STATUS_SEM_DISCO:
            vazias += 1
            continue
        dev = d.get("device") or "HD"
        if st == SUMIU:
            hds_linhas.append(f"  ❌ {dev}: SUMIU")
            continue
        icone = "⚠️" if disco_com_problema(d) else "✅"
        detalhes = [st or "OK"]
        if d.get("percent") is not None:
            detalhes.append(f"{d['percent']:.0f}% usado")
        elif d.get("total_gb") is not None:
            detalhes.append(f"{d['total_gb']:.0f} GB")
        if d.get("temperature_c") is not None:
            detalhes.append(f"{d['temperature_c']:.0f}°C")
        if d.get("power_on_days") is not None:
            detalhes.append(f"{int(d['power_on_days'])}d ligado")
        ruins = setores_ruins(d)
        if ruins:
            detalhes.append(f"⚠️ {int(ruins)} setor(es) ruim(ns) (SMART)")
        if d.get("erros_crc"):
            detalhes.append(f"{int(d['erros_crc'])} erro(s) de cabo (CRC)")
        hds_linhas.append(f"  {icone} {dev}: {' · '.join(detalhes)}")

    if hds_linhas:
        linhas.extend(hds_linhas)
    elif vazias:
        linhas.append(f"  ℹ️ Nenhum HD presente ({vazias} posição(ões) vazia(s)).")

    return linhas or ["  ℹ️ Sem dados de saúde registrados."]


def _linhas_hikcentral(raw: Any, agora: datetime) -> List[str]:
    hc = hikcentral_publico(raw, publico=False, agora=agora)
    if not hc:
        return ["  ℹ️ Sem dados de saúde registrados."]

    linhas: List[str] = []
    falha_leitura = bool(hc.get("falha_leitura"))
    if falha_leitura:
        linhas.append("  ⚠️ Não foi possível ler o HikCentral.")

    srv = hc.get("servidor")
    if isinstance(srv, dict):
        partes = []
        if srv.get("cpu") is not None:
            partes.append(f"CPU: {srv['cpu']}%")
        if srv.get("memoria") is not None:
            partes.append(f"RAM: {srv['memoria']}%")
        if srv.get("disco") is not None:
            partes.append(f"Disco: {srv['disco']}%")
        if partes:
            linhas.append("  Servidor HikCentral: " + " | ".join(partes))

    gravadores = hc.get("gravadores") or []
    if gravadores:
        online = sum(1 for g in gravadores if g.get("online"))
        alertas = [g["nome"] for g in gravadores if g.get("nivel") != "ok"]
        txt = f"  Gravadores: {online}/{len(gravadores)} online"
        if alertas:
            txt += f" (alertas em: {', '.join(alertas[:5])})"
        linhas.append(txt)

    lic = hc.get("licenca")
    if isinstance(lic, dict):
        partes_lic = []
        if lic.get("canais_usados") is not None and lic.get("canais_total") is not None:
            partes_lic.append(f"{lic['canais_usados']}/{lic['canais_total']} canais")
        if lic.get("validade"):
            partes_lic.append(f"validade {lic['validade']}")
        if partes_lic:
            linhas.append("  Licença: " + " · ".join(partes_lic))

    bk = hc.get("backup")
    if isinstance(bk, dict):
        ultimo = _formatar_data(bk.get("ultimo_em")) or "Nunca"
        freq = f" ({bk['frequencia']})" if bk.get("frequencia") else ""
        st = " ❌ FALHOU" if bk.get("falhou") else ""
        linhas.append(f"  Último backup próprio: {ultimo}{freq}{st}")

    for p in (hc.get("problemas") or [])[:8]:
        if falha_leitura and p.get("area") == "leitura":
            continue
        icone = "❌" if p.get("nivel") == "critico" else "⚠️"
        linhas.append(f"  {icone} {p['texto']}")

    return linhas or ["  ℹ️ Sem dados de saúde registrados."]


def _linhas_pabx(raw: Any, config_extra: Any) -> List[str]:
    if not isinstance(raw, dict):
        return ["  ℹ️ Sem dados de saúde registrados."]

    res = servico_pabx.resumo(raw) or {}
    linhas: List[str] = []
    falha_leitura = bool(res.get("falha_leitura"))
    if falha_leitura:
        linhas.append("  ⚠️ Falha ao ler o PABX.")
        if not isinstance(raw.get("asterisk"), dict):
            return linhas

    if res.get("asterisk_parado"):
        linhas.append("  ❌ Asterisk: Parado")
    else:
        linhas.append("  ✅ Asterisk: Ativo")

    ramais_on = res.get("ramais", 0) - res.get("ramais_offline", 0)
    troncos_on = res.get("troncos", 0) - res.get("troncos_fora", 0)
    linhas.append(
        f"  Ramais: {ramais_on}/{res.get('ramais', 0)} online | "
        f"Troncos: {troncos_on}/{res.get('troncos', 0)} online | "
        f"Registros fora: {res.get('registros_fora', 0)}"
    )

    saude = raw.get("saude") if isinstance(raw.get("saude"), dict) else {}
    partes_saude: List[str] = []
    mem = numero(saude.get("memoria_pct"))
    if mem is not None:
        partes_saude.append(f"Memória: {mem:.0f}%")
    disco = numero(saude.get("disco_pct"))
    if disco is not None:
        tam = f" ({saude['disco_tamanho']})" if saude.get("disco_tamanho") else ""
        partes_saude.append(f"Disco: {disco:.0f}%{tam}")
    uptime = _formatar_duracao(saude.get("servidor_ligado_s"))
    if uptime:
        partes_saude.append(f"Ligado há: {uptime}")
    if partes_saude:
        linhas.append("  " + " | ".join(partes_saude))

    diff = numero(saude.get("relogio_diferenca_s"))
    if diff is not None:
        if servico_pabx.relogio_errado(saude):
            linhas.append(f"  ⚠️ Relógio: {servico_pabx.texto_diferenca(diff)}")
        else:
            linhas.append("  ✅ Relógio: sincronizado")

    if saude.get("ultimo_backup_no_pabx"):
        linhas.append(f"  Último backup no PABX: {_formatar_data(saude['ultimo_backup_no_pabx'])}")

    for prob in servico_pabx.problemas(raw, config_extra):
        if falha_leitura and prob == "falha ao ler o PABX":
            continue
        linhas.append(f"  ⚠️ {prob}")

    return linhas


def _linhas_olt(raw: Any, nome_padrao: str) -> List[str]:
    olts = olt_publico(raw, nome_padrao)
    if not olts:
        return ["  ℹ️ Sem dados de saúde registrados."]

    linhas: List[str] = []
    for o in olts:
        temp = f" ({o['temperatura']:.0f}°C)" if o.get("temperatura") is not None else ""
        if o.get("falha_leitura"):
            linhas.append(f"  ❌ {o['nome']}{temp}: falha ao ler a OLT")
            continue
        t = o["totais"]
        icone = "❌" if o["nivel"] == "critico" else ("⚠️" if o["nivel"] == "atencao" else "✅")
        partes = [f"{t['online']}/{t['total']} online"]
        for chave, rotulo in (
            ("offline", "offline"),
            ("falha", "falha"),
            ("sem_energia", "sem energia"),
            ("sinal_ruim", "sinal ruim"),
        ):
            if t.get(chave):
                partes.append(f"{t[chave]} {rotulo}")
        linhas.append(f"  {icone} {o['nome']}{temp}: " + ", ".join(partes))
    return linhas


def _linhas_antena(raw: Any, agora: datetime) -> List[str]:
    ant = antena_publico(raw, agora)
    if not ant:
        return ["  ℹ️ Sem dados de saúde registrados."]

    linhas: List[str] = []
    if ant.get("falha_leitura"):
        linhas.append("  ⚠️ Falha na leitura do MikroTik.")
    linhas.append(
        f"  Total: {ant['total']} | Online: {ant['online']} | Offline: {ant['offline']} | "
        f"Sem registro: {ant['sem_registro']} | Erro: {ant['erro']}"
    )
    fora = [a["nome"] for a in ant.get("antenas") or [] if a.get("status") != "ONLINE"]
    if fora:
        resumo = ", ".join(fora[:5]) + (f" (+{len(fora) - 5})" if len(fora) > 5 else "")
        linhas.append(f"  ⚠️ Fora do ar: {resumo}")
    return linhas


def _linhas_defense(raw_alarme: Any, raw_telemetria: Any) -> List[str]:
    al = alarme_publico(raw_alarme, publico=False)
    linhas: List[str] = []
    if al:
        if al.get("falha_leitura"):
            linhas.append("  ⚠️ Falha na leitura das centrais de alarme.")
        t = al["totais"]
        conectadas = t["centrais"] - t["desconectadas"]
        partes = [
            f"{conectadas}/{t['centrais']} central(is) conectada(s)",
            f"{t['armadas']}/{t['particoes']} partição(ões) armada(s)",
        ]
        if t.get("desconectadas"):
            partes.append(f"{t['desconectadas']} desconectada(s)")
        if t.get("disparos"):
            partes.append(f"🚨 {t['disparos']} disparo(s)")
        linhas.append("  " + " | ".join(partes))
    if raw_telemetria and telemetria_equipamento_publica(raw_telemetria):
        linhas.extend(_linhas_nvr(raw_telemetria))
    return linhas or ["  ℹ️ Sem dados de saúde registrados."]


def _tem_saude_propria(nvr: NVR) -> bool:
    return any(
        getattr(nvr, campo, None)
        for campo in (
            "last_telemetry_status",
            "hikcentral_status",
            "pabx_status",
            "olt_status",
            "antena_status",
            "last_alarm_status",
        )
    )


def _linhas_equipamento(tipo: str, nome: str, result: Optional[dict], nvr: Optional[NVR], agora: datetime) -> List[str]:
    raw_tel = (result.get("telemetria") if isinstance(result, dict) else None) or (
        getattr(nvr, "last_telemetry_status", None) if nvr else None
    )
    if tipo == "NVR":
        return _linhas_nvr(raw_tel)
    if tipo == "HIKCENTRAL":
        return _linhas_hikcentral(getattr(nvr, "hikcentral_status", None) if nvr else None, agora)
    if tipo == "PABX":
        return _linhas_pabx(
            getattr(nvr, "pabx_status", None) if nvr else None,
            getattr(nvr, "config_extra", None) if nvr else None,
        )
    if tipo == "OLT":
        return _linhas_olt(getattr(nvr, "olt_status", None) if nvr else None, nome)
    if tipo == "ANTENA":
        return _linhas_antena(getattr(nvr, "antena_status", None) if nvr else None, agora)
    if tipo == "DEFENSE":
        return _linhas_defense(getattr(nvr, "last_alarm_status", None) if nvr else None, raw_tel)
    if raw_tel and telemetria_equipamento_publica(raw_tel):
        return _linhas_nvr(raw_tel)
    return ["  ℹ️ Sem telemetria de saúde própria."]


def montar_saude_email(db: Session, machine_id: Any, nvr_results: List[dict], numero: int) -> str:
    """Monta o texto da seção "Saúde dos Equipamentos" para a máquina e seus equipamentos."""
    agora = datetime.utcnow()
    mid = _parse_uuid(machine_id)
    machine: Optional[Machine] = None
    nvrs_ativos: List[NVR] = []

    if mid is not None:
        machine = db.query(Machine).filter(Machine.id == mid).first()
        nvrs_ativos = db.query(NVR).filter(NVR.machine_id == mid, NVR.active == True).all()  # noqa: E712

    por_nome = {n.name: n for n in nvrs_ativos if getattr(n, "name", None)}
    por_nome_lower = {n.name.lower(): n for n in nvrs_ativos if getattr(n, "name", None)}
    usados: set = set()

    itens: List[tuple] = []
    for r in nvr_results or []:
        if not isinstance(r, dict):
            continue
        nome = str(r.get("nome") or "?")
        nvr = por_nome.get(nome) or por_nome_lower.get(nome.lower())
        if nvr is not None and getattr(nvr, "id", None) is not None:
            usados.add(nvr.id)
        tipo = (str(r.get("tipo") or "").strip().upper()) or (
            str(getattr(nvr, "tipo", "") or "").strip().upper() if nvr else ""
        ) or "NVR"
        itens.append((nome, tipo, r, nvr))

    for nvr in nvrs_ativos:
        nid = getattr(nvr, "id", None)
        if nid in usados:
            continue
        if _tem_saude_propria(nvr):
            tipo = (str(getattr(nvr, "tipo", "") or "").strip().upper()) or "NVR"
            itens.append((nvr.name, tipo, None, nvr))

    blocos: List[str] = []
    srv_linhas = _linhas_servidor(machine)
    if srv_linhas:
        blocos.extend(srv_linhas)

    for nome, tipo, result, nvr in itens:
        rotulo = ROTULO_TIPO.get(tipo, tipo)
        detalhes = [_limpar_marcas(ln) for ln in _linhas_equipamento(tipo, nome, result, nvr, agora)]
        blocos.append(f"\n{_b(f'{nome} ({rotulo}):')}")
        blocos.extend(detalhes)

    if not blocos:
        blocos.append("\nℹ️ Nenhum dado de saúde registrado para esta máquina ou equipamentos.")

    return (
        f"\n{_b(f'{numero}. Saúde dos Equipamentos')}\n"
        f"{LINHA}"
        + "\n".join(blocos)
        + "\n"
    )
