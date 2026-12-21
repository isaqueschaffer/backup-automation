import { useAutoAtualizar } from "../../utils/useAutoAtualizar";
import { useCallback, useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { AlertTriangle, Bell, ChevronDown, ChevronRight, Pencil, Plus, Power, PowerOff, Siren, Trash2, Unplug, VideoOff } from "lucide-react";
import {
  apagarNotificacaoPersonalizada,
  atualizarCameraNotificacao,
  atualizarCentralNotificacao,
  atualizarConfigNotificacao,
  atualizarNotificacaoPersonalizada,
  atualizarOltNotificacao,
  criarNotificacaoPersonalizada,
  fetchAlarmesNotificacao,
  fetchCamerasNotificacao,
  fetchConfigNotificacoes,
  fetchNotificacoes,
  fetchNotificacoesPersonalizadas,
  fetchOltsNotificacao,
  fetchTiposDisponiveis,
} from "../../api/client";
import {
  ConfiguracaoNotificacao, EquipamentoAlarmesNotificacao, EquipamentoCamerasNotificacao, EquipamentoOltNotificacao, Notificacao, NotificacaoPersonalizada,
  NotificacaoPersonalizadaPayload, TipoNotificacao,
} from "../../api/types";
import { useToast } from "../../components/Toast";
import { useConfirm } from "../../components/ConfirmDialog";
import { usePodeTestar, useSomenteLeitura, useSuperAdmin } from "../../contexts/AuthContext";
import { fmtDate } from "../../utils/date";
import { COR_NOTIFICACAO, ICONE_NOTIFICACAO, LABEL_NOTIFICACAO, linkNotificacao } from "../../utils/notificacoes";
import { eqCor, eqIcone, eqRotulo } from "../Machines/MachineDetail/components/eqTipos";
import NotificacaoPersonalizadaFormModal from "./NotificacaoPersonalizadaFormModal";
import MinhasNotificacoesCard from "./MinhasNotificacoesCard";

const DESCRICAO_TIPO: Record<TipoNotificacao, string> = {
  LICENCA_UNM2000: "Avisa quando a licença de uma OLT UNM2000 está a 10 dias ou menos do vencimento (ou já venceu). Entra no e-mail diário enquanto não for renovada.",
  BACKUP_FALHOU: "Avisa quando o último backup de uma máquina terminou com erro.",
  AGENTE_OFFLINE: "Avisa quando uma máquina ativa fica mais de 15 minutos sem contato com o servidor.",
  PERSONALIZADA: "",
  CAMERA_OFFLINE: "",
  ALARME: "",
  ANTENA_OFFLINE: "",
  ONU_OFFLINE: "",
  SINAL_OPTICO: "",
  PABX: "Avisa quando um PABX monitorado tem tronco ou registro no provedor fora por mais de 5 minutos, telefonia (Asterisk) parada, disco quase cheio, relógio errado ou fica 10 minutos sem leitura. Os troncos que não interessam são desmarcados na tela \"Telefonia\" do equipamento. Entra no e-mail diário enquanto continuar.",
  PABX_RAMAL: "Avisa quando um ramal do PABX fica offline por mais de 10 minutos; entra no e-mail diário. Ramal que nunca foi visto online desde o início do monitoramento só passa a avisar depois de entrar uma vez. Os ramais que não interessam são desmarcados na tela \"Telefonia\" do equipamento.",
  DISCO_SERVIDOR: "Avisa quando o SMART de um disco físico de um servidor com o agente indica problema (falha prevista, disco não íntegro ou com aviso, temperatura alta, erros não corrigidos ou SSD gasto) ou quando o Windows registra nas últimas 24 h bloco defeituoso, erro de controladora ou corrupção do sistema de arquivos. Entra no e-mail diário enquanto continuar.",
};

const TIPOS_AUTOMATICOS: TipoNotificacao[] = ["LICENCA_UNM2000", "BACKUP_FALHOU", "AGENTE_OFFLINE", "DISCO_SERVIDOR", "PABX", "PABX_RAMAL"];

// Agrupa por máquina mantendo a ordem que o servidor já devolve (máquina, depois equipamento)
function agruparPorMaquina<T extends { machine_id: string; machine_nome: string }>(itens: T[]) {
  const grupos: { machine_id: string; machine_nome: string; equipamentos: T[] }[] = [];
  const porId = new Map<string, typeof grupos[number]>();
  for (const eq of itens) {
    let grupo = porId.get(eq.machine_id);
    if (!grupo) {
      grupo = { machine_id: eq.machine_id, machine_nome: eq.machine_nome, equipamentos: [] };
      porId.set(eq.machine_id, grupo);
      grupos.push(grupo);
    }
    grupo.equipamentos.push(eq);
  }
  return grupos;
}

const ESTILO_SELO = { fontSize: 11, fontWeight: 600, padding: "1px 7px", borderRadius: 999, whiteSpace: "nowrap" } as const;
const SELO_NEUTRO = { ...ESTILO_SELO, background: "rgb(var(--tinta) / 0.06)", color: "var(--text-muted)" };
const SELO_ERRO = { ...ESTILO_SELO, background: "var(--err-bg, rgba(239,68,68,0.12))", color: "var(--err)" };

function resumoFrequencia(p: NotificacaoPersonalizada): string {
  if (p.modo === "RECORRENTE") return `A cada ${p.intervalo_dias} dia(s)`;
  // data_alvo é só a data (sem hora): formata direto da string "YYYY-MM-DD", sem passar por Date (evita o
  // fuso local empurrar para o dia anterior)
  const [ano, mes, dia] = (p.data_alvo || "").split("-");
  const data = ano ? `${dia}/${mes}/${ano}` : "?";
  return `${p.dias_antes} dia(s) antes de ${data}`;
}

export default function NotificacoesPage() {
  const { toast } = useToast();
  const confirmar = useConfirm();
  const somenteLeitura = useSomenteLeitura("notificacoes");
  // As próprias preferências de e-mail: ADMIN e VISUALIZADOR (o admin da plataforma não tem conta e não recebe)
  const podeTestar = usePodeTestar();
  const superAdmin = useSuperAdmin();
  const podeEscolherEmails = podeTestar && !superAdmin;

  const [abertas, setAbertas] = useState<Notificacao[]>([]);
  const navigate = useNavigate();
  const [config, setConfig] = useState<ConfiguracaoNotificacao[]>([]);
  const [personalizadas, setPersonalizadas] = useState<NotificacaoPersonalizada[]>([]);
  const [cameras, setCameras] = useState<EquipamentoCamerasNotificacao[]>([]);
  const [alarmes, setAlarmes] = useState<EquipamentoAlarmesNotificacao[]>([]);
  const [olts, setOlts] = useState<EquipamentoOltNotificacao[]>([]);
  // Tipos dos equipamentos cadastrados na conta (o super admin recebe todos); null = ainda não chegou (mostra tudo)
  const [disponiveis, setDisponiveis] = useState<TipoNotificacao[] | null>(null);
  // chaves "camera:<máquina>" e "alarme:<máquina>": cada card abre e fecha as suas máquinas
  const [maquinasAbertas, setMaquinasAbertas] = useState<Set<string>>(new Set());
  const [loading, setLoading] = useState(true);
  // A lista de câmeras é a parte mais pesada: chega à parte e não segura o resto da tela
  const [carregandoCameras, setCarregandoCameras] = useState(true);
  const [salvando, setSalvando] = useState<TipoNotificacao | string | null>(null);
  const [formAberto, setFormAberto] = useState<"nova" | NotificacaoPersonalizada | null>(null);

  // silencioso: atualização automática, sem spinner nem toast de erro
  const carregar = useCallback((silencioso = false) => {
    if (!silencioso) setLoading(true);
    Promise.all([
      fetchNotificacoes(true), fetchConfigNotificacoes(), fetchNotificacoesPersonalizadas(),
      fetchAlarmesNotificacao(), fetchOltsNotificacao(), fetchTiposDisponiveis(),
    ])
      .then(([n, c, p, alm, olt, td]) => {
        setAbertas(n); setConfig(c); setPersonalizadas(p); setAlarmes(alm); setOlts(olt); setDisponiveis(td.tipos);
      })
      .catch(() => { if (!silencioso) toast("Erro ao carregar notificações.", "error"); })
      .finally(() => setLoading(false));
    fetchCamerasNotificacao()
      .then(setCameras)
      .catch(() => { if (!silencioso) toast("Erro ao carregar as câmeras.", "error"); })
      .finally(() => setCarregandoCameras(false));
  }, [toast]);

  useEffect(() => { carregar(); }, [carregar]);
  // Não atualiza enquanto salva uma alteração ou com o formulário aberto (não desfaz o que a pessoa está fazendo)
  useAutoAtualizar(() => { carregar(true); }, 30000, salvando === null && formAberto === null);

  const mostra = useCallback((tipo: TipoNotificacao) => disponiveis === null || disponiveis.includes(tipo), [disponiveis]);

  const cameraPorMaquina = useMemo(() => agruparPorMaquina(cameras), [cameras]);
  const alarmePorMaquina = useMemo(() => agruparPorMaquina(alarmes), [alarmes]);
  const oltPorMaquina = useMemo(() => agruparPorMaquina(olts), [olts]);

  const alternarTipo = async (tipo: TipoNotificacao, ativoAtual: boolean) => {
    setSalvando(tipo);
    try {
      await atualizarConfigNotificacao(tipo, !ativoAtual);
      toast(!ativoAtual ? "Notificação ativada." : "Notificação desativada.", "success");
      carregar();
    } catch {
      toast("Não foi possível alterar essa notificação.", "error");
    } finally {
      setSalvando(null);
    }
  };

  const alternarPersonalizada = async (p: NotificacaoPersonalizada) => {
    setSalvando(p.id);
    try {
      await atualizarNotificacaoPersonalizada(p.id, { ...p, ativo: !p.ativo });
      toast(!p.ativo ? "Notificação ativada." : "Notificação desativada.", "success");
      carregar();
    } catch {
      toast("Não foi possível alterar essa notificação.", "error");
    } finally {
      setSalvando(null);
    }
  };

  const alternarMaquinaAberta = (chave: string) => setMaquinasAbertas(prev => {
    const prox = new Set(prev);
    if (prox.has(chave)) prox.delete(chave); else prox.add(chave);
    return prox;
  });

  const alternarCentral = async (nvrId: string, centralId: string, ativoAtual: boolean) => {
    const chave = `${nvrId}:${centralId}`;
    setSalvando(chave);
    try {
      await atualizarCentralNotificacao(nvrId, centralId, !ativoAtual);
      toast(!ativoAtual ? "Notificação ativada." : "Notificação desativada.", "success");
      carregar();
    } catch {
      toast("Não foi possível alterar essa notificação.", "error");
    } finally {
      setSalvando(null);
    }
  };

  const alternarOlt = async (nvrId: string, campo: "onu_offline" | "sinal_critico", ativoAtual: boolean) => {
    setSalvando(`${nvrId}:${campo}`);
    try {
      await atualizarOltNotificacao(nvrId, { [campo]: !ativoAtual });
      toast(!ativoAtual ? "Notificação ativada." : "Notificação desativada.", "success");
      carregar();
    } catch {
      toast("Não foi possível alterar essa notificação.", "error");
    } finally {
      setSalvando(null);
    }
  };

  const alternarCamera = async (cameraId: string, ativoAtual: boolean) => {
    setSalvando(cameraId);
    try {
      await atualizarCameraNotificacao(cameraId, !ativoAtual);
      toast(!ativoAtual ? "Notificação ativada." : "Notificação desativada.", "success");
      carregar();
    } catch {
      toast("Não foi possível alterar essa notificação.", "error");
    } finally {
      setSalvando(null);
    }
  };

  // Ativa ou desativa de uma vez todos os itens de uma máquina dentro de uma categoria (só chama o servidor para
  // os que mudam). Se todos já estão ativos, o botão desativa; caso contrário, ativa todos.
  const alternarTodos = async (chave: string, alvo: boolean, tarefas: (() => Promise<unknown>)[]) => {
    setSalvando(chave);
    try {
      await Promise.all(tarefas.map((t) => t()));
      toast(alvo ? "Notificações ativadas." : "Notificações desativadas.", "success");
    } catch {
      toast("Não foi possível alterar todas as notificações.", "error");
    } finally {
      setSalvando(null);
      carregar();
    }
  };

  const botaoTodos = (chave: string, itens: { ativo: boolean; aplicar: (alvo: boolean) => Promise<unknown> }[]) => {
    if (somenteLeitura || itens.length === 0) return null;
    const alvo = !itens.every((i) => i.ativo);
    return (
      <button
        type="button"
        className={`btn btn-sm ${alvo ? "btn-primary" : "btn-secondary"}`}
        disabled={salvando === chave}
        title={alvo ? "Ativar todas desta máquina" : "Desativar todas desta máquina"}
        onClick={() => alternarTodos(chave, alvo, itens.filter((i) => i.ativo !== alvo).map((i) => () => i.aplicar(alvo)))}
        style={{ flexShrink: 0, display: "flex", alignItems: "center", gap: 6 }}
      >
        {alvo ? <Power size={13} /> : <PowerOff size={13} />}
        {alvo ? "Ativar todas" : "Desativar todas"}
      </button>
    );
  };

  const apagarPersonalizada = async (p: NotificacaoPersonalizada) => {
    if (!(await confirmar({
      title: "Apagar notificação",
      message: `Apagar a notificação "${p.titulo}"?`,
      confirmLabel: "Apagar",
      variant: "danger",
    }))) return;
    try {
      await apagarNotificacaoPersonalizada(p.id);
      toast("Notificação apagada.", "success");
      carregar();
    } catch {
      toast("Não foi possível apagar essa notificação.", "error");
    }
  };

  const salvarPersonalizada = async (payload: NotificacaoPersonalizadaPayload) => {
    if (formAberto && formAberto !== "nova") {
      await atualizarNotificacaoPersonalizada(formAberto.id, payload);
      toast("Notificação atualizada.", "success");
    } else {
      await criarNotificacaoPersonalizada(payload);
      toast("Notificação criada.", "success");
    }
    setFormAberto(null);
    carregar();
  };

  if (loading) return <div className="loading-state"><div className="spinner" /></div>;

  return (
    <>
      <div className="page-header">
        <div>
          <h1 className="page-title">Notificações</h1>
          <p className="page-subtitle">Alertas em aberto e preferências de aviso</p>
        </div>
      </div>

      <div style={{ display: "grid", gap: 20, maxWidth: 820 }}>
        <div className="card">
          <div className="section-title"><Bell size={15} />Alertas em aberto ({abertas.length})</div>
          {abertas.length === 0 ? (
            <p className="text-sm text-muted">Nenhum alerta no momento.</p>
          ) : (
            <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
              {abertas.map((n) => {
                const Icone = ICONE_NOTIFICACAO[n.tipo];
                const cor = COR_NOTIFICACAO[n.tipo];
                const destino = linkNotificacao(n);
                const estilo = {
                  display: "flex", gap: 10, alignItems: "flex-start", padding: "10px 12px", width: "100%", textAlign: "left",
                  border: "1px solid var(--border)", borderLeft: `3px solid ${cor}`, borderRadius: "var(--radius-sm)",
                  background: "transparent", color: "inherit", font: "inherit",
                } as const;
                const conteudo = (
                  <>
                    <Icone size={18} color={cor} style={{ flexShrink: 0, marginTop: 2 }} />
                    <div style={{ flex: 1 }}>
                      <div style={{ fontWeight: 600 }}>{n.titulo}</div>
                      <div style={{ fontSize: 13, color: "var(--text-secondary)" }}>{n.mensagem}</div>
                    </div>
                    <div style={{ fontSize: 12, color: "var(--text-muted)", whiteSpace: "nowrap" }}>
                      {fmtDate(n.criado_em, { short: true })}
                    </div>
                  </>
                );
                // Com máquina: o clique leva ao equipamento do alerta (cartão destacado e janela do alerta aberta)
                return destino ? (
                  <button key={n.id} type="button" className="notif-clicavel" style={estilo} title="Ir para o equipamento"
                    onClick={() => navigate(destino)}>
                    {conteudo}
                  </button>
                ) : (
                  <div key={n.id} style={estilo}>{conteudo}</div>
                );
              })}
            </div>
          )}
        </div>

        {podeEscolherEmails && <MinhasNotificacoesCard disponiveis={disponiveis} />}

        <div className="card">
          <div className="section-title"><Bell size={15} />Preferências de notificação</div>
          {!config.some((c) => TIPOS_AUTOMATICOS.includes(c.tipo) && mostra(c.tipo)) && (
            <p className="text-sm text-muted">Nenhuma máquina cadastrada ainda: as notificações aparecem aqui conforme os equipamentos da conta.</p>
          )}
          <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
            {config.filter((c) => TIPOS_AUTOMATICOS.includes(c.tipo) && mostra(c.tipo)).map(({ tipo, ativo }) => {
              const Icone = ICONE_NOTIFICACAO[tipo];
              const cor = COR_NOTIFICACAO[tipo];
              return (
                <div
                  key={tipo}
                  style={{
                    display: "flex", gap: 12, alignItems: "center", padding: "10px 4px",
                    borderBottom: "1px solid var(--border)",
                  }}
                >
                  <Icone size={16} color={cor} style={{ flexShrink: 0, opacity: ativo ? 1 : 0.4 }} />
                  <div style={{ flex: 1 }}>
                    <div style={{ fontWeight: 600 }}>{LABEL_NOTIFICACAO[tipo]}</div>
                    <div style={{ fontSize: 12.5, color: "var(--text-muted)" }}>{DESCRICAO_TIPO[tipo]}</div>
                  </div>
                  {!somenteLeitura && (
                    <button
                      type="button"
                      className={`btn btn-sm ${ativo ? "btn-secondary" : "btn-primary"}`}
                      disabled={salvando === tipo}
                      onClick={() => alternarTipo(tipo, ativo)}
                      style={{ flexShrink: 0, display: "flex", alignItems: "center", gap: 6 }}
                    >
                      {ativo ? <Power size={13} /> : <PowerOff size={13} />}
                      {ativo ? "Ativada" : "Desativada"}
                    </button>
                  )}
                </div>
              );
            })}
          </div>
        </div>

        {mostra("CAMERA_OFFLINE") && (
          <div className="card">
            <div className="section-title"><VideoOff size={15} color={COR_NOTIFICACAO.CAMERA_OFFLINE} />Câmeras offline</div>
            <p className="text-sm text-muted" style={{ marginBottom: 10 }}>
              Escolha quais câmeras devem avisar quando ficarem offline por mais de 15 minutos. Câmeras novas começam desativadas.
            </p>
            {carregandoCameras && cameraPorMaquina.length === 0 ? (
              <div className="text-sm text-muted" style={{ display: "flex", alignItems: "center", gap: 8 }}>
                <span className="spinner spinner-sm" /> Carregando as câmeras...
              </div>
            ) : cameraPorMaquina.length === 0 ? (
              <p className="text-sm text-muted">Nenhum equipamento com câmeras cadastradas.</p>
            ) : (
              <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
                {cameraPorMaquina.map((maquina) => {
                  const chave = `camera:${maquina.machine_id}`;
                  const aberta = maquinasAbertas.has(chave);
                  const totalCameras = maquina.equipamentos.reduce((soma, eq) => soma + eq.cameras.length, 0);
                  const totalOffline = maquina.equipamentos.reduce(
                    (soma, eq) => soma + eq.cameras.filter((c) => c.status_comunicacao === "OFFLINE").length, 0);
                  return (
                  <div key={maquina.machine_id}>
                    <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap", borderBottom: aberta ? "none" : "1px solid var(--border)" }}>
                    <button
                      type="button"
                      onClick={() => alternarMaquinaAberta(chave)}
                      aria-expanded={aberta}
                      style={{
                        display: "flex", alignItems: "center", gap: 8, flex: "1 1 220px", minWidth: 0, flexWrap: "wrap", textAlign: "left",
                        background: "none", border: "none", padding: "8px 4px", cursor: "pointer",
                      }}
                    >
                      {aberta ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
                      <span style={{ fontWeight: 600, fontSize: 13, color: "var(--text-primary)" }}>{maquina.machine_nome}</span>
                      <span style={SELO_NEUTRO}>{totalCameras} câmera(s)</span>
                      {totalOffline > 0 && <span style={SELO_ERRO}>{totalOffline} offline</span>}
                    </button>
                    {botaoTodos(`todas:camera:${maquina.machine_id}`, maquina.equipamentos.flatMap((eq) => eq.cameras.map((c) => ({
                      ativo: c.notificar_offline, aplicar: (alvo: boolean) => atualizarCameraNotificacao(c.id, alvo),
                    }))))}
                    </div>
                    {aberta && (
                    <div style={{ display: "flex", flexDirection: "column", gap: 14, paddingLeft: 20, marginTop: 10, marginBottom: 10, borderLeft: "2px solid var(--border)" }}>
                      {maquina.equipamentos.map((eq) => (
                        <div key={eq.nvr_id}>
                          <div style={{ display: "flex", alignItems: "center", gap: 6, marginBottom: 4, color: eqCor(eq.nvr_tipo) }}>
                            {eqIcone(eq.nvr_tipo, 14)}
                            <span style={{ fontWeight: 600, fontSize: 12.5, color: "var(--text-primary)" }}>{eq.nvr_nome}</span>
                            <span style={{ fontSize: 11, color: "var(--text-muted)" }}>({eqRotulo(eq.nvr_tipo)})</span>
                          </div>
                          <div style={{ display: "flex", flexDirection: "column" }}>
                            {eq.cameras.map((cam) => (
                              <div
                                key={cam.id}
                                style={{ display: "flex", gap: 12, alignItems: "center", padding: "8px 4px", borderBottom: "1px solid var(--border)" }}
                              >
                                <span style={{
                                  width: 8, height: 8, borderRadius: "50%", flexShrink: 0,
                                  background: cam.status_comunicacao === "OFFLINE" ? "var(--err)" : "var(--ok)",
                                }} />
                                <div style={{ flex: 1 }}>
                                  <div style={{ fontWeight: 500, fontSize: 13 }}>{cam.nome}</div>
                                  {cam.status_comunicacao === "OFFLINE" && (
                                    <div style={{ fontSize: 12, color: "var(--err)" }}>Offline agora</div>
                                  )}
                                </div>
                                {!somenteLeitura && (
                                  <button
                                    type="button"
                                    className={`btn btn-sm ${cam.notificar_offline ? "btn-secondary" : "btn-primary"}`}
                                    disabled={salvando === cam.id}
                                    onClick={() => alternarCamera(cam.id, cam.notificar_offline)}
                                    style={{ flexShrink: 0, display: "flex", alignItems: "center", gap: 6 }}
                                  >
                                    {cam.notificar_offline ? <Power size={13} /> : <PowerOff size={13} />}
                                    {cam.notificar_offline ? "Ativada" : "Desativada"}
                                  </button>
                                )}
                              </div>
                            ))}
                          </div>
                        </div>
                      ))}
                    </div>
                    )}
                  </div>
                  );
                })}
              </div>
            )}
          </div>
        )}

        {(mostra("ONU_OFFLINE") || mostra("SINAL_OPTICO")) && (
          <div className="card">
            <div className="section-title"><Unplug size={15} color={COR_NOTIFICACAO.ONU_OFFLINE} />OLTs</div>
            <p className="text-sm text-muted" style={{ marginBottom: 10 }}>
              Escolha, em cada OLT, se quer aviso de ONU offline (sem energia, fibra desconectada ou offline) e/ou de sinal óptico
              crítico (-27 dBm ou pior). Uma ONU entra no aviso depois de 10 minutos no problema; vem um alerta por OLT, com a lista
              das ONUs, e o alerta entra no e-mail diário quando abre e quando entram ONUs novas. O agente lê as ONUs de 30 s em 30 s (5 min nos agentes até 1.1.81). OLTs
              novas começam com os dois avisos desativados.
            </p>
            {oltPorMaquina.length === 0 ? (
              <p className="text-sm text-muted">Nenhuma OLT cadastrada.</p>
            ) : (
              <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
                {oltPorMaquina.map((maquina) => {
                  const chave = `olt:${maquina.machine_id}`;
                  const aberta = maquinasAbertas.has(chave);
                  const totalOffline = maquina.equipamentos.reduce((s, eq) => s + eq.onus_offline + eq.onus_sem_energia + eq.onus_fibra, 0);
                  const totalSinal = maquina.equipamentos.reduce((s, eq) => s + eq.onus_sinal_critico, 0);
                  return (
                  <div key={maquina.machine_id}>
                    <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap", borderBottom: aberta ? "none" : "1px solid var(--border)" }}>
                    <button
                      type="button"
                      onClick={() => alternarMaquinaAberta(chave)}
                      aria-expanded={aberta}
                      style={{
                        display: "flex", alignItems: "center", gap: 8, flex: "1 1 220px", minWidth: 0, flexWrap: "wrap", textAlign: "left",
                        background: "none", border: "none", padding: "8px 4px", cursor: "pointer",
                      }}
                    >
                      {aberta ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
                      <span style={{ fontWeight: 600, fontSize: 13, color: "var(--text-primary)" }}>{maquina.machine_nome}</span>
                      <span style={SELO_NEUTRO}>{maquina.equipamentos.length} OLT(s)</span>
                      {totalOffline > 0 && <span style={SELO_ERRO}>{totalOffline} ONU(s) offline</span>}
                      {totalSinal > 0 && <span style={SELO_ERRO}>{totalSinal} com sinal crítico</span>}
                    </button>
                    {botaoTodos(`todas:olt:${maquina.machine_id}`, maquina.equipamentos.map((eq) => ({
                      ativo: eq.onu_offline && eq.sinal_critico,
                      aplicar: (alvo: boolean) => atualizarOltNotificacao(eq.nvr_id, { onu_offline: alvo, sinal_critico: alvo }),
                    })))}
                    </div>
                    {aberta && (
                    <div style={{ display: "flex", flexDirection: "column", gap: 14, paddingLeft: 20, marginTop: 10, marginBottom: 10, borderLeft: "2px solid var(--border)" }}>
                      {maquina.equipamentos.map((eq) => {
                        const offline = eq.onus_offline + eq.onus_sem_energia + eq.onus_fibra;
                        const opcoes: { campo: "onu_offline" | "sinal_critico"; rotulo: string; detalhe: string; problema: boolean }[] = [
                          {
                            campo: "onu_offline", rotulo: "ONU offline",
                            detalhe: offline > 0
                              ? `Agora: ${eq.onus_sem_energia} sem energia, ${eq.onus_fibra} fibra desconectada, ${eq.onus_offline} offline`
                              : "Sem energia, fibra desconectada ou offline",
                            problema: offline > 0,
                          },
                          {
                            campo: "sinal_critico", rotulo: "Sinal óptico crítico",
                            detalhe: eq.onus_sinal_critico > 0 ? `Agora: ${eq.onus_sinal_critico} ONU(s) com -27 dBm ou pior` : "-27 dBm ou pior, em ONU online",
                            problema: eq.onus_sinal_critico > 0,
                          },
                        ];
                        return (
                        <div key={eq.nvr_id}>
                          <div style={{ display: "flex", alignItems: "center", gap: 6, marginBottom: 4, color: eqCor("OLT"), flexWrap: "wrap" }}>
                            {eqIcone("OLT", 14)}
                            <span style={{ fontWeight: 600, fontSize: 12.5, color: "var(--text-primary)" }}>{eq.nvr_nome}</span>
                            <span style={{ fontSize: 11, color: "var(--text-muted)" }}>
                              ({eq.fabricante || "OLT"}{eq.atualizado_em ? ` · ${eq.total_onus} ONU(s) · coletado em ${fmtDate(eq.atualizado_em, { short: true })}` : ""})
                            </span>
                          </div>
                          {eq.erro && (
                            <div style={{ fontSize: 12, color: "var(--err)", padding: "4px 4px 8px" }}>Sem resposta da OLT: {eq.erro}</div>
                          )}
                          {!eq.atualizado_em && (
                            <div style={{ fontSize: 12, color: "var(--text-muted)", padding: "4px 4px 8px" }}>
                              Ainda sem leitura das ONUs. O agente envia o status de 30 s em 30 s (OLT com monitoramento configurado).
                            </div>
                          )}
                          <div style={{ display: "flex", flexDirection: "column" }}>
                            {opcoes.map((op) => {
                              const ativo = eq[op.campo];
                              const chaveOpcao = `${eq.nvr_id}:${op.campo}`;
                              return (
                              <div key={op.campo}
                                style={{ display: "flex", gap: 12, alignItems: "center", padding: "8px 4px", borderBottom: "1px solid var(--border)" }}>
                                <span style={{ width: 8, height: 8, borderRadius: "50%", flexShrink: 0, background: op.problema ? "var(--err)" : "var(--ok)" }} />
                                <div style={{ flex: 1 }}>
                                  <div style={{ fontWeight: 500, fontSize: 13 }}>{op.rotulo}</div>
                                  <div style={{ fontSize: 12, color: op.problema ? "var(--err)" : "var(--text-muted)" }}>{op.detalhe}</div>
                                </div>
                                {!somenteLeitura && (
                                  <button
                                    type="button"
                                    className={`btn btn-sm ${ativo ? "btn-secondary" : "btn-primary"}`}
                                    disabled={salvando === chaveOpcao}
                                    onClick={() => alternarOlt(eq.nvr_id, op.campo, ativo)}
                                    style={{ flexShrink: 0, display: "flex", alignItems: "center", gap: 6 }}
                                  >
                                    {ativo ? <Power size={13} /> : <PowerOff size={13} />}
                                    {ativo ? "Ativada" : "Desativada"}
                                  </button>
                                )}
                              </div>
                              );
                            })}
                          </div>
                        </div>
                        );
                      })}
                    </div>
                    )}
                  </div>
                  );
                })}
              </div>
            )}
          </div>
        )}

        {mostra("ALARME") && (
          <div className="card">
            <div className="section-title"><Siren size={15} color={COR_NOTIFICACAO.ALARME} />Alarmes</div>
            <p className="text-sm text-muted" style={{ marginBottom: 10 }}>
              Escolha quais centrais de alarme (cadastradas nos equipamentos Defense) devem avisar quando disparar, desconectar,
              tiver partição desarmada ou o painel de alarmes não responder. O agente consulta a cada 5 minutos. Centrais novas
              começam desativadas.
            </p>
            {alarmePorMaquina.length === 0 ? (
              <p className="text-sm text-muted">Nenhum equipamento Defense cadastrado.</p>
            ) : (
              <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
                {alarmePorMaquina.map((maquina) => {
                  const chave = `alarme:${maquina.machine_id}`;
                  const aberta = maquinasAbertas.has(chave);
                  const centrais = maquina.equipamentos.flatMap((eq) => eq.centrais);
                  const totalDisparadas = centrais.filter((c) => c.disparada).length;
                  const totalComProblema = centrais.filter((c) => !c.conectada).length
                    + maquina.equipamentos.filter((eq) => eq.erro).length;
                  return (
                  <div key={maquina.machine_id}>
                    <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap", borderBottom: aberta ? "none" : "1px solid var(--border)" }}>
                    <button
                      type="button"
                      onClick={() => alternarMaquinaAberta(chave)}
                      aria-expanded={aberta}
                      style={{
                        display: "flex", alignItems: "center", gap: 8, flex: "1 1 220px", minWidth: 0, flexWrap: "wrap", textAlign: "left",
                        background: "none", border: "none", padding: "8px 4px", cursor: "pointer",
                      }}
                    >
                      {aberta ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
                      <span style={{ fontWeight: 600, fontSize: 13, color: "var(--text-primary)" }}>{maquina.machine_nome}</span>
                      <span style={SELO_NEUTRO}>{centrais.length} central(is)</span>
                      {totalDisparadas > 0 && <span style={SELO_ERRO}>{totalDisparadas} em disparo</span>}
                      {totalComProblema > 0 && <span style={SELO_ERRO}>{totalComProblema} sem comunicação</span>}
                    </button>
                    {botaoTodos(`todas:alarme:${maquina.machine_id}`, maquina.equipamentos.flatMap((eq) => eq.centrais.map((c) => ({
                      ativo: c.notificar, aplicar: (alvo: boolean) => atualizarCentralNotificacao(eq.nvr_id, c.central_id, alvo),
                    }))))}
                    </div>
                    {aberta && (
                    <div style={{ display: "flex", flexDirection: "column", gap: 14, paddingLeft: 20, marginTop: 10, marginBottom: 10, borderLeft: "2px solid var(--border)" }}>
                      {maquina.equipamentos.map((eq) => (
                        <div key={eq.nvr_id}>
                          <div style={{ display: "flex", alignItems: "center", gap: 6, marginBottom: 4, color: eqCor("DEFENSE") }}>
                            {eqIcone("DEFENSE", 14)}
                            <span style={{ fontWeight: 600, fontSize: 12.5, color: "var(--text-primary)" }}>{eq.nvr_nome}</span>
                            {eq.atualizado_em && (
                              <span style={{ fontSize: 11, color: "var(--text-muted)" }}>· coletado em {fmtDate(eq.atualizado_em, { short: true })}</span>
                            )}
                          </div>
                          {eq.erro && (
                            <div style={{ fontSize: 12, color: "var(--err)", padding: "4px 4px 8px" }}>
                              Sem resposta do painel de alarmes: {eq.erro}
                            </div>
                          )}
                          {!eq.atualizado_em ? (
                            <div style={{ fontSize: 12, color: "var(--text-muted)", padding: "4px 4px 8px" }}>
                              Ainda sem dados. O agente envia o status a cada 5 minutos.
                            </div>
                          ) : eq.centrais.length === 0 && !eq.erro ? (
                            <div style={{ fontSize: 12, color: "var(--text-muted)", padding: "4px 4px 8px" }}>
                              Nenhuma central de alarme encontrada neste equipamento.
                            </div>
                          ) : (
                          <div style={{ display: "flex", flexDirection: "column" }}>
                            {eq.centrais.map((central) => {
                              const chaveCentral = `${eq.nvr_id}:${central.central_id}`;
                              const problema = central.disparada || !central.conectada;
                              return (
                              <div
                                key={central.central_id}
                                style={{ display: "flex", gap: 12, alignItems: "center", padding: "8px 4px", borderBottom: "1px solid var(--border)" }}
                              >
                                <span style={{
                                  width: 8, height: 8, borderRadius: "50%", flexShrink: 0,
                                  background: problema ? "var(--err)" : "var(--ok)",
                                }} />
                                <div style={{ flex: 1 }}>
                                  <div style={{ fontWeight: 500, fontSize: 13 }}>{central.nome}</div>
                                  <div style={{ fontSize: 12, color: problema ? "var(--err)" : "var(--text-muted)" }}>
                                    {central.disparada ? "Em disparo · " : ""}
                                    {central.conectada ? "Conectada" : "Desconectada"}
                                    {" · "}
                                    {central.particoes_desarmadas} de {central.particoes_total} partição(ões) desarmada(s)
                                  </div>
                                </div>
                                {!somenteLeitura && (
                                  <button
                                    type="button"
                                    className={`btn btn-sm ${central.notificar ? "btn-secondary" : "btn-primary"}`}
                                    disabled={salvando === chaveCentral}
                                    onClick={() => alternarCentral(eq.nvr_id, central.central_id, central.notificar)}
                                    style={{ flexShrink: 0, display: "flex", alignItems: "center", gap: 6 }}
                                  >
                                    {central.notificar ? <Power size={13} /> : <PowerOff size={13} />}
                                    {central.notificar ? "Ativada" : "Desativada"}
                                  </button>
                                )}
                              </div>
                              );
                            })}
                          </div>
                          )}
                        </div>
                      ))}
                    </div>
                    )}
                  </div>
                  );
                })}
              </div>
            )}
          </div>
        )}

        <div className="card">
          <div className="section-title" style={{ justifyContent: "space-between", display: "flex" }}>
            <span style={{ display: "flex", alignItems: "center", gap: 8 }}>
              <AlertTriangle size={15} color={COR_NOTIFICACAO.PERSONALIZADA} />Notificações personalizadas
            </span>
            {!somenteLeitura && (
              <button type="button" className="btn btn-primary btn-sm" onClick={() => setFormAberto("nova")}
                style={{ display: "flex", alignItems: "center", gap: 6 }}>
                <Plus size={14} /> Nova
              </button>
            )}
          </div>

          {personalizadas.length === 0 ? (
            <p className="text-sm text-muted">Nenhuma notificação personalizada criada.</p>
          ) : (
            <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
              {personalizadas.map((p) => (
                <div
                  key={p.id}
                  style={{
                    display: "flex", gap: 12, alignItems: "center", padding: "10px 4px",
                    borderBottom: "1px solid var(--border)", opacity: p.ativo ? 1 : 0.55,
                  }}
                >
                  <div style={{ flex: 1 }}>
                    <div style={{ fontWeight: 600 }}>{p.titulo}</div>
                    <div style={{ fontSize: 12.5, color: "var(--text-muted)" }}>
                      {resumoFrequencia(p)} · {p.enviar_email ? "e-mail" : ""}{p.enviar_email && p.mostrar_popup ? " + " : ""}{p.mostrar_popup ? "pop-up" : ""}
                      {!p.enviar_email && !p.mostrar_popup && "só na lista"}
                    </div>
                  </div>
                  {!somenteLeitura && (
                    <div style={{ display: "flex", gap: 6, flexShrink: 0 }}>
                      <button type="button" className="btn btn-secondary btn-sm" title="Editar" onClick={() => setFormAberto(p)}>
                        <Pencil size={13} />
                      </button>
                      <button
                        type="button" className="btn btn-secondary btn-sm" title={p.ativo ? "Desativar" : "Ativar"}
                        disabled={salvando === p.id} onClick={() => alternarPersonalizada(p)}
                      >
                        {p.ativo ? <Power size={13} /> : <PowerOff size={13} />}
                      </button>
                      <button type="button" className="btn btn-secondary btn-sm" title="Apagar" onClick={() => apagarPersonalizada(p)}>
                        <Trash2 size={13} />
                      </button>
                    </div>
                  )}
                </div>
              ))}
            </div>
          )}
        </div>
      </div>

      {formAberto && (
        <NotificacaoPersonalizadaFormModal
          inicial={formAberto === "nova" ? null : formAberto}
          onSalvar={salvarPersonalizada}
          onClose={() => setFormAberto(null)}
        />
      )}
    </>
  );
}
