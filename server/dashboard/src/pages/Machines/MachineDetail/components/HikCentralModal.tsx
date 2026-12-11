import { useCallback, useEffect, useState } from "react";
import { RefreshCw } from "lucide-react";
import api from "../../../../api/client";
import { HikCentralStatusResponse } from "../../../../api/types";
import HikCentralBlocos from "../../../../components/HikCentralBlocos";
import Modal from "../../../../components/Modal";
import { fmtDate } from "../../../../utils/date";
import { serverUtcMs } from "../utils";

// O agente lê o HikCentral a cada 5 minutos; passado este tempo a leitura é antiga
const LEITURA_ANTIGA_MS = 20 * 60_000;

export default function HikCentralModal({ machineId, nvrId, nvrName, onClose }: {
  machineId: string;
  nvrId: string;
  nvrName: string;
  onClose: () => void;
}) {
  const [dados, setDados] = useState<HikCentralStatusResponse | null>(null);
  const [carregando, setCarregando] = useState(true);
  const [erro, setErro] = useState("");

  const carregar = useCallback(async () => {
    setCarregando(true);
    setErro("");
    try {
      const res = await api.get<HikCentralStatusResponse>(`/machines/${machineId}/equipamentos/${nvrId}/hikcentral`);
      setDados(res.data);
    } catch {
      setErro("Não foi possível carregar a leitura do HikCentral.");
    } finally {
      setCarregando(false);
    }
  }, [machineId, nvrId]);

  useEffect(() => {
    carregar();
    const t = setInterval(carregar, 60_000);
    return () => clearInterval(t);
  }, [carregar]);

  const status = dados?.status;
  const antiga = !!dados?.atualizado_em && Date.now() - serverUtcMs(dados.atualizado_em) > LEITURA_ANTIGA_MS;

  return (
    <Modal wide={true} title={`HikCentral — ${nvrName}`} onClose={onClose}>
      <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 12, flexWrap: "wrap" }}>
        {dados?.atualizado_em && (
          <span style={{ fontSize: 12, color: antiga ? "var(--warn)" : "var(--text-muted)" }}>
            Coletado em {fmtDate(dados.atualizado_em)}{antiga ? " (leitura antiga: confira se o agente está online)" : ""}
            {status?.versao ? ` · ${status.versao}` : ""}
          </span>
        )}
        <button className="btn btn-secondary btn-sm" style={{ marginLeft: "auto", display: "flex", alignItems: "center", gap: 6 }}
          onClick={carregar} disabled={carregando}>
          <RefreshCw size={13} /> Atualizar
        </button>
      </div>
      {erro ? (
        <div className="empty-state" style={{ color: "var(--err)" }}>{erro}</div>
      ) : !status ? (
        <div className="empty-state">
          {carregando ? "Carregando..." : "Ainda sem dados. O agente lê o HikCentral a cada 5 minutos; use \"Testar\" no equipamento para conferir o endereço, o usuário e a senha."}
        </div>
      ) : status.erro ? (
        <div className="empty-state" style={{ color: "var(--err)" }}>Não foi possível ler o HikCentral: {status.erro}</div>
      ) : (
        <>
          {!!status.avisos?.length && (
            <div style={{ fontSize: 12, color: "var(--warn)", marginBottom: 10 }}>
              Parte dos dados não pôde ser lida: {status.avisos.join(" · ")}
            </div>
          )}
          <HikCentralBlocos dados={status} limite={8} />
        </>
      )}
    </Modal>
  );
}
