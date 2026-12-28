import { ArrowLeft, ArrowRightLeft, Clock, CloudLightning, Download, Edit2, FileText, FolderTree, LayoutDashboard, RotateCcw, Trash2 } from "lucide-react";
import { Customer } from "../../../../api/types";
import { fmtDate } from "../../../../utils/date";
import { agendaDosCampos, fmtAgenda } from "../../../../utils/agenda";
import HealthBadge, { QueueBadge } from "../../components/HealthBadge";
import { useRotulos, useSomenteLeitura, useSuperAdmin } from "../../../../contexts/AuthContext";

export type CustomerAction = "backup" | "stop" | "zip" | "pdf" | "edit" | "delete";

// Cabeçalho do cliente: nome, resumo e ações principais
export default function CustomerHeader({ customer, busy, onBack, onAction, onDashboard, onSecoes, onMoverConta }: {
  customer: Customer;
  busy: CustomerAction | null;
  onBack: () => void;
  onAction: (a: CustomerAction) => void;
  onDashboard?: () => void;
  onSecoes?: () => void;
  onMoverConta?: () => void;
}) {
  const { plural, singularMin } = useRotulos();
  const somenteLeitura = useSomenteLeitura("clientes");
  const semBackups = useSomenteLeitura("backups");
  const superAdmin = useSuperAdmin();
  const c = customer;
  return (
    <>
      <div className="page-header">
        <div className="flex items-center gap-3">
          <button className="btn-icon" onClick={onBack} title={`Voltar para ${plural}`}>
            <ArrowLeft size={16} />
          </button>
          <div>
            <h1 className="page-title" style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
              {c.name} <HealthBadge health={c.health} /> {c.queue_active && <QueueBadge />}
            </h1>
            {c.description && <p className="page-subtitle">{c.description}</p>}
          </div>
        </div>
        <div className="flex gap-2" style={{ flexWrap: "wrap" }}>
          {superAdmin && onMoverConta && (
            <button
              type="button"
              className="btn btn-secondary"
              onClick={onMoverConta}
              title="Transferir este cliente, com as máquinas e o histórico, para outra conta"
            >
              <ArrowRightLeft size={15} style={{ flexShrink: 0 }} /> Transferir para outra conta
            </button>
          )}
          {!semBackups && (
            c.queue_active ? (
              <button className="btn btn-secondary" disabled={busy === "stop"} onClick={() => onAction("stop")}
                style={{ color: "var(--err)", borderColor: "rgba(239,68,68,0.4)" }} title="Parar / destravar a fila em andamento">
                {busy === "stop" ? <span className="spinner spinner-sm" /> : <RotateCcw size={15} />} Parar fila
              </button>
            ) : (
              <button className="btn btn-secondary" disabled={busy === "backup" || c.machines_total === 0} onClick={() => onAction("backup")}
                title="Faz o backup de todas as máquinas, uma por vez, na ordem da fila">
                {busy === "backup" ? <span className="spinner spinner-sm" /> : <CloudLightning size={15} />} Backup em fila
              </button>
            )
          )}
          <button className="btn btn-secondary" disabled={busy === "zip"} onClick={() => onAction("zip")}
            title="Baixar um ZIP com o último backup de cada máquina">
            {busy === "zip" ? <span className="spinner spinner-sm" /> : <Download size={15} />} Baixar ZIP
          </button>
          <button className="btn btn-secondary" disabled={busy === "pdf"} onClick={() => onAction("pdf")}
            title={`Relatório geral do ${singularMin} em PDF: resumo e cada gravador, OLT e PABX, com a última leitura guardada`}>
            {busy === "pdf" ? <span className="spinner spinner-sm" /> : <FileText size={15} />} Relatório PDF
          </button>
          {onDashboard && (
            <button className="btn btn-secondary" onClick={onDashboard}>
              <LayoutDashboard size={15} /> Dashboard
            </button>
          )}
          {onSecoes && (
            <button className="btn btn-secondary" onClick={onSecoes}
              title="Grupos de ONUs, câmeras, antenas, ramais e centrais para mostrar nos dashboards">
              <FolderTree size={15} /> Seções
            </button>
          )}
          {!somenteLeitura && (
            <>
              <button className="btn btn-secondary" onClick={() => onAction("edit")}>
                <Edit2 size={15} /> Editar {singularMin}
              </button>
              <button className="btn btn-secondary" style={{ color: "var(--err)" }} onClick={() => onAction("delete")}>
                <Trash2 size={15} /> Excluir
              </button>
            </>
          )}
        </div>
      </div>

      <div className="card" style={{ padding: "14px 20px", marginBottom: 24, display: "flex", gap: 32, flexWrap: "wrap", fontSize: 13 }}>
        <div>
          <div className="text-xs text-muted">Agenda do backup</div>
          <div style={{ fontWeight: 600, display: "flex", alignItems: "center", gap: 6 }}>
            <Clock size={13} /> {fmtAgenda(agendaDosCampos(c))}
          </div>
        </div>
        <div>
          <div className="text-xs text-muted">Máquinas online</div>
          <div style={{ fontWeight: 600, color: c.machines_total === 0 ? "var(--text-muted)" : c.machines_online > 0 ? "var(--ok)" : "var(--err)" }}>
            {c.machines_online}/{c.machines_total}
          </div>
        </div>
        <div>
          <div className="text-xs text-muted">Último backup</div>
          <div style={{ fontWeight: 600 }}>{fmtDate(c.last_backup_at, { empty: "Nunca" })}</div>
        </div>
        <div>
          <div className="text-xs text-muted">Backup dos equipamentos</div>
          <div style={{ fontWeight: 600 }}>{c.backup_sob_demanda ? "Só quando pedido" : "Automático"}</div>
        </div>
      </div>
    </>
  );
}
