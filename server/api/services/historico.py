"""Gravação do histórico: medições somadas por intervalo (`HistoricoLeitura`) e períodos fora do normal
(`HistoricoEvento`). Antes disso cada leitura do agente apagava a anterior. Consulta em services/historico_consulta.py.

Toda gravação passa por `com_seguranca`: uma falha aqui desfaz só o histórico e nunca derruba o ping, o relatório
de backup ou o status enviado pelo agente. Datas em UTC naive (REGRA-001)."""
import logging
import re
from datetime import datetime, timedelta
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple
from uuid import UUID

from sqlalchemy.orm import Session

from models import NVR, HistoricoEvento, HistoricoLeitura, Machine, Setting
from services.agenda import ONLINE_LIMITE_S, inicio_do_dia_brasilia_utc
from services.camera_offline import chave_camera, comunicacao_camera
from services.datas import FORMATO_STATUS, para_utc_naive
from services.datas import ler_data_status as _data
from services.discos_gravador import STATUS_SEM_DISCO

logger = logging.getLogger("trilan.historico")

RESOLUCOES = ("5MIN", "HORA", "DIA")
DIAS_DETALHE = 90        # leituras de 5 em 5 min
DIAS_HORA = 730          # resumo por hora; o resumo por dia e os eventos ficam para sempre
FALHA_SERVIDOR_S = 300   # sem sinal do próprio servidor por mais que isso = o sistema ficou fora do ar
CHAVE_INICIO = "historico_inicio"
CHAVE_SINAL = "historico_sinal_servidor"
FORMATO_DATA = FORMATO_STATUS

_DISCO_GRAVADOR_OK = {"OK", "REPOUSO", "UP", "NORMAL", "ONLINE", "HEALTHY", "GOOD", *STATUS_SEM_DISCO}
_DISCO_GRAVADOR_INCERTO = {"", "DESCONHECIDO", "UNKNOWN"}
_ONU_FORA = ("OFFLINE", "SEM_ENERGIA", "FALHA")


# ─── Base ───────────────────────────────────────────────────────────────
def com_seguranca(db: Session, descricao: str, funcao: Callable[[], None]) -> None:
    """Roda a gravação do histórico num SAVEPOINT; quem chama continua e commita o que é dele."""
    try:
        with db.begin_nested():
            funcao()
    except Exception:
        logger.exception("Falha ao gravar o histórico (%s)", descricao)


def balde(em: datetime, resolucao: str) -> datetime:
    """Início do intervalo que contém `em` (o DIA é o de Brasília)."""
    if resolucao == "DIA":
        return inicio_do_dia_brasilia_utc(em)
    if resolucao == "HORA":
        return em.replace(minute=0, second=0, microsecond=0)
    return em.replace(minute=em.minute - em.minute % 5, second=0, microsecond=0)


def numero(valor: Any) -> Optional[float]:
    if isinstance(valor, bool) or not isinstance(valor, (int, float)):
        return None
    return float(valor) if valor == valor and abs(valor) != float("inf") else None


def acumular(metricas: Optional[dict], valores: Dict[str, float]) -> dict:
    """Devolve um dicionário NOVO (o SQLAlchemy só percebe a mudança do JSON assim) com os valores somados."""
    saida = dict(metricas or {})
    for chave, valor in valores.items():
        atual = saida.get(chave)
        if atual:
            soma, n, minimo, maximo = atual
            saida[chave] = [round(soma + valor, 3), n + 1, min(minimo, valor), max(maximo, valor)]
        else:
            saida[chave] = [valor, 1, valor, valor]
    return saida


def gravar_leitura(db: Session, machine_id: UUID, categoria: str, valores: Dict[str, Any], agora: datetime,
                   equipamento_id: Optional[UUID] = None, alvo: str = "", rotulo: Optional[str] = None,
                   resolucoes: Iterable[str] = RESOLUCOES) -> None:
    """Soma a leitura no intervalo de cada resolução. Valores que não são número são ignorados."""
    limpos = {k: n for k, v in valores.items() if (n := numero(v)) is not None}
    if not limpos:
        return
    alvo = (alvo or (str(equipamento_id) if equipamento_id else ""))[:220]
    for resolucao in resolucoes:
        em = balde(agora, resolucao)
        linha = db.query(HistoricoLeitura).filter(
            HistoricoLeitura.machine_id == machine_id, HistoricoLeitura.categoria == categoria,
            HistoricoLeitura.alvo == alvo, HistoricoLeitura.resolucao == resolucao, HistoricoLeitura.em == em,
        ).first()
        if linha is None:
            linha = HistoricoLeitura(machine_id=machine_id, categoria=categoria, alvo=alvo, resolucao=resolucao, em=em,
                                     equipamento_id=equipamento_id, metricas={})
            db.add(linha)
        linha.metricas = acumular(linha.metricas, limpos)
        if rotulo:
            linha.rotulo = rotulo[:255]
    db.flush()


Estado = Tuple[str, Optional[str], Optional[str]]  # (nome do item, estado: "OK" | problema | None=incerto, detalhe)


def sincronizar_estados(db: Session, machine_id: UUID, categoria: str, leituras: Dict[str, Estado], agora: datetime,
                        equipamento: Optional[NVR] = None, prefixos_completos: Optional[List[str]] = None,
                        inicios: Optional[Dict[str, datetime]] = None) -> None:
    """Abre, mantém ou fecha os períodos de problema de uma categoria, item por item.

    - estado "OK" fecha o que estiver aberto; um problema abre (ou mantém, se for o mesmo); None não muda nada.
    - Item que sumiu da leitura fecha o que tinha aberto, mas só dentro do que foi lido por inteiro:
      `prefixos_completos` None = a leitura é completa; lista = só os itens com esses prefixos."""
    equipamento_id = equipamento.id if equipamento is not None else None
    consulta = db.query(HistoricoEvento).filter(
        HistoricoEvento.machine_id == machine_id, HistoricoEvento.categoria == categoria,
        HistoricoEvento.fim.is_(None))
    consulta = consulta.filter(HistoricoEvento.equipamento_id == equipamento_id if equipamento_id
                               else HistoricoEvento.equipamento_id.is_(None))
    abertos: Dict[str, List[HistoricoEvento]] = {}
    for evento in consulta.all():
        abertos.setdefault(evento.item, []).append(evento)

    vistos = set()
    for item_bruto, (nome, estado, detalhe) in leituras.items():
        item = str(item_bruto)[:200]
        vistos.add(item)
        if estado is None:
            continue
        mantido = False
        for evento in abertos.get(item, []):
            if estado != "OK" and evento.estado == estado and not mantido:
                mantido = True
                evento.item_nome = (nome or "")[:255]
                if detalhe:
                    evento.detalhe = detalhe[:500]
            else:
                evento.fim = max(agora, evento.inicio)
        if estado != "OK" and not mantido:
            inicio = (inicios or {}).get(item_bruto) if item not in abertos else None
            db.add(HistoricoEvento(
                machine_id=machine_id, equipamento_id=equipamento_id,
                equipamento_nome=equipamento.name[:255] if equipamento is not None else None,
                categoria=categoria, item=item, item_nome=(nome or "")[:255], estado=estado[:30],
                detalhe=(detalhe or "")[:500] or None, inicio=min(inicio or agora, agora)))

    for item, eventos in abertos.items():
        if item in vistos:
            continue
        if prefixos_completos is None or any(item.startswith(p) for p in prefixos_completos):
            for evento in eventos:
                evento.fim = max(agora, evento.inicio)
    db.flush()


def _falha_de_leitura(db: Session, nvr: NVR, erro: Optional[str], agora: datetime) -> None:
    """Período em que o agente não conseguiu ler o equipamento (OLT, antena, alarmes, PABX)."""
    estado = ("Equipamento", "SEM_LEITURA" if erro else "OK", erro)
    sincronizar_estados(db, nvr.machine_id, "LEITURA", {"": estado}, agora, equipamento=nvr)


# ─── Agente e saúde do servidor (ping) ──────────────────────────────────
def _rotulo_disco(disco: dict) -> str:
    serie = str(disco.get("serial") or "").strip()
    return f"{str(disco.get('modelo') or 'Disco').strip()[:60]}{f' ·{serie[-4:]}' if serie else ''}"


def metricas_do_servidor(telemetria: Optional[dict]) -> Dict[str, float]:
    """Números da telemetria do ping que vão para o gráfico. `ping` conta as leituras do intervalo."""
    t = telemetria if isinstance(telemetria, dict) else {}
    saida: Dict[str, Any] = {"ping": 1, "cpu": t.get("cpu_percent"), "ram": t.get("ram_percent"),
                             "ram_gb": t.get("ram_used_gb"), "gpu": t.get("gpu_percent"),
                             "gpu_temp": t.get("gpu_temperature")}
    redes = [n for n in t.get("networks") or [] if isinstance(n, dict) and not re.search(
        r"vEthernet|VMware|VirtualBox|Hyper-V|Loopback|isatap|Teredo|Bluetooth|TAP-|WireGuard|Npcap|ZeroTier|Tailscale|Docker|WSL",
        str(n.get("name") or ""), re.IGNORECASE)]
    if redes:
        saida["rede_envio"] = round(sum(numero(n.get("mbps_sent")) or 0 for n in redes), 3)
        saida["rede_recebido"] = round(sum(numero(n.get("mbps_recv")) or 0 for n in redes), 3)
    for d in (t.get("disks") or [])[:40]:
        if not isinstance(d, dict):
            continue
        nome = str(d.get("device") or d.get("mountpoint") or "").rstrip("\\")[:60]
        if nome:
            saida[f"disco:{nome}"] = d.get("percent")
            saida[f"livre:{nome}"] = d.get("free_gb")
    fisicos = t.get("discos_fisicos")
    if isinstance(fisicos, dict):
        for d in (fisicos.get("discos") or [])[:60]:
            if not isinstance(d, dict):
                continue
            rotulo = _rotulo_disco(d)
            saida[f"temp:{rotulo}"] = d.get("temperatura")
            saida[f"vida:{rotulo}"] = d.get("vida_restante")
            saida[f"crc:{rotulo}"] = d.get("erros_crc") or None   # só quando há erro: cabo/controladora
            ruins = [n for c in ("setores_realocados", "setores_pendentes", "setores_incorrigiveis")
                     if (n := numero(d.get(c))) is not None]
            if ruins:
                saida[f"setores:{rotulo}"] = sum(ruins)
    return {k: n for k, v in saida.items() if (n := numero(v)) is not None}


def registrar_ping(db: Session, machine: Machine, visto_antes: Optional[datetime], telemetria: Optional[dict],
                   agora: datetime) -> None:
    """A cada ping: fecha a queda do agente (se o intervalo passou do limite) e soma a saúde do servidor."""
    visto_antes = para_utc_naive(visto_antes)
    if visto_antes and (agora - visto_antes).total_seconds() > ONLINE_LIMITE_S:
        db.add(HistoricoEvento(machine_id=machine.id, categoria="AGENTE", item="", item_nome=machine.name[:255],
                               estado="OFFLINE", inicio=visto_antes, fim=agora))
    gravar_leitura(db, machine.id, "SERVIDOR", metricas_do_servidor(telemetria), agora)

    fisicos = telemetria.get("discos_fisicos") if isinstance(telemetria, dict) else None
    if isinstance(fisicos, dict) and fisicos.get("disponivel"):
        estados: Dict[str, Estado] = {}
        for d in fisicos.get("discos") or []:
            if not isinstance(d, dict):
                continue
            estado = {"ok": "OK", "warn": "ATENCAO", "err": "CRITICO"}.get(d.get("nivel"))
            motivos = "; ".join(m for m in d.get("motivos") or [] if isinstance(m, str))
            estados[str(d.get("serial") or d.get("modelo") or "disco")] = (_rotulo_disco(d), estado, motivos or None)
        sincronizar_estados(db, machine.id, "DISCO", estados, agora)


# ─── Câmeras e gravadores ───────────────────────────────────────────────
def registrar_cameras(db: Session, nvr: NVR, lista: Any, agora: datetime, gravacao_verificada: bool) -> None:
    """Comunicação (e, no relatório de backup, gravação) das câmeras de um equipamento, a partir da lista já
    atualizada de `NVR.last_recording_status`."""
    if not isinstance(lista, list) or not lista:
        return
    vms = (nvr.tipo or "NVR").upper() in ("DIGIFORT", "DEFENSE")
    comunicacao: Dict[str, Estado] = {}
    gravacao: Dict[str, Estado] = {}
    inicios: Dict[str, datetime] = {}
    total = online = offline = sem_gravacao = 0
    for cam in lista:
        if not isinstance(cam, dict):
            continue
        chave = chave_camera(cam, vms)
        if chave is None:
            continue
        chave = str(chave)
        nome = str(cam.get("nome") or f"Canal {cam.get('canal')}")
        com = comunicacao_camera(cam)
        total += 1
        estado = com if com in ("ONLINE", "OFFLINE") else None
        detalhe = None
        if estado == "OFFLINE":
            offline += 1
            desde = _data(cam.get("offline_desde"))
            if desde:
                inicios[chave] = desde
            if cam.get("offline_desde_aprox"):
                detalhe = "início aproximado"
        elif estado == "ONLINE":
            online += 1
        comunicacao[chave] = (nome, "OK" if estado == "ONLINE" else estado, detalhe)

        grav = cam.get("status_gravacao")
        if estado == "ONLINE" and grav == "SEM_GRAVACAO":
            sem_gravacao += 1
        incerto = estado != "ONLINE" or grav not in ("SEM_GRAVACAO", "COM_GRAVACAO")
        gravacao[chave] = (nome, None if incerto else ("OK" if grav == "COM_GRAVACAO" else "SEM_GRAVACAO"), None)

    sincronizar_estados(db, nvr.machine_id, "CAMERA", comunicacao, agora, equipamento=nvr, inicios=inicios)
    if gravacao_verificada:
        sincronizar_estados(db, nvr.machine_id, "GRAVACAO", gravacao, agora, equipamento=nvr)
    if online or offline:  # leitura sem nenhuma câmera verificada não vira um ponto "tudo zero" no gráfico
        valores = {"total": total, "online": online, "offline": offline}
        if gravacao_verificada:
            valores["sem_gravacao"] = sem_gravacao
        gravar_leitura(db, nvr.machine_id, "CAMERAS", valores, agora, equipamento_id=nvr.id, rotulo=nvr.name)


def _setores_ruins(d: Dict[str, Any]) -> Optional[float]:
    """Setores ruins do HD do gravador (realocados+pendentes+incorrigíveis); None se o firmware não informou nenhum
    (agente antigo/Intelbras: a série nem é criada, em vez de gravar zero)."""
    presentes = [n for k in ("setores_realocados", "setores_pendentes", "setores_incorrigiveis")
                 if (n := numero(d.get(k))) is not None]
    return sum(presentes) if presentes else None


def registrar_gravador(db: Session, nvr: NVR, telemetria: Any, agora: datetime) -> None:
    """CPU, RAM e HDs do gravador (vêm no relatório de backup)."""
    if not isinstance(telemetria, dict):
        return
    valores: Dict[str, Any] = {"cpu": telemetria.get("cpu_percent"), "ram": telemetria.get("ram_percent")}
    estados: Dict[str, Estado] = {}
    for i, d in enumerate(telemetria.get("disks") or [], start=1):
        if not isinstance(d, dict):
            continue
        nome = str(d.get("device") or f"HD {i}")[:60]
        valores[f"disco:{nome}"] = d.get("percent")
        valores[f"temp:{nome}"] = d.get("temperature_c")
        valores[f"setores:{nome}"] = _setores_ruins(d)
        valores[f"crc:{nome}"] = d.get("erros_crc")
        situacao = str(d.get("status") or "").upper()
        estado = "OK" if situacao in _DISCO_GRAVADOR_OK else (None if situacao in _DISCO_GRAVADOR_INCERTO else situacao)
        estados[nome] = (nome, estado, None)
    gravar_leitura(db, nvr.machine_id, "GRAVADOR", valores, agora, equipamento_id=nvr.id, rotulo=nvr.name)
    if estados:
        sincronizar_estados(db, nvr.machine_id, "HD", estados, agora, equipamento=nvr)


# ─── OLT e ONUs ─────────────────────────────────────────────────────────
def _chave_onu(onu: dict) -> str:
    return str(onu.get("indice") or "/".join(str(onu.get(c)) for c in ("slot", "pon", "onu")))


def nome_da_olt(olt: dict, nvr: NVR) -> str:
    return str(olt.get("nome") or olt.get("ip") or nvr.name)[:80]


def item_da_onu(nome_olt: str, onu: dict) -> str:
    """Chave da ONU nos eventos (`HistoricoEvento.item`); nas leituras por dia o `alvo` é "<equipamento>|<chave>"."""
    return f"{nome_olt}|{_chave_onu(onu)}"[:180]


def item_da_central(central: dict) -> str:
    return str(central.get("id") if central.get("id") is not None else central.get("nome") or "")


def item_da_particao(item_central: str, particao: dict) -> str:
    return f"{item_central}:{particao.get('id') if particao.get('id') is not None else particao.get('nome')}"


def _sinal(onu: dict) -> Optional[float]:
    for campo in ("sinal_olt_dbm", "sinal_onu_dbm"):
        if (valor := numero(onu.get(campo))) is not None:
            return valor
    return None


# O agente 1.1.82 lê as OLTs de 30 s em 30 s: o sinal de cada ONU (uma linha por ONU por dia) só é somado a cada
# INTERVALO_SOMA_ONUS, como antes, para não multiplicar por 10 as gravações de milhares de linhas.
INTERVALO_SOMA_ONUS = timedelta(minutes=5)
_ultima_soma_onus: Dict[str, datetime] = {}


def _somar_onus_do_dia(db: Session, nvr: NVR, leituras: Dict[str, Tuple[str, Dict[str, float]]],
                       agora: datetime) -> None:
    """Sinal de cada ONU, só no resumo por dia (5 em 5 min de milhares de ONUs não caberia no banco)."""
    if not leituras:
        return
    anterior = _ultima_soma_onus.get(str(nvr.id))
    if anterior is not None and anterior <= agora < anterior + INTERVALO_SOMA_ONUS:
        return
    _ultima_soma_onus[str(nvr.id)] = agora
    em = balde(agora, "DIA")
    existentes = {l.alvo: l for l in db.query(HistoricoLeitura).filter(
        HistoricoLeitura.machine_id == nvr.machine_id, HistoricoLeitura.categoria == "ONU",
        HistoricoLeitura.equipamento_id == nvr.id, HistoricoLeitura.resolucao == "DIA", HistoricoLeitura.em == em).all()}
    for alvo, (rotulo, valores) in leituras.items():
        linha = existentes.get(alvo)
        if linha is None:
            linha = HistoricoLeitura(machine_id=nvr.machine_id, categoria="ONU", alvo=alvo, equipamento_id=nvr.id,
                                     resolucao="DIA", em=em, metricas={})
            db.add(linha)
        linha.metricas = acumular(linha.metricas, valores)
        linha.rotulo = rotulo[:255]
    db.flush()


def registrar_olt(db: Session, nvr: NVR, olts: Any, agora: datetime) -> None:
    """Leitura periódica das OLTs de um equipamento: totais por OLT, quedas e sinal ruim de cada ONU."""
    estados: Dict[str, Estado] = {}
    sinais: Dict[str, Estado] = {}
    do_dia: Dict[str, Tuple[str, Dict[str, float]]] = {}
    completos: List[str] = []
    erros: List[str] = []
    for olt in olts or []:
        if not isinstance(olt, dict):
            continue
        nome_olt = nome_da_olt(olt, nvr)
        if olt.get("erro"):
            erros.append(f"{nome_olt}: {olt['erro']}")
            continue
        onus = [o for o in olt.get("onus") or [] if isinstance(o, dict)]
        if not onus:
            continue
        prefixo = f"{nome_olt}|"
        completos.append(prefixo)
        totais = {"total": len(onus), "online": 0, "fora": 0, "sem_energia": 0, "fibra": 0, "offline": 0,
                  "sinal_ruim": 0}
        for onu in onus:
            chave = item_da_onu(nome_olt, onu)
            nome = str(onu.get("nome") or onu.get("serial") or _chave_onu(onu))
            estado = onu.get("estado")
            dbm = _sinal(onu)
            ruim = estado == "ONLINE" and onu.get("qualidade") == "RUIM"
            if estado == "ONLINE":
                totais["online"] += 1
            elif estado in _ONU_FORA:
                totais["fora"] += 1
                totais[{"SEM_ENERGIA": "sem_energia", "FALHA": "fibra", "OFFLINE": "offline"}[estado]] += 1
            totais["sinal_ruim"] += 1 if ruim else 0
            estados[chave] = (nome, "OK" if estado == "ONLINE" else (estado if estado in _ONU_FORA else None), None)
            detalhe = f"{dbm:.1f} dBm".replace(".", ",") if dbm is not None else None
            sinais[chave] = (nome, ("RUIM" if ruim else "OK") if estado == "ONLINE" else None, detalhe)
            if estado == "ONLINE" and dbm is not None:
                do_dia[f"{nvr.id}|{chave}"] = (nome, {"sinal": dbm})
        gravar_leitura(db, nvr.machine_id, "OLT", totais, agora, equipamento_id=nvr.id,
                       alvo=f"{nvr.id}|{nome_olt}", rotulo=nome_olt)
    sincronizar_estados(db, nvr.machine_id, "ONU", estados, agora, equipamento=nvr, prefixos_completos=completos)
    sincronizar_estados(db, nvr.machine_id, "SINAL", sinais, agora, equipamento=nvr, prefixos_completos=completos)
    _somar_onus_do_dia(db, nvr, do_dia, agora)
    _falha_de_leitura(db, nvr, "; ".join(erros) or None, agora)


# ─── Antenas e centrais de alarme ───────────────────────────────────────
def registrar_antenas(db: Session, nvr: NVR, status: Any, agora: datetime) -> None:
    """Antenas lidas pelo MikroTik: quantas online, ping de cada uma e os períodos fora do ar."""
    status = status if isinstance(status, dict) else {}
    erro = status.get("erro")
    _falha_de_leitura(db, nvr, erro, agora)
    if erro:
        return
    estados: Dict[str, Estado] = {}
    inicios: Dict[str, datetime] = {}
    valores: Dict[str, Any] = {"total": 0, "online": 0, "offline": 0}
    for a in status.get("antenas") or []:
        if not isinstance(a, dict) or not a.get("mac"):
            continue
        mac = str(a["mac"])
        nome = str(a.get("nome") or mac)
        situacao = a.get("status")
        valores["total"] += 1
        if situacao == "ONLINE":
            valores["online"] += 1
            valores[f"ping:{nome[:60]}"] = a.get("ping_ms")
        elif situacao in ("OFFLINE", "SEM_REGISTRO"):
            valores["offline"] += 1
            desde = _data(a.get("offline_desde"))
            if desde:
                inicios[mac] = desde
        estados[mac] = (nome, "OK" if situacao == "ONLINE" else
                        (situacao if situacao in ("OFFLINE", "SEM_REGISTRO") else None), None)
    sincronizar_estados(db, nvr.machine_id, "ANTENA", estados, agora, equipamento=nvr, inicios=inicios)
    if valores["total"]:
        gravar_leitura(db, nvr.machine_id, "ANTENA", valores, agora, equipamento_id=nvr.id, rotulo=nvr.name)


def registrar_pabx(db: Session, nvr: NVR, status: Any, agora: datetime) -> None:
    """PABX: ramais e troncos online/fora, chamadas, disco e memória, e os períodos fora de cada um."""
    status = status if isinstance(status, dict) else {}
    erro = status.get("erro")
    _falha_de_leitura(db, nvr, erro, agora)
    if erro:
        return
    asterisk = status.get("asterisk") or {}
    ativo = asterisk.get("ativo") is not False
    sincronizar_estados(db, nvr.machine_id, "PABX", {"asterisk": ("Telefonia (Asterisk)", "OK" if ativo else "PARADO", None)},
                        agora, equipamento=nvr)
    saude = status.get("saude") or {}
    valores: Dict[str, Any] = {"disco": saude.get("disco_pct"), "memoria": saude.get("memoria_pct")}
    if ativo:
        for categoria, chave_lista, chave, prefixo in (("RAMAL", "ramais", "numero", "ramais"),
                                                       ("TRONCO", "troncos", "peer", "troncos")):
            estados: Dict[str, Estado] = {}
            inicios: Dict[str, datetime] = {}
            itens = [i for i in status.get(chave_lista) or [] if isinstance(i, dict) and i.get(chave)
                     and not i.get("desativado")]
            fora = 0
            for item in itens:
                ident = str(item[chave])
                nome = str(item.get("nome") or ident)
                caiu = item.get("status") == "OFFLINE"
                fora += caiu
                estados[ident] = (nome if nome == ident else f"{ident} {nome}", "OFFLINE" if caiu else "OK", None)
                if caiu and (desde := _data(item.get("offline_desde"))):
                    inicios[ident] = desde
            sincronizar_estados(db, nvr.machine_id, categoria, estados, agora, equipamento=nvr, inicios=inicios)
            if itens:
                valores[f"{prefixo}_online"], valores[f"{prefixo}_fora"] = len(itens) - fora, fora
        valores["chamadas"] = asterisk.get("chamadas")
        filas = [f for f in status.get("filas") or [] if isinstance(f, dict)]
        if filas:
            valores["na_fila"] = sum(numero(f.get("esperando")) or 0 for f in filas)
    gravar_leitura(db, nvr.machine_id, "PABX", valores, agora, equipamento_id=nvr.id, rotulo=nvr.name)


def registrar_alarmes(db: Session, nvr: NVR, status: Any, agora: datetime) -> None:
    """Centrais de alarme de um DEFENSE: comunicação, partições desarmadas e disparos."""
    status = status if isinstance(status, dict) else {}
    erro = status.get("erro")
    _falha_de_leitura(db, nvr, erro, agora)
    if erro:
        return
    centrais: Dict[str, Estado] = {}
    armadas: Dict[str, Estado] = {}
    disparos: Dict[str, Estado] = {}
    valores = {"centrais": 0, "conectadas": 0, "particoes": 0, "armadas": 0, "disparadas": 0}
    for central in status.get("alarmes") or []:
        if not isinstance(central, dict):
            continue
        cid = item_da_central(central)
        nome = str(central.get("nome") or "Central sem nome")
        conectada = central.get("status") == 1
        valores["centrais"] += 1
        valores["conectadas"] += 1 if conectada else 0
        centrais[cid] = (nome, "OK" if conectada else "DESCONECTADA", None)
        for p in central.get("particoes") or []:
            if not isinstance(p, dict):
                continue
            chave = item_da_particao(cid, p)
            rotulo = f"{nome} / {p.get('nome') or 'Partição'}"
            valores["particoes"] += 1
            valores["armadas"] += 1 if p.get("armada") else 0
            valores["disparadas"] += 1 if p.get("disparada") else 0
            # Central desconectada: o estado das partições que ela informa não vale
            armadas[chave] = (rotulo, ("OK" if p.get("armada") else "DESARMADA") if conectada else None, None)
            disparos[chave] = (rotulo, ("DISPARADA" if p.get("disparada") else "OK") if conectada else None, None)
    sincronizar_estados(db, nvr.machine_id, "CENTRAL", centrais, agora, equipamento=nvr)
    sincronizar_estados(db, nvr.machine_id, "PARTICAO", armadas, agora, equipamento=nvr)
    sincronizar_estados(db, nvr.machine_id, "DISPARO", disparos, agora, equipamento=nvr)
    if valores["centrais"]:
        gravar_leitura(db, nvr.machine_id, "ALARME", valores, agora, equipamento_id=nvr.id, rotulo=nvr.name)


# ─── Sinal do próprio servidor e limpeza (tarefa de fundo em main.py) ───
def inicio_da_gravacao(db: Session) -> Optional[datetime]:
    linha = db.get(Setting, CHAVE_INICIO)
    return _data(linha.value) if linha else None


def marcar_sinal_servidor(db: Session, agora: datetime) -> None:
    """Grava que a API está de pé. Um buraco grande vira um período "sistema fora do ar", que não conta como queda
    dos agentes no histórico (eles não tinham para quem avisar). Faz commit."""
    texto = agora.strftime(FORMATO_DATA)
    if db.get(Setting, CHAVE_INICIO) is None:
        db.add(Setting(key=CHAVE_INICIO, value=texto))
    sinal = db.get(Setting, CHAVE_SINAL)
    if sinal is None:
        db.add(Setting(key=CHAVE_SINAL, value=texto))
    else:
        anterior = _data(sinal.value)
        if anterior and (agora - anterior).total_seconds() > FALHA_SERVIDOR_S:
            db.add(HistoricoEvento(machine_id=None, categoria="SISTEMA", item="", item_nome="Servidor Trilan",
                                   estado="FORA_DO_AR", inicio=anterior, fim=agora))
        sinal.value = texto
    db.commit()


def manutencao(db: Session, agora: datetime) -> Dict[str, int]:
    """Apaga o detalhe vencido (5 min: 90 dias; hora: 2 anos) e fecha períodos abertos de equipamento que foi
    removido ou pausado. Os resumos por dia e os eventos ficam para sempre. Faz commit."""
    apagadas = 0
    for resolucao, dias in (("5MIN", DIAS_DETALHE), ("HORA", DIAS_HORA)):
        apagadas += db.query(HistoricoLeitura).filter(
            HistoricoLeitura.resolucao == resolucao, HistoricoLeitura.em < agora - timedelta(days=dias),
        ).delete(synchronize_session=False)
    ativos = {i for (i,) in db.query(NVR.id).filter(NVR.active == True).all()}  # noqa: E712
    fechados = 0
    for evento in db.query(HistoricoEvento).filter(
            HistoricoEvento.fim.is_(None), HistoricoEvento.equipamento_id.isnot(None)).all():
        if evento.equipamento_id not in ativos:
            evento.fim = max(agora, evento.inicio)
            fechados += 1
    db.commit()
    return {"leituras_apagadas": apagadas, "eventos_fechados": fechados}
