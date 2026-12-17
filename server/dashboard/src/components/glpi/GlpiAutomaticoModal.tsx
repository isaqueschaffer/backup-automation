import { useEffect, useState } from "react";
import { ExternalLink, RefreshCw } from "lucide-react";
import {
  fetchGlpiAutomatico, GlpiAutomatico, GlpiModoAutomatico, GlpiTipoProblema, salvarGlpiAutomatico,
} from "../../api/glpi";
import Modal from "../Modal";
import { useToast } from "../Toast";
import { apiErrorMessage } from "../../utils/errors";
import { fmtDate } from "../../utils/date";

const MODOS: { valor: GlpiModoAutomatico; rotulo: string }[] = [
  { valor: "HISTORICO", rotulo: "Seguir o histórico" },
  { valor: "SEMPRE", rotulo: "Sempre abrir" },
  { valor: "NUNCA", rotulo: "Nunca abrir" },
];

const SITUACAO: Record<string, string> = {
  CHAMADO: "Chamado aberto",
  ACOMPANHAMENTO: "Entrou em chamado existente",
  NORMALIZADO: "Normalizado (avisado no chamado)",
};

// Abertura automática de chamados do Cliente: chave, modo por tipo de problema, o que o histórico do GLPI ensina e
// os últimos chamados ligados a alertas.
export default function GlpiAutomaticoModal({ customerId, customerName, somenteLeitura, onSalvo, onClose }: {
  customerId: string;
  customerName: string;
  somenteLeitura: boolean;
  onSalvo: (ativo: boolean, backupAtivo: boolean) => void;
  onClose: () => void;
}) {
  const { toast } = useToast();
  const [dados, setDados] = useState<GlpiAutomatico | null>(null);
  const [erro, setErro] = useState<string | null>(null);
  const [ativo, setAtivo] = useState(false);
  const [backupAtivo, setBackupAtivo] = useState(false);
  const [modos, setModos] = useState<Partial<Record<GlpiTipoProblema, GlpiModoAutomatico>>>({});
  const [salvando, setSalvando] = useState(false);
  const [relendo, setRelendo] = useState(false);

  const aplicar = (d: GlpiAutomatico) => {
    setDados(d);
    setAtivo(d.ativo);
    setBackupAtivo(d.backup_ativo);
    setModos(Object.fromEntries(d.tipos.map((t) => [t.tipo, t.modo])));
  };

  useEffect(() => {
    let vivo = true;
    fetchGlpiAutomatico(customerId)
      .then((d) => { if (vivo) aplicar(d); })
      .catch((e) => { if (vivo) setErro(apiErrorMessage(e, "Não foi possível carregar a abertura automática.")); });
    return () => { vivo = false; };
  }, [customerId]);

  const reler = async () => {
    setRelendo(true);
    try {
      const d = await fetchGlpiAutomatico(customerId, true);
      setDados(d);  // mantém o que está sendo editado; só o histórico muda
    } catch (e) {
      toast(apiErrorMessage(e, "Não foi possível reler o histórico do GLPI."), "error");
    } finally {
      setRelendo(false);
    }
  };

  const salvar = async () => {
    setSalvando(true);
    try {
      const d = await salvarGlpiAutomatico(customerId, ativo, modos, backupAtivo);
      aplicar(d);
      onSalvo(d.ativo, d.backup_ativo);
      toast("Chamados automáticos salvos.", "success");
    } catch (e) {
      toast(apiErrorMessage(e, "Erro ao salvar a abertura automática."), "error");
    } finally {
      setSalvando(false);
    }
  };

  const mudou = dados !== null && (ativo !== dados.ativo || backupAtivo !== dados.backup_ativo
    || dados.tipos.some((t) => modos[t.tipo] !== t.modo));

  // "Abre?" com o modo escolhido na tela (antes de salvar), pelo histórico já lido
  const abreCom = (modo: GlpiModoAutomatico | undefined, quantidade: number | null): boolean | null => {
    if (modo === "SEMPRE") return true;
    if (modo === "NUNCA") return false;
    if (quantidade === null || dados === null) return null;
    return quantidade >= dados.minimo_chamados;
  };

  return (
    <Modal title="Chamados automáticos" onClose={() => { if (!salvando) onClose(); }} width={820}>
      {erro ? (
        <div className="empty-state" style={{ padding: 24 }}>{erro}</div>
      ) : dados === null ? (
        <div className="loading-state"><div className="spinner" /></div>
      ) : (
        <>
          <p className="text-sm" style={{ margin: "0 0 14px 0", padding: "8px 12px", background: "var(--surface-2)", borderRadius: "var(--radius-sm)" }}>
            Todo chamado automático sai com o título <strong>{customerName} POP</strong>, categoria
            <strong> Manutenção</strong>, urgência, impacto e prioridade <strong>médias</strong> e atribuído a
            <strong> controller</strong>.
          </p>
          <div className="section-title" style={{ marginBottom: 6 }}>Câmera offline</div>
          <p className="text-sm text-muted" style={{ margin: "0 0 12px 0" }}>
            O alerta de <strong>câmera offline</strong> de <strong>{customerName}</strong> (câmeras marcadas para
            notificar) vira chamado no GLPI sozinho, com a <strong>imagem de referência</strong> da câmera
            (verificação a cada 10 min). Se já houver chamado aberto do mesmo equipamento, o alerta entra nele como acompanhamento;
            quando a câmera volta, o chamado recebe o aviso. Só valem os alertas que aparecerem depois de ligar.
          </p>

          <label className="text-sm flex items-center gap-2" style={{ cursor: somenteLeitura ? "default" : "pointer", marginBottom: 14 }}>
            <input type="checkbox" checked={ativo} disabled={somenteLeitura || salvando}
              onChange={(e) => setAtivo(e.target.checked)} />
            <strong>Abrir chamado quando uma câmera ficar offline</strong>
            {dados.ativo && dados.desde && (
              <span className="text-xs text-muted">(ligada desde {fmtDate(dados.desde, { short: true })})</span>
            )}
          </label>

          <div className="flex items-center justify-between" style={{ marginBottom: 6 }}>
            <span className="text-sm">
              Histórico do GLPI (últimos {dados.janela_dias} dias; "Seguir o histórico" abre quando houver pelo
              menos {dados.minimo_chamados} chamados do tipo feitos pela equipe)
            </span>
            <button type="button" className="btn-icon" onClick={reler} disabled={relendo} title="Reler o histórico do GLPI agora">
              <RefreshCw size={14} style={relendo ? { animation: "spin 0.9s linear infinite" } : undefined} />
            </button>
          </div>
          {dados.historico_erro && (
            <div className="text-sm" style={{ color: "var(--warning, #b7791f)", marginBottom: 8 }}>
              Não foi possível ler o histórico agora: {dados.historico_erro}
            </div>
          )}
          <div className="table-wrap" style={{ marginBottom: 16 }}>
            <table>
              <thead>
                <tr>
                  <th>Problema</th>
                  <th>Modo</th>
                  <th>Chamados no histórico</th>
                  <th>Abre chamado?</th>
                  <th>Último parecido</th>
                </tr>
              </thead>
              <tbody>
                {dados.tipos.map((t) => {
                  const abre = abreCom(modos[t.tipo], t.quantidade);
                  return (
                    <tr key={t.tipo}>
                      <td>{t.rotulo}</td>
                      <td>
                        <select className="form-input" style={{ minWidth: 160 }} value={modos[t.tipo] ?? "HISTORICO"}
                          disabled={somenteLeitura || salvando} aria-label={`Modo para ${t.rotulo}`}
                          onChange={(e) => setModos((m) => ({ ...m, [t.tipo]: e.target.value as GlpiModoAutomatico }))}>
                          {MODOS.map((m) => <option key={m.valor} value={m.valor}>{m.rotulo}</option>)}
                        </select>
                      </td>
                      <td className="text-sm">{t.quantidade ?? "—"}</td>
                      <td>
                        {abre === null ? <span className="text-sm text-muted">—</span> : (
                          <span className={`badge ${abre ? "ok" : "muted"}`}>{abre ? "Sim" : "Não"}</span>
                        )}
                      </td>
                      <td className="text-sm">
                        {t.ultimo ? (
                          <a href={t.ultimo.link} target="_blank" rel="noopener noreferrer"
                            title={`${t.ultimo.titulo}${t.ultimo.categoria ? ` · ${t.ultimo.categoria}` : ""}`}
                            style={{ display: "inline-flex", alignItems: "center", gap: 4 }}>
                            #{t.ultimo.id} <ExternalLink size={12} />
                          </a>
                        ) : "—"}
                        {t.ultimo && (
                          <div className="text-xs text-muted">
                            {[t.ultimo.categoria, t.ultimo.tecnicos.join(", ")].filter(Boolean).join(" · ") || "sem categoria"}
                          </div>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>

          <div className="text-sm" style={{ marginBottom: 6 }}>Últimas câmeras que viraram chamado</div>
          {dados.recentes.length === 0 ? (
            <div className="text-sm text-muted" style={{ marginBottom: 8 }}>Nenhum ainda.</div>
          ) : (
            <div className="table-wrap" style={{ maxHeight: 220, overflowY: "auto" }}>
              <table>
                <thead>
                  <tr><th>Chamado</th><th>Alerta</th><th>Desde</th><th>Situação</th></tr>
                </thead>
                <tbody>
                  {dados.recentes.map((r) => (
                    <tr key={r.notificacao_id}>
                      <td>
                        <a href={r.link} target="_blank" rel="noopener noreferrer"
                          style={{ display: "inline-flex", alignItems: "center", gap: 4 }}>
                          {r.glpi_chamado_id} <ExternalLink size={12} />
                        </a>
                      </td>
                      <td className="text-sm">{r.titulo}</td>
                      <td className="text-sm text-secondary">{fmtDate(r.criado_em, { short: true })}</td>
                      <td className="text-sm">{(r.situacao && SITUACAO[r.situacao]) ?? "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          <div className="section-title" style={{ margin: "20px 0 6px 0" }}>Registro semanal do backup</div>
          <p className="text-sm text-muted" style={{ margin: "0 0 12px 0" }}>
            Uma vez por semana, na primeira rodada de backup das configurações com <strong>todas as máquinas OK</strong>,
            abre um chamado com o resumo da rodada e a lista das câmeras offline naquele momento, com as imagens de
            referência delas (até 6). Sem câmera offline, o chamado já sai solucionado; com câmera offline, fica
            aberto.
          </p>
          <label className="text-sm flex items-center gap-2" style={{ cursor: somenteLeitura ? "default" : "pointer", marginBottom: 8 }}>
            <input type="checkbox" checked={backupAtivo} disabled={somenteLeitura || salvando}
              onChange={(e) => setBackupAtivo(e.target.checked)} />
            <strong>Abrir o registro semanal do backup</strong>
          </label>
          <div className="text-xs text-muted">
            {dados.backup_ultimo_id && dados.backup_ultimo_link ? (
              <>Último registro: <a href={dados.backup_ultimo_link} target="_blank" rel="noopener noreferrer">
                #{dados.backup_ultimo_id}</a> em {fmtDate(dados.backup_ultimo_em, { short: true })}. </>
            ) : "Nenhum registro aberto ainda. "}
          </div>
        </>
      )}
      <div style={{ display: "flex", justifyContent: "flex-end", gap: 10, marginTop: 20 }}>
        <button type="button" className="btn btn-secondary" disabled={salvando} onClick={onClose}>Fechar</button>
        {!somenteLeitura && dados !== null && (
          <button type="button" className="btn btn-primary" disabled={salvando || !mudou} onClick={salvar}>
            {salvando ? <><span className="spinner spinner-sm" /> Salvando...</> : "Salvar"}
          </button>
        )}
      </div>
    </Modal>
  );
}
