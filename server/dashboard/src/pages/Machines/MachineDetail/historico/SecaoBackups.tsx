import { useState } from "react";
import type { ResumoHistorico } from "../../../../api/historico";
import GraficoColunas from "../../../../components/graficos/GraficoColunas";
import StatusBadge from "../../../../components/StatusBadge";
import { fmtDate } from "../../../../utils/date";
import { diaCurto, fmtDuracao, fmtTamanho, numeroBr } from "./formatos";

const PARTES = [
  { nome: "OK", cor: "var(--ok)" },
  { nome: "Parcial", cor: "var(--warn)" },
  { nome: "Erro", cor: "var(--err)" },
];

export default function SecaoBackups({ dados }: { dados: ResumoHistorico }) {
  const b = dados.backups;
  const [limite, setLimite] = useState(10);

  return (
    <section className="card hist-secao">
      <h3 className="section-title">Backups</h3>
      {b.totais.total === 0 ? (
        <div className="grafico-vazio" style={{ height: 60 }}>Nenhum backup neste período.</div>
      ) : (
        <>
          <div className="hist-nota">
            {b.totais.total} backup(s): {b.totais.ok} OK, {b.totais.parcial} parcial(is), {b.totais.erro} com erro
            · duração média {fmtDuracao(b.totais.duracao_media_s)} · {fmtTamanho(b.totais.tamanho)} enviados
          </div>
          <GraficoColunas titulo="Backups por dia" partes={PARTES}
            colunas={b.por_dia.map((d) => ({ chave: d.dia, rotulo: diaCurto(d.dia), valores: [d.ok, d.parcial, d.erro] }))} />

          {b.por_equipamento.length > 0 && (
            <div className="table-wrap" style={{ marginTop: 16 }}>
              <table className="tabela-cartoes">
                <thead><tr><th>Equipamento</th><th>Sucesso</th><th>OK</th><th>Parcial</th><th>Erro</th></tr></thead>
                <tbody>
                  {b.por_equipamento.map((e) => (
                    <tr key={e.nome}>
                      <td data-label="Equipamento">{e.nome}</td>
                      <td data-label="Sucesso">{e.percentual_ok === null ? "—" : `${numeroBr(e.percentual_ok)}%`}</td>
                      <td data-label="OK">{e.ok}</td>
                      <td data-label="Parcial">{e.parcial}</td>
                      <td data-label="Erro">{e.erro}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          <div className="table-wrap" style={{ marginTop: 16 }}>
            <table className="tabela-cartoes">
              <thead><tr><th>Quando</th><th>Resultado</th><th>Duração</th><th>Tamanho</th><th>O que falhou</th></tr></thead>
              <tbody>
                {b.lista.slice(0, limite).map((x) => (
                  <tr key={x.id}>
                    <td data-label="Quando">{fmtDate(x.em)}</td>
                    <td data-label="Resultado"><StatusBadge status={x.status} /></td>
                    <td data-label="Duração">{fmtDuracao(x.duracao_s)}</td>
                    <td data-label="Tamanho">{fmtTamanho(x.tamanho)}</td>
                    <td data-label="O que falhou">
                      {x.falhas.length === 0 ? "—" : x.falhas.map((f) => (
                        <div key={f.nome}>{f.nome}{f.motivo ? `: ${f.motivo}` : ""}</div>
                      ))}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {b.lista.length > limite && (
            <button type="button" className="btn btn-secondary btn-sm" style={{ marginTop: 10 }} onClick={() => setLimite((n) => n + 30)}>
              Ver mais ({b.lista.length - limite})
            </button>
          )}
        </>
      )}
    </section>
  );
}
