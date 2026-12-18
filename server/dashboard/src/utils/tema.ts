import { useCallback, useEffect, useState } from "react";

// Tema claro/escuro do painel. A escolha fica no navegador; sem escolha, segue o sistema operacional.
// O index.html aplica o tema antes de desenhar a página (sem piscar); aqui ficam a leitura e a troca.
export type Tema = "claro" | "escuro";

export const CHAVE_TEMA = "trilan.tema";

function temaDoSistema(): Tema {
  return window.matchMedia?.("(prefers-color-scheme: dark)").matches ? "escuro" : "claro";
}

function temaSalvo(): Tema | null {
  try {
    const v = localStorage.getItem(CHAVE_TEMA);
    return v === "claro" || v === "escuro" ? v : null;
  } catch {
    return null;
  }
}

function aplicar(tema: Tema, animar: boolean) {
  const raiz = document.documentElement;
  if (animar) {
    raiz.classList.add("trocando-tema");
    window.setTimeout(() => raiz.classList.remove("trocando-tema"), 400);
  }
  raiz.dataset.tema = tema;
}

export function useTema() {
  const [tema, setTema] = useState<Tema>(() => temaSalvo() ?? temaDoSistema());

  // Sem escolha salva, acompanha a troca de tema do sistema com a página aberta
  useEffect(() => {
    const mq = window.matchMedia?.("(prefers-color-scheme: dark)");
    if (!mq) return;
    const fn = () => {
      if (temaSalvo()) return;
      const novo = mq.matches ? "escuro" : "claro";
      aplicar(novo, true);
      setTema(novo);
    };
    mq.addEventListener("change", fn);
    return () => mq.removeEventListener("change", fn);
  }, []);

  const alternar = useCallback(() => {
    const novo: Tema = tema === "escuro" ? "claro" : "escuro";
    aplicar(novo, true);
    try {
      localStorage.setItem(CHAVE_TEMA, novo);
    } catch {
      // sem armazenamento: vale só nesta aba
    }
    setTema(novo);
  }, [tema]);

  return { tema, alternar };
}
