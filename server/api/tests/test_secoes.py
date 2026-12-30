"""Seções dos Clientes/Setores: objetos de cada tipo, CRUD por conta, migração das antigas (por equipamento), máquina
que troca de Cliente e o componente "Seções" dos dashboards."""
from datetime import datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from auth import Contexto
from database import Base
from models import NVR, Conta, Customer, Machine, Secao, SecaoEquipamento
from routers import secoes as rotas
from services.dashboards.contexto import carregar_contexto, carregar_contexto_visao_geral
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


def _outra_maquina(db, maquina, cliente=None, nome="PC 2"):
    m = Machine(id=uuid4(), name=nome, customer=cliente, conta_id=maquina.conta_id, api_key_hash=str(uuid4()),
                api_key_prefix="x", active=True)
    db.add(m)
    db.commit()
    return m


def _nova(db, conta, cliente, nome, refs):
    return rotas.criar_secao(rotas.SecaoNova(nome=nome, objetos=refs, cliente_id=cliente.id if cliente else None),
                             db, _ctx(conta))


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
CAMERAS = [
    {"canal": 1, "nome": "Frente", "status_comunicacao": "ONLINE", "status_gravacao": "COM_GRAVACAO"},
    {"canal": 2, "nome": "Fundo", "status_comunicacao": "OFFLINE"}]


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


def test_crud_por_cliente_com_varias_maquinas(db):
    """A seção é do Cliente/Setor e junta objetos de equipamentos de máquinas diferentes dele."""
    conta, cliente, maquina = _maquina(db)
    outra, outro_cliente, maquina_de_fora = _maquina(db, "Dois")
    olt = _eq(db, maquina, "OLT", olt_status=OLT)
    nvr = _eq(db, _outra_maquina(db, maquina, cliente), "NVR", last_recording_status=CAMERAS)
    _eq(db, maquina, "MIKROTIK")  # sem objetos: não aparece para escolher
    ctx = _ctx(conta)

    onu, camera = f"{olt.id}/onu:OLT-1|1/2/3", f"{nvr.id}/camera:2"
    criada = _nova(db, conta, cliente, "  Bloco A ", [onu, camera, onu])
    assert (criada.nome, criada.objetos) == ("Bloco A", [onu, camera])

    lista = rotas.listar_secoes(cliente.id, db, ctx)
    assert (lista["cliente"], [s.nome for s in lista["secoes"]]) == ("Cliente", ["Bloco A"])
    assert [(e["nome"], e["maquina"]) for e in lista["equipamentos"]] == [("OLT 1", "PC"), ("NVR 1", "PC 2")]
    assert {o["chave"] for o in lista["objetos"]} >= {onu, camera} and len(lista["objetos"]) == 5
    assert [(c["nome"], c["secoes"]) for c in rotas.listar_clientes_das_secoes(db, ctx)] == [("Cliente", 1)]

    rotas.atualizar_secao(criada.id, rotas.SecaoEntrada(nome="Bloco B", objetos=[camera]), db, ctx)
    depois = rotas.listar_secoes(cliente.id, db, ctx)["secoes"][0]
    assert (depois.nome, depois.objetos) == ("Bloco B", [camera])

    # Objeto de equipamento de outro Cliente (ou texto solto) não entra
    de_fora = _eq(db, maquina_de_fora, "OLT", olt_status=OLT)
    for ref in (f"{de_fora.id}/onu:OLT-1|1/2/3", "onu:OLT-1|1/2/3", str(olt.id)):
        with pytest.raises(HTTPException) as erro:
            _nova(db, conta, cliente, "X", [ref])
        assert erro.value.status_code == 422

    # Outra conta não vê nem mexe
    de_outra = _ctx(outra)
    for chamada in (lambda: rotas.listar_secoes(cliente.id, db, de_outra),
                    lambda: rotas.criar_secao(rotas.SecaoNova(nome="X", cliente_id=cliente.id), db, de_outra),
                    lambda: rotas.atualizar_secao(criada.id, rotas.SecaoEntrada(nome="X"), db, de_outra),
                    lambda: rotas.apagar_secao(criada.id, db, de_outra)):
        with pytest.raises(HTTPException) as erro:
            chamada()
        assert erro.value.status_code == 404
    assert [c["nome"] for c in rotas.listar_clientes_das_secoes(db, de_outra)] == ["Cliente"]
    assert rotas.listar_clientes_das_secoes(db, de_outra)[0]["cliente_id"] == outro_cliente.id

    rotas.apagar_secao(criada.id, db, ctx)
    assert rotas.listar_secoes(cliente.id, db, ctx)["secoes"] == []
    with pytest.raises(ValueError):
        rotas.SecaoEntrada(nome="   ", objetos=[])


def test_alteracoes_vao_para_a_auditoria(db):
    from models import AgentLog
    conta, cliente, maquina = _maquina(db)
    outra = _outra_maquina(db, maquina, cliente)
    nvr = _eq(db, outra, "NVR", last_recording_status=CAMERAS)
    s = _nova(db, conta, cliente, "Bloco A", [f"{nvr.id}/camera:1"])
    rotas.atualizar_secao(s.id, rotas.SecaoEntrada(nome="Bloco B", objetos=[f"{nvr.id}/camera:1"]), db, _ctx(conta))
    rotas.apagar_secao(s.id, db, _ctx(conta))
    logs = db.query(AgentLog).order_by(AgentLog.created_at).all()
    assert {log.machine_id for log in logs} == {outra.id}  # a máquina do objeto, não a primeira do Cliente
    assert [log.message.split(" ", 1)[1] for log in logs] == [
        "criou a seção 'Bloco A' (1 objeto(s)) em 'Cliente'.",
        "alterou a seção 'Bloco B' (antes 'Bloco A') (1 objeto(s)) em 'Cliente'.",
        "apagou a seção 'Bloco B' em 'Cliente'."]


def test_maquinas_sem_cliente_tem_as_proprias_secoes(db):
    conta, cliente, maquina = _maquina(db)
    solta = _outra_maquina(db, maquina, None, "Solta")
    olt = _eq(db, solta, "OLT", olt_status=OLT)
    _nova(db, conta, None, "Avulsa", [f"{olt.id}/onu:OLT-1|1/2/3"])
    ctx = _ctx(conta)
    assert [s.nome for s in rotas.listar_secoes(None, db, ctx)["secoes"]] == ["Avulsa"]
    assert rotas.listar_secoes(cliente.id, db, ctx)["secoes"] == []
    assert [(c["cliente_id"], c["secoes"]) for c in rotas.listar_clientes_das_secoes(db, ctx)] == [(None, 1)]


def test_objeto_que_sumiu_continua_na_lista_para_tirar(db):
    conta, cliente, maquina = _maquina(db)
    olt = _eq(db, maquina, "OLT", olt_status=OLT)
    sumida = f"{olt.id}/onu:OLT-1|9/9/9"
    _nova(db, conta, cliente, "Bloco A", [sumida])
    lista = rotas.listar_secoes(cliente.id, db, _ctx(conta))
    assert lista["secoes"][0].objetos == [sumida]
    assert [(o["nome"], o["estado"]) for o in lista["objetos"] if o["chave"] == sumida] == [("9/9/9", "Sem dados")]


def test_usuario_com_maquinas_escolhidas_so_ve_o_que_e_delas(db):
    conta, cliente, maquina = _maquina(db)
    olt = _eq(db, maquina, "OLT", olt_status=OLT)
    outra = _outra_maquina(db, maquina, cliente)
    nvr = _eq(db, outra, "NVR", last_recording_status=CAMERAS)
    _nova(db, conta, cliente, "Mista", [f"{olt.id}/onu:OLT-1|1/2/3", f"{nvr.id}/camera:1"])
    _nova(db, conta, cliente, "Só câmeras", [f"{nvr.id}/camera:2"])
    ctx = _ctx(conta, papel="VISUALIZADOR", somente_leitura=True, maquinas_permitidas=frozenset({maquina.id}))
    lista = rotas.listar_secoes(cliente.id, db, ctx)
    assert [(s.nome, s.objetos) for s in lista["secoes"]] == [("Mista", [f"{olt.id}/onu:OLT-1|1/2/3"])]
    assert [e["nome"] for e in lista["equipamentos"]] == ["OLT 1"]

    visao = construir_secao(carregar_contexto_visao_geral(db, ctx, "7d"), ConfigSecao(mostrar="todos"))
    assert [(s["secao"], [o["nome"] for o in s["objetos"]]) for s in visao["secoes"]] == [("Mista", ["AP 101"])]


def test_quem_ve_so_algumas_maquinas_edita_sem_perder_o_que_nao_ve(db):
    """VISUALIZADOR com "Pode editar as seções" (28/12/2026) e máquinas escolhidas: salvar mantém os objetos das outras
    máquinas, a seção com eles não pode ser apagada por ele e a que é só delas não existe para ele."""
    conta, cliente, maquina = _maquina(db)
    olt = _eq(db, maquina, "OLT", olt_status=OLT)
    outra = _outra_maquina(db, maquina, cliente)
    nvr = _eq(db, outra, "NVR", last_recording_status=CAMERAS)
    onu3, onu4, camera = f"{olt.id}/onu:OLT-1|1/2/3", f"{olt.id}/onu:OLT-1|1/2/4", f"{nvr.id}/camera:1"
    mista = _nova(db, conta, cliente, "Mista", [onu3, camera])
    so_da_outra = _nova(db, conta, cliente, "Só câmeras", [f"{nvr.id}/camera:2"])
    ctx = _ctx(conta, papel="VISUALIZADOR", somente_leitura=True, edita_secoes=True,
               maquinas_permitidas=frozenset({maquina.id}))

    assert [(s.nome, s.ocultos) for s in rotas.listar_secoes(cliente.id, db, ctx)["secoes"]] == [("Mista", 1)]
    salva = rotas.atualizar_secao(mista.id, rotas.SecaoEntrada(nome="Mista 2", objetos=[onu4]), db, ctx)
    assert (salva.objetos, salva.ocultos) == ([onu4], 1)
    assert db.get(Secao, mista.id).objetos == [onu4, camera]
    # O administrador vê tudo e nada fica oculto
    assert [(s.objetos, s.ocultos) for s in rotas.listar_secoes(cliente.id, db, _ctx(conta))["secoes"]][0] == ([onu4, camera], 0)

    def recusa(codigo, funcao, *args):
        with pytest.raises(HTTPException) as e:
            funcao(*args, db, ctx)
        assert e.value.status_code == codigo

    recusa(403, rotas.apagar_secao, mista.id)
    recusa(404, rotas.apagar_secao, so_da_outra.id)
    recusa(404, rotas.atualizar_secao, so_da_outra.id, rotas.SecaoEntrada(nome="x", objetos=[]))
    recusa(422, rotas.atualizar_secao, mista.id, rotas.SecaoEntrada(nome="x", objetos=[f"{nvr.id}/camera:2"]))
    recusa(422, rotas.criar_secao, rotas.SecaoNova(nome="x", objetos=[camera], cliente_id=cliente.id))
    recusa(404, rotas.criar_secao, rotas.SecaoNova(nome="x", objetos=[]))  # não vê máquina sem Cliente
    propria = rotas.criar_secao(rotas.SecaoNova(nome="Dele", objetos=[onu3], cliente_id=cliente.id), db, ctx)
    rotas.apagar_secao(propria.id, db, ctx)
    assert db.get(Secao, propria.id) is None and db.get(Secao, mista.id) is not None


def test_maquina_que_troca_de_cliente_leva_as_secoes_so_dela(db, monkeypatch):
    from routers import customers
    for funcao in ("reorganizar_maquina", "mover_pasta_imagens"):  # mexem nas pastas de backup
        monkeypatch.setattr(customers, funcao, lambda *a, **k: None)
    conta, cliente, maquina = _maquina(db)
    destino = Customer(id=uuid4(), name="Destino", conta_id=conta.id)
    db.add(destino)
    olt = _eq(db, maquina, "OLT", olt_status=OLT)
    nvr = _eq(db, _outra_maquina(db, maquina, cliente), "NVR", last_recording_status=CAMERAS)
    so_dela = _nova(db, conta, cliente, "Só da OLT", [f"{olt.id}/onu:OLT-1|1/2/3"])
    mista = _nova(db, conta, cliente, "Mista", [f"{olt.id}/onu:OLT-1|1/2/3", f"{nvr.id}/camera:1"])
    vazia = _nova(db, conta, cliente, "Vazia", [])

    db.commit()
    customers.link_machine(destino.id, maquina.id, db, _ctx(conta))
    db.expire_all()
    dono = {s.id: s.customer_id for s in db.query(Secao)}
    assert dono == {so_dela.id: destino.id, mista.id: cliente.id, vazia.id: cliente.id}
    ctx = _ctx(conta)
    assert [s.nome for s in rotas.listar_secoes(destino.id, db, ctx)["secoes"]] == ["Só da OLT"]
    da_origem = {s.nome: s.objetos for s in rotas.listar_secoes(cliente.id, db, ctx)["secoes"]}
    assert da_origem == {"Mista": [f"{nvr.id}/camera:1"], "Vazia": []}

    customers.unlink_machine(destino.id, maquina.id, db, ctx)
    assert [s.nome for s in rotas.listar_secoes(None, db, ctx)["secoes"]] == ["Só da OLT"]


def test_componente_uma_secao_conta_lista_e_link(db):
    conta, cliente, maquina = _maquina(db)
    olt = _eq(db, maquina, "OLT", olt_status=OLT)
    secao = _nova(db, conta, cliente, "Bloco A", [f"{olt.id}/onu:OLT-1|{p}" for p in ("1/2/3", "1/2/4", "9/9/9")])

    ctx = carregar_contexto(db, cliente, "7d")
    [dados] = construir_secao(ctx, ConfigSecao(secoes=[secao.id], mostrar="todos"))["secoes"]
    assert (dados["secao"], dados["total"], dados["ok"], dados["critico"], dados["sem_dados"]) == ("Bloco A", 3, 1, 1, 1)
    assert [o["nome"] for o in dados["objetos"]] == ["AP 102", "AP 101", "9/9/9"]  # problemas primeiro
    assert [(e["estado"], e["total"]) for e in dados["por_estado"]] == [("Offline", 1), ("Online", 1), ("Sem dados", 1)]
    assert (dados["fora_do_ar"], dados["ocultos"], dados["cliente"]) == (1, 0, None)
    assert dados["origens"] == [{"equipamento": "OLT 1", "maquina": "PC"}]

    # Padrão (desde 22/12/2026): a lista só com problema/atenção; a contagem no topo continua de todos
    [so] = construir_secao(ctx, ConfigSecao(secoes=[secao.id]))["secoes"]
    assert [o["nome"] for o in so["objetos"]] == ["AP 102"]
    assert (so["total"], so["ok"], so["so_problemas"], so["ocultos"]) == (3, 1, True, 2)
    assert dados["objetos"][0]["link"]["equipamento_id"] == str(olt.id)

    publico = carregar_contexto(db, cliente, "7d", publico=True)
    [do_link] = construir_secao(publico, ConfigSecao(secoes=[secao.id]))["secoes"]
    assert all("link" not in o for o in do_link["objetos"])

    # seção de outro Cliente não aparece, nem escolhida nem com "todas"
    _, outro_cliente, _ = _maquina(db, "Dois")
    de_outro = carregar_contexto(db, outro_cliente, "7d")
    assert construir_secao(de_outro, ConfigSecao(secoes=[secao.id])) == {"nao_encontrada": True}
    assert construir_secao(de_outro, ConfigSecao()) == {"vazia": True}

    opcoes = listar_opcoes(db, cliente)
    assert [(s["nome"], s["cliente"], s["total"]) for s in opcoes["secoes"]] == [("Bloco A", "Cliente", 3)]

    # equipamento desativado some da seção
    olt.active = False
    db.commit()
    assert construir_secao(carregar_contexto(db, cliente, "7d"), ConfigSecao()) == {"vazia": True}


def test_componente_sem_escolher_mostra_todas_as_secoes(db):
    """Nenhuma seção marcada = todas do escopo, de todos os Clientes na Visão Geral (28/12/2026)."""
    conta, cliente, maquina = _maquina(db)
    olt = _eq(db, maquina, "OLT", olt_status=OLT)
    nvr = _eq(db, maquina, "NVR", last_recording_status=CAMERAS)
    segundo = Customer(id=uuid4(), name="Antes", conta_id=conta.id)
    olt2 = _eq(db, _outra_maquina(db, maquina, segundo), "OLT", olt_status=OLT)
    a = _nova(db, conta, cliente, "Bloco A", [f"{olt.id}/onu:OLT-1|1/2/4", f"{nvr.id}/camera:2"])
    _nova(db, conta, cliente, "Bloco B", [f"{nvr.id}/camera:1"])
    _nova(db, conta, segundo, "Bloco A", [f"{olt2.id}/onu:OLT-1|1/2/3"])
    ctx = _ctx(conta)

    todas = construir_secao(carregar_contexto_visao_geral(db, ctx, "7d"), ConfigSecao())["secoes"]
    assert [(s["cliente"], s["secao"], s["total"]) for s in todas] == [
        ("Antes", "Bloco A", 1), ("Cliente", "Bloco A", 2), ("Cliente", "Bloco B", 1)]
    assert [o["equipamento"] for o in todas[1]["objetos"]] == ["OLT 1", "NVR 1"]
    assert [o["equipamento"] for o in todas[1]["origens"]] == ["OLT 1", "NVR 1"]
    assert [s["fora_do_ar"] for s in todas] == [0, None, None]  # só na seção que é toda de ONUs

    do_cliente = construir_secao(carregar_contexto(db, cliente, "7d"), ConfigSecao())["secoes"]
    assert [s["secao"] for s in do_cliente] == ["Bloco A", "Bloco B"]
    uma = construir_secao(carregar_contexto_visao_geral(db, ctx, "7d"), ConfigSecao(secoes=[a.id]))["secoes"]
    assert [(s["cliente"], s["secao"]) for s in uma] == [("Cliente", "Bloco A")]


def test_config_antiga_de_uma_secao_continua_valendo():
    ident = uuid4()
    assert ConfigSecao.model_validate({"secao": str(ident), "mostrar": "todos"}).secoes == [ident]
    assert ConfigSecao.model_validate({"secao": None}).model_dump(mode="json") == {"secoes": [], "mostrar": "problemas"}


def test_migracao_passa_as_secoes_do_equipamento_para_o_cliente_uma_vez(monkeypatch):
    import main
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    fabrica = sessionmaker(bind=engine)
    monkeypatch.setattr(main, "SessionLocal", fabrica)
    with fabrica() as s:
        conta, cliente, maquina = _maquina(s)
        olt = _eq(s, maquina, "OLT", olt_status=OLT)
        solta = _eq(s, _outra_maquina(s, maquina, None), "NVR", last_recording_status=CAMERAS)
        antiga = SecaoEquipamento(id=uuid4(), nvr_id=olt.id, nome="Bloco A", objetos=["onu:OLT-1|1/2/3"], ordem=2)
        s.add_all([antiga, SecaoEquipamento(id=uuid4(), nvr_id=solta.id, nome="Avulsa", objetos=["camera:1"])])
        s.commit()
        esperado = {(antiga.id, "Bloco A", conta.id, cliente.id, f"{olt.id}/onu:OLT-1|1/2/3", 2)}
        antiga_id = antiga.id
    main._migrar_secoes_para_clientes()
    with fabrica() as s:
        novas = s.query(Secao).all()
        assert {(n.id, n.nome, n.conta_id, n.customer_id, n.objetos[0], n.ordem) for n in novas
                if n.nome == "Bloco A"} == esperado
        assert [n.customer_id for n in novas if n.nome == "Avulsa"] == [None]
        s.delete(s.get(Secao, antiga_id))
        s.commit()
    main._migrar_secoes_para_clientes()  # a apagada não volta
    with fabrica() as s:
        assert [n.nome for n in s.query(Secao)] == ["Avulsa"]


def test_secoes_tem_grupo_proprio_que_nasce_bloqueado():
    """O admin da conta só mexe nas seções se o super admin liberar o grupo "secoes" (22/12/2026)."""
    import main
    from fastapi.routing import APIRoute
    from services.permissoes import GRUPOS_BLOQUEADOS_DE_INICIO
    assert "secoes" in GRUPOS_BLOQUEADOS_DE_INICIO
    grupos = {}
    for rota in main.app.routes:
        if isinstance(rota, APIRoute) and rota.path.startswith("/api/v1/secoes"):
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


def test_onu_da_secao_mostra_o_sinal_medido_na_onu(db):
    conta, cliente, maquina = _maquina(db)
    olt = _eq(db, maquina, "OLT", olt_status={"olts": [{"nome": "OLT-1", "onus": [
        {"slot": 1, "pon": 1, "onu": 1, "nome": "A", "estado": "ONLINE", "sinal_olt_dbm": -29, "sinal_onu_dbm": -26.1},
        {"slot": 1, "pon": 1, "onu": 2, "nome": "B", "estado": "ONLINE", "sinal_olt_dbm": -28.2},
    ]}]})
    _nova(db, conta, cliente, "Bloco", [f"{olt.id}/onu:OLT-1|1/1/{n}" for n in (1, 2)])
    [dados] = construir_secao(carregar_contexto(db, cliente, "7d"), ConfigSecao())["secoes"]
    assert {o["nome"]: (o["estado"], o["detalhe"]) for o in dados["objetos"]} == {
        "A": ("Sinal em atenção", "1/1/1 · -26.1 dBm"), "B": ("Sinal crítico", "1/1/2 · -28.2 dBm (na OLT)")}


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
    _nova(db, conta, cliente, "Bloco", [f"{olt.id}/onu:OLT-1|1/1/{n}" for n in range(1, 6)])
    [dados] = construir_secao(carregar_contexto(db, cliente, "7d"), ConfigSecao())["secoes"]
    assert [(o["nome"], o["estado"], o["destaque"]) for o in dados["objetos"]] == [
        ("B fora", "Offline", None), ("C energia", "Sem energia", None), ("A sinal", "Sinal crítico", "sinal"),
        ("D atencao", "Sinal em atenção", None)]
    assert dados["fora_do_ar"] == 2
    assert [e["estado"] for e in dados["por_estado"]] == [
        "Offline", "Sem energia", "Sinal crítico", "Sinal em atenção", "Online"]
