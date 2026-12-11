"""Coleta periódica do estado dos PABX Issabel (ramais, troncos, filas e saúde), enviada a `/agent/pabx/status`.

Desde a 1.1.86 a leitura é de 30 em 30 s (antes, 3 min), como a das OLTs:
- reaproveita a sessão web entre os ciclos (um login por coleta encheria a auditoria do Issabel);
- ramais, troncos, registros e filas (comandos `show` do Asterisk, leves) a cada ciclo; memória, disco e relógio (três
  telas do painel) guardados por VALIDADE_SAUDE_S; aparelho de cada ramal e lista de backups, por 6 h;
- PABX lento: o intervalo é o dobro do tempo da última leitura, até 5 min, para nunca emendar uma leitura na outra;
- leitura pedida (painel ou IA, pelo "Testar conexão") tem prioridade: nunca roda junto com a periódica no mesmo
  equipamento, e a periódica pula o equipamento lido há menos de INTERVALO_PABX_S.
Com usuário ou senha recusados, espera antes de tentar de novo, para o Fail2Ban do PABX não banir o agente.
`config_extra.monitorar = false` desliga a leitura de um equipamento."""
import hashlib
import logging
import threading
import time
from typing import Any, Callable, Dict, List, Optional

import requests

from src.core.config import parse_config_extra
from src.pabx import issabel, issabel_status

INTERVALO_PABX_S = 30            # leitura periódica (mínimo)
INTERVALO_PABX_MAX_S = 300       # PABX muito lento: no máximo uma leitura a cada 5 min
INTERVALO_SEM_PABX_S = 300       # máquina sem PABX monitorado: só confere o cadastro de novo
ESPERA_INICIAL_S = 105
ESPERA_SENHA_RECUSADA_S = 30 * 60
VALIDADE_SAUDE_S = 5 * 60        # memória, disco e relógio (o servidor aceita relógio lido há até 10 min)
VALIDADE_APARELHO_S = 6 * 3600
VALIDADE_BACKUPS_S = 6 * 3600          # a tela de backups do Issabel abre cada arquivo: não ler a cada ciclo
MAX_APARELHOS_POR_CICLO = 30

_sessoes: Dict[str, requests.Session] = {}
_recusadas: Dict[str, float] = {}
_aparelhos: Dict[tuple, tuple] = {}    # (chave, ramal, ip) -> (lido_em, texto)
_backups: Dict[str, tuple] = {}        # chave -> (lido_em, dados)
_saudes: Dict[str, tuple] = {}         # chave -> (lido_em, saude)
_lock = threading.Lock()
_ocupado: Dict[str, threading.Lock] = {}   # equipamento -> trava (nunca duas leituras juntas no mesmo PABX)
_lida_em: Dict[str, float] = {}            # equipamento -> monotonic do fim da última leitura
_ultimo: Dict[str, Dict[str, Any]] = {}    # equipamento -> resultado da última leitura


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


def _saude_guardada(chave: str) -> Optional[dict]:
    """Saúde lida há menos de VALIDADE_SAUDE_S, com a idade do relógio somada (o servidor desconta)."""
    guardado = _saudes.get(chave)
    if not guardado:
        return None
    idade = time.monotonic() - guardado[0]
    if idade >= VALIDADE_SAUDE_S:
        return None
    saude = dict(guardado[1])
    if "relogio_lido_ha_s" in saude:
        saude["relogio_lido_ha_s"] = int(saude["relogio_lido_ha_s"] + idade)
    return saude


def _ler_com_sessao(chave: str, host: str, usuario: str, senha: str) -> Dict[str, Any]:
    reaproveitada = chave in _sessoes
    sessao = _sessoes.get(chave) or _entrar(chave, host, usuario, senha)
    try:
        guardada = _saude_guardada(chave)
        dados = issabel_status.ler_pabx(sessao, host, _leitor_de_aparelho(chave, sessao, host),
                                        _leitor_de_backups(chave, sessao, host), saude_guardada=guardada)
        if guardada is None and dados["saude"]:
            _saudes[chave] = (time.monotonic(), dict(dados["saude"]))
        return dados
    except issabel_status.SessaoExpirada:
        _sessoes.pop(chave, None)
        sessao.close()
        if not reaproveitada:
            raise
        return _ler_com_sessao(chave, host, usuario, senha)


def _trava(chave: str) -> threading.Lock:
    with _lock:
        return _ocupado.setdefault(chave, threading.Lock())


def coletar_pabx(eq: dict, periodico: bool = False, agora: Callable[[], float] = time.monotonic) -> Optional[Dict[str, Any]]:
    """Estado de um equipamento PABX ou {'nome', 'erro'} (o servidor mantém a última leitura boa).

    `periodico`: leitura do ciclo automático; devolve None (pula) se o equipamento está sendo lido ou foi lido há
    menos de INTERVALO_PABX_S. A leitura pedida espera a que estiver em andamento e, se ela terminou depois do
    pedido, usa o resultado dela sem ler de novo."""
    chave_eq = str(eq.get("id") or eq.get("name") or "")
    trava = _trava(chave_eq)
    if periodico:
        if agora() - _lida_em.get(chave_eq, float("-inf")) < INTERVALO_PABX_S or not trava.acquire(blocking=False):
            return None
    else:
        pedido_em = agora()
        trava.acquire()
        if _lida_em.get(chave_eq, float("-inf")) >= pedido_em and chave_eq in _ultimo:
            trava.release()
            return _ultimo[chave_eq]
    try:
        resultado = _ler_equipamento(eq)
        _ultimo[chave_eq] = resultado
        return resultado
    finally:
        _lida_em[chave_eq] = agora()
        trava.release()


def _ler_equipamento(eq: dict) -> Dict[str, Any]:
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


def coletar_status_pabx(equipamentos: list, coletar: Optional[Callable] = None,
                        periodico: bool = False) -> List[Dict[str, Any]]:
    """Lista para `/agent/pabx/status`, um item por PABX ativo e monitorado (na periódica, sem os pulados).
    `coletar` é injetável (teste)."""
    resultado = []
    for eq in equipamentos or []:
        try:
            if eh_pabx_monitorado(eq):
                item = coletar(eq) if coletar else coletar_pabx(eq, periodico=periodico)
                if item is not None:
                    resultado.append(item)
        except Exception as e:
            logging.warning(f"Erro ao coletar o status do PABX {eq.get('name')}: {e.__class__.__name__}")
    return resultado


def proxima_espera(duracao_s: float, tem_pabx: bool) -> int:
    """Segundos até a próxima leitura periódica."""
    if not tem_pabx:
        return INTERVALO_SEM_PABX_S
    return int(min(INTERVALO_PABX_MAX_S, max(INTERVALO_PABX_S, 2 * duracao_s)))


def ciclo_periodico(obter_equipamentos: Callable[[], list], enviar: Callable[[list], Any],
                    relogio: Callable[[], float] = time.monotonic, coletar: Optional[Callable] = None) -> int:
    """Uma rodada da leitura periódica. Devolve os segundos até a próxima."""
    equipamentos = obter_equipamentos()
    inicio = relogio()
    lista = (coletar or coletar_status_pabx)(equipamentos, periodico=True)
    if lista:
        enviar(lista)
    return proxima_espera(relogio() - inicio, any(eh_pabx_monitorado(e) for e in equipamentos or []))
