import { useCallback, useEffect, useRef, useState } from "react";
import { iniciarLeituraCameras, obterLeituraCameras } from "../../../api/client";
import { LeituraCameras } from "../../../api/types";
import { erroDaApi } from "./useTesteConexao";

const INTERVALO_CONSULTA_MS = 2000;
const FALHAS_SEGUIDAS_MAX = 5;

/** Leitura de câmeras e gravações pelo agente, sem backup. Ao abrir a tela: `semDados` pede uma leitura (se o usuário
 *  puder); com dados, só acompanha a que estiver em andamento. `semDados` null = ainda não se sabe.
 *  `onDados` é chamado quando há câmeras novas para recarregar (lista recebida e fim da leitura). */
export function useLeituraCameras(
  machineId: string, eqId: string, opts: { semDados: boolean | null; podeLer: boolean; onDados: () => void },
) {
  const [leitura, setLeitura] = useState<LeituraCameras | null>(null);
  const [erro, setErro] = useState<string | null>(null);
  const [rodada, setRodada] = useState<{ n: number; pedir: boolean } | null>(null);
  const onDadosRef = useRef(opts.onDados);
  onDadosRef.current = opts.onDados;

  const { semDados, podeLer } = opts;
  useEffect(() => {
    if (semDados === null) return;
    setRodada(r => r ?? { n: 1, pedir: semDados && podeLer });
  }, [semDados, podeLer]);

  useEffect(() => {
    if (!rodada) return;
    let cancelado = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let falhas = 0;
    let acompanhando = false;
    let avisado = "";
    setErro(null);
    if (rodada.pedir) setLeitura(null);

    const consultar = () => {
      timer = setTimeout(() => {
        obterLeituraCameras(machineId, eqId).then(acompanhar).catch(e => {
          if (cancelado) return;
          if (++falhas >= FALHAS_SEGUIDAS_MAX) { setErro(erroDaApi(e)); setLeitura(null); }
          else consultar();
        });
      }, INTERVALO_CONSULTA_MS);
    };
    const acompanhar = (atual: LeituraCameras | null) => {
      if (cancelado) return;
      falhas = 0;
      if (!atual) {
        if (acompanhando) setErro("A leitura foi interrompida (o servidor reiniciou). Clique em \"Atualizar\".");
        setLeitura(null);
        return;
      }
      setLeitura(atual);
      const marca = `${atual.lista_recebida}:${atual.concluido}`;
      if ((atual.lista_recebida || atual.concluido) && marca !== avisado) {
        avisado = marca;
        onDadosRef.current();
      }
      acompanhando = !atual.concluido;
      if (!atual.concluido) consultar();
    };

    (rodada.pedir ? iniciarLeituraCameras(machineId, eqId) : obterLeituraCameras(machineId, eqId))
      .then(acompanhar)
      .catch(e => { if (!cancelado) setErro(erroDaApi(e)); });
    return () => { cancelado = true; if (timer) clearTimeout(timer); };
  }, [machineId, eqId, rodada]);

  const emAndamento = !erro && (leitura ? !leitura.concluido : !!rodada?.pedir);
  const atualizar = useCallback(() => setRodada(r => ({ n: (r?.n ?? 0) + 1, pedir: true })), []);
  return { leitura, erro, emAndamento, atualizar };
}
