import { useEffect, useState } from "react";
import Modal from "../../components/Modal";
import { useConfirm } from "../../components/ConfirmDialog";
import { useToast } from "../../components/Toast";
import { aplicarPadraoVisaoGeral, listarUsuariosVisaoGeral, UsuarioDaContaVisaoGeral } from "../../api/dashboards";
import { apiErrorMessage } from "../../utils/errors";

const ROTULO_PAPEL: Record<string, string> = {
  ADMIN: "Administrador",
  VISUALIZADOR: "Visualizador",
  LEITURA: "Somente leitura",
  SUPER_ADMIN: "Super admin",
};

// Super admin numa conta de cliente: escolhe a quais usuários da conta a Visão Geral padrão vale agora. Quem tem a sua
// própria perde essa e passa a ver o padrão (depois pode montar a dele de novo).
export default function AplicarPadraoModal({ onClose }: { onClose: () => void }) {
  const { toast } = useToast();
  const confirmar = useConfirm();
  const [usuarios, setUsuarios] = useState<UsuarioDaContaVisaoGeral[] | null>(null);
  const [marcados, setMarcados] = useState<Set<string>>(new Set());
  const [erro, setErro] = useState("");
  const [enviando, setEnviando] = useState(false);

  useEffect(() => {
    listarUsuariosVisaoGeral()
      .then((lista) => {
        setUsuarios(lista);
        setMarcados(new Set(lista.map((u) => u.id)));
      })
      .catch((e) => setErro(apiErrorMessage(e, "Erro ao carregar os usuários da conta.")));
  }, []);

  const alternar = (id: string) =>
    setMarcados((antes) => {
      const prox = new Set(antes);
      if (prox.has(id)) prox.delete(id);
      else prox.add(id);
      return prox;
    });

  const todos = !!usuarios && usuarios.length > 0 && marcados.size === usuarios.length;
  const escolhidos = (usuarios ?? []).filter((u) => marcados.has(u.id));
  const comPropria = escolhidos.filter((u) => u.personalizada);

  const aplicar = async () => {
    if (escolhidos.length === 0) return;
    if (comPropria.length > 0 && !(await confirmar({
      title: "Aplicar a Visão Geral padrão",
      message: (comPropria.length === 1
        ? "1 usuário perde a Visão Geral que montou e passa"
        : `${comPropria.length} usuários perdem a Visão Geral que montaram e passam`)
        + " a ver a padrão desta conta. Depois, cada um pode personalizar a sua de novo.",
      confirmLabel: "Aplicar",
      variant: "danger",
    }))) return;
    setEnviando(true);
    try {
      const r = await aplicarPadraoVisaoGeral(escolhidos.map((u) => u.id));
      toast(r.aplicados > 0
        ? `Visão Geral padrão aplicada a ${r.aplicados} usuário(s).`
        : "Os usuários escolhidos já viam a Visão Geral padrão.", "success");
      onClose();
    } catch (e) {
      toast(apiErrorMessage(e, "Erro ao aplicar a Visão Geral padrão."), "error");
    } finally {
      setEnviando(false);
    }
  };

  return (
    <Modal title="Aplicar a Visão Geral aos usuários" onClose={onClose} width={560}>
      <p style={{ fontSize: 12, color: "var(--text-muted)", marginTop: 0 }}>
        Quem ainda não montou a sua já vê a Visão Geral padrão desta conta. Quem já montou continua com a dele até você
        aplicar o padrão aqui. Salve a Visão Geral em “Personalizar” antes de aplicar.
      </p>
      {erro ? (
        <div style={{ color: "var(--err)", fontSize: 13 }}>{erro}</div>
      ) : !usuarios ? (
        <div style={{ display: "flex", justifyContent: "center", padding: 30 }}><span className="spinner" /></div>
      ) : usuarios.length === 0 ? (
        <div style={{ fontSize: 13, color: "var(--text-muted)" }}>Esta conta ainda não tem usuários.</div>
      ) : (
        <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
          <label style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 12, fontWeight: 600, padding: "4px 0" }}>
            <input type="checkbox" checked={todos}
              onChange={() => setMarcados(todos ? new Set() : new Set(usuarios.map((u) => u.id)))} />
            Todos os usuários ({usuarios.length})
          </label>
          {usuarios.map((u) => (
            <label key={u.id} style={{ display: "flex", alignItems: "center", gap: 8, padding: "6px 8px",
              border: "1px solid var(--border)", borderRadius: 6, cursor: "pointer", opacity: u.ativo ? 1 : 0.6 }}>
              <input type="checkbox" checked={marcados.has(u.id)} onChange={() => alternar(u.id)} />
              <div style={{ flex: 1, minWidth: 0 }}>
                <div style={{ fontSize: 13, fontWeight: 600 }}>{u.nome}{u.ativo ? "" : " (inativo)"}</div>
                <div style={{ fontSize: 11, color: "var(--text-muted)" }}>{u.email} · {ROTULO_PAPEL[u.papel] ?? u.papel}</div>
              </div>
              <span style={{ fontSize: 11, whiteSpace: "nowrap", color: u.personalizada ? "var(--warn)" : "var(--text-muted)" }}>
                {u.personalizada ? "Tem a Visão Geral dele" : "Já vê o padrão"}
              </span>
            </label>
          ))}
        </div>
      )}
      <div style={{ display: "flex", justifyContent: "flex-end", gap: 8, marginTop: 16 }}>
        <button type="button" className="btn btn-secondary" onClick={onClose}>Cancelar</button>
        <button type="button" className="btn btn-primary" onClick={aplicar}
          disabled={enviando || escolhidos.length === 0}>
          {enviando ? "Aplicando..." : `Aplicar a ${escolhidos.length} usuário(s)`}
        </button>
      </div>
    </Modal>
  );
}
