import { useState } from "react";
import { Plus } from "lucide-react";
import { Customer } from "../../../api/types";
import Modal from "../../../components/Modal";
import AgendaBackupCampos from "../../../components/AgendaBackupCampos";
import { AgendaBackup, agendaDosCampos, fmtAgenda, normalizarAgenda } from "../../../utils/agenda";
import { useRotulos } from "../../../contexts/AuthContext";

export interface NewMachineForm {
  name: string;
  customer_id: string; // "" = sem cliente
  agenda: AgendaBackup;
  email_to: string;
  email_incluir_saude: boolean;
  zip_password: string;
  agente_tipo: "WINDOWS" | "MIKROTIK";
}

export default function NewMachineModal({ customers, initialCustomerId, saving, onSave, onClose }: {
  customers: Customer[];
  initialCustomerId?: string;
  saving: boolean;
  onSave: (form: NewMachineForm) => void;
  onClose: () => void;
}) {
  const { singular, singularMin } = useRotulos();
  const [form, setForm] = useState<NewMachineForm>({
    name: "", customer_id: initialCustomerId || "", agenda: normalizarAgenda({ hora: 2, minuto: 0 }), email_to: "",
    email_incluir_saude: false, zip_password: "", agente_tipo: "WINDOWS",
  });
  const customer = customers.find(c => c.id === form.customer_id);

  return (
    <Modal title="Nova Máquina" onClose={onClose}>
      <div className="form-group">
        <label className="form-label">Nome da máquina *</label>
        <input className="form-input" placeholder="Ex: Servidor Loja Centro" value={form.name}
          onChange={e => setForm({ ...form, name: e.target.value })} />
      </div>
      <div className="form-group">
        <label className="form-label">Onde o agente vai rodar *</label>
        <select className="form-input" value={form.agente_tipo}
          onChange={e => setForm({ ...form, agente_tipo: e.target.value as NewMachineForm["agente_tipo"] })}>
          <option value="WINDOWS">Na própria máquina (Windows)</option>
          <option value="MIKROTIK">No MikroTik (container Linux)</option>
        </select>
        <div className="text-xs text-muted" style={{ marginTop: 4 }}>
          {form.agente_tipo === "MIKROTIK"
            ? "O agente acessa cada equipamento pelo IP dele: informe o IP em todos os equipamentos (UNM2000 e Digifort também acessam a pasta pela rede)."
            : "O agente roda na própria máquina e lê as pastas locais."}
        </div>
      </div>
      <div className="form-group">
        <label className="form-label">{singular} (opcional)</label>
        <select className="form-input" value={form.customer_id}
          onChange={e => setForm({ ...form, customer_id: e.target.value })}>
          <option value="">Sem {singularMin}</option>
          {customers.map(c => <option key={c.id} value={c.id}>{c.name}</option>)}
        </select>
      </div>
      {customer ? (
        <div className="form-group">
          <label className="form-label">Agenda do backup</label>
          <input className="form-input" disabled value={`${fmtAgenda(agendaDosCampos(customer))} — definida pelo ${singularMin} ${customer.name}`} />
          <div className="text-xs text-muted" style={{ marginTop: 4 }}>
            Máquinas de um {singularMin} herdam a agenda dele e entram no fim da fila de backup do {singularMin}. Cada
            equipamento pode ter agenda própria.
          </div>
        </div>
      ) : (
        <div className="form-group">
          <label className="form-label">Agenda do backup</label>
          <AgendaBackupCampos value={form.agenda} onChange={agenda => setForm({ ...form, agenda })} />
          <div className="text-xs text-muted" style={{ marginTop: 6 }}>
            Vale para os equipamentos da máquina; cada equipamento pode ter agenda própria.
          </div>
        </div>
      )}
      <div className="form-group">
        <label className="form-label">Destinatários de e-mail (separados por vírgula)</label>
        <input className="form-input" placeholder="ti@empresa.com, gestor@empresa.com"
          value={form.email_to} onChange={e => setForm({ ...form, email_to: e.target.value })} />
        {customer ? (
          <div style={{ marginTop: 10 }}>
            <label style={{ display: "flex", alignItems: "center", gap: 8, cursor: "not-allowed", fontSize: 13, fontWeight: 500, color: "var(--text-secondary)" }}>
              <input
                type="checkbox"
                checked={Boolean(customer.email_incluir_saude)}
                disabled
              />
              <span>Incluir dados de saúde dos equipamentos no e-mail</span>
            </label>
            <div className="text-xs text-muted" style={{ marginTop: 4 }}>
              Definido pelo {singularMin} {customer.name}. Para mudar, edite o {singularMin}.
            </div>
          </div>
        ) : (
          <div style={{ marginTop: 10 }}>
            <label style={{ display: "flex", alignItems: "center", gap: 8, cursor: "pointer", fontSize: 13, fontWeight: 500, color: "var(--text-primary)" }}>
              <input
                type="checkbox"
                checked={form.email_incluir_saude}
                onChange={e => setForm({ ...form, email_incluir_saude: e.target.checked })}
              />
              <span>Incluir dados de saúde dos equipamentos no e-mail</span>
            </label>
            <div className="text-xs text-muted" style={{ marginTop: 4 }}>
              Inclui no e-mail de backup o resumo de saúde do servidor e dos equipamentos.
            </div>
          </div>
        )}
      </div>
      <div className="form-group">
        <label className="form-label">Senha do ZIP (opcional — gerada automaticamente se vazio)</label>
        <input className="form-input" type="password" placeholder="SenhaForte123"
          value={form.zip_password} onChange={e => setForm({ ...form, zip_password: e.target.value })} />
      </div>
      <div className="flex gap-3 mt-4" style={{ justifyContent: "flex-end" }}>
        <button className="btn btn-secondary" onClick={onClose}>Cancelar</button>
        <button className="btn btn-primary" onClick={() => onSave(form)} disabled={saving}>
          {saving ? <span className="spinner spinner-sm" /> : <><Plus size={15} /> Criar</>}
        </button>
      </div>
    </Modal>
  );
}
