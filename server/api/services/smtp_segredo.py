"""Senha do SMTP guardada cifrada (Fernet) na tabela `settings` (chave `smtp_password`).

Antes (item 6.8 do relatório de conformidade de 14/12/2026) ela ficava em texto puro. Agora:
- a rota PUT /settings grava com `cifrar_senha_smtp`;
- quem envia e-mail lê com `obter_senha_smtp(db)`, que também aceita o valor legado em texto puro;
- `migrar_senha_smtp(db)` roda na partida da API e cifra o valor legado (idempotente).
"""
import logging
from typing import Optional

from cryptography.fernet import InvalidToken
from sqlalchemy.orm import Session

from config import settings
from models import Setting
from services.crypto_service import decrypt, encrypt, parece_fernet

logger = logging.getLogger(__name__)

CHAVE = "smtp_password"


def cifrar_senha_smtp(senha: str) -> str:
    """Valor para gravar em `settings.smtp_password`."""
    return encrypt(senha)


def _abrir(valor: str) -> Optional[str]:
    """Senha em claro. Valor legado (texto puro) volta como está. Valor que parece Fernet mas nenhuma chave abre
    (chave perdida) devolve None, para não mandar o texto cifrado ao servidor SMTP como se fosse a senha."""
    try:
        return decrypt(valor)
    except InvalidToken:
        if parece_fernet(valor):
            logger.error("Senha do SMTP gravada não abre com FERNET_KEY nem com FERNET_KEYS_ANTIGAS; "
                         "regrave a senha em Configurações.")
            return None
        return valor


def obter_senha_smtp(db: Session) -> Optional[str]:
    """Senha do SMTP em claro: a da tabela settings (decifrada) ou, se não houver, a variável SMTP_PASSWORD."""
    linha = db.query(Setting).filter_by(key=CHAVE).first()
    if linha is not None and linha.value:
        senha = _abrir(linha.value)
        if senha:
            return senha
    return settings.SMTP_PASSWORD


def migrar_senha_smtp(db: Session) -> bool:
    """Cifra a senha do SMTP que ainda está em texto puro. Idempotente. Devolve True se gravou algo. Não mexe em
    valor que já abre nem em valor que parece Fernet (cifrado com chave desconhecida)."""
    linha = db.query(Setting).filter_by(key=CHAVE).first()
    if linha is None or not linha.value:
        return False
    try:
        decrypt(linha.value)
        return False
    except InvalidToken:
        pass
    if parece_fernet(linha.value):
        logger.warning("Senha do SMTP parece cifrada com uma chave desconhecida; mantida como está.")
        return False
    linha.value = encrypt(linha.value)
    db.commit()
    return True
