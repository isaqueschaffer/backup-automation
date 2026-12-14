import { useEffect, useState } from "react";
import {
  fetchHistoricoEquipamento, fetchHistoricoOnu, HistoricoEquipamento, HistoricoOnu, OnuHistorico, PeriodoHistorico,
  ResumoHistorico,
} from "../../../../api/historico";
import CampoBusca from "../../../../components/CampoBusca";
import GraficoLinhas, { SerieLinha } from "../../../../components/graficos/GraficoLinhas";
import { casaBusca } from "../../../../utils/busca";
import { apiErrorMessage } from "../../../../utils/errors";
import { eqRotulo } from "../components/eqTipos";
import { CATEGORIAS, fmtDuracao, numeroBr, serieDe, seriesPorPrefixo } from "./formatos";
import TabelaOcorrencias from "./TabelaOcorrencias";

const inteiro = (v: number) => numeroBr(v, 1);
const pct = (v: number) => `${numeroBr(v)}%`;
const dbm = (v: number) => `${numeroBr(v)} dBm`;

type Grafico = {
  titulo: string; series: SerieLinha[]; formato: (v: number) => string; yMin?: number; yMax?: number; contagem?: boolean;
};

function graficosDe(serie: HistoricoEquipamento["series"][number]): Grafico[] {
  const p = serie.pontos;
  const s = (chave: string, nome: string) => serieDe(p, chave, nome);
  const lista: Record<string, () => Grafico[]> = {
    CAMERAS: () => [{ titulo: "Câmeras", formato: inteiro, contagem: true, series: [s("online", "Online"), s("offline", "Offline"), s("sem_gravacao", "Sem gravação")] }],
    GRAVADOR: () => [
      { titulo: "Gravador: CPU e RAM", formato: pct, yMax: 100, series: [s("cpu", "CPU"), s("ram", "RAM")] },
      { titulo: "Gravador: uso dos HDs", formato: pct, yMax: 100, series: seriesPorPrefixo(p, "disco:") },
      { titulo: "Gravador: temperatura dos HDs", formato: (v) => `${numeroBr(v, 0)} °C`, series: seriesPorPrefixo(p, "temp:") },
      { titulo: "Gravador: setores ruins (SMART)", formato: inteiro, contagem: true, series: seriesPorPrefixo(p, "setores:") },
      { titulo: "Gravador: erros de CRC (SMART)", formato: inteiro, contagem: true, series: seriesPorPrefixo(p, "crc:") },
    ],
    OLT: () => [
      { titulo: `ONUs da OLT ${serie.rotulo ?? ""}`, formato: inteiro, contagem: true, series: [s("online", "Online"), s("fora", "Fora do ar"), s("sinal_ruim", "Sinal ruim")] },
      { titulo: `Motivo das quedas na OLT ${serie.rotulo ?? ""}`, formato: inteiro, contagem: true, series: [s("sem_energia", "Sem energia"), s("fibra", "Fibra desconectada"), s("offline", "Offline")] },
    ],
    ANTENA: () => [
      { titulo: "Antenas", formato: inteiro, contagem: true, series: [s("online", "Online"), s("offline", "Fora do ar")] },
      { titulo: "Antenas: tempo de resposta (ping)", formato: (v) => `${numeroBr(v)} ms`, series: seriesPorPrefixo(p, "ping:") },
    ],
    PABX: () => [
      { titulo: "Ramais", formato: inteiro, contagem: true, series: [s("ramais_online", "Online"), s("ramais_fora", "Offline")] },
      { titulo: "Troncos (linhas)", formato: inteiro, contagem: true, series: [s("troncos_online", "Online"), s("troncos_fora", "Fora")] },
      { titulo: "Chamadas", formato: inteiro, contagem: true, series: [s("chamadas", "Em andamento"), s("na_fila", "Esperando na fila")] },
      { titulo: "PABX: disco e memória", formato: pct, yMax: 100, series: [s("disco", "Disco"), s("memoria", "Memória")] },
    ],
    ALARME: () => [
      { titulo: "Centrais de alarme", formato: inteiro, contagem: true, series: [s("centrais", "Cadastradas"), s("conectadas", "Conectadas")] },
      { titulo: "Partições", formato: inteiro, contagem: true, series: [s("particoes", "Total"), s("armadas", "Armadas"), s("disparadas", "Disparadas")] },
    ],
  };
  return (lista[serie.categoria]?.() ?? []).filter((g) => g.series.some((x) => x.pontos.length > 0));
}

function Onus({ machineId, equipamentoId, periodo, onus, inicio, fim }: {
  machineId: string; equipamentoId: string; periodo: PeriodoHistorico; onus: OnuHistorico[]; inicio: number; fim: number;
}) {
  const [busca, setBusca] = useState("");
  const [limite, setLimite] = useState(15);
  const [aberta, setAberta] = useState<string | null>(null);
  const [detalhe, setDetalhe] = useState<HistoricoOnu | null>(null);
  const achadas = onus.filter((o) => casaBusca(busca, [o.nome, o.chave, o.olt]));

  useEffect(() => {
    setDetalhe(null);
    if (!aberta) return;
    let cancelado = false;
    fetchHistoricoOnu(machineId, equipamentoId, aberta, periodo)
      .then((d) => { if (!cancelado) setDetalhe(d); })
      .catch(() => { if (!cancelado) setAberta(null); });
    return () => { cancelado = true; };
  }, [machineId, equipamentoId, periodo, aberta]);

  return (
    <div style={{ marginTop: 18 }}>
      <div className="hist-subtitulo">ONUs no período (clique para ver o sinal dia a dia)</div>
      <CampoBusca valor={busca} onChange={setBusca} placeholder="Nome, índice ou OLT" achados={achadas.length} total={onus.length} />
      {detalhe && (
        <div style={{ marginTop: 12 }}>
          <GraficoLinhas titulo={`Sinal de ${detalhe.nome ?? detalhe.chave}`} inicio={inicio} fim={fim} formato={dbm}
            passoMs={86400_000} yMin={Math.min(-30, ...detalhe.pontos.map((x) => x.v.sinal?.[1] ?? -30))}
            yMax={Math.max(-10, ...detalhe.pontos.map((x) => x.v.sinal?.[2] ?? -10))}
            series={[serieDe(detalhe.pontos, "sinal", "Sinal")]} />
          <div style={{ marginTop: 10 }}><TabelaOcorrencias itens={detalhe.ocorrencias} comEquipamento={false} /></div>
        </div>
      )}
      <div className="table-wrap" style={{ marginTop: 12 }}>
        <table className="tabela-cartoes">
          <thead><tr><th>ONU</th><th>Quedas</th><th>Tempo fora</th><th>Sinal médio</th><th>Pior sinal</th></tr></thead>
          <tbody>
            {achadas.slice(0, limite).map((o) => (
              <tr key={o.chave} style={{ cursor: "pointer", background: aberta === o.chave ? "var(--bg-elevated)" : undefined }}
                tabIndex={0} onClick={() => setAberta(aberta === o.chave ? null : o.chave)}
                onKeyDown={(e) => { if (e.key === "Enter") setAberta(aberta === o.chave ? null : o.chave); }}>
                <td data-label="ONU">
                  {o.nome} {o.fora_agora && <span className="badge err">fora agora</span>}
                  <div style={{ fontSize: 12, color: "var(--text-muted)" }}>{o.chave.replace("|", " · ")}</div>
                </td>
                <td data-label="Quedas">{o.quedas}</td>
                <td data-label="Tempo fora">{o.tempo_fora_s ? fmtDuracao(o.tempo_fora_s) : "—"}</td>
                <td data-label="Sinal médio">{o.sinal_medio === null ? "—" : dbm(o.sinal_medio)}</td>
                <td data-label="Pior sinal">{o.sinal_pior === null ? "—" : dbm(o.sinal_pior)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {achadas.length > limite && (
        <button type="button" className="btn btn-secondary btn-sm" style={{ marginTop: 10 }} onClick={() => setLimite((n) => n + 50)}>
          Ver mais ({achadas.length - limite})
        </button>
      )}
    </div>
  );
}

export default function SecaoEquipamentos({ machineId, periodo, dados }: {
  machineId: string; periodo: PeriodoHistorico; dados: ResumoHistorico;
}) {
  const lista = dados.equipamentos;
  const [escolhido, setEscolhido] = useState("");
  const atual = lista.find((e) => e.id === escolhido) ?? lista.find((e) => e.em_aberto > 0) ?? lista[0];
  const [detalhe, setDetalhe] = useState<HistoricoEquipamento | null>(null);
  const [erro, setErro] = useState("");

  useEffect(() => {
    setDetalhe(null);
    setErro("");
    if (!atual?.id) return;
    let cancelado = false;
    fetchHistoricoEquipamento(machineId, atual.id, periodo)
      .then((d) => { if (!cancelado) setDetalhe(d); })
      .catch((e) => { if (!cancelado) setErro(apiErrorMessage(e, "Erro ao carregar o histórico do equipamento.")); });
    return () => { cancelado = true; };
  }, [machineId, atual?.id, periodo]);

  const inicio = Date.parse(dados.inicio);
  const fim = Date.parse(dados.fim);

  return (
    <section className="card hist-secao">
      <h3 className="section-title">Equipamentos</h3>
      {!atual ? (
        <div className="grafico-vazio" style={{ height: 60 }}>Nenhum equipamento com histórico neste período ainda.</div>
      ) : (
        <>
          <select className="form-input" aria-label="Equipamento" value={atual.id} onChange={(e) => setEscolhido(e.target.value)}
            style={{ maxWidth: 420, width: "100%", marginBottom: 14 }}>
            {lista.map((e) => (
              <option key={e.id} value={e.id}>
                {e.nome}{e.tipo ? ` (${eqRotulo(e.tipo)})` : ""}{e.removido ? " — removido" : ""}
                {e.ocorrencias ? ` · ${e.ocorrencias} ocorrência(s)` : ""}
              </option>
            ))}
          </select>
          {erro && <div className="grafico-vazio" style={{ height: 60 }}>{erro}</div>}
          {!detalhe && !erro && <div className="loading-state"><div className="spinner" /></div>}
          {detalhe && (
            <>
              <div className="hist-graficos">
                {detalhe.series.flatMap((s) => graficosDe(s)).map((g) => (
                  <GraficoLinhas key={g.titulo} inicio={inicio} fim={fim} comHora={dados.resolucao !== "DIA"} yMin={0} {...g} />
                ))}
              </div>
              {detalhe.onus.length > 0 && (
                <Onus key={detalhe.equipamento_id} machineId={machineId} equipamentoId={detalhe.equipamento_id}
                  periodo={periodo} onus={detalhe.onus} inicio={inicio} fim={fim} />
              )}
              {detalhe.piores.length > 0 && (
                <>
                  <div className="hist-subtitulo">O que mais ficou com problema</div>
                  <div className="table-wrap">
                    <table className="tabela-cartoes">
                      <thead><tr><th>Item</th><th>Problema</th><th>Vezes</th><th>Tempo no período</th></tr></thead>
                      <tbody>
                        {detalhe.piores.slice(0, 10).map((i) => (
                          <tr key={`${i.categoria}${i.item}`}>
                            <td data-label="Item">{i.nome || "—"} {i.em_aberto && <span className="badge warn">agora</span>}</td>
                            <td data-label="Problema">{CATEGORIAS[i.categoria] ?? i.categoria}</td>
                            <td data-label="Vezes">{i.vezes}</td>
                            <td data-label="Tempo no período">{fmtDuracao(i.tempo_s)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </>
              )}
            </>
          )}
        </>
      )}
    </section>
  );
}
