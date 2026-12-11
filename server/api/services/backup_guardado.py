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
import logging
import os
import shutil
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Optional

from config import settings
from services.storage_service import _sanitize_name, get_backup_dir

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
    destino = pasta / atual["nome"]
    os.replace(parcial, destino)
    for outro in pasta.iterdir():   # guarda só o mais recente
        if outro.is_file() and outro != destino:
            outro.unlink(missing_ok=True)
    nvr.backup_guardado = {
        "arquivo": destino.name, "tamanho": recebido, "sha256": obtido,
        "recebido_em": datetime.utcnow().isoformat(),
    }
    nvr.backup_guardado_envio = None
    logger.info("Backup guardado de %s recebido: %s (%s bytes)", nvr.name, destino.name, recebido)
    return {"status": "ok", "arquivo": destino.name, "tamanho": recebido}


def arquivo_guardado(machine, nvr) -> Optional[Path]:
    info = nvr.backup_guardado or {}
    if not info.get("arquivo"):
        return None
    caminho = pasta_do_equipamento(machine, nvr) / info["arquivo"]
    return caminho if caminho.is_file() else None


def assinatura_download(equipamento_id: str, expira: int) -> str:
    msg = f"backup-guardado:{equipamento_id}:{expira}".encode()
    return hmac.new(settings.SECRET_KEY.encode(), msg, hashlib.sha256).hexdigest()[:40]


def link_download(equipamento_id: str) -> tuple[str, int]:
    """Caminho (sem o domínio) do download assinado e a validade (epoch)."""
    expira = int(time.time()) + VALIDADE_LINK_S
    t = assinatura_download(equipamento_id, expira)
    return f"/api/v1/backup-guardado/{equipamento_id}?e={expira}&t={t}", expira


def link_valido(equipamento_id: str, expira: int, t: str) -> bool:
    return expira >= time.time() and hmac.compare_digest(t or "", assinatura_download(equipamento_id, expira))
