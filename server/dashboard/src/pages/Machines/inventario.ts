// Planilha do inventário de hardware das máquinas (uma aba por assunto)
import { FichaHardware } from "../../api/types";
import { fmtDate } from "../../utils/date";
import { diaBr, nomeEquipamento } from "./hardwareFormatos";

type Celula = string | number | null;

export async function exportarInventario(fichas: FichaHardware[], rotuloCliente: string) {
  // xlsx (~400 kB) só é baixado quando alguém exporta ou importa uma planilha
  const XLSX = await import("xlsx");
  const livro = XLSX.utils.book_new();
  const aba = (nome: string, cabecalho: string[], linhas: Celula[][]) => {
    const folha = XLSX.utils.aoa_to_sheet([cabecalho, ...linhas]);
    folha["!cols"] = cabecalho.map((titulo, i) => ({
      wch: Math.min(60, Math.max(titulo.length, ...linhas.map((l) => String(l[i] ?? "").length)) + 2),
    }));
    XLSX.utils.book_append_sheet(livro, folha, nome);
  };

  aba("Máquinas", [
    rotuloCliente, "Máquina", "Online", "Agente", "Sistema", "Versão do sistema", "Fabricante e modelo", "Virtual",
    "Processador", "Geração", "Núcleos", "Threads", "Memória (GB)", "Tipo", "Formato", "Velocidade (MHz)", "Slots",
    "Slots livres", "Máximo (GB)", "Placas de vídeo", "Placa-mãe", "BIOS", "Discos", "Última comunicação", "Observação",
  ], fichas.map((f) => [
    f.cliente, f.maquina, f.maquina_online ? "Sim" : "Não", f.versao_agente, f.sistema?.nome ?? null,
    f.sistema?.versao ?? null, nomeEquipamento(f.equipamento), f.sem_dados ? null : f.virtual ? "Sim" : "Não",
    f.processador?.nome ?? null, f.processador?.geracao ?? null, f.processador?.nucleos ?? null,
    f.processador?.threads ?? null, f.memoria?.total_gb ?? null, f.memoria?.tipo ?? null, f.memoria?.formato ?? null,
    f.memoria?.velocidade_mhz ?? null, f.memoria?.slots_total ?? null, f.memoria?.slots_livres ?? null,
    f.memoria?.maximo_gb ?? null, (f.videos ?? []).map((v) => v.nome).join("; ") || null,
    nomeEquipamento(f.placa_mae), [f.bios?.versao, diaBr(f.bios?.data)].filter(Boolean).join(" · ") || null,
    (f.discos ?? []).map((d) => [d.tipo, d.modelo, d.tamanho_gb ? `${d.tamanho_gb} GB` : null].filter(Boolean).join(" "))
      .join("; ") || null,
    f.visto_em ? fmtDate(f.visto_em) : null, f.sem_dados,
  ]));

  aba("Memória", [rotuloCliente, "Máquina", "Slot", "GB", "Tipo", "Formato", "Velocidade (MHz)", "Nominal (MHz)",
    "Fabricante", "Código do pente"],
  fichas.flatMap((f) => (f.memoria?.pentes ?? []).map((p): Celula[] => [
    f.cliente, f.maquina, p.slot, p.gb, p.tipo, p.formato, p.velocidade_mhz, p.velocidade_nominal_mhz, p.fabricante,
    p.modelo,
  ])));

  aba("Vídeo", [rotuloCliente, "Máquina", "Placa", "Fabricante", "Memória de vídeo (MB)", "Driver", "Data do driver",
    "Resolução"],
  fichas.flatMap((f) => (f.videos ?? []).map((v): Celula[] => [
    f.cliente, f.maquina, v.nome, v.fabricante, v.memoria_compartilhada ? "compartilhada" : v.memoria_mb,
    v.driver_versao, diaBr(v.driver_data), v.resolucao,
  ])));

  aba("Discos", [rotuloCliente, "Máquina", "Modelo", "Tipo", "Tamanho (GB)"],
    fichas.flatMap((f) => (f.discos ?? []).map((d): Celula[] => [f.cliente, f.maquina, d.modelo, d.tipo, d.tamanho_gb])));

  const hoje = new Date();
  const dia = [hoje.getFullYear(), hoje.getMonth() + 1, hoje.getDate()].map((n) => String(n).padStart(2, "0")).join("-");
  XLSX.writeFile(livro, `inventario-hardware-${dia}.xlsx`);
}
