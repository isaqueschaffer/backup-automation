"""Super admin exclui conta (movendo antes Clientes e máquinas para outra conta) e exclui usuários (desde 22/12/2026)."""
import uuid

import pytest
from fastapi import HTTPException
from sqlalchemy import JSON, create_engine
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from auth import Contexto
from database import Base
from models import Conta, ContaRenovacao, Customer, Machine, Notificacao, Secao, Setting, Usuario
from routers.contas_admin import excluir_conta, excluir_usuario, mover_cliente_de_conta
from schemas import MoverContaRequest
from services.contas import SETTING_CONTA_PLATAFORMA

_TABELAS = [Base.metadata.tables[n] for n in (
    "settings", "planos", "contas", "conta_renovacoes", "client_groups", "clients", "nvrs", "usuarios",
    "usuario_maquinas", "notificacoes", "secoes",
)]


@pytest.fixture()
def db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    sessao = sessionmaker(autocommit=False, autoflush=False, bind=engine)()
    trocados = []
    for tabela in _TABELAS:
        for coluna in tabela.columns:
            if isinstance(coluna.type, ARRAY):
                trocados.append((coluna, coluna.type))
                coluna.type = JSON()
    Base.metadata.create_all(bind=engine, tables=_TABELAS)
    try:
        yield sessao
    finally:
        sessao.close()
        engine.dispose()
        for coluna, tipo in trocados:
            coluna.type = tipo


def _conta(db, nome):
    c = Conta(id=uuid.uuid4(), nome=nome, tipo="INTEGRADOR", ativo=True, avisos_enviados=[], operacoes_bloqueadas=[])
    db.add(c)
    db.flush()
    return c


def _usuario(db, papel, conta=None, ativo=True):
    u = Usuario(id=uuid.uuid4(), nome=papel, email=f"{uuid.uuid4().hex[:8]}@x.com", senha_hash="x", papel=papel,
                conta_id=conta.id if conta else None, ativo=ativo, token_versao=1)
    db.add(u)
    db.flush()
    return u


def _ctx(usuario):
    return Contexto(usuario_id=usuario.id, nome=usuario.nome, email=usuario.email, papel="SUPER_ADMIN",
                    conta_id=None, conta=None, somente_leitura=False)


def _cenario(db):
    plataforma = _conta(db, "Plataforma")
    db.add(Setting(key=SETTING_CONTA_PLATAFORMA, value=str(plataforma.id)))
    alvo = _conta(db, "Teste Final")
    destino = _conta(db, "Destino")
    sa = _usuario(db, "SUPER_ADMIN")
    db.commit()
    return plataforma, alvo, destino, sa


def _cliente_com_maquina(db, conta):
    cli = Customer(id=uuid.uuid4(), name="Hot Beach", conta_id=conta.id)
    db.add(cli)
    db.flush()
    maq = Machine(id=uuid.uuid4(), name="OLT", api_key_hash=uuid.uuid4().hex, api_key_prefix="sk", customer_id=cli.id,
                  conta_id=conta.id)
    db.add(maq)
    db.flush()
    return cli, maq


def test_exclui_conta_vazia_com_usuarios_e_historico(db):
    _, alvo, _, sa = _cenario(db)
    _usuario(db, "ADMIN", alvo)
    _usuario(db, "LEITURA", alvo)
    db.add(ContaRenovacao(conta_id=alvo.id, plano_nome="Teste", dias=15, expira_em_nova=alvo.criado_em))
    db.commit()

    r = excluir_conta(alvo.id, mover_para=None, ctx=_ctx(sa), db=db)

    assert r == {"status": "ok", "clientes_movidos": 0, "maquinas_movidas": 0, "usuarios_excluidos": 2}
    assert db.query(Conta).filter(Conta.id == alvo.id).first() is None
    assert db.query(Usuario).filter(Usuario.conta_id == alvo.id).count() == 0
    assert db.query(ContaRenovacao).count() == 0


def test_conta_com_clientes_exige_destino_e_move_tudo(db):
    _, alvo, destino, sa = _cenario(db)
    cli, maq = _cliente_com_maquina(db, alvo)
    avulsa = Machine(id=uuid.uuid4(), name="Avulsa", api_key_hash=uuid.uuid4().hex, api_key_prefix="sk",
                     conta_id=alvo.id)
    db.add(avulsa)
    db.add(Notificacao(conta_id=alvo.id, tipo="AGENTE_OFFLINE", titulo="t", mensagem="m", machine_id=maq.id))
    db.add_all([Secao(conta_id=alvo.id, customer_id=cli.id, nome="Bloco A", objetos=[]),
                Secao(conta_id=alvo.id, customer_id=None, nome="Avulsa", objetos=[])])
    db.commit()

    with pytest.raises(HTTPException) as e:
        excluir_conta(alvo.id, mover_para=None, ctx=_ctx(sa), db=db)
    assert e.value.status_code == 409 and "1 Cliente(s) e 2 máquina(s)" in e.value.detail

    with pytest.raises(HTTPException) as e:
        excluir_conta(alvo.id, mover_para=alvo.id, ctx=_ctx(sa), db=db)
    assert e.value.status_code == 422

    r = excluir_conta(alvo.id, mover_para=destino.id, ctx=_ctx(sa), db=db)

    assert r["clientes_movidos"] == 1 and r["maquinas_movidas"] == 2
    db.expire_all()
    assert db.get(Customer, cli.id).conta_id == destino.id
    assert {m.conta_id for m in db.query(Machine).all()} == {destino.id}
    assert db.query(Notificacao).one().conta_id == destino.id
    assert {(s.nome, s.conta_id) for s in db.query(Secao)} == {("Bloco A", destino.id), ("Avulsa", destino.id)}
    assert db.query(Conta).filter(Conta.id == alvo.id).first() is None


def test_mover_cliente_de_conta_leva_as_secoes_dele(db):
    _, origem, destino, sa = _cenario(db)
    cli, _ = _cliente_com_maquina(db, origem)
    db.add_all([Secao(conta_id=origem.id, customer_id=cli.id, nome="Bloco A", objetos=[]),
                Secao(conta_id=origem.id, customer_id=None, nome="Avulsa", objetos=[])])
    db.commit()
    mover_cliente_de_conta(cli.id, MoverContaRequest(conta_id=destino.id), ctx=_ctx(sa), db=db)
    db.expire_all()
    assert {(s.nome, s.conta_id) for s in db.query(Secao)} == {("Bloco A", destino.id), ("Avulsa", origem.id)}


def test_fila_de_backup_ativa_impede(db):
    _, alvo, destino, sa = _cenario(db)
    cli, _ = _cliente_com_maquina(db, alvo)
    cli.queue_active = True
    db.commit()
    with pytest.raises(HTTPException) as e:
        excluir_conta(alvo.id, mover_para=destino.id, ctx=_ctx(sa), db=db)
    assert e.value.status_code == 409


def test_conta_da_plataforma_nao_pode_ser_excluida(db):
    plataforma, _, _, sa = _cenario(db)
    with pytest.raises(HTTPException) as e:
        excluir_conta(plataforma.id, mover_para=None, ctx=_ctx(sa), db=db)
    assert e.value.status_code == 409


def test_exclui_usuario_de_conta_e_super_admin(db):
    _, alvo, _, sa = _cenario(db)
    _usuario(db, "ADMIN", alvo)
    leitor = _usuario(db, "LEITURA", alvo)
    outro_sa = _usuario(db, "SUPER_ADMIN")
    db.commit()

    assert excluir_usuario(leitor.id, ctx=_ctx(sa), db=db) == {"status": "ok"}
    assert excluir_usuario(outro_sa.id, ctx=_ctx(sa), db=db) == {"status": "ok"}
    assert db.query(Usuario).filter(Usuario.id.in_([leitor.id, outro_sa.id])).count() == 0


def test_nao_exclui_a_si_mesmo_nem_ultimo_admin(db):
    _, alvo, _, sa = _cenario(db)
    admin = _usuario(db, "ADMIN", alvo)
    _usuario(db, "ADMIN", alvo, ativo=False)
    sa_unico_ativo = _usuario(db, "SUPER_ADMIN")
    sa.ativo = False  # quem exclui fica de fora da contagem: só sa_unico_ativo está ativo
    db.commit()

    with pytest.raises(HTTPException) as e:
        excluir_usuario(sa.id, ctx=_ctx(sa), db=db)
    assert e.value.status_code == 409 and "próprio" in e.value.detail

    with pytest.raises(HTTPException) as e:
        excluir_usuario(admin.id, ctx=_ctx(sa), db=db)
    assert e.value.status_code == 409 and "administrador ativo" in e.value.detail

    with pytest.raises(HTTPException) as e:
        excluir_usuario(sa_unico_ativo.id, ctx=_ctx(sa), db=db)
    assert e.value.status_code == 409 and "plataforma" in e.value.detail

    with pytest.raises(HTTPException) as e:
        excluir_usuario(uuid.uuid4(), ctx=_ctx(sa), db=db)
    assert e.value.status_code == 404
