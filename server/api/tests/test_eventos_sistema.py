"""Eventos do log do Windows (services/eventos_sistema.py): gravação sem duplicar no histórico e notificação
DISCO_SERVIDOR dos erros graves de disco das últimas 24 h. SQLite em memória, como tests/test_historico.py."""
import os
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

API_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(API_DIR))

os.environ["SECRET_KEY"] = "test_secret_key_1234567890123456789012"
os.environ["FERNET_KEY"] = "dGVzdF9mZXJuZXRfa2V5XzMyX2J5dGVzX2xvbmdfISE="
os.environ["DATABASE_URL"] = "sqlite:///:memory:"
os.environ.setdefault("ADMIN_PASSWORD", "senha_de_teste")

import pytest
from sqlalchemy import JSON
from sqlalchemy.dialects.postgresql import ARRAY

from database import Base, engine, SessionLocal
from models import Conta, HistoricoEvento, Machine, Notificacao
from routers.agent import receber_eventos_sistema
from schemas import EventosSistemaReport
from services import notificacoes as servico

AGORA = datetime.utcnow().replace(microsecond=0)


@pytest.fixture()
def db():
    for tabela in Base.metadata.tables.values():
        for coluna in tabela.columns:
            if isinstance(coluna.type, ARRAY):
                coluna.type = JSON()
    Base.metadata.create_all(bind=engine)
    sessao = SessionLocal()
    sessao.query(HistoricoEvento).delete()
    sessao.commit()
    yield sessao
    sessao.close()


def _maquina(db, telemetria=None):
    conta = Conta(id=uuid.uuid4(), nome="Conta", tipo="INTEGRADOR")
    mid = uuid.uuid4()
    m = Machine(id=mid, conta_id=conta.id, name="Servidor CFTV", api_key_hash=mid.hex, api_key_prefix="sk_t",
                active=True, last_seen=AGORA)
    m.telemetry = telemetria or {"cpu_percent": 1}
    db.add_all([conta, m])
    db.commit()
    return m


def _grupo(chave="disk|7|D|h", categoria="disco", grave=True, quando=AGORA - timedelta(hours=1), quantidade=3):
    return {"chave": chave, "categoria": categoria, "titulo": "Bloco defeituoso no disco", "grave": grave,
            "primeiro": quando.isoformat(), "ultimo": quando.isoformat(), "quantidade": quantidade,
            "mensagem": "disk 7: bloco defeituoso"}


def _enviar(db, m, *grupos):
    return receber_eventos_sistema(EventosSistemaReport(eventos=list(grupos)), machine=m, db=db)


def _verificar(db, m, agora=AGORA):
    with patch.object(servico, "_enviar_email_disco", return_value=True) as envio:
        servico.verificar_discos_maquina(db, m, agora)
    db.commit()
    abertas = [n.referencia for n in db.query(Notificacao).filter(
        Notificacao.machine_id == m.id, Notificacao.resolvido_em.is_(None))]
    return envio, abertas


def test_regravar_o_mesmo_grupo_nao_duplica(db):
    m = _maquina(db)
    _enviar(db, m, _grupo(quantidade=3), _grupo("energia|h", "energia", False))
    _enviar(db, m, _grupo(quantidade=9))
    _enviar(db, m, _grupo(quantidade=2))            # leitura cortada não diminui a contagem
    eventos = {e.categoria: e for e in db.query(HistoricoEvento).filter(HistoricoEvento.machine_id == m.id)}
    assert sorted(eventos) == ["ENERGIA", "EVENTO_DISCO"]
    assert db.query(HistoricoEvento).filter(HistoricoEvento.machine_id == m.id).count() == 2
    assert eventos["EVENTO_DISCO"].estado == "GRAVE" and eventos["EVENTO_DISCO"].detalhe.startswith("9x · ")
    assert eventos["ENERGIA"].estado == "INESPERADO" and eventos["ENERGIA"].fim is not None


def test_data_com_fuso_e_no_futuro(db):
    m = _maquina(db)
    futuro = (datetime.now(timezone.utc) + timedelta(days=2)).isoformat()
    _enviar(db, m, {**_grupo(), "ultimo": futuro})
    evento = db.query(HistoricoEvento).filter(HistoricoEvento.machine_id == m.id).one()
    assert evento.fim.tzinfo is None and evento.fim <= datetime.utcnow()


def test_erro_grave_notifica_mesmo_sem_smart_e_resolve_depois_de_24h(db):
    m = _maquina(db)
    _enviar(db, m, _grupo())
    envio, abertas = _verificar(db, m)
    assert abertas == ["eventos-windows"] and envio.call_count == 1
    assert _verificar(db, m)[0].call_count == 0       # um e-mail por dia
    depois = AGORA + timedelta(hours=26)
    m.last_seen = depois
    assert _verificar(db, m, depois)[1] == []


def test_aviso_desligamento_e_erro_antigo_nao_notificam(db):
    m = _maquina(db)
    _enviar(db, m, _grupo("a", grave=False), _grupo("b", "energia", True), _grupo("c", quando=AGORA - timedelta(days=5)))
    assert _verificar(db, m)[1] == []


def test_eventos_nao_resolvem_alerta_do_smart_sem_leitura(db):
    m = _maquina(db, {"discos_fisicos": {"discos": [{"serial": "A1", "nivel": "err", "motivos": ["x"]}], "lido_ha_min": 1}})
    assert _verificar(db, m)[1] == ["A1"]
    m.telemetry = {"cpu_percent": 1}                  # agente reiniciado: SMART ainda não lido
    assert _verificar(db, m)[1] == ["A1"]
