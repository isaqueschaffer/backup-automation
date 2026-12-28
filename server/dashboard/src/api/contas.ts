import api from "./client";
import {
  Conta,
  ContaDetalhe,
  GrupoOperacao,
  GrupoOperacaoInfo,
  Me,
  Plano,
  TipoConta,
  Usuario,
  UsuarioComSenha,
} from "./types";

export interface NovaContaPayload {
  nome: string;
  tipo: TipoConta;
  documento?: string | null;
  email_contato?: string | null;
  telefone?: string | null;
  observacoes?: string | null;
  plano_id: string;
  admin: {
    nome: string;
    email: string;
  };
}

// Conta nova: a senha provisória do primeiro administrador vem uma vez só
export type ContaCriada = ContaDetalhe & { admin_senha_gerada?: string | null; admin_email_enviado?: boolean | null };

export interface EditarContaPayload {
  nome: string;
  tipo: TipoConta;
  documento: string | null;
  email_contato: string | null;
  telefone: string | null;
  observacoes: string | null;
  expira_em: string;
}

// ── Auth & Usuário corrente ──────────────────────────────────────────

export const fetchMe = (): Promise<Me> =>
  api.get("/auth/me").then((r) => r.data);

export const trocarSenha = (
  senha_atual: string,
  senha_nova: string
): Promise<{ access_token: string }> =>
  api.post("/auth/trocar-senha", { senha_atual, senha_nova }).then((r) => r.data);

// ── Super admin: Planos ──────────────────────────────────────────────

export const fetchPlanos = (): Promise<Plano[]> =>
  api.get("/admin/planos").then((r) => r.data);

export const createPlano = (data: {
  nome: string;
  duracao_dias: number;
}): Promise<Plano> => api.post("/admin/planos", data).then((r) => r.data);

export const updatePlano = (
  id: string,
  data: Partial<Pick<Plano, "nome" | "duracao_dias" | "ativo">>
): Promise<Plano> => api.put(`/admin/planos/${id}`, data).then((r) => r.data);

// ── Super admin: Contas ──────────────────────────────────────────────

export const fetchContas = (): Promise<Conta[]> =>
  api.get("/admin/contas").then((r) => r.data);

export const fetchConta = (id: string): Promise<ContaDetalhe> =>
  api.get(`/admin/contas/${id}`).then((r) => r.data);

export const createConta = (data: NovaContaPayload): Promise<ContaCriada> =>
  api.post("/admin/contas", data).then((r) => r.data);

export const updateConta = (
  id: string,
  data: Partial<EditarContaPayload>
): Promise<ContaDetalhe> => api.put(`/admin/contas/${id}`, data).then((r) => r.data);

// Grupos de operação que o super admin libera ou bloqueia em cada conta
export const fetchGruposOperacao = (): Promise<GrupoOperacaoInfo[]> =>
  api.get("/admin/operacoes").then((r) => r.data);

// Grava a lista de grupos BLOQUEADOS da conta ([] = tudo liberado)
export const salvarOperacoesBloqueadas = (id: string, bloqueadas: GrupoOperacao[]): Promise<ContaDetalhe> =>
  api.put(`/admin/contas/${id}`, { operacoes_bloqueadas: bloqueadas }).then((r) => r.data);

export const renovarConta = (id: string, plano_id: string): Promise<ContaDetalhe> =>
  api.post(`/admin/contas/${id}/renovar`, { plano_id }).then((r) => r.data);

export const suspenderConta = (id: string): Promise<ContaDetalhe> =>
  api.post(`/admin/contas/${id}/suspender`).then((r) => r.data);

export const reativarConta = (id: string): Promise<ContaDetalhe> =>
  api.post(`/admin/contas/${id}/reativar`).then((r) => r.data);

// Exclui a conta e os usuários dela. Com Clientes ou máquinas, `moverPara` (outra conta) é obrigatório: eles
// passam para lá antes da exclusão.
export const excluirConta = (
  id: string,
  moverPara?: string | null
): Promise<{ status: string; clientes_movidos: number; maquinas_movidas: number; usuarios_excluidos: number }> =>
  api.delete(`/admin/contas/${id}`, { params: moverPara ? { mover_para: moverPara } : undefined }).then((r) => r.data);

// Exclui um usuário de qualquer conta ou um super admin (só o super admin)
export const excluirUsuario = (id: string): Promise<{ status: string }> =>
  api.delete(`/admin/usuarios/${id}`).then((r) => r.data);

export const moverClienteDeConta = (
  customerId: string,
  conta_id: string
): Promise<{ status: string; maquinas_movidas: number }> =>
  api.post(`/admin/clientes/${customerId}/mover-conta`, { conta_id }).then((r) => r.data);

// ── Super admin: Super administradores ───────────────────────────────

export const fetchSuperAdmins = (): Promise<Usuario[]> =>
  api.get("/admin/super-admins").then((r) => r.data);

export const createSuperAdmin = (data: {
  nome: string;
  email: string;
}): Promise<UsuarioComSenha> => api.post("/admin/super-admins", data).then((r) => r.data);

export const updateSuperAdmin = (
  id: string,
  data: { nome?: string; email?: string; ativo?: boolean; redefinir_senha?: boolean }
): Promise<UsuarioComSenha> => api.put(`/admin/super-admins/${id}`, data).then((r) => r.data);

// ── Gestão da Conta & Usuários da Conta ──────────────────────────────

export const fetchMinhaConta = (): Promise<ContaDetalhe> =>
  api.get("/conta").then((r) => r.data);

export const fetchUsuariosConta = (contaId?: string): Promise<Usuario[]> => {
  const config = contaId ? { headers: { "X-Conta-ID": contaId } } : undefined;
  return api.get("/conta/usuarios", config).then((r) => r.data);
};

export const createUsuarioConta = (
  data: {
    nome: string;
    email: string;
    papel: "ADMIN" | "VISUALIZADOR" | "LEITURA";
    maquinas?: string[];
    notif_email?: boolean;
    notif_tipos?: string[] | null;
    so_visao_geral?: boolean;
    pode_personalizar?: boolean;
    pode_editar_secoes?: boolean;
  },
  contaId?: string
): Promise<UsuarioComSenha> => {
  const config = contaId ? { headers: { "X-Conta-ID": contaId } } : undefined;
  return api.post("/conta/usuarios", data, config).then((r) => r.data);
};

export const updateUsuarioConta = (
  id: string,
  data: {
    nome?: string;
    email?: string;
    papel?: "ADMIN" | "VISUALIZADOR" | "LEITURA";
    maquinas?: string[];
    notif_email?: boolean;
    notif_tipos?: string[] | null;
    so_visao_geral?: boolean;
    pode_personalizar?: boolean;
    pode_editar_secoes?: boolean;
    ativo?: boolean;
    redefinir_senha?: boolean;
  },
  contaId?: string
): Promise<UsuarioComSenha> => {
  const config = contaId ? { headers: { "X-Conta-ID": contaId } } : undefined;
  return api.put(`/conta/usuarios/${id}`, data, config).then((r) => r.data);
};
