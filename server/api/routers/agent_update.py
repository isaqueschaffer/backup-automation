"""
OTA Update router.
- GET  /api/v1/agent/update-check    → chamado pelo agente no Ping para verificar se há nova versão
- GET  /api/v1/agent/ota/{versao}/{arquivo} → cópia do executável servida pela API (máquina sem acesso ao GitHub)
- POST /api/v1/admin/agent-version   → admin registra uma nova versão (URL do GitHub Release + hash)
- GET  /api/v1/admin/agent-version   → admin lista versões cadastradas
- PUT  /api/v1/admin/agent-version/{version_id}/toggle → ativa/desativa uma versão
- PUT  /api/v1/admin/agent-version/{version_id}         → edita uma versão
- DELETE /api/v1/admin/agent-version/{version_id}       → apaga uma versão
"""
import hashlib
import hmac
import logging
import os
import shutil
import tempfile
import threading
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from uuid import UUID

import requests
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from auth import get_current_machine, verify_admin_token, verify_publish_or_admin
from config import settings
from database import get_db
from models import AgentVersion, Machine
from schemas import AgentVersionCreate, AgentVersionResponse, UpdateCheckResponse, AgentVersionUpdate

# ── Router para o agente (autenticado por X-Client-ID + X-API-Key) ──────────
agent_router = APIRouter(prefix="/api/v1/agent", tags=["agent-update"])

# ── Router para o admin (autenticado por Bearer token) ───────────────────────
admin_router = APIRouter(prefix="/api/v1/admin", tags=["admin-update"])

# O agente pede atualização logo ao iniciar. Se a troca do executável falha, ele volta na versão antiga
# e pediria de novo em minutos, baixando ~80 MB e parando o serviço a cada volta (laço visto na 1.1.32).
# Por isso cada máquina recebe a oferta no máximo uma vez por intervalo. Fica em memória (a API roda
# com um único worker): reiniciar o servidor só libera uma tentativa a mais. Datas naive em UTC (REGRA-001).
INTERVALO_OFERTA_ATUALIZACAO = timedelta(hours=1)
_ultima_oferta_atualizacao: Dict[UUID, datetime] = {}

# O apply_update.bat dos agentes < 1.1.35 não encerra o processo antigo, que fica preso e trava o
# executável, e grava a "versão" recebida sem filtro numa linha do .bat. Para esses agentes a versão
# leva comandos que esperam o serviço parar e encerram o processo à força antes da cópia. O serviço já
# avisou "parado" ao Windows, então isso não aciona a recuperação automática. A 1.1.35 filtra a versão.
VERSAO_SCRIPT_CORRIGIDO = (1, 1, 35)
COMANDOS_ENCERRAR_PROCESSO_ANTIGO = (
    " & ping -n 26 127.0.0.1 >nul"
    " & sc stop TrilanAgentNVR >nul 2>&1"
    " & ping -n 4 127.0.0.1 >nul"
    " & taskkill /F /IM TrilanAgentService.exe >nul 2>&1"
    " & ping -n 4 127.0.0.1 >nul"
    " & echo Processo antigo encerrado a forca antes da copia"
)

# Quantas ofertas da MESMA versão a máquina recebe pela URL principal (GitHub) antes de passar para a cópia servida
# pela API. Agente que continua pedindo a versão antiga depois de uma oferta não conseguiu atualizar: o caso mais
# comum é a rede do cliente bloquear o GitHub (CFTV 3 do Cliente Teste, 10/12/2026). Agentes < 1.1.95 só conhecem a
# `url_service`, então a segunda oferta já vai com a cópia da API; os >= 1.1.95 recebem as duas e tentam sozinhos.
OFERTAS_ANTES_DO_ESPELHO = 1
_ofertas_por_versao: Dict[UUID, Tuple[str, int]] = {}

# Executáveis que a API serve como cópia, por nome no endereço: (campo da URL, campo do SHA-256) em AgentVersion
ARQUIVOS_ESPELHO = {
    "TrilanAgentService.exe": ("url_service", "sha256_service"),
    "TrilanAgentTray.exe": ("url_tray", "sha256_tray"),
    "TrilanAgentService-win7.exe": ("url_service_win7", "sha256_service_win7"),
    "TrilanAgentTray-win7.exe": ("url_tray_win7", "sha256_tray_win7"),
}
# Pasta temporária do container: some no deploy e a próxima máquina baixa do GitHub de novo (não usa
# /data/backups, que vai para o OneDrive). Só a versão em uso fica guardada.
PASTA_ESPELHO = Path(tempfile.gettempdir()) / "trilan_ota"
_travas_espelho: Dict[str, threading.Lock] = {}
_trava_travas = threading.Lock()
logger = logging.getLogger("trilan.ota")

# Piloto TEMPORÁRIO da 1.1.35: com IDs aqui, só essas máquinas recebem atualização (vazio = todas).
# Piloto concluído em 30/10/2026 (máquina 39fb4aed-...: 1.1.32 -> 1.1.35 sem laço, sem intervenção manual).
OTA_PILOTO_MAQUINAS: set = set()


def _versao_tupla(v: str) -> tuple:
    """Versão X.Y.Z como tupla numérica para comparar (REGRA-009); fora do formato vale (0, 0, 0)."""
    try:
        return tuple(int(x) for x in v.strip().split("."))
    except Exception:
        return (0, 0, 0)


def _versao_ou_404(db: Session, version_id: UUID) -> AgentVersion:
    """Versão cadastrada pelo id; inexistente = 404."""
    version = db.query(AgentVersion).filter(AgentVersion.id == version_id).first()
    if not version:
        raise HTTPException(status_code=404, detail="Versão não encontrada.")
    return version


def _assinatura(machine_id: str, versao: str, arquivo: str) -> str:
    """Assinatura do endereço da cópia: só quem recebeu a oferta no update-check baixa (o download do agente
    antigo não manda X-Client-ID/X-API-Key, então a autorização vai no próprio endereço)."""
    msg = f"{machine_id}:{versao}:{arquivo}".encode()
    return hmac.new(settings.SECRET_KEY.encode(), msg, hashlib.sha256).hexdigest()[:40]


def _base_publica(request: Request) -> Optional[str]:
    """Endereço https da API visto pelo agente; None se não for https (o agente recusa download sem https)."""
    if settings.MCP_BASE_URL:
        base = settings.MCP_BASE_URL.rstrip("/")
    else:
        proto = request.headers.get("x-forwarded-proto", request.url.scheme).split(",")[0].strip()
        host = request.headers.get("x-forwarded-host") or request.headers.get("host") or request.url.netloc
        base = f"{proto}://{host.split(',')[0].strip()}"
    return base if base.lower().startswith("https://") else None


def _url_espelho(base: Optional[str], machine_id: UUID, versao: str, arquivo: str) -> Optional[str]:
    if not base:
        return None
    m = str(machine_id)
    return f"{base}/api/v1/agent/ota/{versao}/{arquivo}?m={m}&t={_assinatura(m, versao, arquivo)}"


@agent_router.get("/update-check", response_model=UpdateCheckResponse)
def check_for_update(
    request: Request,
    current_version: str = "0.0.0",
    plataforma: str = "windows",
    machine: Machine = Depends(get_current_machine),
    db: Session = Depends(get_db),
):
    """
    O agente envia sua versão atual como query param e recebe instruções de atualização.
    Exemplo: GET /api/v1/agent/update-check?current_version=1.0.0
    Cada máquina recebe a oferta no máximo 1 vez por hora. Com `OTA_PILOTO_MAQUINAS` preenchido, só as
    máquinas do piloto recebem (piloto de 1.1.35 concluído e esvaziado em 30/10/2026).
    `plataforma=linux` (agente do Mikrotik, >= 1.1.52): só conta versões com o pacote Linux cadastrado
    (`url_linux` + `sha256_linux`); sem ele a máquina fica na versão que tem, sem oferta inútil.
    `plataforma=windows7` (>= 1.1.95): só conta versões com o build do Windows 7 cadastrado e manda as URLs dele.
    Toda oferta Windows leva também a cópia servida pela API (`url_*_espelho`); a partir da segunda oferta da mesma
    versão (a primeira não pegou) a URL principal já é a cópia, para os agentes antigos que só conhecem ela.
    """
    plat = plataforma.strip().lower()
    linux = plat == "linux"
    win7 = plat == "windows7"
    # Escolhe a MAIOR versão ativa (e não a mais recentemente criada)
    ativas = db.query(AgentVersion).filter(AgentVersion.active == True).all()
    if linux:
        ativas = [av for av in ativas if av.url_linux and av.sha256_linux]
    elif win7:
        ativas = [av for av in ativas if av.url_service_win7 and av.sha256_service_win7]
    latest = max(ativas, key=lambda av: _versao_tupla(av.version), default=None)
    if not latest or _versao_tupla(latest.version) <= _versao_tupla(current_version):
        return UpdateCheckResponse(has_update=False)

    if OTA_PILOTO_MAQUINAS and machine.id not in OTA_PILOTO_MAQUINAS:
        return UpdateCheckResponse(has_update=False)
    agora = datetime.utcnow()
    ultima = _ultima_oferta_atualizacao.get(machine.id)
    if ultima is not None and agora - ultima < INTERVALO_OFERTA_ATUALIZACAO:
        return UpdateCheckResponse(has_update=False)
    _ultima_oferta_atualizacao[machine.id] = agora

    versao = latest.version
    if linux:
        # O agente Linux não usa .exe nem o .bat: recebe só o pacote de código
        return UpdateCheckResponse(
            has_update=True, version=versao, notes=latest.notes,
            url_linux=latest.url_linux, sha256_linux=latest.sha256_linux,
        )

    anterior, vezes = _ofertas_por_versao.get(machine.id, ("", 0))
    vezes = vezes + 1 if anterior == versao else 1
    _ofertas_por_versao[machine.id] = (versao, vezes)

    if win7:
        url_service, sha_service = latest.url_service_win7, latest.sha256_service_win7
        url_tray, sha_tray = latest.url_tray_win7, latest.sha256_tray_win7
        nome_service, nome_tray = "TrilanAgentService-win7.exe", "TrilanAgentTray-win7.exe"
    else:
        url_service, sha_service = latest.url_service, latest.sha256_service
        url_tray, sha_tray = latest.url_tray, latest.sha256_tray
        nome_service, nome_tray = "TrilanAgentService.exe", "TrilanAgentTray.exe"
    base = _base_publica(request)
    espelho_service = _url_espelho(base, machine.id, versao, nome_service)
    espelho_tray = _url_espelho(base, machine.id, versao, nome_tray) if url_tray and sha_tray else None
    if vezes > OFERTAS_ANTES_DO_ESPELHO and espelho_service:
        logger.info(f"[OTA] {machine.name}: oferta {vezes} da {versao}, agora pela cópia da API")
        url_service, url_tray = espelho_service, (espelho_tray or url_tray)

    if _versao_tupla(current_version) < VERSAO_SCRIPT_CORRIGIDO:
        versao += COMANDOS_ENCERRAR_PROCESSO_ANTIGO
    return UpdateCheckResponse(
        has_update=True,
        version=versao,
        url_service=url_service,
        url_tray=url_tray,
        sha256_service=sha_service,
        sha256_tray=sha_tray,
        notes=latest.notes,
        url_service_espelho=espelho_service,
        url_tray_espelho=espelho_tray,
    )


def _trava_do_arquivo(chave: str) -> threading.Lock:
    with _trava_travas:
        return _travas_espelho.setdefault(chave, threading.Lock())


def _sha256_arquivo(caminho: Path) -> str:
    h = hashlib.sha256()
    with open(caminho, "rb") as f:
        for bloco in iter(lambda: f.read(1024 * 1024), b""):
            h.update(bloco)
    return h.hexdigest()


def _obter_copia(versao: str, arquivo: str, url: str, sha256: str) -> Path:
    """Caminho do arquivo guardado na API; na primeira vez baixa da URL cadastrada e confere o SHA-256."""
    destino = PASTA_ESPELHO / versao / arquivo
    with _trava_do_arquivo(f"{versao}/{arquivo}"):
        if destino.is_file() and _sha256_arquivo(destino) == sha256:
            return destino
        destino.parent.mkdir(parents=True, exist_ok=True)
        for outra in PASTA_ESPELHO.iterdir():   # só a versão em uso fica guardada
            if outra.is_dir() and outra.name != versao:
                shutil.rmtree(outra, ignore_errors=True)
        parcial = destino.with_name(f"{arquivo}.{os.getpid()}.{threading.get_ident()}.parcial")
        try:
            with requests.get(url, stream=True, timeout=(15, 120)) as resp:
                resp.raise_for_status()
                with open(parcial, "wb") as f:
                    for bloco in resp.iter_content(chunk_size=1024 * 1024):
                        f.write(bloco)
            obtido = _sha256_arquivo(parcial)
            if obtido != sha256:
                raise HTTPException(status_code=502, detail="Arquivo da versão com SHA-256 diferente do cadastrado.")
            os.replace(parcial, destino)
        except requests.RequestException as e:
            logger.warning(f"[OTA] Cópia de {arquivo} {versao} não baixada: {e}")
            raise HTTPException(status_code=502, detail="Não foi possível obter o arquivo da versão agora.")
        finally:
            if parcial.exists():
                parcial.unlink(missing_ok=True)
        return destino


@agent_router.get("/ota/{versao}/{arquivo}")
def baixar_copia_da_versao(versao: str, arquivo: str, m: str = "", t: str = "", db: Session = Depends(get_db)):
    """Executável de uma versão cadastrada servido pela API, para a máquina que não alcança o GitHub.
    Endereço assinado no update-check (`m` = máquina, `t` = assinatura); o agente confere o SHA-256 de novo."""
    if arquivo not in ARQUIVOS_ESPELHO or not m or not hmac.compare_digest(t, _assinatura(m, versao, arquivo)):
        raise HTTPException(status_code=404, detail="Arquivo não encontrado.")
    registro = db.query(AgentVersion).filter(AgentVersion.version == versao, AgentVersion.active == True).first()
    campo_url, campo_sha = ARQUIVOS_ESPELHO[arquivo]
    url = getattr(registro, campo_url, None) if registro else None
    sha = getattr(registro, campo_sha, None) if registro else None
    if not url or not sha:
        raise HTTPException(status_code=404, detail="Arquivo não encontrado.")
    db.close()   # o download do GitHub pode demorar: não segura a conexão do banco
    caminho = _obter_copia(versao, arquivo, url, sha.lower())
    return FileResponse(caminho, media_type="application/octet-stream", filename=arquivo)


# ── Admin endpoints ───────────────────────────────────────────────────────────

@admin_router.post(
    "/agent-version",
    response_model=AgentVersionResponse,
    status_code=201,
    dependencies=[Depends(verify_publish_or_admin)],
)
def register_version(body: AgentVersionCreate, db: Session = Depends(get_db)):
    """Registra uma nova versão do agente (URL do GitHub Release + SHA256)."""
    existing = db.query(AgentVersion).filter(AgentVersion.version == body.version).first()
    if existing:
        raise HTTPException(status_code=409, detail=f"Versão {body.version} já cadastrada.")

    version = AgentVersion(
        version=body.version,
        notes=body.notes,
        url_service=body.url_service,
        url_tray=body.url_tray,
        sha256_service=body.sha256_service.lower(),
        sha256_tray=body.sha256_tray.lower() if body.sha256_tray else None,
        url_linux=body.url_linux,
        sha256_linux=body.sha256_linux.lower() if body.sha256_linux else None,
        url_service_win7=body.url_service_win7,
        sha256_service_win7=body.sha256_service_win7.lower() if body.sha256_service_win7 else None,
        url_tray_win7=body.url_tray_win7,
        sha256_tray_win7=body.sha256_tray_win7.lower() if body.sha256_tray_win7 else None,
    )
    db.add(version)
    db.commit()
    db.refresh(version)
    return version


@admin_router.get(
    "/agent-version",
    response_model=List[AgentVersionResponse],
    dependencies=[Depends(verify_admin_token)],
)
def list_versions(db: Session = Depends(get_db)):
    """Lista todas as versões registradas, mais recentes primeiro."""
    return db.query(AgentVersion).order_by(AgentVersion.created_at.desc()).all()


@admin_router.put(
    "/agent-version/{version_id}/toggle",
    response_model=AgentVersionResponse,
    dependencies=[Depends(verify_admin_token)],
)
def toggle_version(version_id: UUID, db: Session = Depends(get_db)):
    """Ativa ou desativa uma versão (rollback de emergência)."""
    version = _versao_ou_404(db, version_id)
    version.active = not version.active
    db.commit()
    db.refresh(version)
    return version


@admin_router.delete(
    "/agent-version/{version_id}",
    dependencies=[Depends(verify_admin_token)],
)
def delete_version(version_id: UUID, db: Session = Depends(get_db)):
    """Deleta uma versão."""
    db.delete(_versao_ou_404(db, version_id))
    db.commit()
    return {"status": "ok"}


@admin_router.put(
    "/agent-version/{version_id}",
    response_model=AgentVersionResponse,
    dependencies=[Depends(verify_admin_token)],
)
def edit_version(version_id: UUID, payload: AgentVersionUpdate, db: Session = Depends(get_db)):
    """Edita uma versão."""
    version = _versao_ou_404(db, version_id)

    if payload.version is not None:
        version.version = payload.version
    if payload.url_service is not None:
        version.url_service = payload.url_service
    if payload.sha256_service is not None:
        version.sha256_service = payload.sha256_service.lower()
    if payload.url_tray is not None:
        version.url_tray = payload.url_tray
    if payload.sha256_tray is not None:
        version.sha256_tray = payload.sha256_tray.lower()
    if payload.url_linux is not None:
        version.url_linux = payload.url_linux
    if payload.sha256_linux is not None:
        version.sha256_linux = payload.sha256_linux.lower()
    if payload.url_service_win7 is not None:
        version.url_service_win7 = payload.url_service_win7
    if payload.sha256_service_win7 is not None:
        version.sha256_service_win7 = payload.sha256_service_win7.lower()
    if payload.url_tray_win7 is not None:
        version.url_tray_win7 = payload.url_tray_win7
    if payload.sha256_tray_win7 is not None:
        version.sha256_tray_win7 = payload.sha256_tray_win7.lower()

    db.commit()
    db.refresh(version)
    return version
