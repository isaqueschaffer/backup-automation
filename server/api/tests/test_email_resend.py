"""Envio de e-mail pelo Resend (API HTTP) com o SMTP de reserva."""
import base64
from email.message import EmailMessage
from email.utils import make_msgid

import pytest

from services import email_service

# test_email_offline_images troca _smtp_config/_smtp_send do módulo sem restaurar: guarda as originais na coleta
_ORIGINAIS = {n: getattr(email_service, n) for n in ("_smtp_config", "_smtp_send", "_smtp_send_puro", "_smtp_config_puro")}


@pytest.fixture(autouse=True)
def _funcoes_originais(monkeypatch):
    for nome, funcao in _ORIGINAIS.items():
        monkeypatch.setattr(email_service, nome, funcao)


class _Resp:
    def __init__(self, status, corpo=None):
        self.status_code = status
        self._corpo = corpo or {}
        self.text = str(self._corpo)

    def json(self):
        return self._corpo


def _mensagem(com_anexo=True, resposta=False):
    msg = EmailMessage()
    msg["Message-ID"] = make_msgid()
    msg["From"] = "Trilan <backups@trilan.com.br>"
    msg["To"] = "a@b.com"
    msg["Subject"] = "Relatório"
    if resposta:
        msg["In-Reply-To"] = "<pai@x>"
        msg["References"] = "<pai@x>"
    email_service._set_body(msg, "Olá " + email_service._b("mundo"))
    if com_anexo:
        msg.add_attachment(b"\xff\xd8jpeg", maintype="image", subtype="jpeg", filename="cam1.jpg")
    return msg


def _cfg_resend(smtp=None):
    return {"provider": "resend", "api_key": "re_teste", "email": "backups@trilan.com.br",
            "server": "api.resend.com", "port": 443, "password": None, "smtp": smtp}


def test_payload_tem_texto_html_anexo_e_encadeamento():
    payload = email_service._payload_resend(_mensagem(resposta=True), ["a@b.com"])
    assert payload["from"] == "Trilan <backups@trilan.com.br>"
    assert payload["to"] == ["a@b.com"]
    assert payload["subject"] == "Relatório"
    assert "Olá mundo" in payload["text"]
    assert "<b>mundo</b>" in payload["html"]
    assert payload["attachments"] == [{"filename": "cam1.jpg", "content": base64.b64encode(b"\xff\xd8jpeg").decode()}]
    assert payload["headers"]["In-Reply-To"] == "<pai@x>"
    assert "Message-ID" in payload["headers"]


def test_html_do_corpo_nao_depende_de_white_space():
    """Outlook desktop ignora `white-space:pre-wrap`: quebras e recuos precisam estar no HTML."""
    msg = EmailMessage()
    email_service._set_body(msg, "linha 1\n  recuada " + email_service._b("forte") + "\r\nlinha 3 <x>")
    html_corpo = msg.get_body(preferencelist=("html",)).get_content()
    assert "white-space" not in html_corpo
    assert "linha 1<br>" in html_corpo
    assert "&nbsp;&nbsp;recuada <b>forte</b><br>" in html_corpo
    assert "linha 3 &lt;x&gt;" in html_corpo
    assert "linha 1\n  recuada forte\nlinha 3 <x>" in msg.get_body(preferencelist=("plain",)).get_content()


def test_envia_pelo_resend_com_chave_e_idempotencia(monkeypatch):
    chamadas = []

    def _post(url, json, headers, timeout):
        chamadas.append((url, json, headers))
        return _Resp(200, {"id": "abc"})

    monkeypatch.setattr(email_service.requests, "post", _post)
    assert email_service._smtp_send(_mensagem(), _cfg_resend(), ["a@b.com"]) is True
    url, _json, headers = chamadas[0]
    assert url == email_service.RESEND_URL
    assert headers["Authorization"] == "Bearer re_teste"
    assert headers["Idempotency-Key"]


def test_erro_de_dados_nao_repete_e_cai_no_smtp(monkeypatch):
    tentativas = []
    monkeypatch.setattr(email_service.requests, "post", lambda *a, **k: tentativas.append(1) or _Resp(422, {"message": "x"}))
    enviados = []
    monkeypatch.setattr(email_service, "_smtp_send_puro", lambda msg, cfg, para: enviados.append((msg["From"], cfg)) or True)
    smtp = {"server": "smtp.x", "port": 587, "email": "smtp@trilan.com.br", "password": "p"}
    assert email_service._smtp_send(_mensagem(), _cfg_resend(smtp), ["a@b.com"]) is True
    assert len(tentativas) == 1
    assert enviados == [("smtp@trilan.com.br", smtp)]


def test_429_repete_e_sem_reserva_devolve_falso(monkeypatch):
    tentativas = []
    monkeypatch.setattr(email_service.requests, "post", lambda *a, **k: tentativas.append(1) or _Resp(429))
    monkeypatch.setattr(email_service.time, "sleep", lambda s: None)
    assert email_service._smtp_send(_mensagem(), _cfg_resend(), ["a@b.com"]) is False
    assert len(tentativas) == 3


def test_config_prefere_resend_e_guarda_smtp_de_reserva(monkeypatch):
    smtp = {"server": "smtp.x", "port": 587, "email": "smtp@trilan.com.br", "password": "p"}
    monkeypatch.setattr(email_service, "_smtp_config_puro", lambda db: smtp)
    monkeypatch.setattr(email_service.settings, "RESEND_API_KEY", "re_teste")
    monkeypatch.setattr(email_service.settings, "RESEND_FROM", "")
    cfg = email_service._smtp_config(None)
    assert cfg["provider"] == "resend"
    assert cfg["email"] == "smtp@trilan.com.br"  # sem RESEND_FROM, usa o remetente do SMTP
    assert cfg["smtp"] is smtp

    monkeypatch.setattr(email_service.settings, "RESEND_FROM", "Trilan <backups@trilan.com.br>")
    assert email_service._smtp_config(None)["email"] == "Trilan <backups@trilan.com.br>"


def test_config_sem_chave_usa_so_smtp(monkeypatch):
    smtp = {"server": "smtp.x", "port": 587, "email": "smtp@trilan.com.br", "password": "p"}
    monkeypatch.setattr(email_service, "_smtp_config_puro", lambda db: smtp)
    monkeypatch.setattr(email_service.settings, "RESEND_API_KEY", None)
    assert email_service._smtp_config(None) is smtp


def test_config_resend_sem_remetente_nem_smtp_devolve_none(monkeypatch):
    monkeypatch.setattr(email_service, "_smtp_config_puro", lambda db: None)
    monkeypatch.setattr(email_service.settings, "RESEND_API_KEY", "re_teste")
    monkeypatch.setattr(email_service.settings, "RESEND_FROM", None)
    assert email_service._smtp_config(None) is None
