"""Modelos SQLAlchemy. Nomes de tabela e coluna são os do banco e não mudam (REGRA-002; glossário em
docs/CONVENCOES.md: Customer = tabela client_groups, Machine = clients, NVR = nvrs). Datas: DateTime sem fuso,
gravadas com datetime.utcnow (REGRA-001). Coluna ou tabela nova também entra nas migrações do main.py (REGRA-007)."""
import uuid
from datetime import datetime

from sqlalchemy import (
    JSON, BigInteger, Boolean, CheckConstraint, Column, Date, DateTime, ForeignKey, Index, Integer, LargeBinary, String,
    Text, UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import ARRAY, UUID
from sqlalchemy.orm import deferred, relationship

from database import Base


class Plano(Base):
    """Plano de uma Conta: define só a duração da validade (renovação manual pela Trilan)."""
    __tablename__ = "planos"
    __table_args__ = (CheckConstraint("duracao_dias > 0", name="ck_planos_duracao_positiva"),)

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    nome = Column(String(60), nullable=False, unique=True)
    duracao_dias = Column(Integer, nullable=False)
    ativo = Column(Boolean, default=True, nullable=False)
    criado_em = Column(DateTime, default=datetime.utcnow, nullable=False)


class Conta(Base):
    """Conta (inquilino): quem assina um plano com a Trilan. INTEGRADOR tem Clientes e CLIENTE_FINAL tem
    Setores (os dois ficam em client_groups). expira_em NULL = sem validade (conta da plataforma)."""
    __tablename__ = "contas"
    __table_args__ = (CheckConstraint("tipo IN ('INTEGRADOR', 'CLIENTE_FINAL')", name="ck_contas_tipo"),)

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    nome = Column(String(255), nullable=False)
    tipo = Column(String(20), nullable=False)  # INTEGRADOR | CLIENTE_FINAL
    documento = Column(String(20), nullable=True)  # CNPJ/CPF, só dígitos
    email_contato = Column(String(255), nullable=True)
    telefone = Column(String(30), nullable=True)
    plano_id = Column(UUID(as_uuid=True), ForeignKey("planos.id", ondelete="SET NULL"), nullable=True)
    expira_em = Column(DateTime, nullable=True)  # UTC naive; NULL = sem validade
    ativo = Column(Boolean, default=True, nullable=False)  # False = suspensa pela Trilan
    # Marcos de aviso por e-mail já enviados para o expira_em atual (ex.: [7, 3]); zera ao renovar
    avisos_enviados = Column(JSON, default=list, nullable=False)
    observacoes = Column(Text, nullable=True)
    # Grupos de operação que os usuários da conta NÃO podem fazer (services/permissoes.GRUPOS_OPERACAO), escolhidos
    # pelo super admin. Lista vazia = tudo liberado; grupo novo nasce liberado. O super admin nunca é barrado.
    operacoes_bloqueadas = Column(JSON, default=list, nullable=False)
    criado_em = Column(DateTime, default=datetime.utcnow, nullable=False)

    plano = relationship("Plano")
    usuarios = relationship("Usuario", back_populates="conta")
    renovacoes = relationship(
        "ContaRenovacao", back_populates="conta",
        cascade="all, delete-orphan", order_by="desc(ContaRenovacao.criado_em)",
    )


class ContaRenovacao(Base):
    """Histórico de renovações e ajustes da validade de uma Conta."""
    __tablename__ = "conta_renovacoes"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    conta_id = Column(UUID(as_uuid=True), ForeignKey("contas.id", ondelete="CASCADE"), nullable=False, index=True)
    plano_id = Column(UUID(as_uuid=True), ForeignKey("planos.id", ondelete="SET NULL"), nullable=True)
    plano_nome = Column(String(60), nullable=False)  # cópia: o histórico não muda se o plano for renomeado
    dias = Column(Integer, nullable=False)
    expira_em_anterior = Column(DateTime, nullable=True)
    expira_em_nova = Column(DateTime, nullable=False)
    feito_por = Column(String(255), nullable=True)  # e-mail do usuário ou "admin"
    criado_em = Column(DateTime, default=datetime.utcnow, nullable=False)

    conta = relationship("Conta", back_populates="renovacoes")


class Usuario(Base):
    """Usuário do painel. SUPER_ADMIN é da plataforma (sem conta); ADMIN, VISUALIZADOR e LEITURA pertencem a uma Conta.
    VISUALIZADOR: vê tudo e roda testes (captura ao vivo sem salvar, "Testar conexão"), sem alterar nada."""
    __tablename__ = "usuarios"
    __table_args__ = (
        CheckConstraint("papel IN ('SUPER_ADMIN', 'ADMIN', 'VISUALIZADOR', 'LEITURA')", name="ck_usuarios_papel"),
        CheckConstraint("(papel = 'SUPER_ADMIN') = (conta_id IS NULL)", name="ck_usuarios_super_admin_sem_conta"),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    conta_id = Column(UUID(as_uuid=True), ForeignKey("contas.id", ondelete="CASCADE"), nullable=True, index=True)
    nome = Column(String(255), nullable=False)
    email = Column(String(255), nullable=False, unique=True)  # sempre minúsculo
    senha_hash = Column(String(255), nullable=False)  # bcrypt
    papel = Column(String(20), nullable=False)  # SUPER_ADMIN | ADMIN | VISUALIZADOR | LEITURA
    ativo = Column(Boolean, default=True, nullable=False)
    # Incrementa ao trocar senha, papel ou desativar: derruba os tokens JWT já emitidos
    token_versao = Column(Integer, default=1, nullable=False)
    ultimo_login = Column(DateTime, nullable=True)
    criado_em = Column(DateTime, default=datetime.utcnow, nullable=False)
    # Senha gerada pelo sistema (cadastro, redefinição ou troca de e-mail): o usuário precisa trocá-la no próximo
    # login e, até trocar, só usa as rotas da própria sessão (auth.py). Desde 17/12/2026.
    senha_provisoria = Column(Boolean, default=False, nullable=False)
    # Recebe por e-mail as notificações (câmera, OLT, alarme, antena, licença, personalizadas); o e-mail de backup é
    # outro (lista de cada máquina/cliente). notif_tipos: lista dos tipos que recebe (None = todos). O escopo segue
    # as máquinas do usuário (vazio = todas; ADMIN sempre todas).
    notif_email = Column(Boolean, default=False, nullable=False)
    notif_tipos = Column(JSON, nullable=True)
    # VISUALIZADOR/LEITURA: o painel mostra só a Visão Geral e a Minha conta (o menu esconde o resto e um equipamento
    # clicado abre a janela dele ali mesmo, sem ir à página da máquina). Só a interface: a API segue as permissões do
    # papel. Desde 22/12/2026.
    so_visao_geral = Column(Boolean, default=False, nullable=False)
    # VISUALIZADOR/LEITURA: pode montar a própria Visão Geral ("Personalizar"); desligado, vê a da conta sem mexer.
    # Começa ligado (era o comportamento de todos). Desde 22/12/2026.
    pode_personalizar = Column(Boolean, default=True, nullable=False)
    # Só VISUALIZADOR: pode criar, alterar e apagar as seções (tela Seções) dos Clientes/Setores que vê, sem mexer em
    # mais nada. Vale abaixo do bloqueio do grupo "secoes" da conta. O ADMIN não precisa dele. Desde 28/12/2026.
    pode_editar_secoes = Column(Boolean, default=False, nullable=False)

    conta = relationship("Conta", back_populates="usuarios")
    # VISUALIZADOR/LEITURA: máquinas que o usuário vê (vazio = todas as da conta); o ADMIN sempre vê todas
    maquinas_vinculo = relationship("UsuarioMaquina", cascade="all, delete-orphan", lazy="selectin")

    @property
    def maquinas(self) -> list:
        return [v.machine_id for v in self.maquinas_vinculo]


class UsuarioMaquina(Base):
    """Máquinas liberadas para um usuário VISUALIZADOR ou LEITURA (isolamento por máquina, editado pelo admin da conta)."""
    __tablename__ = "usuario_maquinas"

    usuario_id = Column(UUID(as_uuid=True), ForeignKey("usuarios.id", ondelete="CASCADE"), primary_key=True)
    machine_id = Column(UUID(as_uuid=True), ForeignKey("clients.id", ondelete="CASCADE"), primary_key=True, index=True)


class Customer(Base):
    """Cliente: a empresa atendida. Agrupa Máquinas (tabela 'client_groups' mantida no BD)."""
    __tablename__ = "client_groups"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name = Column(String(255), nullable=False)
    description = Column(Text, nullable=True)
    active = Column(Boolean, default=True, nullable=False)
    backup_hour = Column(Integer, default=2)
    backup_minute = Column(Integer, default=0)
    # Agenda do backup (services/agenda.py): DIARIA | SEMANAL (dia_semana 0=segunda..6=domingo) | MENSAL (dia_mes 1-28),
    # sempre no horário backup_hour:backup_minute. Herdada pelas máquinas vinculadas e pelos equipamentos sem agenda própria.
    agenda_frequencia = Column(String(10), nullable=False, default="DIARIA", server_default="DIARIA")
    agenda_dia_semana = Column(Integer, nullable=True)
    agenda_dia_mes = Column(Integer, nullable=True)
    # Estado da fila de backup sequencial
    queue_active = Column(Boolean, default=False, nullable=False)
    queue_current_index = Column(Integer, nullable=True)
    # Destinatários do e-mail único por rodada de backup do Cliente
    email_to = Column(ARRAY(String).with_variant(JSON, "sqlite"), default=[], nullable=False)
    email_incluir_saude = Column(Boolean, default=False, server_default="false", nullable=False)
    # Senha do ZIP do cliente (Fernet-encrypted); None = sem senha
    zip_password = Column(Text, nullable=True)
    # Backup completo só quando pedido para todos os equipamentos das máquinas do Cliente (11/12/2026)
    backup_sob_demanda = Column(Boolean, default=False, server_default="false", nullable=False)
    # Entidade do GLPI ligada a este Cliente (services/glpi.py): id na API do GLPI e o nome completo guardado no
    # vínculo (para mostrar sem consultar o GLPI). None = sem vínculo.
    glpi_entidade_id = Column(Integer, nullable=True)
    glpi_entidade_nome = Column(String(500), nullable=True)
    # Abertura automática de chamado no GLPI (services/glpi_automatico.py): chave do Cliente, modo por tipo de problema
    # ({"CAMERA": "HISTORICO"|"SEMPRE"|"NUNCA"}; ausente = HISTORICO) e desde quando está ligada (só as
    # notificações abertas depois disso viram chamado).
    glpi_auto_ativo = Column(Boolean, default=False, server_default="false", nullable=False)
    glpi_auto_tipos = Column(JSON, nullable=True)
    glpi_auto_desde = Column(DateTime, nullable=True)
    # Chamado semanal de registro do backup das configurações (rodada toda OK): chave, desde quando, último chamado
    glpi_backup_ativo = Column(Boolean, default=False, server_default="false", nullable=False)
    glpi_backup_desde = Column(DateTime, nullable=True)
    glpi_backup_chamado_em = Column(DateTime, nullable=True)
    glpi_backup_chamado_id = Column(Integer, nullable=True)
    # Ids dos chamados abertos pela automação (os últimos 300): não contam como histórico da equipe
    glpi_auto_chamados = Column(JSON, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    # Conta dona do Cliente/Setor (obrigatória; preenchida no startup para dados antigos)
    conta_id = Column(UUID(as_uuid=True), ForeignKey("contas.id", ondelete="RESTRICT"), nullable=False, index=True)

    machines = relationship("Machine", back_populates="customer", order_by="Machine.queue_order")
    runs = relationship(
        "CustomerBackupRun", back_populates="customer",
        cascade="all, delete-orphan", order_by="desc(CustomerBackupRun.started_at)",
    )
    conta = relationship("Conta")


class CustomerBackupRun(Base):
    """Rodada de backup do Cliente: agrupa os backups das máquinas e gera 1 e-mail ao fechar."""
    __tablename__ = "customer_backup_runs"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    customer_id = Column(UUID(as_uuid=True), ForeignKey("client_groups.id", ondelete="CASCADE"), nullable=False, index=True)
    trigger = Column(String(30), nullable=False)  # scheduled | queue | manual_machine
    started_at = Column(DateTime, nullable=False)
    deadline_at = Column(DateTime, nullable=False)
    closed_at = Column(DateTime, nullable=True)
    status = Column(String(20), nullable=False, default="EM_ANDAMENTO")  # EM_ANDAMENTO | OK | PARCIAL | ERRO
    expected_machine_ids = Column(JSON, nullable=False, default=list)  # lista de str (UUID)
    # Rodada agendada: o horário da agenda que ela atende (UTC naive). Cada horário tem a sua rodada e o seu e-mail
    # (equipamentos semanais/mensais em outro horário não entram na rodada diária). NULL em rodadas antigas/não agendadas.
    agendado_para = Column(DateTime, nullable=True)
    email_sent = Column(Boolean, default=False, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    customer = relationship("Customer", back_populates="runs")
    backups = relationship("Backup", back_populates="run")


class CustomerDashboard(Base):
    """Dashboard do Cliente: layout dos widgets e compartilhamento por link com token."""
    __tablename__ = "customer_dashboards"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    customer_id = Column(UUID(as_uuid=True), ForeignKey("client_groups.id", ondelete="CASCADE"), nullable=False, unique=True)
    layout = Column(JSON, nullable=False, default=dict)
    # Incrementa a cada gravação do layout: evita que duas edições simultâneas se sobrescrevam
    version = Column(Integer, nullable=False, default=1)
    # Só o hash SHA-256 do token é guardado; o token em texto puro é mostrado uma única vez
    share_token_hash = Column(String(64), nullable=True, unique=True)
    share_enabled = Column(Boolean, nullable=False, default=False)
    share_expires_at = Column(DateTime, nullable=True)
    share_allow_edit = Column(Boolean, nullable=False, default=False)
    share_created_at = Column(DateTime, nullable=True)
    last_viewed_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    customer = relationship("Customer")


class VisaoGeralDashboard(Base):
    """Visão Geral montada por cada usuário, uma por conta (o super admin troca de conta)."""
    __tablename__ = "visao_geral_dashboards"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    chave = Column(String(80), nullable=False, unique=True)  # "<usuario ou legado>:<conta>"
    usuario_id = Column(UUID(as_uuid=True), ForeignKey("usuarios.id", ondelete="CASCADE"), nullable=True)
    conta_id = Column(UUID(as_uuid=True), ForeignKey("contas.id", ondelete="CASCADE"), nullable=True)
    layout = Column(JSON, nullable=False, default=dict)
    version = Column(Integer, nullable=False, default=1)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)


class Machine(Base):
    """Máquina: o computador com o agente instalado (tabela 'clients' mantida no BD)."""
    __tablename__ = "clients"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name = Column(String(255), nullable=False)
    api_key_hash = Column(String(255), nullable=False, unique=True)
    api_key_prefix = Column(String(20), nullable=False)  # first chars shown in UI
    backup_hour = Column(Integer, default=2)
    backup_minute = Column(Integer, default=0)
    # Agenda do backup (igual à do Cliente; a máquina vinculada copia a do Cliente)
    agenda_frequencia = Column(String(10), nullable=False, default="DIARIA", server_default="DIARIA")
    agenda_dia_semana = Column(Integer, nullable=True)
    agenda_dia_mes = Column(Integer, nullable=True)
    zip_password = Column(Text, nullable=True)  # Fernet-encrypted
    email_to = Column(ARRAY(String).with_variant(JSON, "sqlite"), default=[], nullable=False)
    email_incluir_saude = Column(Boolean, default=False, server_default="false", nullable=False)
    active = Column(Boolean, default=True, nullable=False)
    last_seen = Column(DateTime, nullable=True)
    last_backup_at = Column(DateTime, nullable=True)
    last_backup_status = Column(String(20), nullable=True)  # OK, PARTIAL, ERROR
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    restart_requested = Column(Boolean, default=False, nullable=False)
    backup_requested = Column(Boolean, default=False, nullable=False)
    # Backup pedido só de alguns equipamentos (ids em texto): botão "Fazer backup só deste" e recuperação de um horário
    # perdido. NULL = todos. Vai no ping junto com backup=True; agentes antigos ignoram e fazem todos.
    backup_equipamentos = Column(JSON, nullable=True)
    telemetry = Column(JSON, nullable=True)  # Hardware stats (CPU, RAM, Disk, GPU)
    agent_version = Column(String(20), nullable=True)  # Versão informada pelo agente no ping (>= 1.1.49)
    # Onde o agente roda: WINDOWS (na própria máquina) ou MIKROTIK (container; acessa cada equipamento pelo IP)
    agente_tipo = Column(String(20), nullable=False, default="WINDOWS", server_default="WINDOWS")
    # Cliente ao qual a máquina pertence (coluna 'group_id' mantida no BD)
    customer_id = Column("group_id", UUID(as_uuid=True), ForeignKey("client_groups.id", ondelete="SET NULL"), nullable=True, index=True)
    queue_order = Column(Integer, default=0, nullable=False)
    # Conta dona da Máquina (a mesma do Cliente quando houver)
    conta_id = Column(UUID(as_uuid=True), ForeignKey("contas.id", ondelete="RESTRICT"), nullable=False, index=True)

    equipamentos = relationship("NVR", back_populates="machine", cascade="all, delete-orphan")
    backups = relationship("Backup", back_populates="machine")
    # passive_deletes: ao excluir a máquina quem apaga os logs é o ON DELETE CASCADE do banco (e não um DELETE linha a
    # linha do ORM), único caminho que o gatilho de auditoria imutável aceita (services/auditoria_imutavel.py)
    logs = relationship("AgentLog", back_populates="machine", cascade="all, delete-orphan", passive_deletes=True,
                        order_by="desc(AgentLog.created_at)")
    customer = relationship("Customer", back_populates="machines")
    conta = relationship("Conta")


class NVR(Base):
    """Equipamento de qualquer tipo (NVR, DIGIFORT, DEFENSE, HIKCENTRAL, CAMERA, OLT, ONU, PABX, MIKROTIK, ANTENA...;
    lista em schemas.TIPOS_EQUIPAMENTO). Mantém o nome 'nvrs' no BD para compatibilidade (REGRA-002)."""
    __tablename__ = "nvrs"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    machine_id = Column(
        "client_id",
        UUID(as_uuid=True),
        ForeignKey("clients.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    tipo = Column(String(20), nullable=False, default="NVR")  # um de schemas.TIPOS_EQUIPAMENTO
    name = Column(String(255), nullable=False)
    ip = Column(String(255), nullable=False)
    username = Column(String(100), nullable=False)
    password = Column(Text, nullable=False)  # Fernet-encrypted
    config_extra = Column(JSON, nullable=True)  # configurações específicas de cada tipo
    last_recording_status = Column(JSON, nullable=True)
    last_telemetry_status = Column(JSON, nullable=True)  # CPU/RAM/discos (NVR Hikvision)
    olt_status = Column(JSON, nullable=True)  # OLT UNM2000: status das OLTs/ONUs por SNMP (enviado pelo agente a cada 5 min)
    last_alarm_status = Column(JSON, nullable=True)  # DEFENSE: centrais de alarme Intelbras (enviado pelo agente a cada 5 min)
    # HIKCENTRAL com leitura ligada: alarmes, backup próprio, saúde, licença e gravadores (agente, a cada 5 min)
    hikcentral_status = Column(JSON, nullable=True)
    # ANTENA: status das antenas lido pelo MikroTik (services/antenas.py: atualizado_em, erro, mikrotik, antenas, descobertas)
    antena_status = Column(JSON, nullable=True)
    # PABX (Issabel): ramais, troncos, registros, filas e saúde lidos pela web (services/pabx.py)
    pabx_status = Column(JSON, nullable=True)
    conexao_status = Column(JSON, nullable=True)  # último "Testar conexão" feito pelo agente: ok, mensagem, etapas, testado_em (UTC naive)
    # DEFENSE: ids (texto) das centrais de alarme que geram notificação ALARME; opt-in, vazio até o usuário marcar
    alarmes_notificar = Column(JSON, nullable=True)
    # OLT: avisos ligados ({"onu_offline": bool, "sinal_critico": bool}; opt-in, vazio = desligado) e, para a
    # notificação, desde quando cada ONU está no problema e quais já foram avisadas por e-mail
    olt_notificar = Column(JSON, nullable=True)
    olt_alertas = Column(JSON, nullable=True)
    # Agenda própria do backup ({frequencia, hora, minuto, dia_semana, dia_mes}); NULL = segue a da Máquina/Cliente
    agenda = Column(JSON, nullable=True)
    # Último relatório de backup que trouxe este equipamento (UTC naive): base do "backup perdido" por equipamento
    ultimo_backup_em = Column(DateTime, nullable=True)
    # Quando a gravação em last_recording_status foi verificada (backup ou leitura pelo painel; UTC naive)
    gravacao_lida_em = Column(DateTime, nullable=True)
    # Backup completo só quando pedido (11/12/2026): no agendado o agente só verifica (câmeras, gravações e a data do
    # backup mais recente na origem) e o arquivo grande fica guardado no servidor até um pedido manual (ou a 1ª vez).
    backup_sob_demanda = Column(Boolean, default=False, nullable=False)
    # Arquivo guardado (services/backup_guardado.py): {arquivo, tamanho, sha256, recebido_em (UTC naive ISO)}
    backup_guardado = Column(JSON, nullable=True)
    # Envio em partes em andamento: {id, nome, tamanho, sha256, iniciado_em}; a parte já recebida fica no disco
    backup_guardado_envio = Column(JSON, nullable=True)
    # Verificação diária das imagens das câmeras (services/analise_imagem.py): o agente captura todo dia a imagem do
    # dia e a da noite das câmeras com referência e o servidor compara. Desligado até o usuário ligar na Galeria.
    analise_imagem_ativa = Column(Boolean, default=False, nullable=False)
    active = Column(Boolean, default=True, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    machine = relationship("Machine", back_populates="equipamentos")
    cameras_status = relationship("NVRCamera", back_populates="nvr", cascade="all, delete-orphan")


class Secao(Base):
    """Seção de um Cliente/Setor (ex.: "Bloco A"): nome e a lista de objetos (ONUs, câmeras, antenas, ramais, troncos,
    centrais de alarme) de qualquer equipamento das máquinas dele, cada um por "<id do equipamento>/<chave>" (chaves em
    `services/secoes.py`). Só organiza o que os equipamentos já reportam para os dashboards (componente "Seções"): não
    muda o backup nem a coleta. Desde 28/12/2026; antes era por equipamento (`SecaoEquipamento`)."""
    __tablename__ = "secoes"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    conta_id = Column(UUID(as_uuid=True), ForeignKey("contas.id", ondelete="CASCADE"), nullable=False, index=True)
    # NULL = seção das máquinas da conta que estão sem Cliente. Cliente excluído: a seção fica sem ele, como as máquinas
    customer_id = Column(UUID(as_uuid=True), ForeignKey("client_groups.id", ondelete="SET NULL"), nullable=True, index=True)
    nome = Column(String(80), nullable=False)
    objetos = Column(JSON, nullable=False, default=list)
    ordem = Column(Integer, nullable=False, default=0)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)


class SecaoEquipamento(Base):
    """LEGADA (22 a 28/12/2026): seções por equipamento, copiadas uma vez para `Secao` no startup
    (main._migrar_secoes_para_clientes). Nada mais lê nem grava aqui; a tabela fica como cópia de segurança."""
    __tablename__ = "secoes_equipamento"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    nvr_id = Column(UUID(as_uuid=True), ForeignKey("nvrs.id", ondelete="CASCADE"), nullable=False, index=True)
    nome = Column(String(80), nullable=False)
    objetos = Column(JSON, nullable=False, default=list)  # chaves dos objetos, na ordem escolhida
    ordem = Column(Integer, nullable=False, default=0)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)


class NVRCamera(Base):
    """Tabela de Câmeras atreladas a um equipamento (NVR, DIGIFORT, DEFENSE). Armazena imagens Base64."""
    __tablename__ = "nvr_cameras"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    nvr_id = Column(UUID(as_uuid=True), ForeignKey("nvrs.id", ondelete="CASCADE"), nullable=False, index=True)
    canal = Column(Integer, nullable=False)
    nome = Column(String(255), nullable=False)
    # Conexão RTSP individual da câmera — usada por DIGIFORT e DEFENSE (NULL em NVR comum)
    ip = Column(String(255), nullable=True)
    username = Column(String(100), nullable=True)
    password = Column(Text, nullable=True)  # Fernet-encrypted quando preenchido
    modelo = Column(String(50), nullable=True)  # Hikvision, Intelbras, Grandstream, ONVIF
    canal_rtsp = Column(Integer, nullable=True)  # canal da câmera dentro do equipamento do IP (IP compartilhado entre câmeras)
    # DIGIFORT: nome da pasta de gravação da câmera (é a chave do vínculo; `nome` pode ser trocado sem perder o histórico)
    pasta_gravacao = Column(String(255), nullable=True)
    perfect_image_base64 = Column(Text, nullable=True)
    night_image_base64 = Column(Text, nullable=True)
    night_image_date = Column(DateTime, nullable=True)
    # Horário (HH:MM, relógio do gravador/Brasília) em que a referência de dia foi tirada: a imagem do dia é capturada
    # da gravação nesse mesmo horário, para a luz ser parecida. NULL = desconhecido (usa 12:00).
    perfect_image_hora = Column(String(5), nullable=True)
    # Referência noturna (uma imagem da noite escolhida na Galeria) e a imagem do dia capturada pelo agente
    referencia_noite_base64 = deferred(Column(Text, nullable=True))  # carregadas só quando lidas (pesadas)
    referencia_noite_date = Column(DateTime, nullable=True)
    day_image_base64 = deferred(Column(Text, nullable=True))
    day_image_date = Column(DateTime, nullable=True)
    # Resultado da comparação por período: {"dia": {...}, "noite": {...}} (services/analise_imagem.py)
    analise_imagem = Column(JSON, nullable=True)
    # Notificação de câmera offline (CAMERA_OFFLINE): opt-in por câmera, desativado até o usuário marcar
    notificar_offline = Column(Boolean, nullable=False, default=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    nvr = relationship("NVR", back_populates="cameras_status")


class NVRPlanilha(Base):
    """Última planilha (CSV/XLSX) importada na Galeria de um equipamento DIGIFORT/DEFENSE. O conteúdo vai criptografado (Fernet), pois pode ter senhas."""
    __tablename__ = "nvr_planilhas"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    nvr_id = Column(UUID(as_uuid=True), ForeignKey("nvrs.id", ondelete="CASCADE"), nullable=False, unique=True)
    nome_arquivo = Column(String(255), nullable=False)
    linha_cabecalho = Column(Integer, nullable=False, default=0)
    total_linhas = Column(Integer, nullable=False, default=0)
    dados = Column(Text, nullable=False)  # JSON das linhas, criptografado (Fernet)
    importado_em = Column(DateTime, default=datetime.utcnow, nullable=False)


class Backup(Base):
    """Um backup de uma máquina (relatório do agente + ZIP). Horários calculados pelo servidor (REGRA-005)."""
    __tablename__ = "backups"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    machine_id = Column("client_id", UUID(as_uuid=True), ForeignKey("clients.id"), nullable=False, index=True)
    started_at = Column(DateTime, nullable=True)
    finished_at = Column(DateTime, nullable=True)
    status = Column(String(20), nullable=False)  # OK, PARTIAL, ERROR
    nvr_results = Column(JSON, nullable=True)
    zip_filename = Column(String(255), nullable=True)
    zip_size = Column(BigInteger, nullable=True)
    email_sent = Column(Boolean, default=False)
    trigger = Column(String(50), default="scheduled")  # scheduled | manual
    created_at = Column(DateTime, default=datetime.utcnow)
    # Rodada do Cliente à qual o backup pertence (só máquinas com Cliente)
    run_id = Column(UUID(as_uuid=True), ForeignKey("customer_backup_runs.id", ondelete="SET NULL"), nullable=True, index=True)

    machine = relationship("Machine", back_populates="backups")
    run = relationship("CustomerBackupRun", back_populates="backups")


class AgentLog(Base):
    """Eventos da máquina (ping, pedidos, log do agente) e ações do painel (Auditoria). Retenção: REGRA-006."""
    __tablename__ = "agent_logs"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    machine_id = Column("client_id", UUID(as_uuid=True), ForeignKey("clients.id", ondelete="CASCADE"), nullable=False)
    event_type = Column(String(50), nullable=False)  # ex: ping, backup_trigger, restart_trigger, agent_log
    message = Column(Text, nullable=False)
    nivel = Column(String(10), nullable=False, default="INFO", server_default="INFO")
    equipamento = Column(String(255), nullable=True)
    # Quem fez, quando o evento é uma ação de usuário/admin no painel (e-mail ou "admin"); NULL = evento do agente.
    # É o que a tela de Auditoria lista.
    usuario = Column(String(255), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    machine = relationship("Machine", back_populates="logs")


class HistoricoLeitura(Base):
    """Medições de uma máquina ou equipamento ao longo do tempo, somadas por intervalo (services/historico.py).
    Cada leitura recebida entra nas três resoluções: 5MIN (guardada 90 dias), HORA (2 anos) e DIA (para sempre; o
    dia é o de Brasília). `metricas`: {chave: [soma, quantidade, minimo, maximo]}. Datas em UTC naive (REGRA-001)."""
    __tablename__ = "historico_leituras"
    __table_args__ = (
        UniqueConstraint("machine_id", "categoria", "alvo", "resolucao", "em", name="uq_historico_leituras"),
        Index("ix_historico_leituras_expurgo", "resolucao", "em"),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    machine_id = Column(UUID(as_uuid=True), ForeignKey("clients.id", ondelete="CASCADE"), nullable=False)
    categoria = Column(String(20), nullable=False)  # SERVIDOR, CAMERAS, GRAVADOR, OLT, ONU, ANTENA, ALARME
    alvo = Column(String(220), nullable=False, default="")  # "" = máquina; equipamento; "equip|OLT"; "equip|OLT|ONU"
    equipamento_id = Column(UUID(as_uuid=True), nullable=True)  # sem FK: o histórico fica se o equipamento sair
    rotulo = Column(String(255), nullable=True)  # nome do equipamento, OLT ou ONU na última leitura
    resolucao = Column(String(4), nullable=False)  # 5MIN, HORA, DIA
    em = Column(DateTime, nullable=False)  # início do intervalo
    metricas = Column(JSON, nullable=False, default=dict)


class HistoricoEvento(Base):
    """Período em que algo esteve fora do normal (agente offline, câmera offline, ONU sem energia, antena fora,
    partição desarmada, disco com alerta...). `fim` NULL = ainda acontecendo. Guardado para sempre.
    `machine_id` NULL = o próprio sistema Trilan ficou fora do ar (categoria SISTEMA). Datas em UTC naive."""
    __tablename__ = "historico_eventos"
    __table_args__ = (
        Index("ix_historico_eventos_maquina", "machine_id", "inicio"),
        Index("ix_historico_eventos_abertos", "machine_id", "categoria", "equipamento_id", "fim"),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    machine_id = Column(UUID(as_uuid=True), ForeignKey("clients.id", ondelete="CASCADE"), nullable=True)
    equipamento_id = Column(UUID(as_uuid=True), nullable=True)
    equipamento_nome = Column(String(255), nullable=True)
    categoria = Column(String(20), nullable=False)
    item = Column(String(200), nullable=False, default="")  # chave da câmera, ONU, antena, partição, disco
    item_nome = Column(String(255), nullable=True)
    estado = Column(String(30), nullable=False)
    detalhe = Column(String(500), nullable=True)
    inicio = Column(DateTime, nullable=False)
    fim = Column(DateTime, nullable=True)


class Setting(Base):
    """Configurações do sistema em chave/valor (SMTP, retenção...)."""
    __tablename__ = "settings"

    key = Column(String(100), primary_key=True)
    value = Column(Text, nullable=True)


class AgentVersion(Base):
    """Versões do agente (Windows e Linux/Mikrotik) para a atualização OTA pelos GitHub Releases."""
    __tablename__ = "agent_versions"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    version = Column(String(20), nullable=False, unique=True)       # ex: "2.1.0"
    notes = Column(Text, nullable=True)                              # release notes
    url_service = Column(Text, nullable=False)                       # URL do TrilanAgentService.exe
    url_tray = Column(Text, nullable=True)                           # URL do TrilanAgentTray.exe
    sha256_service = Column(String(64), nullable=False)              # hash SHA256 do service exe
    sha256_tray = Column(String(64), nullable=True)                  # hash SHA256 do tray exe
    url_linux = Column(Text, nullable=True)                          # URL do TrilanAgentLinux.tar.gz (código do agente Linux/Mikrotik, >= 1.1.52)
    sha256_linux = Column(String(64), nullable=True)                 # hash SHA256 do pacote Linux
    # Build para Windows 7 / Server 2008 R2 (Python do projeto PythonVista; >= 1.1.95). Sem ele o Windows 7 fica na
    # versão que tem: o executável comum não abre lá (a 1.1.94 comum derrubou o agente do CFTV 1 em 10/12/2026).
    url_service_win7 = Column(Text, nullable=True)
    sha256_service_win7 = Column(String(64), nullable=True)
    url_tray_win7 = Column(Text, nullable=True)
    sha256_tray_win7 = Column(String(64), nullable=True)
    active = Column(Boolean, default=True, nullable=False)           # se False, não será distribuída
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)


class Notificacao(Base):
    """Alerta operacional (licença UNM2000 vencendo, backup com falha, agente offline, personalizada), gerado
    periodicamente (services/notificacoes.py) e mostrado no painel (pop-up ao logar + aba Notificações).
    Uma linha aberta (resolvido_em NULL) por (conta, tipo, equipamento/máquina/definição personalizada); some
    sozinha quando a condição deixa de valer (ou, na personalizada recorrente, quando o próximo ciclo dispara)."""
    __tablename__ = "notificacoes"
    __table_args__ = (
        CheckConstraint(
            "tipo IN ('LICENCA_UNM2000', 'BACKUP_FALHOU', 'AGENTE_OFFLINE', 'PERSONALIZADA', 'CAMERA_OFFLINE', 'ALARME', 'ANTENA_OFFLINE', 'ONU_OFFLINE', 'SINAL_OPTICO', 'DISCO_SERVIDOR', 'PABX', 'PABX_RAMAL')",
            name="ck_notificacoes_tipo",
        ),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    conta_id = Column(UUID(as_uuid=True), ForeignKey("contas.id", ondelete="CASCADE"), nullable=False, index=True)
    tipo = Column(String(30), nullable=False)
    titulo = Column(String(255), nullable=False)
    mensagem = Column(Text, nullable=False)
    machine_id = Column(UUID(as_uuid=True), ForeignKey("clients.id", ondelete="CASCADE"), nullable=True, index=True)
    nvr_id = Column(UUID(as_uuid=True), ForeignKey("nvrs.id", ondelete="CASCADE"), nullable=True, index=True)
    # Câmera do alerta (tipo CAMERA_OFFLINE); mesmo CASCADE do equipamento, para não deixar notificação órfã
    camera_id = Column(UUID(as_uuid=True), ForeignKey("nvr_cameras.id", ondelete="CASCADE"), nullable=True, index=True)
    # Situação do alerta dentro do equipamento (tipo ALARME): "<central>:DESCONECTADA", "<central>:<partição>:DISPARO",
    # "<central>:<partição>:DESARMADA" ou "FALHA"; separa os alertas abertos de um mesmo DEFENSE.
    # Tipo ANTENA_OFFLINE: o MAC cadastrado da antena, ou "FALHA" (o MikroTik não respondeu ao agente).
    # Tipos ONU_OFFLINE e SINAL_OPTICO: o nome da OLT do equipamento
    # Tipo PABX: "FALHA", "ASTERISK", "DISCO", "RELOGIO", "TRONCO:<peer>" ou "REGISTRO:<servidor>"; PABX_RAMAL: o ramal
    referencia = Column(String(120), nullable=True)
    # Definição que gerou o alerta (tipo PERSONALIZADA); SET NULL ao apagar a definição para preservar o histórico
    definicao_id = Column(UUID(as_uuid=True), ForeignKey("notificacoes_personalizadas.id", ondelete="SET NULL"), nullable=True)
    criado_em = Column(DateTime, default=datetime.utcnow, nullable=False)
    atualizado_em = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)
    resolvido_em = Column(DateTime, nullable=True)
    # Dedup do e-mail (LICENCA_UNM2000 e PERSONALIZADA no modo DATA): no máx. 1 por dia corrido enquanto aberto
    ultimo_email_em = Column(Date, nullable=True)
    # Chamado do GLPI ligado ao alerta pela abertura automática (services/glpi_automatico.py) e o que foi feito nele:
    # CHAMADO (aberto por este alerta), ACOMPANHAMENTO (entrou num chamado aberto do mesmo problema) ou NORMALIZADO
    # (o alerta fechou e o chamado recebeu o aviso). None = nenhum chamado.
    glpi_chamado_id = Column(Integer, nullable=True)
    glpi_situacao = Column(String(20), nullable=True)


class NotificacaoEmailFila(Base):
    """Fila do e-mail diário das notificações (services/notificacoes.py): cada aviso que antes saía num e-mail próprio
    vira uma linha aqui, e uma vez por dia (7h de Brasília) cada destinatário recebe um e-mail só com os avisos dele
    (filtrados por tipo e máquina na hora do envio). enviado_em preenchido = já foi no resumo."""
    __tablename__ = "notificacoes_email_fila"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    conta_id = Column(UUID(as_uuid=True), ForeignKey("contas.id", ondelete="CASCADE"), nullable=False, index=True)
    tipo = Column(String(30), nullable=True)
    # Sem FK de propósito: a máquina apagada não deve levar junto o aviso já enfileirado
    machine_id = Column(UUID(as_uuid=True), nullable=True)
    assunto = Column(String(255), nullable=False)
    texto = Column(Text, nullable=False)
    corpo_html = Column(Text, nullable=False)
    criado_em = Column(DateTime, default=datetime.utcnow, nullable=False, index=True)
    enviado_em = Column(DateTime, nullable=True, index=True)


class NotificacaoEmailReenvio(Base):
    """E-mail diário das notificações que o SMTP recusou: é tentado de novo 1 hora depois, mais 2 vezes
    (services/notificacoes.py, `reenviar_resumos_pendentes`). Guarda a mensagem já montada; some ao sair ou ao
    esgotar as tentativas (fica no log)."""
    __tablename__ = "notificacoes_email_reenvio"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    para = Column(Text, nullable=False)  # destinatários separados por vírgula
    assunto = Column(String(255), nullable=False)
    texto = Column(Text, nullable=False)
    corpo_html = Column(Text, nullable=False)
    # Relatório de 24 h em PDF anexado ao e-mail diário (desde 17/12/2026); None = e-mail sem anexo
    anexo = Column(LargeBinary, nullable=True)
    anexo_nome = Column(String(255), nullable=True)
    tentativas_feitas = Column(Integer, nullable=False, default=1)  # a do horário normal já conta
    proxima_tentativa_em = Column(DateTime, nullable=False, index=True)
    criado_em = Column(DateTime, default=datetime.utcnow, nullable=False)


class ConfiguracaoNotificacao(Base):
    """Preferência por conta: tipo de notificação desligado não gera pop-up, lista nem e-mail. Ausente = ativo.
    Vale para os tipos automáticos (services.notificacoes.TIPOS); a PERSONALIZADA é ligada/desligada por definição (NotificacaoPersonalizada.ativo)."""
    __tablename__ = "configuracoes_notificacao"
    __table_args__ = (
        UniqueConstraint("conta_id", "tipo", name="uq_config_notificacao_conta_tipo"),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    conta_id = Column(UUID(as_uuid=True), ForeignKey("contas.id", ondelete="CASCADE"), nullable=False, index=True)
    tipo = Column(String(30), nullable=False)
    ativo = Column(Boolean, default=True, nullable=False)


class NotificacaoPersonalizada(Base):
    """Notificação criada pelo usuário (ADMIN da conta): título/mensagem livres, por e-mail e/ou pop-up, em um dos
    dois modos — RECORRENTE (dispara a cada `intervalo_dias`, cada disparo é um alerta novo no histórico) ou DATA
    (avisa a partir de `dias_antes` dias antes de `data_alvo`; depois que a data passa continua avisando "venceu
    há N dias" até o usuário desativar/apagar). Verificada junto com os alertas automáticos (services/notificacoes.py)."""
    __tablename__ = "notificacoes_personalizadas"
    __table_args__ = (
        CheckConstraint("modo IN ('RECORRENTE', 'DATA')", name="ck_notif_personalizada_modo"),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    conta_id = Column(UUID(as_uuid=True), ForeignKey("contas.id", ondelete="CASCADE"), nullable=False, index=True)
    titulo = Column(String(255), nullable=False)
    mensagem = Column(Text, nullable=False)
    enviar_email = Column(Boolean, default=False, nullable=False)
    mostrar_popup = Column(Boolean, default=True, nullable=False)
    ativo = Column(Boolean, default=True, nullable=False)
    modo = Column(String(20), nullable=False)
    intervalo_dias = Column(Integer, nullable=True)   # modo RECORRENTE: dispara a cada N dias
    data_alvo = Column(Date, nullable=True)           # modo DATA: a data que o usuário escolheu
    dias_antes = Column(Integer, nullable=True)       # modo DATA: avisa a partir de N dias antes da data_alvo
    ultimo_disparo_em = Column(DateTime, nullable=True)  # modo RECORRENTE: quando disparou da última vez
    criado_em = Column(DateTime, default=datetime.utcnow, nullable=False)
    atualizado_em = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)


# ─── MCP (IA conectada ao sistema: Claude, ChatGPT, Gemini) ─────────────────
class McpToken(Base):
    """Acesso de uma IA pelo MCP em nome de um usuário ADMIN ou SUPER_ADMIN.
    PESSOAL: token criado em "Minha conta" (Antigravity/Gemini CLI), sem validade, até ser revogado.
    OAUTH: conexão feita pelo login do Claude, ChatGPT ou app do Gemini; access de 1 h renovado pelo refresh.
    Guarda só o SHA-256 dos tokens. token_versao: trocar a senha/papel do usuário derruba as conexões."""
    __tablename__ = "mcp_tokens"
    __table_args__ = (CheckConstraint("tipo IN ('PESSOAL', 'OAUTH')", name="ck_mcp_tokens_tipo"),)

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    usuario_id = Column(UUID(as_uuid=True), ForeignKey("usuarios.id", ondelete="CASCADE"), nullable=False, index=True)
    tipo = Column(String(10), nullable=False)
    nome = Column(String(255), nullable=False)  # PESSOAL: nome dado pelo usuário; OAUTH: nome do aplicativo
    token_hash = Column(String(64), nullable=False, unique=True)
    expira_em = Column(DateTime, nullable=True)  # None = sem validade (PESSOAL)
    refresh_hash = Column(String(64), nullable=True, unique=True)
    refresh_expira_em = Column(DateTime, nullable=True)
    client_id = Column(String(512), nullable=True)  # OAUTH: aplicativo que recebeu
    token_versao = Column(Integer, nullable=False)
    criado_em = Column(DateTime, default=datetime.utcnow, nullable=False)
    ultimo_uso = Column(DateTime, nullable=True)
    revogado = Column(Boolean, default=False, nullable=False)


class McpOauthCliente(Base):
    """Aplicativo OAuth (registro dinâmico RFC 7591 ou documento de metadados com URL como client_id)."""
    __tablename__ = "mcp_oauth_clientes"

    client_id = Column(String(512), primary_key=True)
    nome = Column(String(255), nullable=True)
    redirect_uris = Column(JSON, nullable=False)
    secret_hash = Column(String(64), nullable=True)  # None = cliente público (PKCE)
    metadados_url = Column(Boolean, default=False, nullable=False)  # client_id é URL (CIMD)
    criado_em = Column(DateTime, default=datetime.utcnow, nullable=False)
    atualizado_em = Column(DateTime, default=datetime.utcnow, nullable=False)


class McpOauthCodigo(Base):
    """Código de autorização OAuth (uso único, 10 min)."""
    __tablename__ = "mcp_oauth_codigos"

    codigo_hash = Column(String(64), primary_key=True)
    client_id = Column(String(512), nullable=False)
    usuario_id = Column(UUID(as_uuid=True), ForeignKey("usuarios.id", ondelete="CASCADE"), nullable=False)
    redirect_uri = Column(Text, nullable=False)
    code_challenge = Column(String(128), nullable=False)
    expira_em = Column(DateTime, nullable=False)
    usado = Column(Boolean, default=False, nullable=False)
