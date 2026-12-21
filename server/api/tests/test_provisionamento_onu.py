"""Provisionamento de ONU numa OLT FiberHome (services/provisionamento_onu.py, rota provisionar_onu = ferramenta do
MCP): validação, comandos das duas famílias de CLI, conferência na última leitura, entrega no ping só ao agente que
declara "provisionar_onu", resultado com a senha PPPoE mascarada e registro na Auditoria."""
import asyncio
import uuid
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from schemas import ProvisionarOnuRequest, ProvisionarOnuResultado, RenomearOnuRequest
from services import provisionamento_onu as po

SENHA_PPPOE = "Pp-s3cr3t"


def _pedido(**extra):
    base = dict(slot=2, pon=1, serial="fhtt-0000abcd", tipo_onu="HG6145E", modo="SO_AUTORIZAR")
    base.update(extra)
    return ProvisionarOnuRequest(**base)


def _olt(olts="OLT Centro=10.0.0.1", onus=None, erro=None, tipo="OLT", **cfg):
    config = {"fabricante_olt": "unm2000", "olts": olts, "telnet_usuario": "GEPON", "telnet_senha": "tel",
              "telnet_enable": "en", **cfg}
    status = {"olts": [{"ip": "10.0.0.1", "erro": erro, "onus": onus if onus is not None else [
        {"indice": "2/1/1", "slot": 2, "pon": 1, "onu": 1, "serial": "FHTTc093e037"},
        {"indice": "2/1/2", "slot": 2, "pon": 1, "onu": 2, "serial": "FHTTc093e009"},
    ]}]}
    return SimpleNamespace(id=uuid.uuid4(), name="UNM", tipo=tipo, config_extra=config, olt_status=status)


# ─── validação ───────────────────────────────────────────────────────────

def test_serial_normalizado_e_invalido():
    assert po.normalizar_serial("fhtt-0000abcd") == "FHTT0000ABCD"
    assert po.normalizar_serial("AA:BB:CC:00:11:22") == "AABBCC001122"
    for ruim in ("FHTT0000ABCZ", "12345", "FHTT 0000 ABCD X"):
        with pytest.raises(ValueError):
            po.normalizar_serial(ruim)


def test_serial_da_cli_classica_em_minusculas():
    # AN5516 real (Surfland): "FHTT969EBFE8" -> "[Error -598]: Invalid Physical ID."; a OLT lista "FHTT969ebfe8"
    assert po.serial_cli_classico("FHTT969EBFE8") == "FHTT969ebfe8"
    assert po.serial_cli_classico("AABBCC001122") == "AABBCC001122"


@pytest.mark.parametrize("extra,trecho", [
    (dict(modo="PPPOE", vlan=100, pppoe_usuario="cliente"), "pppoe_senha"),
    (dict(modo="PPPOE", vlan=100, pppoe_usuario="cli ente", pppoe_senha="x"), "pppoe_usuario inválido"),
    (dict(modo="PPPOE", vlan=100, pppoe_usuario="cliente", pppoe_senha="a?b"), "pppoe_senha inválido"),
    (dict(modo="DHCP"), "vlan"),
    (dict(modo="DHCP", vlan=10, pppoe_usuario="x"), "só valem no modo PPPOE"),
    (dict(tipo_onu="HG 6145"), "tipo_onu inválido"),
])
def test_validacao_recusa(extra, trecho):
    with pytest.raises(HTTPException) as e:
        po.validar(_pedido(**extra))
    assert e.value.status_code == 400 and trecho in e.value.detail


def test_esquema_limita_numeros_e_portas():
    with pytest.raises(ValidationError):
        _pedido(onu=129)
    with pytest.raises(ValidationError):
        _pedido(vlan=5000, modo="DHCP")
    with pytest.raises(ValidationError):
        _pedido(modo="DHCP", vlan=10, portas_wan=["fe1", "lan9"])


# ─── comandos ────────────────────────────────────────────────────────────

def _dados(**extra):
    d = po.validar(_pedido(**extra))
    d["onu"] = d["onu"] or 5
    return d


def test_comandos_pppoe_das_duas_familias():
    cmds = po.montar_comandos(_dados(modo="PPPOE", vlan=100, cos=1, pppoe_usuario="cliente@isp",
                                     pppoe_senha=SENHA_PPPOE, portas_wan=["fe1", "ssid1"]))
    classico = [c for c, _ in cmds["classico"]]
    assert classico[0] == ("set whitelist phy_addr address FHTT0000abcd password null action add slot 2 pon 1 onu 5 "
                           "type HG6145E")
    assert classico[1] == ("set wancfg slot 2 1 5 index 1 mode internet type route 100 1 nat enable qos disable dsp "
                           f"pppoe proxy disable cliente@isp {SENHA_PPPOE} null auto active enable")
    assert classico[2] == "set wanbind slot 2 1 5 index 1 entries 2 fe1 ssid1"
    assert classico[-3:] == ["cd ..", "save", "cd onu"]
    config = [c for c, _ in cmds["config"]]
    assert config == [
        "whitelist add phy-id FHTT0000ABCD type HG6145E slot 2 pon 1 onuid 5",
        "interface pon 1/2/1",
        "onu wan-cfg 5 index 1 mode internet type route 100 1 nat enable qos disable dsp pppoe proxy disable "
        f"cliente@isp {SENHA_PPPOE} null auto active enable entries 2 fe1 ssid1",
        "exit",
        "save",
    ]
    assert dict(cmds["config"])["save"] == po.LIMITE_SALVAR_S


def test_comandos_bridge_dhcp_e_so_autorizar():
    bridge = po.montar_comandos(_dados(modo="BRIDGE", vlan=300, porta_lan=2, salvar=False))
    assert [c for c, _ in bridge["config"]] == [
        "whitelist add phy-id FHTT0000ABCD type HG6145E slot 2 pon 1 onuid 5", "interface pon 1/2/1",
        "onu port vlan 5 eth 2 service count 1", "onu port vlan 5 eth 2 service 1 tag priority 0 tpid 33024 vid 300",
        "exit"]
    assert "set epon slot 2 pon 1 onu 5 port 2 service 1 vlan_mode tag 0 33024 300" in [c for c, _ in bridge["classico"]]
    dhcp = po.montar_comandos(_dados(modo="DHCP", vlan=10))
    assert any(c.endswith("dsp dhcp active enable entries 5 fe1 fe2 fe3 fe4 ssid1") for c, _ in dhcp["config"])
    so = po.montar_comandos(_dados(salvar=False))
    assert len(so["classico"]) == 1 and len(so["config"]) == 1


# ─── última leitura e tarefa ─────────────────────────────────────────────

def test_escolhe_o_numero_livre_e_recusa_repetidos():
    tarefa, dados = po.montar_tarefa(_olt(), _pedido())
    assert dados["onu"] == 3 and tarefa["indice"] == "2/1/3"
    assert tarefa["olt_ip"] == "10.0.0.1" and tarefa["usuario"] == "GEPON" and tarefa["enable"] == "en"
    with pytest.raises(HTTPException) as e:
        po.montar_tarefa(_olt(), _pedido(onu=2))
    assert e.value.status_code == 409 and "ocupado" in e.value.detail
    with pytest.raises(HTTPException) as e:
        po.montar_tarefa(_olt(), _pedido(serial="FHTTC093E009", pon=5))
    assert e.value.status_code == 409 and "2/1/2" in e.value.detail


def test_sem_leitura_exige_o_numero():
    with pytest.raises(HTTPException) as e:
        po.montar_tarefa(_olt(erro="timeout"), _pedido())
    assert e.value.status_code == 400
    _, dados = po.montar_tarefa(_olt(erro="timeout"), _pedido(onu=7))
    assert dados["onu"] == 7


def test_escolha_da_olt_e_equipamento_errado():
    duas = "A=10.0.0.1\nB=10.0.0.2"
    with pytest.raises(HTTPException) as e:
        po.montar_tarefa(_olt(olts=duas), _pedido())
    assert "olt_ip" in e.value.detail
    with pytest.raises(HTTPException) as e:
        po.montar_tarefa(_olt(olts=duas), _pedido(olt_ip="10.9.9.9"))
    assert e.value.status_code == 404
    tarefa, _ = po.montar_tarefa(_olt(olts=duas), _pedido(olt_ip="10.0.0.2", onu=1))
    assert tarefa["olt"] == "B"
    with pytest.raises(HTTPException):
        po.montar_tarefa(_olt(tipo="NVR"), _pedido())
    with pytest.raises(HTTPException):
        po.montar_tarefa(_olt(fabricante_olt="huawei"), _pedido())


def test_senha_pppoe_so_na_tarefa_e_fora_do_resumo():
    tarefa, dados = po.montar_tarefa(_olt(), _pedido(modo="PPPOE", vlan=100, pppoe_usuario="cli",
                                                     pppoe_senha=SENHA_PPPOE))
    assert tarefa["mascarar"] == [SENHA_PPPOE]
    assert SENHA_PPPOE not in po.resumo(dados)
    assert po.mascarar(f"x {SENHA_PPPOE} y", tarefa["mascarar"]) == "x **** y"


# ─── rota, ping e resultado ──────────────────────────────────────────────

@pytest.fixture()
def rota(monkeypatch):
    from routers import equipamentos
    registros = []
    olt = _olt()
    maquina = SimpleNamespace(id=uuid.uuid4())
    monkeypatch.setattr(equipamentos, "_obter_equipamento", lambda db, ctx, mid, eid, detail=None: (maquina, olt))
    monkeypatch.setattr(equipamentos, "check_machine_online", lambda m: True)
    monkeypatch.setattr(equipamentos, "_registrar_pedido_onu", lambda *a: registros.append(a))
    monkeypatch.setattr(equipamentos.aviso_ping, "acordar", lambda mid: None)
    return equipamentos, registros


def _ctx():
    return SimpleNamespace(feito_por="admin@teste.com (IA via MCP)", somente_leitura=False)


def test_rota_entrega_ao_agente_e_mascara_o_resultado(rota):
    from routers.agent import pending_onu_tasks
    equipamentos, registros = rota
    mid = uuid.uuid4()
    pedido = _pedido(modo="PPPOE", vlan=100, pppoe_usuario="cli", pppoe_senha=SENHA_PPPOE)

    async def cenario():
        tarefa = asyncio.create_task(equipamentos.provisionar_onu(
            machine_id=mid, id=uuid.uuid4(), body=pedido, db=SimpleNamespace(close=lambda: None), ctx=_ctx()))
        for _ in range(500):
            if str(mid) in pending_onu_tasks:
                break
            await asyncio.sleep(0.01)
        entry = pending_onu_tasks[str(mid)]
        assert entry["usuario"] == "admin@teste.com (IA via MCP)"
        assert entry["task"]["comandos"]["config"][0][0].startswith("whitelist add phy-id FHTT0000ABCD")
        entry["result"] = ProvisionarOnuResultado(sucesso=True, mensagem=f"ok {SENHA_PPPOE}", familia="config",
                                                  saida=[{"comando": f"onu wan-cfg ... {SENHA_PPPOE}", "resposta": "",
                                                          "ok": True}])
        entry["event"].set()
        return await tarefa

    resp = asyncio.run(cenario())
    assert resp.sucesso and resp.indice == "2/1/3" and resp.modo == "PPPOE"
    assert SENHA_PPPOE not in resp.model_dump_json()
    assert str(mid) not in pending_onu_tasks
    assert registros and "admin@teste.com (IA via MCP)" in registros[0]
    assert all(SENHA_PPPOE not in str(r) for r in registros)


def test_rota_recusa_maquina_offline(rota, monkeypatch):
    equipamentos, _ = rota
    monkeypatch.setattr(equipamentos, "check_machine_online", lambda m: False)
    with pytest.raises(HTTPException) as e:
        asyncio.run(equipamentos.provisionar_onu(machine_id=uuid.uuid4(), id=uuid.uuid4(), body=_pedido(onu=9),
                                                 db=SimpleNamespace(close=lambda: None), ctx=_ctx()))
    assert e.value.status_code == 409


def test_ping_so_entrega_a_quem_declara_o_recurso(monkeypatch):
    from routers import agent
    monkeypatch.setattr(agent, "_read_request_flags", lambda mid: (False, False))
    for recursos, entregue in ((frozenset({"provisionar_onu"}), True), (frozenset(), False)):
        mid = str(uuid.uuid4())
        entry = {"task": {"indice": "1/1/1"}, "event": asyncio.Event(), "result": None, "sent": False}
        agent.pending_onu_tasks[mid] = entry
        agent.recursos_do_agente[mid] = recursos
        try:
            resp = asyncio.run(agent._pedido_pendente(mid, mid, False, False, False, False, False))
            if entregue:
                assert resp.onu_task == {"indice": "1/1/1"}
            else:
                assert entry["event"].is_set() and "1.2.2" in entry["result"].mensagem
        finally:
            agent.pending_onu_tasks.pop(mid, None)
            agent.recursos_do_agente.pop(mid, None)


def test_resultado_do_agente_vai_para_a_auditoria(monkeypatch):
    from routers import agent
    gravados = []
    monkeypatch.setattr(agent, "_registrar_resultado_onu", lambda mid, pedido, r: gravados.append((pedido, r)))
    maquina = SimpleNamespace(id=uuid.uuid4())
    entry = {"task": {"mascarar": [SENHA_PPPOE]}, "event": asyncio.Event(), "result": None, "sent": True,
             "usuario": "a@b.com", "resumo": "ONU X"}
    agent.pending_onu_tasks[str(maquina.id)] = entry
    try:
        asyncio.run(agent.receive_provisionamento_onu_resultado(ProvisionarOnuResultado(sucesso=False), machine=maquina))
    finally:
        agent.pending_onu_tasks.pop(str(maquina.id), None)
    assert entry["event"].is_set() and gravados and gravados[0][0]["usuario"] == "a@b.com"


def test_ferramenta_no_catalogo_do_mcp():
    import main
    from mcp_server.ferramentas import montar_catalogo
    f = next(f for f in montar_catalogo(main.app) if f.nome == "provisionar_onu")
    assert f.metodo == "POST" and not f.leitura and not f.so_super
    assert {"serial", "tipo_onu", "modo", "pppoe_senha", "machine_id", "id"} <= set(f.esquema["properties"])
    assert {"slot", "pon", "serial", "tipo_onu", "modo"} <= set(f.esquema["required"])


# ─── nome da ONU (agente 1.2.4) ──────────────────────────────────────────

def test_nome_vai_na_tarefa_e_no_resumo():
    tarefa, dados = po.montar_tarefa(_olt(nomes_db_nome="integratecfgdb"), _pedido(nome="  BLOCO 07 -  AP 7201 "))
    assert tarefa["nome"] == "BLOCO 07 - AP 7201" and tarefa["serial"] == "FHTT0000ABCD"
    assert tarefa["banco_nomes"] == "integratecfgdb" and tarefa["reiniciar_unm2000"] is True
    assert 'nome "BLOCO 07 - AP 7201"' in po.resumo(dados)
    assert all("7201" not in c for c, _ in tarefa["comandos"]["classico"])  # o nome não vai à CLI
    sem_nome, _ = po.montar_tarefa(_olt(), _pedido())
    assert "nome" not in sem_nome


def test_nome_com_caractere_de_controle_e_recusado():
    with pytest.raises(HTTPException) as e:
        po.montar_tarefa(_olt(), _pedido(nome="AP\x007201"))
    assert e.value.status_code == 400


def test_renomear_acha_a_onu_na_ultima_leitura():
    tarefa, resumo = po.montar_tarefa_renomear(_olt(), RenomearOnuRequest(serial="fhttc093e009", nome="AP 1"))
    assert tarefa["acao"] == "RENOMEAR" and tarefa["indice"] == "2/1/2" and tarefa["serial"] == "FHTTC093E009"
    assert "senha" not in tarefa and "comandos" not in tarefa and tarefa["reiniciar_unm2000"] is True
    assert '"AP 1"' in resumo
    with pytest.raises(HTTPException) as e:
        po.montar_tarefa_renomear(_olt(), RenomearOnuRequest(serial="FHTT12345678", nome="AP 1"))
    assert e.value.status_code == 404


def test_ping_entrega_renomear_so_ao_agente_1_2_4(monkeypatch):
    from routers import agent
    monkeypatch.setattr(agent, "_read_request_flags", lambda mid: (False, False))
    for recursos, entregue in ((frozenset({"provisionar_onu", "renomear_onu"}), True),
                               (frozenset({"provisionar_onu"}), False)):
        mid = str(uuid.uuid4())
        entry = {"task": {"acao": "RENOMEAR", "indice": "1/1/1"}, "event": asyncio.Event(), "result": None,
                 "sent": False}
        agent.pending_onu_tasks[mid] = entry
        agent.recursos_do_agente[mid] = recursos
        try:
            resp = asyncio.run(agent._pedido_pendente(mid, mid, False, False, False, False, False))
            if entregue:
                assert resp.onu_task["acao"] == "RENOMEAR"
            else:
                assert entry["event"].is_set() and "1.2.4" in entry["result"].mensagem
        finally:
            agent.pending_onu_tasks.pop(mid, None)
            agent.recursos_do_agente.pop(mid, None)


def test_rota_renomear(rota):
    from routers.agent import pending_onu_tasks
    equipamentos, registros = rota
    mid = uuid.uuid4()

    async def cenario():
        tarefa = asyncio.create_task(equipamentos.renomear_onu(
            machine_id=mid, id=uuid.uuid4(), body=RenomearOnuRequest(serial="FHTTc093e037", nome="AP 9"),
            db=SimpleNamespace(close=lambda: None), ctx=_ctx()))
        for _ in range(500):
            if str(mid) in pending_onu_tasks:
                break
            await asyncio.sleep(0.01)
        entry = pending_onu_tasks[str(mid)]
        assert entry["task"]["acao"] == "RENOMEAR" and entry["titulo"] == "Renomeação da"
        entry["result"] = ProvisionarOnuResultado(sucesso=True, mensagem="ok")  # agente 1.2.4: sem o campo
        entry["event"].set()
        return await tarefa

    resp = asyncio.run(cenario())
    assert resp.sucesso and resp.nome_aplicado and resp.indice == "2/1/1" and resp.modo == "RENOMEAR"
    assert registros and "renomeação" in registros[0][2]


def test_provisionar_com_nome_avisa_agente_antigo(rota):
    from routers.agent import pending_onu_tasks
    equipamentos, _ = rota
    mid = uuid.uuid4()

    async def cenario():
        tarefa = asyncio.create_task(equipamentos.provisionar_onu(
            machine_id=mid, id=uuid.uuid4(), body=_pedido(nome="AP 3"), db=SimpleNamespace(close=lambda: None),
            ctx=_ctx()))
        for _ in range(500):
            if str(mid) in pending_onu_tasks:
                break
            await asyncio.sleep(0.01)
        entry = pending_onu_tasks[str(mid)]
        entry["result"] = ProvisionarOnuResultado(sucesso=True, mensagem="ONU provisionada.")
        entry["event"].set()
        return await tarefa

    resp = asyncio.run(cenario())
    assert resp.sucesso and "1.2.4" in resp.mensagem and resp.nome_aplicado is False


def test_provisionar_com_nome_no_agente_1_2_4_sem_o_campo(rota):
    """O agente 1.2.4 grava o nome mas não manda `nome_aplicado`: vale a mensagem dele, sem o aviso de agente antigo."""
    from routers.agent import pending_onu_tasks, recursos_do_agente
    equipamentos, _ = rota
    mid = uuid.uuid4()
    recursos_do_agente[str(mid)] = frozenset({"provisionar_onu", "renomear_onu"})

    async def cenario(mensagem):
        tarefa = asyncio.create_task(equipamentos.provisionar_onu(
            machine_id=mid, id=uuid.uuid4(), body=_pedido(nome="AP 3"), db=SimpleNamespace(close=lambda: None),
            ctx=_ctx()))
        for _ in range(500):
            if str(mid) in pending_onu_tasks:
                break
            await asyncio.sleep(0.01)
        entry = pending_onu_tasks[str(mid)]
        entry["result"] = ProvisionarOnuResultado(sucesso=True, mensagem=mensagem)
        entry["event"].set()
        return await tarefa

    try:
        ok = asyncio.run(cenario("ONU 2/1/3 provisionada. Nome: nome 'AP 3' gravado na UNM2000."))
        falhou = asyncio.run(cenario("ONU 2/1/3 provisionada. O nome NAO foi gravado: sem linha."))
    finally:
        recursos_do_agente.pop(str(mid), None)
    assert ok.nome_aplicado is True and "1.2.4" not in ok.mensagem
    assert falhou.nome_aplicado is False


def test_renomear_no_catalogo_do_mcp():
    import main
    from mcp_server.ferramentas import montar_catalogo
    f = next(f for f in montar_catalogo(main.app) if f.nome == "renomear_onu")
    assert f.metodo == "POST" and not f.leitura
    assert {"serial", "nome"} <= set(f.esquema["required"])


def test_reinicio_da_unm2000_so_para_agente_1_2_7_ou_mais():
    from services.provisionamento_onu import ajustar_reinicio
    for versao, esperado in (("1.2.7", True), ("1.3.0", True), ("1.2.6", False), ("1.2.5", False), (None, False),
                             ("x", False)):
        assert ajustar_reinicio({"reiniciar_unm2000": True}, versao)["reiniciar_unm2000"] is esperado, versao
    assert ajustar_reinicio({}, "1.2.7").get("reiniciar_unm2000") is None



# ─── reinício avulso da UNM2000 (botão do super admin, agente 1.2.9) ─────

def test_tarefa_de_reinicio_so_para_unm2000():
    tarefa, resumo = po.montar_tarefa_reinicio(_olt())
    assert tarefa["acao"] == "REINICIAR_UNM2000" and tarefa["olt_ip"] == "10.0.0.1"
    assert "senha" not in tarefa and "usuario" not in tarefa and "comandos" not in tarefa
    assert resumo == "UNM2000 'UNM'"
    # cadastro só de backup (sem a lista de OLTs) também reinicia
    so_backup = _olt(olts="", fabricante_olt="")
    so_backup.ip = "127.0.0.1"
    assert po.montar_tarefa_reinicio(so_backup)[0]["olt_ip"] == "127.0.0.1"
    for errado in (_olt(fabricante_olt="VSOL"), _olt(tipo="NVR")):
        with pytest.raises(HTTPException) as e:
            po.montar_tarefa_reinicio(errado)
        assert e.value.status_code == 400


def test_ping_entrega_reinicio_so_ao_agente_1_2_9(monkeypatch):
    from routers import agent
    monkeypatch.setattr(agent, "_read_request_flags", lambda mid: (False, False))
    for recursos, entregue in ((frozenset({"provisionar_onu", "renomear_onu", "reiniciar_unm2000"}), True),
                               (frozenset({"provisionar_onu", "renomear_onu"}), False)):
        mid = str(uuid.uuid4())
        entry = {"task": {"acao": "REINICIAR_UNM2000"}, "event": asyncio.Event(), "result": None, "sent": False}
        agent.pending_onu_tasks[mid] = entry
        agent.recursos_do_agente[mid] = recursos
        try:
            resp = asyncio.run(agent._pedido_pendente(mid, mid, False, False, False, False, False))
            if entregue:
                assert resp.onu_task["acao"] == "REINICIAR_UNM2000"
            else:
                # agente antigo trataria como provisionamento: não recebe a tarefa
                assert resp is None or not getattr(resp, "onu_task", None)
                assert entry["event"].is_set() and "1.2.9" in entry["result"].mensagem
        finally:
            agent.pending_onu_tasks.pop(mid, None)
            agent.recursos_do_agente.pop(mid, None)


def test_rota_reiniciar_unm2000(rota):
    from routers.agent import pending_onu_tasks
    equipamentos, registros = rota
    mid = uuid.uuid4()

    async def cenario():
        tarefa = asyncio.create_task(equipamentos.reiniciar_unm2000(
            machine_id=mid, id=uuid.uuid4(), db=SimpleNamespace(close=lambda: None), ctx=_ctx()))
        for _ in range(500):
            if str(mid) in pending_onu_tasks:
                break
            await asyncio.sleep(0.01)
        entry = pending_onu_tasks[str(mid)]
        assert entry["task"]["acao"] == "REINICIAR_UNM2000"
        entry["result"] = ProvisionarOnuResultado(sucesso=True, mensagem="UNM2000: reinicio disparado.")
        entry["event"].set()
        return await tarefa

    resp = asyncio.run(cenario())
    assert resp.sucesso and resp.modo == "REINICIAR_UNM2000"
    assert registros and "reinício dos serviços da UNM2000 'UNM'" in registros[0][2]


def test_reiniciar_unm2000_so_super_admin_no_mcp():
    import main
    from mcp_server.ferramentas import montar_catalogo
    f = next(f for f in montar_catalogo(main.app) if f.nome == "reiniciar_unm2000")
    assert f.metodo == "POST" and not f.leitura and f.so_super
