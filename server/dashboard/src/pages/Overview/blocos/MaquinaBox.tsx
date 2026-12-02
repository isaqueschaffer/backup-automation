import type { ReactNode } from "react";
import { useNavigate } from "react-router-dom";
import { propsClicavel } from "../../../utils/clicavel";
import { useEdicaoWidget } from "../../Dashboards/edicaoWidget";
import { WidgetInstancia } from "../../Dashboards/types";
import { useDadosVisaoGeral } from "../dados";
import MachineHealthCard from "../MachineHealthCard";

// Box de uma máquina na grade da Visão Geral
export default function MaquinaBox({ widget, acoes }: { widget: WidgetInstancia; acoes?: ReactNode }) {
  const { machines, semBackup, nowMs, loadError } = useDadosVisaoGeral();
  const { editando } = useEdicaoWidget();
  const navigate = useNavigate();
  const barra = acoes ? <div className="maquina-barra">{acoes}</div> : null;
  const maquina = machines.find((m) => m.id === widget.config.maquina);

  if (!maquina) {
    return (
      <div className="client-card maquina-box" style={{ cursor: "default" }}>
        {barra}
        {machines.length === 0 && !loadError ? (
          <span className="spinner" />
        ) : (
          <span className="text-xs text-muted">Máquina não disponível.</span>
        )}
      </div>
    );
  }

  return (
    <div
      style={{ height: "100%" }}
      {...(editando || acoes ? {} : propsClicavel(() => navigate(`/maquinas/${maquina.id}`), "link"))}
    >
      <MachineHealthCard machine={maquina} nowMs={nowMs} semBackup={semBackup.get(maquina.id)} barra={barra} />
    </div>
  );
}
