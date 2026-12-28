"""Testes da inclusão dos dados de saúde dos equipamentos no e-mail do relatório."""
import os
import sys
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

API_DIR = Path(__file__).resolve().parent.parent
if str(API_DIR) not in sys.path:
    sys.path.insert(0, str(API_DIR))

os.environ.setdefault("SECRET_KEY", "test_secret_key_1234567890123456789012")
os.environ.setdefault("FERNET_KEY", "dGVzdF9mZXJuZXRfa2V5XzMyX2J5dGVzX2xvbmdfISE=")
os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")
os.environ.setdefault("ADMIN_PASSWORD", "senha_de_teste")

import pytest
from fastapi import HTTPException
from sqlalchemy import JSON
from sqlalchemy.dialects.postgresql import ARRAY

from auth import Contexto
from database import Base, SessionLocal, engine
from models import AgentLog, Backup, Conta, Customer, CustomerBackupRun, Machine, NVR
from routers.agent import _registrar_zip_recebido
from routers.backups import resend_backup_email
from routers.customers import create_customer, link_machine, update_customer
from routers.machines import create_machine, update_machine
from schemas import CustomerCreate, CustomerResponse, CustomerUpdate, MachineCreate, MachineResponse, MachineUpdate
from services import email_service
from services.backup_runs import send_run_email
from services.crypto_service import encrypt
from services.email_service import send_backup_report, send_customer_report
from services.saude_email import _linhas_nvr

_TABELAS = [
    Base.metadata.tables[n]
    for n in (
        "contas",
        "secoes",
        "client_groups",
        "clients",
        "nvrs",
        "nvr_cameras",
        "backups",
        "agent_logs",
        "customer_backup_runs",
        "settings",
    )
]


@pytest.fixture()
def db():
    for tabela in _TABELAS:
        for coluna in tabela.columns:
            if isinstance(coluna.type, ARRAY):
                coluna.type = JSON()
    Base.metadata.create_all(bind=engine, tables=_TABELAS)
    sessao = SessionLocal()
    for modelo in (Backup, CustomerBackupRun, AgentLog, NVR, Machine, Customer, Conta):
        sessao.query(modelo).delete()
    sessao.commit()
    yield sessao
    sessao.close()


def _ctx(conta: Conta) -> Contexto:
    return Contexto(
        usuario_id=uuid.uuid4(),
        nome="Admin",
        email="admin@trilan.com",
        papel="ADMIN",
        conta_id=conta.id,
        conta=conta,
        somente_leitura=False,
    )


def _capturar_smtp(monkeypatch):
    enviados = []
    monkeypatch.setattr(
        email_service,
        "_smtp_config",
        lambda _db: {"server": "smtp.teste.local", "port": 25, "email": "bot@teste.local", "password": None},
    )

    def _fake_send(msg, cfg, rcpt):
        enviados.append(msg)
        return True

    monkeypatch.setattr(email_service, "_smtp_send", _fake_send)
    return enviados


def _corpo_texto(msg) -> str:
    return msg.get_body(preferencelist=("plain",)).get_content()


def _criar_cenario_completo(db, incluir_saude_maquina=True):
    agora = datetime(2026, 12, 11, 15, 0, 0)
    conta = Conta(id=uuid.uuid4(), nome="Conta Teste", tipo="INTEGRADOR")
    db.add(conta)
    db.flush()

    machine_id = uuid.uuid4()
    maquina = Machine(
        id=machine_id,
        conta_id=conta.id,
        name="POP Central",
        api_key_hash=machine_id.hex,
        api_key_prefix="sk_test",
        backup_hour=2,
        backup_minute=0,
        email_to=["noc@trilan.com"],
        email_incluir_saude=incluir_saude_maquina,
        active=True,
        telemetry={
            "cpu_percent": 37.2,
            "ram_percent": 62.5,
            "ram_used_gb": 10.0,
            "ram_total_gb": 16.0,
            "gpu_name": "NVIDIA T400",
            "gpu_percent": 15.0,
            "gpu_temperature": 54.0,
            "disks": [
                {"device": "C:", "percent": 71.0, "total_gb": 240.0, "used_gb": 170.0, "free_gb": 70.0},
                {"device": "D:", "percent": 40.0, "total_gb": 1000.0, "used_gb": 400.0, "free_gb": 600.0},
            ],
            "discos_fisicos": {
                "disponivel": True,
                "discos": [
                    {
                        "modelo": "Kingston NV2",
                        "tipo": "NVMe",
                        "nivel": "ok",
                        "unidades": ["C:"],
                        "temperatura": 38,
                    },
                    {
                        "modelo": "Seagate SkyHawk 4TB",
                        "tipo": "SATA",
                        "nivel": "warn",
                        "unidades": ["D:"],
                        "temperatura": 52,
                        "motivos": ["5 setores realocados"],
                    },
                ],
            },
        },
    )
    db.add(maquina)
    db.flush()

    pw = encrypt("segredo")
    nvr = NVR(
        id=uuid.uuid4(),
        machine_id=machine_id,
        tipo="NVR",
        name="NVR Portaria",
        ip="10.0.0.10",
        username="admin",
        password=pw,
        active=True,
        last_telemetry_status={
            "cpu_percent": 25.0,
            "ram_percent": 48.0,
            "uptime_seconds": 90061,
            "networks": [
                {"name": "eth0", "status": "UP", "recv_mbps": 24.5, "sent_mbps": 1.2},
            ],
            "disks": [
                {"device": "HD 1", "status": "OK", "percent": 85.0, "total_gb": 4000, "temperature_c": 41, "power_on_days": 320},
                {"device": "HD 2", "status": "SUMIU"},
                {"device": "HD 3", "status": "SEM_DISCO"},
                {"device": "HD 4", "status": "NOTEXIST"},
            ],
        },
    )
    hik = NVR(
        id=uuid.uuid4(),
        machine_id=machine_id,
        tipo="HIKCENTRAL",
        name="HikCentral Matriz",
        ip="10.0.0.20",
        username="admin",
        password=pw,
        active=True,
        hikcentral_status={
            "servidor": {"cpu": 42, "memoria": 68, "disco": 55},
            "gravadores": [
                {"nome": "NVR Sala", "online": True, "discos_ok": True, "hora_ok": True},
                {"nome": "NVR Garagem", "online": False, "discos_ok": False, "discos_anomalos": [2]},
            ],
            "licenca": {"canais_usados": 120, "canais_total": 128, "validade": "2027-01-31"},
            "backup": {"frequencia": "diario", "ultimo_em": agora.strftime("%Y-%m-%dT%H:%M:%S"), "falhou": False},
        },
    )
    pabx = NVR(
        id=uuid.uuid4(),
        machine_id=machine_id,
        tipo="PABX",
        name="PABX Sede",
        ip="10.0.0.30",
        username="admin",
        password=pw,
        active=True,
        pabx_status={
            "asterisk": {"ativo": True},
            "ramais": [
                {"numero": "1000", "nome": "Recepcao", "status": "ONLINE"},
                {"numero": "1001", "nome": "Financeiro", "status": "OFFLINE"},
            ],
            "troncos": [{"peer": "SIP_VIVO", "nome": "SIP Vivo", "status": "ONLINE"}],
            "registros": [{"servidor": "sip.vivo.br", "ok": True}],
            "saude": {
                "memoria_pct": 33.0,
                "disco_pct": 44.0,
                "disco_tamanho": "50 GB",
                "servidor_ligado_s": 172800,
                "relogio_diferenca_s": 12,
                "ultimo_backup_no_pabx": "2026-12-11 02:00:00",
            },
        },
    )
    olt = NVR(
        id=uuid.uuid4(),
        machine_id=machine_id,
        tipo="OLT",
        name="OLT GPON",
        ip="10.0.0.40",
        username="admin",
        password=pw,
        active=True,
        olt_status={
            "olts": [
                {
                    "nome": "OLT Centro",
                    "temperatura": 46.0,
                    "totais": {"total": 100, "online": 95, "offline": 2, "falha": 1, "sem_energia": 2, "sinal_ruim": 3},
                }
            ]
        },
    )
    antena = NVR(
        id=uuid.uuid4(),
        machine_id=machine_id,
        tipo="ANTENA",
        name="Antenas Torre",
        ip="10.0.0.50",
        username="admin",
        password=pw,
        active=True,
        antena_status={
            "antenas": [
                {"nome": "PTP Norte", "status": "ONLINE"},
                {"nome": "PTP Sul", "status": "OFFLINE", "offline_desde": "2026-12-11T14:00:00"},
                {"nome": "PTP Leste", "status": "SEM_REGISTRO"},
                {"nome": "PTP Oeste", "status": "ERRO"},
            ]
        },
    )
    defense = NVR(
        id=uuid.uuid4(),
        machine_id=machine_id,
        tipo="DEFENSE",
        name="Defense Alarmes",
        ip="10.0.0.60",
        username="admin",
        password=pw,
        active=True,
        last_alarm_status={
            "alarmes": [
                {
                    "nome": "Central Portaria",
                    "status": 1,
                    "particoes": [
                        {"nome": "Galpao", "armada": True, "disparada": False},
                        {"nome": "Loja", "armada": False, "disparada": True},
                    ],
                },
                {"nome": "Central Fundos", "status": 0, "particoes": []},
            ]
        },
    )
    digifort = NVR(
        id=uuid.uuid4(),
        machine_id=machine_id,
        tipo="DIGIFORT",
        name="Digifort VMS",
        ip="10.0.0.70",
        username="admin",
        password=pw,
        active=True,
    )
    db.add_all([nvr, hik, pabx, olt, antena, defense, digifort])
    db.commit()

    nvr_results = [
        {"nome": "NVR Portaria", "tipo": "NVR", "status": "OK", "cameras": [{"canal": 1, "nome": "Cam 1", "status_comunicacao": "ONLINE", "status_gravacao": "COM_GRAVACAO"}]},
        {"nome": "HikCentral Matriz", "tipo": "HIKCENTRAL", "status": "OK"},
        {"nome": "PABX Sede", "tipo": "PABX", "status": "OK"},
        {"nome": "OLT GPON", "tipo": "OLT", "status": "OK"},
        {"nome": "Antenas Torre", "tipo": "ANTENA", "status": "OK"},
        {"nome": "Defense Alarmes", "tipo": "DEFENSE", "status": "OK"},
        {"nome": "Digifort VMS", "tipo": "DIGIFORT", "status": "OK", "cameras": [{"canal": 1, "nome": "Cam D1", "status_comunicacao": "ONLINE", "status_gravacao": "COM_GRAVACAO"}]},
    ]
    return conta, maquina, nvr_results


def test_email_padrao_incluir_saude_false_nao_altera_corpo(db, monkeypatch):
    _, maquina, nvr_results = _criar_cenario_completo(db, incluir_saude_maquina=False)
    enviados = _capturar_smtp(monkeypatch)

    ok_sem = send_backup_report(
        machine_name=maquina.name,
        date_str="11-12-2026",
        nvr_results=nvr_results,
        recipients=["noc@trilan.com"],
        db=db,
        machine_id=maquina.id,
    )
    assert ok_sem is True
    corpo_sem = _corpo_texto(enviados[0])
    assert "Saúde dos Equipamentos" not in corpo_sem
    assert "3. Resultado do Serviço" in corpo_sem

    ok_cli_sem = send_customer_report(
        customer_name="Cliente X",
        run_id=str(uuid.uuid4()),
        run_trigger="scheduled",
        started_at=datetime(2026, 12, 11, 5, 0, 0),
        entries=[{"machine_id": maquina.id, "name": maquina.name, "status": "OK", "nvr_results": nvr_results}],
        recipients=["noc@trilan.com"],
        db=db,
    )
    assert ok_cli_sem is True
    assert "Saúde dos Equipamentos" not in _corpo_texto(enviados[1])


def test_email_maquina_avulsa_com_saude_completa(db, monkeypatch):
    _, maquina, nvr_results = _criar_cenario_completo(db, incluir_saude_maquina=True)
    enviados = _capturar_smtp(monkeypatch)

    ordem = []
    orig_encerrar = email_service.encerrar_transacao
    orig_montar = email_service.montar_saude_email

    def _spy_montar(*args, **kwargs):
        ordem.append("montar_saude")
        return orig_montar(*args, **kwargs)

    def _spy_encerrar(*args, **kwargs):
        ordem.append("encerrar_transacao")
        return orig_encerrar(*args, **kwargs)

    monkeypatch.setattr(email_service, "montar_saude_email", _spy_montar)
    monkeypatch.setattr(email_service, "encerrar_transacao", _spy_encerrar)

    ok = send_backup_report(
        machine_name=maquina.name,
        date_str="11-12-2026",
        nvr_results=nvr_results,
        recipients=["noc@trilan.com"],
        db=db,
        machine_id=maquina.id,
        incluir_saude=True,
    )
    assert ok is True
    assert ordem == ["montar_saude", "encerrar_transacao"]

    corpo = _corpo_texto(enviados[0])
    assert "3. Saúde dos Equipamentos" in corpo
    assert "4. Resultado do Serviço" in corpo

    # Servidor (Machine.telemetry)
    assert "Servidor (Máquina):" in corpo
    assert "CPU: 37%" in corpo
    assert "RAM: 62%" in corpo or "RAM: 63%" in corpo
    assert "10.0/16.0 GB" in corpo
    assert "C: 71%" in corpo and "D: 40%" in corpo
    assert "NVIDIA T400" in corpo
    assert "Seagate SkyHawk 4TB" in corpo
    assert "5 setores realocados" in corpo

    # NVR
    assert "NVR Portaria (NVR/DVR):" in corpo
    assert "CPU: 25% | RAM: 48% | Ligado há: 1d 1h" in corpo
    assert "eth0: UP (↓ 24.5 / ↑ 1.2 Mbps)" in corpo
    assert "HD 1: OK · 85% usado · 41°C · 320d ligado" in corpo
    assert "HD 2: SUMIU" in corpo
    assert "SEM_DISCO" not in corpo and "NOTEXIST" not in corpo

    # HikCentral
    assert "HikCentral Matriz (HikCentral):" in corpo
    assert "Servidor HikCentral: CPU: 42% | RAM: 68% | Disco: 55%" in corpo
    assert "Gravadores: 1/2 online" in corpo
    assert "120/128 canais" in corpo
    assert "2027-01-31" in corpo
    assert "Gravador NVR Garagem offline" in corpo

    # PABX
    assert "PABX Sede (PABX):" in corpo
    assert "Asterisk: Ativo" in corpo
    assert "Ramais: 1/2 online | Troncos: 1/1 online | Registros fora: 0" in corpo
    assert "Memória: 33% | Disco: 44% (50 GB) | Ligado há: 2d 0h" in corpo
    assert "Relógio: sincronizado" in corpo
    assert "Último backup no PABX: 11/12/2026 02:00" in corpo

    # OLT
    assert "OLT GPON (OLT):" in corpo
    assert "OLT Centro (46°C): 95/100 online, 2 offline, 1 falha, 2 sem energia, 3 sinal ruim" in corpo

    # Antena
    assert "Antenas Torre (Antena):" in corpo
    assert "Total: 4 | Online: 1 | Offline: 1 | Sem registro: 1 | Erro: 1" in corpo

    # Defense
    assert "Defense Alarmes (Defense IA):" in corpo
    assert "1/2 central(is) conectada(s) | 1/2 partição(ões) armada(s) | 1 desconectada(s) | 🚨 1 disparo(s)" in corpo

    # Tipo sem telemetria própria
    assert "Digifort VMS (Digifort):" in corpo
    assert "Sem telemetria de saúde própria." in corpo


def test_email_maquina_sem_dados_de_saude(db, monkeypatch):
    enviados = _capturar_smtp(monkeypatch)
    ok = send_backup_report(
        machine_name="Maq Vazia",
        date_str="11-12-2026",
        nvr_results=[],
        recipients=["noc@trilan.com"],
        db=db,
        machine_id=None,
        incluir_saude=True,
    )
    assert ok is True
    corpo = _corpo_texto(enviados[0])
    assert "2. Saúde dos Equipamentos" in corpo
    assert "Nenhum dado de saúde registrado" in corpo


def test_send_run_email_cliente_respeita_email_incluir_saude(db, monkeypatch):
    conta, maquina, nvr_results = _criar_cenario_completo(db, incluir_saude_maquina=False)
    cliente = Customer(
        id=uuid.uuid4(),
        conta_id=conta.id,
        name="Cliente VIP",
        email_to=["vip@cliente.com"],
        email_incluir_saude=True,
    )
    maquina.customer_id = cliente.id
    db.add(cliente)
    db.flush()

    agora = datetime(2026, 12, 11, 5, 0, 0)
    run = CustomerBackupRun(
        id=uuid.uuid4(),
        customer_id=cliente.id,
        trigger="scheduled",
        started_at=agora,
        deadline_at=agora + timedelta(hours=2),
        closed_at=agora + timedelta(minutes=5),
        status="OK",
        expected_machine_ids=[str(maquina.id)],
    )
    backup = Backup(
        id=uuid.uuid4(),
        machine_id=maquina.id,
        run_id=run.id,
        started_at=agora,
        finished_at=agora + timedelta(minutes=3),
        status="OK",
        nvr_results=nvr_results,
    )
    db.add_all([run, backup])
    db.commit()

    enviados = _capturar_smtp(monkeypatch)

    # Cliente com email_incluir_saude=True: inclui mesmo que machine.email_incluir_saude seja False
    assert send_run_email(db, run) is True
    corpo_com = _corpo_texto(enviados[0])
    assert "Máquina: POP Central" in corpo_com
    assert "3. Saúde dos Equipamentos" in corpo_com
    assert "OLT Centro (46°C)" in corpo_com

    # Cliente com email_incluir_saude=False: não inclui mesmo que machine.email_incluir_saude seja True
    cliente.email_incluir_saude = False
    maquina.email_incluir_saude = True
    db.commit()
    assert send_run_email(db, run) is True
    corpo_sem = _corpo_texto(enviados[1])
    assert "Saúde dos Equipamentos" not in corpo_sem


def test_rotas_agent_e_backups_passam_incluir_saude_por_precedencia(db, tmp_path):
    conta, maquina, nvr_results = _criar_cenario_completo(db, incluir_saude_maquina=True)
    backup = Backup(
        id=uuid.uuid4(),
        machine_id=maquina.id,
        started_at=datetime(2026, 12, 11, 5, 0, 0),
        finished_at=datetime(2026, 12, 11, 5, 2, 0),
        status="OK",
        nvr_results=nvr_results,
    )
    db.add(backup)
    db.commit()

    zip_file = tmp_path / "bk.zip"
    zip_file.write_bytes(b"PK\x05\x06" + b"\x00" * 18)
    req = SimpleNamespace(base_url="http://localhost:8000/")

    # Máquina avulsa com email_incluir_saude=True -> incluir_saude=True
    with patch("routers.agent.send_backup_report", return_value=True) as mock_send:
        _registrar_zip_recebido(db, req, maquina, backup, str(backup.id), zip_file, 22, "11-12-2026")
    assert mock_send.call_args.kwargs["incluir_saude"] is True

    # Máquina vinculada a Cliente (com email_incluir_saude=False) -> resend_backup_email usa valor do Cliente (False)
    cliente = Customer(id=uuid.uuid4(), conta_id=conta.id, name="Cliente Z", email_to=["z@z.com"], email_incluir_saude=False)
    maquina.customer_id = cliente.id
    db.add(cliente)
    db.commit()
    db.refresh(maquina)

    with patch("routers.backups.send_backup_report", return_value=True) as mock_resend, \
         patch("routers.backups._arquivo_zip", return_value=None):
        resend_backup_email(backup.id, req, db=db, ctx=_ctx(conta))
    assert mock_resend.call_args.kwargs["incluir_saude"] is False
    # Máquina de Cliente: os destinatários do reenvio são os do Cliente, não os da máquina
    assert mock_resend.call_args.kwargs["recipients"] == ["z@z.com"]


def test_reenvio_sem_destinatario_responde_400_com_motivo(db):
    """Máquina de Cliente sem e-mails no Cliente: antes caía em 500 "verifique o SMTP" (16/12/2026)."""
    conta, maquina, nvr_results = _criar_cenario_completo(db, incluir_saude_maquina=False)
    cliente = Customer(id=uuid.uuid4(), conta_id=conta.id, name="Cliente Sem Email", email_to=[])
    maquina.customer_id = cliente.id
    backup = Backup(id=uuid.uuid4(), machine_id=maquina.id, started_at=datetime(2026, 12, 11, 5, 0, 0),
                    finished_at=datetime(2026, 12, 11, 5, 2, 0), status="OK", nvr_results=nvr_results)
    db.add_all([cliente, backup])
    db.commit()
    db.refresh(maquina)
    req = SimpleNamespace(base_url="http://localhost:8000/")

    with patch("routers.backups.send_backup_report", return_value=True) as mock_send, \
         patch("routers.backups._arquivo_zip", return_value=None):
        with pytest.raises(HTTPException) as exc:
            resend_backup_email(backup.id, req, db=db, ctx=_ctx(conta))
    assert exc.value.status_code == 400
    assert "Cliente Sem Email" in exc.value.detail
    mock_send.assert_not_called()


def test_crud_e_bloqueio_edicao_maquina_vinculada(db):
    conta = Conta(id=uuid.uuid4(), nome="Conta CRUD", tipo="INTEGRADOR")
    db.add(conta)
    db.commit()
    ctx = _ctx(conta)

    # 1. Schemas tratam None como False na resposta
    assert CustomerResponse(
        id=uuid.uuid4(),
        name="C",
        backup_hour=2,
        backup_minute=0,
        created_at=datetime.utcnow(),
        email_incluir_saude=None,
    ).email_incluir_saude is False
    assert MachineResponse(
        id=uuid.uuid4(),
        name="M",
        backup_hour=2,
        backup_minute=0,
        api_key_prefix="sk_",
        created_at=datetime.utcnow(),
        email_incluir_saude=None,
    ).email_incluir_saude is False

    assert CustomerUpdate().email_incluir_saude is None
    assert MachineUpdate().email_incluir_saude is None

    # 2. CRUD Cliente
    cli_resp = create_customer(
        CustomerCreate(name="Cliente Saúde", email_to=["a@b.com"], email_incluir_saude=True),
        db=db,
        ctx=ctx,
    )
    assert cli_resp.email_incluir_saude is True
    cli_upd = update_customer(cli_resp.id, CustomerUpdate(email_incluir_saude=False), db=db, ctx=ctx)
    assert cli_upd.email_incluir_saude is False

    # 3. CRUD Máquina avulsa
    maq_resp = create_machine(
        MachineCreate(name="Maq Avulsa", email_to=["m@b.com"], email_incluir_saude=False),
        db=db,
        ctx=ctx,
    )
    assert maq_resp.email_incluir_saude is False
    maq_upd = update_machine(maq_resp.id, MachineUpdate(email_incluir_saude=True), db=db, ctx=ctx)
    assert maq_upd.email_incluir_saude is True
    logs = [l.message for l in db.query(AgentLog).filter_by(machine_id=maq_resp.id, event_type="alteracao_usuario")]
    assert any("saúde no e-mail" in m for m in logs)

    # 4. Vincular ao cliente e testar bloqueio HTTP 400
    link_machine(cli_resp.id, maq_resp.id, db=db, ctx=ctx)
    with pytest.raises(HTTPException) as exc:
        update_machine(maq_resp.id, MachineUpdate(email_incluir_saude=False), db=db, ctx=ctx)
    assert exc.value.status_code == 400
    assert "Opções do e-mail definidas pelo cliente Cliente Saúde" in exc.value.detail

    # Enviar o mesmo valor atual ou omitir o campo ao editar o nome continua permitido
    maq_mesmo = update_machine(maq_resp.id, MachineUpdate(name="Maq Vinculada", email_incluir_saude=True), db=db, ctx=ctx)
    assert maq_mesmo.name == "Maq Vinculada"


def test_pabx_e_hikcentral_falha_leitura_sem_falso_positivo_nem_vazamento(db, monkeypatch):
    conta = Conta(id=uuid.uuid4(), nome="Conta Falha", tipo="INTEGRADOR")
    db.add(conta)
    db.flush()

    machine = Machine(
        id=uuid.uuid4(),
        conta_id=conta.id,
        name="SRV-FALHA",
        api_key_hash="h_falha",
        api_key_prefix="sk_falha",
        email_incluir_saude=True,
    )
    db.add(machine)
    db.flush()

    pw = encrypt("123")
    pabx = NVR(
        id=uuid.uuid4(),
        machine_id=machine.id,
        name="PABX Falha",
        tipo="PABX",
        ip="192.168.10.250",
        username="admin",
        password=pw,
        active=True,
        config_extra={"monitorar": True},
        pabx_status={"atualizado_em": "2026-12-11T10:00:00", "erro": "HTTP 500 em 192.168.10.250:8443"},
    )
    hc = NVR(
        id=uuid.uuid4(),
        machine_id=machine.id,
        name="HC Falha",
        tipo="HIKCENTRAL",
        ip="192.168.10.200",
        username="admin",
        password=pw,
        active=True,
        hikcentral_status={"erro": "Timeout em http://192.168.10.200/artemis"},
    )
    db.add_all([pabx, hc])
    db.commit()

    enviados = _capturar_smtp(monkeypatch)
    assert send_backup_report(
        "SRV-FALHA",
        "11-12-2026",
        [{"nome": "PABX Falha", "tipo": "PABX", "status": "OK"}, {"nome": "HC Falha", "tipo": "HIKCENTRAL", "status": "OK"}],
        ["ti@x.com"],
        db,
        machine_id=machine.id,
        incluir_saude=True,
    )
    body = _corpo_texto(enviados[0])

    assert "Falha ao ler o PABX." in body
    assert "Asterisk: Ativo" not in body
    assert "Ramais: 0/0 online" not in body
    assert "192.168.10.250" not in body
    assert body.count("Falha ao ler o PABX.") == 1
    assert "Não foi possível ler o HikCentral." in body
    assert "192.168.10.200" not in body
    assert body.count("Não foi possível ler o HikCentral") == 1


def test_linhas_nvr_resume_setores_ruins_e_crc():
    linhas = _linhas_nvr({"disks": [
        {"device": "HDD1", "status": "OK", "setores_realocados": 4, "setores_pendentes": 1, "erros_crc": 3},
        {"device": "HDD2", "status": "OK", "setores_realocados": 0, "erros_crc": 0},
    ]})
    texto = "\n".join(linhas)
    assert "HDD1" in texto and "5 setor(es) ruim(ns)" in texto and "3 erro(s) de cabo (CRC)" in texto
    assert "setor(es) ruim" not in "\n".join(l for l in linhas if "HDD2" in l)
