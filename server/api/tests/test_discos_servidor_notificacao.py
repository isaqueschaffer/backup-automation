"""Notificação DISCO_SERVIDOR: SMART dos discos físicos do servidor, classificado pelo agente (>= 1.1.76) em
`telemetry.discos_fisicos` (services/notificacoes.py). Roda com SQLite em memória, como tests/test_antenas.py."""
import os
import sys
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

API_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(API_DIR))

os.environ["SECRET_KEY"] = "test_secret_key_1234567890123456789012"
os.environ["FERNET_KEY"] = "dGVzdF9mZXJuZXRfa2V5XzMyX2J5dGVzX2xvbmdfISE="
os.environ["DATABASE_URL"] = "sqlite:///:memory:"
os.environ.setdefault("ADMIN_PASSWORD", "senha_de_teste")

from sqlalchemy import JSON
from sqlalchemy.dialects.postgresql import ARRAY

from database import Base, engine, SessionLocal
from models import ConfiguracaoNotificacao, Conta, Machine, Notificacao
from services import notificacoes as servico

AGORA = datetime(2026, 12, 1, 12, 0, 0)
_TABELAS = [Base.metadata.tables[n] for n in ("contas", "clients", "notificacoes", "configuracoes_notificacao",
                                             "historico_eventos")]


def _db():
    for tabela in _TABELAS:
        for coluna in tabela.columns:
            if isinstance(coluna.type, ARRAY):
                coluna.type = JSON()
    Base.metadata.create_all(bind=engine, tables=_TABELAS)
    return SessionLocal()


def _disco(serial, nivel="ok", motivos=None):
    return {"id": "0", "modelo": "WDC WD40PURZ", "serial": serial, "nivel": nivel, "motivos": motivos or []}


def _maquina(db, discos, visto=AGORA, lido_ha=5):
    conta = Conta(id=uuid.uuid4(), nome="Conta Teste", tipo="INTEGRADOR")
    mid = uuid.uuid4()
    m = Machine(id=mid, conta_id=conta.id, name="Servidor CFTV", api_key_hash=mid.hex, api_key_prefix="sk_test",
                backup_hour=2, backup_minute=0, active=True, last_seen=visto)
    m.telemetry = {"cpu_percent": 3, "discos_fisicos": {"disponivel": True, "discos": discos, "lido_ha_min": lido_ha}}
    db.add_all([conta, m])
    db.commit()
    return m


def _verificar(db, m, agora=AGORA, email=True):
    with patch.object(servico, "_enviar_email_disco", return_value=email) as envio:
        servico.verificar_discos_maquina(db, m, agora)
    db.commit()
    return envio


def _abertas(db, m):
    return {n.referencia: n for n in db.query(Notificacao).filter(
        Notificacao.tipo == "DISCO_SERVIDOR", Notificacao.machine_id == m.id, Notificacao.resolvido_em.is_(None))}


def test_disco_saudavel_nao_notifica():
    db = _db()
    try:
        m = _maquina(db, [_disco("A1")])
        assert _verificar(db, m).call_count == 0
        assert _abertas(db, m) == {}
    finally:
        db.close()


def test_disco_com_problema_abre_manda_email_uma_vez_por_dia_e_resolve():
    db = _db()
    try:
        m = _maquina(db, [_disco("A1", "err", ["SMART prevê falha do disco"]), _disco("B2")])
        assert _verificar(db, m).call_count == 1
        abertas = _abertas(db, m)
        assert set(abertas) == {"A1"}
        assert "SMART prevê falha" in abertas["A1"].mensagem and "crítico" in abertas["A1"].titulo
        assert _verificar(db, m, AGORA + timedelta(minutes=10)).call_count == 0       # mesmo dia
        m.last_seen = AGORA + timedelta(days=1)
        db.commit()
        assert _verificar(db, m, AGORA + timedelta(days=1)).call_count == 1           # lembrete diário
        m.telemetry = {"discos_fisicos": {"discos": [_disco("A1"), _disco("B2")], "lido_ha_min": 1}}
        db.commit()
        _verificar(db, m, AGORA + timedelta(days=1, minutes=10))
        assert _abertas(db, m) == {}
    finally:
        db.close()


def test_sem_ping_recente_ou_leitura_velha_nao_muda_nada():
    db = _db()
    try:
        m = _maquina(db, [_disco("A1", "warn", ["Temperatura de 58 °C"])], visto=AGORA - timedelta(hours=3))
        _verificar(db, m)
        assert _abertas(db, m) == {}
        m.last_seen, m.telemetry = AGORA, {"discos_fisicos": {"discos": [_disco("A1", "warn")], "lido_ha_min": 200}}
        db.commit()
        _verificar(db, m)
        assert _abertas(db, m) == {}
    finally:
        db.close()


def test_agente_antigo_sem_discos_fisicos_nao_notifica():
    db = _db()
    try:
        m = _maquina(db, [])
        m.telemetry = {"cpu_percent": 3}
        db.commit()
        _verificar(db, m)
        assert _abertas(db, m) == {}
    finally:
        db.close()


def test_tipo_desligado_na_conta_fecha_e_nao_abre():
    db = _db()
    try:
        m = _maquina(db, [_disco("A1", "err", ["Windows marca o disco como não íntegro"])])
        _verificar(db, m)
        assert set(_abertas(db, m)) == {"A1"}
        db.add(ConfiguracaoNotificacao(conta_id=m.conta_id, tipo="DISCO_SERVIDOR", ativo=False))
        db.commit()
        _verificar(db, m)
        assert _abertas(db, m) == {}
    finally:
        db.close()
