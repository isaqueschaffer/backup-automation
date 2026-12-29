import { useEffect, useRef, useState } from "react";
import { AlertTriangle, ArrowLeft, Camera, ChevronDown, ChevronUp, Edit2, FileSpreadsheet, Image, Moon, Plus, RefreshCw, ScanEye, Trash2, Upload, Video } from "lucide-react";
import api from "../../../../api/client";
import { AnaliseImagemPeriodo, NvrCamera, PlanilhaVms, TipoEquipamento } from "../../../../api/types";
import Modal from "../../../../components/Modal";
import CampoBusca from "../../../../components/CampoBusca";
import { casaBusca } from "../../../../utils/busca";
import { useToast } from "../../../../components/Toast";
import { useConfirm } from "../../../../components/ConfirmDialog";
import { usePodeTestar, useSomenteLeitura, useSuperAdmin } from "../../../../contexts/AuthContext";
import { fmtDate, fmtOfflineHa } from "../../../../utils/date";
import {
  colunasDeSenha,
  extrairExemplosNomeEDescricao,
  linhaDoCabecalho,
  linhasParaTexto,
  planilhaTemNomeEDescricao,
  gravadoresDaPlanilha,
  readRowsFromFile,
  rowsToCameras,
  textoDeGravadores,
  DigifortNameOption,
} from "../hooks/useCameraImport";
import CameraImagePanel from "./CameraImagePanel";
import GravacaoCamera, { situacaoGravacao } from "./GravacaoCamera";
import PlanilhaVmsModal from "./PlanilhaVmsModal";
import BarraLeituraCameras from "./BarraLeituraCameras";
import { useLeituraCameras } from "../useLeituraCameras";
import { useCelular } from "../../../../utils/useCelular";
import { ehTecvoz } from "../utils";
import { propsClicavel } from "../../../../utils/clicavel";

const MAX_UPLOAD_BYTES = 20 * 1024 * 1024; // arquivo original
const MAX_LADO = 3840; // reduz imagens maiores que 4K

type Tipo = "ref" | "noite";
type Filtro = "todas" | "offline" | "sem_gravacao" | "sem_gravacao_prolongada" | "sem_ref" | "sem_noite" | "verificacao";
const TIPO_LABEL: Record<Tipo, string> = { ref: "referência", noite: "imagem da noite" };

// Converte qualquer imagem (PNG, JPG, WEBP...) em JPEG base64 (sem o prefixo data:),
// o mesmo formato da captura RTSP e dos anexos do e-mail.
function imagemParaJpegBase64(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const url = URL.createObjectURL(file);
    const img = new window.Image();
    img.onload = () => {
      URL.revokeObjectURL(url);
      const escala = Math.min(1, MAX_LADO / Math.max(img.naturalWidth, img.naturalHeight));
      const canvas = document.createElement("canvas");
      canvas.width = Math.round(img.naturalWidth * escala);
      canvas.height = Math.round(img.naturalHeight * escala);
      const ctx = canvas.getContext("2d");
      if (!ctx) { reject(new Error("Navegador não conseguiu processar a imagem.")); return; }
      ctx.drawImage(img, 0, 0, canvas.width, canvas.height);
      resolve(canvas.toDataURL("image/jpeg", 0.9).split(",")[1]);
    };
    img.onerror = () => { URL.revokeObjectURL(url); reject(new Error("Arquivo não é uma imagem válida.")); };
    img.src = url;
  });
}

function erroDaApi(e: unknown, padrao: string): string {
  // 422 do FastAPI vem como lista [{msg: "Value error, ..."}]
  const detail = (e as { response?: { data?: { detail?: string | { msg?: string }[] } } })?.response?.data?.detail;
  const msg = Array.isArray(detail) ? detail[0]?.msg?.replace(/^Value error, /, "") : detail;
  return msg || (e instanceof Error && !("response" in e) ? e.message : padrao);
}

const nomeCam = (c: NvrCamera) => c.nome || `Canal ${c.canal}`;
// Câmeras de DIGIFORT/DEFENSE são capturadas ao vivo: só é imagem da noite se for tirada entre 19h30 e 4h.
const AVISO_FORA_DA_NOITE = "Fora do horário da noite (19h30 às 4h): esta captura é ao vivo e não será uma imagem noturna.";
const foraDaJanelaNoite = (d = new Date()) => {
  const min = d.getHours() * 60 + d.getMinutes();
  return min >= 4 * 60 && min < 19 * 60 + 30;
};

const temImagem = (c: NvrCamera, tipo: Tipo) => !!(tipo === "ref"
  ? c.tem_imagem_referencia || c.perfect_image_base64
  : c.tem_imagem_noite || c.night_image_base64);

// A lista vem sem as fotos (num equipamento grande, dezenas de MB atrasavam a abertura da Galeria);
// a foto de cada câmera é buscada quando ela é selecionada e fica guardada enquanto o modal está aberto.
const PARAMS_LISTA = { incluir_imagens: false, aviso_foto: false };

// Servidor sem aviso_foto (versão anterior): no lugar da foto vem um aviso em texto; vira "tem foto"
const ehAviso = (v?: string | null) => !!v && v.startsWith("[");
function semAvisoDeFoto(lista: NvrCamera[]): NvrCamera[] {
  return lista.map(c => (!ehAviso(c.perfect_image_base64) && !ehAviso(c.night_image_base64)) ? c : {
    ...c,
    tem_imagem_referencia: c.tem_imagem_referencia || ehAviso(c.perfect_image_base64),
    tem_imagem_noite: c.tem_imagem_noite || ehAviso(c.night_image_base64),
    perfect_image_base64: ehAviso(c.perfect_image_base64) ? null : c.perfect_image_base64,
    night_image_base64: ehAviso(c.night_image_base64) ? null : c.night_image_base64,
  });
}

// Ao recarregar a lista, mantém as fotos já baixadas se ainda forem as mesmas (mesmo horário de captura)
function manterFotos(lista: NvrCamera[], antigas: NvrCamera[]): NvrCamera[] {
  const porCanal = new Map(antigas.map(c => [c.canal, c]));
  return semAvisoDeFoto(lista).map(c => {
    const a = porCanal.get(c.canal);
    if (!a) return c;
    return {
      ...c,
      perfect_image_base64: c.tem_imagem_referencia && a.perfect_image_hora === c.perfect_image_hora
        ? a.perfect_image_base64 ?? null : null,
      night_image_base64: c.tem_imagem_noite && a.night_image_date === c.night_image_date
        ? a.night_image_base64 ?? null : null,
    };
  });
}

// Etiqueta do resumo das capturas na linha de cima (amarela quando falta algo)
function resumoChip(alerta: boolean): React.CSSProperties {
  return {
    display: "inline-flex", alignItems: "center", gap: 5, padding: "3px 9px", borderRadius: 999, fontWeight: 600,
    border: `1px solid ${alerta ? "var(--warn)" : "var(--border)"}`, color: alerta ? "var(--warn)" : "var(--text-muted)",
  };
}

// Verificação diária das imagens: status de um período (dia/noite)
const COR_ANALISE: Record<string, { bg: string; fg: string; rotulo: string }> = {
  OK: { bg: "var(--ok-bg)", fg: "var(--ok)", rotulo: "OK" },
  ATENCAO: { bg: "var(--warn-bg)", fg: "var(--warn)", rotulo: "Atenção" },
  PROBLEMA: { bg: "var(--err-bg)", fg: "var(--err)", rotulo: "Problema" },
  SEM_REFERENCIA: { bg: "var(--surface-hover)", fg: "var(--text-muted)", rotulo: "Sem referência" },
};
const comAlerta = (c: NvrCamera) =>
  [c.analise_imagem?.dia?.status, c.analise_imagem?.noite?.status].some(s => s === "ATENCAO" || s === "PROBLEMA");

function ResultadoAnalise({ titulo, r }: { titulo: string; r?: AnaliseImagemPeriodo }) {
  if (!r) return (
    <div style={{ fontSize: 12, color: "var(--text-muted)" }}><b>{titulo}:</b> ainda sem comparação.</div>
  );
  const cor = COR_ANALISE[r.status] || COR_ANALISE.SEM_REFERENCIA;
  return (
    <div style={{ fontSize: 12 }}>
      <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
        <b>{titulo}:</b>
        <span style={{ fontSize: 11, fontWeight: 700, padding: "1px 8px", borderRadius: 4, background: cor.bg, color: cor.fg }}>{cor.rotulo}</span>
        {r.semelhanca != null && <span style={{ color: "var(--text-muted)" }}>semelhança {r.semelhanca}%</span>}
        {!!r.seguidos && r.seguidos > 1 && <span style={{ color: "var(--err)" }}>{r.seguidos} dias seguidos</span>}
        {r.data_imagem && <span style={{ color: "var(--text-muted)" }}>imagem de {fmtDate(r.data_imagem)}</span>}
      </div>
      {!!r.motivos?.length && (
        <ul style={{ margin: "4px 0 0", paddingLeft: 18, color: "var(--text)" }}>
          {r.motivos.map((m, i) => <li key={i}>{m}</li>)}
        </ul>
      )}
    </div>
  );
}

function Chip({ ok, label, title }: { ok: boolean; label: string; title: string }) {
  return (
    <span title={title} style={{
      fontSize: 10, fontWeight: 700, padding: "1px 6px", borderRadius: 4, letterSpacing: "0.03em",
      background: ok ? "var(--ok-bg)" : "var(--warn-bg)", color: ok ? "var(--ok)" : "var(--warn)",
    }}>{ok ? "✓" : "✗"} {label}</span>
  );
}

/** Câmera que abre selecionada (link do dashboard): pelo canal do relatório do agente (no Digifort/Defense o canal da
 *  Galeria é outro), pelo canal da Galeria (NVR) e, sem canal que case, pelo nome. */
function cameraDoLink(cams: NvrCamera[], canal: number | null | undefined, nome: string | null | undefined, isVms: boolean,
  canalGaleria?: number | null) {
  // Notificação de câmera offline: já vem com o canal da própria Galeria
  if (canalGaleria != null) {
    const naGaleria = cams.find(c => c.canal === canalGaleria);
    if (naGaleria) return naGaleria;
  }
  if (canal != null) {
    const pelaGravacao = cams.find(c => c.gravacao?.canal === canal);
    if (pelaGravacao) return pelaGravacao;
    const peloCanal = !isVms ? cams.find(c => c.canal === canal) : undefined;
    if (peloCanal) return peloCanal;
  }
  const alvo = (nome || "").trim().toLowerCase();
  return alvo ? cams.find(c => (c.nome || "").trim().toLowerCase() === alvo) : undefined;
}

export default function NVRCamerasGalleryModal({ machineId, nvrId, nvrName, eqTipo = "NVR", analiseAtiva = false, canalInicial, cameraInicial, canalGaleria, dataGravacao = null, onDados, onClose }: {
  machineId: string, nvrId: string, nvrName: string, eqTipo?: TipoEquipamento, analiseAtiva?: boolean,
  /** Abre já nesta câmera (link do widget de câmeras do dashboard) */
  canalInicial?: number | null, cameraInicial?: string | null,
  /** Abre já nesta câmera pelo canal da Galeria (notificação de câmera offline) */
  canalGaleria?: number | null,
  /** Data da última leitura de gravação do equipamento (último dia do mapa de 15 dias) */
  dataGravacao?: string | null,
  onDados?: () => void,
  onClose: () => void,
}) {
  const { toast } = useToast();
  const confirmar = useConfirm();
  // Somente leitura e visualizador não alteram a Galeria; quem pode testar (admin e visualizador) captura ao vivo sem salvar
  const somenteLeitura = useSomenteLeitura("equipamentos");
  const podeTestar = usePodeTestar();
  const [aoVivo, setAoVivo] = useState<{ canal: number; imagem?: string; erro?: string; hora: string } | null>(null);
  const [testandoAoVivo, setTestandoAoVivo] = useState(false);
  const isVms = eqTipo === "DIGIFORT" || eqTipo === "DEFENSE";
  // Digifort: a imagem da noite é capturada ao vivo; só o super admin (Trilan) captura (16/12/2026)
  const superAdmin = useSuperAdmin();
  const podeNoite = !somenteLeitura && (eqTipo !== "DIGIFORT" || superAdmin);
  const [cameras, setCameras] = useState<NvrCamera[]>([]);
  const [loading, setLoading] = useState(true);
  const [zoomImage, setZoomImage] = useState<{ src: string, title: string } | null>(null);
  const [selectedCanal, setSelectedCanal] = useState<number | null>(null);
  const [rolarPara, setRolarPara] = useState<number | null>(null);
  const [filtro, setFiltro] = useState<Filtro>("todas");
  const [busca, setBusca] = useState("");
  const [ferramentas, setFerramentas] = useState(false);
  // Celular: lista e detalhe não cabem lado a lado; mostra a lista e, ao tocar numa câmera, o detalhe (com "Voltar")
  const celular = useCelular();
  const [detalheCelular, setDetalheCelular] = useState(false);
  const mostrarLista = !celular || !detalheCelular;
  const mostrarDetalhe = !celular || detalheCelular;
  // Uma captura por vez: o servidor tem uma única vaga de tarefa RTSP por máquina
  const [ocupado, setOcupado] = useState<{ tipo: Tipo | "upload"; canal: number } | null>(null);
  const [lote, setLote] = useState<{ tipo: Tipo; done: number; total: number; atual: string; falhas: string[]; fim: boolean } | null>(null);
  const cancelLote = useRef(false);
  // false após desmontar: interrompe o lote e evita setState em componente desmontado
  const aliveRef = useRef(true);
  const fileInput = useRef<HTMLInputElement>(null);
  // Verificação diária das imagens: ligada por equipamento; as imagens (referência noturna e do dia) vêm por câmera
  const [verificacao, setVerificacao] = useState(analiseAtiva);
  const [salvandoVerificacao, setSalvandoVerificacao] = useState(false);
  const [imgsVerif, setImgsVerif] = useState<{ canal: number; refNoite?: string | null; dia?: string | null } | null>(null);
  const [refNoiteOcupada, setRefNoiteOcupada] = useState(false);

  // ── Galeria RTSP (DIGIFORT/DEFENSE): importar CSV/XLSX, sincronizar da máquina, editar conexão ──
  const vmsFileInput = useRef<HTMLInputElement>(null);
  const [vmsBusy, setVmsBusy] = useState(false);
  const [editCam, setEditCam] = useState<{ canal: number; nome: string; ip: string; username: string; password: string; modelo: string; canal_rtsp: string } | null>(null);

  // Estados da prévia de importação e do modal de planilha salva
  interface PreviaVms {
    nomeArquivo: string;
    linhas: string[][];
    linhasBrutas: unknown[][];
    linhaCabecalho: number;
    colunasSenha: number[];
    temOpcaoNomeDescricao: boolean;
    opcaoNome: DigifortNameOption;
    gravadores?: { nome: string; ip: string }[];
    exemploNome?: string;
    exemploDescricao?: string;
    cams: Array<{
      nome: string;
      ip: string;
      modelo: string;
      senha: string;
      usuario?: string;
      situacao: "nova" | "atualiza";
      pastaGravacao?: string;
    }>;
  }
  const [previa, setPrevia] = useState<PreviaVms | null>(null);
  const [previaMostrarSenhas, setPreviaMostrarSenhas] = useState(false);
  const [planilhaSalva, setPlanilhaSalva] = useState<PlanilhaVms | null>(null);
  const [planilhaSalvaMostrarSenhas, setPlanilhaSalvaMostrarSenhas] = useState(false);
  const [carregandoPlanilhaSalva, setCarregandoPlanilhaSalva] = useState(false);

  useEffect(() => {
    aliveRef.current = true;
    return () => { aliveRef.current = false; cancelLote.current = true; };
  }, []);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      setLoading(true);
      try {
        const res = await api.get(`/machines/${machineId}/equipamentos/${nvrId}/cameras`, { params: PARAMS_LISTA });
        if (cancelled) return;
        setCameras(semAvisoDeFoto(res.data));
        const inicial = cameraDoLink(res.data || [], canalInicial, cameraInicial, eqTipo === "DIGIFORT" || eqTipo === "DEFENSE", canalGaleria);
        if (inicial) {
          setSelectedCanal(inicial.canal);
          setDetalheCelular(true);
          setRolarPara(inicial.canal);
        } else if (res.data?.length) setSelectedCanal(res.data[0].canal);
      } catch (e) {
        if (cancelled) return;
        console.error("Error fetching cameras:", e);
        toast("Erro ao carregar câmeras do NVR.", "error");
      }
      if (!cancelled) setLoading(false);
    })();
    return () => { cancelled = true; };
    // A câmera inicial só vale ao abrir: não recarrega se o link mudar com a janela aberta
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [machineId, nvrId, toast]);

  // Câmera aberta pelo link: rola a lista até ela (em NVR de 64 canais ela pode estar fora da vista)
  useEffect(() => {
    if (rolarPara === null || loading) return;
    document.querySelector(`[data-canal-galeria="${rolarPara}"]`)?.scrollIntoView({ block: "center" });
    setRolarPara(null);
  }, [rolarPara, loading]);

  const atualizarCam = (canal: number, dados: Partial<NvrCamera>) =>
    setCameras(prev => prev.map(c => c.canal === canal ? { ...c, ...dados } : c));

  const recarregarCameras = async (selecionarCanal?: number) => {
    try {
      const res = await api.get<NvrCamera[]>(`/machines/${machineId}/equipamentos/${nvrId}/cameras`, { params: PARAMS_LISTA });
      if (!aliveRef.current) return;
      setCameras(prev => manterFotos(res.data, prev));
      if (selecionarCanal !== undefined) setSelectedCanal(selecionarCanal);
      else if (res.data?.length) setSelectedCanal(atual => atual ?? res.data[0].canal);
    } catch (e) {
      console.error(e);
      toast("Erro ao recarregar câmeras.", "error");
    }
  };

  // Sem câmeras ao abrir: o agente lê o equipamento na hora, sem esperar o backup
  const leitura = useLeituraCameras(machineId, nvrId, {
    semDados: loading ? null : cameras.length === 0,
    podeLer: podeTestar,
    onDados: () => { recarregarCameras(); onDados?.(); },
  });
  const barraLeitura = (
    <BarraLeituraCameras {...leitura} podeLer={podeTestar} onAtualizar={leitura.atualizar} rotulo="Atualizar câmeras" />
  );

  const mapearSituacaoCams = (camsLista: ReturnType<typeof rowsToCameras>, camerasExistentes: NvrCamera[]) => {
    return camsLista.map(c => {
      const nomeLimpo = (c.name || "").trim().toLowerCase();
      const ipLimpo = (c.ip || "").trim();
      const jaExiste = camerasExistentes.some(existente => {
        const exNome = (existente.nome || "").trim().toLowerCase();
        const exIp = (existente.ip || "").trim();
        return (nomeLimpo !== "" && exNome === nomeLimpo) || (ipLimpo !== "" && exIp === ipLimpo);
      });
      return {
        nome: c.name,
        ip: c.ip,
        modelo: c.modelo,
        senha: c.password,
        usuario: c.usuario,
        situacao: (jaExiste ? "atualiza" : "nova") as "nova" | "atualiza",
        pastaGravacao: c.pastaGravacao,
      };
    });
  };

  const mudarOpcaoNomePrevia = (novaOpcao: DigifortNameOption) => {
    if (!previa) return;
    const novosCams = rowsToCameras(previa.linhasBrutas, novaOpcao);
    const camsComSituacao = mapearSituacaoCams(novosCams, cameras);
    setPrevia({
      ...previa,
      opcaoNome: novaOpcao,
      cams: camsComSituacao,
    });
  };

  // Lê CSV/XLSX exportado do Digifort/Defense/NVR e abre prévia antes de importar
  const importarArquivoVms = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    setVmsBusy(true);
    try {
      const rows = await readRowsFromFile(file);
      const temOpcao = planilhaTemNomeEDescricao(rows);
      const cams = rowsToCameras(rows, "descricao");
      if (cams.length === 0) {
        toast("Nenhuma câmera encontrada no arquivo.", "error");
        return;
      }

      const linhas = linhasParaTexto(rows);
      const cabecalhoIdx = linhaDoCabecalho(linhas);
      const colSenhas = colunasDeSenha(linhas, cabecalhoIdx);
      const { nome: exNome, descricao: exDesc } = extrairExemplosNomeEDescricao(rows);

      const camsComSituacao = mapearSituacaoCams(cams, cameras);

      setPrevia({
        gravadores: gravadoresDaPlanilha(rows),
        nomeArquivo: file.name,
        linhas,
        linhasBrutas: rows,
        linhaCabecalho: cabecalhoIdx,
        colunasSenha: colSenhas,
        temOpcaoNomeDescricao: temOpcao,
        opcaoNome: "descricao",
        exemploNome: exNome,
        exemploDescricao: exDesc,
        cams: camsComSituacao,
      });
      setPreviaMostrarSenhas(false);
    } catch (err) {
      toast(erroDaApi(err, "Erro ao ler arquivo."), "error");
    } finally {
      setVmsBusy(false);
    }
  };

  const confirmarImportacaoPrevia = async () => {
    if (!previa) return;
    setVmsBusy(true);
    try {
      const payloadCams = previa.cams.map(c => ({
        nome: c.nome,
        ip: c.ip,
        username: c.usuario || "admin",
        password: c.senha,
        modelo: c.modelo,
        pasta_gravacao: c.pastaGravacao || undefined,
      }));
      await api.post(`/machines/${machineId}/equipamentos/${nvrId}/cameras/import`, {
        cameras: payloadCams,
      });

      try {
        await api.put(`/machines/${machineId}/equipamentos/${nvrId}/planilha`, {
          nome_arquivo: previa.nomeArquivo,
          linha_cabecalho: previa.linhaCabecalho,
          linhas: previa.linhas,
        });
        toast(`Importadas ${payloadCams.length} câmera(s) com sucesso!`, "success");
      } catch (putErr) {
        console.error("Falha ao salvar planilha após importação de câmeras:", putErr);
        toast("Câmeras importadas, mas não foi possível guardar a planilha.", "info");
      }

      setPrevia(null);
      await recarregarCameras();
    } catch (err) {
      toast(erroDaApi(err, "Erro ao importar câmeras."), "error");
    } finally {
      setVmsBusy(false);
    }
  };

  const abrirPlanilhaSalva = async () => {
    setVmsBusy(true);
    try {
      const res = await api.get<PlanilhaVms>(`/machines/${machineId}/equipamentos/${nvrId}/planilha`, {
        params: { mostrar_senhas: false },
      });
      setPlanilhaSalva(res.data);
      setPlanilhaSalvaMostrarSenhas(false);
    } catch (err) {
      const status = (err as { response?: { status?: number } })?.response?.status;
      if (status === 404) {
        toast("Nenhuma planilha importada ainda.", "info");
      } else {
        toast(erroDaApi(err, "Erro ao buscar planilha."), "error");
      }
    } finally {
      setVmsBusy(false);
    }
  };

  const alternarMostrarSenhasPlanilhaSalva = async (novoMostrar: boolean) => {
    setCarregandoPlanilhaSalva(true);
    try {
      const res = await api.get<PlanilhaVms>(`/machines/${machineId}/equipamentos/${nvrId}/planilha`, {
        params: { mostrar_senhas: novoMostrar },
      });
      setPlanilhaSalva(res.data);
      setPlanilhaSalvaMostrarSenhas(novoMostrar);
    } catch (err) {
      toast(erroDaApi(err, "Erro ao atualizar exibição de senhas."), "error");
    } finally {
      setCarregandoPlanilhaSalva(false);
    }
  };

  const removerPlanilhaSalva = async () => {
    if (!(await confirmar({
      title: "Remover planilha salva",
      message: "Tem certeza que deseja remover a planilha salva deste equipamento?",
      confirmLabel: "Remover",
      variant: "danger",
    }))) return;
    setCarregandoPlanilhaSalva(true);
    try {
      await api.delete(`/machines/${machineId}/equipamentos/${nvrId}/planilha`);
      setPlanilhaSalva(null);
      toast("Planilha removida.", "success");
    } catch (err) {
      toast(erroDaApi(err, "Erro ao remover planilha."), "error");
    } finally {
      setCarregandoPlanilhaSalva(false);
    }
  };

  // Apaga a planilha guardada e todas as câmeras da galeria, para importar uma nova do zero
  const limparPlanilha = async () => {
    const total = cameras.length;
    if (!(await confirmar({
      title: "Limpar planilha",
      message: `Limpar a planilha deste equipamento?\n\nIsso apaga a planilha guardada e as ${total} câmera(s) da galeria, ` +
        "com as imagens de referência e da noite. Não dá para desfazer.",
      confirmLabel: "Limpar tudo",
      variant: "danger",
    }))) return;
    setVmsBusy(true);
    try {
      await api.delete(`/machines/${machineId}/equipamentos/${nvrId}/cameras`);
      setPlanilhaSalva(null);
      setSelectedCanal(null);
      toast("Planilha limpa. Importe a nova planilha.", "success");
      await recarregarCameras();
    } catch (err) {
      toast(erroDaApi(err, "Erro ao limpar a planilha."), "error");
    } finally {
      setVmsBusy(false);
    }
  };

  // Copia as câmeras avulsas já cadastradas na máquina (tipo CAMERA) para a galeria deste equipamento
  const sincronizarDaMaquina = async () => {
    setVmsBusy(true);
    try {
      const { data } = await api.post(`/machines/${machineId}/equipamentos/${nvrId}/cameras/import`, { sync_from_machine: true });
      toast(`Sincronizadas ${data.length} câmera(s) da máquina.`, "success");
      await recarregarCameras();
    } catch (err) {
      toast(erroDaApi(err, "Erro ao sincronizar câmeras da máquina."), "error");
    } finally {
      setVmsBusy(false);
    }
  };

  const abrirEdicaoRtsp = (cam?: NvrCamera) => {
    setEditCam({
      canal: cam ? cam.canal : (cameras.length ? Math.max(...cameras.map(c => c.canal)) + 1 : 1),
      nome: cam?.nome || "",
      ip: cam?.ip || "",
      username: cam?.username || "admin",
      password: "",
      modelo: cam?.modelo || "Hikvision",
      canal_rtsp: cam ? String(cam.canal_rtsp ?? "") : "",
    });
  };

  const salvarEdicaoRtsp = async () => {
    if (!editCam) return;
    if (!editCam.nome.trim() || !editCam.ip.trim()) { toast("Informe nome e IP da câmera.", "error"); return; }
    setVmsBusy(true);
    try {
      await api.put(`/machines/${machineId}/equipamentos/${nvrId}/cameras/${editCam.canal}`, {
        nome: editCam.nome, ip: editCam.ip, username: editCam.username || "admin",
        password: editCam.password || undefined, modelo: editCam.modelo,
        canal_rtsp: editCam.canal_rtsp.trim() ? Number(editCam.canal_rtsp) : null,
      });
      toast("Câmera salva.", "success");
      const canalSalvo = editCam.canal;
      setEditCam(null);
      await recarregarCameras(canalSalvo);
    } catch (err) {
      toast(erroDaApi(err, "Erro ao salvar a câmera."), "error");
    } finally {
      setVmsBusy(false);
    }
  };

  // Referência: ao vivo e, com a câmera offline, o quadro mais recente da gravação (agente >= 1.1.6).
  // Retorna null se deu certo, ou a mensagem de erro.
  const capturarReferencia = async (cam: NvrCamera, avisarGravacao = false): Promise<string | null> => {
    try {
      const { data } = await api.post(`/machines/${machineId}/equipamentos/${nvrId}/test-rtsp`, null,
        { params: { canal: cam.canal, modo: "referencia" } });
      if (!data.success || !data.image_base64) return data.error_message || "Falha ao capturar. Verifique se o agente está online.";
      const { data: salvo } = await api.post(`/machines/${machineId}/equipamentos/${nvrId}/cameras/perfect-image`, {
        canal: cam.canal, nome: cam.nome || "", image_base64: data.image_base64,
        origem: data.origem === "gravacao" ? "gravacao" : "ao_vivo", horario: data.horario ?? null,
      });
      if (aliveRef.current) {
        atualizarCam(cam.canal, {
          perfect_image_base64: salvo.perfect_image_base64, tem_imagem_referencia: true, id: salvo.id, perfect_image_hora: salvo.perfect_image_hora,
          tem_imagem_dia: false, day_image_date: null, analise_imagem: salvo.analise_imagem,
        });
        if (avisarGravacao && data.origem === "gravacao") {
          toast(`Câmera sem vídeo ao vivo: referência tirada da gravação de ${fmtDate(data.horario)}.`, "info");
        }
      }
      return null;
    } catch (e) {
      return erroDaApi(e, "Erro ao comunicar com o servidor.");
    }
  };

  // Noite: madrugada (00h-06h) mais recente com gravação, da mais nova para a mais antiga (até 15 dias).
  // Funciona com a câmera offline; o servidor já salva como imagem da noite do canal.
  const capturarNoite = async (cam: NvrCamera): Promise<string | null> => {
    try {
      const { data } = await api.post(`/machines/${machineId}/equipamentos/${nvrId}/test-rtsp`, null,
        { params: { canal: cam.canal, modo: "noite", nome: cam.nome || "" } });
      if (data.success && data.image_base64) {
        const horario = data.horario ?? null;
        if (aliveRef.current) atualizarCam(cam.canal, {
          night_image_base64: data.image_base64, tem_imagem_noite: true, night_image_date: horario,
          captura_status: "OK", captura_motivo: undefined, captura_horario: horario,
        });
        return null;
      }
      const motivo = data.error_message || "Não foi possível capturar a imagem da noite.";
      if (aliveRef.current) atualizarCam(cam.canal, { captura_status: "FALHA", captura_motivo: motivo });
      return motivo;
    } catch (e) {
      return erroDaApi(e, "Erro ao comunicar com o servidor.");
    }
  };

  // Teste ao vivo: a imagem só aparece nesta tela, não é gravada como referência nem como noite
  const testarAoVivo = async (cam: NvrCamera) => {
    setTestandoAoVivo(true);
    const hora = new Date().toLocaleTimeString("pt-BR");
    try {
      const { data } = await api.post(`/machines/${machineId}/equipamentos/${nvrId}/test-rtsp`, null,
        { params: { canal: cam.canal, modo: "ao_vivo" } });
      if (!aliveRef.current) return;
      setAoVivo(data.success && data.image_base64
        ? { canal: cam.canal, imagem: data.image_base64, hora }
        : { canal: cam.canal, erro: data.error_message || "Falha ao capturar. Verifique se o agente está online.", hora });
    } catch (e) {
      if (aliveRef.current) setAoVivo({ canal: cam.canal, erro: erroDaApi(e, "Erro ao comunicar com o servidor."), hora });
    } finally {
      if (aliveRef.current) setTestandoAoVivo(false);
    }
  };

  const capturarUma = async (tipo: Tipo, cam: NvrCamera) => {
    setOcupado({ tipo, canal: cam.canal });
    const erro = tipo === "ref" ? await capturarReferencia(cam, true) : await capturarNoite(cam);
    if (!aliveRef.current) return;
    if (erro) toast(erro, "error");
    else if (tipo === "noite") {
      toast("Imagem da noite capturada.", "success");
      if (isVms && foraDaJanelaNoite()) toast(AVISO_FORA_DA_NOITE, "info");
    }
    setOcupado(null);
  };

  const enviarArquivo = async (file: File, cam: NvrCamera) => {
    if (!file.type.startsWith("image/")) { toast("Selecione um arquivo de imagem (JPG, PNG...).", "error"); return; }
    if (file.size > MAX_UPLOAD_BYTES) { toast("Imagem muito grande (máximo 20 MB).", "error"); return; }
    setOcupado({ tipo: "upload", canal: cam.canal });
    try {
      const image_base64 = await imagemParaJpegBase64(file);
      const { data } = await api.post(`/machines/${machineId}/equipamentos/${nvrId}/cameras/perfect-image`,
        { canal: cam.canal, nome: cam.nome || "", image_base64, origem: "arquivo" });
      if (aliveRef.current) {
        atualizarCam(cam.canal, {
          perfect_image_base64: data.perfect_image_base64, tem_imagem_referencia: true, id: data.id, perfect_image_hora: data.perfect_image_hora,
          tem_imagem_dia: false, day_image_date: null, analise_imagem: data.analise_imagem,
        });
        toast("Imagem de referência enviada.", "success");
      }
    } catch (e) {
      if (aliveRef.current) toast(erroDaApi(e, "Erro ao enviar a imagem."), "error");
    }
    if (aliveRef.current) setOcupado(null);
  };

  // Lote: só as câmeras sem imagem (padrão) ou todas; uma por vez, com cancelamento
  const executarLote = async (tipo: Tipo, somenteFaltantes: boolean) => {
    const alvo = cameras.filter(c => !somenteFaltantes || !temImagem(c, tipo));
    if (alvo.length === 0) { toast(`Todas as câmeras já têm ${TIPO_LABEL[tipo]}.`, "info"); return; }
    const tempo = tipo === "ref"
      ? "Leva cerca de 15 a 20 s por câmera (câmeras offline usam a gravação e podem levar até 2 min)."
      : isVms
        ? `Captura ao vivo por RTSP.${foraDaJanelaNoite() ? `
${AVISO_FORA_DA_NOITE}` : ""}`
        : "Busca na gravação: pode levar até 2 min por câmera.";
    const oque = somenteFaltantes ? `das ${alvo.length} câmera(s) sem ${TIPO_LABEL[tipo]}` : `de TODAS as ${alvo.length} câmera(s), substituindo as atuais`;
    if (!(await confirmar({
      title: "Capturar imagens",
      message: `Capturar a ${TIPO_LABEL[tipo]} ${oque}?\n${tempo}`,
      confirmLabel: "Capturar",
      variant: somenteFaltantes ? "info" : "warning",
    }))) return;

    cancelLote.current = false;
    const falhas: string[] = [];
    for (let i = 0; i < alvo.length; i++) {
      if (cancelLote.current || !aliveRef.current) break;
      const cam = alvo[i];
      setLote({ tipo, done: i, total: alvo.length, atual: nomeCam(cam), falhas: [...falhas], fim: false });
      setOcupado({ tipo, canal: cam.canal });
      const erro = tipo === "ref" ? await capturarReferencia(cam) : await capturarNoite(cam);
      if (!aliveRef.current) return;
      if (erro) falhas.push(`${nomeCam(cam)}: ${erro}`);
      setLote({ tipo, done: i + 1, total: alvo.length, atual: "", falhas: [...falhas], fim: false });
    }
    if (!aliveRef.current) return;
    setOcupado(null);
    setLote(l => l && { ...l, fim: true });
  };

  const alternarVerificacao = async () => {
    const nova = !verificacao;
    if (nova && !(await confirmar({
      title: "Verificação diária das imagens",
      message: "Todo dia o agente vai buscar na gravação:\n" +
        "• a imagem do dia das câmeras com referência ideal, no mesmo horário em que a referência foi tirada;\n" +
        "• a imagem da noite das câmeras com referência noturna.\n\n" +
        "O servidor compara cada uma com a sua referência (sujeira, teia, embaçamento, mato, câmera virada) e mostra o " +
        "resultado aqui. Por enquanto não envia aviso nem abre chamado. Precisa do agente 1.2.3 ou mais novo.",
      confirmLabel: "Ligar",
      variant: "info",
    }))) return;
    setSalvandoVerificacao(true);
    try {
      const { data } = await api.put(`/machines/${machineId}/equipamentos/${nvrId}/analise-imagem`, { ativa: nova });
      if (!aliveRef.current) return;
      setVerificacao(!!data.ativa);
      toast(data.ativa ? "Verificação diária das imagens ligada." : "Verificação diária das imagens desligada.", "success");
      onDados?.();
    } catch (e) {
      if (aliveRef.current) toast(erroDaApi(e, "Erro ao salvar."), "error");
    } finally {
      if (aliveRef.current) setSalvandoVerificacao(false);
    }
  };

  // Fotos (referência e noite) da câmera selecionada: a lista vem sem elas; busca só as que faltam.
  // Não cancela ao trocar de câmera: a foto que chegar fica guardada para quando ela for selecionada de novo.
  const [fotoErro, setFotoErro] = useState<number | null>(null);
  const pedindoFoto = useRef(new Set<number>());
  const camFoto = cameras.find(c => c.canal === selectedCanal);
  const semFotoRef = !!camFoto?.tem_imagem_referencia && !camFoto.perfect_image_base64;
  const semFotoNoite = !!camFoto?.tem_imagem_noite && !camFoto.night_image_base64;
  useEffect(() => {
    if (!camFoto || (!semFotoRef && !semFotoNoite)) return;
    const canal = camFoto.canal;
    if (pedindoFoto.current.has(canal)) return;
    pedindoFoto.current.add(canal);
    setFotoErro(e => (e === canal ? null : e));
    const tipo = semFotoRef && semFotoNoite ? "as_duas" : semFotoRef ? "referencia" : "noite";
    api.get(`/machines/${machineId}/equipamentos/${nvrId}/cameras/${canal}/imagem`, { params: { tipo } })
      .then(({ data }) => {
        if (!aliveRef.current) return;
        // Uma captura feita enquanto a foto baixava vale mais que a foto baixada
        setCameras(prev => prev.map(c => c.canal !== canal ? c : {
          ...c,
          perfect_image_base64: c.perfect_image_base64 || data.perfect_image_base64 || null,
          night_image_base64: c.night_image_base64 || data.night_image_base64 || null,
        }));
      })
      .catch(() => { if (aliveRef.current) setFotoErro(canal); })
      .finally(() => { pedindoFoto.current.delete(canal); });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [camFoto?.canal, semFotoRef, semFotoNoite, machineId, nvrId]);
  const textoSemFoto = (falta: boolean, canal: number, padrao: string) =>
    falta ? (fotoErro === canal ? "Não foi possível carregar a imagem." : "Carregando imagem...") : padrao;

  // Imagens da verificação (referência noturna e imagem do dia) da câmera selecionada: só quando existem
  const camVerif = cameras.find(c => c.canal === selectedCanal);
  const precisaImgs = !!camVerif && (!!camVerif.tem_referencia_noite || !!camVerif.tem_imagem_dia);
  const chaveVerif = camVerif ? `${camVerif.canal}|${camVerif.referencia_noite_date ?? ""}|${camVerif.day_image_date ?? ""}` : "";
  useEffect(() => {
    if (!camVerif || !precisaImgs) { setImgsVerif(null); return; }
    let cancelado = false;
    const canal = camVerif.canal;
    api.get(`/machines/${machineId}/equipamentos/${nvrId}/cameras/${canal}/imagem`, { params: { tipo: "verificacao" } })
      .then(({ data }) => {
        if (!cancelado) setImgsVerif({ canal, refNoite: data.referencia_noite_base64, dia: data.day_image_base64 });
      })
      .catch(() => { if (!cancelado) setImgsVerif({ canal }); });
    return () => { cancelado = true; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [chaveVerif, precisaImgs, machineId, nvrId]);

  const definirReferenciaNoite = async (cam: NvrCamera, remover: boolean) => {
    if (remover && !(await confirmar({
      title: "Remover referência noturna",
      message: `Remover a referência noturna de ${nomeCam(cam)}? A imagem da noite deixa de ser comparada.`,
      confirmLabel: "Remover",
      variant: "danger",
    }))) return;
    setRefNoiteOcupada(true);
    try {
      const { data } = await api.post(`/machines/${machineId}/equipamentos/${nvrId}/cameras/referencia-noite`,
        { canal: cam.canal, remover });
      if (!aliveRef.current) return;
      atualizarCam(cam.canal, {
        tem_referencia_noite: data.tem_referencia_noite, referencia_noite_date: data.referencia_noite_date,
        analise_imagem: data.analise_imagem,
      });
      toast(remover ? "Referência noturna removida." : "Imagem da noite definida como referência noturna.", "success");
    } catch (e) {
      if (aliveRef.current) toast(erroDaApi(e, "Erro ao salvar a referência noturna."), "error");
    } finally {
      if (aliveRef.current) setRefNoiteOcupada(false);
    }
  };

  const selectedCam = cameras.find(c => c.canal === selectedCanal);
  const faltaRef = cameras.filter(c => !temImagem(c, "ref")).length;
  const faltaNoite = cameras.filter(c => !temImagem(c, "noite")).length;
  const alertasVerif = cameras.filter(comAlerta).length;
  const casaFiltro: Record<Filtro, (c: NvrCamera) => boolean> = {
    todas: () => true,
    offline: c => c.status_comunicacao === "OFFLINE",
    sem_gravacao: c => c.status_comunicacao === "ONLINE" && situacaoGravacao(c).gravacao === "SEM_GRAVACAO",
    sem_gravacao_prolongada: c => c.status_comunicacao === "ONLINE" && situacaoGravacao(c).gravacao === "SEM_GRAVACAO_PROLONGADA",
    sem_ref: c => !temImagem(c, "ref"),
    sem_noite: c => !temImagem(c, "noite"),
    verificacao: comAlerta,
  };
  const doFiltro = cameras.filter(casaFiltro[filtro]);
  // Pesquisa: nome, canal, IP, modelo, pasta de gravação e estado (online/offline, com/sem imagem)
  const visiveis = doFiltro.filter(c => casaBusca(busca, [
    nomeCam(c), `canal ${c.canal}`, c.canal_rtsp ? `canal ${c.canal_rtsp}` : null, c.ip, c.modelo, c.pasta_gravacao,
    c.status_comunicacao, c.status_comunicacao === "OFFLINE" ? "offline" : c.status_comunicacao === "ONLINE" ? "online" : null,
    c.ip_compartilhado ? "ip compartilhado" : null, temImagem(c, "ref") ? "com referencia" : "sem referencia",
    situacaoGravacao(c).gravacao?.replace(/_/g, " "), c.gravacao?.pasta_gravacao,
    temImagem(c, "noite") ? "com noite" : "sem noite", c.captura_status === "FALHA" ? "falha captura" : null,
  ]));
  const travado = ocupado !== null || (lote !== null && !lote.fim);
  const loteAndando = lote !== null && !lote.fim;
  // Painel de capturas/importação: fechado por padrão; fica aberto enquanto um lote de capturas roda
  const painelFerramentas = ferramentas || loteAndando;

  // Função (não componente): manter o <details> aberto entre as renderizações do lote
  const grupoLote = (tipo: Tipo, icone: React.ReactNode, titulo: string, falta: number, ajuda: string) => {
    const total = cameras.length;
    const meu = lote?.tipo === tipo ? lote : null;
    return (
      <div key={tipo} style={{ flex: 1, minWidth: 260, border: "1px solid var(--border)", borderRadius: 8, padding: "12px 14px", background: "var(--surface)" }}>
        <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 6 }}>
          {icone}
          <span style={{ fontWeight: 700, fontSize: 13 }}>{titulo}</span>
          <span style={{ marginLeft: "auto", fontSize: 12, color: falta ? "var(--warn)" : "var(--ok)", fontWeight: 600 }}>
            {total - falta}/{total} com imagem
          </span>
        </div>
        <div style={{ fontSize: 11, color: "var(--text-muted)", marginBottom: 10 }}>{ajuda}</div>
        {meu && !meu.fim ? (
          <>
            <div style={{ fontSize: 12, marginBottom: 6 }}>Capturando {meu.done + (meu.atual ? 1 : 0)}/{meu.total}{meu.atual ? ` — ${meu.atual}` : ""}…</div>
            <div style={{ height: 6, background: "var(--border)", borderRadius: 3, overflow: "hidden", marginBottom: 8 }}>
              <div style={{ width: `${(meu.done / meu.total) * 100}%`, height: "100%", background: "var(--primary)", transition: "width 0.3s" }} />
            </div>
            <button className="btn btn-secondary" style={{ width: "100%", justifyContent: "center" }}
              onClick={() => { cancelLote.current = true; }}>
              Cancelar (termina a câmera atual)
            </button>
          </>
        ) : (
          <div style={{ display: "flex", gap: 8 }}>
            <button className="btn btn-primary" style={{ flex: 1, justifyContent: "center" }} disabled={travado || falta === 0}
              onClick={() => executarLote(tipo, true)} title={`Captura só as câmeras que ainda não têm ${TIPO_LABEL[tipo]}`}>
              {falta === 0 ? "Nenhuma faltando" : `Capturar faltantes (${falta})`}
            </button>
            <button className="btn btn-secondary" disabled={travado || total === 0}
              onClick={() => executarLote(tipo, false)} title={`Captura de novo a ${TIPO_LABEL[tipo]} de todas as câmeras`}>
              Todas
            </button>
          </div>
        )}
        {meu?.fim && (
          <div style={{ fontSize: 12, marginTop: 8, color: meu.falhas.length ? "var(--err)" : "var(--ok)" }}>
            {meu.done < meu.total ? `Cancelado: ${meu.done} de ${meu.total} processada(s). ` : ""}
            {meu.done - meu.falhas.length} capturada(s){meu.falhas.length ? `, ${meu.falhas.length} com falha` : ""}.
            {meu.falhas.length > 0 && (
              <details style={{ marginTop: 4, color: "var(--text-muted)" }}>
                <summary style={{ cursor: "pointer" }}>Ver falhas</summary>
                <ul style={{ margin: "4px 0 0", paddingLeft: 16, maxHeight: 120, overflowY: "auto" }}>
                  {meu.falhas.map((f, i) => <li key={i}>{f}</li>)}
                </ul>
              </details>
            )}
          </div>
        )}
      </div>
    );
  };

  const filtros: { id: Filtro; label: string; n: number }[] = [
    { id: "todas", label: "Todas", n: cameras.length },
    { id: "offline", label: "Offline", n: cameras.filter(casaFiltro.offline).length },
    ...([["sem_gravacao", "Sem gravação hoje"], ["sem_gravacao_prolongada", "Sem gravação há 5+ dias"]] as [Filtro, string][])
      .map(([id, label]) => ({ id, label, n: cameras.filter(casaFiltro[id]).length }))
      .filter(f => f.n > 0 || f.id === filtro),
    { id: "sem_ref", label: "Sem referência", n: faltaRef },
    { id: "sem_noite", label: "Sem noite", n: faltaNoite },
    ...(verificacao || alertasVerif ? [{ id: "verificacao" as Filtro, label: "Alerta na verificação", n: alertasVerif }] : []),
  ];

  const botoesImportacaoVms = (
    <>
      <input ref={vmsFileInput} type="file" accept=".csv,.xls,.xlsx" style={{ display: "none" }} onChange={importarArquivoVms} />
      <button className="btn btn-secondary btn-sm" disabled={vmsBusy} onClick={() => vmsFileInput.current?.click()}
        style={{ display: "flex", alignItems: "center", gap: 6 }} title="Lê a planilha exportada do Digifort/Defense e grava as câmeras na galeria">
        <Upload size={13} /> Importar CSV/XLSX
      </button>
      <button className="btn btn-secondary btn-sm" disabled={vmsBusy} onClick={abrirPlanilhaSalva}
        style={{ display: "flex", alignItems: "center", gap: 6 }} title="Mostra a última planilha importada nesta galeria">
        <FileSpreadsheet size={13} /> Planilha importada
      </button>
      <button className="btn btn-secondary btn-sm" disabled={vmsBusy} onClick={limparPlanilha}
        style={{ display: "flex", alignItems: "center", gap: 6, color: "var(--danger)" }}
        title="Apaga a planilha guardada e todas as câmeras desta galeria, para importar uma nova do zero">
        <Trash2 size={13} /> Limpar planilha
      </button>
      <button className="btn btn-secondary btn-sm" disabled={vmsBusy} onClick={sincronizarDaMaquina}
        style={{ display: "flex", alignItems: "center", gap: 6 }} title={eqTipo === "DEFENSE"
          ? "Copia as câmeras avulsas já cadastradas na máquina e traz as que o Defense lista e ainda não estão na galeria (ex.: canais de DVR/NVR)"
          : "Copia as câmeras avulsas já cadastradas na máquina para esta galeria"}>
        <RefreshCw size={13} /> Sincronizar da Máquina
      </button>
      <button className="btn btn-secondary btn-sm" disabled={vmsBusy} onClick={() => abrirEdicaoRtsp()}
        style={{ display: "flex", alignItems: "center", gap: 6 }} title="Adiciona uma câmera manualmente">
        <Plus size={13} /> Câmera
      </button>
    </>
  );

  return (
    <>
      <Modal title={`Galeria e Gravações: ${nvrName}`} onClose={onClose} cheia>
        {loading ? (
          <div style={{ padding: 40, textAlign: "center" }}>Carregando galeria...</div>
        ) : cameras.length === 0 ? (
          <div style={{ padding: 40, textAlign: "center", color: "var(--text-muted)" }}>
            <div style={{ marginBottom: 20, textAlign: "left" }}>{barraLeitura}</div>
            {isVms ? (
              <>
                <div style={{ marginBottom: 16 }}>Nenhuma câmera ainda. Importe a planilha do equipamento, sincronize da máquina ou atualize as câmeras.</div>
                {!somenteLeitura && <div style={{ display: "flex", gap: 8, justifyContent: "center", flexWrap: "wrap" }}>{botoesImportacaoVms}</div>}
              </>
            ) : leitura.emAndamento ? "A lista de câmeras aparece aqui em instantes." : "Nenhuma câmera lida neste NVR ainda."}
          </div>
        ) : (
          <div style={celular ? { display: "flex", flexDirection: "column", margin: "0 -16px -16px" } : { display: "flex", flexDirection: "column", flex: 1, minHeight: 0, margin: "0 -24px -24px", borderTop: "1px solid var(--border)" }}>
            {/* Uma linha só: leitura das câmeras, resumo das capturas e o botão que abre capturas/importação (fechado
                por padrão, para a câmera e a gravação ficarem com o espaço da janela) */}
            {mostrarLista && (
              <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap", padding: "8px 16px", borderBottom: "1px solid var(--border)", background: "var(--surface-50)" }}>
                {!somenteLeitura && (
                  <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap", fontSize: 12 }}>
                    <span style={resumoChip(faltaRef > 0)} title="Câmeras com referência ideal"><Image size={12} /> Referência {cameras.length - faltaRef}/{cameras.length}</span>
                    {podeNoite && <span style={resumoChip(faltaNoite > 0)} title="Câmeras com imagem da noite"><Moon size={12} /> Noite {cameras.length - faltaNoite}/{cameras.length}</span>}
                    <span style={resumoChip(alertasVerif > 0)} title="Verificação diária das imagens"><ScanEye size={12} /> Verificação {verificacao ? "ligada" : "desligada"}{alertasVerif > 0 ? ` (${alertasVerif} alerta${alertasVerif > 1 ? "s" : ""})` : ""}</span>
                    {loteAndando && <span style={{ color: "var(--primary)", fontWeight: 600 }}>Capturando {lote!.done + (lote!.atual ? 1 : 0)}/{lote!.total}…</span>}
                    <button className="btn btn-secondary btn-sm" onClick={() => setFerramentas(v => !v)} aria-expanded={painelFerramentas}
                      style={{ display: "flex", alignItems: "center", gap: 6 }}>
                      {painelFerramentas ? <ChevronUp size={13} /> : <ChevronDown size={13} />} Capturas{isVms ? " e importação" : " e verificação"}
                    </button>
                  </div>
                )}
                {(podeTestar || leitura.emAndamento) && <div style={{ flex: "1 1 260px", minWidth: 0 }}>{barraLeitura}</div>}
              </div>
            )}
            {isVms && !somenteLeitura && mostrarLista && painelFerramentas && (
              <div style={{ display: "flex", gap: 8, flexWrap: "wrap", padding: "10px 16px", borderBottom: "1px solid var(--border)", background: "var(--surface-50)" }}>
                {botoesImportacaoVms}
              </div>
            )}
            {/* Ações em lote */}
            {!somenteLeitura && mostrarLista && painelFerramentas && (
              <div style={{ display: "flex", gap: 12, flexWrap: "wrap", padding: "14px 16px", borderBottom: "1px solid var(--border)", background: "var(--surface-50)" }}>
                {grupoLote("ref", <Image size={15} color="#10b981" />, "Referência ideal", faltaRef,
                  "Anexada no e-mail quando a câmera fica offline. Ao vivo; câmera offline usa a gravação mais recente.")}
                {podeNoite && grupoLote("noite", <Moon size={15} color="var(--primary)" />, "Imagem da noite", faltaNoite,
                  "Madrugada (00h–06h) mais recente com gravação, até 15 dias. Não roda mais durante o backup.")}
                <div style={{ flex: 1, minWidth: 260, border: "1px solid var(--border)", borderRadius: 8, padding: "12px 14px", background: "var(--surface)" }}>
                  <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 6 }}>
                    <ScanEye size={15} color="#f59e0b" />
                    <span style={{ fontWeight: 700, fontSize: 13 }}>Verificação diária das imagens</span>
                    <span style={{ marginLeft: "auto", fontSize: 12, fontWeight: 600, color: verificacao ? "var(--ok)" : "var(--text-muted)" }}>
                      {verificacao ? "Ligada" : "Desligada"}
                    </span>
                  </div>
                  <div style={{ fontSize: 11, color: "var(--text-muted)", marginBottom: 10 }}>
                    Compara todo dia a imagem do dia com a referência ideal e a da noite com a referência noturna
                    (sujeira, teia, mato, câmera virada). Por enquanto só mostra o resultado aqui.
                  </div>
                  <button className={verificacao ? "btn btn-secondary" : "btn btn-primary"} style={{ width: "100%", justifyContent: "center" }}
                    disabled={salvandoVerificacao} onClick={alternarVerificacao}>
                    {salvandoVerificacao ? "Salvando..." : verificacao ? "Desligar" : "Ligar"}
                  </button>
                  {alertasVerif > 0 && (
                    <div style={{ fontSize: 12, marginTop: 8, color: "var(--warn)" }}>{alertasVerif} câmera(s) com alerta na verificação.</div>
                  )}
                </div>
              </div>
            )}

            <div style={{ display: "flex", flex: 1, minHeight: 0 }}>
              {/* Lateral: canais */}
              {mostrarLista && (
                <div style={{ width: celular ? "100%" : 270, borderRight: celular ? "none" : "1px solid var(--border)", display: "flex", flexDirection: "column", background: "var(--surface-50)" }}>
                  <div style={{ padding: "10px 10px 0" }}>
                    <CampoBusca valor={busca} onChange={setBusca} largura="100%" achados={visiveis.length} total={doFiltro.length}
                      placeholder="Pesquisar nome, canal, IP, modelo, pasta, offline..." />
                  </div>
                  <div style={{ display: "flex", gap: 4, padding: "8px 10px 8px", flexWrap: "wrap" }}>
                    {filtros.map(f => (
                      <button key={f.id} onClick={() => setFiltro(f.id)} style={{
                        fontSize: 11, fontWeight: 600, padding: "4px 8px", borderRadius: 999, cursor: "pointer",
                        border: `1px solid ${filtro === f.id ? "var(--primary)" : "var(--border)"}`,
                        background: filtro === f.id ? "var(--accent-soft)" : "transparent",
                        color: filtro === f.id ? "var(--primary-dark)" : "var(--text-muted)",
                      }}>{f.label} ({f.n})</button>
                    ))}
                  </div>
                  <div style={{ overflowY: "auto", flex: 1 }}>
                    {visiveis.length === 0 && (
                      <div style={{ padding: 16, fontSize: 12, color: "var(--text-muted)" }}>{busca ? "Nenhuma câmera encontrada nesta pesquisa." : "Nenhuma câmera neste filtro."}</div>
                    )}
                    {visiveis.map(cam => {
                      const isSelected = selectedCanal === cam.canal;
                      const capturando = ocupado?.canal === cam.canal;
                      return (
                        <div key={cam.canal} {...propsClicavel(() => { setSelectedCanal(cam.canal); setDetalheCelular(true); })}
                          data-canal-galeria={cam.canal}
                          aria-current={isSelected ? "true" : undefined}
                          style={{
                            padding: "10px 14px", cursor: "pointer", display: "flex", gap: 10,
                            background: isSelected ? "var(--primary-light)" : "transparent",
                            borderLeft: `4px solid ${isSelected ? "var(--primary)" : "transparent"}`,
                          }}
                          onMouseEnter={e => { if (!isSelected) e.currentTarget.style.background = "var(--surface-hover)"; }}
                          onMouseLeave={e => { if (!isSelected) e.currentTarget.style.background = "transparent"; }}>
                          <Video size={15} color={isSelected ? "var(--primary)" : "var(--text-muted)"} style={{ marginTop: 2, flexShrink: 0 }} />
                          <div style={{ minWidth: 0 }}>
                            <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
                              <span style={{ fontWeight: isSelected ? 600 : 500, fontSize: 13, color: isSelected ? "var(--primary-dark)" : "var(--text)", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                                {nomeCam(cam)}
                              </span>
                              {cam.ip_compartilhado && !cam.canal_rtsp && (
                                <span
                                  className="badge warn"
                                  title="As imagens desta câmera podem estar trocadas com as de outras do mesmo IP. Edite a câmera, informe o canal dela no equipamento e capture de novo."
                                  style={{ display: "inline-flex", alignItems: "center", gap: 4, fontSize: 10, padding: "1px 6px" }}
                                >
                                  <AlertTriangle size={12} style={{ flexShrink: 0 }} /> IP compartilhado: informe o canal
                                </span>
                              )}
                              {cam.ip_compartilhado && cam.canal_rtsp && (
                                <span className="text-xs text-muted" style={{ fontSize: 10 }}>canal {cam.canal_rtsp} do equipamento</span>
                              )}
                            </div>
                            {isVms && (
                              <div style={{ fontSize: 11, color: "var(--text-muted)", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                                {cam.ip || "sem IP"}{cam.modelo ? ` · ${cam.modelo}` : ""}
                              </div>
                            )}
                            <div style={{ display: "flex", gap: 4, marginTop: 4, flexWrap: "wrap", alignItems: "center" }}>
                              <Chip ok={temImagem(cam, "ref")} label="REF" title={temImagem(cam, "ref") ? "Tem imagem de referência" : "Sem imagem de referência: não é anexada no e-mail se a câmera ficar offline"} />
                              <Chip ok={temImagem(cam, "noite")} label="NOITE" title={temImagem(cam, "noite") ? `Imagem da noite de ${fmtDate(cam.night_image_date)}` : (cam.captura_motivo || "Sem imagem da noite")} />
                              {comAlerta(cam) && (
                                <span title={[...(cam.analise_imagem?.dia?.motivos || []), ...(cam.analise_imagem?.noite?.motivos || [])].join("\n")}
                                  style={{ fontSize: 10, fontWeight: 700, padding: "1px 6px", borderRadius: 4, background: "var(--warn-bg)", color: "var(--warn)" }}>
                                  VERIFICAR IMAGEM
                                </span>
                              )}
                              {cam.status_comunicacao === "OFFLINE" && (
                                <>
                                  <span style={{ fontSize: 10, fontWeight: 700, padding: "1px 6px", borderRadius: 4, background: "var(--err-bg)", color: "var(--err)" }}>OFFLINE</span>
                                  {cam.offline_segundos != null && (
                                    <span style={{ fontSize: 10, color: "var(--err)" }}>
                                      {fmtOfflineHa(cam.offline_segundos, cam.offline_aprox)}
                                    </span>
                                  )}
                                </>
                              )}
                              {capturando && <span style={{ fontSize: 10, color: "var(--primary)" }}>capturando…</span>}
                            </div>
                          </div>
                        </div>
                      );
                    })}
                  </div>
                </div>
              )}

              {/* Detalhe da câmera */}
              {mostrarDetalhe && (
                <div style={{ flex: 1, minWidth: 0, padding: celular ? 16 : 24, overflowY: "auto", background: "var(--background)" }}>
                  {celular && (
                    <button className="btn btn-secondary" onClick={() => setDetalheCelular(false)}
                      style={{ marginBottom: 14, display: "flex", alignItems: "center", gap: 6 }}>
                      <ArrowLeft size={15} /> Voltar à lista
                    </button>
                  )}
                  {selectedCam ? (
                    <>
                      <div style={{ display: "flex", alignItems: "center", gap: 10, borderBottom: "1px solid var(--border)", paddingBottom: 14, marginBottom: 20, flexWrap: "wrap" }}>
                        <h2 style={{ fontSize: celular ? 18 : 22, fontWeight: 700, margin: 0, overflowWrap: "anywhere" }}>{nomeCam(selectedCam)}</h2>
                        <span style={{ fontSize: 12, color: "var(--text-muted)" }}>Canal {selectedCam.canal}</span>
                        {isVms && (
                          <span style={{ fontSize: 12, color: "var(--text-muted)", fontFamily: "monospace" }}>
                            {selectedCam.ip || "sem IP"}{selectedCam.modelo ? ` · ${selectedCam.modelo}` : ""}
                          </span>
                        )}
                        {selectedCam.ip_compartilhado && !selectedCam.canal_rtsp && (
                          <span
                            className="badge warn"
                            title="As imagens desta câmera podem estar trocadas com as de outras do mesmo IP. Edite a câmera, informe o canal dela no equipamento e capture de novo."
                            style={{ display: "inline-flex", alignItems: "center", gap: 4 }}
                          >
                            <AlertTriangle size={12} style={{ flexShrink: 0 }} /> IP compartilhado: informe o canal
                          </span>
                        )}
                        {selectedCam.ip_compartilhado && selectedCam.canal_rtsp && (
                          <span className="text-xs text-muted">canal {selectedCam.canal_rtsp} do equipamento</span>
                        )}
                        {selectedCam.status_comunicacao === "OFFLINE" && (
                          <>
                            <span className="badge err">OFFLINE</span>
                            {selectedCam.offline_segundos != null && (
                              <span style={{ fontSize: 12, color: "var(--err)" }}>
                                {fmtOfflineHa(selectedCam.offline_segundos, selectedCam.offline_aprox)}
                              </span>
                            )}
                          </>
                        )}
                        {isVms && !somenteLeitura && (
                          <button className="btn btn-secondary btn-sm" onClick={() => abrirEdicaoRtsp(selectedCam)}
                            style={{ marginLeft: "auto", display: "flex", alignItems: "center", gap: 6 }}>
                            <Edit2 size={13} /> Editar Câmera
                          </button>
                        )}
                      </div>

                      <input ref={fileInput} type="file" accept="image/*" style={{ display: "none" }}
                        onChange={e => {
                          const f = e.target.files?.[0];
                          e.target.value = ""; // permite escolher o mesmo arquivo de novo
                          if (f) enviarArquivo(f, selectedCam);
                        }} />

                      {podeTestar && (
                        <div style={{ marginBottom: 20, padding: "12px 14px", border: "1px solid var(--border)", borderRadius: 8, background: "var(--surface)" }}>
                          <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
                            <button className="btn btn-secondary" disabled={travado || testandoAoVivo} onClick={() => testarAoVivo(selectedCam)}
                              title="Pede ao agente um quadro ao vivo da câmera agora. É só um teste: a imagem não é salva."
                              style={{ display: "flex", gap: 6, alignItems: "center" }}>
                              <Camera size={15} /> {testandoAoVivo ? "Capturando..." : "Testar ao vivo"}
                            </button>
                            <span style={{ fontSize: 12, color: "var(--text-muted)" }}>Captura um quadro de agora para conferir a câmera. Não é salvo.</span>
                          </div>
                          {aoVivo && aoVivo.canal === selectedCam.canal && (
                            <div style={{ marginTop: 12 }}>
                              {aoVivo.imagem ? (
                                <CameraImagePanel
                                  dotColor="var(--accent)"
                                  label={`AO VIVO — ${aoVivo.hora} (teste, não salvo)`}
                                  base64={aoVivo.imagem}
                                  alt="Ao vivo"
                                  emptyText=""
                                  onZoom={src => setZoomImage({ src, title: `${nomeCam(selectedCam)} - AO VIVO ${aoVivo.hora}` })}
                                />
                              ) : (
                                <div style={{ fontSize: 13, color: "var(--err)" }}>Teste das {aoVivo.hora}: {aoVivo.erro}</div>
                              )}
                            </div>
                          )}
                        </div>
                      )}

                      {/* Fotos e, ao lado (abaixo, em tela estreita), a gravação da câmera */}
                      <div style={{ display: "flex", gap: 24, flexWrap: "wrap", alignItems: "flex-start" }}>
                      <div style={{ flex: "3 1 440px", minWidth: 0, display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 220px), 1fr))", gap: 24 }}>
                        <div>
                          <CameraImagePanel
                            dotColor="#10b981"
                            label="REFERÊNCIA IDEAL"
                            base64={selectedCam.perfect_image_base64}
                            alt="Referência"
                            emptyText={textoSemFoto(semFotoRef, selectedCam.canal, "Sem imagem de referência")}
                            onZoom={src => setZoomImage({ src, title: `${nomeCam(selectedCam)} - REFERÊNCIA IDEAL` })}
                          />
                          {!somenteLeitura && (
                            <div style={{ display: "flex", gap: 8, marginTop: 10, flexWrap: "wrap" }}>
                              <button className="btn btn-primary" disabled={travado} onClick={() => capturarUma("ref", selectedCam)}
                                title="Imagem ao vivo; se a câmera estiver offline, usa a gravação mais recente"
                                style={{ display: "flex", gap: 6, alignItems: "center" }}>
                                <Image size={15} />
                                {ocupado?.tipo === "ref" && ocupado.canal === selectedCam.canal ? "Capturando..." : "Capturar"}
                              </button>
                              <button className="btn btn-secondary" disabled={travado} onClick={() => fileInput.current?.click()}
                                title="Enviar uma imagem do computador como referência deste canal"
                                style={{ display: "flex", gap: 6, alignItems: "center" }}>
                                <Upload size={15} />
                                {ocupado?.tipo === "upload" && ocupado.canal === selectedCam.canal ? "Enviando..." : "Enviar imagem"}
                              </button>
                            </div>
                          )}
                        </div>

                        <div>
                          <CameraImagePanel
                            dotColor="var(--primary)"
                            label={selectedCam.night_image_date ? `NOITE — ${fmtDate(selectedCam.night_image_date)}` : "IMAGEM DA NOITE"}
                            base64={selectedCam.night_image_base64}
                            alt="Noite"
                            emptyText={textoSemFoto(semFotoNoite, selectedCam.canal, selectedCam.captura_motivo || "Sem imagem da noite")}
                            onZoom={src => setZoomImage({ src, title: `${nomeCam(selectedCam)} - NOITE` })}
                          />
                          {podeNoite && (
                            <div style={{ display: "flex", gap: 8, marginTop: 10, flexWrap: "wrap" }}>
                              <button className="btn btn-primary" disabled={travado} onClick={() => capturarUma("noite", selectedCam)}
                                title={isVms ? "Captura um frame ao vivo da câmera (stream principal)." : "Busca a madrugada (00h–06h) mais recente com gravação, até 15 dias atrás. Funciona com a câmera offline."}
                                style={{ display: "flex", gap: 6, alignItems: "center" }}>
                                <Moon size={15} />
                                {ocupado?.tipo === "noite" && ocupado.canal === selectedCam.canal
                                  ? (isVms ? "Capturando..." : "Buscando na gravação...")
                                  : (isVms ? "Capturar ao vivo" : "Capturar da gravação")}
                              </button>
                              {!somenteLeitura && temImagem(selectedCam, "noite") && (
                                <button className="btn btn-secondary" disabled={travado || refNoiteOcupada}
                                  onClick={() => definirReferenciaNoite(selectedCam, false)}
                                  title="Usa esta imagem da noite como referência noturna: toda noite a imagem nova é comparada com ela. Escolha uma noite com a câmera limpa."
                                  style={{ display: "flex", gap: 6, alignItems: "center" }}>
                                  <ScanEye size={15} /> {selectedCam.tem_referencia_noite ? "Trocar a referência noturna por esta" : "Usar como referência noturna"}
                                </button>
                              )}
                            </div>
                          )}
                        </div>
                      </div>
                      <div style={{ flex: "1 1 240px", minWidth: 0 }}>
                        <GravacaoCamera cam={selectedCam} dataDoMapa={dataGravacao}
                          verificando={leitura.emAndamento && !selectedCam.gravacao?.mapa} />
                      </div>
                      </div>

                      {(verificacao || selectedCam.tem_referencia_noite || selectedCam.tem_imagem_dia || selectedCam.analise_imagem) && (
                        <div style={{ marginTop: 28, paddingTop: 18, borderTop: "1px solid var(--border)" }}>
                          <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 6 }}>
                            <ScanEye size={16} color="#f59e0b" />
                            <span style={{ fontWeight: 700, fontSize: 15 }}>Verificação diária</span>
                            {!verificacao && <span className="text-xs text-muted">(desligada neste equipamento)</span>}
                          </div>
                          <div style={{ fontSize: 12, color: "var(--text-muted)", marginBottom: 14 }}>
                            Dia: comparada com a referência ideal, na gravação das {selectedCam.perfect_image_hora || "12:00"}
                            {selectedCam.perfect_image_hora ? " (horário da referência)" : " (horário padrão: capture a referência de novo para usar o horário da captura)"}.
                            {" "}Noite: comparada com a referência noturna.
                          </div>
                          <div style={{ display: "flex", flexDirection: "column", gap: 8, marginBottom: 16 }}>
                            <ResultadoAnalise titulo="Dia" r={selectedCam.analise_imagem?.dia} />
                            <ResultadoAnalise titulo="Noite" r={selectedCam.analise_imagem?.noite} />
                          </div>
                          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 300px), 1fr))", gap: 24 }}>
                            <div>
                              <CameraImagePanel
                                dotColor="#f59e0b"
                                label={selectedCam.day_image_date ? `DIA — ${fmtDate(selectedCam.day_image_date)}` : "IMAGEM DO DIA"}
                                base64={imgsVerif?.canal === selectedCam.canal ? imgsVerif.dia : null}
                                alt="Dia"
                                emptyText={selectedCam.tem_imagem_dia ? "Carregando..." : (temImagem(selectedCam, "ref") ? "Capturada pelo agente na próxima verificação" : "Defina a referência ideal")}
                                onZoom={src => setZoomImage({ src, title: `${nomeCam(selectedCam)} - DIA` })}
                              />
                            </div>
                            <div>
                              <CameraImagePanel
                                dotColor="#6366f1"
                                label={selectedCam.referencia_noite_date ? `REFERÊNCIA NOTURNA — ${fmtDate(selectedCam.referencia_noite_date)}` : "REFERÊNCIA NOTURNA"}
                                base64={imgsVerif?.canal === selectedCam.canal ? imgsVerif.refNoite : null}
                                alt="Referência noturna"
                                emptyText={selectedCam.tem_referencia_noite ? "Carregando..." : "Sem referência noturna: use \"Usar como referência noturna\" na imagem da noite"}
                                onZoom={src => setZoomImage({ src, title: `${nomeCam(selectedCam)} - REFERÊNCIA NOTURNA` })}
                              />
                              {!somenteLeitura && selectedCam.tem_referencia_noite && (
                                <div style={{ display: "flex", gap: 8, marginTop: 10 }}>
                                  <button className="btn btn-secondary" disabled={refNoiteOcupada} onClick={() => definirReferenciaNoite(selectedCam, true)}
                                    style={{ display: "flex", gap: 6, alignItems: "center", color: "var(--danger)" }}>
                                    <Trash2 size={15} /> Remover referência noturna
                                  </button>
                                </div>
                              )}
                            </div>
                          </div>
                        </div>
                      )}
                    </>
                  ) : (
                    <div style={{ height: "100%", display: "flex", alignItems: "center", justifyContent: "center", color: "var(--text-muted)", flexDirection: "column", gap: 16 }}>
                      <Video size={48} opacity={0.2} />
                      <span>Selecione um canal na lateral para visualizar as imagens</span>
                    </div>
                  )}
                </div>
              )}
            </div>
          </div>
        )}
      </Modal>

      {zoomImage && (
        <div
          style={{ position: "fixed", inset: 0, backgroundColor: "rgba(0,0,0,0.9)", zIndex: 999999, display: "flex", flexDirection: "column", alignItems: "center", justifyContent: "center", cursor: "zoom-out", padding: celular ? 12 : 40 }}
          onClick={() => setZoomImage(null)}
        >
          <div style={{ color: "white", fontSize: celular ? 15 : 20, fontWeight: 600, marginBottom: celular ? 12 : 20, letterSpacing: "0.02em", textAlign: "center" }}>{zoomImage.title}</div>
          <img src={zoomImage.src} style={{ maxWidth: "100%", maxHeight: "85vh", objectFit: "contain", borderRadius: 8, boxShadow: "0 25px 50px -12px rgba(0, 0, 0, 0.5)" }} />
        </div>
      )}

      {editCam && (
        <div style={{ position: "fixed", inset: 0, backgroundColor: "rgba(0,0,0,0.6)", zIndex: 999998, display: "flex", alignItems: "center", justifyContent: "center", padding: 20 }}
          onClick={() => !vmsBusy && setEditCam(null)}>
          <div style={{ background: "var(--surface)", border: "1px solid var(--border)", borderRadius: 10, padding: 24, width: 360, maxWidth: "100%" }}
            onClick={e => e.stopPropagation()}>
            <h3 style={{ margin: "0 0 16px", fontSize: 16 }}>Conexão RTSP — Canal {editCam.canal}</h3>
            <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
              <label style={{ fontSize: 12, color: "var(--text-muted)" }}>Nome
                <input className="form-input" value={editCam.nome} onChange={e => setEditCam({ ...editCam, nome: e.target.value })} style={{ marginTop: 4 }} />
              </label>
              <label style={{ fontSize: 12, color: "var(--text-muted)" }}>IP
                <input className="form-input" value={editCam.ip} onChange={e => setEditCam({ ...editCam, ip: e.target.value })} placeholder="192.168.0.10" style={{ marginTop: 4 }} />
              </label>
              <label style={{ fontSize: 12, color: "var(--text-muted)" }}>Usuário
                <input className="form-input" value={editCam.username} onChange={e => setEditCam({ ...editCam, username: e.target.value })} style={{ marginTop: 4 }} />
              </label>
              <label style={{ fontSize: 12, color: "var(--text-muted)" }}>Senha
                <input className="form-input" type="password" value={editCam.password} onChange={e => setEditCam({ ...editCam, password: e.target.value })} placeholder="Deixe em branco para manter a atual" style={{ marginTop: 4 }} />
              </label>
              <label style={{ fontSize: 12, color: "var(--text-muted)" }}>Modelo
                <select className="form-input" value={ehTecvoz(editCam.modelo) ? "Tecvoz" : editCam.modelo} onChange={e => setEditCam({ ...editCam, modelo: e.target.value })} style={{ marginTop: 4 }}>
                  <option value="Hikvision">Hikvision / Outro</option>
                  <option value="Intelbras">Intelbras</option>
                  <option value="Grandstream">Grandstream</option>
                  <option value="Tecvoz">Tecvoz</option>
                  <option value="ONVIF">ONVIF Genérico</option>
                  <option value="Motorola">Motorola (ONVIF)</option>
                </select>
              </label>
              <label style={{ fontSize: 12, color: "var(--text-muted)" }}>Canal no equipamento (para IP compartilhado)
                <input
                  type="number"
                  min={1}
                  max={512}
                  className="form-input"
                  value={editCam.canal_rtsp}
                  onChange={e => setEditCam({ ...editCam, canal_rtsp: e.target.value })}
                  placeholder="Ex.: 1, 2, 3..."
                  style={{ marginTop: 4 }}
                />
                <span className="text-xs text-muted" style={{ display: "block", marginTop: 4, lineHeight: 1.3 }}>
                  Use quando várias câmeras têm o mesmo IP (gravador/encoder com vários canais). Deixe em branco se o IP é só desta câmera.
                </span>
              </label>
            </div>
            <div style={{ display: "flex", gap: 8, marginTop: 20, justifyContent: "flex-end" }}>
              <button className="btn btn-secondary" disabled={vmsBusy} onClick={() => setEditCam(null)}>Cancelar</button>
              <button className="btn btn-primary" disabled={vmsBusy} onClick={salvarEdicaoRtsp}>{vmsBusy ? "Salvando..." : "Salvar"}</button>
            </div>
          </div>
        </div>
      )}

      {previa && (
        <PlanilhaVmsModal
          titulo={`Prévia da planilha: ${previa.nomeArquivo}`}
          linhas={previa.linhas}
          linhaCabecalho={previa.linhaCabecalho}
          colunasSenha={previa.colunasSenha}
          mostrarSenhas={previaMostrarSenhas}
          onMostrarSenhas={setPreviaMostrarSenhas}
          info={`${previa.cams.length} câmera(s) identificada(s)${textoDeGravadores(previa.gravadores)}`}
          camerasLidas={previa.cams}
          confirmarLabel="Importar câmeras"
          confirmando={vmsBusy}
          onConfirmar={confirmarImportacaoPrevia}
          onClose={() => !vmsBusy && setPrevia(null)}
          temOpcaoNomeDescricao={previa.temOpcaoNomeDescricao}
          opcaoNome={previa.opcaoNome}
          onMudarOpcaoNome={mudarOpcaoNomePrevia}
          exemploNome={previa.exemploNome}
          exemploDescricao={previa.exemploDescricao}
        />
      )}

      {planilhaSalva && (
        <PlanilhaVmsModal
          titulo={`Planilha importada: ${nvrName}`}
          linhas={planilhaSalva.linhas}
          linhaCabecalho={planilhaSalva.linha_cabecalho}
          colunasSenha={planilhaSalva.colunas_senha}
          mostrarSenhas={planilhaSalvaMostrarSenhas}
          onMostrarSenhas={alternarMostrarSenhasPlanilhaSalva}
          info={`${planilhaSalva.nome_arquivo} · importada em ${fmtDate(planilhaSalva.importado_em)} · ${planilhaSalva.total_linhas} linhas`}
          onRemover={removerPlanilhaSalva}
          carregando={carregandoPlanilhaSalva}
          onClose={() => setPlanilhaSalva(null)}
        />
      )}
    </>
  );
}
