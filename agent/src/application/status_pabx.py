"""Coleta periódica do estado dos PABX Issabel (ramais, troncos, filas e saúde), enviada a `/agent/pabx/status`.

Reaproveita a sessão web entre os ciclos (um login por coleta encheria a auditoria do Issabel) e, com usuário ou senha
recusados, espera antes de tentar de novo, para o Fail2Ban do PABX não banir o agente. `config_extra.monitorar = false`
desliga a leitura de um equipamento."""
import hashlib
import logging
import time
from typing import Any, Callable, Dict, List, Optional

import requests

from src.core.config import parse_config_extra
from src.pabx import issabel, issabel_status

INTERVALO_PABX_S = 180
ESPERA_SENHA_RECUSADA_S = 30 * 60
VALIDADE_APARELHO_S = 6 * 3600
VALIDADE_BACKUPS_S = 6 * 3600          # a tela de backups do Issabel abre cada arquivo: não ler a cada ciclo
MAX_APARELHOS_POR_CICLO = 30

_sessoes: Dict[str, requests.Session] = {}
_recusadas: Dict[str, float] = {}
_aparelhos: Dict[tuple, tuple] = {}    # (chave, ramal, ip) -> (lido_em, texto)
_backups: Dict[str, tuple] = {}        # chave -> (lido_em, dados)


def eh_pabx_monitorado(eq: dict) -> bool:
    return (bool(eq.get("active", True)) and (eq.get("tipo") or "").upper() == "PABX"
            and parse_config_extra(eq).get("monitorar", True) is not False)


def _chave(host: str, usuario: str, senha: str) -> str:
    return hashlib.sha256(f"{host}\0{usuario}\0{senha}".encode("utf-8")).hexdigest()


def _entrar(chave: str, host: str, usuario: str, senha: str) -> requests.Session:
    s = issabel._nova_sessao(host)
    if not issabel.login(s, host, usuario, senha):
        s.close()
        _recusadas[chave] = time.monotonic()
        raise issabel.ErroPabx("o Issabel recusou o usuário ou a senha")
    _recusadas.pop(chave, None)
    _sessoes[chave] = s
    return s


def _leitor_de_aparelho(chave: str, sessao: requests.Session, host: str) -> Callable:
    restantes = [MAX_APARELHOS_POR_CICLO]

    def ler(numero: str, ip: Optional[str]) -> Optional[str]:
        guardado = _aparelhos.get((chave, numero, ip))
        if guardado and time.monotonic() - guardado[0] < VALIDADE_APARELHO_S:
            return guardado[1]
        if restantes[0] <= 0 or not numero.replace("-", "").replace("_", "").isalnum():
            return guardado[1] if guardado else None
        restantes[0] -= 1
        texto = issabel_status.ler_aparelho(issabel_status.comando(sessao, host, f"sip show peer {numero}"))
        _aparelhos[(chave, numero, ip)] = (time.monotonic(), texto)
        return texto

    return ler


def _leitor_de_backups(chave: str, sessao: requests.Session, host: str) -> Callable:
    def ler() -> Optional[dict]:
        guardado = _backups.get(chave)
        if guardado and time.monotonic() - guardado[0] < VALIDADE_BACKUPS_S:
            return guardado[1]
        dados = issabel_status.backups_guardados(sessao, host)
        if dados is not None:
            _backups[chave] = (time.monotonic(), dados)
        return dados

    return ler


def _ler_com_sessao(chave: str, host: str, usuario: str, senha: str) -> Dict[str, Any]:
    reaproveitada = chave in _sessoes
    sessao = _sessoes.get(chave) or _entrar(chave, host, usuario, senha)
    try:
        return issabel_status.ler_pabx(sessao, host, _leitor_de_aparelho(chave, sessao, host),
                                       _leitor_de_backups(chave, sessao, host))
    except issabel_status.SessaoExpirada:
        _sessoes.pop(chave, None)
        sessao.close()
        if not reaproveitada:
            raise
        return _ler_com_sessao(chave, host, usuario, senha)


def coletar_pabx(eq: dict) -> Dict[str, Any]:
    """Estado de um equipamento PABX ou {'nome', 'erro'} (o servidor mantém a última leitura boa)."""
    nome = eq.get("name")
    ip, usuario, senha = (eq.get("ip") or "").strip(), eq.get("username") or "", eq.get("password") or ""
    if not ip or not usuario or not senha:
        return {"nome": nome, "erro": "IP, usuário ou senha do PABX não informados"}
    host = issabel._url_base(ip.rstrip("/"))
    chave = _chave(host, usuario, senha)
    recusada = _recusadas.get(chave)
    if recusada is not None and time.monotonic() - recusada < ESPERA_SENHA_RECUSADA_S:
        return {"nome": nome, "erro": "o Issabel recusou o usuário ou a senha"}
    try:
        dados = _ler_com_sessao(chave, host, usuario, senha)
    except Exception as e:
        _sessoes.pop(chave, None)
        return {"nome": nome, "erro": issabel.motivo_da_falha(e)}
    return {"nome": nome, "erro": None, **dados}


def coletar_status_pabx(equipamentos: list, coletar: Optional[Callable] = None) -> List[Dict[str, Any]]:
    """Lista para `/agent/pabx/status`, um item por PABX ativo e monitorado. `coletar` é injetável (teste)."""
    resultado = []
    for eq in equipamentos or []:
        try:
            if eh_pabx_monitorado(eq):
                resultado.append((coletar or coletar_pabx)(eq))
        except Exception as e:
            logging.warning(f"Erro ao coletar o status do PABX {eq.get('name')}: {e.__class__.__name__}")
    return resultado
