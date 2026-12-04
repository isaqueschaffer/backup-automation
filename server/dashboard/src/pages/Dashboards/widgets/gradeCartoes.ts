import type { CSSProperties } from "react";

// Largura mínima de um cartão (máquina, gravador) em 100%
export const LARGURA_CARTAO_PX = 340;

// Cartões lado a lado quando a caixa é larga, empilhados quando é estreita
export const GRADE_CARTOES: CSSProperties = {
  height: "100%",
  display: "grid",
  gridTemplateColumns: `repeat(auto-fit, minmax(min(100%, ${LARGURA_CARTAO_PX}px), 1fr))`,
  alignContent: "start",
  alignItems: "start",
  gap: 10,
};
