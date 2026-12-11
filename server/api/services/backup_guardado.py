"""Backup completo guardado no servidor para equipamentos com "backup só quando pedido" (11/12/2026).

Caso real: os backups do Digifort do Cliente Teste têm de 2 a 8 GB (a pasta do dia leva muito mais que a
configuração), passavam do limite de 1 GB do envio comum e eram refeitos todo dia. Agora o agente manda o arquivo
uma vez (e de novo só a pedido) em partes, que retomam do ponto em que pararam se a conexão cair:

1. `iniciar_envio`: o agente informa nome, tamanho e SHA-256; o servidor devolve o id do envio e quanto já recebeu
   (o mesmo arquivo interrompido antes continua de onde parou; outro arquivo recomeça do zero).
2. `gravar_parte`: cada parte entra no fim do arquivo parcial; `inicio` tem de ser o tamanho já recebido.
3. `concluir_envio`: confere tamanho e SHA-256, troca o arquivo guardado anterior pelo novo e apaga o anterior.

O arquivo fica na pasta da máquina, em GUARDADO/<equipamento>_<id>/ (junto dos ZIPs diários, vai para o OneDrive).
O download pelo painel usa um link assinado e temporário (arquivo de vários GB não cabe na memória do navegador).
"""
import hashlib
import hmac
import io
import logging
import os
import re
import shutil
import tempfile
import time
import uuid
import zipfile
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Optional

import pyzipper
from sqlalchemy.orm import joinedload

from config import settings
from database import encerrar_transacao
from models import Backup, Machine, NVR
from services.agenda import TIPOS_SEM_BACKUP
from services.crypto_service import decrypt as crypto_decrypt
from services.storage_service import _sanitize_name, get_backup_dir, get_zip_path

logger = logging.getLogger(__name__)

PASTA = "GUARDADO"
LIMITE_TOTAL_BYTES = 64 * 1024 ** 3        # arquivo guardado de no máximo 64 GB
LIMITE_PARTE_BYTES = 128 * 1024 * 1024     # cada parte do envio (o agente manda 32 MB)
FOLGA_DISCO_BYTES = 2 * 1024 ** 3          # espaço livre que precisa sobrar além do arquivo
VALIDADE_LINK_S = 15 * 60


class ErroEnvio(Exception):
    def __init__(self, status: int, mensagem: str, recebido: Optional[int] = None):
        super().__init__(mensagem)
        self.status = status
        self.mensagem = mensagem
        self.recebido = recebido


def pasta_do_equipamento(machine, nvr) -> Path:
    """Pasta do arquivo guardado deste equipamento (cria)."""
    base = get_backup_dir(machine.id, machine.name, "", "", customer=machine.customer)
    pasta = base / PASTA / f"{_sanitize_name(nvr.name)}_{nvr.id}"
    pasta.mkdir(parents=True, exist_ok=True)
    return pasta


def _parcial(pasta: Path, envio_id: str) -> Path:
    return pasta / f".{envio_id}.parcial"


def _nome_seguro(nome: str) -> str:
    nome = Path(str(nome or "")).name
    nome = _sanitize_name(nome)
    return nome if nome.lower().endswith(".zip") else f"{nome or 'backup'}.zip"


def _sha256(caminho: Path) -> str:
    h = hashlib.sha256()
    with open(caminho, "rb") as f:
        for bloco in iter(lambda: f.read(4 * 1024 * 1024), b""):
            h.update(bloco)
    return h.hexdigest()


def iniciar_envio(machine, nvr, nome: str, tamanho: int, sha256: str) -> dict:
    """Começa (ou retoma) o envio. Devolve {envio_id, recebido}; muda `nvr.backup_guardado_envio` (commit fora)."""
    sha256 = (sha256 or "").lower()
    if len(sha256) != 64 or any(c not in "0123456789abcdef" for c in sha256):
        raise ErroEnvio(400, "SHA-256 inválido.")
    if tamanho <= 0 or tamanho > LIMITE_TOTAL_BYTES:
        raise ErroEnvio(413, f"Arquivo de {tamanho} bytes fora do limite ({LIMITE_TOTAL_BYTES // 1024 ** 3} GB).")
    pasta = pasta_do_equipamento(machine, nvr)
    atual = nvr.backup_guardado_envio or {}
    if atual.get("sha256") == sha256 and atual.get("tamanho") == tamanho and _parcial(pasta, atual["id"]).is_file():
        recebido = _parcial(pasta, atual["id"]).stat().st_size
        logger.info("Backup guardado de %s: retomando o envio %s em %s de %s bytes",
                    nvr.name, atual["id"], recebido, tamanho)
        return {"envio_id": atual["id"], "recebido": recebido}

    livre = shutil.disk_usage(pasta).free
    if livre < tamanho + FOLGA_DISCO_BYTES:
        raise ErroEnvio(507, f"Sem espaço no servidor para o backup ({tamanho // 1024 ** 2} MB; livres "
                             f"{livre // 1024 ** 2} MB).")
    for antigo in pasta.glob(".*.parcial"):   # outro arquivo: o envio anterior não serve mais
        antigo.unlink(missing_ok=True)
    envio_id = uuid.uuid4().hex
    _parcial(pasta, envio_id).touch()
    nvr.backup_guardado_envio = {
        "id": envio_id, "nome": _nome_seguro(nome), "tamanho": tamanho, "sha256": sha256,
        "iniciado_em": datetime.utcnow().isoformat(),
    }
    return {"envio_id": envio_id, "recebido": 0}


def _envio_atual(nvr, envio_id: str) -> dict:
    atual = nvr.backup_guardado_envio or {}
    if atual.get("id") != envio_id:
        raise ErroEnvio(404, "Envio não encontrado (foi substituído ou concluído).")
    return atual


def caminho_parcial(machine, nvr, envio_id: str, inicio: int) -> tuple[Path, int]:
    """Arquivo parcial em que a próxima parte entra; `inicio` diferente do já recebido = 409 com o recebido."""
    atual = _envio_atual(nvr, envio_id)
    parcial = _parcial(pasta_do_equipamento(machine, nvr), envio_id)
    if not parcial.is_file():
        raise ErroEnvio(404, "Envio não encontrado (arquivo parcial ausente).")
    recebido = parcial.stat().st_size
    if inicio != recebido:
        raise ErroEnvio(409, "Parte fora de ordem.", recebido=recebido)
    return parcial, int(atual["tamanho"])


def _substituir_guardado(pasta: Path, parcial: Path, nome_arq: str, tamanho: int, sha256: str, nvr) -> dict:
    """Troca o guardado anterior pelo novo e grava `nvr.backup_guardado` (commit fora)."""
    destino = pasta / nome_arq
    os.replace(parcial, destino)
    for outro in pasta.iterdir():   # guarda só o mais recente
        if outro.is_file() and outro != destino:
            outro.unlink(missing_ok=True)
    nvr.backup_guardado = {
        "arquivo": destino.name, "tamanho": tamanho, "sha256": sha256,
        "recebido_em": datetime.utcnow().isoformat(),
    }
    nvr.backup_guardado_envio = None
    logger.info("Backup guardado de %s recebido: %s (%s bytes)", nvr.name, destino.name, tamanho)
    return {"status": "ok", "arquivo": destino.name, "tamanho": tamanho}


def concluir_envio(machine, nvr, envio_id: str) -> dict:
    """Confere tamanho e SHA-256 e troca o arquivo guardado (muda o nvr; commit fora)."""
    atual = _envio_atual(nvr, envio_id)
    pasta = pasta_do_equipamento(machine, nvr)
    parcial = _parcial(pasta, envio_id)
    if not parcial.is_file():
        raise ErroEnvio(404, "Envio não encontrado (arquivo parcial ausente).")
    recebido = parcial.stat().st_size
    if recebido != int(atual["tamanho"]):
        raise ErroEnvio(409, "Envio incompleto.", recebido=recebido)
    obtido = _sha256(parcial)
    if obtido != atual["sha256"]:
        parcial.unlink(missing_ok=True)
        nvr.backup_guardado_envio = None
        raise ErroEnvio(422, "SHA-256 do arquivo recebido não confere; o envio foi descartado.")
    return _substituir_guardado(pasta, parcial, atual["nome"], recebido, obtido, nvr)


def preparar_envio_fluxo(machine, nvr, nome: str) -> tuple[Path, Path, str]:
    """Prepara o caminho parcial do envio em fluxo (túnel do Mikrotik, sem tamanho prévio)."""
    pasta = pasta_do_equipamento(machine, nvr)
    livre = shutil.disk_usage(pasta).free
    if livre < FOLGA_DISCO_BYTES:
        raise ErroEnvio(507, f"Sem espaço no servidor para receber o backup (livres {livre // 1024 ** 2} MB).")
    parcial = pasta / f".fluxo_{uuid.uuid4().hex}.parcial"
    parcial.touch()
    return pasta, parcial, _nome_seguro(nome)


def concluir_envio_fluxo(db, equipamento_id, pasta: Path, parcial: Path, nome_arq: str, tamanho: int, sha256: str) -> dict:
    """Finaliza envio em fluxo gravando `backup_guardado` após reobter o equipamento na sessão (commit incluso)."""
    nvr = db.query(NVR).filter(NVR.id == equipamento_id).first()
    if not nvr:
        parcial.unlink(missing_ok=True)
        raise ErroEnvio(404, "Equipamento não encontrado.")
    resp = _substituir_guardado(pasta, parcial, nome_arq, tamanho, sha256, nvr)
    db.commit()
    return resp


def arquivo_guardado(machine, nvr) -> Optional[Path]:
    info = nvr.backup_guardado or {}
    if not info.get("arquivo"):
        return None
    caminho = pasta_do_equipamento(machine, nvr) / info["arquivo"]
    return caminho if caminho.is_file() else None


def assinatura_download(equipamento_id: str, expira: int, contexto: str = "guardado") -> str:
    prefixo = "backup-individual" if contexto == "individual" else "backup-guardado"
    msg = f"{prefixo}:{equipamento_id}:{expira}".encode()
    return hmac.new(settings.SECRET_KEY.encode(), msg, hashlib.sha256).hexdigest()[:40]


def link_download(equipamento_id: str) -> tuple[str, int]:
    """Caminho (sem o domínio) do download assinado e a validade (epoch)."""
    expira = int(time.time()) + VALIDADE_LINK_S
    t = assinatura_download(equipamento_id, expira, contexto="guardado")
    return f"/api/v1/backup-guardado/{equipamento_id}?e={expira}&t={t}", expira


def link_valido(equipamento_id: str, expira: int, t: str) -> bool:
    return expira >= time.time() and hmac.compare_digest(
        t or "", assinatura_download(equipamento_id, expira, contexto="guardado")
    )


def link_download_individual(equipamento_id: str) -> tuple[str, int]:
    """Caminho (sem o domínio) do download individual assinado e a validade (epoch)."""
    expira = int(time.time()) + VALIDADE_LINK_S
    t = assinatura_download(equipamento_id, expira, contexto="individual")
    return f"/api/v1/backup-individual/{equipamento_id}?e={expira}&t={t}", expira


def link_individual_valido(equipamento_id: str, expira: int, t: str) -> bool:
    return expira >= time.time() and hmac.compare_digest(
        t or "", assinatura_download(equipamento_id, expira, contexto="individual")
    )


def obter_equipamento_da_maquina(db, machine_id, equipamento_id) -> Optional[NVR]:
    """Retorna o equipamento desta máquina (ou None)."""
    return db.query(NVR).filter(NVR.id == equipamento_id, NVR.machine_id == machine_id).first()


def obter_equipamento(db, equipamento_id) -> Optional[NVR]:
    """Retorna o equipamento com máquina e cliente carregados (ou None)."""
    return (
        db.query(NVR)
        .options(joinedload(NVR.machine).joinedload(Machine.customer))
        .filter(NVR.id == equipamento_id)
        .first()
    )


def _prefixo_equipamento(nvr) -> str:
    tipo = (getattr(nvr, "tipo", None) or "NVR").upper()
    nome_seguro = re.sub(r"[^\w.-]", "_", getattr(nvr, "name", None) or "")
    return f"{tipo}/backup_{tipo.lower()}_{nome_seguro}/".lower()


def nome_download_individual(nvr, backup=None) -> str:
    """Nome amigável e seguro para o ZIP individual extraído da máquina."""
    tipo_raw = getattr(nvr, "tipo", None) or "NVR"
    tipo = re.sub(r"[^\w.-]", "_", tipo_raw).lower() or "nvr"
    nome_seguro = re.sub(r"[^\w.-]", "_", getattr(nvr, "name", None) or "") or "equipamento"
    dt = (getattr(backup, "started_at", None) or getattr(backup, "created_at", None)) if backup is not None else None
    if dt is not None:
        return f"backup_{tipo}_{nome_seguro}_{dt.strftime('%d-%m-%Y')}.zip"
    return f"backup_{tipo}_{nome_seguro}.zip"


def _caminho_zip_seguro(caminho: str) -> str:
    """Normaliza separadores e descarta entradas com `..`, caminho absoluto ou drive (proteção contra Zip Slip)."""
    limpo = (caminho or "").replace("\\", "/").lstrip("/")
    if not limpo or limpo.endswith("/"):
        return ""
    partes = [p for p in limpo.split("/") if p and p != "."]
    if not partes or any(p == ".." or ":" in p for p in partes):
        return ""
    return "/".join(partes)


def snapshot_para_busca(machine, nvr) -> tuple:
    """Cria cópias leves de máquina/cliente e equipamento antes de encerrar a transação."""
    customer = getattr(machine, "customer", None)
    machine_snap = SimpleNamespace(
        id=machine.id,
        name=machine.name,
        zip_password=getattr(machine, "zip_password", None),
        customer=SimpleNamespace(id=customer.id, name=customer.name) if customer is not None else None,
    )
    nvr_snap = SimpleNamespace(
        id=nvr.id,
        name=nvr.name,
        tipo=nvr.tipo,
        backup_guardado=dict(getattr(nvr, "backup_guardado", None) or {}),
    )
    return machine_snap, nvr_snap


def listar_candidatos_backup_individual(db, machine, nvr) -> list:
    """Consulta os 30 backups mais recentes da máquina com ZIP gravado (sem abrir arquivos em disco)."""
    if (getattr(nvr, "tipo", None) or "NVR").upper() in TIPOS_SEM_BACKUP:
        return []
    rows = (
        db.query(Backup)
        .filter(Backup.machine_id == machine.id, Backup.zip_filename.isnot(None))
        .order_by(Backup.started_at.desc().nullslast(), Backup.created_at.desc())
        .limit(30)
        .all()
    )
    return [
        SimpleNamespace(
            id=b.id,
            zip_filename=b.zip_filename,
            started_at=b.started_at,
            created_at=b.created_at,
        )
        for b in rows
    ]


def _listar_entradas_zip(zip_path: Path) -> Optional[list[str]]:
    try:
        with pyzipper.AESZipFile(str(zip_path), "r") as zf:
            return zf.namelist()
    except Exception:
        try:
            with zipfile.ZipFile(str(zip_path), "r") as zf:
                return zf.namelist()
        except Exception:
            logger.warning("Não foi possível listar entradas do ZIP %s", zip_path)
            return None


def encontrar_backup_individual_em_candidatos(candidatos: list, machine_snap, nvr_snap):
    """Procura nos candidatos já consultados um ZIP em disco com arquivos deste equipamento (fora da transação)."""
    if (getattr(nvr_snap, "tipo", None) or "NVR").upper() in TIPOS_SEM_BACKUP:
        return None
    prefixo = _prefixo_equipamento(nvr_snap)
    for backup in candidatos:
        dt = backup.started_at or backup.created_at
        date_str = dt.strftime("%d-%m-%Y") if dt else None
        zip_path = get_zip_path(
            machine_snap.id,
            machine_snap.name,
            backup.zip_filename,
            date_str=date_str,
            customer=machine_snap.customer,
        )
        if not zip_path or not zip_path.is_file():
            continue
        nomes = _listar_entradas_zip(zip_path)
        if not nomes:
            continue
        entradas = [
            nome for nome in nomes
            if not nome.replace("\\", "/").endswith("/")
            and nome.replace("\\", "/").lower().startswith(prefixo)
        ]
        if entradas:
            return backup, zip_path, entradas
    return None


def encontrar_backup_individual(db, machine, nvr):
    """Consulta os candidatos, fecha a transação e procura em disco um ZIP com arquivos deste equipamento.

    Retorna `(backup, path, entradas)` ou `None`.
    """
    if (getattr(nvr, "tipo", None) or "NVR").upper() in TIPOS_SEM_BACKUP:
        return None
    machine_snap, nvr_snap = snapshot_para_busca(machine, nvr)
    candidatos = listar_candidatos_backup_individual(db, machine_snap, nvr_snap)
    encerrar_transacao(db)
    return encontrar_backup_individual_em_candidatos(candidatos, machine_snap, nvr_snap)


def extrair_zip_equipamento(machine, nvr, backup, zip_path: Path):
    """Extrai os arquivos deste equipamento do ZIP da máquina para um SpooledTemporaryFile (ZIP limpo, sem senha).

    Descriptografa o ZIP da máquina com `machine.zip_password` (pyzipper com fallback zipfile) e descompacta
    `backup.zip` aninhado sem senha quando for ZIP interno válido. Retorna `(tmp_file, nome_download)`.
    """
    prefixo = _prefixo_equipamento(nvr)
    nome_download = nome_download_individual(nvr, backup)

    pw_plain = None
    if getattr(machine, "zip_password", None):
        try:
            pw_plain = crypto_decrypt(machine.zip_password)
        except Exception:
            logger.warning("Falha ao decriptar a senha da máquina %s — tentando sem senha.",
                           getattr(machine, "name", "?"))

    tmp = tempfile.SpooledTemporaryFile(max_size=64 * 1024 * 1024)
    gravados: set[str] = set()

    def _gravar(zf_out, nome: str, dados: bytes) -> None:
        seguro = _caminho_zip_seguro(nome)
        if seguro and seguro not in gravados:
            gravados.add(seguro)
            zf_out.writestr(seguro, dados)

    def _extrair_de(zf_in, zf_out) -> None:
        if pw_plain:
            zf_in.setpassword(pw_plain.encode())
        for inner_name in zf_in.namelist():
            norm = inner_name.replace("\\", "/")
            if norm.endswith("/") or not norm.lower().startswith(prefixo):
                continue
            rel_name = _caminho_zip_seguro(norm[len(prefixo):])
            if not rel_name:
                continue
            data = zf_in.read(inner_name)
            if rel_name.lower().endswith(".zip") and data.startswith(b"PK\x03\x04"):
                try:
                    with zipfile.ZipFile(io.BytesIO(data), "r") as nested_zf:
                        parent_dir = rel_name.rsplit("/", 1)[0] if "/" in rel_name else ""
                        for nested_name in nested_zf.namelist():
                            nested_clean = _caminho_zip_seguro(nested_name)
                            if not nested_clean:
                                continue
                            nested_data = nested_zf.read(nested_name)
                            target_name = f"{parent_dir}/{nested_clean}" if parent_dir else nested_clean
                            _gravar(zf_out, target_name, nested_data)
                        continue
                except Exception:
                    logger.debug("Arquivo %s não é um zip aninhado válido; mantendo bruto.", inner_name)
            _gravar(zf_out, rel_name, data)

    try:
        with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED) as zf_out:
            try:
                with pyzipper.AESZipFile(str(zip_path), "r") as zf_in:
                    _extrair_de(zf_in, zf_out)
            except Exception as ex:
                logger.warning("Falha ao abrir/extrair %s com pyzipper (%s) — tentando zipfile padrão.",
                               zip_path, ex)
                with zipfile.ZipFile(str(zip_path), "r") as zf_std:
                    _extrair_de(zf_std, zf_out)
    except (RuntimeError, NotImplementedError, zipfile.BadZipFile, OSError) as ex:
        tmp.close()
        logger.warning("Erro ao abrir ZIP individual de %s (%s): %s", getattr(nvr, "name", "?"), zip_path, ex)
        raise ErroEnvio(422, "Não foi possível abrir ou descriptografar o arquivo de backup deste equipamento.")
    except Exception:
        tmp.close()
        raise

    if not gravados:
        tmp.close()
        raise ErroEnvio(404, "Nenhum arquivo encontrado para este equipamento no ZIP.")
    tmp.seek(0)
    return tmp, nome_download
