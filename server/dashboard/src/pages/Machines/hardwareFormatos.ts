// Textos do inventário de hardware, usados no quadro da máquina e na planilha
import { InventarioHardware, PlacaVideo } from "../../api/types";

export const gb = (v: number | null | undefined) => (v == null ? null : `${v.toLocaleString("pt-BR")} GB`);

// "AAAA-MM-DD" do Windows: é só o dia, sem conversão de fuso
export const diaBr = (d: string | null | undefined) => (d ? d.split("-").reverse().join("/") : null);

const juntar = (...partes: Array<string | null | undefined | false>) => partes.filter(Boolean).join(" · ");

export function nucleosTexto(p: InventarioHardware["processador"] | undefined) {
  if (!p) return "";
  return juntar(
    p.geracao,
    p.nucleos != null && `${p.nucleos} núcleos` + (p.threads != null ? ` / ${p.threads} threads` : ""),
    p.quantidade > 1 && `${p.quantidade} processadores`,
  );
}

export function memoriaTexto(m: InventarioHardware["memoria"] | undefined) {
  if (!m) return "";
  return juntar(m.tipo, m.formato, m.velocidade_mhz != null && `${m.velocidade_mhz} MHz`);
}

export function slotsTexto(m: InventarioHardware["memoria"] | undefined) {
  if (!m) return "";
  return juntar(
    m.slots_total != null && m.slots_livres != null
      && `${m.slots_total - m.slots_livres} de ${m.slots_total} slots ocupados`,
    m.maximo_gb != null && `a placa aceita até ${gb(m.maximo_gb)}`,
  );
}

export function videoTexto(v: PlacaVideo) {
  return juntar(
    v.memoria_compartilhada ? "usa a memória do computador" : v.memoria_mb != null && `${gb(Math.round(v.memoria_mb / 102.4) / 10)} de vídeo`,
    v.driver_versao && `driver ${v.driver_versao}` + (v.driver_data ? ` (${diaBr(v.driver_data)})` : ""),
    v.resolucao,
  );
}

export const nomeEquipamento = (e: { fabricante: string | null; modelo: string | null } | undefined) =>
  [e?.fabricante, e?.modelo].filter(Boolean).join(" ") || null;
