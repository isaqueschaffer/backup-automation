"""Ajudantes comuns a mais de um router: montagem de resposta HTTP, filtros de consulta e registros simples.
Regra de negócio fica em services/, não aqui."""
from datetime import date, datetime, time, timedelta

from fastapi import HTTPException
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from models import AgentLog, CustomerBackupRun, Machine
from services.agenda import OFFSET_UTC_PADRAO_MIN
from services.backup_runs import build_client_zip_with_password, build_run_zip, iter_file, run_zip_filename
from services.crypto_service import decrypt

# Filtros por dia nas listas (backups, auditoria): o dia vai de 00:00 a 23:59 no horário de Brasília (UTC-3),
# e o banco guarda UTC naive (REGRA-001)
_BRASILIA_PARA_UTC = -timedelta(minutes=OFFSET_UTC_PADRAO_MIN)


def inicio_do_dia_brasilia(dia: date) -> datetime:
    """00:00 do dia em Brasília, em UTC naive (03:00 do mesmo dia)."""
    return datetime.combine(dia, time.min) + _BRASILIA_PARA_UTC


def fim_do_dia_brasilia(dia: date) -> datetime:
    """23:59:59.999999 do dia em Brasília, em UTC naive (02:59:59.999999 do dia seguinte)."""
    return datetime.combine(dia, time.max) + _BRASILIA_PARA_UTC


def escapar_like(texto: str) -> str:
    """Escapa os caracteres especiais do LIKE SQL (\\, %, _); usar com `escape="\\\\"`."""
    return texto.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def senha_decifrada(cifrada, padrao: str) -> str:
    """Senha guardada com Fernet (REGRA-004) aberta para o agente: vazia = `padrao`; se não decifrar (valor antigo
    gravado sem criptografia), vai como está."""
    if not cifrada:
        return padrao
    try:
        return decrypt(cifrada)
    except Exception:
        return cifrada


def nome_zip_com_maquina(nome_maquina_limpo: str, arquivo: str) -> str:
    """Garante o nome da máquina no nome do ZIP: "backup_x.zip" vira "backup_<maquina>_x.zip"."""
    if nome_maquina_limpo.lower() in arquivo.lower():
        return arquivo
    if arquivo.startswith("backup_"):
        return f"backup_{nome_maquina_limpo}_{arquivo[7:]}"
    return f"backup_{nome_maquina_limpo}_{arquivo}"


def responder_zip_da_rodada(db: Session, run: CustomerBackupRun) -> StreamingResponse:
    """ZIP unificado da rodada do Cliente. Com senha no Cliente, o ZIP sai protegido por ela (os ZIPs das máquinas
    são abertos e os arquivos entram sem senha); sem senha, os ZIPs das máquinas entram como estão."""
    customer = run.customer
    if customer and customer.zip_password:
        try:
            client_password = decrypt(customer.zip_password)
        except Exception:
            raise HTTPException(status_code=500, detail="Erro ao recuperar a senha do cliente.")
        f = build_client_zip_with_password(db, run, client_password)
    else:
        f = build_run_zip(db, run)
    if f is None:
        raise HTTPException(status_code=404, detail="Nenhum ZIP disponível nesta rodada")
    return StreamingResponse(
        iter_file(f),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{run_zip_filename(run)}"'},
    )


def registrar_resultado_email(db: Session, machine: Machine, enviado: bool, reenvio: bool = False) -> None:
    """Grava nos logs da máquina o resultado do e-mail do relatório de backup (sem commit)."""
    destinatarios = ", ".join(machine.email_to) if machine.email_to else None
    if enviado:
        acao = "Reenvio de e-mail de relatório realizado" if reenvio else "E-mail de relatório enviado"
        db.add(AgentLog(
            machine_id=machine.id,
            event_type="email_sent",
            message=f"{acao} com sucesso para: {destinatarios or 'destinatários configurados'}.",
        ))
    else:
        acao = "reenvio" if reenvio else "envio"
        db.add(AgentLog(
            machine_id=machine.id,
            event_type="email_error",
            nivel="ERROR",
            message=(f"Falha no {acao} de e-mail de relatório ({destinatarios or 'nenhum destinatário cadastrado'}). "
                     "Verifique configurações SMTP e destinatários."),
        ))
