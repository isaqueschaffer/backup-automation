"""Status periódicos de ANTENA, OLT, PABX, DEFENSE (alarmes) e HIKCENTRAL, filtrados para o dashboard e para as consultas das IAs.

Esses equipamentos guardam só o último status enviado pelo agente, numa coluna JSON. Cada função `*_publico` é a
lista branca do que pode sair para o cliente (vale o link público): nada de IP, MAC, serial, texto de erro ou
`config_extra`. O `nivel` de cada item ("critico" | "atencao" | "ok" | "neutro") define a cor no front.
"""
import re
from collections import Counter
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
SINAL_MINIMO_DBM = -40.0            # ONU sem medida manda 0,0 ou -40,0 (o piso do sensor): não é sinal
LIMITE_ONUS_POR_OLT = 2048          # lista por OLT; as com problema vêm primeiro, então o corte nunca as esconde
ESTADOS_ONU = ("ONLINE", "OFFLINE", "FALHA", "SEM_ENERGIA")

# PABX (Issabel)
LIMIAR_PABX_CRITICO_S = 10 * 60      # igual a LIMIAR_PABX_RAMAL_MIN da notificação
LIMITE_PABX_DADOS_MIN = 20           # igual a LIMIAR_PABX_SEM_DADOS_MIN (o agente envia a cada 3 min)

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


def _dbm_valido(v: Any) -> Optional[float]:
    dbm = numero(v)
    return dbm if dbm is not None and SINAL_MINIMO_DBM < dbm < 0 else None


def _sinal_da_onu(onu: Dict[str, Any]) -> tuple:
    """(dBm, na_olt): o sinal que chega NA ONU. Só quando ela não informou um valor válido (ex.: OLT FiberHome com
    firmware V105R004) sai o que a OLT recebe dela, com na_olt=True para a tela dizer que é outra medida."""
    dbm = _dbm_valido(onu.get("sinal_onu_dbm"))
    if dbm is not None:
        return dbm, False
    dbm = _dbm_valido(onu.get("sinal_olt_dbm"))
    return dbm, dbm is not None


def _onus_publicas(raw: Any) -> tuple:
    """(qualidade, onus) de uma OLT. Só posição, nome, estado e sinal: sem serial, MAC, IP nem tipo.
    O sinal e a qualidade são os medidos na ONU (`_sinal_da_onu`). O "sinal ruim" do agente (avisos, e-mail de saúde e
    consultas) usa, nas FiberHome, o medido na OLT: os dois podem divergir."""
    qualidade = {"bom": 0, "atencao": 0, "ruim": 0, "sem_leitura": 0}
    onus = []
    for o in raw if isinstance(raw, list) else []:
        if not isinstance(o, dict):
            continue
        estado = o.get("estado") if o.get("estado") in ESTADOS_ONU else "DESCONHECIDO"
        sinal, na_olt = _sinal_da_onu(o) if estado == "ONLINE" else (None, False)
        q = _qualidade_sinal(sinal)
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
            "sinal_dbm": round(sinal, 2) if sinal is not None else None,
            "sinal_na_olt": na_olt,
            "qualidade": q,
            "nivel": nivel,
        })
    onus.sort(key=lambda x: (ORDEM_NIVEL[x["nivel"]], x["slot"], x["pon"], x["onu"]))
    return qualidade, onus


def _contagem_onus(raw: Any) -> Dict[str, int]:
    raw = raw if isinstance(raw, dict) else {}
    return {k: _inteiro(raw.get(k)) for k in CHAVES_CONTAGEM_ONU}


def olt_publico(raw: Any, nome_padrao: str, onus: str = "nenhuma", ruim_pela_onu: bool = False) -> List[Dict[str, Any]]:
    """Uma entrada por OLT: contagens, qualidade do sinal e, conforme `onus` ("nenhuma", "problema" ou
    "todas"), a lista de ONUs com posição, nome, estado e sinal (nunca serial, MAC nem IP).
    `ruim_pela_onu`: conta o "sinal ruim" (total e por PON) pelo sinal medido na ONU, o mesmo da lista (dashboard);
    sem ele vale a contagem do agente (e-mail de saúde e consultas, iguais aos avisos)."""
    if not isinstance(raw, dict):
        return []
    olts = []
    for o in (raw.get("olts") or [])[:32]:
        if not isinstance(o, dict):
            continue
        falha = bool(o.get("erro"))
        qualidade, lista = _onus_publicas(o.get("onus"))
        totais = _contagem_onus(o.get("totais"))
        # Sem a lista de ONUs não há de onde contar: fica a contagem do agente
        recontar = ruim_pela_onu and bool(lista)
        ruins_por_pon = Counter((x["slot"], x["pon"]) for x in lista if x["qualidade"] == "ruim")
        if recontar:
            totais["sinal_ruim"] = qualidade["ruim"]
        fora = totais["offline"] + totais["falha"] + totais["sem_energia"]
        pct = round(fora * 100 / totais["total"], 1) if totais["total"] else 0.0
        pons = []
        for p in o.get("por_pon") or []:
            if not isinstance(p, dict):
                continue
            c = _contagem_onus(p)
            if recontar:
                c["sinal_ruim"] = ruins_por_pon[(_inteiro(p.get("slot")), _inteiro(p.get("pon")))]
            if c["offline"] + c["falha"] + c["sem_energia"] + c["sinal_ruim"] == 0:
                continue
            pons.append({"slot": _inteiro(p.get("slot")), "pon": _inteiro(p.get("pon")), **c})
        pons.sort(key=lambda p: (-(p["offline"] + p["falha"] + p["sem_energia"]), -p["sinal_ruim"], p["slot"], p["pon"]))
        sinal_na_olt = sum(x["sinal_na_olt"] for x in lista)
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
            "onus_sinal_na_olt": sinal_na_olt,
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


# ─── HikCentral (HIKCENTRAL com leitura pela API do web client) ─────────
LIMITE_HIKCENTRAL_DADOS_MIN = 20      # o agente envia a cada 5 min
LIMIAR_ALARME_RECENTE_H = 24
LIMIAR_CANAIS_LIVRES = 5
LIMIAR_SUPORTE_DIAS = 60
LIMIAR_GRAVACAO_PCT = 99
# backup mais velho que isto, conforme a frequência agendada no HikCentral, deixou de rodar
PRAZO_BACKUP_DIAS = {"diario": 2, "semanal": 9, "mensal": 33}
_IP = re.compile(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])")


def _opcional(v: Any) -> Optional[int]:
    n = numero(v)
    return int(n) if n is not None else None


def _logico(v: Any) -> Optional[bool]:
    return v if isinstance(v, bool) else None


def _lista(v: Any, limite: int) -> List[Dict[str, Any]]:
    return [x for x in v if isinstance(x, dict)][:limite] if isinstance(v, list) else []


def hikcentral_publico(raw: Any, publico: bool, agora: datetime) -> Optional[Dict[str, Any]]:
    """Leitura do HikCentral com os problemas classificados. No link público saem só alarmes e saúde: sem backup,
    licença, versão, textos de erro, IPs (nem os que vêm dentro de nomes, como "D1_192.168.0.5")."""
    if not isinstance(raw, dict):
        return None

    def nome(v: Any, limite: int = 120) -> Optional[str]:
        texto = _texto(v, limite)
        return _IP.sub("•", texto) if texto and publico else texto

    problemas: List[Dict[str, str]] = []

    def problema(nivel: str, area: str, texto: str) -> None:
        problemas.append({"nivel": nivel, "area": area, "texto": texto})

    erro = _texto(raw.get("erro"), 500)
    saida: Dict[str, Any] = {"falha_leitura": bool(erro)}
    if erro:
        problema("atencao", "leitura", "Não foi possível ler o HikCentral")

    gravadores = []
    for g in _lista(raw.get("gravadores"), 100):
        online = bool(g.get("online"))
        anomalos = [n for n in (_opcional(x) for x in (g.get("discos_anomalos") or [])[:64]) if n is not None]
        discos_ok, hora_ok = _logico(g.get("discos_ok")), _logico(g.get("hora_ok"))
        rotulo = nome(g.get("nome")) or "Gravador"
        item = {
            "nome": rotulo, "online": online, "hora_ok": hora_ok, "discos_ok": discos_ok,
            "discos_total": _opcional(g.get("discos_total")), "discos_anomalos": anomalos,
            "uso_disco": _opcional(g.get("uso_disco")),
            "nivel": "critico" if not online or discos_ok is False or anomalos
                     else "atencao" if hora_ok is False else "ok",
        }
        if not publico:
            item["ip"] = _texto(g.get("ip"), 60)
        gravadores.append(item)
        if not online:
            problema("critico", "saude", f"Gravador {rotulo} offline")
        if anomalos:
            problema("critico", "saude", f"{rotulo}: disco anômalo na posição {', '.join(map(str, anomalos[:12]))}")
        elif discos_ok is False:
            problema("critico", "saude", f"{rotulo}: exceção de disco")
        if hora_ok is False:
            problema("atencao", "saude", f"{rotulo}: sincronização de hora com exceção")
    gravadores.sort(key=lambda x: (ORDEM_NIVEL[x["nivel"]], x["nome"].lower()))
    saida["gravadores"] = gravadores

    cameras = raw.get("cameras")
    if isinstance(cameras, dict):
        offline = _inteiro(cameras.get("offline"))
        saida["cameras"] = {
            "total": _inteiro(cameras.get("total")), "offline": offline,
            "lista_offline": [{"nome": nome(c.get("nome")) or "Câmera", "gravador": nome(c.get("gravador"))}
                              for c in _lista(cameras.get("lista_offline"), 100)],
        }
        if offline:
            problema("atencao", "saude", f"{offline} câmera(s) offline")
    else:
        saida["cameras"] = None

    entradas = raw.get("entradas_alarme")
    if isinstance(entradas, dict):
        ruins = _inteiro(entradas.get("total_excecao"))
        saida["entradas_alarme"] = {"total": _inteiro(entradas.get("total")), "total_excecao": ruins}
        if not publico:
            saida["entradas_alarme"]["com_excecao"] = [
                {"nome": nome(c.get("nome")) or "Entrada", "gravador": nome(c.get("gravador"))}
                for c in _lista(entradas.get("com_excecao"), 100)]
        if ruins:
            problema("atencao", "saude", f"{ruins} entrada(s) de alarme com exceção")
    else:
        saida["entradas_alarme"] = None

    alarmes = raw.get("alarmes")
    if isinstance(alarmes, dict):
        recentes, ultimas_24h = [], 0
        for a in _lista(alarmes.get("recentes"), 40):
            inicio = data_status(a.get("inicio_em"))
            confirmado = bool(a.get("confirmado"))
            idade = segundos_desde(agora, inicio)
            ultimas_24h += bool(not confirmado and idade is not None and idade <= LIMIAR_ALARME_RECENTE_H * 3600)
            recentes.append({"nome": nome(a.get("nome")) or "Alarme", "tipo": nome(a.get("tipo"), 80),
                             "gravador": nome(a.get("gravador")), "inicio_em": iso(inicio), "confirmado": confirmado})
        saida["alarmes"] = {
            "dias": _inteiro(alarmes.get("dias")), "total": _inteiro(alarmes.get("total")),
            "sem_confirmar": _inteiro(alarmes.get("sem_confirmar")), "sem_confirmar_24h": ultimas_24h,
            "limitado": bool(alarmes.get("limitado")),
            "por_nome": [{"nome": nome(a.get("nome")) or "Alarme", "total": _inteiro(a.get("total")),
                          "sem_confirmar": _inteiro(a.get("sem_confirmar")),
                          "ultimo_em": iso(data_status(a.get("ultimo_em")))}
                         for a in _lista(alarmes.get("por_nome"), 30)],
            "recentes": recentes,
        }
        if ultimas_24h:
            problema("atencao", "alarmes", f"{ultimas_24h} alarme(s) sem confirmação nas últimas 24 h")
    else:
        saida["alarmes"] = None

    servidor = raw.get("servidor")
    saida["servidor"] = ({k: _opcional(servidor.get(k)) for k in ("cpu", "memoria", "disco")}
                         if isinstance(servidor, dict) else None)

    disponibilidade = raw.get("disponibilidade")
    if isinstance(disponibilidade, dict):
        dias = [{"dia": _texto(d.get("dia"), 10), "taxa": numero(d.get("taxa"))}
                for d in _lista(disponibilidade.get("gravacao"), 31)]
        saida["disponibilidade"] = {
            "dias": _inteiro(disponibilidade.get("dias")),
            "cameras": [{"nome": nome(c.get("nome")) or "Câmera", "gravador": nome(c.get("gravador")),
                         "segundos_offline": _inteiro(c.get("segundos_offline")), "quedas": _inteiro(c.get("quedas"))}
                        for c in _lista(disponibilidade.get("cameras"), 20)],
            "gravacao": dias,
        }
        if dias and dias[-1]["taxa"] is not None and dias[-1]["taxa"] < LIMIAR_GRAVACAO_PCT:
            problema("atencao", "disponibilidade", f"Integridade da gravação em {dias[-1]['taxa']:.0f}% no último dia fechado")
    else:
        saida["disponibilidade"] = None

    if not publico:
        saida["erro"] = erro
        saida["versao"] = _texto(raw.get("versao"), 40)
        saida["avisos"] = [a for a in (_texto(x, 300) for x in (raw.get("avisos") or [])[:20]) if a]
        saida["backup"] = _hik_backup(raw.get("backup"), agora, problema)
        saida["licenca"] = _hik_licenca(raw.get("licenca"), agora, problema)

    problemas.sort(key=lambda p: ORDEM_NIVEL[p["nivel"]])
    saida["problemas"] = problemas
    saida["nivel"] = problemas[0]["nivel"] if problemas else "ok"
    return saida


def _hik_backup(raw: Any, agora: datetime, problema) -> Optional[Dict[str, Any]]:
    if not isinstance(raw, dict):
        return None
    frequencia = raw.get("frequencia") if raw.get("frequencia") in PRAZO_BACKUP_DIAS else None
    ultimo = data_status(raw.get("ultimo_em"))
    falhou = _logico(raw.get("falhou"))
    idade = segundos_desde(agora, ultimo)
    if falhou:
        problema("critico", "backup", "O último backup do próprio HikCentral falhou")
    if frequencia and (idade is None or idade > PRAZO_BACKUP_DIAS[frequencia] * 86400):
        problema("atencao", "backup", "O backup do HikCentral está atrasado em relação à agenda dele")
    if frequencia == "mensal":
        problema("atencao", "backup", "O backup do HikCentral é mensal: só há cópia nova uma vez por mês")
    return {"frequencia": frequencia, "hora": _texto(raw.get("hora"), 8), "dia": _opcional(raw.get("dia")),
            "mantidos": _opcional(raw.get("mantidos")), "pasta": _texto(raw.get("pasta"), 300),
            "ultimo_em": iso(ultimo), "falhou": falhou}


def _hik_licenca(raw: Any, agora: datetime, problema) -> Optional[Dict[str, Any]]:
    if not isinstance(raw, dict):
        return None
    usados, total = _opcional(raw.get("canais_usados")), _opcional(raw.get("canais_total"))
    if usados is not None and total and total - usados < LIMIAR_CANAIS_LIVRES:
        problema("atencao", "backup", f"Licença com {max(total - usados, 0)} canal(is) de câmera livre(s) ({usados} de {total})")
    datas = {}
    for chave, rotulo in (("validade", "A licença"), ("suporte_ate", "O suporte de software")):
        texto = _texto(raw.get(chave), 10)
        datas[chave] = texto
        try:
            dias = (datetime.strptime(texto or "", "%Y-%m-%d") - agora).days
        except ValueError:
            continue
        if dias < 0:
            problema("atencao", "backup", f"{rotulo} do HikCentral venceu")
        elif dias <= LIMIAR_SUPORTE_DIAS:
            problema("atencao", "backup", f"{rotulo} do HikCentral vence em {dias} dia(s)")
    return {"canais_usados": usados, "canais_total": total, **datas}


# ─── PABX (Issabel) ─────────────────────────────────────────────────────
_TELEFONE = re.compile(r"\+?\d[\d .()-]{6,}\d")


def _sem_telefone(v: Any, limite: int) -> Optional[str]:
    """Texto cortado e sem sequências com cara de telefone (nome de ramal ou tronco pode trazer o número da linha)."""
    t = _texto(v, limite)
    return _TELEFONE.sub("•••", t) if t else None


def _linha_pabx(item: dict, chave: str, prefixo: str, ignorados: set, agora: datetime) -> Dict[str, Any]:
    ident = str(item.get(chave) or "")
    fora = item.get("status") == "OFFLINE"
    fora_s = segundos_desde(agora, data_status(item.get("offline_desde"))) if fora else None
    if not fora:
        nivel = "ok"
    elif f"{prefixo}:{ident}" in ignorados:
        nivel = "neutro"
    else:
        nivel = "critico" if fora_s is not None and fora_s > LIMIAR_PABX_CRITICO_S else "atencao"
    return {"nome": _sem_telefone(item.get("nome"), 80) or _sem_telefone(ident, 40) or "?",
            "online": not fora, "fora_segundos": fora_s, "nivel": nivel}


def pabx_publico(raw: Any, ignorados: set, agora: datetime) -> Optional[Dict[str, Any]]:
    """Ramais (número e nome), troncos e filas de um PABX, problemas primeiro. Ficam de fora IP, aparelho, saúde do
    servidor, endereço do provedor e telefones. `ignorados` = itens sem aviso: offline aparece sem cor de alerta."""
    if not isinstance(raw, dict):
        return None
    brutos_troncos = [t for t in (raw.get("troncos") or [])[:200] if isinstance(t, dict)]
    como_tronco = {str(t.get("peer")) for t in brutos_troncos if t.get("ramal")}
    ramais = []
    for r in (raw.get("ramais") or [])[:1000]:
        if isinstance(r, dict) and str(r.get("numero")) not in como_tronco:
            ramais.append({**_linha_pabx(r, "numero", "ramal", ignorados, agora), "numero": _texto(r.get("numero"), 10) or ""})
    troncos = [_linha_pabx(t, "peer", "tronco", ignorados, agora) for t in brutos_troncos if not t.get("desativado")]
    filas = [{"numero": _sem_telefone(f.get("numero"), 20) or "?", "esperando": _inteiro(f.get("esperando")),
              "atendidas": _inteiro(f.get("atendidas")), "abandonadas": _inteiro(f.get("abandonadas"))}
             for f in (raw.get("filas") or [])[:100] if isinstance(f, dict)]
    ramais.sort(key=lambda x: (ORDEM_NIVEL[x["nivel"]], x["numero"]))
    troncos.sort(key=lambda x: (ORDEM_NIVEL[x["nivel"]], x["nome"].lower()))
    return {
        "ramais_total": len(ramais), "ramais_online": sum(r["online"] for r in ramais),
        "troncos_total": len(troncos), "troncos_online": sum(t["online"] for t in troncos),
        "registros_fora": sum(1 for r in (raw.get("registros") or []) if isinstance(r, dict) and r.get("ok") is not True),
        "telefonia_parada": (raw.get("asterisk") or {}).get("ativo") is False,
        "falha_leitura": bool(raw.get("erro")),
        "ramais": ramais, "troncos": troncos, "filas": filas,
    }
