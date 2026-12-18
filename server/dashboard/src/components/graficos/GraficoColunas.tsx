import { useState } from "react";
import { marcas, useLargura } from "./base";

export interface Coluna { chave: string; rotulo: string; valores: number[] }

const MARGEM = { esq: 32, dir: 6, topo: 8, base: 22 };

// Colunas empilhadas (uma por dia). `partes` dá nome e cor de cada pedaço, na ordem de `Coluna.valores`.
export default function GraficoColunas({
  titulo, partes, colunas, altura = 160,
}: {
  titulo: string;
  partes: { nome: string; cor: string }[];
  colunas: Coluna[];
  altura?: number;
}) {
  const { ref, largura } = useLargura<HTMLDivElement>();
  const [alvo, setAlvo] = useState<number | null>(null);
  const maior = Math.max(1, ...colunas.map((c) => c.valores.reduce((a, b) => a + b, 0)));
  const ticks = marcas(0, maior, Math.min(4, maior)).filter((v) => Number.isInteger(v));
  const topo = Math.max(ticks[ticks.length - 1] ?? maior, maior);
  const W = Math.max(largura - MARGEM.esq - MARGEM.dir, 10);
  const H = altura - MARGEM.topo - MARGEM.base;
  const faixa = W / Math.max(colunas.length, 1);
  const espessura = Math.max(1, Math.min(24, faixa - 2));
  const cadaRotulo = Math.max(1, Math.ceil(colunas.length / Math.max(1, Math.floor(W / 52))));
  const c = alvo === null ? null : colunas[alvo];

  return (
    <div className="grafico">
      <div className="grafico-topo"><span className="grafico-titulo">{titulo}</span></div>
      <div className="grafico-legenda">
        {partes.map((p) => <span key={p.nome}><i style={{ background: p.cor }} />{p.nome}</span>)}
      </div>
      <div ref={ref} style={{ position: "relative" }}>
        {!colunas.length ? (
          <div className="grafico-vazio" style={{ height: altura }}>Nada neste período.</div>
        ) : largura > 0 && (
          <svg width={largura} height={altura} role="img" aria-label={titulo} style={{ display: "block" }}
            onPointerLeave={() => setAlvo(null)}>
            {ticks.map((v) => {
              const yv = MARGEM.topo + H - (v / topo) * H;
              return (
                <g key={v}>
                  <line x1={MARGEM.esq} x2={MARGEM.esq + W} y1={yv} y2={yv} className="grafico-grade" />
                  <text x={MARGEM.esq - 6} y={yv + 3.5} textAnchor="end" className="grafico-eixo">{v}</text>
                </g>
              );
            })}
            {colunas.map((col, i) => {
              const esquerda = MARGEM.esq + i * faixa + (faixa - espessura) / 2;
              let base = MARGEM.topo + H;
              return (
                <g key={col.chave} onPointerEnter={() => setAlvo(i)} onPointerDown={() => setAlvo(i)}>
                  <rect x={MARGEM.esq + i * faixa} y={MARGEM.topo} width={faixa} height={H}
                    fill={alvo === i ? "rgb(var(--tinta) / 0.05)" : "transparent"} />
                  {col.valores.map((v, j) => {
                    if (!v) return null;
                    const alt = (v / topo) * H;
                    base -= alt;
                    return <rect key={j} x={esquerda} y={base} width={espessura} height={Math.max(alt - 2, 1)}
                      rx={Math.min(3, espessura / 2)} fill={partes[j].cor} />;
                  })}
                  {i % cadaRotulo === 0 && (
                    <text x={esquerda + espessura / 2} y={altura - 6} textAnchor="middle" className="grafico-eixo">{col.rotulo}</text>
                  )}
                </g>
              );
            })}
          </svg>
        )}
        {c && (
          <div className="grafico-dica" style={alvo! > colunas.length / 2
            ? { right: largura - (MARGEM.esq + alvo! * faixa) + 6 }
            : { left: MARGEM.esq + (alvo! + 1) * faixa + 6 }}>
            <div className="grafico-dica-quando">{c.rotulo}</div>
            {partes.map((p, j) => (
              <div key={p.nome}><i style={{ background: p.cor }} /><span>{p.nome}</span><strong>{c.valores[j]}</strong></div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
