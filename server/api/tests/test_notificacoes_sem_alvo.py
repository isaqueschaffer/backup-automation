"""Alerta cujo alvo deixou de ser monitorado tem de fechar (caso real: câmera 'PERIMETRO 21', desmarcada, ficou
aberta e parada de 16/11 a 07/12/2026). Roda com SQLite em memória."""
import uuid
from datetime import datetime, timedelta
from types import SimpleNamespace

from database import Base, SessionLocal, engine
from models import Conta, Machine, Notificacao, NotificacaoPersonalizada, NVR, NVRCamera
from routers.notificacoes import atualizar_camera_notificacao, atualizar_olt_notificacao
from schemas import CameraNotificarUpdate, OltNotificarUpdate
from services.notificacoes import encerrar_sem_alvo, verificar_agentes_offline, verificar_cameras_offline

AGORA = datetime(2026, 12, 7, 12, 0, 0)
_TABELAS = [Base.metadata.tables[n] for n in (
    "contas", "clients", "nvrs", "nvr_cameras", "notificacoes", "notificacoes_personalizadas",
    "configuracoes_notificacao")]


def _db():
    Base.metadata.create_all(bind=engine, tables=_TABELAS)
    return SessionLocal()


def _cenario(db, tipo="NVR"):
    conta = Conta(id=uuid.uuid4(), nome=f"Conta {uuid.uuid4().hex[:6]}", tipo="INTEGRADOR")
    mid = uuid.uuid4()
    maquina = Machine(id=mid, conta_id=conta.id, name="Maquina", api_key_hash=mid.hex, api_key_prefix="sk_t",
                      backup_hour=2, backup_minute=0, active=True)
    nvr = NVR(id=uuid.uuid4(), machine_id=mid, tipo=tipo, name="Equip", ip="127.0.0.1", username="x", password="x",
              active=True)
    camera = NVRCamera(id=uuid.uuid4(), nvr_id=nvr.id, canal=1, nome="PERIMETRO 21", notificar_offline=True)
    db.add_all([conta, maquina, nvr, camera])
    db.commit()
    return conta, maquina, nvr, camera


def _alerta(db, conta, tipo="CAMERA_OFFLINE", **alvo):
    n = Notificacao(id=uuid.uuid4(), conta_id=conta.id, tipo=tipo, titulo="t", mensagem="m", **alvo)
    db.add(n)
    db.commit()
    return n


def _aberta(db, n) -> bool:
    db.commit()
    db.refresh(n)
    return n.resolvido_em is None


def test_camera_desmarcada_sendo_a_unica_do_equipamento_fecha():
    db = _db()
    try:
        conta, _, nvr, camera = _cenario(db)
        n = _alerta(db, conta, nvr_id=nvr.id, camera_id=camera.id)
        camera.notificar_offline = False
        db.commit()
        verificar_cameras_offline(db, agora=AGORA)  # o equipamento fica sem câmera marcada e é pulado
        encerrar_sem_alvo(db, AGORA)
        assert not _aberta(db, n)
    finally:
        db.close()


def test_alerta_de_alvo_ativo_continua_aberto():
    db = _db()
    try:
        conta, maquina, nvr, camera = _cenario(db)
        n_camera = _alerta(db, conta, nvr_id=nvr.id, camera_id=camera.id)
        n_agente = _alerta(db, conta, tipo="AGENTE_OFFLINE", machine_id=maquina.id)
        encerrar_sem_alvo(db, AGORA)
        assert _aberta(db, n_camera) and _aberta(db, n_agente)
    finally:
        db.close()


def test_equipamento_ou_maquina_desativados_fecham():
    db = _db()
    try:
        conta, _, nvr, _ = _cenario(db)
        n_equip = _alerta(db, conta, tipo="ALARME", nvr_id=nvr.id)
        nvr.active = False
        conta2, maquina2, nvr2, _ = _cenario(db)
        n_agente = _alerta(db, conta2, tipo="AGENTE_OFFLINE", machine_id=maquina2.id)
        n_equip2 = _alerta(db, conta2, tipo="PABX", nvr_id=nvr2.id)
        maquina2.active = False
        db.commit()
        encerrar_sem_alvo(db, AGORA)
        assert not _aberta(db, n_equip) and not _aberta(db, n_agente) and not _aberta(db, n_equip2)
    finally:
        db.close()


def test_personalizada_desativada_fecha():
    db = _db()
    try:
        conta, *_ = _cenario(db)
        definicao = NotificacaoPersonalizada(id=uuid.uuid4(), conta_id=conta.id, titulo="t", mensagem="m",
                                             modo="DATA", data_alvo=AGORA.date(), ativo=False)
        db.add(definicao)
        db.commit()
        n = _alerta(db, conta, tipo="PERSONALIZADA", definicao_id=definicao.id)
        encerrar_sem_alvo(db, AGORA)
        assert not _aberta(db, n)
    finally:
        db.close()


def _admin(conta):
    return SimpleNamespace(conta_id=conta.id, super_admin=False, maquinas_permitidas=None)


def test_desligar_a_camera_na_tela_fecha_na_hora():
    db = _db()
    try:
        conta, _, nvr, camera = _cenario(db)
        n = _alerta(db, conta, nvr_id=nvr.id, camera_id=camera.id)
        atualizar_camera_notificacao(camera.id, CameraNotificarUpdate(notificar_offline=False), db, _admin(conta))
        assert not _aberta(db, n)
    finally:
        db.close()


def test_desligar_o_aviso_da_olt_fecha_mesmo_com_leitura_velha():
    db = _db()
    try:
        conta, _, nvr, _ = _cenario(db, tipo="OLT")
        n = _alerta(db, conta, tipo="ONU_OFFLINE", nvr_id=nvr.id, referencia="OLT 1")
        nvr.olt_status = {"atualizado_em": "2026-11-01T00:00:00", "olts": []}
        db.commit()
        atualizar_olt_notificacao(nvr.id, OltNotificarUpdate(onu_offline=False), db, _admin(conta))
        assert not _aberta(db, n)
    finally:
        db.close()


def test_agente_offline_informa_horario_de_brasilia():
    db = _db()
    try:
        conta, maquina, *_ = _cenario(db)
        maquina.last_seen = datetime(2026, 12, 6, 10, 10)  # UTC, como no banco
        db.commit()
        verificar_agentes_offline(db, agora=maquina.last_seen + timedelta(hours=1))
        db.commit()
        n = db.query(Notificacao).filter_by(conta_id=conta.id, tipo="AGENTE_OFFLINE").one()
        assert "06/12/2026 07:10 (horário de Brasília)" in n.mensagem
    finally:
        db.close()
