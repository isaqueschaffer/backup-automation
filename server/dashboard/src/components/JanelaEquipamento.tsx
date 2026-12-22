import { createContext, lazy, Suspense, useCallback, useContext, useEffect, useMemo, useState, type CSSProperties, type ReactNode } from "react";
import { Link, useNavigate } from "react-router-dom";
import { fetchEquipamentos } from "../api/client";
import type { NVR } from "../api/types";
import { useAuth } from "../contexts/AuthContext";
import { useToast } from "./Toast";

// Usuário "Só a Visão Geral" (VISUALIZADOR/LEITURA marcado no cadastro, desde 22/12/2026): o menu mostra só a Visão
// Geral e a Minha conta, e um equipamento clicado na Visão Geral (widget de câmeras, componente "Seção",
// notificações) abre a janela dele aqui mesmo, por cima da tela, em vez de levar à página da máquina.
// Os links continuam os mesmos da página da máquina (/maquinas/<id>?galeria=... ou ?equipamento=...&abrir=...):
// este módulo só os lê.

// As janelas vêm sob demanda, como as telas do App: quem não usa o modo não baixa esse código
const NVRCamerasGalleryModal = lazy(() => import("../pages/Machines/MachineDetail/components/NVRCamerasGalleryModal"));
const OltStatusModal = lazy(() => import("../pages/Machines/MachineDetail/components/OltStatusModal"));
const AntenasModal = lazy(() => import("../pages/Machines/MachineDetail/components/AntenasModal"));
const PabxModal = lazy(() => import("../pages/Machines/MachineDetail/components/PabxModal"));
const AlarmesModal = lazy(() => import("../pages/Machines/MachineDetail/components/AlarmesModal"));

const TIPOS_GALERIA = ["NVR", "DIGIFORT", "DEFENSE"];

/** O equipamento tem a janela pedida (as mesmas regras da página da máquina). */
function temJanela(janela: string, eq: NVR): boolean {
  if (janela === "galeria") return TIPOS_GALERIA.includes(eq.tipo);
  if (janela === "onus") return eq.tipo === "OLT";
  return janela === "alarmes" || janela === "antenas" || janela === "pabx";
}

interface Pedido {
  maquinaId: string;
  equipamentoId: string;
  janela: string;
  canal: number | null;
  camera: string | null;
  canalGaleria: number | null;
  busca?: string;
  olt?: string;
}

/** A janela que um link da página da máquina pede; null = o link só leva à máquina (sem janela de equipamento). */
export function pedidoDoLink(destino: string): Pedido | null {
  const url = new URL(destino, window.location.origin);
  const maquina = url.pathname.match(/^\/maquinas\/([^/]+)$/);
  if (!maquina) return null;
  const p = url.searchParams;
  const galeria = p.get("galeria");
  const equipamento = galeria || p.get("equipamento");
  const janela = galeria ? "galeria" : p.get("abrir");
  if (!equipamento || !janela) return null;
  const numero = (chave: string) => {
    const v = p.get(chave);
    return v && Number.isFinite(Number(v)) ? Number(v) : null;
  };
  return {
    maquinaId: decodeURIComponent(maquina[1]),
    equipamentoId: equipamento,
    janela,
    canal: numero("canal"),
    camera: p.get("camera"),
    canalGaleria: numero("canal_galeria"),
    busca: p.get("busca") ?? undefined,
    olt: p.get("olt") ?? undefined,
  };
}

interface ValorJanela {
  /** O usuário vê só a Visão Geral: o que leva a outras telas some e o equipamento abre aqui */
  soVisaoGeral: boolean;
  /** O destino pode ser seguido (no modo, só os links de janela de equipamento) */
  podeAbrir: (destino: string) => boolean;
  /** Segue o destino: no modo, abre a janela do equipamento; fora dele, navega como antes */
  abrir: (destino: string) => void;
}

const JanelaContext = createContext<ValorJanela | null>(null);

/** Modo "Só a Visão Geral" do usuário logado. */
export const useSoVisaoGeral = () => !!useAuth().me?.so_visao_geral;

/** Como seguir links para equipamentos. Fora do provedor (link público do dashboard), navega normalmente. */
export function useAbrirDestino(): ValorJanela {
  const navigate = useNavigate();
  const ctx = useContext(JanelaContext);
  return useMemo(
    () => ctx ?? { soVisaoGeral: false, podeAbrir: () => true, abrir: (destino: string) => navigate(destino) },
    [ctx, navigate]
  );
}

/** Link para um equipamento: no modo "Só a Visão Geral" abre a janela aqui; sem janela, vira texto simples. */
export function LinkEquipamento({ to, className, style, title, children }: {
  to: string; className?: string; style?: CSSProperties; title?: string; children: ReactNode;
}) {
  const { soVisaoGeral, podeAbrir, abrir } = useAbrirDestino();
  if (soVisaoGeral && !podeAbrir(to)) return <>{children}</>;
  return (
    <Link
      to={to}
      className={className}
      style={style}
      title={title}
      onClick={soVisaoGeral ? (e) => { e.preventDefault(); abrir(to); } : undefined}
    >
      {children}
    </Link>
  );
}

export function JanelaEquipamentoProvider({ children }: { children: ReactNode }) {
  const soVisaoGeral = useSoVisaoGeral();
  const navigate = useNavigate();
  const [pedido, setPedido] = useState<Pedido | null>(null);

  const podeAbrir = useCallback((destino: string) => !soVisaoGeral || pedidoDoLink(destino) !== null, [soVisaoGeral]);
  const abrir = useCallback(
    (destino: string) => {
      if (!soVisaoGeral) {
        navigate(destino);
        return;
      }
      const p = pedidoDoLink(destino);
      if (p) setPedido(p);
    },
    [soVisaoGeral, navigate]
  );
  const valor = useMemo(() => ({ soVisaoGeral, podeAbrir, abrir }), [soVisaoGeral, podeAbrir, abrir]);

  return (
    <JanelaContext.Provider value={valor}>
      {children}
      {pedido && <JanelaDoPedido key={`${pedido.maquinaId}-${pedido.equipamentoId}-${pedido.janela}`} pedido={pedido} onClose={() => setPedido(null)} />}
    </JanelaContext.Provider>
  );
}

function JanelaDoPedido({ pedido, onClose }: { pedido: Pedido; onClose: () => void }) {
  const { toast } = useToast();
  const [eq, setEq] = useState<NVR | null>(null);

  const carregar = useCallback(
    () =>
      fetchEquipamentos(pedido.maquinaId).then((lista: NVR[]) => {
        const achado = lista.find((e) => e.id === pedido.equipamentoId);
        if (!achado || !temJanela(pedido.janela, achado)) throw new Error("sem janela");
        setEq(achado);
      }),
    [pedido.maquinaId, pedido.equipamentoId]
  );

  useEffect(() => {
    carregar().catch(() => {
      toast("Não foi possível abrir este equipamento (pode ter sido removido).", "error");
      onClose();
    });
    // Só ao abrir: recarregar depois (onAlterado) não fecha a janela se falhar
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  if (!eq) {
    return (
      <div className="modal-overlay">
        <span className="spinner" />
      </div>
    );
  }

  const recarregar = () => {
    carregar().catch(() => {});
  };
  const base = { machineId: pedido.maquinaId, nvrId: eq.id, nvrName: eq.name, onClose };
  let janela: ReactNode = null;
  if (pedido.janela === "galeria") {
    janela = (
      <NVRCamerasGalleryModal
        {...base}
        eqTipo={eq.tipo}
        analiseAtiva={!!eq.analise_imagem_ativa}
        canalInicial={pedido.canal}
        cameraInicial={pedido.camera}
        canalGaleria={pedido.canalGaleria}
        dataGravacao={eq.gravacao_lida_em || eq.ultimo_backup_em || null}
        onDados={recarregar}
      />
    );
  } else if (pedido.janela === "alarmes") {
    janela = <AlarmesModal {...base} buscaInicial={pedido.busca} />;
  } else if (pedido.janela === "onus") {
    janela = <OltStatusModal {...base} buscaInicial={pedido.busca} oltInicial={pedido.olt} />;
  } else if (pedido.janela === "antenas") {
    janela = <AntenasModal machineId={pedido.maquinaId} eq={eq} onAlterado={recarregar} buscaInicial={pedido.busca} onClose={onClose} />;
  } else if (pedido.janela === "pabx") {
    janela = <PabxModal {...base} onAlterado={recarregar} buscaInicial={pedido.busca} />;
  }
  return <Suspense fallback={<div className="modal-overlay"><span className="spinner" /></div>}>{janela}</Suspense>;
}
