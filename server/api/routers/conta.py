"""Rotas do inquilino (minha conta e gestão de usuários da conta)."""
from typing import List, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from auth import Contexto, exigir_admin_conta, get_contexto, operacao
from database import get_db
from models import Conta, Machine, Usuario, UsuarioMaquina
from schemas import (
    ContaDetalheResponse,
    RenovacaoResponse,
    UsuarioCreate,
    UsuarioCriadoResponse,
    UsuarioResponse,
    UsuarioUpdate,
)
from services.senha_provisoria import enviar_senha_provisoria
from services.permissoes import GRUPOS_OPERACAO, bloqueadas_da_conta
from services.contas import (
    aplicar_senha_provisoria,
    atualizar_credenciais_usuario,
    contagens_por_conta,
    obter_conta_plataforma_id,
    resumo_da_conta,
)

router = APIRouter(prefix="/api/v1/conta", tags=["Conta"])

_PAPEIS_DA_CONTA = ("ADMIN", "VISUALIZADOR", "LEITURA")


def resposta_com_senha(db: Session, usuario: Usuario, senha: Optional[str], motivo: str) -> UsuarioCriadoResponse:
    """Resposta do cadastro/alteração: com senha gerada, manda o e-mail ao usuário e devolve a senha (uma vez só).
    Usado também pelas rotas do super admin (contas_admin.py)."""
    resposta = UsuarioCriadoResponse.model_validate(usuario)
    if senha:
        resposta.senha_gerada = senha
        resposta.email_enviado = enviar_senha_provisoria(db, usuario, senha, motivo)
    return resposta


def montar_conta_detalhe(conta: Conta, db: Session, plataforma_id: Optional[UUID]) -> ContaDetalheResponse:
    """Resposta completa da conta (também usada pelas rotas do super admin em contas_admin.py)."""
    resumo = resumo_da_conta(conta, plataforma_id)
    cli, mac, usr = contagens_por_conta(db).get(conta.id, (0, 0, 0))
    renovacoes = [RenovacaoResponse.model_validate(r) for r in conta.renovacoes]
    return ContaDetalheResponse(
        **resumo,
        documento=conta.documento,
        email_contato=conta.email_contato,
        telefone=conta.telefone,
        observacoes=conta.observacoes,
        plano_id=conta.plano_id,
        ativo=conta.ativo,
        criado_em=conta.criado_em,
        total_clientes=cli,
        total_maquinas=mac,
        total_usuarios=usr,
        renovacoes=renovacoes,
        operacoes_bloqueadas=[g for g in GRUPOS_OPERACAO if g in bloqueadas_da_conta(conta)],
    )


@router.get("", response_model=ContaDetalheResponse)
def obter_minha_conta(
    ctx: Contexto = Depends(get_contexto),
    db: Session = Depends(get_db),
):
    """Dados da conta do usuário conectado: plano, validade, limites e uso."""
    if not ctx.conta_id or not ctx.conta:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Selecione uma conta.",
        )
    conta = db.query(Conta).filter(Conta.id == ctx.conta_id).first()
    if not conta:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Conta não encontrada.",
        )
    plataforma_id = obter_conta_plataforma_id(db)
    return montar_conta_detalhe(conta, db, plataforma_id)


def _definir_maquinas(db: Session, ctx: Contexto, usuario: Usuario, maquinas) -> None:
    """Grava as máquinas que um VISUALIZADOR/LEITURA vê (todas da conta do admin; outra conta = 400). ADMIN vê todas:
    a lista dele fica vazia."""
    ids = [] if usuario.papel == "ADMIN" else list(dict.fromkeys(maquinas or []))
    if ids:
        validas = {m for (m,) in db.query(Machine.id).filter(Machine.id.in_(ids), Machine.conta_id == ctx.conta_id)}
        if len(validas) != len(ids):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Alguma máquina escolhida não é desta conta.")
    # Mantém os vínculos que continuam (apagar e recriar o mesmo par daria conflito de chave na mesma gravação)
    atuais = {v.machine_id: v for v in usuario.maquinas_vinculo}
    usuario.maquinas_vinculo = [atuais.get(m) or UsuarioMaquina(machine_id=m) for m in ids]


@router.get("/usuarios", response_model=List[UsuarioResponse])
def listar_usuarios(
    ctx: Contexto = Depends(exigir_admin_conta),
    db: Session = Depends(get_db),
):
    """Lista os usuários do painel desta conta (papel e máquinas liberadas)."""
    return db.query(Usuario).filter(Usuario.conta_id == ctx.conta_id).order_by(Usuario.nome.asc()).all()


@router.post("/usuarios", status_code=status.HTTP_201_CREATED, response_model=UsuarioCriadoResponse, dependencies=[operacao("usuarios")])
def criar_usuario(
    body: UsuarioCreate,
    ctx: Contexto = Depends(exigir_admin_conta),
    db: Session = Depends(get_db),
):
    """Cria um usuário do painel nesta conta, com senha provisória gerada pelo servidor (troca no 1º login)."""
    if body.papel not in _PAPEIS_DA_CONTA:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Papel inválido.")

    email = body.email.strip().lower()
    if db.query(Usuario.id).filter(Usuario.email == email).first():
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="E-mail já cadastrado.")

    usuario = Usuario(
        nome=body.nome,
        email=email,
        senha_hash="",
        papel=body.papel,
        conta_id=ctx.conta_id,
        ativo=True,
        notif_email=body.notif_email if body.notif_email is not None else body.papel == "ADMIN",
        notif_tipos=body.notif_tipos,
        so_visao_geral=body.so_visao_geral and body.papel != "ADMIN",
        pode_personalizar=body.pode_personalizar or body.papel == "ADMIN",
        pode_editar_secoes=body.pode_editar_secoes and body.papel == "VISUALIZADOR",
    )
    senha = aplicar_senha_provisoria(usuario)
    _definir_maquinas(db, ctx, usuario, body.maquinas)
    db.add(usuario)
    db.commit()
    db.refresh(usuario)
    return resposta_com_senha(db, usuario, senha, "novo")


@router.put("/usuarios/{id}", response_model=UsuarioCriadoResponse, dependencies=[operacao("usuarios")])
def atualizar_usuario(
    id: UUID,
    body: UsuarioUpdate,
    ctx: Contexto = Depends(exigir_admin_conta),
    db: Session = Depends(get_db),
):
    """Altera um usuário do painel (nome, e-mail, papel, senha, máquinas liberadas, ativo)."""
    usuario = db.query(Usuario).filter(Usuario.id == id, Usuario.conta_id == ctx.conta_id).first()
    if not usuario:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Usuário não encontrado.")

    novo_papel = body.papel if body.papel is not None else usuario.papel
    novo_ativo = body.ativo if body.ativo is not None else usuario.ativo

    # Se for mudar papel para VISUALIZADOR/LEITURA ou ativo para False, verifica se resta ao menos um ADMIN ativo
    deixa_de_ser_admin_ativo = novo_papel != "ADMIN" or novo_ativo is not True
    if usuario.papel == "ADMIN" and usuario.ativo is True and deixa_de_ser_admin_ativo:
        admin_ativos_restantes = db.query(Usuario).filter(
            Usuario.conta_id == ctx.conta_id,
            Usuario.papel == "ADMIN",
            Usuario.ativo == True,  # noqa: E712
            Usuario.id != usuario.id,
        ).count()
        if admin_ativos_restantes == 0:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="A conta precisa de pelo menos um administrador ativo.",
            )

    email_antes = usuario.email
    mudou_seguranca, senha = atualizar_credenciais_usuario(
        db,
        usuario,
        email_informado="email" in body.model_fields_set,
        novo_email=body.email,
        redefinir_senha=body.redefinir_senha,
    )

    if body.papel is not None and body.papel != usuario.papel:
        if body.papel not in _PAPEIS_DA_CONTA:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Papel inválido.")
        usuario.papel = body.papel
        mudou_seguranca = True

    if body.ativo is not None and body.ativo != usuario.ativo:
        usuario.ativo = body.ativo
        mudou_seguranca = True

    if mudou_seguranca:
        usuario.token_versao += 1

    if "nome" in body.model_fields_set and body.nome is not None:
        usuario.nome = body.nome

    if body.notif_email is not None:
        usuario.notif_email = body.notif_email
    if "notif_tipos" in body.model_fields_set:
        usuario.notif_tipos = body.notif_tipos

    if body.so_visao_geral is not None:
        usuario.so_visao_geral = body.so_visao_geral
    if body.pode_personalizar is not None:
        usuario.pode_personalizar = body.pode_personalizar
    if body.pode_editar_secoes is not None:
        usuario.pode_editar_secoes = body.pode_editar_secoes
    if usuario.papel == "ADMIN":
        usuario.so_visao_geral = False
        usuario.pode_personalizar = True
    if usuario.papel != "VISUALIZADOR":
        usuario.pode_editar_secoes = False

    if body.maquinas is not None or usuario.papel == "ADMIN":
        _definir_maquinas(db, ctx, usuario, body.maquinas if body.maquinas is not None else usuario.maquinas)

    db.commit()
    db.refresh(usuario)
    return resposta_com_senha(db, usuario, senha, "email" if usuario.email != email_antes else "redefinida")
