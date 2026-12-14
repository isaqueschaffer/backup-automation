import { useMemo, type ReactNode } from "react";
import { Machine, MaquinaSemBackup } from "../../api/types";
import { useRotulos } from "../../contexts/AuthContext";
import { fmtDate } from "../../utils/date";
import { levelOf, parseTelemetry, worstDisk } from "../Machines/MachineDetail/telemetry";
import { fmtAtraso, gravidadeDa } from "./gravidade";

// Box compacto da Visão Geral, usado pelos modelos prontos (muitos Clientes, vários por linha).
// O "uma por linha" fica em MaquinaLinha.tsx.

interface Props {
  machine: Machine;
  semBackup?: MaquinaSemBackup;
  // Ações do modo edição (mover, tirar da tela)
  barra?: ReactNode;
}

// Barrinha de uso (CPU, RAM, disco) com a cor do nível
export function Medidor({ rotulo, pct }: { rotulo: string; pct: number | null }) {
  const nivel = levelOf(pct);
  const largura = pct === null ? 0 : Math.max(0, Math.min(100, pct));
  return (
    <div className="medidor-mini" title={`${rotulo}: ${pct === null ? "sem dado" : `${Math.round(pct)}%`}`}>
      <span className="medidor-mini-rotulo">{rotulo}</span>
      <span className="medidor-mini-trilho">
        <span className={`medidor-mini-barra ${nivel ?? ""}`} style={{ width: `${largura}%` }} />
      </span>
      <span className="medidor-mini-valor">{pct === null ? "–" : `${Math.round(pct)}%`}</span>
    </div>
  );
}

export default function MaquinaResumida({ machine, semBackup, barra }: Props) {
  const { singularMin } = useRotulos();
  const t = useMemo(() => parseTelemetry(machine.telemetry), [machine.telemetry]);
  const semBackupMap = useMemo(
    () => new Map(semBackup ? [[machine.id, semBackup]] : []),
    [machine.id, semBackup]
  );
  const g = gravidadeDa(machine, semBackupMap);
  const cliente = machine.customer_name || `Sem ${singularMin}`;
  const situacao = semBackup && g.nivel === 1 ? `Sem backup há ${fmtAtraso(semBackup.minutos_de_atraso)}` : g.rotulo;
  const disco = t ? worstDisk(t.disks) : null;
  const ultimo = fmtDate(machine.last_backup_at, { short: true, empty: "nunca" });

  const medidores = t ? (
    <>
      <Medidor rotulo="CPU" pct={t.cpuPercent} />
      <Medidor rotulo="RAM" pct={t.ramPercent} />
      <Medidor rotulo={disco?.device || "Disco"} pct={disco?.percent ?? null} />
    </>
  ) : (
    <span className="text-xs text-muted" style={{ fontStyle: "italic" }}>Sem dados de saúde</span>
  );

  return (
    <div className={`client-card maquina-box maquina-compacta borda-${g.tom}${barra ? " com-barra" : ""}`}>
      {barra}
      <div className="maquina-compacta-miolo">
        <div style={{ display: "flex", alignItems: "center", gap: 6, minWidth: 0 }}>
          <span className={`dot ${g.tom}`} />
          <span className="client-name texto-cortado" style={{ fontSize: 13 }} title={machine.name}>
            {machine.name}
          </span>
        </div>
        <div className="text-xs text-muted texto-cortado" title={cliente}>{cliente}</div>
        <div className={`text-xs maquina-compacta-situacao ${g.tom}`} title={situacao}>{situacao}</div>
        <div className="maquina-compacta-medidores">{medidores}</div>
        <div className="text-xs text-muted texto-cortado maquina-compacta-rodape" title={`Último backup: ${ultimo}`}>
          Backup: {ultimo}
        </div>
      </div>
    </div>
  );
}
