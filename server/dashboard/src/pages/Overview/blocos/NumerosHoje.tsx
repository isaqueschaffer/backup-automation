import { useNavigate } from "react-router-dom";
import { AlertCircle, AlertTriangle, Archive, CheckCircle, Clock, Users } from "lucide-react";
import { useRotulos } from "../../../contexts/AuthContext";
import { useDadosVisaoGeral } from "../dados";

// Números de hoje (dia de Brasília)
export default function NumerosHoje() {
  const { plural } = useRotulos();
  const { stats } = useDadosVisaoGeral();
  const navigate = useNavigate();
  // Os números abrem a lista de backups já filtrada (o dia padrão da lista é hoje)
  const abrirBackups = (status: string) => navigate(`/backups?status=${status}`);
  const semBackupLista = stats?.sem_backup ?? []; // API anterior a 26/11/2026 não manda o campo
  const temSemBackup = semBackupLista.length > 0;

  return (
      <div className="stats-grid">
        <button type="button" className="stat-card purple" onClick={() => navigate("/clientes")}>
          <div className="stat-label">{plural}</div>
          <div className="stat-value purple">{stats?.customers_total ?? "—"}</div>
          <Users size={28} className="stat-icon" color="var(--accent)" />
        </button>
        <button
          type="button"
          className="stat-card cyan"
          onClick={() => navigate("/maquinas")}
          title={stats ? `${stats.machines_online} online de ${stats.machines_active} ativas (${stats.machines_total} no total)` : undefined}
        >
          <div className="stat-label">Máquinas online</div>
          <div className="stat-value cyan">
            {stats ? `${stats.machines_online ?? "—"}/${stats.machines_active}` : "—"}
          </div>
          <CheckCircle size={28} className="stat-icon" color="var(--cyan)" />
        </button>
        <button type="button" className="stat-card green" onClick={() => abrirBackups("OK")}>
          <div className="stat-label">Backups OK hoje</div>
          <div className="stat-value green">{stats?.backups_ok ?? "—"}</div>
          <Archive size={28} className="stat-icon" color="var(--ok)" />
        </button>
        <button type="button" className="stat-card amber" onClick={() => abrirBackups("PARTIAL")}>
          <div className="stat-label">Parciais hoje</div>
          <div className="stat-value amber">{stats ? (stats.backups_partial ?? "—") : "—"}</div>
          <AlertTriangle size={28} className="stat-icon" color="var(--warn)" />
        </button>
        <button type="button" className="stat-card red" onClick={() => abrirBackups("ERROR")}>
          <div className="stat-label">Erros hoje</div>
          <div className="stat-value red">{stats?.backups_error ?? "—"}</div>
          <AlertCircle size={28} className="stat-icon" color="var(--err)" />
        </button>
        <button
          type="button"
          className={`stat-card ${temSemBackup ? "red" : "green"}`}
          onClick={() => document.getElementById("sem-backup")?.scrollIntoView({ behavior: "smooth", block: "center" })}
          disabled={!temSemBackup}
          title="Máquinas que não fizeram o backup do último horário agendado"
        >
          <div className="stat-label">Sem backup</div>
          <div className={`stat-value ${temSemBackup ? "red" : "green"}`}>
            {stats ? semBackupLista.length : "—"}
          </div>
          <Clock size={28} className="stat-icon" color={temSemBackup ? "var(--err)" : "var(--ok)"} />
        </button>
      </div>
  );
}
