import { useEffect, useMemo, useState } from "react";
import { fetchGlpiEntidades, GlpiEntidade, vincularEntidadeGlpi } from "../../api/glpi";
import Modal from "../Modal";
import { useToast } from "../Toast";
import { apiErrorMessage } from "../../utils/errors";

// Escolhe a entidade do GLPI ligada ao Cliente (lista buscada do GLPI, com busca por nome). "Desvincular" limpa.
export default function VincularEntidadeModal({ customerId, customerName, atualId, onSalvo, onClose }: {
  customerId: string;
  customerName: string;
  atualId: number | null;
  onSalvo: (entidadeId: number | null, entidadeNome: string | null) => void;
  onClose: () => void;
}) {
  const { toast } = useToast();
  const [entidades, setEntidades] = useState<GlpiEntidade[] | null>(null);
  const [erro, setErro] = useState<string | null>(null);
  const [busca, setBusca] = useState("");
  const [escolhida, setEscolhida] = useState<number | null>(atualId);
  const [salvando, setSalvando] = useState(false);

  useEffect(() => {
    let vivo = true;
    fetchGlpiEntidades()
      .then((l) => { if (vivo) setEntidades(l); })
      .catch((e) => { if (vivo) setErro(apiErrorMessage(e, "Não foi possível carregar as entidades do GLPI.")); });
    return () => { vivo = false; };
  }, []);

  const visiveis = useMemo(() => {
    const termo = busca.trim().toLowerCase();
    const lista = entidades ?? [];
    return termo ? lista.filter((e) => e.nome_completo.toLowerCase().includes(termo)) : lista;
  }, [entidades, busca]);

  const salvar = async (entidadeId: number | null) => {
    setSalvando(true);
    try {
      const r = await vincularEntidadeGlpi(customerId, entidadeId);
      onSalvo(r.glpi_entidade_id, r.glpi_entidade_nome);
      toast(entidadeId === null ? "Vínculo com o GLPI removido." : "Entidade do GLPI vinculada.", "success");
      onClose();
    } catch (e) {
      toast(apiErrorMessage(e, "Erro ao salvar o vínculo com o GLPI."), "error");
    } finally {
      setSalvando(false);
    }
  };

  return (
    <Modal title="Entidade do GLPI" onClose={() => { if (!salvando) onClose(); }} width={560}>
      <p className="text-sm text-muted" style={{ margin: "0 0 12px 0" }}>
        Escolha a entidade do GLPI que corresponde a <strong>{customerName}</strong>. Os chamados dela aparecem aqui
        e os chamados abertos por este painel vão para ela.
      </p>
      {erro ? (
        <div className="empty-state" style={{ padding: 24 }}>{erro}</div>
      ) : entidades === null ? (
        <div className="loading-state"><div className="spinner" /></div>
      ) : (
        <>
          <input
            className="form-input"
            placeholder="Buscar entidade pelo nome..."
            value={busca}
            onChange={(e) => setBusca(e.target.value)}
            autoFocus
          />
          <div
            role="listbox"
            aria-label="Entidades do GLPI"
            style={{ maxHeight: 320, overflowY: "auto", marginTop: 10, border: "1px solid var(--border)", borderRadius: "var(--radius-sm)" }}
          >
            {visiveis.length === 0 ? (
              <div className="text-sm text-muted" style={{ padding: 12 }}>Nenhuma entidade com esse nome.</div>
            ) : visiveis.map((e) => (
              <label
                key={e.id}
                style={{
                  display: "flex", alignItems: "center", gap: 10, padding: "8px 12px", cursor: "pointer",
                  borderBottom: "1px solid var(--border)",
                  background: escolhida === e.id ? "var(--surface-2)" : undefined,
                }}
              >
                <input type="radio" name="entidade-glpi" checked={escolhida === e.id} onChange={() => setEscolhida(e.id)} />
                <span className="text-sm">{e.nome_completo || e.nome}</span>
              </label>
            ))}
          </div>
        </>
      )}
      <div style={{ display: "flex", justifyContent: "space-between", gap: 10, marginTop: 20 }}>
        <div>
          {atualId !== null && (
            <button type="button" className="btn btn-secondary" disabled={salvando} onClick={() => salvar(null)}>
              Desvincular
            </button>
          )}
        </div>
        <div style={{ display: "flex", gap: 10 }}>
          <button type="button" className="btn btn-secondary" disabled={salvando} onClick={onClose}>Cancelar</button>
          <button
            type="button"
            className="btn btn-primary"
            disabled={salvando || escolhida === null || escolhida === atualId}
            onClick={() => salvar(escolhida)}
          >
            {salvando ? <><span className="spinner spinner-sm" /> Salvando...</> : "Vincular"}
          </button>
        </div>
      </div>
    </Modal>
  );
}
