"""Configuração da API lida das variáveis de ambiente (ou do .env local). Na produção ficam no Dokploy."""
from typing import Optional

from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    # Database
    DATABASE_URL: str
    # Pool de conexões (Postgres). Espera curta por conexão: com o pool cheio a rota falha em 10 s em vez de 30 s.
    DB_POOL_SIZE: int = 5
    DB_MAX_OVERFLOW: int = 10
    DB_POOL_TIMEOUT_S: int = 10
    DB_POOL_RECYCLE_S: int = 1800
    # O Postgres encerra a sessão que ficar parada dentro de uma transação por mais que isso (0 = desligado).
    # Rede de segurança contra sessão esquecida aberta (pool esgotado em 24/11/2026).
    DB_IDLE_IN_TRANSACTION_TIMEOUT_MS: int = 120000

    # Security
    SECRET_KEY: str
    FERNET_KEY: str  # Base64-encoded 32-byte key for Fernet encryption
    # Chaves Fernet aposentadas (opcional, separadas por vírgula): só decifram o que foi gravado com elas.
    # Rotação: ver o topo de tools/recifrar_segredos.py.
    FERNET_KEYS_ANTIGAS: str = ""
    ACCESS_TOKEN_EXPIRE_HOURS: int = 8

    # Admin
    ADMIN_PASSWORD: str  # Obrigatório — defina via variável de ambiente ADMIN_PASSWORD
    PUBLIC_URL: Optional[str] = None
    # Token só para publicar versões do agente (POST /api/v1/admin/agent-version), enviado em
    # X-Publish-Token. Não dá acesso ao painel. Vazio = desativado (só o admin publica).
    PUBLISH_TOKEN: str = ""
    # Endereço público desta API para o MCP e o OAuth (ex.: https://server.suportetrilan.com.br).
    # Vazio = deduz do pedido (X-Forwarded-Proto/Host do proxy).
    MCP_BASE_URL: str = ""

    # CORS — lista de origens permitidas separadas por vírgula.
    # Ex: CORS_ORIGINS=https://painel.suaempresa.com,https://outro.dominio.com
    # Use "*" apenas em desenvolvimento local.
    CORS_ORIGINS: str = ""

    # Storage
    BACKUP_STORAGE_PATH: str = "/data/backups"
    # Tamanho máximo aceito no upload de ZIP do agente (em MB)
    MAX_UPLOAD_MB: int = 1024

    # Rodadas de backup do Cliente (1 e-mail por rodada)
    # Prazo máximo da rodada a partir do início (horas)
    RUN_DEADLINE_HOURS: int = 2
    # Limite absoluto: passado o prazo, a rodada espera até este total as máquinas que ainda
    # estão fazendo o backup (agente >= 1.1.8 informa `backup_em_andamento` no ping)
    RUN_MAX_HOURS: int = 6
    # Espera após o último relatório antes de fechar (tempo para o ZIP chegar)
    RUN_UPLOAD_GRACE_SECONDS: int = 90

    # GLPI (helpdesk da Trilan, API v2 com OAuth2). Vazio = integração desligada (as rotas respondem 503).
    # GLPI_URL é a raiz do GLPI (ex.: https://glpi.orquestre.com). O login é do usuário GLPI_USUARIO (grant "password").
    GLPI_URL: str = ""
    GLPI_CLIENT_ID: str = ""
    GLPI_CLIENT_SECRET: str = ""
    GLPI_USUARIO: str = ""
    GLPI_SENHA: str = ""

    # SMTP
    SMTP_SERVER: Optional[str] = None
    SMTP_PORT: int = 587
    SMTP_EMAIL: Optional[str] = None
    SMTP_PASSWORD: Optional[str] = None

    # Resend (API HTTP). Com a chave, todo e-mail sai pelo Resend e o SMTP acima vira reserva.
    # RESEND_FROM: remetente, ex. "Trilan Backups <backups@dominio.com.br>" (domínio verificado no Resend);
    # vazio = usa o e-mail do SMTP.
    RESEND_API_KEY: Optional[str] = None
    RESEND_FROM: Optional[str] = None

    # Endereço do painel, usado no e-mail com a senha provisória de um usuário novo
    PAINEL_URL: str = "https://backups.suportetrilan.com.br"

    class Config:
        env_file = ".env"
        extra = "ignore"


settings = Settings()
