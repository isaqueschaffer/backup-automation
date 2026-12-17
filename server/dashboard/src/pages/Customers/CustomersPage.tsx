import { useCallback, useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { fetchCustomers, createCustomer, deleteCustomer } from "../../api/client";
import { Customer } from "../../api/types";
import { useToast } from "../../components/Toast";
import { useConfirm } from "../../components/ConfirmDialog";
import { fmtDate } from "../../utils/date";
import { agendaDosCampos, camposDaAgenda, fmtAgendaCurta } from "../../utils/agenda";
import { apiErrorMessage } from "../../utils/errors";
import { Plus, Trash2, Eye, FileBarChart } from "lucide-react";
import HealthBadge, { QueueBadge } from "./components/HealthBadge";
import CustomerFormModal, { CustomerForm, emptyCustomerForm, parseEmailList } from "./components/CustomerFormModal";
import RelatorioPeriodoModal from "./components/RelatorioPeriodoModal";
import { useRotulos, useSomenteLeitura } from "../../contexts/AuthContext";

// Lista plana de Clientes: um clique abre o detalhe (/clientes/:id)
export default function CustomersPage() {
  const { singular, plural, singularMin, pluralMin } = useRotulos();
  const somenteLeitura = useSomenteLeitura("clientes");
  const [customers, setCustomers] = useState<Customer[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadFailed, setLoadFailed] = useState(false);
  const [showCreate, setShowCreate] = useState(false);
  const [saving, setSaving] = useState(false);
  const [showRelatorio, setShowRelatorio] = useState(false);
  const navigate = useNavigate();
  const { toast } = useToast();
  const confirmar = useConfirm();

  const load = useCallback(() =>
    fetchCustomers()
      .then((c) => { setCustomers(c); setLoadFailed(false); })
      .catch(() => { setLoadFailed(true); toast(`Erro ao carregar ${pluralMin}.`, "error"); })
      .finally(() => setLoading(false)),
  [pluralMin, toast]);

  useEffect(() => {
    load();
    // Polling silencioso para refletir status da fila e das máquinas
    const interval = setInterval(() => {
      fetchCustomers().then(setCustomers).catch(() => { /* tenta de novo no próximo ciclo */ });
    }, 10000);
    return () => clearInterval(interval);
  }, [load]);

  const handleCreate = async (form: CustomerForm) => {
    if (!form.name.trim()) { toast("Nome obrigatório.", "error"); return; }
    setSaving(true);
    try {
      const c = await createCustomer({
        name: form.name.trim(),
        description: form.description.trim() || undefined,
        ...camposDaAgenda(agendaDosCampos(form)),
        email_to: parseEmailList(form.email_to),
        email_incluir_saude: form.email_incluir_saude,
        backup_sob_demanda: form.backup_sob_demanda,
        active: true,
        zip_password: form.password_mode === "custom" && form.zip_password?.trim() ? form.zip_password.trim() : undefined,
      });
      toast(`${singular} criado!`, "success");
      setShowCreate(false);
      navigate(`/clientes/${c.id}`);
    } catch (e) { toast(apiErrorMessage(e, `Erro ao criar ${singularMin}.`), "error"); }
    finally { setSaving(false); }
  };

  const handleDelete = async (c: Customer) => {
    const msg = c.machines_total > 0
      ? `Excluir o ${singularMin} "${c.name}"?\nAs ${c.machines_total} máquina(s) dele continuam cadastradas, mas ficarão sem ${singularMin}.`
      : `Excluir o ${singularMin} "${c.name}"?`;
    if (!(await confirmar({
      title: `Excluir ${singularMin}`,
      message: msg,
      confirmLabel: "Excluir",
      variant: "danger",
    }))) return;
    try {
      await deleteCustomer(c.id);
      toast(`${singular} excluído.`, "success");
      load();
    } catch (e) { toast(apiErrorMessage(e, `Erro ao excluir ${singularMin}.`), "error"); }
  };

  return (
    <>
      <div className="page-header">
        <div>
          <h1 className="page-title">{plural}</h1>
          <p className="page-subtitle">{customers.length} {singularMin}(s) cadastrado(s)</p>
        </div>
        <div className="flex gap-2">
          <button className="btn btn-secondary" onClick={() => setShowRelatorio(true)} disabled={!customers.length}
            title="Relatório em PDF com o histórico dos clientes e máquinas que você escolher, no período escolhido">
            <FileBarChart size={15} /> Relatório
          </button>
          {!somenteLeitura && (
            <button className="btn btn-primary" onClick={() => setShowCreate(true)}>
              <Plus size={15} /> Novo {singular}
            </button>
          )}
        </div>
      </div>

      {loading ? (
        <div className="loading-state"><div className="spinner" /></div>
      ) : loadFailed && customers.length === 0 ? (
        <div className="empty-state">
          <div>Não foi possível carregar os {pluralMin}.</div>
          <button className="btn btn-secondary mt-2" onClick={() => { setLoading(true); load(); }}>Tentar novamente</button>
        </div>
      ) : customers.length === 0 ? (
        <div className="empty-state">
          <div className="empty-icon">🏢</div>
          <div>Nenhum {singularMin} cadastrado.</div>
          {!somenteLeitura && (
            <button className="btn btn-primary mt-2" onClick={() => setShowCreate(true)}>Cadastrar agora</button>
          )}
        </div>
      ) : (
        <div className="table-wrap">
          <table className="tabela-cartoes">
            <thead>
              <tr>
                <th>{singular}</th>
                <th>Saúde</th>
                <th>Máquinas online</th>
                <th>Horário diário</th>
                <th>Último backup</th>
                <th>Ações</th>
              </tr>
            </thead>
            <tbody>
              {customers.map(c => (
                <tr key={c.id} style={{ cursor: "pointer" }} onClick={() => navigate(`/clientes/${c.id}`)}>
                  <td>
                    <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                      <Link to={`/clientes/${c.id}`} onClick={e => e.stopPropagation()}
                        style={{ fontWeight: 600, color: "var(--text-primary)" }}>{c.name}</Link>
                      {c.queue_active && <QueueBadge />}
                    </div>
                    {c.description && <div className="text-xs text-muted" style={{ marginTop: 2 }}>{c.description}</div>}
                  </td>
                  <td><HealthBadge health={c.health} /></td>
                  <td>
                    <span style={{ fontWeight: 600, color: c.machines_total === 0 ? "var(--text-muted)" : c.machines_online > 0 ? "var(--ok)" : "var(--err)" }}>
                      {c.machines_online}/{c.machines_total}
                    </span>
                  </td>
                  <td className="text-secondary">{fmtAgendaCurta(agendaDosCampos(c))}</td>
                  <td className="text-secondary text-sm">{fmtDate(c.last_backup_at)}</td>
                  <td onClick={e => e.stopPropagation()}>
                    <div className="flex gap-2">
                      <button className="btn-icon" title={`Abrir ${singularMin}`} onClick={() => navigate(`/clientes/${c.id}`)}>
                        <Eye size={14} />
                      </button>
                      {!somenteLeitura && (
                        <button className="btn-icon" title={`Excluir ${singularMin}`} style={{ color: "var(--err)" }} onClick={() => handleDelete(c)}>
                          <Trash2 size={14} />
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

      {showCreate && (
        <CustomerFormModal
          title={`Novo ${singular}`}
          initial={emptyCustomerForm()}
          saving={saving}
          onSave={handleCreate}
          onClose={() => setShowCreate(false)}
        />
      )}
      {showRelatorio && <RelatorioPeriodoModal customers={customers} onClose={() => setShowRelatorio(false)} />}
    </>
  );
}
