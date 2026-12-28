import api from "./client";

// Seções de cada Cliente/Setor (ex.: "Bloco A" com ONUs e câmeras), usadas pelo componente "Seções" dos dashboards

export interface Secao {
  id: string;
  nome: string;
  /** Chaves dos objetos ("<id do equipamento>/<chave>"), as mesmas de ObjetoDaSecao.chave */
  objetos: string[];
  ordem: number;
  /** Objetos dela em máquinas que o usuário não vê: continuam na seção ao salvar e impedem de apagar */
  ocultos?: number;
}

export interface EquipamentoDasSecoes {
  id: string;
  nome: string;
  tipo: string;
  maquina: string;
}

export interface ObjetoDaSecao {
  chave: string;
  equipamento_id: string;
  tipo: string;
  nome: string;
  grupo: string;
  estado: string;
  nivel: "critico" | "atencao" | "ok" | "neutro";
  detalhe: string | null;
}

export interface SecoesDoCliente {
  cliente_id: string | null;
  cliente: string | null;
  secoes: Secao[];
  equipamentos: EquipamentoDasSecoes[];
  objetos: ObjetoDaSecao[];
}

export interface ClienteComSecoes {
  /** null = máquinas da conta que estão sem Cliente/Setor */
  cliente_id: string | null;
  nome: string | null;
  secoes: number;
}

export const listarClientesDasSecoes = (): Promise<ClienteComSecoes[]> =>
  api.get("/secoes/clientes").then((r) => r.data);

export const listarSecoes = (clienteId: string | null): Promise<SecoesDoCliente> =>
  api.get("/secoes", { params: clienteId ? { cliente_id: clienteId } : {} }).then((r) => r.data);

export const criarSecao = (clienteId: string | null, nome: string, objetos: string[]): Promise<Secao> =>
  api.post("/secoes", { cliente_id: clienteId, nome, objetos }).then((r) => r.data);

export const salvarSecao = (secaoId: string, nome: string, objetos: string[]): Promise<Secao> =>
  api.put(`/secoes/${secaoId}`, { nome, objetos }).then((r) => r.data);

export const apagarSecao = (secaoId: string): Promise<void> =>
  api.delete(`/secoes/${secaoId}`).then(() => undefined);
