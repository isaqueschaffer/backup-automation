"""Máquinas (tabela `clients`): computadores ou Mikrotik com o agente. Cadastro, chave de API, pedidos ao agente
(backup, reinício) e logs. Ver o glossário em docs/CONVENCOES.md."""
import logging
from datetime import datetime, timezone
from typing import List, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func
from sqlalchemy.orm import Session, joinedload, selectinload

from auth import generate_api_key, Contexto, get_contexto, get_contexto_visualizador, operacao
from database import get_db
from models import Machine, Backup, AgentLog
from routers._comum import escapar_like
from schemas import MachineCreate, MachineRenomear, MachineUpdate, MachineResponse, MachineWithKey, AgentLogResponse
from services.agent_logs import EVENTO_DETALHE, registrar_alteracao
from services.agenda import ONLINE_LIMITE_S, agenda_do_registro, aplicar_agenda, montar_agenda
from services.crypto_service import encrypt
from services.escopo import (
    filtrar_maquinas,
    filtrar_por_conta,
    obter_cliente,
    obter_maquina,
    conta_para_criacao,
)
from services.storage_service import (
    move_machine_to_trash,
    mover_pasta_imagens,
    mover_imagens_para_lixeira,
    pasta_imagens_da_maquina,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/machines", tags=["Máquinas"])


def check_machine_online(machine: Machine) -> bool:
    """Máquina ativa com ping nos últimos ONLINE_LIMITE_S (180) segundos. Compara com fuso explícito (exceção
    IC-011 à REGRA-001: só leitura, nada é gravado)."""
    if not machine.active or not machine.last_seen:
        return False
    last_seen = machine.last_seen
    if last_seen.tzinfo is None:
        last_seen = last_seen.replace(tzinfo=timezone.utc)
    return (datetime.now(timezone.utc) - last_seen).total_seconds() < ONLINE_LIMITE_S


def machine_to_response(machine: Machine, schema=MachineResponse):
    """Máquina no formato da resposta (MachineResponse ou MachineWithKey), com online, nº de equipamentos e Cliente."""
    data = schema.model_validate(machine)
    data.nvr_count = len(machine.equipamentos)

    # Usa datetime com fuso UTC explícito para compatibilidade
    # total com PostgreSQL (que retorna timestamps timezone-aware)
    data.current_server_time = datetime.now(timezone.utc)
    data.is_online = check_machine_online(machine)

    # Máquina vinculada a um Cliente usa o horário do Cliente
    data.schedule_from_customer = machine.customer_id is not None
    # ...e os e-mails do relatório também são os do Cliente (1 e-mail por rodada)
    data.email_from_customer = machine.customer_id is not None
    if machine.customer is not None:
        data.customer_name = machine.customer.name

    return data


def _get_machine_or_404(machine_id: UUID, db: Session, ctx: Contexto) -> Machine:
    """Máquina da conta do contexto (REGRA-010); de outra conta ou inexistente = 404."""
    return obter_maquina(db, ctx, machine_id)


def next_queue_order(db: Session, customer_id: UUID, exclude_machine_id: Optional[UUID] = None) -> int:
    """Próxima posição (último + 1) na fila do Cliente."""
    q = db.query(func.max(Machine.queue_order)).filter(Machine.customer_id == customer_id)
    if exclude_machine_id is not None:
        q = q.filter(Machine.id != exclude_machine_id)
    current_max = q.scalar()
    return 0 if current_max is None else current_max + 1


@router.get("", response_model=List[MachineResponse])
def list_machines(
    customer_id: Optional[UUID] = Query(None, description="Só máquinas deste Cliente"),
    unassigned: bool = Query(False, description="Só máquinas sem Cliente"),
    db: Session = Depends(get_db),
    ctx: Contexto = Depends(get_contexto),
):
    """Lista as máquinas (computadores/Mikrotik com o agente): online, último contato, último backup, versão e
    telemetria (CPU, RAM, discos). Filtre por customer_id. 'nvr_count' conta equipamentos de QUALQUER tipo."""
    # Carrega equipamentos e cliente em lote para evitar N+1 em machine_to_response
    q = db.query(Machine).options(selectinload(Machine.equipamentos), joinedload(Machine.customer))
    if customer_id is not None:
        q = q.filter(Machine.customer_id == customer_id)
    if unassigned:
        q = q.filter(Machine.customer_id.is_(None))
    q = filtrar_maquinas(filtrar_por_conta(q, Machine.conta_id, ctx), Machine.id, ctx)
    machines = q.order_by(Machine.created_at.desc()).all()
    return [machine_to_response(m) for m in machines]


@router.post("", response_model=MachineWithKey, status_code=status.HTTP_201_CREATED, dependencies=[operacao("maquinas")])
def create_machine(
    body: MachineCreate,
    db: Session = Depends(get_db),
    ctx: Contexto = Depends(get_contexto),
):
    """Cadastra uma máquina nova e devolve a chave de API do agente (mostrada só uma vez)."""
    agenda = montar_agenda(body.agenda_frequencia, body.backup_hour, body.backup_minute,
                           body.agenda_dia_semana, body.agenda_dia_mes)
    queue_order = 0
    customer = None
    if body.customer_id is not None:
        customer = obter_cliente(db, ctx, body.customer_id)
        # Vinculada: herda a agenda do Cliente e entra no fim da fila
        agenda = agenda_do_registro(customer) or agenda
        queue_order = next_queue_order(db, customer.id)
        conta_id = customer.conta_id
    else:
        conta_id = conta_para_criacao(db, ctx)

    raw_key, key_hash = generate_api_key()
    machine = Machine(
        conta_id=conta_id,
        name=body.name,
        api_key_hash=key_hash,
        api_key_prefix=raw_key[:16],
        zip_password=encrypt(body.zip_password) if body.zip_password else None,
        email_to=body.email_to,
        email_incluir_saude=body.email_incluir_saude,
        active=body.active,
        agente_tipo=body.agente_tipo,
        customer_id=customer.id if customer else None,
        queue_order=queue_order,
    )
    aplicar_agenda(machine, agenda)
    db.add(machine)
    db.flush()  # gera o id da máquina para o evento
    registrar_alteracao(db, machine.id, ctx.feito_por, f"cadastrou a máquina '{body.name}'.")
    db.commit()
    db.refresh(machine)

    # Atributo temporário para o Pydantic v2 ler a chave em texto puro
    machine.api_key = raw_key
    return machine_to_response(machine, MachineWithKey)


@router.get("/{machine_id}", response_model=MachineResponse)
def get_machine(
    machine_id: UUID,
    db: Session = Depends(get_db),
    ctx: Contexto = Depends(get_contexto),
):
    """Uma máquina: online, último contato, último backup, versão do agente e telemetria (CPU, RAM, discos)."""
    return machine_to_response(_get_machine_or_404(machine_id, db, ctx))


# Campos da máquina que entram no evento de alteração (só o nome do campo, nunca o valor: a senha do ZIP é segredo)
_ROTULOS_MAQUINA = {
    "name": "nome", "backup_hour": "horário do backup", "backup_minute": "horário do backup",
    "agenda_frequencia": "agenda do backup", "agenda_dia_semana": "agenda do backup", "agenda_dia_mes": "agenda do backup",
    "email_to": "e-mails do relatório", "email_incluir_saude": "saúde no e-mail", "active": "ativa/inativa", "zip_password": "senha do ZIP",
    "agente_tipo": "onde o agente roda",
}


@router.put("/{machine_id}", response_model=MachineResponse, dependencies=[operacao("maquinas")])
def update_machine(
    machine_id: UUID,
    body: MachineUpdate,
    db: Session = Depends(get_db),
    ctx: Contexto = Depends(get_contexto),
):
    """Altera uma máquina (nome, agenda, e-mails, ativo, Cliente)."""
    machine = _get_machine_or_404(machine_id, db, ctx)
    changes = body.model_dump(exclude_none=True)

    # Agenda: o que não veio no corpo mantém o atual (o dia que não se aplica à frequência é descartado)
    campos_agenda = ("backup_hour", "backup_minute", "agenda_frequencia", "agenda_dia_semana", "agenda_dia_mes")
    atual = agenda_do_registro(machine) or montar_agenda("DIARIA", 2, 0)
    nova_agenda = montar_agenda(
        changes.get("agenda_frequencia", atual["frequencia"]), changes.get("backup_hour", atual["hora"]),
        changes.get("backup_minute", atual["minuto"]), changes.get("agenda_dia_semana", atual["dia_semana"]),
        changes.get("agenda_dia_mes", atual["dia_mes"]),
    )
    changes = {k: v for k, v in changes.items() if k not in campos_agenda}

    # Máquina vinculada: a agenda é definida pelo Cliente
    if machine.customer is not None and nova_agenda != atual:
        raise HTTPException(
            status_code=400,
            detail=f"Agenda do backup definida pelo cliente {machine.customer.name}. Altere no cliente.",
        )

    # Máquina vinculada: os e-mails do relatório são definidos pelo Cliente
    if machine.customer is not None and "email_to" in changes and list(changes["email_to"]) != list(machine.email_to or []):
        raise HTTPException(
            status_code=400,
            detail=f"E-mails definidos pelo cliente {machine.customer.name}. Altere no cliente.",
        )

    # Máquina vinculada: inclusão de saúde no e-mail é definida pelo Cliente
    if (
        machine.customer is not None
        and "email_incluir_saude" in changes
        and bool(changes["email_incluir_saude"]) != bool(machine.email_incluir_saude)
    ):
        raise HTTPException(
            status_code=400,
            detail=f"Opções do e-mail definidas pelo cliente {machine.customer.name}. Altere no cliente.",
        )

    nome_antigo = machine.name
    antes = {c: getattr(machine, c) for c in _ROTULOS_MAQUINA}
    time_changed = machine.customer is None and aplicar_agenda(machine, nova_agenda)
    for field, value in changes.items():
        if field == "zip_password":
            setattr(machine, field, encrypt(value.strip()) if (value and value.strip()) else None)
        else:
            setattr(machine, field, value)

    if time_changed:
        machine.restart_requested = True

    alterados = list(dict.fromkeys(r for c, r in _ROTULOS_MAQUINA.items() if getattr(machine, c) != antes[c]))
    if alterados:
        renomeou = f" (antes '{nome_antigo}')" if machine.name != nome_antigo else ""
        registrar_alteracao(
            db, machine.id, ctx.feito_por, f"alterou a máquina '{machine.name}'{renomeou}: {', '.join(alterados)}.",
        )
    db.commit()
    db.refresh(machine)

    if machine.name != nome_antigo:
        try:
            mover_pasta_imagens(
                pasta_imagens_da_maquina(machine.customer, nome_antigo),
                pasta_imagens_da_maquina(machine.customer, machine.name),
            )
        except Exception:
            logger.exception("Falha ao mover pasta de imagens da máquina %s após renomear", machine.id)

    return machine_to_response(machine)


@router.put("/{machine_id}/nome", response_model=MachineResponse, dependencies=[operacao("maquinas", get_contexto_visualizador)])
def renomear_machine(
    machine_id: UUID,
    body: MachineRenomear,
    db: Session = Depends(get_db),
    ctx: Contexto = Depends(get_contexto_visualizador),
):
    """Renomeia a máquina, sem mexer em mais nada. ADMIN e VISUALIZADOR podem; LEITURA não. O nome vale para todos
    os usuários e aparece nos e-mails. Fica na Auditoria como as outras alterações."""
    return update_machine(machine_id, MachineUpdate(name=body.name), db, ctx)


@router.delete("/{machine_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[operacao("maquinas")])
def delete_machine(
    machine_id: UUID,
    db: Session = Depends(get_db),
    ctx: Contexto = Depends(get_contexto),
):
    """Exclui uma máquina com os equipamentos dela. Confirme com o usuário antes."""
    machine = _get_machine_or_404(machine_id, db, ctx)

    # Guarda os dados necessários antes do commit (o objeto fica inválido após o delete)
    machine_pk = machine.id
    machine_name = machine.name
    customer_ref = machine.customer

    # Remove os backups associados no banco para evitar erro de Foreign Key
    db.query(Backup).filter(Backup.machine_id == machine_id).delete(synchronize_session=False)

    db.delete(machine)
    db.commit()

    # Move a pasta de backups para a lixeira somente DEPOIS do commit do banco:
    # se o commit falhar, os arquivos permanecem no lugar.
    try:
        move_machine_to_trash(machine_pk, machine_name)
    except Exception:
        logger.exception("Máquina %s removida do banco, mas falhou ao mover os arquivos para a lixeira", machine_pk)

    try:
        mover_imagens_para_lixeira(customer_ref, machine_name)
    except Exception:
        logger.exception("Falha ao mover imagens da máquina %s para a lixeira", machine_name)


@router.post("/{machine_id}/rotate-key", response_model=MachineWithKey, dependencies=[operacao("maquinas")])
def rotate_api_key(
    machine_id: UUID,
    db: Session = Depends(get_db),
    ctx: Contexto = Depends(get_contexto),
):
    """Gera uma chave de API nova para o agente da máquina (a antiga para de funcionar). Confirme antes."""
    machine = _get_machine_or_404(machine_id, db, ctx)
    raw_key, key_hash = generate_api_key()
    machine.api_key_hash = key_hash
    machine.api_key_prefix = raw_key[:16]
    registrar_alteracao(db, machine.id, ctx.feito_por, "gerou uma nova chave de API da máquina.")
    db.commit()
    db.refresh(machine)

    # Atributo temporário para o Pydantic v2 ler a chave em texto puro
    machine.api_key = raw_key
    return machine_to_response(machine, MachineWithKey)


def _flag_all_online(db: Session, flag: str, ctx: Contexto, descricao: str) -> dict:
    """Marca `flag` em todas as máquinas ativas e online; offline ficam de fora."""
    machines = filtrar_por_conta(db.query(Machine).filter(Machine.active == True), Machine.conta_id, ctx).all()
    queued = skipped = 0
    for m in machines:
        if check_machine_online(m):
            setattr(m, flag, True)
            if flag == "backup_requested":
                m.backup_equipamentos = None  # todos os equipamentos
            registrar_alteracao(db, m.id, ctx.feito_por, f"{descricao} (em todas as máquinas online).")
            queued += 1
        else:
            skipped += 1
    db.commit()
    return {"queued": queued, "skipped_offline": skipped}


@router.post("/trigger-backup-all", dependencies=[operacao("backups")])
def trigger_backup_all(
    db: Session = Depends(get_db),
    ctx: Contexto = Depends(get_contexto),
):
    """Solicita backup em todas as máquinas online."""
    return _flag_all_online(db, "backup_requested", ctx, "solicitou o backup")


@router.post("/restart-agent-all", dependencies=[operacao("agentes")])
def restart_agent_all(
    db: Session = Depends(get_db),
    ctx: Contexto = Depends(get_contexto),
):
    """Solicita reinício do agente em todas as máquinas online."""
    return _flag_all_online(db, "restart_requested", ctx, "solicitou o reinício do agente")


@router.post("/{machine_id}/trigger-backup", dependencies=[operacao("backups")])
def trigger_backup(
    machine_id: UUID,
    db: Session = Depends(get_db),
    ctx: Contexto = Depends(get_contexto),
):
    """Pede ao agente da máquina um backup agora (vale no próximo contato, ~15 s)."""
    machine = _get_machine_or_404(machine_id, db, ctx)
    machine.backup_requested = True
    machine.backup_equipamentos = None  # botão da máquina: todos os equipamentos, qualquer que seja a agenda
    registrar_alteracao(db, machine.id, ctx.feito_por, "solicitou o backup da máquina pelo painel.")
    db.commit()
    return {"status": "ok", "message": "Backup da máquina solicitado via dashboard"}


@router.post("/{machine_id}/restart-agent", dependencies=[operacao("agentes")])
def request_agent_restart(
    machine_id: UUID,
    db: Session = Depends(get_db),
    ctx: Contexto = Depends(get_contexto),
):
    """Solicita o reinício do agente da máquina no próximo ping."""
    machine = _get_machine_or_404(machine_id, db, ctx)
    machine.restart_requested = True
    registrar_alteracao(db, machine.id, ctx.feito_por, "solicitou o reinício do agente pelo painel.")
    db.commit()
    return {"queued": True}


@router.get("/{machine_id}/logs", response_model=List[AgentLogResponse])
def get_machine_logs(
    machine_id: UUID,
    db: Session = Depends(get_db),
    ctx: Contexto = Depends(get_contexto),
    limit: int = Query(50, ge=1, le=1000),
    incluir_pings: bool = True,
    incluir_detalhe: bool = True,
    nivel: Optional[str] = Query(None),
    q: Optional[str] = Query(None, max_length=100),
    equipamento: Optional[str] = Query(None, max_length=255),
):
    """Últimos logs enviados pelo agente da máquina (erros de backup, de conexão etc.)."""
    _get_machine_or_404(machine_id, db, ctx)
    query_logs = db.query(AgentLog).filter(AgentLog.machine_id == machine_id)
    if not incluir_pings:
        query_logs = query_logs.filter(AgentLog.event_type != "ping")
    if not incluir_detalhe:
        query_logs = query_logs.filter(AgentLog.event_type != EVENTO_DETALHE)

    if nivel is not None:
        partes = [p for p in (p.strip().upper() for p in nivel.split(",")) if p]
        if any(p not in ("INFO", "WARNING", "ERROR") for p in partes):
            raise HTTPException(status_code=422, detail="Nível inválido")
        if partes:
            query_logs = query_logs.filter(AgentLog.nivel.in_(partes))

    if q:
        query_logs = query_logs.filter(AgentLog.message.ilike(f"%{escapar_like(q)}%", escape="\\"))

    if equipamento is not None:
        query_logs = query_logs.filter(AgentLog.equipamento == equipamento)

    return query_logs.order_by(AgentLog.created_at.desc()).limit(limit).all()
