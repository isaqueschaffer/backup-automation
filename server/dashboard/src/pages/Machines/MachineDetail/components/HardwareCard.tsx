import { CircuitBoard, Cpu, MemoryStick, Monitor, MonitorSmartphone } from "lucide-react";
import { InventarioHardware, Machine } from "../../../../api/types";
import { diaBr, gb, memoriaTexto, nomeEquipamento, nucleosTexto, slotsTexto, videoTexto } from "../../hardwareFormatos";
import { cardTitleStyle } from "../utils";
import InfoPill from "./InfoPill";

const detalhe: React.CSSProperties = { fontSize: 12 };
const semDado = <span className="text-muted">Não informado</span>;
// O InfoPill quebra em qualquer letra (feito para chaves e IDs); aqui o texto quebra entre palavras
const texto = (conteudo: React.ReactNode) => <div style={{ wordBreak: "normal", overflowWrap: "anywhere" }}>{conteudo}</div>;

// Inventário da máquina (agente >= 1.1.81): processador, memória, vídeo e sistema
export default function HardwareCard({ machine }: { machine: Machine }) {
  const bruto = machine.telemetry?.hardware;
  const h = bruto && bruto.v === 1 ? (bruto as InventarioHardware) : null;
  if (!h && !machine.telemetry) return null;

  return (
    <div className="card" style={{ padding: "20px 24px", marginBottom: 24 }}>
      <div style={cardTitleStyle}>
        <CircuitBoard size={13} /> Hardware
        {h?.virtual && <span className="text-muted" style={{ ...detalhe, textTransform: "none" }}> · máquina virtual</span>}
      </div>
      {!h ? (
        <div className="text-muted" style={{ fontSize: 13 }}>
          O inventário de hardware aparece com o agente 1.1.81 ou mais novo, alguns segundos depois de o serviço iniciar.
        </div>
      ) : <Inventario h={h} />}
    </div>
  );
}

function Inventario({ h }: { h: InventarioHardware }) {
  const { processador: cpu, memoria: mem, videos, sistema } = h;
  return (
    <>
      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(250px, 1fr))", gap: 10 }}>
        <InfoPill icon={<Cpu size={11} />} label="Processador"
          value={cpu?.nome ? texto(<>{cpu.nome}<div className="text-muted" style={detalhe}>{nucleosTexto(cpu)}</div></>) : semDado} />
        <InfoPill icon={<MemoryStick size={11} />} label="Memória"
          value={mem.total_gb != null
            ? texto(<>{gb(mem.total_gb)} {memoriaTexto(mem)}
                <div className="text-muted" style={detalhe}>
                  {h.virtual ? "Memória da máquina virtual" : slotsTexto(mem)}
                </div></>)
            : semDado} />
        <InfoPill icon={<Monitor size={11} />} label={videos.length > 1 ? "Placas de vídeo" : "Placa de vídeo"}
          value={videos.length ? texto(videos.map((v, i) => (
            <div key={v.nome + i} style={{ marginTop: i ? 6 : 0 }}>
              {v.nome}<div className="text-muted" style={detalhe}>{videoTexto(v)}</div>
            </div>
          ))) : semDado} />
        <InfoPill icon={<MonitorSmartphone size={11} />} label="Sistema e equipamento"
          value={texto(<>
            {sistema.nome ?? "Sistema não informado"}
            <div className="text-muted" style={detalhe}>{[sistema.versao, sistema.arquitetura].filter(Boolean).join(" · ")}</div>
            {nomeEquipamento(h.equipamento) && <div className="text-muted" style={detalhe}>{nomeEquipamento(h.equipamento)}</div>}
            {nomeEquipamento(h.placa_mae) && <div className="text-muted" style={detalhe}>Placa-mãe: {nomeEquipamento(h.placa_mae)}</div>}
            {h.bios.versao && <div className="text-muted" style={detalhe}>BIOS {h.bios.versao}{h.bios.data ? ` (${diaBr(h.bios.data)})` : ""}</div>}
          </>)} />
      </div>

      {mem.pentes.length > 0 && (
        <details className="detalhes-tecnicos" style={{ marginTop: 12 }}>
          <summary>Pentes de memória ({mem.pentes.length})</summary>
          <div className="table-wrap">
            <div style={{ overflowX: "auto" }}>
              <table>
                <thead>
                  <tr><th>Slot</th><th>Capacidade</th><th>Tipo</th><th>Velocidade</th><th>Fabricante</th><th>Código</th></tr>
                </thead>
                <tbody>
                  {mem.pentes.map((p, i) => (
                    <tr key={(p.slot ?? "") + i}>
                      <td>{p.slot ?? "—"}</td>
                      <td>{gb(p.gb) ?? "—"}</td>
                      <td>{[p.tipo, p.formato].filter(Boolean).join(" ") || "—"}</td>
                      <td>
                        {p.velocidade_mhz != null ? `${p.velocidade_mhz} MHz` : "—"}
                        {p.velocidade_nominal_mhz != null && p.velocidade_nominal_mhz !== p.velocidade_mhz
                          && <span className="text-muted"> (pente de {p.velocidade_nominal_mhz})</span>}
                      </td>
                      <td>{p.fabricante ?? "—"}</td>
                      <td style={{ fontFamily: "monospace", fontSize: 12 }}>{p.modelo ?? "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </details>
      )}
    </>
  );
}
