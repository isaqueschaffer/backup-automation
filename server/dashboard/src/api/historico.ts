import api from "./client";

// Histórico de cada máquina (GET /machines/{id}/historico...). As datas vêm em UTC com "Z"; os dias são de Brasília.

export interface PeriodoHistorico {
  periodo: "24h" | "7d" | "30d" | "90d" | "1a";
  de?: string; // AAAA-MM-DD: quando preenchidas, valem no lugar de `periodo`
  ate?: string;
}

// {chave: [média, mínimo, máximo]}
export interface PontoHistorico {
  em: string;
  v: Record<string, [number, number, number]>;
}

export interface Disponibilidade {
  percentual: number | null;
  contado_desde: string | null;
  offline_s: number;
  total_s: number;
  sistema_fora_s: number;
  quedas: { inicio: string; fim: string | null; em_aberto: boolean; duracao_s: number }[];
  sistema_fora: { inicio: string; fim: string }[];
  por_dia: { dia: string; percentual: number | null; offline_s: number }[];
}

export interface BackupHistorico {
  id: string;
  em: string;
  status: string;
  disparo: string | null;
  duracao_s: number | null;
  tamanho: number | null;
  equipamentos: number;
  falhas: { nome: string; status: string; motivo: string | null }[];
}

export interface BackupsHistorico {
  totais: {
    total: number; ok: number; parcial: number; erro: number; tamanho: number;
    percentual_ok: number | null; duracao_media_s: number | null;
  };
  por_dia: { dia: string; ok: number; parcial: number; erro: number }[];
  lista: BackupHistorico[];
  por_equipamento: {
    nome: string; tipo: string | null; total: number; ok: number; parcial: number; erro: number;
    percentual_ok: number | null;
  }[];
}

export interface EquipamentoComHistorico {
  id: string;
  nome: string;
  tipo: string | null;
  removido: boolean;
  categorias: string[];
  ocorrencias: number;
  em_aberto: number;
}

export interface ResumoHistorico {
  machine_id: string;
  maquina: string;
  periodo: string;
  inicio: string;
  fim: string;
  resolucao: "5MIN" | "HORA" | "DIA";
  gravando_desde: string | null;
  disponibilidade: Disponibilidade;
  servidor: PontoHistorico[];
  backups: BackupsHistorico;
  equipamentos: EquipamentoComHistorico[];
}

export interface Ocorrencia {
  id: string;
  categoria: string;
  equipamento_id: string | null;
  equipamento: string | null;
  item: string;
  nome: string | null;
  estado: string;
  detalhe: string | null;
  inicio: string;
  fim: string | null;
  em_aberto: boolean;
  duracao_s: number;
}

export interface Ocorrencias {
  total: number;
  itens: Ocorrencia[];
}

export interface OnuHistorico {
  chave: string;
  olt: string;
  nome: string;
  sinal_medio: number | null;
  sinal_pior: number | null;
  sinal_melhor: number | null;
  quedas: number;
  tempo_fora_s: number;
  fora_agora: boolean;
}

export interface HistoricoEquipamento {
  equipamento_id: string;
  nome: string | null;
  tipo: string | null;
  series: { categoria: string; rotulo: string | null; pontos: PontoHistorico[] }[];
  ocorrencias: Ocorrencias;
  piores: { categoria: string; item: string; nome: string | null; vezes: number; tempo_s: number; em_aberto: boolean }[];
  onus: OnuHistorico[];
}

export interface HistoricoOnu {
  chave: string;
  nome: string | null;
  pontos: PontoHistorico[];
  ocorrencias: Ocorrencia[];
}

const params = (p: PeriodoHistorico) => (p.de ? { de: p.de, ate: p.ate || p.de } : { periodo: p.periodo });
const base = (machineId: string) => `/machines/${machineId}/historico`;

export const fetchHistorico = (machineId: string, p: PeriodoHistorico): Promise<ResumoHistorico> =>
  api.get(base(machineId), { params: params(p) }).then((r) => r.data);

export const fetchOcorrencias = (
  machineId: string, p: PeriodoHistorico, categoria: string, limite: number,
): Promise<Ocorrencias> =>
  api.get(`${base(machineId)}/ocorrencias`, { params: { ...params(p), categoria: categoria || undefined, limite } })
    .then((r) => r.data);

export const fetchHistoricoEquipamento = (
  machineId: string, equipamentoId: string, p: PeriodoHistorico,
): Promise<HistoricoEquipamento> =>
  api.get(`${base(machineId)}/equipamentos/${equipamentoId}`, { params: params(p) }).then((r) => r.data);

export const fetchHistoricoOnu = (
  machineId: string, equipamentoId: string, chave: string, p: PeriodoHistorico,
): Promise<HistoricoOnu> =>
  api.get(`${base(machineId)}/equipamentos/${equipamentoId}/onu`, { params: { ...params(p), chave } })
    .then((r) => r.data);
