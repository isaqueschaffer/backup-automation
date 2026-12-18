"""Coleta periodica do status das OLTs (ONUs, e sinal optico quando disponivel) cadastradas para monitorar
(UNM2000 por Telnet, VSOL por HTTP, Huawei por SSH).

Desde a 1.1.82 a leitura periodica e de 30 em 30 s (antes, 5 min), com tres cuidados:
- OLT lenta: o intervalo e o dobro do tempo da ultima leitura (uma OLT com ~200 ONUs leva ~30 s), ate 5 min, para
  nunca emendar uma leitura na outra nem logar na OLT sem parar;
- leitura pedida (painel ou IA, pelo "Testar conexao") tem prioridade: a periodica nao roda junto com ela no mesmo
  equipamento e pula o equipamento lido ha menos de INTERVALO_OLT_S;
- os nomes das ONUs (banco da UNM2000) ficam guardados por NOMES_VALIDADE_S na leitura periodica.
"""
import logging
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

from src.core.config import parse_config_extra

INTERVALO_OLT_S = 30          # leitura periodica (minimo)
INTERVALO_OLT_MAX_S = 300     # OLT muito lenta: no maximo uma leitura a cada 5 min (o intervalo de antes)
INTERVALO_SEM_OLT_S = 300     # maquina sem OLT cadastrada: so confere o cadastro de novo
NOMES_VALIDADE_S = 600

_lock = threading.Lock()
_ocupado: Dict[str, threading.Lock] = {}        # equipamento -> trava (nunca duas leituras juntas na mesma OLT)
_lida_em: Dict[str, float] = {}                 # equipamento -> monotonic do fim da ultima leitura
_ultimo: Dict[str, Dict[str, Any]] = {}         # equipamento -> resultado da ultima leitura
_nomes_cache: Dict[tuple, Tuple[float, Dict[str, str]]] = {}


CONFIG_VALIDADE_S = 120      # a leitura periodica rele o cadastro (GET /agent/config) no maximo a cada 2 min
ESPERA_INICIAL_S = 60


class CadastroGuardado:
    """Equipamentos do /agent/config guardados por CONFIG_VALIDADE_S (a leitura de 30 s nao pede a config toda vez)."""

    def __init__(self, buscar, validade_s: float = CONFIG_VALIDADE_S, relogio=time.monotonic):
        self._buscar, self._validade, self._relogio = buscar, validade_s, relogio
        self._lido_em = None
        self._valor: list = []

    def __call__(self) -> list:
        agora = self._relogio()
        if self._lido_em is None or agora - self._lido_em >= self._validade:
            self._valor = self._buscar() or []
            self._lido_em = agora
        return self._valor


def ciclo_periodico(obter_equipamentos, enviar, relogio=time.monotonic, coletar=None) -> int:
    """Uma rodada da leitura periodica. Devolve os segundos ate a proxima."""
    equipamentos = obter_equipamentos()
    inicio = relogio()
    lista = (coletar or coletar_status_olts)(equipamentos, periodico=True)
    if lista:
        enviar(lista)
    return proxima_espera(relogio() - inicio, tem_olt_ativa(equipamentos))


def proxima_espera(duracao_s: float, tem_olt: bool) -> int:
    """Segundos ate a proxima leitura periodica."""
    if not tem_olt:
        return INTERVALO_SEM_OLT_S
    return int(min(INTERVALO_OLT_MAX_S, max(INTERVALO_OLT_S, 2 * duracao_s)))


def tem_olt_ativa(equipamentos: list) -> bool:
    return any(_eh_olt_ativa(eq) for eq in equipamentos or [])


def _chave(eq: dict) -> str:
    return str(eq.get("id") or eq.get("name") or "")


def _trava(chave: str) -> threading.Lock:
    with _lock:
        return _ocupado.setdefault(chave, threading.Lock())


def esquecer_nomes() -> None:
    """Descarta os nomes guardados (o agente acabou de renomear uma ONU na UNM2000)."""
    _nomes_cache.clear()


def _nomes(cfg: dict, buscar_nomes, usar_cache: bool):
    """Nomes das ONUs; na leitura periodica, guardados por NOMES_VALIDADE_S (so quando vieram sem erro)."""
    from src.olt.unm_nomes import consultar_nomes
    chave = tuple(str(cfg.get(k) or "") for k in ("nomes_db_host", "nomes_db_usuario", "nomes_db_porta", "nomes_db_nome"))
    agora = time.monotonic()
    if usar_cache and buscar_nomes is None:
        guardado = _nomes_cache.get(chave)
        if guardado and agora - guardado[0] < NOMES_VALIDADE_S:
            return guardado[1], []
    nomes, erros = consultar_nomes(cfg, buscar_nomes)
    if not erros and buscar_nomes is None:
        _nomes_cache[chave] = (agora, nomes)
    return nomes, erros


def _fabricante_olt(eq: dict, cfg: dict) -> str:
    """Fabricante da OLT (mesma logica do backup, `processar_olt`): campo explicito ou, na falta
    dele, 'unm2000' quando houver `olts` configurado (compatibilidade com cadastros antigos)."""
    fabricante = (eq.get("fabricante") or cfg.get("fabricante_olt") or cfg.get("fabricante") or "").lower().strip()
    if not fabricante and cfg.get("olts"):
        fabricante = "unm2000"
    return fabricante


def _eh_olt_ativa(eq: dict) -> bool:
    return bool(eq.get("active", True)) and (eq.get("tipo") or "").upper() == "OLT"


def coletar_status_olts(
    equipamentos: list, coletar=None, buscar_nomes=None, coletar_vsol=None, coletar_huawei=None,
    periodico: bool = False, agora=time.monotonic,
) -> List[Dict[str, Any]]:
    """[{'nome': equipamento, 'olts': [{'nome', 'ip', ...status ou 'erro'}]}] das OLTs ativas:
    - UNM2000 (fabricante com 'unm'): uma ou mais OLTs por Telnet (`olts`, um IP por linha; usuario/senha/enable
      em `telnet_usuario`/`telnet_senha`/`telnet_enable`). `coletar(ip, usuario, senha, enable, porta)` e
      injetavel para teste.
    - VSOL (fabricante 'vsol'): a propria OLT do equipamento (IP/usuario/senha do cadastro), por HTTP.
      `coletar_vsol(equipamento)` e injetavel para teste.
    - Huawei (fabricante 'huawei'): a propria OLT do equipamento (IP/usuario/senha do cadastro), por SSH.
      `coletar_huawei(ip, usuario, senha, porta)` e injetavel para teste.
    `periodico`: leitura do ciclo automatico (pula equipamento com leitura em andamento ou lido ha pouco).
    A leitura pedida (teste de conexao) espera a que estiver em andamento no mesmo equipamento e usa o resultado
    dela, sem logar de novo na OLT.
    """
    resultado = []
    for eq in equipamentos or []:
        if not _eh_olt_ativa(eq):
            continue
        chave = _chave(eq)
        trava = _trava(chave)
        if periodico:
            if agora() - _lida_em.get(chave, float("-inf")) < INTERVALO_OLT_S or not trava.acquire(blocking=False):
                continue
        else:
            pedido_em = agora()
            trava.acquire()
            if _lida_em.get(chave, float("-inf")) >= pedido_em and chave in _ultimo:
                # Uma leitura terminou enquanto este pedido esperava: ela ja e "de agora"
                resultado.append(_ultimo[chave])
                trava.release()
                continue
        try:
            inicio = agora()
            item = _coletar_equipamento(eq, coletar, buscar_nomes, coletar_vsol, coletar_huawei, periodico)
            if item is not None:
                for olt in item.get("olts") or []:
                    olt.setdefault("duracao_s", round(agora() - inicio, 1))
                resultado.append(item)
                _ultimo[chave] = item
            else:
                _ultimo.pop(chave, None)
        finally:
            _lida_em[chave] = agora()
            trava.release()
    return resultado


def _coletar_equipamento(eq: dict, coletar, buscar_nomes, coletar_vsol, coletar_huawei,
                         periodico: bool) -> Optional[Dict[str, Any]]:
    from src.olt.unm_nomes import aplicar_nomes
    from src.olt.unm_telnet import PORTA_PADRAO, coletar_olt, parse_hosts
    coletar = coletar or coletar_olt
    try:
        cfg = parse_config_extra(eq)
        fabricante = _fabricante_olt(eq, cfg)
        if "vsol" in fabricante:
            from src.olt.vsol_status import coletar_vsol as _coletar_vsol
            vsol_fn = coletar_vsol or _coletar_vsol
            return {"nome": eq.get("name"), "olts": [{"nome": eq.get("name"), **vsol_fn(eq)}]}
        if "huawei" in fabricante:
            from src.olt.huawei_status import PORTA_PADRAO as PORTA_SSH_PADRAO, coletar_huawei as _coletar_huawei
            huawei_fn = coletar_huawei or _coletar_huawei
            ip = eq.get("ip")
            usuario = eq.get("username") or ""
            senha = eq.get("password") or ""
            try:
                porta = int(cfg.get("porta_ssh") or PORTA_SSH_PADRAO)
            except (TypeError, ValueError):
                porta = PORTA_SSH_PADRAO
            status = (
                {"ip": ip, "erro": "IP, usuario ou senha nao informados"}
                if not ip or not usuario or not senha else huawei_fn(ip, usuario, senha, porta)
            )
            return {"nome": eq.get("name"), "olts": [{"nome": eq.get("name"), "fabricante": "HUAWEI", **status}]}
        if "unm" not in fabricante:
            return None
        hosts = parse_hosts(cfg.get("olts"))
        usuario = (cfg.get("telnet_usuario") or "").strip()
        if not hosts or not usuario:
            return None
        senha = cfg.get("telnet_senha") or ""
        enable = cfg.get("telnet_enable") or senha
        try:
            porta = int(cfg.get("telnet_porta") or PORTA_PADRAO)
        except (TypeError, ValueError):
            porta = PORTA_PADRAO
        olts = [{"nome": h["nome"], **coletar(h["ip"], usuario, senha, enable, porta)} for h in hosts]
        nomes, erros_nomes = _nomes(cfg, buscar_nomes, usar_cache=periodico)
        if nomes or erros_nomes:
            for olt in olts:
                if olt.get("erro"):
                    continue
                com, sem = aplicar_nomes(olt.get("onus"), nomes)
                olt["nomes"] = {"com_nome": com, "sem_nome": sem, **({"erro": " | ".join(erros_nomes)} if erros_nomes else {})}
        return {"nome": eq.get("name"), "olts": olts}
    except Exception as e:
        logging.warning(f"Erro ao coletar o status das OLTs de {eq.get('name')}: {e}", exc_info=True)
    return None
