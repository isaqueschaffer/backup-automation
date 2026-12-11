"""Auditoria: o que usuários e admins alteraram pelo painel (equipamentos, câmeras, máquinas, comandos...).

Lê os eventos de `agent_logs` que têm `usuario` preenchido (gravados por `services.agent_logs.registrar_alteracao`),
sempre limitados às máquinas da conta do contexto (REGRA-010)."""
from datetime import date
from typing import List, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session, joinedload

from auth import Contexto, get_contexto
from database import get_db
from models import AgentLog, Machine, Usuario
from routers._comum import escapar_like, fim_do_dia_brasilia, inicio_do_dia_brasilia
from schemas import AuditoriaItem, PaginatedAuditoria, UsuarioAuditoriaOpcao
from services.agent_logs import DIAS_RETENCAO_AUDITORIA
from services.escopo import filtrar_por_conta

router = APIRouter(prefix="/api/v1/auditoria", tags=["Auditoria"])


def _exigir_acesso(ctx: Contexto) -> None:
    """Só ADMIN da conta e super admin veem quem alterou o quê; VISUALIZADOR e LEITURA não."""
    if ctx.papel in ("LEITURA", "VISUALIZADOR"):
        raise HTTPException(status_code=403, detail="Seu perfil não tem acesso à auditoria.")


def _consulta_base(db: Session, ctx: Contexto):
    """Eventos com usuário (alterações pelo painel) das máquinas da conta do contexto."""
    maquinas = filtrar_por_conta(db.query(Machine.id), Machine.conta_id, ctx)
    return db.query(AgentLog).filter(AgentLog.usuario.isnot(None), AgentLog.machine_id.in_(maquinas))


def _nomes_dos_usuarios(db: Session, ctx: Contexto, usuarios) -> dict:
    """E-mail gravado no evento -> nome do usuário da conta (busca pelo e-mail como veio e em minúsculas)."""
    usuarios = {u for u in usuarios if u}
    if not usuarios:
        return {}
    emails_busca = {u.lower() for u in usuarios} | usuarios
    encontrados = filtrar_por_conta(
        db.query(Usuario).filter(Usuario.email.in_(emails_busca)), Usuario.conta_id, ctx).all()
    mapa = {u.email.lower(): u.nome for u in encontrados}
    mapa.update({u.email: u.nome for u in encontrados})
    return mapa


def _nome_exibido(usuario: str, mapa: dict) -> str:
    """Nome do usuário para a tela; sem cadastro, o próprio e-mail ("admin" do login legado = "Administrador")."""
    return mapa.get(usuario.lower()) or mapa.get(usuario) or ("Administrador" if usuario.lower() == "admin" else usuario)


@router.get("", response_model=PaginatedAuditoria)
def listar_auditoria(
    page: int = Query(1, ge=1),
    size: int = Query(30, ge=1, le=100),
    machine_id: Optional[UUID] = None,
    customer_id: Optional[UUID] = None,
    usuario: Optional[str] = Query(None, max_length=255),
    q: Optional[str] = Query(None, max_length=100),
    date_from: Optional[date] = None,
    date_to: Optional[date] = None,
    db: Session = Depends(get_db),
    ctx: Contexto = Depends(get_contexto),
):
    """Auditoria: quem fez o quê e quando no painel (inclusive ações de IA via MCP), com filtros."""
    _exigir_acesso(ctx)
    consulta = _consulta_base(db, ctx).options(joinedload(AgentLog.machine).joinedload(Machine.customer))

    if machine_id:
        consulta = consulta.filter(AgentLog.machine_id == machine_id)
    if customer_id:
        consulta = consulta.filter(AgentLog.machine_id.in_(db.query(Machine.id).filter(Machine.customer_id == customer_id)))
    if usuario:
        consulta = consulta.filter(AgentLog.usuario == usuario)
    if q:
        consulta = consulta.filter(AgentLog.message.ilike(f"%{escapar_like(q)}%", escape="\\"))
    # Mesma convenção da lista de backups: o dia vai de 00:00 a 23:59 no horário do Brasil (UTC-3)
    if date_from:
        consulta = consulta.filter(AgentLog.created_at >= inicio_do_dia_brasilia(date_from))
    if date_to:
        consulta = consulta.filter(AgentLog.created_at <= fim_do_dia_brasilia(date_to))

    total = consulta.count()
    registros = consulta.order_by(AgentLog.created_at.desc()).offset((page - 1) * size).limit(size).all()

    mapa_nomes = _nomes_dos_usuarios(db, ctx, (r.usuario for r in registros))
    itens: List[AuditoriaItem] = []
    for r in registros:
        maquina = r.machine
        cliente = maquina.customer if maquina else None
        itens.append(AuditoriaItem(
            id=r.id,
            created_at=r.created_at,
            usuario=r.usuario,
            usuario_nome=_nome_exibido(r.usuario or "", mapa_nomes) or "—",
            message=r.message,
            equipamento=r.equipamento,
            machine_id=r.machine_id,
            machine_name=maquina.name if maquina else None,
            customer_id=cliente.id if cliente else None,
            customer_name=cliente.name if cliente else None,
        ))
    return PaginatedAuditoria(
        items=itens, total=total, page=page, pages=(total + size - 1) // size or 1,
        dias_retencao=DIAS_RETENCAO_AUDITORIA,
    )


@router.get("/usuarios", response_model=List[UsuarioAuditoriaOpcao])
def listar_usuarios_da_auditoria(db: Session = Depends(get_db), ctx: Contexto = Depends(get_contexto)):
    """Quem já fez alguma alteração nas máquinas da conta (para o filtro de usuário)."""
    _exigir_acesso(ctx)
    base = _consulta_base(db, ctx).with_entities(AgentLog.usuario).distinct().order_by(AgentLog.usuario)
    usuarios_raw = [u for (u,) in base.all() if u]
    if not usuarios_raw:
        return []
    mapa_nomes = _nomes_dos_usuarios(db, ctx, usuarios_raw)
    resultado = [UsuarioAuditoriaOpcao(usuario=u, nome=_nome_exibido(u, mapa_nomes)) for u in usuarios_raw]
    resultado.sort(key=lambda x: x.nome.lower())
    return resultado
