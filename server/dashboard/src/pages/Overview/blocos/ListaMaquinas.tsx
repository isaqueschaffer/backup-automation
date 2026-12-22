import { useMemo } from "react";
import { useNavigate } from "react-router-dom";
import { Server } from "lucide-react";
import StatusBadge from "../../../components/StatusBadge";
import { useRotulos } from "../../../contexts/AuthContext";
import { fmtDate } from "../../../utils/date";
import { useEdicaoWidget } from "../../Dashboards/edicaoWidget";
import { WidgetInstancia } from "../../Dashboards/types";
import { useDadosVisaoGeral } from "../dados";
import { fmtAtraso, gravidadeDa } from "../gravidade";
import { maquinasDoRecorte } from "./recorte";
import { useSoVisaoGeral } from "../../../components/JanelaEquipamento";

// Máquinas em tabela, com os problemas primeiro
export default function ListaMaquinas({ widget }: { widget: WidgetInstancia }) {
  const { singular, singularMin } = useRotulos();
  const { machines, semBackup } = useDadosVisaoGeral();
  const { editando } = useEdicaoWidget();
  const navigate = useNavigate();
  // "Só a Visão Geral": a página da máquina não abre
  const soVisaoGeral = useSoVisaoGeral();
  const abrirMaquina = (id: string) => {
    if (!soVisaoGeral) navigate(`/maquinas/${id}`);
  };
  const ordenadas = useMemo(
    () =>
      [...maquinasDoRecorte(machines, widget)].sort((a, b) => {
        const d = gravidadeDa(a, semBackup).nivel - gravidadeDa(b, semBackup).nivel;
        if (d !== 0) return d;
        return (a.customer_name || "").localeCompare(b.customer_name || "") || a.name.localeCompare(b.name);
      }),
    [machines, widget, semBackup]
  );

  return (
    <>
      {/* Na edição o cabeçalho do componente já mostra o nome */}
      {!editando && (
        <div className="section-title" style={{ marginBottom: 10 }}>
          <Server size={15} /> {widget.titulo || "Máquinas"}
        </div>
      )}
      {ordenadas.length === 0 ? (
        <div className="text-xs text-muted">Nenhuma máquina.</div>
      ) : (
      <div className="table-wrap">
        <table className="tabela-cartoes">
          <thead>
            <tr>
              <th>Máquina</th>
              <th>Situação</th>
              <th>{singular}</th>
              <th>Comunicação</th>
              <th>Último backup</th>
            </tr>
          </thead>
          <tbody>
            {ordenadas.map(m => {
              const g = gravidadeDa(m, semBackup);
              const sb = semBackup.get(m.id);
              return (
                <tr key={m.id} className={soVisaoGeral ? undefined : "linha-clicavel"} onClick={() => abrirMaquina(m.id)}>
                  <td data-label="">
                    {soVisaoGeral ? (
                      <strong>{m.name}</strong>
                    ) : (
                      <button
                        type="button"
                        className="link-botao"
                        onClick={(e) => { e.stopPropagation(); abrirMaquina(m.id); }}
                      >
                        {m.name}
                      </button>
                    )}
                  </td>
                  <td data-label="Situação">
                    <span
                      className={`badge ${g.tom}`}
                      title={sb ? `Sem o backup de ${fmtDate(sb.agendado_em, { short: true })}` : undefined}
                    >
                      <span className={`dot ${g.tom}`} />
                      {sb && g.nivel === 1 ? `Sem backup há ${fmtAtraso(sb.minutos_de_atraso)}` : g.rotulo}
                    </span>
                  </td>
                  <td data-label={singular}>{m.customer_name || `Sem ${singularMin}`}</td>
                  <td data-label="Comunicação">
                    {m.active && m.is_online
                      ? "Online"
                      : m.active
                        ? `Offline desde ${fmtDate(m.last_seen, { short: true, empty: "sempre" })}`
                        : "Desativada"}
                  </td>
                  <td data-label="Último backup">
                    <span className="celula-linha">
                      {fmtDate(m.last_backup_at, { short: true, empty: "nunca" })}
                      {m.last_backup_status && <StatusBadge status={m.last_backup_status} />}
                    </span>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      )}
    </>
  );
}
