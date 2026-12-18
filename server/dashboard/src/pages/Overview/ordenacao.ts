import { Machine, MaquinaSemBackup } from "../../api/types";
import { compactar, ordenarPorPosicao } from "../Dashboards/gradeLayout";
import { DashboardLayout, OrdemMaquinas, WidgetInstancia } from "../Dashboards/types";
import { gravidadeDa } from "./gravidade";

// Ordem automática dos boxes das máquinas na Visão Geral (fora da edição).
// As posições continuam sendo as que o usuário desenhou: as máquinas só trocam de lugar entre elas, na ordem de
// leitura (de cima para baixo, da esquerda para a direita). Com "só com problema", as vagas que sobram somem e a
// grade sobe (compactar).

// Gravidade 0 a 4 = precisa de atenção (offline, sem backup, erro, parcial, saúde crítica); 5 OK; 6 desativada
export const NIVEL_OK = 5;

export const ROTULOS_ORDEM: Record<OrdemMaquinas, string> = {
  manual: "Como eu arrumei",
  gravidade: "Críticos primeiro",
  cliente: "Por cliente (com problema primeiro)",
  nome: "Nome da máquina",
  ultimo_backup: "Backup mais antigo primeiro",
};

export interface Arranjado {
  layout: DashboardLayout;
  // Máquinas sem problema que saíram da tela por "só com problema"
  ocultasOk: number;
}

// Chave da aba de uma máquina (máquina sem Cliente fica numa aba própria)
export const SEM_CLIENTE = "__sem_cliente__";
export const abaDa = (m: Machine) => m.customer_id ?? SEM_CLIENTE;

export interface Aba {
  id: string;
  nome: string;
  total: number;
  problemas: number;
}

// Uma aba por Cliente que tem box na tela: Clientes com problema primeiro, depois por nome
export function abasDosClientes(
  layout: DashboardLayout,
  machines: Machine[],
  semBackup: Map<string, MaquinaSemBackup>,
  rotuloSemCliente: string
): Aba[] {
  const naTela = new Set(layout.widgets.filter((w) => w.tipo === "visao_maquina").map((w) => String(w.config.maquina)));
  const abas = new Map<string, Aba>();
  for (const m of machines) {
    if (!naTela.has(m.id)) continue;
    const id = abaDa(m);
    const aba = abas.get(id) ?? { id, nome: m.customer_name || rotuloSemCliente, total: 0, problemas: 0 };
    aba.total += 1;
    if (gravidadeDa(m, semBackup).nivel < NIVEL_OK) aba.problemas += 1;
    abas.set(id, aba);
  }
  return [...abas.values()].sort(
    (a, b) => Number(b.problemas > 0) - Number(a.problemas > 0) || a.nome.localeCompare(b.nome, "pt-BR", { numeric: true })
  );
}

const porNome = (a: Machine, b: Machine) => a.name.localeCompare(b.name, "pt-BR", { numeric: true });
const porCliente = (a: Machine, b: Machine) =>
  (a.customer_name || "").localeCompare(b.customer_name || "", "pt-BR", { numeric: true });

export function arranjarMaquinas(
  layout: DashboardLayout,
  machines: Machine[],
  semBackup: Map<string, MaquinaSemBackup>,
  mostrarTodas = false,
  // Com abas por Cliente: a aba aberta (null = todas)
  aba: string | null = null
): Arranjado {
  const ordem = layout.arranjo?.ordem ?? "manual";
  const soProblemas = !mostrarTodas && !!layout.arranjo?.so_problemas;
  const filtrarAba = layout.arranjo?.agrupar === "abas_cliente" && aba !== null;
  // Sem os dados das máquinas ainda, fica como está (evita a tela pular no carregamento)
  if ((ordem === "manual" && !soProblemas && !filtrarAba) || machines.length === 0) return { layout, ocultasOk: 0 };

  const caixas = ordenarPorPosicao(layout.widgets.filter((w) => w.tipo === "visao_maquina"));
  if (caixas.length === 0) return { layout, ocultasOk: 0 };

  const porId = new Map(machines.map((m) => [m.id, m]));
  const nivel = new Map(machines.map((m) => [m.id, gravidadeDa(m, semBackup).nivel]));
  const maquinaDe = (w: WidgetInstancia) => porId.get(String(w.config.maquina));
  const nivelDe = (w: WidgetInstancia) => nivel.get(String(w.config.maquina)) ?? NIVEL_OK;

  // Pior gravidade de cada Cliente, para os Clientes com problema subirem
  const piorDoCliente = new Map<string, number>();
  for (const m of machines) {
    const chave = m.customer_id ?? "";
    piorDoCliente.set(chave, Math.min(piorDoCliente.get(chave) ?? 99, nivel.get(m.id) ?? NIVEL_OK));
  }

  const comparar = (a: WidgetInstancia, b: WidgetInstancia): number => {
    const ma = maquinaDe(a);
    const mb = maquinaDe(b);
    // Box de máquina que não veio na lista (sem acesso, apagada) vai para o fim
    if (!ma || !mb) return (ma ? 0 : 1) - (mb ? 0 : 1);
    switch (ordem) {
      case "gravidade":
        return nivelDe(a) - nivelDe(b) || porCliente(ma, mb) || porNome(ma, mb);
      case "cliente":
        return (
          (piorDoCliente.get(ma.customer_id ?? "") ?? 99) - (piorDoCliente.get(mb.customer_id ?? "") ?? 99) ||
          porCliente(ma, mb) ||
          nivelDe(a) - nivelDe(b) ||
          porNome(ma, mb)
        );
      case "nome":
        return porNome(ma, mb) || porCliente(ma, mb);
      case "ultimo_backup": {
        // Nunca fez backup = o mais antigo de todos
        const ta = ma.last_backup_at ? new Date(ma.last_backup_at).getTime() : 0;
        const tb = mb.last_backup_at ? new Date(mb.last_backup_at).getTime() : 0;
        return ta - tb || porNome(ma, mb);
      }
      default:
        return 0; // manual: mantém a ordem das posições (sort estável)
    }
  };

  // Na aba de um Cliente só entram as máquinas dele (box sem máquina conhecida fica fora das abas)
  const daAba = filtrarAba
    ? caixas.filter((w) => {
        const m = maquinaDe(w);
        return !!m && abaDa(m) === aba;
      })
    : caixas;
  const ordenadas = [...daAba].sort(comparar);
  const visiveis = soProblemas ? ordenadas.filter((w) => !maquinaDe(w) || nivelDe(w) < NIVEL_OK) : ordenadas;
  const ocultasOk = ordenadas.length - visiveis.length;

  // A i-ésima máquina da ordem ocupa a i-ésima vaga (posição e tamanho da vaga)
  const novas = visiveis.map((w, i) => {
    const vaga = caixas[i];
    return { ...w, x: vaga.x, y: vaga.y, largura: vaga.largura, altura: vaga.altura };
  });
  const outros = layout.widgets.filter((w) => w.tipo !== "visao_maquina");
  const sobraram = novas.length < caixas.length;
  const widgets = sobraram ? compactar([...outros, ...novas]) : [...outros, ...novas];
  return { layout: { ...layout, widgets }, ocultasOk };
}
