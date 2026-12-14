import { useEffect, useRef, useState } from "react";

const semMovimento = () => !!window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;

// Número que conta de 0 até o valor na primeira vez que aparece (efeito de entrada). Depois disso, as atualizações
// automáticas trocam o valor direto, sem animar de novo. Com "reduzir movimento" ligado no sistema, não anima.
export default function Contador({ valor, duracaoMs = 900 }: { valor: number; duracaoMs?: number }) {
  const [mostrado, setMostrado] = useState(() => (semMovimento() ? valor : 0));
  // Marca só quando a contagem termina: no modo de desenvolvimento o React roda o efeito duas vezes
  const terminou = useRef(false);

  useEffect(() => {
    if (terminou.current || semMovimento() || valor <= 0) {
      terminou.current = true;
      setMostrado(valor);
      return;
    }
    let quadro = 0;
    const inicio = performance.now();
    const passo = (agora: number) => {
      const t = Math.min(1, (agora - inicio) / duracaoMs);
      const suave = 1 - Math.pow(1 - t, 3); // desacelera no fim
      setMostrado(Math.round(valor * suave));
      if (t < 1) quadro = requestAnimationFrame(passo);
      else terminou.current = true;
    };
    quadro = requestAnimationFrame(passo);
    return () => cancelAnimationFrame(quadro);
  }, [valor, duracaoMs]);

  return <>{mostrado}</>;
}
