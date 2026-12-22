"""Visão Geral personalizável: cada usuário monta a dele, com a mesma grade e os mesmos componentes do Dashboard por
Cliente, somando os Clientes que ele vê. O escopo (conta e máquinas liberadas) vem sempre do contexto: ids salvos no
layout só filtram dentro do que o usuário já enxerga.

Padrão da conta (desde 22/12/2026): o super admin, numa conta de cliente, monta a Visão Geral da conta antes de
entregá-la; quem ainda não salvou a sua abre essa, e o "Restaurar padrão" do usuário volta para ela. Quem já tinha a
sua continua com ela até o super admin aplicar o padrão a ele ("Aplicar aos usuários", desde 22/12/2026), que apaga a
Visão Geral própria dos usuários escolhidos."""
from typing import List, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel
from sqlalchemy.orm import Session

from auth import Contexto, exigir_super_admin, get_contexto, get_contexto_preferencia
from database import get_db
from models import Customer, Machine, Usuario, VisaoGeralDashboard
from routers.auth_router import preferencias_de_tela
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


def _exigir_personalizar(db: Session, ctx: Contexto) -> None:
    """VISUALIZADOR/LEITURA com o "Personalizar" desligado no cadastro não muda a própria Visão Geral (403)."""
    if not preferencias_de_tela(db, ctx)[1]:
        raise HTTPException(status_code=403, detail="Seu usuário não pode personalizar a Visão Geral. Fale com o administrador da conta.")


@router.put("/dashboard", response_model=LayoutSalvoResposta)
def save_visao_geral_dashboard(
    body: SalvarLayoutEntrada, db: Session = Depends(get_db), ctx: Contexto = Depends(get_contexto_preferencia)
):
    """Salva a Visão Geral do usuário conectado (só a dele), com controle de versão."""
    _exigir_personalizar(db, ctx)
    linha = _salva(db, ctx)
    if body.version != (linha.version if linha else 1):
        raise HTTPException(status_code=409, detail="A Visão Geral foi alterada em outro lugar. Recarregue antes de salvar.")
    return _gravar(db, ctx, linha, body.layout)


class UsuarioDaConta(BaseModel):
    id: UUID
    nome: str
    email: str
    papel: str
    ativo: bool
    # Tem Visão Geral própria salva (então não vê o padrão da conta)
    personalizada: bool


class AplicarPadraoEntrada(BaseModel):
    usuarios: List[UUID]


class AplicarPadraoResposta(BaseModel):
    aplicados: int  # usuários que tinham Visão Geral própria e passaram a ver o padrão


def _exigir_padrao_da_conta(db: Session, ctx: Contexto) -> None:
    if not _edita_padrao_da_conta(db, ctx):
        raise HTTPException(status_code=400, detail="Entre numa conta de cliente para aplicar a Visão Geral padrão dela.")


@router.get("/dashboard/usuarios-da-conta", response_model=List[UsuarioDaConta])
def listar_usuarios_visao_geral(db: Session = Depends(get_db), ctx: Contexto = Depends(exigir_super_admin)):
    """Só o super admin, numa conta de cliente: os usuários da conta e se cada um tem Visão Geral própria (quem tem
    não vê o padrão da conta até ele ser aplicado)."""
    _exigir_padrao_da_conta(db, ctx)
    usuarios = db.query(Usuario).filter(Usuario.conta_id == ctx.conta_id).order_by(Usuario.nome).all()
    chaves = {c for (c,) in db.query(VisaoGeralDashboard.chave).filter(VisaoGeralDashboard.conta_id == ctx.conta_id)}
    return [UsuarioDaConta(id=u.id, nome=u.nome, email=u.email, papel=u.papel, ativo=u.ativo,
                           personalizada=f"{u.id}:{ctx.conta_id}" in chaves) for u in usuarios]


@router.post("/dashboard/aplicar-padrao", response_model=AplicarPadraoResposta)
def aplicar_padrao_visao_geral(body: AplicarPadraoEntrada, db: Session = Depends(get_db),
                               ctx: Contexto = Depends(exigir_super_admin)):
    """Só o super admin, numa conta de cliente: apaga a Visão Geral própria dos usuários escolhidos da conta, que
    passam a ver o padrão da conta na hora (e podem montar a sua de novo depois). Usuário de outra conta é ignorado.
    Recusa (409) enquanto a conta não tiver um padrão salvo."""
    _exigir_padrao_da_conta(db, ctx)
    if _padrao_da_conta(db, ctx) is None:
        raise HTTPException(status_code=409, detail="Salve a Visão Geral padrão da conta antes de aplicá-la aos usuários.")
    ids = {u for (u,) in db.query(Usuario.id).filter(Usuario.conta_id == ctx.conta_id, Usuario.id.in_(body.usuarios))}
    if not ids:
        return AplicarPadraoResposta(aplicados=0)
    chaves = [f"{u}:{ctx.conta_id}" for u in ids]
    aplicados = db.query(VisaoGeralDashboard).filter(VisaoGeralDashboard.chave.in_(chaves)).delete(
        synchronize_session=False)
    db.commit()
    return AplicarPadraoResposta(aplicados=aplicados)


@router.post("/dashboard/restore-default", response_model=LayoutSalvoResposta)
def restore_visao_geral_default(db: Session = Depends(get_db), ctx: Contexto = Depends(get_contexto_preferencia)):
    """Volta a Visão Geral do usuário conectado ao padrão da conta (ou ao geral, se a conta não tiver um). O super
    admin, no padrão da conta, volta ao padrão geral."""
    _exigir_personalizar(db, ctx)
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
