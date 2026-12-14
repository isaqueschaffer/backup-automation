import { FormEvent, useEffect, useState } from "react";
import { fetchGlpiTecnicos, GlpiTecnico, registrarHorasChamado } from "../../api/glpi";
import { useToast } from "../Toast";
import { apiErrorMessage } from "../../utils/errors";

// Agora, no formato do campo datetime-local ("AAAA-MM-DDTHH:MM"), na hora do navegador (Brasília)
function agoraLocal(): string {
  const d = new Date();
  const p = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}`;
}

// Registra horas num chamado do GLPI: vira uma tarefa feita, com a duração (o "tempo gasto" do GLPI) e o técnico.
// O técnico vem marcado pelo e-mail de quem está logado; sem ele, pelo primeiro técnico atribuído ao chamado.
export default function RegistrarHorasForm({ customerId, chamadoId, tecnicosDoChamado, onRegistrado, onCancelar }: {
  customerId: string;
  chamadoId: number;
  tecnicosDoChamado: string[];
  onRegistrado: () => void;
  onCancelar: () => void;
}) {
  const { toast } = useToast();
  const [tecnicos, setTecnicos] = useState<GlpiTecnico[] | null>(null);
  const [erro, setErro] = useState<string | null>(null);
  const [tecnicoId, setTecnicoId] = useState("");
  const [horas, setHoras] = useState("0");
  const [minutos, setMinutos] = useState("30");
  const [data, setData] = useState(agoraLocal);
  const [descricao, setDescricao] = useState("");
  const [privado, setPrivado] = useState(false);
  const [enviando, setEnviando] = useState(false);

  useEffect(() => {
    let vivo = true;
    fetchGlpiTecnicos()
      .then((r) => {
        if (!vivo) return;
        setTecnicos(r.tecnicos);
        const doChamado = r.tecnicos.find((t) => tecnicosDoChamado.includes(t.nome));
        const marcado = r.meu_id ?? doChamado?.id ?? null;
        if (marcado !== null) setTecnicoId(String(marcado));
      })
      .catch((e) => { if (vivo) setErro(apiErrorMessage(e, "Não foi possível carregar os técnicos do GLPI.")); });
    return () => { vivo = false; };
  }, [tecnicosDoChamado]);

  const totalMinutos = (Number(horas) || 0) * 60 + (Number(minutos) || 0);

  const enviar = async (ev: FormEvent) => {
    ev.preventDefault();
    if (!tecnicoId) { toast("Escolha o técnico.", "error"); return; }
    if (totalMinutos < 1) { toast("Informe o tempo gasto.", "error"); return; }
    if (totalMinutos > 24 * 60) { toast("Até 24 horas por registro.", "error"); return; }
    if (!descricao.trim()) { toast("Descreva o que foi feito.", "error"); return; }
    setEnviando(true);
    try {
      await registrarHorasChamado(customerId, chamadoId, {
        descricao: descricao.trim(),
        minutos: totalMinutos,
        tecnico_id: Number(tecnicoId),
        data: data || null,
        privado,
      });
      toast("Horas registradas no chamado.", "success");
      onRegistrado();
    } catch (e) {
      toast(apiErrorMessage(e, "Erro ao registrar as horas no GLPI."), "error");
    } finally {
      setEnviando(false);
    }
  };

  return (
    <form onSubmit={enviar} style={{
      border: "1px solid var(--border)", borderRadius: "var(--radius-sm)", background: "var(--surface-2)",
      padding: "12px 14px", marginBottom: 16,
    }}>
      <div className="section-title" style={{ fontSize: 13, marginBottom: 8 }}>Registrar horas</div>
      {erro ? (
        <div className="text-sm text-muted">{erro}</div>
      ) : !tecnicos ? (
        <div className="loading-state"><div className="spinner" /></div>
      ) : (
        <>
          <div style={{ display: "grid", gridTemplateColumns: "2fr 1fr 1fr 2fr", gap: 12 }}>
            <div className="form-group">
              <label className="form-label" htmlFor="horas-tecnico">Técnico *</label>
              <select id="horas-tecnico" className="form-input" value={tecnicoId} required
                onChange={(e) => setTecnicoId(e.target.value)}>
                <option value="">Escolha...</option>
                {tecnicos.map((t) => <option key={t.id} value={t.id}>{t.nome}</option>)}
              </select>
            </div>
            <div className="form-group">
              <label className="form-label" htmlFor="horas-h">Horas</label>
              <input id="horas-h" type="number" className="form-input" min={0} max={24} value={horas}
                onChange={(e) => setHoras(e.target.value)} />
            </div>
            <div className="form-group">
              <label className="form-label" htmlFor="horas-m">Minutos</label>
              <input id="horas-m" type="number" className="form-input" min={0} max={59} step={5} value={minutos}
                onChange={(e) => setMinutos(e.target.value)} />
            </div>
            <div className="form-group">
              <label className="form-label" htmlFor="horas-data">Quando foi feito</label>
              <input id="horas-data" type="datetime-local" className="form-input" value={data}
                onChange={(e) => setData(e.target.value)} />
            </div>
          </div>
          <div className="form-group">
            <label className="form-label" htmlFor="horas-descricao">O que foi feito *</label>
            <textarea id="horas-descricao" className="form-input" rows={4} maxLength={20000} value={descricao}
              placeholder="Ex.: troca do HD do gravador e conferência das gravações" required
              onChange={(e) => setDescricao(e.target.value)} />
          </div>
          <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
            <label className="text-sm" style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
              <input type="checkbox" checked={privado} onChange={(e) => setPrivado(e.target.checked)} />
              Privado (o requerente não vê no GLPI)
            </label>
            <div style={{ marginLeft: "auto", display: "flex", gap: 10 }}>
              <button type="button" className="btn btn-secondary btn-sm" disabled={enviando} onClick={onCancelar}>
                Cancelar
              </button>
              <button type="submit" className="btn btn-primary btn-sm" disabled={enviando}>
                {enviando ? <><span className="spinner spinner-sm" /> Registrando...</> : "Registrar"}
              </button>
            </div>
          </div>
        </>
      )}
    </form>
  );
}
