"""Datas no padrão do projeto (REGRA-001): datetime naive em UTC.

Uma coluna pode voltar do Postgres com fuso (timestamptz criada fora das migrações do projeto) e uma data
pode chegar de fora com fuso. Antes de comparar ou subtrair com `datetime.utcnow()`, normalizar aqui:
misturar naive com aware dá `TypeError` (o fechamento das rodadas falhava assim em 24/11/2026)."""
from datetime import datetime, timezone
from typing import Any, Optional

# Datas gravadas como texto nos JSON de status (`offline_desde`, `atualizado_em`...): UTC naive, sem fuso
FORMATO_STATUS = "%Y-%m-%dT%H:%M:%S"


def para_utc_naive(dt: Optional[datetime]) -> Optional[datetime]:
    """Converte para UTC e tira o fuso; naive é tratado como já em UTC e volta igual. None volta None."""
    if dt is None or dt.tzinfo is None:
        return dt
    return dt.astimezone(timezone.utc).replace(tzinfo=None)


def iso_utc_z(dt: Optional[datetime]) -> Optional[str]:
    """'2026-11-24T15:00:00Z' (UTC, sem frações de segundo); None ou data vazia voltam None."""
    dt = para_utc_naive(dt)
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ") if dt else None


def ler_data_status(texto: Any) -> Optional[datetime]:
    """Lê uma data no FORMATO_STATUS; None quando vazia ou fora do formato."""
    try:
        return datetime.strptime(str(texto or ""), FORMATO_STATUS)
    except ValueError:
        return None
