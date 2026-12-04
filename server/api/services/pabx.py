"""Equipamento PABX (Issabel): estado lido pelo agente na interface web do equipamento (ramais, troncos, registros no
provedor, filas e saúde) e guardado em `NVR.pabx_status`.

Cadastro em `NVR.config_extra`: `monitorar` (padrão ligado) e `sem_aviso` (ramais e troncos que não geram notificação,
como "ramal:1009" e "tronco:LINHA"). Aqui ficam a validação, a mescla do status recebido com o anterior (desde quando
cada item está fora) e as regras do que é problema. Datas em UTC naive (REGRA-001)."""
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

from services.agenda import OFFSET_UTC_PADRAO_MIN
from services.datas import FORMATO_STATUS, ler_data_status

SITUACOES = ("ONLINE", "OFFLINE", "SEM_MONITORAMENTO")
LIMITE_DISCO_PCT = 90
LIMITE_RELOGIO_S = 5 * 60       # o Issabel com fuso desatualizado fica 1 h adiantado no verão
MAX_RAMAIS, MAX_TRONCOS, MAX_REGISTROS, MAX_FILAS = 1000, 200, 100, 100
MAX_SEM_AVISO = 1000


def normalizar_config(config: Optional[dict]) -> Optional[dict]:
    """Valida e normaliza o `config_extra` de um PABX. Levanta ValueError com a mensagem para o painel."""
    if config is None:
        return None
    if not isinstance(config, dict):
        raise ValueError("Configuração do PABX inválida.")
    saida = dict(config)
    if "monitorar" in saida:
        saida["monitorar"] = saida["monitorar"] is not False
    if "sem_aviso" in saida:
        saida["sem_aviso"] = normalizar_sem_aviso(saida["sem_aviso"])
    return saida


def normalizar_sem_aviso(itens: Any) -> List[str]:
    if itens is None:
        return []
    if not isinstance(itens, list) or len(itens) > MAX_SEM_AVISO:
        raise ValueError("A lista de itens sem aviso é inválida.")
    saida = []
    for item in itens:
        prefixo, _, alvo = str(item).partition(":")
        alvo = alvo.strip()[:80]
        if prefixo not in ("ramal", "tronco") or not alvo:
            raise ValueError("Item sem aviso inválido: use 'ramal:<número>' ou 'tronco:<nome>'.")
        if f"{prefixo}:{alvo}" not in saida:
            saida.append(f"{prefixo}:{alvo}")
    return saida


def monitorado(config: Any) -> bool:
    return not isinstance(config, dict) or config.get("monitorar", True) is not False


def sem_aviso(config: Any) -> set:
    itens = config.get("sem_aviso") if isinstance(config, dict) else None
    return {str(i) for i in itens or []}


def numero(v: Any) -> Optional[float]:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v or abs(v) == float("inf"):
        return None
    return v


def dicionarios(lista: Any, limite: int) -> List[dict]:
    return [x for x in (lista if isinstance(lista, list) else [])[:limite] if isinstance(x, dict)]


def _mesclar_itens(anteriores: Any, novos: Any, chave: str, limite: int, fora, agora_txt: str) -> List[dict]:
    """Cada item novo herda do anterior desde quando está fora (`offline_desde`) e quando foi visto bem."""
    antes = {str(a.get(chave)): a for a in dicionarios(anteriores, limite)}
    saida = []
    for item in dicionarios(novos, limite):
        if not str(item.get(chave) or "").strip():
            continue
        novo = dict(item)
        prev = antes.get(str(novo[chave])) or {}
        if "status" in novo and novo["status"] not in SITUACOES:
            novo["status"] = "OFFLINE"
        if fora(novo):
            novo["offline_desde"] = prev.get("offline_desde") or agora_txt
            novo["ultimo_online"] = prev.get("ultimo_online")
        else:
            novo["offline_desde"], novo["ultimo_online"] = None, agora_txt
        if str(novo.get("aparelho") or "").startswith("Reg. Contact"):
            novo["aparelho"] = None  # leitura errada do agente 1.1.85/1.1.86 com Useragent vazio (Asterisk 11)
        if not novo.get("aparelho") and prev.get("aparelho") and not str(prev["aparelho"]).startswith("Reg. Contact"):
            novo["aparelho"] = prev["aparelho"]
        if not novo.get("ip") and prev.get("ip"):
            novo["ip"], novo["ip_ultimo"] = prev["ip"], True
        saida.append(novo)
    return saida


def _item_fora(item: dict) -> bool:
    return item.get("status") == "OFFLINE"


def diferenca_do_relogio(saude: dict, agora: datetime) -> Optional[int]:
    """Segundos que o horário do PABX está adiantado (+) ou atrasado (-) em relação a Brasília, pelo relógio do
    servidor (REGRA-005)."""
    hora = ler_data_status(saude.get("relogio_hora"))
    if hora is None:
        return None
    lido_ha = numero(saude.get("relogio_lido_ha_s")) or 0
    referencia = agora + timedelta(minutes=OFFSET_UTC_PADRAO_MIN) - timedelta(seconds=min(max(lido_ha, 0), 600))
    return int((hora - referencia).total_seconds())


def mesclar_status(anterior: Optional[dict], item: dict, agora: datetime) -> dict:
    """Status a gravar em `NVR.pabx_status` a partir do relatório do agente (`item`) e do status anterior.

    - Falha de leitura (`erro`): mantém a última leitura boa e marca desde quando falha.
    - Asterisk parado: mantém ramais, troncos e filas anteriores (não dá para saber o estado deles) e marca desde quando.
    - Caso normal: cada ramal/tronco/registro fora guarda `offline_desde` da primeira vez."""
    anterior = anterior if isinstance(anterior, dict) else {}
    agora_txt = agora.strftime(FORMATO_STATUS)
    erro = str(item.get("erro") or "").strip() or None
    if erro:
        desde = anterior.get("erro_desde") if anterior.get("erro") else None
        return {**anterior, "atualizado_em": agora_txt, "erro": erro[:500], "erro_desde": desde or agora_txt}

    asterisk = dict(item.get("asterisk") or {})
    ativo = asterisk.get("ativo") is not False
    asterisk["ativo"] = ativo
    saude_anterior = anterior.get("saude") or {}
    saude = dict(item.get("saude") or {})
    for chave in ("ultimo_backup_no_pabx", "backups_no_pabx"):
        if chave not in saude and chave in saude_anterior:
            saude[chave] = saude_anterior[chave]
    saude["relogio_diferenca_s"] = diferenca_do_relogio(saude, agora)
    saude.pop("relogio_lido_ha_s", None)

    base = {"atualizado_em": agora_txt, "erro": None, "erro_desde": None, "asterisk": asterisk, "saude": saude,
            "avisos": [str(a)[:200] for a in (item.get("avisos") or [])[:20]]}
    if not ativo:
        asterisk["parado_desde"] = (anterior.get("asterisk") or {}).get("parado_desde") or agora_txt
        return {**base, **{k: anterior.get(k) or [] for k in ("ramais", "troncos", "registros", "filas")}}
    return {
        **base,
        "ramais": _mesclar_itens(anterior.get("ramais"), item.get("ramais"), "numero", MAX_RAMAIS, _item_fora, agora_txt),
        "troncos": _mesclar_itens(anterior.get("troncos"), item.get("troncos"), "peer", MAX_TRONCOS, _item_fora, agora_txt),
        "registros": _mesclar_itens(anterior.get("registros"), item.get("registros"), "servidor", MAX_REGISTROS,
                                    lambda r: r.get("ok") is not True, agora_txt),
        "filas": dicionarios(item.get("filas"), MAX_FILAS),
    }


def ramais_que_sao_tronco(status: dict) -> set:
    """Ramais usados como linha (gateway FXO ligado a uma rota de saída): contam como tronco nos avisos."""
    return {str(t.get("peer")) for t in dicionarios(status.get("troncos"), MAX_TRONCOS) if t.get("ramal")}


def disco_cheio(saude: dict) -> bool:
    uso = numero(saude.get("disco_pct"))
    return uso is not None and uso >= LIMITE_DISCO_PCT


def relogio_errado(saude: dict) -> bool:
    diferenca = numero(saude.get("relogio_diferenca_s"))
    return diferenca is not None and abs(diferenca) > LIMITE_RELOGIO_S


def texto_diferenca(segundos: float) -> str:
    minutos = int(round(abs(segundos) / 60))
    tempo = f"{minutos // 60} h {minutos % 60:02d} min" if minutos >= 60 else f"{minutos} min"
    return f"{tempo} {'adiantado' if segundos > 0 else 'atrasado'}"


def problemas(status: Any, config: Any) -> List[str]:
    """Frases do que está errado agora, para as consultas (rotas autenticadas e IAs). Itens sem aviso ficam de fora."""
    status = status if isinstance(status, dict) else {}
    saida = []
    if status.get("erro"):
        saida.append("falha ao ler o PABX")
    if (status.get("asterisk") or {}).get("ativo") is False:
        saida.append("telefonia (Asterisk) parada")
    else:
        ignorados = sem_aviso(config)
        como_tronco = ramais_que_sao_tronco(status)
        troncos = [str(t.get("nome") or t.get("peer")) for t in dicionarios(status.get("troncos"), MAX_TRONCOS)
                   if _item_fora(t) and not t.get("desativado") and f"tronco:{t.get('peer')}" not in ignorados]
        ramais = [str(r.get("numero")) if r.get("nome") in (None, "", r.get("numero")) else f"{r.get('numero')} {r['nome']}"
                  for r in dicionarios(status.get("ramais"), MAX_RAMAIS)
                  if _item_fora(r) and f"ramal:{r.get('numero')}" not in ignorados
                  and str(r.get("numero")) not in como_tronco]
        registros = sum(1 for r in dicionarios(status.get("registros"), MAX_REGISTROS) if r.get("ok") is not True)
        for rotulo, itens in (("tronco(s) fora", troncos), ("ramal(is) offline", ramais)):
            if itens:
                saida.append(f"{len(itens)} {rotulo}: {', '.join(itens[:10])}" + (" ..." if len(itens) > 10 else ""))
        if registros:
            saida.append(f"{registros} registro(s) no provedor falhando")
    saude = status.get("saude") or {}
    if disco_cheio(saude):
        saida.append(f"disco do PABX com {saude['disco_pct']:.0f}% de uso")
    if relogio_errado(saude):
        saida.append(f"relógio do PABX {texto_diferenca(saude['relogio_diferenca_s'])}")
    return saida


def resumo(status: Any) -> Optional[Dict[str, Any]]:
    """Contagens para consultas e cartões. None enquanto o agente não mandou nada."""
    if not isinstance(status, dict):
        return None
    ramais = dicionarios(status.get("ramais"), MAX_RAMAIS)
    troncos = [t for t in dicionarios(status.get("troncos"), MAX_TRONCOS) if not t.get("desativado")]
    filas = dicionarios(status.get("filas"), MAX_FILAS)
    return {
        "ramais": len(ramais),
        "ramais_offline": sum(1 for r in ramais if _item_fora(r)),
        "troncos": len(troncos),
        "troncos_fora": sum(1 for t in troncos if _item_fora(t)),
        "registros_fora": sum(1 for r in dicionarios(status.get("registros"), MAX_REGISTROS) if r.get("ok") is not True),
        "filas": len(filas),
        "chamadas_na_fila": sum(int(numero(f.get("esperando")) or 0) for f in filas),
        "asterisk_parado": (status.get("asterisk") or {}).get("ativo") is False,
        "falha_leitura": bool(status.get("erro")),
    }
