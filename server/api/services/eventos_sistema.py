"""Eventos do log do Windows enviados pelo agente (erros de disco/NTFS e desligamento inesperado).

Vão para o histórico da máquina (`HistoricoEvento`), um registro por grupo (origem + número + dispositivo + hora). O
agente relê as últimas horas a cada envio, então a gravação é por chave: o mesmo grupo só é atualizado. Os erros
graves de disco das últimas HORAS_ALERTA horas viram a notificação DISCO_SERVIDOR (services/notificacoes.py);
desligamento inesperado e avisos aparecem só no painel. Datas em UTC naive (REGRA-001)."""
import re
from datetime import datetime, timedelta
from typing import Iterable, Optional, Tuple
from uuid import UUID

from sqlalchemy.orm import Session

from models import HistoricoEvento, Machine
from services.agenda import OFFSET_UTC_PADRAO_MIN
from services.datas import para_utc_naive

CATEGORIA_DISCO = "EVENTO_DISCO"
CATEGORIA_ENERGIA = "ENERGIA"
HORAS_ALERTA = 24
MAX_ITENS_NO_ALERTA = 3


def _quantidade(detalhe: Optional[str]) -> int:
    achado = re.match(r"(\d+)x", detalhe or "")
    return int(achado.group(1)) if achado else 1


def _classificar(evento) -> Tuple[str, str]:
    if evento.categoria == "energia":
        return CATEGORIA_ENERGIA, "INESPERADO"
    return CATEGORIA_DISCO, "GRAVE" if evento.grave else "AVISO"


def registrar(db: Session, machine_id: UUID, eventos: Iterable, agora: datetime) -> int:
    """Cria ou atualiza um registro por grupo de eventos. Não faz commit. Devolve quantos grupos recebeu."""
    recebidos = {e.chave: e for e in eventos}
    if not recebidos:
        return 0
    chaves = list(recebidos)
    existentes = {}
    for i in range(0, len(chaves), 500):
        for linha in db.query(HistoricoEvento).filter(
                HistoricoEvento.machine_id == machine_id,
                HistoricoEvento.categoria.in_((CATEGORIA_DISCO, CATEGORIA_ENERGIA)),
                HistoricoEvento.item.in_(chaves[i:i + 500])).all():
            existentes[(linha.categoria, linha.item)] = linha

    for chave, evento in recebidos.items():
        categoria, estado = _classificar(evento)
        inicio = min(para_utc_naive(evento.primeiro), agora)
        fim = max(inicio, min(para_utc_naive(evento.ultimo), agora))
        linha = existentes.get((categoria, chave))
        quantidade = evento.quantidade
        if linha is None:
            linha = HistoricoEvento(machine_id=machine_id, categoria=categoria, item=chave, inicio=inicio, fim=fim)
            db.add(linha)
        else:
            linha.inicio = min(para_utc_naive(linha.inicio), inicio)
            linha.fim = max(para_utc_naive(linha.fim or fim), fim)
            quantidade = max(quantidade, _quantidade(linha.detalhe))
        linha.estado = estado
        linha.item_nome = evento.titulo[:255]
        linha.detalhe = f"{quantidade}x · {evento.mensagem}"[:500]
    db.flush()
    return len(recebidos)


def alerta_de_disco(db: Session, machine: Machine, agora: datetime) -> Optional[Tuple[str, str]]:
    """(título, mensagem) quando o Windows registrou erro grave de disco ou NTFS nas últimas HORAS_ALERTA horas."""
    graves = db.query(HistoricoEvento).filter(
        HistoricoEvento.machine_id == machine.id, HistoricoEvento.categoria == CATEGORIA_DISCO,
        HistoricoEvento.estado == "GRAVE", HistoricoEvento.fim >= agora - timedelta(hours=HORAS_ALERTA),
    ).order_by(HistoricoEvento.fim.desc()).all()
    if not graves:
        return None
    totais: dict = {}
    for linha in graves:
        nome = linha.item_nome or "Erro de disco"
        totais[nome] = totais.get(nome, 0) + _quantidade(linha.detalhe)
    maiores = sorted(totais.items(), key=lambda t: -t[1])
    lista = "; ".join(f"{nome}: {n} vez(es)" for nome, n in maiores[:MAX_ITENS_NO_ALERTA])
    if len(maiores) > MAX_ITENS_NO_ALERTA:
        lista += f"; e mais {len(maiores) - MAX_ITENS_NO_ALERTA} tipo(s)"
    ultimo = para_utc_naive(graves[0].fim) + timedelta(minutes=OFFSET_UTC_PADRAO_MIN)
    return (
        f"Erros de disco no Windows de '{machine.name}'",
        f"O Windows do servidor '{machine.name}' registrou erros de disco nas últimas {HORAS_ALERTA} h: {lista}. "
        f"Último em {ultimo:%d/%m %H:%M} (horário de Brasília). Detalhes no Histórico da máquina.",
    )
