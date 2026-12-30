import type { HikCentralDados } from "../../api/types";
export type Periodo = "24h" | "7d" | "30d";
export type Largura = number;
export type Altura = number;
// Grade do schema 3: 24 colunas e linhas de 31 px. Cada linha já inclui o espaço entre os
// cartões (o item tem 6 px de respiro em cada lado), então 2 linhas = 1 linha antiga de 50 px + 12 px.
export const COLUNAS_GRADE = 24;
export const ALTURA_LINHA_PX = 31;
// Largura da grade numa tela comum (1500 px com o menu aberto): a altura da linha e o conteúdo dos componentes
// acompanham a largura real da grade em relação a ela
export const LARGURA_GRADE_BASE_PX = 1208;
export const RESPIRO_GRADE_PX = 6;
export const ALTURA_MAX_GRADE = 80;
export type TipoWidget =
  | "resumo"
  | "saude_servidor"
  | "status_backups"
  | "historico_backups"
  | "cameras"
  | "telemetria_equipamentos"
  | "equipamentos"
  | "texto"
  | "status_nvr"
  | "antenas"
  | "status_olt"
  | "alarmes_defense"
  | "status_hikcentral"
  | "status_pabx"
  | "visao_numeros"
  | "visao_sem_backup"
  | "visao_maquinas"
  | "visao_maquina";

export interface WidgetInstancia {
  id: string;
  tipo: string;
  titulo: string | null;
  x: number;
  y: number;
  largura: Largura;
  altura: Altura;
  config: Record<string, unknown>;
  // Só na Visão Geral: Clientes que o componente soma (vazio = todos)
  clientes?: string[];
}

export interface DashboardLayout {
  schema_version: number;
  filtros: { periodo: Periodo };
  widgets: WidgetInstancia[];
  // Só na Visão Geral: máquinas que o usuário tirou da tela
  maquinas_ocultas?: string[];
  // Só na Visão Geral: ordem dos boxes das máquinas fora da edição
  arranjo?: ArranjoMaquinas;
}

export type OrdemMaquinas = "manual" | "gravidade" | "nome" | "cliente" | "ultimo_backup";

export interface ArranjoMaquinas {
  ordem: OrdemMaquinas;
  so_problemas: boolean;
  // abas_cliente = uma aba por Cliente acima da grade
  agrupar?: "nenhum" | "abas_cliente";
}

// Estilo do box de cada máquina (config.estilo do visao_maquina)
export type EstiloBox = "normal" | "compacto" | "linha";

// Tamanho de cada estilo na grade (24 colunas, linhas de 31 px)
export const TAMANHO_BOX: Record<EstiloBox, { largura: number; altura: number }> = {
  normal: { largura: 6, altura: 15 },
  compacto: { largura: 4, altura: 6 },
  linha: { largura: 24, altura: 2 },
};

export interface DadosWidget {
  ok: boolean;
  dados?: unknown;
  erro?: string;
}

export interface DadosDashboard {
  gerado_em: string;
  widgets: Record<string, DadosWidget>;
}

export interface DashboardPublico {
  cliente_nome: string;
  layout: DashboardLayout;
  version: number;
  pode_editar: boolean;
  dados: DadosDashboard;
}

export interface OpcaoMaquina {
  id: string;
  nome: string;
}

export interface OpcaoEquipamento {
  id: string;
  nome: string;
  tipo: string;
  maquina_id: string;
  maquina: string;
  discos?: string[];
}

export interface OpcaoSecao {
  id: string;
  nome: string;
  /** null = seção das máquinas sem Cliente/Setor */
  cliente: string | null;
  total: number;
}

export interface OpcoesDashboard {
  maquinas: OpcaoMaquina[];
  equipamentos: OpcaoEquipamento[];
  clientes?: OpcaoMaquina[];
  // Componente "Seções"; servidor antigo não manda
  secoes?: OpcaoSecao[];
}

// Componente "Seções": grupos de objetos de um Cliente/Setor. O link (só no painel logado) leva aos detalhes do objeto.
export interface LinkObjetoSecao {
  maquina_id: string;
  equipamento_id: string;
  abrir: "galeria" | "onus" | "antenas" | "pabx" | "alarmes";
  canal?: number;
  camera?: string;
  olt?: string;
  busca?: string;
}

export interface ObjetoSecao {
  tipo: string;
  nome: string;
  grupo: string;
  equipamento: string;
  estado: string;
  nivel: NivelStatus;
  detalhe: string | null;
  link?: LinkObjetoSecao;
  /** "sinal" = ONU online com sinal crítico (problema, desenhado em roxo) */
  destaque?: string | null;
}

export interface DadosUmaSecao {
  id: string;
  secao: string;
  /** Só na Visão Geral, que junta vários Clientes/Setores */
  cliente: string | null;
  /** Equipamentos de onde vêm os objetos */
  origens: { equipamento: string; maquina: string }[];
  total: number;
  ok: number;
  atencao: number;
  critico: number;
  sem_dados: number;
  /** Quantos de cada estado, o mais grave primeiro */
  por_estado: { estado: string; nivel: NivelStatus; total: number; destaque?: string | null }[];
  /** Seção só de ONUs: as que não estão online (offline, sem energia, fibra desconectada) */
  fora_do_ar: number | null;
  so_problemas: boolean;
  /** Objetos ok/sem dados que ficaram fora da lista (só problemas) */
  ocultos: number;
  objetos: ObjetoSecao[];
}

export interface DadosSecoes {
  /** Nenhuma seção marcada no componente e nenhuma criada */
  vazia?: boolean;
  /** As marcadas foram apagadas ou saíram deste painel */
  nao_encontrada?: boolean;
  secoes?: DadosUmaSecao[];
}

export interface Compartilhamento {
  ativo: boolean;
  tem_link: boolean;
  expira_em: string | null;
  permite_edicao: boolean;
  criado_em: string | null;
  ultimo_acesso: string | null;
  expirado: boolean;
}

export interface DashboardAdmin {
  id: string;
  customer_id: string;
  cliente_nome: string;
  layout: DashboardLayout;
  version: number;
  atualizado_em: string;
  compartilhamento: Compartilhamento;
}

export interface LinkGerado {
  token: string;
  caminho: string;
  url: string | null;
  compartilhamento: Compartilhamento;
}

export interface TipoWidgetCatalogo {
  tipo: string;
  rotulo: string;
  descricao: string;
  largura_padrao: Largura;
  altura_padrao: Altura;
  config_schema: Record<string, unknown>;
}

export interface DadosResumo {
  maquinas_total: number;
  maquinas_online: number;
  maquinas_offline: number;
  backups_ok: number;
  backups_com_falha: number;
  sem_backup: number;
  equipamentos_total: number;
  cameras_total: number;
  cameras_online: number;
  cameras_offline: number;
  cameras_sem_gravacao: number;
  /** 5+ dias sem gravar; já está dentro de cameras_sem_gravacao */
  cameras_sem_gravacao_prolongada?: number;
  gravadores_com_telemetria: number;
  discos_total: number;
  discos_com_problema: number;
  antenas_total?: number;
  antenas_online?: number;
}

export interface DadosTelemetriaEquipamentos {
  metricas?: string[];
  equipamentos: {
    id: string;
    nome: string;
    tipo: string;
    maquina: string;
    atualizado_em: string | null;
    cpu_percent: number | null;
    ram_percent: number | null;
    uptime_seconds: number | null;
    disks: {
      device?: string;
      status?: string | null;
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
    }[];
    tem_problema: boolean;
  }[];
}

export interface DadosSaudeServidor {
  maquinas: {
    id: string;
    nome: string;
    online: boolean;
    ultimo_contato: string | null;
    segundos_desde_contato: number | null;
    telemetria: Record<string, unknown> | null;
  }[];
}

export interface DadosStatusBackups {
  maquinas: {
    id: string;
    nome: string;
    status: string | null;
    ultimo_backup: string | null;
    equipamentos: {
      nome: string;
      tipo: string;
      status: string | null;
    }[];
  }[];
}

export interface DadosHistorico {
  periodo: Periodo;
  dias: {
    data: string;
    ok: number;
    parcial: number;
    erro: number;
  }[];
  recentes: {
    maquina: string;
    inicio: string | null;
    fim: string | null;
    status: string;
    duracao_s: number | null;
  }[];
}

export interface DadosCameras {
  equipamentos: {
    id: string;
    nome: string;
    tipo: string;
    maquina: string;
    sem_status?: boolean;
    total: number;
    online: number;
    offline: number;
    sem_gravacao: number;
    /** 5+ dias sem gravar; já está dentro de sem_gravacao */
    sem_gravacao_prolongada?: number;
    // Só no painel logado: abrem a Galeria e Gravações (no link público não vêm, e nada é clicável)
    maquina_id?: string;
    galeria_id?: string;
    cameras: {
      nome: string;
      canal?: number | null;
      comunicacao: string;
      gravacao: string | null;
      sem_gravacao_prolongada?: boolean;
      offline_segundos?: number | null;
      offline_aprox?: boolean;
    }[];
  }[];
}

export interface DadosEquipamentos {
  equipamentos: {
    id: string;
    nome: string;
    tipo: string;
    maquina: string;
    status: string | null;
  }[];
}

export interface DadosTexto {
  texto: string;
}

export interface ContagemStatusCameras {
  total: number;
  gravando: number;
  sem_gravacao: number;
  /** 5+ dias sem gravar; já está dentro de sem_gravacao */
  sem_gravacao_prolongada?: number;
  nao_verificado: number;
  offline: number;
}

export interface DadosStatusNvr {
  visual: "por_equipamento" | "agregado";
  total: ContagemStatusCameras;
  equipamentos: ({ id: string; nome: string; tipo: string; maquina: string } & ContagemStatusCameras)[];
}

// Cor de cada item dos status periódicos (ANTENA, OLT, DEFENSE), calculada no servidor
export type NivelStatus = "critico" | "atencao" | "ok" | "neutro";

export interface AtualidadeStatus {
  id: string;
  nome: string;
  maquina: string;
  atualizado_em: string | null;
  segundos_desde_atualizacao: number | null;
  desatualizado: boolean;
  sem_status: boolean;
  nivel: NivelStatus;
}

export interface DadosPabx {
  mostrar_ramais: boolean;
  total: { ramais_total: number; ramais_online: number; troncos_total: number; troncos_online: number };
  // Sem leitura ainda, só vêm os campos de AtualidadeStatus
  equipamentos: (AtualidadeStatus & {
    ramais_total?: number;
    ramais_online?: number;
    troncos_total?: number;
    troncos_online?: number;
    registros_fora?: number;
    telefonia_parada?: boolean;
    falha_leitura?: boolean;
    ramais?: { numero: string; nome: string; online: boolean; fora_segundos: number | null; nivel: NivelStatus }[];
    troncos?: { nome: string; online: boolean; fora_segundos: number | null; nivel: NivelStatus }[];
    filas?: { numero: string; esperando: number; atendidas: number; abandonadas: number }[];
  })[];
}

export interface DadosAntenas {
  mostrar_latencia: boolean;
  total: { total: number; online: number; offline: number; sem_registro: number; erro: number };
  equipamentos: (AtualidadeStatus & {
    falha_leitura: boolean;
    total: number;
    online: number;
    antenas: {
      nome: string;
      marca: string | null;
      status: "ONLINE" | "OFFLINE" | "SEM_REGISTRO" | "ERRO";
      nivel: NivelStatus;
      ping_ms?: number | null;
      fora_segundos: number | null;
      ultimo_online: string | null;
    }[];
  })[];
}

export interface ContagemOnus {
  total: number;
  online: number;
  offline: number;
  falha: number;
  sem_energia: number;
  sinal_ruim: number;
}

export interface QualidadeSinalOnus {
  bom: number;
  atencao: number;
  ruim: number;
  sem_leitura: number;
}

export interface OnuPublica {
  posicao: string;
  slot: number;
  pon: number;
  onu: number;
  nome: string | null;
  estado: "ONLINE" | "OFFLINE" | "FALHA" | "SEM_ENERGIA" | "DESCONHECIDO";
  /** Sinal que chega na ONU; com `sinal_na_olt`, o que a OLT recebe dela (a ONU não informou o seu) */
  sinal_dbm: number | null;
  sinal_na_olt?: boolean;
  qualidade: "bom" | "atencao" | "ruim" | null;
  nivel: NivelStatus;
}

export interface DadosStatusOlt {
  mostrar_graficos?: boolean;
  mostrar_onus_problema?: boolean;
  mostrar_todas_onus?: boolean;
  total: ContagemOnus;
  equipamentos: (AtualidadeStatus & {
    licenca: { fim: string; dias_restantes: number; nivel: NivelStatus } | null;
    olts: {
      nome: string;
      fabricante: string | null;
      modelo: string | null;
      falha_leitura: boolean;
      temperatura: number | null;
      totais: ContagemOnus;
      percentual_fora: number;
      pons: ({ slot: number; pon: number } & ContagemOnus)[];
      pons_com_problema: number;
      qualidade?: QualidadeSinalOnus;
      onus_sinal_na_olt?: number;
      onus?: OnuPublica[];
      onus_total_lista?: number;
      nivel: NivelStatus;
    }[];
  })[];
}

export interface DadosAlarmesDefense {
  mostra_armada: boolean;
  total: { centrais: number; desconectadas: number; disparos: number };
  equipamentos: (AtualidadeStatus & {
    falha_leitura: boolean;
    centrais: {
      nome: string;
      modelo: string | null;
      conectada: boolean;
      disparos: number;
      nivel: NivelStatus;
      particoes: { nome: string; disparada: boolean; armada?: boolean }[];
    }[];
    incendio: { nome: string; modelo: string | null }[];
  })[];
}

// Leitura do HikCentral. Sem leitura (`sem_status`) as chaves dos dados não vêm; no link público não vêm
// backup, licença, versão nem IPs.
export interface DadosHikCentral {
  publico: boolean;
  total: { equipamentos: number; alarmes: number; sem_confirmar: number; cameras: number; cameras_offline: number };
  equipamentos: (AtualidadeStatus & Partial<HikCentralDados>)[];
}
