import { fmtOfflineHa } from "../../../utils/date";
import { DadosPabx, NivelStatus, WidgetInstancia } from "../types";
import { CartaoEquipamento, COR_NIVEL, Linha, ListaEquipamentos, Vazio } from "./statusComum";

interface Props {
  dados: DadosPabx;
  widget: WidgetInstancia;
}

function situacao(item: { online: boolean; fora_segundos: number | null; nivel: NivelStatus }, rotuloFora: string) {
  if (item.online) return <span style={{ color: "var(--text-secondary)" }}>online</span>;
  const ha = fmtOfflineHa(item.fora_segundos);
  return <span style={{ color: COR_NIVEL[item.nivel] }}>{ha ? `${rotuloFora} ${ha}` : rotuloFora}</span>;
}

function Contador({ rotulo, online, total }: { rotulo: string; online: number; total: number }) {
  const cor = total === 0 ? "var(--text-muted)" : online === total ? "var(--ok)" : online === 0 ? "var(--err)" : "var(--warn)";
  return (
    <span style={{ whiteSpace: "nowrap" }}>
      {rotulo} <strong style={{ color: cor }}>{online}/{total}</strong>
    </span>
  );
}

export default function PabxWidget({ dados }: Props) {
  if (!dados.equipamentos || dados.equipamentos.length === 0) {
    return <Vazio texto="Nenhum PABX monitorado." />;
  }

  return (
    <ListaEquipamentos>
      {dados.equipamentos.map((eq) => {
        const troncos = eq.troncos ?? [];
        const ramais = eq.ramais ?? [];
        const filas = eq.filas ?? [];
        const aviso = eq.telefonia_parada
          ? "A telefonia está parada; mostrando a última leitura dos ramais."
          : eq.falha_leitura
            ? "Não foi possível ler o PABX na última tentativa; mostrando a leitura anterior."
            : eq.registros_fora
              ? "A linha do provedor está sem registro."
              : null;
        return (
          <CartaoEquipamento
            key={eq.id}
            eq={eq}
            aviso={aviso}
            resumo={
              !eq.sem_status && (
                <span style={{ fontSize: 12, color: "var(--text-secondary)", display: "flex", gap: 10, flexWrap: "wrap" }}>
                  <Contador rotulo="Ramais" online={eq.ramais_online ?? 0} total={eq.ramais_total ?? 0} />
                  <Contador rotulo="Troncos" online={eq.troncos_online ?? 0} total={eq.troncos_total ?? 0} />
                </span>
              )
            }
          >
            {(troncos.length > 0 || ramais.length > 0) && (
              <div style={{ display: "flex", flexDirection: "column", gap: 2 }}>
                {troncos.map((t, i) => (
                  <Linha key={`t-${i}`} nivel={t.nivel} nome={`Tronco ${t.nome}`} direita={situacao(t, "fora")} />
                ))}
                {ramais.map((r) => (
                  <Linha
                    key={`r-${r.numero}`}
                    nivel={r.nivel}
                    nome={r.nome === r.numero ? `Ramal ${r.numero}` : `${r.numero} ${r.nome}`}
                    direita={situacao(r, "offline")}
                  />
                ))}
              </div>
            )}
            {filas.length > 0 && (
              <div style={{ display: "flex", flexDirection: "column", gap: 2, fontSize: 12, color: "var(--text-secondary)" }}>
                {filas.map((f) => (
                  <div key={f.numero}>
                    <strong style={{ color: "var(--text-primary)" }}>Fila {f.numero}:</strong> {f.atendidas} atendidas,{" "}
                    {f.abandonadas} abandonadas
                    {f.esperando > 0 && <span style={{ color: "var(--warn)" }}> · {f.esperando} na espera</span>}
                  </div>
                ))}
              </div>
            )}
          </CartaoEquipamento>
        );
      })}
    </ListaEquipamentos>
  );
}
