"""Clientes/Setores (tabela `client_groups`): cadastro, vínculo de máquinas, fila de backup sequencial, rodadas e
downloads. Ver o glossário em docs/CONVENCOES.md."""
import logging
import threading
from typing import List, Optional
from uuid import UUID
from datetime import date, datetime

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session, selectinload

from auth import Contexto, get_contexto, operacao
from database import get_db
from models import Machine, Customer, AgentLog, CustomerBackupRun
from schemas import (
    CustomerCreate,
    CustomerUpdate,
    CustomerResponse,
    CustomerQueueOrder,
    CustomerRunResponse,
)
from routers._comum import responder_zip_da_rodada
from routers.machines import machine_to_response, check_machine_online, next_queue_order
from services.escopo import (
    exigir_cliente_inteiro,
    filtrar_por_conta,
    maquinas_visiveis,
    obter_cliente,
    ve_cliente_inteiro,
    obter_maquina,
    conta_para_criacao,
)
from services.storage_service import (
    reorganizar_maquina,
    renomear_pasta_do_cliente,
    remover_pasta_vazia_do_cliente,
    mover_pasta_imagens,
    pasta_imagens_da_maquina,
)
from services.backup_runs import (
    build_customer_latest_zip,
    close_queue_run_on_cancel,
    iter_file,
    open_queue_run,
    run_to_dict,
    send_run_email,
)
from services.crypto_service import encrypt as crypto_encrypt
from services.secoes import mover_secoes_da_maquina
from services.agenda import agenda_do_registro, aplicar_agenda, montar_agenda
from services.contas import rotulos_da_conta

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/clients", tags=["Clientes"])

QUEUE_ACTIVE_DETAIL = "Fila de backup do cliente {name} em andamento. Aguarde a conclusão ou cancele a fila."


def _compute_health(machines: list) -> str:
    """Saúde do Cliente pelo último backup de cada máquina: NO_DATA, ALL_OK, ALL_ERROR ou PARTIAL."""
    if not any(m.last_backup_at for m in machines):
        return "NO_DATA"
    statuses = [m.last_backup_status for m in machines if m.last_backup_status]
    if not statuses:
        return "NO_DATA"
    if all(s == "OK" for s in statuses):
        return "ALL_OK"
    if all(s == "ERROR" for s in statuses):
        return "ALL_ERROR"
    return "PARTIAL"


def _load_customers_query(db: Session):
    """Query de clientes com máquinas e equipamentos carregados em lote (evita N+1)."""
    return db.query(Customer).options(
        selectinload(Customer.machines).selectinload(Machine.equipamentos)
    )


def _get_customer_or_404(customer_id: UUID, db: Session, ctx: Contexto) -> Customer:
    """Cliente da conta do contexto (REGRA-010); de outra conta ou inexistente = 404."""
    return obter_cliente(db, ctx, customer_id)


def _active_queue_machines(customer: Customer) -> list:
    """Máquinas ativas do cliente na ordem da fila."""
    return sorted([m for m in customer.machines if m.active], key=lambda m: m.queue_order)


def _auto_unlock_queue(customer: Customer) -> bool:
    """Destrava a fila se ela está ativa mas a máquina atual está offline ou não existe.

    Não dá commit (o chamador decide). Retorna True se destravou.
    """
    if not customer.queue_active:
        return False
    queue = _active_queue_machines(customer)
    curr_idx = customer.queue_current_index if customer.queue_current_index is not None else 0
    curr_machine = queue[curr_idx] if 0 <= curr_idx < len(queue) else None
    if not curr_machine or not check_machine_online(curr_machine):
        customer.queue_active = False
        customer.queue_current_index = None
        return True
    return False


def _ensure_queue_idle(customer: Customer, db: Session) -> None:
    """409 se a fila do cliente estiver em andamento (depois do auto-destravamento)."""
    if _auto_unlock_queue(customer):
        db.commit()
    if customer.queue_active:
        raise HTTPException(status_code=409, detail=QUEUE_ACTIVE_DETAIL.format(name=customer.name))


def _to_response(customer: Customer, db: Session, commit: bool = True, ctx: Optional[Contexto] = None) -> CustomerResponse:
    """Cliente com as máquinas e os totais. Também usado em rotas GET e pode gravar (auto-destravamento da fila):
    com commit=False o chamador fica responsável pelo commit. Com `ctx` de usuário restrito a algumas máquinas, só
    elas entram na resposta e nos totais."""
    if _auto_unlock_queue(customer) and commit:
        db.commit()

    maquinas = maquinas_visiveis(ctx, customer.machines) if ctx is not None else list(customer.machines)
    machines_resp = [machine_to_response(m) for m in maquinas]
    machines_online = sum(1 for m in machines_resp if m.is_online)
    last_backups = [m.last_backup_at for m in maquinas if m.last_backup_at]
    last_backup_at = max(last_backups) if last_backups else None

    return CustomerResponse(
        id=customer.id,
        name=customer.name,
        description=customer.description,
        active=customer.active,
        backup_hour=customer.backup_hour,
        backup_minute=customer.backup_minute,
        agenda_frequencia=customer.agenda_frequencia or "DIARIA",
        agenda_dia_semana=customer.agenda_dia_semana,
        agenda_dia_mes=customer.agenda_dia_mes,
        created_at=customer.created_at,
        email_to=list(customer.email_to or []),
        email_incluir_saude=bool(customer.email_incluir_saude),
        backup_sob_demanda=bool(customer.backup_sob_demanda),
        machines_total=len(maquinas),
        machines_online=machines_online,
        health=_compute_health(maquinas),
        last_backup_at=last_backup_at,
        queue_active=customer.queue_active,
        queue_current_index=customer.queue_current_index,
        has_zip_password=bool(customer.zip_password),
        glpi_entidade_id=customer.glpi_entidade_id,
        glpi_entidade_nome=customer.glpi_entidade_nome,
        glpi_auto_ativo=bool(customer.glpi_auto_ativo),
        glpi_backup_ativo=bool(customer.glpi_backup_ativo),
        machines=machines_resp,
    )


@router.get("", response_model=List[CustomerResponse])
def list_customers(db: Session = Depends(get_db), ctx: Contexto = Depends(get_contexto)):
    """Lista os Clientes/Setores da conta com as máquinas de cada um (online, último backup, telemetria).
    Atenção: 'nvr_count' de cada máquina conta equipamentos de QUALQUER tipo, não gravadores. Para o estado de
    um Cliente (câmeras, problemas) use visao_geral_cliente."""
    customers = filtrar_por_conta(_load_customers_query(db), Customer.conta_id, ctx).order_by(Customer.name).all()
    if ctx.maquinas_permitidas is not None:
        customers = [c for c in customers if maquinas_visiveis(ctx, c.machines)]
    # Um único commit no final (um commit por cliente expiraria os objetos já carregados
    # e reintroduziria o N+1). Esta rota GET grava apenas no auto-destravamento da fila.
    result = [_to_response(c, db, commit=False, ctx=ctx) for c in customers]
    db.commit()
    return result


@router.post("", response_model=CustomerResponse, status_code=status.HTTP_201_CREATED, dependencies=[operacao("clientes")])
def create_customer(body: CustomerCreate, db: Session = Depends(get_db), ctx: Contexto = Depends(get_contexto)):
    """Cria um Cliente/Setor (agenda do backup e e-mails do relatório)."""
    encrypted_pw = crypto_encrypt(body.zip_password) if body.zip_password else None
    customer = Customer(
        conta_id=conta_para_criacao(db, ctx),
        name=body.name,
        description=body.description or None,
        active=body.active,
        email_to=body.email_to,
        email_incluir_saude=body.email_incluir_saude,
        backup_sob_demanda=bool(body.backup_sob_demanda),
        zip_password=encrypted_pw,
    )
    aplicar_agenda(customer, montar_agenda(body.agenda_frequencia, body.backup_hour, body.backup_minute,
                                           body.agenda_dia_semana, body.agenda_dia_mes))
    db.add(customer)
    db.commit()
    db.refresh(customer)
    return _to_response(customer, db)


# ─── Relatório de período (histórico) ──────────────────────────────────────
# Fica antes de "/{customer_id}": senão o caminho seria lido como o id de um Cliente.
MAX_ITENS_RELATORIO = 500


@router.get("/relatorio-periodo", response_class=Response)
def baixar_relatorio_periodo(
    clientes: List[UUID] = Query(default=[], description="Clientes/Setores inteiros (todas as máquinas que o usuário vê neles)"),
    maquinas: List[UUID] = Query(default=[], description="Máquinas avulsas, de qualquer Cliente/Setor"),
    periodo: str = Query("7d", description="24h, 7d, 30d, 90d ou 1a (ignorado quando houver 'de'/'ate')"),
    de: Optional[date] = Query(None, description="Data inicial (AAAA-MM-DD, dia de Brasília)"),
    ate: Optional[date] = Query(None, description="Data final, inclusive (AAAA-MM-DD)"),
    db: Session = Depends(get_db),
    ctx: Contexto = Depends(get_contexto),
):
    """Relatório de período em PDF, gerado na hora a partir do histórico (desde 17/12/2026; substituiu o relatório
    mensal da tela do Cliente). Entram os Clientes/Setores escolhidos (todas as máquinas que o usuário vê neles) e as
    máquinas avulsas; um PDF só, separado por Cliente/Setor. Começa pela situação atual (desde 29/12/2026): quantas
    ONUs, câmeras, ramais, antenas e centrais estão com problema, quais e há quanto tempo. O histórico vem no final:
    disponibilidade de cada máquina, ocorrências do período, piores itens e CPU/RAM/disco do servidor. Período como no Histórico da
    máquina. Qualquer papel; Cliente ou máquina de fora do escopo = 404. Divide com o relatório geral o limite de 2
    relatórios ao mesmo tempo (429). Grupo de operação `relatorios` bloqueado para a conta = 403 (desde 23/12/2026;
    conferido aqui dentro para valer também pelo MCP)."""
    from services import relatorio_pdf, relatorio_periodo
    from services.historico_consulta import resolver_periodo
    from services.permissoes import GRUPOS_OPERACAO

    if not ctx.pode_operacao("relatorios"):
        raise HTTPException(
            status_code=403,
            detail=f"Operação não liberada para esta conta ({GRUPOS_OPERACAO['relatorios'][0]}). Fale com a Trilan.",
        )

    if not clientes and not maquinas:
        raise HTTPException(status_code=400, detail="Escolha ao menos um Cliente/Setor ou uma máquina.")
    if len(clientes) + len(maquinas) > MAX_ITENS_RELATORIO:
        raise HTTPException(status_code=400, detail=f"Escolha no máximo {MAX_ITENS_RELATORIO} itens.")
    agora = datetime.utcnow()
    p = resolver_periodo(periodo, de, ate, agora)

    escolhidas = {}
    for cid in dict.fromkeys(clientes):
        for m in maquinas_visiveis(ctx, obter_cliente(db, ctx, cid).machines):
            escolhidas[m.id] = m
    for mid in dict.fromkeys(maquinas):
        m = obter_maquina(db, ctx, mid)
        escolhidas[m.id] = m

    conta = next((m.conta for m in escolhidas.values() if m.conta is not None), None)
    rotulos = rotulos_da_conta(conta)
    grupos = relatorio_periodo.agrupar_por_cliente(list(escolhidas.values()), rotulos["grupo_singular"])

    if not _vagas_relatorio.acquire(blocking=False):
        raise HTTPException(status_code=429, detail="Há outros relatórios sendo gerados agora. Tente de novo em alguns segundos.")
    try:
        dados = relatorio_periodo.montar(db, grupos, p, agora)
        conteudo = relatorio_pdf.gerar_pdf_periodo(rotulos, dados, agora)
    finally:
        _vagas_relatorio.release()
    nome = grupos[0][0] if len(grupos) == 1 else "periodo"
    dias = relatorio_periodo.dias_do_periodo(p)
    base = "".join(c if c.isalnum() else "_" for c in f"Relatorio_{nome}").strip("_")
    return Response(content=conteudo, media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="{base}_{dias}.pdf"'})


@router.get("/{customer_id}", response_model=CustomerResponse)
def get_customer(customer_id: UUID, db: Session = Depends(get_db), ctx: Contexto = Depends(get_contexto)):
    """Um Cliente com as máquinas dele (online, último backup, telemetria). Não traz câmeras nem equipamentos:
    para isso use visao_geral_cliente."""
    customer = obter_cliente(db, ctx, customer_id, _load_customers_query(db))
    return _to_response(customer, db, ctx=ctx)


@router.put("/{customer_id}", response_model=CustomerResponse, dependencies=[operacao("clientes")])
def update_customer(customer_id: UUID, body: CustomerUpdate, db: Session = Depends(get_db), ctx: Contexto = Depends(get_contexto)):
    """Altera um Cliente (nome, agenda do backup, e-mails, senha do ZIP)."""
    customer = _get_customer_or_404(customer_id, db, ctx)

    name_changed = body.name is not None and body.name.strip() != customer.name

    # Agenda: o que não veio no corpo mantém o atual (o dia que não se aplica à frequência é descartado)
    atual = agenda_do_registro(customer) or montar_agenda("DIARIA", 2, 0)
    nova_agenda = montar_agenda(
        body.agenda_frequencia or atual["frequencia"],
        atual["hora"] if body.backup_hour is None else body.backup_hour,
        atual["minuto"] if body.backup_minute is None else body.backup_minute,
        body.agenda_dia_semana if body.agenda_dia_semana is not None else atual["dia_semana"],
        body.agenda_dia_mes if body.agenda_dia_mes is not None else atual["dia_mes"],
    )
    schedule_changed = aplicar_agenda(customer, nova_agenda)

    campos_agenda = ("backup_hour", "backup_minute", "agenda_frequencia", "agenda_dia_semana", "agenda_dia_mes")
    for field, value in body.model_dump(exclude_none=True).items():
        if field in ("description", "zip_password") or field in campos_agenda:
            continue
        setattr(customer, field, value)

    # Descrição: "" ou null explícito limpam o campo; ausente mantém
    if "description" in body.model_fields_set:
        customer.description = (body.description or "").strip() or None

    # Senha do ZIP do cliente: "" ou null explícito remove; valor novo encripta
    if "zip_password" in body.model_fields_set:
        raw_pw = (body.zip_password or "").strip()
        customer.zip_password = crypto_encrypt(raw_pw) if raw_pw else None

    # Propaga a agenda para todas as máquinas do cliente e solicita restart (agentes antigos só releem ao reiniciar)
    if schedule_changed:
        for machine in customer.machines:
            aplicar_agenda(machine, nova_agenda)
            machine.restart_requested = True

    db.commit()
    db.refresh(customer)

    if name_changed:
        try:
            renomear_pasta_do_cliente(customer.id, customer.name)
        except Exception:
            logger.exception("Falha ao renomear pasta do cliente %s para '%s'", customer.id, customer.name)

    return _to_response(customer, db)


@router.delete("/{customer_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[operacao("clientes")])
def delete_customer(customer_id: UUID, db: Session = Depends(get_db), ctx: Contexto = Depends(get_contexto)):
    """Exclui um Cliente (as máquinas ficam sem Cliente). Confirme com o usuário antes."""
    customer = _get_customer_or_404(customer_id, db, ctx)
    machines = list(customer.machines)

    # Guarda as origens das imagens antes de desvincular e excluir o cliente
    imagens_para_mover = [
        (pasta_imagens_da_maquina(customer, m.name), m.name)
        for m in machines
    ]

    # Máquinas ficam sem cliente (mantêm o horário atual)
    for machine in machines:
        machine.customer_id = None
        machine.queue_order = 0
    db.delete(customer)
    db.commit()

    try:
        for m in machines:
            try:
                reorganizar_maquina(m.id, m.name, None)
            except Exception:
                logger.exception("Falha ao reorganizar pastas da máquina %s ao excluir cliente %s", m.id, customer_id)

        for origem_imgs, nome_m in imagens_para_mover:
            try:
                mover_pasta_imagens(origem_imgs, pasta_imagens_da_maquina(None, nome_m))
            except Exception:
                logger.exception("Falha ao mover imagens da máquina %s ao excluir cliente %s", nome_m, customer_id)

        remover_pasta_vazia_do_cliente(customer_id)
    except Exception:
        logger.exception("Falha ao limpar pasta do cliente excluído %s", customer_id)


# ─── Vínculo de máquinas e ordem da fila ───────────────────────────────────

@router.post("/{customer_id}/machines/{machine_id}", response_model=CustomerResponse, dependencies=[operacao("clientes")])
def link_machine(customer_id: UUID, machine_id: UUID, db: Session = Depends(get_db), ctx: Contexto = Depends(get_contexto)):
    """Vincula a máquina ao cliente (movendo de outro cliente, se for o caso) no fim da fila."""
    customer = _get_customer_or_404(customer_id, db, ctx)
    machine = obter_maquina(db, ctx, machine_id)

    if machine.conta_id != customer.conta_id:
        raise HTTPException(status_code=409, detail="A máquina e o Cliente pertencem a contas diferentes.")

    if machine.customer_id == customer.id:
        # Já vinculada: nada a fazer (mantém a posição na fila)
        return _to_response(customer, db)

    _ensure_queue_idle(customer, db)
    origin = machine.customer
    nome = machine.name
    if origin is not None:
        _ensure_queue_idle(origin, db)

    mover_secoes_da_maquina(db, machine, customer.id)
    machine.customer_id = customer.id
    machine.queue_order = next_queue_order(db, customer.id, exclude_machine_id=machine.id)

    # Máquina vinculada usa a agenda do cliente
    agenda_cliente = agenda_do_registro(customer)
    if agenda_cliente is not None and aplicar_agenda(machine, agenda_cliente):
        machine.restart_requested = True

    db.commit()
    db.refresh(customer)

    try:
        reorganizar_maquina(machine.id, machine.name, customer)
    except Exception:
        logger.exception("Falha ao reorganizar pastas ao vincular máquina %s ao cliente %s", machine.id, customer.id)

    try:
        mover_pasta_imagens(
            pasta_imagens_da_maquina(origin, nome),
            pasta_imagens_da_maquina(customer, nome),
        )
    except Exception:
        logger.exception("Falha ao mover imagens ao vincular máquina %s ao cliente %s", machine.id, customer.id)

    return _to_response(customer, db)


@router.delete("/{customer_id}/machines/{machine_id}", response_model=CustomerResponse, dependencies=[operacao("clientes")])
def unlink_machine(customer_id: UUID, machine_id: UUID, db: Session = Depends(get_db), ctx: Contexto = Depends(get_contexto)):
    """Desvincula a máquina do cliente (ela mantém o horário atual)."""
    customer = _get_customer_or_404(customer_id, db, ctx)
    machine = db.query(Machine).filter(
        Machine.id == machine_id, Machine.customer_id == customer.id
    ).first()
    if not machine:
        raise HTTPException(status_code=404, detail="Máquina não encontrada neste cliente")

    _ensure_queue_idle(customer, db)

    mover_secoes_da_maquina(db, machine, None)
    machine.customer_id = None
    machine.queue_order = 0
    db.flush()
    # Renumera a fila das máquinas que ficaram (0..n-1, sem buracos)
    restantes = db.query(Machine).filter(Machine.customer_id == customer.id).order_by(Machine.queue_order).all()
    for pos, m in enumerate(restantes):
        m.queue_order = pos
    db.commit()
    db.refresh(customer)

    try:
        reorganizar_maquina(machine.id, machine.name, None)
    except Exception:
        logger.exception("Falha ao reorganizar pastas ao desvincular máquina %s do cliente %s", machine.id, customer.id)

    try:
        mover_pasta_imagens(
            pasta_imagens_da_maquina(customer, machine.name),
            pasta_imagens_da_maquina(None, machine.name),
        )
    except Exception:
        logger.exception("Falha ao mover imagens ao desvincular máquina %s do cliente %s", machine.id, customer.id)

    return _to_response(customer, db)


@router.put("/{customer_id}/queue-order", response_model=CustomerResponse, dependencies=[operacao("clientes")])
def reorder_queue(customer_id: UUID, body: CustomerQueueOrder, db: Session = Depends(get_db), ctx: Contexto = Depends(get_contexto)):
    """Grava a ordem da fila (queue_order 0..n-1) na sequência de `machine_ids`."""
    customer = _get_customer_or_404(customer_id, db, ctx)
    _ensure_queue_idle(customer, db)

    machines_by_id = {m.id: m for m in customer.machines}
    if len(body.machine_ids) != len(set(body.machine_ids)) or set(body.machine_ids) != set(machines_by_id):
        raise HTTPException(
            status_code=400,
            detail="A lista deve conter exatamente as máquinas do cliente, sem repetição.",
        )

    for position, mid in enumerate(body.machine_ids):
        machines_by_id[mid].queue_order = position

    db.commit()
    db.refresh(customer)
    return _to_response(customer, db)


# ─── Fila de backup e download ─────────────────────────────────────────────

@router.post("/{customer_id}/trigger-backup", dependencies=[operacao("backups")])
def trigger_customer_backup(customer_id: UUID, db: Session = Depends(get_db), ctx: Contexto = Depends(get_contexto)):
    """Dispara backup em fila para todas as máquinas do cliente (uma de cada vez, por ordem queue_order)."""
    customer = _get_customer_or_404(customer_id, db, ctx)

    queue = _active_queue_machines(customer)
    if not queue:
        raise HTTPException(status_code=400, detail="Nenhuma máquina ativa neste cliente")

    # Procura a primeira máquina que esteja ONLINE
    first_idx, first_online = next(((i, m) for i, m in enumerate(queue) if check_machine_online(m)), (None, None))
    if not first_online:
        raise HTTPException(
            status_code=400,
            detail="Nenhuma máquina online neste cliente no momento para iniciar o backup"
        )

    # Inicia fila e dispara a primeira máquina online
    customer.queue_active = True
    customer.queue_current_index = first_idx
    first_online.backup_requested = True
    first_online.backup_equipamentos = None  # a fila do Cliente faz todos os equipamentos

    # Rodada `queue`: esperadas = máquinas ativas da fila (1 e-mail ao fechar)
    open_queue_run(db, customer, [str(m.id) for m in queue])

    db.add(AgentLog(
        machine_id=first_online.id,
        event_type="queue_backup",
        message=f"Backup em fila iniciado pelo Cliente '{customer.name}'. Posição {first_idx + 1}/{len(queue)} ({first_online.name})."
    ))

    db.commit()
    return {
        "status": "ok",
        "message": f"Fila iniciada. Primeira máquina online: {first_online.name}",
        "queue_size": len(queue),
    }


@router.post("/{customer_id}/cancel-queue", dependencies=[operacao("backups")])
def cancel_customer_queue(customer_id: UUID, db: Session = Depends(get_db), ctx: Contexto = Depends(get_contexto)):
    """Cancela e destrava a fila de backup do cliente imediatamente."""
    customer = _get_customer_or_404(customer_id, db, ctx)

    customer.queue_active = False
    customer.queue_current_index = None
    for m in customer.machines:
        m.backup_requested = False

    db.commit()

    # Fecha a rodada `queue` aberta; e-mail só se pelo menos 1 máquina reportou
    close_queue_run_on_cancel(db, customer)
    return {"status": "ok", "message": "Fila cancelada com sucesso"}


@router.get("/{customer_id}/download-latest")
def download_customer_zip(customer_id: UUID, db: Session = Depends(get_db), ctx: Contexto = Depends(get_contexto)):
    """Gera e retorna um ZIP agrupado com os backups mais recentes de cada máquina do cliente.
    Se o cliente possuir senha configurada, o ZIP do cliente é protegido com ela,
    e os arquivos internos de cada máquina ficam sem senha.
    """
    customer = _get_customer_or_404(customer_id, db, ctx)
    exigir_cliente_inteiro(ctx, customer)
    f = build_customer_latest_zip(db, customer)
    if f is None:
        raise HTTPException(status_code=404, detail="Nenhum backup disponível para as máquinas deste cliente")

    safe_customer_name = customer.name.replace(" ", "_").replace("/", "_")
    date_today = datetime.utcnow().strftime("%d-%m-%Y")
    filename = f"cliente_{safe_customer_name}_{date_today}.zip"

    return StreamingResponse(
        iter_file(f),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# ─── Relatório geral em PDF ────────────────────────────────────────────────
# Gerado só quando alguém pede, com a última leitura guardada (não pede nada aos agentes). Limite de gerações ao
# mesmo tempo para um pico de cliques não ocupar o servidor: passou disso, 429 e o painel pede para tentar de novo.
RELATORIOS_SIMULTANEOS = 2
_vagas_relatorio = threading.BoundedSemaphore(RELATORIOS_SIMULTANEOS)


@router.get("/{customer_id}/relatorio-pdf", response_class=Response)
def baixar_relatorio_cliente_pdf(customer_id: UUID, db: Session = Depends(get_db), ctx: Contexto = Depends(get_contexto)):
    """Relatório geral do Cliente/Setor em PDF, para qualquer usuário que veja o Cliente: primeiro a situação atual
    (máquinas, câmeras, ONUs, ramais, antenas e centrais online, o que está com problema e há quanto tempo) e depois
    a lista completa de cada gravador, OLT, PABX e grupo de antenas. Usa a última leitura guardada. Quem só vê algumas máquinas recebe só as dele."""
    from routers.equipamentos import get_nvr_cameras  # import local: equipamentos já importa deste pacote
    from services import relatorio_pdf, situacao_atual

    customer = _get_customer_or_404(customer_id, db, ctx)
    if not _vagas_relatorio.acquire(blocking=False):
        raise HTTPException(status_code=429, detail="Há outros relatórios sendo gerados agora. Tente de novo em alguns segundos.")
    try:
        agora = datetime.utcnow()
        maquinas = []
        for m in sorted(maquinas_visiveis(ctx, customer.machines), key=lambda m: (m.name or "").lower()):
            equipamentos, galerias = [], {}
            for nvr in sorted(m.equipamentos or [], key=lambda n: ((n.tipo or ""), (n.name or "").lower())):
                if not nvr.active:
                    continue
                tipo = (nvr.tipo or "").upper()
                if tipo == "OLT":
                    dados = nvr.olt_status or {}
                elif tipo == "PABX":
                    dados = nvr.pabx_status or {}
                elif tipo == "ANTENA":
                    dados = nvr.antena_status or {}
                elif tipo in relatorio_pdf.TIPOS_COM_PDF:
                    galerias[nvr.id] = [dict(c) for c in get_nvr_cameras(m.id, nvr.id, incluir_imagens=False, db=db, ctx=ctx)]
                    dados = {"cameras": galerias[nvr.id], "alarmes": nvr.last_alarm_status,
                             "leitura": nvr.gravacao_lida_em.strftime("%Y-%m-%dT%H:%M:%S") if nvr.gravacao_lida_em else None}
                else:
                    dados = {}
                equipamentos.append({"tipo": tipo, "nome": nvr.name, "ip": nvr.ip, "dados": dados})
            maquinas.append({
                "situacao": situacao_atual.da_maquina(db, m, agora, galerias),
                "ultimo_contato": m.last_seen.strftime("%Y-%m-%dT%H:%M:%S") if m.last_seen else None,
                "equipamentos": equipamentos,
            })
        rotulo = rotulos_da_conta(customer.conta)["grupo_singular"]
        conteudo = relatorio_pdf.gerar_pdf_setor(customer.name, rotulo, maquinas, agora)
    finally:
        _vagas_relatorio.release()
    nome = relatorio_pdf.nome_do_arquivo("Relatorio", customer.name)
    return Response(content=conteudo, media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="{nome}"'})


# ─── Rodadas de backup do Cliente ──────────────────────────────────────────

def _get_run_or_404(customer_id: UUID, run_id: UUID, db: Session) -> CustomerBackupRun:
    """Rodada do Cliente (o Cliente já foi validado pela conta); de outro Cliente = 404."""
    run = db.query(CustomerBackupRun).filter(
        CustomerBackupRun.id == run_id, CustomerBackupRun.customer_id == customer_id
    ).first()
    if not run:
        raise HTTPException(status_code=404, detail="Rodada não encontrada")
    return run


@router.get("/{customer_id}/runs", response_model=List[CustomerRunResponse])
def list_customer_runs(customer_id: UUID, limit: int = Query(20, ge=1, le=200), db: Session = Depends(get_db), ctx: Contexto = Depends(get_contexto)):
    """Rodadas de backup do cliente (mais recentes primeiro). Usuário que não vê todas as máquinas do cliente não
    vê as rodadas (elas juntam todas)."""
    if not ve_cliente_inteiro(ctx, _get_customer_or_404(customer_id, db, ctx)):
        return []
    runs = (
        db.query(CustomerBackupRun)
        .options(selectinload(CustomerBackupRun.backups))
        .filter(CustomerBackupRun.customer_id == customer_id)
        .order_by(CustomerBackupRun.started_at.desc(), CustomerBackupRun.created_at.desc())
        .limit(limit)
        .all()
    )
    return [CustomerRunResponse(**run_to_dict(db, r)) for r in runs]


@router.get("/{customer_id}/runs/{run_id}/download")
def download_customer_run_zip(customer_id: UUID, run_id: UUID, db: Session = Depends(get_db), ctx: Contexto = Depends(get_contexto)):
    """ZIP unificado da rodada.

    Se o cliente tiver senha configurada, gera ZIP com senha (desencriptando os ZIPs das máquinas —
    os arquivos internos ficam sem senha dentro do ZIP do cliente).
    Caso contrário, retorna o ZIP sem senha com os ZIPs das máquinas como estão.
    """
    exigir_cliente_inteiro(ctx, _get_customer_or_404(customer_id, db, ctx))
    return responder_zip_da_rodada(db, _get_run_or_404(customer_id, run_id, db))


@router.post("/{customer_id}/runs/{run_id}/resend-email", dependencies=[operacao("backups")])
def resend_customer_run_email(customer_id: UUID, run_id: UUID, request: Request, db: Session = Depends(get_db), ctx: Contexto = Depends(get_contexto)):
    """Reenvia o e-mail de uma rodada já fechada (409 se ainda aberta)."""
    _get_customer_or_404(customer_id, db, ctx)
    run = _get_run_or_404(customer_id, run_id, db)
    if run.closed_at is None:
        raise HTTPException(status_code=409, detail="Rodada ainda em andamento. Aguarde o fechamento.")
    sent = send_run_email(db, run, base_url=str(request.base_url), resend=True)
    return {"email_sent": sent}
