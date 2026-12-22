/// <reference types="vite/client" />
import axios from "axios";
import api from "./client";
import {
  Compartilhamento,
  DadosDashboard,
  DashboardAdmin,
  DashboardLayout,
  DashboardPublico,
  LinkGerado,
  OpcoesDashboard,
} from "../pages/Dashboards/types";
import { PontosAtencao } from "./types";

// ── Cliente administrativo (usa JWT já configurado) ───────────────────

export const fetchDashboard = (customerId: string): Promise<DashboardAdmin> =>
  api.get(`/clients/${customerId}/dashboard`).then((r) => r.data);

export const saveDashboardLayout = (
  customerId: string,
  layout: DashboardLayout,
  version: number
): Promise<{ layout: DashboardLayout; version: number }> =>
  api.put(`/clients/${customerId}/dashboard`, { layout, version }).then((r) => r.data);

export const restoreDashboardDefault = (
  customerId: string
): Promise<{ layout: DashboardLayout; version: number }> =>
  api.post(`/clients/${customerId}/dashboard/restore-default`).then((r) => r.data);

export const fetchDashboardData = (customerId: string): Promise<DadosDashboard> =>
  api.get(`/clients/${customerId}/dashboard/data`).then((r) => r.data);

export const fetchDashboardPreview = (
  customerId: string,
  layout: DashboardLayout
): Promise<DadosDashboard> =>
  api.post(`/clients/${customerId}/dashboard/preview`, { layout }).then((r) => r.data);

export const fetchDashboardOptions = (customerId: string): Promise<OpcoesDashboard> =>
  api.get(`/clients/${customerId}/dashboard/opcoes`).then((r) => r.data);

export const createShareLink = (
  customerId: string,
  body: { expira_em?: string | null; permite_edicao: boolean }
): Promise<LinkGerado> =>
  api.post(`/clients/${customerId}/dashboard/share`, body).then((r) => r.data);

export const updateShareLink = (
  customerId: string,
  body: {
    ativo?: boolean;
    expira_em?: string;
    limpar_expiracao?: boolean;
    permite_edicao?: boolean;
  }
): Promise<Compartilhamento> =>
  api.put(`/clients/${customerId}/dashboard/share`, body).then((r) => r.data);

export const revokeShareLink = (customerId: string): Promise<void> =>
  api.delete(`/clients/${customerId}/dashboard/share`).then((r) => r.data);

// ── Cliente público (somente token por cabeçalho, sem JWT) ────────────

const API_BASE = import.meta.env.VITE_API_URL || "";

const publico = axios.create({
  baseURL: `${API_BASE}/api/v1/public/dashboard`,
  headers: { "Content-Type": "application/json" },
});

export const fetchPublicDashboard = (token: string): Promise<DashboardPublico> =>
  publico.get("", { headers: { "X-Dashboard-Token": token } }).then((r) => r.data);

export const fetchPublicData = (token: string): Promise<DadosDashboard> =>
  publico.get("/data", { headers: { "X-Dashboard-Token": token } }).then((r) => r.data);

export const fetchPublicPreview = (
  token: string,
  layout: DashboardLayout
): Promise<DadosDashboard> =>
  publico
    .post("/preview", { layout }, { headers: { "X-Dashboard-Token": token } })
    .then((r) => r.data);

export const fetchPublicOptions = (token: string): Promise<OpcoesDashboard> =>
  publico.get("/opcoes", { headers: { "X-Dashboard-Token": token } }).then((r) => r.data);

export const savePublicLayout = (
  token: string,
  layout: DashboardLayout,
  version: number
): Promise<{ layout: DashboardLayout; version: number }> =>
  publico.put("/layout", { layout, version }, { headers: { "X-Dashboard-Token": token } }).then((r) => r.data);

// ── Visão Geral de cada usuário ───────────────────────────────────────

type LayoutSalvo = { layout: DashboardLayout; version: number };

// padrao_da_conta: o usuário vê a Visão Geral que o super admin montou para a conta (ainda não salvou a dele).
// editando_padrao_da_conta: o super admin está numa conta de cliente e o que ele salva vira esse padrão.
export type VisaoGeralCarregada = LayoutSalvo & {
  salvo: boolean;
  padrao_da_conta?: boolean;
  editando_padrao_da_conta?: boolean;
};

export const fetchVisaoGeral = (): Promise<VisaoGeralCarregada> =>
  api.get("/visao-geral/dashboard").then((r) => r.data);

export const saveVisaoGeral = (layout: DashboardLayout, version: number): Promise<LayoutSalvo> =>
  api.put("/visao-geral/dashboard", { layout, version }).then((r) => r.data);

export const restoreVisaoGeral = (): Promise<LayoutSalvo> =>
  api.post("/visao-geral/dashboard/restore-default").then((r) => r.data);

// Super admin numa conta de cliente: usuários da conta e se cada um tem Visão Geral própria
export interface UsuarioDaContaVisaoGeral {
  id: string;
  nome: string;
  email: string;
  papel: string;
  ativo: boolean;
  personalizada: boolean;
}

export const listarUsuariosVisaoGeral = (): Promise<UsuarioDaContaVisaoGeral[]> =>
  api.get("/visao-geral/dashboard/usuarios-da-conta").then((r) => r.data);

// Apaga a Visão Geral própria dos usuários escolhidos: eles passam a ver o padrão da conta
export const aplicarPadraoVisaoGeral = (usuarios: string[]): Promise<{ aplicados: number }> =>
  api.post("/visao-geral/dashboard/aplicar-padrao", { usuarios }).then((r) => r.data);

export const fetchVisaoGeralData = (): Promise<DadosDashboard> =>
  api.get("/visao-geral/dashboard/data").then((r) => r.data);

export const fetchVisaoGeralPreview = (layout: DashboardLayout): Promise<DadosDashboard> =>
  api.post("/visao-geral/dashboard/preview", { layout }).then((r) => r.data);

export const fetchVisaoGeralOptions = (): Promise<OpcoesDashboard> =>
  api.get("/visao-geral/dashboard/opcoes").then((r) => r.data);

export const fetchVisaoGeralPontos = (): Promise<PontosAtencao> =>
  api.get("/visao-geral/pontos-atencao").then((r) => r.data);
