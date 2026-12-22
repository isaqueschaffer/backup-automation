import { useNavigate } from "react-router-dom";
import { Clock } from "lucide-react";
import StatusBadge from "../../../components/StatusBadge";
import { useRotulos } from "../../../contexts/AuthContext";
import { fmtDate } from "../../../utils/date";
import { useEdicaoWidget } from "../../Dashboards/edicaoWidget";
import { WidgetInstancia } from "../../Dashboards/types";
import { useDadosVisaoGeral } from "../dados";
import { fmtAtraso } from "../gravidade";
import { maquinasDoRecorte } from "./recorte";
import { useSoVisaoGeral } from "../../../components/JanelaEquipamento";

// Esperado × realizado: máquinas que não fizeram o backup do último horário agendado
export default function SemBackup({ widget }: { widget: WidgetInstancia }) {
  const { singular, singularMin } = useRotulos();
  const { stats, machines } = useDadosVisaoGeral();
  const { editando } = useEdicaoWidget();
  const navigate = useNavigate();
  // "Só a Visão Geral": a página da máquina não abre
  const soVisaoGeral = useSoVisaoGeral();
  const abrirMaquina = (id: string) => {
    if (!soVisaoGeral) navigate(`/maquinas/${id}`);
  };
  const doRecorte = new Set(maquinasDoRecorte(machines, widget).map((m) => m.id));
  const semBackupLista = (stats?.sem_backup ?? []).filter(
    (s) => !widget.clientes?.length || doRecorte.has(s.machine_id)
  );

  // Sem pendência o bloco não aparece (na edição fica o aviso, para poder mover ou remover)
  if (semBackupLista.length === 0) {
    return editando ? (
      <div className="text-xs text-muted">Nenhuma máquina sem backup agora. Fora da edição este bloco some.</div>
    ) : null;
  }

  return (
    <div id="sem-backup" className="card sem-backup-card">
      <div className="section-title" style={{ marginBottom: 10 }}>
        <Clock size={15} /> Sem backup desde o horário agendado ({semBackupLista.length})
      </div>
      <div className="table-wrap">
        <table className="tabela-cartoes">
          <thead>
            <tr>
              <th>Máquina</th>
              <th>{singular}</th>
              <th>Horário perdido</th>
              <th>Atraso</th>
              <th>Último backup</th>
              <th>Comunicação</th>
            </tr>
          </thead>
          <tbody>
            {semBackupLista.map(item => (
              <tr key={item.machine_id} className={soVisaoGeral ? undefined : "linha-clicavel"} onClick={() => abrirMaquina(item.machine_id)}>
                <td data-label="">
                  {soVisaoGeral ? (
                    <strong>{item.machine_name}</strong>
                  ) : (
                    <button
                      type="button"
                      className="link-botao"
                      onClick={(e) => { e.stopPropagation(); abrirMaquina(item.machine_id); }}
                    >
                      {item.machine_name}
                    </button>
                  )}
                  {item.equipamentos && item.equipamentos.length > 0 && (
                    <div className="text-xs text-muted" title="Equipamentos sem o backup da agenda deles">
                      {item.equipamentos.join(", ")}
                    </div>
                  )}
                </td>
                <td data-label={singular}>{item.customer_name || `Sem ${singularMin}`}</td>
                <td data-label="Horário perdido">{fmtDate(item.agendado_em, { short: true })}</td>
                <td data-label="Atraso">
                  <strong style={{ color: "var(--err)" }}>{fmtAtraso(item.minutos_de_atraso)}</strong>
                </td>
                <td data-label="Último backup">
                  <span className="celula-linha">
                    {fmtDate(item.last_backup_at, { short: true, empty: "nunca" })}
                    {item.last_backup_status && <StatusBadge status={item.last_backup_status} />}
                  </span>
                </td>
                <td data-label="Comunicação">
                  <span className="celula-linha">
                    <span className={`dot ${item.online ? "ok" : "err"}`} />
                    {item.online ? "Online" : `Offline desde ${fmtDate(item.last_seen, { short: true, empty: "sempre" })}`}
                  </span>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
