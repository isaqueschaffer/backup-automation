"""Operações liberadas por conta (services/permissoes.py): o super admin bloqueia grupos de operação para a conta, o
bloqueio vale para todos os usuários dela e nunca para o super admin. O teste de cobertura confere que toda rota de
escrita do painel tem um grupo (ou está na lista de exceções), para uma rota nova não escapar do controle."""
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from fastapi.routing import APIRoute

API_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(API_DIR))

os.environ["SECRET_KEY"] = "test_secret_key_1234567890123456789012"
os.environ["FERNET_KEY"] = "dGVzdF9mZXJuZXRfa2V5XzMyX2J5dGVzX2xvbmdfISE="  # 32 bytes válidos
os.environ["DATABASE_URL"] = "sqlite:///:memory:"
os.environ.setdefault("ADMIN_PASSWORD", "senha_de_teste")

import auth
from auth import Contexto
from schemas import ContaUpdate
from services.permissoes import GRUPOS_OPERACAO, bloqueadas_da_conta, validar_grupos

# Escrita que não entra em grupo nenhum: testes (sempre liberados), as preferências do próprio usuário, a Visão Geral
# de cada um, a prévia do dashboard (não salva) e o cadastro de versão do agente (token próprio).
EXCECOES = {
    ("POST", "/api/v1/machines/{machine_id}/equipamentos/{equipamento_id}/test-rtsp"),
    ("POST", "/api/v1/machines/{machine_id}/equipamentos/{equipamento_id}/testar-conexao"),
    ("POST", "/api/v1/machines/{machine_id}/equipamentos/{equipamento_id}/ler-cameras"),
    ("PUT", "/api/v1/notificacoes/minhas"),
    ("PUT", "/api/v1/visao-geral/dashboard"),
    ("POST", "/api/v1/visao-geral/dashboard/restore-default"),
    ("POST", "/api/v1/visao-geral/dashboard/preview"),
    ("POST", "/api/v1/clients/{customer_id}/dashboard/preview"),
    ("POST", "/api/v1/admin/agent-version"),
}
# Outra autenticação (agente, sessão, link público, MCP); as rotas só do super admin saem por _so_super
_FORA = ("/api/v1/agent", "/api/v1/auth", "/api/v1/public", "/api/v1/mcp")


def _ctx(papel="ADMIN", bloqueadas=()):
    return Contexto(usuario_id=None, nome="x", email="x@x", papel=papel, conta_id="c", conta=None,
                    somente_leitura=papel in ("LEITURA", "VISUALIZADOR"), operacoes_bloqueadas=frozenset(bloqueadas))


def _deps(dependant):
    achadas = []
    for d in dependant.dependencies:
        achadas.append(d.call)
        achadas += _deps(d)
    return achadas


def _grupo_da_rota(rota):
    return next((getattr(d, "grupo_operacao", None) for d in _deps(rota.dependant) if getattr(d, "grupo_operacao", None)), None)


def _so_super(rota):
    return any(d in (auth.exigir_super_admin, auth.verify_admin_token) for d in _deps(rota.dependant))


def test_toda_rota_de_escrita_do_painel_tem_grupo():
    import main
    sem_grupo = []
    for rota in main.app.routes:
        if not isinstance(rota, APIRoute) or not rota.path.startswith("/api/v1") or rota.path.startswith(_FORA):
            continue
        for metodo in rota.methods - {"GET", "HEAD"}:
            if (metodo, rota.path) in EXCECOES or _so_super(rota):
                continue
            if _grupo_da_rota(rota) is None:
                sem_grupo.append(f"{metodo} {rota.path}")
    assert not sem_grupo, "Rota de escrita sem grupo de operação (services/permissoes.py): " + ", ".join(sorted(sem_grupo))


def test_grupos_de_algumas_rotas():
    import main
    esperado = {
        ("PUT", "/api/v1/machines/{machine_id}/nome"): "maquinas",
        ("POST", "/api/v1/machines/{machine_id}/restart-agent"): "agentes",
        ("POST", "/api/v1/clients/{customer_id}/trigger-backup"): "backups",
        ("POST", "/api/v1/machines/{machine_id}/equipamentos/{id}/alarmes/comando"): "alarmes",
        ("POST", "/api/v1/machines/{machine_id}/equipamentos/{id}/onus/provisionar"): "onus",
        ("POST", "/api/v1/machines/{machine_id}/equipamentos/{id}/onus/renomear"): "onus",
        ("POST", "/api/v1/conta/usuarios"): "usuarios",
        ("DELETE", "/api/v1/clients/{customer_id}/dashboard/share"): "dashboards",
    }
    achado = {}
    for rota in main.app.routes:
        if isinstance(rota, APIRoute):
            for metodo in rota.methods:
                if (metodo, rota.path) in esperado:
                    achado[(metodo, rota.path)] = _grupo_da_rota(rota)
    assert achado == esperado


def test_bloqueio_vale_para_a_conta_e_nunca_para_o_super_admin():
    dep = auth.operacao("maquinas").dependency
    for papel in ("ADMIN", "VISUALIZADOR"):
        with pytest.raises(HTTPException) as e:
            dep(_ctx(papel, ["maquinas"]))
        assert e.value.status_code == 403 and "Máquinas" in e.value.detail
    assert dep(_ctx("ADMIN", ["backups"])).papel == "ADMIN"  # outro grupo bloqueado não atrapalha
    assert dep(_ctx("SUPER_ADMIN", ["maquinas"])).papel == "SUPER_ADMIN"


def test_renomear_usa_a_mesma_base_da_rota():
    """A dependência do grupo usa o mesmo contexto da rota (o FastAPI reaproveita, sem montar duas vezes)."""
    import inspect
    from routers.machines import router
    rota = next(r for r in router.routes if r.path.endswith("/{machine_id}/nome"))
    dep = rota.dependencies[0].dependency
    assert inspect.signature(dep).parameters["ctx"].default.dependency is auth.get_contexto_visualizador


def test_grupo_desconhecido():
    with pytest.raises(ValueError):
        auth.operacao("inventado")
    with pytest.raises(ValueError):
        ContaUpdate(operacoes_bloqueadas=["inventado"])
    assert ContaUpdate(operacoes_bloqueadas=["glpi", "clientes", "glpi"]).operacoes_bloqueadas == ["clientes", "glpi"]
    assert validar_grupos([]) == []


def test_bloqueadas_da_conta_ignora_lixo():
    assert bloqueadas_da_conta(SimpleNamespace(operacoes_bloqueadas=None)) == frozenset()
    assert bloqueadas_da_conta(SimpleNamespace(operacoes_bloqueadas=["maquinas", "x"])) == frozenset({"maquinas"})
    assert bloqueadas_da_conta(SimpleNamespace(operacoes_bloqueadas="maquinas")) == frozenset()
    assert set(GRUPOS_OPERACAO) >= {"clientes", "maquinas", "equipamentos", "backups", "agentes", "usuarios"}


def test_relatorio_de_periodo_bloqueado_pela_conta():
    """Grupo `relatorios` (23/12/2026): bloqueado, o relatório de período dá 403 antes de tudo (vale também pelo MCP);
    o super admin nunca é barrado e chega às validações normais (400 sem Cliente nem máquina)."""
    from routers.customers import baixar_relatorio_periodo

    def chamar(ctx):
        return baixar_relatorio_periodo(clientes=[], maquinas=[], periodo="7d", de=None, ate=None, db=None, ctx=ctx)

    with pytest.raises(HTTPException) as bloqueio:
        chamar(_ctx("VISUALIZADOR", bloqueadas=["relatorios"]))
    assert bloqueio.value.status_code == 403
    assert "Relatórios" in bloqueio.value.detail
    with pytest.raises(HTTPException) as liberado:
        chamar(_ctx("ADMIN"))
    assert liberado.value.status_code == 400
    with pytest.raises(HTTPException) as super_admin:
        chamar(_ctx("SUPER_ADMIN", bloqueadas=["relatorios"]))
    assert super_admin.value.status_code == 400
