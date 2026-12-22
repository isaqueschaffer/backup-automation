import { useCallback, useEffect, useMemo, useState, FormEvent } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import {
  Building2,
  Calendar,
  Edit2,
  LogIn,
  Plus,
  Search,
  ShieldAlert,
  SlidersHorizontal,
  Trash2,
  UserCheck,
  UserX,
} from "lucide-react";
import {
  fetchContas,
  fetchPlanos,
  createConta,
  fetchSuperAdmins,
  createSuperAdmin,
  updateSuperAdmin,
  excluirUsuario,
  NovaContaPayload,
  EditarContaPayload,
} from "../../api/contas";
import { Conta, Plano, Usuario, UsuarioComSenha } from "../../api/types";
import Modal from "../../components/Modal";
import SenhaGeradaModal from "../../components/SenhaGeradaModal";
import { useToast } from "../../components/Toast";
import { useConfirm } from "../../components/ConfirmDialog";
import { useAuth } from "../../contexts/AuthContext";
import { fmtDate } from "../../utils/date";
import { apiErrorMessage } from "../../utils/errors";
import { lerFiltro, useFiltrosNaUrl } from "../../utils/filtrosNaUrl";
import { StatusContaBadge, TIPO_CONTA_LABEL, textoValidade } from "./contaUi";
import ContaFormModal from "./ContaFormModal";
import PlanosModal from "./PlanosModal";

function SuperAdminsSection() {
  const { toast } = useToast();
  const confirmar = useConfirm();
  const { me, logout, recarregarMe } = useAuth();
  const [superAdmins, setSuperAdmins] = useState<Usuario[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [showNovo, setShowNovo] = useState(false);
  const [nome, setNome] = useState("");
  const [email, setEmail] = useState("");
  const [saving, setSaving] = useState(false);
  // Senha provisória gerada (mostrada uma vez); `sair` = era o próprio usuário: sai ao fechar
  const [senhaGerada, setSenhaGerada] = useState<{ usuario: UsuarioComSenha; sair: boolean } | null>(null);

  const [editingAdmin, setEditingAdmin] = useState<Usuario | null>(null);
  const [editNome, setEditNome] = useState("");
  const [editEmail, setEditEmail] = useState("");
  const [editRedefinir, setEditRedefinir] = useState(false);
  const [editSaving, setEditSaving] = useState(false);

  const [togglingId, setTogglingId] = useState<string | null>(null);
  const [excluindoId, setExcluindoId] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      setError(null);
      const data = await fetchSuperAdmins();
      setSuperAdmins(data);
    } catch (err) {
      setError(apiErrorMessage(err, "Erro ao carregar administradores."));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const handleCriar = async (e: FormEvent) => {
    e.preventDefault();
    const nomeTrim = nome.trim();
    const emailTrim = email.trim();

    if (!nomeTrim || !emailTrim) {
      toast("Nome e e-mail são obrigatórios.", "error");
      return;
    }
    setSaving(true);
    try {
      const criado = await createSuperAdmin({
        nome: nomeTrim,
        email: emailTrim,
      });
      setShowNovo(false);
      setNome("");
      setEmail("");
      if (criado.senha_gerada) setSenhaGerada({ usuario: criado, sair: false });
      else toast("Administrador criado com sucesso.", "success");
      await load();
    } catch (err) {
      toast(apiErrorMessage(err, "Erro ao criar administrador."), "error");
    } finally {
      setSaving(false);
    }
  };

  const handleToggleAtivo = async (u: Usuario) => {
    const acao = u.ativo ? "desativar" : "ativar";
    const msg = u.ativo
      ? `Desativar o administrador "${u.nome}"? Ele não conseguirá mais acessar a plataforma.`
      : `Ativar o administrador "${u.nome}"?`;

    if (!(await confirmar({
      title: u.ativo ? "Desativar administrador" : "Ativar administrador",
      message: msg,
      confirmLabel: u.ativo ? "Desativar" : "Ativar",
      variant: u.ativo ? "danger" : "info",
    }))) return;

    setTogglingId(u.id);
    try {
      await updateSuperAdmin(u.id, { ativo: !u.ativo });
      toast(`Administrador ${u.ativo ? "desativado" : "ativado"}.`, "success");
      await load();
    } catch (err) {
      toast(apiErrorMessage(err, `Erro ao ${acao} administrador.`), "error");
    } finally {
      setTogglingId(null);
    }
  };

  const handleExcluir = async (u: Usuario) => {
    if (!(await confirmar({
      title: "Excluir administrador",
      message: `Excluir o administrador "${u.nome}" (${u.email})? Ele perde o acesso à plataforma e o cadastro some de vez. Para só bloquear o acesso, use Desativar.`,
      confirmLabel: "Excluir",
      variant: "danger",
    }))) return;

    setExcluindoId(u.id);
    try {
      await excluirUsuario(u.id);
      toast("Administrador excluído.", "success");
      await load();
    } catch (err) {
      toast(apiErrorMessage(err, "Erro ao excluir administrador."), "error");
    } finally {
      setExcluindoId(null);
    }
  };

  const abrirEditar = (u: Usuario) => {
    setEditingAdmin(u);
    setEditNome(u.nome);
    setEditEmail(u.email);
    setEditRedefinir(false);
  };

  const handleEditar = async (e: FormEvent) => {
    e.preventDefault();
    if (!editingAdmin) return;
    const nomeTrim = editNome.trim();
    const emailTrim = editEmail.trim().toLowerCase();
    if (!nomeTrim || !emailTrim) {
      toast("Nome e e-mail são obrigatórios.", "error");
      return;
    }
    const emailMudou = emailTrim !== editingAdmin.email.trim().toLowerCase();

    const editouProprio = editingAdmin.id === me?.usuario.id;
    setEditSaving(true);
    try {
      const atualizado = await updateSuperAdmin(editingAdmin.id, {
        nome: nomeTrim,
        email: emailMudou ? emailTrim : undefined,
        redefinir_senha: editRedefinir || undefined,
      });
      setEditingAdmin(null);
      if (atualizado.senha_gerada) {
        // Com o próprio usuário, a sessão cai: mostra a senha e sai ao fechar
        setSenhaGerada({ usuario: atualizado, sair: editouProprio });
        if (!editouProprio) await load();
        return;
      }
      toast("Administrador atualizado com sucesso.", "success");
      await load();
      if (editouProprio) void recarregarMe();
    } catch (err) {
      toast(apiErrorMessage(err, "Erro ao atualizar administrador."), "error");
    } finally {
      setEditSaving(false);
    }
  };

  return (
    <div className="card" style={{ marginTop: 32 }}>
      <div
        style={{
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          flexWrap: "wrap",
          gap: 12,
          marginBottom: 16,
        }}
      >
        <div>
          <h3
            style={{
              fontSize: 16,
              fontWeight: 600,
              color: "var(--text-primary)",
              margin: "0 0 4px 0",
            }}
          >
            Administradores da plataforma
          </h3>
          <p
            className="text-xs text-muted"
            style={{ margin: 0, maxWidth: 640, lineHeight: 1.4 }}
          >
            Entram com e-mail e senha e veem todas as contas. A senha única de
            administrador (Configurações) continua valendo.
          </p>
        </div>
        <button
          type="button"
          className="btn btn-primary btn-sm"
          onClick={() => {
            setNome("");
            setEmail("");
            setShowNovo(true);
          }}
        >
          <Plus size={14} style={{ flexShrink: 0 }} /> Novo administrador
        </button>
      </div>

      {loading ? (
        <div className="loading-state">
          <div className="spinner" />
        </div>
      ) : error && superAdmins.length === 0 ? (
        <div className="empty-state">
          <div>{error}</div>
          <button
            type="button"
            className="btn btn-secondary mt-2"
            onClick={() => {
              setLoading(true);
              load();
            }}
          >
            Tentar novamente
          </button>
        </div>
      ) : superAdmins.length === 0 ? (
        <div className="empty-state">
          <div>Nenhum administrador cadastrado.</div>
        </div>
      ) : (
        <div className="table-wrap">
          <table className="tabela-cartoes">
            <thead>
              <tr>
                <th>Nome</th>
                <th>E-mail</th>
                <th>Situação</th>
                <th>Último acesso</th>
                <th style={{ width: 132 }}>Ações</th>
              </tr>
            </thead>
            <tbody>
              {superAdmins.map((u) => (
                <tr key={u.id}>
                  <td style={{ fontWeight: 600, color: "var(--text-primary)" }}>
                    {u.nome}
                  </td>
                  <td>{u.email}</td>
                  <td>
                    {u.ativo ? (
                      <span className="badge ok">Ativo</span>
                    ) : (
                      <span className="badge muted">Inativo</span>
                    )}
                  </td>
                  <td className="text-secondary text-sm">
                    {fmtDate(u.ultimo_login, { empty: "Nunca" })}
                  </td>
                  <td>
                    <div className="flex gap-2">
                      <button
                        type="button"
                        className="btn-icon"
                        title="Editar administrador"
                        onClick={() => abrirEditar(u)}
                      >
                        <Edit2 size={15} style={{ flexShrink: 0 }} />
                      </button>
                      <button
                        type="button"
                        className="btn-icon"
                        title={u.ativo ? "Desativar administrador" : "Ativar administrador"}
                        disabled={togglingId === u.id}
                        onClick={() => handleToggleAtivo(u)}
                        style={
                          u.ativo
                            ? { color: "var(--err)" }
                            : { color: "var(--ok)" }
                        }
                      >
                        {u.ativo ? (
                          <UserX size={15} style={{ flexShrink: 0 }} />
                        ) : (
                          <UserCheck size={15} style={{ flexShrink: 0 }} />
                        )}
                      </button>
                      {u.id !== me?.usuario.id && (
                        <button
                          type="button"
                          className="btn-icon"
                          title="Excluir administrador"
                          aria-label={`Excluir administrador ${u.nome}`}
                          disabled={excluindoId === u.id}
                          onClick={() => handleExcluir(u)}
                          style={{ color: "var(--err)" }}
                        >
                          <Trash2 size={15} style={{ flexShrink: 0 }} />
                        </button>
                      )}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {showNovo && (
        <Modal
          title="Novo administrador da plataforma"
          onClose={() => {
            if (!saving) setShowNovo(false);
          }}
          width={480}
        >
          <form onSubmit={handleCriar}>
            <div className="form-group">
              <label className="form-label">Nome *</label>
              <input
                type="text"
                className="form-input"
                placeholder="Nome completo"
                value={nome}
                onChange={(e) => setNome(e.target.value)}
                required
              />
            </div>
            <div className="form-group">
              <label className="form-label">E-mail *</label>
              <input
                type="email"
                className="form-input"
                placeholder="admin@empresa.com.br"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                required
              />
            </div>
            <div className="text-xs text-muted" style={{ marginBottom: 12 }}>
              A senha é gerada automaticamente: ela aparece uma vez ao criar e vai para o e-mail do administrador, que
              cria uma senha nova no primeiro acesso.
            </div>
            <div
              className="flex gap-3 mt-4"
              style={{ justifyContent: "flex-end" }}
            >
              <button
                type="button"
                className="btn btn-secondary"
                onClick={() => setShowNovo(false)}
                disabled={saving}
              >
                Cancelar
              </button>
              <button
                type="submit"
                className="btn btn-primary"
                disabled={saving}
              >
                {saving ? (
                  <span className="spinner spinner-sm" />
                ) : (
                  "Criar administrador"
                )}
              </button>
            </div>
          </form>
        </Modal>
      )}

      {editingAdmin && (
        <Modal
          title="Editar administrador da plataforma"
          onClose={() => {
            if (!editSaving) setEditingAdmin(null);
          }}
          width={480}
        >
          <form onSubmit={handleEditar}>
            <div className="form-group">
              <label className="form-label">Nome *</label>
              <input
                type="text"
                className="form-input"
                placeholder="Nome completo"
                value={editNome}
                onChange={(e) => setEditNome(e.target.value)}
                required
              />
            </div>
            <div className="form-group">
              <label className="form-label">E-mail *</label>
              <input
                type="email"
                className="form-input"
                placeholder="admin@empresa.com.br"
                value={editEmail}
                onChange={(e) => setEditEmail(e.target.value)}
                required
              />
              {editEmail.trim().toLowerCase() !== editingAdmin.email.trim().toLowerCase() && (
                <div className="text-xs" style={{ marginTop: 4, color: "var(--warn)" }}>
                  Ao trocar o e-mail, o sistema gera uma senha provisória nova e a envia ao novo e-mail.
                </div>
              )}
            </div>
            <div className="form-group">
              <label style={{ display: "flex", alignItems: "center", gap: 8, cursor: "pointer" }}>
                <input type="checkbox" checked={editRedefinir} onChange={(e) => setEditRedefinir(e.target.checked)} />
                <span className="text-sm">Redefinir a senha (gera uma senha provisória e envia por e-mail)</span>
              </label>
            </div>
            <div
              className="flex gap-3 mt-4"
              style={{ justifyContent: "flex-end" }}
            >
              <button
                type="button"
                className="btn btn-secondary"
                onClick={() => setEditingAdmin(null)}
                disabled={editSaving}
              >
                Cancelar
              </button>
              <button
                type="submit"
                className="btn btn-primary"
                disabled={editSaving}
              >
                {editSaving ? (
                  <span className="spinner spinner-sm" />
                ) : (
                  "Salvar"
                )}
              </button>
            </div>
          </form>
        </Modal>
      )}
      {senhaGerada && (
        <SenhaGeradaModal
          nome={senhaGerada.usuario.nome}
          email={senhaGerada.usuario.email}
          senha={senhaGerada.usuario.senha_gerada || ""}
          emailEnviado={senhaGerada.usuario.email_enviado}
          onClose={() => {
            const sair = senhaGerada.sair;
            setSenhaGerada(null);
            if (sair) logout();
          }}
        />
      )}
    </div>
  );
}

export default function ContasPage() {
  const navigate = useNavigate();
  const { toast } = useToast();
  const { escolherConta } = useAuth();

  const [contas, setContas] = useState<Conta[]>([]);
  const [planos, setPlanos] = useState<Plano[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);

  // Modais
  const [showPlanosModal, setShowPlanosModal] = useState(false);
  const [showNovoContaModal, setShowNovoContaModal] = useState(false);
  const [savingNovo, setSavingNovo] = useState(false);
  // Conta nova: senha provisória do primeiro administrador (mostrada uma vez; ao fechar, abre a conta)
  const [senhaNovaConta, setSenhaNovaConta] = useState<{ contaId: string; nome: string; email: string; senha: string; enviado?: boolean | null } | null>(null);

  // Filtros
  // Também no endereço da página (link compartilhável; voltar não perde o filtro)
  const [searchParams] = useSearchParams();
  const [busca, setBusca] = useState(() => lerFiltro(searchParams, "q"));
  const [situacaoFilter, setSituacaoFilter] = useState<
    "TODAS" | "EM_DIA" | "VENCENDO" | "BLOQUEADAS"
  >(() => {
    const v = lerFiltro(searchParams, "situacao", "TODAS");
    return v === "EM_DIA" || v === "VENCENDO" || v === "BLOQUEADAS" ? v : "TODAS";
  });
  const [tipoFilter, setTipoFilter] = useState<
    "TODOS" | "INTEGRADOR" | "CLIENTE_FINAL"
  >(() => {
    const v = lerFiltro(searchParams, "tipo", "TODOS");
    return v === "INTEGRADOR" || v === "CLIENTE_FINAL" ? v : "TODOS";
  });
  useFiltrosNaUrl({ q: busca.trim(), situacao: situacaoFilter, tipo: tipoFilter }, { situacao: "TODAS", tipo: "TODOS" });

  const loadDados = useCallback(async () => {
    try {
      setLoadError(null);
      const [contasData, planosData] = await Promise.all([
        fetchContas(),
        fetchPlanos(),
      ]);
      setContas(contasData);
      setPlanos(planosData);
    } catch (err) {
      setLoadError(apiErrorMessage(err, "Erro ao carregar dados de contas."));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadDados();
  }, [loadDados]);

  const handleCreateConta = async (
    dados: NovaContaPayload | Partial<EditarContaPayload>
  ) => {
    setSavingNovo(true);
    try {
      const payload = dados as NovaContaPayload;
      const nova = await createConta(payload);
      toast("Conta criada.", "success");
      setShowNovoContaModal(false);
      if (nova.admin_senha_gerada) {
        setSenhaNovaConta({ contaId: nova.id, nome: payload.admin.nome, email: payload.admin.email,
          senha: nova.admin_senha_gerada, enviado: nova.admin_email_enviado });
      } else {
        navigate(`/contas/${nova.id}`);
      }
    } catch (err) {
      toast(apiErrorMessage(err, "Erro ao criar conta."), "error");
    } finally {
      setSavingNovo(false);
    }
  };

  // Contagens para os stat-cards
  const totalContas = contas.length;

  const vencendo15Dias = useMemo(() => {
    return contas.filter((c) => {
      if (c.bloqueada || c.status === "VENCIDA" || c.status === "SUSPENSA") {
        return false;
      }
      if (c.status === "AVISO" || c.status === "CRITICO") return true;
      if (
        c.dias_restantes !== null &&
        c.dias_restantes >= 0 &&
        c.dias_restantes <= 15
      ) {
        return true;
      }
      return false;
    }).length;
  }, [contas]);

  const bloqueadasCount = useMemo(() => {
    return contas.filter(
      (c) => c.bloqueada || c.status === "VENCIDA" || c.status === "SUSPENSA"
    ).length;
  }, [contas]);

  // Filtragem e ordenação
  const contasFiltradas = useMemo(() => {
    const termo = busca.trim().toLowerCase();

    return contas
      .filter((c) => {
        // Busca textual
        if (termo) {
          const matchNome = c.nome.toLowerCase().includes(termo);
          const matchDoc = c.documento
            ? c.documento.toLowerCase().includes(termo)
            : false;
          if (!matchNome && !matchDoc) return false;
        }

        // Filtro por situação
        if (situacaoFilter === "EM_DIA") {
          if (c.status !== "OK" && c.status !== "VITALICIA") return false;
        } else if (situacaoFilter === "VENCENDO") {
          if (c.status !== "AVISO" && c.status !== "CRITICO") return false;
        } else if (situacaoFilter === "BLOQUEADAS") {
          if (!c.bloqueada && c.status !== "VENCIDA" && c.status !== "SUSPENSA") {
            return false;
          }
        }

        // Filtro por tipo
        if (tipoFilter !== "TODOS") {
          if (c.tipo !== tipoFilter) return false;
        }

        return true;
      })
      .sort((a, b) => {
        // 1. Bloqueadas primeiro
        const aBloq =
          a.bloqueada || a.status === "VENCIDA" || a.status === "SUSPENSA";
        const bBloq =
          b.bloqueada || b.status === "VENCIDA" || b.status === "SUSPENSA";
        if (aBloq && !bBloq) return -1;
        if (!aBloq && bBloq) return 1;

        // 2. Dias restantes crescente (null / vitalícia por último)
        const aDias = a.dias_restantes !== null ? a.dias_restantes : 9999999;
        const bDias = b.dias_restantes !== null ? b.dias_restantes : 9999999;
        if (aDias !== bDias) {
          return aDias - bDias;
        }

        // 3. Ordem alfabética pelo nome
        return a.nome.localeCompare(b.nome, "pt-BR");
      });
  }, [contas, busca, situacaoFilter, tipoFilter]);

  return (
    <>
      <div className="page-header">
        <div>
          <h1 className="page-title">Contas</h1>
          <p className="page-subtitle">
            {loading ? "Carregando contas..." : `${contas.length} conta(s)`}
          </p>
        </div>
        <div className="flex gap-2">
          <button
            type="button"
            className="btn btn-secondary"
            onClick={() => setShowPlanosModal(true)}
          >
            <SlidersHorizontal size={15} style={{ flexShrink: 0 }} /> Planos
          </button>
          <button
            type="button"
            className="btn btn-primary"
            onClick={() => setShowNovoContaModal(true)}
          >
            <Plus size={15} style={{ flexShrink: 0 }} /> Nova conta
          </button>
        </div>
      </div>

      {/* Resumo de Contas */}
      <div className="stats-grid" style={{ marginBottom: 20 }}>
        <div className="stat-card cyan">
          <div className="stat-label">Total de contas</div>
          <div className="stat-value cyan">{loading ? "—" : totalContas}</div>
          <Building2
            size={28}
            className="stat-icon"
            color="var(--cyan)"
            style={{ flexShrink: 0 }}
          />
        </div>
        <div className="stat-card yellow">
          <div className="stat-label">Vencendo em até 15 dias</div>
          <div className="stat-value yellow">
            {loading ? "—" : vencendo15Dias}
          </div>
          <Calendar
            size={28}
            className="stat-icon"
            color="var(--warn)"
            style={{ flexShrink: 0 }}
          />
        </div>
        <div className="stat-card red">
          <div className="stat-label">Bloqueadas</div>
          <div className="stat-value red">
            {loading ? "—" : bloqueadasCount}
          </div>
          <ShieldAlert
            size={28}
            className="stat-icon"
            color="var(--err)"
            style={{ flexShrink: 0 }}
          />
        </div>
      </div>

      {/* Barra de Filtros */}
      <div className="filters-bar" style={{ flexWrap: "wrap", marginBottom: 16 }}>
        <div style={{ position: "relative", minWidth: 240, flex: "1 1 240px" }}>
          <Search
            size={14}
            style={{
              position: "absolute",
              left: 10,
              top: "50%",
              transform: "translateY(-50%)",
              color: "var(--text-muted)",
              pointerEvents: "none",
              flexShrink: 0,
            }}
          />
          <input
            type="text"
            className="form-input"
            style={{ paddingLeft: 30 }}
            placeholder="Buscar por nome ou documento..."
            value={busca}
            onChange={(e) => setBusca(e.target.value)}
          />
        </div>

        <select
          className="form-input"
          value={situacaoFilter}
          onChange={(e) =>
            setSituacaoFilter(
              e.target.value as "TODAS" | "EM_DIA" | "VENCENDO" | "BLOQUEADAS"
            )
          }
          style={{ width: "auto" }}
          title="Filtrar por situação"
        >
          <option value="TODAS">Todas as situações</option>
          <option value="EM_DIA">Em dia (OK, Sem validade)</option>
          <option value="VENCENDO">Vencendo (Aviso, Crítico)</option>
          <option value="BLOQUEADAS">Bloqueadas (Vencida, Suspensa)</option>
        </select>

        <select
          className="form-input"
          value={tipoFilter}
          onChange={(e) =>
            setTipoFilter(
              e.target.value as "TODOS" | "INTEGRADOR" | "CLIENTE_FINAL"
            )
          }
          style={{ width: "auto" }}
          title="Filtrar por tipo"
        >
          <option value="TODOS">Todos os tipos</option>
          <option value="INTEGRADOR">Integrador</option>
          <option value="CLIENTE_FINAL">Cliente final</option>
        </select>
      </div>

      {/* Tabela de Contas */}
      {loading ? (
        <div className="loading-state">
          <div className="spinner" />
        </div>
      ) : loadError && contas.length === 0 ? (
        <div className="empty-state">
          <div>{loadError}</div>
          <button
            type="button"
            className="btn btn-secondary mt-2"
            onClick={() => {
              setLoading(true);
              loadDados();
            }}
          >
            Tentar novamente
          </button>
        </div>
      ) : contasFiltradas.length === 0 ? (
        <div className="empty-state">
          <div>Nenhuma conta encontrada com os filtros selecionados.</div>
          {contas.length === 0 && (
            <button
              type="button"
              className="btn btn-primary mt-2"
              onClick={() => setShowNovoContaModal(true)}
            >
              <Plus size={14} style={{ flexShrink: 0 }} /> Criar nova conta
            </button>
          )}
        </div>
      ) : (
        <div className="table-wrap">
          <table className="tabela-cartoes">
            <thead>
              <tr>
                <th>Conta</th>
                <th>Tipo</th>
                <th>Plano</th>
                <th>Validade</th>
                <th>Situação</th>
                <th>Máquinas</th>
                <th>Usuários</th>
                <th style={{ width: 80 }}>Ações</th>
              </tr>
            </thead>
            <tbody>
              {contasFiltradas.map((c) => (
                <tr
                  key={c.id}
                  onClick={() => navigate(`/contas/${c.id}`)}
                  style={{ cursor: "pointer" }}
                >
                  <td>
                    <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                      <Link
                        to={`/contas/${c.id}`}
                        onClick={(e) => e.stopPropagation()}
                        style={{
                          fontWeight: 600,
                          color: "var(--text-primary)",
                        }}
                      >
                        {c.nome}
                      </Link>
                      {c.plataforma && (
                        <span className="badge muted">Plataforma</span>
                      )}
                    </div>
                    {c.documento && (
                      <div className="text-xs text-muted" style={{ marginTop: 2 }}>
                        {c.documento}
                      </div>
                    )}
                  </td>
                  <td>{TIPO_CONTA_LABEL[c.tipo] ?? c.tipo}</td>
                  <td>{c.plano_nome ?? "—"}</td>
                  <td>{textoValidade(c)}</td>
                  <td>
                    <StatusContaBadge status={c.status} />
                  </td>
                  <td>{c.total_maquinas}</td>
                  <td>{c.total_usuarios}</td>
                  <td>
                    <button
                      type="button"
                      className="btn-icon"
                      title="Entrar na conta"
                      onClick={(e) => {
                        e.stopPropagation();
                        escolherConta(c.id);
                      }}
                    >
                      <LogIn size={15} style={{ flexShrink: 0 }} />
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {/* Seção Super Administradores da Plataforma */}
      <SuperAdminsSection />

      {/* Modal Planos */}
      {showPlanosModal && (
        <PlanosModal
          onClose={() => setShowPlanosModal(false)}
          onChanged={() => {
            loadDados();
          }}
        />
      )}

      {/* Modal Nova Conta */}
      {showNovoContaModal && (
        <ContaFormModal
          modo="criar"
          planos={planos}
          saving={savingNovo}
          onSave={handleCreateConta}
          onClose={() => setShowNovoContaModal(false)}
        />
      )}

      {senhaNovaConta && (
        <SenhaGeradaModal
          nome={senhaNovaConta.nome}
          email={senhaNovaConta.email}
          senha={senhaNovaConta.senha}
          emailEnviado={senhaNovaConta.enviado}
          onClose={() => {
            const id = senhaNovaConta.contaId;
            setSenhaNovaConta(null);
            navigate(`/contas/${id}`);
          }}
        />
      )}
    </>
  );
}
