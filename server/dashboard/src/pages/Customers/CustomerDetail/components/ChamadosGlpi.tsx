import { useCallback, useEffect, useRef, useState } from "react";
import { ChevronDown, ChevronRight, ExternalLink, Link2, Plus, RefreshCw, Ticket, Zap } from "lucide-react";
import { fetchChamadosCliente, GlpiChamado } from "../../../../api/glpi";
import AbrirChamadoModal from "../../../../components/glpi/AbrirChamadoModal";
import ChamadoDetalheModal from "../../../../components/glpi/ChamadoDetalheModal";
import GlpiAutomaticoModal from "../../../../components/glpi/GlpiAutomaticoModal";
import { propsClicavel } from "../../../../utils/clicavel";
import VincularEntidadeModal from "../../../../components/glpi/VincularEntidadeModal";
import { fmtDate } from "../../../../utils/date";
import { apiErrorMessage } from "../../../../utils/errors";
import { useSomenteLeitura } from "../../../../contexts/AuthContext";

// Classe do selo pelo status do GLPI: aberto (novo, em atendimento, pendente) em amarelo, solucionado em verde,
// fechado em cinza.
function classeStatus(c: GlpiChamado): string {
  if (c.aberto) return "warn";
  return c.status_id === 5 ? "ok" : "muted";
}

// Chamados do GLPI do Cliente: vínculo com a entidade, histórico (mais novos primeiro) e abertura de chamado.
// Só aparece para a equipe da plataforma com a integração configurada (o pai decide pelo useGlpiAtivo).
export default function ChamadosGlpi({ customerId, customerName, entidadeId, entidadeNome, autoAtivo, backupAtivo, onVinculoMudou,
  onAutoMudou }: {
  customerId: string;
  customerName: string;
  entidadeId: number | null;
  entidadeNome: string | null;
  autoAtivo: boolean;
  backupAtivo: boolean;
  onVinculoMudou: (entidadeId: number | null, entidadeNome: string | null) => void;
  onAutoMudou: (ativo: boolean, backupAtivo: boolean) => void;
}) {
  const somenteLeitura = useSomenteLeitura("glpi");
  const [aberta, setAberta] = useState(true);
  const [soAbertos, setSoAbertos] = useState(false);
  const [chamados, setChamados] = useState<GlpiChamado[] | null>(null);
  const [erro, setErro] = useState<string | null>(null);
  const [carregando, setCarregando] = useState(false);
  const [vincular, setVincular] = useState(false);
  const [abrir, setAbrir] = useState(false);
  const [automatico, setAutomatico] = useState(false);
  const [detalheId, setDetalheId] = useState<number | null>(null);
  const seq = useRef(0);

  const carregar = useCallback(async () => {
    if (entidadeId === null) { setChamados([]); return; }
    const n = ++seq.current;
    setCarregando(true);
    setErro(null);
    try {
      const r = await fetchChamadosCliente(customerId, soAbertos);
      if (n === seq.current) setChamados(r.chamados);
    } catch (e) {
      if (n === seq.current) setErro(apiErrorMessage(e, "Não foi possível ler os chamados do GLPI."));
    } finally {
      if (n === seq.current) setCarregando(false);
    }
  }, [customerId, entidadeId, soAbertos]);

  useEffect(() => { if (aberta) carregar(); }, [aberta, carregar]);

  return (
    <div style={{ marginBottom: 24 }}>
      <div className={`flex items-center justify-between ${aberta ? "mb-3" : ""}`} style={{ gap: 12, flexWrap: "wrap" }}>
        <button
          type="button"
          aria-expanded={aberta}
          onClick={() => setAberta((v) => !v)}
          className="section-title"
          style={{ marginBottom: 0, background: "none", border: "none", padding: 0, cursor: "pointer", color: "inherit", font: "inherit", textAlign: "left" }}
        >
          {aberta ? (
            <ChevronDown size={15} style={{ flexShrink: 0, color: "var(--text-muted)" }} />
          ) : (
            <ChevronRight size={15} style={{ flexShrink: 0, color: "var(--text-muted)" }} />
          )}
          <Ticket size={15} style={{ flexShrink: 0 }} /> Chamados do GLPI
        </button>
        <div className="flex items-center gap-2" style={{ flexWrap: "wrap" }}>
          <span className="text-xs text-muted" title={entidadeNome ?? undefined}>
            {entidadeId === null ? "sem entidade vinculada" : `Entidade: ${entidadeNome ?? entidadeId}`}
          </span>
          {!somenteLeitura && (
            <button type="button" className="btn btn-secondary btn-sm" onClick={() => setVincular(true)}>
              <Link2 size={13} /> {entidadeId === null ? "Vincular entidade" : "Trocar"}
            </button>
          )}
          {entidadeId !== null && (
            <button type="button" className="btn btn-secondary btn-sm" onClick={() => setAutomatico(true)}
              title="Chamado automático de câmera offline e registro semanal do backup">
              <Zap size={13} /> Automático: {autoAtivo || backupAtivo
                ? [autoAtivo && "câmeras", backupAtivo && "backup"].filter(Boolean).join(" + ")
                : "desligado"}
            </button>
          )}
          {!somenteLeitura && entidadeId !== null && (
            <button type="button" className="btn btn-primary btn-sm" onClick={() => setAbrir(true)}>
              <Plus size={13} /> Abrir chamado
            </button>
          )}
        </div>
      </div>

      {!aberta ? null : entidadeId === null ? (
        <div className="empty-state" style={{ padding: 24 }}>
          Vincule este cliente a uma entidade do GLPI para ver o histórico de chamados e abrir chamados por aqui.
        </div>
      ) : (
        <>
          <div className="flex items-center justify-between" style={{ marginBottom: 8 }}>
            <label className="text-sm flex items-center gap-2" style={{ cursor: "pointer" }}>
              <input type="checkbox" checked={soAbertos} onChange={(e) => setSoAbertos(e.target.checked)} />
              Só os não solucionados
            </label>
            <button type="button" className="btn-icon" onClick={carregar} disabled={carregando} title="Atualizar a lista">
              <RefreshCw size={14} style={carregando ? { animation: "spin 0.9s linear infinite" } : undefined} />
            </button>
          </div>
          {erro ? (
            <div className="empty-state" style={{ padding: 24 }}>{erro}</div>
          ) : chamados === null ? (
            <div className="loading-state"><div className="spinner" /></div>
          ) : chamados.length === 0 ? (
            <div className="empty-state" style={{ padding: 24 }}>
              {soAbertos ? "Nenhum chamado em aberto." : "Nenhum chamado nesta entidade."}
            </div>
          ) : (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>#</th>
                    <th>Título</th>
                    <th>Status</th>
                    <th>Aberto em</th>
                    <th>Técnicos</th>
                    <th>Categoria</th>
                  </tr>
                </thead>
                <tbody>
                  {chamados.map((c) => (
                    <tr key={c.id} {...propsClicavel(() => setDetalheId(c.id))} style={{ cursor: "pointer" }}
                      title="Ver a descrição e as mensagens do chamado">
                      <td>
                        <a href={c.link} target="_blank" rel="noopener noreferrer" title="Abrir no GLPI"
                          onClick={(e) => e.stopPropagation()}
                          style={{ display: "inline-flex", alignItems: "center", gap: 4 }}>
                          {c.id} <ExternalLink size={12} />
                        </a>
                      </td>
                      <td>{c.titulo}</td>
                      <td><span className={`badge ${classeStatus(c)}`}>{c.status}</span></td>
                      <td className="text-sm text-secondary">{fmtDate(c.aberto_em, { short: true })}</td>
                      <td className="text-sm">{[...c.tecnicos, ...c.grupos].join(", ") || "—"}</td>
                      <td className="text-sm text-secondary">{c.categoria ?? "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </>
      )}

      {vincular && (
        <VincularEntidadeModal
          customerId={customerId}
          customerName={customerName}
          atualId={entidadeId}
          onSalvo={onVinculoMudou}
          onClose={() => setVincular(false)}
        />
      )}
      {detalheId !== null && (
        <ChamadoDetalheModal customerId={customerId} chamadoId={detalheId} onClose={() => setDetalheId(null)} />
      )}
      {automatico && (
        <GlpiAutomaticoModal customerId={customerId} customerName={customerName} somenteLeitura={somenteLeitura}
          onSalvo={onAutoMudou} onClose={() => setAutomatico(false)} />
      )}
      {abrir && (
        <AbrirChamadoModal customerId={customerId} onAberto={carregar} onClose={() => setAbrir(false)} />
      )}
    </div>
  );
}
