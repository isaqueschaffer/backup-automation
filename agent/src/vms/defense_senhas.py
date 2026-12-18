"""
Senhas das câmeras e gravadores lidas do próprio Intelbras Defense IA.
A árvore de dispositivos traz `userName` e `password` cifrada (AES-CBC); a chave vem no login, cifrada com a chave
pública que o agente envia. As senhas ficam SÓ na memória: não vão para disco, log nem para o servidor. Valem para os
testes de imagem das câmeras da Galeria; sem senha do Defense (ou se a câmera a recusar), vale a da Galeria.
"""
from __future__ import annotations

import base64
import logging
from typing import Callable, Optional

from Crypto.Cipher import AES, PKCS1_v1_5
from Crypto.PublicKey import RSA
from Crypto.Util.Padding import unpad

_chave_rsa = None
_senhas: dict = {}     # ip -> (usuário, senha)
_recusadas: set = set()  # (ip, usuário, senha) que a câmera já recusou: não repetir (bloqueio do usuário)


def _rsa():
    global _chave_rsa
    if _chave_rsa is None:  # gerar custa cerca de um segundo: uma vez por processo
        _chave_rsa = RSA.generate(2048)
    return _chave_rsa


def chave_publica() -> str:
    """Chave pública (DER em base64) para o campo `publicKey` do login."""
    return base64.b64encode(_rsa().publickey().export_key("DER")).decode("ascii")


def _segredo(login: dict, nome: str) -> Optional[bytes]:
    cifrado = login.get(nome) or (login.get("data") or {}).get(nome)
    if not isinstance(cifrado, str) or not cifrado:
        return None
    return PKCS1_v1_5.new(_rsa()).decrypt(base64.b64decode(cifrado), None)


def _dispositivos(obj):
    if isinstance(obj, dict):
        if obj.get("password"):
            yield obj
        obj = list(obj.values())
    if isinstance(obj, list):
        for item in obj:
            yield from _dispositivos(item)


def guardar_senhas(login: dict, arvore) -> int:
    """Decifra e guarda por IP as senhas da árvore. Retorna quantos IPs; 0 se o Defense não entregou a chave.
    Nunca levanta: a leitura das câmeras não depende disto."""
    try:
        chave, vetor = _segredo(login, "secretKey"), _segredo(login, "secretVector")
        if not chave or not vetor:
            return 0
        lidas: dict = {}
        for dev in _dispositivos(arvore):
            ip = str(dev.get("deviceIp") or dev.get("ip") or "").strip()
            if not ip:
                continue
            try:
                cifra = AES.new(chave, AES.MODE_CBC, vetor)
                senha = unpad(cifra.decrypt(bytes.fromhex(dev["password"])), AES.block_size).decode("utf-8")
            except (ValueError, TypeError):
                continue
            if senha and senha.isprintable():
                lidas.setdefault(ip, set()).add((str(dev.get("userName") or "").strip() or "admin", senha))
        for ip, credenciais in lidas.items():
            if len(credenciais) == 1:
                _senhas[ip] = next(iter(credenciais))
            else:  # mesmo IP com acessos diferentes: não há como saber qual é o certo
                _senhas.pop(ip, None)
        return len(lidas)
    except Exception as e:
        # Só o tipo do erro: a mensagem poderia carregar pedaço de senha ou chave
        logging.debug(f"  [DEFENSE] Não foi possível ler as senhas dos dispositivos ({type(e).__name__}).")
        return 0


def testar_com_senha_do_defense(task: dict, testar: Callable[[dict], dict]) -> dict:
    """Roda `testar(task)` com o usuário e a senha do Defense para o IP, se conhecidos. Uma tentativa só: se a câmera
    recusar, as próximas usam a senha da Galeria."""
    ip = str(task.get("ip") or "").strip()
    credencial = _senhas.get(ip)
    if not credencial or (ip, *credencial) in _recusadas:
        return testar(task)
    resultado = testar({**task, "username": credencial[0], "password": credencial[1]})
    if not resultado.get("success") and "recusad" in (resultado.get("error_message") or "").lower():
        _recusadas.add((ip, *credencial))
    return resultado
