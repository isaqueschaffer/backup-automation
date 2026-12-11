import { useMemo, useState } from "react";
import { CORES_SERIE, marcas, rotuloTempo, useLargura } from "./base";

export interface PontoLinha { t: number; v: number; min?: number; max?: number }
export interface SerieLinha { nome: string; pontos: PontoLinha[]; cor?: string }

const MARGEM = { dir: 10, topo: 8, base: 22 };

// Gráfico de linhas no tempo, com um eixo só. Com uma série, a faixa clara mostra o mínimo e o máximo de cada
// intervalo. `passoMs`: distância normal entre pontos; um buraco maior que isso interrompe a linha (sem leitura).
export default function GraficoLinhas({
  titulo, series, inicio, fim, formato, passoMs, altura = 170, yMin, yMax, comHora = false, contagem = false,
}: {
  titulo: string;
  series: SerieLinha[];
  inicio: number;
  fim: number;
  formato: (v: number) => string;
  passoMs?: number;
  altura?: number;
  yMin?: number;
  yMax?: number;
  comHora?: boolean;
  contagem?: boolean; // quantidades: o eixo só marca números inteiros
}) {
  const { ref, largura } = useLargura<HTMLDivElement>();
  const [alvo, setAlvo] = useState<number | null>(null);
  const [tabela, setTabela] = useState(false);

  const visiveis = series.filter((s) => s.pontos.length > 0).slice(0, CORES_SERIE.length);
  const ocultas = series.filter((s) => s.pontos.length > 0).length - visiveis.length;
  const tempos = useMemo(
    () => [...new Set(visiveis.flatMap((s) => s.pontos.map((p) => p.t)))].sort((a, b) => a - b),
    [series], // eslint-disable-line react-hooks/exhaustive-deps
  );
  const unica = visiveis.length === 1;
  const valores = visiveis.flatMap((s) => s.pontos.flatMap((p) => (unica ? [p.v, p.min ?? p.v, p.max ?? p.v] : [p.v])));
  const menor = yMin ?? Math.min(0, ...valores);
  const maior = yMax ?? Math.max(...valores, menor + 1);
  const ticks = contagem
    ? marcas(menor, maior, Math.max(1, Math.min(4, Math.ceil(maior - menor)))).filter(Number.isInteger)
    : marcas(menor, maior);
  const y0 = ticks[0], y1 = ticks[ticks.length - 1];
  const t0 = Math.min(inicio, tempos[0] ?? inicio);
  const t1 = Math.max(fim, t0 + 1);

  // A margem acompanha o maior rótulo do eixo ("-30 dBm", "15 Mb/s"), para nenhum sair cortado
  const esq = Math.max(34, ...ticks.map((v) => formato(v).length * 6.2 + 12));
  const W = Math.max(largura - esq - MARGEM.dir, 10);
  const H = altura - MARGEM.topo - MARGEM.base;
  const x = (t: number) => esq + ((t - t0) / (t1 - t0)) * W;
  const y = (v: number) => MARGEM.topo + H - ((v - y0) / (y1 - y0 || 1)) * H;

  const trechos = (pontos: PontoLinha[]) => {
    const saida: PontoLinha[][] = [];
    for (const p of pontos) {
      const atual = saida[saida.length - 1];
      if (atual && (!passoMs || p.t - atual[atual.length - 1].t <= passoMs * 2.5)) atual.push(p);
      else saida.push([p]);
    }
    return saida;
  };
  const caminho = (ps: PontoLinha[]) => ps.map((p, i) => `${i ? "L" : "M"}${x(p.t).toFixed(1)},${y(p.v).toFixed(1)}`).join("");

  const mover = (e: React.PointerEvent<SVGSVGElement>) => {
    if (!tempos.length) return;
    const px = e.clientX - e.currentTarget.getBoundingClientRect().left;
    const t = t0 + ((px - esq) / W) * (t1 - t0);
    let melhor = tempos[0];
    for (const c of tempos) if (Math.abs(c - t) < Math.abs(melhor - t)) melhor = c;
    setAlvo(melhor);
  };

  const quando = (t: number) => new Date(t).toLocaleString("pt-BR",
    comHora ? { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" }
      : { day: "2-digit", month: "2-digit", year: "numeric" });
  const noAlvo = alvo === null ? [] : visiveis.map((s, i) => ({
    nome: s.nome, cor: s.cor ?? CORES_SERIE[i], ponto: s.pontos.find((p) => p.t === alvo),
  })).filter((i) => i.ponto);
  const marcasX = Math.max(2, Math.min(6, Math.floor(W / 90)));

  return (
    <div className="grafico">
      <div className="grafico-topo">
        <span className="grafico-titulo">{titulo}</span>
        {tempos.length > 0 && (
          <button type="button" className="grafico-alternar" onClick={() => setTabela((v) => !v)}>
            {tabela ? "Ver gráfico" : "Ver tabela"}
          </button>
        )}
      </div>
      {visiveis.length > 1 && (
        <div className="grafico-legenda">
          {visiveis.map((s, i) => (
            <span key={s.nome}><i style={{ background: s.cor ?? CORES_SERIE[i] }} />{s.nome}</span>
          ))}
          {ocultas > 0 && <span>+{ocultas} não mostradas</span>}
        </div>
      )}
      <div ref={ref} style={{ position: "relative" }}>
        {!tempos.length ? (
          <div className="grafico-vazio" style={{ height: altura }}>Sem leituras neste período.</div>
        ) : tabela ? (
          <div className="grafico-tabela" style={{ maxHeight: altura }}>
            <table>
              <thead><tr><th>Quando</th>{visiveis.map((s) => <th key={s.nome}>{s.nome}</th>)}</tr></thead>
              <tbody>
                {[...tempos].reverse().slice(0, 500).map((t) => (
                  <tr key={t}>
                    <td>{quando(t)}</td>
                    {visiveis.map((s) => {
                      const p = s.pontos.find((q) => q.t === t);
                      return <td key={s.nome}>{p ? formato(p.v) : "—"}</td>;
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : largura > 0 && (
          <svg width={largura} height={altura} role="img" aria-label={titulo} onPointerMove={mover}
            onPointerLeave={() => setAlvo(null)} style={{ display: "block", touchAction: "pan-y" }}>
            {ticks.map((v) => (
              <g key={v}>
                <line x1={esq} x2={esq + W} y1={y(v)} y2={y(v)} className="grafico-grade" />
                <text x={esq - 6} y={y(v) + 3.5} textAnchor="end" className="grafico-eixo">{formato(v)}</text>
              </g>
            ))}
            {Array.from({ length: marcasX }, (_, i) => {
              const t = t0 + ((t1 - t0) * i) / (marcasX - 1);
              return (
                <text key={i} x={x(t)} y={altura - 6} className="grafico-eixo"
                  textAnchor={i === 0 ? "start" : i === marcasX - 1 ? "end" : "middle"}>
                  {rotuloTempo(t, t1 - t0)}
                </text>
              );
            })}
            {visiveis.map((s, i) => {
              const cor = s.cor ?? CORES_SERIE[i];
              return (
                <g key={s.nome}>
                  {trechos(s.pontos).map((ps, j) => (
                    <g key={j}>
                      {unica && ps.length > 1 && ps.some((p) => p.max !== p.min) && (
                        <path fill={cor} opacity={0.14}
                          d={caminho(ps.map((p) => ({ t: p.t, v: p.max ?? p.v })))
                            + [...ps].reverse().map((p) => `L${x(p.t).toFixed(1)},${y(p.min ?? p.v).toFixed(1)}`).join("") + "Z"} />
                      )}
                      {ps.length > 1
                        ? <path d={caminho(ps)} fill="none" stroke={cor} strokeWidth={2} strokeLinejoin="round" strokeLinecap="round" />
                        : <circle cx={x(ps[0].t)} cy={y(ps[0].v)} r={4} fill={cor} />}
                    </g>
                  ))}
                </g>
              );
            })}
            {alvo !== null && (
              <g pointerEvents="none">
                <line x1={x(alvo)} x2={x(alvo)} y1={MARGEM.topo} y2={MARGEM.topo + H} className="grafico-mira" />
                {noAlvo.map((i) => (
                  <circle key={i.nome} cx={x(alvo)} cy={y(i.ponto!.v)} r={4} fill={i.cor} stroke="var(--bg-surface)" strokeWidth={2} />
                ))}
              </g>
            )}
          </svg>
        )}
        {!tabela && alvo !== null && noAlvo.length > 0 && (
          <div className="grafico-dica" style={x(alvo) > largura / 2 ? { right: largura - x(alvo) + 10 } : { left: x(alvo) + 10 }}>
            <div className="grafico-dica-quando">{quando(alvo)}</div>
            {noAlvo.map((i) => (
              <div key={i.nome}>
                <i style={{ background: i.cor }} />
                {visiveis.length > 1 && <span>{i.nome}</span>}
                <strong>{formato(i.ponto!.v)}</strong>
                {unica && i.ponto!.max !== i.ponto!.min && (
                  <span>({formato(i.ponto!.min!)} a {formato(i.ponto!.max!)})</span>
                )}
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
