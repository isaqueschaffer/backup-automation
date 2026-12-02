"""Leitura do histórico de uma máquina (gravado por services/historico.py): disponibilidade do agente, saúde do
servidor, backups, ocorrências e séries por equipamento. Somente leitura. Datas saem em UTC com "Z"; os dias são os de
Brasília. O escopo (conta e máquinas liberadas) é conferido no router antes de chegar aqui."""
from datetime import date, datetime, time, timedelta
from typing import Any, Dict, Iterable, List, Optional, Tuple
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from models import NVR, Backup, HistoricoEvento, HistoricoLeitura, Machine
from services import historico
from services.agenda import OFFSET_UTC_PADRAO_MIN, ONLINE_LIMITE_S
from services.datas import para_utc_naive

PERIODOS = {"24h": 1, "7d": 7, "30d": 30, "90d": 90, "1a": 365}
MAX_DIAS = 366 * 5
MAX_BACKUPS_NA_LISTA = 500
MAX_EVENTOS = 2000
Intervalo = Tuple[datetime, datetime]


def _iso(dt: Optional[datetime]) -> Optional[str]:
    dt = para_utc_naive(dt)
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ") if dt else None


def _dia_brasilia(dt: datetime) -> str:
    return (dt + timedelta(minutes=OFFSET_UTC_PADRAO_MIN)).date().isoformat()


def _meia_noite_utc(dia: date) -> datetime:
    return datetime.combine(dia, time.min) - timedelta(minutes=OFFSET_UTC_PADRAO_MIN)


def resolver_periodo(periodo: str, de: Optional[date], ate: Optional[date], agora: datetime) -> Dict[str, Any]:
    """Janela pedida e a resolução das séries: 5 min até 2 dias, hora até 31 dias, dia acima disso (ou quando o
    detalhe daquela época já foi apagado)."""
    if de or ate:
        hoje = date.fromisoformat(_dia_brasilia(agora))
        ate = ate or hoje
        de = de or ate
        if de > ate:
            raise HTTPException(status_code=400, detail="A data inicial é depois da data final.")
        if (ate - de).days > MAX_DIAS:
            raise HTTPException(status_code=400, detail="Período longo demais: escolha no máximo 5 anos.")
        inicio, fim, nome = _meia_noite_utc(de), min(_meia_noite_utc(ate + timedelta(days=1)), agora), "personalizado"
        if inicio >= fim:
            raise HTTPException(status_code=400, detail="O período escolhido ainda não começou.")
    else:
        if periodo not in PERIODOS:
            raise HTTPException(status_code=400, detail=f"Período inválido; use {', '.join(PERIODOS)} ou as datas de/ate.")
        inicio, fim, nome = agora - timedelta(days=PERIODOS[periodo]), agora, periodo
    tamanho = fim - inicio
    if tamanho <= timedelta(days=2, hours=1) and inicio >= agora - timedelta(days=historico.DIAS_DETALHE):
        resolucao = "5MIN"
    elif tamanho <= timedelta(days=31, hours=1) and inicio >= agora - timedelta(days=historico.DIAS_HORA):
        resolucao = "HORA"
    else:
        resolucao = "DIA"
    return {"periodo": nome, "inicio": inicio, "fim": fim, "resolucao": resolucao}


# ─── Intervalos ─────────────────────────────────────────────────────────
def _recortar(intervalo: Intervalo, inicio: datetime, fim: datetime) -> Optional[Intervalo]:
    a, b = max(intervalo[0], inicio), min(intervalo[1], fim)
    return (a, b) if b > a else None


def _unir(intervalos: Iterable[Intervalo]) -> List[Intervalo]:
    saida: List[Intervalo] = []
    for a, b in sorted(intervalos):
        if saida and a <= saida[-1][1]:
            saida[-1] = (saida[-1][0], max(saida[-1][1], b))
        else:
            saida.append((a, b))
    return saida


def _subtrair(intervalo: Intervalo, buracos: List[Intervalo]) -> List[Intervalo]:
    pedacos, atual = [], intervalo[0]
    for a, b in buracos:
        if b <= atual or a >= intervalo[1]:
            continue
        if a > atual:
            pedacos.append((atual, a))
        atual = max(atual, b)
    if atual < intervalo[1]:
        pedacos.append((atual, intervalo[1]))
    return pedacos


def _segundos(intervalos: Iterable[Intervalo]) -> int:
    return int(sum((b - a).total_seconds() for a, b in intervalos))


def _eventos_no_periodo(db: Session, inicio: datetime, fim: datetime):
    return db.query(HistoricoEvento).filter(
        HistoricoEvento.inicio < fim, or_(HistoricoEvento.fim.is_(None), HistoricoEvento.fim > inicio))


def _queda_em_aberto(machine: Machine, agora: datetime) -> Optional[Intervalo]:
    visto = para_utc_naive(machine.last_seen)
    if machine.active and visto and (agora - visto).total_seconds() >= ONLINE_LIMITE_S:
        return (visto, agora)
    return None


# ─── Disponibilidade do agente ──────────────────────────────────────────
def disponibilidade(db: Session, machine: Machine, inicio: datetime, fim: datetime, agora: datetime) -> Dict[str, Any]:
    """Quanto do período o agente esteve online. Conta só desde o começo da gravação do histórico (ou do cadastro
    da máquina) e tira da conta o tempo em que o próprio sistema Trilan esteve fora do ar."""
    gravando_desde = historico.inicio_da_gravacao(db)
    criada = para_utc_naive(machine.created_at)
    base = max([d for d in (inicio, gravando_desde, criada) if d]) if gravando_desde else fim
    vazio = {"percentual": None, "contado_desde": None, "offline_s": 0, "total_s": 0, "sistema_fora_s": 0,
             "quedas": [], "sistema_fora": [], "por_dia": []}
    if base >= fim or machine.last_seen is None:
        return vazio

    sistema = _unir(filter(None, (
        _recortar((e.inicio, e.fim or agora), base, fim)
        for e in _eventos_no_periodo(db, base, fim).filter(HistoricoEvento.categoria == "SISTEMA").all())))
    brutas = [(e.inicio, e.fim or agora, False) for e in _eventos_no_periodo(db, base, fim).filter(
        HistoricoEvento.categoria == "AGENTE", HistoricoEvento.machine_id == machine.id).all()]
    aberta = _queda_em_aberto(machine, agora)
    if aberta and aberta[0] < fim:
        brutas.append((aberta[0], aberta[1], True))

    quedas, fora = [], []
    for a, b, em_aberto in sorted(brutas):
        recorte = _recortar((a, b), base, fim)
        if not recorte:
            continue
        # Sobra menor que o limite de "offline" é só a beirada de uma parada do próprio sistema
        pedacos = [p for p in _subtrair(recorte, sistema)
                   if not sistema or (p[1] - p[0]).total_seconds() >= ONLINE_LIMITE_S]
        if not pedacos:
            continue
        fora.extend(pedacos)
        quedas.append({"inicio": _iso(a), "fim": None if em_aberto else _iso(b), "em_aberto": em_aberto,
                       "duracao_s": _segundos(pedacos)})
    fora = _unir(fora)

    def percentual(a: datetime, b: datetime) -> Tuple[Optional[float], int]:
        parado = _segundos(filter(None, (_recortar(i, a, b) for i in sistema)))
        offline = _segundos(filter(None, (_recortar(i, a, b) for i in fora)))
        total = int((b - a).total_seconds()) - parado
        return (round(100 * max(total - offline, 0) / total, 2) if total > 0 else None), offline

    por_dia = []
    dia = historico.balde(base, "DIA")
    while dia < fim:
        a, b = max(dia, base), min(dia + timedelta(days=1), fim)
        valor, offline = percentual(a, b)
        por_dia.append({"dia": _dia_brasilia(dia), "percentual": valor, "offline_s": offline})
        dia += timedelta(days=1)

    valor, offline = percentual(base, fim)
    return {
        "percentual": valor, "contado_desde": _iso(base), "offline_s": offline,
        "total_s": int((fim - base).total_seconds()) - _segundos(sistema), "sistema_fora_s": _segundos(sistema),
        "quedas": list(reversed(quedas)), "sistema_fora": [{"inicio": _iso(a), "fim": _iso(b)} for a, b in sistema],
        "por_dia": por_dia,
    }


# ─── Séries ─────────────────────────────────────────────────────────────
def _ponto(linha: HistoricoLeitura) -> Dict[str, Any]:
    """{em, v: {chave: [média, mínimo, máximo]}}"""
    valores = {k: [round(soma / n, 2), minimo, maximo]
               for k, (soma, n, minimo, maximo) in (linha.metricas or {}).items() if n and k != "ping"}
    return {"em": _iso(linha.em), "v": valores}


def _leituras(db: Session, machine_id: UUID, inicio: datetime, fim: datetime, resolucao: str):
    return db.query(HistoricoLeitura).filter(
        HistoricoLeitura.machine_id == machine_id, HistoricoLeitura.resolucao == resolucao,
        HistoricoLeitura.em >= historico.balde(inicio, resolucao), HistoricoLeitura.em < fim,
    ).order_by(HistoricoLeitura.em)


def saude_do_servidor(db: Session, machine: Machine, periodo: Dict[str, Any]) -> List[Dict[str, Any]]:
    linhas = _leituras(db, machine.id, periodo["inicio"], periodo["fim"], periodo["resolucao"]).filter(
        HistoricoLeitura.categoria == "SERVIDOR").all()
    return [_ponto(l) for l in linhas]


# ─── Backups ────────────────────────────────────────────────────────────
def backups_do_periodo(db: Session, machine: Machine, inicio: datetime, fim: datetime) -> Dict[str, Any]:
    quando = func.coalesce(Backup.finished_at, Backup.created_at)
    linhas = db.query(Backup).filter(Backup.machine_id == machine.id, quando >= inicio, quando < fim) \
        .order_by(quando.desc()).all()
    totais = {"total": 0, "ok": 0, "parcial": 0, "erro": 0, "tamanho": 0}
    campo = {"OK": "ok", "PARTIAL": "parcial"}
    dias: Dict[str, Dict[str, Any]] = {}
    equipamentos: Dict[str, Dict[str, Any]] = {}
    duracoes: List[int] = []
    lista = []
    for b in linhas:
        em = para_utc_naive(b.finished_at or b.created_at)
        situacao = campo.get(b.status, "erro")
        totais["total"] += 1
        totais[situacao] += 1
        totais["tamanho"] += b.zip_size or 0
        dia = dias.setdefault(_dia_brasilia(em), {"dia": _dia_brasilia(em), "ok": 0, "parcial": 0, "erro": 0})
        dia[situacao] += 1
        duracao = None
        if b.started_at and b.finished_at:
            duracao = max(int((para_utc_naive(b.finished_at) - para_utc_naive(b.started_at)).total_seconds()), 0)
            duracoes.append(duracao)
        resultados = [r for r in b.nvr_results or [] if isinstance(r, dict)]
        falhas = []
        for r in resultados:
            nome = str(r.get("nome") or "?")
            item = equipamentos.setdefault(nome, {"nome": nome, "tipo": r.get("tipo"), "total": 0, "ok": 0,
                                                  "parcial": 0, "erro": 0})
            res = {"OK": "ok", "PARCIAL": "parcial", "PARTIAL": "parcial"}.get(r.get("status"), "erro")
            item["total"] += 1
            item[res] += 1
            if res != "ok":
                falhas.append({"nome": nome, "status": r.get("status"), "motivo": r.get("motivo")})
        if len(lista) < MAX_BACKUPS_NA_LISTA:
            lista.append({"id": str(b.id), "em": _iso(em), "status": b.status, "disparo": b.trigger,
                          "duracao_s": duracao, "tamanho": b.zip_size, "equipamentos": len(resultados),
                          "falhas": falhas})
    for item in equipamentos.values():
        item["percentual_ok"] = round(100 * item["ok"] / item["total"], 1) if item["total"] else None
    totais["percentual_ok"] = round(100 * totais["ok"] / totais["total"], 1) if totais["total"] else None
    totais["duracao_media_s"] = int(sum(duracoes) / len(duracoes)) if duracoes else None
    return {"totais": totais, "por_dia": [dias[d] for d in sorted(dias)], "lista": lista,
            "por_equipamento": sorted(equipamentos.values(), key=lambda e: (e["percentual_ok"] or 0, e["nome"]))}


# ─── Ocorrências ────────────────────────────────────────────────────────
def _evento_publico(e: HistoricoEvento, agora: datetime) -> Dict[str, Any]:
    return {
        "id": str(e.id), "categoria": e.categoria, "equipamento_id": str(e.equipamento_id) if e.equipamento_id else None,
        "equipamento": e.equipamento_nome, "item": e.item, "nome": e.item_nome, "estado": e.estado,
        "detalhe": e.detalhe, "inicio": _iso(e.inicio), "fim": _iso(e.fim), "em_aberto": e.fim is None,
        "duracao_s": int(((e.fim or agora) - e.inicio).total_seconds()),
    }


def ocorrencias(db: Session, machine: Machine, inicio: datetime, fim: datetime, agora: datetime,
                categoria: Optional[str] = None, equipamento_id: Optional[UUID] = None,
                limite: int = 300) -> Dict[str, Any]:
    consulta = _eventos_no_periodo(db, inicio, fim)
    if equipamento_id is None:
        consulta = consulta.filter(or_(HistoricoEvento.machine_id == machine.id, HistoricoEvento.categoria == "SISTEMA"))
    else:
        consulta = consulta.filter(HistoricoEvento.machine_id == machine.id,
                                   HistoricoEvento.equipamento_id == equipamento_id)
    if categoria:
        consulta = consulta.filter(HistoricoEvento.categoria == categoria.upper())
    total = consulta.count()
    linhas = consulta.order_by(HistoricoEvento.inicio.desc()).limit(min(max(limite, 1), MAX_EVENTOS)).all()
    return {"total": total, "itens": [_evento_publico(e, agora) for e in linhas]}


def _piores(db: Session, machine: Machine, inicio: datetime, fim: datetime, agora: datetime,
            equipamento_id: UUID) -> List[Dict[str, Any]]:
    """Itens que mais tempo passaram com problema no período."""
    somas: Dict[Tuple[str, str], Dict[str, Any]] = {}
    for e in _eventos_no_periodo(db, inicio, fim).filter(
            HistoricoEvento.machine_id == machine.id, HistoricoEvento.equipamento_id == equipamento_id).all():
        recorte = _recortar((e.inicio, e.fim or agora), inicio, fim)
        if not recorte:
            continue
        item = somas.setdefault((e.categoria, e.item), {"categoria": e.categoria, "item": e.item, "nome": e.item_nome,
                                                        "vezes": 0, "tempo_s": 0, "em_aberto": False})
        item["vezes"] += 1
        item["tempo_s"] += _segundos([recorte])
        item["em_aberto"] = item["em_aberto"] or e.fim is None
    return sorted(somas.values(), key=lambda i: (-i["tempo_s"], -i["vezes"]))[:30]


# ─── Equipamentos ───────────────────────────────────────────────────────
def equipamentos_com_historico(db: Session, machine: Machine, inicio: datetime, fim: datetime) -> List[Dict[str, Any]]:
    cadastrados = {e.id: e for e in db.query(NVR).filter(NVR.machine_id == machine.id).all()}
    saida: Dict[UUID, Dict[str, Any]] = {}

    def item(eq_id: UUID, nome: Optional[str]) -> Dict[str, Any]:
        atual = cadastrados.get(eq_id)
        return saida.setdefault(eq_id, {
            "id": str(eq_id), "nome": atual.name if atual else (nome or "Equipamento removido"),
            "tipo": atual.tipo if atual else None, "removido": atual is None, "categorias": set(),
            "ocorrencias": 0, "em_aberto": 0})

    for eq_id, categoria, rotulo in db.query(
            HistoricoLeitura.equipamento_id, HistoricoLeitura.categoria, func.max(HistoricoLeitura.rotulo)).filter(
            HistoricoLeitura.machine_id == machine.id, HistoricoLeitura.resolucao == "DIA",
            HistoricoLeitura.equipamento_id.isnot(None),
            HistoricoLeitura.em >= historico.balde(inicio, "DIA"), HistoricoLeitura.em < fim,
    ).group_by(HistoricoLeitura.equipamento_id, HistoricoLeitura.categoria).all():
        # O rótulo de OLT/ONU é o nome da OLT/ONU, não o do equipamento
        item(eq_id, None if categoria in ("OLT", "ONU") else rotulo)["categorias"].add(categoria)
    for e in _eventos_no_periodo(db, inicio, fim).filter(
            HistoricoEvento.machine_id == machine.id, HistoricoEvento.equipamento_id.isnot(None)).all():
        atual = item(e.equipamento_id, e.equipamento_nome)
        atual["categorias"].add(e.categoria)
        atual["ocorrencias"] += 1
        atual["em_aberto"] += 1 if e.fim is None else 0
    for atual in saida.values():
        atual["categorias"] = sorted(atual["categorias"])
    return sorted(saida.values(), key=lambda e: e["nome"].lower())


def _onus_do_periodo(db: Session, machine: Machine, equipamento_id: UUID, inicio: datetime, fim: datetime,
                     agora: datetime) -> List[Dict[str, Any]]:
    onus: Dict[str, Dict[str, Any]] = {}
    prefixo = f"{equipamento_id}|"

    def item(chave: str, nome: Optional[str]) -> Dict[str, Any]:
        atual = onus.setdefault(chave, {"chave": chave, "olt": chave.split("|", 1)[0], "nome": nome or chave,
                                        "_soma": 0.0, "_n": 0, "sinal_medio": None, "sinal_pior": None,
                                        "sinal_melhor": None, "quedas": 0, "tempo_fora_s": 0, "fora_agora": False})
        if nome:
            atual["nome"] = nome
        return atual

    for l in _leituras(db, machine.id, inicio, fim, "DIA").filter(
            HistoricoLeitura.categoria == "ONU", HistoricoLeitura.equipamento_id == equipamento_id).all():
        acumulado = (l.metricas or {}).get("sinal")
        if not acumulado:
            continue
        soma, n, minimo, maximo = acumulado
        atual = item(l.alvo.removeprefix(prefixo), l.rotulo)
        atual["_soma"] += soma
        atual["_n"] += n
        atual["sinal_pior"] = minimo if atual["sinal_pior"] is None else min(atual["sinal_pior"], minimo)
        atual["sinal_melhor"] = maximo if atual["sinal_melhor"] is None else max(atual["sinal_melhor"], maximo)
    for e in _eventos_no_periodo(db, inicio, fim).filter(
            HistoricoEvento.machine_id == machine.id, HistoricoEvento.equipamento_id == equipamento_id,
            HistoricoEvento.categoria == "ONU").all():
        recorte = _recortar((e.inicio, e.fim or agora), inicio, fim)
        if not recorte:
            continue
        atual = item(e.item, e.item_nome)
        atual["quedas"] += 1
        atual["tempo_fora_s"] += _segundos([recorte])
        atual["fora_agora"] = atual["fora_agora"] or e.fim is None
    for atual in onus.values():
        soma, n = atual.pop("_soma"), atual.pop("_n")
        atual["sinal_medio"] = round(soma / n, 2) if n else None
    return sorted(onus.values(), key=lambda o: (-o["tempo_fora_s"], o["sinal_medio"] if o["sinal_medio"] is not None else 0))


def historico_equipamento(db: Session, machine: Machine, equipamento_id: UUID, periodo: Dict[str, Any],
                          agora: datetime) -> Dict[str, Any]:
    inicio, fim = periodo["inicio"], periodo["fim"]
    nvr = db.query(NVR).filter(NVR.id == equipamento_id, NVR.machine_id == machine.id).first()
    series: Dict[Tuple[str, str], Dict[str, Any]] = {}
    for l in _leituras(db, machine.id, inicio, fim, periodo["resolucao"]).filter(
            HistoricoLeitura.equipamento_id == equipamento_id, HistoricoLeitura.categoria != "ONU").all():
        serie = series.setdefault((l.categoria, l.alvo), {"categoria": l.categoria, "rotulo": l.rotulo, "pontos": []})
        serie["rotulo"] = l.rotulo or serie["rotulo"]
        serie["pontos"].append(_ponto(l))
    eventos = ocorrencias(db, machine, inicio, fim, agora, equipamento_id=equipamento_id, limite=300)
    if nvr is None and not series and not eventos["total"]:
        raise HTTPException(status_code=404, detail="Equipamento sem histórico nesta máquina.")
    return {
        "equipamento_id": str(equipamento_id), "nome": nvr.name if nvr else None, "tipo": nvr.tipo if nvr else None,
        "series": [series[k] for k in sorted(series)], "ocorrencias": eventos,
        "piores": _piores(db, machine, inicio, fim, agora, equipamento_id),
        "onus": _onus_do_periodo(db, machine, equipamento_id, inicio, fim, agora),
    }


def historico_onu(db: Session, machine: Machine, equipamento_id: UUID, chave: str, periodo: Dict[str, Any],
                  agora: datetime) -> Dict[str, Any]:
    """Sinal por dia e quedas de uma ONU (`chave` = "OLT|índice", como vem na lista de ONUs do equipamento)."""
    inicio, fim = periodo["inicio"], periodo["fim"]
    linhas = _leituras(db, machine.id, inicio, fim, "DIA").filter(
        HistoricoLeitura.categoria == "ONU", HistoricoLeitura.equipamento_id == equipamento_id,
        HistoricoLeitura.alvo == f"{equipamento_id}|{chave}").all()
    eventos = _eventos_no_periodo(db, inicio, fim).filter(
        HistoricoEvento.machine_id == machine.id, HistoricoEvento.equipamento_id == equipamento_id,
        HistoricoEvento.item == chave, HistoricoEvento.categoria.in_(("ONU", "SINAL")),
    ).order_by(HistoricoEvento.inicio.desc()).limit(300).all()
    nome = (linhas[-1].rotulo if linhas else None) or (eventos[0].item_nome if eventos else None)
    if not linhas and not eventos:
        raise HTTPException(status_code=404, detail="ONU sem histórico neste período.")
    return {"chave": chave, "nome": nome, "pontos": [_ponto(l) for l in linhas],
            "ocorrencias": [_evento_publico(e, agora) for e in eventos]}


# ─── Resumo da máquina ──────────────────────────────────────────────────
def resumo(db: Session, machine: Machine, periodo: Dict[str, Any], agora: datetime) -> Dict[str, Any]:
    inicio, fim = periodo["inicio"], periodo["fim"]
    return {
        "machine_id": str(machine.id), "maquina": machine.name,
        "periodo": periodo["periodo"], "inicio": _iso(inicio), "fim": _iso(fim), "resolucao": periodo["resolucao"],
        "gravando_desde": _iso(historico.inicio_da_gravacao(db)),
        "disponibilidade": disponibilidade(db, machine, inicio, fim, agora),
        "servidor": saude_do_servidor(db, machine, periodo),
        "backups": backups_do_periodo(db, machine, inicio, fim),
        "equipamentos": equipamentos_com_historico(db, machine, inicio, fim),
    }
