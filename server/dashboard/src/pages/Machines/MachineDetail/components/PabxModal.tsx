import { useCallback, useEffect, useState, type ReactNode } from "react";
import { Bell, BellOff, RefreshCw } from "lucide-react";
import api from "../../../../api/client";
import { ConexaoTeste, PabxLinha, PabxStatusResponse, SituacaoPabx } from "../../../../api/types";
import CampoBusca from "../../../../components/CampoBusca";
import FiltroSituacao from "../../../../components/FiltroSituacao";
import Modal from "../../../../components/Modal";
import { useToast } from "../../../../components/Toast";
import { usePodeTestar, useSomenteLeitura } from "../../../../contexts/AuthContext";
import { casaBusca } from "../../../../utils/busca";
import { fmtDate } from "../../../../utils/date";
import { fmtDuracao, numeroBr } from "../historico/formatos";
import { fmtCronometro, percentualTeste, useTesteConexao } from "../useTesteConexao";
import { serverUtcMs } from "../utils";

// O agente (>= 1.1.86) lê o PABX de 30 s em 30 s; a tela relê o último status salvo a cada 15 s
const ATUALIZAR_A_CADA_MS = 15_000;
// Iguais aos limites do servidor (services/pabx.py)
const LIMITE_DISCO_PCT = 90;
const LIMITE_RELOGIO_S = 5 * 60;

const SITUACAO: Record<SituacaoPabx, { rotulo: string; cor: string }> = {
  ONLINE: { rotulo: "Online", cor: "var(--ok)" },
  OFFLINE: { rotulo: "Offline", cor: "var(--err)" },
  SEM_MONITORAMENTO: { rotulo: "Sem monitoramento", cor: "var(--text-muted)" },
};

const FILTROS: { id: string; rotulo: string; casa: (i: PabxLinha) => boolean }[] = [
  { id: "OFFLINE", rotulo: "Offline", casa: i => i.status === "OFFLINE" },
  { id: "ONLINE", rotulo: "Online", casa: i => i.status === "ONLINE" },
  { id: "LENTO", rotulo: "Online, lento", casa: i => i.status === "ONLINE" && !!i.lento },
  { id: "SEM_MONITORAMENTO", rotulo: "Sem monitoramento", casa: i => i.status === "SEM_MONITORAMENTO" },
];

const ESTADO_MEMBRO: Record<string, string> = {
  "Not in use": "livre",
  "In use": "em ligação",
  Busy: "ocupado",
  Ringing: "tocando",
  "Ring+Inuse": "em ligação, outra tocando",
  "On Hold": "em espera",
  Unavailable: "indisponível",
  Invalid: "inválido",
  Unknown: "desconhecido",
};

const mensagemApi = (e: unknown, padrao: string) => {
  const detail = (e as { response?: { data?: { detail?: string } } })?.response?.data?.detail;
  return typeof detail === "string" ? detail : padrao;
};

// Horário que o próprio PABX informa (relógio local dele, sem fuso): mostra como veio, sem converter
const horaDoPabx = (s?: string | null) =>
  s && s.length >= 16 ? `${s.slice(8, 10)}/${s.slice(5, 7)}/${s.slice(0, 4)} ${s.slice(11, 16)}` : "—";

const segundosDesde = (s?: string | null) =>
  s ? Math.max(0, (Date.now() - Date.parse(s.endsWith("Z") ? s : `${s}Z`)) / 1000) : null;

function textoRelogio(diferenca: number | null | undefined): string {
  if (diferenca === null || diferenca === undefined) return "—";
  if (Math.abs(diferenca) <= LIMITE_RELOGIO_S) return "Certo";
  return `${fmtDuracao(Math.abs(diferenca))} ${diferenca > 0 ? "adiantado" : "atrasado"}`;
}

function Selo({ situacao, lento }: { situacao: SituacaoPabx; lento?: boolean }) {
  const { rotulo, cor } = lento && situacao === "ONLINE" ? { rotulo: "Online, lento", cor: "var(--warn)" } : SITUACAO[situacao];
  return (
    <span style={{ fontSize: 11, fontWeight: 600, padding: "2px 8px", borderRadius: 999, color: cor, border: `1px solid ${cor}`, whiteSpace: "nowrap" }}>
      {rotulo}
    </span>
  );
}

function Desde({ item }: { item: { status?: SituacaoPabx; offline_desde?: string | null; ultimo_online?: string | null } }) {
  if (!item.offline_desde) return <>—</>;
  return (
    <span title={item.ultimo_online ? `Última vez online: ${fmtDate(item.ultimo_online)}` : "Offline desde a primeira leitura"}>
      desde {fmtDate(item.offline_desde, { short: true })} ({fmtDuracao(segundosDesde(item.offline_desde))})
    </span>
  );
}

function idadeTexto(seg: number | null): string {
  if (seg === null) return "";
  const s = Math.max(0, Math.floor(seg));
  if (s < 60) return `há ${s} s`;
  if (s < 3600) return `há ${Math.floor(s / 60)} min`;
  return `há ${Math.floor(s / 3600)} h ${String(Math.floor((s % 3600) / 60)).padStart(2, "0")} min`;
}

function Quadro({ rotulo, valor, detalhe, alerta }: { rotulo: string; valor: ReactNode; detalhe?: string | null; alerta?: boolean }) {
  return (
    <div style={{ padding: "8px 12px", borderRadius: 8, background: "var(--surface-2)", border: `1px solid ${alerta ? "var(--warn)" : "var(--border)"}` }}>
      <div style={{ fontSize: 11, color: "var(--text-muted)" }}>{rotulo}</div>
      <div style={{ fontWeight: 700, color: alerta ? "var(--warn)" : "var(--text-primary)" }}>{valor}</div>
      {detalhe && <div style={{ fontSize: 11, color: "var(--text-muted)" }}>{detalhe}</div>}
    </div>
  );
}

const titulo = { fontWeight: 600, margin: "16px 0 6px" } as const;
const apagado = { fontSize: 13, color: "var(--text-muted)" } as const;

// Telefonia de um PABX Issabel: o que o agente lê na interface web dele (só consultas) e quais ramais/troncos avisam
export default function PabxModal({ machineId, nvrId, nvrName, onAlterado, onClose, buscaInicial }: {
  machineId: string;
  nvrId: string;
  nvrName: string;
  onAlterado: () => void;
  onClose: () => void;
  /** Veio de um ramal/tronco do componente "Seção": a busca já começa nele */
  buscaInicial?: string;
}) {
  const { toast } = useToast();
  const somenteLeitura = useSomenteLeitura("equipamentos");
  const [dados, setDados] = useState<PabxStatusResponse | null>(null);
  const [carregando, setCarregando] = useState(true);
  const [salvando, setSalvando] = useState(false);
  const [erro, setErro] = useState("");
  const [busca, setBusca] = useState(buscaInicial ?? "");
  const [filtro, setFiltro] = useState("");
  const base = `/machines/${machineId}/equipamentos/${nvrId}`;

  const carregar = useCallback(async () => {
    setCarregando(true);
    setErro("");
    try {
      const res = await api.get<PabxStatusResponse>(`${base}/pabx-status`);
      setDados(res.data);
    } catch {
      setErro("Não foi possível carregar a leitura do PABX.");
    } finally {
      setCarregando(false);
    }
  }, [base]);

  useEffect(() => {
    carregar();
    const t = setInterval(carregar, ATUALIZAR_A_CADA_MS);
    return () => clearInterval(t);
  }, [carregar]);

  // "Atualizar" pede ao agente uma leitura nova do PABX agora (como na tela das OLTs)
  const aoConcluir = useCallback((t: ConexaoTeste | null) => {
    carregar();
    if (!t) toast("Não foi possível acompanhar a atualização.", "error");
    else if (t.ok) toast(`PABX lido agora (${t.segundos} s).`, "success");
    else toast(t.mensagem || "A atualização falhou.", "error");
  }, [carregar, toast]);
  const leitura = useTesteConexao(machineId, nvrId, { onConcluido: aoConcluir });
  const podeTestar = usePodeTestar();
  const [agoraMs, setAgoraMs] = useState(() => Date.now());
  useEffect(() => {
    const t = setInterval(() => setAgoraMs(Date.now()), 1000);
    return () => clearInterval(t);
  }, []);

  const semAviso = new Set(dados?.sem_aviso || []);

  const alternarAviso = async (chave: string, nome: string) => {
    const ligar = semAviso.has(chave);
    const lista = ligar ? [...semAviso].filter(x => x !== chave) : [...semAviso, chave];
    setSalvando(true);
    try {
      const res = await api.put<PabxStatusResponse>(`${base}/pabx-avisos`, { sem_aviso: lista });
      setDados(res.data);
      toast(ligar ? `Aviso de ${nome} ligado.` : `Aviso de ${nome} desligado.`, "success");
      onAlterado();
    } catch (e) {
      toast(mensagemApi(e, "Não foi possível salvar o aviso."), "error");
    } finally {
      setSalvando(false);
    }
  };

  const sino = (chave: string, nome: string) => {
    const desligado = semAviso.has(chave);
    return (
      <button className="btn-icon" disabled={salvando} onClick={() => alternarAviso(chave, nome)}
        title={desligado ? `Avisar quando ${nome} cair (desligado)` : `Avisando quando ${nome} cair (clique para desligar)`}
        style={{ color: desligado ? "var(--text-muted)" : "var(--accent)" }}>
        {desligado ? <BellOff size={14} /> : <Bell size={14} />}
      </button>
    );
  };

  const asterisk = dados?.asterisk || {};
  const saude = dados?.saude || {};
  const ramais = dados?.ramais || [];
  const troncos = dados?.troncos || [];
  const registros = dados?.registros || [];
  const filas = dados?.filas || [];
  const comoTronco = new Set(troncos.filter(t => t.ramal).map(t => t.peer));
  const offlinePrimeiro = <T extends PabxLinha>(a: T, b: T) => Number(b.status === "OFFLINE") - Number(a.status === "OFFLINE");
  const doFiltro = FILTROS.find(f => f.id === filtro)?.casa;
  // Tronco desativado na rota não tem situação: some quando há filtro
  const linhas: PabxLinha[] = [...ramais, ...troncos.filter(t => !t.desativado)];
  const casa = (item: PabxLinha, extras: (string | null | undefined)[]) =>
    (!doFiltro || (doFiltro(item) && !("desativado" in item && item.desativado))) && casaBusca(busca, [...extras, item.nome, item.ip, item.status === "OFFLINE" ? "offline" : "online"]);
  const ramaisVisiveis = ramais.filter(r => casa(r, [r.numero, r.aparelho])).sort(offlinePrimeiro);
  const troncosVisiveis = troncos.filter(t => casa(t, [t.peer])).sort(offlinePrimeiro);
  const online = ramais.filter(r => r.status !== "OFFLINE").length;
  const discoCheio = (saude.disco_pct ?? 0) >= LIMITE_DISCO_PCT;
  const relogioErrado = Math.abs(saude.relogio_diferenca_s ?? 0) > LIMITE_RELOGIO_S;
  const comLeitura = !!dados?.atualizado_em;
  const idadeS = dados?.atualizado_em ? (agoraMs - serverUtcMs(dados.atualizado_em)) / 1000 : null;

  return (
    <Modal wide={true} title={`Telefonia — ${nvrName}`} onClose={onClose}>
      <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 12, flexWrap: "wrap" }}>
        {comLeitura && !leitura.emAndamento && (
          <span style={{ fontSize: 12, color: "var(--text-muted)" }}>
            Última leitura: {fmtDate(dados!.atualizado_em, { short: true })} ({idadeTexto(idadeS)}) · {online} de {ramais.length} ramais online
            {leitura.terminado && leitura.teste?.ok && <span style={{ color: "var(--ok)" }}> · lido agora em {leitura.teste.segundos} s</span>}
          </span>
        )}
        {podeTestar && (
          <button className="btn btn-secondary btn-sm" style={{ marginLeft: "auto", display: "flex", alignItems: "center", gap: 6 }}
            onClick={leitura.iniciar} disabled={leitura.emAndamento} title="Pede ao agente da máquina uma leitura nova do PABX agora">
            <RefreshCw size={13} style={leitura.emAndamento ? { animation: "spin 0.9s linear infinite" } : undefined} />
            {leitura.emAndamento ? "Lendo o PABX..." : "Atualizar"}
          </button>
        )}
      </div>
      {leitura.emAndamento && (
        <div style={{ marginBottom: 12 }}>
          <div style={{ display: "flex", justifyContent: "space-between", fontSize: 12, marginBottom: 6, gap: 12 }}>
            <span style={{ color: "var(--text-primary)", fontWeight: 600 }}>
              {leitura.teste?.etapas.find(e => e.estado === "andamento")?.rotulo || "Pedindo ao agente da máquina..."}
            </span>
            <span style={{ fontFamily: "monospace", color: "var(--text-muted)" }}>{fmtCronometro(leitura.segundos)}</span>
          </div>
          <div role="progressbar" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(percentualTeste(leitura.teste))}
            style={{ height: 8, borderRadius: 999, background: "var(--surface-2, rgb(var(--tinta) / 0.06))", border: "1px solid var(--border)", overflow: "hidden" }}>
            <div className="barra-progresso-ativa"
              style={{ width: `${percentualTeste(leitura.teste)}%`, height: "100%", background: "var(--accent)", borderRadius: 999, transition: "width 0.5s ease" }} />
          </div>
        </div>
      )}
      {leitura.terminado && (leitura.erro || (leitura.teste && !leitura.teste.ok)) && (
        <div style={{ marginBottom: 12, padding: "8px 12px", borderRadius: "var(--radius-sm)", fontSize: 12, background: "var(--err-bg)", color: "var(--err)" }}>
          Não foi possível ler agora: {leitura.erro || leitura.teste?.mensagem}
        </div>
      )}

      {erro && <div className="empty-state" style={{ color: "var(--err)" }}>{erro}</div>}
      {dados && !dados.monitorar && (
        <div style={{ color: "var(--warn)", fontSize: 13, marginBottom: 12 }}>
          O monitoramento deste PABX está desligado. Ligue em "Editar" no card do equipamento.
        </div>
      )}
      {dados?.erro && (
        <div style={{ color: "var(--err)", fontSize: 13, marginBottom: 12 }}>
          O agente não conseguiu ler o PABX: {dados.erro}{ramais.length > 0 ? " (os dados abaixo são da última leitura boa)." : ""}
        </div>
      )}
      {asterisk.ativo === false && (
        <div style={{ color: "var(--err)", fontSize: 13, marginBottom: 12 }}>
          O serviço de telefonia (Asterisk) está parado{asterisk.parado_desde ? ` desde ${fmtDate(asterisk.parado_desde, { short: true })}` : ""}.
          Ramais, troncos e filas são os da última leitura com ele no ar.
        </div>
      )}
      {!!dados?.avisos?.length && (
        <div style={{ fontSize: 12, color: "var(--warn)", marginBottom: 10 }}>
          Parte dos dados não pôde ser lida: {dados.avisos.join(" · ")}
        </div>
      )}
      {!erro && !comLeitura && !carregando && (
        <div className="empty-state">
          Ainda sem leitura. O agente consulta o PABX de 30 em 30 segundos (a cada 3 min na 1.1.85); use "Atualizar" para ler agora ou "Testar" no card para conferir o acesso.
        </div>
      )}

      {comLeitura && (
        <>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(min(250px, 45%), 1fr))", gap: 8 }}>
            <Quadro rotulo="Asterisk" valor={asterisk.ativo === false ? "Parado" : asterisk.versao || "No ar"} alerta={asterisk.ativo === false}
              detalhe={asterisk.ligado_s != null ? `ligado há ${fmtDuracao(asterisk.ligado_s)}` : null} />
            <Quadro rotulo="Chamadas agora" valor={asterisk.chamadas ?? "—"}
              detalhe={asterisk.canais != null ? `${asterisk.canais} canais ativos` : null} />
            <Quadro rotulo="Disco" valor={saude.disco_pct != null ? `${numeroBr(saude.disco_pct)}%` : "—"} alerta={discoCheio}
              detalhe={saude.disco_tamanho ? `de ${saude.disco_tamanho}` : null} />
            <Quadro rotulo="Memória" valor={saude.memoria_pct != null ? `${numeroBr(saude.memoria_pct)}%` : "—"}
              detalhe={saude.servidor_ligado_s != null ? `servidor ligado há ${fmtDuracao(saude.servidor_ligado_s)}` : null} />
            <Quadro rotulo="Relógio do PABX" valor={textoRelogio(saude.relogio_diferenca_s)} alerta={relogioErrado}
              detalhe={saude.relogio_hora ? `marcava ${horaDoPabx(saude.relogio_hora)}${saude.relogio_fuso ? ` · ${saude.relogio_fuso}` : ""}` : null} />
            <Quadro rotulo="Último backup guardado no PABX" valor={horaDoPabx(saude.ultimo_backup_no_pabx)}
              detalhe={saude.backups_no_pabx != null ? `${saude.backups_no_pabx} arquivo(s) na tela do Issabel` : null} />
          </div>

          <div style={{ marginTop: 14, display: "flex", gap: 8, flexWrap: "wrap" }}>
            <FiltroSituacao nome="Filtrar pela situação" todas="Todas as situações" valor={filtro} onChange={setFiltro}
              opcoes={FILTROS.map(f => ({ id: f.id, rotulo: f.rotulo, n: linhas.filter(f.casa).length }))} />
            <CampoBusca valor={busca} onChange={setBusca} largura={320} achados={ramaisVisiveis.length + troncosVisiveis.length}
              total={ramais.length + troncos.length} placeholder="Ramal, nome, IP, offline..." />
          </div>

          <div style={titulo}>Troncos (linhas)</div>
          {troncosVisiveis.length === 0 ? (
            <div style={apagado}>{troncos.length ? "Nenhum tronco com essa pesquisa ou filtro." : "Nenhum tronco encontrado no PABX."}</div>
          ) : (
            <div className="table-wrap">
              <table className="tabela-cartoes">
                <thead><tr><th>Tronco</th><th>Status</th><th>IP</th><th>Latência</th><th>Offline</th>{!somenteLeitura && <th>Aviso</th>}</tr></thead>
                <tbody>
                  {troncosVisiveis.map(t => (
                    <tr key={t.peer}>
                      <td>
                        <div style={{ fontWeight: 600 }}>{t.nome}</div>
                        {(t.nome !== t.peer || t.ramal) && (
                          <div style={{ fontSize: 11, color: "var(--text-muted)" }}>{t.ramal ? `usa o ramal ${t.peer}` : t.peer}</div>
                        )}
                      </td>
                      <td>{t.desativado ? <span style={apagado}>Desativado na rota</span> : <Selo situacao={t.status} lento={t.lento} />}</td>
                      <td style={{ fontFamily: "monospace" }}>{t.ip || "—"}</td>
                      <td>{t.latencia_ms != null ? `${t.latencia_ms} ms` : "—"}</td>
                      <td style={{ fontSize: 12 }}><Desde item={t} /></td>
                      {!somenteLeitura && <td>{!t.desativado && sino(`tronco:${t.peer}`, `o tronco ${t.nome}`)}</td>}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          {registros.length > 0 && (
            <>
              <div style={titulo}>Registro no provedor</div>
              {registros.map(r => (
                <div key={r.servidor} style={{ fontSize: 13 }}>
                  <span style={{ fontFamily: "monospace" }}>{r.servidor}</span>
                  <span style={{ color: r.ok ? "var(--ok)" : "var(--err)" }}> · {r.ok ? "registrado" : r.estado}</span>
                </div>
              ))}
            </>
          )}

          <div style={titulo}>Ramais</div>
          {ramaisVisiveis.length === 0 ? (
            <div style={apagado}>{ramais.length ? "Nenhum ramal com essa pesquisa ou filtro." : "Nenhum ramal encontrado no PABX."}</div>
          ) : (
            <div className="table-wrap">
              <table className="tabela-cartoes">
                <thead><tr><th>Ramal</th><th>Status</th><th>IP</th><th>Aparelho</th><th>Latência</th><th>Offline</th>{!somenteLeitura && <th>Aviso</th>}</tr></thead>
                <tbody>
                  {ramaisVisiveis.map(r => (
                    <tr key={r.numero}>
                      <td>
                        <div style={{ fontWeight: 600 }}>{r.numero}</div>
                        {r.nome !== r.numero && <div style={{ fontSize: 11, color: "var(--text-muted)" }}>{r.nome}</div>}
                      </td>
                      <td><Selo situacao={r.status} lento={r.lento} /></td>
                      <td style={{ fontFamily: "monospace" }}>
                        {r.ip || "—"}
                        {r.ip_ultimo && <div style={{ fontSize: 11, color: "var(--text-muted)", fontFamily: "inherit" }}>último IP visto</div>}
                      </td>
                      <td style={{ fontSize: 12 }}>{r.aparelho || "—"}</td>
                      <td>{r.latencia_ms != null ? `${r.latencia_ms} ms` : "—"}</td>
                      <td style={{ fontSize: 12 }}>
                        <Desde item={r} />
                        {r.status === "OFFLINE" && !r.ultimo_online && !comoTronco.has(r.numero) && (
                          <div style={{ fontSize: 11, color: "var(--text-muted)" }}>nunca visto online: não avisa</div>
                        )}
                      </td>
                      {!somenteLeitura && (
                        <td>
                          {comoTronco.has(r.numero)
                            ? <span style={{ fontSize: 11, color: "var(--text-muted)" }}>avisa como tronco</span>
                            : sino(`ramal:${r.numero}`, `o ramal ${r.numero}`)}
                        </td>
                      )}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          {filas.length > 0 && (
            <>
              <div style={titulo}>Filas de atendimento</div>
              <div className="table-wrap">
                <table className="tabela-cartoes">
                  <thead><tr><th>Fila</th><th>Na espera</th><th>Atendidas</th><th>Abandonadas</th><th>Espera média</th><th>Conversa média</th><th>Quem atende</th></tr></thead>
                  <tbody>
                    {filas.map(f => (
                      <tr key={f.numero}>
                        <td style={{ fontWeight: 600 }}>{f.numero}</td>
                        <td>{f.esperando}</td>
                        <td>{f.atendidas}</td>
                        <td>{f.abandonadas}</td>
                        <td>{fmtDuracao(f.tempo_espera_s)}</td>
                        <td>{fmtDuracao(f.tempo_conversa_s)}</td>
                        <td style={{ fontSize: 12 }}>
                          {f.membros?.length
                            ? f.membros.map((m, i) => (
                              <div key={i}>
                                {m.nome}{m.ramal && m.ramal !== m.nome ? ` (${m.ramal})` : ""}
                                <span style={{ color: "var(--text-muted)" }}> · {m.pausado ? "em pausa" : ESTADO_MEMBRO[m.estado || ""] || "—"}</span>
                              </div>
                            ))
                            : "—"}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <span style={{ ...apagado, fontSize: 12, display: "block", marginTop: 4 }}>
                Os contadores das filas são os do Asterisk desde que ele foi ligado.
              </span>
            </>
          )}
        </>
      )}
    </Modal>
  );
}
