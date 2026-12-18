import { ArrowLeft, Clock, CloudLightning, Edit2, RefreshCw, RotateCcw, Ticket } from "lucide-react";
import { Link } from "react-router-dom";
import MenuAcoes from "../../../../components/MenuAcoes";
import { Machine } from "../../../../api/types";
import StatusBadge from "../../../../components/StatusBadge";
import { fmtDate } from "../../../../utils/date";
import { useOperacaoLiberada, usePodeTestar, useRotulos, useSomenteLeitura } from "../../../../contexts/AuthContext";

// Cabeçalho da máquina: nome, conexão, último backup, ações e aviso de comando pendente.
// Na fileira ficam só as ações do dia a dia; reiniciar o agente e trocar a chave vão para "Mais ações"
// (trocar a chave desconecta o agente até ele receber a nova).
export default function MachineHeader({ machine, isAgentOnline, nextPingStr, onBack, onEdit, onRenomear, onRotateKey, onTriggerBackup, onRestartAgent, onAbrirChamado }: {
  machine: Machine;
  isAgentOnline: boolean;
  nextPingStr: string;
  onBack: () => void;
  onEdit: () => void;
  // Só o nome: para o VISUALIZADOR, que não abre o "Editar máquina"
  onRenomear: () => void;
  onRotateKey: () => void;
  onTriggerBackup: () => void;
  onRestartAgent: () => void;
  // Abrir chamado no GLPI (só com a integração ativa e a máquina num Cliente); ausente = sem a ação
  onAbrirChamado?: () => void;
}) {
  const { singular, singularMin } = useRotulos();
  const somenteLeitura = useSomenteLeitura();
  // Cada ação some se o super admin bloqueou o grupo dela para a conta (services/permissoes.py no servidor)
  const podeMaquinas = !useSomenteLeitura("maquinas");
  const podeBackup = !useSomenteLeitura("backups");
  const podeAgente = !useSomenteLeitura("agentes");
  const podeGlpi = !useSomenteLeitura("glpi");
  // ADMIN e VISUALIZADOR (conta em dia) com "Máquinas" liberado, como a rota PUT /machines/{id}/nome
  const podeTestar = usePodeTestar();
  const maquinasLiberadas = useOperacaoLiberada("maquinas");
  const podeRenomear = podeTestar && maquinasLiberadas;
  const acoes = [
    ...(onAbrirChamado && podeGlpi ? [{
      rotulo: "Abrir chamado no GLPI",
      icone: <Ticket size={14} />,
      onClick: onAbrirChamado,
      dica: `Abre um chamado na entidade do GLPI ligada ao ${singularMin}, já com os problemas desta máquina`,
    }] : []),
    ...(podeAgente ? [{
      rotulo: "Reiniciar agente",
      icone: <RotateCcw size={14} />,
      onClick: onRestartAgent,
      dica: !isAgentOnline ? "Agente offline — o reinício será feito no próximo contato" : "Reiniciar o programa do agente nesta máquina",
    }] : []),
    ...(podeMaquinas ? [{
      rotulo: "Gerar nova chave do agente",
      icone: <RefreshCw size={14} />,
      onClick: onRotateKey,
      perigo: true,
      dica: "Invalida a chave atual: o agente para de se comunicar até receber a nova",
    }] : []),
  ];
  const isPendingAction = machine.backup_requested || machine.restart_requested;
  const emBackup = !!machine.telemetry?.backup_em_andamento; // agente >= 1.1.8
  return (
    <>
      <div className="page-header">
        <div className="flex items-center gap-3">
          <button className="btn-icon" onClick={onBack} title={machine.customer_id ? `Voltar para o ${singularMin} ${machine.customer_name || ""}` : "Voltar para Máquinas"}>
            <ArrowLeft size={16} />
          </button>
          <div>
            {machine.customer_id && (
              <div className="text-xs text-muted" style={{ marginBottom: 2 }}>
                <Link to={`/clientes/${machine.customer_id}`} style={{ color: "var(--text-muted)" }}>
                  {singular}: {machine.customer_name || "vinculado"}
                </Link>
                {" › "}{machine.name}
              </div>
            )}
            <h1 className="page-title">{machine.name}</h1>
            <p className="page-subtitle flex items-center gap-2" style={{ flexWrap: "wrap" }}>
              <StatusBadge status={isAgentOnline ? "ONLINE" : (machine.active ? "OFFLINE" : "DESATIVADO")} />
              {!isAgentOnline && machine.active && (
                <span>{`última comunicação ${fmtDate(machine.last_seen, { short: true, empty: "nunca" })}`}</span>
              )}
              <span aria-hidden="true">·</span>
              <StatusBadge status={machine.last_backup_status} />
              {machine.last_backup_at ? `Último backup: ${fmtDate(machine.last_backup_at)}` : "Nenhum backup ainda"}
            </p>
          </div>
        </div>
        {somenteLeitura && podeRenomear && (
          <div className="flex gap-2">
            <button className="btn btn-secondary" onClick={onRenomear} title="Trocar o nome desta máquina">
              <Edit2 size={15} /> Renomear
            </button>
          </div>
        )}
        {!somenteLeitura && (
          <div className="flex gap-2">
            {podeBackup && (
              <button className="btn btn-primary" onClick={onTriggerBackup}
                title={!isAgentOnline ? "Agente offline — o backup começará no próximo contato" : "Fazer o backup desta máquina agora"}>
                <CloudLightning size={15} /> Fazer backup agora
              </button>
            )}
            {podeMaquinas && (
              <button className="btn btn-secondary" onClick={onEdit}>
                <Edit2 size={15} /> Editar máquina
              </button>
            )}
            {acoes.length > 0 && <MenuAcoes acoes={acoes} />}
          </div>
        )}
      </div>

      {isPendingAction && (
        <div style={{ background: "rgba(245, 158, 11, 0.1)", border: "1px solid rgba(245, 158, 11, 0.3)", borderRadius: 6, padding: "12px 16px", marginBottom: 24, display: "flex", alignItems: "center", gap: 12 }}>
          <div style={{ color: "#f59e0b", display: "flex" }}><Clock size={18} /></div>
          <div style={{ fontSize: 13, color: "var(--text-primary)" }}>
            {emBackup && !machine.backup_requested ? (
              <><strong>Reinício agendado.</strong> A máquina está fazendo backup; o agente reinicia assim que ele terminar.</>
            ) : (
              <>
                <strong>Comando na fila!</strong> O {machine.backup_requested ? "backup manual" : "reinício"} começará no próximo contato do agente
                {isAgentOnline && <span style={{ fontWeight: 600, color: "#f59e0b", marginLeft: 6 }}>({nextPingStr})</span>}.
              </>
            )}
          </div>
        </div>
      )}
    </>
  );
}
