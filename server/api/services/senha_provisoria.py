"""E-mail com a senha provisória de um usuário (cadastro, redefinição da senha ou troca do e-mail; desde 17/12/2026).

Sai na hora (não entra no resumo diário das notificações), pelo mesmo envio dos outros e-mails (Resend, com o SMTP
de reserva). Falha no envio não desfaz o cadastro: a tela mostra a senha a quem cadastrou e avisa que o e-mail não
saiu. A senha nunca vai para o log.
"""
import html
import logging
from email.message import EmailMessage
from email.utils import make_msgid

from sqlalchemy.orm import Session

from config import settings
from models import Usuario
from services.email_service import _clean_recipients, _smtp_config, _smtp_send

logger = logging.getLogger(__name__)

MOTIVOS = {
    "novo": "Seu acesso ao painel Trilan Integrations foi criado.",
    "redefinida": "A sua senha do painel Trilan Integrations foi redefinida por um administrador.",
    "email": "O e-mail do seu acesso ao painel Trilan Integrations foi alterado e a senha foi redefinida.",
}


def montar_mensagem(usuario: Usuario, senha: str, motivo: str, remetente: str) -> EmailMessage:
    painel = (settings.PAINEL_URL or "").rstrip("/")
    abertura = MOTIVOS.get(motivo, MOTIVOS["novo"])
    texto = (
        f"Olá, {usuario.nome}.\n\n{abertura}\n\n"
        f"Endereço: {painel}\nE-mail: {usuario.email}\nSenha provisória: {senha}\n\n"
        "No primeiro acesso o painel pede que você crie uma senha nova (mínimo de 10 caracteres).\n"
        "Se você não esperava este e-mail, avise o administrador da sua conta.\n"
    )
    corpo = (
        f"<p>Olá, {html.escape(usuario.nome)}.</p><p>{html.escape(abertura)}</p>"
        f"<p>Endereço: <a href=\"{html.escape(painel)}\">{html.escape(painel)}</a><br>"
        f"E-mail: {html.escape(usuario.email)}<br>"
        f"Senha provisória: <strong style=\"font-family:monospace;font-size:15px\">{html.escape(senha)}</strong></p>"
        "<p>No primeiro acesso o painel pede que você crie uma senha nova (mínimo de 10 caracteres).</p>"
        "<p style=\"color:#666;font-size:12px\">Se você não esperava este e-mail, avise o administrador da sua conta.</p>"
    )
    msg = EmailMessage()
    msg["Subject"] = "Seu acesso ao painel Trilan Integrations"
    msg["From"] = remetente
    msg["To"] = usuario.email
    msg["Message-ID"] = make_msgid()
    msg.set_content(texto)
    msg.add_alternative(corpo, subtype="html")
    return msg


def enviar_senha_provisoria(db: Session, usuario: Usuario, senha: str, motivo: str = "novo") -> bool:
    """Manda a senha provisória ao e-mail do usuário. True se saiu; False sem envio configurado ou com falha."""
    cfg = _smtp_config(db)
    para = _clean_recipients([usuario.email])
    if not cfg or not para:
        return False
    try:
        ok = bool(_smtp_send(montar_mensagem(usuario, senha, motivo, cfg["email"]), cfg, para))
    except Exception as exc:  # noqa: BLE001 - o cadastro segue; a tela avisa
        logger.warning(f"[Senha provisória] Falha ao enviar para {usuario.email}: {exc.__class__.__name__}")
        return False
    if not ok:
        logger.warning(f"[Senha provisória] O e-mail para {usuario.email} não saiu.")
    return ok
