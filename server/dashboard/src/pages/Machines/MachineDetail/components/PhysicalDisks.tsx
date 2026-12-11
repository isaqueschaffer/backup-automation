import { ReactNode } from "react";
import { HardDrive } from "lucide-react";
import {
  DiskGroup,
  fmtBytes,
  fmtHoras,
  LEVEL_COLOR,
  PHYSICAL_LABEL,
  PhysicalDisk,
  PhysicalDisks,
  physicalLevel,
  setoresRuins,
  TelemetryDisk,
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

// Fatos curtos de um disco: temperatura, tempo ligado, vida útil (SSD) e setores ruins
export function diskFacts(d: PhysicalDisk): string[] {
  const fatos: string[] = [];
  if (d.temperatura !== null) fatos.push(`${Math.round(d.temperatura)} °C`);
  if (d.horasLigado !== null) fatos.push(`${fmtHoras(d.horasLigado)} ligado`);
  if (d.vidaRestante !== null) fatos.push(`vida útil restante ${Math.round(d.vidaRestante)}%`);
  const ruins = setoresRuins(d);
  if (ruins !== null) fatos.push(ruins === 0 ? "nenhum setor ruim" : `${ruins.toLocaleString("pt-BR")} setor(es) ruim(ns)`);
  const contadores: [number | null, string][] = [
    [d.errosCrc, "erro(s) de cabo (CRC)"],
    [d.comandosExpirados, "comando(s) expirado(s)"],
    [d.errosNaoCorrigidos, "erro(s) não corrigível(is)"],
    [d.desligamentosBruscos, "desligamento(s) brusco(s)"],
  ];
  for (const [n, texto] of contadores) if (n) fatos.push(`${n.toLocaleString("pt-BR")} ${texto}`);
  return fatos;
}

export const LEGENDA_SMART =
  "Atenção: aviso do Windows, setores realocados/pendentes, erros não corrigidos, temperatura alta, SSD com 20% ou menos de vida útil ou HD com mais de 5 anos ligado (vida útil típica). Crítico: falha prevista pelo SMART, disco não íntegro, muitos setores ruins, temperatura muito alta ou SSD com 10% ou menos de vida útil. HD não tem medida de vida útil em %: o que indica desgaste é a idade e os setores ruins. Erros de cabo (CRC), comandos expirados, erros não corrigíveis e desligamentos bruscos são contadores desde a fábrica, só informativos: preocupa quando sobem (CRC costuma ser cabo ou porta SATA; acompanhe no Histórico).";

// Cabeçalho de um disco físico dentro do agrupamento (modelo, tipo, tamanho, estado e fatos)
function DiskGroupHeader({ g, compact }: { g: DiskGroup; compact: boolean }) {
  const d = g.fisico;
  if (!d) {
    return (
      <div style={{ display: "flex", alignItems: "center", gap: 6, fontSize: compact ? 11 : 12, color: "var(--text-muted)" }}>
        <HardDrive size={compact ? 12 : 13} /> Outras unidades
      </div>
    );
  }
  const fatos = d.nivel === "indisponivel" ? [] : diskFacts(d);
  const raid = d.vd
    ? [d.raidNivel, d.raidEstado, d.raidMembros ? `${d.raidMembros} ${d.raidMembros === 1 ? "disco" : "discos"}` : null]
        .filter(Boolean)
        .join(" · ")
    : null;
  const tamanho = fmtBytes(d.tamanhoBytes) !== "—" ? fmtBytes(d.tamanhoBytes) + (d.vd ? " úteis" : "") : null;
  const sub = [raid, d.tipo, tamanho, compact || d.vd ? null : d.serial ? `série ${d.serial}` : null]
    .filter(Boolean)
    .join(" · ");
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 3, minWidth: 0 }}>
      <div style={{ display: "flex", alignItems: "center", gap: 6, minWidth: 0 }}>
        <HardDrive size={compact ? 12 : 14} color={corNivel(d)} style={{ flexShrink: 0 }} />
        <span
          style={{ fontWeight: 700, fontSize: compact ? 12 : 13, color: "var(--text-primary)", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}
          title={d.modelo}
        >
          {d.modelo}
        </span>
        {sub && <span style={{ fontSize: 11, color: "var(--text-muted)", whiteSpace: "nowrap" }}>{sub}</span>}
        <span className={"badge " + badgeNivel(d)} style={{ marginLeft: "auto", padding: "1px 7px", fontSize: 9, flexShrink: 0 }}>
          {d.nivel !== "indisponivel" && <span className={"dot " + badgeNivel(d)} />}
          {d.nivel === "indisponivel" ? (d.vd ? "Estado do RAID não lido" : d.raid ? "Sem SMART (RAID)" : d.virtual ? "Disco virtual" : "Sem SMART") : PHYSICAL_LABEL[d.nivel]}
        </span>
      </div>
      {fatos.length > 0 && (
        <div style={{ fontSize: 11, color: "var(--text-secondary)" }}>{fatos.join(" · ")}</div>
      )}
      {d.motivos.length > 0 && (
        <div style={{ fontSize: 11, color: corNivel(d), fontWeight: 600 }}>{d.motivos.join("; ")}</div>
      )}
    </div>
  );
}

// Discos de verdade de um RAID (controladora lida pelo perccli/MegaCli, agente >= 1.1.89), dentro do disco virtual
export function RaidMembers({ membros, compact = false }: { membros: PhysicalDisk[]; compact?: boolean }) {
  if (membros.length === 0) return null;
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 4, paddingLeft: compact ? 6 : 10, borderLeft: "2px solid var(--border)" }}>
      {membros.map((m, i) => {
        const fatos = [
          ...diskFacts(m),
          compact ? null : fmtBytes(m.tamanhoBytes) !== "—" ? fmtBytes(m.tamanhoBytes) : null,
          m.errosMidia ? `${m.errosMidia.toLocaleString("pt-BR")} erro(s) de mídia` : null,
          !compact && m.serial ? `série ${m.serial}` : null,
        ].filter(Boolean);
        return (
          <div key={(m.slot ?? m.modelo) + i} style={{ fontSize: compact ? 11 : 12, minWidth: 0 }}>
            <div style={{ display: "flex", alignItems: "center", gap: 6, minWidth: 0 }}>
              <span className={"dot " + badgeNivel(m)} style={{ flexShrink: 0 }} />
              {m.slot && <span style={{ color: "var(--text-muted)", whiteSpace: "nowrap" }}>Slot {m.slot}</span>}
              <span style={{ fontWeight: 600, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }} title={m.modelo}>
                {m.modelo.replace(/\s*\(slot [^)]*\)$/, "")}
              </span>
              <span style={{ marginLeft: "auto", color: corNivel(m), fontWeight: 600, whiteSpace: "nowrap" }}>{m.estado ?? PHYSICAL_LABEL[m.nivel]}</span>
            </div>
            {fatos.length > 0 && <div style={{ fontSize: 11, color: "var(--text-secondary)", paddingLeft: 14 }}>{fatos.join(" · ")}</div>}
            {m.motivos.length > 0 && (
              <div style={{ fontSize: 11, color: corNivel(m), fontWeight: 600, paddingLeft: 14 }}>{m.motivos.join("; ")}</div>
            )}
          </div>
        );
      })}
    </div>
  );
}

// Discos agrupados: cada disco físico com as suas partições logo abaixo (a forma de desenhar a partição varia:
// barra no cartão, tabela no modal)
export function DiskGroups({
  groups,
  compact = false,
  renderParticoes,
}: {
  groups: DiskGroup[];
  compact?: boolean;
  renderParticoes: (parts: TelemetryDisk[]) => ReactNode;
}) {
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: compact ? 10 : 14 }}>
      {groups.map((g, i) => (
        <div
          key={(g.fisico?.modelo ?? "outras") + i}
          style={{
            border: "1px solid var(--border)",
            borderLeft: g.fisico && g.fisico.nivel !== "indisponivel" && g.fisico.nivel !== "ok"
              ? `3px solid ${LEVEL_COLOR[g.fisico.nivel]}`
              : "1px solid var(--border)",
            borderRadius: "var(--radius-sm)",
            padding: compact ? "8px 10px" : "12px 14px",
            display: "flex",
            flexDirection: "column",
            gap: 8,
          }}
        >
          <DiskGroupHeader g={g} compact={compact} />
          <RaidMembers membros={g.membros} compact={compact} />
          {g.particoes.length > 0 ? (
            renderParticoes(g.particoes)
          ) : (
            <div style={{ fontSize: 11, color: "var(--text-muted)", fontStyle: "italic" }}>Sem unidade com letra neste disco.</div>
          )}
        </div>
      ))}
    </div>
  );
}

// Tabela do modal quando o agente não informa as unidades de cada disco (agente 1.1.76): discos físicos à parte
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
                  <th>Vida útil</th>
                  <th>Setores ruins</th>
                </tr>
              </thead>
              <tbody>
                {comSmart.map((d, i) => {
                  const ruins = setoresRuins(d);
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
                          <div style={{ fontSize: 11, color: corNivel(d), marginTop: 4 }}>{d.motivos.join("; ")}</div>
                        )}
                      </td>
                      <td>{d.temperatura !== null ? `${Math.round(d.temperatura)} °C` : "—"}</td>
                      <td>{fmtHoras(d.horasLigado)}</td>
                      <td>{d.vidaRestante !== null ? `${Math.round(d.vidaRestante)}% restante` : "—"}</td>
                      <td style={ruins ? { color: "var(--warn)", fontWeight: 600 } : {}}>
                        {ruins !== null ? ruins.toLocaleString("pt-BR") : "—"}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
      )}
      <SmartRodape p={p} />
    </div>
  );
}

export function SmartRodape({ p }: { p: PhysicalDisks }) {
  return (
    <>
      {p.controladoras.map((c, i) => (
        <div key={c.modelo + i} style={{ fontSize: 12, color: "var(--text-secondary)", marginTop: 6 }}>
          {`Controladora ${c.modelo}` + (c.ferramenta ? ` (lida pelo ${c.ferramenta})` : "") + ". Bateria do cache: "}
          {c.bateria ? (
            <span style={{ color: c.bateria.ok ? "var(--ok)" : "var(--warn)", fontWeight: 600 }}>{c.bateria.estado}</span>
          ) : (
            "não informada"
          )}
          .
        </div>
      ))}
      {p.peloSmartctl && (
        <div style={{ fontSize: 12, color: "var(--text-muted)", marginTop: 6 }}>
          Discos atrás da controladora lidos pelo smartmontools: mostra a saúde de cada disco, mas a controladora não
          informa o estado do RAID. O nível do RAID é deduzido pelo tamanho dos discos.
        </div>
      )}
      {p.semUtilitarioRaid && (
        <div style={{ fontSize: 12, color: "var(--text-muted)", marginTop: 6 }}>
          Para ver os discos atrás da controladora: PERC H330 em diante, copie o perccli64.exe para a pasta
          "ferramentas" na instalação do agente; PERC 6/i e H700, o MegaCli64.exe na mesma pasta; SAS 6/iR (volume
          "Dell VIRTUAL DISK"), instale o smartmontools no servidor.
        </div>
      )}
      {!p.disponivel && (
        <div style={{ fontSize: 12, color: "var(--text-muted)", marginTop: 6 }}>
          {"SMART indisponível" + (p.motivo ? ` (${p.motivo})` : "") + "."}
        </div>
      )}
      <div style={{ fontSize: 12, color: "var(--text-muted)", marginTop: 6 }}>
        {"SMART lido pelo Windows a cada 30 min" +
          (p.lidoHaMin !== null ? ` (última leitura há ${Math.round(p.lidoHaMin)} min)` : "") +
          ". " + LEGENDA_SMART}
      </div>
    </>
  );
}
