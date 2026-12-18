"""Senha do SMTP cifrada em settings (item 6.8 da conformidade de 14/12/2026): gravada cifrada pela rota, lida em
claro pelo envio, valor legado em texto puro aceito e migrado na partida. SQLite em memória, engine própria."""
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from database import Base
from models import Setting
from routers.settings_router import get_settings, update_settings
from services.email_service import _smtp_config  # guardada na coleta: outro teste troca o atributo do módulo
from services.crypto_service import decrypt, encrypt
from services.smtp_segredo import migrar_senha_smtp, obter_senha_smtp


@pytest.fixture()
def db():
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine, tables=[Setting.__table__])
    with sessionmaker(bind=engine)() as sessao:
        yield sessao


def _gravado(db):
    linha = db.query(Setting).filter_by(key="smtp_password").first()
    return linha.value if linha else None


def test_put_grava_cifrada_e_get_nao_devolve(db):
    resp = update_settings({"smtp_server": "smtp.x", "smtp_email": "a@b.com", "smtp_password": "S3nha!smtp"}, db)
    guardado = _gravado(db)
    assert guardado != "S3nha!smtp" and guardado.startswith("gAAAAA")
    assert decrypt(guardado) == "S3nha!smtp"
    assert "S3nha!smtp" not in str(resp.model_dump()) and "S3nha!smtp" not in str(get_settings(db).model_dump())


def test_envio_le_a_senha_em_claro(db):
    update_settings({"smtp_server": "smtp.x", "smtp_email": "a@b.com", "smtp_password": "S3nha!smtp"}, db)
    cfg = _smtp_config(db)
    assert cfg["password"] == "S3nha!smtp" and cfg["server"] == "smtp.x"
    assert obter_senha_smtp(db) == "S3nha!smtp"


def test_em_branco_mantem_a_senha_atual(db):
    update_settings({"smtp_password": "primeira"}, db)
    antes = _gravado(db)
    update_settings({"smtp_password": "", "retention_days": "30"}, db)
    assert _gravado(db) == antes and obter_senha_smtp(db) == "primeira"
    update_settings({"smtp_password": "segunda"}, db)
    assert obter_senha_smtp(db) == "segunda"


def test_legado_em_texto_puro_continua_valendo_e_migra(db):
    db.add(Setting(key="smtp_password", value="texto-puro-antigo"))
    db.commit()
    assert obter_senha_smtp(db) == "texto-puro-antigo"  # a leitura tolera o legado

    assert migrar_senha_smtp(db) is True
    guardado = _gravado(db)
    assert guardado != "texto-puro-antigo" and decrypt(guardado) == "texto-puro-antigo"
    assert obter_senha_smtp(db) == "texto-puro-antigo"

    assert migrar_senha_smtp(db) is False  # idempotente
    assert _gravado(db) == guardado


def test_migracao_sem_senha_nao_faz_nada(db):
    assert migrar_senha_smtp(db) is False
    db.add(Setting(key="smtp_password", value=""))
    db.commit()
    assert migrar_senha_smtp(db) is False


def test_valor_cifrado_com_chave_perdida_nao_e_tratado_como_texto_puro(db):
    from cryptography.fernet import Fernet

    outra = Fernet(Fernet.generate_key()).encrypt(b"x").decode()
    db.add(Setting(key="smtp_password", value=outra))
    db.commit()
    assert migrar_senha_smtp(db) is False and _gravado(db) == outra  # não cifra por cima
    assert obter_senha_smtp(db) != outra  # nunca manda o token como senha (cai na variável de ambiente)


def test_sem_gravado_usa_variavel_de_ambiente(db, monkeypatch):
    from config import settings

    monkeypatch.setattr(settings, "SMTP_PASSWORD", "da-variavel")
    assert obter_senha_smtp(db) == "da-variavel"
    db.add(Setting(key="smtp_password", value=encrypt("do-banco")))
    db.commit()
    assert obter_senha_smtp(db) == "do-banco"
