"""Consulta das ONUs para o MCP (services/consultas_onus.py): pede a leitura da OLT na hora (pedido do "Testar
conexão" entregue no ping), espera e só então responde; sem leitura a tempo, devolve a lista guardada com aviso."""
import uuid
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from services import consultas_onus, teste_conexao


def _onu(indice, estado="ONLINE", nome=None, serial=None, qualidade="BOM"):
    o = {"indice": indice, "slot": 1, "pon": int(indice.split("/")[1]), "onu": int(indice.split("/")[2]),
         "estado": estado, "tipo": "HG6145E", "serial": serial or f"FHTT{indice.replace('/', '')}", "qualidade": qualidade}
    if nome:
        o["nome"] = nome
    return o


def _status(onus, quando="2026-12-01T15:00:00"):
    return {"atualizado_em": quando, "olts": [{"nome": "OLT Foz", "ip": "192.168.98.2", "coletado_em": quando, "onus": onus}]}


CLIENTE = SimpleNamespace(id=uuid.uuid4(), name="Wyndham-Foz")


def _cenario(online=True):
    olt = SimpleNamespace(id=uuid.uuid4(), name="OLT-FOZ", tipo="OLT", active=True,
                          olt_status=_status([_onu("1/1/1", nome="QUARTO 229"), _onu("1/1/2", "SEM_ENERGIA")]))
    maq = SimpleNamespace(id=uuid.uuid4(), name="Servidor-OLT", customer=CLIENTE, equipamentos=[olt],
                          last_seen=datetime.utcnow() - timedelta(seconds=10 if online else 3600), active=True)
    return maq, olt


class _Db:
    def __init__(self, olt):
        self.olt = olt

    def expire_all(self):
        pass

    def get(self, _modelo, _id):
        return self.olt


@pytest.fixture
def ambiente(monkeypatch):
    def montar(online=True, ctx_testa=True):
        maq, olt = _cenario(online)
        monkeypatch.setattr(consultas_onus, "_maquinas", lambda db, ctx, customer_id=None, machine_id=None: [maq])
        monkeypatch.setattr(consultas_onus, "check_machine_online", lambda m: online)
        ctx = SimpleNamespace(pode_testar=ctx_testa)
        return maq, olt, _Db(olt), ctx
    return montar


def test_le_na_hora_e_responde_com_a_lista_nova(ambiente, monkeypatch):
    maq, olt, db, ctx = ambiente()
    chamadas = []

    def dormir(_s):
        # o agente pega o pedido no ping, lê a OLT e grava o status novo antes de concluir o teste
        tarefa = teste_conexao.proxima_para(str(maq.id))
        if tarefa:
            chamadas.append(tarefa)
            olt.olt_status = _status([_onu("1/1/1", nome="QUARTO 229"), _onu("1/1/2", "ONLINE")], "2026-12-01T15:31:00")
            teste_conexao.registrar_progresso(str(maq.id), {
                "task_id": tarefa["task_id"], "etapas": [], "concluido": True, "ok": True, "mensagem": "ok"})

    r = consultas_onus.consultar_onus(db, ctx, equipamento_id=olt.id, montar_tarefa=lambda m, e: {"tipo": "OLT"},
                                      dormir=dormir, espera_s=5)
    eq = r["equipamentos"][0]
    assert len(chamadas) == 1
    assert eq["lido_agora"] is True and "aviso" not in eq
    assert eq["dados_de"] == "2026-12-01T15:31:00"
    assert eq["olts"][0]["totais"]["online"] == 2 and r["totais"]["fora"] == 0


def test_maquina_offline_devolve_lista_guardada_com_aviso(ambiente):
    _, olt, db, ctx = ambiente(online=False)
    r = consultas_onus.consultar_onus(db, ctx, montar_tarefa=lambda m, e: {}, dormir=lambda s: None, espera_s=1)
    eq = r["equipamentos"][0]
    assert eq["lido_agora"] is False and "offline" in eq["aviso"]
    assert eq["dados_de"] == "2026-12-01T15:00:00"
    assert r["totais"]["fora"] == 1


def test_sem_resposta_no_prazo_avisa_e_usa_a_guardada(ambiente):
    _, olt, db, ctx = ambiente()
    r = consultas_onus.consultar_onus(db, ctx, montar_tarefa=lambda m, e: {}, dormir=lambda s: None, espera_s=0)
    eq = r["equipamentos"][0]
    assert eq["lido_agora"] is False and "não respondeu" in eq["aviso"]


def test_perfil_leitura_nao_pede_leitura(ambiente):
    _, _, db, ctx = ambiente(ctx_testa=False)
    r = consultas_onus.consultar_onus(db, ctx, montar_tarefa=lambda m, e: pytest.fail("não devia pedir"),
                                      dormir=lambda s: None)
    assert "perfil" in r["equipamentos"][0]["aviso"]


def test_filtros_busca_e_situacao(ambiente):
    _, _, db, ctx = ambiente()
    r = consultas_onus.consultar_onus(db, ctx, busca="quarto 229", atualizar=False)
    assert [o["indice"] for o in r["equipamentos"][0]["olts"][0]["onus"]] == ["1/1/1"]
    r = consultas_onus.consultar_onus(db, ctx, busca="fhtt112", atualizar=False)
    assert [o["indice"] for o in r["equipamentos"][0]["olts"][0]["onus"]] == ["1/1/2"]
    r = consultas_onus.consultar_onus(db, ctx, situacao="problemas", atualizar=False)
    assert [o["estado"] for o in r["equipamentos"][0]["olts"][0]["onus"]] == ["SEM_ENERGIA"]
    with pytest.raises(HTTPException):
        consultas_onus.consultar_onus(db, ctx, situacao="xyz", atualizar=False)


def test_busca_ignora_acento_e_separador_do_mac():
    assert consultas_onus.casa_busca("recepcao", ["RECEPÇÃO 1"])
    assert consultas_onus.casa_busca("aabbcc", ["AA:BB:CC:00:11:22"])
    assert not consultas_onus.casa_busca("sala 2", ["SALA 1"])


def test_nao_autorizadas_aparecem_por_olt(ambiente):
    _, olt, db, ctx = ambiente()
    olt.olt_status["olts"][0]["nao_autorizadas"] = [
        {"slot": 1, "pon": 5, "tipo": "5506-04-FA", "serial": "FHTT969ebfe8", "indice_pon": "1/5"}]
    r = consultas_onus.consultar_onus(db, ctx, atualizar=False)
    assert r["equipamentos"][0]["olts"][0]["nao_autorizadas"] == [
        {"slot": 1, "pon": 5, "tipo": "5506-04-FA", "serial": "FHTT969ebfe8"}]
    assert r["totais"]["nao_autorizadas"] == 1


def test_nao_autorizadas_sem_leitura_fica_none(ambiente):
    _, _, db, ctx = ambiente()
    r = consultas_onus.consultar_onus(db, ctx, atualizar=False)
    assert r["equipamentos"][0]["olts"][0]["nao_autorizadas"] is None
    assert r["totais"]["nao_autorizadas"] == 0
