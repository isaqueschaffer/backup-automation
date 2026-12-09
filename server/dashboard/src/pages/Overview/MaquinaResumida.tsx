import { useMemo, type ReactNode } from "react";
import { ArrowDown, ArrowUp } from "lucide-react";
import { Machine, MaquinaSemBackup } from "../../api/types";
import StatusBadge from "../../components/StatusBadge";
import { useRotulos } from "../../contexts/AuthContext";
import { fmtDate } from "../../utils/date";
import { fmtMbps, levelOf, parseTelemetry, worstDisk } from "../Machines/MachineDetail/telemetry";
import { fmtAtraso, gravidadeDa } from "./gravidade";

// Boxes menores da Visão Geral, usados pelos modelos prontos:
// "compacto" (muitos Clientes, vários por linha) e "linha" (uma máquina por linha, tudo lado a lado).

interface Props {
  machine: Machine;
  semBackup?: MaquinaSemBackup;
  estilo: "compacto" | "linha";
  // Ações do modo edição (mover, tirar da tela)
  barra?: ReactNode;
}

// Barrinha de uso (CPU, RAM, disco) com a cor do nível
function Medidor({ rotulo, pct }: { rotulo: string; pct: number | null }) {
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

export default function MaquinaResumida({ machine, semBackup, estilo, barra }: Props) {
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
  const rede = t?.networks.find((n) => !n.virtual) ?? t?.networks[0];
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

  if (estilo === "linha") {
    return (
      <div className={`client-card maquina-box maquina-linha borda-${g.tom}${barra ? " com-barra" : ""}`}>
        {barra}
        <div className="maquina-linha-miolo">
          <div className="maquina-linha-nome">
            <span className={`dot ${g.tom}`} />
            <div style={{ minWidth: 0 }}>
              <div className="client-name texto-cortado" title={machine.name}>{machine.name}</div>
              <div className="text-xs text-muted texto-cortado" title={cliente}>{cliente}</div>
            </div>
          </div>
          <span className={`badge ${g.tom} maquina-linha-situacao`}>{situacao}</span>
          <div className="maquina-linha-backup" title={`Último backup: ${ultimo}`}>
            <span className="text-muted">Backup</span>
            <span>{ultimo}</span>
            {machine.last_backup_status && <StatusBadge status={machine.last_backup_status} />}
          </div>
          <div className="maquina-linha-medidores">{medidores}</div>
          {rede && (
            <div className="maquina-linha-rede text-xs" title={rede.name}>
              <ArrowUp size={11} color="var(--cyan)" /> {fmtMbps(rede.sentMbps)}
              <ArrowDown size={11} color="var(--ok)" /> {fmtMbps(rede.recvMbps)}
            </div>
          )}
          <span className="text-xs text-muted maquina-linha-equip">{machine.nvr_count} equip.</span>
        </div>
      </div>
    );
  }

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
