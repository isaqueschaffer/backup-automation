import { useEffect, useState } from "react";
import { Clock, Download, ExternalLink, Lock } from "lucide-react";
import {
  baixarAnexoChamado, fetchChamadoDetalhe, GlpiChamadoDetalhe, GlpiItemLinhaDoTempo, GlpiTipoItem,
} from "../../api/glpi";
import Modal from "../Modal";
import RegistrarHorasForm from "./RegistrarHorasForm";
import { useToast } from "../Toast";
import { fmtDate } from "../../utils/date";
import { extractBlobError } from "../../utils/download";
import { apiErrorMessage } from "../../utils/errors";

const ROTULO_TIPO: Record<GlpiTipoItem, string> = {
  ACOMPANHAMENTO: "Acompanhamento",
  TAREFA: "Tarefa",
  SOLUCAO: "Solução",
  VALIDACAO: "Validação",
  ANEXO: "Anexo",
};

const URGENCIA = ["", "Muito baixa", "Baixa", "Média", "Alta", "Muito alta"];

// Cor da borda de cada item (tokens do tema): solução em verde, tarefa em azul, o resto neutro
function corDoItem(i: GlpiItemLinhaDoTempo): string {
  if (i.tipo === "SOLUCAO") return "var(--ok)";
  if (i.tipo === "TAREFA") return "var(--accent)";
  return "var(--border)";
}

function rotuloSolucao(status: number | null): string | null {
  if (status === 2) return "aguardando aprovação";
  if (status === 3) return "aprovada";
  if (status === 4) return "recusada";
  return null;
}

// Duração da tarefa em segundos -> "1h30", "45 min", "2h"
function fmtDuracao(seg: number): string {
  const min = Math.round(seg / 60);
  const h = Math.floor(min / 60);
  const m = min % 60;
  if (h === 0) return `${m} min`;
  return m ? `${h}h${String(m).padStart(2, "0")}` : `${h}h`;
}

const STATUS_FECHADO = 6;

const blocoTexto: React.CSSProperties = {
  whiteSpace: "pre-wrap", wordBreak: "break-word", fontSize: 13, lineHeight: 1.5, margin: 0,
};

// Conteúdo de um chamado do GLPI: dados, descrição e a linha do tempo (mensagens, tarefas, solução e anexos), do
// mais antigo ao mais novo. O texto vem do servidor já sem HTML.
export default function ChamadoDetalheModal({ customerId, chamadoId, onClose }: {
  customerId: string;
  chamadoId: number;
  onClose: () => void;
}) {
  const { toast } = useToast();
  const [chamado, setChamado] = useState<GlpiChamadoDetalhe | null>(null);
  const [erro, setErro] = useState<string | null>(null);
  const [baixando, setBaixando] = useState<number | null>(null);
  const [registrando, setRegistrando] = useState(false);
  const [versao, setVersao] = useState(0); // muda para recarregar o chamado (depois de registrar horas)

  useEffect(() => {
    let vivo = true;
    if (versao === 0) setChamado(null);
    setErro(null);
    fetchChamadoDetalhe(customerId, chamadoId)
      .then((c) => { if (vivo) setChamado(c); })
      .catch((e) => { if (vivo) setErro(apiErrorMessage(e, "Não foi possível abrir o chamado.")); });
    return () => { vivo = false; };
  }, [customerId, chamadoId, versao]);

  const baixar = async (docId: number, nome: string) => {
    setBaixando(docId);
    try {
      await baixarAnexoChamado(customerId, chamadoId, docId, nome);
    } catch (e) {
      toast(await extractBlobError(e), "error");
    } finally {
      setBaixando(null);
    }
  };

  const c = chamado;
  return (
    <Modal title={c ? `Chamado #${c.id}: ${c.titulo}` : `Chamado #${chamadoId}`} onClose={onClose} width={820}>
      {erro ? (
        <div className="empty-state" style={{ padding: 24 }}>{erro}</div>
      ) : !c ? (
        <div className="loading-state"><div className="spinner" /></div>
      ) : (
        <div style={{ maxHeight: "70vh", overflowY: "auto", paddingRight: 4 }}>
          <div className="flex items-center gap-2" style={{ flexWrap: "wrap", marginBottom: 12 }}>
            <span className={`badge ${c.aberto ? "warn" : c.status_id === 5 ? "ok" : "muted"}`}>{c.status}</span>
            <span className="text-sm text-secondary">
              {c.tipo === "REQUISICAO" ? "Requisição" : "Incidente"}
              {c.urgencia ? ` · urgência ${URGENCIA[c.urgencia] ?? c.urgencia}` : ""}
              {c.categoria ? ` · ${c.categoria}` : ""}
            </span>
            <div style={{ marginLeft: "auto", display: "inline-flex", alignItems: "center", gap: 12 }}>
              {c.status_id !== STATUS_FECHADO && !registrando && (
                <button type="button" className="btn btn-secondary btn-sm" onClick={() => setRegistrando(true)}>
                  <Clock size={13} /> Registrar horas
                </button>
              )}
              <a href={c.link} target="_blank" rel="noopener noreferrer" className="text-sm"
                style={{ display: "inline-flex", alignItems: "center", gap: 4 }}>
                Abrir no GLPI <ExternalLink size={12} />
              </a>
            </div>
          </div>

          {registrando && (
            <RegistrarHorasForm customerId={customerId} chamadoId={c.id} tecnicosDoChamado={c.tecnicos}
              onCancelar={() => setRegistrando(false)}
              onRegistrado={() => { setRegistrando(false); setVersao((v) => v + 1); }} />
          )}

          <div className="text-sm text-secondary" style={{ display: "grid", gridTemplateColumns: "auto 1fr", gap: "4px 12px", marginBottom: 16 }}>
            <span className="text-muted">Aberto em</span><span>{fmtDate(c.aberto_em)}</span>
            {c.solucionado_em && <><span className="text-muted">Solucionado em</span><span>{fmtDate(c.solucionado_em)}</span></>}
            {c.fechado_em && <><span className="text-muted">Fechado em</span><span>{fmtDate(c.fechado_em)}</span></>}
            <span className="text-muted">Requerente</span><span>{c.requerentes.join(", ") || "—"}</span>
            <span className="text-muted">Técnicos</span><span>{[...c.tecnicos, ...c.grupos].join(", ") || "—"}</span>
            {c.observadores.length > 0 && <><span className="text-muted">Observadores</span><span>{c.observadores.join(", ")}</span></>}
          </div>

          <div className="section-title" style={{ fontSize: 13, marginBottom: 6 }}>Descrição</div>
          <div style={{ border: "1px solid var(--border)", borderRadius: "var(--radius-sm)", background: "var(--surface-2)", padding: "10px 12px", marginBottom: 16 }}>
            <p style={blocoTexto}>{c.descricao || "Sem descrição."}</p>
          </div>

          <div className="section-title" style={{ fontSize: 13, marginBottom: 6 }}>
            Andamento ({c.linha_do_tempo.length})
          </div>
          {c.linha_do_tempo.length === 0 ? (
            <div className="text-sm text-muted">Nenhuma mensagem, tarefa ou anexo ainda.</div>
          ) : (
            <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
              {c.linha_do_tempo.map((i, n) => (
                <div key={`${i.tipo}-${i.id ?? n}`} style={{
                  borderLeft: `3px solid ${corDoItem(i)}`, background: "var(--surface-2)",
                  borderRadius: "var(--radius-sm)", padding: "8px 12px",
                }}>
                  <div className="flex items-center gap-2 text-xs text-muted" style={{ flexWrap: "wrap", marginBottom: i.texto || i.anexo ? 4 : 0 }}>
                    <strong style={{ color: "var(--text-primary)" }}>{ROTULO_TIPO[i.tipo]}</strong>
                    {i.tipo === "SOLUCAO" && rotuloSolucao(i.status) && <span>({rotuloSolucao(i.status)})</span>}
                    <span>· {i.autor ?? "—"}</span>
                    {i.tipo === "TAREFA" && !!i.duracao_s && (
                      <span title={i.tecnico ? `Técnico: ${i.tecnico}` : undefined}
                        style={{ display: "inline-flex", alignItems: "center", gap: 3 }}>
                        · <Clock size={11} /> {fmtDuracao(i.duracao_s)}
                        {i.tecnico && i.tecnico !== i.autor ? ` (${i.tecnico})` : ""}
                      </span>
                    )}
                    <span>· {fmtDate(i.data, { short: true })}</span>
                    {i.privado && (
                      <span title="Privado: o requerente não vê no GLPI" style={{ display: "inline-flex", alignItems: "center", gap: 3 }}>
                        · <Lock size={11} /> privado
                      </span>
                    )}
                  </div>
                  {i.texto && <p style={blocoTexto}>{i.texto}</p>}
                  {i.anexo && i.anexo.id !== null && (
                    <button type="button" className="btn btn-secondary btn-sm" disabled={baixando === i.anexo.id}
                      onClick={() => baixar(i.anexo!.id as number, i.anexo!.nome)}>
                      {baixando === i.anexo.id ? <span className="spinner spinner-sm" /> : <Download size={13} />} {i.anexo.nome}
                    </button>
                  )}
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </Modal>
  );
}
