"""Consulta dos PABX para o MCP (services/consultas_pabx.py): pede a leitura do PABX na hora (pedido do "Testar
conexão" com `leitura_status`, entregue no ping), espera e só então responde; sem leitura a tempo, devolve a guardada
com aviso."""
import uuid
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from services import consultas_onus, consultas_pabx, teste_conexao

FMT = "%Y-%m-%dT%H:%M:%S"
CLIENTE = SimpleNamespace(id=uuid.uuid4(), name="Navarro")


def _txt(segundos_atras: float) -> str:
    return (datetime.utcnow() - timedelta(seconds=segundos_atras)).strftime(FMT)


def _status(quando: str, offline=("1001",)):
    ramais = [{"numero": n, "nome": f"Sala {n}", "status": "OFFLINE" if n in offline else "ONLINE",
               "ip": "10.0.0.9", "offline_desde": _txt(900) if n in offline else None,
               "ultimo_online": _txt(1800)} for n in ("1000", "1001", "1002")]
    ramais.append({"numero": "1003", "nome": "Sem aparelho", "status": "OFFLINE", "offline_desde": _txt(9000),
                   "ultimo_online": None})
    return {"atualizado_em": quando, "erro": None, "asterisk": {"ativo": True, "versao": "11.25.3", "chamadas": 2},
            "ramais": ramais,
            "troncos": [{"peer": "LINHA", "nome": "LINHA", "status": "ONLINE", "desativado": False}],
            "registros": [], "filas": [{"numero": "9", "esperando": 1}], "saude": {"disco_pct": 40}, "avisos": []}


def _cenario(online=True, config=None, idade_s=600):
    pabx = SimpleNamespace(id=uuid.uuid4(), name="PABX", tipo="PABX", active=True, config_extra=config,
                           pabx_status=_status(_txt(idade_s)))
    maq = SimpleNamespace(id=uuid.uuid4(), name="NAVARRO SERVER", customer=CLIENTE, equipamentos=[pabx],
                          last_seen=datetime.utcnow(), active=True)
    return maq, pabx


class _Db:
    def __init__(self, nvr):
        self.nvr = nvr

    def expire_all(self):
        pass

    def get(self, _modelo, _id):
        return self.nvr


@pytest.fixture
def ambiente(monkeypatch):
    def montar(online=True, ctx_testa=True, **kw):
        maq, pabx = _cenario(online, **kw)
        monkeypatch.setattr(consultas_pabx, "_maquinas", lambda db, ctx, customer_id=None, machine_id=None: [maq])
        monkeypatch.setattr(consultas_pabx, "check_machine_online", lambda m: online)
        monkeypatch.setattr(consultas_onus, "check_machine_online", lambda m: online)
        return maq, pabx, _Db(pabx), SimpleNamespace(pode_testar=ctx_testa)
    return montar


def test_le_na_hora_e_responde_com_a_leitura_nova(ambiente):
    maq, pabx, db, ctx = ambiente()
    tarefas = []

    def dormir(_s):
        tarefa = teste_conexao.proxima_para(str(maq.id))
        if tarefa:
            tarefas.append(tarefa)
            pabx.pabx_status = _status(datetime.utcnow().strftime(FMT), offline=())
            teste_conexao.registrar_progresso(str(maq.id), {
                "task_id": tarefa["task_id"], "etapas": [], "concluido": True, "ok": True, "mensagem": "ok"})

    r = consultas_pabx.consultar_pabx(db, ctx, equipamento_id=pabx.id,
                                      montar_tarefa=lambda m, e: {"tipo": "PABX", "leitura_status": True},
                                      dormir=dormir, espera_s=5)
    eq = r["equipamentos"][0]
    assert len(tarefas) == 1 and tarefas[0]["leitura_status"] is True
    assert eq["lido_agora"] is True and "aviso" not in eq
    assert [x["numero"] for x in eq["ramais"]] == ["1003"]          # só os offline (PROBLEMAS)
    assert "nunca visto" in eq["ramais"][0]["avisa"]
    assert eq["filas"][0]["esperando"] == 1 and r["totais"]["ramais_offline"] == 1


def test_agente_antigo_responde_sem_ler_nao_conta_como_agora(ambiente):
    maq, pabx, db, ctx = ambiente()

    def dormir(_s):
        tarefa = teste_conexao.proxima_para(str(maq.id))
        if tarefa:  # o teste de login antigo termina ok, mas nenhum status novo chega
            teste_conexao.registrar_progresso(str(maq.id), {
                "task_id": tarefa["task_id"], "etapas": [], "concluido": True, "ok": True, "mensagem": "ok"})

    r = consultas_pabx.consultar_pabx(db, ctx, montar_tarefa=lambda m, e: {}, dormir=dormir, espera_s=5)
    eq = r["equipamentos"][0]
    assert eq["lido_agora"] is False and "1.1.85" in eq["aviso"]


def test_leitura_recente_vale_sem_pedir(ambiente):
    _, _, db, ctx = ambiente(idade_s=5)
    r = consultas_pabx.consultar_pabx(db, ctx, montar_tarefa=lambda m, e: pytest.fail("não devia pedir"),
                                      dormir=lambda s: None)
    eq = r["equipamentos"][0]
    assert eq["lido_agora"] is True and eq["lido_ha_s"] <= 6


def test_maquina_offline_e_sem_resposta_usam_a_guardada(ambiente):
    _, _, db, ctx = ambiente(online=False)
    r = consultas_pabx.consultar_pabx(db, ctx, montar_tarefa=lambda m, e: {}, dormir=lambda s: None, espera_s=1)
    assert "offline" in r["equipamentos"][0]["aviso"]
    _, _, db, ctx = ambiente()
    r = consultas_pabx.consultar_pabx(db, ctx, montar_tarefa=lambda m, e: {}, dormir=lambda s: None, espera_s=0)
    eq = r["equipamentos"][0]
    assert eq["lido_agora"] is False and "o PABX não respondeu" in eq["aviso"]
    assert [x["numero"] for x in eq["ramais"]] == ["1001", "1003"] and eq["ramais"][0]["offline_ha_min"] == 15


def test_filtros_monitoramento_e_situacao(ambiente):
    _, _, db, ctx = ambiente(config={"sem_aviso": ["ramal:1001"]})
    r = consultas_pabx.consultar_pabx(db, ctx, busca="sala 1002", situacao="todos", atualizar=False)
    assert [x["numero"] for x in r["equipamentos"][0]["ramais"]] == ["1002"]
    r = consultas_pabx.consultar_pabx(db, ctx, busca="1001", atualizar=False)
    assert r["equipamentos"][0]["ramais"][0]["avisa"] == "aviso desligado"
    with pytest.raises(HTTPException):
        consultas_pabx.consultar_pabx(db, ctx, situacao="xyz", atualizar=False)
    _, pabx, db, ctx = ambiente(config={"monitorar": False})
    assert consultas_pabx.consultar_pabx(db, ctx, atualizar=False)["equipamentos"] == []
    with pytest.raises(HTTPException):
        consultas_pabx.consultar_pabx(db, ctx, equipamento_id=pabx.id, atualizar=False)
