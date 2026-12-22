"""Visão Geral personalizável: cada usuário monta a dele, com a mesma grade e os mesmos componentes do Dashboard por
Cliente, somando os Clientes que ele vê. O escopo (conta e máquinas liberadas) vem sempre do contexto: ids salvos no
layout só filtram dentro do que o usuário já enxerga.

Padrão da conta (desde 22/12/2026): o super admin, numa conta de cliente, monta a Visão Geral da conta antes de
entregá-la; quem ainda não salvou a sua abre essa, e o "Restaurar padrão" do usuário volta para ela."""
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
from services.contas import obter_conta_plataforma_id
from services.escopo import filtrar_maquinas, filtrar_por_conta

router = APIRouter(prefix="/api/v1/visao-geral", tags=["Dashboards"])


def _chave(ctx: Contexto) -> str:
    """Chave da Visão Geral salva: uma por usuário e conta (login legado = "legado")."""
    return f"{ctx.usuario_id or 'legado'}:{ctx.conta_id or ''}"


def _chave_padrao_da_conta(conta_id) -> str:
    return f"conta:{conta_id}"


def _edita_padrao_da_conta(db: Session, ctx: Contexto) -> bool:
    """Super admin numa conta de cliente (não a da plataforma): a Visão Geral que ele vê e salva é o padrão da conta."""
    return bool(ctx.super_admin and ctx.conta_id and ctx.conta_id != obter_conta_plataforma_id(db))


def _padrao_da_conta(db: Session, ctx: Contexto) -> Optional[VisaoGeralDashboard]:
    """Visão Geral padrão da conta do contexto (None enquanto o super admin não montar uma)."""
    if not ctx.conta_id:
        return None
    return db.query(VisaoGeralDashboard).filter(
        VisaoGeralDashboard.chave == _chave_padrao_da_conta(ctx.conta_id)).first()


def _salva(db: Session, ctx: Contexto) -> Optional[VisaoGeralDashboard]:
    """Visão Geral que o contexto edita: a do usuário (None enquanto ele não salvar) ou, para o super admin numa conta
    de cliente, o padrão da conta."""
    if _edita_padrao_da_conta(db, ctx):
        return _padrao_da_conta(db, ctx)
    return db.query(VisaoGeralDashboard).filter(VisaoGeralDashboard.chave == _chave(ctx)).first()


def _exibida(db: Session, ctx: Contexto) -> tuple:
    """(linha editada, linha exibida): sem a sua, o usuário vê o padrão da conta (ou o padrão geral, se não houver)."""
    linha = _salva(db, ctx)
    return linha, (linha or _padrao_da_conta(db, ctx))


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
        if _edita_padrao_da_conta(db, ctx):
            linha = VisaoGeralDashboard(chave=_chave_padrao_da_conta(ctx.conta_id), usuario_id=None,
                                        conta_id=ctx.conta_id, version=1)
        else:
            linha = VisaoGeralDashboard(chave=_chave(ctx), usuario_id=ctx.usuario_id, conta_id=ctx.conta_id, version=1)
        db.add(linha)
    linha.layout = layout.model_dump(mode="json")
    linha.version = (linha.version or 1) + 1
    db.commit()
    db.refresh(linha)
    return LayoutSalvoResposta(layout=_completo(db, ctx, linha), version=linha.version)


@router.get("/dashboard", response_model=VisaoGeralResposta)
def get_visao_geral_dashboard(response: Response, db: Session = Depends(get_db), ctx: Contexto = Depends(get_contexto)):
    """Layout da Visão Geral do usuário conectado (o padrão da conta, ou o geral, enquanto ele não salvar o dele).
    A versão é sempre a da linha que ele edita: quem vê o padrão da conta salva a sua a partir da versão 1."""
    response.headers["Cache-Control"] = "no-store"
    linha, exibida = _exibida(db, ctx)
    return VisaoGeralResposta(
        layout=_completo(db, ctx, exibida),
        version=linha.version if linha else 1,
        salvo=exibida is not None,
        padrao_da_conta=linha is None and exibida is not None,
        editando_padrao_da_conta=_edita_padrao_da_conta(db, ctx),
    )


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
    """Volta a Visão Geral do usuário conectado ao padrão da conta (ou ao geral, se a conta não tiver um). O super
    admin, no padrão da conta, volta ao padrão geral."""
    padrao = None if _edita_padrao_da_conta(db, ctx) else _padrao_da_conta(db, ctx)
    layout = layout_do_banco(padrao, layout_padrao_visao_geral) if padrao else layout_padrao_visao_geral()
    return _gravar(db, ctx, _salva(db, ctx), layout)


@router.get("/dashboard/data", response_model=DadosResposta)
def get_visao_geral_data(response: Response, db: Session = Depends(get_db), ctx: Contexto = Depends(get_contexto)):
    """Dados dos componentes da Visão Geral salva."""
    response.headers["Cache-Control"] = "no-store"
    return montar_dados_visao_geral(db, ctx, _layout(_exibida(db, ctx)[1]))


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
