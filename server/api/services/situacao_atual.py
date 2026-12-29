"""Situação atual dos equipamentos: quantos itens estão com problema agora e há quanto tempo. É o começo dos três PDFs
(relatório de período, relatório geral do Cliente/Setor e PDF do equipamento), antes de qualquer histórico.

O estado vem da última leitura guardada no equipamento (nada é pedido ao agente). O "desde quando" vem de onde houver:
- câmera, antena, ramal e tronco: `offline_desde`, da própria leitura;
- ONU, HD, central e partição: o período ainda aberto no histórico (`HistoricoEvento` sem `fim`);
- sinal óptico: os dias seguidos com a média ruim (`HistoricoLeitura` por dia da ONU);
- câmera sem gravar: o mapa de 15 dias do agente.
Sem registro de quando começou, o tempo sai vazio; se já estava assim na primeira leitura, sai como "mais de".

Somente leitura. O escopo (conta e máquinas liberadas) é conferido por quem chama. Datas em UTC naive (REGRA-001);
os textos já saem no horário de Brasília."""
from datetime import datetime, timedelta
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from sqlalchemy import func
from sqlalchemy.orm import Session

from models import NVR, HistoricoEvento, HistoricoLeitura, Machine
from services import historico
from services.agenda import OFFSET_UTC_PADRAO_MIN, inicio_do_dia_brasilia_utc, maquina_online
from services.camera_offline import chave_camera, comunicacao_camera, segundos_offline
from services.dashboards.status_equipamentos import LIMITE_SINAL_BOM_DBM, LIMITE_SINAL_CRITICO_DBM
from services.datas import ler_data_status, para_utc_naive
from services.discos_gravador import STATUS_SEM_DISCO
from services.gravacao_camera import (
    MAPA_NAO_GRAVOU,
    ROTULO_SEM_GRAVACAO_HOJE,
    ROTULO_SEM_GRAVACAO_PROLONGADA,
    sem_gravacao_prolongada,
)

JANELA_SINAL_DIAS = 90       # até onde procurar o começo do sinal ruim; passou disso, "mais de 90 dias"
MAX_TROCAS_DE_MOTIVO = 50    # ONU que passou de "sem energia" para "offline" etc. sem voltar no meio
TIPOS_COM_LEITURA = ("NVR", "DIGIFORT", "OLT", "PABX", "ANTENA")  # sem dados = "sem leitura", e não "sem problema"

CRITICO, ATENCAO, NEUTRO = "critico", "atencao", "neutro"
_ESTADOS_ONU = (("OFFLINE", "Offline", CRITICO), ("SEM_ENERGIA", "Sem energia", ATENCAO),
                ("FALHA", "Fibra desconectada", CRITICO))
_ROTULOS_HD = {"SUMIU": "Disco sumiu", "ERRO": "Erro", "SAUDE_BAIXA": "Saúde baixa", "SOMENTE_LEITURA": "Somente leitura",
               "NAO_FORMATADO": "Não formatado", "NAO_INICIALIZADO": "Não inicializado"}


# ─── Tempo ──────────────────────────────────────────────────────────────
Tempo = Dict[str, Any]  # {"ha": "42 dias" | "mais de 3 h" | "hoje" | None, "desde": texto | None, "segundos": n}
SEM_REGISTRO: Tempo = {"ha": None, "desde": None, "segundos": -1}


def _dias(n: int) -> str:
    return "1 dia" if n == 1 else f"{n} dias"


def _brasilia(dt: datetime) -> datetime:
    return dt + timedelta(minutes=OFFSET_UTC_PADRAO_MIN)


def tempo_desde(desde: Optional[datetime], agora: datetime, aprox: bool = False) -> Tempo:
    """`aprox`: já estava assim na primeira leitura, então começou antes de `desde`."""
    if desde is None:
        return dict(SEM_REGISTRO)
    s = max(int((agora - desde).total_seconds()), 0)
    if s < 60:
        texto = "menos de 1 min"
    elif s < 3600:
        texto = f"{s // 60} min"
    elif s < 86400:
        texto = f"{s // 3600} h"
    else:
        texto = _dias(s // 86400)
    if aprox:
        return {"ha": f"mais de {texto}" if s >= 60 else None, "desde": f"antes de {_brasilia(desde):%d/%m/%Y}",
                "segundos": s}
    return {"ha": texto, "desde": f"{_brasilia(desde):%d/%m/%Y %H:%M}", "segundos": s}


def _tempo_do_dia(dia: datetime, agora: datetime, aprox: bool = False) -> Tempo:
    """Quando só se sabe o dia (`dia` = meia-noite de Brasília, em UTC)."""
    n = (inicio_do_dia_brasilia_utc(agora) - dia).days
    ha = "hoje" if n <= 0 else (f"mais de {_dias(n)}" if aprox else _dias(n))
    return {"ha": ha, "desde": f"{'antes de ' if aprox and n > 0 else ''}{_brasilia(dia):%d/%m/%Y}",
            "segundos": max(int((agora - dia).total_seconds()), 0)}


# ─── Montagem ───────────────────────────────────────────────────────────
def _item(nome: Any, campos: Sequence[Any], tempo: Tempo) -> Dict[str, Any]:
    return {"nome": str(nome or "").strip() or "Sem nome", "campos": [None if c is None else str(c) for c in campos],
            **tempo}


def _situacao(chave: str, rotulo: str, nivel: str, itens: Iterable[Dict[str, Any]], colunas: Sequence[str] = (),
              total: Optional[int] = None) -> Dict[str, Any]:
    """Uma situação e os itens dela, do que está assim há mais tempo para o mais recente (sem registro por último).
    `total` sem itens: conta, mas não lista."""
    ordenados = sorted(itens, key=lambda i: (-i["segundos"], i["nome"].lower()))
    return {"chave": chave, "rotulo": rotulo, "nivel": nivel, "colunas": list(colunas), "itens": ordenados,
            "total": len(ordenados) if total is None else total}


def _bloco(nvr: NVR, situacoes: List[Dict[str, Any]], total: int, online: int, rotulo_total: str,
           rotulo_online: str = "Online", nome: Optional[str] = None, leitura: Optional[datetime] = None,
           rotulo_leitura: str = "Leitura de", erro: Any = None, erro_tempo: Optional[Tempo] = None) -> Dict[str, Any]:
    return {
        "equipamento_id": str(nvr.id), "nome": nome or nvr.name, "tipo": (nvr.tipo or "NVR").upper(),
        "total": total, "online": online, "rotulo_total": rotulo_total, "rotulo_online": rotulo_online,
        "situacoes": situacoes, "problemas": sum(s["total"] for s in situacoes if s["nivel"] != NEUTRO),
        "leitura": f"{rotulo_leitura} {_brasilia(leitura):%d/%m/%Y %H:%M}" if leitura else None,
        "erro": str(erro).strip()[:500] if erro else None, "erro_ha": (erro_tempo or {}).get("ha") if erro else None,
        "sem_leitura": not total,
    }


def _dicionarios(valor: Any) -> List[Dict[str, Any]]:
    return [v for v in valor if isinstance(v, dict)] if isinstance(valor, list) else []


# ─── Desde quando (histórico) ───────────────────────────────────────────
Abertos = Dict[Tuple[str, str], datetime]


def _abertos(db: Session, nvr: NVR) -> Abertos:
    """{(categoria, item): início} do que está fora do normal agora neste equipamento."""
    return {(categoria, item): inicio for categoria, item, inicio in db.query(
        HistoricoEvento.categoria, HistoricoEvento.item, HistoricoEvento.inicio).filter(
        HistoricoEvento.machine_id == nvr.machine_id, HistoricoEvento.equipamento_id == nvr.id,
        HistoricoEvento.fim.is_(None)).all()}


def _fora_do_ar_desde(db: Session, nvr: NVR, inicios: Dict[str, datetime]) -> Dict[str, datetime]:
    """Trocar de motivo (sem energia -> offline, quando a OLT reinicia) fecha um período e abre outro no mesmo
    instante, sem a ONU ter voltado: volta de período em período até o começo de verdade."""
    saida, pendentes = dict(inicios), dict(inicios)
    for _ in range(MAX_TROCAS_DE_MOTIVO):
        if not pendentes:
            break
        anteriores: Dict[str, datetime] = {}
        for item, inicio, fim in db.query(HistoricoEvento.item, HistoricoEvento.inicio, HistoricoEvento.fim).filter(
                HistoricoEvento.machine_id == nvr.machine_id, HistoricoEvento.equipamento_id == nvr.id,
                HistoricoEvento.categoria == "ONU", HistoricoEvento.fim.in_(set(pendentes.values())),
                HistoricoEvento.item.in_(list(pendentes))).all():
            if fim == pendentes[item] and inicio < fim:
                anteriores[item] = min(inicio, anteriores.get(item, inicio))
        saida.update(anteriores)
        pendentes = anteriores
    return saida


def _primeira_leitura(db: Session, nvr: NVR, categoria: str) -> Optional[datetime]:
    """Fim da primeira hora com leitura deste equipamento: o que começou até aí já devia estar assim antes."""
    em = db.query(func.min(HistoricoLeitura.em)).filter(
        HistoricoLeitura.machine_id == nvr.machine_id, HistoricoLeitura.categoria == categoria,
        HistoricoLeitura.equipamento_id == nvr.id, HistoricoLeitura.resolucao == "HORA").scalar()
    return em + timedelta(hours=1) if em else None


def _tempo_do_evento(inicio: Optional[datetime], primeira: Optional[datetime], agora: datetime) -> Tempo:
    return tempo_desde(inicio, agora, bool(inicio and primeira and inicio < primeira))


def _dias_com_sinal_ruim(db: Session, nvr: NVR, limites: Dict[str, float], agora: datetime) -> Dict[str, Tuple[datetime, bool]]:
    """{item da ONU: (primeiro dia, aprox)} dos dias seguidos, terminando ontem, com a média do sinal no limite ou
    abaixo dele. Dia sem leitura (ONU desligada) não interrompe. `aprox`: nenhum dia bom achado antes."""
    if not limites:
        return {}
    hoje = historico.balde(agora, "DIA")
    prefixo = f"{nvr.id}|"
    por_onu: Dict[str, List[Tuple[datetime, float]]] = {}
    for alvo, em, metricas in db.query(HistoricoLeitura.alvo, HistoricoLeitura.em, HistoricoLeitura.metricas).filter(
            HistoricoLeitura.machine_id == nvr.machine_id, HistoricoLeitura.categoria == "ONU",
            HistoricoLeitura.alvo.in_([prefixo + i for i in limites]), HistoricoLeitura.resolucao == "DIA",
            HistoricoLeitura.em >= hoje - timedelta(days=JANELA_SINAL_DIAS), HistoricoLeitura.em < hoje).all():
        acumulado = (metricas or {}).get("sinal")
        if acumulado and acumulado[1]:
            por_onu.setdefault(alvo.removeprefix(prefixo), []).append((em, acumulado[0] / acumulado[1]))
    saida: Dict[str, Tuple[datetime, bool]] = {}
    for item, dias in por_onu.items():
        primeiro, aprox = None, True
        for em, media in sorted(dias, reverse=True):
            if media > limites[item]:
                aprox = False
                break
            primeiro = em
        if primeiro is not None:
            saida[item] = (primeiro, aprox)
    return saida


# ─── OLT ────────────────────────────────────────────────────────────────
def _porta(onu: Dict[str, Any]) -> str:
    return "/".join(str(onu[c]) for c in ("slot", "pon", "onu") if onu.get(c) is not None) or "—"


def _olts(db: Session, nvr: NVR, agora: datetime, abertos: Abertos) -> List[Dict[str, Any]]:
    """Um bloco por OLT da leitura, na mesma ordem dela."""
    status = nvr.olt_status if isinstance(nvr.olt_status, dict) else {}
    olts = _dicionarios(status.get("olts"))
    lidas = []   # [(olt, [(item, onu)])]
    fora: Dict[str, datetime] = {}
    limites: Dict[str, float] = {}
    for olt in olts:
        nome_olt = historico.nome_da_olt(olt, nvr)
        onus = [(historico.item_da_onu(nome_olt, o), o) for o in _dicionarios(olt.get("onus"))]
        lidas.append((olt, onus))
        for item, onu in onus:
            if onu.get("estado") == "ONLINE":
                if onu.get("qualidade") in ("RUIM", "ATENCAO"):
                    limites[item] = LIMITE_SINAL_CRITICO_DBM if onu["qualidade"] == "RUIM" else LIMITE_SINAL_BOM_DBM
            elif ("ONU", item) in abertos:
                fora[item] = abertos[("ONU", item)]
    fora = _fora_do_ar_desde(db, nvr, fora)
    dias = _dias_com_sinal_ruim(db, nvr, limites, agora)
    primeira = _primeira_leitura(db, nvr, "OLT") if fora or limites else None

    def do_sinal(item: str, critico: bool) -> Tempo:
        inicio = abertos.get(("SINAL", item)) if critico else None
        if item in dias and (inicio is None or dias[item][0] < inicio):
            return _tempo_do_dia(dias[item][0], agora, dias[item][1])
        return _tempo_do_evento(inicio, primeira, agora) if inicio else _tempo_do_dia(inicio_do_dia_brasilia_utc(agora), agora)

    blocos = []
    for olt, onus in lidas:
        def itens(filtro, tempo, com_sinal: bool = False) -> List[Dict[str, Any]]:
            saida = []
            for item, o in onus:
                if not filtro(o):
                    continue
                campos = [_porta(o), o.get("mac") or o.get("serial")]
                if com_sinal:
                    dbm = historico._sinal(o)
                    campos.append(None if dbm is None else f"{dbm:.1f} dBm".replace(".", ","))
                saida.append(_item(o.get("nome") or o.get("serial") or o.get("mac") or _porta(o), campos, tempo(item)))
            return saida

        colunas = ("Porta", "MAC / Serial")
        situacoes = [_situacao(estado, rotulo, nivel, itens(lambda o, e=estado: o.get("estado") == e,
                                                            lambda i: _tempo_do_evento(fora.get(i), primeira, agora)),
                               colunas)
                     for estado, rotulo, nivel in _ESTADOS_ONU]
        for qualidade, rotulo, nivel in (("RUIM", "Sinal crítico", CRITICO), ("ATENCAO", "Sinal em atenção", ATENCAO)):
            situacoes.append(_situacao(
                f"SINAL_{qualidade}", rotulo, nivel,
                itens(lambda o, q=qualidade: o.get("estado") == "ONLINE" and o.get("qualidade") == q,
                      lambda i, q=qualidade: do_sinal(i, q == "RUIM"), com_sinal=True), (*colunas, "Sinal")))
        online = sum(1 for _, o in onus if o.get("estado") == "ONLINE")
        sem_estado = len(onus) - online - sum(s["total"] for s in situacoes[:len(_ESTADOS_ONU)])
        if sem_estado:
            situacoes.append(_situacao("SEM_ESTADO", "Sem estado", NEUTRO, (), total=sem_estado))
        blocos.append(_bloco(
            nvr, situacoes, len(onus), online, "ONUs", nome=str(olt.get("nome") or nvr.name),
            leitura=ler_data_status(str(olt.get("coletado_em") or status.get("atualizado_em") or "")[:19]),
            erro=olt.get("erro"), erro_tempo=tempo_desde(abertos.get(("LEITURA", "")), agora)))
    return blocos


# ─── Câmeras e HDs do gravador ──────────────────────────────────────────
def _tempo_sem_gravar(camera: Dict[str, Any], tipo: str, verificada_em: Optional[datetime], inicio: Optional[datetime],
                      agora: datetime) -> Tempo:
    """Conta os dias "não gravou" do fim do mapa, incluindo o dia da verificação (5 no mapa = 5 dias, como no selo).
    Mapa inteiro sem gravar: "15+ dias", ou mais se o histórico já marcava antes."""
    lido = camera["gravacao"] if isinstance(camera.get("gravacao"), dict) else camera
    mapa = lido.get("mapa")
    # Digifort sem pasta de gravação deduz o mapa inteiro de um ping: não prova dias sem gravar
    if tipo == "DIGIFORT" and "pasta_gravacao" not in lido:
        mapa = None
    n = len(mapa) - len(mapa.rstrip(MAPA_NAO_GRAVOU)) if isinstance(mapa, str) else 0
    if not n:
        return _tempo_do_dia(inicio_do_dia_brasilia_utc(inicio), agora) if inicio else dict(SEM_REGISTRO)
    ultimo_dia = inicio_do_dia_brasilia_utc(verificada_em or agora)
    primeiro = ultimo_dia - timedelta(days=n - 1)
    aberto = n == len(mapa) or mapa[-(n + 1)] in "·?"
    if aberto and inicio and inicio_do_dia_brasilia_utc(inicio) < primeiro:
        primeiro = inicio_do_dia_brasilia_utc(inicio)
        n = (ultimo_dia - primeiro).days + 1
    if n == 1 and not aberto:
        ha = "hoje" if ultimo_dia == inicio_do_dia_brasilia_utc(agora) else "1 dia"
    else:
        ha = f"{n}+ dia{'s' if n > 1 else ''}" if aberto else _dias(n)
    return {"ha": ha, "desde": f"{'antes de ' if aberto else ''}{_brasilia(primeiro):%d/%m/%Y}",
            "segundos": max(int((agora - primeiro).total_seconds()), 0)}


def _prolongada(camera: Dict[str, Any], tipo: str) -> bool:
    if "sem_gravacao_prolongada" in camera:      # lista da Galeria: a rota já calculou
        return bool(camera["sem_gravacao_prolongada"])
    return not (tipo == "DIGIFORT" and "pasta_gravacao" not in camera) and sem_gravacao_prolongada(camera)


def _cameras(nvr: NVR, cameras: List[Dict[str, Any]], agora: datetime, abertos: Abertos) -> Dict[str, Any]:
    tipo = (nvr.tipo or "NVR").upper()
    verificada_em = para_utc_naive(nvr.gravacao_lida_em)
    offline, prolongadas, so_hoje = [], [], []
    online = sem_leitura = 0
    for c in cameras:
        comunicacao = str(comunicacao_camera(c) or "").upper()
        nome = c.get("nome") or f"Canal {c.get('canal')}"
        campos = [c.get("canal"), c.get("ip")]
        if comunicacao == "OFFLINE":
            if "offline_segundos" in c:
                segundos, aprox = c["offline_segundos"], bool(c.get("offline_aprox"))
            else:
                segundos, aprox = segundos_offline(c, agora)
            desde = agora - timedelta(seconds=segundos) if segundos is not None else None
            offline.append(_item(nome, campos, tempo_desde(desde, agora, aprox)))
        elif comunicacao != "ONLINE":
            sem_leitura += 1
        else:
            online += 1
            if c.get("status_gravacao") == "SEM_GRAVACAO":
                inicio = abertos.get(("GRAVACAO", str(chave_camera(c, tipo in ("DIGIFORT", "DEFENSE")))))
                item = _item(nome, campos, _tempo_sem_gravar(c, tipo, verificada_em, inicio, agora))
                (prolongadas if _prolongada(c, tipo) else so_hoje).append(item)
    colunas = ("Canal", "IP")
    situacoes = [_situacao("OFFLINE", "Offline", CRITICO, offline, colunas),
                 _situacao("SEM_GRAVACAO_PROLONGADA", ROTULO_SEM_GRAVACAO_PROLONGADA, CRITICO, prolongadas, colunas),
                 _situacao("SEM_GRAVACAO", ROTULO_SEM_GRAVACAO_HOJE, ATENCAO, so_hoje, colunas)]
    if sem_leitura:
        situacoes.append(_situacao("SEM_LEITURA", "Sem leitura", NEUTRO, (), total=sem_leitura))
    return _bloco(nvr, situacoes, len(cameras), online, "Câmeras", leitura=verificada_em,
                  rotulo_leitura="Gravação verificada em")


def _hds(db: Session, nvr: NVR, agora: datetime, abertos: Abertos) -> Optional[Dict[str, Any]]:
    telemetria = nvr.last_telemetry_status if isinstance(nvr.last_telemetry_status, dict) else {}
    total, ruins = 0, []
    primeira = _primeira_leitura(db, nvr, "GRAVADOR") if any(c == "HD" for c, _ in abertos) else None
    for i, d in enumerate(_dicionarios(telemetria.get("disks")), start=1):
        status = str(d.get("status") or "").upper()
        if status in STATUS_SEM_DISCO:
            continue
        total += 1
        if status in historico._DISCO_GRAVADOR_OK or status in historico._DISCO_GRAVADOR_INCERTO:
            continue
        nome = str(d.get("device") or f"HD {i}")[:60]
        rotulo = _ROTULOS_HD.get(status, status.replace("_", " ").capitalize())
        ruins.append(_item(nome, [rotulo], _tempo_do_evento(abertos.get(("HD", nome)), primeira, agora)))
    if not total:
        return None
    return _bloco(nvr, [_situacao("HD", "Com problema", CRITICO, ruins, ("Situação",))], total, total - len(ruins),
                  "HDs do gravador", "Sem problema")


# ─── PABX, antenas e centrais de alarme ─────────────────────────────────
def _offline_desde(item: Dict[str, Any], agora: datetime) -> Tempo:
    """Nunca visto online = já estava fora na primeira leitura."""
    return tempo_desde(ler_data_status(item.get("offline_desde")), agora, not item.get("ultimo_online"))


def _pabx(nvr: NVR, agora: datetime, abertos: Abertos) -> Dict[str, Any]:
    status = nvr.pabx_status if isinstance(nvr.pabx_status, dict) else {}
    asterisk = status.get("asterisk") if isinstance(status.get("asterisk"), dict) else {}
    ramais = _dicionarios(status.get("ramais"))
    troncos = [t for t in _dicionarios(status.get("troncos")) if not t.get("desativado")]
    ramais_fora, troncos_fora = [], []
    for r in ramais:
        if r.get("status") == "OFFLINE":
            numero, nome = str(r.get("numero") or ""), str(r.get("nome") or "")
            ramais_fora.append(_item(numero if nome in ("", numero) else f"{numero} {nome}", [r.get("ip")],
                                     _offline_desde(r, agora)))
    for t in troncos:
        if t.get("status") == "OFFLINE":
            troncos_fora.append(_item(t.get("nome") or t.get("peer"), [t.get("ip")], _offline_desde(t, agora)))
    situacoes = [_situacao("RAMAL", "Ramais offline", CRITICO, ramais_fora, ("IP",)),
                 _situacao("TRONCO", "Troncos offline", CRITICO, troncos_fora, ("IP",))]
    if asterisk.get("ativo") is False:
        parado = tempo_desde(ler_data_status(asterisk.get("parado_desde")), agora)
        situacoes.insert(0, _situacao("PARADO", "Telefonia parada", CRITICO, [_item("Asterisk", [], parado)]))
    return _bloco(nvr, situacoes, len(ramais), sum(1 for r in ramais if r.get("status") == "ONLINE"), "Ramais",
                  leitura=ler_data_status(status.get("atualizado_em")), erro=status.get("erro"),
                  erro_tempo=tempo_desde(abertos.get(("LEITURA", "")), agora))


def _antenas(nvr: NVR, agora: datetime, abertos: Abertos) -> Dict[str, Any]:
    status = nvr.antena_status if isinstance(nvr.antena_status, dict) else {}
    antenas = _dicionarios(status.get("antenas"))

    def com(situacao: str) -> List[Dict[str, Any]]:
        return [_item(a.get("nome") or a.get("mac"), [a.get("ip"), a.get("mac")], _offline_desde(a, agora))
                for a in antenas if a.get("status") == situacao]

    colunas = ("IP", "MAC")
    situacoes = [_situacao("OFFLINE", "Offline", CRITICO, com("OFFLINE"), colunas),
                 _situacao("SEM_REGISTRO", "Não encontrada", ATENCAO, com("SEM_REGISTRO"), colunas)]
    if erradas := com("ERRO"):
        situacoes.append(_situacao("ERRO", "Erro no cadastro", ATENCAO, erradas, colunas))
    return _bloco(nvr, situacoes, len(antenas), sum(1 for a in antenas if a.get("status") == "ONLINE"), "Antenas",
                  leitura=ler_data_status(status.get("atualizado_em")), erro=status.get("erro"),
                  erro_tempo=tempo_desde(abertos.get(("LEITURA", "")), agora))


def _alarmes(db: Session, nvr: NVR, agora: datetime, abertos: Abertos) -> Optional[Dict[str, Any]]:
    """Centrais de um DEFENSE. Partição de central desconectada não conta: o estado que ela informa não vale."""
    status = nvr.last_alarm_status if isinstance(nvr.last_alarm_status, dict) else {}
    centrais = _dicionarios(status.get("alarmes"))
    if not centrais:
        return None
    primeira = _primeira_leitura(db, nvr, "ALARME")

    def tempo(categoria: str, item: str) -> Tempo:
        return _tempo_do_evento(abertos.get((categoria, item)), primeira, agora)

    disparos, desconectadas, desarmadas = [], [], []
    for central in centrais:
        chave, nome = historico.item_da_central(central), str(central.get("nome") or "Central sem nome")
        if central.get("status") != 1:
            desconectadas.append(_item(nome, [], tempo("CENTRAL", chave)))
            continue
        for p in _dicionarios(central.get("particoes")):
            item, rotulo = historico.item_da_particao(chave, p), f"{nome} / {p.get('nome') or 'Partição'}"
            if p.get("disparada"):
                disparos.append(_item(rotulo, [], tempo("DISPARO", item)))
            if not p.get("armada"):
                desarmadas.append(_item(rotulo, [], tempo("PARTICAO", item)))
    return _bloco(nvr, [_situacao("DISPARO", "Em disparo", CRITICO, disparos),
                        _situacao("DESCONECTADA", "Desconectadas", CRITICO, desconectadas),
                        _situacao("DESARMADA", "Partições desarmadas", ATENCAO, desarmadas)],
                  len(centrais), len(centrais) - len(desconectadas), "Centrais de alarme", "Conectadas",
                  leitura=ler_data_status(status.get("atualizado_em")), erro=status.get("erro"),
                  erro_tempo=tempo_desde(abertos.get(("LEITURA", "")), agora))


# ─── Entradas ───────────────────────────────────────────────────────────
def do_equipamento(db: Session, nvr: NVR, agora: datetime,
                   cameras: Optional[List[Dict[str, Any]]] = None) -> List[Dict[str, Any]]:
    """Blocos de um equipamento (um por OLT; câmeras, HDs e centrais de alarme em blocos separados). `cameras`: a
    lista da Galeria (rota get_nvr_cameras), com os nomes dela; sem ela, vale a do agente. Tipo sem leitura de itens
    (Mikrotik, HikCentral...) devolve lista vazia."""
    tipo = (nvr.tipo or "NVR").upper()
    if tipo == "CAMERA":     # câmera avulsa: o status dela vem do gravador, que já a conta
        return []
    abertos = _abertos(db, nvr)
    if tipo == "OLT":
        blocos = _olts(db, nvr, agora, abertos)
    elif tipo == "PABX":
        if (nvr.config_extra or {}).get("monitorar") is False:
            return []
        blocos = [_pabx(nvr, agora, abertos)]
    elif tipo == "ANTENA":
        blocos = [_antenas(nvr, agora, abertos)]
    else:
        lista = _dicionarios(nvr.last_recording_status if cameras is None else cameras)
        blocos = [_cameras(nvr, lista, agora, abertos)] if lista else []
        blocos += [b for b in (_hds(db, nvr, agora, abertos),
                               _alarmes(db, nvr, agora, abertos) if tipo == "DEFENSE" else None) if b]
    if not blocos and tipo in TIPOS_COM_LEITURA:
        blocos = [_bloco(nvr, [], 0, 0, {"OLT": "ONUs"}.get(tipo, "Câmeras"))]
    return blocos


def da_maquina(db: Session, machine: Machine, agora: datetime,
               cameras: Optional[Dict[Any, List[Dict[str, Any]]]] = None) -> Dict[str, Any]:
    """Agente e todos os equipamentos ativos da máquina. `cameras`: {id do equipamento: lista da Galeria}."""
    online = maquina_online(machine, agora)
    visto = para_utc_naive(machine.last_seen)
    blocos: List[Dict[str, Any]] = []
    for nvr in sorted(machine.equipamentos or [], key=lambda n: ((n.tipo or ""), (n.name or "").lower())):
        if nvr.active:
            blocos += do_equipamento(db, nvr, agora, (cameras or {}).get(nvr.id))
    return {"nome": machine.name, "online": online, "ativa": bool(machine.active),
            "offline": None if online else tempo_desde(visto, agora), "blocos": blocos}
