"""Visão Geral personalizável: cada usuário monta a dele, com a mesma grade e os mesmos componentes do Dashboard por
Cliente, somando os Clientes que ele vê. O escopo (conta e máquinas liberadas) vem sempre do contexto: ids salvos no
layout só filtram dentro do que o usuário já enxerga."""
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy.orm import Session

from auth import Contexto, get_contexto, get_contexto_preferencia
from database import get_db
from models import Customer, Machine, VisaoGeralDashboard
from services import consultas
from services.dashboards.dados import listar_opcoes_visao_geral, montar_dados_visao_geral
from services.dashboards.esquemas import (
    DadosResposta,
    LayoutSalvoResposta,
    OpcoesResposta,
    PreviaEntrada,
    SalvarLayoutEntrada,
    VisaoGeralResposta,
)
from services.dashboards.layout import completar_com_maquinas, layout_do_banco, layout_padrao_visao_geral
from services.escopo import filtrar_maquinas, filtrar_por_conta

router = APIRouter(prefix="/api/v1/visao-geral", tags=["Dashboards"])


def _chave(ctx: Contexto) -> str:
    """Chave da Visão Geral salva: uma por usuário e conta (login legado = "legado")."""
    return f"{ctx.usuario_id or 'legado'}:{ctx.conta_id or ''}"


def _salva(db: Session, ctx: Contexto) -> Optional[VisaoGeralDashboard]:
    """Visão Geral salva pelo usuário do contexto (None enquanto ele não salvar)."""
    return db.query(VisaoGeralDashboard).filter(VisaoGeralDashboard.chave == _chave(ctx)).first()


def _layout(linha: Optional[VisaoGeralDashboard]):
    """Layout salvo ou o padrão."""
    return layout_do_banco(linha, layout_padrao_visao_geral) if linha else layout_padrao_visao_geral()


def _completo(db: Session, ctx: Contexto, linha: Optional[VisaoGeralDashboard]):
    """O layout do usuário com um box para cada máquina que ele vê."""
    consulta = db.query(Machine.id).outerjoin(Customer, Machine.customer_id == Customer.id)
    consulta = filtrar_maquinas(filtrar_por_conta(consulta, Machine.conta_id, ctx), Machine.id, ctx)
    ids = [i for (i,) in consulta.order_by(Customer.name, Machine.name).all()]
    return completar_com_maquinas(_layout(linha), ids)


def _gravar(db: Session, ctx: Contexto, linha: Optional[VisaoGeralDashboard], layout) -> LayoutSalvoResposta:
    """Grava o layout (cria a linha na primeira vez) e sobe a versão."""
    if linha is None:
        linha = VisaoGeralDashboard(chave=_chave(ctx), usuario_id=ctx.usuario_id, conta_id=ctx.conta_id, version=1)
        db.add(linha)
    linha.layout = layout.model_dump(mode="json")
    linha.version = (linha.version or 1) + 1
    db.commit()
    db.refresh(linha)
    return LayoutSalvoResposta(layout=_completo(db, ctx, linha), version=linha.version)


@router.get("/dashboard", response_model=VisaoGeralResposta)
def get_visao_geral_dashboard(response: Response, db: Session = Depends(get_db), ctx: Contexto = Depends(get_contexto)):
    """Layout da Visão Geral do usuário conectado (o padrão enquanto ele não salvar o dele)."""
    response.headers["Cache-Control"] = "no-store"
    linha = _salva(db, ctx)
    return VisaoGeralResposta(layout=_completo(db, ctx, linha), version=linha.version if linha else 1, salvo=linha is not None)


@router.put("/dashboard", response_model=LayoutSalvoResposta)
def save_visao_geral_dashboard(
    body: SalvarLayoutEntrada, db: Session = Depends(get_db), ctx: Contexto = Depends(get_contexto_preferencia)
):
    """Salva a Visão Geral do usuário conectado (só a dele), com controle de versão."""
    linha = _salva(db, ctx)
    if body.version != (linha.version if linha else 1):
        raise HTTPException(status_code=409, detail="A Visão Geral foi alterada em outro lugar. Recarregue antes de salvar.")
    return _gravar(db, ctx, linha, body.layout)


@router.post("/dashboard/restore-default", response_model=LayoutSalvoResposta)
def restore_visao_geral_default(db: Session = Depends(get_db), ctx: Contexto = Depends(get_contexto_preferencia)):
    """Volta a Visão Geral do usuário conectado ao layout padrão."""
    return _gravar(db, ctx, _salva(db, ctx), layout_padrao_visao_geral())


@router.get("/dashboard/data", response_model=DadosResposta)
def get_visao_geral_data(response: Response, db: Session = Depends(get_db), ctx: Contexto = Depends(get_contexto)):
    """Dados dos componentes da Visão Geral salva."""
    response.headers["Cache-Control"] = "no-store"
    return montar_dados_visao_geral(db, ctx, _layout(_salva(db, ctx)))


@router.post("/dashboard/preview", response_model=DadosResposta)
def preview_visao_geral(
    body: PreviaEntrada, response: Response, db: Session = Depends(get_db),
    ctx: Contexto = Depends(get_contexto_preferencia),
):
    """Dados de um layout em rascunho, sem salvar."""
    response.headers["Cache-Control"] = "no-store"
    return montar_dados_visao_geral(db, ctx, body.layout)


@router.get("/dashboard/opcoes", response_model=OpcoesResposta)
def get_visao_geral_opcoes(response: Response, db: Session = Depends(get_db), ctx: Contexto = Depends(get_contexto)):
    """Clientes, máquinas e equipamentos disponíveis para configurar os componentes."""
    response.headers["Cache-Control"] = "no-store"
    return listar_opcoes_visao_geral(db, ctx)


@router.get("/pontos-atencao")
def get_visao_geral_pontos_atencao(response: Response, db: Session = Depends(get_db), ctx: Contexto = Depends(get_contexto)):
    """Pontos de atenção de cada equipamento ativo, por máquina do escopo (box "uma por linha", ao expandir)."""
    response.headers["Cache-Control"] = "no-store"
    return consultas.pontos_de_atencao(db, ctx)
