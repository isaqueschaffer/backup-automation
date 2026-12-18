"""HikCentral lido pela API do web client: validação do cadastro, senha protegida, problemas classificados e o que
o link público do dashboard não pode mostrar."""
import json
import sys
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from services.dashboards.layout import DashboardLayout, ids_referenciados
from services.dashboards.status_equipamentos import hikcentral_publico
from services.dashboards.widgets import ConfigHikCentral, ContextoDados, construir_status_hikcentral
from services.segredos_config import (
    config_extra_para_agente, mascarar_segredos, proteger_segredos, validar_leitura_hikcentral,
)

AGORA = datetime(2026, 12, 4, 15, 0, 0)
FMT = "%Y-%m-%dT%H:%M:%S"


def _t(horas_atras: float) -> str:
    return (AGORA - timedelta(hours=horas_atras)).strftime(FMT)


STATUS = {
    "atualizado_em": _t(0.05), "erro": None, "versao": "V2.6.0.0",
    "servidor": {"cpu": 4, "memoria": 35, "disco": 40},
    "backup": {"frequencia": "mensal", "dia": 1, "hora": "0:00", "mantidos": 5, "pasta": "D:/BACKUP HIKCENTRAL",
               "ultimo_em": _t(80), "falhou": False},
    "licenca": {"canais_usados": 320, "canais_total": 321, "validade": "2099-12-31", "suporte_ate": "2029-08-27"},
    "cameras": {"total": 320, "offline": 1, "lista_offline": [{"nome": "Cam 192.168.5.7", "gravador": "NVR 256"}]},
    "gravadores": [
        {"nome": "NVR 32ch", "ip": "10.20.30.241", "online": True, "hora_ok": True, "discos_ok": True,
         "discos_total": 3, "discos_anomalos": [], "uso_disco": 42},
        {"nome": "NVR 256", "ip": "10.20.30.9", "online": True, "hora_ok": False, "discos_ok": False,
         "discos_total": 17, "discos_anomalos": [13, 14], "uso_disco": 100},
    ],
    "entradas_alarme": {"total": 78, "total_excecao": 1,
                        "com_excecao": [{"nome": "D1_10.20.30.60", "gravador": "NVR 256"}]},
    "disponibilidade": {"dias": 7, "cameras": [{"nome": "Garagem", "gravador": "NVR 256",
                                                "segundos_offline": 3600, "quedas": 4}],
                        "gravacao": [{"dia": "2026-12-03", "taxa": 100}]},
    "alarmes": {"dias": 30, "total": 2, "sem_confirmar": 2, "limitado": False,
                "por_nome": [{"nome": "Porta Bloco E", "total": 2, "sem_confirmar": 2, "ultimo_em": _t(3)}],
                "recentes": [
                    {"nome": "Porta Bloco E", "tipo": "Entrada acionada", "fonte": "D1_10.20.30.238",
                     "gravador": "NVR 32ch", "inicio_em": _t(3), "confirmado": False},
                    {"nome": "Porta Bloco E", "tipo": "Entrada acionada", "gravador": "NVR 32ch",
                     "inicio_em": _t(60), "confirmado": False}]},
    "avisos": ["licença: erro 0/17"],
}


def _eq(nome="HikCentral", ler=True, status=STATUS):
    return SimpleNamespace(id=uuid.uuid4(), tipo="HIKCENTRAL", name=nome, active=True,
                           config_extra={"ler_api": ler, "api_usuario": "leitor", "api_senha_enc": "x"},
                           hikcentral_status=status)


def _ctx(equipamentos, publico=False):
    maquina = SimpleNamespace(id=uuid.uuid4(), name="Servidor", equipamentos=equipamentos)
    return ContextoDados(db=None, customer=None, maquinas=[maquina], periodo="7d", agora=AGORA, publico=publico)


def test_senha_da_leitura_e_segredo_e_o_cadastro_exige_usuario_e_senha():
    gravado = proteger_segredos({"ler_api": True, "api_usuario": "leitor", "api_senha": "S3nha!"})
    assert "S3nha!" not in json.dumps(gravado) and validar_leitura_hikcentral(gravado) is None
    assert mascarar_segredos(gravado)["api_senha_definida"] and "api_senha" not in mascarar_segredos(gravado)
    assert config_extra_para_agente(gravado)["api_senha"] == "S3nha!"
    # editar com a senha em branco mantém a gravada
    editado = proteger_segredos({"ler_api": True, "api_usuario": "leitor", "api_senha_definida": True}, gravado)
    assert validar_leitura_hikcentral(editado) is None
    assert "usuário" in validar_leitura_hikcentral({"ler_api": True, "api_usuario": "leitor"})
    assert "Endereço" in validar_leitura_hikcentral({**gravado, "api_url": "ftp://x y"})
    assert validar_leitura_hikcentral({**gravado, "api_url": "https://127.0.0.1:443"}) is None
    assert validar_leitura_hikcentral({"pasta_origem": "D:/x"}) is None


def test_problemas_e_niveis_no_painel():
    dados = hikcentral_publico(STATUS, publico=False, agora=AGORA)
    textos = " | ".join(p["texto"] for p in dados["problemas"])
    assert dados["nivel"] == "critico" and dados["problemas"][0]["nivel"] == "critico"
    for trecho in ("disco anômalo na posição 13, 14", "sincronização de hora", "1 câmera(s) offline",
                   "1 alarme(s) sem confirmação nas últimas 24 h", "mensal", "1 canal(is) de câmera livre"):
        assert trecho in textos, trecho
    assert dados["gravadores"][0]["nome"] == "NVR 256" and dados["gravadores"][0]["ip"] == "10.20.30.9"
    assert dados["backup"]["pasta"] == "D:/BACKUP HIKCENTRAL" and dados["alarmes"]["sem_confirmar_24h"] == 1


def test_link_publico_so_mostra_alarmes_e_saude():
    dados = construir_status_hikcentral(_ctx([_eq()], publico=True), ConfigHikCentral())
    texto = json.dumps(dados, ensure_ascii=False)
    for proibido in ("192.168", "backup", '"licenca"', "BACKUP HIKCENTRAL", "V2.6", "erro 0/17", "api_usuario",
                     "leitor", "canal(is)", "com_excecao"):
        if proibido == "backup":
            assert '"backup":' not in texto and '"area": "backup"' not in texto
            continue
        assert proibido not in texto, proibido
    item = dados["equipamentos"][0]
    assert item["alarmes"]["total"] == 2 and item["gravadores"] and item["cameras"]["offline"] == 1


def test_filtros_do_widget_e_equipamento_sem_leitura_fica_de_fora():
    eq = _eq()
    ctx = _ctx([eq, _eq("Só backup", ler=False), _eq("Novo", status=None)])
    dados = construir_status_hikcentral(ctx, ConfigHikCentral(mostrar_saude=False, mostrar_backup_licenca=False))
    nomes = {e["nome"]: e for e in dados["equipamentos"]}
    assert set(nomes) == {"HikCentral", "Novo"} and nomes["Novo"]["sem_status"]
    item = nomes["HikCentral"]
    assert item["gravadores"] == [] and "backup" not in item
    assert {p["area"] for p in item["problemas"]} == {"alarmes"} and item["nivel"] == "atencao"
    filtrado = construir_status_hikcentral(ctx, ConfigHikCentral(equipamentos=[eq.id]))
    assert [e["nome"] for e in filtrado["equipamentos"]] == ["HikCentral"]


def test_status_velho_falha_e_lixo_nao_quebram():
    velho = dict(STATUS, atualizado_em=_t(2))
    item = construir_status_hikcentral(_ctx([_eq(status=velho)]), ConfigHikCentral())["equipamentos"][0]
    assert item["desatualizado"]
    falha = hikcentral_publico({"atualizado_em": _t(0), "erro": "login recusado"}, publico=False, agora=AGORA)
    assert falha["falha_leitura"] and falha["alarmes"] is None and falha["backup"] is None
    lixo = {"gravadores": "x", "alarmes": {"recentes": [None, {"inicio_em": "ontem"}]}, "backup": {"falhou": "sim"},
            "licenca": {"validade": 3}, "cameras": [], "disponibilidade": {"gravacao": [{"taxa": "x"}]}}
    assert hikcentral_publico(lixo, publico=False, agora=AGORA)["gravadores"] == []
    assert hikcentral_publico(None, publico=True, agora=AGORA) is None


def test_layout_confere_os_ids_de_equipamento():
    alvo = uuid.uuid4()
    layout = DashboardLayout.model_validate({"widgets": [
        {"id": "w1", "tipo": "status_hikcentral", "config": {"equipamentos": [str(alvo)]}}]})
    assert alvo in ids_referenciados(layout)[1]


def test_rotas_cadastro_envio_do_agente_e_leitura():
    """Rotas reais em SQLite: o cadastro exige usuário e senha, o envio do agente só grava com a leitura ligada e
    desligar a leitura apaga o status."""
    from fastapi import HTTPException
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from auth import Contexto
    from database import Base
    from models import NVR, Conta, Machine
    from routers import agent, equipamentos
    from schemas import NVRCreate, NVRUpdate, StatusHikCentralReport

    motor = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(motor)
    db = sessionmaker(bind=motor)()
    conta = Conta(id=uuid.uuid4(), nome="C", tipo="INTEGRADOR")
    maquina = Machine(id=uuid.uuid4(), conta_id=conta.id, name="Srv", api_key_hash="x", api_key_prefix="x")
    db.add_all([conta, maquina])
    db.commit()
    ctx = Contexto(usuario_id=None, nome="a", email=None, papel="SUPER_ADMIN", conta_id=conta.id, conta=conta,
                   somente_leitura=False)

    def corpo(**cfg):
        return NVRCreate(tipo="HIKCENTRAL", name="HIK", ip="127.0.0.1", username="hikcentral",
                         password="hikcentral", config_extra={"pasta_origem": "D:/b", **cfg})

    try:
        equipamentos.create_equipamento(maquina.id, corpo(ler_api=True, api_usuario="leitor"), db=db, ctx=ctx)
        raise AssertionError("deveria recusar sem senha")
    except HTTPException as e:
        assert e.status_code == 400
    eq = equipamentos.create_equipamento(maquina.id, corpo(ler_api=True, api_usuario="leitor", api_senha="s3"),
                                         db=db, ctx=ctx)
    assert "api_senha" not in eq.config_extra and eq.config_extra["api_senha_enc"] != "s3"
    assert agent.equipamento_para_agente(maquina, eq).config_extra["api_senha"] == "s3"

    envio = StatusHikCentralReport(equipamentos=[{"nome": "HIK", "alarmes": {"total": 1, "sem_confirmar": 1}}])
    assert agent.receive_hikcentral_status(envio, machine=maquina, db=db)["atualizados"] == 1
    lido = equipamentos.get_hikcentral_status(maquina.id, eq.id, db=db, ctx=ctx)
    assert lido["ler_api"] and lido["atualizado_em"] and lido["status"]["alarmes"]["total"] == 1

    equipamentos.update_equipamento(
        maquina.id, eq.id, NVRUpdate(config_extra={"pasta_origem": "D:/b", "ler_api": False}), db=db, ctx=ctx)
    assert db.get(NVR, eq.id).hikcentral_status is None
    assert agent.receive_hikcentral_status(envio, machine=maquina, db=db)["atualizados"] == 0
