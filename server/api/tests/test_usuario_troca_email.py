"""Troca de e-mail de usuários e super admins (apenas ADMIN/SUPER_ADMIN) com senha padrão 'senha12345'."""
import uuid

import pytest
from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import JSON, create_engine
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from auth import (
    Contexto,
    create_access_token_usuario,
    exigir_admin_conta,
    exigir_super_admin,
    get_contexto,
    get_contexto_sem_bloqueio,
)
from database import Base
from models import Conta, Usuario, UsuarioMaquina
from routers.auth_router import LoginRequest, TrocarSenhaRequest, login, trocar_senha
from routers.conta import atualizar_usuario
from routers.contas_admin import atualizar_super_admin
from schemas import SuperAdminUpdate, UsuarioUpdate
from services import senhas


_TABELAS = [Base.metadata.tables[n] for n in ("settings", "contas", "clients", "usuarios", "usuario_maquinas")]


@pytest.fixture()
def cenario():
    engine_local = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    SessionLocalTeste = sessionmaker(autocommit=False, autoflush=False, bind=engine_local)
    tipos_originais = []
    for tabela in _TABELAS:
        for coluna in tabela.columns:
            if isinstance(coluna.type, ARRAY):
                tipos_originais.append((coluna, coluna.type))
                coluna.type = JSON()
    Base.metadata.create_all(bind=engine_local, tables=_TABELAS)
    db = SessionLocalTeste()

    conta_a = Conta(id=uuid.uuid4(), nome="Conta A", tipo="INTEGRADOR", ativo=True)
    conta_b = Conta(id=uuid.uuid4(), nome="Conta B", tipo="INTEGRADOR", ativo=True)
    db.add_all([conta_a, conta_b])
    db.flush()

    super_admin = Usuario(
        id=uuid.uuid4(), nome="Super Admin", email="super@trilan.com.br",
        senha_hash=senhas.gerar_hash("SenhaSuper#123"), papel="SUPER_ADMIN",
        conta_id=None, ativo=True, token_versao=1,
    )
    admin_a = Usuario(
        id=uuid.uuid4(), nome="Admin A", email="admin@a.com.br",
        senha_hash=senhas.gerar_hash("SenhaAdmin#123"), papel="ADMIN",
        conta_id=conta_a.id, ativo=True, token_versao=1,
    )
    leitor_a = Usuario(
        id=uuid.uuid4(), nome="Leitor A", email="leitor@a.com.br",
        senha_hash=senhas.gerar_hash("SenhaLeitor#123"), papel="LEITURA",
        conta_id=conta_a.id, ativo=True, token_versao=1,
    )
    vis_a = Usuario(
        id=uuid.uuid4(), nome="Vis A", email="vis@a.com.br",
        senha_hash=senhas.gerar_hash("SenhaVis#1234"), papel="VISUALIZADOR",
        conta_id=conta_a.id, ativo=True, token_versao=1,
    )
    admin_b = Usuario(
        id=uuid.uuid4(), nome="Admin B", email="admin@b.com.br",
        senha_hash=senhas.gerar_hash("SenhaAdminB#1"), papel="ADMIN",
        conta_id=conta_b.id, ativo=True, token_versao=1,
    )
    db.add_all([super_admin, admin_a, leitor_a, vis_a, admin_b])
    db.commit()
    try:
        yield db, conta_a, conta_b, super_admin, admin_a, leitor_a, vis_a, admin_b
    finally:
        db.close()
        engine_local.dispose()
        for coluna, tipo_original in tipos_originais:
            coluna.type = tipo_original


class _Credenciais:
    def __init__(self, token: str):
        self.credentials = token


class _Pedido:
    method = "PUT"
    headers = {}
    client = type("C", (), {"host": "127.0.0.1"})()
    url = type("U", (), {"path": "/api/v1/conta/usuarios"})()


def _ctx_usuario(db, usuario: Usuario, x_conta_id: str | None = None, method: str = "PUT") -> Contexto:
    token = create_access_token_usuario(usuario)
    req = _Pedido()
    req.method = method
    return get_contexto(request=req, credentials=_Credenciais(token), x_conta_id=x_conta_id, db=db)


def test_admin_troca_email_aplica_senha_padrao_e_usuario_troca_depois(cenario):
    db, conta_a, _, _, admin_a, leitor_a, _, _ = cenario
    ctx = exigir_admin_conta(_ctx_usuario(db, admin_a))

    versao_antes = leitor_a.token_versao
    resp = atualizar_usuario(
        leitor_a.id,
        UsuarioUpdate(email="  Novo.Leitor@A.com.br "),
        ctx=ctx,
        db=db,
    )
    assert resp.email == "novo.leitor@a.com.br"
    assert leitor_a.token_versao == versao_antes + 1
    assert senhas.conferir(senhas.SENHA_PADRAO_TROCA_EMAIL, leitor_a.senha_hash)
    assert senhas.SENHA_PADRAO_TROCA_EMAIL == "senha12345"
    assert not senhas.conferir("SenhaLeitor#123", leitor_a.senha_hash)

    # Login com novo e-mail e senha padrão funciona, e o usuário muda a senha se quiser
    token_resp = login(LoginRequest(email="novo.leitor@a.com.br", password="senha12345"), request=_Pedido(), db=db)
    ctx_leitor = get_contexto_sem_bloqueio(credentials=_Credenciais(create_access_token_usuario(leitor_a)), x_conta_id=None, db=db)
    novo_token = trocar_senha(
        TrocarSenhaRequest(senha_atual="senha12345", senha_nova="MinhaSenhaNova#99"),
        ctx=ctx_leitor,
        db=db,
    )
    assert token_resp.access_token and novo_token.access_token
    db.refresh(leitor_a)
    assert senhas.conferir("MinhaSenhaNova#99", leitor_a.senha_hash)


def test_admin_troca_email_com_senha_personalizada_e_manter_email_nao_reseta(cenario):
    db, _, _, _, admin_a, leitor_a, vis_a, _ = cenario
    ctx = exigir_admin_conta(_ctx_usuario(db, admin_a))

    # Troca e-mail + senha informada explicitamente -> usa a senha informada
    atualizar_usuario(
        leitor_a.id,
        UsuarioUpdate(email="leitor.custom@a.com.br", senha="SenhaCustom#123"),
        ctx=ctx,
        db=db,
    )
    assert senhas.conferir("SenhaCustom#123", leitor_a.senha_hash)
    assert not senhas.conferir("senha12345", leitor_a.senha_hash)

    # Alterar apenas nome (ou enviar o mesmo e-mail) NÃO redefine senha nem token_versao
    versao_vis = vis_a.token_versao
    atualizar_usuario(
        vis_a.id,
        UsuarioUpdate(nome="Vis A Renomeado", email="VIS@A.COM.BR"),
        ctx=ctx,
        db=db,
    )
    assert vis_a.nome == "Vis A Renomeado"
    assert vis_a.token_versao == versao_vis
    assert senhas.conferir("SenhaVis#1234", vis_a.senha_hash)


def test_nao_admin_bloqueado_e_validacoes_de_conflito_e_conta(cenario):
    db, conta_a, _, _, admin_a, leitor_a, vis_a, admin_b = cenario

    for usuario_comum in (leitor_a, vis_a):
        with pytest.raises(HTTPException) as erro:
            exigir_admin_conta(_ctx_usuario(db, usuario_comum, method="GET"))
        assert erro.value.status_code == 403

        with pytest.raises(HTTPException) as erro_sa:
            exigir_super_admin(_ctx_usuario(db, usuario_comum))
        assert erro_sa.value.status_code == 403

    with pytest.raises(HTTPException) as erro_sa_admin:
        exigir_super_admin(_ctx_usuario(db, admin_a))
    assert erro_sa_admin.value.status_code == 403

    ctx_a = exigir_admin_conta(_ctx_usuario(db, admin_a))
    # Outra conta -> 404 (REGRA-010)
    with pytest.raises(HTTPException) as erro_404:
        atualizar_usuario(admin_b.id, UsuarioUpdate(email="x@a.com.br"), ctx=ctx_a, db=db)
    assert erro_404.value.status_code == 404

    # E-mail duplicado -> 409
    with pytest.raises(HTTPException) as erro_409:
        atualizar_usuario(leitor_a.id, UsuarioUpdate(email="vis@a.com.br"), ctx=ctx_a, db=db)
    assert erro_409.value.status_code == 409

    # E-mail vazio ou inválido -> ValidationError (422)
    with pytest.raises(ValidationError):
        UsuarioUpdate(email="   ")
    with pytest.raises(ValidationError):
        SuperAdminUpdate(email="invalido")


def test_super_admin_troca_email_usuario_de_conta_e_super_admin(cenario):
    db, conta_a, _, super_admin, admin_a, _, vis_a, _ = cenario

    # SUPER_ADMIN operando dentro de uma conta (via X-Conta-ID)
    ctx_conta = exigir_admin_conta(_ctx_usuario(db, super_admin, x_conta_id=str(conta_a.id)))
    atualizar_usuario(vis_a.id, UsuarioUpdate(email="vis.super@a.com.br"), ctx=ctx_conta, db=db)
    assert vis_a.email == "vis.super@a.com.br"
    assert senhas.conferir("senha12345", vis_a.senha_hash)

    # SUPER_ADMIN alterando outro SUPER_ADMIN (ou próprio super admin)
    outro_sa = Usuario(
        id=uuid.uuid4(), nome="Outro SA", email="outro@trilan.com.br",
        senha_hash=senhas.gerar_hash("SenhaOutro#123"), papel="SUPER_ADMIN",
        conta_id=None, ativo=True, token_versao=1,
    )
    db.add(outro_sa)
    db.commit()

    ctx_sa = exigir_super_admin(_ctx_usuario(db, super_admin))
    resp = atualizar_super_admin(
        outro_sa.id,
        SuperAdminUpdate(email="outro.novo@trilan.com.br"),
        ctx=ctx_sa,
        db=db,
    )
    assert resp.email == "outro.novo@trilan.com.br"
    assert outro_sa.token_versao == 2
    assert senhas.conferir("senha12345", outro_sa.senha_hash)

    # E-mail duplicado em super admin -> 409
    with pytest.raises(HTTPException) as erro_409:
        atualizar_super_admin(
            outro_sa.id,
            SuperAdminUpdate(email=admin_a.email),
            ctx=ctx_sa,
            db=db,
        )
    assert erro_409.value.status_code == 409
