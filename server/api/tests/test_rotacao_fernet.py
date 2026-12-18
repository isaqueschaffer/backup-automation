"""Rotação da chave Fernet: cifra com a atual, decifra com as antigas (MultiFernet), recifrar e o script que percorre
todas as colunas cifradas (com --dry-run). SQLite em memória, engine própria."""
import uuid

import pytest
from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import JSON, create_engine
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from database import Base
from models import Customer, Machine, NVR, NVRCamera, NVRPlanilha, Setting
from services import crypto_service
from services.recifrar_segredos import recifrar_tudo
from services.segredos_config import config_extra_para_agente, proteger_segredos

CHAVE_A = Fernet.generate_key().decode()
CHAVE_B = Fernet.generate_key().decode()


@pytest.fixture(autouse=True)
def _restaurar_chaves():
    yield
    crypto_service.recarregar_chaves()  # volta ao que a configuração manda


def test_decifra_com_chave_antiga_e_cifra_com_a_atual():
    crypto_service.recarregar_chaves(CHAVE_A, [])
    velho = crypto_service.encrypt("senha-do-nvr")

    crypto_service.recarregar_chaves(CHAVE_B, [CHAVE_A])
    assert crypto_service.decrypt(velho) == "senha-do-nvr"
    novo = crypto_service.encrypt("outra")
    assert Fernet(CHAVE_B.encode()).decrypt(novo.encode()) == b"outra"  # gravou com a atual
    with pytest.raises(InvalidToken):
        Fernet(CHAVE_A.encode()).decrypt(novo.encode())


def test_sem_a_chave_antiga_nao_decifra():
    crypto_service.recarregar_chaves(CHAVE_A, [])
    velho = crypto_service.encrypt("x")
    crypto_service.recarregar_chaves(CHAVE_B, [])
    with pytest.raises(InvalidToken):
        crypto_service.decrypt(velho)


def test_recifrar_passa_para_a_chave_atual():
    crypto_service.recarregar_chaves(CHAVE_A, [])
    velho = crypto_service.encrypt("segredo")
    crypto_service.recarregar_chaves(CHAVE_B, [CHAVE_A])
    assert crypto_service.precisa_recifrar(velho) is True
    novo = crypto_service.recifrar(velho)
    assert crypto_service.precisa_recifrar(novo) is False
    assert Fernet(CHAVE_B.encode()).decrypt(novo.encode()) == b"segredo"
    with pytest.raises(InvalidToken):
        crypto_service.precisa_recifrar("texto puro")


def test_chaves_antigas_da_configuracao_aceitam_espacos_e_vazios():
    assert crypto_service._lista_antigas(f" {CHAVE_A} , ,{CHAVE_B},") == [CHAVE_A, CHAVE_B]
    assert crypto_service._lista_antigas("") == [] and crypto_service._lista_antigas(None) == []


# ── script / serviço que percorre as colunas ──────────────────────────────────────────────────────────────────

@pytest.fixture()
def db():
    tabelas = [Customer, Machine, NVR, NVRCamera, NVRPlanilha, Setting]
    for modelo in tabelas:
        for coluna in modelo.__table__.columns:
            if isinstance(coluna.type, ARRAY):
                coluna.type = JSON()
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine, tables=[m.__table__ for m in tabelas])
    with sessionmaker(bind=engine)() as sessao:
        yield sessao


def _popular_com_chave_antiga(db):
    """Grava uma linha em cada coluna cifrada usando a chave A e deixa a configuração em B (+A antiga)."""
    crypto_service.recarregar_chaves(CHAVE_A, [])
    enc = crypto_service.encrypt
    cid, mid, nid = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    db.add(Customer(id=cid, conta_id=uuid.uuid4(), name="C", zip_password=enc("zip-cliente"), email_to=[]))
    db.add(Machine(id=mid, conta_id=uuid.uuid4(), name="M", api_key_hash=mid.hex, api_key_prefix="sk_t",
                   zip_password=enc("zip-maquina"), email_to=[]))
    db.add(NVR(id=nid, machine_id=mid, tipo="OLT", name="E", ip="1.1.1.1", username="u", password=enc("senha-nvr"),
               config_extra=proteger_segredos({"olts": "x", "telnet_senha": "tel", "api_senha": "api"})))
    db.add(NVRCamera(id=uuid.uuid4(), nvr_id=nid, nome="cam", canal=1, password=enc("senha-cam")))
    db.add(NVRPlanilha(id=uuid.uuid4(), nvr_id=nid, nome_arquivo="p.csv", dados=enc('[["a"]]')))
    db.add(Setting(key="smtp_password", value=enc("senha-smtp")))
    db.add(Setting(key="smtp_server", value="não é segredo"))
    db.commit()
    crypto_service.recarregar_chaves(CHAVE_B, [CHAVE_A])
    return mid


def test_dry_run_so_conta(db):
    _popular_com_chave_antiga(db)
    antes = db.query(NVR).one().password
    res = recifrar_tudo(db, dry_run=True)
    assert res["nvrs.password"]["recifrados"] == 1
    assert res["nvrs.config_extra (*_enc)"]["recifrados"] == 2
    assert res["client_groups.zip_password"]["recifrados"] == 1
    assert res["clients.zip_password"]["recifrados"] == 1
    assert res["nvr_cameras.password"]["recifrados"] == 1
    assert res["nvr_planilhas.dados"]["recifrados"] == 1
    assert res["settings.smtp_password"]["recifrados"] == 1
    assert db.query(NVR).one().password == antes
    assert crypto_service.precisa_recifrar(antes) is True  # nada foi gravado


def test_recifrar_tudo_e_idempotente(db):
    _popular_com_chave_antiga(db)
    res = recifrar_tudo(db, dry_run=False)
    assert sum(c["recifrados"] for c in res.values()) == 8 and all(c["ilegiveis"] == 0 for c in res.values())

    # tudo agora abre só com a chave atual (sem a antiga)
    crypto_service.recarregar_chaves(CHAVE_B, [])
    assert crypto_service.decrypt(db.query(NVR).one().password) == "senha-nvr"
    assert crypto_service.decrypt(db.query(Customer).one().zip_password) == "zip-cliente"
    assert crypto_service.decrypt(db.query(Machine).one().zip_password) == "zip-maquina"
    assert crypto_service.decrypt(db.query(NVRCamera).one().password) == "senha-cam"
    assert crypto_service.decrypt(db.query(NVRPlanilha).one().dados) == '[["a"]]'
    assert crypto_service.decrypt(db.query(Setting).filter_by(key="smtp_password").one().value) == "senha-smtp"
    agente = config_extra_para_agente(db.query(NVR).one().config_extra)
    assert agente["telnet_senha"] == "tel" and agente["api_senha"] == "api" and agente["olts"] == "x"
    assert db.query(Setting).filter_by(key="smtp_server").one().value == "não é segredo"

    crypto_service.recarregar_chaves(CHAVE_B, [CHAVE_A])
    segunda = recifrar_tudo(db, dry_run=False)
    assert sum(c["recifrados"] for c in segunda.values()) == 0
    assert segunda["nvrs.password"]["ja_na_chave_atual"] == 1


def test_valor_ilegivel_e_contado_e_nao_alterado(db):
    crypto_service.recarregar_chaves(CHAVE_B, [])
    db.add(Setting(key="smtp_password", value="texto-puro-legado"))
    db.commit()
    res = recifrar_tudo(db, dry_run=False)
    assert res["settings.smtp_password"]["ilegiveis"] == 1
    assert db.query(Setting).filter_by(key="smtp_password").one().value == "texto-puro-legado"
