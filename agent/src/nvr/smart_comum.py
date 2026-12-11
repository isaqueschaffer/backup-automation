"""Extração compartilhada de contadores SMART ATA dos gravadores (Hikvision e Motorola)."""
from typing import Iterable, Optional, Tuple

SMART_CHAVES = (
    "setores_realocados",
    "setores_pendentes",
    "setores_incorrigiveis",
    "erros_crc",
    "desligamentos_bruscos",
)

_LIMITE_CONTADOR = 1_000_000


def parse_raw_smart(raw: Optional[str]) -> Optional[int]:
    """Converte o `rawValue` de um atributo SMART para inteiro (32 bits baixos), ou None se ausente/absurdo."""
    if raw is None:
        return None
    texto = str(raw).strip()
    if not texto:
        return None
    try:
        valor = int(texto, 16) if texto.lower().startswith("0x") else int(float(texto))
    except ValueError:
        return None
    if valor < 0:
        return None
    cru = valor & 0xFFFFFFFF
    return cru if cru < _LIMITE_CONTADOR else None


def extrair_contadores_smart(atributos: Iterable[Tuple[Optional[str], Optional[str], Optional[str]]]) -> dict:
    """Extrai setores ruins, erros de CRC e desligamentos bruscos de `(id_str, raw_str, status_str)`.

    Preserva `0` quando o atributo existe e é válido; devolve `None` quando não foi informado pelo firmware.
    """
    mapa = {}
    for aid_raw, raw_val, status in atributos:
        aid_txt = (aid_raw or "").strip()
        if not aid_txt or aid_txt == "0":
            continue
        if (status or "").strip().lower() == "illegal":
            continue
        try:
            aid = int(aid_txt)
        except ValueError:
            continue
        valor = parse_raw_smart(raw_val)
        if valor is not None:
            mapa[aid] = valor

    bruscos = mapa.get(174)
    if bruscos is None:
        bruscos = mapa.get(192)

    return {
        "setores_realocados": mapa.get(5),
        "setores_pendentes": mapa.get(197),
        "setores_incorrigiveis": mapa.get(198),
        "erros_crc": mapa.get(199),
        "desligamentos_bruscos": bruscos,
    }
