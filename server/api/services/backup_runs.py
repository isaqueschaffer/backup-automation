"""Rodadas de backup do Cliente: agrupam os backups das máquinas e geram 1 e-mail por rodada.

Tipos (`CustomerBackupRun.trigger`):
- scheduled: aberta no 1º relatório agendado de uma máquina do Cliente, uma por horário da agenda (`agendado_para`,
  30/11/2026); esperadas = máquinas ativas com algum equipamento agendado nesse horário (os semanais/mensais em outro
  horário têm rodada e e-mail próprios).
- queue: aberta em POST /clients/{id}/trigger-backup; esperadas = máquinas ativas da fila.
- manual_machine: backup avulso de uma máquina do Cliente; esperada = só ela (1 rodada por relatório).

Fechamento (`close_due_runs`): todas as esperadas reportaram e o último relatório tem mais de
RUN_UPLOAD_GRACE_SECONDS (tempo para o ZIP chegar), ou `now >= deadline_at`.
Datetimes gravados são naive UTC (REGRA-001).
"""
import logging
from pathlib import Path
import tempfile
from types import SimpleNamespace
import zipfile
from datetime import datetime, timedelta
from typing import Iterator, List, Optional
from uuid import UUID

from sqlalchemy import update
from sqlalchemy.orm import Session

from config import settings
from database import encerrar_transacao
from models import AgentLog, Backup, Customer, CustomerBackupRun, Machine
from services.agenda import (
    agenda_da_maquina,
    maquinas_do_horario,
    montar_agenda,
    offset_utc_min,
    ultima_ocorrencia,
)
from services.datas import para_utc_naive
from services.email_service import send_customer_report
from services.storage_service import get_zip_path, _sanitize_name

logger = logging.getLogger(__name__)

RUN_OPEN_STATUS = "EM_ANDAMENTO"
TRIGGER_SCHEDULED = "scheduled"
TRIGGER_QUEUE = "queue"
TRIGGER_MANUAL = "manual_machine"
# Valor de `body.trigger` que o agente envia no backup agendado
AGENT_TRIGGER_SCHEDULED = "scheduled"

NOT_EXECUTED = "NAO_EXECUTOU"
_OK_STATUSES = {"OK", "SEM_ARQUIVOS"}
_ERROR_STATUSES = {"ERROR", "ERRO"}


def _utcnow() -> datetime:
    return datetime.utcnow()


def is_ok_status(status: Optional[str]) -> bool:
    return str(status or "").strip().upper() in _OK_STATUSES


def _is_error_status(status: Optional[str]) -> bool:
    return str(status or "").strip().upper() in _ERROR_STATUSES


# ─── Abertura / associação ─────────────────────────────────────────────────

def _active_machine_ids(customer: Customer) -> List[str]:
    """IDs (str) das máquinas ativas do Cliente na ordem da fila."""
    return [str(m.id) for m in sorted(customer.machines, key=lambda m: m.queue_order) if m.active]


def _new_run(db: Session, customer_id: UUID, trigger: str, expected_ids: List[str],
             now: Optional[datetime] = None, agendado_para: Optional[datetime] = None) -> CustomerBackupRun:
    now = now or _utcnow()
    run = CustomerBackupRun(
        customer_id=customer_id,
        trigger=trigger,
        agendado_para=agendado_para,
        started_at=now,
        deadline_at=now + timedelta(hours=settings.RUN_DEADLINE_HOURS),
        closed_at=None,
        status=RUN_OPEN_STATUS,
        expected_machine_ids=list(expected_ids),
        email_sent=False,
        created_at=now,
    )
    db.add(run)
    db.flush()
    return run


_SEM_FILTRO = object()


def _open_runs(db: Session, customer_id: UUID, trigger: str, now: Optional[datetime] = None,
               agendado_para=_SEM_FILTRO) -> List[CustomerBackupRun]:
    """Rodadas abertas (e ainda no prazo) do Cliente, mais antigas primeiro. Com `agendado_para`, só as daquele
    horário da agenda."""
    q = db.query(CustomerBackupRun).filter(
        CustomerBackupRun.customer_id == customer_id,
        CustomerBackupRun.trigger == trigger,
        CustomerBackupRun.closed_at.is_(None),
    )
    if agendado_para is not _SEM_FILTRO:
        q = q.filter(CustomerBackupRun.agendado_para.is_(None) if agendado_para is None
                     else CustomerBackupRun.agendado_para == agendado_para)
    if now is not None:
        q = q.filter(CustomerBackupRun.deadline_at > now)
    return q.order_by(CustomerBackupRun.started_at, CustomerBackupRun.created_at, CustomerBackupRun.id).all()


def _ensure_expected(run: CustomerBackupRun, machine_id: UUID) -> None:
    ids = list(run.expected_machine_ids or [])
    if str(machine_id) not in ids:
        ids.append(str(machine_id))
        run.expected_machine_ids = ids  # reatribui: JSON não detecta mutação in-place


def open_queue_run(db: Session, customer: Customer, machine_ids: List[str]) -> CustomerBackupRun:
    """Abre (ou reaproveita, se já houver uma aberta) a rodada `queue` do Cliente. Não dá commit."""
    now = _utcnow()
    existing = _open_runs(db, customer.id, TRIGGER_QUEUE, now)
    if existing:
        run = existing[0]
        for mid in machine_ids:
            _ensure_expected(run, mid)
        return run
    return _new_run(db, customer.id, TRIGGER_QUEUE, machine_ids, now)


def finish_queue_run(db: Session, customer: Customer) -> None:
    """Fila terminou (inclusive pulando máquinas offline): encurta o prazo da rodada `queue`
    aberta para só o tempo do último ZIP chegar, em vez de esperar as 2h. Não dá commit."""
    now = _utcnow()
    limite = now + timedelta(seconds=settings.RUN_UPLOAD_GRACE_SECONDS)
    for run in _open_runs(db, customer.id, TRIGGER_QUEUE, now):
        if para_utc_naive(run.deadline_at) > limite:
            run.deadline_at = limite


def merge_duplicate_open_runs(db: Session, customer_id: UUID, trigger: str = TRIGGER_SCHEDULED,
                              now: Optional[datetime] = None) -> int:
    """Une rodadas abertas duplicadas (condição de corrida) na mais antiga do mesmo horário da agenda. Dá commit.

    Retorna quantas rodadas foram removidas.
    """
    grupos: dict = {}
    for run in _open_runs(db, customer_id, trigger, now or _utcnow()):
        grupos.setdefault(para_utc_naive(run.agendado_para), []).append(run)
    removidas = 0
    for runs in grupos.values():
        if len(runs) <= 1:
            continue
        keep, dups = runs[0], runs[1:]
        for dup in dups:
            for mid in (dup.expected_machine_ids or []):
                _ensure_expected(keep, mid)
            # Move pelo ORM (o backref tira o backup da coleção da duplicada antes do delete)
            for b in list(dup.backups):
                b.run = keep
            db.delete(dup)
        removidas += len(dups)
        logger.warning("Rodadas '%s' duplicadas do cliente %s unidas em %s (%d removida(s))",
                       trigger, customer_id, keep.id, len(dups))
    if removidas:
        db.commit()
    return removidas


def horario_do_relatorio(machine: Machine, agendado_para_local: Optional[datetime],
                         now: Optional[datetime] = None) -> Optional[datetime]:
    """Horário da agenda (UTC naive) que um relatório agendado atende. O agente >= 1.1.75 informa (hora local da
    máquina); o antigo não, e faz todo dia no horário da máquina/Cliente: vale o último desses horários."""
    offset = offset_utc_min(None, machine.telemetry)
    if agendado_para_local is not None:
        local = agendado_para_local.replace(tzinfo=None, second=0, microsecond=0)
        return local - timedelta(minutes=offset)
    agenda = agenda_da_maquina(machine)
    if agenda is None:
        return None
    diaria = montar_agenda("DIARIA", agenda["hora"], agenda["minuto"])
    now = para_utc_naive(now) or _utcnow()
    local = ultima_ocorrencia(diaria, now + timedelta(minutes=offset), 0)
    return local - timedelta(minutes=offset) if local is not None else None


def attach_report_to_run(db: Session, machine: Machine, backup: Backup, report_trigger: Optional[str],
                         agendado_para_local: Optional[datetime] = None) -> Optional[CustomerBackupRun]:
    """Associa o backup recém-criado à rodada do Cliente da máquina (criando-a se preciso). Dá commit.

    Deve ser chamada ANTES de avançar a fila (usa `customer.queue_active` do momento do relatório).
    Máquina sem Cliente: não faz nada e retorna None.
    """
    customer = machine.customer
    if customer is None:
        return None

    now = _utcnow()
    run = None
    if report_trigger == AGENT_TRIGGER_SCHEDULED:
        # Uma rodada por horário da agenda: os equipamentos semanais/mensais em outro horário têm e-mail próprio
        horario = horario_do_relatorio(machine, agendado_para_local, now)
        opened = _open_runs(db, customer.id, TRIGGER_SCHEDULED, now, horario)
        if opened:
            run = opened[0]
        else:
            esperadas = (maquinas_do_horario(customer.machines, horario) if horario is not None
                         else _active_machine_ids(customer))
            run = _new_run(db, customer.id, TRIGGER_SCHEDULED, esperadas or [str(machine.id)], now, horario)
    elif customer.queue_active:
        opened = _open_runs(db, customer.id, TRIGGER_QUEUE, now)
        run = opened[0] if opened else None

    if run is None:
        # Backup avulso (botão da máquina, recuperação de backup perdido, etc.)
        run = _new_run(db, customer.id, TRIGGER_MANUAL, [str(machine.id)], now)

    _ensure_expected(run, machine.id)
    backup.run_id = run.id
    db.commit()

    # Duas máquinas reportando ao mesmo tempo podem ter criado 2 rodadas agendadas:
    # re-consulta e une na mais antiga.
    if run.trigger == TRIGGER_SCHEDULED:
        try:
            merge_duplicate_open_runs(db, customer.id, TRIGGER_SCHEDULED, now)
        except Exception:
            db.rollback()
            logger.exception("Falha ao unir rodadas agendadas duplicadas do cliente %s", customer.id)
    return run


# ─── Situação da rodada ────────────────────────────────────────────────────

def _latest_backup_by_machine(run: CustomerBackupRun) -> dict:
    """{machine_id_str: Backup mais recente da máquina na rodada}."""
    latest: dict = {}
    for b in run.backups:
        key = str(b.machine_id)
        cur = latest.get(key)
        if cur is None or _report_time(b) >= _report_time(cur):
            latest[key] = b
    return latest


def _report_time(b: Backup) -> datetime:
    """Hora do relatório (finished_at ou created_at) em UTC naive (REGRA-001), datetime.min se não houver."""
    return para_utc_naive(b.finished_at or b.created_at) or datetime.min


def run_machine_ids(run: CustomerBackupRun) -> List[str]:
    """Máquinas da rodada: esperadas (na ordem) + eventuais extras que reportaram."""
    ids = list(run.expected_machine_ids or [])
    for b in run.backups:
        if str(b.machine_id) not in ids:
            ids.append(str(b.machine_id))
    return ids


def run_entries(db: Session, run: CustomerBackupRun) -> List[dict]:
    """Uma entrada por máquina da rodada: machine_id, name, machine, backup (ou None)."""
    latest = _latest_backup_by_machine(run)
    ids = run_machine_ids(run)
    machines = {}
    uuids = []
    for mid in ids:
        try:
            uuids.append(UUID(mid))
        except (ValueError, TypeError):
            pass
    if uuids:
        machines = {str(m.id): m for m in db.query(Machine).filter(Machine.id.in_(uuids)).all()}
    entries = []
    for mid in ids:
        m = machines.get(mid)
        entries.append({
            "machine_id": mid,
            "machine": m,
            "name": m.name if m else "(máquina removida)",
            "backup": latest.get(mid),
        })
    return entries


def compute_run_status(entries: List[dict]) -> str:
    """OK se todas reportaram OK/SEM_ARQUIVOS; ERRO se nenhuma reportou ou todas as que
    reportaram deram erro; senão PARCIAL."""
    reported = [e["backup"] for e in entries if e["backup"] is not None]
    if not reported or all(_is_error_status(b.status) for b in reported):
        return "ERRO"
    if len(reported) == len(entries) and all(is_ok_status(b.status) for b in reported):
        return "OK"
    return "PARCIAL"


def _still_running(run: CustomerBackupRun, now: datetime) -> bool:
    """Alguma máquina esperada, ainda sem relatório, está fazendo o backup agora (agente >= 1.1.8)?"""
    customer = run.customer
    now = para_utc_naive(now)
    if customer is None or now >= para_utc_naive(run.started_at) + timedelta(hours=settings.RUN_MAX_HOURS):
        return False
    latest = _latest_backup_by_machine(run)
    pendentes = {mid for mid in (run.expected_machine_ids or []) if mid not in latest}
    for m in customer.machines:
        if str(m.id) not in pendentes:
            continue
        ativo = bool((m.telemetry or {}).get("backup_em_andamento"))
        # O ping chega a cada ~15 s; sem ping recente o agente caiu e não vale esperar
        last_seen = para_utc_naive(m.last_seen)
        if ativo and last_seen is not None and (now - last_seen).total_seconds() < 120:
            return True
    return False


def _is_due(run: CustomerBackupRun, now: datetime) -> bool:
    # Tudo em UTC naive antes de comparar (REGRA-001): uma data com fuso vinda do banco derrubava o
    # fechamento com "can't subtract offset-naive and offset-aware datetimes"
    now = para_utc_naive(now)
    if now >= para_utc_naive(run.deadline_at):
        return not _still_running(run, now)
    latest = _latest_backup_by_machine(run)
    expected = list(run.expected_machine_ids or [])
    if not expected or any(mid not in latest for mid in expected):
        return False
    last_report = max(_report_time(b) for b in run.backups)
    return (now - last_report).total_seconds() > settings.RUN_UPLOAD_GRACE_SECONDS


# ─── Fechamento e e-mail ───────────────────────────────────────────────────

def send_run_email(db: Session, run: CustomerBackupRun, base_url: Optional[str] = None,
                   resend: bool = False) -> bool:
    """Envia o e-mail da rodada, grava `email_sent` e registra AgentLog na 1ª máquina. Dá commit."""
    customer = run.customer
    entries = run_entries(db, run)
    has_zip = any(e["backup"] is not None and e["backup"].zip_filename for e in entries)
    manual_name = entries[0]["name"] if run.trigger == TRIGGER_MANUAL and entries else None

    sent = False
    try:
        sent = send_customer_report(
            customer_name=customer.name if customer else "?",
            run_id=str(run.id),
            run_trigger=run.trigger,
            started_at=run.started_at,
            entries=[{
                "machine_id": e["machine"].id if e["machine"] is not None else None,
                "name": e["name"],
                "status": e["backup"].status if e["backup"] is not None else None,
                "nvr_results": (e["backup"].nvr_results or []) if e["backup"] is not None else [],
            } for e in entries],
            recipients=(customer.email_to or []) if customer else [],
            db=db,
            has_zip=has_zip,
            public_url=settings.PUBLIC_URL,
            base_url=base_url,
            manual_machine_name=manual_name,
        )
    except Exception:
        logger.exception("Falha ao montar/enviar o e-mail da rodada %s", run.id)
        sent = False

    run.email_sent = bool(sent or run.email_sent)

    first_machine = next((e["machine"] for e in entries if e["machine"] is not None), None)
    if first_machine is not None:
        recipients = (customer.email_to if customer else None) or []
        prefixo = "Reenvio do e-mail" if resend else "E-mail"
        if sent:
            msg = f"{prefixo} da rodada do cliente '{customer.name}' enviado com sucesso para: {', '.join(recipients)}."
        else:
            dest = ", ".join(recipients) if recipients else "nenhum destinatário cadastrado no cliente"
            msg = f"Falha no {prefixo.lower()} da rodada do cliente '{customer.name if customer else '?'}' ({dest}). Verifique configurações SMTP e destinatários."
        db.add(AgentLog(
            machine_id=first_machine.id,
            event_type="email_sent" if sent else "email_error",
            nivel="INFO" if sent else "ERROR",
            message=msg,
        ))
    db.commit()
    return bool(sent)


def close_run(db: Session, run: CustomerBackupRun, now: Optional[datetime] = None,
              send_email: bool = True) -> bool:
    """Fecha a rodada (closed_at/status) e envia o e-mail. Idempotente: só quem fecha envia.

    Retorna True se esta chamada fechou a rodada.
    """
    now = para_utc_naive(now) or _utcnow()
    status = compute_run_status(run_entries(db, run))
    # UPDATE condicional: evita fechar (e mandar e-mail) duas vezes
    result = db.execute(
        update(CustomerBackupRun)
        .where(CustomerBackupRun.id == run.id, CustomerBackupRun.closed_at.is_(None))
        .values(closed_at=now, status=status)
        .execution_options(synchronize_session=False)
    )
    if result.rowcount != 1:
        db.rollback()
        return False
    db.commit()
    db.refresh(run)
    if send_email:
        send_run_email(db, run)
    return True


def close_due_runs(db: Session, now: Optional[datetime] = None) -> List[UUID]:
    """Fecha as rodadas vencidas/completas e envia os e-mails. Idempotente.

    Chamada pela tarefa de fundo (a cada 30s) e exposta para testes. Retorna os IDs fechados.
    """
    now = para_utc_naive(now) or _utcnow()

    # Une duplicadas que a re-consulta do relatório não tenha resolvido
    dup_customers = {
        cid for (cid,) in db.query(CustomerBackupRun.customer_id).filter(
            CustomerBackupRun.closed_at.is_(None), CustomerBackupRun.trigger == TRIGGER_SCHEDULED,
        ).all()
    }
    for cid in dup_customers:
        try:
            merge_duplicate_open_runs(db, cid, TRIGGER_SCHEDULED, now)
        except Exception:
            db.rollback()
            logger.exception("Falha ao unir rodadas duplicadas do cliente %s", cid)

    closed: List[UUID] = []
    open_runs = db.query(CustomerBackupRun).filter(CustomerBackupRun.closed_at.is_(None)) \
        .order_by(CustomerBackupRun.started_at).all()
    for run in open_runs:
        try:
            if _is_due(run, now) and close_run(db, run, now):
                closed.append(run.id)
        except Exception:
            db.rollback()
            logger.exception("Falha ao fechar a rodada %s", run.id)
    return closed


def close_queue_run_on_cancel(db: Session, customer: Customer) -> Optional[CustomerBackupRun]:
    """Cancelamento da fila: fecha a rodada `queue` aberta; envia e-mail só se ≥1 máquina reportou."""
    runs = _open_runs(db, customer.id, TRIGGER_QUEUE)
    last = None
    for run in runs:
        reported = any(e["backup"] is not None for e in run_entries(db, run))
        if close_run(db, run, send_email=False) and reported:
            send_run_email(db, run)
        last = run
    return last


# ─── Resposta da API e ZIP unificado ───────────────────────────────────────

def run_to_dict(db: Session, run: CustomerBackupRun) -> dict:
    """Dados de CustomerRunResponse."""
    entries = run_entries(db, run)
    is_closed = run.closed_at is not None
    machines = []
    for e in entries:
        b = e["backup"]
        machines.append({
            "machine_id": e["machine_id"],
            "machine_name": e["name"],
            "backup_id": b.id if b is not None else None,
            "status": b.status if b is not None else (NOT_EXECUTED if is_closed else None),
            "zip": bool(b is not None and b.zip_filename),
        })
    return {
        "id": run.id,
        "trigger": run.trigger,
        "started_at": run.started_at,
        "deadline_at": run.deadline_at,
        "closed_at": run.closed_at,
        "status": run.status,
        "email_sent": bool(run.email_sent),
        "machines_expected": len(run.expected_machine_ids or []),
        "machines_reported": sum(1 for e in entries if e["backup"] is not None),
        "machines_ok": sum(1 for e in entries if e["backup"] is not None and is_ok_status(e["backup"].status)),
        "has_zip": any(m["zip"] for m in machines),
        "machines": machines,
    }


def write_extracted_backup(
    zf_out,
    path: Path,
    machine_name: str,
    machine_id: UUID,
    machine_zip_password: Optional[str],
    backup_filename: str,
    used_folders: set,
) -> bool:
    """Extrai os arquivos do ZIP individual da máquina (desencriptando com a senha da máquina se houver)
    e grava diretamente no ZIP do cliente sob a pasta da máquina, sem senha interna.
    Se encontrar zips aninhados gerados pelo agente (ex: backup.zip de cada equipamento), extrai
    o conteúdo diretamente para a pasta do equipamento, evitando que o usuário encontre um ZIP dentro de outro ZIP.
    """
    import io
    import pyzipper
    from services.crypto_service import decrypt as crypto_decrypt

    folder = _sanitize_name(machine_name)
    if folder in used_folders:
        folder = f"{folder}_{str(machine_id)[:8]}"
    used_folders.add(folder)

    machine_pw_plain = None
    if machine_zip_password:
        try:
            machine_pw_plain = crypto_decrypt(machine_zip_password)
        except Exception:
            logger.warning("Falha ao decriptar a senha da máquina %s — tentando sem senha.", machine_name)

    extracted_any = False
    try:
        # Tenta abrir com pyzipper (suporta AES e padrão)
        with pyzipper.AESZipFile(str(path), "r") as zf_in:
            if machine_pw_plain:
                zf_in.setpassword(machine_pw_plain.encode())
            for inner_name in zf_in.namelist():
                if inner_name.endswith("/"):
                    continue
                try:
                    data = zf_in.read(inner_name)
                    # Se o arquivo interno for um backup.zip gerado pelo agente, descompacta os arquivos reais
                    if inner_name.lower().endswith(".zip") and data.startswith(b"PK\x03\x04"):
                        try:
                            with zipfile.ZipFile(io.BytesIO(data), "r") as nested_zf:
                                parent_dir = inner_name.rsplit("/", 1)[0] if "/" in inner_name else ""
                                for nested_name in nested_zf.namelist():
                                    if not nested_name.endswith("/"):
                                        nested_data = nested_zf.read(nested_name)
                                        target_name = f"{folder}/{parent_dir}/{nested_name}" if parent_dir else f"{folder}/{nested_name}"
                                        zf_out.writestr(target_name, nested_data)
                                extracted_any = True
                                continue
                        except Exception as e_nested:
                            logger.debug("Arquivo %s não é um zip aninhado válido: %s", inner_name, e_nested)

                    arcname = f"{folder}/{inner_name}"
                    zf_out.writestr(arcname, data)
                    extracted_any = True
                except Exception as ex:
                    logger.warning("Falha ao extrair '%s' do ZIP de %s: %s", inner_name, machine_name, ex)
    except Exception as ex:
        logger.warning("Não foi possível abrir/decriptar o ZIP de %s: %s — tentando com zipfile padrão.", machine_name, ex)
        try:
            with zipfile.ZipFile(str(path), "r") as zf_std:
                if machine_pw_plain:
                    zf_std.setpassword(machine_pw_plain.encode())
                for inner_name in zf_std.namelist():
                    if inner_name.endswith("/"):
                        continue
                    data = zf_std.read(inner_name)
                    arcname = f"{folder}/{inner_name}"
                    zf_out.writestr(arcname, data)
                    extracted_any = True
        except Exception as ex2:
            logger.error("Falha total ao abrir o ZIP de %s: %s — incluindo o ZIP original.", machine_name, ex2)
            zf_out.write(str(path), arcname=f"{folder}/{backup_filename}")
            extracted_any = True

    return extracted_any


def _item_zip(machine: Machine, backup: Backup, customer) -> dict:
    """Cópia simples do que o ZIP precisa de uma máquina/backup (sem ORM: a montagem roda fora da transação)."""
    return {
        "machine_id": machine.id,
        "machine_name": machine.name,
        "zip_password": machine.zip_password,
        "zip_filename": backup.zip_filename,
        "date_str": (backup.started_at or backup.created_at).strftime("%d-%m-%Y"),
        "customer": SimpleNamespace(id=customer.id, name=customer.name) if customer is not None else None,
    }


def _senha_do_cliente(customer, client_password: Optional[str]) -> Optional[str]:
    if client_password is None and customer is not None and customer.zip_password:
        from services.crypto_service import decrypt as crypto_decrypt
        try:
            return crypto_decrypt(customer.zip_password)
        except Exception:
            logger.warning("Falha ao decriptar senha do cliente %s", customer.name)
    return client_password


def _montar_zip(db: Session, itens: List[dict], client_password: Optional[str]):
    """Monta o ZIP do Cliente a partir dos itens (`_item_zip`). Antes devolve a conexão do banco ao pool: procurar
    e ler os ZIPs num disco lento pode levar minutos, e a sessão ficava "idle in transaction" segurando uma conexão
    do pool durante toda a montagem (pool esgotado em 24/11/2026).
    Com senha, protege o ZIP do Cliente (AES-WZ); os arquivos internos ficam sem senha. None se nada foi achado."""
    import pyzipper

    encerrar_transacao(db)

    tmp = tempfile.SpooledTemporaryFile(max_size=64 * 1024 * 1024)
    found_any = False
    used_folders: set = set()

    try:
        if client_password:
            zf_context = pyzipper.AESZipFile(
                tmp, "w", compression=pyzipper.ZIP_DEFLATED, encryption=pyzipper.WZ_AES
            )
        else:
            zf_context = pyzipper.AESZipFile(
                tmp, "w", compression=pyzipper.ZIP_DEFLATED
            )

        with zf_context as zf_out:
            if client_password:
                zf_out.setpassword(client_password.encode())

            for it in itens:
                path = get_zip_path(it["machine_id"], it["machine_name"], it["zip_filename"],
                                    date_str=it["date_str"], customer=it["customer"])
                if not path or not path.exists():
                    continue
                if write_extracted_backup(zf_out, path, it["machine_name"], it["machine_id"], it["zip_password"],
                                          it["zip_filename"], used_folders):
                    found_any = True
    except Exception:
        tmp.close()
        raise

    if not found_any:
        tmp.close()
        return None
    tmp.seek(0)
    return tmp


def build_single_backup_zip_with_customer_password(
    db: Session,
    backup: Backup,
    client_password: Optional[str] = None,
):
    """Gera o arquivo de um backup individual de máquina utilizando a senha do Cliente.
    Se o cliente possuir senha configurada, protege o ZIP com a senha do cliente (AES-WZ).
    Se o cliente usar padrão (sem senha), gera o ZIP sem senha.
    Os arquivos internos da máquina são desencriptados com a senha da máquina e gravados sem senha interna.
    """
    machine = backup.machine
    if not machine or not backup.zip_filename:
        return None
    customer = machine.customer
    itens = [_item_zip(machine, backup, customer)]
    return _montar_zip(db, itens, _senha_do_cliente(customer, client_password))


def build_run_zip(db: Session, run: CustomerBackupRun, client_password: Optional[str] = None):
    """Gera o ZIP consolidado da rodada do cliente.

    Se `client_password` for informado (ou configurado no cliente), protege o ZIP do cliente com essa senha (AES-WZ).
    Os arquivos dentro das pastas das máquinas ficam descompactados/sem senha interna.
    """
    itens = []
    for e in run_entries(db, run):
        b, m = e["backup"], e["machine"]
        if b is None or m is None or not b.zip_filename:
            continue
        itens.append(_item_zip(m, b, m.customer or run.customer))
    return _montar_zip(db, itens, _senha_do_cliente(run.customer, client_password))


def build_client_zip_with_password(db: Session, run: CustomerBackupRun, client_password: str):
    """Alias compatível com código existente: chama build_run_zip com a senha informada."""
    return build_run_zip(db, run, client_password=client_password)


def build_customer_latest_zip(db: Session, customer: Customer, client_password: Optional[str] = None):
    """Gera o ZIP com os backups mais recentes de todas as máquinas do cliente.
    Se o cliente possuir senha configurada, protege o ZIP com essa senha (AES-WZ).
    Os arquivos dentro das pastas das máquinas ficam sem senha interna.
    """
    itens = []
    for machine in sorted(customer.machines, key=lambda m: m.queue_order):
        latest = (
            db.query(Backup)
            .filter(Backup.machine_id == machine.id, Backup.zip_filename.isnot(None))
            .order_by(Backup.started_at.desc())
            .first()
        )
        if not latest or not latest.zip_filename:
            continue
        itens.append(_item_zip(machine, latest, customer))
    return _montar_zip(db, itens, _senha_do_cliente(customer, client_password))


def iter_file(f, chunk_size: int = 1024 * 1024) -> Iterator[bytes]:
    """Lê o arquivo em blocos para StreamingResponse e fecha ao final."""
    try:
        while True:
            chunk = f.read(chunk_size)
            if not chunk:
                break
            yield chunk
    finally:
        f.close()


def run_zip_filename(run: CustomerBackupRun) -> str:
    customer_name = _sanitize_name(run.customer.name if run.customer else "cliente")
    date_str = ((run.started_at or _utcnow()) - timedelta(hours=3)).strftime("%d-%m-%Y")
    return f"rodada_{customer_name}_{date_str}.zip"
