import type { ResumoHistorico } from "../../../../api/historico";
import GraficoLinhas, { SerieLinha } from "../../../../components/graficos/GraficoLinhas";
import { numeroBr, PASSO_MS, ROTULO_RESOLUCAO, serieDe, seriesPorPrefixo } from "./formatos";

const pct = (v: number) => `${numeroBr(v)}%`;

export default function SecaoServidor({ dados }: { dados: ResumoHistorico }) {
  const p = dados.servidor;
  const comum = {
    inicio: Date.parse(dados.inicio), fim: Date.parse(dados.fim), passoMs: PASSO_MS[dados.resolucao],
    comHora: dados.resolucao !== "DIA",
  };
  const temDado = (series: SerieLinha[]) => series.some((s) => s.pontos.length > 0);
  const graficos = [
    { titulo: "Processador (CPU)", series: [serieDe(p, "cpu", "CPU")], formato: pct, yMax: 100, sempre: true },
    { titulo: "Memória (RAM)", series: [serieDe(p, "ram", "RAM")], formato: pct, yMax: 100, sempre: true },
    { titulo: "Uso dos discos (partições)", series: seriesPorPrefixo(p, "disco:"), formato: pct, yMax: 100, sempre: true },
    { titulo: "Rede", series: [serieDe(p, "rede_envio", "Envio"), serieDe(p, "rede_recebido", "Recebimento")],
      formato: (v: number) => `${numeroBr(v)} Mb/s` },
    { titulo: "Temperatura dos discos", series: seriesPorPrefixo(p, "temp:"), formato: (v: number) => `${numeroBr(v, 0)} °C` },
    { titulo: "Vida útil restante dos SSD", series: seriesPorPrefixo(p, "vida:"), formato: pct, yMax: 100 },
    { titulo: "Setores ruins dos discos", series: seriesPorPrefixo(p, "setores:"), formato: (v: number) => numeroBr(v, 0), contagem: true },
    { titulo: "Erros de cabo dos discos (CRC)", series: seriesPorPrefixo(p, "crc:"), formato: (v: number) => numeroBr(v, 0), contagem: true },
    { titulo: "Placa de vídeo (GPU)", series: [serieDe(p, "gpu", "GPU")], formato: pct, yMax: 100 },
    { titulo: "Temperatura da placa de vídeo", series: [serieDe(p, "gpu_temp", "GPU")],
      formato: (v: number) => `${numeroBr(v, 0)} °C` },
  ].filter((g) => g.sempre || temDado(g.series));

  return (
    <section className="card hist-secao">
      <h3 className="section-title">Saúde do servidor</h3>
      <div className="hist-nota">
        {ROTULO_RESOLUCAO[dados.resolucao]}. Com uma linha só, a faixa clara vai do menor ao maior valor de cada intervalo.
      </div>
      <div className="hist-graficos">
        {graficos.map(({ sempre: _, ...g }) => <GraficoLinhas key={g.titulo} {...comum} {...g} yMin={0} />)}
      </div>
    </section>
  );
}
