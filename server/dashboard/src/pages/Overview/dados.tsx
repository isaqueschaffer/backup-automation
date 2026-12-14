import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { fetchMachines, fetchStats } from "../../api/client";
import { fetchVisaoGeralPontos } from "../../api/dashboards";
import { Machine, MaquinaSemBackup, PontosAtencao, Stats } from "../../api/types";
import { useToast } from "../../components/Toast";

interface DadosVisaoGeral {
  stats: Stats | null;
  machines: Machine[];
  semBackup: Map<string, MaquinaSemBackup>;
  loadError: boolean;
  nowMs: number;
}

const Contexto = createContext<DadosVisaoGeral | null>(null);

export function useDadosVisaoGeral(): DadosVisaoGeral {
  const v = useContext(Contexto);
  if (!v) throw new Error("Bloco da Visão Geral fora da Visão Geral");
  return v;
}

// Só máquinas e atrasos, sem o relógio: quem usa este não redesenha a cada segundo (a ordem dos boxes)
interface MaquinasVisaoGeral {
  machines: Machine[];
  semBackup: Map<string, MaquinaSemBackup>;
}

const ContextoMaquinas = createContext<MaquinasVisaoGeral>({ machines: [], semBackup: new Map() });

export function useMaquinasVisaoGeral(): MaquinasVisaoGeral {
  return useContext(ContextoMaquinas);
}

// Pontos de atenção por equipamento e as máquinas expandidas do box "uma por linha". Só são buscados enquanto
// algum box os usa (inscrição), a cada 30 s; a máquina expandida continua aberta quando os boxes trocam de lugar.
interface PontosVisaoGeral {
  pontos: PontosAtencao | null;
  expandidas: Set<string>;
  alternar: (machineId: string) => void;
  inscrever: () => () => void;
}

const ContextoPontos = createContext<PontosVisaoGeral>({
  pontos: null,
  expandidas: new Set(),
  alternar: () => {},
  inscrever: () => () => {},
});

export function usePontosAtencao(): Omit<PontosVisaoGeral, "inscrever"> {
  const { inscrever, ...resto } = useContext(ContextoPontos);
  useEffect(() => inscrever(), [inscrever]);
  return resto;
}

function usePontosProvider(): PontosVisaoGeral {
  const [pontos, setPontos] = useState<PontosAtencao | null>(null);
  const [expandidas, setExpandidas] = useState<Set<string>>(() => new Set());
  const [inscritos, setInscritos] = useState(0);
  const ativo = inscritos > 0;

  const inscrever = useCallback(() => {
    setInscritos((n) => n + 1);
    return () => setInscritos((n) => n - 1);
  }, []);

  const alternar = useCallback((id: string) => {
    setExpandidas((antes) => {
      const novas = new Set(antes);
      if (novas.has(id)) novas.delete(id);
      else novas.add(id);
      return novas;
    });
  }, []);

  useEffect(() => {
    if (!ativo) return;
    let vivo = true;
    const ler = () =>
      fetchVisaoGeralPontos()
        .then((p) => {
          if (vivo) setPontos(p);
        })
        .catch(() => {
          // Falha silenciosa: o box mostra o que já tinha e tenta de novo no próximo ciclo
        });
    ler();
    const intervalo = setInterval(ler, 30000);
    return () => {
      vivo = false;
      clearInterval(intervalo);
    };
  }, [ativo]);

  return useMemo(() => ({ pontos, expandidas, alternar, inscrever }), [pontos, expandidas, alternar, inscrever]);
}

// Números e máquinas dos blocos próprios da Visão Geral (a cada 10 s; o relógio, a cada segundo).
// Fica num provedor à parte para o relógio não redesenhar a grade inteira.
export function DadosVisaoGeralProvider({ children }: { children: ReactNode }) {
  const [stats, setStats] = useState<Stats | null>(null);
  const [machines, setMachines] = useState<Machine[]>([]);
  const [loadError, setLoadError] = useState(false);
  const [now, setNow] = useState(Date.now());
  const [serverSkewMs, setServerSkewMs] = useState(0);
  const { toast } = useToast();

  useEffect(() => {
    let cancelled = false;

    const carregar = (silencioso: boolean) => {
      fetchStats()
        .then((s) => {
          if (!cancelled) setStats(s);
        })
        .catch(() => {
          if (!cancelled && !silencioso) toast("Erro ao carregar estatísticas.", "error");
        });

      fetchMachines()
        .then((m) => {
          if (!cancelled) {
            setMachines(m);
            setLoadError(false);
            const firstWithTime = m.find((x) => x.current_server_time);
            if (firstWithTime?.current_server_time) {
              setServerSkewMs(new Date(firstWithTime.current_server_time).getTime() - Date.now());
            }
          }
        })
        .catch(() => {
          if (!cancelled && !silencioso) {
            setLoadError(true);
            toast("Erro ao carregar máquinas.", "error");
          }
        });
    };

    carregar(false);
    const pollInterval = setInterval(() => carregar(true), 10000);
    const clockInterval = setInterval(() => {
      if (!cancelled) setNow(Date.now());
    }, 1000);

    return () => {
      cancelled = true;
      clearInterval(pollInterval);
      clearInterval(clockInterval);
    };
  }, [toast]);

  const semBackup = useMemo(
    () => new Map<string, MaquinaSemBackup>((stats?.sem_backup ?? []).map((s) => [s.machine_id, s])),
    [stats]
  );

  const maquinas = useMemo(() => ({ machines, semBackup }), [machines, semBackup]);
  const pontos = usePontosProvider();

  return (
    <Contexto.Provider value={{ stats, machines, semBackup, loadError, nowMs: now + serverSkewMs }}>
      <ContextoMaquinas.Provider value={maquinas}>
        <ContextoPontos.Provider value={pontos}>{children}</ContextoPontos.Provider>
      </ContextoMaquinas.Provider>
    </Contexto.Provider>
  );
}
