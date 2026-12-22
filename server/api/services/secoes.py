"""Seções de um equipamento: grupos de objetos dele (ONUs, câmeras, antenas, ramais, troncos, centrais de alarme)
com nome livre, para os dashboards mostrarem só aquela parte (componente "Seção").

Só lê o que o equipamento já reporta (last_recording_status, olt_status, antena_status, pabx_status,
last_alarm_status): não muda o backup nem a coleta. Cada objeto tem uma chave estável, gravada na seção:
- câmera: "camera:<canal>" no NVR; "camera:n:<nome>" no DIGIFORT/DEFENSE (lá o canal muda com a ordem do export);
- ONU: "onu:<OLT>|<slot>/<pon>/<onu>";
- antena: "antena:<MAC>" (ou o nome, sem MAC);
- ramal "ramal:<número>", tronco "tronco:<peer>";
- central de alarme do Defense: "central:<id>" (ou o nome, sem id).
Objeto que sumiu do equipamento continua na seção e aparece como "sem dados".
"""
import re
from typing import Any, Dict, List, Optional

from services import pabx as servico_pabx
from services.camera_offline import segundos_offline
from services.dashboards.status_equipamentos import (
    LIMIAR_ANTENA_CRITICA_S,
    ORDEM_NIVEL,
    _linha_pabx,
    _onus_publicas,
    _texto,
    data_status,
)
from services.dashboards.contexto import segundos_desde

TIPOS_COM_CAMERAS = ("NVR", "DIGIFORT", "DEFENSE", "MIXED")
TIPOS_COM_SECOES = TIPOS_COM_CAMERAS + ("OLT", "ANTENA", "PABX")
LIMITE_OBJETOS_SECAO = 2000
LIMITE_SECOES_EQUIPAMENTO = 200

ROTULO_TIPO = {
    "camera": "Câmeras", "onu": "ONUs", "antena": "Antenas", "ramal": "Ramais", "tronco": "Troncos",
    "central": "Centrais de alarme",
}


def _norm(texto: Any) -> str:
    return re.sub(r"[^a-z0-9]", "", str(texto or "").lower())


def _objeto(chave: str, tipo: str, nome: str, estado: str, nivel: str, grupo: Optional[str] = None,
            detalhe: Optional[str] = None, link: Optional[dict] = None,
            destaque: Optional[str] = None) -> Dict[str, Any]:
    """`destaque` = "sinal": ONU online com sinal crítico. Conta como problema, mas a tela usa outra cor (roxo) e a
    lista põe esses objetos depois dos fora do ar, para não confundir os dois."""
    return {"chave": chave, "tipo": tipo, "nome": nome, "grupo": grupo or ROTULO_TIPO[tipo], "estado": estado,
            "nivel": nivel, "detalhe": detalhe, "link": link or {}, "destaque": destaque}


def _cameras(e, agora) -> List[Dict[str, Any]]:
    raw = e.last_recording_status
    vms = (e.tipo or "").upper() in ("DIGIFORT", "DEFENSE")
    saida, vistas = [], set()
    for cam in raw if isinstance(raw, list) else []:
        if not isinstance(cam, dict):
            continue
        nome = _texto(cam.get("nome"), 120) or "Câmera"
        try:
            canal = int(cam.get("canal"))
        except (TypeError, ValueError):
            canal = None
        if vms or canal is None:
            chave = f"camera:n:{_norm(nome)}"
        else:
            chave = f"camera:{canal}"
        if chave in vistas:
            continue
        vistas.add(chave)
        online = (cam.get("status_comunicacao") or ("ONLINE" if cam.get("online") else "OFFLINE")) == "ONLINE"
        sem_gravacao = cam.get("status_gravacao") == "SEM_GRAVACAO"
        if not online:
            estado, nivel = "Offline", "critico"
            seg, _ = segundos_offline(cam, agora)
            detalhe = None if seg is None else f"há {_duracao(seg)}"
        elif sem_gravacao:
            estado, nivel, detalhe = "Sem gravação", "atencao", None
        else:
            estado, nivel, detalhe = "Online", "ok", None
        link = {"abrir": "galeria", "camera": nome}
        if canal is not None:
            link["canal"] = canal
        saida.append(_objeto(chave, "camera", nome, estado, nivel, detalhe=detalhe, link=link))
    return saida


ROTULO_ESTADO_ONU = {"ONLINE": "Online", "OFFLINE": "Offline", "FALHA": "Fibra desconectada", "SEM_ENERGIA": "Sem energia",
                     "DESCONHECIDO": "Desconhecido"}


ROTULO_SINAL_CRITICO = "Sinal crítico"
# ONU no ar (com qualquer sinal): o resto conta como "fora do ar"
ESTADOS_ONU_NO_AR = ("Online", "Sinal em atenção", ROTULO_SINAL_CRITICO)


def _onus(e) -> List[Dict[str, Any]]:
    raw = e.olt_status if isinstance(e.olt_status, dict) else {}
    saida = []
    for olt in (raw.get("olts") or [])[:32]:
        if not isinstance(olt, dict):
            continue
        nome_olt = _texto(olt.get("nome"), 120) or e.name
        _, onus = _onus_publicas(olt.get("onus"))
        for o in onus:
            nome = o["nome"] or f"ONU {o['posicao']}"
            detalhe = f"{o['posicao']}" + (f" · {o['sinal_dbm']} dBm" if o["sinal_dbm"] is not None else "")
            estado, destaque = ROTULO_ESTADO_ONU.get(o["estado"], o["estado"]), None
            # Online, mas com o sinal fora do limite: não é "Online" na contagem nem vermelho como as fora do ar
            if o["estado"] == "ONLINE" and o.get("qualidade") == "ruim":
                estado, destaque = ROTULO_SINAL_CRITICO, "sinal"
            elif o["estado"] == "ONLINE" and o.get("qualidade") == "atencao":
                estado = "Sinal em atenção"
            saida.append(_objeto(
                f"onu:{nome_olt}|{o['posicao']}", "onu", nome, estado,
                o["nivel"], grupo=f"OLT {nome_olt}", detalhe=detalhe,
                link={"abrir": "onus", "olt": nome_olt, "busca": o["nome"] or f"{o['slot']}/{o['pon']}"},
                destaque=destaque,
            ))
    return saida


ROTULO_ESTADO_ANTENA = {"ONLINE": "Online", "OFFLINE": "Offline", "SEM_REGISTRO": "Sem registro", "ERRO": "Erro"}


def _antenas(e, agora) -> List[Dict[str, Any]]:
    raw = e.antena_status if isinstance(e.antena_status, dict) else {}
    saida, vistas = [], set()
    for a in (raw.get("antenas") or [])[:500]:
        if not isinstance(a, dict):
            continue
        nome = _texto(a.get("nome"), 120) or "Antena"
        chave = f"antena:{str(a.get('mac') or '').upper() or _norm(nome)}"
        if chave in vistas:
            continue
        vistas.add(chave)
        status = str(a.get("status") or "").upper()
        status = status if status in ROTULO_ESTADO_ANTENA else "ERRO"
        detalhe = None
        if status == "ONLINE":
            nivel = "ok"
            if a.get("ping_ms") is not None:
                detalhe = f"ping {a.get('ping_ms')} ms"
        else:
            fora = segundos_desde(agora, data_status(a.get("offline_desde")))
            nivel = "critico" if status in ("OFFLINE", "ERRO") and fora is not None and fora > LIMIAR_ANTENA_CRITICA_S else "atencao"
            detalhe = None if fora is None else f"há {_duracao(fora)}"
        saida.append(_objeto(chave, "antena", nome, ROTULO_ESTADO_ANTENA[status], nivel, detalhe=detalhe,
                             link={"abrir": "antenas", "busca": _texto(a.get("nome"), 120) or a.get("mac") or nome}))
    return saida


def _pabx(e, agora) -> List[Dict[str, Any]]:
    raw = e.pabx_status if isinstance(e.pabx_status, dict) else {}
    ignorados = servico_pabx.sem_aviso(e.config_extra)
    troncos_brutos = [t for t in (raw.get("troncos") or [])[:200] if isinstance(t, dict)]
    como_tronco = {str(t.get("peer")) for t in troncos_brutos if t.get("ramal")}
    saida = []
    for r in (raw.get("ramais") or [])[:1000]:
        if not isinstance(r, dict) or str(r.get("numero")) in como_tronco:
            continue
        numero = _texto(r.get("numero"), 10) or ""
        linha = _linha_pabx(r, "numero", "ramal", ignorados, agora)
        nome = f"{numero} · {linha['nome']}" if linha["nome"] not in ("?", numero) else numero or "?"
        saida.append(_objeto(f"ramal:{numero}", "ramal", nome, "Online" if linha["online"] else "Offline",
                             linha["nivel"], link={"abrir": "pabx", "busca": numero}))
    for t in troncos_brutos:
        if t.get("desativado"):
            continue
        linha = _linha_pabx(t, "peer", "tronco", ignorados, agora)
        saida.append(_objeto(f"tronco:{t.get('peer')}", "tronco", linha["nome"],
                             "Online" if linha["online"] else "Offline", linha["nivel"],
                             link={"abrir": "pabx", "busca": linha["nome"]}))
    return saida


def _centrais(e) -> List[Dict[str, Any]]:
    """Centrais de alarme do Defense: conectada, desconectada ou em disparo. Nunca se está armada (isso diria
    quando o local está desprotegido, e o componente também vai ao link público)."""
    raw = e.last_alarm_status if isinstance(e.last_alarm_status, dict) else {}
    saida = []
    for c in (raw.get("alarmes") or [])[:50]:
        if not isinstance(c, dict):
            continue
        nome = _texto(c.get("nome"), 120) or "Central de alarme"
        disparos = sum(1 for p in (c.get("particoes") or []) if isinstance(p, dict) and p.get("disparada"))
        if disparos:
            estado, nivel = "Em disparo", "critico"
        elif c.get("status") != 1:
            estado, nivel = "Desconectada", "atencao"
        else:
            estado, nivel = "Conectada", "ok"
        ident = c.get("id") if c.get("id") is not None else _norm(nome)
        saida.append(_objeto(f"central:{ident}", "central", nome, estado, nivel,
                             link={"abrir": "alarmes", "busca": nome}))
    return saida


def _duracao(segundos: int) -> str:
    if segundos < 3600:
        return f"{max(1, segundos // 60)} min"
    if segundos < 86400:
        return f"{segundos // 3600} h"
    return f"{segundos // 86400} d"


def objetos_do_equipamento(e, agora) -> List[Dict[str, Any]]:
    """Objetos que o equipamento reporta hoje, com o estado de cada um. Lista vazia para tipo sem objetos."""
    tipo = (e.tipo or "NVR").upper()
    objetos: List[Dict[str, Any]] = []
    if tipo in TIPOS_COM_CAMERAS:
        objetos += _cameras(e, agora)
    if tipo == "DEFENSE":
        objetos += _centrais(e)
    if tipo == "OLT":
        objetos += _onus(e)
    if tipo == "ANTENA":
        objetos += _antenas(e, agora)
    if tipo == "PABX":
        objetos += _pabx(e, agora)
    return objetos


def montar_secao(secao, e, maquina, agora, publico: bool, so_problemas: bool = False) -> Dict[str, Any]:
    """Dados do componente "Seção": contagem por nível e por estado e a lista dos objetos dela (problemas primeiro).
    `so_problemas` deixa na lista só os em atenção ou com problema (a contagem continua de todos; `ocultos` diz
    quantos ficaram de fora). Seção de ONUs traz `fora_do_ar` (tudo o que não está online, como conta a UNM2000).
    No link público os objetos vão sem o link de detalhes."""
    por_chave = {o["chave"]: o for o in objetos_do_equipamento(e, agora)}
    itens = []
    for chave in secao.objetos or []:
        o = por_chave.get(chave)
        if o is None:
            tipo = chave.split(":", 1)[0]
            o = _objeto(chave, tipo if tipo in ROTULO_TIPO else "camera", _nome_da_chave(chave), "Sem dados", "neutro")
        item = {k: o.get(k) for k in ("tipo", "nome", "grupo", "estado", "nivel", "detalhe", "destaque")}
        if not publico and o["link"]:
            item["link"] = {**o["link"], "maquina_id": str(maquina.id), "equipamento_id": str(e.id)}
        itens.append(item)
    contagem = {"total": len(itens), "ok": 0, "atencao": 0, "critico": 0, "sem_dados": 0}
    for i in itens:
        contagem["sem_dados" if i["nivel"] == "neutro" else i["nivel"]] += 1
    # Problemas primeiro; entre os críticos, os fora do ar antes dos que só têm o sinal crítico
    itens.sort(key=lambda x: (ORDEM_NIVEL.get(x["nivel"], 9) if x["nivel"] != "neutro" else 2.5,
                              1 if x.get("destaque") else 0, x["nome"].lower()))
    # Quantos de cada estado ("Online", "Offline", "Sem energia"...), o mais grave primeiro
    estados: Dict[str, Dict[str, Any]] = {}
    for i in itens:
        atual = estados.setdefault(i["estado"], {"estado": i["estado"], "nivel": i["nivel"], "total": 0,
                                                 "destaque": i.get("destaque")})
        atual["total"] += 1
        if ORDEM_NIVEL.get(i["nivel"], 9) < ORDEM_NIVEL.get(atual["nivel"], 9):
            atual["nivel"] = i["nivel"]
    por_estado = sorted(estados.values(), key=lambda x: (
        ORDEM_NIVEL.get(x["nivel"], 9) if x["nivel"] != "neutro" else 2.5, 1 if x.get("destaque") else 0,
        -x["total"], x["estado"]))
    onus = [i for i in itens if i["tipo"] == "onu"]
    fora_do_ar = sum(1 for i in onus if i["estado"] not in (*ESTADOS_ONU_NO_AR, "Sem dados")) if onus else None
    visiveis = [i for i in itens if i["nivel"] in ("critico", "atencao")] if so_problemas else itens
    return {
        "secao": secao.nome,
        "equipamento": e.name,
        "equipamento_tipo": (e.tipo or "NVR").upper(),
        "maquina": maquina.name,
        **contagem,
        "por_estado": por_estado,
        "fora_do_ar": fora_do_ar,
        "so_problemas": so_problemas,
        "ocultos": len(itens) - len(visiveis),
        "objetos": visiveis,
    }


def _nome_da_chave(chave: str) -> str:
    """Nome possível para um objeto que sumiu do equipamento (só a chave sobrou)."""
    tipo, _, resto = chave.partition(":")
    if tipo == "camera" and resto.isdigit():
        return f"Canal {resto}"
    if resto.startswith("n:"):
        resto = resto[2:]
    return resto.split("|")[-1] or chave
