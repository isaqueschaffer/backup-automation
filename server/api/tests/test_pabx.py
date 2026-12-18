"""Equipamento PABX (Issabel): cadastro, mescla do status do agente, notificações PABX e PABX_RAMAL, lista branca do
Dashboard por Cliente, histórico e isolamento por conta. SQLite em memória, como tests/test_historico.py."""
import json
import os
import sys
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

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
from models import ConfiguracaoNotificacao, Conta, HistoricoEvento, Machine, Notificacao, NVR
from routers import equipamentos as rotas
from schemas import PabxAvisos
from services import historico
from services import notificacoes as servico
from services import pabx
from services.consultas import resumo_equipamento
from services.dashboards.layout import _TIPOS_COM_EQUIPAMENTOS
from services.dashboards.status_equipamentos import pabx_publico
from services.dashboards.widgets import ConfigPabx, ContextoDados, construir_pabx

AGORA = datetime(2026, 12, 4, 15, 0, 0)   # 12:00 em Brasília
FMT = "%Y-%m-%dT%H:%M:%S"


def _t(minutos_atras: float) -> str:
    return (AGORA - timedelta(minutes=minutos_atras)).strftime(FMT)


def _ramal(numero, status="ONLINE", **extra):
    return {"numero": numero, "nome": f"Sala {numero}", "status": status, "ip": "10.20.30.40", "aparelho": "Telefone X",
            **extra}


def _tronco(peer, status="ONLINE", **extra):
    return {"peer": peer, "nome": peer, "ramal": False, "desativado": False, "status": status, "ip": "10.20.30.50",
            **extra}


def _relatorio(**extra):
    return {"nome": "PABX Sede", "erro": None, "asterisk": {"ativo": True, "versao": "13.0", "chamadas": 1},
            "ramais": [_ramal("1000"), _ramal("1001", "OFFLINE")],
            "troncos": [_tronco("LINHA", "OFFLINE")],
            "registros": [{"servidor": "sip.exemplo.test:5060", "estado": "Registered", "ok": True}],
            "filas": [{"numero": "9", "esperando": 0, "atendidas": 10, "abandonadas": 2,
                       "membros": [{"nome": "Número externo", "ramal": None, "estado": "Not in use"}]}],
            "saude": {"memoria_pct": 20, "disco_pct": 8, "relogio_hora": "2026-12-04T12:00:30", "relogio_lido_ha_s": 0},
            "avisos": [], **extra}


# ── cadastro ──────────────────────────────────────────────────────────────

def test_config_normalizada_e_item_invalido():
    cfg = pabx.normalizar_config({"monitorar": True, "sem_aviso": ["ramal: 1001", "ramal:1001", "tronco:LINHA"]})
    assert cfg == {"monitorar": True, "sem_aviso": ["ramal:1001", "tronco:LINHA"]}
    assert pabx.normalizar_config(None) is None and pabx.monitorado(None) and pabx.monitorado({})
    for ruim in (["1001"], ["porta:1"], ["ramal:"], "ramal:1"):
        with pytest.raises(ValueError):
            pabx.normalizar_sem_aviso(ruim)


# ── mescla ────────────────────────────────────────────────────────────────

def test_mescla_guarda_desde_quando_esta_fora():
    primeiro = pabx.mesclar_status(None, _relatorio(), AGORA)
    depois = pabx.mesclar_status(primeiro, _relatorio(), AGORA + timedelta(minutes=9))
    r = {x["numero"]: x for x in depois["ramais"]}
    assert r["1001"]["offline_desde"] == AGORA.strftime(FMT) and r["1000"]["offline_desde"] is None
    assert depois["troncos"][0]["offline_desde"] == AGORA.strftime(FMT)
    assert depois["saude"]["relogio_diferenca_s"] == 30 - 9 * 60 and "relogio_lido_ha_s" not in depois["saude"]


def test_aparelho_lido_errado_e_descartado():
    errado = _relatorio(ramais=[_ramal("1000", aparelho="Reg. Contact : sip:1000@10.0.0.2:5060")])
    primeiro = pabx.mesclar_status(None, errado, AGORA)
    assert primeiro["ramais"][0]["aparelho"] is None
    guardado = {"ramais": [_ramal("1000", aparelho="Reg. Contact : sip:1000@10.0.0.2:5060")]}
    depois = pabx.mesclar_status(guardado, _relatorio(ramais=[_ramal("1000", aparelho=None)]), AGORA)
    assert depois["ramais"][0]["aparelho"] is None


def test_falha_de_leitura_e_asterisk_parado_mantem_a_ultima_lista():
    bom = pabx.mesclar_status(None, _relatorio(), AGORA)
    falha = pabx.mesclar_status(bom, {"nome": "x", "erro": "senha recusada"}, AGORA + timedelta(minutes=3))
    assert falha["erro"] == "senha recusada" and len(falha["ramais"]) == 2
    de_novo = pabx.mesclar_status(falha, {"nome": "x", "erro": "senha recusada"}, AGORA + timedelta(minutes=6))
    assert de_novo["erro_desde"] == falha["erro_desde"]
    parado = pabx.mesclar_status(bom, _relatorio(asterisk={"ativo": False}, ramais=[], troncos=[], filas=[]),
                                 AGORA + timedelta(minutes=3))
    assert len(parado["ramais"]) == 2 and parado["asterisk"]["parado_desde"]


# ── banco ─────────────────────────────────────────────────────────────────

@pytest.fixture()
def db():
    for tabela in Base.metadata.tables.values():
        for coluna in tabela.columns:
            if isinstance(coluna.type, ARRAY):
                coluna.type = JSON()
    Base.metadata.create_all(bind=engine)
    sessao = SessionLocal()
    yield sessao
    sessao.close()


def _tudo_online(relatorio):
    return {**relatorio, "ramais": [{**r, "status": "ONLINE"} for r in relatorio["ramais"]]}


def _cenario(db, relatorio=None, config=None, ramais_ja_vistos=True):
    """PABX cujo status foi recebido 15 min antes de AGORA e de novo em AGORA (itens fora há 15 min). Com
    `ramais_ja_vistos`, houve antes uma leitura com todos os ramais online."""
    conta = Conta(id=uuid.uuid4(), nome="Conta Teste", tipo="INTEGRADOR")
    mid = uuid.uuid4()
    machine = Machine(id=mid, conta_id=conta.id, name="Maquina Teste", api_key_hash=mid.hex, api_key_prefix="sk_t",
                      active=True)
    nvr = NVR(id=uuid.uuid4(), machine_id=mid, tipo="PABX", name="PABX Sede", ip="10.0.0.1", username="u",
              password="x", active=True, config_extra=config)
    if ramais_ja_vistos:
        _receber(nvr, _tudo_online(relatorio or _relatorio()), AGORA - timedelta(minutes=30))
    _receber(nvr, relatorio or _relatorio(), AGORA - timedelta(minutes=15))
    _receber(nvr, relatorio or _relatorio(), AGORA)
    db.add_all([conta, machine, nvr])
    db.commit()
    return nvr


def _receber(nvr, relatorio, quando):
    nvr.pabx_status = pabx.mesclar_status(nvr.pabx_status, relatorio, quando)


def _verificar(db, nvr, agora=AGORA, email=True):
    with patch.object(servico, "_enviar_email_pabx", return_value=email) as envio:
        servico.verificar_pabx_equipamento(db, nvr, agora)
    db.commit()
    return envio


def _abertas(db, nvr):
    return {(n.tipo, n.referencia) for n in db.query(Notificacao).filter(
        Notificacao.nvr_id == nvr.id, Notificacao.resolvido_em.is_(None))}


# ── notificações ──────────────────────────────────────────────────────────

def test_abre_ramal_e_tronco_e_junta_os_ramais_num_email(db):
    nvr = _cenario(db, _relatorio(ramais=[_ramal("1001", "OFFLINE"), _ramal("1002", "OFFLINE")]))
    envio = _verificar(db, nvr)
    assert _abertas(db, nvr) == {("PABX", "TRONCO:LINHA"), ("PABX_RAMAL", "1001"), ("PABX_RAMAL", "1002")}
    assuntos = [c.args[2] for c in envio.call_args_list]
    assert len(assuntos) == 2 and any("2 ramais offline" in a for a in assuntos)
    assert _verificar(db, nvr).call_count == 0  # um e-mail por dia


def test_queda_recente_nao_avisa(db):
    nvr = _cenario(db)
    nvr.pabx_status = None
    _receber(nvr, _relatorio(), AGORA)
    _verificar(db, nvr)
    assert _abertas(db, nvr) == set()


def test_ramal_nunca_visto_online_so_avisa_depois_de_entrar_e_cair(db):
    nvr = _cenario(db, ramais_ja_vistos=False)
    envio = _verificar(db, nvr)
    assert _abertas(db, nvr) == {("PABX", "TRONCO:LINHA")} and envio.call_count == 1
    _receber(nvr, _relatorio(ramais=[_ramal("1000"), _ramal("1001")]), AGORA + timedelta(minutes=3))
    for minutos in (6, 18):
        _receber(nvr, _relatorio(), AGORA + timedelta(minutes=minutos))
    _verificar(db, nvr, AGORA + timedelta(minutes=18))
    assert ("PABX_RAMAL", "1001") in _abertas(db, nvr)


def test_alerta_ja_aberto_de_ramal_nunca_visto_fecha_sem_email(db):
    nvr = _cenario(db, _relatorio(troncos=[]))
    _verificar(db, nvr)
    assert _abertas(db, nvr) == {("PABX_RAMAL", "1001")}
    nvr.pabx_status = {**nvr.pabx_status,
                       "ramais": [{**r, "ultimo_online": None if r["status"] == "OFFLINE" else r["ultimo_online"]}
                                  for r in nvr.pabx_status["ramais"]]}
    envio = _verificar(db, nvr)
    assert _abertas(db, nvr) == set() and envio.call_count == 0


def test_voltou_resolve_e_avisa_juntando(db):
    nvr = _cenario(db)
    _verificar(db, nvr)
    _receber(nvr, _relatorio(ramais=[_ramal("1000"), _ramal("1001")], troncos=[_tronco("LINHA")]), AGORA)
    envio = _verificar(db, nvr)
    assert _abertas(db, nvr) == set()
    assert sorted(c.args[2] for c in envio.call_args_list) == [
        "O ramal 1001 do PABX 'PABX Sede' da máquina 'Maquina Teste' voltou.",
        "O tronco 'LINHA' do PABX 'PABX Sede' da máquina 'Maquina Teste' voltou."]


def test_desmarcar_fecha_sem_dizer_que_voltou(db):
    nvr = _cenario(db)
    _verificar(db, nvr)
    nvr.config_extra = {"sem_aviso": ["ramal:1001", "tronco:LINHA"]}
    envio = _verificar(db, nvr)
    assert _abertas(db, nvr) == set() and envio.call_count == 0


def test_ramal_usado_como_tronco_conta_so_como_tronco(db):
    nvr = _cenario(db, _relatorio(ramais=[_ramal("9000", "OFFLINE")],
                                  troncos=[_tronco("9000", "OFFLINE", ramal=True)]))
    _verificar(db, nvr)
    assert _abertas(db, nvr) == {("PABX", "TRONCO:9000")}


def test_asterisk_parado_avisa_um_so_e_nao_fecha_os_ramais(db):
    nvr = _cenario(db)
    _verificar(db, nvr)
    parado = _relatorio(asterisk={"ativo": False}, ramais=[], troncos=[], filas=[], saude={"disco_pct": 8})
    _receber(nvr, parado, AGORA)
    depois = AGORA + timedelta(minutes=6)
    _receber(nvr, parado, depois)
    _verificar(db, nvr, depois)
    assert _abertas(db, nvr) == {("PABX", "ASTERISK"), ("PABX", "TRONCO:LINHA"), ("PABX_RAMAL", "1001")}


def test_disco_relogio_e_falha_de_leitura(db):
    saude = {"disco_pct": 95, "relogio_hora": "2026-12-04T13:00:00", "relogio_lido_ha_s": 0}
    nvr = _cenario(db, _relatorio(ramais=[_ramal("1000")], troncos=[], saude=saude))
    _verificar(db, nvr)
    assert _abertas(db, nvr) == {("PABX", "DISCO"), ("PABX", "RELOGIO")}
    _receber(nvr, {"nome": "x", "erro": "senha recusada"}, AGORA)
    depois = AGORA + timedelta(minutes=12)
    _receber(nvr, {"nome": "x", "erro": "senha recusada"}, depois)
    _verificar(db, nvr, depois)
    assert _abertas(db, nvr) == {("PABX", "DISCO"), ("PABX", "RELOGIO"), ("PABX", "FALHA")}


def test_monitoramento_desligado_fecha_tudo_e_status_velho_nao_mexe(db):
    nvr = _cenario(db)
    _verificar(db, nvr, AGORA + timedelta(hours=1))
    assert _abertas(db, nvr) == set()
    _verificar(db, nvr)
    assert _abertas(db, nvr)
    nvr.config_extra = {"monitorar": False}
    assert _verificar(db, nvr).call_count == 0 and _abertas(db, nvr) == set()


def test_tipo_desligado_na_conta_fecha_e_nao_reabre(db):
    nvr = _cenario(db)
    _verificar(db, nvr)
    db.add(ConfiguracaoNotificacao(conta_id=nvr.machine.conta_id, tipo="PABX_RAMAL", ativo=False))
    db.commit()
    assert _verificar(db, nvr).call_count == 0 and _abertas(db, nvr) == {("PABX", "TRONCO:LINHA")}


# ── histórico, consultas e dashboard ──────────────────────────────────────

def test_historico_registra_ramal_e_tronco_fora(db):
    nvr = _cenario(db)
    historico.registrar_pabx(db, nvr, nvr.pabx_status, AGORA)
    db.commit()
    eventos = {(e.categoria, e.item) for e in db.query(HistoricoEvento).filter(HistoricoEvento.machine_id == nvr.machine_id)}
    assert {("RAMAL", "1001"), ("TRONCO", "LINHA")} <= eventos and ("RAMAL", "1000") not in eventos


def test_consulta_resume_e_lista_os_problemas(db):
    nvr = _cenario(db, config={"sem_aviso": ["ramal:1001"]})
    item, problemas = resumo_equipamento(nvr, AGORA)
    assert item["pabx"]["ramais"] == 2 and item["pabx"]["ramais_offline"] == 1
    assert any("tronco(s) fora: LINHA" in p for p in problemas) and not any("ramal(is)" in p for p in problemas)


def test_lista_branca_sem_ip_aparelho_provedor_nem_telefone():
    status = pabx.mesclar_status(None, _relatorio(
        ramais=[_ramal("1000", nome="Plantão 48 99999-1234"), _ramal("1001", "OFFLINE")]), AGORA)
    dados = pabx_publico(status, set(), AGORA + timedelta(minutes=15))
    texto = json.dumps(dados, ensure_ascii=False)
    for proibido in ("10.20.30", "Telefone X", "sip.exemplo.test", "99999", "memoria", "disco", "membros"):
        assert proibido not in texto, proibido
    assert dados["ramais"][0]["numero"] == "1001" and dados["ramais"][0]["nivel"] == "critico"
    assert (dados["ramais_total"], dados["ramais_online"], dados["troncos_online"]) == (2, 1, 0)
    ignorado = pabx_publico(status, {"ramal:1001", "tronco:LINHA"}, AGORA)
    assert {x["nivel"] for x in ignorado["ramais"] + ignorado["troncos"]} == {"ok", "neutro"}


def test_widget_so_mostra_pabx_monitorado_do_contexto():
    status = pabx.mesclar_status(None, _relatorio(), AGORA)

    def eq(nome, config=None, tipo="PABX"):
        return SimpleNamespace(id=uuid.uuid4(), tipo=tipo, name=nome, active=True, config_extra=config,
                               pabx_status=status)

    maquina = SimpleNamespace(id=uuid.uuid4(), name="Servidor",
                              equipamentos=[eq("Sede"), eq("Desligado", {"monitorar": False}), eq("NVR", tipo="NVR")])
    ctx = ContextoDados(db=None, customer=None, maquinas=[maquina], periodo="7d", agora=AGORA, publico=True)
    dados = construir_pabx(ctx, ConfigPabx())
    assert [e["nome"] for e in dados["equipamentos"]] == ["Sede"] and dados["total"]["ramais_total"] == 2
    sem_ramais = construir_pabx(ctx, ConfigPabx(mostrar_ramais=False, mostrar_filas=False))["equipamentos"][0]
    assert sem_ramais["ramais"] == [] and sem_ramais["filas"] == [] and sem_ramais["ramais_total"] == 2
    assert construir_pabx(ctx, ConfigPabx(equipamentos=[uuid.uuid4()]))["equipamentos"] == []
    assert "status_pabx" in _TIPOS_COM_EQUIPAMENTOS


# ── rotas e isolamento ────────────────────────────────────────────────────

def _ctx(conta_id):
    return Contexto(usuario_id=None, nome="Teste", email="teste@exemplo.test", papel="ADMIN", conta_id=conta_id,
                    conta=None, somente_leitura=False)


def test_rotas_respeitam_a_conta_e_salvam_os_avisos(db):
    nvr = _cenario(db)
    minha = nvr.machine.conta_id
    resposta = rotas.get_pabx_status(nvr.machine_id, nvr.id, db=db, ctx=_ctx(minha))
    assert resposta["monitorar"] and resposta["sem_aviso"] == [] and len(resposta["ramais"]) == 2
    with pytest.raises(HTTPException) as erro:
        rotas.get_pabx_status(nvr.machine_id, nvr.id, db=db, ctx=_ctx(uuid.uuid4()))
    assert erro.value.status_code == 404
    with pytest.raises(HTTPException) as erro:
        rotas.put_pabx_avisos(nvr.machine_id, nvr.id, PabxAvisos(sem_aviso=["x:1"]), db=db, ctx=_ctx(minha))
    assert erro.value.status_code == 400
    salvo = rotas.put_pabx_avisos(nvr.machine_id, nvr.id, PabxAvisos(sem_aviso=["ramal:1001"]), db=db, ctx=_ctx(minha))
    assert salvo["sem_aviso"] == ["ramal:1001"]
