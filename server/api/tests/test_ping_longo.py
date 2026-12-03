"""Ping longo (agente >= 1.1.82): o pedido criado enquanto o ping espera sai na hora (`aviso_ping`), e as leituras
recentes de OLT e de câmeras valem como leitura de agora."""
import asyncio
import threading
import time
import uuid
from datetime import datetime, timedelta

from routers import agent as agent_router
from services import aviso_ping, leitura_cameras, teste_conexao
from services.consultas_onus import idade_da_lista


def _esperar(machine_id, longo=True, **kw):
    opcoes = dict(suporta_teste_conexao=True, suporta_comando_alarme=True, suporta_status_cameras=True,
                  suporta_leitura_cameras=True)
    opcoes.update(kw)
    return agent_router._esperar_pedidos(machine_id, str(machine_id), False, longo, **opcoes)


def test_pedido_criado_durante_a_espera_sai_na_hora(monkeypatch):
    monkeypatch.setattr(agent_router, "_read_request_flags", lambda mid: (False, False))
    mid = uuid.uuid4()

    def criar_depois():
        time.sleep(0.3)
        teste_conexao.criar(str(mid), str(uuid.uuid4()), {"name": "OLT"})

    threading.Thread(target=criar_depois).start()
    inicio = time.monotonic()
    resp = asyncio.run(_esperar(mid))
    # Sem o aviso, só sairia na conferência seguinte (3 s depois, no ping longo)
    assert resp is not None and resp.conexao_task["name"] == "OLT"
    assert time.monotonic() - inicio < 2


def test_sem_pedido_o_ping_termina_no_prazo(monkeypatch):
    monkeypatch.setattr(agent_router, "_read_request_flags", lambda mid: (False, False))
    monkeypatch.setattr(agent_router, "ESPERA_CURTA_S", 0.3)
    inicio = time.monotonic()
    assert asyncio.run(_esperar(uuid.uuid4(), longo=False)) is None
    assert time.monotonic() - inicio < 2


def test_restart_marcado_encerra_a_espera(monkeypatch):
    monkeypatch.setattr(agent_router, "_read_request_flags", lambda mid: (True, False))
    inicio = time.monotonic()
    assert asyncio.run(_esperar(uuid.uuid4())) is None
    assert time.monotonic() - inicio < 1


def test_acordar_sem_ping_esperando_nao_falha():
    aviso_ping.acordar(uuid.uuid4())


def test_status_de_cameras_recente_e_reaproveitado():
    mid, eq = str(uuid.uuid4()), str(uuid.uuid4())
    pedido, nova = leitura_cameras.criar(mid, eq, {"name": "NVR"}, somente_status=True)
    assert nova
    entry = leitura_cameras._tarefas[f"{eq}:status"]
    leitura_cameras._concluir(entry, True, None, time.monotonic())
    de_novo, nova = leitura_cameras.criar(mid, eq, {"name": "NVR"}, somente_status=True)
    assert not nova and de_novo["task_id"] == pedido["task_id"] and de_novo["ok"] is True
    # Velha demais: pede outra
    entry["terminado_em"] = time.monotonic() - leitura_cameras.STATUS_RECENTE_S - 1
    outra, nova = leitura_cameras.criar(mid, eq, {"name": "NVR"}, somente_status=True)
    assert nova and outra["task_id"] != pedido["task_id"]


def test_idade_da_lista_da_olt():
    agora = datetime(2026, 12, 3, 12, 0, 0)
    lista = {"atualizado_em": "2026-12-03T11:59:40", "olts": [{"nome": "A", "onus": []}]}
    assert idade_da_lista(lista, agora) == 20
    assert idade_da_lista({**lista, "olts": [{"nome": "A", "erro": "sem resposta"}]}, agora) is None
    assert idade_da_lista({}, agora) is None
    assert idade_da_lista({**lista, "atualizado_em": None}, agora) is None


def test_sinal_das_onus_somado_no_maximo_a_cada_5_min():
    from services import historico

    class Falso:
        id = uuid.uuid4()

    chamadas = []

    class Db:
        def query(self, *a):
            chamadas.append(1)
            raise StopIteration  # basta saber se tentou consultar

    t0 = datetime(2026, 12, 3, 12, 0, 0)
    leituras = {"x": ("ONU", {"sinal": -20.0})}
    for t, consulta in ((t0, True), (t0 + timedelta(seconds=30), False), (t0 + timedelta(minutes=5), True)):
        antes = len(chamadas)
        try:
            historico._somar_onus_do_dia(Db(), Falso, leituras, t)
        except StopIteration:
            pass
        assert (len(chamadas) > antes) is consulta
