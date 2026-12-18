"""Histórico de cada máquina (somente leitura). Lógica em services/historico_consulta.py."""
from datetime import date, datetime
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from auth import Contexto, get_contexto
from database import get_db
from services import historico_consulta as consulta
from services.escopo import obter_maquina

router = APIRouter(prefix="/api/v1/machines/{machine_id}/historico", tags=["Histórico"])

_PERIODO = Query("7d", description="24h, 7d, 30d, 90d ou 1a (ignorado quando houver 'de'/'ate')")
_DE = Query(None, description="Data inicial (AAAA-MM-DD, dia de Brasília)")
_ATE = Query(None, description="Data final, inclusive (AAAA-MM-DD)")


@router.get("")
def historico_da_maquina(machine_id: UUID, periodo: str = _PERIODO, de: Optional[date] = _DE,
                         ate: Optional[date] = _ATE, db: Session = Depends(get_db),
                         ctx: Contexto = Depends(get_contexto)):
    """Histórico da máquina no período: disponibilidade e quedas do agente, saúde do servidor, backups e equipamentos."""
    maquina = obter_maquina(db, ctx, machine_id)
    agora = datetime.utcnow()
    return consulta.resumo(db, maquina, consulta.resolver_periodo(periodo, de, ate, agora), agora)


@router.get("/ocorrencias")
def ocorrencias_da_maquina(machine_id: UUID, periodo: str = _PERIODO, de: Optional[date] = _DE,
                           ate: Optional[date] = _ATE,
                           categoria: Optional[str] = Query(None, description="AGENTE, SISTEMA, DISCO, EVENTO_DISCO (erro de disco no log do Windows), ENERGIA (desligamento inesperado), CAMERA, GRAVACAO, HD, ONU, SINAL, ANTENA, CENTRAL, PARTICAO, DISPARO, RAMAL, TRONCO, PABX (telefonia parada) ou LEITURA"),
                           limite: int = Query(300, ge=1, le=consulta.MAX_EVENTOS),
                           db: Session = Depends(get_db), ctx: Contexto = Depends(get_contexto)):
    """Períodos em que algo esteve fora do normal na máquina (quedas, câmeras offline, ONUs, antenas, alarmes, discos)."""
    maquina = obter_maquina(db, ctx, machine_id)
    agora = datetime.utcnow()
    p = consulta.resolver_periodo(periodo, de, ate, agora)
    return consulta.ocorrencias(db, maquina, p["inicio"], p["fim"], agora, categoria=categoria, limite=limite)


@router.get("/equipamentos/{equipamento_id}")
def historico_do_equipamento(machine_id: UUID, equipamento_id: UUID, periodo: str = _PERIODO,
                             de: Optional[date] = _DE, ate: Optional[date] = _ATE, db: Session = Depends(get_db),
                             ctx: Contexto = Depends(get_contexto)):
    """Histórico de um equipamento: gráficos (câmeras, gravador, OLT, antenas, alarmes, PABX), ocorrências e ONUs."""
    maquina = obter_maquina(db, ctx, machine_id)
    agora = datetime.utcnow()
    return consulta.historico_equipamento(db, maquina, equipamento_id,
                                          consulta.resolver_periodo(periodo, de, ate, agora), agora)


@router.get("/equipamentos/{equipamento_id}/onu")
def historico_da_onu(machine_id: UUID, equipamento_id: UUID,
                     chave: str = Query(..., max_length=200, description="Chave da ONU (campo 'chave' da lista do equipamento)"),
                     periodo: str = _PERIODO, de: Optional[date] = _DE, ate: Optional[date] = _ATE,
                     db: Session = Depends(get_db), ctx: Contexto = Depends(get_contexto)):
    """Sinal por dia e quedas de uma ONU no período."""
    maquina = obter_maquina(db, ctx, machine_id)
    agora = datetime.utcnow()
    return consulta.historico_onu(db, maquina, equipamento_id, chave,
                                  consulta.resolver_periodo(periodo, de, ate, agora), agora)
