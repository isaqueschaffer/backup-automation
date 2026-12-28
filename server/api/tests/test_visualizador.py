"""Perfil VISUALIZADOR: vê tudo como o LEITURA, mas pode rodar os testes (captura ao vivo sem salvar, "Testar conexão")
pelas rotas que usam `get_contexto_teste`; qualquer outra escrita continua bloqueada (auth.py)."""
import asyncio
import os
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from fastapi import HTTPException

API_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(API_DIR))

os.environ["SECRET_KEY"] = "test_secret_key_1234567890123456789012"
os.environ["FERNET_KEY"] = "dGVzdF9mZXJuZXRfa2V5XzMyX2J5dGVzX2xvbmdfISE="  # 32 bytes válidos
os.environ["DATABASE_URL"] = "sqlite:///:memory:"
os.environ.setdefault("ADMIN_PASSWORD", "senha_de_teste")

import auth
from auth import Contexto
from schemas import _validar_papel_usuario
from services.contas import PAPEIS


def _ctx(papel, bloqueada=False):
    conta = SimpleNamespace(nome="Conta", bloqueada=bloqueada)
    return Contexto(usuario_id=None, nome="x", email="x@x", papel=papel, conta_id="c", conta=conta,
                    somente_leitura=papel in ("LEITURA", "VISUALIZADOR") or bloqueada)


def _req(metodo):
    return SimpleNamespace(method=metodo)


def _chamar(dep, ctx, metodo):
    with patch.object(auth, "_montar_contexto", return_value=ctx), \
         patch.object(auth, "conta_bloqueada", side_effect=lambda c: bool(getattr(c, "bloqueada", False))):
        return dep(_req(metodo), SimpleNamespace(credentials="t"), None, None)


def test_papel_valido_e_na_lista():
    assert _validar_papel_usuario("visualizador") == "VISUALIZADOR"
    assert "VISUALIZADOR" in PAPEIS
    with pytest.raises(ValueError):
        _validar_papel_usuario("OPERADOR")


def test_quem_pode_testar():
    with patch.object(auth, "conta_bloqueada", side_effect=lambda c: bool(getattr(c, "bloqueada", False))):
        assert _ctx("ADMIN").pode_testar and _ctx("VISUALIZADOR").pode_testar and _ctx("SUPER_ADMIN").pode_testar
        assert not _ctx("LEITURA").pode_testar
        assert not _ctx("VISUALIZADOR", bloqueada=True).pode_testar  # conta vencida: ninguém testa


def test_visualizador_testa_mas_nao_altera():
    ctx = _ctx("VISUALIZADOR")
    assert _chamar(auth.get_contexto_teste, ctx, "POST") is ctx
    for metodo in ("POST", "PUT", "DELETE"):
        with pytest.raises(HTTPException) as e:
            _chamar(auth.get_contexto, ctx, metodo)
        assert e.value.status_code == 403
    assert _chamar(auth.get_contexto, ctx, "GET") is ctx


def test_leitura_e_conta_vencida_nao_testam():
    for ctx in (_ctx("LEITURA"), _ctx("VISUALIZADOR", bloqueada=True), _ctx("ADMIN", bloqueada=True)):
        with pytest.raises(HTTPException) as e:
            _chamar(auth.get_contexto_teste, ctx, "POST")
        assert e.value.status_code == 403


def test_admin_segue_testando():
    ctx = _ctx("ADMIN")
    assert _chamar(auth.get_contexto_teste, ctx, "POST") is ctx


def test_visualizador_so_captura_ao_vivo():
    from routers.equipamentos import test_equipamento_rtsp
    ctx = _ctx("VISUALIZADOR")
    for modo in ("referencia", "noite"):
        with pytest.raises(HTTPException) as e:
            asyncio.run(test_equipamento_rtsp(machine_id="m", equipamento_id="e", canal=1, modo=modo, nome=None,
                                              db=None, ctx=ctx))
        assert e.value.status_code == 403


class _PassouDaTrava(Exception):
    pass


class _DbSentinela:
    def query(self, *a, **k):
        raise _PassouDaTrava()


def test_noite_do_digifort_so_super_admin():
    """Digifort: a imagem da noite (captura ao vivo gravada como noite) só o super admin captura; o ADMIN da conta
    continua com a referência do Digifort e com a noite dos outros tipos (16/12/2026)."""
    from routers import equipamentos as eqr
    dig = SimpleNamespace(id="e", tipo="DIGIFORT", last_recording_status=[])
    nvr = SimpleNamespace(id="e", tipo="NVR", ip="10.0.0.1", config_extra={}, username="admin", password=None,
                          last_recording_status=[])
    with patch.object(eqr, "_obter_equipamento", return_value=(None, dig)):
        with pytest.raises(HTTPException) as e:
            eqr._preparar_teste_rtsp(_DbSentinela(), _ctx("ADMIN"), "m", "e", 1, "noite", None, "m-1")
        assert e.value.status_code == 403
        for ctx, modo in ((_ctx("SUPER_ADMIN"), "noite"), (_ctx("ADMIN"), "referencia")):
            with pytest.raises(_PassouDaTrava):
                eqr._preparar_teste_rtsp(_DbSentinela(), ctx, "m", "e", 1, modo, None, "m-1")
    with patch.object(eqr, "_obter_equipamento", return_value=(None, nvr)):
        task, is_vms, _ = eqr._preparar_teste_rtsp(_DbSentinela(), _ctx("ADMIN"), "m", "e", 1, "noite", None, "m-1")
        assert task["modo"] == "noite" and not is_vms


def test_visualizador_renomeia_e_escolhe_notificacoes_mas_leitura_nao():
    """get_contexto_visualizador (renomear máquina, as próprias notificações): ADMIN e VISUALIZADOR passam; LEITURA e
    conta vencida não."""
    for ctx in (_ctx("VISUALIZADOR"), _ctx("ADMIN")):
        assert _chamar(auth.get_contexto_visualizador, ctx, "PUT") is ctx
    for ctx in (_ctx("LEITURA"), _ctx("VISUALIZADOR", bloqueada=True)):
        with pytest.raises(HTTPException) as e:
            _chamar(auth.get_contexto_visualizador, ctx, "PUT")
        assert e.value.status_code == 403


def test_rotas_liberadas_ao_visualizador_usam_a_dependencia_certa():
    """Só essas duas rotas de escrita passam pelo get_contexto_visualizador; o PUT completo da máquina continua fechado."""
    import inspect
    from routers.machines import renomear_machine, update_machine
    from routers.notificacoes import salvar_minhas_notificacoes
    for rota in (renomear_machine, salvar_minhas_notificacoes):
        assert inspect.signature(rota).parameters["ctx"].default.dependency is auth.get_contexto_visualizador
    assert inspect.signature(update_machine).parameters["ctx"].default.dependency is auth.get_contexto


def test_so_as_rotas_de_secoes_aceitam_o_visualizador_que_edita_secoes():
    """get_contexto_secoes (28/12/2026) só pode aparecer nas rotas de escrita de /secoes, com o mesmo contexto no grupo."""
    import main
    from fastapi.routing import APIRoute

    def deps(dependant):
        return [d.call for d in dependant.dependencies] + [c for d in dependant.dependencies for c in deps(d)]

    rotas = {(m, r.path) for r in main.app.routes if isinstance(r, APIRoute) and auth.get_contexto_secoes in deps(r.dependant)
             for m in r.methods}
    assert rotas == {("POST", "/api/v1/secoes"), ("PUT", "/api/v1/secoes/{secao_id}"), ("DELETE", "/api/v1/secoes/{secao_id}")}
    for r in main.app.routes:
        if isinstance(r, APIRoute) and r.path.startswith("/api/v1/secoes") and r.methods != {"GET"}:
            assert auth.get_contexto not in deps(r.dependant)  # senão o VISUALIZADOR liberado levaria 403


def test_nome_da_maquina_nao_aceita_vazio():
    from schemas import MachineRenomear
    assert MachineRenomear(name="  Recepção  ").name == "Recepção"
    with pytest.raises(ValueError):
        MachineRenomear(name="   ")
