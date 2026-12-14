import api from "./client";

// Integração com o GLPI (helpdesk da Trilan). Só a equipe da plataforma usa: para as outras contas o servidor
// responde 403 e o painel esconde tudo. As datas vêm em UTC sem fuso (formatar com fmtDate).

export interface GlpiStatus {
  configurado: boolean;
  url: string | null;
}

export interface GlpiEntidade {
  id: number;
  nome: string;
  nome_completo: string;
}

export interface GlpiCategoria {
  id: number;
  nome: string;
}

export interface GlpiChamado {
  id: number;
  titulo: string;
  status_id: number | null;
  status: string;
  aberto: boolean;
  prioridade: number | null;
  categoria: string | null;
  entidade: string | null;
  aberto_em: string | null;
  atualizado_em: string | null;
  solucionado_em: string | null;
  fechado_em: string | null;
  tecnicos: string[];
  grupos: string[];
  requerentes: string[];
  link: string;
}

export interface GlpiChamados {
  customer_id: string;
  glpi_entidade_id: number | null;
  glpi_entidade_nome: string | null;
  chamados: GlpiChamado[];
}

export interface GlpiSugestao {
  glpi_entidade_id: number | null;
  glpi_entidade_nome: string | null;
  titulo: string;
  descricao: string;
}

export type GlpiTipoChamado = "INCIDENTE" | "REQUISICAO";

export interface GlpiNovoChamado {
  titulo: string;
  descricao: string;
  tipo: GlpiTipoChamado;
  urgencia: number; // 1 (muito baixa) a 5 (muito alta)
  categoria_id?: number | null;
  machine_id?: string | null;
}

export const fetchGlpiStatus = (): Promise<GlpiStatus> =>
  api.get("/glpi/status").then((r) => r.data);

export const fetchGlpiEntidades = (busca?: string): Promise<GlpiEntidade[]> =>
  api.get("/glpi/entidades", { params: busca ? { busca } : {} }).then((r) => r.data);

export const fetchGlpiCategorias = (): Promise<GlpiCategoria[]> =>
  api.get("/glpi/categorias").then((r) => r.data);

export const vincularEntidadeGlpi = (
  customerId: string, entidadeId: number | null,
): Promise<{ glpi_entidade_id: number | null; glpi_entidade_nome: string | null }> =>
  api.put(`/clients/${customerId}/glpi-entidade`, { entidade_id: entidadeId }).then((r) => r.data);

export const fetchChamadosCliente = (customerId: string, soAbertos = false, limite = 50): Promise<GlpiChamados> =>
  api.get(`/clients/${customerId}/chamados`, { params: { so_abertos: soAbertos, limite } }).then((r) => r.data);

export const fetchSugestaoChamado = (customerId: string, machineId?: string | null): Promise<GlpiSugestao> =>
  api.get(`/clients/${customerId}/chamados/sugestao`, { params: machineId ? { machine_id: machineId } : {} })
    .then((r) => r.data);

export const abrirChamadoGlpi = (customerId: string, dados: GlpiNovoChamado): Promise<{ id: number; link: string }> =>
  api.post(`/clients/${customerId}/chamados`, dados).then((r) => r.data);
