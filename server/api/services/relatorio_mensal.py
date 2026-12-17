"""Relatório mensal de um Cliente/Setor (PDF, gerado na hora; desde 17/12/2026), feito com o histórico
(services/historico.py). Por máquina: disponibilidade do agente, ocorrências do mês e o resumo de cada equipamento
(o que mais tempo ficou com problema) e da saúde do servidor. Os meses são os de Brasília; o mês corrente vai até agora.
O escopo (conta e máquinas que o usuário vê) é conferido no router."""
from datetime import date, datetime
from typing import Any, Dict, List, Optional, Tuple
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy.orm import Session

from models import HistoricoLeitura, Machine
from services import historico
from services import historico_consulta as hc

MESES = ("janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto", "setembro", "outubro",
         "novembro", "dezembro")
MAX_OCORRENCIAS = 300   # por máquina, no PDF (as mais recentes)
MAX_PIORES = 5          # itens com mais tempo de problema, por equipamento


def rotulo_mes(ano: int, mes: int) -> str:
    return f"{MESES[mes - 1]} de {ano}"


def _hoje_brasilia(agora: datetime) -> date:
    return date.fromisoformat(hc._dia_brasilia(agora))


def periodo_do_mes(texto: str, agora: datetime) -> Tuple[datetime, datetime, int, int]:
    """'2026-11' -> (início, fim em UTC naive, ano, mês). O mês corrente termina agora; mês futuro = 400."""
    try:
        ano, mes = (int(p) for p in str(texto or "").split("-"))
        primeiro = date(ano, mes, 1)
    except (ValueError, TypeError):
        raise HTTPException(status_code=400, detail="Mês inválido; use AAAA-MM (ex.: 2026-11).")
    seguinte = date(ano + (mes == 12), 1 if mes == 12 else mes + 1, 1)
    inicio, fim = hc._meia_noite_utc(primeiro), min(hc._meia_noite_utc(seguinte), agora)
    if inicio >= fim:
        raise HTTPException(status_code=400, detail="Esse mês ainda não começou.")
    return inicio, fim, ano, mes


def meses_disponiveis(db: Session, agora: datetime) -> List[Dict[str, Any]]:
    """Meses com histórico, do mais recente para o mais antigo. O mês corrente sai marcado como parcial."""
    hoje = _hoje_brasilia(agora)
    desde = historico.inicio_da_gravacao(db)
    comeco = _hoje_brasilia(desde) if desde else hoje
    ano, mes = hoje.year, hoje.month
    saida = []
    while (ano, mes) >= (comeco.year, comeco.month) and len(saida) < 120:
        saida.append({"mes": f"{ano:04d}-{mes:02d}", "rotulo": rotulo_mes(ano, mes),
                      "parcial": (ano, mes) == (hoje.year, hoje.month)})
        ano, mes = (ano - 1, 12) if mes == 1 else (ano, mes - 1)
    return saida


def _saude_do_servidor(db: Session, machine: Machine, inicio: datetime, fim: datetime) -> Dict[str, Any]:
    """CPU, RAM e o disco mais cheio no mês, pelo resumo diário: média das médias e o maior pico."""
    linhas = hc._leituras(db, machine.id, inicio, fim, "DIA").filter(HistoricoLeitura.categoria == "SERVIDOR").all()
    soma: Dict[str, List[float]] = {}
    for linha in linhas:
        for chave, (media, _minimo, maximo) in hc._ponto(linha)["v"].items():
            if chave in ("cpu", "ram") or chave.startswith("disco:"):
                item = soma.setdefault(chave, [0.0, 0, 0.0])
                item[0] += media
                item[1] += 1
                item[2] = max(item[2], maximo if maximo is not None else media)
    saida: Dict[str, Any] = {"dias": len(linhas)}
    for chave in ("cpu", "ram"):
        if chave in soma and soma[chave][1]:
            saida[chave] = {"media": round(soma[chave][0] / soma[chave][1], 1), "pico": round(soma[chave][2], 1)}
    discos = sorted(((c.split(":", 1)[1], round(v[2], 1)) for c, v in soma.items() if c.startswith("disco:")),
                    key=lambda d: -d[1])
    saida["discos"] = [{"nome": nome, "pico": pico} for nome, pico in discos[:6]]
    return saida


def dados_da_maquina(db: Session, machine: Machine, inicio: datetime, fim: datetime, agora: datetime) -> Dict[str, Any]:
    disponibilidade = hc.disponibilidade(db, machine, inicio, fim, agora)
    eventos = hc.ocorrencias(db, machine, inicio, fim, agora, limite=MAX_OCORRENCIAS)
    equipamentos = []
    for eq in hc.equipamentos_com_historico(db, machine, inicio, fim):
        piores = hc._piores(db, machine, inicio, fim, agora, UUID(eq["id"])) if eq["ocorrencias"] else []
        equipamentos.append({**eq, "piores": piores[:MAX_PIORES], "itens_com_problema": len(piores),
                             "tempo_problema_s": sum(p["tempo_s"] for p in piores)})
    return {
        "nome": machine.name,
        "disponibilidade": disponibilidade,
        "ocorrencias": eventos,
        "equipamentos": equipamentos,
        "servidor": _saude_do_servidor(db, machine, inicio, fim),
    }


def montar(db: Session, maquinas: List[Machine], texto_mes: str, agora: Optional[datetime] = None) -> Dict[str, Any]:
    agora = agora or datetime.utcnow()
    inicio, fim, ano, mes = periodo_do_mes(texto_mes, agora)
    return {
        "mes": f"{ano:04d}-{mes:02d}", "rotulo_mes": rotulo_mes(ano, mes),
        "parcial": fim < hc._meia_noite_utc(date(ano + (mes == 12), 1 if mes == 12 else mes + 1, 1)),
        "inicio": inicio, "fim": fim, "gravando_desde": historico.inicio_da_gravacao(db),
        "maquinas": [dados_da_maquina(db, m, inicio, fim, agora) for m in maquinas],
    }
