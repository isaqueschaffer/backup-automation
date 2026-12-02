import asyncio
import logging
from datetime import datetime
from fastapi import FastAPI, Depends
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.orm import Session, selectinload
from sqlalchemy import func, text, inspect

from database import Base, engine, get_db, SessionLocal
from models import Machine, Customer, Backup, Plano
from schemas import StatsResponse
from auth import Contexto, get_contexto
from services.escopo import filtrar_maquinas, filtrar_por_conta
from services.agenda import inicio_do_dia_brasilia_utc, maquina_online, sem_backup_desde_o_agendado
from config import settings
from routers import auth_router, machines, customers, nvrs, backups, agent, settings_router, equipamentos, dashboards, public_dashboard, visao_geral, storage_admin, contas_admin, conta, notificacoes, auditoria, consultas, historico
from routers.agent_update import agent_router as update_agent_router, admin_router as update_admin_router

# ─── Create tables on startup ──────────────────────────────────────────────
Base.metadata.create_all(bind=engine)

logger = logging.getLogger("trilan.api")


def _run_ddl(sql: str, descricao: str) -> bool:
    """Executa um DDL em transação própria: a falha de um não impede os demais.

    Retorna True se o DDL foi aplicado.
    """
    try:
        with engine.begin() as conn:
            conn.execute(text(sql))
        return True
    except Exception:
        logger.exception("Falha na migração (%s)", descricao)
        return False


def _tem_tabela(nome: str) -> bool:
    try:
        return inspect(engine).has_table(nome)
    except Exception:
        logger.exception("Falha ao inspecionar tabela '%s'", nome)
        return False


def _colunas(nome: str) -> list:
    try:
        return [col['name'] for col in inspect(engine).get_columns(nome)]
    except Exception:
        return []


# ─── Migrações inline (sem Alembic) — idempotentes ────────────────────────
# Cria tabela agent_versions se não existir (OTA)
if not _tem_tabela('agent_versions'):
    _run_ddl("""
        CREATE TABLE IF NOT EXISTS agent_versions (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            version VARCHAR(20) NOT NULL UNIQUE,
            notes TEXT,
            url_service TEXT NOT NULL,
            url_tray TEXT,
            sha256_service VARCHAR(64) NOT NULL,
            sha256_tray VARCHAR(64),
            active BOOLEAN NOT NULL DEFAULT TRUE,
            created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT NOW()
        );
    """, "criar tabela agent_versions")

# Cria tabela client_groups (Clientes) se não existir — antes de clients.group_id (FK)
# Nomes de TABELA/COLUNA no SQL abaixo são os do banco: clients = Máquinas, client_groups = Clientes
if not _tem_tabela('client_groups'):
    _run_ddl("""
        CREATE TABLE IF NOT EXISTS client_groups (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            name VARCHAR(255) NOT NULL,
            description TEXT,
            active BOOLEAN NOT NULL DEFAULT TRUE,
            backup_hour INTEGER DEFAULT 2,
            backup_minute INTEGER DEFAULT 0,
            queue_active BOOLEAN NOT NULL DEFAULT FALSE,
            queue_current_index INTEGER,
            created_at TIMESTAMP WITHOUT TIME ZONE DEFAULT NOW()
        );
    """, "criar tabela client_groups")

# Rodadas de backup do Cliente (1 e-mail por rodada) — antes de backups.run_id (FK)
if not _tem_tabela('customer_backup_runs'):
    _run_ddl("""
        CREATE TABLE IF NOT EXISTS customer_backup_runs (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            customer_id UUID NOT NULL REFERENCES client_groups(id) ON DELETE CASCADE,
            trigger VARCHAR(30) NOT NULL,
            started_at TIMESTAMP WITHOUT TIME ZONE NOT NULL,
            deadline_at TIMESTAMP WITHOUT TIME ZONE NOT NULL,
            closed_at TIMESTAMP WITHOUT TIME ZONE,
            status VARCHAR(20) NOT NULL DEFAULT 'EM_ANDAMENTO',
            expected_machine_ids JSON NOT NULL DEFAULT '[]',
            email_sent BOOLEAN NOT NULL DEFAULT FALSE,
            created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT NOW()
        );
    """, "criar tabela customer_backup_runs")

# Dashboards por Cliente (layout + link de compartilhamento)
if not _tem_tabela('customer_dashboards'):
    _run_ddl("""
        CREATE TABLE IF NOT EXISTS customer_dashboards (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            customer_id UUID NOT NULL UNIQUE REFERENCES client_groups(id) ON DELETE CASCADE,
            layout JSON NOT NULL DEFAULT '{}',
            version INTEGER NOT NULL DEFAULT 1,
            share_token_hash VARCHAR(64) UNIQUE,
            share_enabled BOOLEAN NOT NULL DEFAULT FALSE,
            share_expires_at TIMESTAMP WITHOUT TIME ZONE,
            share_allow_edit BOOLEAN NOT NULL DEFAULT FALSE,
            share_created_at TIMESTAMP WITHOUT TIME ZONE,
            last_viewed_at TIMESTAMP WITHOUT TIME ZONE,
            created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT NOW()
        );
    """, "criar tabela customer_dashboards")

# Multi-contas: planos, contas (inquilinos), histórico de renovações e usuários do painel
if not _tem_tabela('planos'):
    _run_ddl("""
        CREATE TABLE IF NOT EXISTS planos (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            nome VARCHAR(60) NOT NULL UNIQUE,
            duracao_dias INTEGER NOT NULL CONSTRAINT ck_planos_duracao_positiva CHECK (duracao_dias > 0),
            ativo BOOLEAN NOT NULL DEFAULT TRUE,
            criado_em TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT NOW()
        );
    """, "criar tabela planos")

if not _tem_tabela('contas'):
    _run_ddl("""
        CREATE TABLE IF NOT EXISTS contas (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            nome VARCHAR(255) NOT NULL,
            tipo VARCHAR(20) NOT NULL CONSTRAINT ck_contas_tipo CHECK (tipo IN ('INTEGRADOR', 'CLIENTE_FINAL')),
            documento VARCHAR(20),
            email_contato VARCHAR(255),
            telefone VARCHAR(30),
            plano_id UUID REFERENCES planos(id) ON DELETE SET NULL,
            expira_em TIMESTAMP WITHOUT TIME ZONE,
            ativo BOOLEAN NOT NULL DEFAULT TRUE,
            avisos_enviados JSON NOT NULL DEFAULT '[]',
            observacoes TEXT,
            criado_em TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT NOW()
        );
    """, "criar tabela contas")

if not _tem_tabela('conta_renovacoes'):
    _run_ddl("""
        CREATE TABLE IF NOT EXISTS conta_renovacoes (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            conta_id UUID NOT NULL REFERENCES contas(id) ON DELETE CASCADE,
            plano_id UUID REFERENCES planos(id) ON DELETE SET NULL,
            plano_nome VARCHAR(60) NOT NULL,
            dias INTEGER NOT NULL,
            expira_em_anterior TIMESTAMP WITHOUT TIME ZONE,
            expira_em_nova TIMESTAMP WITHOUT TIME ZONE NOT NULL,
            feito_por VARCHAR(255),
            criado_em TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT NOW()
        );
    """, "criar tabela conta_renovacoes")

if not _tem_tabela('usuarios'):
    _run_ddl("""
        CREATE TABLE IF NOT EXISTS usuarios (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            conta_id UUID REFERENCES contas(id) ON DELETE CASCADE,
            nome VARCHAR(255) NOT NULL,
            email VARCHAR(255) NOT NULL UNIQUE,
            senha_hash VARCHAR(255) NOT NULL,
            papel VARCHAR(20) NOT NULL CONSTRAINT ck_usuarios_papel CHECK (papel IN ('SUPER_ADMIN', 'ADMIN', 'VISUALIZADOR', 'LEITURA')),
            ativo BOOLEAN NOT NULL DEFAULT TRUE,
            token_versao INTEGER NOT NULL DEFAULT 1,
            ultimo_login TIMESTAMP WITHOUT TIME ZONE,
            criado_em TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT NOW(),
            CONSTRAINT ck_usuarios_super_admin_sem_conta CHECK ((papel = 'SUPER_ADMIN') = (conta_id IS NULL))
        );
    """, "criar tabela usuarios")

# (tabela, coluna, DDL) — cada ALTER roda em transação separada
_MIGRACOES_COLUNAS = [
    ("clients", "last_seen", "ALTER TABLE clients ADD COLUMN last_seen TIMESTAMP WITHOUT TIME ZONE;"),
    ("clients", "restart_requested", "ALTER TABLE clients ADD COLUMN restart_requested BOOLEAN NOT NULL DEFAULT FALSE;"),
    ("clients", "backup_requested", "ALTER TABLE clients ADD COLUMN backup_requested BOOLEAN NOT NULL DEFAULT FALSE;"),
    ("clients", "telemetry", "ALTER TABLE clients ADD COLUMN telemetry JSON;"),
    ("clients", "agent_version", "ALTER TABLE clients ADD COLUMN agent_version VARCHAR(20);"),
    ("clients", "agente_tipo", "ALTER TABLE clients ADD COLUMN agente_tipo VARCHAR(20) NOT NULL DEFAULT 'WINDOWS';"),
    ("agent_versions", "url_linux", "ALTER TABLE agent_versions ADD COLUMN url_linux TEXT;"),
    ("agent_versions", "sha256_linux", "ALTER TABLE agent_versions ADD COLUMN sha256_linux VARCHAR(64);"),
    ("clients", "group_id", "ALTER TABLE clients ADD COLUMN group_id UUID REFERENCES client_groups(id) ON DELETE SET NULL;"),
    ("clients", "queue_order", "ALTER TABLE clients ADD COLUMN queue_order INTEGER NOT NULL DEFAULT 0;"),
    ("nvrs", "last_recording_status", "ALTER TABLE nvrs ADD COLUMN last_recording_status JSON;"),
    ("nvrs", "last_telemetry_status", "ALTER TABLE nvrs ADD COLUMN last_telemetry_status JSON;"),
    # Suporte a múltiplos tipos de equipamentos
    ("nvrs", "tipo", "ALTER TABLE nvrs ADD COLUMN tipo VARCHAR(20) NOT NULL DEFAULT 'NVR';"),
    ("nvrs", "config_extra", "ALTER TABLE nvrs ADD COLUMN config_extra JSON;"),
    ("nvrs", "active", "ALTER TABLE nvrs ADD COLUMN active BOOLEAN NOT NULL DEFAULT TRUE;"),
    ("nvrs", "updated_at", "ALTER TABLE nvrs ADD COLUMN updated_at TIMESTAMP WITHOUT TIME ZONE DEFAULT NOW();"),
    # Rodadas de backup do Cliente
    ("backups", "run_id", "ALTER TABLE backups ADD COLUMN run_id UUID REFERENCES customer_backup_runs(id) ON DELETE SET NULL;"),
    ("client_groups", "email_to", "ALTER TABLE client_groups ADD COLUMN email_to TEXT[] NOT NULL DEFAULT '{}';"),
    # Senha do ZIP do cliente (Fernet-encrypted) — prioridade de download por cliente
    ("client_groups", "zip_password", "ALTER TABLE client_groups ADD COLUMN zip_password TEXT;"),
    # Campos RTSP por câmera na galeria (usados por DIGIFORT e DEFENSE)
    ("nvr_cameras", "ip", "ALTER TABLE nvr_cameras ADD COLUMN ip VARCHAR(50);"),
    ("nvr_cameras", "username", "ALTER TABLE nvr_cameras ADD COLUMN username VARCHAR(100);"),
    ("nvr_cameras", "password", "ALTER TABLE nvr_cameras ADD COLUMN password TEXT;"),
    ("nvr_cameras", "modelo", "ALTER TABLE nvr_cameras ADD COLUMN modelo VARCHAR(50);"),
    ("nvr_cameras", "canal_rtsp", "ALTER TABLE nvr_cameras ADD COLUMN canal_rtsp INTEGER;"),
    ("nvrs", "olt_status", "ALTER TABLE nvrs ADD COLUMN olt_status JSON;"),
    ("nvr_cameras", "pasta_gravacao", "ALTER TABLE nvr_cameras ADD COLUMN pasta_gravacao VARCHAR(255);"),
    # Multi-contas: conta dona do Cliente/Setor e da Máquina (nullable até a etapa 2b)
    ("client_groups", "conta_id", "ALTER TABLE client_groups ADD COLUMN conta_id UUID REFERENCES contas(id) ON DELETE RESTRICT;"),
    ("clients", "conta_id", "ALTER TABLE clients ADD COLUMN conta_id UUID REFERENCES contas(id) ON DELETE RESTRICT;"),
    # Logs do agente no painel: nível e equipamento
    ("agent_logs", "nivel", "ALTER TABLE agent_logs ADD COLUMN nivel VARCHAR(10) NOT NULL DEFAULT 'INFO';"),
    ("agent_logs", "equipamento", "ALTER TABLE agent_logs ADD COLUMN equipamento VARCHAR(255);"),
    # Auditoria: quem fez a ação no painel (NULL = evento do agente)
    ("agent_logs", "usuario", "ALTER TABLE agent_logs ADD COLUMN usuario VARCHAR(255);"),
    # Notificações personalizadas: liga o alerta gerado (notificacoes) à definição que o criou
    ("notificacoes", "definicao_id", "ALTER TABLE notificacoes ADD COLUMN definicao_id UUID REFERENCES notificacoes_personalizadas(id) ON DELETE SET NULL;"),
    # Alarmes das centrais Intelbras cadastradas no DEFENSE (API /api/alarm-centrals, enviado pelo agente)
    ("nvrs", "last_alarm_status", "ALTER TABLE nvrs ADD COLUMN last_alarm_status JSON;"),
    ("nvrs", "conexao_status", "ALTER TABLE nvrs ADD COLUMN conexao_status JSON;"),
    # Notificação de câmera offline: opt-in por câmera e o vínculo com o alerta gerado
    ("nvr_cameras", "notificar_offline", "ALTER TABLE nvr_cameras ADD COLUMN notificar_offline BOOLEAN NOT NULL DEFAULT FALSE;"),
    ("notificacoes", "camera_id", "ALTER TABLE notificacoes ADD COLUMN camera_id UUID REFERENCES nvr_cameras(id) ON DELETE CASCADE;"),
    # Notificação de alarmes (DEFENSE): centrais marcadas e a situação de cada alerta
    ("nvrs", "alarmes_notificar", "ALTER TABLE nvrs ADD COLUMN alarmes_notificar JSON;"),
    ("notificacoes", "referencia", "ALTER TABLE notificacoes ADD COLUMN referencia VARCHAR(120);"),
    # Equipamento ANTENA: status das antenas lido pelo MikroTik (enviado pelo agente)
    ("nvrs", "antena_status", "ALTER TABLE nvrs ADD COLUMN antena_status JSON;"),
    # Notificação de ONUs offline e sinal óptico crítico (OLT): avisos ligados e estado dos alertas
    ("nvrs", "olt_notificar", "ALTER TABLE nvrs ADD COLUMN olt_notificar JSON;"),
    ("nvrs", "olt_alertas", "ALTER TABLE nvrs ADD COLUMN olt_alertas JSON;"),
    # Notificações por e-mail escolhidas por usuário (admins atuais começam ligados, ver abaixo)
    ("usuarios", "notif_email", "ALTER TABLE usuarios ADD COLUMN notif_email BOOLEAN NOT NULL DEFAULT FALSE;"),
    ("usuarios", "notif_tipos", "ALTER TABLE usuarios ADD COLUMN notif_tipos JSON;"),
    # Agenda do backup diária/semanal/mensal no Cliente, na Máquina e no Equipamento (30/11/2026)
    ("client_groups", "agenda_frequencia", "ALTER TABLE client_groups ADD COLUMN agenda_frequencia VARCHAR(10) NOT NULL DEFAULT 'DIARIA';"),
    ("client_groups", "agenda_dia_semana", "ALTER TABLE client_groups ADD COLUMN agenda_dia_semana INTEGER;"),
    ("client_groups", "agenda_dia_mes", "ALTER TABLE client_groups ADD COLUMN agenda_dia_mes INTEGER;"),
    ("clients", "agenda_frequencia", "ALTER TABLE clients ADD COLUMN agenda_frequencia VARCHAR(10) NOT NULL DEFAULT 'DIARIA';"),
    ("clients", "agenda_dia_semana", "ALTER TABLE clients ADD COLUMN agenda_dia_semana INTEGER;"),
    ("clients", "agenda_dia_mes", "ALTER TABLE clients ADD COLUMN agenda_dia_mes INTEGER;"),
    ("clients", "backup_equipamentos", "ALTER TABLE clients ADD COLUMN backup_equipamentos JSON;"),
    ("nvrs", "agenda", "ALTER TABLE nvrs ADD COLUMN agenda JSON;"),
    ("nvrs", "ultimo_backup_em", "ALTER TABLE nvrs ADD COLUMN ultimo_backup_em TIMESTAMP WITHOUT TIME ZONE;"),
    # Câmeras e gravações sem backup (02/12/2026)
    ("nvrs", "gravacao_lida_em", "ALTER TABLE nvrs ADD COLUMN gravacao_lida_em TIMESTAMP WITHOUT TIME ZONE;"),
    ("customer_backup_runs", "agendado_para", "ALTER TABLE customer_backup_runs ADD COLUMN agendado_para TIMESTAMP WITHOUT TIME ZONE;"),
]

_colunas_cache: dict = {}
_colunas_criadas: set = set()
for _tabela, _coluna, _ddl in _MIGRACOES_COLUNAS:
    if _tabela not in _colunas_cache:
        _colunas_cache[_tabela] = _colunas(_tabela)
    # tabela inexistente (lista vazia): nada a migrar
    if _colunas_cache[_tabela] and _coluna not in _colunas_cache[_tabela]:
        if _run_ddl(_ddl, f"{_tabela}.{_coluna}"):
            _colunas_criadas.add((_tabela, _coluna))

# Expansão de colunas existentes para acomodar hosts/caminhos longos
_run_ddl("ALTER TABLE nvrs ALTER COLUMN ip TYPE VARCHAR(255);", "nvrs.ip VARCHAR(255)")
_run_ddl("ALTER TABLE nvr_cameras ALTER COLUMN ip TYPE VARCHAR(255);", "nvr_cameras.ip VARCHAR(255)")

# Perfil VISUALIZADOR (vê e testa, não altera): papel que passou a valer em usuarios.papel (idempotente)
if _tem_tabela("usuarios"):
    _run_ddl("ALTER TABLE usuarios DROP CONSTRAINT IF EXISTS ck_usuarios_papel;", "dropar ck_usuarios_papel antigo")
    _run_ddl(
        "ALTER TABLE usuarios ADD CONSTRAINT ck_usuarios_papel "
        "CHECK (papel IN ('SUPER_ADMIN', 'ADMIN', 'VISUALIZADOR', 'LEITURA'));",
        "recriar ck_usuarios_papel com VISUALIZADOR",
    )

# Notificações personalizadas e de câmera offline: tipos que passaram a valer em notificacoes.tipo (idempotente)
if _tem_tabela("notificacoes"):
    _run_ddl("ALTER TABLE notificacoes DROP CONSTRAINT IF EXISTS ck_notificacoes_tipo;", "dropar ck_notificacoes_tipo antigo")
    _run_ddl(
        "ALTER TABLE notificacoes ADD CONSTRAINT ck_notificacoes_tipo "
        "CHECK (tipo IN ('LICENCA_UNM2000', 'BACKUP_FALHOU', 'AGENTE_OFFLINE', 'PERSONALIZADA', 'CAMERA_OFFLINE', 'ALARME', 'ANTENA_OFFLINE', 'ONU_OFFLINE', 'SINAL_OPTICO', 'DISCO_SERVIDOR'));",
        "recriar ck_notificacoes_tipo com PERSONALIZADA, CAMERA_OFFLINE, ALARME, ANTENA_OFFLINE, ONU_OFFLINE, SINAL_OPTICO e DISCO_SERVIDOR",
    )


def _popular_email_to_clientes() -> None:
    """Preenche client_groups.email_to com a UNIÃO (sem repetição, ordem estável) dos
    e-mails das máquinas de cada Cliente. Só roda quando a coluna acabou de ser criada."""
    try:
        with SessionLocal() as db:
            for customer in db.query(Customer).all():
                emails: list = []
                for machine in customer.machines:  # ordem da fila
                    for email in (machine.email_to or []):
                        email = (email or "").strip()
                        if email and email not in emails:
                            emails.append(email)
                customer.email_to = emails
            db.commit()
        logger.info("Migração: client_groups.email_to preenchido com os e-mails das máquinas")
    except Exception:
        logger.exception("Falha ao preencher client_groups.email_to")


if ("client_groups", "email_to") in _colunas_criadas:
    _popular_email_to_clientes()

# Só na criação da coluna: os admins atuais já recebiam as notificações, então continuam recebendo
if ("usuarios", "notif_email") in _colunas_criadas:
    _run_ddl("UPDATE usuarios SET notif_email = TRUE WHERE papel = 'ADMIN';", "usuarios.notif_email dos admins")

# Índices das colunas de conta (o create_all só cria índices em tabelas novas)
_INDICES = [
    "CREATE INDEX IF NOT EXISTS ix_client_groups_conta_id ON client_groups (conta_id);",
    "CREATE INDEX IF NOT EXISTS ix_clients_conta_id ON clients (conta_id);",
    "CREATE INDEX IF NOT EXISTS ix_usuarios_conta_id ON usuarios (conta_id);",
    "CREATE INDEX IF NOT EXISTS ix_conta_renovacoes_conta_id ON conta_renovacoes (conta_id);",
    "CREATE INDEX IF NOT EXISTS ix_agent_logs_client_created ON agent_logs (client_id, created_at);",
    "CREATE INDEX IF NOT EXISTS ix_agent_logs_usuario_created ON agent_logs (created_at) WHERE usuario IS NOT NULL;",
]
for _ddl in _INDICES:
    _run_ddl(_ddl, _ddl.split(" ON ")[0])


def _semear_multicontas() -> None:
    """Idempotente, roda em todo startup: planos iniciais (só com a tabela vazia), conta da plataforma
    e backfill de conta_id dos Clientes e Máquinas ainda sem conta (os criados pelo código antigo)."""
    from services.contas import PLANOS_INICIAIS, garantir_conta_plataforma
    try:
        with SessionLocal() as db:
            if db.query(Plano.id).first() is None:
                for nome, dias in PLANOS_INICIAIS:
                    db.add(Plano(nome=nome, duracao_dias=dias))
                logger.info("Migração: planos iniciais criados")
            conta_id = garantir_conta_plataforma(db)
            clientes = db.execute(
                text("UPDATE client_groups SET conta_id = :c WHERE conta_id IS NULL"), {"c": conta_id}
            ).rowcount
            # Máquina herda a conta do seu Cliente; sem Cliente, vai para a conta da plataforma
            maquinas = db.execute(text(
                "UPDATE clients SET conta_id = COALESCE("
                "(SELECT g.conta_id FROM client_groups g WHERE g.id = clients.group_id), :c) "
                "WHERE conta_id IS NULL"
            ), {"c": conta_id}).rowcount
            db.commit()
            if clientes or maquinas:
                logger.info("Migração: conta_id preenchido em %s clientes e %s máquinas", clientes, maquinas)
    except Exception:
        logger.exception("Falha na semente/backfill do multi-contas")


_semear_multicontas()


def _conta_id_obrigatorio() -> None:
    """Depois do backfill, torna conta_id NOT NULL em client_groups e clients (idempotente)."""
    for tabela in ("client_groups", "clients"):
        try:
            coluna = next((c for c in inspect(engine).get_columns(tabela) if c["name"] == "conta_id"), None)
        except Exception:
            logger.exception("Falha ao inspecionar %s.conta_id", tabela)
            continue
        if coluna is not None and coluna.get("nullable", False):
            _run_ddl(f"ALTER TABLE {tabela} ALTER COLUMN conta_id SET NOT NULL;", f"{tabela}.conta_id NOT NULL")


_conta_id_obrigatorio()


def _avisar_colunas_com_fuso() -> None:
    """Diagnóstico (só leitura): REGRA-001 manda TIMESTAMP WITHOUT TIME ZONE. Coluna timestamptz devolve datetime com
    fuso, que misturado com datetime.utcnow() dá TypeError (fechamento das rodadas em 24/11/2026). O código normaliza
    com services.datas.para_utc_naive; este aviso mostra no log quais colunas estão fora do padrão (não altera nada)."""
    if engine.dialect.name != "postgresql":
        return
    try:
        with engine.connect() as conn:
            linhas = conn.execute(text(
                "SELECT table_name, column_name FROM information_schema.columns "
                "WHERE table_schema = current_schema() AND data_type = 'timestamp with time zone' "
                "ORDER BY table_name, column_name"
            )).all()
        if linhas:
            logger.warning("REGRA-001: colunas com fuso (timestamptz) no banco: %s",
                           ", ".join(f"{t}.{c}" for t, c in linhas))
    except Exception:
        logger.exception("Falha ao verificar colunas com fuso (REGRA-001)")


_avisar_colunas_com_fuso()

openapi_tags = [
    {"name": "auth", "description": "Autenticação administrativa"},
    {"name": "Contas", "description": "Contas (inquilinos), planos e super admins — só administrador da plataforma"},
    {"name": "Conta", "description": "Minha conta: validade do plano e usuários"},
    {"name": "Clientes", "description": "Gestão de Clientes (empresas atendidas: máquinas vinculadas, fila de backup e download consolidado)"},
    {"name": "Máquinas", "description": "Gestão de Máquinas (computadores com o agente: configuração, status e chaves)"},
    {"name": "Equipamentos", "description": "Equipamentos vinculados às máquinas (NVR, OLT, ONU, PABX, etc.)"},
    {"name": "Dashboards", "description": "Dashboards personalizáveis por Cliente e link público de visualização"},
    {"name": "backups", "description": "Histórico e relatórios de backups"},
    {"name": "agent", "description": "Comunicação e heartbeat com os Agentes Windows"},
    {"name": "settings", "description": "Configurações do sistema (SMTP, retenção)"},
    {"name": "Armazenamento", "description": "Operações administrativas sobre o armazenamento de backups"},
    {"name": "Histórico", "description": "Histórico de cada máquina: disponibilidade, saúde, backups e equipamentos"},
    {"name": "Consultas", "description": "Consultas consolidadas e enxutas (somente leitura), feitas para as IAs via MCP"},
]

# ─── App ───────────────────────────────────────────────────────────────────
app = FastAPI(
    title="Trilan Backup de Equipamentos API",
    version="3.0.0",
    docs_url="/api/docs",
    redoc_url="/api/redoc",
    openapi_url="/api/openapi.json",
    openapi_tags=openapi_tags,
)

_cors_origins = [o.strip() for o in settings.CORS_ORIGINS.split(",") if o.strip()] or ["*"]

app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ─── Routers ───────────────────────────────────────────────────────────────
app.include_router(auth_router.router)
app.include_router(contas_admin.router)  # Multi-contas (super admin): /api/v1/admin/contas, planos, super-admins
app.include_router(conta.router)  # Multi-contas: /api/v1/conta (minha conta e usuários)
app.include_router(customers.router)     # Clientes: /api/v1/clients
app.include_router(machines.router)      # Máquinas: /api/v1/machines
app.include_router(equipamentos.router)  # Equipamentos: /api/v1/machines/{machine_id}/equipamentos
app.include_router(dashboards.router)         # Dashboards (admin): /api/v1/clients/{id}/dashboard e /api/v1/dashboards
app.include_router(visao_geral.router)        # Visão Geral de cada usuário: /api/v1/visao-geral
app.include_router(public_dashboard.router)   # Dashboard público por link: /api/v1/public/dashboard
app.include_router(nvrs.router, include_in_schema=False)  # mantido para compatibilidade
app.include_router(backups.router)
app.include_router(agent.router)
app.include_router(settings_router.router)
app.include_router(update_agent_router)   # OTA: /api/v1/agent/update-check
app.include_router(update_admin_router)   # OTA: /api/v1/admin/agent-version
app.include_router(storage_admin.router)  # Armazenamento admin: /api/v1/admin/storage
app.include_router(notificacoes.router)   # Notificações: /api/v1/notificacoes
app.include_router(auditoria.router)      # Auditoria: /api/v1/auditoria
app.include_router(consultas.router)      # Consultas consolidadas (IA/MCP): /api/v1/consultas
app.include_router(historico.router)      # Histórico por máquina: /api/v1/machines/{machine_id}/historico

# MCP: IA (Claude, ChatGPT, Gemini) usando o sistema em nome de um administrador. /mcp, OAuth e /api/v1/mcp/tokens
from mcp_server import oauth as mcp_oauth, servidor as mcp_servidor  # noqa: E402
app.include_router(mcp_servidor.router)
app.include_router(mcp_servidor.tokens_router)
app.include_router(mcp_oauth.router)


# ─── Tarefa de fundo: fechamento das rodadas de backup do Cliente ──────────
# A cada 30s fecha as rodadas vencidas/completas e envia o e-mail do Cliente.
# LIMITAÇÃO (a mesma do pending_rtsp_tasks em routers/agent.py): pensado para 1 worker
# uvicorn. Com vários workers cada processo rodaria o seu loop; o fechamento é protegido
# por UPDATE condicional (closed_at IS NULL), então o e-mail não duplica, mas o trabalho sim.
RUN_CLOSER_INTERVAL_SECONDS = 30
_run_closer_task = None


def _close_due_runs_once() -> None:
    from services.backup_runs import close_due_runs
    with SessionLocal() as db:
        close_due_runs(db)


async def _run_closer_loop() -> None:
    while True:
        try:
            # SMTP e banco são bloqueantes: roda no threadpool para não travar o event loop
            await asyncio.to_thread(_close_due_runs_once)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Falha na tarefa de fechamento das rodadas de backup")
        await asyncio.sleep(RUN_CLOSER_INTERVAL_SECONDS)


@app.on_event("startup")
async def _start_run_closer() -> None:
    global _run_closer_task
    _run_closer_task = asyncio.create_task(_run_closer_loop())


@app.on_event("shutdown")
async def _stop_run_closer() -> None:
    if _run_closer_task is not None:
        _run_closer_task.cancel()


# ─── Tarefa de fundo: avisos de vencimento das Contas (multi-contas) ───────
# A cada hora envia os e-mails de 7/3/1 dia e do vencimento (marcos em contas.avisos_enviados).
# Mesma limitação de 1 worker uvicorn do laço acima; o marco gravado evita e-mail repetido.
VENCIMENTOS_INTERVAL_SECONDS = 3600
_vencimentos_task = None


def _verificar_vencimentos_once() -> None:
    from services.avisos_conta import verificar_vencimentos
    with SessionLocal() as db:
        verificar_vencimentos(db)


async def _vencimentos_loop() -> None:
    while True:
        try:
            await asyncio.to_thread(_verificar_vencimentos_once)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Falha na tarefa de avisos de vencimento das contas")
        await asyncio.sleep(VENCIMENTOS_INTERVAL_SECONDS)


@app.on_event("startup")
async def _start_vencimentos() -> None:
    global _vencimentos_task
    _vencimentos_task = asyncio.create_task(_vencimentos_loop())


@app.on_event("shutdown")
async def _stop_vencimentos() -> None:
    if _vencimentos_task is not None:
        _vencimentos_task.cancel()


# ─── Tarefa de fundo: notificações (licença UNM2000, backup com falha, agente offline) ────────────
# A cada 10 min abre/atualiza/resolve as notificações do painel; a de licença também manda e-mail
# (1 por dia corrido, dedup em notificacoes.ultimo_email_em) enquanto faltar <= 10 dias para vencer.
NOTIFICACOES_INTERVAL_SECONDS = 600
_notificacoes_task = None


def _verificar_notificacoes_once() -> None:
    from services.notificacoes import verificar_notificacoes
    with SessionLocal() as db:
        verificar_notificacoes(db)


async def _notificacoes_loop() -> None:
    while True:
        try:
            await asyncio.to_thread(_verificar_notificacoes_once)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Falha na tarefa de notificações")
        await asyncio.sleep(NOTIFICACOES_INTERVAL_SECONDS)


@app.on_event("startup")
async def _start_notificacoes() -> None:
    global _notificacoes_task
    _notificacoes_task = asyncio.create_task(_notificacoes_loop())


@app.on_event("shutdown")
async def _stop_notificacoes() -> None:
    if _notificacoes_task is not None:
        _notificacoes_task.cancel()


@app.on_event("startup")
async def _sincronizar_imagens_cameras() -> None:
    from services.storage_service import sincronizar_imagens_existentes
    try:
        res = await asyncio.to_thread(sincronizar_imagens_existentes, SessionLocal)
        logger.info("Imagens das câmeras gravadas em pasta: %s", res)
    except Exception:
        logger.exception("Falha ao gravar as imagens das câmeras existentes em pasta")


# ─── Tarefa de fundo: histórico (sinal do servidor e limpeza do detalhe vencido) ───────────────────
# A cada minuto grava que a API está de pé (um buraco vira o período "sistema fora do ar"); de hora em hora
# apaga o detalhe vencido (services/historico.py).
HISTORICO_INTERVAL_SECONDS = 60
HISTORICO_MANUTENCAO_A_CADA = 60  # ciclos
_historico_task = None


def _historico_once(manutencao: bool) -> None:
    from services import historico as servico
    agora = datetime.utcnow()
    with SessionLocal() as db:
        servico.marcar_sinal_servidor(db, agora)
        if manutencao:
            servico.manutencao(db, agora)


async def _historico_loop() -> None:
    ciclo = 0
    while True:
        try:
            await asyncio.to_thread(_historico_once, ciclo % HISTORICO_MANUTENCAO_A_CADA == 0)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Falha na tarefa do histórico")
        ciclo += 1
        await asyncio.sleep(HISTORICO_INTERVAL_SECONDS)


@app.on_event("startup")
async def _start_historico() -> None:
    global _historico_task
    _historico_task = asyncio.create_task(_historico_loop())


@app.on_event("shutdown")
async def _stop_historico() -> None:
    if _historico_task is not None:
        _historico_task.cancel()


# ─── Stats endpoint ────────────────────────────────────────────────────────
@app.get("/api/v1/stats", response_model=StatsResponse)
def get_stats(db: Session = Depends(get_db), ctx: Contexto = Depends(get_contexto)):
    """Números da Visão Geral. "Hoje" = dia de Brasília; respeita a conta e as máquinas liberadas ao usuário."""
    agora = datetime.utcnow()
    dia_inicio = inicio_do_dia_brasilia_utc(agora)

    maquinas = filtrar_maquinas(filtrar_por_conta(db.query(Machine), Machine.conta_id, ctx), Machine.id, ctx)         .options(selectinload(Machine.customer), selectinload(Machine.equipamentos)).all()

    q_customers = db.query(func.count(Customer.id))
    q_customers = filtrar_por_conta(q_customers, Customer.conta_id, ctx)
    customers_total = q_customers.scalar()

    q_backup = db.query(
        func.count(Backup.id),
        func.count(Backup.id).filter(Backup.status == "OK"),
        func.count(Backup.id).filter(Backup.status == "PARTIAL"),
        func.count(Backup.id).filter(Backup.status == "ERROR"),
    ).filter(Backup.started_at >= dia_inicio)
    if ctx.conta_id is not None:
        q_backup = q_backup.filter(
            Backup.machine_id.in_(filtrar_por_conta(db.query(Machine.id), Machine.conta_id, ctx))
        )
    q_backup = filtrar_maquinas(q_backup, Backup.machine_id, ctx)
    b_today, b_ok, b_parcial, b_err = q_backup.one()

    sem_backup = [s for s in (sem_backup_desde_o_agendado(m, agora) for m in maquinas) if s is not None]
    sem_backup.sort(key=lambda s: -s["minutos_de_atraso"])

    return StatsResponse(
        machines_total=len(maquinas),
        machines_active=sum(1 for m in maquinas if m.active),
        machines_online=sum(1 for m in maquinas if maquina_online(m, agora)),
        customers_total=customers_total or 0,
        backups_today=b_today or 0,
        backups_ok=b_ok or 0,
        backups_partial=b_parcial or 0,
        backups_error=b_err or 0,
        dia_inicio=dia_inicio,
        sem_backup=sem_backup,
    )


@app.get("/api/health")
def health():
    return {"status": "ok", "service": "Trilan Backup de Equipamentos API"}
