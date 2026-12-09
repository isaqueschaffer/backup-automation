import { createContext, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { fetchMachines, fetchStats } from "../../api/client";
import { Machine, MaquinaSemBackup, Stats } from "../../api/types";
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

  return (
    <Contexto.Provider value={{ stats, machines, semBackup, loadError, nowMs: now + serverSkewMs }}>
      <ContextoMaquinas.Provider value={maquinas}>{children}</ContextoMaquinas.Provider>
    </Contexto.Provider>
  );
}
