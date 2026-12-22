"""Visão Geral personalizável: layout padrão, blocos exclusivos dela e escopo por conta e por máquina."""
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from auth import Contexto
from database import Base
from models import Conta, Customer, Machine
from routers import visao_geral as rotas
from services.dashboards.dados import listar_opcoes_visao_geral, montar_dados_visao_geral
from services.dashboards.esquemas import SalvarLayoutEntrada
from services.dashboards.layout import DashboardLayout, catalogo, layout_padrao_visao_geral, validar_referencias


@pytest.fixture()
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    sessao = sessionmaker(bind=engine)()
    yield sessao
    sessao.close()


def _conta(db, nome, maquinas):
    conta = Conta(id=uuid4(), nome=nome, tipo="CLIENTE_FINAL")
    db.add(conta)
    criadas = []
    for cliente_nome, maquina_nome in maquinas:
        cliente = Customer(id=uuid4(), name=cliente_nome, conta_id=conta.id)
        maquina = Machine(id=uuid4(), name=maquina_nome, customer=cliente, conta_id=conta.id,
                          api_key_hash=str(uuid4()), api_key_prefix="x", active=True)
        db.add_all([cliente, maquina])
        criadas.append(maquina)
    db.commit()
    return conta, criadas


def _ctx(conta, **extra):
    base = dict(usuario_id=None, nome="a", email=None, papel="ADMIN", conta_id=conta.id, conta=None,
                somente_leitura=False)
    base.update(extra)
    return Contexto(**base)


def _layout(**widget):
    return DashboardLayout.model_validate({"widgets": [{"id": "s", "tipo": "status_backups", "config": {}, **widget}]})


def _nomes(dados):
    return [m["nome"] for m in dados["widgets"]["s"]["dados"]["maquinas"]]


def test_soma_os_clientes_so_da_conta_e_filtra(db):
    conta, (a, b) = _conta(db, "Um", [("Alfa", "PC"), ("Beta", "PC")])
    _conta(db, "Dois", [("Outro", "PC")])
    assert _nomes(montar_dados_visao_geral(db, _ctx(conta), _layout())) == ["Alfa · PC", "Beta · PC"]
    assert _nomes(montar_dados_visao_geral(db, _ctx(conta), _layout(clientes=[str(b.customer_id)]))) == ["Beta · PC"]
    restrito = _ctx(conta, papel="LEITURA", maquinas_permitidas=frozenset([a.id]))
    assert _nomes(montar_dados_visao_geral(db, restrito, _layout())) == ["Alfa · PC"]
    assert [c["nome"] for c in listar_opcoes_visao_geral(db, restrito)["clientes"]] == ["Alfa"]
    # o prefixo no nome é só de exibição
    db.commit()
    db.expire_all()
    assert db.get(Machine, a.id).name == "PC"


def test_cada_conta_salva_a_sua_com_versao(db):
    conta, _ = _conta(db, "Um", [])
    outra, _ = _conta(db, "Dois", [])
    salvo = rotas.save_visao_geral_dashboard(SalvarLayoutEntrada(layout=_layout(), version=1), db, _ctx(conta))
    assert salvo.version == 2
    resposta = SimpleNamespace(headers={})
    assert rotas.get_visao_geral_dashboard(resposta, db, _ctx(conta)).salvo is True
    assert rotas.get_visao_geral_dashboard(resposta, db, _ctx(outra)).salvo is False
    with pytest.raises(HTTPException) as erro:
        rotas.save_visao_geral_dashboard(SalvarLayoutEntrada(layout=_layout(), version=1), db, _ctx(conta))
    assert erro.value.status_code == 409


def test_blocos_da_visao_geral_nao_entram_no_dashboard_do_cliente(db):
    assert not any(c["tipo"].startswith("visao_") for c in catalogo())
    with pytest.raises(HTTPException) as erro:
        validar_referencias(db, uuid4(), layout_padrao_visao_geral())
    assert erro.value.status_code == 422


def _caixas(layout):
    return [w.config["maquina"] for w in layout.widgets if w.tipo == "visao_maquina"]


def test_cada_maquina_vira_um_box_e_a_tirada_nao_volta(db):
    conta, (a, b) = _conta(db, "Um", [("Alfa", "PC"), ("Beta", "PC")])
    _conta(db, "Dois", [("Outro", "PC")])
    resposta = SimpleNamespace(headers={})
    inicial = rotas.get_visao_geral_dashboard(resposta, db, _ctx(conta)).layout
    assert _caixas(inicial) == [str(a.id), str(b.id)]  # por Cliente e máquina
    caixas = [(w.x, w.y) for w in inicial.widgets if w.tipo == "visao_maquina"]
    assert caixas[0][1] == caixas[1][1] and caixas[0][0] != caixas[1][0]  # lado a lado
    # tira a máquina a e salva: ela não volta, e uma máquina nova aparece sozinha
    sem_a = inicial.model_dump(mode="json")
    sem_a["widgets"] = [w for w in sem_a["widgets"] if w["config"].get("maquina") != str(a.id)]
    sem_a["maquinas_ocultas"] = [str(a.id)]
    rotas.save_visao_geral_dashboard(SalvarLayoutEntrada(layout=sem_a, version=1), db, _ctx(conta))
    nova = Machine(id=uuid4(), name="Nova", customer_id=b.customer_id, conta_id=conta.id,
                   api_key_hash=str(uuid4()), api_key_prefix="x", active=True)
    db.add(nova)
    db.commit()
    assert sorted(_caixas(rotas.get_visao_geral_dashboard(resposta, db, _ctx(conta)).layout)) == sorted([str(b.id), str(nova.id)])
    restrito = _ctx(conta, papel="LEITURA", maquinas_permitidas=frozenset([nova.id]))
    assert _caixas(rotas.get_visao_geral_dashboard(resposta, db, restrito).layout) == [str(nova.id)]


def test_boxes_nao_contam_no_limite_de_componentes():
    caixas = [{"id": f"m{i}", "tipo": "visao_maquina", "x": 0, "y": i * 14, "largura": 6, "altura": 14,
               "config": {"maquina": str(uuid4())}} for i in range(60)]
    assert len(DashboardLayout.model_validate({"widgets": caixas}).widgets) == 60
    textos = [{"id": f"t{i}", "tipo": "texto", "config": {}} for i in range(41)]
    with pytest.raises(ValueError):
        DashboardLayout.model_validate({"widgets": textos})


def test_arranjo_das_maquinas_e_salvo_e_sobrevive_ao_completar(db):
    conta, _ = _conta(db, "Um", [("Alfa", "PC")])
    resposta = SimpleNamespace(headers={})
    assert rotas.get_visao_geral_dashboard(resposta, db, _ctx(conta)).layout.arranjo.ordem == "manual"
    dados = _layout().model_dump(mode="json")
    dados["arranjo"] = {"ordem": "gravidade", "so_problemas": True}
    rotas.save_visao_geral_dashboard(SalvarLayoutEntrada(layout=dados, version=1), db, _ctx(conta))
    arranjo = rotas.get_visao_geral_dashboard(resposta, db, _ctx(conta)).layout.arranjo
    assert (arranjo.ordem, arranjo.so_problemas) == ("gravidade", True)


def test_arranjo_recusa_ordem_desconhecida():
    with pytest.raises(ValueError):
        DashboardLayout.model_validate({"widgets": [], "arranjo": {"ordem": "aleatoria"}})


def test_maquina_nova_herda_tamanho_e_estilo_do_modelo(db):
    conta, (a,) = _conta(db, "Um", [("Alfa", "PC")])
    resposta = SimpleNamespace(headers={})
    inicial = rotas.get_visao_geral_dashboard(resposta, db, _ctx(conta)).layout.model_dump(mode="json")
    for w in inicial["widgets"]:
        if w["tipo"] == "visao_maquina":
            w.update(x=0, largura=24, altura=3, config={**w["config"], "estilo": "linha"})
    inicial["arranjo"] = {"ordem": "cliente", "so_problemas": False, "agrupar": "abas_cliente"}
    rotas.save_visao_geral_dashboard(SalvarLayoutEntrada(layout=inicial, version=1), db, _ctx(conta))
    nova = Machine(id=uuid4(), name="Nova", customer_id=a.customer_id, conta_id=conta.id,
                   api_key_hash=str(uuid4()), api_key_prefix="x", active=True)
    db.add(nova)
    db.commit()
    layout = rotas.get_visao_geral_dashboard(resposta, db, _ctx(conta)).layout
    box = next(w for w in layout.widgets if w.config.get("maquina") == str(nova.id))
    assert (box.largura, box.altura, box.config.get("estilo")) == (24, 3, "linha")
    assert layout.arranjo.agrupar == "abas_cliente"


def test_estilo_de_box_desconhecido_e_bloco_de_notificacoes():
    maquina = str(uuid4())
    with pytest.raises(ValueError):
        DashboardLayout.model_validate({"widgets": [
            {"id": "m", "tipo": "visao_maquina", "config": {"maquina": maquina, "estilo": "gigante"}}]})
    layout = DashboardLayout.model_validate({"widgets": [{"id": "n", "tipo": "visao_notificacoes", "config": {}}]})
    assert layout.widgets[0].tipo == "visao_notificacoes"
    assert not any(c["tipo"] == "visao_notificacoes" for c in catalogo())


def _ids(layout):
    return [w.id for w in layout.widgets if w.tipo != "visao_maquina"]


def test_super_admin_monta_o_padrao_da_conta_e_o_usuario_novo_abre_ele(db):
    conta, _ = _conta(db, "Cliente novo", [("Alfa", "PC")])
    outra, _ = _conta(db, "Outra", [])
    resposta = SimpleNamespace(headers={})
    sa = _ctx(conta, papel="SUPER_ADMIN", usuario_id=uuid4())
    assert rotas.get_visao_geral_dashboard(resposta, db, sa).editando_padrao_da_conta is True

    salvo = rotas.save_visao_geral_dashboard(SalvarLayoutEntrada(layout=_layout(), version=1), db, sa)
    assert salvo.version == 2

    usuario = _ctx(conta, usuario_id=uuid4())
    vista = rotas.get_visao_geral_dashboard(resposta, db, usuario)
    assert _ids(vista.layout) == ["s"]
    assert (vista.salvo, vista.padrao_da_conta, vista.editando_padrao_da_conta) == (True, True, False)
    assert vista.version == 1  # a versão é da linha dele, que ainda não existe
    assert "s" in rotas.get_visao_geral_data(resposta, db, usuario)["widgets"]
    # outra conta não vê o padrão desta
    assert rotas.get_visao_geral_dashboard(resposta, db, _ctx(outra, usuario_id=uuid4())).padrao_da_conta is False

    # o usuário salva a dele (a partir da 1) sem mexer no padrão da conta
    sua = DashboardLayout.model_validate({"widgets": [{"id": "t", "tipo": "status_backups", "config": {}}]})
    rotas.save_visao_geral_dashboard(SalvarLayoutEntrada(layout=sua, version=1), db, usuario)
    assert _ids(rotas.get_visao_geral_dashboard(resposta, db, usuario).layout) == ["t"]
    assert _ids(rotas.get_visao_geral_dashboard(resposta, db, sa).layout) == ["s"]

    # restaurar volta ao padrão da conta; o do super admin volta ao padrão geral
    assert _ids(rotas.restore_visao_geral_default(db, usuario).layout) == ["s"]
    assert _ids(rotas.restore_visao_geral_default(db, sa).layout) == _ids(layout_padrao_visao_geral())


def test_super_admin_na_conta_da_plataforma_salva_a_propria(db):
    from models import Setting
    from services.contas import SETTING_CONTA_PLATAFORMA
    plataforma, _ = _conta(db, "Plataforma", [])
    db.add(Setting(key=SETTING_CONTA_PLATAFORMA, value=str(plataforma.id)))
    db.commit()
    sa = _ctx(plataforma, papel="SUPER_ADMIN", usuario_id=uuid4())
    resposta = SimpleNamespace(headers={})
    assert rotas.get_visao_geral_dashboard(resposta, db, sa).editando_padrao_da_conta is False
    rotas.save_visao_geral_dashboard(SalvarLayoutEntrada(layout=_layout(), version=1), db, sa)
    assert rotas.get_visao_geral_dashboard(resposta, db, _ctx(plataforma, usuario_id=uuid4())).padrao_da_conta is False


def test_super_admin_aplica_o_padrao_aos_usuarios_escolhidos(db):
    from models import Usuario
    conta, _ = _conta(db, "Cliente", [("Alfa", "PC")])
    outra, _ = _conta(db, "Outra", [])
    u1, u2, u3 = (Usuario(id=uuid4(), conta_id=c.id, nome=n, email=f"{n}@x", senha_hash="", papel="ADMIN", ativo=True)
                  for n, c in (("Ana", conta), ("Bia", conta), ("Caio", outra)))
    db.add_all([u1, u2, u3])
    db.commit()
    resposta = SimpleNamespace(headers={})
    sa = _ctx(conta, papel="SUPER_ADMIN", usuario_id=uuid4())

    # sem padrão salvo, não aplica
    with pytest.raises(HTTPException) as e:
        rotas.aplicar_padrao_visao_geral(rotas.AplicarPadraoEntrada(usuarios=[u1.id]), db, sa)
    assert e.value.status_code == 409

    rotas.save_visao_geral_dashboard(SalvarLayoutEntrada(layout=_layout(), version=1), db, sa)
    sua = DashboardLayout.model_validate({"widgets": [{"id": "t", "tipo": "status_backups", "config": {}}]})
    for u in (u1, u2):
        rotas.save_visao_geral_dashboard(SalvarLayoutEntrada(layout=sua, version=1), db,
                                         _ctx(conta, usuario_id=u.id))
    lista = rotas.listar_usuarios_visao_geral(db, sa)
    assert [(u.nome, u.personalizada) for u in lista] == [("Ana", True), ("Bia", True)]  # Caio é de outra conta

    # aplica só à Ana (o Caio, de outra conta, é ignorado)
    assert rotas.aplicar_padrao_visao_geral(rotas.AplicarPadraoEntrada(usuarios=[u1.id, u3.id]), db, sa).aplicados == 1
    ana = rotas.get_visao_geral_dashboard(resposta, db, _ctx(conta, usuario_id=u1.id))
    assert (_ids(ana.layout), ana.padrao_da_conta) == (["s"], True)
    assert _ids(rotas.get_visao_geral_dashboard(resposta, db, _ctx(conta, usuario_id=u2.id)).layout) == ["t"]
    assert [(u.nome, u.personalizada) for u in rotas.listar_usuarios_visao_geral(db, sa)] == [("Ana", False), ("Bia", True)]

    # fora de uma conta de cliente (ex.: super admin sem conta escolhida) recusa
    with pytest.raises(HTTPException) as e:
        rotas.listar_usuarios_visao_geral(db, _ctx(conta, papel="SUPER_ADMIN", conta_id=None))
    assert e.value.status_code == 400
