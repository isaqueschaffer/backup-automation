import { FormEvent, useEffect, useState } from "react";
import { ExternalLink } from "lucide-react";
import {
  abrirChamadoGlpi, fetchGlpiCategorias, fetchSugestaoChamado, GlpiCategoria, GlpiTipoChamado,
} from "../../api/glpi";
import Modal from "../Modal";
import { useToast } from "../Toast";
import { apiErrorMessage } from "../../utils/errors";

const URGENCIAS = [
  { valor: 1, rotulo: "Muito baixa" },
  { valor: 2, rotulo: "Baixa" },
  { valor: 3, rotulo: "Média" },
  { valor: 4, rotulo: "Alta" },
  { valor: 5, rotulo: "Muito alta" },
];

// Abre um chamado no GLPI para o Cliente (ou para uma máquina dele). Título e descrição vêm preenchidos com os
// problemas que o painel enxerga agora; quem abre revisa antes de enviar.
export default function AbrirChamadoModal({ customerId, machineId, onAberto, onClose }: {
  customerId: string;
  machineId?: string | null;
  onAberto?: () => void;
  onClose: () => void;
}) {
  const { toast } = useToast();
  const [carregando, setCarregando] = useState(true);
  const [erro, setErro] = useState<string | null>(null);
  const [entidade, setEntidade] = useState<string | null>(null);
  const [semEntidade, setSemEntidade] = useState(false);
  const [categorias, setCategorias] = useState<GlpiCategoria[]>([]);
  const [titulo, setTitulo] = useState("");
  const [descricao, setDescricao] = useState("");
  const [tipo, setTipo] = useState<GlpiTipoChamado>("INCIDENTE");
  const [urgencia, setUrgencia] = useState(3);
  const [categoriaId, setCategoriaId] = useState("");
  const [enviando, setEnviando] = useState(false);
  const [aberto, setAberto] = useState<{ id: number; link: string } | null>(null);

  useEffect(() => {
    let vivo = true;
    Promise.all([fetchSugestaoChamado(customerId, machineId), fetchGlpiCategorias().catch(() => [])])
      .then(([s, cats]) => {
        if (!vivo) return;
        setSemEntidade(s.glpi_entidade_id === null);
        setEntidade(s.glpi_entidade_nome);
        setTitulo(s.titulo);
        setDescricao(s.descricao);
        setCategorias(cats);
      })
      .catch((e) => { if (vivo) setErro(apiErrorMessage(e, "Não foi possível preparar o chamado.")); })
      .finally(() => { if (vivo) setCarregando(false); });
    return () => { vivo = false; };
  }, [customerId, machineId]);

  const enviar = async (ev: FormEvent) => {
    ev.preventDefault();
    if (titulo.trim().length < 3) { toast("Escreva um título com pelo menos 3 letras.", "error"); return; }
    if (!descricao.trim()) { toast("Descreva o problema.", "error"); return; }
    setEnviando(true);
    try {
      const r = await abrirChamadoGlpi(customerId, {
        titulo: titulo.trim(),
        descricao,
        tipo,
        urgencia,
        categoria_id: categoriaId ? Number(categoriaId) : null,
        machine_id: machineId ?? null,
      });
      setAberto(r);
      toast(`Chamado #${r.id} aberto no GLPI.`, "success");
      onAberto?.();
    } catch (e) {
      toast(apiErrorMessage(e, "Erro ao abrir o chamado no GLPI."), "error");
    } finally {
      setEnviando(false);
    }
  };

  const fechar = () => { if (!enviando) onClose(); };

  return (
    <Modal title="Abrir chamado no GLPI" onClose={fechar} width={640}>
      {carregando ? (
        <div className="loading-state"><div className="spinner" /></div>
      ) : erro ? (
        <div className="empty-state" style={{ padding: 24 }}>{erro}</div>
      ) : semEntidade ? (
        <div className="empty-state" style={{ padding: 24 }}>
          Este cliente ainda não está ligado a uma entidade do GLPI. Faça o vínculo na seção "Chamados do GLPI" da
          tela do cliente.
        </div>
      ) : aberto ? (
        <div style={{ textAlign: "center", padding: "16px 0" }}>
          <p style={{ marginBottom: 16 }}>Chamado <strong>#{aberto.id}</strong> aberto em {entidade}.</p>
          <div style={{ display: "flex", justifyContent: "center", gap: 10 }}>
            <a className="btn btn-secondary" href={aberto.link} target="_blank" rel="noopener noreferrer">
              <ExternalLink size={14} /> Ver no GLPI
            </a>
            <button type="button" className="btn btn-primary" onClick={onClose}>Fechar</button>
          </div>
        </div>
      ) : (
        <form onSubmit={enviar}>
          <p className="text-sm text-muted" style={{ margin: "0 0 12px 0" }}>
            Entidade: <strong>{entidade}</strong>. Revise o texto antes de enviar.
          </p>
          <div className="form-group">
            <label className="form-label" htmlFor="glpi-titulo">Título *</label>
            <input id="glpi-titulo" className="form-input" maxLength={250} value={titulo}
              onChange={(e) => setTitulo(e.target.value)} required />
          </div>
          <div className="form-group">
            <label className="form-label" htmlFor="glpi-descricao">Descrição *</label>
            <textarea id="glpi-descricao" className="form-input" rows={8} maxLength={20000} value={descricao}
              placeholder="Descreva o problema ou o pedido..." onChange={(e) => setDescricao(e.target.value)} required />
          </div>
          <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr 1fr", gap: 12 }}>
            <div className="form-group">
              <label className="form-label" htmlFor="glpi-tipo">Tipo</label>
              <select id="glpi-tipo" className="form-input" value={tipo}
                onChange={(e) => setTipo(e.target.value as GlpiTipoChamado)}>
                <option value="INCIDENTE">Incidente</option>
                <option value="REQUISICAO">Requisição</option>
              </select>
            </div>
            <div className="form-group">
              <label className="form-label" htmlFor="glpi-urgencia">Urgência</label>
              <select id="glpi-urgencia" className="form-input" value={urgencia}
                onChange={(e) => setUrgencia(Number(e.target.value))}>
                {URGENCIAS.map((u) => <option key={u.valor} value={u.valor}>{u.rotulo}</option>)}
              </select>
            </div>
            <div className="form-group">
              <label className="form-label" htmlFor="glpi-categoria">Categoria</label>
              <select id="glpi-categoria" className="form-input" value={categoriaId}
                onChange={(e) => setCategoriaId(e.target.value)}>
                <option value="">Sem categoria</option>
                {categorias.map((c) => <option key={c.id} value={c.id}>{c.nome}</option>)}
              </select>
            </div>
          </div>
          <div style={{ display: "flex", justifyContent: "flex-end", gap: 10, marginTop: 12 }}>
            <button type="button" className="btn btn-secondary" disabled={enviando} onClick={onClose}>Cancelar</button>
            <button type="submit" className="btn btn-primary" disabled={enviando}>
              {enviando ? <><span className="spinner spinner-sm" /> Abrindo...</> : "Abrir chamado"}
            </button>
          </div>
        </form>
      )}
    </Modal>
  );
}
