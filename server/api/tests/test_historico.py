"""Histórico por máquina (services/historico.py e historico_consulta.py): medições somadas por intervalo, quedas do
agente (sem contar o tempo em que o próprio sistema caiu), ocorrências de câmeras, ONUs, antenas, alarmes e discos,
limpeza do detalhe vencido e isolamento por conta. SQLite em memória, como tests/test_olt_notificacao.py."""
import os
import sys
import uuid
from datetime import date, datetime, timedelta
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
from models import Backup, Conta, HistoricoEvento, HistoricoLeitura, Machine, NVR, Setting
from routers import historico as rotas
from services import historico, historico_consulta

T0 = datetime(2026, 11, 13, 12, 0, 0)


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


def _maquina(db, tipo=None, visto=T0):
    conta = Conta(id=uuid.uuid4(), nome="Conta", tipo="INTEGRADOR")
    mid = uuid.uuid4()
    m = Machine(id=mid, conta_id=conta.id, name="Maquina", api_key_hash=mid.hex, api_key_prefix="sk_t",
                active=True, last_seen=visto, created_at=T0 - timedelta(days=30))
    db.add_all([conta, m])
    nvr = None
    if tipo:
        nvr = NVR(id=uuid.uuid4(), machine_id=mid, tipo=tipo, name=f"Eq {tipo}", ip="10.0.0.1", username="u",
                  password="x", active=True)
        db.add(nvr)
    db.commit()
    return m, nvr


def _ctx(conta_id):
    return Contexto(usuario_id=None, nome="a", email=None, papel="ADMIN", conta_id=conta_id, conta=None, somente_leitura=False)


def _eventos(db, m, categoria):
    return db.query(HistoricoEvento).filter(HistoricoEvento.machine_id == m.id,
                                            HistoricoEvento.categoria == categoria).order_by(HistoricoEvento.inicio).all()


def test_leituras_somam_media_minimo_e_maximo_nas_tres_resolucoes(db):
    m, _ = _maquina(db)
    for segundos, cpu in ((0, 10), (15, 30), (30, 20)):
        historico.registrar_ping(db, m, None, {"cpu_percent": cpu, "ram_percent": 50,
                                               "disks": [{"device": "C:\\", "percent": 70, "free_gb": 100}]},
                                 T0 + timedelta(seconds=segundos))
    db.commit()
    linhas = db.query(HistoricoLeitura).filter(HistoricoLeitura.machine_id == m.id).all()
    assert sorted(l.resolucao for l in linhas) == ["5MIN", "DIA", "HORA"]
    for l in linhas:
        assert l.metricas["cpu"] == [60, 3, 10, 30]
        assert l.metricas["disco:C:"][1] == 3
        assert l.metricas["ping"][1] == 3
    dia = next(l for l in linhas if l.resolucao == "DIA")
    assert dia.em == datetime(2026, 11, 13, 3, 0, 0)  # meia-noite de Brasília


def test_queda_do_agente_e_parada_do_proprio_sistema(db):
    m, _ = _maquina(db)
    historico.marcar_sinal_servidor(db, T0 - timedelta(days=1))
    sinal = db.get(Setting, historico.CHAVE_SINAL)
    sinal.value = (T0 - timedelta(seconds=30)).strftime(historico.FORMATO_DATA)
    db.commit()
    # O agente some 1 h (queda de verdade)
    historico.registrar_ping(db, m, T0, {}, T0 + timedelta(hours=1))
    sinal.value = (T0 + timedelta(hours=2)).strftime(historico.FORMATO_DATA)
    db.commit()
    # O sistema fica fora das 14h às 16h: o buraco do ping nessa hora não é queda do agente
    historico.marcar_sinal_servidor(db, T0 + timedelta(hours=4))
    historico.registrar_ping(db, m, T0 + timedelta(hours=2), {}, T0 + timedelta(hours=4, seconds=40))
    m.last_seen = T0 + timedelta(hours=5)
    db.commit()

    d = historico_consulta.disponibilidade(db, m, T0, T0 + timedelta(hours=5), T0 + timedelta(hours=5))
    assert len(d["quedas"]) == 1 and d["quedas"][0]["duracao_s"] == 3600
    assert d["sistema_fora_s"] == 2 * 3600
    assert d["total_s"] == 3 * 3600
    assert d["percentual"] == pytest.approx(66.67)


def test_maquina_offline_agora_conta_como_queda_em_aberto(db):
    m, _ = _maquina(db, visto=T0)
    historico.marcar_sinal_servidor(db, T0 - timedelta(hours=1))
    db.get(Setting, historico.CHAVE_SINAL).value = (T0 + timedelta(hours=1)).strftime(historico.FORMATO_DATA)
    db.commit()
    d = historico_consulta.disponibilidade(db, m, T0 - timedelta(hours=1), T0 + timedelta(hours=1), T0 + timedelta(hours=1))
    assert d["percentual"] == 50.0
    assert d["quedas"][0]["em_aberto"] is True and d["quedas"][0]["fim"] is None


def _cam(nome, com, grav="COM_GRAVACAO", **extra):
    return {"canal": nome, "nome": nome, "status_comunicacao": com, "status_gravacao": grav, **extra}


def test_cameras_abrem_mantem_e_fecham_periodos(db):
    m, nvr = _maquina(db, "NVR")
    desde = (T0 - timedelta(hours=3)).strftime(historico.FORMATO_DATA)
    historico.registrar_cameras(db, nvr, [_cam(1, "OFFLINE", offline_desde=desde), _cam(2, "ONLINE", "SEM_GRAVACAO")], T0, True)
    historico.registrar_cameras(db, nvr, [_cam(1, "OFFLINE"), _cam(2, "ONLINE", "SEM_GRAVACAO")], T0 + timedelta(minutes=5), False)
    # leitura incerta não fecha nada
    historico.registrar_cameras(db, nvr, [_cam(1, "NAO_VERIFICADO"), _cam(2, "NAO_VERIFICADO")], T0 + timedelta(minutes=10), True)
    db.commit()
    (offline,) = _eventos(db, m, "CAMERA")
    assert offline.fim is None and offline.inicio == T0 - timedelta(hours=3)
    assert _eventos(db, m, "GRAVACAO")[0].fim is None

    historico.registrar_cameras(db, nvr, [_cam(1, "ONLINE"), _cam(2, "ONLINE")], T0 + timedelta(hours=1), True)
    db.commit()
    assert _eventos(db, m, "CAMERA")[0].fim == T0 + timedelta(hours=1)
    assert _eventos(db, m, "GRAVACAO")[0].fim == T0 + timedelta(hours=1)
    contagem = db.query(HistoricoLeitura).filter(HistoricoLeitura.categoria == "CAMERAS",
                                                 HistoricoLeitura.resolucao == "DIA").one()
    assert contagem.metricas["offline"][3] == 1 and contagem.metricas["online"][3] == 2


def test_camera_removida_da_lista_fecha_o_periodo(db):
    m, nvr = _maquina(db, "NVR")
    historico.registrar_cameras(db, nvr, [_cam(1, "OFFLINE"), _cam(2, "ONLINE")], T0, True)
    historico.registrar_cameras(db, nvr, [_cam(2, "ONLINE")], T0 + timedelta(minutes=5), True)
    db.commit()
    assert _eventos(db, m, "CAMERA")[0].fim == T0 + timedelta(minutes=5)


def _onu(n, estado="ONLINE", qualidade="BOM", dbm=-20.0):
    return {"indice": f"1/1/{n}", "nome": f"Cliente {n}", "estado": estado, "qualidade": qualidade, "sinal_olt_dbm": dbm}


def test_olt_totais_quedas_sinal_e_olt_sem_resposta(db):
    m, nvr = _maquina(db, "OLT")
    historico.registrar_olt(db, nvr, [{"nome": "OLT A", "onus": [_onu(1, "SEM_ENERGIA"), _onu(2, dbm=-28, qualidade="RUIM")]}], T0)
    historico.registrar_olt(db, nvr, [{"nome": "OLT A", "erro": "sem resposta"}], T0 + timedelta(minutes=5))
    db.commit()
    assert _eventos(db, m, "ONU")[0].fim is None  # OLT sem resposta não fecha nada
    assert _eventos(db, m, "LEITURA")[0].estado == "SEM_LEITURA"
    historico.registrar_olt(db, nvr, [{"nome": "OLT A", "onus": [_onu(1, dbm=-22), _onu(2, dbm=-24)]}], T0 + timedelta(minutes=10))
    db.commit()
    assert _eventos(db, m, "ONU")[0].fim == T0 + timedelta(minutes=10)
    assert _eventos(db, m, "SINAL")[0].fim == T0 + timedelta(minutes=10)
    assert _eventos(db, m, "LEITURA")[0].fim == T0 + timedelta(minutes=10)

    periodo = {"periodo": "24h", "inicio": T0 - timedelta(hours=1), "fim": T0 + timedelta(hours=1), "resolucao": "5MIN"}
    saida = historico_consulta.historico_equipamento(db, m, nvr.id, periodo, T0 + timedelta(hours=1))
    onus = {o["nome"]: o for o in saida["onus"]}
    assert onus["Cliente 2"]["sinal_pior"] == -28 and onus["Cliente 2"]["sinal_medio"] == -26
    assert onus["Cliente 1"]["quedas"] == 1 and onus["Cliente 1"]["tempo_fora_s"] == 600
    serie = next(s for s in saida["series"] if s["categoria"] == "OLT")
    assert serie["rotulo"] == "OLT A" and serie["pontos"][0]["v"]["sem_energia"][0] == 1
    uma = historico_consulta.historico_onu(db, m, nvr.id, onus["Cliente 2"]["chave"], periodo, T0 + timedelta(hours=1))
    assert uma["pontos"][0]["v"]["sinal"] == [-26, -28, -24]


def test_antenas_alarmes_discos_e_hd(db):
    m, nvr = _maquina(db, "ANTENA")
    historico.registrar_antenas(db, nvr, {"antenas": [{"mac": "AA", "nome": "Portaria", "status": "OFFLINE"}]}, T0)
    historico.registrar_antenas(db, nvr, {"antenas": [{"mac": "AA", "nome": "Portaria", "status": "ONLINE", "ping_ms": 3}]},
                                T0 + timedelta(minutes=5))
    central = {"id": 7, "nome": "Central", "status": 1, "particoes": [{"id": 1, "nome": "Térreo", "armada": False, "disparada": True}]}
    historico.registrar_alarmes(db, nvr, {"alarmes": [central]}, T0)
    disco = {"discos_fisicos": {"disponivel": True, "discos": [{"modelo": "WD", "serial": "XY1234", "nivel": "err",
                                                                "motivos": ["setores pendentes"], "temperatura": 41}]}}
    historico.registrar_ping(db, m, None, disco, T0)
    historico.registrar_gravador(db, nvr, {"cpu_percent": 5, "disks": [{"device": "HDD1", "status": "ERRO"}]}, T0)
    db.commit()
    assert _eventos(db, m, "ANTENA")[0].fim == T0 + timedelta(minutes=5)
    assert _eventos(db, m, "PARTICAO")[0].estado == "DESARMADA"
    assert _eventos(db, m, "DISPARO")[0].estado == "DISPARADA"
    assert _eventos(db, m, "DISCO")[0].estado == "CRITICO"
    assert _eventos(db, m, "HD")[0].estado == "ERRO"


def test_falha_no_historico_nao_derruba_quem_chama(db):
    m, _ = _maquina(db)
    m.name = "Novo nome"

    def quebrar():
        db.add(HistoricoEvento(machine_id=m.id, categoria="X", estado="Y", inicio=T0))
        db.flush()
        raise RuntimeError("falha")

    historico.com_seguranca(db, "teste", quebrar)
    db.commit()
    assert db.get(Machine, m.id).name == "Novo nome"
    assert _eventos(db, m, "X") == []


def test_manutencao_apaga_so_o_detalhe_vencido_e_fecha_equipamento_removido(db):
    m, _ = _maquina(db)
    historico.registrar_ping(db, m, None, {"cpu_percent": 1}, T0 - timedelta(days=100))
    db.add(HistoricoEvento(machine_id=m.id, equipamento_id=uuid.uuid4(), categoria="CAMERA", item="1",
                           estado="OFFLINE", inicio=T0 - timedelta(days=100)))
    db.commit()
    historico.manutencao(db, T0)
    assert sorted(l.resolucao for l in db.query(HistoricoLeitura).all()) == ["DIA", "HORA"]
    assert _eventos(db, m, "CAMERA")[0].fim == T0


def test_resumo_traz_backups_e_respeita_a_conta(db):
    agora = datetime.utcnow()
    m, _ = _maquina(db, visto=agora)
    historico.marcar_sinal_servidor(db, agora - timedelta(hours=2))
    db.get(Setting, historico.CHAVE_SINAL).value = agora.strftime(historico.FORMATO_DATA)
    db.add(Backup(machine_id=m.id, status="PARTIAL", started_at=agora - timedelta(minutes=30),
                  finished_at=agora - timedelta(minutes=20), zip_size=1000,
                  nvr_results=[{"nome": "A", "status": "OK"}, {"nome": "B", "status": "ERRO", "motivo": "sem rede"}]))
    db.commit()
    saida = rotas.historico_da_maquina(m.id, periodo="24h", de=None, ate=None, db=db, ctx=_ctx(m.conta_id))
    assert saida["resolucao"] == "5MIN"
    assert saida["backups"]["totais"]["parcial"] == 1
    assert saida["backups"]["lista"][0]["falhas"][0]["motivo"] == "sem rede"
    assert saida["backups"]["lista"][0]["duracao_s"] == 600
    for chamada in (
        lambda c: rotas.historico_da_maquina(m.id, periodo="24h", de=None, ate=None, db=db, ctx=c),
        lambda c: rotas.ocorrencias_da_maquina(m.id, periodo="24h", de=None, ate=None, categoria=None, limite=10, db=db, ctx=c),
        lambda c: rotas.historico_do_equipamento(m.id, uuid.uuid4(), periodo="24h", de=None, ate=None, db=db, ctx=c),
        lambda c: rotas.historico_da_onu(m.id, uuid.uuid4(), chave="x", periodo="24h", de=None, ate=None, db=db, ctx=c),
    ):
        with pytest.raises(HTTPException) as erro:
            chamada(_ctx(uuid.uuid4()))
        assert erro.value.status_code == 404


def test_periodo_escolhe_a_resolucao():
    r = lambda p, de=None, ate=None: historico_consulta.resolver_periodo(p, de, ate, T0)["resolucao"]
    assert [r("24h"), r("7d"), r("30d"), r("90d"), r("1a")] == ["5MIN", "HORA", "HORA", "DIA", "DIA"]
    assert r("7d", date(2026, 11, 10), date(2026, 11, 10)) == "5MIN"
    assert r("7d", date(2026, 1, 10), date(2026, 1, 10)) == "HORA"  # o detalhe de 5 min já foi apagado
    with pytest.raises(HTTPException):
        r("2s")
