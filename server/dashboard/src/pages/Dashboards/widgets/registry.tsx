import type { ReactNode } from "react";
import type { LucideIcon } from "lucide-react";
import {
  Activity,
  BarChart3,
  Bell,
  Clock,
  FolderTree,
  HardDrive,
  LayoutGrid,
  List,
  MonitorCheck,
  Network,
  Phone,
  PieChart as IconePizza,
  Server,
  ShieldAlert,
  ShieldCheck,
  Type,
  Video,
  Wifi,
} from "lucide-react";
import {
  Altura,
  DadosAlarmesDefense,
  DadosAntenas,
  DadosCameras,
  DadosStatusOlt,
  DadosEquipamentos,
  DadosHikCentral,
  DadosHistorico,
  DadosPabx,
  DadosResumo,
  DadosSaudeServidor,
  DadosSecoes,
  DadosStatusBackups,
  DadosStatusNvr,
  DadosTelemetriaEquipamentos,
  DadosTexto,
  Largura,
  WidgetInstancia,
  ALTURA_LINHA_PX,
  COLUNAS_GRADE,
  LARGURA_GRADE_BASE_PX,
} from "../types";
import type { ConfigEscala } from "../Escala";
import { LARGURA_CARTAO_PX } from "./gradeCartoes";
import NumerosHoje from "../../Overview/blocos/NumerosHoje";
import SemBackup from "../../Overview/blocos/SemBackup";
import ListaMaquinas from "../../Overview/blocos/ListaMaquinas";
import MaquinaBox from "../../Overview/blocos/MaquinaBox";
import NotificacoesAbertas from "../../Overview/blocos/NotificacoesAbertas";
import ResumoWidget from "./ResumoWidget";
import SaudeServidorWidget from "./SaudeServidorWidget";
import StatusBackupsWidget from "./StatusBackupsWidget";
import HistoricoBackupsWidget from "./HistoricoBackupsWidget";
import CamerasWidget from "./CamerasWidget";
import TelemetriaEquipamentosWidget from "./TelemetriaEquipamentosWidget";
import EquipamentosWidget from "./EquipamentosWidget";
import TextoWidget from "./TextoWidget";
import StatusNvrWidget from "./StatusNvrWidget";
import AntenasWidget from "./AntenasWidget";
import StatusOltWidget from "./StatusOltWidget";
import AlarmesDefenseWidget from "./AlarmesDefenseWidget";
import HikCentralWidget from "./HikCentralWidget";
import PabxWidget from "./PabxWidget";
import SecaoWidget from "./SecaoWidget";

export type CampoWidget =
  | { chave: string; tipo: "maquinas"; rotulo: string }
  | { chave: string; tipo: "equipamentos"; rotulo: string; tipos?: string[] }
  | { chave: string; tipo: "tipos"; rotulo: string }
  | { chave: string; tipo: "periodo"; rotulo: string }
  | { chave: string; tipo: "opcao"; rotulo: string; opcoes: { valor: string; rotulo: string }[] }
  | { chave: string; tipo: "booleano"; rotulo: string }
  | { chave: string; tipo: "texto"; rotulo: string; max: number }
  | { chave: string; tipo: "telemetria"; rotulo: string }
  | { chave: string; tipo: "secoes"; rotulo: string };

function ehAuto(def: DefinicaoWidget, config: Record<string, unknown>): boolean {
  const a = def.alturaAutomatica;
  return typeof a === "function" ? a(config) : !!a;
}

// O componente tem a altura medida do conteúdo (e não a guardada no layout)?
export function alturaAutomaticaDe(w: { tipo: string; config?: Record<string, unknown> }): boolean {
  const def = definicaoDe(w.tipo);
  return !!def && ehAuto(def, w.config || {});
}

// Como o conteúdo de um componente escala e em que tamanho ele aparece em 100%
export function escalaDe(def: DefinicaoWidget, config: Record<string, unknown>): ConfigEscala {
  const largura = (def.larguraPadrao / COLUNAS_GRADE) * LARGURA_GRADE_BASE_PX;
  const altura = def.alturaPadrao * ALTURA_LINHA_PX;
  const fluida =
    def.tipo === "historico_backups" || (def.tipo === "status_nvr" && config.visual === "agregado");
  const modo = ehAuto(def, config) ? "auto" : def.larguraCartao ? "ajustar" : fluida ? "fluida" : "caixa";
  return {
    // descontados o respiro da grade e, nos componentes com moldura, o cartão e o cabeçalho
    base: def.cartaoProprio
      ? { largura: largura - 14, altura: altura - 14 }
      : { largura: largura - 42, altura: altura - 62 },
    modo,
    larguraCartao: def.larguraCartao,
  };
}

export const LARGURAS: { valor: Largura; rotulo: string }[] = [
  { valor: 6, rotulo: "¼" },
  { valor: 8, rotulo: "⅓" },
  { valor: 12, rotulo: "½" },
  { valor: 16, rotulo: "⅔" },
  { valor: 24, rotulo: "Total" },
];

export interface DefinicaoWidget {
  tipo: string;
  rotulo: string;
  descricao: string;
  icone: LucideIcon;
  larguraPadrao: Largura;
  alturaPadrao: Altura;
  larguraMin: number;
  alturaMin: number;
  // Conteúdo que preenche a altura da caixa (gráficos): não é ajustado ao conteúdo
  alturaFluida?: boolean;
  // Cartões que se rearranjam em colunas e crescem/encolhem pela largura e pela altura da caixa:
  // largura mínima de um cartão em 100%
  larguraCartao?: number;
  // Blocos próprios da Visão Geral: não aparecem no Dashboard por Cliente
  soVisaoGeral?: boolean;
  // Busca os próprios dados na tela (não espera os do dashboard)
  semDados?: boolean;
  // Fora da edição aparece sem a moldura de cartão e o cabeçalho
  semMoldura?: boolean;
  // A altura acompanha o conteúdo (conteúdo vazio = não ocupa espaço); a função decide pela config do componente
  alturaAutomatica?: boolean | ((config: Record<string, unknown>) => boolean);
  // O conteúdo já é um cartão: sem a moldura do dashboard, inclusive na edição (as ações vão dentro dele)
  cartaoProprio?: boolean;
  // Não aparece em "Adicionar componente"
  foraDoCatalogo?: boolean;
  configPadrao: Record<string, unknown>;
  campos: CampoWidget[];
  renderizar: (dados: unknown, widget: WidgetInstancia, acoes?: ReactNode) => ReactNode;
}

const BLOCO_DA_VISAO_GERAL = {
  soVisaoGeral: true,
  semDados: true,
  semMoldura: true,
  alturaAutomatica: true,
  larguraPadrao: 24,
  larguraMin: 6,
  alturaMin: 1,
  campos: [] as CampoWidget[],
};

export const DEFINICOES: Record<string, DefinicaoWidget> = {
  visao_numeros: {
    ...BLOCO_DA_VISAO_GERAL,
    tipo: "visao_numeros",
    rotulo: "Números de hoje",
    descricao: "Clientes, máquinas online e backups de hoje",
    icone: BarChart3,
    alturaPadrao: 5,
    configPadrao: {},
    renderizar: () => <NumerosHoje />,
  },
  visao_sem_backup: {
    ...BLOCO_DA_VISAO_GERAL,
    tipo: "visao_sem_backup",
    rotulo: "Sem backup",
    descricao: "Máquinas sem o backup do último horário agendado",
    icone: Clock,
    alturaPadrao: 8,
    configPadrao: {},
    renderizar: (_dados, widget) => <SemBackup widget={widget} />,
  },
  visao_maquinas: {
    ...BLOCO_DA_VISAO_GERAL,
    tipo: "visao_maquinas",
    rotulo: "Lista de máquinas",
    descricao: "Todas as máquinas em tabela, com os problemas primeiro",
    icone: List,
    alturaPadrao: 12,
    configPadrao: {},
    renderizar: (_dados, widget) => <ListaMaquinas widget={widget} />,
  },
  visao_notificacoes: {
    ...BLOCO_DA_VISAO_GERAL,
    tipo: "visao_notificacoes",
    rotulo: "Notificações abertas",
    descricao: "Alertas ainda não resolvidos, os mais recentes primeiro",
    icone: Bell,
    alturaPadrao: 8,
    configPadrao: {},
    renderizar: (_dados, widget) => <NotificacoesAbertas widget={widget} />,
  },
  visao_maquina: {
    tipo: "visao_maquina",
    rotulo: "Máquina",
    descricao: "O box de uma máquina, com a saúde dela",
    icone: Server,
    soVisaoGeral: true,
    semDados: true,
    cartaoProprio: true,
    foraDoCatalogo: true,
    larguraPadrao: 6,
    alturaPadrao: 15,
    // Os boxes "compacto" (4 × 6) e "linha" (24 × 2) dos modelos prontos são menores que o normal
    larguraMin: 4,
    alturaMin: 2,
    // "Uma por linha" acompanha o conteúdo: cresce ao expandir os equipamentos e quando a faixa quebra em duas
    alturaAutomatica: (config) => config.estilo === "linha",
    configPadrao: {},
    campos: [],
    renderizar: (_dados, widget, acoes) => <MaquinaBox widget={widget} acoes={acoes} />,
  },
  resumo: {
    tipo: "resumo",
    rotulo: "Resumo",
    descricao: "Visão geral de máquinas, backups e câmeras do cliente",
    icone: LayoutGrid,
    larguraPadrao: 24,
    alturaPadrao: 6,
    larguraMin: 4,
    alturaMin: 3,
    configPadrao: {},
    campos: [],
    renderizar: (dados, widget) => {
      // Cast tipado para os dados do resumo
      const d = (dados || {}) as DadosResumo;
      return <ResumoWidget dados={d} widget={widget} />;
    },
  },
  saude_servidor: {
    tipo: "saude_servidor",
    rotulo: "Saúde do servidor",
    descricao: "Medidores de CPU, RAM, disco, rede e GPU das máquinas",
    icone: Activity,
    larguraPadrao: 24,
    alturaPadrao: 18,
    larguraMin: 4,
    alturaMin: 6,
    larguraCartao: LARGURA_CARTAO_PX,
    configPadrao: { maquinas: [] },
    campos: [{ chave: "maquinas", tipo: "maquinas", rotulo: "Máquinas exibidas" }],
    renderizar: (dados, widget) => {
      // Cast tipado para os dados de telemetria
      const d = (dados || { maquinas: [] }) as DadosSaudeServidor;
      return <SaudeServidorWidget dados={d} widget={widget} />;
    },
  },
  status_backups: {
    tipo: "status_backups",
    rotulo: "Status dos backups",
    descricao: "Último status de backup por máquina e por equipamento",
    icone: ShieldCheck,
    larguraPadrao: 12,
    alturaPadrao: 12,
    larguraMin: 3,
    alturaMin: 5,
    configPadrao: { maquinas: [] },
    campos: [{ chave: "maquinas", tipo: "maquinas", rotulo: "Máquinas exibidas" }],
    renderizar: (dados, widget) => {
      // Cast tipado para status recente de backups
      const d = (dados || { maquinas: [] }) as DadosStatusBackups;
      return <StatusBackupsWidget dados={d} widget={widget} />;
    },
  },
  historico_backups: {
    tipo: "historico_backups",
    rotulo: "Histórico de backups",
    descricao: "Histórico de execuções com taxa de sucesso e duração",
    icone: BarChart3,
    larguraPadrao: 12,
    alturaPadrao: 12,
    larguraMin: 4,
    alturaMin: 6,
    alturaFluida: true,
    configPadrao: { maquinas: [], periodo: null, visual: "grafico" },
    campos: [
      { chave: "maquinas", tipo: "maquinas", rotulo: "Máquinas exibidas" },
      { chave: "periodo", tipo: "periodo", rotulo: "Período" },
      {
        chave: "visual",
        tipo: "opcao",
        rotulo: "Visual",
        opcoes: [
          { valor: "grafico", rotulo: "Gráfico" },
          { valor: "tabela", rotulo: "Tabela" },
        ],
      },
    ],
    renderizar: (dados, widget) => {
      // Cast tipado para dados históricos
      const d = (dados || { periodo: "7d", dias: [], recentes: [] }) as DadosHistorico;
      return <HistoricoBackupsWidget dados={d} widget={widget} />;
    },
  },
  cameras: {
    tipo: "cameras",
    rotulo: "Câmeras e gravação",
    descricao: "Status de comunicação e gravação das câmeras",
    icone: Video,
    larguraPadrao: 12,
    alturaPadrao: 12,
    larguraMin: 3,
    alturaMin: 6,
    larguraCartao: LARGURA_CARTAO_PX,
    configPadrao: { equipamentos: [], apenas_problemas: false },
    campos: [
      { chave: "equipamentos", tipo: "equipamentos", rotulo: "Gravadores e câmeras exibidos", tipos: ["NVR", "DIGIFORT", "DEFENSE", "MIXED", "CAMERA"] },
      { chave: "apenas_problemas", tipo: "booleano", rotulo: "Mostrar apenas câmeras com problema" },
    ],
    renderizar: (dados, widget) => {
      // Cast tipado para monitoramento de câmeras
      const d = (dados || { equipamentos: [] }) as DadosCameras;
      return <CamerasWidget dados={d} widget={widget} />;
    },
  },
  telemetria_equipamentos: {
    tipo: "telemetria_equipamentos",
    rotulo: "Gravadores (CPU, RAM e discos)",
    descricao:
      "Telemetria dos gravadores (NVR/DVR) personalizável: escolha CPU, memória, tempo ligado e, por disco, uso, temperatura, saúde, capacidade e idade",
    icone: HardDrive,
    larguraPadrao: 12,
    alturaPadrao: 12,
    larguraMin: 4,
    alturaMin: 7,
    configPadrao: { equipamentos: [], apenas_problemas: false, metricas: [], discos: {} },
    campos: [
      { chave: "equipamentos", tipo: "equipamentos", rotulo: "Gravadores exibidos", tipos: ["NVR"] },
      { chave: "metricas", tipo: "telemetria", rotulo: "O que exibir" },
      { chave: "apenas_problemas", tipo: "booleano", rotulo: "Mostrar apenas gravadores com problema" },
    ],
    renderizar: (dados, widget) => {
      // Cast tipado para telemetria dos gravadores
      const d = (dados || { metricas: [], equipamentos: [] }) as DadosTelemetriaEquipamentos;
      return <TelemetriaEquipamentosWidget dados={d} widget={widget} />;
    },
  },
  equipamentos: {
    tipo: "equipamentos",
    rotulo: "Equipamentos",
    descricao: "Lista de equipamentos cadastrados por tipo",
    icone: Server,
    larguraPadrao: 12,
    alturaPadrao: 12,
    larguraMin: 3,
    alturaMin: 5,
    configPadrao: { tipos: [], maquinas: [] },
    campos: [
      { chave: "tipos", tipo: "tipos", rotulo: "Tipos de equipamento" },
      { chave: "maquinas", tipo: "maquinas", rotulo: "Máquinas exibidas" },
    ],
    renderizar: (dados, widget) => {
      // Cast tipado para lista de equipamentos
      const d = (dados || { equipamentos: [] }) as DadosEquipamentos;
      return <EquipamentosWidget dados={d} widget={widget} />;
    },
  },
  texto: {
    tipo: "texto",
    rotulo: "Texto",
    descricao: "Bloco de texto livre ou aviso institucional",
    icone: Type,
    larguraPadrao: 8,
    alturaPadrao: 6,
    larguraMin: 2,
    alturaMin: 2,
    configPadrao: { texto: "" },
    campos: [
      { chave: "texto", tipo: "texto", rotulo: "Texto", max: 1000 },
    ],
    renderizar: (dados, widget) => {
      // Cast tipado para texto institucional
      const d = (dados || { texto: "" }) as DadosTexto;
      return <TextoWidget dados={d} widget={widget} />;
    },
  },
  status_nvr: {
    tipo: "status_nvr",
    rotulo: "Status dos NVRs (pizza)",
    descricao: "Gráfico de pizza com a situação das câmeras de cada NVR: gravando, sem gravação hoje, sem gravação há 5+ dias, offline e não verificado",
    icone: IconePizza,
    larguraPadrao: 12,
    alturaPadrao: 16,
    larguraMin: 3,
    alturaMin: 7,
    configPadrao: { equipamentos: [], visual: "por_equipamento" },
    campos: [
      {
        chave: "equipamentos",
        tipo: "equipamentos",
        rotulo: "NVRs exibidos",
        tipos: ["NVR", "DIGIFORT", "DEFENSE"],
      },
      {
        chave: "visual",
        tipo: "opcao",
        rotulo: "Visual",
        opcoes: [
          { valor: "por_equipamento", rotulo: "Uma pizza por NVR" },
          { valor: "agregado", rotulo: "Uma pizza com todos" },
        ],
      },
    ],
    renderizar: (dados, widget) => {
      // Cast tipado para status dos NVRs
      const d = (dados || {
        visual: "por_equipamento",
        total: { total: 0, gravando: 0, sem_gravacao: 0, nao_verificado: 0, offline: 0 },
        equipamentos: [],
      }) as DadosStatusNvr;
      return <StatusNvrWidget dados={d} widget={widget} />;
    },
  },
  antenas: {
    tipo: "antenas",
    rotulo: "Antenas Wi-Fi",
    descricao: "Antenas online e fora do ar (com há quanto tempo), problemas primeiro",
    icone: Wifi,
    larguraPadrao: 12,
    alturaPadrao: 12,
    larguraMin: 3,
    alturaMin: 3,
    configPadrao: { equipamentos: [], mostrar_latencia: true },
    campos: [
      { chave: "equipamentos", tipo: "equipamentos", rotulo: "Equipamentos de antenas exibidos", tipos: ["ANTENA"] },
      { chave: "mostrar_latencia", tipo: "booleano", rotulo: "Mostrar a latência (ping) das antenas online" },
    ],
    renderizar: (dados, widget) => {
      const d = (dados || { mostrar_latencia: true, total: { total: 0, online: 0, offline: 0, sem_registro: 0, erro: 0 }, equipamentos: [] }) as DadosAntenas;
      return <AntenasWidget dados={d} widget={widget} />;
    },
  },
  secao: {
    tipo: "secao",
    rotulo: "Seções",
    descricao: "As seções criadas na tela Seções (ex.: as ONUs e câmeras do Bloco A): contagem e lista dos objetos, cada um com o estado",
    icone: FolderTree,
    larguraPadrao: 8,
    alturaPadrao: 12,
    larguraMin: 3,
    alturaMin: 3,
    configPadrao: { secoes: [], mostrar: "problemas" },
    campos: [
      { chave: "secoes", tipo: "secoes", rotulo: "Seções exibidas" },
      {
        chave: "mostrar", tipo: "opcao", rotulo: "Lista",
        opcoes: [
          { valor: "problemas", rotulo: "Só com problema ou em atenção" },
          { valor: "todos", rotulo: "Todos os objetos" },
        ],
      },
    ],
    renderizar: (dados, widget) => <SecaoWidget dados={(dados || { vazia: true }) as DadosSecoes} widget={widget} />,
  },
  status_olt: {
    tipo: "status_olt",
    rotulo: "OLTs e ONUs",
    descricao: "ONUs online e fora do ar, qualidade do sinal medido na ONU, lista de ONUs com nome e sinal, PONs com problema e licença da UNM2000",
    icone: Network,
    larguraPadrao: 12,
    alturaPadrao: 14,
    larguraMin: 3,
    alturaMin: 3,
    configPadrao: {
      equipamentos: [],
      mostrar_pons: true,
      mostrar_licenca: true,
      mostrar_graficos: true,
      mostrar_onus_problema: true,
      mostrar_todas_onus: true,
    },
    campos: [
      { chave: "equipamentos", tipo: "equipamentos", rotulo: "OLTs exibidas", tipos: ["OLT"] },
      { chave: "mostrar_graficos", tipo: "booleano", rotulo: "Mostrar os gráficos de situação e de qualidade do sinal" },
      { chave: "mostrar_onus_problema", tipo: "booleano", rotulo: "Mostrar as ONUs com problema (offline ou sinal fraco)" },
      { chave: "mostrar_todas_onus", tipo: "booleano", rotulo: "Mostrar a lista de todas as ONUs com nome e sinal (aparece também no link público)" },
      { chave: "mostrar_pons", tipo: "booleano", rotulo: "Mostrar as PONs com problema" },
      { chave: "mostrar_licenca", tipo: "booleano", rotulo: "Mostrar a licença da UNM2000" },
    ],
    renderizar: (dados, widget) => {
      const d = (dados || {
        total: { total: 0, online: 0, offline: 0, falha: 0, sem_energia: 0, sinal_ruim: 0 },
        equipamentos: [],
      }) as DadosStatusOlt;
      return <StatusOltWidget dados={d} widget={widget} />;
    },
  },
  alarmes_defense: {
    tipo: "alarmes_defense",
    rotulo: "Centrais de alarme",
    descricao: "Disparos, centrais desconectadas e partições das centrais de alarme do Defense",
    icone: ShieldAlert,
    larguraPadrao: 12,
    alturaPadrao: 12,
    larguraMin: 3,
    alturaMin: 3,
    configPadrao: { equipamentos: [], mostrar_particoes: true, mostrar_incendio: true },
    campos: [
      { chave: "equipamentos", tipo: "equipamentos", rotulo: "Equipamentos Defense exibidos", tipos: ["DEFENSE"] },
      { chave: "mostrar_particoes", tipo: "booleano", rotulo: "Mostrar as partições (armada/desarmada só aparece no painel, não no link público)" },
      { chave: "mostrar_incendio", tipo: "booleano", rotulo: "Mostrar as centrais de incêndio" },
    ],
    renderizar: (dados, widget) => {
      const d = (dados || { mostra_armada: false, total: { centrais: 0, desconectadas: 0, disparos: 0 }, equipamentos: [] }) as DadosAlarmesDefense;
      return <AlarmesDefenseWidget dados={d} widget={widget} />;
    },
  },
  status_hikcentral: {
    tipo: "status_hikcentral",
    rotulo: "HikCentral",
    descricao: "Alarmes, gravadores, câmeras, disponibilidade e backup lidos do HikCentral",
    icone: MonitorCheck,
    larguraPadrao: 12,
    alturaPadrao: 16,
    larguraMin: 3,
    alturaMin: 3,
    configPadrao: {
      equipamentos: [],
      mostrar_alarmes: true,
      mostrar_saude: true,
      mostrar_disponibilidade: true,
      mostrar_backup_licenca: true,
    },
    campos: [
      { chave: "equipamentos", tipo: "equipamentos", rotulo: "Servidores HikCentral exibidos", tipos: ["HIKCENTRAL"] },
      { chave: "mostrar_alarmes", tipo: "booleano", rotulo: "Mostrar os alarmes (nome, horário e se foram confirmados)" },
      { chave: "mostrar_saude", tipo: "booleano", rotulo: "Mostrar a saúde (gravadores, câmeras offline, servidor e entradas de alarme)" },
      { chave: "mostrar_disponibilidade", tipo: "booleano", rotulo: "Mostrar a disponibilidade das câmeras e a integridade da gravação" },
      { chave: "mostrar_backup_licenca", tipo: "booleano", rotulo: "Mostrar o backup e a licença do HikCentral (só no painel, nunca no link público)" },
    ],
    renderizar: (dados, widget) => {
      const d = (dados || {
        publico: false,
        total: { equipamentos: 0, alarmes: 0, sem_confirmar: 0, cameras: 0, cameras_offline: 0 },
        equipamentos: [],
      }) as DadosHikCentral;
      return <HikCentralWidget dados={d} widget={widget} />;
    },
  },
  status_pabx: {
    tipo: "status_pabx",
    rotulo: "PABX (telefonia)",
    descricao: "Ramais online/offline, troncos (linhas) e filas de atendimento, problemas primeiro",
    icone: Phone,
    larguraPadrao: 12,
    alturaPadrao: 14,
    larguraMin: 3,
    alturaMin: 3,
    configPadrao: { equipamentos: [], mostrar_ramais: true, mostrar_filas: true },
    campos: [
      { chave: "equipamentos", tipo: "equipamentos", rotulo: "PABX exibidos", tipos: ["PABX"] },
      { chave: "mostrar_ramais", tipo: "booleano", rotulo: "Mostrar a lista de ramais (número e nome)" },
      { chave: "mostrar_filas", tipo: "booleano", rotulo: "Mostrar as filas de atendimento" },
    ],
    renderizar: (dados, widget) => {
      const d = (dados || {
        mostrar_ramais: true,
        total: { ramais_total: 0, ramais_online: 0, troncos_total: 0, troncos_online: 0 },
        equipamentos: [],
      }) as DadosPabx;
      return <PabxWidget dados={d} widget={widget} />;
    },
  },
};

export const definicaoDe = (tipo: string): DefinicaoWidget | undefined =>
  DEFINICOES[tipo];
