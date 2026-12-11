import { Search, X } from "lucide-react";

// Barra de pesquisa das listas de equipamento: lupa, botão de limpar e, opcionalmente, "N de M" ao lado.
export default function CampoBusca({
  valor,
  onChange,
  placeholder,
  achados,
  total,
  largura = 260,
  autoFocus = false,
}: {
  valor: string;
  onChange: (v: string) => void;
  placeholder: string;
  achados?: number;
  total?: number;
  largura?: number | string;
  autoFocus?: boolean;
}) {
  return (
    <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap", minWidth: 0 }}>
      <div style={{ position: "relative", width: largura, maxWidth: "100%" }}>
        <Search
          size={14}
          color="var(--text-muted)"
          style={{ position: "absolute", left: 10, top: "50%", transform: "translateY(-50%)", pointerEvents: "none" }}
        />
        <input
          className="form-input"
          type="text"
          role="searchbox"
          inputMode="search"
          value={valor}
          autoFocus={autoFocus}
          placeholder={placeholder}
          title={placeholder}
          onChange={(e) => onChange(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Escape" && valor) {
              e.stopPropagation();
              onChange("");
            }
          }}
          style={{ width: "100%", paddingLeft: 30, paddingRight: valor ? 30 : undefined }}
        />
        {valor && (
          <button
            type="button"
            aria-label="Limpar pesquisa"
            onClick={() => onChange("")}
            style={{
              position: "absolute", right: 6, top: "50%", transform: "translateY(-50%)", border: "none",
              background: "transparent", cursor: "pointer", padding: 2, display: "flex", color: "var(--text-muted)",
            }}
          >
            <X size={14} />
          </button>
        )}
      </div>
      {valor && achados !== undefined && total !== undefined && (
        <span style={{ fontSize: 12, color: "var(--text-muted)", whiteSpace: "nowrap" }}>
          {achados} de {total}
        </span>
      )}
    </div>
  );
}
