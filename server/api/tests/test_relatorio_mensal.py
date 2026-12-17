"""Relatório mensal do Cliente/Setor (services/relatorio_mensal.py + relatorio_pdf.gerar_pdf_mensal): mês de Brasília,
meses com histórico, disponibilidade, ocorrências e resumo dos equipamentos, e o PDF gerado."""
import os
import sys
import uuid
from datetime import datetime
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

from database import Base, SessionLocal, engine
from models import Conta, HistoricoEvento, HistoricoLeitura, Machine, NVR, Setting
from services import historico, relatorio_mensal, relatorio_pdf

AGORA = datetime(2026, 12, 17, 15, 0, 0)   # 12h de Brasília


@pytest.fixture()
def db():
    for tabela in Base.metadata.tables.values():
        for coluna in tabela.columns:
            if isinstance(coluna.type, ARRAY):
                coluna.type = JSON()
    Base.metadata.create_all(bind=engine)
    sessao = SessionLocal()
    sessao.query(Setting).filter(Setting.key.in_((historico.CHAVE_INICIO, historico.CHAVE_SINAL))).delete(
        synchronize_session=False)
    sessao.query(HistoricoEvento).delete()
    sessao.query(HistoricoLeitura).delete()
    sessao.commit()
    yield sessao
    sessao.close()


def _cenario(db):
    """Máquina com um gravador; histórico desde 20/10; em novembro: 1 queda de 2 h e uma câmera 3 h offline."""
    db.add(Setting(key=historico.CHAVE_INICIO, value=datetime(2026, 10, 20, 3).strftime(historico.FORMATO_DATA)))
    conta = Conta(id=uuid.uuid4(), nome="Conta", tipo="INTEGRADOR")
    mid = uuid.uuid4()
    m = Machine(id=mid, conta_id=conta.id, name="Servidor CFTV", api_key_hash=mid.hex, api_key_prefix="sk_t",
                active=True, last_seen=AGORA, created_at=datetime(2026, 9, 1))
    nvr = NVR(id=uuid.uuid4(), machine_id=mid, tipo="NVR", name="NVR Portaria", ip="10.0.0.1", username="u",
              password="x", active=True)
    db.add_all([conta, m, nvr])
    db.add(HistoricoEvento(machine_id=mid, categoria="AGENTE", item="", item_nome=m.name, estado="OFFLINE",
                           inicio=datetime(2026, 11, 10, 12), fim=datetime(2026, 11, 10, 14)))
    db.add(HistoricoEvento(machine_id=mid, equipamento_id=nvr.id, equipamento_nome=nvr.name, categoria="CAMERA",
                           item="3", item_nome="Câmera Garagem", estado="OFFLINE",
                           inicio=datetime(2026, 11, 20, 1), fim=datetime(2026, 11, 20, 4)))
    # Fora do mês: não entra
    db.add(HistoricoEvento(machine_id=mid, equipamento_id=nvr.id, equipamento_nome=nvr.name, categoria="CAMERA",
                           item="4", item_nome="Câmera Rua", estado="OFFLINE",
                           inicio=datetime(2026, 12, 5, 1), fim=datetime(2026, 12, 5, 2)))
    for dia, cpu in ((5, 20), (6, 40)):
        historico.gravar_leitura(db, mid, "SERVIDOR", {"cpu": cpu, "ram": 50, "disco:C:": 70 + dia}, datetime(2026, 11, dia, 12))
    db.commit()
    return m, nvr


def test_periodo_do_mes_segue_brasilia_e_o_mes_corrente_vai_ate_agora():
    inicio, fim, ano, mes = relatorio_mensal.periodo_do_mes("2026-11", AGORA)
    assert (inicio, fim) == (datetime(2026, 11, 1, 3), datetime(2026, 12, 1, 3)) and (ano, mes) == (2026, 11)
    inicio, fim, _, _ = relatorio_mensal.periodo_do_mes("2026-12", AGORA)
    assert inicio == datetime(2026, 12, 1, 3) and fim == AGORA
    for invalido in ("2027-01", "2026-13", "abc", ""):
        with pytest.raises(HTTPException) as e:
            relatorio_mensal.periodo_do_mes(invalido, AGORA)
        assert e.value.status_code == 400


def test_meses_disponiveis_desde_o_inicio_do_historico(db):
    _cenario(db)
    meses = relatorio_mensal.meses_disponiveis(db, AGORA)
    assert [m["mes"] for m in meses] == ["2026-12", "2026-11", "2026-10"]
    assert meses[0]["parcial"] is True and meses[1]["parcial"] is False
    assert meses[1]["rotulo"] == "novembro de 2026"


def test_montar_traz_disponibilidade_ocorrencias_e_equipamentos(db):
    m, nvr = _cenario(db)
    dados = relatorio_mensal.montar(db, [m], "2026-11", AGORA)
    assert dados["parcial"] is False and dados["rotulo_mes"] == "novembro de 2026"
    maq = dados["maquinas"][0]
    d = maq["disponibilidade"]
    assert d["offline_s"] == 2 * 3600 and len(d["quedas"]) == 1
    assert d["percentual"] == pytest.approx(100 * (1 - 7200 / (30 * 86400)), abs=0.01)
    categorias = {i["categoria"] for i in maq["ocorrencias"]["itens"]}
    assert categorias == {"AGENTE", "CAMERA"}           # o evento de dezembro fica de fora
    eq = next(e for e in maq["equipamentos"] if e["id"] == str(nvr.id))
    assert eq["ocorrencias"] == 1 and eq["tempo_problema_s"] == 3 * 3600
    assert eq["piores"][0]["nome"] == "Câmera Garagem"
    sv = maq["servidor"]
    assert sv["cpu"] == {"media": 30.0, "pico": 40.0} and sv["discos"][0] == {"nome": "C:", "pico": 76.0}


def test_pdf_mensal_gera_um_pdf_valido(db):
    m, _ = _cenario(db)
    dados = relatorio_mensal.montar(db, [m], "2026-11", AGORA)
    pdf = relatorio_pdf.gerar_pdf_mensal("Navarro", "Cliente", dados, AGORA)
    assert pdf.startswith(b"%PDF") and len(pdf) > 2000
    # Sem máquinas e no mês corrente (parcial) também gera
    vazio = relatorio_mensal.montar(db, [], "2026-12", AGORA)
    assert relatorio_pdf.gerar_pdf_mensal("Vazio", "Setor", vazio, AGORA).startswith(b"%PDF")


def test_duracao_legivel():
    assert relatorio_pdf._duracao(0) == "0 min"
    assert relatorio_pdf._duracao(30) == "< 1 min"
    assert relatorio_pdf._duracao(3725) == "1 h 2 min"
    assert relatorio_pdf._duracao(2 * 86400 + 7 * 3600) == "2 dias 7 h"
