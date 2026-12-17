import api from "./client";
import { saveBlob } from "../utils/download";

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

export interface GlpiCameraReferencia {
  camera_id: string;
  maquina: string;
  equipamento: string;
  camera: string;
  offline_ha?: string | null;
  tem_referencia: boolean;
}

export interface GlpiSugestao {
  glpi_entidade_id: number | null;
  glpi_entidade_nome: string | null;
  titulo: string;
  descricao: string;
  // Padrão do chamado automático
  categoria_id?: number | null;
  urgencia?: number;
  atribuir_a?: string;
  cameras_offline?: GlpiCameraReferencia[];
}

export type GlpiTipoChamado = "INCIDENTE" | "REQUISICAO";

export interface GlpiNovoChamado {
  titulo: string;
  descricao: string;
  tipo: GlpiTipoChamado;
  urgencia: number; // 1 (muito baixa) a 5 (muito alta)
  categoria_id?: number | null;
  machine_id?: string | null;
  referencias?: string[];                              // ids das câmeras: anexa a imagem de referência
  imagens?: { nome: string; image_base64: string }[];  // enviadas do computador/celular
  atribuir_controller?: boolean;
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

export const fetchReferenciasChamado = (customerId: string, machineId?: string | null): Promise<GlpiCameraReferencia[]> =>
  api.get(`/clients/${customerId}/chamados/referencias`, { params: machineId ? { machine_id: machineId } : {} })
    .then((r) => r.data);

// Miniatura da imagem de referência (JPEG pequeno) como URL local; quem usa revoga com URL.revokeObjectURL
export const fetchMiniaturaReferencia = (customerId: string, cameraId: string): Promise<string> =>
  api.get(`/clients/${customerId}/chamados/referencias/${cameraId}/miniatura`, { responseType: "blob" })
    .then((r) => URL.createObjectURL(r.data as Blob));

export const abrirChamadoGlpi = (customerId: string, dados: GlpiNovoChamado): Promise<{ id: number; link: string }> =>
  api.post(`/clients/${customerId}/chamados`, dados).then((r) => r.data);

// ── Conteúdo do chamado ──────────────────────────────────────────────────────

export type GlpiTipoItem = "ACOMPANHAMENTO" | "TAREFA" | "SOLUCAO" | "VALIDACAO" | "ANEXO";

export interface GlpiItemLinhaDoTempo {
  tipo: GlpiTipoItem;
  id: number | null;
  autor: string | null;
  data: string | null;
  privado: boolean;
  texto: string; // texto simples (o servidor converte o HTML do GLPI)
  anexo: { id: number | null; nome: string; mime: string | null } | null;
  status: number | null; // só SOLUCAO: 2 aguardando aprovação, 3 aprovada, 4 recusada
  duracao_s?: number | null; // só TAREFA: tempo gasto, em segundos
  tecnico?: string | null; // só TAREFA: técnico responsável
}

export interface GlpiChamadoDetalhe extends GlpiChamado {
  descricao: string;
  tipo: GlpiTipoChamado;
  urgencia: number | null;
  observadores: string[];
  linha_do_tempo: GlpiItemLinhaDoTempo[];
}

export const fetchChamadoDetalhe = (customerId: string, chamadoId: number): Promise<GlpiChamadoDetalhe> =>
  api.get(`/clients/${customerId}/chamados/${chamadoId}`).then((r) => r.data);

// Anexo sempre baixado como arquivo. Erros vêm dentro do blob: use extractBlobError.
export const baixarAnexoChamado = async (
  customerId: string, chamadoId: number, documentoId: number, nome: string,
): Promise<void> => {
  const res = await api.get(`/clients/${customerId}/chamados/${chamadoId}/anexos/${documentoId}`, { responseType: "blob" });
  saveBlob(res.data, nome, "application/octet-stream");
};

// ── Registro de horas ────────────────────────────────────────────────────────

export interface GlpiTecnico {
  id: number;
  nome: string;
  login: string;
}

export interface GlpiTecnicos {
  tecnicos: GlpiTecnico[];
  meu_id: number | null; // técnico com o e-mail de quem está logado
}

export interface GlpiRegistroHoras {
  descricao: string;
  minutos: number; // 1 a 1440
  tecnico_id: number;
  data?: string | null; // hora de Brasília, sem fuso ("AAAA-MM-DDTHH:MM"); vazio = agora
  privado?: boolean;
}

export const fetchGlpiTecnicos = (): Promise<GlpiTecnicos> =>
  api.get("/glpi/tecnicos").then((r) => r.data);

export const registrarHorasChamado = (
  customerId: string, chamadoId: number, dados: GlpiRegistroHoras,
): Promise<{ id: number | null }> =>
  api.post(`/clients/${customerId}/chamados/${chamadoId}/horas`, dados).then((r) => r.data);

// ── Abertura automática de chamados ──────────────────────────────────────────
// Câmera offline vira chamado sozinho (tarefa de notificações, a cada 10 min), com a imagem de referência. HISTORICO:
// só se a equipe já costuma abrir chamado de câmera para o cliente (aprende pelo GLPI). Registro semanal do backup:
// um chamado por semana com a rodada toda OK e as câmeras offline.

export type GlpiTipoProblema = "CAMERA";
export type GlpiModoAutomatico = "HISTORICO" | "SEMPRE" | "NUNCA";

export interface GlpiAutoTipo {
  tipo: GlpiTipoProblema;
  rotulo: string;
  modo: GlpiModoAutomatico;
  quantidade: number | null; // chamados do tipo no histórico (null = GLPI não lido)
  abre: boolean | null;      // um alerta novo vira chamado com o modo e o histórico de agora?
  ultimo: { id: number; titulo: string; categoria: string | null; tecnicos: string[]; aberto_em: string | null; link: string } | null;
}

export interface GlpiAutoRecente {
  notificacao_id: string;
  titulo: string;
  criado_em: string;
  resolvido_em: string | null;
  glpi_chamado_id: number;
  situacao: "CHAMADO" | "ACOMPANHAMENTO" | "NORMALIZADO" | null;
  link: string;
}

export interface GlpiAutomatico {
  customer_id: string;
  glpi_entidade_id: number | null;
  ativo: boolean;
  desde: string | null;
  janela_dias: number;
  minimo_chamados: number;
  tipos: GlpiAutoTipo[];
  historico_erro: string | null;
  recentes: GlpiAutoRecente[];
  backup_ativo: boolean;
  backup_desde: string | null;
  backup_ultimo_em: string | null;
  backup_ultimo_id: number | null;
  backup_ultimo_link: string | null;
}

export const fetchGlpiAutomatico = (customerId: string, atualizar = false): Promise<GlpiAutomatico> =>
  api.get(`/clients/${customerId}/glpi-automatico`, { params: atualizar ? { atualizar: true } : {} }).then((r) => r.data);

export const salvarGlpiAutomatico = (
  customerId: string, ativo: boolean, tipos: Partial<Record<GlpiTipoProblema, GlpiModoAutomatico>>,
  backupAtivo: boolean,
): Promise<GlpiAutomatico> =>
  api.put(`/clients/${customerId}/glpi-automatico`, { ativo, tipos, backup_ativo: backupAtivo }).then((r) => r.data);
