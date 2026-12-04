import type { Ocorrencia } from "../../../../api/historico";
import { fmtDate } from "../../../../utils/date";
import { CATEGORIAS, CATEGORIAS_SEM_DURACAO, fmtDuracao, rotuloEstado } from "./formatos";

export default function TabelaOcorrencias({ itens, comEquipamento = true }: { itens: Ocorrencia[]; comEquipamento?: boolean }) {
  if (!itens.length) return <div className="grafico-vazio" style={{ height: 60 }}>Nada fora do normal neste período.</div>;
  return (
    <div className="table-wrap">
      <table className="tabela-cartoes">
        <thead>
          <tr>
            <th>O quê</th><th>Item</th>{comEquipamento && <th>Equipamento</th>}<th>Começou</th><th>Terminou</th><th>Duração</th>
          </tr>
        </thead>
        <tbody>
          {itens.map((o) => (
            <tr key={o.id}>
              <td data-label="O quê">
                {CATEGORIAS[o.categoria] ?? o.categoria}
                {!["AGENTE", "SISTEMA"].includes(o.categoria) && (
                  <div style={{ fontSize: 12, color: "var(--text-muted)" }}>{rotuloEstado(o.estado)}</div>
                )}
              </td>
              <td data-label="Item">
                {o.nome || "—"}
                {o.detalhe && <div style={{ fontSize: 12, color: "var(--text-muted)" }}>{o.detalhe}</div>}
              </td>
              {comEquipamento && <td data-label="Equipamento">{o.equipamento || "—"}</td>}
              <td data-label="Começou">{fmtDate(o.inicio)}</td>
              <td data-label="Terminou">{o.em_aberto ? <span className="badge warn">em andamento</span> : fmtDate(o.fim)}</td>
              <td data-label="Duração">{CATEGORIAS_SEM_DURACAO.includes(o.categoria) ? "—" : fmtDuracao(o.duracao_s)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
