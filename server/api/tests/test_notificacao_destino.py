"""Destino do clique numa notificação (GET /notificacoes): a máquina do equipamento, que os alertas de equipamento não
guardam (só `nvr_id`), e o canal da câmera na Galeria. Roda com SQLite em memória (como test_alarmes_notificacao)."""
import uuid
from datetime import datetime

from database import Base, SessionLocal, engine
from models import Conta, Machine, NVR, NVRCamera, Notificacao
from routers.notificacoes import _com_destino

_TABELAS = [Base.metadata.tables[n] for n in ("contas", "clients", "nvrs", "nvr_cameras", "notificacoes")]
AGORA = datetime(2026, 12, 21, 12, 0, 0)


def test_completa_maquina_do_equipamento_e_canal_da_camera():
    Base.metadata.create_all(bind=engine, tables=_TABELAS)
    db = SessionLocal()
    try:
        conta = Conta(id=uuid.uuid4(), nome="Conta", tipo="INTEGRADOR")
        mid = uuid.uuid4()
        maquina = Machine(id=mid, conta_id=conta.id, name="Servidor", api_key_hash=mid.hex, api_key_prefix="sk_t",
                          backup_hour=2, backup_minute=0, active=True)
        nvr = NVR(id=uuid.uuid4(), machine_id=mid, tipo="NVR", name="NVR 01", ip="10.0.0.5", username="admin",
                  password="x", active=True)
        cam = NVRCamera(id=uuid.uuid4(), nvr_id=nvr.id, canal=7, nome="Portão")
        db.add_all([conta, maquina, nvr, cam])
        db.flush()
        comuns = dict(conta_id=conta.id, criado_em=AGORA, atualizado_em=AGORA)
        cam_off = Notificacao(id=uuid.uuid4(), tipo="CAMERA_OFFLINE", titulo="t", mensagem="m", nvr_id=nvr.id,
                              camera_id=cam.id, **comuns)
        backup = Notificacao(id=uuid.uuid4(), tipo="BACKUP_FALHOU", titulo="t", mensagem="m", machine_id=mid, **comuns)
        avulsa = Notificacao(id=uuid.uuid4(), tipo="PERSONALIZADA", titulo="t", mensagem="m", **comuns)
        db.add_all([cam_off, backup, avulsa])
        db.commit()

        por_tipo = {r.tipo: r for r in _com_destino(db, [cam_off, backup, avulsa])}
        assert por_tipo["CAMERA_OFFLINE"].machine_id == mid and por_tipo["CAMERA_OFFLINE"].camera_canal == 7
        assert por_tipo["BACKUP_FALHOU"].machine_id == mid and por_tipo["BACKUP_FALHOU"].camera_canal is None
        assert por_tipo["PERSONALIZADA"].machine_id is None
        # Só na resposta: a notificação guardada continua sem machine_id
        db.refresh(cam_off)
        assert cam_off.machine_id is None
    finally:
        db.close()
