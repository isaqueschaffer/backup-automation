import { Archive, Building2, CalendarCheck, Clock, KeyRound, Mail, Server, Tag, Wifi } from "lucide-react";
import { Machine } from "../../../../api/types";
import StatusBadge from "../../../../components/StatusBadge";
import { Link } from "react-router-dom";
import { fmtDate } from "../../../../utils/date";
import { agendaDosCampos, fmtAgenda } from "../../../../utils/agenda";
import { cardTitleStyle } from "../utils";
import InfoPill from "./InfoPill";
import ServerHealthCard from "./ServerHealthCard";
import { useRotulos } from "../../../../contexts/AuthContext";

// As três colunas: Configuração (dados técnicos recolhidos), Status do Agente e Saúde do Servidor (telemetria)
export default function MachineInfoCards({ machine, customerEmails, customerIncluirSaude, isAgentOnline, nextPingStr, onCopy, nowMs }: {
  machine: Machine;
  // E-mails do cliente quando a máquina os herda (null = não carregados: usa os da máquina)
  customerEmails: string[] | null;
  // Se o cliente inclui dados de saúde no e-mail (null = não carregado: usa o da máquina)
  customerIncluirSaude: boolean | null;
  isAgentOnline: boolean;
  nextPingStr: string;
  onCopy: (v: string) => void;
  nowMs: number;
}) {
  const { singular, singularMin } = useRotulos();
  const emails = (machine.email_from_customer && customerEmails) || machine.email_to || [];
  const incluirSaudeEmail = machine.email_from_customer && customerIncluirSaude !== null
    ? customerIncluirSaude
    : Boolean(machine.email_incluir_saude);
  return (
    <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(300px, 1fr))", gap: 16, marginBottom: 24 }}>

      {/* Coluna 1 — Configuração */}
      <div className="card" style={{ padding: "20px 24px" }}>
        <div style={cardTitleStyle}>
          <Server size={13} /> Configuração da Máquina
        </div>
        <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
          <InfoPill icon={<Building2 size={11} />} label={singular}
            value={machine.customer_id
              ? <><Link to={`/clientes/${machine.customer_id}`}>{machine.customer_name || singular}</Link>
                  <span className="text-muted" style={{ fontSize: 12 }}> (posição {(machine.queue_order ?? 0) + 1} na fila)</span></>
              : <span className="text-muted">Sem {singularMin}</span>} />
          <InfoPill icon={<Clock size={11} />} label="Agenda do Backup"
            value={`${fmtAgenda(agendaDosCampos(machine))}${machine.schedule_from_customer ? ` — definida pelo ${singularMin}` : ""}`} />
          <InfoPill icon={<Mail size={11} />} label={machine.email_from_customer ? `E-mails do relatório (do ${singularMin})` : "E-mails de Notificação"}
            value={
              <>
                <span style={{ display: "block" }}>
                  {machine.email_from_customer
                    ? <>{emails.join(", ") || "—"}
                        <span className="text-muted" style={{ fontSize: 12 }}> — definidos pelo {singularMin}, 1 e-mail por rodada</span></>
                    : (emails.join(", ") || "—")}
                </span>
                <span style={{ display: "block", marginTop: 4, fontSize: 12, color: "var(--text-secondary)", fontWeight: 400 }}>
                  Saúde dos equipamentos no e-mail:{" "}
                  <strong style={{ color: incluirSaudeEmail ? "var(--ok)" : "var(--text-muted)", fontWeight: 600 }}>
                    {incluirSaudeEmail ? "Sim" : "Não"}
                  </strong>
                  {machine.email_from_customer && (
                    <span className="text-muted"> (definido pelo {singularMin})</span>
                  )}
                </span>
              </>
            } />
          {/* Dados de instalação: recolhidos (só servem para configurar o agente ou dar suporte) */}
          <details className="detalhes-tecnicos">
            <summary>Dados técnicos do agente</summary>
            <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
              <InfoPill icon={<Tag size={11} />} label="Versão do agente"
                value={machine.agent_version
                  ? `v${machine.agent_version}`
                  : <span className="text-muted">— (agente anterior à 1.1.49)</span>} mono={!!machine.agent_version} />
              <InfoPill icon={<KeyRound size={11} />} label="ID da máquina (vai no agent.conf)" value={machine.id} mono copyValue={machine.id} onCopy={onCopy} />
              <InfoPill icon={<KeyRound size={11} />} label="Chave do agente (início)" value={`${machine.api_key_prefix}…`} mono />
            </div>
          </details>
        </div>
      </div>

      {/* Coluna 2 — Status */}
      <div className="card" style={{ padding: "20px 24px" }}>
        <div style={cardTitleStyle}>
          <Wifi size={13} /> Status do Agente
        </div>
        <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
          <InfoPill icon={<Wifi size={11} />} label="Conexão"
            value={<StatusBadge status={isAgentOnline ? "ONLINE" : (machine.active ? "OFFLINE" : "DESATIVADO")} />} />
          <InfoPill icon={<CalendarCheck size={11} />} label="Último contato"
            value={machine.last_seen ? fmtDate(machine.last_seen) : "Nunca"} />
          <InfoPill icon={<Clock size={11} />} label="Próximo contato (estimado)"
            value={isAgentOnline ? nextPingStr : "—"} />
          <InfoPill icon={<Archive size={11} />} label="Último Backup"
            value={<StatusBadge status={machine.last_backup_status} />} />
          <InfoPill icon={<CalendarCheck size={11} />} label="Data do Último Backup"
            value={fmtDate(machine.last_backup_at)} />
        </div>
      </div>

      {/* Coluna 3 — Saúde do Servidor (telemetria) */}
      <ServerHealthCard
        telemetry={machine.telemetry}
        lastSeen={machine.last_seen}
        isAgentOnline={isAgentOnline}
        nowMs={nowMs}
        machineName={machine.name}
      />
    </div>
  );
}
