import { useState } from "react";
import type { ResumoHistorico } from "../../../../api/historico";
import { fmtDate, fmtDay } from "../../../../utils/date";
import { diaCurto, fmtDuracao, numeroBr } from "./formatos";

const corDoDia = (p: number | null) =>
  p === null ? "var(--bg-hover)" : p >= 99.5 ? "var(--ok)" : p >= 95 ? "var(--warn)" : "var(--err)";

export default function SecaoDisponibilidade({ dados }: { dados: ResumoHistorico }) {
  const d = dados.disponibilidade;
  const [todas, setTodas] = useState(false);
  const inicio = Date.parse(dados.inicio);
  const total = Math.max(Date.parse(dados.fim) - inicio, 1);
  // Em períodos longos o que importa nas pontas da linha do tempo é o ano, não a hora
  const ponta = (s: string) => (total > 120 * 86400_000 ? fmtDay(s) : fmtDate(s, { short: true }));
  const trecho = (a: string, b: string | null) => {
    const esq = ((Date.parse(a) - inicio) / total) * 100;
    const dir = ((Date.parse(b ?? dados.fim) - inicio) / total) * 100;
    const left = Math.max(esq, 0);
    return { left: `${left}%`, width: `max(2px, ${Math.max(Math.min(dir, 100) - left, 0)}%)` };
  };

  return (
    <section className="card hist-secao">
      <h3 className="section-title">Disponibilidade do agente</h3>
      {d.percentual === null ? (
        <div className="grafico-vazio" style={{ height: 60 }}>Sem dados de disponibilidade neste período.</div>
      ) : (
        <>
          <div className="hist-faixa" aria-label="Linha do tempo do agente">
            <div className="hist-faixa-trecho" style={{ ...trecho(d.contado_desde!, dados.fim), background: "var(--ok)" }} />
            {d.sistema_fora.map((s) => (
              <div key={s.inicio} className="hist-faixa-trecho" style={{ ...trecho(s.inicio, s.fim), background: "var(--muted)" }}
                title={`Sistema Trilan fora do ar: ${fmtDate(s.inicio, { short: true })} a ${fmtDate(s.fim, { short: true })}`} />
            ))}
            {d.quedas.map((q) => (
              <div key={q.inicio} className="hist-faixa-trecho" style={{ ...trecho(q.inicio, q.fim), background: "var(--err)" }}
                title={`Offline ${fmtDate(q.inicio, { short: true })} · ${fmtDuracao(q.duracao_s)}`} />
            ))}
          </div>
          <div className="hist-faixa-pontas">
            <span>{ponta(dados.inicio)}</span>
            <span>{ponta(dados.fim)}</span>
          </div>
          <div className="grafico-legenda">
            <span><i style={{ background: "var(--ok)" }} />Online</span>
            <span><i style={{ background: "var(--err)" }} />Offline</span>
            {d.sistema_fora.length > 0 && <span><i style={{ background: "var(--muted)" }} />Sistema Trilan fora do ar (não conta)</span>}
            <span><i style={{ background: "var(--bg-hover)" }} />Sem registro</span>
          </div>

          {d.por_dia.length > 2 && (
            <>
              <div className="grafico-titulo" style={{ marginTop: 16, marginBottom: 6 }}>
                Dia a dia (verde ≥ 99,5% · amarelo ≥ 95% · vermelho abaixo disso)
              </div>
              <div className="hist-dias">
                {d.por_dia.map((x) => (
                  <i key={x.dia} style={{ background: corDoDia(x.percentual) }}
                    title={`${diaCurto(x.dia)}: ${x.percentual === null ? "sem dados" : `${numeroBr(x.percentual, 2)}% online`}${x.offline_s ? ` · ${fmtDuracao(x.offline_s)} offline` : ""}`} />
                ))}
              </div>
            </>
          )}

          {d.quedas.length > 0 && (
            <div className="table-wrap" style={{ marginTop: 16 }}>
              <table className="tabela-cartoes">
                <thead><tr><th>Caiu em</th><th>Voltou em</th><th>Tempo offline</th></tr></thead>
                <tbody>
                  {(todas ? d.quedas : d.quedas.slice(0, 8)).map((q) => (
                    <tr key={q.inicio}>
                      <td data-label="Caiu em">{fmtDate(q.inicio)}</td>
                      <td data-label="Voltou em">{q.em_aberto ? <span className="badge err">ainda offline</span> : fmtDate(q.fim)}</td>
                      <td data-label="Tempo offline">{fmtDuracao(q.duracao_s)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {d.quedas.length > 8 && (
            <button type="button" className="btn btn-secondary btn-sm" style={{ marginTop: 10 }} onClick={() => setTodas((v) => !v)}>
              {todas ? "Mostrar menos" : `Ver as ${d.quedas.length} quedas`}
            </button>
          )}
        </>
      )}
    </section>
  );
}
