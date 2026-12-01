import { useState } from "react";
import { CameraRecStatus } from "../../../../api/types";
import CampoBusca from "../../../../components/CampoBusca";
import { casaBusca } from "../../../../utils/busca";
import Modal from "../../../../components/Modal";
import StatusBadge from "../../../../components/StatusBadge";
import { fmtDate } from "../../../../utils/date";
import MiniCalendar from "./MiniCalendar";

export default function RecordingModal({ nvrName, cameras, lastBackupAt, onClose }: {
  nvrName: string;
  cameras: CameraRecStatus[];
  lastBackupAt: string | null;
  onClose: () => void;
}) {
  // Digifort com pasta de gravações configurada: o agente informa a pasta usada por cada câmera (ou nenhuma)
  const mostrarPasta = cameras.some(c => c.pasta_gravacao !== undefined);
  const [busca, setBusca] = useState("");
  const situacao = (cam: CameraRecStatus) => {
    let rede = cam.status_comunicacao;
    if (!rede) rede = cam.online ? "ONLINE" : (cam.online === false ? "OFFLINE" : "DESCONHECIDO");
    let gravacao = cam.status_gravacao;
    if (!gravacao) {
      const gravouHoje = cam.mapa ? /[█▒]$/.test(cam.mapa) : (cam.total_dias ?? 0) > 0;
      gravacao = gravouHoje ? "COM_GRAVACAO" : "SEM_GRAVACAO";
    }
    return { rede, gravacao };
  };
  // Pesquisa: nome, canal, pasta e situação de rede/gravação ("offline", "sem gravacao", "sem pasta"...)
  const visiveis = cameras.filter(cam => {
    const { rede, gravacao } = situacao(cam);
    return casaBusca(busca, [
      cam.nome, cam.canal != null ? `canal ${cam.canal}` : null, cam.pasta_gravacao,
      mostrarPasta && !cam.pasta_gravacao ? "sem pasta" : null, rede, gravacao, gravacao.replace(/_/g, " "),
    ]);
  });
  return (
    <Modal wide={true} title={`Gravação — ${nvrName} (${fmtDate(lastBackupAt)})`} onClose={onClose}>
      {cameras.length > 0 && (
        <div style={{ marginBottom: 10 }}>
          <CampoBusca valor={busca} onChange={setBusca} achados={visiveis.length} total={cameras.length}
            placeholder="Pesquisar câmera, canal, pasta, offline, sem gravação..." largura={320} />
        </div>
      )}
      {cameras.length === 0 ? (
        <div className="empty-state">Sem dados de gravação disponíveis.</div>
      ) : visiveis.length === 0 ? (
        <div className="empty-state">Nenhuma câmera encontrada nesta pesquisa.</div>
      ) : (
        <div className="table-wrap">
          <table className="tabela-cartoes">
            <thead>
              <tr>
                <th>Câmera</th>
                <th>Rede</th>
                <th>Gravação</th>
                {mostrarPasta && <th>Pasta de gravação</th>}
                <th>Dias Gravados</th>
                <th>Mapa (15 dias)</th>
              </tr>
            </thead>
            <tbody>
              {visiveis.map((cam, i) => {
                const { rede, gravacao } = situacao(cam);
                let diasTexto: string;
                if (typeof cam.dias_gravados === "number") {
                  diasTexto = `Dias gravados: ${cam.dias_gravados >= 730 ? "730+" : cam.dias_gravados}`;
                } else if (cam.dias_gravados === null) {
                  diasTexto = "Dias gravados: —";
                } else {
                  diasTexto = `${cam.total_dias || 0}/15`;
                }
                return (
                  <tr key={i}>
                    <td>{cam.nome || `Canal ${cam.canal}`}</td>
                    <td><StatusBadge status={rede} /></td>
                    <td><StatusBadge status={gravacao} /></td>
                    {mostrarPasta && (
                      <td style={{ fontSize: 12, fontFamily: "monospace", color: cam.pasta_gravacao ? "inherit" : "var(--warn)" }}>
                        {cam.pasta_gravacao || "Sem pasta"}
                      </td>
                    )}
                    <td>{diasTexto}</td>
                    <td><MiniCalendar mapStr={cam.mapa || ""} referenceDate={lastBackupAt} /></td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </Modal>
  );
}
