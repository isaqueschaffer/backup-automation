"""Seções de um Cliente/Setor: grupos de objetos dos equipamentos dele (ONUs, câmeras, antenas, ramais, troncos,
centrais de alarme) com nome livre, para os dashboards mostrarem só aquela parte (componente "Seções"). Uma seção pode
juntar objetos de vários equipamentos e máquinas do mesmo Cliente (desde 28/12/2026; antes era por equipamento).

Só lê o que os equipamentos já reportam (last_recording_status, olt_status, antena_status, pabx_status,
last_alarm_status): não muda o backup nem a coleta. A seção guarda cada objeto como "<id do equipamento>/<chave>"
(`referencia`), com uma chave estável:
- câmera: "camera:<canal>" no NVR; "camera:n:<nome>" no DIGIFORT/DEFENSE (lá o canal muda com a ordem do export);
- ONU: "onu:<OLT>|<slot>/<pon>/<onu>";
- antena: "antena:<MAC>" (ou o nome, sem MAC);
- ramal "ramal:<número>", tronco "tronco:<peer>";
- central de alarme do Defense: "central:<id>" (ou o nome, sem id).
Objeto que sumiu do equipamento continua na seção e aparece como "sem dados". Objeto de equipamento desativado,
excluído ou de máquina que saiu do Cliente não aparece.
"""
import re
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import and_, or_
from sqlalchemy.orm import Session

from models import NVR, Machine, Secao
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
from services.dashboards.contexto import equipamentos_ativos, segundos_desde
from services.gravacao_camera import rotulo_sem_gravacao, sem_gravacao_prolongada

TIPOS_COM_CAMERAS = ("NVR", "DIGIFORT", "DEFENSE", "MIXED")
TIPOS_COM_SECOES = TIPOS_COM_CAMERAS + ("OLT", "ANTENA", "PABX")
LIMITE_OBJETOS_SECAO = 5000
LIMITE_SECOES_CLIENTE = 200
# Setting que marca a cópia das seções por equipamento para o Cliente/Setor (main._migrar_secoes_para_clientes)
SETTING_SECOES_POR_CLIENTE = "secoes_por_cliente"

ObjetoDaSecao = Tuple[Machine, NVR, str]  # máquina, equipamento e chave do objeto nele

ROTULO_TIPO = {
    "camera": "Câmeras", "onu": "ONUs", "antena": "Antenas", "ramal": "Ramais", "tronco": "Troncos",
    "central": "Centrais de alarme",
}


def referencia(equipamento_id, chave: str) -> str:
    """Como a seção guarda um objeto: o equipamento e a chave dele."""
    return f"{equipamento_id}/{chave}"


def equipamento_da_referencia(ref: str) -> str:
    return ref.split("/", 1)[0]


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
            estado, detalhe = rotulo_sem_gravacao(cam), None
            nivel = "critico" if sem_gravacao_prolongada(cam) else "atencao"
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
            detalhe = f"{o['posicao']}"
            if o["sinal_dbm"] is not None:
                detalhe += f" · {o['sinal_dbm']} dBm" + (" (na OLT)" if o["sinal_na_olt"] else "")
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


def objeto_sem_dados(chave: str) -> Dict[str, Any]:
    """Objeto que está na seção e o equipamento não reporta mais (só a chave sobrou)."""
    tipo = chave.split(":", 1)[0]
    return _objeto(chave, tipo if tipo in ROTULO_TIPO else "camera", _nome_da_chave(chave), "Sem dados", "neutro")


def secoes_das_maquinas(db: Session, maquinas: List[Machine]) -> List[Tuple[Secao, List[ObjetoDaSecao]]]:
    """Seções dos Clientes/Setores destas máquinas (e as das máquinas sem Cliente), com os objetos que estão nelas.
    Só entram objetos de equipamento ativo e de máquina que continua no Cliente da seção; a seção que tem objetos, mas
    nenhum nestas máquinas, fica de fora. Quem chama passa só as máquinas que o usuário (ou o dashboard) pode ver."""
    por_id = {str(e.id): (m, e) for m in maquinas for e in equipamentos_ativos(m)}
    nomes = {m.customer_id: m.customer.name for m in maquinas if m.customer is not None}
    contas_sem_cliente = {m.conta_id for m in maquinas if m.customer_id is None}
    consulta = db.query(Secao).filter(or_(
        Secao.customer_id.in_(list(nomes)),
        and_(Secao.customer_id.is_(None), Secao.conta_id.in_(list(contas_sem_cliente))),
    ))
    saida = []
    for s in consulta.order_by(Secao.ordem, Secao.nome).all():
        objetos = []
        for ref in s.objetos or []:
            equipamento_id, _, chave = ref.partition("/")
            m, e = por_id.get(equipamento_id, (None, None))
            if m is not None and m.customer_id == s.customer_id:
                objetos.append((m, e, chave))
        if objetos or not s.objetos:
            saida.append((s, objetos))
    saida.sort(key=lambda par: nomes.get(par[0].customer_id, "").lower())
    return saida


def mover_secoes_da_maquina(db: Session, maquina: Machine, novo_cliente_id) -> None:
    """Chamar ANTES de trocar a máquina de Cliente/Setor: as seções só com objetos dela vão junto. As que misturam
    máquinas ficam no Cliente e deixam de mostrar os objetos dela. Não commita."""
    ids = {str(e.id) for e in maquina.equipamentos}
    for s in db.query(Secao).filter(Secao.conta_id == maquina.conta_id, Secao.customer_id == maquina.customer_id):
        if s.objetos and all(equipamento_da_referencia(ref) in ids for ref in s.objetos):
            s.customer_id = novo_cliente_id


def montar_secao(secao: Secao, objetos: List[ObjetoDaSecao], agora, publico: bool, so_problemas: bool = False,
                 lidos: Optional[Dict[Any, Dict[str, Dict[str, Any]]]] = None) -> Dict[str, Any]:
    """Uma seção no componente "Seções": contagem por nível e por estado e a lista dos objetos (problemas primeiro).
    `so_problemas` deixa na lista só os em atenção ou com problema (a contagem continua de todos; `ocultos` diz
    quantos ficaram de fora). Seção só de ONUs traz `fora_do_ar` (as que não estão online, como conta a UNM2000).
    `lidos` guarda os objetos de cada equipamento entre uma seção e outra. No link público os objetos vão sem o link
    de detalhes."""
    lidos = {} if lidos is None else lidos
    itens = []
    origens: Dict[Any, Dict[str, str]] = {}
    for maquina, e, chave in objetos:
        if e.id not in lidos:
            lidos[e.id] = {o["chave"]: o for o in objetos_do_equipamento(e, agora)}
        o = lidos[e.id].get(chave) or objeto_sem_dados(chave)
        item = {k: o.get(k) for k in ("tipo", "nome", "grupo", "estado", "nivel", "detalhe", "destaque")}
        item["equipamento"] = e.name
        if not publico and o["link"]:
            item["link"] = {**o["link"], "maquina_id": str(maquina.id), "equipamento_id": str(e.id)}
        itens.append(item)
        origens.setdefault(e.id, {"equipamento": e.name, "maquina": maquina.name})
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
    # Só na seção que é toda de ONUs: numa mista, "fora do ar" ficaria menor que "Offline" (que conta câmeras também)
    so_onus = bool(itens) and all(i["tipo"] == "onu" for i in itens)
    fora_do_ar = sum(1 for i in itens if i["estado"] not in (*ESTADOS_ONU_NO_AR, "Sem dados")) if so_onus else None
    visiveis = [i for i in itens if i["nivel"] in ("critico", "atencao")] if so_problemas else itens
    return {
        "id": str(secao.id),
        "secao": secao.nome,
        "origens": list(origens.values()),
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
