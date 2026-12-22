"""MCP: regras sem banco (redirect OAuth, PKCE, montagem do pedido da ferramenta, marca na Auditoria)."""
import base64
import hashlib
import os
import sys
from pathlib import Path
from types import SimpleNamespace

API_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(API_DIR))
os.environ.setdefault("DATABASE_URL", "sqlite://")
os.environ.setdefault("SECRET_KEY", "teste-mcp")
os.environ.setdefault("FERNET_KEY", "MDEyMzQ1Njc4OWFiY2RlZjAxMjM0NTY3ODlhYmNkZWY=")
os.environ.setdefault("ADMIN_PASSWORD", "teste")

import pytest


def test_redirect_aceito():
    from mcp_server.oauth import _redirect_aceito, _redirect_confere

    assert _redirect_aceito("https://claude.ai/api/mcp/auth_callback")
    assert _redirect_aceito("https://chatgpt.com/connector_platform_oauth_redirect")
    assert _redirect_aceito("http://127.0.0.1:7777/callback")  # Gemini CLI / Antigravity
    assert not _redirect_aceito("http://exemplo.com/callback")
    assert not _redirect_aceito("javascript:alert(1)")
    assert not _redirect_aceito("https://x.com/cb#frag")
    assert _redirect_confere("http://localhost:5555/cb", ["http://localhost:7777/cb"])  # porta de loopback varia
    assert not _redirect_confere("https://outro.com/cb", ["https://claude.ai/cb"])


def test_pkce():
    from mcp_server.oauth import _pkce_ok

    verif = "a" * 60
    desafio = base64.urlsafe_b64encode(hashlib.sha256(verif.encode()).digest()).decode().rstrip("=")
    assert _pkce_ok(verif, desafio)
    assert not _pkce_ok("b" * 60, desafio)
    assert not _pkce_ok("curto", desafio)


def test_montar_pedido():
    from mcp_server.ferramentas import CAMPO_CONTA, Ferramenta

    f = Ferramenta(nome="x", metodo="PUT", caminho="/api/v1/machines/{machine_id}", descricao="d", esquema={},
                   params_caminho=["machine_id"], params_query=["forcar"], campos_corpo=["name"], tem_corpo=True)
    caminho, query, corpo, conta = f.montar_pedido(
        {"machine_id": "a/b", "forcar": True, "name": "N", "extra": 1, CAMPO_CONTA: "c1"})
    assert caminho == "/api/v1/machines/a%2Fb"
    assert query == {"forcar": True} and corpo == {"name": "N"} and conta == "c1"
    with pytest.raises(ValueError):
        f.montar_pedido({})


def test_auditoria_marca_mcp():
    from auth import Contexto

    base = dict(usuario_id=None, nome="n", email="a@b.com", papel="ADMIN", conta_id=None, conta=None,
                somente_leitura=False)
    assert Contexto(**base).feito_por == "a@b.com"
    assert Contexto(**base, via="mcp").feito_por == "a@b.com (IA via MCP)"


def _jpeg_b64(tamanho=400_000):
    import base64 as b
    return b.b64encode(b"\xff\xd8\xff\xe0" + b"x" * tamanho).decode()


def test_imagem_sai_do_json_e_vai_como_imagem():
    from mcp_server import imagens

    foto = _jpeg_b64()
    dados, achadas = imagens.separar({"success": True, "image_base64": foto, "error_message": None})
    assert dados["image_base64"] == "[IMAGEM 1]" and len(achadas) == 1 and achadas[0]["mime"] == "image/jpeg"
    blocos, aviso, widget = imagens.anexar(achadas)
    assert blocos == [{"type": "image", "mimeType": "image/jpeg", "data": foto}] and "anexada" in aviso
    assert widget[0]["url"] == ""
    # data URL e texto comum não são confundidos
    _, a2 = imagens.separar({"perfect_image_base64": "data:image/png;base64," + _jpeg_b64(1000), "nome": "x" * 600})
    assert len(a2) == 1 and a2[0]["mime"] == "image/jpeg"


def test_galeria_grande_nao_anexa_tudo():
    from mcp_server import imagens

    cams = [{"canal": i, "nome": f"CAM {i}", "night_image_base64": _jpeg_b64(1000), "perfect_image_base64": None}
            for i in range(1, 11)]
    _, achadas = imagens.separar(cams)
    blocos, aviso, widget = imagens.anexar(achadas)
    assert len(blocos) == imagens.MAX_IMAGENS == len(widget) and "ver_imagem_camera" in aviso


def test_chatgpt_recebe_link_sem_bloco_de_imagem():
    from mcp_server import imagens

    foto = _jpeg_b64(2000)
    _, achadas = imagens.separar({"canal": 3, "nome": "Portao", "night_image_base64": foto})
    blocos, aviso, widget = imagens.anexar(achadas, "https://api.x", blocos_imagem=False)
    assert blocos == [] and len(widget) == 1 and widget[0]["rotulo"] == "Portao — canal 3 (noite)"
    url = widget[0]["url"]
    assert url.startswith("https://api.x/mcp/imagem/") and url in aviso
    mime, dados = imagens.obter(url.rsplit("/", 1)[1])
    assert mime == "image/jpeg" and dados[:2] == bytes([0xFF, 0xD8])
    assert imagens.obter("nao-existe") is None
    assert imagens.eh_chatgpt("openai-mcp/1.0.0") and not imagens.eh_chatgpt("claude-user")


def test_widget_e_meta():
    from mcp_server import imagens

    r = imagens.recurso_widget("https://api.x", openai=True)
    assert r["mimeType"] == "text/html+skybridge" and r["_meta"]["openai/widgetCSP"]["resource_domains"] == ["https://api.x"]
    assert imagens.recurso_widget("https://api.x")["mimeType"] == "text/html;profile=mcp-app"
    assert imagens.meta_ferramenta()["ui"]["resourceUri"] == imagens.WIDGET_URI


def test_grupo_mcp_bloqueia_a_conta_e_nunca_o_super_admin():
    """O super admin desmarca "Conectar IA (MCP)" na conta: ADMIN dela perde o MCP; super admin continua (22/12/2026)."""
    from mcp_server.tokens import mcp_bloqueado_na_conta, usuario_pode_usar_mcp
    from services.permissoes import GRUPOS_OPERACAO

    assert "mcp" in GRUPOS_OPERACAO
    liberada = SimpleNamespace(operacoes_bloqueadas=[])
    bloqueada = SimpleNamespace(operacoes_bloqueadas=["mcp"])
    admin_ok = SimpleNamespace(ativo=True, papel="ADMIN", conta=liberada)
    admin_bloq = SimpleNamespace(ativo=True, papel="ADMIN", conta=bloqueada)
    super_admin = SimpleNamespace(ativo=True, papel="SUPER_ADMIN", conta=None)
    leitor = SimpleNamespace(ativo=True, papel="LEITURA", conta=liberada)

    assert usuario_pode_usar_mcp(admin_ok) and not mcp_bloqueado_na_conta(admin_ok)
    assert not usuario_pode_usar_mcp(admin_bloq) and mcp_bloqueado_na_conta(admin_bloq)
    assert usuario_pode_usar_mcp(super_admin) and not mcp_bloqueado_na_conta(super_admin)
    assert not usuario_pode_usar_mcp(leitor)  # VISUALIZADOR e LEITURA nunca conectam IA


def test_gerar_token_recusa_conta_sem_mcp():
    from fastapi import HTTPException

    from auth import Contexto
    from mcp_server.servidor import _exigir_mcp_liberado

    base = dict(usuario_id="u", nome="n", email="a@b.com", conta_id="c", conta=None, somente_leitura=False)
    _exigir_mcp_liberado(Contexto(papel="ADMIN", **base))
    _exigir_mcp_liberado(Contexto(papel="SUPER_ADMIN", operacoes_bloqueadas=frozenset({"mcp"}), **base))
    with pytest.raises(HTTPException) as e:
        _exigir_mcp_liberado(Contexto(papel="ADMIN", operacoes_bloqueadas=frozenset({"mcp"}), **base))
    assert e.value.status_code == 403
