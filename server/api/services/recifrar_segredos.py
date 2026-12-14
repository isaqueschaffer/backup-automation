"""Recifra com a chave Fernet atual tudo que o banco guarda cifrado (rotação da chave; ver `tools/recifrar_segredos.py`).

Colunas cobertas (as mesmas que usam `crypto_service.encrypt`):
- `client_groups.zip_password` e `clients.zip_password` (senha do ZIP do Cliente e da Máquina);
- `nvrs.password` e as senhas dentro de `nvrs.config_extra` (`<campo>_enc`, campos de `segredos_config.SEGREDOS`);
- `nvr_cameras.password`;
- `nvr_planilhas.dados` (planilha da Galeria, JSON cifrado);
- `settings.smtp_password`.

Só mexe no que NÃO abre com a chave atual mas abre com uma antiga. O que já está na atual é pulado (idempotente); o
que não abre com nenhuma (texto puro legado ou chave perdida) é só contado e nunca alterado.
"""
from typing import Callable, Dict, Optional

from cryptography.fernet import InvalidToken
from sqlalchemy.orm import Session

from models import Customer, Machine, NVR, NVRCamera, NVRPlanilha, Setting
from services.crypto_service import precisa_recifrar, recifrar
from services.segredos_config import SEGREDOS
from services.smtp_segredo import CHAVE as CHAVE_SMTP


def _novo_contador() -> Dict[str, int]:
    return {"ja_na_chave_atual": 0, "recifrados": 0, "ilegiveis": 0}


def _tratar(valor: Optional[str], contador: Dict[str, int], dry_run: bool) -> Optional[str]:
    """Novo valor cifrado (a gravar) ou None se não há o que gravar. Atualiza o contador."""
    if not valor:
        return None
    try:
        if not precisa_recifrar(valor):
            contador["ja_na_chave_atual"] += 1
            return None
        contador["recifrados"] += 1
        return None if dry_run else recifrar(valor)
    except InvalidToken:
        contador["ilegiveis"] += 1
        return None


def _coluna(db: Session, modelo, atributo: str, dry_run: bool, filtro: Optional[Callable] = None) -> Dict[str, int]:
    contador = _novo_contador()
    consulta = db.query(modelo)
    if filtro is not None:
        consulta = consulta.filter(filtro)
    for linha in consulta.yield_per(100):
        novo = _tratar(getattr(linha, atributo), contador, dry_run)
        if novo is not None:
            setattr(linha, atributo, novo)
    return contador


def _config_extra(db: Session, dry_run: bool) -> Dict[str, int]:
    contador = _novo_contador()
    for nvr in db.query(NVR).yield_per(100):
        config = nvr.config_extra
        if not isinstance(config, dict):
            continue
        mudou = False
        nova = dict(config)
        for campo in SEGREDOS:
            chave = f"{campo}_enc"
            novo = _tratar(config.get(chave), contador, dry_run)
            if novo is not None:
                nova[chave] = novo
                mudou = True
        if mudou:
            nvr.config_extra = nova  # novo dict: o SQLAlchemy não enxerga mudança dentro do JSON
    return contador


def recifrar_tudo(db: Session, dry_run: bool = True) -> Dict[str, Dict[str, int]]:
    """Percorre todas as colunas cifradas. Com `dry_run=True` só conta (nada é alterado). Com `dry_run=False` grava
    (um commit no fim; se algo falhar no meio, nada fica pela metade). Devolve os contadores por coluna."""
    resultado = {
        "client_groups.zip_password": _coluna(db, Customer, "zip_password", dry_run),
        "clients.zip_password": _coluna(db, Machine, "zip_password", dry_run),
        "nvrs.password": _coluna(db, NVR, "password", dry_run),
        "nvrs.config_extra (*_enc)": _config_extra(db, dry_run),
        "nvr_cameras.password": _coluna(db, NVRCamera, "password", dry_run),
        "nvr_planilhas.dados": _coluna(db, NVRPlanilha, "dados", dry_run),
        "settings.smtp_password": _coluna(db, Setting, "value", dry_run, Setting.key == CHAVE_SMTP),
    }
    if dry_run:
        db.rollback()
    else:
        db.commit()
    return resultado
