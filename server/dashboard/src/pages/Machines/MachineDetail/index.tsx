import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useParams, useNavigate, useSearchParams } from "react-router-dom";
import {
  fetchCustomer, fetchMachine, fetchMachineLogs, fetchEquipamentos, createEquipamento, updateEquipamento,
  deleteEquipamento, updateMachine, rotateMachineKey, fetchBackups, restartMachineAgent, triggerMachineBackup,
  triggerEquipamentoBackup, marcarDiscoVazio, reiniciarUnm2000,
} from "../../../api/client";
import { AgentLog, Backup, Machine, EqForm, NVR, NVRTelemetry, TipoEquipamento } from "../../../api/types";
import { useToast } from "../../../components/Toast";
import { useConfirm } from "../../../components/ConfirmDialog";
import { apiErrorMessage } from "../../../utils/errors";
import { agendaDosCampos, camposDaAgenda, normalizarAgenda } from "../../../utils/agenda";
import { ChevronDown, ChevronRight, Plus, Server } from "lucide-react";
import {
  AGENT_PING_INTERVAL_MS, OVERDUE_FAST_POLL_MS, serverUtcMs,
  buildEqPayload, emptyEqForm, eqToForm, parseEmails
} from "./utils";
import { enviarPlanilhaVms, mensagemDeErro } from "./planilhaVms";
import MachineHeader from "./components/MachineHeader";
import MachineInfoCards from "./components/MachineInfoCards";
import HardwareCard from "./components/HardwareCard";
import EqCard from "./components/EqCard";
import { EQ_TIPO_ORDEM, eqCor, eqIcone, eqRotulo } from "./components/eqTipos";
import BackupHistory from "./components/BackupHistory";
import AgentLogs, { FiltrosLogsState } from "./components/AgentLogs";
import EquipamentoFormModal from "./components/EquipamentoFormModal";
import EditMachineModal, { EditMachineForm } from "./components/EditMachineModal";
import RenomearMaquinaModal from "./components/RenomearMaquinaModal";
import RotatedKeyModal from "./components/RotatedKeyModal";
import NVRCamerasGalleryModal from "./components/NVRCamerasGalleryModal";
import NVRTelemetryModal from "./components/NVRTelemetryModal";
import OltStatusModal from "./components/OltStatusModal";
import ConexaoTesteModal from "./components/ConexaoTesteModal";
import AlarmesModal from "./components/AlarmesModal";
import AntenasModal from "./components/AntenasModal";
import HikCentralModal from "./components/HikCentralModal";
import PabxModal from "./components/PabxModal";
import SecoesModal from "./components/SecoesModal";
import HistoricoAba from "./historico/HistoricoAba";
import { usePodeTestar, useSomenteLeitura, useSuperAdmin } from "../../../contexts/AuthContext";
import AbrirChamadoModal from "../../../components/glpi/AbrirChamadoModal";
import { useGlpiAtivo } from "../../../components/glpi/useGlpiAtivo";

// Teto do "Ver mais" dos Eventos do Agente (mesmo limite do GET /machines/{id}/logs)
const LIMITE_MAX_LOGS = 1000;

export default function MachineDetail() {
  const somenteLeitura = useSomenteLeitura("equipamentos");
  const podeBackup = !useSomenteLeitura("backups");
  const podeTestar = usePodeTestar();
  const superAdmin = useSuperAdmin();
  const glpiAtivo = useGlpiAtivo();
  const [abrirChamado, setAbrirChamado] = useState(false);
  const { id } = useParams<{ id: string }>();
  const navigate = useNavigate();
  // Aba na URL (?aba=historico): dá para recarregar a página ou mandar o link direto para o histórico
  const [busca, setBusca] = useSearchParams();
  const abaHistorico = busca.get("aba") === "historico";
  const { toast } = useToast();
  const [renomeando, setRenomeando] = useState(false);
  const confirmar = useConfirm();

  const [machine, setMachine] = useState<Machine | null>(null);
  const [equipamentos, setEquipamentos] = useState<NVR[]>([]);
  const [backups, setBackups] = useState<Backup[]>([]);
  const [logs, setLogs] = useState<AgentLog[]>([]);
  const [loading, setLoading] = useState(true);
  // Equipamentos e seus grupos abertos por padrão e logo abaixo do cabeçalho: é o que se vem ver na máquina
  // (antes ficavam recolhidos abaixo dos IDs técnicos). Guarda os grupos que o usuário fechou.
  const [gruposFechados, setGruposFechados] = useState<Set<string>>(new Set());
  const [equipamentosAberto, setEquipamentosAberto] = useState(true);

  // Filtros de logs com refs espelho para o polling contínuo
  const [filtrosLogs, setFiltrosLogs] = useState<FiltrosLogsState>({
    mostrarPings: false,
    mostrarDetalhe: true,
    nivel: "todos",
    busca: "",
    equipamentoLog: "",
  });
  const filtrosLogsRef = useRef<FiltrosLogsState>({
    mostrarPings: false,
    mostrarDetalhe: true,
    nivel: "todos",
    busca: "",
    equipamentoLog: "",
  });

  const [limiteLogs, setLimiteLogs] = useState(100);
  const limiteLogsRef = useRef(100);

  const [showEqModal, setShowEqModal] = useState(false);
  const [showEditModal, setShowEditModal] = useState(false);
  // Galeria e Gravações (fotos e gravação das câmeras); canal/câmera iniciais vêm do link do dashboard
  const [showNVRCamerasModal, setShowNVRCamerasModal] = useState<{ show: boolean, nvrId: string, nvrName: string, eqTipo: TipoEquipamento, analiseAtiva?: boolean, canalInicial?: number | null, cameraInicial?: string | null, canalGaleria?: number | null }>({ show: false, nvrId: "", nvrName: "", eqTipo: "NVR" });
  const [showTelemetryModal, setShowTelemetryModal] = useState<{ show: boolean, nvrId: string, nvrName: string, telemetry: NVRTelemetry | null | undefined }>({ show: false, nvrId: "", nvrName: "", telemetry: null });
  const [showOltModal, setShowOltModal] = useState<{ nvrId: string, nvrName: string } | null>(null);
  const [showAlarmesModal, setShowAlarmesModal] = useState<{ nvrId: string, nvrName: string } | null>(null);
  const [showAntenasModal, setShowAntenasModal] = useState<string | null>(null); // id do equipamento ANTENA
  const [showHikCentralModal, setShowHikCentralModal] = useState<{ nvrId: string, nvrName: string } | null>(null);
  const [showPabxModal, setShowPabxModal] = useState<{ nvrId: string, nvrName: string } | null>(null);
  const [showSecoesModal, setShowSecoesModal] = useState<{ nvrId: string, nvrName: string } | null>(null);
  // Objeto aberto pelo componente "Seção" do dashboard: a janela do equipamento começa pesquisando por ele
  const [buscaDaUrl, setBuscaDaUrl] = useState<{ busca?: string; olt?: string }>({});
  const [rotatedKey, setRotatedKey] = useState<string | null>(null);
  const [eqForm, setEqForm] = useState<EqForm>(emptyEqForm());
  // "Testar conexão" aberto (depois de salvar o equipamento ou pelo botão do card)
  // `formDigitado`: o que foi digitado no cadastro, para "Corrigir cadastro" reabrir como estava (só em memória)
  const [testeConexao, setTesteConexao] = useState<{ eqId: string; eqNome: string; eqTipo: string; origem: "salvar" | "card"; formDigitado?: EqForm } | null>(null);
  const [editingEqId, setEditingEqId] = useState<string | null>(null);
  const [editForm, setEditForm] = useState<EditMachineForm>({
    name: "", agenda: normalizarAgenda({ hora: 2, minuto: 0 }), email_to: "", email_incluir_saude: false, zip_password: "", agente_tipo: "WINDOWS",
  });
  const [saving, setSaving] = useState(false);
  // E-mails efetivos, saúde no e-mail e modo sob demanda quando vêm do cliente (null = ainda não carregados ou máquina sem cliente)
  const [customerEmails, setCustomerEmails] = useState<string[] | null>(null);
  const [customerIncluirSaude, setCustomerIncluirSaude] = useState<boolean | null>(null);
  const [customerSobDemanda, setCustomerSobDemanda] = useState<boolean | null>(null);
  // Diferença entre relógio do servidor e do navegador, para a contagem do próximo ping andar a cada segundo
  const [serverSkewMs, setServerSkewMs] = useState(0);

  // Id atualmente exibido: respostas de requisições de outro id (ou após desmontar) são descartadas
  const activeIdRef = useRef<string | undefined>(undefined);

  const load = useCallback(async (silent = false) => {
    if (!id) return;
    const reqId = id;
    const isCurrent = () => activeIdRef.current === reqId;
    if (!silent) setLoading(true);
    try {
      const f = filtrosLogsRef.current;
      const apiNivel =
        f.nivel === "erro"
          ? "ERROR"
          : f.nivel === "aviso"
          ? "WARNING,ERROR"
          : undefined;

      const [m, eqs, b, lg] = await Promise.all([
        fetchMachine(reqId),
        fetchEquipamentos(reqId),
        fetchBackups({ machine_id: reqId, size: 10 }),
        fetchMachineLogs(reqId, {
          incluirPings: f.mostrarPings,
          incluirDetalhe: f.mostrarDetalhe,
          nivel: apiNivel,
          q: f.busca || undefined,
          equipamento: f.equipamentoLog || undefined,
          limit: limiteLogsRef.current,
        }),
      ]);
      if (!isCurrent()) return;
      setMachine(m); setEquipamentos(eqs); setBackups(b.items); setLogs(lg);
      if (m.current_server_time) setServerSkewMs(new Date(m.current_server_time).getTime() - Date.now());
    } catch (e) {
      // Polling (silent) falha em silêncio; carga explícita avisa o usuário
      if (!silent && isCurrent()) {
        console.error(e);
        toast("Erro ao carregar dados da máquina.", "error");
      }
    } finally {
      if (!silent && isCurrent()) setLoading(false);
    }
  }, [id, toast]);

  // O ref é atualizado antes do load: o updater do setState pode rodar só no próximo render
  const handleFiltrosLogsChange = useCallback((novos: Partial<FiltrosLogsState>) => {
    const prox = { ...filtrosLogsRef.current, ...novos };
    filtrosLogsRef.current = prox;
    setFiltrosLogs(prox);
    load(true);
  }, [load]);

  const handleVerMaisLogs = useCallback(() => {
    const prox = Math.min(limiteLogsRef.current + 200, LIMITE_MAX_LOGS);
    limiteLogsRef.current = prox;
    setLimiteLogs(prox);
    load(true);
  }, [load]);

  useEffect(() => {
    activeIdRef.current = id;
    load();
    return () => { activeIdRef.current = undefined; };
  }, [id, load]);

  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    const t1 = setInterval(() => setNow(Date.now()), 1000);
    const t2 = setInterval(() => { if (id) load(true); }, 10000);
    return () => { clearInterval(t1); clearInterval(t2); };
  }, [id, load]);

  // Busca dados do cliente (e-mails, saúde e backup sob demanda) só quando muda o vínculo (não a cada polling)
  const customerId = machine?.customer_id ?? null;
  const emailFromCustomer = Boolean(machine?.email_from_customer);
  useEffect(() => {
    setCustomerEmails(null);
    setCustomerIncluirSaude(null);
    setCustomerSobDemanda(null);
    if (!customerId) return;
    let cancelled = false;
    fetchCustomer(customerId)
      .then(c => {
        if (!cancelled) {
          if (emailFromCustomer) {
            setCustomerEmails(c.email_to || []);
            setCustomerIncluirSaude(Boolean(c.email_incluir_saude));
          }
          setCustomerSobDemanda(Boolean(c.backup_sob_demanda));
        }
      })
      .catch(() => { /* mantém null: o card mostra os e-mails da máquina */ });
    return () => { cancelled = true; };
  }, [customerId, emailFromCustomer]);

  const nextPingMs = machine?.last_seen && machine.active && machine.is_online
    ? serverUtcMs(machine.last_seen) + AGENT_PING_INTERVAL_MS
    : null;
  const overdueMs = nextPingMs === null ? -1 : now + serverSkewMs - nextPingMs;
  const fastPoll = overdueMs >= 0 && overdueMs < OVERDUE_FAST_POLL_MS;
  useEffect(() => {
    if (!fastPoll || !id) return;
    let cancelled = false;
    const t = setInterval(async () => {
      try {
        const c = await fetchMachine(id);
        if (cancelled) return;
        setMachine(c);
        if (c.current_server_time) setServerSkewMs(new Date(c.current_server_time).getTime() - Date.now());
      } catch { /* próxima tentativa em 1s */ }
    }, 1000);
    return () => { cancelled = true; clearInterval(t); };
  }, [fastPoll, id]);

  // Links que levam a um equipamento desta máquina; a página abre a janela pedida e tira os parâmetros da URL
  // (recarregar a página não reabre a janela):
  // - widget de câmeras do dashboard: ?galeria=<equipamento>&canal=<canal no relatório>&camera=<nome>
  // - notificações: ?equipamento=<id>&abrir=<galeria|alarmes|onus|antenas|pabx>&canal_galeria=<canal na Galeria>;
  //   o cartão do equipamento é rolado até a vista e fica destacado por alguns segundos
  // - componente "Seção" do dashboard: os mesmos links, mais &busca=<objeto> (e &olt=<nome> nas ONUs), para a
  //   janela já abrir pesquisando pelo objeto clicado
  const galeriaDaUrl = busca.get("galeria");
  const equipamentoDaUrl = busca.get("equipamento");
  const [eqDestacado, setEqDestacado] = useState<string | null>(null);
  useEffect(() => {
    const alvo = galeriaDaUrl || equipamentoDaUrl;
    if (!alvo || loading) return;
    const eq = equipamentos.find(e => e.id === alvo);
    if (eq) {
      const numero = (chave: string) => {
        const v = busca.get(chave);
        return v && Number.isFinite(Number(v)) ? Number(v) : null;
      };
      const janela = galeriaDaUrl ? "galeria" : busca.get("abrir");
      setBuscaDaUrl({ busca: busca.get("busca") ?? undefined, olt: busca.get("olt") ?? undefined });
      if (!galeriaDaUrl) {
        setEquipamentosAberto(true);
        setGruposFechados(prev => { const prox = new Set(prev); prox.delete(eq.tipo); return prox; });
        setEqDestacado(eq.id);
      }
      if (janela === "galeria" && ["NVR", "DIGIFORT", "DEFENSE"].includes(eq.tipo)) {
        setShowNVRCamerasModal({
          show: true, nvrId: eq.id, nvrName: eq.name, eqTipo: eq.tipo, analiseAtiva: !!eq.analise_imagem_ativa,
          canalInicial: numero("canal"), cameraInicial: busca.get("camera"), canalGaleria: numero("canal_galeria"),
        });
      } else if (janela === "alarmes") {
        setShowAlarmesModal({ nvrId: eq.id, nvrName: eq.name });
      } else if (janela === "onus" && eq.tipo === "OLT") {
        setShowOltModal({ nvrId: eq.id, nvrName: eq.name });
      } else if (janela === "antenas") {
        setShowAntenasModal(eq.id);
      } else if (janela === "pabx") {
        setShowPabxModal({ nvrId: eq.id, nvrName: eq.name });
      }
    } else {
      toast("Equipamento não encontrado nesta máquina (pode ter sido removido).", "error");
    }
    const resto = new URLSearchParams(busca);
    ["galeria", "canal", "camera", "equipamento", "abrir", "canal_galeria", "busca", "olt"].forEach(k => resto.delete(k));
    setBusca(resto, { replace: true });
  }, [galeriaDaUrl, equipamentoDaUrl, loading, equipamentos, busca, setBusca, toast]);

  // Cartão do equipamento vindo de uma notificação: rola até ele e tira o destaque depois de alguns segundos
  useEffect(() => {
    if (!eqDestacado) return;
    const quadro = requestAnimationFrame(() =>
      document.getElementById(`eq-card-${eqDestacado}`)?.scrollIntoView({ behavior: "smooth", block: "center" }));
    const fim = setTimeout(() => setEqDestacado(null), 6000);
    return () => { cancelAnimationFrame(quadro); clearTimeout(fim); };
  }, [eqDestacado]);

  // Câmeras avulsas (tipo CAMERA) não aparecem mais na tela: o teste de imagem é feito na Galeria
  const otherEquipamentos = equipamentos.filter(e => e.tipo !== "CAMERA");

  const nomesEquipamentos = useMemo(() => {
    const nomes = new Set<string>();
    for (const eq of equipamentos) {
      if (eq.name && eq.name.trim()) nomes.add(eq.name.trim());
    }
    return Array.from(nomes).sort((a, b) => a.localeCompare(b, "pt-BR", { sensitivity: "base" }));
  }, [equipamentos]);

  const podeVerMaisLogs = logs.length >= limiteLogs && limiteLogs < LIMITE_MAX_LOGS;

  const gruposEquipamentos = (() => {
    const porTipo = new Map<string, NVR[]>();
    for (const eq of otherEquipamentos) {
      const lista = porTipo.get(eq.tipo) ?? [];
      lista.push(eq);
      porTipo.set(eq.tipo, lista);
    }
    const posicao = (t: string) => { const i = EQ_TIPO_ORDEM.indexOf(t); return i === -1 ? EQ_TIPO_ORDEM.length : i; };
    return [...porTipo.entries()]
      .sort((a, b) => posicao(a[0]) - posicao(b[0]) || a[0].localeCompare(b[0]))
      .map(([tipo, itens]) => ({ tipo, itens: [...itens].sort((a, b) => a.name.localeCompare(b.name, "pt-BR", { numeric: true })) }));
  })();

  const alternarGrupo = (tipo: string) => setGruposFechados(prev => {
    const prox = new Set(prev);
    if (prox.has(tipo)) prox.delete(tipo); else prox.add(tipo);
    return prox;
  });

  const openEqModal = (form: EqForm, eqId: string | null) => {
    setEditingEqId(eqId);
    setEqForm(form);
    setShowEqModal(true);
  };

  const handleSaveEquipamento = async () => {
    const eqEditando = editingEqId ? equipamentos.find(e => e.id === editingEqId) : undefined;
    const sobDemandaHerdado = eqEditando
      ? Boolean(eqEditando.backup_sob_demanda_herdado)
      : Boolean(customerSobDemanda || equipamentos.some(e => e.backup_sob_demanda_herdado));
    const { error, payload } = buildEqPayload(eqForm, editingEqId, machine?.agente_tipo, sobDemandaHerdado);
    if (error || !payload) { toast(error || "Dados inválidos.", "error"); return; }

    setSaving(true);
    let salvo: NVR | undefined;
    try {
      if (editingEqId) {
        salvo = await updateEquipamento(id!, editingEqId, { ...payload });
        toast("Equipamento atualizado!", "success");
      } else {
        salvo = await createEquipamento(id!, { ...payload });
        toast("Equipamento adicionado!", "success");
      }
      let planilhaPendente = eqForm.planilhaNova;
      // Digifort: a planilha lida no formulário vai para a Galeria do equipamento já salvo
      if (eqForm.tipo === "DIGIFORT" && eqForm.planilhaNova) {
        const nvrId = editingEqId || salvo?.id;
        try {
          if (!nvrId) throw new Error("equipamento sem id");
          await enviarPlanilhaVms(id!, nvrId, eqForm.planilhaNova);
          planilhaPendente = null;
          toast(`Planilha importada: ${eqForm.planilhaNova.cams.length} câmera(s).`, "success");
        } catch (err) {
          toast(`Equipamento salvo, mas a planilha não foi importada (${mensagemDeErro(err, "erro ao importar")}). Importe pela Galeria.`, "error");
        }
      }
      setShowEqModal(false);
      setEqForm(emptyEqForm());
      setEditingEqId(null);
      load(true);
      // Logo depois de salvar, o agente confere IP e login (feedback do cadastro)
      const eqSalvoId = editingEqId || salvo?.id;
      if (eqSalvoId) {
        setTesteConexao({
          eqId: eqSalvoId, eqNome: eqForm.name, eqTipo: eqForm.tipo, origem: "salvar",
          formDigitado: { ...eqForm, planilhaNova: planilhaPendente },
        });
      }
    } catch { toast("Erro ao salvar equipamento.", "error"); }
    finally { setSaving(false); }
  };

  const handleToggleEquipamento = async (eq: NVR) => {
    try {
      const isCurrentlyActive = eq.active !== false; // true if true or undefined
      await updateEquipamento(id!, eq.id, { active: !isCurrentlyActive });
      toast(isCurrentlyActive ? "Equipamento pausado." : "Equipamento retomado.", "success");
      load(true);
    } catch { toast("Erro ao alterar estado.", "error"); }
  };

  const handleDeleteEquipamento = async (eqId: string, name: string) => {
    if (!(await confirmar({
      title: "Remover equipamento",
      message: `Remover equipamento "${name}"?`,
      confirmLabel: "Remover",
      variant: "danger",
    }))) return;
    try {
      await deleteEquipamento(id!, eqId);
      toast("Equipamento removido.", "success");
      load(true);
    } catch { toast("Erro ao remover equipamento.", "error"); }
  };

  const handleMarcarDiscoVazio = async (eqId: string, posicao: string) => {
    if (!(await confirmar({
      title: "Marcar posição como vazia",
      message: `O HD da posição "${posicao}" foi retirado de propósito? Ela deixa de contar como problema.`,
      confirmLabel: "Marcar como vazia",
      variant: "warning",
    }))) return;
    try {
      const eq = await marcarDiscoVazio(id!, eqId, posicao);
      setShowTelemetryModal((atual) => (atual.nvrId === eqId ? { ...atual, telemetry: eq.last_telemetry_status } : atual));
      toast("Posição marcada como vazia.", "success");
      load(true);
    } catch (e) { toast(apiErrorMessage(e, "Erro ao marcar a posição."), "error"); }
  };

  const openEditMachine = () => {
    if (!machine) return;
    setEditForm({
      name: machine.name,
      agenda: agendaDosCampos(machine),
      email_to: ((machine.email_from_customer && customerEmails) || machine.email_to || []).join(", "),
      email_incluir_saude: machine.email_from_customer && customerIncluirSaude !== null
        ? customerIncluirSaude
        : Boolean(machine.email_incluir_saude),
      zip_password: "",
      agente_tipo: machine.agente_tipo || "WINDOWS",
    });
    setShowEditModal(true);
  };

  const handleEditSave = async () => {
    setSaving(true);
    try {
      // Só os campos editáveis. Cliente e posição na fila mudam na tela do Cliente;
      // com cliente, o horário vem dele e não é enviado.
      // Idem para os e-mails: com cliente, vêm dele e não são enviados.
      const payload: Record<string, unknown> = {
        name: editForm.name,
        zip_password: editForm.zip_password || undefined,
        agente_tipo: editForm.agente_tipo,
      };
      if (!machine?.email_from_customer) {
        payload.email_to = parseEmails(editForm.email_to);
        payload.email_incluir_saude = editForm.email_incluir_saude;
      }
      if (!machine?.schedule_from_customer) Object.assign(payload, camposDaAgenda(editForm.agenda));
      await updateMachine(id!, payload);
      toast("Máquina atualizada!", "success");
      setShowEditModal(false);
      load(true);
    } catch (e) { toast(apiErrorMessage(e, "Erro ao salvar a máquina."), "error"); }
    finally { setSaving(false); }
  };

  const handleRotateKey = async () => {
    if (!(await confirmar({
      title: "Gerar nova chave do agente",
      message: "A chave atual deixa de valer na hora: o agente desta máquina para de se comunicar até a nova chave ser colocada no agent.conf. Continuar?",
      confirmLabel: "Gerar nova chave",
      variant: "danger",
    }))) return;
    try {
      const data = await rotateMachineKey(id!);
      setRotatedKey(data.api_key || null);
      load(true);
    } catch { toast("Erro ao gerar a nova chave do agente.", "error"); }
  };

  const handleRestartAgent = async () => {
    if (!(await confirmar({
      title: "Reiniciar agente",
      message: "Solicitar reinício do agente? Ele reinicia no próximo contato com o servidor (em poucos segundos, se estiver online).",
      confirmLabel: "Reiniciar",
      variant: "warning",
    }))) return;
    try {
      await restartMachineAgent(id!);
      toast("Reinício pedido! O agente reinicia no próximo contato com o servidor.", "success");
    } catch { toast("Erro ao solicitar reinício.", "error"); }
  };

  const handleTriggerBackup = async () => {
    if (!(await confirmar({
      title: "Executar backup agora",
      message: "Fazer o backup desta máquina agora? Ele começa no próximo contato do agente com o servidor (em poucos segundos, se estiver online).",
      confirmLabel: "Iniciar backup",
      variant: "info",
    }))) return;
    try {
      await triggerMachineBackup(id!);
      toast("Backup pedido! Começa no próximo contato do agente com o servidor.", "success");
    } catch { toast("Erro ao solicitar backup.", "error"); }
  };

  const handleBackupEquipamento = async (eq: NVR) => {
    if (!(await confirmar({
      title: "Backup só deste equipamento",
      message: `Fazer agora o backup só de "${eq.name}", fora da agenda dele? Começa no próximo contato do agente com o servidor. (Agentes anteriores à 1.1.75 fazem a máquina inteira.)`,
      confirmLabel: "Iniciar backup",
      variant: "info",
    }))) return;
    try {
      await triggerEquipamentoBackup(id!, eq.id);
      toast(`Backup de ${eq.name} pedido! Começa no próximo contato do agente com o servidor.`, "success");
    } catch (e) { toast(apiErrorMessage(e, "Erro ao solicitar o backup do equipamento."), "error"); }
  };

  // Só o super admin: reinicia os serviços da UNM2000 (quando ela para de exportar o backup automático)
  const handleReiniciarUnm = async (eq: NVR) => {
    if (!(await confirmar({
      title: "Reiniciar os serviços da UNM2000",
      message: `Reiniciar agora os serviços do Windows da UNM2000 "${eq.name}" no servidor dela?\n\n` +
        "A gerência da UNM2000 fica fora por alguns minutos (a OLT e a internet dos clientes não param). O agente " +
        "para cada serviço, espera parar e sobe na ordem inversa. Se algum não subir, é preciso iniciá-lo no " +
        "services.msc do servidor. O andamento aparece no histórico de eventos desta máquina. (Agente 1.2.9 ou mais.)",
      confirmLabel: "Reiniciar",
      variant: "danger",
    }))) return;
    toast("Pedido enviado: aguardando o agente (até 2 min)...", "info");
    try {
      const r = await reiniciarUnm2000(id!, eq.id);
      toast(r.mensagem || (r.sucesso ? "Reinício da UNM2000 disparado." : "A UNM2000 não foi reiniciada."),
        r.sucesso ? "success" : "error");
      load(true);
    } catch (e) { toast(apiErrorMessage(e, "Erro ao pedir o reinício da UNM2000."), "error"); }
  };

  // is_online calculado no servidor — elimina bugs de fuso horário no navegador
  const isAgentOnline = !!(machine && machine.active && machine.is_online);

  const copyText = (t: string) => {
    navigator.clipboard.writeText(t).then(
      () => toast("Copiado!", "success"),
      () => toast("Não foi possível copiar.", "error"),
    );
  };

  if (loading) return <div className="loading-state"><div className="spinner" /></div>;
  if (!machine) return <div className="empty-state">Máquina não encontrada.</div>;

  let nextPingStr = "—";
  if (nextPingMs !== null) {
    if (overdueMs >= 0) {
      nextPingStr = "aguardando…";
    } else {
      const secs = Math.ceil(-overdueMs / 1000);
      nextPingStr = `${String(Math.floor(secs / 60)).padStart(2, "0")}:${String(secs % 60).padStart(2, "0")}`;
    }
  }

  return (
    <>
      <MachineHeader
        machine={machine} isAgentOnline={isAgentOnline} nextPingStr={nextPingStr}
        onBack={() => navigate(machine.customer_id ? `/clientes/${machine.customer_id}` : "/maquinas")} onEdit={openEditMachine} onRenomear={() => setRenomeando(true)} onRotateKey={handleRotateKey}
        onTriggerBackup={handleTriggerBackup} onRestartAgent={handleRestartAgent}
        onAbrirChamado={glpiAtivo && machine.customer_id ? () => setAbrirChamado(true) : undefined}
      />

      <div className="segmentado" role="tablist" aria-label="Visão da máquina" style={{ marginBottom: 16 }}>
        <button type="button" role="tab" aria-selected={!abaHistorico} className={abaHistorico ? "" : "ativo"}
          onClick={() => setBusca({}, { replace: true })}>Agora</button>
        <button type="button" role="tab" aria-selected={abaHistorico} className={abaHistorico ? "ativo" : ""}
          onClick={() => setBusca({ aba: "historico" }, { replace: true })}>Histórico</button>
      </div>

      {abaHistorico ? <HistoricoAba key={id} machineId={id!} /> : (<>
      {/* ── Configuração, status do agente e saúde do servidor (primeiro, a pedido do usuário) ── */}
      <MachineInfoCards machine={machine} customerEmails={customerEmails} customerIncluirSaude={customerIncluirSaude} isAgentOnline={isAgentOnline} nextPingStr={nextPingStr} onCopy={copyText} nowMs={now + serverSkewMs} />
      <HardwareCard machine={machine} />

      {/* ── Equipamentos ── */}
      <div style={{ marginBottom: 24 }}>
        <div className={`flex items-center justify-between ${equipamentosAberto ? "mb-3" : ""}`}>
          <button
            type="button"
            aria-expanded={equipamentosAberto}
            onClick={() => setEquipamentosAberto((v) => !v)}
            className="section-title mb-0"
            style={{ background: "none", border: "none", padding: 0, margin: 0, cursor: "pointer", color: "inherit", font: "inherit", textAlign: "left" }}
          >
            {equipamentosAberto ? (
              <ChevronDown size={15} style={{ flexShrink: 0, color: "var(--text-muted)" }} />
            ) : (
              <ChevronRight size={15} style={{ flexShrink: 0, color: "var(--text-muted)" }} />
            )}
            <Server size={15} /> Equipamentos
            <span style={{ marginLeft: 8, fontSize: 12, fontWeight: 600, padding: "2px 8px", borderRadius: 999, background: "rgb(var(--tinta) / 0.06)", color: "var(--text-muted)" }}>
              {otherEquipamentos.length}
            </span>
          </button>
          {!somenteLeitura && (
            <button className="btn btn-secondary" onClick={() => openEqModal(emptyEqForm(), null)}>
              <Plus size={14} /> Adicionar
            </button>
          )}
        </div>

        {!equipamentosAberto ? null : otherEquipamentos.length === 0 ? (
          <div className="empty-state" style={{ padding: "32px" }}>
            <div className="empty-icon">🖥️</div>
            <div>Nenhum equipamento cadastrado.</div>
          </div>
        ) : (
          <div style={{ display: "flex", flexDirection: "column", gap: 20 }}>
            {gruposEquipamentos.map(g => {
              const aberto = !gruposFechados.has(g.tipo);
              return (
                <div key={g.tipo}>
                  <button
                    type="button"
                    onClick={() => alternarGrupo(g.tipo)}
                    aria-expanded={aberto}
                    style={{
                      display: "flex",
                      alignItems: "center",
                      gap: 8,
                      marginBottom: aberto ? 8 : 0,
                      color: eqCor(g.tipo),
                      fontSize: 12,
                      fontWeight: 700,
                      letterSpacing: "0.04em",
                      textTransform: "uppercase",
                      background: "none",
                      border: "none",
                      padding: "4px 0",
                      cursor: "pointer",
                      width: "100%",
                      textAlign: "left",
                    }}
                  >
                    {aberto ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
                    {eqIcone(g.tipo, 14)} {eqRotulo(g.tipo)}
                    <span style={{ fontSize: 11, fontWeight: 600, padding: "1px 7px", borderRadius: 999, background: "rgb(var(--tinta) / 0.06)", color: "var(--text-muted)" }}>{g.itens.length}</span>
                  </button>
                  {aberto && (
                    <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
                      {g.itens.map(eq => (
                        <EqCard key={eq.id} eq={eq}
                          destacado={eqDestacado === eq.id}
                          machineId={id}
                          sobDemandaCliente={Boolean(customerSobDemanda)}
                          agendaMaquina={machine ? agendaDosCampos(machine) : undefined}
                          onBackupAgora={() => handleBackupEquipamento(eq)}
                          somenteLeitura={somenteLeitura}
                          podeBackup={podeBackup}
                          podeTestar={podeTestar}
                          onDelete={() => handleDeleteEquipamento(eq.id, eq.name)}
                          onViewCameras={() => setShowNVRCamerasModal({ show: true, nvrId: eq.id, nvrName: eq.name, eqTipo: eq.tipo, analiseAtiva: !!eq.analise_imagem_ativa })}
                          onViewTelemetry={() => setShowTelemetryModal({ show: true, nvrId: eq.id, nvrName: eq.name, telemetry: eq.last_telemetry_status })}
                          onViewOlt={() => setShowOltModal({ nvrId: eq.id, nvrName: eq.name })}
                          onReiniciarUnm={superAdmin ? () => handleReiniciarUnm(eq) : undefined}
                          onTestConexao={() => setTesteConexao({ eqId: eq.id, eqNome: eq.name, eqTipo: eq.tipo, origem: "card" })}
                          onViewAlarmes={() => setShowAlarmesModal({ nvrId: eq.id, nvrName: eq.name })}
                          onViewAntenas={() => setShowAntenasModal(eq.id)}
                          onViewHikCentral={() => setShowHikCentralModal({ nvrId: eq.id, nvrName: eq.name })}
                          onViewPabx={() => setShowPabxModal({ nvrId: eq.id, nvrName: eq.name })}
                          onViewSecoes={() => setShowSecoesModal({ nvrId: eq.id, nvrName: eq.name })}
                          onEdit={() => openEqModal(eqToForm(eq), eq.id)}
                          onToggleActive={() => handleToggleEquipamento(eq)}
                        />
                      ))}
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        )}
      </div>

      {/* ── Histórico de Backups ── */}
      <BackupHistory backups={backups} />

      {/* ── Histórico de Eventos do Agente ── */}
      <AgentLogs
        logs={logs}
        filtros={filtrosLogs}
        onFiltrosChange={handleFiltrosLogsChange}
        nomesEquipamentos={nomesEquipamentos}
        podeVerMais={podeVerMaisLogs}
        onVerMais={handleVerMaisLogs}
        lastSeen={machine?.last_seen ?? null}
        online={machine?.is_online}
      />
      </>)}

      {/* ── Modal: Adicionar/Editar Equipamento ── */}
      {showEqModal && (() => {
        const eqEditando = editingEqId ? equipamentos.find(e => e.id === editingEqId) : undefined;
        const sobDemandaDoCliente = eqEditando
          ? Boolean(eqEditando.backup_sob_demanda_herdado)
          : Boolean(customerSobDemanda || equipamentos.some(e => e.backup_sob_demanda_herdado));
        return (
          <EquipamentoFormModal
            machineId={id!} agenteTipo={machine?.agente_tipo} eqForm={eqForm} setEqForm={setEqForm} editingEqId={editingEqId}
            sobDemandaDoCliente={sobDemandaDoCliente}
            saving={saving} onSave={handleSaveEquipamento} onClose={() => setShowEqModal(false)}
            onErro={mensagem => toast(mensagem, "error")}
          />
        );
      })()}

      {/* ── Modal: Renomear (VISUALIZADOR) ── */}
      {renomeando && (
        <RenomearMaquinaModal machine={machine} onClose={() => setRenomeando(false)} onSalvo={m => setMachine(m)} />
      )}

      {/* ── Modal: Editar Máquina ── */}
      {showEditModal && (
        <EditMachineModal
          form={editForm} setForm={setEditForm}
          agenteTipoAtual={machine.agente_tipo || "WINDOWS"}
          customerName={machine.schedule_from_customer ? (machine.customer_name || "vinculado") : null}
          emailCustomerName={machine.email_from_customer ? (machine.customer_name || "vinculado") : null}
          saving={saving} onSave={handleEditSave} onClose={() => setShowEditModal(false)}
        />
      )}

      {/* ── Modal: abrir chamado no GLPI (máquina de um Cliente) ── */}
      {abrirChamado && machine.customer_id && (
        <AbrirChamadoModal customerId={machine.customer_id} machineId={machine.id} onClose={() => setAbrirChamado(false)} />
      )}

      {/* ── Modal: nova chave do agente ── */}
      {rotatedKey && (
        <RotatedKeyModal apiKey={rotatedKey} onCopy={copyText} onClose={() => setRotatedKey(null)} />
      )}

      {/* ── NVR Cameras Gallery Modal ── */}
      {showNVRCamerasModal.show && (
        <NVRCamerasGalleryModal
          machineId={id!}
          nvrId={showNVRCamerasModal.nvrId}
          nvrName={showNVRCamerasModal.nvrName}
          eqTipo={showNVRCamerasModal.eqTipo}
          analiseAtiva={showNVRCamerasModal.analiseAtiva}
          canalInicial={showNVRCamerasModal.canalInicial}
          cameraInicial={showNVRCamerasModal.cameraInicial}
          canalGaleria={showNVRCamerasModal.canalGaleria}
          dataGravacao={(() => {
            const eq = equipamentos.find(e => e.id === showNVRCamerasModal.nvrId);
            return eq?.gravacao_lida_em || eq?.ultimo_backup_em || machine.last_backup_at || null;
          })()}
          onDados={() => load(true)}
          onClose={() => setShowNVRCamerasModal({ show: false, nvrId: "", nvrName: "", eqTipo: "NVR" })}
        />
      )}

      {testeConexao && (
        <ConexaoTesteModal
          key={testeConexao.eqId}
          machineId={id!}
          eqId={testeConexao.eqId}
          eqNome={testeConexao.eqNome}
          eqTipo={testeConexao.eqTipo}
          origem={testeConexao.origem}
          onConcluido={() => load(true)}
          onVerOnus={() => {
            setShowOltModal({ nvrId: testeConexao.eqId, nvrName: testeConexao.eqNome });
            setTesteConexao(null);
          }}
          onCorrigir={somenteLeitura ? undefined : () => {
            const salvo = equipamentos.find(e => e.id === testeConexao.eqId);
            const form = testeConexao.formDigitado ?? (salvo ? eqToForm(salvo) : undefined);
            if (!form) return;
            setTesteConexao(null);
            openEqModal(form, testeConexao.eqId);
          }}
          onClose={() => setTesteConexao(null)}
        />
      )}

      {showOltModal && (
        <OltStatusModal
          machineId={id!}
          nvrId={showOltModal.nvrId}
          nvrName={showOltModal.nvrName}
          buscaInicial={buscaDaUrl.busca}
          oltInicial={buscaDaUrl.olt}
          onClose={() => { setShowOltModal(null); setBuscaDaUrl({}); }}
        />
      )}

      {showAntenasModal && equipamentos.find(e => e.id === showAntenasModal) && (
        <AntenasModal
          machineId={id!}
          eq={equipamentos.find(e => e.id === showAntenasModal)!}
          onAlterado={() => load(true)}
          buscaInicial={buscaDaUrl.busca}
          onClose={() => { setShowAntenasModal(null); setBuscaDaUrl({}); }}
        />
      )}

      {showHikCentralModal && (
        <HikCentralModal
          machineId={id!}
          nvrId={showHikCentralModal.nvrId}
          nvrName={showHikCentralModal.nvrName}
          onClose={() => setShowHikCentralModal(null)}
        />
      )}

      {showPabxModal && (
        <PabxModal
          machineId={id!}
          nvrId={showPabxModal.nvrId}
          nvrName={showPabxModal.nvrName}
          onAlterado={() => load(true)}
          buscaInicial={buscaDaUrl.busca}
          onClose={() => { setShowPabxModal(null); setBuscaDaUrl({}); }}
        />
      )}

      {showAlarmesModal && (
        <AlarmesModal
          machineId={id!}
          nvrId={showAlarmesModal.nvrId}
          nvrName={showAlarmesModal.nvrName}
          buscaInicial={buscaDaUrl.busca}
          onClose={() => { setShowAlarmesModal(null); setBuscaDaUrl({}); }}
        />
      )}

      {showSecoesModal && (
        <SecoesModal
          machineId={id!}
          eqId={showSecoesModal.nvrId}
          eqNome={showSecoesModal.nvrName}
          onClose={() => setShowSecoesModal(null)}
        />
      )}

      {/* ── NVR Telemetry Modal ── */}
      {showTelemetryModal.show && (
        <NVRTelemetryModal
          nvrName={showTelemetryModal.nvrName}
          telemetry={showTelemetryModal.telemetry}
          onClose={() => setShowTelemetryModal({ show: false, nvrId: "", nvrName: "", telemetry: null })}
          onMarcarVazio={somenteLeitura ? undefined : (posicao) => handleMarcarDiscoVazio(showTelemetryModal.nvrId, posicao)}
        />
      )}
    </>
  );
}
