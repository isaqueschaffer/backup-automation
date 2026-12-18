"""Criptografia Fernet das senhas guardadas no banco (REGRA-004), com suporte à rotação da chave.

`FERNET_KEY` é a chave atual: tudo que é gravado é cifrado com ela. `FERNET_KEYS_ANTIGAS` (opcional, separadas por
vírgula) lista chaves aposentadas: só servem para DECIFRAR o que ainda foi gravado com elas (MultiFernet). Para
trocar a chave sem perder senhas, ver o procedimento no topo de `tools/recifrar_segredos.py`.
"""
from typing import List, Optional

from cryptography.fernet import Fernet, InvalidToken, MultiFernet

from config import settings

_primaria: Fernet
_multi: MultiFernet


def _lista_antigas(bruto: Optional[str]) -> List[str]:
    return [k.strip() for k in (bruto or "").split(",") if k.strip()]


def recarregar_chaves(atual: Optional[str] = None, antigas: Optional[List[str]] = None) -> None:
    """(Re)monta os objetos Fernet. Sem argumentos, lê `FERNET_KEY` e `FERNET_KEYS_ANTIGAS` da configuração.
    Os argumentos existem para os testes. Chave inválida levanta ValueError na partida (falha cedo e alto)."""
    global _primaria, _multi
    chave_atual = atual if atual is not None else settings.FERNET_KEY
    chaves_antigas = antigas if antigas is not None else _lista_antigas(settings.FERNET_KEYS_ANTIGAS)
    _primaria = Fernet(chave_atual.encode() if isinstance(chave_atual, str) else chave_atual)
    outras = [Fernet(k.encode() if isinstance(k, str) else k) for k in chaves_antigas]
    _multi = MultiFernet([_primaria, *outras])


recarregar_chaves()


def encrypt(plaintext: str) -> str:
    """Cifra um valor (ex.: senha do NVR) para guardar no banco, sempre com a chave atual."""
    return _multi.encrypt(plaintext.encode()).decode()


def decrypt(ciphertext: str) -> str:
    """Decifra um valor do banco com a chave atual ou, se foi gravado antes de uma troca, com uma das antigas."""
    return _multi.decrypt(ciphertext.encode()).decode()


def precisa_recifrar(ciphertext: str) -> bool:
    """True se o valor NÃO abre com a chave atual (foi gravado com uma chave antiga). Levanta InvalidToken se não
    abre com nenhuma das chaves (texto puro legado ou chave perdida)."""
    try:
        _primaria.decrypt(ciphertext.encode())
        return False
    except InvalidToken:
        _multi.decrypt(ciphertext.encode())  # InvalidToken aqui = nenhuma chave serve
        return True


def recifrar(ciphertext: str) -> str:
    """Devolve o mesmo valor cifrado com a chave atual (MultiFernet.rotate). Não abre com nenhuma chave = InvalidToken."""
    return _multi.rotate(ciphertext.encode()).decode()


def parece_fernet(valor: Optional[str]) -> bool:
    """Heurística: todo token Fernet (versão 0x80) começa com `gAAAAA` em base64. Serve para não tratar como texto
    puro um valor cifrado com uma chave que se perdeu."""
    return bool(valor) and valor.startswith("gAAAAA")
