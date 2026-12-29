"""Situação atual dos equipamentos (services/situacao_atual.py): o começo dos três PDFs. Confere as contagens e há
quanto tempo cada item está com problema: ONUs (com troca de motivo e sinal por dias), câmeras (offline e mapa de
gravação), HDs, PABX, antenas e centrais de alarme."""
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

import pytest
from sqlalchemy import JSON
from sqlalchemy.dialects.postgresql import ARRAY

from auth import Contexto
from database import Base, SessionLocal, engine
from models import NVR, Conta, Customer, HistoricoEvento, HistoricoLeitura, Machine
from services import historico, situacao_atual

AGORA = datetime(2026, 12, 29, 15, 0, 0)   # 12h de Brasília
HOJE = datetime(2026, 12, 29, 3, 0, 0)     # meia-noite de Brasília, em UTC


@pytest.fixture()
def db():
    for tabela in Base.metadata.tables.values():
        for coluna in tabela.columns:
            if isinstance(coluna.type, ARRAY):
                coluna.type = JSON()
    Base.metadata.create_all(bind=engine)
    sessao = SessionLocal()
    sessao.query(HistoricoEvento).delete()
    sessao.query(HistoricoLeitura).delete()
    sessao.commit()
    historico._ultima_soma_onus.clear()
    yield sessao
    sessao.close()


def _equipamento(db, tipo, nome="Equip", **campos):
    conta = Conta(id=uuid.uuid4(), nome="Conta", tipo="INTEGRADOR")
    cliente = Customer(id=uuid.uuid4(), conta_id=conta.id, name="Navarro")
    mid = uuid.uuid4()
    m = Machine(id=mid, conta_id=conta.id, customer_id=cliente.id, name="Servidor", api_key_hash=mid.hex,
                api_key_prefix="sk_t", active=True, last_seen=AGORA, created_at=datetime(2026, 9, 1))
    nvr = NVR(id=uuid.uuid4(), machine_id=mid, tipo=tipo, name=nome, ip="10.0.0.1", username="u", password="x",
              active=True, **campos)
    db.add_all([conta, cliente, m, nvr])
    db.commit()
    return conta, cliente, m, nvr


def _evento(db, nvr, categoria, item, estado, inicio, fim=None):
    db.add(HistoricoEvento(machine_id=nvr.machine_id, equipamento_id=nvr.id, equipamento_nome=nvr.name,
                           categoria=categoria, item=item, item_nome=item, estado=estado, inicio=inicio, fim=fim))


def _onu(n, estado, **campos):
    return {"indice": f"1/1/{n}", "slot": 1, "pon": 1, "onu": n, "nome": f"Apto {n}", "serial": f"FHTT{n:04d}",
            "estado": estado, **campos}


def _olt(*onus, **campos):
    return {"atualizado_em": "2026-12-29T14:59:00",
            "olts": [{"nome": "OLT A", "ip": "10.0.0.2", "coletado_em": "2026-12-29T14:59:00", "onus": list(onus), **campos}]}


def _sit(bloco, chave):
    return next(s for s in bloco["situacoes"] if s["chave"] == chave)


def _tempos(bloco, chave):
    return {i["nome"]: i["ha"] for i in _sit(bloco, chave)["itens"]}


# ─── ONUs ───────────────────────────────────────────────────────────────
def test_onus_contadas_por_situacao_da_mais_antiga_para_a_mais_nova(db):
    _, _, _, nvr = _equipamento(db, "OLT", olt_status=_olt(
        _onu(1, "ONLINE", sinal_olt_dbm=-20.0, qualidade="BOM"), _onu(2, "OFFLINE"), _onu(3, "OFFLINE"),
        _onu(4, "SEM_ENERGIA"), _onu(5, "FALHA"), _onu(6, "DESCONHECIDO")))
    _evento(db, nvr, "ONU", "OLT A|1/1/2", "OFFLINE", AGORA - timedelta(hours=3))
    _evento(db, nvr, "ONU", "OLT A|1/1/3", "OFFLINE", AGORA - timedelta(days=42, hours=5))
    _evento(db, nvr, "ONU", "OLT A|1/1/4", "SEM_ENERGIA", AGORA - timedelta(minutes=25))
    db.commit()
    [b] = situacao_atual.do_equipamento(db, nvr, AGORA)
    assert (b["nome"], b["total"], b["online"], b["problemas"]) == ("OLT A", 6, 1, 4)
    assert {s["chave"]: s["total"] for s in b["situacoes"]} == {
        "OFFLINE": 2, "SEM_ENERGIA": 1, "FALHA": 1, "SINAL_RUIM": 0, "SINAL_ATENCAO": 0, "SEM_ESTADO": 1}
    offline = _sit(b, "OFFLINE")["itens"]
    assert [(i["nome"], i["ha"], i["desde"]) for i in offline] == [
        ("Apto 3", "42 dias", "17/11/2026 07:00"), ("Apto 2", "3 h", "29/12/2026 09:00")]
    assert offline[0]["campos"] == ["1/1/3", "FHTT0003"]
    assert _tempos(b, "SEM_ENERGIA") == {"Apto 4": "25 min"}
    assert _tempos(b, "FALHA") == {"Apto 5": None}      # sem registro no histórico: não inventa data
    assert b["leitura"] == "Leitura de 29/12/2026 11:59"


def test_onu_que_so_mudou_de_motivo_conta_desde_que_saiu_do_ar(db):
    _, _, _, nvr = _equipamento(db, "OLT", olt_status=_olt(_onu(1, "OFFLINE"), _onu(2, "OFFLINE")))
    d10, d4, d1 = (AGORA - timedelta(days=d) for d in (10, 4, 1))
    # 1: sem energia -> falha -> offline, sem voltar no meio. 2: voltou por uma hora antes de cair de novo.
    _evento(db, nvr, "ONU", "OLT A|1/1/1", "SEM_ENERGIA", d10, d4)
    _evento(db, nvr, "ONU", "OLT A|1/1/1", "FALHA", d4, d1)
    _evento(db, nvr, "ONU", "OLT A|1/1/1", "OFFLINE", d1)
    _evento(db, nvr, "ONU", "OLT A|1/1/2", "SEM_ENERGIA", d10, d1 - timedelta(hours=1))
    _evento(db, nvr, "ONU", "OLT A|1/1/2", "OFFLINE", d1)
    db.commit()
    [b] = situacao_atual.do_equipamento(db, nvr, AGORA)
    assert _tempos(b, "OFFLINE") == {"Apto 1": "10 dias", "Apto 2": "1 dia"}


def test_onu_que_ja_estava_fora_na_primeira_leitura_sai_como_mais_de(db):
    """Pelo caminho de verdade: registrar_olt grava o histórico e a situação lê dele."""
    status = _olt(_onu(1, "OFFLINE"), _onu(2, "ONLINE"))
    _, _, _, nvr = _equipamento(db, "OLT", olt_status=status)
    historico.registrar_olt(db, nvr, status["olts"], AGORA - timedelta(days=20))
    depois = _olt(_onu(1, "OFFLINE"), _onu(2, "OFFLINE"))
    historico.registrar_olt(db, nvr, depois["olts"], AGORA - timedelta(days=6))
    nvr.olt_status = depois
    db.commit()
    [b] = situacao_atual.do_equipamento(db, nvr, AGORA)
    itens = {i["nome"]: (i["ha"], i["desde"]) for i in _sit(b, "OFFLINE")["itens"]}
    assert itens == {"Apto 1": ("mais de 20 dias", "antes de 09/12/2026"), "Apto 2": ("6 dias", "23/12/2026 12:00")}


def _sinal_do_dia(db, nvr, n, dias_atras, dbm):
    db.add(HistoricoLeitura(machine_id=nvr.machine_id, categoria="ONU", alvo=f"{nvr.id}|OLT A|1/1/{n}",
                            equipamento_id=nvr.id, resolucao="DIA", em=HOJE - timedelta(days=dias_atras),
                            metricas={"sinal": [dbm * 2, 2, dbm, dbm]}))


def test_sinal_critico_e_em_atencao_contam_os_dias_seguidos_ruins(db):
    _, _, _, nvr = _equipamento(db, "OLT", olt_status=_olt(
        _onu(1, "ONLINE", sinal_olt_dbm=-28.4, qualidade="RUIM"),
        _onu(2, "ONLINE", sinal_olt_dbm=-26.0, qualidade="ATENCAO"),
        _onu(3, "ONLINE", sinal_olt_dbm=-26.1, qualidade="ATENCAO"),
        _onu(4, "ONLINE", sinal_olt_dbm=-27.5, qualidade="RUIM"),
        _onu(5, "OFFLINE", sinal_olt_dbm=-28.0, qualidade="RUIM"),      # fora do ar: não é sinal crítico
        _onu(6, "ONLINE", sinal_olt_dbm=-26.2, qualidade="ATENCAO")))
    # 1: o período aberto é de hoje (oscilou no limite), mas a média já era crítica há 12 dias
    _evento(db, nvr, "SINAL", "OLT A|1/1/1", "RUIM", AGORA - timedelta(minutes=5))
    for d in range(1, 13):
        _sinal_do_dia(db, nvr, 1, d, -28.0)
    _sinal_do_dia(db, nvr, 1, 13, -24.0)
    # 2: ruim há 3 dias, com um dia desligada no meio (2 dias atrás sem leitura); 4 dias atrás estava boa
    _sinal_do_dia(db, nvr, 2, 1, -26.0)
    _sinal_do_dia(db, nvr, 2, 3, -25.6)
    _sinal_do_dia(db, nvr, 2, 4, -22.0)
    # 3: ontem estava boa. 4: só o histórico sabe. 6: ruim desde o primeiro dia com leitura
    _sinal_do_dia(db, nvr, 3, 1, -23.0)
    _evento(db, nvr, "SINAL", "OLT A|1/1/4", "RUIM", AGORA - timedelta(days=5))
    _sinal_do_dia(db, nvr, 6, 1, -26.0)
    _sinal_do_dia(db, nvr, 6, 2, -26.0)
    db.commit()
    [b] = situacao_atual.do_equipamento(db, nvr, AGORA)
    assert _tempos(b, "SINAL_RUIM") == {"Apto 1": "12 dias", "Apto 4": "5 dias"}
    assert _tempos(b, "SINAL_ATENCAO") == {"Apto 2": "3 dias", "Apto 3": "hoje", "Apto 6": "mais de 2 dias"}
    assert _sit(b, "SINAL_RUIM")["itens"][0]["campos"] == ["1/1/1", "FHTT0001", "-28,4 dBm"]
    assert _sit(b, "SINAL_RUIM")["itens"][0]["desde"] == "17/12/2026"


def test_olt_com_erro_e_equipamento_sem_leitura(db):
    _, _, _, nvr = _equipamento(db, "OLT", olt_status={"olts": [{"nome": "OLT A", "erro": "sem resposta"}]})
    _evento(db, nvr, "LEITURA", "", "SEM_LEITURA", AGORA - timedelta(days=2))
    db.commit()
    [b] = situacao_atual.do_equipamento(db, nvr, AGORA)
    assert (b["erro"], b["erro_ha"], b["sem_leitura"]) == ("sem resposta", "2 dias", True)
    for tipo, blocos in (("OLT", 1), ("NVR", 1), ("MIKROTIK", 0), ("CAMERA", 0), ("DEFENSE", 0)):
        novo = _equipamento(db, tipo)[3]
        saida = situacao_atual.do_equipamento(db, novo, AGORA)
        assert len(saida) == blocos and all(x["sem_leitura"] for x in saida)


# ─── Câmeras e HDs ──────────────────────────────────────────────────────
def _cam(canal, comunicacao, **campos):
    return {"canal": canal, "nome": f"Câmera {canal}", "status_comunicacao": comunicacao, **campos}


def test_cameras_offline_e_sem_gravacao(db):
    sem = {"status_gravacao": "SEM_GRAVACAO"}
    _, _, _, nvr = _equipamento(db, "NVR", gravacao_lida_em=AGORA, last_recording_status=[
        _cam(1, "ONLINE", status_gravacao="COM_GRAVACAO", mapa="█" * 15),
        _cam(2, "OFFLINE", offline_desde="2026-12-20T15:00:00"),
        _cam(3, "OFFLINE", offline_desde="2026-12-28T15:00:00", offline_desde_aprox=True),
        _cam(4, "ONLINE", mapa="█" * 14 + "░", **sem), _cam(5, "ONLINE", mapa="█" * 12 + "░" * 3, **sem),
        _cam(6, "ONLINE", mapa="█" * 8 + "░" * 7, **sem), _cam(7, "ONLINE", mapa="░" * 15, **sem),
        _cam(8, "ONLINE", mapa="░" * 15, **sem), _cam(9, None)])
    _evento(db, nvr, "GRAVACAO", "8", "SEM_GRAVACAO", AGORA - timedelta(days=39))
    db.commit()
    [b] = situacao_atual.do_equipamento(db, nvr, AGORA)
    assert (b["total"], b["online"], _sit(b, "SEM_LEITURA")["total"]) == (9, 6, 1)
    assert _tempos(b, "OFFLINE") == {"Câmera 2": "9 dias", "Câmera 3": "mais de 1 dia"}
    assert _tempos(b, "SEM_GRAVACAO") == {"Câmera 5": "3 dias", "Câmera 4": "hoje"}
    assert _tempos(b, "SEM_GRAVACAO_PROLONGADA") == {"Câmera 8": "40+ dias", "Câmera 7": "15+ dias", "Câmera 6": "7 dias"}
    assert _sit(b, "SEM_GRAVACAO")["itens"][0]["desde"] == "27/12/2026"


def test_lista_da_galeria_da_o_mesmo_resultado(db):
    """A rota get_nvr_cameras põe o mapa dentro de `gravacao` e o tempo offline em segundos."""
    _, _, _, nvr = _equipamento(db, "NVR", gravacao_lida_em=AGORA)
    galeria = [
        _cam(1, "OFFLINE", offline_segundos=9 * 86400, offline_aprox=False, sem_gravacao_prolongada=False),
        _cam(2, "ONLINE", status_gravacao="SEM_GRAVACAO", sem_gravacao_prolongada=True, gravacao={"mapa": "█" * 8 + "░" * 7})]
    [b] = situacao_atual.do_equipamento(db, nvr, AGORA, galeria)
    assert _tempos(b, "OFFLINE") == {"Câmera 1": "9 dias"}
    assert _tempos(b, "SEM_GRAVACAO_PROLONGADA") == {"Câmera 2": "7 dias"}


def test_digifort_sem_pasta_de_gravacao_nao_conta_dias_pelo_mapa(db):
    _, _, _, nvr = _equipamento(db, "DIGIFORT", last_recording_status=[
        _cam(1, "ONLINE", status_gravacao="SEM_GRAVACAO", mapa="░" * 15)])
    [b] = situacao_atual.do_equipamento(db, nvr, AGORA)
    assert _tempos(b, "SEM_GRAVACAO") == {"Câmera 1": None} and not _sit(b, "SEM_GRAVACAO_PROLONGADA")["total"]


def test_hds_do_gravador(db):
    _, _, _, nvr = _equipamento(db, "NVR", last_telemetry_status={"disks": [
        {"device": "HD 1", "status": "OK"}, {"device": "HD 2", "status": "SUMIU"}, {"device": "HD 3", "status": "SEM_DISCO"}]})
    _evento(db, nvr, "HD", "HD 2", "SUMIU", AGORA - timedelta(days=8))
    db.commit()
    [b] = situacao_atual.do_equipamento(db, nvr, AGORA)
    assert (b["rotulo_total"], b["total"], b["online"]) == ("HDs do gravador", 2, 1)
    assert [(i["nome"], i["campos"], i["ha"]) for i in _sit(b, "HD")["itens"]] == [("HD 2", ["Disco sumiu"], "8 dias")]


# ─── PABX, antenas e alarmes ────────────────────────────────────────────
def test_pabx_ramais_e_troncos(db):
    status = {"atualizado_em": "2026-12-29T14:59:00", "asterisk": {"ativo": True}, "ramais": [
        {"numero": "1001", "nome": "Recepção", "status": "ONLINE"},
        {"numero": "1002", "nome": "Diretoria", "status": "OFFLINE", "offline_desde": "2026-12-27T15:00:00",
         "ultimo_online": "2026-12-27T14:59:30"},
        {"numero": "1003", "nome": "1003", "status": "OFFLINE", "offline_desde": "2026-12-19T15:00:00"}],
        "troncos": [{"peer": "T1", "nome": "Operadora", "status": "OFFLINE", "offline_desde": "2026-12-29T14:00:00",
                     "ultimo_online": "2026-12-29T13:59:30"}, {"peer": "T2", "status": "OFFLINE", "desativado": True}]}
    _, _, _, nvr = _equipamento(db, "PABX", pabx_status=status)
    [b] = situacao_atual.do_equipamento(db, nvr, AGORA)
    assert (b["total"], b["online"]) == (3, 1)
    assert _tempos(b, "RAMAL") == {"1003": "mais de 10 dias", "1002 Diretoria": "2 dias"}
    assert _tempos(b, "TRONCO") == {"Operadora": "1 h"}
    nvr.pabx_status = {**status, "asterisk": {"ativo": False, "parado_desde": "2026-12-29T13:00:00"}}
    [b] = situacao_atual.do_equipamento(db, nvr, AGORA)
    assert b["situacoes"][0]["rotulo"] == "Telefonia parada" and b["situacoes"][0]["itens"][0]["ha"] == "2 h"
    nvr.config_extra = {"monitorar": False}
    assert situacao_atual.do_equipamento(db, nvr, AGORA) == []


def test_antenas(db):
    _, _, _, nvr = _equipamento(db, "ANTENA", antena_status={"atualizado_em": "2026-12-29T14:59:00", "antenas": [
        {"nome": "Salão", "mac": "AA", "ip": "10.0.0.9", "status": "ONLINE"},
        {"nome": "Piscina", "mac": "BB", "ip": "10.0.0.8", "status": "OFFLINE", "offline_desde": "2026-12-22T15:00:00",
         "ultimo_online": "2026-12-22T14:57:00"},
        {"nome": "Garagem", "mac": "CC", "status": "SEM_REGISTRO", "offline_desde": "2026-12-28T15:00:00"}]})
    [b] = situacao_atual.do_equipamento(db, nvr, AGORA)
    assert (b["total"], b["online"], b["problemas"]) == (3, 1, 2)
    assert _tempos(b, "OFFLINE") == {"Piscina": "7 dias"} and _tempos(b, "SEM_REGISTRO") == {"Garagem": "mais de 1 dia"}


def test_centrais_de_alarme_do_defense(db):
    alarmes = {"atualizado_em": "2026-12-29T14:59:00", "alarmes": [
        {"id": 1, "nome": "Bloco A", "status": 1, "particoes": [{"id": 1, "nome": "Térreo", "armada": False, "disparada": True},
                                                                {"id": 2, "nome": "Cobertura", "armada": True, "disparada": False}]},
        {"id": 2, "nome": "Bloco B", "status": 0, "particoes": [{"id": 1, "nome": "Térreo", "armada": False, "disparada": True}]}]}
    _, _, _, nvr = _equipamento(db, "DEFENSE", last_alarm_status=alarmes)
    _evento(db, nvr, "CENTRAL", "2", "DESCONECTADA", AGORA - timedelta(days=3))
    _evento(db, nvr, "PARTICAO", "1:1", "DESARMADA", AGORA - timedelta(days=15))
    _evento(db, nvr, "DISPARO", "1:1", "DISPARADA", AGORA - timedelta(minutes=10))
    db.commit()
    [b] = situacao_atual.do_equipamento(db, nvr, AGORA)
    assert (b["rotulo_total"], b["total"], b["online"]) == ("Centrais de alarme", 2, 1)
    assert _tempos(b, "DISPARO") == {"Bloco A / Térreo": "10 min"}      # a central desconectada não conta disparo
    assert _tempos(b, "DESCONECTADA") == {"Bloco B": "3 dias"}
    assert _tempos(b, "DESARMADA") == {"Bloco A / Térreo": "15 dias"}


# ─── Máquina e rotas ────────────────────────────────────────────────────
def test_da_maquina_offline_e_sem_equipamento_desativado(db):
    _, _, m, nvr = _equipamento(db, "OLT", olt_status=_olt(_onu(1, "ONLINE")))
    m.last_seen = AGORA - timedelta(days=3)
    db.commit()
    s = situacao_atual.da_maquina(db, m, AGORA)
    assert (s["online"], s["offline"]["ha"], len(s["blocos"])) == (False, "3 dias", 1)
    nvr.active = False
    db.commit()
    db.refresh(m)
    assert situacao_atual.da_maquina(db, m, AGORA)["blocos"] == []


@pytest.mark.parametrize("tipo,campos", [
    ("OLT", {"olt_status": _olt(_onu(1, "OFFLINE"), _onu(2, "ONLINE", sinal_olt_dbm=-28.0, qualidade="RUIM"))}),
    ("NVR", {"last_recording_status": [_cam(1, "OFFLINE", offline_desde="2026-12-20T15:00:00")]}),
    ("DEFENSE", {"last_alarm_status": {"alarmes": [{"id": 1, "nome": "A", "status": 0, "particoes": []}]}}),
    ("PABX", {"pabx_status": {"ramais": [{"numero": "1", "status": "OFFLINE"}], "troncos": []}}),
    ("ANTENA", {"antena_status": {"antenas": [{"nome": "X", "mac": "AA", "status": "ONLINE", "ping_ms": 0}]}}),
])
def test_rotas_do_pdf_do_equipamento_e_do_cliente(db, tipo, campos):
    from routers.customers import baixar_relatorio_cliente_pdf
    from routers.equipamentos import baixar_relatorio_pdf
    conta, cliente, m, nvr = _equipamento(db, tipo, **campos)
    ctx = Contexto(usuario_id=uuid.uuid4(), nome="U", email="u@trilan.com", papel="ADMIN", conta_id=conta.id, conta=conta,
                   somente_leitura=False, maquinas_permitidas=None)
    assert baixar_relatorio_pdf(m.id, nvr.id, db=db, ctx=ctx).body.startswith(b"%PDF")
    assert baixar_relatorio_cliente_pdf(cliente.id, db=db, ctx=ctx).body.startswith(b"%PDF")
