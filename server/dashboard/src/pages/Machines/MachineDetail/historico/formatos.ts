import type { PontoHistorico, ResumoHistorico } from "../../../../api/historico";
import type { SerieLinha } from "../../../../components/graficos/GraficoLinhas";

export const PASSO_MS: Record<ResumoHistorico["resolucao"], number> = {
  "5MIN": 5 * 60_000,
  HORA: 3600_000,
  DIA: 86400_000,
};

export const ROTULO_RESOLUCAO: Record<ResumoHistorico["resolucao"], string> = {
  "5MIN": "Leituras somadas de 5 em 5 minutos",
  HORA: "Leituras somadas por hora",
  DIA: "Leituras somadas por dia",
};

export const CATEGORIAS: Record<string, string> = {
  AGENTE: "Agente offline",
  SISTEMA: "Sistema Trilan fora do ar",
  DISCO: "Disco do servidor",
  CAMERA: "Câmera offline",
  GRAVACAO: "Câmera sem gravação",
  HD: "HD do gravador",
  EVENTO_DISCO: "Erro de disco (Windows)",
  ENERGIA: "Desligamento inesperado",
  ONU: "ONU fora do ar",
  SINAL: "Sinal óptico crítico",
  ANTENA: "Antena fora do ar",
  CENTRAL: "Central de alarme desconectada",
  PARTICAO: "Partição desarmada",
  DISPARO: "Alarme disparado",
  RAMAL: "Ramal offline",
  TRONCO: "Tronco fora",
  PABX: "Telefonia parada",
  LEITURA: "Falha de leitura",
};

const ESTADOS: Record<string, string> = {
  OFFLINE: "Offline",
  SEM_ENERGIA: "Sem energia",
  FALHA: "Fibra desconectada",
  RUIM: "Sinal crítico",
  SEM_GRAVACAO: "Sem gravação",
  SEM_REGISTRO: "Sem registro no MikroTik",
  DESCONECTADA: "Desconectada",
  DESARMADA: "Desarmada",
  DISPARADA: "Disparada",
  ATENCAO: "Atenção",
  CRITICO: "Crítico",
  ERRO: "Erro",
  SEM_LEITURA: "Sem leitura",
  PARADO: "Parada",
  FORA_DO_AR: "Fora do ar",
  SAUDE_BAIXA: "Saúde baixa",
  SOMENTE_LEITURA: "Somente leitura",
  NAO_FORMATADO: "Não formatado",
  NAO_INICIALIZADO: "Não inicializado",
  SUMIU: "Disco sumiu",
  GRAVE: "Grave",
  AVISO: "Aviso",
  INESPERADO: "Sem desligar o Windows",
};

// Registros do log do Windows: marcam quando aconteceu, não um período fora do normal
export const CATEGORIAS_SEM_DURACAO = ["EVENTO_DISCO", "ENERGIA"];

export const rotuloEstado = (estado: string) => ESTADOS[estado] ?? estado;

export function fmtDuracao(s: number | null | undefined): string {
  if (s === null || s === undefined) return "—";
  if (s < 60) return `${Math.round(s)} s`;
  if (s < 3600) return `${Math.round(s / 60)} min`;
  if (s < 86400) {
    const min = Math.round((s % 3600) / 60);
    return `${Math.floor(s / 3600)} h${min ? ` ${min} min` : ""}`;
  }
  const d = Math.floor(s / 86400);
  const h = Math.floor((s % 86400) / 3600);
  return `${d} d${h ? ` ${h} h` : ""}`;
}

export function fmtTamanho(b: number | null | undefined): string {
  if (!b) return "—";
  const unidades = ["B", "KB", "MB", "GB", "TB"];
  const i = Math.min(unidades.length - 1, Math.floor(Math.log(b) / Math.log(1024)));
  return `${(b / Math.pow(1024, i)).toLocaleString("pt-BR", { maximumFractionDigits: 1 })} ${unidades[i]}`;
}

export const numeroBr = (v: number, casas = 1) => v.toLocaleString("pt-BR", { maximumFractionDigits: casas });

// "AAAA-MM-DD" -> "dd/mm"
export const diaCurto = (dia: string) => `${dia.slice(8, 10)}/${dia.slice(5, 7)}`;

// Uma série do gráfico a partir de uma chave das leituras
export function serieDe(pontos: PontoHistorico[], chave: string, nome: string): SerieLinha {
  return {
    nome,
    pontos: pontos.filter((p) => p.v[chave]).map((p) => {
      const [v, min, max] = p.v[chave];
      return { t: Date.parse(p.em), v, min, max };
    }),
  };
}

// Uma série por chave com o prefixo ("disco:C:" -> "C:"), as de maior valor primeiro
export function seriesPorPrefixo(pontos: PontoHistorico[], prefixo: string): SerieLinha[] {
  const chaves = new Set<string>();
  for (const p of pontos) for (const k of Object.keys(p.v)) if (k.startsWith(prefixo)) chaves.add(k);
  return [...chaves].sort((a, b) => a.localeCompare(b, "pt-BR", { numeric: true }))
    .map((k) => serieDe(pontos, k, k.slice(prefixo.length)));
}
