export interface OpcaoSituacao {
  id: string;
  rotulo: string;
  n: number;
}

// Filtro por situação das listas de equipamento (ONUs, ramais, antenas, alarmes), com quantos há em cada uma.
// `valor` vazio = todas.
export default function FiltroSituacao({ valor, onChange, todas, opcoes, nome, largura = 215 }: {
  valor: string;
  onChange: (v: string) => void;
  /** Texto da opção que não filtra (ex.: "Todos os estados") */
  todas: string;
  opcoes: OpcaoSituacao[];
  /** Para leitores de tela (ex.: "Filtrar pelo sinal") */
  nome: string;
  largura?: number;
}) {
  return (
    <select className="form-input" style={{ width: largura, maxWidth: "100%" }} aria-label={nome} value={valor}
      onChange={e => onChange(e.target.value)}>
      <option value="">{todas}</option>
      {opcoes.map(o => <option key={o.id} value={o.id}>{o.rotulo} ({o.n})</option>)}
    </select>
  );
}
