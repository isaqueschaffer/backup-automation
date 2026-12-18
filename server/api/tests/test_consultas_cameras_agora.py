"""Status das câmeras na hora nas consultas das IAs (services/consultas_cameras_agora.py)."""
import asyncio
from datetime import datetime

from sqlalchemy.orm import Session

from database import engine
from models import Machine, NVR
from routers.agent import ping_agent, receive_leitura_cameras
from schemas import LeituraCamerasEnvio, PingRequest
from services import consultas, consultas_cameras_agora as agora_svc, leitura_cameras as lc
from tests.test_leitura_cameras import _banco, _camera, _maquina_e_nvr


class _Ctx:
    pode_testar = True
    maquinas_permitidas = None

    def __init__(self, conta_id):
        self.conta_id = conta_id


def _cenario():
    db = _banco()
    machine, nvr = _maquina_e_nvr(db)
    machine.last_seen = datetime.utcnow()
    nvr.last_recording_status = [_camera(1, mapa="x" * 15, gravacao="COM_GRAVACAO")]
    db.commit()
    lc._tarefas.clear()
    return db, machine.id, nvr.id, _Ctx(machine.conta_id)


def test_pede_so_status_espera_o_agente_e_devolve_o_estado_novo():
    db, mid, eid, ctx = _cenario()

    def agente(_):
        (task,) = lc.proximas_status(str(mid))
        assert task["somente_status"] and lc.proxima_para(str(mid)) is None
        with Session(bind=engine) as outra:
            receive_leitura_cameras(
                LeituraCamerasEnvio(task_id=task["task_id"], etapa="status", cameras=[_camera(1, online=False)],
                                    concluido=True, ok=True, mensagem="1 lida"),
                machine=outra.get(Machine, mid), db=outra)

    linhas = agora_svc.atualizar(db, ctx, machine_id=mid, montar_tarefa=lambda m, e: {"tipo": "NVR"}, dormir=agente)
    assert [linha["lido_agora"] for linha in linhas] == [True]
    r = agora_svc.anexar(consultas.consultar_cameras(db, ctx, machine_id=mid), linhas)
    cam = r["cameras"][0]
    assert cam["situacao"] == "OFFLINE" and cam["lido_agora"] and r["leitura_na_hora"]["sem_leitura"] == []
    gravada = db.get(NVR, eid).last_recording_status[0]
    assert gravada["mapa"] == "x" * 15 and gravada["offline_desde"]  # a gravação conhecida fica


def test_agente_antigo_e_maquina_offline_ficam_com_o_motivo():
    db, mid, _, ctx = _cenario()

    def agente_antigo(_):
        lc.recusar_pendentes(str(mid), somente_status=True)

    linhas = agora_svc.atualizar(db, ctx, machine_id=mid, montar_tarefa=lambda m, e: {}, dormir=agente_antigo)
    assert not linhas[0]["lido_agora"] and lc.VERSAO_MINIMA_STATUS in linhas[0]["detalhe"]

    db.get(Machine, mid).last_seen = None
    db.commit()
    lc._tarefas.clear()
    linhas = agora_svc.atualizar(db, ctx, machine_id=mid, montar_tarefa=lambda m, e: {}, dormir=lambda _: None)
    assert "offline" in linhas[0]["detalhe"] and not lc._tarefas


def test_ping_entrega_todos_os_pedidos_de_status_so_a_quem_declara(monkeypatch):
    async def na_mesma_thread(funcao, *args):  # o SQLite dos testes não troca de thread
        return funcao(*args)

    monkeypatch.setattr(asyncio, "to_thread", na_mesma_thread)
    db, mid, eid, _ = _cenario()
    lc.criar(str(mid), str(eid), {"tipo": "NVR"}, somente_status=True)
    lc.criar(str(mid), "outro", {"tipo": "NVR"}, somente_status=True)
    resposta = asyncio.run(ping_agent(PingRequest(recursos=["leitura_cameras", "status_cameras"]),
                                      machine=db.get(Machine, mid), db=db))
    assert [t["equipamento_id"] for t in resposta.status_cameras_tasks] == [str(eid), "outro"]


def test_pedido_de_status_nao_atrapalha_a_leitura_do_painel():
    lc._tarefas.clear()
    completo, _ = lc.criar("m1", "e1", {})
    status, nova = lc.criar("m1", "e1", {}, somente_status=True)
    assert nova and status["task_id"] != completo["task_id"]
    assert lc.estado("m1", "e1")["task_id"] == completo["task_id"]
    assert [t["task_id"] for t in lc.proximas_status("m1")] == [status["task_id"]]
    assert lc.proxima_para("m1")["task_id"] == completo["task_id"]
