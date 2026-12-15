"""Retenção dos backups antigos (configuração `retention_days` em Configurações).

Ligada em 14/12/2026: antes a tela dizia que os backups antigos "são apagados sozinhos", mas nada chamava a
limpeza. Roda numa tarefa de fundo do main.py (a cada 6 h) e apaga, da pasta de cada máquina, os ZIPs mais velhos
que `retention_days`.

Regras de segurança:
- Os N ZIPs mais novos de cada máquina (MINIMO_POR_MAQUINA) ficam sempre, mesmo vencidos: máquina parada há
  meses não fica sem nenhum backup.
- `retention_days` vazio, inválido ou 0 = retenção desligada; abaixo de MINIMO_DIAS vale MINIMO_DIAS.
- Nunca toca em GUARDADO/ (backup guardado de propósito), em arquivo `.parcial`, em imagens de câmera nem fora
  das pastas das máquinas (lixeira, _banco_de_dados).
- A data do backup vem do nome do arquivo (DD-MM-AAAA ou DD_MM_AAAA, os formatos que existem no disco);
  sem data no nome, vale a data de modificação do arquivo.
- O registro do backup no banco fica (histórico); só o arquivo sai. A cópia no OneDrive não é apagada (o
  sincronismo do servidor Windows é robocopy /XO, sem espelho).
"""
from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta
from pathlib import Path

from sqlalchemy.orm import Session, joinedload

from models import Machine, Setting
from services.storage_service import pastas_da_maquina

logger = logging.getLogger(__name__)

MINIMO_DIAS = 7
MINIMO_POR_MAQUINA = 7
PASTAS_PROTEGIDAS = {"GUARDADO", "lixeira"}
_DATA_NO_NOME = re.compile(r"(\d{2})[-_](\d{2})[-_](\d{4})")
_PASTA_DO_DIA = re.compile(r"^\d{2}[-_]\d{2}[-_]\d{4}$")


def dias_de_retencao(db: Session) -> int | None:
    """Dias configurados (mínimo MINIMO_DIAS) ou None quando a retenção está desligada."""
    linha = db.query(Setting).filter(Setting.key == "retention_days").first()
    try:
        dias = int(str(linha.value).strip()) if linha and linha.value is not None else 0
    except (TypeError, ValueError):
        return None
    if dias <= 0:
        return None
    return max(dias, MINIMO_DIAS)


def data_do_zip(arquivo: Path) -> datetime:
    """Data do backup: a última data DD-MM-AAAA (ou DD_MM_AAAA) do nome; sem ela, a modificação do arquivo."""
    for dia, mes, ano in reversed(_DATA_NO_NOME.findall(arquivo.name)):
        try:
            return datetime(int(ano), int(mes), int(dia))
        except ValueError:
            continue
    return datetime.utcfromtimestamp(arquivo.stat().st_mtime)


def _zips_da_pasta(pasta: Path) -> list[Path]:
    achados = []
    for arquivo in pasta.rglob("*.zip"):
        relativo = arquivo.relative_to(pasta).parts
        if any(parte in PASTAS_PROTEGIDAS for parte in relativo) or not arquivo.is_file():
            continue
        achados.append(arquivo)
    return achados


def _limpar_pastas_do_dia_vazias(pasta: Path) -> None:
    for sub in pasta.iterdir():
        if sub.is_dir() and _PASTA_DO_DIA.match(sub.name):
            try:
                sub.rmdir()  # só sai se estiver vazia
            except OSError:
                pass


def aplicar_retencao(db: Session, agora: datetime, apagar: bool = True) -> dict:
    """Apaga (ou só conta, com apagar=False) os ZIPs vencidos de todas as máquinas. Devolve o resumo."""
    dias = dias_de_retencao(db)
    resumo = {"dias": dias, "maquinas": 0, "arquivos": 0, "bytes": 0, "falhas": 0}
    if dias is None:
        return resumo
    limite = agora - timedelta(days=dias)
    maquinas = db.query(Machine).options(joinedload(Machine.customer)).all()
    for maquina in maquinas:
        zips: list[tuple[datetime, Path]] = []
        pastas = pastas_da_maquina(maquina.id, maquina.name, maquina.customer)
        for pasta in pastas:
            for arquivo in _zips_da_pasta(pasta):
                try:
                    zips.append((data_do_zip(arquivo), arquivo))
                except OSError:
                    continue
        zips.sort(key=lambda par: par[0], reverse=True)
        vencidos = [arq for data, arq in zips[MINIMO_POR_MAQUINA:] if data < limite]
        if not vencidos:
            continue
        resumo["maquinas"] += 1
        for arquivo in vencidos:
            try:
                tamanho = arquivo.stat().st_size
                if apagar:
                    arquivo.unlink()
                resumo["arquivos"] += 1
                resumo["bytes"] += tamanho
            except OSError:
                resumo["falhas"] += 1
                logger.warning("Retenção: não consegui apagar %s", arquivo)
        if apagar:
            for pasta in pastas:
                _limpar_pastas_do_dia_vazias(pasta)
    if resumo["arquivos"]:
        logger.info("Retenção dos backups (%s dias): %s", dias, resumo)
    return resumo
