"""Histórico de backups (um registro por envio de uma máquina), download dos ZIPs e reenvio do e-mail.
Os downloads públicos usam o id do backup/rodada como token (links dos e-mails)."""
import logging
from datetime import date
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session, joinedload

from auth import Contexto, get_contexto, operacao
from config import settings
from database import get_db
from models import Backup, CustomerBackupRun, Machine
from routers._comum import (
    fim_do_dia_brasilia,
    inicio_do_dia_brasilia,
    nome_zip_com_maquina,
    registrar_resultado_email,
    responder_zip_da_rodada,
)
from schemas import BackupResponse, PaginatedBackups
from services.email_service import _clean_recipients, send_backup_report
from services.escopo import filtrar_maquinas, filtrar_por_conta, maquina_permitida
from services.storage_service import _sanitize_name, get_zip_path, pasta_canonica_da_maquina

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/backups", tags=["backups"])


def _to_response(b: Backup) -> BackupResponse:
    """Backup com o nome da máquina e o Cliente atual dela."""
    r = BackupResponse.model_validate(b)
    machine = b.machine
    r.machine_name = machine.name if machine else None
    # Cliente atual da máquina (não é histórico do momento do backup)
    if machine is not None and machine.customer is not None:
        r.customer_id = machine.customer.id
        r.customer_name = machine.customer.name
    return r


def _with_machine():
    """Carrega máquina e cliente junto com o backup (evita N+1 em _to_response)."""
    return joinedload(Backup.machine).joinedload(Machine.customer)


def _backup_visivel_ou_404(db: Session, ctx: Contexto, backup_id: UUID, detail: str) -> Backup:
    """Backup de uma máquina que o usuário enxerga (conta e máquinas liberadas, REGRA-010); senão 404 com `detail`."""
    b = db.query(Backup).options(_with_machine()).filter(Backup.id == backup_id).first()
    if not b or (ctx.conta_id is not None and (not b.machine or b.machine.conta_id != ctx.conta_id)) \
            or not maquina_permitida(ctx, b.machine_id):
        raise HTTPException(status_code=404, detail=detail)
    return b


def _data_do_backup(b: Backup) -> str:
    """Data do backup (dd-mm-aaaa) usada na pasta e no nome do ZIP."""
    return (b.started_at or b.created_at).strftime("%d-%m-%Y")


def _arquivo_zip(b: Backup, date_str: str):
    """Caminho do ZIP do backup no disco (None se não estiver lá)."""
    maquina = b.machine
    return get_zip_path(b.machine_id, maquina.name if maquina else "", b.zip_filename, date_str=date_str,
                        customer=maquina.customer if maquina else None)


def _nome_para_download(b: Backup) -> str:
    """Nome do ZIP para o download, sempre com o nome da máquina (o backup já tem `zip_filename`)."""
    clean_machine = _sanitize_name(b.machine.name) if b.machine else "maquina"
    return nome_zip_com_maquina(clean_machine, b.zip_filename)


@router.get("", response_model=PaginatedBackups)
def list_backups(
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=100),
    machine_id: Optional[UUID] = None,
    customer_id: Optional[UUID] = None,
    status_filter: Optional[str] = Query(None, alias="status"),
    date_from: Optional[date] = None,
    date_to: Optional[date] = None,
    db: Session = Depends(get_db),
    ctx: Contexto = Depends(get_contexto),
):
    """Histórico de backups (um registro por envio de máquina): status OK/PARTIAL/ERROR, data, tamanho e
    resultado por equipamento. Filtre por máquina/Cliente."""
    q = db.query(Backup).options(_with_machine())

    if machine_id:
        q = q.filter(Backup.machine_id == machine_id)
    if customer_id:
        # Backups das máquinas que pertencem hoje ao Cliente
        q = q.filter(Backup.machine_id.in_(
            filtrar_por_conta(db.query(Machine.id).filter(Machine.customer_id == customer_id), Machine.conta_id, ctx)
        ))
    if status_filter:
        q = q.filter(Backup.status == status_filter.upper())
    # O dia vai de 00:00 a 23:59 no horário de Brasília (UTC-3)
    if date_from:
        q = q.filter(Backup.started_at >= inicio_do_dia_brasilia(date_from))
    if date_to:
        q = q.filter(Backup.started_at <= fim_do_dia_brasilia(date_to))

    if ctx.conta_id is not None:
        q = q.filter(Backup.machine_id.in_(filtrar_por_conta(db.query(Machine.id), Machine.conta_id, ctx)))
    q = filtrar_maquinas(q, Backup.machine_id, ctx)

    total = q.count()
    items = q.order_by(Backup.started_at.desc()).offset((page - 1) * size).limit(size).all()
    pages = (total + size - 1) // size or 1

    return PaginatedBackups(
        items=[_to_response(b) for b in items],
        total=total,
        page=page,
        pages=pages,
    )


@router.get("/{backup_id}", response_model=BackupResponse)
def get_backup(backup_id: UUID, db: Session = Depends(get_db), ctx: Contexto = Depends(get_contexto)):
    """Detalhes de um backup: resultado de cada equipamento e mensagens de erro."""
    return _to_response(_backup_visivel_ou_404(db, ctx, backup_id, "Backup not found"))


@router.get("/{backup_id}/download")
def download_backup_zip(
    backup_id: UUID,
    direct_machine: bool = Query(True, description="Download direto do backup da máquina"),
    db: Session = Depends(get_db),
    ctx: Contexto = Depends(get_contexto),
):
    """Download do arquivo ZIP do backup individual da máquina.
    Entrega o arquivo original gravado em disco com a senha individual da máquina e o nome da máquina.
    As senhas de máquina e cliente nunca se misturam.
    """
    b = _backup_visivel_ou_404(db, ctx, backup_id, "Backup not found")
    if not b.zip_filename:
        raise HTTPException(status_code=404, detail="ZIP nao disponivel para este backup")

    path = _arquivo_zip(b, _data_do_backup(b))
    if not path:
        search_base = pasta_canonica_da_maquina(b.machine_id, b.machine.name, b.machine.customer)
        logger.error(
            "ZIP nao encontrado em disco. backup_id=%s filename=%s search_base=%s exists=%s",
            backup_id, b.zip_filename, search_base, search_base.exists()
        )
        raise HTTPException(
            status_code=404,
            detail=f"Arquivo ZIP '{b.zip_filename}' nao encontrado no servidor."
        )

    return FileResponse(path=str(path), filename=_nome_para_download(b), media_type="application/zip")


@router.get("/public-download/{backup_id}")
def public_download_backup_zip(backup_id: UUID, db: Session = Depends(get_db)):
    """Public endpoint for downloading a backup ZIP using the backup ID as token."""
    b = db.query(Backup).options(_with_machine()).filter(Backup.id == backup_id).first()
    if not b:
        raise HTTPException(status_code=404, detail="Backup not found")
    if not b.zip_filename:
        raise HTTPException(status_code=404, detail="ZIP nao disponivel para este backup")

    path = _arquivo_zip(b, _data_do_backup(b))
    if not path:
        raise HTTPException(status_code=404, detail="Arquivo ZIP nao encontrado no servidor.")

    return FileResponse(path=str(path), filename=_nome_para_download(b), media_type="application/zip")


@router.get("/public-run-download/{run_id}")
def public_download_run_zip(run_id: UUID, db: Session = Depends(get_db)):
    """Endpoint público (link do e-mail do Cliente): ZIP unificado da rodada, usando o ID da rodada como token.

    Se o cliente tiver senha configurada, gera ZIP com senha (desencriptando os ZIPs das máquinas).
    Caso contrário, retorna o ZIP sem senha com os ZIPs das máquinas como estão.
    """
    run = db.query(CustomerBackupRun).filter(CustomerBackupRun.id == run_id).first()
    if not run:
        raise HTTPException(status_code=404, detail="Rodada não encontrada")
    return responder_zip_da_rodada(db, run)


@router.post("/{backup_id}/resend-email", dependencies=[operacao("backups")])
def resend_backup_email(
    backup_id: UUID,
    request: Request,
    db: Session = Depends(get_db),
    ctx: Contexto = Depends(get_contexto),
):
    """Reenvia o relatório de e-mail de um backup já existente."""
    b = _backup_visivel_ou_404(db, ctx, backup_id, "Backup não encontrado")
    if not b.machine:
        raise HTTPException(status_code=400, detail="Máquina associada ao backup não encontrada")

    date_str = _data_do_backup(b)
    zip_path = _arquivo_zip(b, date_str) if b.zip_filename else None

    cliente = b.machine.customer
    incluir_saude = (
        bool(cliente.email_incluir_saude)
        if cliente is not None
        else bool(b.machine.email_incluir_saude)
    )
    # Máquina de um Cliente não tem e-mails próprios: os destinatários são os do Cliente (como no envio da rodada).
    destinatarios = list((cliente.email_to if cliente is not None else b.machine.email_to) or [])
    if not _clean_recipients(destinatarios):
        dono = f"no cliente {cliente.name}" if cliente is not None else f"na máquina {b.machine.name}"
        raise HTTPException(status_code=400, detail=f"Nenhum e-mail de destino cadastrado {dono}. Cadastre e tente de novo.")

    email_sent = send_backup_report(
        machine_name=b.machine.name,
        date_str=date_str,
        nvr_results=b.nvr_results or [],
        recipients=destinatarios,
        db=db,
        zip_path=zip_path,
        backup_id=str(b.id),
        base_url=str(request.base_url),
        public_url=settings.PUBLIC_URL,
        machine_id=b.machine_id,
        incluir_saude=incluir_saude,
    )

    b.email_sent = email_sent or b.email_sent
    registrar_resultado_email(db, b.machine, email_sent, reenvio=True)
    db.commit()

    if not email_sent:
        raise HTTPException(status_code=500, detail="Falha ao reenviar e-mail. Verifique os logs e a configuração de envio (Resend/SMTP).")

    return {"status": "ok", "message": "E-mail reenviado com sucesso!"}
