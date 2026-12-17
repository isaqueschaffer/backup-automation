import { useAutoAtualizar } from "../../utils/useAutoAtualizar";
import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import {
  fetchMachines, fetchCustomers, createMachine, deleteMachine, restartAgentAll, triggerBackupAll, fetchInventarioHardware,
} from "../../api/client";
import { Customer, Machine } from "../../api/types";
import StatusBadge from "../../components/StatusBadge";
import { useToast } from "../../components/Toast";
import { useConfirm } from "../../components/ConfirmDialog";
import { fmtDate } from "../../utils/date";
import { agendaDosCampos, camposDaAgenda, fmtAgenda, fmtAgendaCurta } from "../../utils/agenda";
import { apiErrorMessage } from "../../utils/errors";
import { lerFiltro, useFiltrosNaUrl } from "../../utils/filtrosNaUrl";
import { Plus, Trash2, Eye, RotateCcw, Play, FileSpreadsheet } from "lucide-react";
import { exportarInventario } from "./inventario";
import MenuAcoes from "../../components/MenuAcoes";
import NewMachineModal, { NewMachineForm } from "./components/NewMachineModal";
import NewMachineKeyModal from "./components/NewMachineKeyModal";
import { useRotulos, useSomenteLeitura } from "../../contexts/AuthContext";

const NO_CUSTOMER = "__none__";

// Mesmo critério do selo da coluna Status
const statusDaMaquina = (m: Machine) => (!m.active ? "DESATIVADO" : m.is_online ? "ONLINE" : "OFFLINE");

export default function MachinesPage() {
  const { singular, singularMin } = useRotulos();
  const somenteLeitura = useSomenteLeitura("maquinas");
  const semAgentes = useSomenteLeitura("agentes");
  const semBackups = useSomenteLeitura("backups");
  const [machines, setMachines] = useState<Machine[]>([]);
  const [customers, setCustomers] = useState<Customer[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadFailed, setLoadFailed] = useState(false);
  const [searchParams] = useSearchParams();
  const [customerFilter, setCustomerFilter] = useState(() => lerFiltro(searchParams, "cliente")); // "" = todos
  const [statusFilter, setStatusFilter] = useState(() => lerFiltro(searchParams, "status"));
  const [backupFilter, setBackupFilter] = useState(() => lerFiltro(searchParams, "backup"));
  useFiltrosNaUrl({ cliente: customerFilter, status: statusFilter, backup: backupFilter });
  const [showCreate, setShowCreate] = useState(false);
  const [newKey, setNewKey] = useState<{ id: string; name: string; api_key: string } | null>(null);
  const [saving, setSaving] = useState(false);
  const [bulkBusy, setBulkBusy] = useState(false);
  const [exportando, setExportando] = useState(false);
  const navigate = useNavigate();
  const { toast } = useToast();
  const confirmar = useConfirm();

  const load = useCallback(() => {
    fetchMachines()
      .then((m) => { setMachines(m); setLoadFailed(false); })
      .catch(() => { setLoadFailed(true); toast("Erro ao carregar máquinas.", "error"); })
      .finally(() => setLoading(false));
    fetchCustomers().then(setCustomers).catch(() => { /* filtro fica só com "Todos"/"Sem cliente" */ });
  }, [toast]);
  useEffect(() => { load(); }, [load]);
  // Atualização silenciosa (status online/backup das máquinas); falha tenta de novo no próximo ciclo
  useAutoAtualizar(() => {
    fetchMachines().then((m) => { setMachines(m); setLoadFailed(false); }).catch(() => {});
  }, 15000);

  const visible = useMemo(() => machines.filter(m =>
    (!customerFilter || (customerFilter === NO_CUSTOMER ? !m.customer_id : m.customer_id === customerFilter))
    && (!statusFilter || statusDaMaquina(m) === statusFilter)
    && (!backupFilter || m.last_backup_status === backupFilter),
  ), [machines, customerFilter, statusFilter, backupFilter]);

  const handleCreate = async (form: NewMachineForm) => {
    if (!form.name.trim()) { toast("Nome obrigatório.", "error"); return; }
    const customer = customers.find(c => c.id === form.customer_id);
    setSaving(true);
    try {
      const data = await createMachine({
        name: form.name.trim(),
        ...camposDaAgenda(customer ? agendaDosCampos(customer) : form.agenda),
        email_to: form.email_to.split(",").map(e => e.trim()).filter(Boolean),
        zip_password: form.zip_password || undefined,
        agente_tipo: form.agente_tipo,
        active: true,
        ...(customer ? { customer_id: customer.id } : { email_incluir_saude: form.email_incluir_saude }),
      });
      setNewKey({ id: data.id, name: data.name, api_key: data.api_key || "" });
      setShowCreate(false);
      load();
    } catch (e) { toast(apiErrorMessage(e, "Erro ao criar máquina."), "error"); }
    finally { setSaving(false); }
  };

  const handleDelete = async (m: Machine) => {
    if (!(await confirmar({
      title: "Excluir máquina",
      message: `Excluir a máquina "${m.name}"? Todos os equipamentos e backups dela serão perdidos.`,
      confirmLabel: "Excluir",
      variant: "danger",
    }))) return;
    try {
      await deleteMachine(m.id);
      toast("Máquina excluída.", "success");
      load();
    } catch (e) { toast(apiErrorMessage(e, "Erro ao excluir máquina."), "error"); }
  };

  const handleBulk = async (action: "restart" | "backup") => {
    const online = machines.filter(m => m.active && m.is_online).length;
    const texto = action === "restart" ? "Reiniciar o agente" : "Iniciar o backup";
    if (!(await confirmar({
      title: action === "restart" ? "Reiniciar agentes" : "Iniciar backups",
      message: `${texto} de ${online} máquina(s) online?\nMáquinas offline serão ignoradas.`,
      confirmLabel: action === "restart" ? "Reiniciar" : "Iniciar backup",
      variant: action === "restart" ? "warning" : "info",
    }))) return;
    setBulkBusy(true);
    try {
      const r = action === "restart" ? await restartAgentAll() : await triggerBackupAll();
      toast(`${action === "restart" ? "Reinício" : "Backup"} solicitado para ${r.queued} máquina(s)` +
        (r.skipped_offline ? ` (${r.skipped_offline} offline ignorada(s)).` : "."), "success");
      load();
    } catch { toast("Erro ao enviar o comando em massa.", "error"); }
    finally { setBulkBusy(false); }
  };

  // Inventário de hardware em planilha; respeita o filtro da tela
  const handleExportar = async () => {
    setExportando(true);
    try {
      const filtro = customerFilter && customerFilter !== NO_CUSTOMER ? { cliente: customerFilter } : undefined;
      const { maquinas } = await fetchInventarioHardware(filtro);
      const ids = new Set(visible.map((m) => m.id));
      const fichas = maquinas.filter((f) => ids.has(f.machine_id));
      await exportarInventario(fichas, singular);
      const sem = fichas.filter((f) => f.sem_dados).length;
      toast(`Planilha com ${fichas.length} máquina(s)` + (sem ? ` (${sem} ainda sem inventário).` : "."), "success");
    } catch (e) { toast(apiErrorMessage(e, "Erro ao exportar o inventário."), "error"); }
    finally { setExportando(false); }
  };

  const copyKey = (key: string) => {
    navigator.clipboard.writeText(key).then(
      () => toast("Copiado!", "success"),
      () => toast("Não foi possível copiar.", "error"),
    );
  };

  return (
    <>
      <div className="page-header">
        <div>
          <h1 className="page-title">Máquinas</h1>
          <p className="page-subtitle">
            {machines.length} máquina(s) cadastrada(s)
            {visible.length !== machines.length && ` · ${visible.length} no filtro`}
          </p>
        </div>
        <div className="flex gap-2" style={{ flexWrap: "wrap" }}>
          <button className="btn btn-secondary" onClick={handleExportar} disabled={exportando || visible.length === 0}
            title="Planilha com processador, memória, placa de vídeo, sistema e discos de cada máquina da lista">
            <FileSpreadsheet size={15} /> {exportando ? "Gerando…" : "Exportar inventário"}
          </button>
          {!semAgentes && (
            <button className="btn btn-secondary" onClick={() => handleBulk("restart")} disabled={bulkBusy}
              title="Reinicia o agente de todas as máquinas online">
              <RotateCcw size={15} /> Reiniciar todas
            </button>
          )}
          {!semBackups && (
            <button className="btn btn-secondary" onClick={() => handleBulk("backup")} disabled={bulkBusy}
              title="Dispara o backup em todas as máquinas online">
              <Play size={15} /> Backup de todas
            </button>
          )}
          {!somenteLeitura && (
            <button className="btn btn-primary" onClick={() => setShowCreate(true)}>
              <Plus size={15} /> Nova Máquina
            </button>
          )}
        </div>
      </div>

      <div className="filters-bar">
        <select className="form-input" value={customerFilter} onChange={e => setCustomerFilter(e.target.value)}
          title={`Filtrar por ${singularMin}`}>
          <option value="">{singular}: Todos</option>
          <option value={NO_CUSTOMER}>Sem {singularMin}</option>
          {customers.map(c => <option key={c.id} value={c.id}>{c.name}</option>)}
        </select>
        <select className="form-input" value={statusFilter} onChange={e => setStatusFilter(e.target.value)}
          title="Filtrar pelo status da máquina">
          <option value="">Status: Todos</option>
          <option value="ONLINE">Online</option>
          <option value="OFFLINE">Offline</option>
          <option value="DESATIVADO">Desativada</option>
        </select>
        <select className="form-input" value={backupFilter} onChange={e => setBackupFilter(e.target.value)}
          title="Filtrar pelo resultado do último backup">
          <option value="">Último backup: Todos</option>
          <option value="OK">OK</option>
          <option value="PARTIAL">Parcial</option>
          <option value="ERROR">Erro</option>
        </select>
      </div>

      {loading ? (
        <div className="loading-state"><div className="spinner" /></div>
      ) : loadFailed && machines.length === 0 ? (
        <div className="empty-state">
          <div>Não foi possível carregar as máquinas.</div>
          <button className="btn btn-secondary mt-2" onClick={() => { setLoading(true); load(); }}>Tentar novamente</button>
        </div>
      ) : machines.length === 0 ? (
        <div className="empty-state">
          <div className="empty-icon">🖥️</div>
          <div>Nenhuma máquina cadastrada ainda.</div>
          {!somenteLeitura && (
            <button className="btn btn-primary mt-2" onClick={() => setShowCreate(true)}>Cadastrar agora</button>
          )}
        </div>
      ) : visible.length === 0 ? (
        <div className="empty-state">Nenhuma máquina para este filtro.</div>
      ) : (
        <div className="table-wrap">
          <table className="tabela-cartoes">
            <thead>
              <tr>
                <th>Máquina</th>
                <th>{singular}</th>
                <th>Status</th>
                <th>Equipamentos</th>
                <th>Horário</th>
                <th>Último backup</th>
                <th>Ações</th>
              </tr>
            </thead>
            <tbody>
              {visible.map((m) => (
                <tr key={m.id}>
                  <td>
                    <Link to={`/maquinas/${m.id}`} style={{ fontWeight: 600, color: "var(--text-primary)" }}>{m.name}</Link>
                  </td>
                  <td>
                    {m.customer_id
                      ? <Link to={`/clientes/${m.customer_id}`}>{m.customer_name || singular}</Link>
                      : <span className="text-muted">—</span>}
                  </td>
                  <td>
                    <StatusBadge status={statusDaMaquina(m)} />
                  </td>
                  <td style={{ fontWeight: 600, color: "var(--text-primary)" }}>{m.nvr_count}</td>
                  <td className="text-secondary" title={`${fmtAgenda(agendaDosCampos(m))}${m.schedule_from_customer ? ` (definida pelo ${singularMin})` : ""}`}>
                    {fmtAgendaCurta(agendaDosCampos(m))}
                  </td>
                  <td className="text-secondary text-sm">
                    <span style={{ display: "inline-flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
                      {fmtDate(m.last_backup_at, { empty: "nunca" })}
                      {m.last_backup_status && <StatusBadge status={m.last_backup_status} />}
                    </span>
                  </td>
                  <td>
                    <div className="flex gap-2">
                      <button className="btn-icon" title="Abrir máquina" onClick={() => navigate(`/maquinas/${m.id}`)}>
                        <Eye size={14} />
                      </button>
                      {/* Excluir fica no menu, não ao lado de "Abrir" em toda linha */}
                      {!somenteLeitura && (
                        <MenuAcoes compacto rotulo={`Mais ações de ${m.name}`} acoes={[
                          { rotulo: "Excluir máquina", icone: <Trash2 size={14} />, onClick: () => handleDelete(m), perigo: true },
                        ]} />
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
        <NewMachineModal
          customers={customers}
          initialCustomerId={customerFilter && customerFilter !== NO_CUSTOMER ? customerFilter : undefined}
          saving={saving}
          onSave={handleCreate}
          onClose={() => setShowCreate(false)}
        />
      )}

      {newKey && (
        <NewMachineKeyModal
          machine={newKey}
          onCopy={copyKey}
          onOpen={() => { setNewKey(null); navigate(`/maquinas/${newKey.id}`); }}
          onClose={() => setNewKey(null)}
        />
      )}
    </>
  );
}
