import { ArrowDown, ArrowUp, Clock, Network } from "lucide-react";
import { NVRTelemetry } from "../../../../api/types";
import Modal from "../../../../components/Modal";
import StatusBadge from "../../../../components/StatusBadge";
import RingGauge from "../../../Overview/RingGauge";
import Thermometer from "../../../Overview/Thermometer";
import { fmtGb, fmtIdade, fmtMbps, fmtUptime, smartContadoresFatos } from "../telemetry";

const SEM_DISCO = ["SEM_DISCO", "NOTEXIST"];

export default function NVRTelemetryModal({ nvrName, telemetry, onClose, onMarcarVazio }: {
  nvrName: string;
  telemetry: NVRTelemetry | null | undefined;
  onClose: () => void;
  // Ausente = quem vê não pode alterar
  onMarcarVazio?: (posicao: string) => void;
}) {
  const disks = telemetry?.disks || [];
  const networks = telemetry?.networks || [];
  const ramCaption =
    telemetry?.ram_used_gb != null && telemetry?.ram_total_gb != null
      ? `${fmtGb(telemetry.ram_used_gb)} de ${fmtGb(telemetry.ram_total_gb)}`
      : "Memória";

  return (
    <Modal title={`Saúde do gravador — ${nvrName}`} onClose={onClose}>
      {!telemetry ? (
        <div className="empty-state">Ainda não há dados de saúde deste gravador (chegam no backup).</div>
      ) : (
        <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
          {(telemetry.cpu_percent != null || telemetry.ram_percent != null || telemetry.uptime_seconds != null) && (
            <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: 16 }}>
              {(telemetry.cpu_percent != null || telemetry.ram_percent != null) && (
                <>
                  <RingGauge
                    percent={telemetry.cpu_percent ?? null}
                    label="CPU"
                    caption="Processador"
                    size={72}
                  />
                  <RingGauge
                    percent={telemetry.ram_percent ?? null}
                    label="RAM"
                    caption={ramCaption}
                    size={72}
                  />
                </>
              )}
              {telemetry.uptime_seconds != null && (
                <div
                  style={{
                    background: "var(--surface-2)",
                    border: "1px solid var(--border)",
                    borderRadius: "var(--radius-sm)",
                    padding: "10px 12px",
                    flex: "1 1 160px",
                    minWidth: 140,
                    display: "flex",
                    flexDirection: "column",
                    gap: 6,
                  }}
                >
                  <div
                    style={{
                      display: "flex",
                      alignItems: "center",
                      gap: 4,
                      fontSize: 10,
                      fontWeight: 600,
                      color: "var(--text-muted)",
                      letterSpacing: "0.5px",
                      textTransform: "uppercase",
                    }}
                  >
                    <Clock size={11} style={{ flexShrink: 0 }} />
                    <span>Tempo ligado</span>
                  </div>
                  <div style={{ display: "flex", alignItems: "baseline", gap: 6, minWidth: 0 }}>
                    <span style={{ fontSize: 20, fontWeight: 700, color: "var(--text-primary)", lineHeight: 1.1 }}>
                      {fmtUptime(telemetry.uptime_seconds)}
                    </span>
                  </div>
                  <div
                    style={{
                      fontSize: 11,
                      color: "var(--text-muted)",
                      whiteSpace: "nowrap",
                      overflow: "hidden",
                      textOverflow: "ellipsis",
                    }}
                    title="Desde o último reinício"
                  >
                    Desde o último reinício
                  </div>
                </div>
              )}
            </div>
          )}

          {networks.length > 0 && (
            <div>
              <div style={{ fontSize: 11, fontWeight: 600, color: "var(--text-muted)", textTransform: "uppercase", marginBottom: 8 }}>
                {`Rede (${networks.length})`}
              </div>
              <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                {networks.map((n, i) => (
                  <div
                    key={i}
                    style={{
                      background: "var(--surface-2)",
                      border: "1px solid var(--border)",
                      borderRadius: "var(--radius-sm)",
                      padding: "10px 12px",
                      display: "flex",
                      flexDirection: "column",
                      gap: 8,
                    }}
                  >
                    <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 6 }}>
                      <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                        <Network size={14} color="var(--primary)" style={{ flexShrink: 0 }} />
                        <span style={{ fontWeight: 600, fontSize: 13, color: "var(--text-primary)" }}>{n.name}</span>
                        {n.status && <StatusBadge status={n.status} />}
                        {n.speed_mbps && (
                          <span style={{ fontSize: 11, color: "var(--text-muted)", marginLeft: 2 }}>
                            {n.speed_mbps >= 1000 ? `${(n.speed_mbps / 1000).toFixed(0)} Gbps` : `${n.speed_mbps} Mbps`}
                          </span>
                        )}
                      </div>
                      <div style={{ fontSize: 11, color: "var(--text-muted)" }}>
                        {n.ip ? `IP: ${n.ip}` : ""} {n.mac ? `${n.ip ? " · " : ""}MAC: ${n.mac}` : ""}
                      </div>
                    </div>

                    {(n.recv_mbps != null || n.sent_mbps != null) && (
                      <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 8, paddingTop: 6, borderTop: "1px solid var(--border)" }}>
                        <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                          <ArrowDown size={14} color="var(--ok)" style={{ flexShrink: 0 }} />
                          <div>
                            <div style={{ fontSize: 10, color: "var(--text-muted)", textTransform: "uppercase", letterSpacing: "0.5px" }}>
                              Recebimento (Câmeras)
                            </div>
                            <div style={{ fontSize: 15, fontWeight: 700, color: "var(--text-primary)", lineHeight: 1.2 }}>
                              {fmtMbps(n.recv_mbps ?? 0)}
                            </div>
                          </div>
                        </div>
                        <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                          <ArrowUp size={14} color="var(--cyan)" style={{ flexShrink: 0 }} />
                          <div>
                            <div style={{ fontSize: 10, color: "var(--text-muted)", textTransform: "uppercase", letterSpacing: "0.5px" }}>
                              Envio (Visualização)
                            </div>
                            <div style={{ fontSize: 15, fontWeight: 700, color: "var(--text-primary)", lineHeight: 1.2 }}>
                              {fmtMbps(n.sent_mbps ?? 0)}
                            </div>
                          </div>
                        </div>
                      </div>
                    )}
                  </div>
                ))}
              </div>
            </div>
          )}

          {disks.length === 0 ? (
            <div className="empty-state">Sem dados de disco disponíveis.</div>
          ) : (
            <div>
              <div style={{ fontSize: 11, fontWeight: 600, color: "var(--text-muted)", textTransform: "uppercase", marginBottom: 8 }}>
                {`Discos (${disks.length})`}
              </div>
              <div
                style={{
                  display: "grid",
                  gridTemplateColumns: "repeat(auto-fill, minmax(230px, 1fr))",
                  gap: 10,
                }}
              >
                {disks.map((d, i) => {
                  const nomeDisco = d.device || `Disco ${i + 1}`;
                  const status = (d.status || "").toUpperCase();
                  const semDisco = SEM_DISCO.includes(status);
                  const sumiu = status === "SUMIU";
                  const temAneis = !semDisco && !sumiu && (d.percent != null || d.temperature_c != null);

                  return (
                    <div
                      key={i}
                      style={{
                        background: "var(--surface-2)",
                        border: `1px solid var(${sumiu ? "--err" : "--border"})`,
                        borderRadius: "var(--radius-sm)",
                        padding: "10px 12px",
                        display: "flex",
                        flexDirection: "column",
                        gap: 8,
                        minWidth: 0,
                        opacity: semDisco ? 0.65 : 1,
                      }}
                    >
                      <div
                        style={{
                          display: "flex",
                          justifyContent: "space-between",
                          alignItems: "center",
                          gap: 6,
                        }}
                      >
                        <span
                          style={{
                            fontWeight: 600,
                            color: "var(--text-primary)",
                            whiteSpace: "nowrap",
                            overflow: "hidden",
                            textOverflow: "ellipsis",
                          }}
                          title={nomeDisco}
                        >
                          {nomeDisco}
                        </span>
                        <div style={{ flexShrink: 0 }}>
                          <StatusBadge status={d.status} />
                        </div>
                      </div>

                      {temAneis && (
                        <div
                          style={{
                            display: "flex",
                            justifyContent: "space-around",
                            flexWrap: "wrap",
                            gap: 8,
                          }}
                        >
                          {d.percent != null && (
                            // Neutro: gravador com sobrescrita vive cheio, não é alerta
                            <RingGauge percent={d.percent} label="Uso" size={64} nivel={null} />
                          )}
                          {d.temperature_c != null && (
                            <Thermometer
                              celsius={d.temperature_c}
                              label="Temperatura"
                              height={96}
                            />
                          )}
                        </div>
                      )}

                      {!semDisco && !sumiu && (
                        <div
                          style={{
                            display: "flex",
                            flexDirection: "column",
                            gap: 8,
                          }}
                        >
                          <div>
                            <div style={{ fontSize: 10, color: "var(--text-muted)", textTransform: "uppercase", letterSpacing: "0.5px" }}>
                              Capacidade
                            </div>
                            <div style={{ fontSize: 15, fontWeight: 700, color: "var(--text-primary)", lineHeight: 1.2 }}>
                              {fmtGb(d.total_gb ?? null)}
                            </div>
                            {d.free_gb != null && (
                              <div style={{ fontSize: 12, color: "var(--text-secondary)" }}>
                                {fmtGb(d.free_gb)} livres
                              </div>
                            )}
                          </div>

                          <div>
                            <div style={{ fontSize: 10, color: "var(--text-muted)", textTransform: "uppercase", letterSpacing: "0.5px" }}>
                              Idade do disco
                            </div>
                            <div style={{ fontSize: 15, fontWeight: 700, color: "var(--text-primary)", lineHeight: 1.2 }}>
                              {fmtIdade(d.power_on_days ?? null)}
                            </div>
                          </div>

                          {(() => {
                            const fatosSmart = smartContadoresFatos({
                              setoresRealocados: d.setores_realocados ?? null,
                              setoresPendentes: d.setores_pendentes ?? null,
                              setoresIncorrigiveis: d.setores_incorrigiveis ?? null,
                              errosCrc: d.erros_crc ?? null,
                              desligamentosBruscos: d.desligamentos_bruscos ?? null,
                            });
                            if (fatosSmart.length === 0) return null;
                            return (
                              <div style={{ fontSize: 11, color: "var(--text-muted)", lineHeight: 1.35 }}>
                                {fatosSmart.join(" · ")}
                              </div>
                            );
                          })()}
                        </div>
                      )}

                      {sumiu && (
                        <div style={{ display: "flex", flexDirection: "column", gap: 8, fontSize: 11, color: "var(--text-muted)" }}>
                          <div>Esta posição já teve um HD e o gravador não o enxerga mais.</div>
                          {onMarcarVazio && d.device && (
                            <button className="btn btn-secondary btn-sm" style={{ alignSelf: "flex-start" }}
                              onClick={() => onMarcarVazio(d.device!)}>
                              Marcar posição como vazia
                            </button>
                          )}
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            </div>
          )}
        </div>
      )}
    </Modal>
  );
}
