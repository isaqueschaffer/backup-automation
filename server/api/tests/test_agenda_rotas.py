"""Agenda por equipamento nas rotas do agente (30/11/2026): a recuperação pede só o equipamento atrasado, o relatório
grava o último backup de cada equipamento e cada horário da agenda tem a sua rodada do Cliente. SQLite em memória."""
import os
import sys
import uuid
from datetime import datetime, timedelta
from pathlib import Path

API_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(API_DIR))

os.environ["SECRET_KEY"] = "test_secret_key_1234567890123456789012"
os.environ["FERNET_KEY"] = "dGVzdF9mZXJuZXRfa2V5XzMyX2J5dGVzX2xvbmdfISE="
os.environ["DATABASE_URL"] = "sqlite:///:memory:"
os.environ.setdefault("ADMIN_PASSWORD", "senha_de_teste")

from sqlalchemy import JSON
from sqlalchemy.dialects.postgresql import ARRAY

from database import Base, engine, SessionLocal
from models import AgentLog, Backup, Conta, Customer, CustomerBackupRun, Machine, NVR
from routers.agent import _concluir_ping, equipamento_para_agente, receive_backup_report
from schemas import BackupReportCreate, NVRResult
from services.crypto_service import encrypt

_TABELAS = [Base.metadata.tables[n] for n in (
    "contas", "client_groups", "clients", "nvrs", "nvr_cameras", "backups", "agent_logs", "customer_backup_runs")]
MENSAL = {"frequencia": "MENSAL", "hora": 4, "minuto": 30, "dia_semana": None, "dia_mes": 1}


def _cenario():
    for tabela in _TABELAS:
        for coluna in tabela.columns:
            if isinstance(coluna.type, ARRAY):
                coluna.type = JSON()
    Base.metadata.create_all(bind=engine, tables=_TABELAS)
    db = SessionLocal()
    for modelo in (Backup, CustomerBackupRun, AgentLog, NVR, Machine, Customer, Conta):
        db.query(modelo).delete()
    db.commit()
    agora = datetime.utcnow()
    conta = Conta(id=uuid.uuid4(), nome="Conta", tipo="INTEGRADOR")
    cliente = Customer(id=uuid.uuid4(), conta_id=conta.id, name="Cliente", backup_hour=2, backup_minute=0,
                       agenda_frequencia="DIARIA", email_to=[])
    mid = uuid.uuid4()
    maquina = Machine(id=mid, conta_id=conta.id, name="Servidor", api_key_hash=mid.hex, api_key_prefix="sk_t",
                      backup_hour=2, backup_minute=0, active=True, customer_id=cliente.id, email_to=[],
                      telemetry={"utc_offset_min": 0}, created_at=agora - timedelta(days=90), last_seen=agora)
    nvr = NVR(id=uuid.uuid4(), machine_id=mid, tipo="NVR", name="NVR 01", ip="1.1.1.1", username="a", password=encrypt("x"),
              active=True, ultimo_backup_em=agora)
    hik = NVR(id=uuid.uuid4(), machine_id=mid, tipo="HIKCENTRAL", name="HikCentral", ip="D:/bk", username="a",
              password=encrypt("x"), active=True, agenda=MENSAL, ultimo_backup_em=agora - timedelta(days=40))
    db.add_all([conta, cliente, maquina, nvr, hik])
    db.commit()
    return db, maquina, nvr, hik


def test_config_manda_id_e_agenda_herdada_ou_propria():
    db, maquina, nvr, hik = _cenario()
    assert equipamento_para_agente(maquina, nvr).agenda["frequencia"] == "DIARIA"
    eq = equipamento_para_agente(maquina, hik)
    assert eq.id == str(hik.id) and eq.agenda == MENSAL
    db.close()


def test_recuperacao_pede_so_o_equipamento_atrasado_uma_vez():
    db, maquina, nvr, hik = _cenario()
    resp = _concluir_ping(db, maquina.id, None, em_backup=False)
    assert resp.backup is True and resp.backup_equipamentos == [str(hik.id)]
    log = db.query(AgentLog).filter(AgentLog.event_type == "ping_recovery").one()
    assert "HikCentral" in log.message and "NVR 01" not in log.message
    # O mesmo horário perdido não dispara de novo
    assert _concluir_ping(db, maquina.id, None, em_backup=False).backup is False
    db.close()


def test_backup_em_andamento_nao_dispara_recuperacao():
    db, maquina, _, _ = _cenario()
    assert _concluir_ping(db, maquina.id, None, em_backup=True).backup is False
    db.close()


def test_pedido_do_painel_so_de_um_equipamento():
    db, maquina, _, hik = _cenario()
    maquina.backup_requested = True
    maquina.backup_equipamentos = [str(hik.id)]
    db.commit()
    resp = _concluir_ping(db, maquina.id, None, em_backup=False)
    assert resp.backup is True and resp.backup_equipamentos == [str(hik.id)]
    db.refresh(maquina)
    assert maquina.backup_requested is False and maquina.backup_equipamentos is None
    db.close()


def test_relatorio_grava_ultimo_backup_e_separa_rodada_por_horario():
    db, maquina, nvr, hik = _cenario()
    agora = datetime.utcnow()

    def relatorio(nome, agendado):
        corpo = BackupReportCreate(started_at=agora - timedelta(minutes=5), finished_at=agora, status="OK",
                                   nvr_results=[NVRResult(nome=nome, status="OK")], trigger="scheduled",
                                   agendado_para=agendado)
        return receive_backup_report(corpo, db.get(Machine, maquina.id), db)

    relatorio("HikCentral", datetime(2026, 12, 1, 4, 30))
    db.refresh(hik)
    assert hik.ultimo_backup_em is not None and hik.ultimo_backup_em >= agora - timedelta(minutes=1)
    relatorio("NVR 01", datetime(2026, 12, 1, 2, 0))
    rodadas = {r.agendado_para: r for r in db.query(CustomerBackupRun).all()}
    assert set(rodadas) == {datetime(2026, 12, 1, 4, 30), datetime(2026, 12, 1, 2, 0)}
    assert rodadas[datetime(2026, 12, 1, 4, 30)].expected_machine_ids == [str(maquina.id)]
    # Segundo relatório do mesmo horário entra na mesma rodada
    relatorio("NVR 01", datetime(2026, 12, 1, 2, 0))
    assert db.query(CustomerBackupRun).count() == 2
    db.close()
