import { Plus } from "lucide-react";
import { useRotulos } from "../../../contexts/AuthContext";
import { useDadosVisaoGeral } from "../dados";

// Máquinas que o usuário tirou da tela, para devolver (aparece em "Adicionar componente")
export default function MaquinasOcultas({ ids, onMostrar }: { ids: string[]; onMostrar: (ids: string[]) => void }) {
  const { singularMin } = useRotulos();
  const { machines } = useDadosVisaoGeral();
  const ocultas = machines.filter((m) => ids.includes(m.id));
  if (ocultas.length === 0) return null;

  return (
    <div style={{ marginBottom: 14, paddingBottom: 12, borderBottom: "1px solid var(--border)" }}>
      <div className="section-title" style={{ marginBottom: 8 }}>
        Máquinas fora da tela ({ocultas.length})
      </div>
      <div style={{ display: "flex", flexWrap: "wrap", gap: 8, maxHeight: 140, overflowY: "auto" }}>
        {ocultas.map((m) => (
          <button key={m.id} type="button" className="btn btn-secondary" onClick={() => onMostrar([m.id])}>
            <Plus size={13} /> {m.customer_name || `Sem ${singularMin}`} · {m.name}
          </button>
        ))}
        {ocultas.length > 1 && (
          <button type="button" className="btn btn-primary" onClick={() => onMostrar(ocultas.map((m) => m.id))}>
            Mostrar todas
          </button>
        )}
      </div>
    </div>
  );
}
