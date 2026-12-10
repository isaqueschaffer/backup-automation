// Barra acima das listas de marcar (Clientes, máquinas, equipamentos, tipos, discos) da personalização:
// "Selecionar todos" marca de uma vez tudo o que a lista mostra e "Limpar" desmarca.
// Nenhum marcado continua valendo "todos", inclusive os que forem cadastrados depois; todos marcados fixa a lista
// de agora (o que entrar depois fica de fora até ser marcado).

interface Props {
  total: number;
  marcados: number;
  onTodos: () => void;
  onLimpar: () => void;
  // Lista curta dentro de um grupo (discos de um gravador, equipamentos de uma máquina)
  compacta?: boolean;
}

export default function SelecaoTodos({ total, marcados, onTodos, onLimpar, compacta }: Props) {
  if (total === 0) return null;
  const todos = marcados >= total;
  return (
    <div className={`selecao-todos${compacta ? " compacta" : ""}`}>
      {!compacta && (
        <span className="text-muted">
          {marcados === 0 ? "Nenhum marcado" : `${marcados} de ${total} marcados`}
        </span>
      )}
      <button type="button" className="link-botao" onClick={onTodos} disabled={todos}>
        Selecionar todos
      </button>
      {marcados > 0 && (
        <button type="button" className="link-botao" onClick={onLimpar}>
          Limpar
        </button>
      )}
    </div>
  );
}
