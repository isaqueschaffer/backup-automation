import { useEffect, useRef, useState } from "react";

// Cores das séries, na ordem fixa (paleta validada para daltonismo sobre o fundo escuro do painel).
// Acima de 8 séries não se inventa cor: separar em outro gráfico ou mostrar só as principais.
export const CORES_SERIE = ["#338ced", "#e76624", "#00a888", "#d28e05", "#e24d8b", "#0aac23", "#9887ef", "#eb6263"];

export function useLargura<T extends HTMLElement>() {
  const ref = useRef<T>(null);
  const [largura, setLargura] = useState(0);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const medir = () => setLargura(el.clientWidth);
    medir();
    const obs = new ResizeObserver(medir);
    obs.observe(el);
    return () => obs.disconnect();
  }, []);
  return { ref, largura };
}

// Marcas "redondas" do eixo vertical entre min e max
export function marcas(min: number, max: number, quantas = 4): number[] {
  const bruto = (max - min) / quantas || 1;
  const base = Math.pow(10, Math.floor(Math.log10(bruto)));
  const passo = [1, 2, 2.5, 5, 10].map((m) => m * base).find((p) => p >= bruto) ?? 10 * base;
  const saida: number[] = [];
  for (let v = Math.floor(min / passo) * passo; v < max + passo - passo / 1000; v += passo) {
    saida.push(Math.round(v * 1000) / 1000);
  }
  return saida;
}

export function rotuloTempo(ms: number, intervaloMs: number): string {
  const d = new Date(ms);
  if (intervaloMs <= 36 * 3600_000) return d.toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit" });
  if (intervaloMs <= 120 * 86400_000) return d.toLocaleDateString("pt-BR", { day: "2-digit", month: "2-digit" });
  return d.toLocaleDateString("pt-BR", { month: "short", year: "2-digit" });
}
