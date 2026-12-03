"""Contexto de dados dos widgets (máquinas do Cliente ou da Visão Geral) e auxiliares comuns de datas e backups."""
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Dict, List, Optional
from uuid import UUID

from sqlalchemy.orm import Session, selectinload
from sqlalchemy.orm.attributes import set_committed_value

from auth import Contexto
from models import Backup, Customer, Machine, NVR
from services.datas import para_utc_naive
from services.escopo import filtrar_maquinas as restringir_maquinas, filtrar_por_conta

PERIODO_HORAS = {"24h": 24, "7d": 168, "30d": 720}


@dataclass
class ContextoDados:
    db: Session
    customer: Optional[Customer]  # None na Visão Geral (junta os Clientes da conta)
    maquinas: List[Machine]       # só as máquinas ATIVAS do escopo, com equipamentos já carregados
    periodo: str                  # filtro global: "24h" | "7d" | "30d"
    agora: datetime               # utcnow naive
    publico: bool = False         # True quando os dados vão para o link público (esconde o que expõe o local)


def carregar_contexto(db: Session, customer: Customer, periodo: str, publico: bool = False) -> ContextoDados:
    """Máquinas ativas do Cliente, na ordem da fila."""
    maquinas = (
        db.query(Machine)
        .options(selectinload(Machine.equipamentos))
        .filter(Machine.customer_id == customer.id, Machine.active == True)  # noqa: E712
        .order_by(Machine.queue_order, Machine.name)
        .all()
    )
    return ContextoDados(
        db=db,
        customer=customer,
        maquinas=maquinas,
        periodo=periodo,
        agora=datetime.utcnow(),
        publico=publico,
    )


def carregar_contexto_visao_geral(db: Session, ctx: Contexto, periodo: str) -> ContextoDados:
    """Máquinas ativas de todos os Clientes que o usuário vê (conta do contexto e máquinas liberadas a ele)."""
    consulta = db.query(Machine).options(selectinload(Machine.equipamentos), selectinload(Machine.customer))
    consulta = filtrar_por_conta(consulta.filter(Machine.active == True), Machine.conta_id, ctx)  # noqa: E712
    # populate_existing: relê o nome original se a sessão já tinha a máquina (senão o prefixo abaixo dobraria)
    maquinas = restringir_maquinas(consulta, Machine.id, ctx).populate_existing().all()
    maquinas.sort(key=lambda m: ((m.customer.name if m.customer else "").lower(), m.name.lower()))
    for m in maquinas:
        # Com vários Clientes juntos, o nome da máquina leva o do Cliente. set_committed_value não marca a linha
        # como alterada: nada disto vai para o banco.
        if m.customer is not None:
            set_committed_value(m, "name", f"{m.customer.name} · {m.name}")
    return ContextoDados(db=db, customer=None, maquinas=maquinas, periodo=periodo, agora=datetime.utcnow())


def filtrar_maquinas(ctx: ContextoDados, ids: List[UUID]) -> List[Machine]:
    """Máquinas do contexto com os ids pedidos (lista vazia = todas)."""
    if not ids:
        return ctx.maquinas
    id_set = set(ids)
    return [m for m in ctx.maquinas if m.id in id_set]


def equipamentos_ativos(maquina: Machine) -> List[NVR]:
    return [e for e in maquina.equipamentos if e.active]


def iso(dt: Optional[datetime]) -> Optional[str]:
    """Data em UTC no formato ISO com "Z" (mantém as frações de segundo); None ou vazia voltam None."""
    if not dt:
        return None
    return para_utc_naive(dt).isoformat() + "Z"


def segundos_desde(agora: datetime, dt: Optional[datetime]) -> Optional[int]:
    """Segundos de `dt` até `agora` (nunca negativo); None se não há data."""
    if dt is None:
        return None
    return max(0, int((para_utc_naive(agora) - para_utc_naive(dt)).total_seconds()))


def ultimo_backup_por_maquina(ctx: ContextoDados) -> Dict[UUID, Backup]:
    """Último backup (dos últimos 45 dias) de cada máquina do contexto."""
    if not ctx.maquinas:
        return {}
    maq_ids = [m.id for m in ctx.maquinas]
    limite = ctx.agora - timedelta(days=45)
    rows = (
        ctx.db.query(Backup)
        .filter(Backup.machine_id.in_(maq_ids), Backup.created_at >= limite)
        .order_by(Backup.created_at.desc())
        .all()
    )
    resultado: Dict[UUID, Backup] = {}
    for b in rows:
        resultado.setdefault(b.machine_id, b)
    return resultado


def status_equipamento(backup: Optional[Backup], nome: str) -> Optional[str]:
    """Status do equipamento (pelo nome) no relatório do backup."""
    if backup is None or not isinstance(backup.nvr_results, list):
        return None
    for item in backup.nvr_results:
        if isinstance(item, dict) and item.get("nome") == nome:
            return item.get("status")
    return None
