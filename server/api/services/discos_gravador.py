"""HDs dos gravadores: separa "posição sem disco" de "disco que sumiu".

O gravador informa `NOTEXIST` para uma posição sem HD, esteja ela sempre vazia ou o disco tenha parado de responder.
A diferença está no passado: a telemetria guarda em `posicoes_com_disco` as posições que já tiveram um HD. Posição
que nunca teve vira `SEM_DISCO` (neutro); a que já teve e passou a `NOTEXIST` vira `SUMIU` (problema), até o disco
voltar ou alguém marcar a posição como vazia no painel."""
from typing import Any, Dict, Optional

SEM_DISCO = "SEM_DISCO"
SUMIU = "SUMIU"
# "NOTEXIST" é o que os agentes enviam (e o que ficou gravado antes desta regra)
STATUS_SEM_DISCO = (SEM_DISCO, "NOTEXIST")
_NAO_PROVA_DISCO = STATUS_SEM_DISCO + (SUMIU, "", "DESCONHECIDO")
MAX_POSICOES = 64


def _status(disco: Dict[str, Any]) -> str:
    return str(disco.get("status") or "").upper()


def _posicao(disco: Dict[str, Any]) -> str:
    return str(disco.get("device") or "")[:60]


def _tem_disco(disco: Dict[str, Any]) -> bool:
    status = _status(disco)
    if status in STATUS_SEM_DISCO:
        return False
    total = disco.get("total_gb")
    return status not in _NAO_PROVA_DISCO or (isinstance(total, (int, float)) and total > 0)


def _discos(telemetria: Any) -> list:
    lista = telemetria.get("disks") if isinstance(telemetria, dict) else None
    return [d for d in lista if isinstance(d, dict)] if isinstance(lista, list) else []


def _memoria(telemetria: Any) -> set:
    """Posições que já tiveram HD: as guardadas mais as que a própria leitura mostra com disco."""
    guardadas = telemetria.get("posicoes_com_disco") if isinstance(telemetria, dict) else None
    memoria = {str(p) for p in guardadas} if isinstance(guardadas, list) else set()
    for d in _discos(telemetria):
        if _posicao(d) and (_tem_disco(d) or _status(d) == SUMIU):
            memoria.add(_posicao(d))
    return memoria


def normalizar_telemetria(anterior: Any, nova: Any) -> Any:
    """Devolve a telemetria nova com `SEM_DISCO`/`SUMIU` no lugar de `NOTEXIST` e a memória das posições atualizada."""
    if not isinstance(nova, dict):
        return nova
    memoria = _memoria(anterior)
    saida = dict(nova)
    if isinstance(nova.get("disks"), list):
        discos = []
        for d in nova["disks"]:
            if isinstance(d, dict):
                if _status(d) in STATUS_SEM_DISCO:
                    d = {**d, "status": SUMIU if _posicao(d) in memoria else SEM_DISCO}
                elif _posicao(d) and _tem_disco(d):
                    memoria.add(_posicao(d))
            discos.append(d)
        saida["disks"] = discos
    if memoria:
        saida["posicoes_com_disco"] = sorted(memoria)[:MAX_POSICOES]
    return saida


def marcar_posicao_vazia(telemetria: Any, posicao: str) -> Optional[Dict[str, Any]]:
    """Esquece que a posição já teve HD. Devolve a telemetria nova, ou None se a posição não está como sem disco."""
    alvo = [d for d in _discos(telemetria) if _posicao(d) == posicao]
    if not alvo or _status(alvo[0]) not in STATUS_SEM_DISCO + (SUMIU,):
        return None
    saida = dict(telemetria)
    saida["disks"] = [{**d, "status": SEM_DISCO} if isinstance(d, dict) and _posicao(d) == posicao else d
                      for d in telemetria["disks"]]
    saida["posicoes_com_disco"] = sorted(_memoria(telemetria) - {posicao})
    return saida
