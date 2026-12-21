/// <reference types="vite/client" />
import axios from "axios";
import { AgentLog, CameraNotificacao, CentralAlarmeNotificacao, ConexaoTeste, ConfiguracaoNotificacao, Customer, CustomerRun, EquipamentoAlarmesNotificacao, EquipamentoCamerasNotificacao, EquipamentoOltNotificacao, LeituraCameras, Machine, NVR, Notificacao, NotificacaoPersonalizada, NotificacaoPersonalizadaPayload, PaginatedAuditoria, PaginatedBackups, Stats, TipoNotificacao, UsuarioAuditoriaOpcao, FichaHardware, } from "./types";
import type { FrequenciaBackup } from "../utils/agenda";
import { saveBlob } from "../utils/download";
import { marcarConexao } from "../utils/conexao";

const API_BASE = import.meta.env.VITE_API_URL || "";

// Conta escolhida pelo administrador da plataforma (enviada em X-Conta-ID)
export const CONTA_KEY = "trilan_conta_id";

// sessionStorage: "já mostrei o pop-up de notificações nesta sessão" (ver NotificacoesPopup.tsx)
export const NOTIF_POPUP_KEY = "trilan_notificacoes_popup_mostrado";

const api = axios.create({
  baseURL: `${API_BASE}/api/v1`,
  headers: { "Content-Type": "application/json" },
});

// Attach JWT token to every request
api.interceptors.request.use((config) => {
  const token = localStorage.getItem("trilan_token");
  if (token) config.headers.Authorization = `Bearer ${token}`;
  try {
    const contaId = localStorage.getItem(CONTA_KEY);
    if (contaId && !config.headers["X-Conta-ID"]) {
      config.headers["X-Conta-ID"] = contaId;
    }
  } catch {
    // localStorage indisponível
  }
  return config;
});

// Redirect to login on 401; marca conexão (aviso "Sem conexão" no Layout)
api.interceptors.response.use(
  (res) => {
    marcarConexao(true);
    return res;
  },
  (err) => {
    if (!axios.isCancel(err)) {
      const st = err.response?.status;
      marcarConexao(!!err.response && st !== 502 && st !== 503 && st !== 504);
    }
    const isLogin = String(err.config?.url || "").includes("/auth/login");
    if (err.response?.status === 401 && !isLogin) {
      localStorage.removeItem("trilan_token");
      if (window.location.pathname !== "/login") window.location.href = "/login";
    }
    return Promise.reject(err);
  }
);

// ── Auth ──────────────────────────────────────────────────────
// Com e-mail: usuário de uma conta. Sem e-mail: administrador da plataforma (senha única).
export const login = (email: string | null, password: string): Promise<{ access_token: string; trocar_senha?: boolean }> =>
  api.post("/auth/login", email ? { email, password } : { password }).then((r) => r.data);
// Troca o token ainda válido por um novo (a tela aberta não cai no login). Login só com senha não renova (400).
export const renovarSessao = (): Promise<{ access_token: string }> =>
  api.post("/auth/renovar").then((r) => r.data);

// ── Stats ─────────────────────────────────────────────────────
export const fetchStats = (): Promise<Stats> => api.get("/stats").then((r) => r.data);

// ── Máquinas (computadores com o agente) ──────────────────────
export const fetchMachines = (params?: { customer_id?: string; unassigned?: boolean }): Promise<Machine[]> =>
  api.get("/machines", { params }).then((r) => r.data);
export const fetchInventarioHardware = (params?: { cliente?: string }): Promise<{ maquinas: FichaHardware[] }> =>
  api.get("/consultas/hardware", { params }).then((r) => r.data);
export const fetchMachine = (id: string): Promise<Machine> =>
  api.get(`/machines/${id}`).then((r) => r.data);
export const createMachine = (data: Record<string, unknown>): Promise<Machine> =>
  api.post("/machines", data).then((r) => r.data);
export const updateMachine = (id: string, data: Record<string, unknown>): Promise<Machine> =>
  api.put(`/machines/${id}`, data).then((r) => r.data);
// Só o nome: a rota que o VISUALIZADOR também pode usar
export const renomearMachine = (id: string, name: string): Promise<Machine> =>
  api.put(`/machines/${id}/nome`, { name }).then((r) => r.data);
export const deleteMachine = (id: string) => api.delete(`/machines/${id}`);
export const rotateMachineKey = (id: string): Promise<Machine> =>
  api.post(`/machines/${id}/rotate-key`).then((r) => r.data);
export const restartMachineAgent = (id: string) =>
  api.post(`/machines/${id}/restart-agent`).then((r) => r.data);
export const triggerMachineBackup = (id: string) =>
  api.post(`/machines/${id}/trigger-backup`).then((r) => r.data);
// Backup só de um equipamento, fora da agenda dele (agentes < 1.1.75 fazem a máquina inteira)
export const triggerEquipamentoBackup = (machineId: string, eqId: string) =>
  api.post(`/machines/${machineId}/equipamentos/${eqId}/trigger-backup`).then((r) => r.data);
// Só o super admin: reinicia os serviços da UNM2000 no servidor dela (agente >= 1.2.9). Espera o agente aceitar
// (até ~2 min); o reinício em si segue em segundo plano e aparece no histórico de eventos da máquina
export const reiniciarUnm2000 = (machineId: string, eqId: string) =>
  api.post<{ sucesso: boolean; mensagem?: string | null }>(
    `/machines/${machineId}/equipamentos/${eqId}/unm2000/reiniciar`).then((r) => r.data);
// Download individual de qualquer equipamento que faz backup (guardado no servidor ou extraído do último ZIP da máquina)
export const linkBackupIndividual = (machineId: string, eqId: string) =>
  api.get<{ url: string; expira: number; arquivo: string; tamanho?: number | null; origem?: "guardado" | "maquina" }>(
    `/machines/${machineId}/equipamentos/${eqId}/backup/link`,
  ).then((r) => ({ ...r.data, url: `${API_BASE}${r.data.url}` }));
export const triggerBackupAll = () =>
  api.post("/machines/trigger-backup-all").then((r) => r.data);
export const restartAgentAll = () =>
  api.post("/machines/restart-agent-all").then((r) => r.data);
export interface FiltrosLogs {
  incluirPings?: boolean;
  // false esconde o log completo do agente (linhas INFO comuns, "agent_log_detalhe")
  incluirDetalhe?: boolean;
  nivel?: string;
  q?: string;
  equipamento?: string;
  limit?: number;
}

export const fetchMachineLogs = (
  id: string,
  { incluirPings = true, incluirDetalhe = true, nivel, q, equipamento, limit }: FiltrosLogs = {}
): Promise<AgentLog[]> => {
  const params: Record<string, unknown> = { incluir_pings: incluirPings, incluir_detalhe: incluirDetalhe };
  if (nivel) params.nivel = nivel;
  if (q && q.trim()) params.q = q.trim();
  if (equipamento && equipamento.trim()) params.equipamento = equipamento.trim();
  if (limit !== undefined && limit !== null) params.limit = limit;
  return api.get(`/machines/${id}/logs`, { params }).then((r) => r.data);
};

// ── Equipamentos ──────────────────────────────────────────────
export const fetchEquipamentos = (machineId: string) =>
  api.get(`/machines/${machineId}/equipamentos`).then((r) => r.data);
export const createEquipamento = (machineId: string, data: Record<string, unknown>) =>
  api.post(`/machines/${machineId}/equipamentos`, data).then((r) => r.data);
export const updateEquipamento = (machineId: string, eqId: string, data: Record<string, unknown>) =>
  api.put(`/machines/${machineId}/equipamentos/${eqId}`, data).then((r) => r.data);
export const deleteEquipamento = (machineId: string, eqId: string) =>
  api.delete(`/machines/${machineId}/equipamentos/${eqId}`);
// "Testar conexão": o agente testa e informa o andamento; o painel consulta a cada segundo
export const iniciarTesteConexao = (machineId: string, eqId: string): Promise<ConexaoTeste> =>
  api.post(`/machines/${machineId}/equipamentos/${eqId}/testar-conexao`).then((r) => r.data);
export const obterTesteConexao = (machineId: string, eqId: string, taskId: string): Promise<ConexaoTeste> =>
  api.get(`/machines/${machineId}/equipamentos/${eqId}/testar-conexao/${taskId}`).then((r) => r.data);

// Câmeras e gravações lidas pelo agente, sem backup; o painel consulta o andamento
export const iniciarLeituraCameras = (machineId: string, eqId: string): Promise<LeituraCameras> =>
  api.post(`/machines/${machineId}/equipamentos/${eqId}/ler-cameras`).then((r) => r.data);
export const obterLeituraCameras = (machineId: string, eqId: string): Promise<LeituraCameras | null> =>
  api.get(`/machines/${machineId}/equipamentos/${eqId}/ler-cameras`).then((r) => r.data || null);

// Posição de HD do gravador esvaziada de propósito (deixa de contar como "disco sumiu")
export const marcarDiscoVazio = (machineId: string, eqId: string, device: string): Promise<NVR> =>
  api.post(`/machines/${machineId}/equipamentos/${eqId}/discos/vazio`, { device }).then((r) => r.data);

// ── Backups ───────────────────────────────────────────────────
export interface BackupQuery {
  page?: number;
  size?: number;
  status?: string;
  date_from?: string;
  date_to?: string;
  machine_id?: string;
  customer_id?: string;
}
export interface AuditoriaQuery {
  page?: number;
  size?: number;
  machine_id?: string;
  customer_id?: string;
  usuario?: string;
  q?: string;
  date_from?: string;
  date_to?: string;
}
export const fetchAuditoria = (params?: AuditoriaQuery): Promise<PaginatedAuditoria> =>
  api.get("/auditoria", { params }).then((r) => r.data);
export const fetchUsuariosAuditoria = (): Promise<UsuarioAuditoriaOpcao[]> =>
  api.get("/auditoria/usuarios").then((r) => {
    if (!Array.isArray(r.data)) return [];
    return r.data.map((item: UsuarioAuditoriaOpcao | string) => {
      if (typeof item === "string") {
        return { usuario: item, nome: item === "admin" ? "Administrador" : item };
      }
      return { usuario: item.usuario, nome: item.nome || item.usuario };
    });
  });

export const fetchBackups = (params?: BackupQuery): Promise<PaginatedBackups> =>
  api.get("/backups", { params }).then((r) => r.data);
export const downloadBackupZip = (backupId: string, options?: { direct_machine?: boolean }) => {
  const params = options?.direct_machine ? { direct_machine: true } : {};
  return api.get(`/backups/${backupId}/download`, { responseType: 'blob', params }).then((r) => r.data);
};
export const resendBackupEmail = (backupId: string) =>
  api.post(`/backups/${backupId}/resend-email`).then((r) => r.data);

// ── Settings ──────────────────────────────────────────────────
export const fetchSettings = () => api.get("/settings").then((r) => r.data);
export const updateSettings = (data: Record<string, string>) =>
  api.put("/settings", data).then((r) => r.data);

// ── OTA Updates ───────────────────────────────────────────────
export const fetchAgentVersions = () => api.get("/admin/agent-version").then((r) => r.data);
export const createAgentVersion = (data: Record<string, unknown>) =>
  api.post("/admin/agent-version", data).then((r) => r.data);
export const toggleAgentVersion = (id: string) =>
  api.put(`/admin/agent-version/${id}/toggle`).then((r) => r.data);
export const deleteAgentVersion = (id: string) =>
  api.delete(`/admin/agent-version/${id}`).then((r) => r.data);
export const editAgentVersion = (id: string, data: Record<string, string>) =>
  api.put(`/admin/agent-version/${id}`, data).then((r) => r.data);

// ── Clientes (empresas atendidas; cada um agrupa Máquinas) ────
export const fetchCustomers = (): Promise<Customer[]> =>
  api.get("/clients").then((r) => r.data);

export const fetchCustomer = (id: string): Promise<Customer> =>
  api.get(`/clients/${id}`).then((r) => r.data);

export const createCustomer = (data: {
  name: string;
  description?: string;
  backup_hour: number;
  backup_minute: number;
  agenda_frequencia?: FrequenciaBackup;
  agenda_dia_semana?: number | null;
  agenda_dia_mes?: number | null;
  email_to: string[];
  email_incluir_saude?: boolean;
  backup_sob_demanda?: boolean;
  active: boolean;
  zip_password?: string;
}): Promise<Customer> => api.post("/clients", data).then((r) => r.data);

export const updateCustomer = (
  id: string,
  data: Partial<{
    name: string;
    description: string | null;
    backup_hour: number;
    backup_minute: number;
    agenda_frequencia: FrequenciaBackup;
    agenda_dia_semana: number | null;
    agenda_dia_mes: number | null;
    email_to: string[];
    email_incluir_saude: boolean;
    backup_sob_demanda: boolean;
    active: boolean;
    zip_password: string | null;
  }>
): Promise<Customer> => api.put(`/clients/${id}`, data).then((r) => r.data);

// ── Rodadas de backup do cliente (1 e-mail por rodada) ────────
export const fetchCustomerRuns = (customerId: string, limit = 20): Promise<CustomerRun[]> =>
  api.get(`/clients/${customerId}/runs`, { params: { limit } }).then((r) => r.data);

// ZIP unificado da rodada (uma pasta por máquina). Erros vêm dentro do blob: use extractBlobError.
export const downloadCustomerRunZip = async (customerId: string, runId: string, nomeArquivo: string): Promise<void> => {
  const res = await api.get(`/clients/${customerId}/runs/${runId}/download`, { responseType: "blob" });
  saveBlob(res.data, nomeArquivo);
};

// Reenvia o e-mail de uma rodada fechada (409 se ainda estiver em andamento)
export const resendCustomerRunEmail = (customerId: string, runId: string): Promise<{ email_sent: boolean }> =>
  api.post(`/clients/${customerId}/runs/${runId}/resend-email`).then((r) => r.data);

export const deleteCustomer = (id: string): Promise<void> =>
  api.delete(`/clients/${id}`).then((r) => r.data);

export const triggerCustomerBackup = (id: string): Promise<void> =>
  api.post(`/clients/${id}/trigger-backup`).then((r) => r.data);

export const cancelCustomerQueue = (id: string): Promise<void> =>
  api.post(`/clients/${id}/cancel-queue`).then((r) => r.data);

// Vincula a máquina ao cliente (entra no fim da fila e herda o horário)
export const attachMachine = (customerId: string, machineId: string): Promise<Customer> =>
  api.post(`/clients/${customerId}/machines/${machineId}`).then((r) => r.data);

// Desvincula a máquina do cliente (ela mantém o horário atual)
export const detachMachine = (customerId: string, machineId: string): Promise<Customer> =>
  api.delete(`/clients/${customerId}/machines/${machineId}`).then((r) => r.data);

// Grava a ordem da fila: machineIds precisa conter exatamente as máquinas do cliente
export const reorderCustomerQueue = (customerId: string, machineIds: string[]): Promise<Customer> =>
  api.put(`/clients/${customerId}/queue-order`, { machine_ids: machineIds }).then((r) => r.data);

// PDF do equipamento com a última leitura guardada (OLT, NVR/Digifort/Defense, PABX). Erros vêm dentro do blob:
// use extractBlobError.
export const baixarRelatorioEquipamento = async (machineId: string, equipamentoId: string): Promise<{ blob: Blob; nome: string }> => {
  const res = await api.get(`/machines/${machineId}/equipamentos/${equipamentoId}/relatorio-pdf`, { responseType: "blob" });
  const nome = /filename="?([^";]+)"?/.exec(String(res.headers["content-disposition"] || ""))?.[1] || "equipamento.pdf";
  return { blob: res.data as Blob, nome };
};

// Relatório geral do Cliente/Setor (resumo + cada gravador, OLT e PABX), gerado na hora com a última leitura guardada.
// 429 = muitos relatórios sendo gerados ao mesmo tempo. Erros vêm dentro do blob: use extractBlobError.
export const baixarRelatorioCliente = async (customerId: string): Promise<{ blob: Blob; nome: string }> => {
  const res = await api.get(`/clients/${customerId}/relatorio-pdf`, { responseType: "blob" });
  const nome = /filename="?([^";]+)"?/.exec(String(res.headers["content-disposition"] || ""))?.[1] || "relatorio.pdf";
  return { blob: res.data as Blob, nome };
};

// Relatório de período (histórico), gerado na hora pelo servidor: Clientes/Setores inteiros e/ou máquinas avulsas,
// num período como o do Histórico (24h, 7d, 30d, 90d, 1a ou as datas de/ate). Um PDF só, uma parte por Cliente.
// Listas vão repetidas (clientes=a&clientes=b), como o FastAPI lê. Erros vêm dentro do blob: use extractBlobError.
export const baixarRelatorioPeriodo = async (
  escolha: { clientes: string[]; maquinas: string[] },
  periodo: { periodo: string; de?: string; ate?: string },
): Promise<{ blob: Blob; nome: string }> => {
  const q = new URLSearchParams();
  escolha.clientes.forEach(id => q.append("clientes", id));
  escolha.maquinas.forEach(id => q.append("maquinas", id));
  q.set("periodo", periodo.periodo);
  if (periodo.de) q.set("de", periodo.de);
  if (periodo.ate) q.set("ate", periodo.ate);
  const res = await api.get(`/clients/relatorio-periodo?${q.toString()}`, { responseType: "blob" });
  const nome = /filename="?([^";]+)"?/.exec(String(res.headers["content-disposition"] || ""))?.[1] || "relatorio.pdf";
  return { blob: res.data as Blob, nome };
};

export const downloadCustomerZip = async (id: string, customerName: string): Promise<void> => {
  const res = await api.get(`/clients/${id}/download-latest`, { responseType: "blob" });
  const blob = new Blob([res.data], { type: "application/zip" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  const date = new Date().toLocaleDateString("pt-BR").replace(/\//g, "-");
  a.download = `cliente_${customerName.replace(/ /g, "_")}_${date}.zip`;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  URL.revokeObjectURL(a.href);
};

// ─── Notificações ───────────────────────────────────────────────────────────
export const fetchNotificacoes = (apenasAbertas = true, apenasPopup = false): Promise<Notificacao[]> =>
  api.get("/notificacoes", { params: { apenas_abertas: apenasAbertas, apenas_popup: apenasPopup } }).then((r) => r.data);

// O que o PRÓPRIO usuário recebe por e-mail (ADMIN e VISUALIZADOR alteram; os avisos chegam num e-mail por dia)
export type MinhasNotificacoes = { notif_email: boolean; notif_tipos: string[] | null };
export const fetchMinhasNotificacoes = (): Promise<MinhasNotificacoes> =>
  api.get("/notificacoes/minhas").then((r) => r.data);
export const salvarMinhasNotificacoes = (data: MinhasNotificacoes): Promise<MinhasNotificacoes> =>
  api.put("/notificacoes/minhas", data).then((r) => r.data);

export const fetchConfigNotificacoes = (): Promise<ConfiguracaoNotificacao[]> =>
  api.get("/notificacoes/config").then((r) => r.data);
// Tipos de notificação que a conta pode usar, pelos equipamentos cadastrados; o super admin recebe todos (todos=true)
export const fetchTiposDisponiveis = (): Promise<{ todos: boolean; tipos: TipoNotificacao[] }> =>
  api.get("/notificacoes/tipos-disponiveis").then((r) => r.data);

export const atualizarConfigNotificacao = (tipo: TipoNotificacao, ativo: boolean): Promise<ConfiguracaoNotificacao> =>
  api.put(`/notificacoes/config/${tipo}`, { ativo }).then((r) => r.data);

export const fetchNotificacoesPersonalizadas = (): Promise<NotificacaoPersonalizada[]> =>
  api.get("/notificacoes/personalizadas").then((r) => r.data);

export const criarNotificacaoPersonalizada = (data: NotificacaoPersonalizadaPayload): Promise<NotificacaoPersonalizada> =>
  api.post("/notificacoes/personalizadas", data).then((r) => r.data);

export const atualizarNotificacaoPersonalizada = (id: string, data: NotificacaoPersonalizadaPayload): Promise<NotificacaoPersonalizada> =>
  api.put(`/notificacoes/personalizadas/${id}`, data).then((r) => r.data);

export const apagarNotificacaoPersonalizada = (id: string) =>
  api.delete(`/notificacoes/personalizadas/${id}`);

export const fetchCamerasNotificacao = (): Promise<EquipamentoCamerasNotificacao[]> =>
  api.get("/notificacoes/cameras").then((r) => r.data);

export const atualizarCameraNotificacao = (cameraId: string, notificarOffline: boolean): Promise<CameraNotificacao> =>
  api.put(`/notificacoes/cameras/${cameraId}`, { notificar_offline: notificarOffline }).then((r) => r.data);

// Arma/desarma pelo agente da máquina: a resposta só volta quando o agente responde (até ~75s)
export const comandarCentralAlarme = (
  machineId: string, nvrId: string, centralId: string, acao: "ARMAR" | "DESARMAR",
): Promise<{ sucesso: boolean; mensagem?: string | null }> =>
  api.post(`/machines/${machineId}/equipamentos/${nvrId}/alarmes/comando`, { central_id: centralId, acao }).then((r) => r.data);

export const fetchOltsNotificacao = (): Promise<EquipamentoOltNotificacao[]> =>
  api.get("/notificacoes/olts").then((r) => r.data);

export const atualizarOltNotificacao = (
  nvrId: string, opcoes: { onu_offline?: boolean; sinal_critico?: boolean },
): Promise<EquipamentoOltNotificacao> =>
  api.put(`/notificacoes/olts/${nvrId}`, opcoes).then((r) => r.data);

export const fetchAlarmesNotificacao =(): Promise<EquipamentoAlarmesNotificacao[]> =>
  api.get("/notificacoes/alarmes").then((r) => r.data);

export const atualizarCentralNotificacao = (nvrId: string, centralId: string, notificar: boolean): Promise<CentralAlarmeNotificacao> =>
  api.put(`/notificacoes/alarmes/${nvrId}/${encodeURIComponent(centralId)}`, { notificar }).then((r) => r.data);

export default api;
