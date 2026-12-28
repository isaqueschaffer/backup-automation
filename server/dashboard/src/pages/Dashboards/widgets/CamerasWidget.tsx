import { LinkEquipamento } from "../../../components/JanelaEquipamento";
import StatusBadge from "../../../components/StatusBadge";
import { fmtOfflineHa } from "../../../utils/date";
import { DadosCameras, WidgetInstancia } from "../types";
import { GRADE_CARTOES } from "./gradeCartoes";

interface Props {
  dados: DadosCameras;
  widget: WidgetInstancia;
}

type EquipamentoCameras = DadosCameras["equipamentos"][number];

/** Endereço da Galeria e Gravações do equipamento, já na câmera escolhida (só no painel logado: sem ids, null). */
function linkGaleria(eq: EquipamentoCameras, cam?: EquipamentoCameras["cameras"][number]): string | null {
  if (!eq.maquina_id || !eq.galeria_id) return null;
  const busca = new URLSearchParams({ galeria: eq.galeria_id });
  if (cam?.canal != null) busca.set("canal", String(cam.canal));
  if (cam) busca.set("camera", cam.nome);
  return `/maquinas/${eq.maquina_id}?${busca.toString()}`;
}

const ESTILO_LINK = { color: "inherit", textDecoration: "none" } as const;

export default function CamerasWidget({ dados }: Props) {
  if (!dados.equipamentos || dados.equipamentos.length === 0) {
    return (
      <div
        style={{
          height: "100%",
          display: "flex",
          alignItems: "center",
          justifyContent: "center",
          color: "var(--text-muted)",
          fontSize: 12,
        }}
      >
        Nenhum equipamento com câmeras.
      </div>
    );
  }

  return (
    <div style={GRADE_CARTOES}>
      {dados.equipamentos.map((eq) => {
        const total = eq.total || 0;
        const onlinePct = total > 0 ? (eq.online / total) * 100 : 0;
        const offlinePct = total > 0 ? (eq.offline / total) * 100 : 0;

        const semGravarProlongada = eq.sem_gravacao_prolongada ?? 0;
        const semGravarHoje = eq.sem_gravacao - semGravarProlongada;

        const linkEq = linkGaleria(eq);
        const problemas = (eq.cameras || []).filter(
          (c) => c.comunicacao !== "ONLINE" || c.gravacao === "SEM_GRAVACAO"
        );

        return (
          <div
            key={eq.id}
            style={{
              backgroundColor: "var(--surface-2)",
              border: "1px solid var(--border)",
              borderRadius: 6,
              padding: "10px 12px",
              display: "flex",
              flexDirection: "column",
              gap: 8,
            }}
          >
            {/* Cabeçalho do equipamento */}
            <div
              style={{
                display: "flex",
                alignItems: "center",
                justifyContent: "space-between",
                gap: 8,
                flexWrap: "wrap",
              }}
            >
              <div style={{ minWidth: 0, flex: 1 }}>
                <span
                  style={{
                    fontSize: 13,
                    fontWeight: 600,
                    color: "var(--text-primary)",
                  }}
                  title={linkEq ? `${eq.nome}: abrir a Galeria e Gravações` : eq.nome}
                >
                  {linkEq ? <LinkEquipamento to={linkEq} className="link-sublinha" style={ESTILO_LINK}>{eq.nome}</LinkEquipamento> : eq.nome}
                </span>
                <span
                  style={{
                    fontSize: 11,
                    color: "var(--text-muted)",
                    marginLeft: 6,
                  }}
                  title={eq.maquina}
                >
                  · {eq.maquina}
                </span>
              </div>

              {/* Contadores */}
              <div
                style={{
                  display: "flex",
                  alignItems: "center",
                  gap: 10,
                  fontSize: 11,
                  flexWrap: "wrap",
                }}
              >
                <span style={{ color: "var(--ok)", fontWeight: 600 }}>
                  {eq.online} online
                </span>
                {eq.offline > 0 && (
                  <span style={{ color: "var(--err)", fontWeight: 600 }}>
                    {eq.offline} offline
                  </span>
                )}
                {semGravarHoje > 0 && (
                  <span style={{ color: "var(--warn)", fontWeight: 600 }}>
                    {semGravarHoje} s/ gravação hoje
                  </span>
                )}
                {semGravarProlongada > 0 && (
                  <span style={{ color: "var(--err)", fontWeight: 600 }}>
                    {semGravarProlongada} s/ gravação há 5+ dias
                  </span>
                )}
              </div>
            </div>

            {/* Barra de proporção */}
            <div
              style={{
                width: "100%",
                height: 4,
                backgroundColor: "var(--border)",
                borderRadius: 2,
                overflow: "hidden",
                display: "flex",
              }}
            >
              {onlinePct > 0 && (
                <div
                  style={{
                    width: `${onlinePct}%`,
                    backgroundColor: "var(--ok)",
                    height: "100%",
                  }}
                />
              )}
              {offlinePct > 0 && (
                <div
                  style={{
                    width: `${offlinePct}%`,
                    backgroundColor: "var(--err)",
                    height: "100%",
                  }}
                />
              )}
            </div>

            {/* Câmeras com problemas ou sucesso */}
            {eq.sem_status ? (
              <div style={{ fontSize: 11, color: "var(--warn)" }}>
                Ainda sem status: nenhum gravador desta máquina informou esta câmera (o status vem do NVR, Digifort ou
                Defense que a grava).
              </div>
            ) : problemas.length === 0 ? (
              <div
                style={{
                  fontSize: 11,
                  color: "var(--ok)",
                  fontStyle: "italic",
                }}
              >
                {total === 1 ? "Câmera online e gravando" : "Todas as câmeras online e gravando"}
              </div>
            ) : (
              <div
                style={{
                  display: "flex",
                  flexDirection: "column",
                  gap: 4,
                  marginTop: 2,
                }}
              >
                {problemas.map((cam, idx) => {
                  const linkCam = linkGaleria(eq, cam);
                  const tempoOffline =
                    cam.comunicacao !== "ONLINE" && cam.offline_segundos != null
                      ? fmtOfflineHa(cam.offline_segundos, cam.offline_aprox)
                      : null;

                  return (
                    <div
                      key={`${cam.nome}-${idx}`}
                      style={{
                        display: "flex",
                        alignItems: "center",
                        justifyContent: "space-between",
                        gap: 8,
                        fontSize: 11,
                        padding: "2px 0",
                      }}
                    >
                      <span
                        style={{
                          color: "var(--text-secondary)",
                          overflow: "hidden",
                          textOverflow: "ellipsis",
                          whiteSpace: "nowrap",
                          minWidth: 0,
                          flex: 1,
                        }}
                        title={linkCam ? `${cam.nome}: abrir a Galeria e Gravações desta câmera` : cam.nome}
                      >
                        {linkCam ? <LinkEquipamento to={linkCam} className="link-sublinha" style={ESTILO_LINK}>{cam.nome}</LinkEquipamento> : cam.nome}
                      </span>
                      <div
                        style={{
                          display: "flex",
                          alignItems: "center",
                          gap: 6,
                          flexShrink: 0,
                        }}
                      >
                        {tempoOffline && (
                          <span
                            style={{
                              color: "var(--err)",
                              fontSize: 11,
                              whiteSpace: "nowrap",
                            }}
                          >
                            {tempoOffline}
                          </span>
                        )}
                        <StatusBadge
                          status={
                            cam.comunicacao !== "ONLINE"
                              ? "OFFLINE"
                              : cam.sem_gravacao_prolongada
                              ? "SEM_GRAVACAO_PROLONGADA"
                              : "SEM_GRAVACAO"
                          }
                        />
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
}
