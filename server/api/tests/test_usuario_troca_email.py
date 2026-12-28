"""Troca de e-mail e senha de usuários e super admins (apenas ADMIN/SUPER_ADMIN). Desde 17/12/2026 a troca de e-mail,
o cadastro e o "Redefinir senha" geram uma senha provisória aleatória, trocada no 1º login (antes: "senha12345")."""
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
from routers.conta import atualizar_usuario, criar_usuario
from routers.contas_admin import atualizar_super_admin, criar_super_admin
from schemas import SuperAdminCreate, SuperAdminUpdate, UsuarioCreate, UsuarioUpdate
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


def test_admin_troca_email_gera_senha_provisoria_e_usuario_troca_no_login(cenario):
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
    assert resp.senha_gerada and len(resp.senha_gerada) >= senhas.SENHA_MIN
    assert resp.email_enviado is False  # sem envio de e-mail configurado no teste: a tela mostra a senha
    assert senhas.conferir(resp.senha_gerada, leitor_a.senha_hash)
    assert leitor_a.senha_provisoria is True
    assert not senhas.conferir("SenhaLeitor#123", leitor_a.senha_hash)
    assert not senhas.conferir("senha12345", leitor_a.senha_hash)  # a senha fixa antiga não vale mais

    # Login com a provisória avisa a troca; até trocar, só as rotas da própria sessão atendem
    token_resp = login(LoginRequest(email="novo.leitor@a.com.br", password=resp.senha_gerada), request=_Pedido(), db=db)
    assert token_resp.trocar_senha is True
    with pytest.raises(HTTPException) as bloqueio:
        get_contexto(request=_Pedido(), credentials=_Credenciais(token_resp.access_token), x_conta_id=None, db=db)
    assert bloqueio.value.status_code == 403
    ctx_leitor = get_contexto_sem_bloqueio(credentials=_Credenciais(token_resp.access_token), x_conta_id=None, db=db)
    assert ctx_leitor.senha_provisoria is True

    # A nova precisa ser diferente da provisória
    with pytest.raises(HTTPException) as igual:
        trocar_senha(TrocarSenhaRequest(senha_atual=resp.senha_gerada, senha_nova=resp.senha_gerada), ctx=ctx_leitor, db=db)
    assert igual.value.status_code == 400

    novo_token = trocar_senha(
        TrocarSenhaRequest(senha_atual=resp.senha_gerada, senha_nova="MinhaSenhaNova#99"),
        ctx=ctx_leitor,
        db=db,
    )
    db.refresh(leitor_a)
    assert senhas.conferir("MinhaSenhaNova#99", leitor_a.senha_hash)
    assert leitor_a.senha_provisoria is False and novo_token.trocar_senha is False
    leitura = _Pedido()
    leitura.method = "GET"
    get_contexto(request=leitura, credentials=_Credenciais(novo_token.access_token), x_conta_id=None, db=db)


def test_redefinir_senha_e_manter_email_nao_reseta(cenario):
    db, _, _, _, admin_a, leitor_a, vis_a, _ = cenario
    ctx = exigir_admin_conta(_ctx_usuario(db, admin_a))

    # "Redefinir senha" sem trocar o e-mail -> nova provisória
    versao = leitor_a.token_versao
    resp = atualizar_usuario(leitor_a.id, UsuarioUpdate(redefinir_senha=True), ctx=ctx, db=db)
    assert resp.senha_gerada and senhas.conferir(resp.senha_gerada, leitor_a.senha_hash)
    assert leitor_a.senha_provisoria is True and leitor_a.token_versao == versao + 1

    # Alterar apenas nome (ou enviar o mesmo e-mail) NÃO redefine senha nem token_versao
    versao_vis = vis_a.token_versao
    resp_vis = atualizar_usuario(
        vis_a.id,
        UsuarioUpdate(nome="Vis A Renomeado", email="VIS@A.COM.BR"),
        ctx=ctx,
        db=db,
    )
    assert vis_a.nome == "Vis A Renomeado"
    assert vis_a.token_versao == versao_vis
    assert resp_vis.senha_gerada is None and resp_vis.email_enviado is None
    assert senhas.conferir("SenhaVis#1234", vis_a.senha_hash)
    assert vis_a.senha_provisoria is False


def test_cadastro_gera_senha_provisoria(cenario):
    db, conta_a, _, super_admin, admin_a, _, _, _ = cenario
    ctx = exigir_admin_conta(_ctx_usuario(db, admin_a))
    resp = criar_usuario(UsuarioCreate(nome="Novo", email="novo@a.com.br", papel="LEITURA"), ctx=ctx, db=db)
    novo = db.query(Usuario).filter(Usuario.email == "novo@a.com.br").one()
    assert resp.senha_gerada and senhas.conferir(resp.senha_gerada, novo.senha_hash)
    assert novo.senha_provisoria is True and resp.senha_provisoria is True
    # Senha enviada no corpo (cliente antigo) é ignorada
    resp2 = criar_usuario(UsuarioCreate(nome="Outro", email="outro@a.com.br", papel="ADMIN", senha="Qualquer#12345"),
                          ctx=ctx, db=db)
    outro = db.query(Usuario).filter(Usuario.email == "outro@a.com.br").one()
    assert not senhas.conferir("Qualquer#12345", outro.senha_hash)
    assert senhas.conferir(resp2.senha_gerada, outro.senha_hash)

    ctx_sa = exigir_super_admin(_ctx_usuario(db, super_admin))
    resp_sa = criar_super_admin(SuperAdminCreate(nome="SA Novo", email="sa.novo@trilan.com.br"), ctx=ctx_sa, db=db)
    sa = db.query(Usuario).filter(Usuario.email == "sa.novo@trilan.com.br").one()
    assert sa.senha_provisoria is True and senhas.conferir(resp_sa.senha_gerada, sa.senha_hash)


def test_senha_provisoria_formato_e_aleatoria():
    geradas = {senhas.gerar_senha_provisoria() for _ in range(50)}
    assert len(geradas) == 50
    for senha in geradas:
        senhas.validar_senha_nova(senha)  # passa na regra de senha do painel
        assert len(senha) == 14 and senha.count("-") == 2
        assert not set(senha) & set("0O1lI")


def test_email_da_senha_provisoria_tem_a_senha_e_o_painel():
    from services.senha_provisoria import montar_mensagem
    usuario = Usuario(nome="Maria", email="maria@a.com.br")
    msg = montar_mensagem(usuario, "Abcd-Efgh-Jkmn", "novo", "Trilan <naoresponda@trilan.com.br>")
    texto = msg.get_body(preferencelist=("plain",)).get_content()
    assert "Abcd-Efgh-Jkmn" in texto and "maria@a.com.br" in texto and "http" in texto
    assert msg["To"] == "maria@a.com.br"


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
    r_vis = atualizar_usuario(vis_a.id, UsuarioUpdate(email="vis.super@a.com.br"), ctx=ctx_conta, db=db)
    assert vis_a.email == "vis.super@a.com.br"
    assert senhas.conferir(r_vis.senha_gerada, vis_a.senha_hash) and vis_a.senha_provisoria is True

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
    assert senhas.conferir(resp.senha_gerada, outro_sa.senha_hash) and outro_sa.senha_provisoria is True

    # E-mail duplicado em super admin -> 409
    with pytest.raises(HTTPException) as erro_409:
        atualizar_super_admin(
            outro_sa.id,
            SuperAdminUpdate(email=admin_a.email),
            ctx=ctx_sa,
            db=db,
        )
    assert erro_409.value.status_code == 409


def test_so_visao_geral_vale_para_visualizador_e_leitura_e_nunca_para_admin(cenario):
    """Opção "Só a Visão Geral" (22/12/2026): gravada no cadastro, devolvida no /auth/me e sempre falsa para o ADMIN."""
    from routers.auth_router import get_me

    db, _, _, _, admin_a, leitor_a, vis_a, _ = cenario
    ctx = exigir_admin_conta(_ctx_usuario(db, admin_a))

    assert atualizar_usuario(vis_a.id, UsuarioUpdate(so_visao_geral=True), ctx=ctx, db=db).so_visao_geral is True
    me = get_me(ctx=get_contexto_sem_bloqueio(
        credentials=_Credenciais(create_access_token_usuario(vis_a)), x_conta_id=None, db=db), db=db)
    assert me.so_visao_geral is True

    # Ausente no PUT = não mexe; virar ADMIN desliga
    assert atualizar_usuario(vis_a.id, UsuarioUpdate(nome="Vis A2"), ctx=ctx, db=db).so_visao_geral is True
    assert atualizar_usuario(vis_a.id, UsuarioUpdate(papel="ADMIN", so_visao_geral=True), ctx=ctx, db=db).so_visao_geral is False

    criado = criar_usuario(UsuarioCreate(nome="Só VG", email="sovg@a.com.br", papel="LEITURA", so_visao_geral=True), ctx=ctx, db=db)
    assert criado.so_visao_geral is True
    admin_novo = criar_usuario(UsuarioCreate(nome="Adm", email="adm2@a.com.br", papel="ADMIN", so_visao_geral=True), ctx=ctx, db=db)
    assert admin_novo.so_visao_geral is False

    # O admin que tinha o campo marcado no banco por engano continua vendo tudo
    admin_a.so_visao_geral = True
    db.commit()
    me_admin = get_me(ctx=_ctx_usuario(db, admin_a), db=db)
    assert me_admin.so_visao_geral is False
    assert leitor_a.so_visao_geral is False


def test_pode_editar_secoes_so_para_o_visualizador_marcado(cenario):
    """"Pode editar as seções" (28/12/2026): começa desligado, vale só para o VISUALIZADOR, abaixo do bloqueio do grupo
    da conta e da validade, e não abre nenhuma outra escrita."""
    from auth import get_contexto_secoes, operacao
    from routers.auth_router import get_me

    db, conta_a, _, _, admin_a, leitor_a, vis_a, _ = cenario
    ctx = exigir_admin_conta(_ctx_usuario(db, admin_a))
    exigir_grupo = operacao("secoes", get_contexto_secoes).dependency

    def entrar(usuario, dependencia=get_contexto_secoes):
        return dependencia(request=_Pedido(), credentials=_Credenciais(create_access_token_usuario(usuario)),
                           x_conta_id=None, db=db)

    def recusado(usuario, dependencia=get_contexto_secoes):
        with pytest.raises(HTTPException) as e:
            exigir_grupo(entrar(usuario, dependencia))
        return e.value.status_code == 403

    def me(usuario):
        return get_me(ctx=get_contexto_sem_bloqueio(
            credentials=_Credenciais(create_access_token_usuario(usuario)), x_conta_id=None, db=db), db=db)

    assert recusado(vis_a) and me(vis_a).pode_editar_secoes is False
    assert atualizar_usuario(vis_a.id, UsuarioUpdate(pode_editar_secoes=True, so_visao_geral=True), ctx=ctx, db=db).pode_editar_secoes is True
    assert exigir_grupo(entrar(vis_a)).pode_editar_secoes is True
    assert me(vis_a).pode_editar_secoes is True and me(vis_a).somente_leitura is True
    assert recusado(vis_a, get_contexto)  # o resto continua somente leitura
    assert atualizar_usuario(vis_a.id, UsuarioUpdate(nome="Vis A3"), ctx=ctx, db=db).pode_editar_secoes is True  # ausente = não mexe

    # Bloqueio do grupo na conta (vale também para o admin) e conta suspensa
    assert me(admin_a).pode_editar_secoes is True
    conta_a.operacoes_bloqueadas = ["secoes"]
    db.commit()
    assert recusado(vis_a) and recusado(admin_a)
    assert me(vis_a).pode_editar_secoes is False and me(admin_a).pode_editar_secoes is False
    conta_a.operacoes_bloqueadas, conta_a.ativo = [], False
    db.commit()
    assert recusado(vis_a) and me(vis_a).pode_editar_secoes is False
    conta_a.ativo = True
    db.commit()

    # LEITURA e ADMIN nunca ficam com o campo; mudar o papel desliga
    assert atualizar_usuario(leitor_a.id, UsuarioUpdate(pode_editar_secoes=True), ctx=ctx, db=db).pode_editar_secoes is False
    leitor_a.pode_editar_secoes = True  # marcado no banco por engano
    db.commit()
    assert recusado(leitor_a)
    assert atualizar_usuario(vis_a.id, UsuarioUpdate(papel="LEITURA"), ctx=ctx, db=db).pode_editar_secoes is False
    novo = criar_usuario(UsuarioCreate(nome="Sec", email="sec@a.com.br", papel="VISUALIZADOR", pode_editar_secoes=True), ctx=ctx, db=db)
    assert novo.pode_editar_secoes is True
    adm = criar_usuario(UsuarioCreate(nome="Adm S", email="adms@a.com.br", papel="ADMIN", pode_editar_secoes=True), ctx=ctx, db=db)
    assert adm.pode_editar_secoes is False


def test_personalizar_opcional_para_visualizador_e_bloqueado_no_servidor(cenario):
    """"Personalizar" a Visão Geral opcional por usuário (22/12/2026): começa ligado; desligado, o /auth/me avisa e o
    servidor recusa salvar ou restaurar a Visão Geral dele. O ADMIN sempre pode."""
    from routers.auth_router import get_me
    from routers.visao_geral import _exigir_personalizar

    db, _, _, _, admin_a, _, vis_a, _ = cenario
    ctx = exigir_admin_conta(_ctx_usuario(db, admin_a))
    ctx_vis = lambda: get_contexto_sem_bloqueio(  # noqa: E731
        credentials=_Credenciais(create_access_token_usuario(vis_a)), x_conta_id=None, db=db)

    assert get_me(ctx=ctx_vis(), db=db).pode_personalizar is True
    _exigir_personalizar(db, ctx_vis())

    assert atualizar_usuario(vis_a.id, UsuarioUpdate(pode_personalizar=False), ctx=ctx, db=db).pode_personalizar is False
    assert get_me(ctx=ctx_vis(), db=db).pode_personalizar is False
    with pytest.raises(HTTPException) as recusa:
        _exigir_personalizar(db, ctx_vis())
    assert recusa.value.status_code == 403

    novo = criar_usuario(UsuarioCreate(nome="Sem P", email="semp@a.com.br", papel="VISUALIZADOR", pode_personalizar=False), ctx=ctx, db=db)
    assert novo.pode_personalizar is False
    adm = criar_usuario(UsuarioCreate(nome="Adm P", email="admp@a.com.br", papel="ADMIN", pode_personalizar=False), ctx=ctx, db=db)
    assert adm.pode_personalizar is True
    _exigir_personalizar(db, ctx)
