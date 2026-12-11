"""Atualização do agente (1.1.95, 11/12/2026): canal do Windows 7 e cópia dos executáveis servida pela API.

Casos reais de 10/12/2026: o CFTV 1 (Windows 7) recebeu o executável comum da 1.1.94, que não abre lá, e ficou
offline; o CFTV 3 não alcança o GitHub e nunca atualiza. SQLite em memória."""
import hashlib
import uuid
from datetime import datetime
from pathlib import Path
from unittest import mock

import pytest
from fastapi import HTTPException
from starlette.requests import Request

from database import Base, SessionLocal, engine
from models import AgentVersion
from routers import agent_update as ota

SERVICE = b"executavel comum"
SERVICE_W7 = b"executavel do windows 7"


def _sha(dados: bytes) -> str:
    return hashlib.sha256(dados).hexdigest()


def _pedido(proto="https", host="api.exemplo.com.br"):
    return Request({
        "type": "http", "method": "GET", "path": "/api/v1/agent/update-check", "query_string": b"",
        "scheme": "http", "server": (host, 80),
        "headers": [(b"host", host.encode()), (b"x-forwarded-proto", proto.encode())],
    })


class _Maquina:
    def __init__(self):
        self.id = uuid.uuid4()
        self.name = "SERVER CFTV"


@pytest.fixture()
def db(tmp_path, monkeypatch):
    Base.metadata.create_all(bind=engine, tables=[Base.metadata.tables["agent_versions"]])
    sessao = SessionLocal()
    sessao.query(AgentVersion).delete()
    sessao.add_all([
        AgentVersion(version="1.1.94", url_service="https://gh/1.1.94/TrilanAgentService.exe",
                     sha256_service=_sha(b"velho"), active=True, created_at=datetime.utcnow()),
        AgentVersion(version="1.1.95", url_service="https://gh/1.1.95/TrilanAgentService.exe",
                     sha256_service=_sha(SERVICE), url_tray="https://gh/1.1.95/TrilanAgentTray.exe",
                     sha256_tray=_sha(b"tray"),
                     url_service_win7="https://gh/1.1.95/TrilanAgentService-win7.exe",
                     sha256_service_win7=_sha(SERVICE_W7), active=True, created_at=datetime.utcnow()),
    ])
    sessao.commit()
    monkeypatch.setattr(ota, "PASTA_ESPELHO", tmp_path / "ota")
    monkeypatch.setattr(ota.settings, "MCP_BASE_URL", "")
    ota._ultima_oferta_atualizacao.clear()
    ota._ofertas_por_versao.clear()
    yield sessao
    sessao.close()


def _checar(db, maquina, plataforma="windows", versao="1.1.93", pedido=None):
    return ota.check_for_update(pedido or _pedido(), current_version=versao, plataforma=plataforma,
                                machine=maquina, db=db)


def test_windows7_recebe_o_build_proprio(db):
    r = _checar(db, _Maquina(), plataforma="windows7")
    assert r.has_update and r.version == "1.1.95"
    assert r.url_service.endswith("TrilanAgentService-win7.exe")
    assert r.sha256_service == _sha(SERVICE_W7)
    assert r.url_tray is None                                   # sem Tray do Windows 7 cadastrado
    assert "/api/v1/agent/ota/1.1.95/TrilanAgentService-win7.exe?" in r.url_service_espelho


def test_windows7_nao_recebe_versao_sem_build_proprio(db):
    db.query(AgentVersion).filter(AgentVersion.version == "1.1.95").update({"url_service_win7": None})
    db.commit()
    assert _checar(db, _Maquina(), plataforma="windows7", versao="1.1.94").has_update is False


def test_windows_comum_continua_com_o_github_e_ganha_a_copia(db):
    r = _checar(db, _Maquina())
    assert r.url_service == "https://gh/1.1.95/TrilanAgentService.exe"
    assert r.url_service_espelho.startswith("https://api.exemplo.com.br/api/v1/agent/ota/1.1.95/TrilanAgentService.exe?m=")
    assert r.url_tray_espelho and "TrilanAgentTray.exe" in r.url_tray_espelho


def test_segunda_oferta_da_mesma_versao_vai_pela_copia(db):
    maquina = _Maquina()
    primeira = _checar(db, maquina)
    ota._ultima_oferta_atualizacao.clear()                      # passou 1 h e ele ainda está na versão antiga
    segunda = _checar(db, maquina)
    assert primeira.url_service.startswith("https://gh/")
    assert segunda.url_service == segunda.url_service_espelho   # agente antigo só conhece a url_service
    assert segunda.url_tray == segunda.url_tray_espelho


def test_sem_https_nao_oferece_copia(db):
    r = _checar(db, _Maquina(), pedido=_pedido(proto="http"))
    assert r.url_service_espelho is None and r.url_service.startswith("https://gh/")


def _baixar(db, url_espelho):
    caminho, consulta = url_espelho.split("/api/v1/agent/ota/")[1].split("?")
    versao, arquivo = caminho.split("/")
    params = dict(p.split("=") for p in consulta.split("&"))
    return ota.baixar_copia_da_versao(versao, arquivo, m=params["m"], t=params["t"], db=db)


class _Resposta:
    def __init__(self, dados):
        self.dados = dados

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def raise_for_status(self):
        pass

    def iter_content(self, chunk_size):
        yield self.dados


def test_copia_baixa_do_github_uma_vez_e_confere_o_hash(db):
    r = _checar(db, _Maquina(), plataforma="windows7")
    with mock.patch.object(ota.requests, "get", return_value=_Resposta(SERVICE_W7)) as baixar:
        resposta = _baixar(db, r.url_service_espelho)
        assert Path(resposta.path).read_bytes() == SERVICE_W7
        _baixar(db, r.url_service_espelho)                      # segunda máquina: sai do que ficou guardado
    assert baixar.call_count == 1
    assert baixar.call_args[0][0] == "https://gh/1.1.95/TrilanAgentService-win7.exe"


def test_copia_com_hash_diferente_nao_e_servida(db):
    r = _checar(db, _Maquina())
    with mock.patch.object(ota.requests, "get", return_value=_Resposta(b"adulterado")):
        with pytest.raises(HTTPException) as erro:
            _baixar(db, r.url_service_espelho)
    assert erro.value.status_code == 502
    assert not list((ota.PASTA_ESPELHO / "1.1.95").glob("*"))


def test_copia_com_assinatura_errada_ou_arquivo_estranho_da_404(db):
    m = str(uuid.uuid4())
    for versao, arquivo, t in (("1.1.95", "TrilanAgentService.exe", "errada"),
                               ("1.1.95", "agent.conf", ota._assinatura(m, "1.1.95", "agent.conf")),
                               ("1.1.94", "TrilanAgentTray.exe", ota._assinatura(m, "1.1.94", "TrilanAgentTray.exe"))):
        with pytest.raises(HTTPException) as erro:
            ota.baixar_copia_da_versao(versao, arquivo, m=m, t=t, db=db)
        assert erro.value.status_code == 404
