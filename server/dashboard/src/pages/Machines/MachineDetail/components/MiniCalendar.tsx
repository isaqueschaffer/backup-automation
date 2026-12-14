// Caracteres do mapa de 15 dias (o último é o dia do relatório): █ gravou (acima de 10%), ▒ parcial (acima de 0% até 10%,
// Digifort: qualquer registro no dia), ░ não gravou (nenhum registro), · sem histórico (dia anterior à primeira gravação),
// ? não verificado (o NVR não respondeu à busca do dia; agente 1.1.72+). Não é "sem gravação".
const DIA = {
  "█": { rotulo: "Gravou (mais de 10% do dia)", cor: "var(--ok)" },
  "▒": { rotulo: "Gravou parcialmente (até 10% do dia)", cor: "var(--warn)" },
  "·": { rotulo: "Sem histórico (anterior à primeira gravação)", cor: "rgba(100,116,139,0.55)" },
  "?": { rotulo: "Não verificado (o NVR não respondeu à busca deste dia)", cor: "rgba(100,116,139,0.35)" },
} as const;
const DIA_FALHOU = { rotulo: "Falhou", cor: "var(--err)" };

export default function MiniCalendar({ mapStr, referenceDate }: { mapStr: string; referenceDate: string | null }) {
  if (!mapStr) return <span>—</span>;
  // Data do servidor é naive em UTC (REGRA-001): sem o "Z" uma leitura feita à noite deslocaria o mapa em um dia
  const refDate = referenceDate ? new Date(/Z|[+-]\d\d:\d\d$/.test(referenceDate) ? referenceDate : referenceDate + "Z") : new Date();
  return (
    <div style={{ display: "grid", gridTemplateColumns: "repeat(5, 1fr)", gap: "4px", width: "fit-content" }}>
      {mapStr.split("").map((char, i) => {
        const estado = DIA[char as keyof typeof DIA] ?? DIA_FALHOU;
        const daysAgo = (mapStr.length - 1) - i;
        const d = new Date(refDate);
        d.setDate(d.getDate() - daysAgo);
        const dateStr = d.toLocaleDateString("pt-BR", { day: "2-digit", month: "2-digit" });
        return (
          <div key={i} title={`${dateStr}: ${estado.rotulo}`}
            style={{
              width: 26, height: 18, flexShrink: 0, borderRadius: 2,
              backgroundColor: estado.cor,
              border: char === "?" ? "1px dashed rgba(148,163,184,0.9)" : "1px solid rgb(var(--tinta) / 0.15)", color: "white",
              display: "flex", cursor: "help", transition: "transform 0.1s",
              alignItems: "center", justifyContent: "center"
            }}
            onMouseEnter={e => e.currentTarget.style.transform = "scale(1.15)"}
            onMouseLeave={e => e.currentTarget.style.transform = "scale(1)"}
          >
            <span style={{ fontSize: 9, fontWeight: 700, letterSpacing: "-0.3px" }}>{dateStr}</span>
          </div>
        );
      })}
    </div>
  );
}
