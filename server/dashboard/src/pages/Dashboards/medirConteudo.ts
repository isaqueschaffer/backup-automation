import { ALTURA_LINHA_PX } from "./types";

// Número de linhas da grade que o conteúdo do widget realmente precisa (altura natural, sem esticar até 100%).
// A altura do item já inclui o respiro entre cartões, então basta dividir pela altura da linha.
export function linhasDoConteudo(item: HTMLElement): number | null {
  const corpo = item.querySelector<HTMLElement>("[data-widget-corpo]");
  const conteudo = corpo?.querySelector<HTMLElement>(":scope > [data-widget-conteudo]");
  if (!corpo || !conteudo) return null;
  const linhaPx = Number(item.closest<HTMLElement>("[data-linha-px]")?.dataset.linhaPx) || ALTURA_LINHA_PX;

  // Conteúdo escalado dentro de uma caixa fixa: vale a altura que ele pede na escala da largura
  const escalado = corpo.querySelector<HTMLElement>("[data-escala]");
  if (escalado && escalado.dataset.escala !== "auto") {
    const natural = Number(escalado.dataset.natural);
    if (!natural) return null;
    return Math.max(1, Math.ceil((natural + item.clientHeight - escalado.clientHeight) / linhaPx));
  }

  const alturaAnterior = conteudo.style.height;
  conteudo.style.height = "auto";
  const natural = conteudo.scrollHeight;
  conteudo.style.height = alturaAnterior;

  const moldura = item.clientHeight - corpo.clientHeight;
  const precisa = natural + moldura;
  return Math.max(1, Math.ceil(precisa / linhaPx));
}
