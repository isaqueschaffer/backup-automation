import { DashboardLayout, WidgetInstancia } from "../Dashboards/types";
import { compactar } from "../Dashboards/gradeLayout";

// Antes de a Visão Geral ser salva no servidor, ordem, larguras (em 12 colunas) e máquinas ocultas ficavam só
// no navegador. Enquanto o usuário não salvar a dele, esse arranjo é o ponto de partida.
export function comArranjoAntigo(layout: DashboardLayout): DashboardLayout {
  let antigo: { order?: unknown; hidden?: unknown; spans?: Record<string, unknown> } | null = null;
  try {
    antigo = JSON.parse(localStorage.getItem("trilan.overview.layout.v1") || "null");
  } catch {
    antigo = null;
  }
  if (!antigo || typeof antigo !== "object") return layout;
  const textos = (v: unknown) => (Array.isArray(v) ? v.filter((x): x is string => typeof x === "string") : []);
  const ordem = textos(antigo.order);
  const ocultas = new Set(textos(antigo.hidden));
  const larguras = antigo.spans ?? {};

  const caixas = layout.widgets.filter((w) => w.tipo === "visao_maquina");
  const idDe = (w: WidgetInstancia) => String(w.config.maquina);
  const posicao = (w: WidgetInstancia) => {
    const i = ordem.indexOf(idDe(w));
    return i === -1 ? ordem.length : i;
  };
  let x = 0;
  let y = caixas.reduce((m, w) => Math.min(m, w.y), Number.MAX_SAFE_INTEGER);
  const novas = caixas
    .filter((w) => !ocultas.has(idDe(w)))
    .sort((a, b) => posicao(a) - posicao(b))
    .map((w) => {
      const span = larguras[idDe(w)];
      const largura = [3, 4, 6, 8, 12].includes(span as number) ? (span as number) * 2 : w.largura;
      if (x + largura > 24) {
        x = 0;
        y += w.altura;
      }
      const nova = { ...w, x, y, largura };
      x += largura;
      return nova;
    });

  return {
    ...layout,
    widgets: compactar([...layout.widgets.filter((w) => w.tipo !== "visao_maquina"), ...novas]),
    maquinas_ocultas: caixas.map(idDe).filter((id) => ocultas.has(id)),
  };
}
