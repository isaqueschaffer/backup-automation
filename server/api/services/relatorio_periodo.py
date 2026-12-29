"""Relatório de período (PDF, gerado na hora), feito com o histórico (services/historico.py). Substituiu em 17/12/2026
o relatório mensal da tela do Cliente: agora a pessoa escolhe, na aba Clientes/Setores, quais Clientes e máquinas
entram e o período (24 h, 7, 30 ou 90 dias, 1 ano ou datas, como no Histórico da máquina). Um PDF só, com uma parte
por Cliente/Setor. Por máquina: a situação atual (o que está com problema agora e há quanto tempo, no começo do PDF)
e, no final, o histórico: disponibilidade do agente, ocorrências do período e o resumo de cada equipamento (o que mais
tempo ficou com problema) e da saúde do servidor. O escopo (conta e máquinas que o usuário vê) é conferido
no router."""
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Sequence, Tuple
from uuid import UUID

from sqlalchemy.orm import Session

from models import HistoricoLeitura, Machine
from services import historico, situacao_atual
from services import historico_consulta as hc
from services.agenda import OFFSET_UTC_PADRAO_MIN

MAX_OCORRENCIAS = 300   # por máquina, no PDF (as mais recentes)
MAX_PIORES = 5          # itens com mais tempo de problema, por equipamento

NOMES_PERIODO = {"24h": "Últimas 24 horas", "7d": "Últimos 7 dias", "30d": "Últimos 30 dias",
                 "90d": "Últimos 90 dias", "1a": "Último ano"}


def _brasilia(dt: datetime) -> datetime:
    return dt + timedelta(minutes=OFFSET_UTC_PADRAO_MIN)


def rotulo_periodo(periodo: Dict[str, Any]) -> str:
    """'Últimos 7 dias (10/12/2026 12:00 a 17/12/2026 12:00)'; datas escolhidas: '10/12/2026 a 17/12/2026'."""
    inicio, fim = _brasilia(periodo["inicio"]), _brasilia(periodo["fim"])
    if periodo["periodo"] == "personalizado":
        ultimo_dia = (fim - timedelta(microseconds=1)).date()
        texto = f"{inicio:%d/%m/%Y} a {ultimo_dia:%d/%m/%Y}"
        # O último dia é hoje: o período termina agora
        return texto + (f" (até {fim:%H:%M})" if fim.time() != datetime.min.time() else "")
    return f"{NOMES_PERIODO.get(periodo['periodo'], 'Período')} ({inicio:%d/%m/%Y %H:%M} a {fim:%d/%m/%Y %H:%M})"


def _saude_do_servidor(db: Session, machine: Machine, periodo: Dict[str, Any]) -> Dict[str, Any]:
    """CPU, RAM e o disco mais cheio no período, na resolução do período (5 min, hora ou dia): média das médias e o
    maior pico."""
    linhas = hc._leituras(db, machine.id, periodo["inicio"], periodo["fim"], periodo["resolucao"]).filter(
        HistoricoLeitura.categoria == "SERVIDOR").all()
    soma: Dict[str, List[float]] = {}
    for linha in linhas:
        for chave, (media, _minimo, maximo) in hc._ponto(linha)["v"].items():
            if chave in ("cpu", "ram") or chave.startswith("disco:"):
                item = soma.setdefault(chave, [0.0, 0, 0.0])
                item[0] += media
                item[1] += 1
                item[2] = max(item[2], maximo if maximo is not None else media)
    saida: Dict[str, Any] = {"leituras": len(linhas)}
    for chave in ("cpu", "ram"):
        if chave in soma and soma[chave][1]:
            saida[chave] = {"media": round(soma[chave][0] / soma[chave][1], 1), "pico": round(soma[chave][2], 1)}
    discos = sorted(((c.split(":", 1)[1], round(v[2], 1)) for c, v in soma.items() if c.startswith("disco:")),
                    key=lambda d: -d[1])
    saida["discos"] = [{"nome": nome, "pico": pico} for nome, pico in discos[:6]]
    return saida


def dados_da_maquina(db: Session, machine: Machine, periodo: Dict[str, Any], agora: datetime) -> Dict[str, Any]:
    inicio, fim = periodo["inicio"], periodo["fim"]
    disponibilidade = hc.disponibilidade(db, machine, inicio, fim, agora)
    eventos = hc.ocorrencias(db, machine, inicio, fim, agora, limite=MAX_OCORRENCIAS)
    equipamentos = []
    for eq in hc.equipamentos_com_historico(db, machine, inicio, fim):
        piores = hc._piores(db, machine, inicio, fim, agora, UUID(eq["id"])) if eq["ocorrencias"] else []
        equipamentos.append({**eq, "piores": piores[:MAX_PIORES], "itens_com_problema": len(piores),
                             "tempo_problema_s": sum(p["tempo_s"] for p in piores)})
    return {
        "nome": machine.name,
        "situacao": situacao_atual.da_maquina(db, machine, agora),
        "disponibilidade": disponibilidade,
        "ocorrencias": eventos,
        "equipamentos": equipamentos,
        "servidor": _saude_do_servidor(db, machine, periodo),
    }


def agrupar_por_cliente(maquinas: Sequence[Machine], rotulo_singular: str) -> List[Tuple[str, List[Machine]]]:
    """Uma parte por Cliente/Setor, em ordem alfabética, com as máquinas em ordem de nome; máquina sem Cliente vai
    para o fim, em "Sem cliente" (ou "Sem setor")."""
    por_cliente: Dict[Any, List[Machine]] = {}
    nomes: Dict[Any, str] = {}
    for m in maquinas:
        por_cliente.setdefault(m.customer_id, []).append(m)
        if m.customer is not None:
            nomes[m.customer_id] = m.customer.name
    sem = f"Sem {rotulo_singular.lower()}"
    grupos = [(nomes.get(cid, sem), sorted(ms, key=lambda m: (m.name or "").lower())) for cid, ms in por_cliente.items()]
    return sorted(grupos, key=lambda g: (g[0] == sem, g[0].lower()))


def montar(db: Session, grupos: Sequence[Tuple[str, List[Machine]]], periodo: Dict[str, Any],
           agora: Optional[datetime] = None) -> Dict[str, Any]:
    """`grupos`: [(nome do Cliente/Setor, máquinas)], na ordem em que saem no PDF. `periodo`: saída de
    historico_consulta.resolver_periodo."""
    agora = agora or datetime.utcnow()
    return {
        "periodo": periodo["periodo"], "rotulo_periodo": rotulo_periodo(periodo),
        "inicio": periodo["inicio"], "fim": periodo["fim"], "gravando_desde": historico.inicio_da_gravacao(db),
        "grupos": [{"nome": nome, "maquinas": [dados_da_maquina(db, m, periodo, agora) for m in maquinas]}
                   for nome, maquinas in grupos],
    }


def dias_do_periodo(periodo: Dict[str, Any]) -> str:
    """Para o nome do arquivo: '2026-12-10_a_2026-12-17' (dias de Brasília)."""
    inicio = _brasilia(periodo["inicio"]).date()
    fim = (_brasilia(periodo["fim"]) - timedelta(microseconds=1)).date()
    return f"{inicio.isoformat()}_a_{fim.isoformat()}"
