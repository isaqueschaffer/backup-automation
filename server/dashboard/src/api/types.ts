import type { AgendaBackup, FrequenciaBackup } from "../utils/agenda";

export type TipoEquipamento = "NVR" | "OLT" | "ONU" | "PABX" | "MIKROTIK" | "DIGIFORT" | "DEFENSE" | "HIKCENTRAL" | "CAMERA" | "ANTENA" | "MIXED";

// Status de gravação de uma câmera (NVR.last_recording_status)
export interface CameraRecStatus {
  nome?: string;
  canal?: number;
  online?: boolean;
  status_comunicacao?: string;
  status_gravacao?: string;
  mapa?: string;
  total_dias?: number;
  dias_gravados?: number | null;
  // Dias (AAAA-MM-DD) cuja busca o NVR não respondeu; no mapa aparecem como "?" (agente 1.1.72+)
  dias_nao_verificados?: string[];
  // Digifort: pasta de gravação usada pelo agente para a câmera (null = nenhuma pasta com o nome da câmera)
  pasta_gravacao?: string | null;
}

// Disco reportado pela telemetria do NVR (NVR.last_telemetry_status)
export interface NVRTelemetryDisk {
  device?: string;
  status?: string;
  percent?: number | null;
  total_gb?: number | null;
  free_gb?: number | null;
  power_on_days?: number | null;
  temperature_c?: number | null;
  setores_realocados?: number | null;
  setores_pendentes?: number | null;
  setores_incorrigiveis?: number | null;
  erros_crc?: number | null;
  desligamentos_bruscos?: number | null;
}

export interface NVRTelemetryNet {
  name: string;
  ip?: string | null;
  mac?: string | null;
  status?: string | null;
  speed_mbps?: number | null;
  recv_mbps?: number | null;
  sent_mbps?: number | null;
}

// Telemetria de CPU/RAM/discos/rede do NVR
export interface NVRTelemetry {
  cpu_percent?: number | null;
  ram_percent?: number | null;
  ram_total_gb?: number | null;
  ram_used_gb?: number | null;
  uptime_seconds?: number | null;
  disks?: NVRTelemetryDisk[];
  networks?: NVRTelemetryNet[];
}

export interface EquipamentoConfig {
  pasta_origem?: string;
  fabricante_olt?: string;
  exportar_no_manual?: boolean;
  caminho_csv?: string;
  caminho_log_csv?: string;
  pasta_gravacoes?: string;
  marca?: string;
  modelo?: string;
  porta_api?: number;
  porta_alarme?: number;
  olts?: string;
  telnet_usuario?: string;
  telnet_senha_definida?: boolean;
  telnet_enable_definida?: boolean;
  nomes_db_host?: string;
  nomes_db_usuario?: string;
  nomes_db_nome?: string;
  licenca_inicio?: string;
  licenca_fim?: string;
  nomes_db_senha_definida?: boolean;
  // ANTENA: acesso SSH ao MikroTik (porta), prefixos de fabricante da busca automática e as antenas cadastradas
  porta_ssh?: number;
  prefixos_mac?: string;
  antenas?: AntenaCadastro[];
  // SMB (acesso remoto a pastas do Windows como UNM2000 / Digifort)
  smb_host?: string;
  smb_usuario?: string;
  smb_senha?: string;
  smb_senha_definida?: boolean;
  // SSH do administrador do Windows: usado só para criar o usuário de leitura (trilan_leitura)
  ssh_usuario?: string;
  ssh_senha?: string;
  ssh_senha_definida?: boolean;
  ssh_porta?: number | string;
  // Método de acesso à máquina do cliente (agente do MikroTik): "sftp" (SSH somente leitura, nada é criado no cliente)
  // ou "smb" (cria o usuário trilan_leitura e um share oculto por SSH). Chave privada é segredo (nunca volta ao painel).
  acesso_remoto?: "sftp" | "smb" | string;
  ssh_chave?: string;
  ssh_chave_definida?: boolean;
  ssh_fingerprint?: string;
  // HIKCENTRAL: leitura de alarmes, saúde, backup e licença pela API do web client (a senha nunca volta ao painel)
  ler_api?: boolean;
  api_url?: string;
  api_usuario?: string;
  api_senha?: string;
  api_senha_definida?: boolean;
  // PABX (Issabel): ler ramais, troncos, filas e saúde (padrão ligado) e itens sem notificação ("ramal:1009")
  monitorar?: boolean;
  sem_aviso?: string[];
  [key: string]: unknown;
}

export type SituacaoPabx = "ONLINE" | "OFFLINE" | "SEM_MONITORAMENTO";

export interface PabxLinha {
  nome: string;
  status: SituacaoPabx;
  ip?: string | null;
  ip_ultimo?: boolean;
  latencia_ms?: number | null;
  lento?: boolean;
  offline_desde?: string | null;
  ultimo_online?: string | null;
}

export interface PabxStatusResponse {
  atualizado_em: string | null;
  erro: string | null;
  monitorar: boolean;
  sem_aviso: string[];
  asterisk: { ativo?: boolean; versao?: string | null; ligado_s?: number | null; canais?: number | null; chamadas?: number | null; parado_desde?: string | null };
  ramais: (PabxLinha & { numero: string; aparelho?: string | null })[];
  troncos: (PabxLinha & { peer: string; ramal?: boolean; desativado?: boolean })[];
  registros: { servidor: string; estado: string; ok: boolean; offline_desde?: string | null }[];
  filas: {
    numero: string;
    estrategia?: string;
    esperando: number;
    atendidas: number;
    abandonadas: number;
    nivel_servico?: number;
    tempo_espera_s?: number;
    tempo_conversa_s?: number;
    membros?: { nome: string; ramal: string | null; estado: string | null; pausado: boolean }[];
  }[];
  // relogio_hora e ultimo_backup_no_pabx são o horário local do próprio PABX, sem fuso
  saude: {
    memoria_pct?: number | null;
    servidor_ligado_s?: number | null;
    disco_pct?: number | null;
    disco_tamanho?: string | null;
    relogio_hora?: string | null;
    relogio_fuso?: string | null;
    relogio_diferenca_s?: number | null;
    ultimo_backup_no_pabx?: string | null;
    backups_no_pabx?: number | null;
  };
  avisos: string[];
}

// Leitura do HikCentral como o servidor entrega (problemas já classificados). No link público do dashboard não
// vêm IPs, backup, licença, versão nem textos de erro.
export interface HikCentralAlarmes {
  dias: number;
  total: number;
  sem_confirmar: number;
  sem_confirmar_24h: number;
  limitado: boolean;
  por_nome: { nome: string; total: number; sem_confirmar: number; ultimo_em: string | null }[];
  recentes: { nome: string; tipo: string | null; gravador: string | null; inicio_em: string | null; confirmado: boolean }[];
}

export interface HikCentralDados {
  falha_leitura: boolean;
  gravadores: {
    nome: string;
    ip?: string | null;
    online: boolean;
    hora_ok: boolean | null;
    discos_ok: boolean | null;
    discos_total: number | null;
    discos_anomalos: number[];
    uso_disco: number | null;
    nivel: "critico" | "atencao" | "ok" | "neutro";
  }[];
  cameras: { total: number; offline: number; lista_offline: { nome: string; gravador: string | null }[] } | null;
  entradas_alarme: { total: number; total_excecao: number; com_excecao?: { nome: string; gravador: string | null }[] } | null;
  alarmes: HikCentralAlarmes | null;
  servidor: { cpu: number | null; memoria: number | null; disco: number | null } | null;
  disponibilidade: {
    dias: number;
    cameras: { nome: string; gravador: string | null; segundos_offline: number; quedas: number }[];
    gravacao: { dia: string | null; taxa: number | null }[];
  } | null;
  backup?: {
    frequencia: "diario" | "semanal" | "mensal" | null;
    hora: string | null;
    dia: number | null;
    mantidos: number | null;
    pasta: string | null;
    ultimo_em: string | null;
    falhou: boolean | null;
  } | null;
  licenca?: { canais_usados: number | null; canais_total: number | null; validade: string | null; suporte_ate: string | null } | null;
  erro?: string | null;
  versao?: string | null;
  avisos?: string[];
  problemas: { nivel: "critico" | "atencao" | "ok" | "neutro"; area: "leitura" | "saude" | "alarmes" | "disponibilidade" | "backup"; texto: string }[];
  nivel: "critico" | "atencao" | "ok" | "neutro";
}

export interface HikCentralStatusResponse {
  ler_api: boolean;
  atualizado_em: string | null;
  status: HikCentralDados | null;
}

// Estado do formulário de equipamento (MachineDetail)
export interface EqForm {
  // PABX: monitoramento (padrão ligado) e itens sem aviso, editados na tela "Telefonia"
  monitorar?: boolean;
  sem_aviso?: string[];
  // HIKCENTRAL: leitura pela API do web client
  ler_api?: boolean;
  api_url?: string;
  api_usuario?: string;
  api_senha?: string;
  api_senha_definida?: boolean;
  tipo: TipoEquipamento;
  name: string;
  ip: string;
  username: string;
  password: string;
  pasta_origem: string;
  fabricante_olt: string;
  modelo?: string;
  marca?: string;
  caminho_csv?: string;
  caminho_log_csv?: string;
  pasta_gravacoes?: string;
  porta_api?: number | string;
  porta_alarme?: number | string;
  olts?: string;
  telnet_usuario?: string;
  telnet_senha?: string;
  telnet_enable?: string;
  telnet_senha_definida?: boolean;
  nomes_db_host?: string;
  nomes_db_usuario?: string;
  nomes_db_senha?: string;
  nomes_db_senha_definida?: boolean;
  licenca_inicio?: string;
  licenca_fim?: string;
  // ANTENA
  porta_ssh?: number | string;
  prefixos_mac?: string;
  antenas?: AntenaCadastro[];
  // SMB (acesso remoto a pastas do Windows como UNM2000 / Digifort)
  smb_host?: string;
  smb_usuario?: string;
  smb_senha?: string;
  smb_senha_definida?: boolean;
  // SSH do administrador do Windows: usado só para criar o usuário de leitura (trilan_leitura)
  ssh_usuario?: string;
  ssh_senha?: string;
  ssh_senha_definida?: boolean;
  ssh_porta?: number | string;
  // Método de acesso à máquina do cliente (agente do MikroTik): "sftp" (SSH somente leitura, nada é criado no cliente)
  // ou "smb" (cria o usuário trilan_leitura e um share oculto por SSH). Chave privada é segredo (nunca volta ao painel).
  acesso_remoto?: "sftp" | "smb" | string;
  ssh_chave?: string;
  ssh_chave_definida?: boolean;
  ssh_fingerprint?: string;
  // Planilha das câmeras do Digifort lida no formulário (enviada à Galeria ao salvar)
  planilhaNova?: PlanilhaPendente | null;
  // Digifort já cadastrado: o que a Galeria do equipamento já tem (exigência satisfeita sem nova planilha)
  planilhaSalva?: PlanilhaSalvaInfo | null;
  // Agenda do backup: própria (agenda_propria) ou a da Máquina/Cliente
  agenda_propria?: boolean;
  agenda?: AgendaBackup;
  // Backup completo só quando pedido no painel; o agendado só verifica
  backup_sob_demanda?: boolean;
}

export interface CameraLidaPlanilha {
  nome: string;
  ip: string;
  modelo: string;
  senha: string;
  // Usuário da coluna "Nome de usuário" da planilha (sem ela, "admin")
  usuario?: string;
  situacao: "nova" | "atualiza";
  // Pasta de gravação desta câmera (coluna "Diretório de gravação" do export do Digifort): caminho completo
  // ("D:\17") ou, sem unidade, só o nome da subpasta
  pastaGravacao?: string;
}

// Planilha CSV/XLSX já lida e interpretada, à espera de ser enviada ao equipamento
export interface PlanilhaPendente {
  nomeArquivo: string;
  linhas: string[][];
  linhasBrutas: unknown[][];
  linhaCabecalho: number;
  colunasSenha: number[];
  temOpcaoNomeDescricao: boolean;
  opcaoNome: "descricao" | "nome" | "auto";
  exemploNome?: string;
  exemploDescricao?: string;
  cams: CameraLidaPlanilha[];
  // DVR/NVR da planilha do Defense (não viram câmera; orientam os canais do "Sincronizar da Máquina")
  gravadores?: { nome: string; ip: string }[];
}

export interface PlanilhaSalvaInfo {
  nome_arquivo?: string;
  total_linhas?: number;
  importado_em?: string;
  total_cameras: number;
  // Câmeras da Galeria com o caminho completo da pasta de gravação (vindo da planilha)
  com_pasta_completa?: number;
}

// Câmera sincronizada de um NVR (galeria)
export interface NvrCamera {
  id?: string;
  canal: number;
  nome?: string;
  ip?: string | null;
  username?: string | null;
  modelo?: string | null;
  canal_rtsp?: number | null;
  // Digifort: pasta de gravação (caminho completo da planilha ou só o nome da subpasta)
  pasta_gravacao?: string | null;
  ip_compartilhado?: boolean;
  has_password?: boolean;
  status_comunicacao?: string;
  status_gravacao?: string | null;
  // Com SEM_GRAVACAO (não gravou hoje): true = não gravou em nenhum dos últimos 5 dias
  sem_gravacao_prolongada?: boolean;
  captura_status?: string;
  captura_motivo?: string;
  captura_horario?: string | null;
  night_image_date?: string | null;
  perfect_image_base64?: string | null;
  night_image_base64?: string | null;
  // A Galeria lista sem as fotos e busca a de cada câmera ao selecioná-la (GET .../cameras/{canal}/imagem)
  tem_imagem_referencia?: boolean;
  tem_imagem_noite?: boolean;
  offline_segundos?: number | null;
  offline_aprox?: boolean;
  // Verificação diária das imagens: as imagens saem em GET .../cameras/{canal}/imagem?tipo=verificacao
  perfect_image_hora?: string | null;
  tem_referencia_noite?: boolean;
  referencia_noite_date?: string | null;
  tem_imagem_dia?: boolean;
  day_image_date?: string | null;
  analise_imagem?: AnaliseImagemCamera | null;
  // Gravação da câmera no relatório do agente (Galeria e Gravações); null = o agente ainda não informou a câmera
  gravacao?: {
    canal?: number | null;
    mapa?: string | null;
    total_dias?: number | null;
    dias_gravados?: number | null;
    dias_nao_verificados?: string[] | null;
    // Digifort com pasta configurada: só vem quando o agente informou (null = nenhuma pasta com o nome da câmera)
    pasta_gravacao?: string | null;
  } | null;
}

export type StatusAnaliseImagem = "OK" | "ATENCAO" | "PROBLEMA" | "SEM_REFERENCIA";

export interface AnaliseImagemPeriodo {
  status: StatusAnaliseImagem;
  motivos?: string[];
  semelhanca?: number | null;
  seguidos?: number;
  data_imagem?: string | null;
  analisado_em?: string | null;
}

export interface AnaliseImagemCamera {
  dia?: AnaliseImagemPeriodo;
  noite?: AnaliseImagemPeriodo;
}

export interface PlanilhaVms {
  nome_arquivo: string;
  linha_cabecalho: number;
  total_linhas: number;
  importado_em: string;
  colunas_senha: number[];
  senhas_ocultas: boolean;
  linhas: string[][];
}

export interface AgentLog {
  id: string;
  event_type: string;
  message: string;
  nivel: "INFO" | "WARNING" | "ERROR";
  equipamento: string | null;
  created_at: string | null;
}

export interface AgentVersion {
  id: string;
  version: string;
  url_service: string;
  sha256_service: string;
  url_tray?: string | null;
  sha256_tray?: string | null;
  url_linux?: string | null;     // pacote do agente Linux/Mikrotik (>= 1.1.52)
  sha256_linux?: string | null;
  active: boolean;
}

export interface NVR {
  id: string;
  machine_id?: string;
  tipo: TipoEquipamento;
  name: string;
  ip: string;
  username: string;
  config_extra?: EquipamentoConfig | null;
  last_recording_status?: CameraRecStatus[] | null;
  last_telemetry_status?: NVRTelemetry | null;
  conexao_status?: ConexaoStatus | null;
  // Agenda própria do backup; null = segue a da Máquina/Cliente
  agenda?: AgendaBackup | null;
  ultimo_backup_em?: string | null; // UTC sem fuso
  gravacao_lida_em?: string | null; // data do mapa de gravação (backup ou leitura pelo painel), UTC sem fuso
  // "Backup completo só quando pedido" (equipamentos que fazem backup): o completo fica guardado no servidor
  backup_sob_demanda?: boolean;
  backup_sob_demanda_herdado?: boolean;
  backup_guardado?: BackupGuardadoInfo | null;
  backup_guardado_envio?: { nome?: string; tamanho?: number; iniciado_em?: string } | null;
  // Verificação diária das imagens das câmeras (sujeira, teia, mato, câmera virada)
  analise_imagem_ativa?: boolean;
  active: boolean;
}

export interface BackupGuardadoInfo {
  arquivo: string;
  tamanho: number;
  sha256: string;
  recebido_em: string; // UTC sem fuso
}

// "Testar conexão": etapas executadas pelo agente na máquina
export type EstadoEtapaConexao = "pendente" | "andamento" | "ok" | "erro" | "pulado";
export interface EtapaConexao {
  id: string;
  rotulo: string;
  estado: EstadoEtapaConexao;
  detalhe?: string | null;
}
export interface ConexaoTeste {
  task_id: string | null;
  equipamento_id: string;
  etapas: EtapaConexao[];
  concluido: boolean;
  ok: boolean | null;
  mensagem: string | null;
  segundos: number;
}
// Último teste gravado no equipamento (testado_em: naive em UTC, REGRA-001)
export interface ConexaoStatus {
  ok: boolean;
  mensagem: string | null;
  etapas: EtapaConexao[];
  segundos: number;
  testado_em: string;
}

// Leitura de câmeras e gravações pelo agente, sem backup
export interface LeituraCameras {
  task_id: string | null;
  equipamento_id: string;
  fase: "aguardando" | "lendo_cameras" | "verificando_gravacao" | "concluido";
  lista_recebida: boolean;
  concluido: boolean;
  ok: boolean | null;
  mensagem: string | null;
  segundos: number;
}

// Alias semântico
export type Equipamento = NVR;

// Máquina: computador com o agente instalado (pertence a no máximo 1 Cliente)
export interface Machine {
  id: string;
  name: string;
  // Onde o agente roda: na própria máquina Windows ou no MikroTik (acessa cada equipamento pelo IP)
  agente_tipo?: "WINDOWS" | "MIKROTIK";
  api_key_prefix: string;
  backup_hour: number;
  backup_minute: number;
  // Agenda do backup (a da máquina vinculada vem do Cliente): DIARIA | SEMANAL | MENSAL
  agenda_frequencia?: FrequenciaBackup;
  agenda_dia_semana?: number | null;
  agenda_dia_mes?: number | null;
  email_to: string[];
  email_incluir_saude?: boolean;
  zip_password?: string;
  active: boolean;
  last_seen: string | null;
  last_backup_at: string | null;
  last_backup_status: string | null;
  created_at: string;
  nvr_count: number;
  restart_requested?: boolean;
  backup_requested?: boolean;
  telemetry?: Record<string, any> | null;
  agent_version?: string | null; // informada pelo agente no ping (>= 1.1.49)
  api_key?: string; // only on create/rotate
  // Campos calculados no servidor (fonte única da verdade para status online)
  is_online?: boolean;
  current_server_time?: string;
  queue_order?: number;
  customer_id?: string | null;
  customer_name?: string | null;
  // true quando a máquina tem cliente: o horário vem do cliente
  schedule_from_customer?: boolean;
  // true quando a máquina tem cliente: os e-mails do relatório vêm do cliente
  email_from_customer: boolean;
}

// Inventário de hardware (agente >= 1.1.81), já interpretado pelo servidor (services/hardware.py)
export interface PenteMemoria {
  slot: string | null;
  gb: number | null;
  tipo: string | null;
  formato: string | null;
  velocidade_mhz: number | null;
  velocidade_nominal_mhz: number | null;
  fabricante: string | null;
  modelo: string | null;
}

export interface PlacaVideo {
  nome: string;
  fabricante: string | null;
  memoria_mb: number | null;
  memoria_compartilhada: boolean;
  driver_versao: string | null;
  driver_data: string | null; // AAAA-MM-DD
  resolucao: string | null;
}

export interface InventarioHardware {
  v: number;
  virtual: boolean;
  sistema: { nome: string | null; versao: string | null; arquitetura: string | null; instalado_em: string | null };
  equipamento: { fabricante: string | null; modelo: string | null };
  placa_mae: { fabricante: string | null; modelo: string | null };
  bios: { versao: string | null; data: string | null };
  processador: {
    nome: string | null; geracao: string | null; nucleos: number | null; threads: number | null;
    mhz: number | null; quantidade: number;
  } | null;
  memoria: {
    total_gb: number | null; tipo: string | null; formato: string | null; velocidade_mhz: number | null;
    slots_total: number | null; slots_livres: number | null; maximo_gb: number | null; pentes: PenteMemoria[];
  };
  videos: PlacaVideo[];
}

export interface DiscoInventario {
  modelo: string | null;
  tipo: string | null;
  tamanho_gb: number | null;
  nivel: string | null;
}

export interface FichaHardware extends Partial<Omit<InventarioHardware, "v">> {
  cliente: string | null;
  maquina: string;
  machine_id: string;
  maquina_online: boolean;
  tipo_agente: string | null;
  versao_agente: string | null;
  visto_em: string | null;
  sem_dados: string | null; // por que a máquina ainda não tem inventário
  discos?: DiscoInventario[];
}

export interface NVRResult {
  nome: string;
  status: string;
  tipo?: TipoEquipamento;
  cameras?: CameraRecStatus[];
  telemetria?: NVRTelemetry | null;
  // Por que não ficou OK (agente >= 1.1.69)
  motivo?: string | null;
}

export interface Backup {
  id: string;
  machine_id?: string;
  machine_name: string | null;
  customer_id?: string | null;
  customer_name?: string | null;
  started_at: string | null;
  finished_at: string | null;
  status: string;
  nvr_results: NVRResult[] | null;
  zip_filename: string | null;
  zip_size: number | null;
  email_sent: boolean;
  trigger: string;
  created_at: string | null;
  // Rodada de backup do cliente em que este backup entrou (null = máquina sem cliente)
  run_id?: string | null;
}

export interface PaginatedBackups {
  items: Backup[];
  total: number;
  page: number;
  pages: number;
}

export interface AuditoriaItem {
  id: string;
  created_at: string;
  usuario: string;
  usuario_nome?: string | null;
  message: string;
  equipamento: string | null;
  machine_id: string;
  machine_name: string | null;
  customer_id: string | null;
  customer_name: string | null;
}

export interface UsuarioAuditoriaOpcao {
  usuario: string;
  nome: string;
}

export interface PaginatedAuditoria {
  items: AuditoriaItem[];
  total: number;
  page: number;
  pages: number;
  dias_retencao: number;
}

export interface MaquinaSemBackup {
  machine_id: string;
  machine_name: string;
  customer_id: string | null;
  customer_name: string | null;
  agendado_em: string; // UTC sem fuso
  minutos_de_atraso: number;
  last_backup_at: string | null;
  last_backup_status: string | null;
  online: boolean;
  last_seen: string | null;
  equipamentos?: string[]; // equipamentos atrasados (cada um com a sua agenda)
}

// Pontos de atenção de cada equipamento ativo, por máquina (GET /visao-geral/pontos-atencao; box "uma por linha")
export interface EquipamentoPontos {
  id: string;
  nome: string;
  tipo: string;
  destaque: string | null; // ex.: "14/16 câmeras online"
  ultimo_backup_em: string | null; // UTC sem fuso
  conexao_ok: boolean | null; // último teste de conexão (null = nunca testado)
  problemas: string[];
}

export interface PontosAtencao {
  maquinas: Record<string, { equipamentos: EquipamentoPontos[]; cameras_avulsas: number }>;
  consultado_em: string;
}

// "Hoje" = dia de Brasília (servidor)
export interface Stats {
  machines_total: number;
  machines_active: number;
  machines_online: number;
  customers_total: number;
  backups_today: number;
  backups_ok: number;
  backups_partial: number;
  backups_error: number;
  dia_inicio: string | null;
  sem_backup: MaquinaSemBackup[];
}

export interface Settings {
  smtp_server: string | null;
  smtp_port: string | null;
  smtp_email: string | null;
  retention_days: string | null;
  resend_ativo: boolean; // envio pelo Resend ligado (RESEND_API_KEY no servidor)
  resend_remetente: string | null;
  unm2000_api_usuario?: string | null; // login padrão da API da UNM2000 (desde 21/12/2026)
  unm2000_api_senha_definida?: boolean;
}

// Cliente: a empresa atendida (Cliente → Máquinas → Equipamentos)
export interface Customer {
  id: string;
  name: string;
  description: string | null;
  active: boolean;
  backup_hour: number;
  backup_minute: number;
  // Agenda herdada pelas máquinas (e pelos equipamentos sem agenda própria)
  agenda_frequencia?: FrequenciaBackup;
  agenda_dia_semana?: number | null;
  agenda_dia_mes?: number | null;
  // Destinatários do e-mail único por rodada (relatório de todas as máquinas)
  email_to: string[];
  email_incluir_saude?: boolean;
  backup_sob_demanda?: boolean;
  created_at: string;
  machines_total: number;
  machines_online: number;
  health: "ALL_OK" | "PARTIAL" | "ALL_ERROR" | "NO_DATA";
  last_backup_at: string | null;
  queue_active: boolean;
  queue_current_index?: number | null;
  // true quando o cliente tem senha configurada no ZIP do cliente
  has_zip_password: boolean;
  // Entidade do GLPI ligada ao Cliente (null = sem vínculo)
  glpi_entidade_id?: number | null;
  glpi_entidade_nome?: string | null;
  glpi_auto_ativo?: boolean; // chamado automático de câmera offline no GLPI ligado
  glpi_backup_ativo?: boolean; // registro semanal do backup no GLPI ligado
  machines: Machine[]; // ordenadas por queue_order
}

// Rodada de backup do cliente: agrupa os backups das máquinas e gera 1 e-mail
export type CustomerRunTrigger = "scheduled" | "queue" | "manual_machine";
// "EM_ANDAMENTO" enquanto aberta; ao fechar: OK, PARCIAL ou ERRO
export type CustomerRunStatus = "EM_ANDAMENTO" | "OK" | "PARCIAL" | "ERRO";

export interface CustomerRunMachine {
  machine_id: string;
  machine_name: string;
  backup_id: string | null;
  // status do backup; "NAO_EXECUTOU" se não reportou e a rodada fechou; null se ainda aberta
  status: string | null;
  zip: boolean;
}

export interface CustomerRun {
  id: string;
  trigger: CustomerRunTrigger | string;
  started_at: string;
  deadline_at: string;
  closed_at: string | null;
  status: CustomerRunStatus | string;
  email_sent: boolean;
  machines_expected: number;
  machines_reported: number;
  machines_ok: number;
  has_zip: boolean;
  machines: CustomerRunMachine[];
}

// ── Multi-contas ──────────────────────────────────────────────
export type Papel = "SUPER_ADMIN" | "ADMIN" | "VISUALIZADOR" | "LEITURA";
export type TipoConta = "INTEGRADOR" | "CLIENTE_FINAL";
export type StatusConta = "OK" | "AVISO" | "CRITICO" | "VENCIDA" | "SUSPENSA" | "VITALICIA";

export interface ContaResumo {
  id: string;
  nome: string;
  tipo: TipoConta;
  plano_nome: string | null;
  expira_em: string | null;
  dias_restantes: number | null;
  status: StatusConta;
  bloqueada: boolean;
  plataforma: boolean;
}

export interface Rotulos {
  grupo_singular: string;
  grupo_plural: string;
}

export interface Me {
  usuario: { id: string | null; nome: string; email: string | null; papel: Papel };
  conta: ContaResumo | null;
  somente_leitura: boolean;
  // Pode rodar os testes (captura ao vivo sem salvar, "Testar conexão"): ADMIN e VISUALIZADOR
  pode_testar?: boolean;
  rotulos: Rotulos;
  // Grupos de operação que o super admin bloqueou para a conta (o painel esconde os botões); vazio = tudo liberado
  operacoes_bloqueadas?: GrupoOperacao[];
  // Senha provisória ainda não trocada: só a tela de troca obrigatória abre
  trocar_senha?: boolean;
  // VISUALIZADOR/LEITURA marcado no cadastro: o menu mostra só a Visão Geral e a Minha conta
  so_visao_geral?: boolean;
  // Pode montar a própria Visão Geral ("Personalizar"); servidor antigo não manda = pode
  pode_personalizar?: boolean;
  // Pode criar, alterar e apagar seções (ADMIN com o grupo liberado ou VISUALIZADOR marcado no cadastro)
  pode_editar_secoes?: boolean;
}

// Grupos de operação que o super admin libera ou bloqueia por conta (server/api/services/permissoes.py)
export type GrupoOperacao =
  | "clientes" | "maquinas" | "equipamentos" | "backups" | "agentes"
  | "usuarios" | "notificacoes" | "dashboards" | "glpi" | "alarmes" | "onus" | "mcp" | "relatorios" | "secoes";

export interface GrupoOperacaoInfo { chave: GrupoOperacao; rotulo: string; descricao: string }

export interface Plano {
  id: string;
  nome: string;
  duracao_dias: number;
  ativo: boolean;
  criado_em: string;
}

export interface Renovacao {
  id: string;
  plano_nome: string;
  dias: number;
  expira_em_anterior: string | null;
  expira_em_nova: string;
  feito_por: string | null;
  criado_em: string;
}

export interface Conta extends ContaResumo {
  documento: string | null;
  email_contato: string | null;
  telefone: string | null;
  observacoes: string | null;
  plano_id: string | null;
  ativo: boolean;
  criado_em: string;
  total_clientes: number;
  total_maquinas: number;
  total_usuarios: number;
}

export interface ContaDetalhe extends Conta {
  renovacoes: Renovacao[];
  operacoes_bloqueadas?: GrupoOperacao[];
}

export interface Usuario {
  id: string;
  nome: string;
  email: string;
  papel: Papel;
  ativo: boolean;
  ultimo_login: string | null;
  criado_em: string;
  // Visualizador / Somente leitura: máquinas que vê (vazio = todas as da conta)
  maquinas?: string[];
  // Recebe notificações por e-mail; notif_tipos null = todos os tipos
  notif_email?: boolean;
  notif_tipos?: string[] | null;
  // Ainda não trocou a senha provisória gerada pelo sistema
  senha_provisoria?: boolean;
  // Visualizador / Somente leitura: vê só a Visão Geral e a Minha conta
  so_visao_geral?: boolean;
  // Visualizador / Somente leitura: pode personalizar a própria Visão Geral (ausente = pode)
  pode_personalizar?: boolean;
  // Só Visualizador: pode criar, alterar e apagar as seções
  pode_editar_secoes?: boolean;
}

// Cadastro/alteração de usuário: com senha gerada pelo servidor, ela vem uma vez só (e se saiu por e-mail)
export interface UsuarioComSenha extends Usuario {
  senha_gerada?: string | null;
  email_enviado?: boolean | null;
}


// Status das OLTs de uma UNM2000, enviado pelo agente por SNMP (GET /machines/{id}/equipamentos/{id}/olt-status)
export interface OltOnu {
  indice: string;
  slot: number | null;
  pon: number | null;
  onu?: number;
  tipo?: string | null;
  serial?: string | null;
  nome?: string | null;
  mac?: string | null;
  temperatura_onu?: number;
  sinal_olt_dbm?: number;
  sinal_onu_dbm?: number;
  qualidade?: "BOM" | "ATENCAO" | "RUIM" | null;
  medido_em?: string;
  estado: "ONLINE" | "OFFLINE" | "FALHA" | "SEM_ENERGIA" | "DESCONHECIDO";
}

export interface OltPonResumo {
  slot: number | null;
  pon: number | null;
  total: number;
  online: number;
  offline: number;
  falha: number;
  sem_energia: number;
  sinal_ruim?: number;
  tx_dbm?: number | null;
  temperatura_gbic?: number | null;
}

export interface OltPlaca {
  slot: number | null;
  tipo?: string | null;
  hardware?: string | null;
  software?: string | null;
  status?: string | null;
  portas?: number | null;
  portas_livres?: number | null;
  cpu_percent?: number | null;
  memoria_percent?: number | null;
}

export interface OltStatus {
  nome: string;
  ip: string;
  erro?: string;
  fabricante?: string | null;
  coletado_em?: string;
  duracao_s?: number; // tempo da leitura (agente >= 1.1.82)
  firmware?: string | null;
  hardware?: string | null;
  nomes?: { com_nome: number; sem_nome: number; erro?: string } | null;
  modelo?: string | null;
  controladora?: { slot: number; tipo?: string | null; software?: string | null } | null;
  temperatura?: number | null;
  total_onus_olt?: number | null;
  totais?: { total: number; online: number; offline: number; falha: number; sem_energia: number; sinal_ruim?: number };
  por_pon?: OltPonResumo[];
  placas?: OltPlaca[];
  interfaces_pon?: { nome: string; ativa: boolean }[];
  onus?: OltOnu[];
}

export interface OltStatusResponse {
  atualizado_em: string | null;
  olts: OltStatus[];
  licenca?: { inicio: string | null; fim: string; dias_restantes: number } | null;
}

// ─── Alarmes (DEFENSE) ────────────────────────────────────────────────────
export interface AlarmPartition {
  id?: number | string | null;
  nome: string;
  armada: boolean;
  disparada?: boolean;
}

export interface AlarmCentral {
  id?: number | string | null;
  nome: string;
  modelo?: string | null;
  status?: number | null;
  particoes: AlarmPartition[];
}

export interface CentralIncendio {
  id?: number | string | null;
  nome: string;
  modelo?: string | null;
  status?: number | null;
}

export interface AlarmeStatusResponse {
  atualizado_em: string | null;
  ip?: string | null;
  erro?: string | null;
  alarmes: AlarmCentral[];
  incendio?: CentralIncendio[];
}

// ─── Notificações ───────────────────────────────────────────────────────────
export type TipoNotificacao = "LICENCA_UNM2000" | "BACKUP_FALHOU" | "AGENTE_OFFLINE" | "PERSONALIZADA" | "CAMERA_OFFLINE" | "ALARME" | "ANTENA_OFFLINE" | "ONU_OFFLINE" | "SINAL_OPTICO" | "DISCO_SERVIDOR" | "PABX" | "PABX_RAMAL";
export type ModoNotificacaoPersonalizada = "RECORRENTE" | "DATA";

export interface Notificacao {
  id: string;
  tipo: TipoNotificacao;
  titulo: string;
  mensagem: string;
  machine_id?: string | null;
  nvr_id?: string | null;
  camera_id?: string | null;
  // Canal da câmera na Galeria (CAMERA_OFFLINE): o clique abre a Galeria e Gravações nela
  camera_canal?: number | null;
  definicao_id?: string | null;
  criado_em: string;
  atualizado_em: string;
}

// Opt-in por câmera (CAMERA_OFFLINE): NVR, DIGIFORT e DEFENSE
export interface CameraNotificacao {
  id: string;
  nome: string;
  notificar_offline: boolean;
  status_comunicacao?: string | null;
  offline_segundos?: number | null;
  offline_aprox?: boolean;
}

export interface EquipamentoCamerasNotificacao {
  nvr_id: string;
  nvr_nome: string;
  nvr_tipo: string;
  machine_id: string;
  machine_nome: string;
  cameras: CameraNotificacao[];
}

export interface CentralAlarmeNotificacao {
  central_id: string;
  nome: string;
  conectada: boolean;
  disparada: boolean;
  particoes_total: number;
  particoes_desarmadas: number;
  notificar: boolean;
}

// Opt-in por equipamento OLT: ONU offline (ONU_OFFLINE) e sinal óptico crítico (SINAL_OPTICO)
export interface EquipamentoOltNotificacao {
  nvr_id: string;
  nvr_nome: string;
  machine_id: string;
  machine_nome: string;
  fabricante?: string | null;
  atualizado_em?: string | null;
  erro?: string | null;
  total_onus: number;
  onus_offline: number;
  onus_sem_energia: number;
  onus_fibra: number;
  onus_sinal_critico: number;
  onu_offline: boolean;
  sinal_critico: boolean;
}

export interface EquipamentoAlarmesNotificacao {
  nvr_id: string;
  nvr_nome: string;
  machine_id: string;
  machine_nome: string;
  atualizado_em?: string | null;
  erro?: string | null;
  centrais: CentralAlarmeNotificacao[];
}

export interface NotificacaoPersonalizada {
  id: string;
  titulo: string;
  mensagem: string;
  enviar_email: boolean;
  mostrar_popup: boolean;
  ativo: boolean;
  modo: ModoNotificacaoPersonalizada;
  intervalo_dias?: number | null;
  data_alvo?: string | null;
  dias_antes?: number | null;
  ultimo_disparo_em?: string | null;
  criado_em: string;
  atualizado_em: string;
}

export interface NotificacaoPersonalizadaPayload {
  titulo: string;
  mensagem: string;
  enviar_email: boolean;
  mostrar_popup: boolean;
  ativo: boolean;
  modo: ModoNotificacaoPersonalizada;
  intervalo_dias?: number | null;
  data_alvo?: string | null;
  dias_antes?: number | null;
}

export interface ConfiguracaoNotificacao {
  tipo: TipoNotificacao;
  ativo: boolean;
}

// ── Antenas (equipamento ANTENA): lidas pelo MikroTik por SSH (GET /machines/{id}/equipamentos/{id}/antena-status)
export interface AntenaCadastro {
  nome: string;
  mac: string;
  ip?: string;
  // Marca informada pelo usuário (vale sobre a detectada pelo LLDP/vizinho)
  marca?: string;
  notificar?: boolean;
}

export type SituacaoAntena = "ONLINE" | "OFFLINE" | "SEM_REGISTRO" | "ERRO";

export interface AntenaStatus {
  nome: string;
  mac: string;
  ip?: string;
  ip_ultimo?: boolean;
  mac_visto?: string;
  hostname?: string;
  interface?: string;
  fontes?: string[];
  arp_status?: string;
  ping_ms?: number | null;
  // Marca em uso (a do cadastro ou, sem ela, a detectada) e a que o LLDP/vizinho/DHCP anunciou
  marca?: string;
  marca_detectada?: string;
  status: SituacaoAntena;
  notificar?: boolean;
  erro?: string;
  ultimo_online?: string | null;
  offline_desde?: string | null;
}

export interface AntenaDescoberta {
  mac: string;
  ip?: string;
  hostname?: string;
  interface?: string;
  fontes?: string[];
  motivo?: string;
  marca?: string;
  macs?: string[];
}

export interface AntenaStatusResponse {
  atualizado_em: string | null;
  erro: string | null;
  mikrotik: { identidade?: string; ip?: string; dispositivos?: number };
  antenas: AntenaStatus[];
  descobertas: AntenaDescoberta[];
}
