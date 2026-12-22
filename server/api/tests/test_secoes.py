"""Seções dos equipamentos: objetos de cada tipo, CRUD por conta e o componente "Seção" dos dashboards."""
from datetime import datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from auth import Contexto
from database import Base
from models import NVR, Conta, Customer, Machine
from routers import secoes as rotas
from services.dashboards.contexto import carregar_contexto
from services.dashboards.dados import listar_opcoes
from services.dashboards.widgets import ConfigSecao, construir_secao
from services.secoes import objetos_do_equipamento

AGORA = datetime(2026, 12, 22, 12, 0, 0)
FMT = "%Y-%m-%dT%H:%M:%S"


@pytest.fixture()
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    sessao = sessionmaker(bind=engine)()
    yield sessao
    sessao.close()


def _maquina(db, conta_nome="Um"):
    conta = Conta(id=uuid4(), nome=conta_nome, tipo="CLIENTE_FINAL")
    cliente = Customer(id=uuid4(), name="Cliente", conta_id=conta.id)
    maquina = Machine(id=uuid4(), name="PC", customer=cliente, conta_id=conta.id, api_key_hash=str(uuid4()),
                      api_key_prefix="x", active=True)
    db.add_all([conta, cliente, maquina])
    db.commit()
    return conta, cliente, maquina


def _eq(db, maquina, tipo, **status):
    e = NVR(id=uuid4(), machine_id=maquina.id, tipo=tipo, name=f"{tipo} 1", ip="1.1.1.1", username="u", password="x",
            active=True, **status)
    db.add(e)
    db.commit()
    return e


def _ctx(conta, **extra):
    base = dict(usuario_id=None, nome="a", email=None, papel="ADMIN", conta_id=conta.id, conta=None,
                somente_leitura=False)
    base.update(extra)
    return Contexto(**base)


OLT = {"olts": [{"nome": "OLT-1", "onus": [
    {"slot": 1, "pon": 2, "onu": 3, "nome": "AP 101", "estado": "ONLINE", "sinal_olt_dbm": -20.1},
    {"slot": 1, "pon": 2, "onu": 4, "nome": "AP 102", "estado": "OFFLINE"},
    {"slot": 1, "pon": 3, "onu": 1, "nome": None, "estado": "ONLINE", "sinal_olt_dbm": -28},
]}]}


def test_objetos_de_cada_tipo():
    olt = SimpleNamespace(tipo="OLT", name="OLT", olt_status=OLT)
    chaves = {o["chave"]: o for o in objetos_do_equipamento(olt, AGORA)}
    assert set(chaves) == {"onu:OLT-1|1/2/3", "onu:OLT-1|1/2/4", "onu:OLT-1|1/3/1"}
    assert chaves["onu:OLT-1|1/2/4"]["nivel"] == "critico"
    assert chaves["onu:OLT-1|1/3/1"]["nome"] == "ONU 1/3/1" and chaves["onu:OLT-1|1/3/1"]["nivel"] == "critico"
    assert chaves["onu:OLT-1|1/2/3"]["link"] == {"abrir": "onus", "olt": "OLT-1", "busca": "AP 101"}

    nvr = SimpleNamespace(tipo="NVR", name="N", last_recording_status=[
        {"canal": 1, "nome": "Frente", "status_comunicacao": "ONLINE", "status_gravacao": "COM_GRAVACAO"},
        {"canal": 2, "nome": "Fundo", "status_comunicacao": "ONLINE", "status_gravacao": "SEM_GRAVACAO"}])
    assert [(o["chave"], o["nivel"]) for o in objetos_do_equipamento(nvr, AGORA)] == [
        ("camera:1", "ok"), ("camera:2", "atencao")]

    defense = SimpleNamespace(tipo="DEFENSE", name="D", last_recording_status=[
        {"canal": 8, "nome": "DVR - Frente", "online": False}],
        last_alarm_status={"alarmes": [{"id": 7, "nome": "Central", "status": 1,
                                        "particoes": [{"nome": "P1", "armada": True, "disparada": True}]}]})
    objs = {o["chave"]: o for o in objetos_do_equipamento(defense, AGORA)}
    assert set(objs) == {"camera:n:dvrfrente", "central:7"}  # no VMS a câmera vai pelo nome
    assert objs["central:7"]["estado"] == "Em disparo"
    assert "armada" not in str(objs["central:7"]).lower()

    antena = SimpleNamespace(tipo="ANTENA", name="A", antena_status={"antenas": [
        {"nome": "Torre", "mac": "aa:bb", "status": "OFFLINE",
         "offline_desde": (AGORA - timedelta(hours=1)).strftime(FMT)}]})
    a = objetos_do_equipamento(antena, AGORA)[0]
    assert (a["chave"], a["nivel"], a["detalhe"]) == ("antena:AA:BB", "critico", "há 1 h")

    pabx = SimpleNamespace(tipo="PABX", name="P", config_extra={}, pabx_status={
        "ramais": [{"numero": "201", "nome": "Recepção", "status": "ONLINE"}],
        "troncos": [{"peer": "vivo", "nome": "Vivo", "status": "OFFLINE"}]})
    assert [o["chave"] for o in objetos_do_equipamento(pabx, AGORA)] == ["ramal:201", "tronco:vivo"]

    assert objetos_do_equipamento(SimpleNamespace(tipo="MIKROTIK", name="M"), AGORA) == []


def test_crud_e_isolamento_por_conta(db):
    conta, _, maquina = _maquina(db)
    outra, _, _ = _maquina(db, "Dois")
    olt = _eq(db, maquina, "OLT", olt_status=OLT)
    ctx = _ctx(conta)

    criada = rotas.criar_secao(maquina.id, olt.id, rotas.SecaoEntrada(
        nome="  Bloco A ", objetos=["onu:OLT-1|1/2/3", "onu:OLT-1|1/2/4", "onu:OLT-1|1/2/3"]), db, ctx)
    assert (criada.nome, criada.objetos) == ("Bloco A", ["onu:OLT-1|1/2/3", "onu:OLT-1|1/2/4"])

    lista = rotas.listar_secoes(maquina.id, olt.id, db, ctx)
    assert [s.nome for s in lista["secoes"]] == ["Bloco A"]
    assert len(lista["objetos"]) == 3 and "link" not in lista["objetos"][0]

    rotas.atualizar_secao(maquina.id, olt.id, criada.id, rotas.SecaoEntrada(nome="Bloco B", objetos=[]), db, ctx)
    assert rotas.listar_secoes(maquina.id, olt.id, db, ctx)["secoes"][0].nome == "Bloco B"

    # outra conta não enxerga a máquina
    with pytest.raises(HTTPException) as erro:
        rotas.listar_secoes(maquina.id, olt.id, db, _ctx(outra))
    assert erro.value.status_code == 404

    rotas.apagar_secao(maquina.id, olt.id, criada.id, db, ctx)
    assert rotas.listar_secoes(maquina.id, olt.id, db, ctx)["secoes"] == []

    with pytest.raises(ValueError):
        rotas.SecaoEntrada(nome="   ", objetos=[])
    mikrotik = _eq(db, maquina, "MIKROTIK")
    with pytest.raises(HTTPException) as erro:
        rotas.listar_secoes(maquina.id, mikrotik.id, db, ctx)
    assert erro.value.status_code == 422


def test_componente_secao_conta_lista_e_link(db):
    conta, cliente, maquina = _maquina(db)
    olt = _eq(db, maquina, "OLT", olt_status=OLT)
    secao = rotas.criar_secao(maquina.id, olt.id, rotas.SecaoEntrada(
        nome="Bloco A", objetos=["onu:OLT-1|1/2/3", "onu:OLT-1|1/2/4", "onu:OLT-1|9/9/9"]), db, _ctx(conta))

    ctx = carregar_contexto(db, cliente, "7d")
    dados = construir_secao(ctx, ConfigSecao(secao=secao.id, mostrar="todos"))
    assert (dados["secao"], dados["total"], dados["ok"], dados["critico"], dados["sem_dados"]) == ("Bloco A", 3, 1, 1, 1)
    assert [o["nome"] for o in dados["objetos"]] == ["AP 102", "AP 101", "9/9/9"]  # problemas primeiro
    assert [(e["estado"], e["total"]) for e in dados["por_estado"]] == [("Offline", 1), ("Online", 1), ("Sem dados", 1)]
    assert (dados["fora_do_ar"], dados["ocultos"]) == (1, 0)

    # Padrão (desde 22/12/2026): a lista só com problema/atenção; a contagem no topo continua de todos
    so = construir_secao(ctx, ConfigSecao(secao=secao.id))
    assert [o["nome"] for o in so["objetos"]] == ["AP 102"]
    assert (so["total"], so["ok"], so["so_problemas"], so["ocultos"]) == (3, 1, True, 2)
    assert dados["objetos"][0]["link"]["equipamento_id"] == str(olt.id)

    publico = carregar_contexto(db, cliente, "7d", publico=True)
    assert all("link" not in o for o in construir_secao(publico, ConfigSecao(secao=secao.id))["objetos"])

    # seção de equipamento de outro Cliente não aparece
    _, outro_cliente, _ = _maquina(db, "Dois")
    assert construir_secao(carregar_contexto(db, outro_cliente, "7d"), ConfigSecao(secao=secao.id)) == {
        "nao_encontrada": True}
    assert construir_secao(ctx, ConfigSecao()) == {"vazia": True}

    opcoes = listar_opcoes(db, cliente)
    assert [(s["nome"], s["total"]) for s in opcoes["secoes"]] == [("Bloco A", 3)]


def test_secoes_tem_grupo_proprio_que_nasce_bloqueado():
    """O admin da conta só mexe nas seções se o super admin liberar o grupo "secoes" (22/12/2026)."""
    import main
    from fastapi.routing import APIRoute
    from services.permissoes import GRUPOS_BLOQUEADOS_DE_INICIO
    assert "secoes" in GRUPOS_BLOQUEADOS_DE_INICIO
    grupos = {}
    for rota in main.app.routes:
        if isinstance(rota, APIRoute) and rota.path.startswith("/api/v1/machines/{machine_id}/equipamentos/{id}/secoes"):
            for metodo in rota.methods:
                grupos[metodo] = next((getattr(d.call, "grupo_operacao", None) for d in rota.dependant.dependencies
                                       if getattr(d.call, "grupo_operacao", None)), None)
    assert grupos == {"GET": None, "POST": "secoes", "PUT": "secoes", "DELETE": "secoes"}


def test_bloqueio_de_inicio_vale_uma_vez_e_poupa_a_plataforma(monkeypatch):
    import main
    from models import Setting
    from services.contas import SETTING_CONTA_PLATAFORMA
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    fabrica = sessionmaker(bind=engine)
    monkeypatch.setattr(main, "SessionLocal", fabrica)
    plataforma, cliente, outra = (Conta(id=uuid4(), nome=n, tipo="CLIENTE_FINAL", operacoes_bloqueadas=b)
                                  for n, b in (("Trilan", []), ("Cliente", ["backups"]), ("Outra", [])))
    with fabrica() as s:
        s.add_all([plataforma, cliente, outra, Setting(key=SETTING_CONTA_PLATAFORMA, value=str(plataforma.id))])
        s.commit()
    main._bloquear_grupos_de_inicio()
    with fabrica() as s:
        por_nome = {c.nome: c.operacoes_bloqueadas for c in s.query(Conta).all()}
        assert por_nome == {"Trilan": [], "Cliente": ["backups", "secoes"], "Outra": ["secoes"]}
        # O super admin libera numa conta: o próximo startup não bloqueia de novo
        s.query(Conta).filter(Conta.nome == "Outra").one().operacoes_bloqueadas = []
        s.commit()
    main._bloquear_grupos_de_inicio()
    with fabrica() as s:
        assert s.query(Conta).filter(Conta.nome == "Outra").one().operacoes_bloqueadas == []


def test_onus_fora_do_ar_antes_das_com_sinal_critico(db):
    """Na seção, as ONUs fora do ar vêm antes das online com sinal crítico, que têm estado e destaque próprios
    (roxo na tela) e não contam como fora do ar (22/12/2026)."""
    conta, cliente, maquina = _maquina(db)
    olt = _eq(db, maquina, "OLT", olt_status={"olts": [{"nome": "OLT-1", "onus": [
        {"slot": 1, "pon": 1, "onu": 1, "nome": "A sinal", "estado": "ONLINE", "sinal_olt_dbm": -29},
        {"slot": 1, "pon": 1, "onu": 2, "nome": "B fora", "estado": "OFFLINE"},
        {"slot": 1, "pon": 1, "onu": 3, "nome": "C energia", "estado": "SEM_ENERGIA"},
        {"slot": 1, "pon": 1, "onu": 4, "nome": "D atencao", "estado": "ONLINE", "sinal_olt_dbm": -26},
        {"slot": 1, "pon": 1, "onu": 5, "nome": "E ok", "estado": "ONLINE", "sinal_olt_dbm": -20},
    ]}]})
    objetos = [f"onu:OLT-1|1/1/{n}" for n in range(1, 6)]
    secao = rotas.criar_secao(maquina.id, olt.id, rotas.SecaoEntrada(nome="Bloco", objetos=objetos), db, _ctx(conta))
    dados = construir_secao(carregar_contexto(db, cliente, "7d"), ConfigSecao(secao=secao.id))
    assert [(o["nome"], o["estado"], o["destaque"]) for o in dados["objetos"]] == [
        ("B fora", "Offline", None), ("C energia", "Sem energia", None), ("A sinal", "Sinal crítico", "sinal"),
        ("D atencao", "Sinal em atenção", None)]
    assert dados["fora_do_ar"] == 2
    assert [e["estado"] for e in dados["por_estado"]] == [
        "Offline", "Sem energia", "Sinal crítico", "Sinal em atenção", "Online"]
