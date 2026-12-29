"""Relatório de período (services/relatorio_periodo.py + relatorio_pdf.gerar_pdf_periodo + rota GET
/clients/relatorio-periodo): período como no Histórico, uma parte por Cliente/Setor, disponibilidade, ocorrências e
resumo dos equipamentos, escopo por conta e por máquina, e o PDF gerado."""
import os
import sys
import uuid
from datetime import date, datetime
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
from database import Base, SessionLocal, engine
from models import Conta, Customer, HistoricoEvento, HistoricoLeitura, Machine, NVR, Setting
from services import historico, relatorio_pdf, relatorio_periodo
from services.historico_consulta import resolver_periodo

AGORA = datetime(2026, 12, 17, 15, 0, 0)   # 12h de Brasília
NOVEMBRO = resolver_periodo("7d", date(2026, 11, 1), date(2026, 11, 30), AGORA)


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


def _maquina(db, conta, nome, cliente=None):
    mid = uuid.uuid4()
    m = Machine(id=mid, conta_id=conta.id, customer_id=cliente.id if cliente else None, name=nome,
                api_key_hash=mid.hex, api_key_prefix="sk_t", active=True, last_seen=AGORA,
                created_at=datetime(2026, 9, 1))
    db.add(m)
    return m


def _cenario(db):
    """Conta com 2 Clientes; 'Servidor CFTV' (Navarro) tem um gravador; histórico desde 20/10; em novembro: 1 queda
    de 2 h e uma câmera 3 h offline."""
    db.add(Setting(key=historico.CHAVE_INICIO, value=datetime(2026, 10, 20, 3).strftime(historico.FORMATO_DATA)))
    conta = Conta(id=uuid.uuid4(), nome="Conta", tipo="INTEGRADOR")
    navarro = Customer(id=uuid.uuid4(), conta_id=conta.id, name="Navarro")
    alfa = Customer(id=uuid.uuid4(), conta_id=conta.id, name="Alfa")
    db.add_all([conta, navarro, alfa])
    m = _maquina(db, conta, "Servidor CFTV", navarro)
    m2 = _maquina(db, conta, "Servidor OLT", navarro)
    m3 = _maquina(db, conta, "Servidor Alfa", alfa)
    nvr = NVR(id=uuid.uuid4(), machine_id=m.id, tipo="NVR", name="NVR Portaria", ip="10.0.0.1", username="u",
              password="x", active=True)
    db.add(nvr)
    db.add(HistoricoEvento(machine_id=m.id, categoria="AGENTE", item="", item_nome=m.name, estado="OFFLINE",
                           inicio=datetime(2026, 11, 10, 12), fim=datetime(2026, 11, 10, 14)))
    db.add(HistoricoEvento(machine_id=m.id, equipamento_id=nvr.id, equipamento_nome=nvr.name, categoria="CAMERA",
                           item="3", item_nome="Câmera Garagem", estado="OFFLINE",
                           inicio=datetime(2026, 11, 20, 1), fim=datetime(2026, 11, 20, 4)))
    # Fora do período: não entra
    db.add(HistoricoEvento(machine_id=m.id, equipamento_id=nvr.id, equipamento_nome=nvr.name, categoria="CAMERA",
                           item="4", item_nome="Câmera Rua", estado="OFFLINE",
                           inicio=datetime(2026, 12, 5, 1), fim=datetime(2026, 12, 5, 2)))
    for dia, cpu in ((5, 20), (6, 40)):
        historico.gravar_leitura(db, m.id, "SERVIDOR", {"cpu": cpu, "ram": 50, "disco:C:": 70 + dia}, datetime(2026, 11, dia, 12))
    db.commit()
    return conta, navarro, alfa, m, m2, m3, nvr


def _ctx(conta, maquinas_permitidas=None):
    return Contexto(usuario_id=uuid.uuid4(), nome="Usuário", email="u@trilan.com", papel="ADMIN", conta_id=conta.id,
                    conta=conta, somente_leitura=False, maquinas_permitidas=maquinas_permitidas)


def test_rotulo_do_periodo_em_horario_de_brasilia():
    assert relatorio_periodo.rotulo_periodo(NOVEMBRO) == "01/11/2026 a 30/11/2026"
    ate_hoje = resolver_periodo("7d", date(2026, 12, 10), date(2026, 12, 17), AGORA)
    assert relatorio_periodo.rotulo_periodo(ate_hoje) == "10/12/2026 a 17/12/2026 (até 12:00)"
    semana = resolver_periodo("7d", None, None, AGORA)
    assert relatorio_periodo.rotulo_periodo(semana) == "Últimos 7 dias (10/12/2026 12:00 a 17/12/2026 12:00)"
    assert relatorio_periodo.dias_do_periodo(NOVEMBRO) == "2026-11-01_a_2026-11-30"


def test_montar_traz_disponibilidade_ocorrencias_e_equipamentos(db):
    _, navarro, _, m, _, _, nvr = _cenario(db)
    dados = relatorio_periodo.montar(db, [("Navarro", [m])], NOVEMBRO, AGORA)
    assert [g["nome"] for g in dados["grupos"]] == ["Navarro"]
    maq = dados["grupos"][0]["maquinas"][0]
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


def test_pdf_de_periodo_gera_um_pdf_valido(db):
    _, _, _, m, m2, m3, _ = _cenario(db)
    rotulos = {"grupo_singular": "Cliente", "grupo_plural": "Clientes"}
    dados = relatorio_periodo.montar(db, [("Alfa", [m3]), ("Navarro", [m, m2])], NOVEMBRO, AGORA)
    pdf = relatorio_pdf.gerar_pdf_periodo(rotulos, dados, AGORA)
    assert pdf.startswith(b"%PDF") and len(pdf) > 2000
    # 24 h (resolução de 5 min) e sem máquinas também geram
    dia = relatorio_periodo.montar(db, [("Navarro", [])], resolver_periodo("24h", None, None, AGORA), AGORA)
    assert relatorio_pdf.gerar_pdf_periodo(rotulos, dia, AGORA).startswith(b"%PDF")


def test_historico_so_aparece_no_final(db, monkeypatch):
    """Primeiro a situação atual de todos os Clientes; disponibilidade e ocorrências só depois."""
    _, _, _, m, m2, m3, nvr = _cenario(db)
    nvr.last_recording_status = [{"canal": 7, "nome": "Câmera Piscina", "status_comunicacao": "OFFLINE",
                                  "offline_desde": "2026-12-05T15:00:00"}]
    db.commit()
    textos = []

    def ler(f):
        if hasattr(f, "_cellvalues"):
            for linha in f._cellvalues:
                for celula in linha:
                    ler(celula)
        elif isinstance(f, (list, tuple)):
            for x in f:
                ler(x)
        elif hasattr(f, "text"):
            textos.append(f.text)

    original = relatorio_pdf._construir
    monkeypatch.setattr(relatorio_pdf, "_construir", lambda blocos, *a: (ler(blocos), original(blocos, *a))[1])
    dados = relatorio_periodo.montar(db, [("Alfa", [m3]), ("Navarro", [m, m2])], NOVEMBRO, AGORA)
    relatorio_pdf.gerar_pdf_periodo({"grupo_singular": "Cliente", "grupo_plural": "Clientes"}, dados, AGORA)
    fim_da_situacao = textos.index("Histórico do período")
    assert textos.index("Situação atual dos equipamentos") < textos.index("Câmera Piscina") < fim_da_situacao
    assert "<b>12 dias</b>" in textos[:fim_da_situacao]
    for historico_ in ("Disponibilidade das máquinas (agente online)", "Ocorrências no período (2)"):
        assert textos.index(historico_) > fim_da_situacao


def _rota(db, ctx, **kw):
    from routers.customers import baixar_relatorio_periodo
    args = {"clientes": [], "maquinas": [], "periodo": "7d", "de": date(2026, 11, 1), "ate": date(2026, 11, 30)}
    args.update(kw)
    return baixar_relatorio_periodo(db=db, ctx=ctx, **args)


def test_rota_junta_clientes_e_maquinas_avulsas(db, monkeypatch):
    conta, navarro, alfa, m, m2, m3, _ = _cenario(db)
    vistos = {}
    original = relatorio_periodo.montar

    def montar(db_, grupos, periodo, agora):
        vistos["grupos"] = [(nome, [x.name for x in ms]) for nome, ms in grupos]
        return original(db_, grupos, periodo, agora)

    monkeypatch.setattr(relatorio_periodo, "montar", montar)
    # Navarro inteiro + Servidor Alfa avulsa (repetir a máquina de um Cliente escolhido não duplica)
    r = _rota(db, _ctx(conta), clientes=[navarro.id], maquinas=[m3.id, m.id])
    assert r.media_type == "application/pdf" and r.body.startswith(b"%PDF")
    assert vistos["grupos"] == [("Alfa", ["Servidor Alfa"]), ("Navarro", ["Servidor CFTV", "Servidor OLT"])]
    assert 'filename="Relatorio_periodo_2026-11-01_a_2026-11-30.pdf"' in r.headers["content-disposition"]
    # Só uma máquina: o nome do arquivo leva o Cliente
    r = _rota(db, _ctx(conta), maquinas=[m2.id])
    assert vistos["grupos"] == [("Navarro", ["Servidor OLT"])]
    assert 'filename="Relatorio_Navarro_2026-11-01_a_2026-11-30.pdf"' in r.headers["content-disposition"]


def test_rota_respeita_conta_e_maquinas_do_usuario(db, monkeypatch):
    conta, navarro, _, m, m2, _, _ = _cenario(db)
    outra = Conta(id=uuid.uuid4(), nome="Outra", tipo="INTEGRADOR")
    db.add(outra)
    db.commit()
    # Outra conta: Cliente e máquina não existem para ela
    for kw in ({"clientes": [navarro.id]}, {"maquinas": [m.id]}):
        with pytest.raises(HTTPException) as e:
            _rota(db, _ctx(outra), **kw)
        assert e.value.status_code == 404
    # Usuário que só vê o Servidor OLT: o Cliente inteiro traz só ela; pedir a outra máquina = 404
    vistos = {}
    original = relatorio_periodo.montar
    monkeypatch.setattr(relatorio_periodo, "montar",
                        lambda d, g, p, a: vistos.setdefault("g", [[x.name for x in ms] for _, ms in g]) and original(d, g, p, a))
    _rota(db, _ctx(conta, frozenset({m2.id})), clientes=[navarro.id])
    assert vistos["g"] == [["Servidor OLT"]]
    with pytest.raises(HTTPException) as e:
        _rota(db, _ctx(conta, frozenset({m2.id})), maquinas=[m.id])
    assert e.value.status_code == 404


def test_rota_sem_escolha_ou_periodo_invalido(db):
    conta, navarro, *_ = _cenario(db)
    with pytest.raises(HTTPException) as e:
        _rota(db, _ctx(conta))
    assert e.value.status_code == 400
    with pytest.raises(HTTPException) as e:
        _rota(db, _ctx(conta), clientes=[navarro.id], de=date(2026, 12, 1), ate=date(2026, 11, 1))
    assert e.value.status_code == 400


def test_duracao_legivel():
    assert relatorio_pdf._duracao(0) == "0 min"
    assert relatorio_pdf._duracao(30) == "< 1 min"
    assert relatorio_pdf._duracao(3725) == "1 h 2 min"
    assert relatorio_pdf._duracao(2 * 86400 + 7 * 3600) == "2 dias 7 h"


def test_relatorio_de_24h_do_email_diario(db):
    """O PDF de verdade que vai anexado ao e-mail diário (services/notificacoes._relatorio_24h)."""
    from services import notificacoes
    conta, _, _, m, m2, m3, _ = _cenario(db)
    pdf, nome, frase = notificacoes._relatorio_24h(db, conta, None, AGORA)
    assert pdf.startswith(b"%PDF") and nome == "Relatorio_24h_2026-12-17.pdf" and "(3 máquina(s))" in frase
    assert "(1 máquina(s))" in notificacoes._relatorio_24h(db, conta, frozenset({m2.id}), AGORA)[2]
    assert notificacoes._relatorio_24h(db, conta, frozenset(), AGORA) == (None, None, None)
