import api from "./client";

// Seções de um equipamento (ex.: "Bloco A" com algumas ONUs), usadas pelo componente "Seção" dos dashboards

export interface SecaoEquipamento {
  id: string;
  nome: string;
  objetos: string[];
  ordem: number;
}

export interface ObjetoDoEquipamento {
  chave: string;
  tipo: string;
  nome: string;
  grupo: string;
  estado: string;
  nivel: "critico" | "atencao" | "ok" | "neutro";
  detalhe: string | null;
}

export interface SecoesDoEquipamento {
  secoes: SecaoEquipamento[];
  objetos: ObjetoDoEquipamento[];
}

const base = (machineId: string, eqId: string) => `/machines/${machineId}/equipamentos/${eqId}/secoes`;

export const listarSecoes = (machineId: string, eqId: string): Promise<SecoesDoEquipamento> =>
  api.get(base(machineId, eqId)).then((r) => r.data);

export const criarSecao = (machineId: string, eqId: string, nome: string, objetos: string[]): Promise<SecaoEquipamento> =>
  api.post(base(machineId, eqId), { nome, objetos }).then((r) => r.data);

export const salvarSecao = (
  machineId: string, eqId: string, secaoId: string, nome: string, objetos: string[],
): Promise<SecaoEquipamento> => api.put(`${base(machineId, eqId)}/${secaoId}`, { nome, objetos }).then((r) => r.data);

export const apagarSecao = (machineId: string, eqId: string, secaoId: string): Promise<void> =>
  api.delete(`${base(machineId, eqId)}/${secaoId}`).then(() => undefined);
