import { Video } from "lucide-react";
import { NvrCamera } from "../../../../api/types";
import StatusBadge from "../../../../components/StatusBadge";
import { fmtDate } from "../../../../utils/date";
import MiniCalendar from "./MiniCalendar";

/** Rede e gravação da câmera (do relatório do agente), como a antiga janela "Gravações" calculava. */
export function situacaoGravacao(cam: NvrCamera): { rede: string; gravacao: string | null } {
  const rede = cam.status_comunicacao || "DESCONHECIDO";
  let gravacao = cam.status_gravacao || null;
  if (!gravacao && cam.gravacao) {
    const g = cam.gravacao;
    const gravouHoje = g.mapa ? /[█▒]$/.test(g.mapa) : (g.total_dias ?? 0) > 0;
    gravacao = gravouHoje ? "COM_GRAVACAO" : "SEM_GRAVACAO";
  }
  if (gravacao === "SEM_GRAVACAO" && cam.sem_gravacao_prolongada) gravacao = "SEM_GRAVACAO_PROLONGADA";
  return { rede, gravacao };
}

function diasGravados(g: NonNullable<NvrCamera["gravacao"]>): string {
  if (typeof g.dias_gravados === "number") return g.dias_gravados >= 730 ? "730+" : String(g.dias_gravados);
  if (g.dias_gravados === null && g.total_dias == null) return "—";
  return `${g.total_dias || 0} de 15`;
}

function Linha({ rotulo, children }: { rotulo: string; children: React.ReactNode }) {
  return (
    <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 10, fontSize: 13 }}>
      <span style={{ color: "var(--text-muted)" }}>{rotulo}</span>
      <span style={{ textAlign: "right", minWidth: 0, overflowWrap: "anywhere" }}>{children}</span>
    </div>
  );
}

/** Bloco "Gravação" da Galeria e Gravações: situação da câmera, dias gravados, pasta (Digifort) e o mapa de 15 dias. */
export default function GravacaoCamera({ cam, dataDoMapa, verificando }: {
  cam: NvrCamera;
  /** Data da leitura que gerou o mapa (o último dia do mapa) */
  dataDoMapa: string | null;
  /** Leitura de câmeras em andamento e esta câmera ainda sem mapa */
  verificando: boolean;
}) {
  const g = cam.gravacao;
  const { rede, gravacao } = situacaoGravacao(cam);
  return (
    <div style={{ border: "1px solid var(--border)", borderRadius: 8, padding: "12px 14px", background: "var(--surface)", display: "flex", flexDirection: "column", gap: 10 }}>
      <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
        <Video size={15} color="var(--primary)" />
        <span style={{ fontWeight: 700, fontSize: 13 }}>Gravação</span>
        {dataDoMapa && <span style={{ marginLeft: "auto", fontSize: 11, color: "var(--text-muted)" }}>lida em {fmtDate(dataDoMapa)}</span>}
      </div>
      {!g && !cam.status_comunicacao ? (
        <div style={{ fontSize: 12, color: "var(--text-muted)" }}>
          {verificando ? "Verificando…" : "O agente ainda não informou a gravação desta câmera. Use \"Atualizar câmeras\"."}
        </div>
      ) : (
        <>
          <Linha rotulo="Rede"><StatusBadge status={rede} /></Linha>
          <Linha rotulo="Gravação">
            {verificando ? <span className="badge muted">Verificando…</span> : gravacao ? <StatusBadge status={gravacao} /> : "—"}
          </Linha>
          {g && <Linha rotulo="Dias gravados">{verificando ? "Verificando…" : diasGravados(g)}</Linha>}
          {g && "pasta_gravacao" in g && (
            <Linha rotulo="Pasta de gravação">
              <span style={{ fontFamily: "monospace", fontSize: 12, color: g.pasta_gravacao ? "inherit" : "var(--warn)" }}>
                {g.pasta_gravacao || "Sem pasta"}
              </span>
            </Linha>
          )}
          {g?.mapa && (
            <div>
              <div style={{ fontSize: 12, color: "var(--text-muted)", marginBottom: 6 }}>Mapa (15 dias)</div>
              <MiniCalendar mapStr={g.mapa} referenceDate={dataDoMapa} />
            </div>
          )}
        </>
      )}
    </div>
  );
}
