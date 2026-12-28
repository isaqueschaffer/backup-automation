"""Consultas consolidadas para as IAs (services/consultas.py e o catálogo do MCP).

Caso real (01/12/2026): perguntado "quantas câmeras offline no Navarro?", o ChatGPT respondeu "0" porque leu
`nvr_count` como gravadores e as respostas de equipamentos chegavam cortadas. A câmera offline estava na 3ª de 5
máquinas. Aqui a visão geral e a consulta de câmeras precisam somar TODAS as máquinas do Cliente."""
import uuid
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from services import consultas


def _cam(canal, nome, online=True, gravando=True, offline_desde=None):
    c = {"canal": canal, "nome": nome, "ip": f"10.0.0.{canal}", "online": online,
         "status_comunicacao": "ONLINE" if online else "OFFLINE",
         "status_gravacao": "COM_GRAVACAO" if gravando else "SEM_GRAVACAO", "total_dias": 15,
         "dias_com_gravacao": ["2026-11-30"] * 15}
    if offline_desde:
        c["offline_desde"] = offline_desde
    return c


def _eq(nome, tipo, cams=None, **extra):
    base = dict(id=uuid.uuid4(), name=nome, tipo=tipo, ip="127.0.0.1", active=True, last_recording_status=cams,
                last_telemetry_status=None, olt_status=None, antena_status=None, last_alarm_status=None,
                conexao_status=None, ultimo_backup_em=None, updated_at=datetime.utcnow())
    base.update(extra)
    return SimpleNamespace(**base)


CLIENTE = SimpleNamespace(id=uuid.uuid4(), name="Navarro")


def _maq(nome, equipamentos, online=True, status="OK"):
    return SimpleNamespace(
        id=uuid.uuid4(), name=nome, active=True, customer=CLIENTE, customer_id=CLIENTE.id,
        last_seen=datetime.utcnow() - timedelta(seconds=10 if online else 3600), agente_tipo="WINDOWS",
        agent_version="1.1.75", last_backup_at=datetime.utcnow(), last_backup_status=status, equipamentos=equipamentos)


@pytest.fixture
def navarro(monkeypatch):
    maquinas = [
        _maq("CFTV 01", [_eq(f"NVR {i}", "NVR", [_cam(1, "A"), _cam(2, "B")]) for i in range(3)]),
        _maq("CFTV 03", [_eq("Digifort", "DIGIFORT", [_cam(1, "Corredor"), _cam(44, "4 ANDAR", online=False,
                                                                                 gravando=False,
                                                                                 offline_desde="2026-11-19T10:51:26"),
                                                       _cam(45, "Escada", gravando=False)])]),
        _maq("Servidor", [_eq("Defense", "DEFENSE", None), _eq("OLT", "OLT"), _eq("Cam avulsa", "CAMERA")],
             status="PARTIAL"),
    ]
    monkeypatch.setattr(consultas, "_maquinas", lambda db, ctx, customer_id=None, machine_id=None: maquinas)
    monkeypatch.setattr(consultas, "resolver_cliente", lambda db, ctx, cliente: CLIENTE)
    return maquinas


def test_visao_geral_soma_todas_as_maquinas(navarro):
    r = consultas.visao_geral_cliente(None, None, "Navarro")
    t = r["totais"]
    assert t["maquinas"] == 3 and t["maquinas_online"] == 3
    assert t["equipamentos"] == 7  # inclui OLT, Defense e câmera avulsa: não são "gravadores"
    assert t["cameras"]["total"] == 9 and t["cameras"]["offline"] == 1 and t["cameras"]["sem_gravacao"] == 1
    textos = " | ".join(p["problema"] for p in r["problemas"])
    assert "1 câmera(s) offline: 4 ANDAR" in textos
    assert "1 câmera(s) sem gravação hoje: Escada" in textos
    assert "último backup PARTIAL" in textos
    # Defense sem câmeras não é problema (pode ser só alarme); avulsa não entra na soma das câmeras
    assert not any(p.get("equipamento") == "Defense" for p in r["problemas"])
    assert r["maquinas"][2]["cameras_avulsas_cadastradas"] == 1


def test_consultar_cameras_lista_problemas_e_conta_tudo(navarro):
    r = consultas.consultar_cameras(None, None, cliente="Navarro")
    assert r["totais"]["total"] == 9 and r["totais"]["offline"] == 1
    assert r["cameras_encontradas"] == 2
    assert [c["situacao"] for c in r["cameras"]] == ["OFFLINE", "SEM_GRAVACAO"]  # offline primeiro
    off = r["cameras"][0]
    assert off["maquina"] == "CFTV 03" and off["canal"] == 44 and off["offline_ha"].startswith("há ")
    assert "dias_com_gravacao" not in off or isinstance(off["dias_com_gravacao"], int)  # sem o histórico dia a dia
    assert r["escopo"]["maquinas_consultadas"] == 3


def test_consultar_cameras_filtros_e_limite(navarro):
    assert consultas.consultar_cameras(None, None, situacao="offline")["cameras_encontradas"] == 1
    assert consultas.consultar_cameras(None, None, situacao="TODAS")["cameras_encontradas"] == 9
    r = consultas.consultar_cameras(None, None, situacao="TODAS", limite=2)
    assert len(r["cameras"]) == 2 and r["cameras_encontradas"] == 9 and r["avisos"]
    assert consultas.consultar_cameras(None, None, situacao="TODAS", busca="escada")["cameras_encontradas"] == 1
    with pytest.raises(HTTPException):
        consultas.consultar_cameras(None, None, situacao="QUEBRADA")


def test_nvr_sem_lista_de_cameras_e_avisado(monkeypatch):
    maquinas = [_maq("M", [_eq("NVR novo", "NVR", None)])]
    monkeypatch.setattr(consultas, "_maquinas", lambda *a, **k: maquinas)
    r = consultas.consultar_cameras(None, None)
    assert r["equipamentos_sem_dados"][0]["equipamento"] == "NVR novo" and r["avisos"]


def test_maquina_offline_vira_problema_e_aviso(monkeypatch):
    maquinas = [_maq("M", [_eq("NVR", "NVR", [_cam(1, "A")])], online=False)]
    monkeypatch.setattr(consultas, "_maquinas", lambda *a, **k: maquinas)
    monkeypatch.setattr(consultas, "resolver_cliente", lambda *a: CLIENTE)
    assert any("agente offline" in p["problema"] for p in consultas.visao_geral_cliente(None, None, "x")["problemas"])
    assert any("offline" in a for a in consultas.consultar_cameras(None, None)["avisos"])


def test_panorama_agrupa_por_cliente(navarro):
    r = consultas.panorama(None, None)
    assert r["total_clientes"] == 1
    g = r["clientes"][0]
    assert g["cliente"] == "Navarro" and g["cameras"]["offline"] == 1 and g["total_problemas"] >= 3


def test_pontos_de_atencao_por_equipamento_ativo(navarro):
    navarro[0].equipamentos.append(_eq("NVR desligado", "NVR", [_cam(1, "X", online=False)], active=False))
    r = consultas.pontos_de_atencao(None, None)["maquinas"]
    assert set(r) == {str(m.id) for m in navarro}
    cftv1 = r[str(navarro[0].id)]["equipamentos"]
    assert [e["nome"] for e in cftv1] == ["NVR 0", "NVR 1", "NVR 2"]  # o inativo fica de fora
    assert cftv1[0]["destaque"] == "2/2 câmeras online" and cftv1[0]["problemas"] == []
    digifort = r[str(navarro[1].id)]["equipamentos"][0]
    assert digifort["destaque"] == "2/3 câmeras online · 1 sem gravação hoje"
    assert any("4 ANDAR" in p for p in digifort["problemas"])
    assert "ip" not in digifort
    servidor = r[str(navarro[2].id)]
    assert servidor["cameras_avulsas"] == 1 and {e["tipo"] for e in servidor["equipamentos"]} == {"DEFENSE", "OLT"}


def test_buscar_exige_dois_caracteres():
    with pytest.raises(HTTPException) as e:
        consultas.buscar(None, None, "a")
    assert e.value.status_code == 422


def test_catalogo_mcp_traz_consultas_primeiro():
    import main
    from mcp_server.ferramentas import montar_catalogo
    from mcp_server.servidor import INSTRUCOES

    cat = montar_catalogo(main.app)
    nomes = [f.nome for f in cat]
    for n in ("visao_geral_cliente", "consultar_cameras", "panorama_da_conta", "buscar_no_sistema"):
        assert n in nomes[:8]
    visao = next(f for f in cat if f.nome == "visao_geral_cliente")
    assert visao.leitura and "TODAS as máquinas" in visao.descricao
    assert "cliente" in visao.esquema["required"]
    lista = next(f for f in cat if f.nome == "list_customers")
    assert "nvr_count" in lista.descricao  # explica que não é contagem de gravadores
    assert "nvr_count" in INSTRUCOES and "DEFENSE" in INSTRUCOES
    assert "consultar_pabx" in nomes[:8] and "consultar_pabx" in INSTRUCOES


# ─── Com banco (SQLite em memória): busca do Cliente pelo nome e isolamento por conta ────────────────────────
def _banco():
    from sqlalchemy import JSON
    from sqlalchemy.dialects.postgresql import ARRAY

    from database import Base, SessionLocal, engine
    from models import Conta, Customer, Machine, NVR

    tabelas = [Base.metadata.tables[n] for n in ("contas", "client_groups", "clients", "nvrs", "nvr_cameras")]
    for tabela in tabelas:
        for coluna in tabela.columns:
            if isinstance(coluna.type, ARRAY):
                coluna.type = JSON()
    Base.metadata.create_all(bind=engine, tables=tabelas)
    db = SessionLocal()
    for modelo in (NVR, Machine, Customer, Conta):
        db.query(modelo).delete()
    db.commit()
    agora = datetime.utcnow()
    contas = [Conta(id=uuid.uuid4(), nome=n, tipo="INTEGRADOR") for n in ("A", "B")]
    db.add_all(contas)
    clientes = {}
    for conta, nome in ((contas[0], "Navarro"), (contas[0], "Navarro Filial"), (contas[1], "Outro")):
        c = Customer(id=uuid.uuid4(), conta_id=conta.id, name=nome, backup_hour=2, backup_minute=0,
                     agenda_frequencia="DIARIA", email_to=[])
        clientes[nome] = c
        db.add(c)
        for i in range(2):
            mid = uuid.uuid4()
            db.add(Machine(id=mid, conta_id=conta.id, name=f"{nome} M{i}", api_key_hash=mid.hex, api_key_prefix="sk",
                           backup_hour=2, backup_minute=0, active=True, customer_id=c.id, email_to=[],
                           created_at=agora, last_seen=agora, last_backup_status="OK"))
            db.add(NVR(id=uuid.uuid4(), machine_id=mid, tipo="DIGIFORT", name=f"Digifort {i}", ip="127.0.0.1",
                       username="a", password="x", active=True,
                       last_recording_status=[_cam(1, "A"), _cam(2, "B", online=(i == 0))]))
    db.commit()
    return db, contas, clientes


def _ctx_conta(conta_id):
    from auth import Contexto

    return Contexto(usuario_id=uuid.uuid4(), nome="x", email="x@x", papel="ADMIN", conta_id=conta_id, conta=None,
                    somente_leitura=False)


def test_banco_nome_exato_ambiguo_e_outra_conta():
    db, contas, clientes = _banco()
    ctx = _ctx_conta(contas[0].id)
    r = consultas.visao_geral_cliente(db, ctx, "navarro")  # nome exato vence o parcial ("Navarro Filial")
    assert r["cliente"] == "Navarro" and r["totais"]["maquinas"] == 2
    assert r["totais"]["cameras"]["total"] == 4 and r["totais"]["cameras"]["offline"] == 1
    with pytest.raises(HTTPException) as e:
        consultas.resolver_cliente(db, ctx, "nava")
    assert e.value.status_code == 409 and "Navarro Filial" in e.value.detail
    with pytest.raises(HTTPException) as e:
        consultas.resolver_cliente(db, ctx, "Outro")  # de outra conta: invisível
    assert e.value.status_code == 404
    assert consultas.resolver_cliente(db, ctx, str(clientes["Navarro"].id)).name == "Navarro"
    cams = consultas.consultar_cameras(db, ctx)  # conta inteira: 2 Clientes x 2 máquinas
    assert cams["escopo"]["maquinas_consultadas"] == 4 and cams["totais"]["offline"] == 2
    assert {g["cliente"] for g in consultas.panorama(db, ctx)["clientes"]} == {"Navarro", "Navarro Filial"}
    achou = consultas.buscar(db, ctx, "digifort")
    assert achou["totais"]["equipamentos"] == 4 and achou["totais"]["clientes"] == 0
    db.close()
