import { HardDrive } from "lucide-react";
import {
  fmtBytes,
  fmtHoras,
  LEVEL_COLOR,
  PHYSICAL_LABEL,
  PhysicalDisk,
  PhysicalDisks,
  physicalLevel,
} from "../telemetry";

// SMART dos discos físicos do servidor (agente >= 1.1.76). Sem SMART (máquina virtual, RAID): a linha compacta some
// e só o modal mostra o aviso discreto, para não parecer problema.

function corNivel(d: PhysicalDisk): string {
  return d.nivel === "indisponivel" ? "var(--text-muted)" : LEVEL_COLOR[d.nivel];
}

function badgeNivel(d: PhysicalDisk): string {
  return d.nivel === "indisponivel" ? "muted" : d.nivel;
}

// Uma linha para cartões: "Discos físicos: 2 saudáveis" ou "1 crítico · ST4000 — SMART prevê falha"
export function PhysicalDisksLine({ p, fontSize = 11 }: { p: PhysicalDisks | null; fontSize?: number }) {
  const nivel = physicalLevel(p);
  if (!p || !nivel) return null;
  const problemas = p.discos.filter((d) => d.nivel === "err" || d.nivel === "warn");
  const pior = problemas.find((d) => d.nivel === "err") ?? problemas[0];
  const saudaveis = p.discos.filter((d) => d.nivel === "ok").length;
  // Contagem primeiro: em cartão estreito o resto é cortado (o detalhe completo fica no title e no modal)
  const criticos = problemas.filter((d) => d.nivel === "err").length;
  const atencao = problemas.length - criticos;
  const resumo = [
    criticos ? `${criticos} ${criticos === 1 ? "crítico" : "críticos"}` : null,
    atencao ? `${atencao} em atenção` : null,
  ].filter(Boolean).join(", ");
  const texto = pior
    ? `${resumo} · ${pior.modelo}: ${pior.motivos[0] ?? PHYSICAL_LABEL[pior.nivel]}`
    : `${saudaveis} ${saudaveis === 1 ? "saudável" : "saudáveis"}`;
  return (
    <div
      style={{ display: "flex", alignItems: "center", gap: 6, fontSize, minWidth: 0 }}
      title={problemas.map((d) => `${d.modelo}: ${d.motivos.join("; ")}`).join("\n") || undefined}
    >
      <HardDrive size={fontSize + 1} color={LEVEL_COLOR[nivel]} style={{ flexShrink: 0 }} />
      <span style={{ color: "var(--text-muted)", whiteSpace: "nowrap" }}>Discos físicos:</span>
      <span
        style={{
          color: pior ? LEVEL_COLOR[nivel] : "var(--text-primary)",
          fontWeight: 600,
          overflow: "hidden",
          textOverflow: "ellipsis",
          whiteSpace: "nowrap",
        }}
      >
        {texto}
      </span>
    </div>
  );
}

// Tabela do modal "Saúde do Servidor"
export function PhysicalDisksTable({ p }: { p: PhysicalDisks }) {
  const comSmart = p.discos.filter((d) => d.nivel !== "indisponivel");
  return (
    <div>
      {comSmart.length > 0 && (
        <div className="table-wrap">
          <div style={{ overflowX: "auto" }}>
            <table>
              <thead>
                <tr>
                  <th>Disco</th>
                  <th>Tipo</th>
                  <th>Estado</th>
                  <th>Temperatura</th>
                  <th>Tempo ligado</th>
                  <th>Desgaste</th>
                  <th>Erros</th>
                </tr>
              </thead>
              <tbody>
                {comSmart.map((d, i) => {
                  const erros = (d.errosLeitura ?? 0) + (d.errosEscrita ?? 0);
                  const temErros = d.errosLeitura !== null || d.errosEscrita !== null;
                  return (
                    <tr key={d.modelo + i}>
                      <td>
                        <div style={{ fontWeight: 600 }}>{d.modelo}</div>
                        <div style={{ fontSize: 11, color: "var(--text-muted)" }}>
                          {[fmtBytes(d.tamanhoBytes), d.serial ? `série ${d.serial}` : null]
                            .filter((x) => x && x !== "—")
                            .join(" · ")}
                        </div>
                      </td>
                      <td>{[d.tipo, d.barramento].filter(Boolean).join(" · ") || "—"}</td>
                      <td>
                        <span className={"badge " + badgeNivel(d)}>
                          <span className={"dot " + badgeNivel(d)} />
                          {PHYSICAL_LABEL[d.nivel]}
                        </span>
                        {d.motivos.length > 0 && (
                          <div style={{ fontSize: 11, color: corNivel(d), marginTop: 4 }}>
                            {d.motivos.join("; ")}
                          </div>
                        )}
                      </td>
                      <td>{d.temperatura !== null ? `${Math.round(d.temperatura)} °C` : "—"}</td>
                      <td>{fmtHoras(d.horasLigado)}</td>
                      <td>{d.desgaste !== null ? `${Math.round(d.desgaste)}%` : "—"}</td>
                      <td style={erros > 0 ? { color: "var(--warn)", fontWeight: 600 } : {}}>
                        {temErros ? erros.toLocaleString("pt-BR") : "—"}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
      )}
      {!p.disponivel && (
        <div style={{ fontSize: 12, color: "var(--text-muted)" }}>
          {"SMART indisponível" + (p.motivo ? ` (${p.motivo})` : "") + "."}
        </div>
      )}
      <div style={{ fontSize: 12, color: "var(--text-muted)", marginTop: 6 }}>
        {"Lido pelo Windows a cada 30 min" +
          (p.lidoHaMin !== null ? ` (última leitura há ${Math.round(p.lidoHaMin)} min)` : "") +
          ". Atenção: aviso do Windows, erros não corrigidos, temperatura alta ou SSD com 80% de desgaste; crítico: falha prevista pelo SMART, disco não íntegro, temperatura muito alta ou SSD com 90% de desgaste."}
      </div>
    </div>
  );
}
