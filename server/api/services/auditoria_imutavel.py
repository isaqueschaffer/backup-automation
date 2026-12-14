"""Auditoria imutável no banco (item 7.11 do relatório de conformidade de 14/12/2026).

A auditoria é o conjunto de linhas de `agent_logs` com `usuario` preenchido (ações de usuários e admins no painel,
inclusive IA via MCP; ver routers/auditoria.py). A tabela também guarda pings e logs do agente (`usuario` NULL), que
a poda apaga o tempo todo: por isso o gatilho só protege as linhas com `usuario`.

Regras do gatilho (só PostgreSQL; no SQLite dos testes não existe):
- UPDATE de linha de auditoria: sempre bloqueado.
- DELETE de linha de auditoria: bloqueado, exceto
  (a) linhas já além da retenção (`DIAS_RETENCAO_AUDITORIA`, menos 1 dia de folga para diferença de relógio entre o
      app e o banco): é a poda de `services.agent_logs.podar_logs`;
  (b) exclusão em cascata vinda da exclusão da Máquina (FK `ON DELETE CASCADE`, detectada por
      `pg_trigger_depth() > 1`): excluir uma máquina continua apagando o histórico dela, como sempre foi.
- TRUNCATE da tabela: sempre bloqueado.

Limite honesto: quem é dono da tabela (o usuário do app) ainda pode `DROP TRIGGER`. O gatilho barra bug, rota nova
mal escrita e SQL acidental; contra um atacante com o usuário do banco só um papel sem DELETE/UPDATE ajudaria.

Idempotente: roda em todo startup (CREATE OR REPLACE da função, DROP TRIGGER IF EXISTS + CREATE TRIGGER).
Evite `%` e `:` no SQL (o `text()` do SQLAlchemy e o psycopg2 os interpretam)."""
import logging
from typing import List

from sqlalchemy import text

from services.agent_logs import DIAS_RETENCAO_AUDITORIA

logger = logging.getLogger("trilan.api")

TABELA = "agent_logs"
FUNCAO_LINHA = "agent_logs_auditoria_imutavel"
FUNCAO_TRUNCATE = "agent_logs_bloquear_truncate"
GATILHO_LINHA = "trg_agent_logs_auditoria_imutavel"
GATILHO_TRUNCATE = "trg_agent_logs_sem_truncate"


def comandos_sql() -> List[str]:
    """Os comandos (um por transação) que instalam o gatilho. Ordem: funções primeiro, depois os gatilhos."""
    dias_folga = max(DIAS_RETENCAO_AUDITORIA - 1, 1)
    funcao_linha = f"""
CREATE OR REPLACE FUNCTION {FUNCAO_LINHA}() RETURNS trigger AS $fn$
BEGIN
    IF OLD.usuario IS NULL THEN
        -- evento do agente (ping, log): a poda e as rotinas normais mexem à vontade
        IF TG_OP = 'DELETE' THEN
            RETURN OLD;
        END IF;
        RETURN NEW;
    END IF;

    IF TG_OP = 'DELETE' THEN
        -- exclusão em cascata da Máquina (disparada por outro gatilho: o de integridade referencial)
        IF pg_trigger_depth() > 1 THEN
            RETURN OLD;
        END IF;
        -- poda por retenção: só linhas já velhas (created_at é UTC sem fuso, REGRA-001)
        IF OLD.created_at < ((now() AT TIME ZONE 'UTC') - ({dias_folga} * INTERVAL '1 day')) THEN
            RETURN OLD;
        END IF;
    END IF;

    RAISE EXCEPTION USING
        MESSAGE = 'Registro de auditoria e imutavel (agent_logs.id = ' || CAST(OLD.id AS text) || ')',
        ERRCODE = 'integrity_constraint_violation',
        HINT = 'Linhas com usuario preenchido so podem ser apagadas pela retencao ou com a exclusao da maquina.';
END;
$fn$ LANGUAGE plpgsql;
"""
    funcao_truncate = f"""
CREATE OR REPLACE FUNCTION {FUNCAO_TRUNCATE}() RETURNS trigger AS $fn$
BEGIN
    RAISE EXCEPTION 'TRUNCATE em {TABELA} bloqueado: a tabela guarda a auditoria'
        USING ERRCODE = 'integrity_constraint_violation';
    RETURN NULL;
END;
$fn$ LANGUAGE plpgsql;
"""
    gatilho_linha = f"""
DROP TRIGGER IF EXISTS {GATILHO_LINHA} ON {TABELA};
CREATE TRIGGER {GATILHO_LINHA}
    BEFORE UPDATE OR DELETE ON {TABELA}
    FOR EACH ROW EXECUTE FUNCTION {FUNCAO_LINHA}();
"""
    gatilho_truncate = f"""
DROP TRIGGER IF EXISTS {GATILHO_TRUNCATE} ON {TABELA};
CREATE TRIGGER {GATILHO_TRUNCATE}
    BEFORE TRUNCATE ON {TABELA}
    FOR EACH STATEMENT EXECUTE FUNCTION {FUNCAO_TRUNCATE}();
"""
    return [funcao_linha, funcao_truncate, gatilho_linha, gatilho_truncate]


def aplicar(engine) -> bool:
    """Instala a função e os gatilhos (só PostgreSQL e só se a tabela existir). Retorna True se aplicou tudo.
    Falha é registrada no log e não derruba a API (mesmo padrão das demais migrações do startup)."""
    if engine.dialect.name != "postgresql":
        return False
    try:
        with engine.begin() as conn:
            if conn.execute(text("SELECT to_regclass('agent_logs') IS NOT NULL")).scalar() is not True:
                return False
            for sql in comandos_sql():
                conn.execute(text(sql))
        return True
    except Exception:
        logger.exception("Falha ao instalar o gatilho de auditoria imutável")
        return False
