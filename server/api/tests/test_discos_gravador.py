"""HDs dos gravadores (services/discos_gravador.py): posição sem disco x disco que sumiu, disco cheio sem alerta e a
rota que marca a posição como vazia. SQLite em memória, como tests/test_historico.py."""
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
from fastapi import HTTPException
from sqlalchemy import JSON
from sqlalchemy.dialects.postgresql import ARRAY

from auth import Contexto
from database import Base, engine, SessionLocal
from models import Conta, HistoricoEvento, Machine, NVR
from routers import equipamentos as rotas
from schemas import PosicaoDisco
from services import historico
from services.dashboards.widgets import equipamento_tem_problema, telemetria_equipamento_publica
from services.dashboards.widgets import METRICAS_TELEMETRIA, _CAMPOS_DISCO, ConfigTelemetriaEquipamentos
from services.discos_gravador import marcar_posicao_vazia, normalizar_telemetria

T0 = datetime(2026, 12, 3, 12, 0, 0)


@pytest.fixture()
def db():
    for tabela in Base.metadata.tables.values():
        for coluna in tabela.columns:
            if isinstance(coluna.type, ARRAY):
                coluna.type = JSON()
    Base.metadata.create_all(bind=engine)
    sessao = SessionLocal()
    sessao.query(HistoricoEvento).delete()
    sessao.commit()
    yield sessao
    sessao.close()


def _t(**discos):
    """{"disks": [...]} a partir de hd1="OK", hd2="NOTEXIST"."""
    return {"disks": [{"device": nome.upper(), "status": status, "total_gb": 0 if status == "NOTEXIST" else 7452}
                      for nome, status in discos.items()]}


def _status(t):
    return {d["device"]: d["status"] for d in t["disks"]}


def test_posicao_que_nunca_teve_disco_e_vazia():
    antes = _t(hd1="OK", hd2="NOTEXIST")        # gravado antes desta regra
    t = normalizar_telemetria(antes, _t(hd1="OK", hd2="NOTEXIST"))
    assert _status(t) == {"HD1": "OK", "HD2": "SEM_DISCO"}
    assert t["posicoes_com_disco"] == ["HD1"]


def test_disco_que_sumiu_continua_sumido_ate_voltar():
    t = normalizar_telemetria(None, _t(hd1="OK", hd2="ERRO"))
    t = normalizar_telemetria(t, _t(hd1="NOTEXIST", hd2="NOTEXIST"))
    assert _status(t) == {"HD1": "SUMIU", "HD2": "SUMIU"}
    t = normalizar_telemetria(t, {"cpu_percent": 3})       # backup sem a lista de discos não apaga a memória
    t = normalizar_telemetria(t, _t(hd1="NOTEXIST", hd2="OK"))
    assert _status(t) == {"HD1": "SUMIU", "HD2": "OK"}


def test_marcar_posicao_vazia():
    t = normalizar_telemetria(normalizar_telemetria(None, _t(hd1="OK")), _t(hd1="NOTEXIST"))
    novo = marcar_posicao_vazia(t, "HD1")
    assert _status(novo) == {"HD1": "SEM_DISCO"} and novo["posicoes_com_disco"] == []
    assert _status(normalizar_telemetria(novo, _t(hd1="NOTEXIST"))) == {"HD1": "SEM_DISCO"}
    assert marcar_posicao_vazia(_t(hd1="OK"), "HD1") is None
    assert marcar_posicao_vazia(novo, "HD9") is None


def test_disco_cheio_e_posicao_vazia_nao_sao_problema():
    cheio = {"disks": [{"device": "HD1", "status": "OK", "percent": 100}, {"device": "HD2", "status": "SEM_DISCO"},
                       {"device": "HD3", "status": "NOTEXIST"}]}
    assert not equipamento_tem_problema(telemetria_equipamento_publica(cheio))
    sumiu = {"disks": [{"device": "HD1", "status": "SUMIU"}]}
    assert equipamento_tem_problema(telemetria_equipamento_publica(sumiu))


def test_historico_e_rota_de_posicao_vazia(db):
    conta = Conta(id=uuid.uuid4(), nome="Conta", tipo="INTEGRADOR")
    mid = uuid.uuid4()
    m = Machine(id=mid, conta_id=conta.id, name="Servidor", api_key_hash=mid.hex, api_key_prefix="sk_t", active=True)
    nvr = NVR(id=uuid.uuid4(), machine_id=mid, tipo="NVR", name="NVR 01", ip="10.0.0.1", username="u", password="x",
              active=True)
    db.add_all([conta, m, nvr])
    db.commit()
    for i, leitura in enumerate((_t(hd1="OK", hd2="NOTEXIST"), _t(hd1="NOTEXIST", hd2="NOTEXIST"))):
        nvr.last_telemetry_status = normalizar_telemetria(nvr.last_telemetry_status, leitura)
        historico.registrar_gravador(db, nvr, nvr.last_telemetry_status, T0 + timedelta(hours=i))
        db.commit()
    eventos = db.query(HistoricoEvento).filter(HistoricoEvento.categoria == "HD").all()
    assert [(e.item, e.estado, e.fim) for e in eventos] == [("HD1", "SUMIU", None)]

    ctx = Contexto(usuario_id=None, nome="a", email=None, papel="ADMIN", conta_id=conta.id, conta=None,
                   somente_leitura=False)
    resposta = rotas.marcar_disco_vazio(mid, nvr.id, PosicaoDisco(device="HD1"), db=db, ctx=ctx)
    assert _status(resposta.last_telemetry_status) == {"HD1": "SEM_DISCO", "HD2": "SEM_DISCO"}
    assert db.query(HistoricoEvento).filter(HistoricoEvento.fim.is_(None)).count() == 0
    with pytest.raises(HTTPException):
        rotas.marcar_disco_vazio(mid, nvr.id, PosicaoDisco(device="HD9"), db=db, ctx=ctx)


def test_telemetria_equipamento_publica_repassa_smart_nvr():
    bruta = {
        "disks": [{
            "device": "HDD1",
            "status": "OK",
            "serial": "SEGREDO-NAO-VAZAR",
            "power_on_days": 120,
            "temperature_c": 38,
            "setores_realocados": 0,
            "setores_pendentes": 0,
            "setores_incorrigiveis": None,
            "erros_crc": 1,
            "desligamentos_bruscos": 78,
        }, {
            "device": "HDD2",
            "status": "OK",
            "setores_realocados": "5",
            "erros_crc": True,
        }],
    }
    pub = telemetria_equipamento_publica(bruta)
    d1, d2 = pub["disks"]
    assert "serial" not in d1
    assert d1["setores_realocados"] == 0
    assert d1["setores_pendentes"] == 0
    assert d1["setores_incorrigiveis"] is None
    assert d1["erros_crc"] == 1
    assert d1["desligamentos_bruscos"] == 78
    assert d2["setores_realocados"] is None
    assert d2["erros_crc"] is None
    assert not equipamento_tem_problema(pub)


def test_widget_telemetria_tem_metrica_disco_smart():
    assert "disco_smart" in METRICAS_TELEMETRIA
    assert _CAMPOS_DISCO["disco_smart"] == ("setores_realocados", "setores_pendentes", "setores_incorrigiveis", "erros_crc", "desligamentos_bruscos")
    assert ConfigTelemetriaEquipamentos(metricas=["disco_smart"]).metricas == ["disco_smart"]


def test_setor_ruim_marca_problema_mas_crc_e_desligamento_nao():
    ruim = telemetria_equipamento_publica({"disks": [{"device": "HDD1", "status": "OK", "setores_pendentes": 2}]})
    assert equipamento_tem_problema(ruim)
    so_crc = telemetria_equipamento_publica({"disks": [{"device": "HDD1", "status": "OK", "erros_crc": 9, "desligamentos_bruscos": 40}]})
    assert not equipamento_tem_problema(so_crc)


def test_historico_gravador_grava_setores_e_crc(db):
    from models import HistoricoLeitura
    conta = Conta(id=uuid.uuid4(), nome="Conta", tipo="INTEGRADOR")
    mid = uuid.uuid4()
    m = Machine(id=mid, conta_id=conta.id, name="Servidor", api_key_hash=mid.hex, api_key_prefix="sk_t", active=True)
    nvr = NVR(id=uuid.uuid4(), machine_id=mid, tipo="NVR", name="NVR 01", ip="10.0.0.1", username="u", password="x", active=True)
    db.add_all([conta, m, nvr])
    db.commit()
    historico.registrar_gravador(db, nvr, {"cpu_percent": 5, "disks": [
        {"device": "HDD1", "status": "OK", "setores_realocados": 3, "setores_pendentes": 2, "erros_crc": 7},
        {"device": "HDD2", "status": "OK"},
    ]}, T0)
    db.commit()
    leitura = db.query(HistoricoLeitura).filter(HistoricoLeitura.categoria == "GRAVADOR",
                                                 HistoricoLeitura.resolucao == "DIA").one()
    assert leitura.metricas["setores:HDD1"][0] == 5  # realocados+pendentes (incorrigíveis não informado)
    assert leitura.metricas["crc:HDD1"][0] == 7
    assert "setores:HDD2" not in leitura.metricas and "crc:HDD2" not in leitura.metricas

