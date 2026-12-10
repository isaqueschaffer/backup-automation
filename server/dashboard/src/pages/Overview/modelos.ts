import { compactar, ordenarPorPosicao } from "../Dashboards/gradeLayout";
import {
  ArranjoMaquinas,
  COLUNAS_GRADE,
  DashboardLayout,
  EstiloBox,
  TAMANHO_BOX,
  WidgetInstancia,
} from "../Dashboards/types";

// Modelos prontos da Visão Geral: cada um monta o layout a partir do rascunho atual, com os ajustes que já existem
// (blocos, estilo e tamanho dos boxes, ordem, só com problema e abas por Cliente). As máquinas, as ocultas e o
// período ficam como estão. Aplicar um modelo troca os componentes do rascunho: dá para desfazer ou descartar.

export type IdModelo = "padrao" | "abas_clientes" | "plantao_backup" | "linhas";

export interface Modelo {
  id: IdModelo;
  nome: string;
  descricao: string;
  aplicar: (layout: DashboardLayout) => DashboardLayout;
}

const bloco = (id: string, tipo: string, altura: number): WidgetInstancia => ({
  id,
  tipo,
  titulo: null,
  x: 0,
  y: 0,
  largura: COLUNAS_GRADE,
  altura,
  config: {},
});

// Coloca os blocos um embaixo do outro e os boxes em seguida, da esquerda para a direita, no tamanho do estilo
function montar(
  layout: DashboardLayout,
  blocos: WidgetInstancia[],
  estilo: EstiloBox,
  arranjo: ArranjoMaquinas
): DashboardLayout {
  let y = 0;
  const topo = blocos.map((b) => {
    const posto = { ...b, y };
    y += b.altura;
    return posto;
  });
  const boxes = posicionarBoxes(caixasDe(layout), estilo, y);
  return { ...layout, widgets: compactar([...topo, ...boxes]), arranjo };
}

export function caixasDe(layout: DashboardLayout): WidgetInstancia[] {
  return ordenarPorPosicao(layout.widgets.filter((w) => w.tipo === "visao_maquina"));
}

function posicionarBoxes(caixas: WidgetInstancia[], estilo: EstiloBox, yInicio: number): WidgetInstancia[] {
  const { largura, altura } = TAMANHO_BOX[estilo];
  const porLinha = Math.max(1, Math.floor(COLUNAS_GRADE / largura));
  return caixas.map((w, i) => ({
    ...w,
    x: (i % porLinha) * largura,
    y: yInicio + Math.floor(i / porLinha) * altura,
    largura,
    altura,
    config: { ...w.config, estilo },
  }));
}

// Controle "Box" da barra de edição: muda o estilo de todos os boxes e os rearruma no lugar onde estavam
export function trocarEstiloBoxes(layout: DashboardLayout, estilo: EstiloBox): DashboardLayout {
  const caixas = caixasDe(layout);
  if (caixas.length === 0) return layout;
  const yInicio = Math.min(...caixas.map((w) => w.y));
  const outros = layout.widgets.filter((w) => w.tipo !== "visao_maquina");
  // Quem estava abaixo dos boxes desce para depois deles (o compactar sobe de volta o que sobrar)
  const fimAntes = Math.max(...caixas.map((w) => w.y + w.altura));
  const fimDepois = posicionarBoxes(caixas, estilo, yInicio).reduce((m, w) => Math.max(m, w.y + w.altura), 0);
  const abaixo = outros.map((w) => (w.y >= fimAntes ? { ...w, y: w.y - fimAntes + fimDepois } : w));
  return { ...layout, widgets: compactar([...abaixo, ...posicionarBoxes(caixas, estilo, yInicio)]) };
}

// Estilo atual dos boxes (o do primeiro; sem boxes, normal)
export function estiloDosBoxes(layout: DashboardLayout): EstiloBox {
  const estilo = caixasDe(layout)[0]?.config.estilo;
  return estilo === "compacto" || estilo === "linha" ? estilo : "normal";
}

export const MODELOS: Modelo[] = [
  {
    id: "padrao",
    nome: "Padrão",
    descricao: "Números de hoje, máquinas sem backup e um box com os medidores de cada máquina.",
    aplicar: (l) =>
      montar(l, [bloco("numeros", "visao_numeros", 5), bloco("sem_backup", "visao_sem_backup", 8)], "normal", {
        ordem: "manual",
        so_problemas: false,
        agrupar: "nenhum",
      }),
  },
  {
    id: "abas_clientes",
    nome: "Clientes em abas",
    descricao: "Para muitos clientes: uma aba por cliente, com boxes pequenos e a telemetria de cada máquina. Críticos primeiro.",
    aplicar: (l) =>
      montar(l, [bloco("numeros", "visao_numeros", 5)], "compacto", {
        ordem: "gravidade",
        so_problemas: false,
        agrupar: "abas_cliente",
      }),
  },
  {
    id: "plantao_backup",
    nome: "Plantão de backup",
    descricao: "Notificações abertas no topo, depois as máquinas sem backup e a lista de máquinas com os problemas primeiro.",
    aplicar: (l) =>
      montar(
        l,
        [bloco("notificacoes", "visao_notificacoes", 8), bloco("sem_backup", "visao_sem_backup", 8)],
        "linha",
        { ordem: "gravidade", so_problemas: false, agrupar: "nenhum" }
      ),
  },
  {
    id: "linhas",
    nome: "Uma máquina por linha",
    descricao:
      "Cada máquina numa faixa da largura da tela: online ou offline, backup, pontos de atenção, CPU, RAM e disco. Expandir mostra os pontos de cada equipamento.",
    aplicar: (l) =>
      montar(l, [bloco("numeros", "visao_numeros", 5)], "linha", {
        ordem: "cliente",
        so_problemas: false,
        agrupar: "nenhum",
      }),
  },
];
