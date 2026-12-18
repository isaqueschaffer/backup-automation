"""Leitura de câmeras e gravações sem backup (services/leitura_cameras.py e POST /agent/cameras/leitura)."""
import uuid
from datetime import datetime

from sqlalchemy import JSON
from sqlalchemy.dialects.postgresql import ARRAY

from database import Base, SessionLocal, engine
from models import Conta, Machine, NVR
from routers.agent import receive_leitura_cameras
from schemas import LeituraCamerasEnvio
from services import leitura_cameras as lc


def _novo(maquina="m1", eq="e1"):
    lc._tarefas.clear()
    return lc.criar(maquina, eq, {"tipo": "NVR", "name": "N", "password": "x"})


def test_fluxo_lista_e_final():
    est, nova = _novo()
    assert nova and est["fase"] == "aguardando"
    assert lc.criar("m1", "e1", {}) == (est, False)  # pedido repetido devolve a mesma leitura
    assert lc.proxima_para("outra") is None
    task = lc.proxima_para("m1")
    assert task["task_id"] == est["task_id"] and lc.proxima_para("m1") is None
    assert lc.estado("m1", "e1")["fase"] == "lendo_cameras"

    assert lc.registrar("outra", est["task_id"], False, None, "x", True) is None  # outra máquina não mexe
    assert lc.registrar("m1", est["task_id"], False, None, "3 câmeras", True) == "e1"
    assert lc.estado("m1", "e1")["fase"] == "verificando_gravacao"
    assert lc.registrar("m1", est["task_id"], True, True, "ok", True) == "e1"
    fim = lc.estado("m1", "e1")
    assert fim["concluido"] and fim["ok"] and lc._tarefas["e1"]["task"] is None  # senha não fica guardada
    assert lc.registrar("m1", est["task_id"], True, True, "ok", True) is None
    assert lc.estado("outra", "e1") is None
    assert lc.criar("m1", "e1", {})[1] is True  # terminada: um novo pedido lê de novo


def test_prazos_e_agente_antigo():
    _novo()
    lc._tarefas["e1"]["criado_em"] -= lc.ESPERA_ENTREGA_S + 1
    e = lc.estado("m1", "e1")
    assert e["concluido"] and e["ok"] is False and "offline" in e["mensagem"]

    _novo()
    lc.recusar_pendentes("m1")
    e = lc.estado("m1", "e1")
    assert e["concluido"] and lc.VERSAO_MINIMA in e["mensagem"] and lc.proxima_para("m1") is None


def _banco():
    for tabela in Base.metadata.tables.values():
        for coluna in tabela.columns:
            if isinstance(coluna.type, ARRAY):
                coluna.type = JSON()
    Base.metadata.create_all(bind=engine)
    return SessionLocal()


def _maquina_e_nvr(db):
    conta = Conta(id=uuid.uuid4(), nome="Conta Leitura", tipo="INTEGRADOR")
    mid = uuid.uuid4()
    machine = Machine(id=mid, conta_id=conta.id, name="Maq", api_key_hash=mid.hex, api_key_prefix="sk_t",
                      backup_hour=2, backup_minute=0, active=True)
    nvr = NVR(id=uuid.uuid4(), machine_id=mid, tipo="NVR", name="NVR 1", ip="10.0.0.2", username="a", password="x",
              active=True)
    db.add_all([conta, machine, nvr])
    db.commit()
    return machine, nvr


def _camera(canal, online=True, mapa="", gravacao="NAO_VERIFICADO"):
    return {"canal": canal, "nome": f"Cam {canal}", "ip": "10.0.0.9", "online": online,
            "status_comunicacao": "ONLINE" if online else "OFFLINE", "status_gravacao": gravacao,
            "total_dias": len(mapa), "mapa": mapa}


def test_grava_lista_e_depois_gravacao_sem_contar_como_backup():
    db = _banco()
    machine, nvr = _maquina_e_nvr(db)
    lc._tarefas.clear()
    est, _ = lc.criar(str(machine.id), str(nvr.id), {"tipo": "NVR", "name": nvr.name})
    lc.proxima_para(str(machine.id))

    def enviar(etapa, cameras, concluido=False):
        corpo = LeituraCamerasEnvio(task_id=est["task_id"], etapa=etapa, cameras=cameras, concluido=concluido,
                                    ok=True if concluido else None)
        return receive_leitura_cameras(corpo, machine=machine, db=db)

    assert enviar("lista", [_camera(1), _camera(2, online=False)])["status"] == "ok"
    db.refresh(nvr)
    assert [c["canal"] for c in nvr.last_recording_status] == [1, 2] and nvr.gravacao_lida_em is None

    enviar("final", [_camera(1, mapa="█" * 15, gravacao="COM_GRAVACAO"), _camera(2, online=False)], concluido=True)
    db.refresh(nvr)
    assert nvr.last_recording_status[0]["status_gravacao"] == "COM_GRAVACAO"
    assert nvr.gravacao_lida_em is not None and nvr.gravacao_lida_em.tzinfo is None
    assert nvr.ultimo_backup_em is None

    # Nova leitura: a lista não apaga a gravação já conhecida
    est, _ = lc.criar(str(machine.id), str(nvr.id), {"tipo": "NVR", "name": nvr.name})
    lc.proxima_para(str(machine.id))
    enviar("lista", [_camera(1, online=False), _camera(2)])
    db.refresh(nvr)
    primeira = nvr.last_recording_status[0]
    assert primeira["mapa"] == "█" * 15 and primeira["status_comunicacao"] == "OFFLINE"

    assert receive_leitura_cameras(LeituraCamerasEnvio(task_id="inexistente", cameras=[]),
                                   machine=machine, db=db)["status"] == "ignorado"
