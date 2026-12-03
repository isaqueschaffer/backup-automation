"""Status periódicos de ANTENA, OLT e DEFENSE (alarmes), filtrados para o dashboard e para as consultas das IAs.

Esses equipamentos guardam só o último status enviado pelo agente, numa coluna JSON. Cada função `*_publico` é a
lista branca do que pode sair para o cliente (vale o link público): nada de IP, MAC, serial, texto de erro ou
`config_extra`. O `nivel` de cada item ("critico" | "atencao" | "ok" | "neutro") define a cor no front.
"""
from datetime import datetime
from typing import Any, Dict, List, Optional

from services.datas import FORMATO_STATUS

from .contexto import iso, segundos_desde
from .telemetria import numero

ORDEM_NIVEL = {"critico": 0, "atencao": 1, "ok": 2, "neutro": 3}

# Antenas Wi-Fi
LIMIAR_ANTENA_CRITICA_S = 10 * 60   # igual a LIMIAR_ANTENA_OFFLINE_MIN da notificação
LIMITE_ANTENA_DADOS_MIN = 20        # igual a LIMIAR_ANTENA_SEM_DADOS_MIN (o agente envia a cada 3 min)
SITUACOES_ANTENA = ("ONLINE", "OFFLINE", "SEM_REGISTRO", "ERRO")

# OLTs e ONUs
LIMITE_OLT_DADOS_MIN = 15           # o agente envia a cada 5 min
LIMIAR_OLT_FORA_PCT = 5             # mais que isso de ONUs fora (offline + falha + sem energia) = vermelho
LIMIAR_LICENCA_ATENCAO_DIAS = 10    # igual a LIMIAR_LICENCA_DIAS da notificação
CHAVES_CONTAGEM_ONU = ("total", "online", "offline", "falha", "sem_energia", "sinal_ruim")
LIMITE_SINAL_BOM_DBM = -25.5        # iguais aos do agente (agent/src/olt/unm_telnet.py qualidade_sinal)
LIMITE_SINAL_CRITICO_DBM = -27.0
LIMITE_ONUS_POR_OLT = 2048          # lista por OLT; as com problema vêm primeiro, então o corte nunca as esconde
ESTADOS_ONU = ("ONLINE", "OFFLINE", "FALHA", "SEM_ENERGIA")

# Centrais de alarme (DEFENSE)
LIMITE_ALARME_DADOS_MIN = 20        # igual a LIMIAR_ALARME_SEM_DADOS_MIN (o agente envia a cada 5 min)


def _inteiro(v: Any) -> int:
    n = numero(v)
    return int(n) if n is not None else 0


def _texto(v: Any, limite: int) -> Optional[str]:
    """Texto com espaços normalizados e cortado no limite; vazio vira None."""
    if v is None:
        return None
    t = " ".join(str(v).split())
    return t[:limite] or None


def data_status(v: Any) -> Optional[datetime]:
    """Datas dos status são texto UTC naive ("2026-11-13T15:00:00"), REGRA-001; frações e fuso depois dos
    19 primeiros caracteres são ignorados."""
    if not v:
        return None
    try:
        return datetime.strptime(str(v)[:19], FORMATO_STATUS)
    except ValueError:
        return None


# ─── Antenas Wi-Fi (ANTENA) ─────────────────────────────────────────────
def antena_publico(raw: Any, agora: datetime) -> Optional[Dict[str, Any]]:
    """Contagem por situação e a lista das antenas (problemas primeiro)."""
    if not isinstance(raw, dict):
        return None
    contagem = {"online": 0, "offline": 0, "sem_registro": 0, "erro": 0}
    antenas = []
    for a in (raw.get("antenas") or [])[:200]:
        if not isinstance(a, dict):
            continue
        status = str(a.get("status") or "").upper()
        if status not in SITUACOES_ANTENA:
            status = "ERRO"
        contagem[status.lower()] += 1
        fora_s = None
        if status == "ONLINE":
            nivel = "ok"
        else:
            fora_s = segundos_desde(agora, data_status(a.get("offline_desde")))
            if status in ("OFFLINE", "ERRO") and fora_s is not None and fora_s > LIMIAR_ANTENA_CRITICA_S:
                nivel = "critico"
            else:
                nivel = "atencao"
        antenas.append({
            "nome": _texto(a.get("nome"), 120) or "Antena",
            "marca": _texto(a.get("marca"), 40),
            "status": status,
            "nivel": nivel,
            "ping_ms": numero(a.get("ping_ms")),
            "fora_segundos": fora_s,
            "ultimo_online": iso(data_status(a.get("ultimo_online"))),
        })
    antenas.sort(key=lambda x: (ORDEM_NIVEL[x["nivel"]], -(x["fora_segundos"] or 0), x["nome"].lower()))
    return {
        "falha_leitura": bool(raw.get("erro")),
        "total": len(antenas),
        **contagem,
        "antenas": antenas,
    }


# ─── OLTs e ONUs (OLT) ──────────────────────────────────────────────────
def _qualidade_sinal(dbm: Optional[float]) -> Optional[str]:
    if dbm is None:
        return None
    if dbm > LIMITE_SINAL_BOM_DBM:
        return "bom"
    if dbm > LIMITE_SINAL_CRITICO_DBM:
        return "atencao"
    return "ruim"


def _onus_publicas(raw: Any) -> tuple:
    """(qualidade, onus) de uma OLT. Só posição, nome, estado e sinal: sem serial, MAC, IP nem tipo.
    O sinal é o lido na OLT (UNM2000) ou na ONU (VSOL/Huawei), o mesmo que o agente usa para "sinal ruim"."""
    qualidade = {"bom": 0, "atencao": 0, "ruim": 0, "sem_leitura": 0}
    onus = []
    for o in raw if isinstance(raw, list) else []:
        if not isinstance(o, dict):
            continue
        estado = o.get("estado") if o.get("estado") in ESTADOS_ONU else "DESCONHECIDO"
        sinal = numero(o.get("sinal_olt_dbm"))
        if sinal is None:
            sinal = numero(o.get("sinal_onu_dbm"))
        q = _qualidade_sinal(sinal) if estado == "ONLINE" else None
        if estado == "ONLINE":
            qualidade[q or "sem_leitura"] += 1
        if estado in ("OFFLINE", "FALHA", "SEM_ENERGIA") or q == "ruim":
            nivel = "critico"
        elif estado == "DESCONHECIDO" or q == "atencao":
            nivel = "atencao"
        else:
            nivel = "ok"
        slot, pon, onu = _inteiro(o.get("slot")), _inteiro(o.get("pon")), _inteiro(o.get("onu"))
        onus.append({
            "posicao": f"{slot}/{pon}/{onu}",
            "slot": slot, "pon": pon, "onu": onu,
            "nome": _texto(o.get("nome"), 80),
            "estado": estado,
            "sinal_dbm": round(sinal, 2) if sinal is not None and estado == "ONLINE" else None,
            "qualidade": q,
            "nivel": nivel,
        })
    onus.sort(key=lambda x: (ORDEM_NIVEL[x["nivel"]], x["slot"], x["pon"], x["onu"]))
    return qualidade, onus


def _contagem_onus(raw: Any) -> Dict[str, int]:
    raw = raw if isinstance(raw, dict) else {}
    return {k: _inteiro(raw.get(k)) for k in CHAVES_CONTAGEM_ONU}


def olt_publico(raw: Any, nome_padrao: str, onus: str = "nenhuma") -> List[Dict[str, Any]]:
    """Uma entrada por OLT: contagens, qualidade do sinal e, conforme `onus` ("nenhuma", "problema" ou
    "todas"), a lista de ONUs com posição, nome, estado e sinal (nunca serial, MAC nem IP)."""
    if not isinstance(raw, dict):
        return []
    olts = []
    for o in (raw.get("olts") or [])[:32]:
        if not isinstance(o, dict):
            continue
        falha = bool(o.get("erro"))
        totais = _contagem_onus(o.get("totais"))
        fora = totais["offline"] + totais["falha"] + totais["sem_energia"]
        pct = round(fora * 100 / totais["total"], 1) if totais["total"] else 0.0
        pons = []
        for p in o.get("por_pon") or []:
            if not isinstance(p, dict):
                continue
            c = _contagem_onus(p)
            if c["offline"] + c["falha"] + c["sem_energia"] + c["sinal_ruim"] == 0:
                continue
            pons.append({"slot": _inteiro(p.get("slot")), "pon": _inteiro(p.get("pon")), **c})
        pons.sort(key=lambda p: (-(p["offline"] + p["falha"] + p["sem_energia"]), -p["sinal_ruim"], p["slot"], p["pon"]))
        qualidade, lista = _onus_publicas(o.get("onus"))
        if onus == "problema":
            lista = [x for x in lista if x["nivel"] != "ok"]
        elif onus != "todas":
            lista = []
        if falha or pct > LIMIAR_OLT_FORA_PCT:
            nivel = "critico"
        elif fora or totais["sinal_ruim"]:
            nivel = "atencao"
        else:
            nivel = "ok"
        olts.append({
            "nome": _texto(o.get("nome"), 120) or nome_padrao,
            "fabricante": _texto(o.get("fabricante"), 30),
            "modelo": _texto(o.get("modelo"), 60),
            "falha_leitura": falha,
            "temperatura": numero(o.get("temperatura")),
            "totais": totais,
            "percentual_fora": pct,
            "pons": pons[:64],
            "pons_com_problema": len(pons),
            "qualidade": qualidade,
            "onus": lista[:LIMITE_ONUS_POR_OLT],
            "onus_total_lista": len(lista),
            "nivel": nivel,
        })
    olts.sort(key=lambda x: (ORDEM_NIVEL[x["nivel"]], x["nome"].lower()))
    return olts


# ─── Centrais de alarme (DEFENSE) ───────────────────────────────────────
def alarme_publico(raw: Any, publico: bool) -> Optional[Dict[str, Any]]:
    """Centrais e partições. No link público não sai se a partição está armada (diria quando o local está
    desprotegido): só disparo e desconexão."""
    if not isinstance(raw, dict):
        return None
    centrais = []
    totais = {"centrais": 0, "desconectadas": 0, "disparos": 0, "particoes": 0, "armadas": 0}
    for c in (raw.get("alarmes") or [])[:50]:
        if not isinstance(c, dict):
            continue
        conectada = c.get("status") == 1
        particoes = []
        disparos = 0
        for p in (c.get("particoes") or [])[:32]:
            if not isinstance(p, dict):
                continue
            disparada = bool(p.get("disparada"))
            armada = bool(p.get("armada"))
            disparos += disparada
            totais["particoes"] += 1
            totais["armadas"] += armada
            item = {"nome": _texto(p.get("nome"), 80) or "Partição", "disparada": disparada}
            if not publico:
                item["armada"] = armada
            particoes.append(item)
        particoes.sort(key=lambda p: (not p["disparada"], p["nome"].lower()))
        totais["centrais"] += 1
        totais["desconectadas"] += not conectada
        totais["disparos"] += disparos
        centrais.append({
            "nome": _texto(c.get("nome"), 120) or "Central de alarme",
            "modelo": _texto(c.get("modelo"), 40),
            "conectada": conectada,
            "disparos": disparos,
            "nivel": "critico" if disparos else "atencao" if not conectada else "ok",
            "particoes": particoes,
        })
    centrais.sort(key=lambda x: (ORDEM_NIVEL[x["nivel"]], x["nome"].lower()))
    incendio = [
        {"nome": _texto(i.get("nome"), 120) or "Central de incêndio", "modelo": _texto(i.get("modelo"), 40)}
        for i in (raw.get("incendio") or [])[:50]
        if isinstance(i, dict)
    ]
    if publico:
        totais.pop("armadas")
    return {"falha_leitura": bool(raw.get("erro")), "totais": totais, "centrais": centrais, "incendio": incendio}
