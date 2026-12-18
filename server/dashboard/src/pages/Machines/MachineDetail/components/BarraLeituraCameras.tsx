import { Loader2, RefreshCw } from "lucide-react";
import { LeituraCameras } from "../../../../api/types";
import { fmtCronometro } from "../useTesteConexao";

function textoDaFase(l: LeituraCameras | null): string {
  if (!l || l.fase === "aguardando") return "Aguardando o agente da máquina...";
  if (l.fase === "lendo_cameras") return "Lendo a lista de câmeras...";
  return l.mensagem || "Verificando as gravações...";
}

/** Andamento da leitura de câmeras e gravações (Galeria e Gravação) e o botão que pede uma nova. */
export default function BarraLeituraCameras({ leitura, erro, emAndamento, podeLer, onAtualizar, rotulo = "Atualizar" }: {
  leitura: LeituraCameras | null;
  erro: string | null;
  emAndamento: boolean;
  podeLer: boolean;
  onAtualizar: () => void;
  rotulo?: string;
}) {
  const falha = erro || (leitura?.concluido && !leitura.ok ? leitura.mensagem : null);
  const aviso = !falha && leitura?.concluido ? leitura.mensagem : null;
  if (!emAndamento && !falha && !aviso && !podeLer) return null;
  return (
    <div role="status" style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
      <div style={{ flex: "1 1 220px", minWidth: 0, fontSize: 12, lineHeight: 1.45, color: falha ? "var(--err)" : "var(--text-muted)" }}>
        {emAndamento ? (
          <span style={{ display: "inline-flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
            <Loader2 size={14} color="var(--accent)" style={{ animation: "spin 0.9s linear infinite", flexShrink: 0 }} />
            <strong style={{ color: "var(--text-primary)" }}>{textoDaFase(leitura)}</strong>
            {leitura && <span style={{ fontFamily: "monospace" }} title="Tempo decorrido">{fmtCronometro(leitura.segundos)}</span>}
            <span>Pode fechar a janela: a leitura continua.</span>
          </span>
        ) : falha || aviso}
      </div>
      {podeLer && (
        <button type="button" className="btn btn-secondary btn-sm" disabled={emAndamento} onClick={onAtualizar}
          title="O agente lê agora as câmeras e as gravações no equipamento, sem fazer backup"
          style={{ display: "flex", alignItems: "center", gap: 6, marginLeft: "auto" }}>
          <RefreshCw size={13} /> {rotulo}
        </button>
      )}
    </div>
  );
}
