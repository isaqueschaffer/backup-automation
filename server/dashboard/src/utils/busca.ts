// Busca livre das listas de equipamento (galeria, gravações, ONUs, antenas, alarmes): sem acento nem maiúscula,
// cada palavra digitada precisa aparecer em algum campo (ordem livre). MAC e serial também casam sem os
// separadores ("aabbcc" acha "AA:BB:CC", "1/2/3" continua achando o índice da ONU).

type Campo = string | number | null | undefined | false;

export function normalizarBusca(texto: string): string {
  return texto.normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase();
}

export function casaBusca(termo: string, campos: Campo[]): boolean {
  const palavras = normalizarBusca(termo).split(/\s+/).filter(Boolean);
  if (palavras.length === 0) return true;
  const alvo = normalizarBusca(
    campos.filter((c) => c !== null && c !== undefined && c !== false && c !== "").map(String).join(" | "),
  );
  const compacto = alvo.replace(/[:.\-\s]/g, "");
  return palavras.every((p) => alvo.includes(p) || compacto.includes(p.replace(/[:.\-]/g, "")));
}
