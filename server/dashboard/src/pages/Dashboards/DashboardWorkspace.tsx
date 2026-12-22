import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { ReactNode } from "react";
import {
  Eye,
  LayoutTemplate,
  Pencil,
  Plus,
  Redo2,
  RotateCcw,
  Save,
  SlidersHorizontal,
  Undo2,
} from "lucide-react";
import { useToast } from "../../components/Toast";
import { useConfirm } from "../../components/ConfirmDialog";
import { apiErrorMessage } from "../../utils/errors";
import {
  DadosDashboard,
  DashboardLayout,
  OpcoesDashboard,
  ALTURA_MAX_GRADE,
  COLUNAS_GRADE,
  EstiloBox,
  OrdemMaquinas,
  Periodo,
} from "./types";
import { ROTULOS_ORDEM } from "../Overview/ordenacao";
import { estiloDosBoxes, trocarEstiloBoxes } from "../Overview/modelos";
import ModalModelos from "../Overview/ModalModelos";
import { DefinicaoWidget, alturaAutomaticaDe, definicaoDe } from "./widgets/registry";
import { linhasDoConteudo } from "./medirConteudo";
import { useDashboardDraft } from "./useDashboardDraft";
import { EdicaoWidgetContext } from "./edicaoWidget";
import MaquinasOcultas from "../Overview/blocos/MaquinasOcultas";
import DashboardCanvas from "./DashboardCanvas";
import WidgetAcoesEdicao from "./WidgetAcoesEdicao";
import AddWidgetModal from "./AddWidgetModal";
import WidgetConfigModal from "./WidgetConfigModal";

interface Props {
  layout: DashboardLayout;
  version: number;
  dadosVivos: DadosDashboard | null;
  podeEditar: boolean;
  carregarOpcoes: () => Promise<OpcoesDashboard>;
  previa: (layout: DashboardLayout) => Promise<DadosDashboard>;
  salvar: (
    layout: DashboardLayout,
    version: number
  ) => Promise<{ layout: DashboardLayout; version: number }>;
  restaurar?: () => Promise<{ layout: DashboardLayout; version: number }>;
  onSalvo: (r: { layout: DashboardLayout; version: number }) => void;
  onConflito: () => void;
  barraExtra?: ReactNode;
  // Visão Geral: libera os blocos dela e o filtro por Cliente em cada componente
  visaoGeral?: boolean;
  // Avisa quando há um rascunho aberto (edição ou prévia)
  onModo?: (editando: boolean) => void;
  // Visão Geral: ajusta o layout só para exibir (ordem automática dos boxes), na visualização e na prévia,
  // com um aviso opcional logo acima da grade
  exibir?: (layout: DashboardLayout) => { layout: DashboardLayout; aviso?: ReactNode };
}

function extrairErro(err: unknown, fallback: string): string {
  const e = err as { response?: { data?: { detail?: unknown } } };
  const detail = e?.response?.data?.detail;
  if (Array.isArray(detail) && detail.length > 0) {
    const primeiro = detail[0] as { msg?: unknown };
    if (typeof primeiro?.msg === "string" && primeiro.msg) {
      return primeiro.msg;
    }
  }
  return apiErrorMessage(err, fallback);
}

// Workspace completo de visualização e edição de dashboard
export default function DashboardWorkspace({
  layout,
  version,
  dadosVivos,
  podeEditar,
  carregarOpcoes,
  previa,
  salvar,
  restaurar,
  onSalvo,
  onConflito,
  barraExtra,
  visaoGeral,
  onModo,
  exibir,
}: Props) {
  const { toast } = useToast();
  const confirmar = useConfirm();

  const [modo, setModo] = useState<"ver" | "editar" | "previa">("ver");
  const [opcoes, setOpcoes] = useState<OpcoesDashboard | null>(null);
  const [dadosPrevia, setDadosPrevia] = useState<DadosDashboard | null>(null);
  const [modalAdicionar, setModalAdicionar] = useState(false);
  const [modalModelos, setModalModelos] = useState(false);
  const [widgetEmConfig, setWidgetEmConfig] = useState<string | null>(null);
  const [salvando, setSalvando] = useState(false);

  const opcoesCarregadas = useRef(false);

  const {
    draft,
    dirty,
    adicionar,
    remover,
    mostrarMaquinas,
    definirWidgets,
    atualizar,
    setPeriodo,
    setArranjo,
    aplicarLayout,
    desfazer,
    refazer,
    podeDesfazer,
    podeRefazer,
    descartar,
  } = useDashboardDraft(layout);

  // Ctrl+Z desfaz; Ctrl+Y ou Ctrl+Shift+Z refaz (só na edição, fora de campos e janelas)
  const modalAberto = modalAdicionar || widgetEmConfig !== null;
  useEffect(() => {
    if (modo !== "editar" || modalAberto) return;
    const aoTeclar = (e: KeyboardEvent) => {
      if (!(e.ctrlKey || e.metaKey) || e.altKey) return;
      const alvo = e.target as HTMLElement | null;
      if (
        alvo &&
        (alvo.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(alvo.tagName))
      ) {
        return;
      }
      const tecla = e.key.toLowerCase();
      if (tecla === "z" && !e.shiftKey) {
        e.preventDefault();
        desfazer();
      } else if (tecla === "y" || (tecla === "z" && e.shiftKey)) {
        e.preventDefault();
        refazer();
      }
    };
    window.addEventListener("keydown", aoTeclar);
    return () => window.removeEventListener("keydown", aoTeclar);
  }, [modo, modalAberto, desfazer, refazer]);

  useEffect(() => {
    onModo?.(modo !== "ver");
  }, [modo, onModo]);

  // Carrega opções uma única vez ao entrar em edição ou prévia
  useEffect(() => {
    if (modo === "ver") return;
    if (opcoesCarregadas.current) return;
    opcoesCarregadas.current = true;
    carregarOpcoes()
      .then((op) => setOpcoes(op))
      .catch(() => {
        toast("Erro ao carregar opções para configuração.", "error");
      });
  }, [modo, carregarOpcoes, toast]);

  // Atualiza os dados de prévia do rascunho com debounce de 600 ms
  useEffect(() => {
    if (modo === "ver") return;

    let cancelado = false;
    const timer = setTimeout(() => {
      previa(draft)
        .then((res) => {
          if (!cancelado) {
            setDadosPrevia(res);
          }
        })
        .catch(() => {
          if (!cancelado) {
            toast("Não foi possível atualizar a prévia dos dados.", "info");
          }
        });
    }, 600);

    return () => {
      cancelado = true;
      clearTimeout(timer);
    };
  }, [draft, modo, previa, toast]);

  // Alerta ao tentar fechar a aba com rascunho não salvo
  useEffect(() => {
    if (!dirty || modo === "ver") return;
    const handler = (e: BeforeUnloadEvent) => {
      e.preventDefault();
      e.returnValue = "";
    };
    window.addEventListener("beforeunload", handler);
    return () => {
      window.removeEventListener("beforeunload", handler);
    };
  }, [dirty, modo]);

  const handleDescartar = async () => {
    if (dirty) {
      if (!(await confirmar({
        title: "Descartar alterações",
        message: "Descartar alterações não salvas? O que você mudou neste dashboard será perdido.",
        confirmLabel: "Descartar",
        cancelLabel: "Continuar editando",
        variant: "warning",
      }))) return;
    }
    descartar();
    setModo("ver");
  };

  const handleSalvar = async () => {
    setSalvando(true);
    try {
      const res = await salvar(draft, version);
      onSalvo(res);
      toast("Dashboard salvo.", "success");
      setModo("ver");
    } catch (err: unknown) {
      const status = (err as { response?: { status?: number } })?.response?.status;
      if (status === 409) {
        const msg = apiErrorMessage(
          err,
          "O dashboard foi alterado por outra pessoa. Recarregue antes de salvar."
        );
        toast(msg, "error");
        descartar();
        setModo("ver");
        onConflito();
      } else {
        toast(extrairErro(err, "Erro ao salvar o dashboard."), "error");
      }
    } finally {
      setSalvando(false);
    }
  };

  const handleRestaurar = async () => {
    if (!restaurar) return;
    if (!(await confirmar({
      title: "Restaurar layout padrão",
      message: "Restaurar o layout padrão? Suas alterações não salvas serão perdidas.",
      confirmLabel: "Restaurar",
      variant: "warning",
    }))) return;
    setSalvando(true);
    try {
      const res = await restaurar();
      onSalvo(res);
      toast("Layout padrão restaurado.", "success");
      setModo("ver");
    } catch (err: unknown) {
      toast(extrairErro(err, "Erro ao restaurar layout padrão."), "error");
    } finally {
      setSalvando(false);
    }
  };

  const handleEscolherWidget = (def: DefinicaoWidget) => {
    const novo = adicionar(def);
    setModalAdicionar(false);
    if (def.campos && def.campos.length > 0) {
      setWidgetEmConfig(novo.id);
    }
  };

  const widgetConfigurando = useMemo(
    () => draft.widgets.find((w) => w.id === widgetEmConfig) || null,
    [draft.widgets, widgetEmConfig]
  );

  const ajustarAoConteudo = useCallback(
    (id: string) => {
      const item = document.querySelector<HTMLElement>(`[data-widget-id="${id}"]`);
      if (!item) return;

      const widget = draft.widgets.find((w) => w.id === id);
      if (!widget) return;
      const def = definicaoDe(widget.tipo);
      if (def?.alturaFluida || alturaAutomaticaDe(widget)) return;

      const linhas = linhasDoConteudo(item);
      if (linhas === null || linhas === widget.altura) return;

      atualizar(id, { altura: Math.min(ALTURA_MAX_GRADE, linhas) });
    },
    [draft.widgets, atualizar]
  );

  const edicao = useMemo(
    () => ({
      editando: modo === "editar",
      atualizarConfig: (id: string, config: Record<string, unknown>) => atualizar(id, { config }),
    }),
    [modo, atualizar]
  );

  // Na edição, as posições salvas (as que o usuário arrasta); fora dela, a ordem automática da Visão Geral
  const base = modo === "ver" ? layout : draft;
  const naTela = useMemo(
    () => (modo !== "editar" && exibir ? exibir(base) : { layout: base, aviso: undefined }),
    [modo, exibir, base]
  );

  return (
    <EdicaoWidgetContext.Provider value={edicao}>
    <div>
      {/* Barra superior de ações */}
      {modo === "ver" && (
        <div
          style={{
            display: "flex",
            flexWrap: "wrap",
            alignItems: "center",
            justifyContent: "space-between",
            gap: 8,
            marginBottom: 16,
          }}
        >
          <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
            {podeEditar && (
              <button
                type="button"
                className="btn btn-secondary"
                onClick={() => setModo("editar")}
              >
                <SlidersHorizontal size={14} style={{ flexShrink: 0 }} /> Personalizar
              </button>
            )}
          </div>
          {barraExtra && (
            <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
              {barraExtra}
            </div>
          )}
        </div>
      )}

      {modo === "editar" && (
        <div
          className="card"
          style={{
            padding: "10px 14px",
            display: "flex",
            flexWrap: "wrap",
            alignItems: "center",
            justifyContent: "space-between",
            gap: 10,
            marginBottom: 16,
          }}
        >
          <div
            style={{
              display: "flex",
              flexWrap: "wrap",
              alignItems: "center",
              gap: 8,
            }}
          >
            <button
              type="button"
              className="btn btn-secondary"
              onClick={() => setModalAdicionar(true)}
            >
              <Plus size={14} style={{ flexShrink: 0 }} /> Adicionar componente
            </button>

            {visaoGeral && (
              <button type="button" className="btn btn-secondary" onClick={() => setModalModelos(true)}>
                <LayoutTemplate size={14} style={{ flexShrink: 0 }} /> Modelos
              </button>
            )}

            <div
              style={{
                display: "flex",
                alignItems: "center",
                gap: 6,
                fontSize: 13,
              }}
            >
              <span style={{ color: "var(--text-secondary)" }}>Período:</span>
              <select
                className="form-input"
                style={{
                  width: "auto",
                  padding: "4px 8px",
                  fontSize: 12,
                  height: "auto",
                }}
                value={draft.filtros?.periodo || "7d"}
                onChange={(e) => setPeriodo(e.target.value as Periodo)}
              >
                <option value="24h">Últimas 24 horas</option>
                <option value="7d">Últimos 7 dias</option>
                <option value="30d">Últimos 30 dias</option>
              </select>
            </div>

            {visaoGeral && (
              <div style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 13 }}>
                <span style={{ color: "var(--text-secondary)" }}>Máquinas:</span>
                <select
                  className="form-input"
                  style={{ width: "auto", padding: "4px 8px", fontSize: 12, height: "auto" }}
                  value={draft.arranjo?.ordem || "manual"}
                  onChange={(e) => setArranjo({ ordem: e.target.value as OrdemMaquinas })}
                  title="Fora da edição, as máquinas trocam de lugar entre os boxes nesta ordem; as posições e tamanhos dos boxes continuam os seus"
                >
                  {(Object.keys(ROTULOS_ORDEM) as OrdemMaquinas[]).map((o) => (
                    <option key={o} value={o}>
                      {ROTULOS_ORDEM[o]}
                    </option>
                  ))}
                </select>
                <label style={{ display: "flex", alignItems: "center", gap: 4, cursor: "pointer" }}>
                  <input
                    type="checkbox"
                    checked={!!draft.arranjo?.so_problemas}
                    onChange={(e) => setArranjo({ so_problemas: e.target.checked })}
                  />
                  Só com problema
                </label>
                <span style={{ color: "var(--text-secondary)", marginLeft: 6 }}>Box:</span>
                <select
                  className="form-input"
                  style={{ width: "auto", padding: "4px 8px", fontSize: 12, height: "auto" }}
                  value={estiloDosBoxes(draft)}
                  onChange={(e) => aplicarLayout((l) => trocarEstiloBoxes(l, e.target.value as EstiloBox))}
                  title="Tamanho e desenho do box de todas as máquinas"
                >
                  <option value="normal">Normal (medidores)</option>
                  <option value="compacto">Compacto</option>
                  <option value="linha">Uma por linha</option>
                </select>
                <label style={{ display: "flex", alignItems: "center", gap: 4, cursor: "pointer", marginLeft: 6 }}>
                  <input
                    type="checkbox"
                    checked={draft.arranjo?.agrupar === "abas_cliente"}
                    onChange={(e) => setArranjo({ agrupar: e.target.checked ? "abas_cliente" : "nenhum" })}
                  />
                  Abas por cliente
                </label>
              </div>
            )}

            <div style={{ display: "flex", gap: 4 }}>
              <button
                type="button"
                className="btn-icon"
                title="Desfazer (Ctrl+Z)"
                style={{ width: 32, height: 32 }}
                onClick={desfazer}
                disabled={!podeDesfazer}
              >
                <Undo2 size={15} style={{ flexShrink: 0 }} />
              </button>
              <button
                type="button"
                className="btn-icon"
                title="Refazer (Ctrl+Y)"
                style={{ width: 32, height: 32 }}
                onClick={refazer}
                disabled={!podeRefazer}
              >
                <Redo2 size={15} style={{ flexShrink: 0 }} />
              </button>
            </div>

            <button
              type="button"
              className="btn btn-secondary"
              onClick={() => setModo("previa")}
            >
              <Eye size={14} style={{ flexShrink: 0 }} /> Prévia
            </button>

            {restaurar && (
              <button
                type="button"
                className="btn btn-secondary"
                onClick={handleRestaurar}
                disabled={salvando}
              >
                <RotateCcw size={14} style={{ flexShrink: 0 }} /> Restaurar padrão
              </button>
            )}
          </div>

          <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
            <button
              type="button"
              className="btn btn-secondary"
              onClick={handleDescartar}
              disabled={salvando}
            >
              Descartar
            </button>
            <button
              type="button"
              className="btn btn-primary"
              onClick={handleSalvar}
              disabled={!dirty || salvando}
            >
              {salvando ? (
                <span className="spinner spinner-sm" />
              ) : (
                <Save size={14} style={{ flexShrink: 0 }} />
              )}{" "}
              Salvar
            </button>
          </div>
        </div>
      )}

      {modo === "previa" && (
        <div
          className="card"
          style={{
            padding: "10px 14px",
            display: "flex",
            flexWrap: "wrap",
            alignItems: "center",
            justifyContent: "space-between",
            gap: 10,
            marginBottom: 16,
            background: "var(--surface-2)",
            borderColor: "var(--border-accent)",
          }}
        >
          <div
            style={{
              display: "flex",
              alignItems: "center",
              gap: 8,
              fontSize: 13,
              color: "var(--text-primary)",
            }}
          >
            <Eye size={16} style={{ color: "var(--accent)", flexShrink: 0 }} />
            <span>Prévia — alterações ainda não salvas</span>
          </div>
          <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
            <button
              type="button"
              className="btn btn-secondary"
              onClick={() => setModo("editar")}
            >
              <Pencil size={14} style={{ flexShrink: 0 }} /> Voltar a editar
            </button>
            <button
              type="button"
              className="btn btn-primary"
              onClick={handleSalvar}
              disabled={salvando}
            >
              {salvando ? (
                <span className="spinner spinner-sm" />
              ) : (
                <Save size={14} style={{ flexShrink: 0 }} />
              )}{" "}
              Salvar
            </button>
          </div>
        </div>
      )}

      {naTela.aviso}

      {/* Grade de exibição dos componentes */}
      <DashboardCanvas
        layout={naTela.layout}
        dados={modo === "ver" ? dadosVivos : (dadosPrevia ?? dadosVivos)}
        editando={modo === "editar"}
        onAlterar={modo === "editar" ? definirWidgets : undefined}
        onAjustar={modo === "editar" ? ajustarAoConteudo : undefined}
        renderAcoes={
          modo === "editar"
            ? (w) => (
                <WidgetAcoesEdicao
                  widget={w}
                  onLarguraTotal={() => atualizar(w.id, { x: 0, largura: COLUNAS_GRADE })}
                  onAjustar={() => ajustarAoConteudo(w.id)}
                  onConfigurar={() => setWidgetEmConfig(w.id)}
                  onRemover={() => remover(w.id)}
                />
              )
            : undefined
        }
      />

      {/* Modais de adição e configuração */}
      {modalAdicionar && (
        <AddWidgetModal
          visaoGeral={visaoGeral}
          opcoes={opcoes}
          extra={
            visaoGeral && draft.maquinas_ocultas?.length ? (
              <MaquinasOcultas
                ids={draft.maquinas_ocultas}
                onMostrar={(ids) => {
                  mostrarMaquinas(ids);
                  setModalAdicionar(false);
                }}
              />
            ) : undefined
          }
          onEscolher={handleEscolherWidget}
          onClose={() => setModalAdicionar(false)}
        />
      )}

      {modalModelos && (
        <ModalModelos
          onEscolher={(m) => {
            aplicarLayout(m.aplicar);
            setModalModelos(false);
            toast(`Modelo "${m.nome}" aplicado. Salve para manter ou desfaça com Ctrl+Z.`, "info");
          }}
          onClose={() => setModalModelos(false)}
        />
      )}

      {widgetConfigurando && (
        <WidgetConfigModal
          visaoGeral={visaoGeral}
          widget={widgetConfigurando}
          opcoes={opcoes}
          onSalvar={(patch) => {
            atualizar(widgetConfigurando.id, patch);
            setWidgetEmConfig(null);
          }}
          onClose={() => setWidgetEmConfig(null)}
        />
      )}
    </div>
    </EdicaoWidgetContext.Provider>
  );
}
