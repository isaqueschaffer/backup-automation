import { createContext, useLayoutEffect, useRef, type ReactNode } from "react";

// Escala do conteúdo dos componentes da grade: o que está dentro de uma caixa cresce e encolhe com ela.
// A escala parte da largura (caixa mais larga = conteúdo maior) e diminui quando é preciso para caber na altura;
// conteúdo longo demais (listas) fica legível e rola.

const ESCALA_MIN = 0.75; // abaixo disso o texto fica ruim de ler; caixa menor reorganiza ou rola
const ESCALA_MAX = 2.5;
// Até onde uma lista longa aumenta antes de simplesmente rolar
const ESCALA_MAX_COM_ROLAGEM = 1.25;

export type ModoEscala =
  | "caixa" // largura define a escala; reduz para caber na altura; senão rola
  | "fluida" // gráficos que preenchem a caixa: escala pelas duas medidas
  | "auto"; // a altura acompanha o conteúdo: só a largura conta

// Tamanho em que o conteúdo aparece em 100% (o tamanho padrão do componente numa tela comum)
export interface BaseEscala {
  largura: number;
  altura: number;
}

export interface ConfigEscala {
  base: BaseEscala;
  modo: ModoEscala;
}

// Para o componente que desenha o próprio cartão (box de máquina) escalar só o miolo; null = sem escala
export const EscalaContext = createContext<ConfigEscala | null>(null);

const limitar = (z: number) => Math.max(ESCALA_MIN, Math.min(ESCALA_MAX, z));

export default function Escala({
  base,
  modo,
  coluna,
  children,
}: ConfigEscala & { coluna?: boolean; children: ReactNode }) {
  const caixaRef = useRef<HTMLDivElement>(null);
  const espacoRef = useRef<HTMLDivElement>(null);
  const miolo = useRef<HTMLDivElement>(null);
  const { largura: larguraBase, altura: alturaBase } = base;

  useLayoutEffect(() => {
    const caixa = caixaRef.current;
    const espaco = espacoRef.current;
    const m = miolo.current;
    if (!caixa || !espaco || !m) return;

    let quadro = 0;
    let ultimo = "";

    // Altura que o conteúdo ocupa na tela com a escala z (força o navegador a calcular o layout)
    const medir = (z: number, largura: number) => {
      m.style.width = `${largura / z}px`;
      m.style.height = "auto";
      return m.offsetHeight * z;
    };
    // altura null = a natural do conteúdo; número = preenche essa altura
    const aplicar = (z: number, largura: number, altura: number | null) => {
      const natural = medir(z, largura);
      m.style.transform = Math.abs(z - 1) < 0.005 ? "" : `scale(${z})`;
      if (altura !== null) m.style.height = `${Math.floor(altura / z)}px`;
      espaco.style.height = `${altura ?? natural}px`;
      espaco.style.overflow = altura === null ? "hidden" : "visible";
    };
    const assinatura = () =>
      `${caixa.offsetWidth}x${modo === "auto" ? m.offsetHeight : caixa.offsetHeight}`;

    const ajustar = () => {
      if (modo !== "auto") caixa.style.overflowY = "hidden";
      const W = caixa.offsetWidth;
      // 1 px de folga: a altura real da caixa pode ser fracionária e criar uma barra de rolagem à toa
      const H = caixa.offsetHeight - 1;
      if (!W) return;
      const porLargura = limitar(W / larguraBase);

      if (modo === "auto") {
        aplicar(porLargura, W, null);
      } else if (modo === "fluida") {
        aplicar(limitar(Math.min(W / larguraBase, H / alturaBase)), W, H);
        caixa.dataset.natural = String(H);
      } else {
        const natural = medir(porLargura, W);
        // Usado por "ajustar a altura ao conteúdo"
        caixa.dataset.natural = String(natural);
        const piso = Math.max(ESCALA_MIN, 0.75 * Math.min(porLargura, 1));
        if (natural <= H + 1) {
          aplicar(porLargura, W, H);
        } else if (medir(piso, W) <= H + 1) {
          let cabe = piso;
          let naoCabe = porLargura;
          for (let i = 0; i < 6; i++) {
            const meio = (cabe + naoCabe) / 2;
            if (medir(meio, W) <= H + 1) cabe = meio;
            else naoCabe = meio;
          }
          aplicar(cabe, W, H);
        } else {
          caixa.style.overflowY = "scroll";
          aplicar(Math.min(porLargura, ESCALA_MAX_COM_ROLAGEM), caixa.clientWidth, null);
        }
        if (caixa.style.overflowY === "hidden") caixa.style.overflowY = "auto";
      }
      ultimo = assinatura();
    };

    const agendar = (sempre: boolean) => {
      if (!sempre && assinatura() === ultimo) return;
      cancelAnimationFrame(quadro);
      quadro = requestAnimationFrame(ajustar);
    };

    ajustar();
    const tamanho = new ResizeObserver(() => agendar(false));
    tamanho.observe(caixa);
    if (modo === "auto") tamanho.observe(m);
    // Dados que chegam depois mudam a árvore; texto que só troca (relógio) não precisa de nova conta
    const arvore = new MutationObserver(() => agendar(true));
    arvore.observe(m, { childList: true, subtree: true });
    return () => {
      cancelAnimationFrame(quadro);
      tamanho.disconnect();
      arvore.disconnect();
    };
  }, [larguraBase, alturaBase, modo]);

  return (
    <div
      ref={caixaRef}
      data-escala={modo}
      style={{ height: modo === "auto" ? undefined : "100%", minWidth: 0, overflowX: "hidden" }}
    >
      <div ref={espacoRef}>
        <div
          ref={miolo}
          style={{ display: coluna ? "flex" : "flow-root", flexDirection: "column", transformOrigin: "0 0" }}
        >
          {children}
        </div>
      </div>
    </div>
  );
}
