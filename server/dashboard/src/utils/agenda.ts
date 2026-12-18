// Agenda do backup (30/11/2026): diária, semanal (um dia da semana) ou mensal (dia 1 a 28), sempre num horário.
// Vale para Cliente, Máquina e Equipamento (herança Cliente -> Máquina -> Equipamento). Mesma regra do servidor
// (server/api/services/agenda.py). Horário na hora local da máquina.

export type FrequenciaBackup = "DIARIA" | "SEMANAL" | "MENSAL";

export interface AgendaBackup {
  frequencia: FrequenciaBackup;
  hora: number;
  minuto: number;
  dia_semana: number | null; // 0 = segunda ... 6 = domingo
  dia_mes: number | null; // 1 a 28
}

// Cliente e Máquina guardam a agenda em campos soltos (o horário continua em backup_hour/backup_minute)
export interface CamposAgenda {
  backup_hour: number;
  backup_minute: number;
  agenda_frequencia?: string | null;
  agenda_dia_semana?: number | null;
  agenda_dia_mes?: number | null;
}

export const DIAS_SEMANA = ["Segunda", "Terça", "Quarta", "Quinta", "Sexta", "Sábado", "Domingo"];
export const DIA_MES_MAX = 28;

export function normalizarAgenda(a: Partial<AgendaBackup> | null | undefined): AgendaBackup {
  const frequencia: FrequenciaBackup =
    a?.frequencia === "SEMANAL" || a?.frequencia === "MENSAL" ? a.frequencia : "DIARIA";
  const hora = Math.min(23, Math.max(0, Math.trunc(Number(a?.hora ?? 2)) || 0));
  const minuto = Math.min(59, Math.max(0, Math.trunc(Number(a?.minuto ?? 0)) || 0));
  const ds = Number(a?.dia_semana);
  const dm = Number(a?.dia_mes);
  return {
    frequencia, hora, minuto,
    dia_semana: frequencia === "SEMANAL" ? (ds >= 0 && ds <= 6 ? Math.trunc(ds) : 0) : null,
    dia_mes: frequencia === "MENSAL" ? (dm >= 1 && dm <= DIA_MES_MAX ? Math.trunc(dm) : 1) : null,
  };
}

export function agendaDosCampos(c: CamposAgenda): AgendaBackup {
  return normalizarAgenda({
    frequencia: (c.agenda_frequencia as FrequenciaBackup) || "DIARIA",
    hora: c.backup_hour, minuto: c.backup_minute,
    dia_semana: c.agenda_dia_semana ?? null, dia_mes: c.agenda_dia_mes ?? null,
  });
}

export interface CamposAgendaCompletos {
  backup_hour: number;
  backup_minute: number;
  agenda_frequencia: FrequenciaBackup;
  agenda_dia_semana: number | null;
  agenda_dia_mes: number | null;
}

export function camposDaAgenda(a: AgendaBackup): CamposAgendaCompletos {
  const n = normalizarAgenda(a);
  return {
    backup_hour: n.hora, backup_minute: n.minuto,
    agenda_frequencia: n.frequencia, agenda_dia_semana: n.dia_semana, agenda_dia_mes: n.dia_mes,
  };
}

const hhmm = (a: AgendaBackup) => `${String(a.hora).padStart(2, "0")}:${String(a.minuto).padStart(2, "0")}`;

// "Diário às 02:00", "Toda segunda às 02:00", "Todo dia 15 às 02:00"
export function fmtAgenda(a: AgendaBackup | null | undefined): string {
  if (!a) return "—";
  const n = normalizarAgenda(a);
  if (n.frequencia === "SEMANAL") {
    const dia = DIAS_SEMANA[n.dia_semana ?? 0].toLowerCase();
    return `${(n.dia_semana ?? 0) >= 5 ? "Todo" : "Toda"} ${dia} às ${hhmm(n)}`;
  }
  if (n.frequencia === "MENSAL") return `Todo dia ${n.dia_mes} às ${hhmm(n)}`;
  return `Diário às ${hhmm(n)}`;
}

// Versão curta para tabelas: "02:00", "Seg 02:00", "Dia 15 02:00"
export function fmtAgendaCurta(a: AgendaBackup | null | undefined): string {
  if (!a) return "—";
  const n = normalizarAgenda(a);
  if (n.frequencia === "SEMANAL") return `${DIAS_SEMANA[n.dia_semana ?? 0].slice(0, 3)} ${hhmm(n)}`;
  if (n.frequencia === "MENSAL") return `Dia ${n.dia_mes} ${hhmm(n)}`;
  return hhmm(n);
}

function ocorreNoDia(a: AgendaBackup, d: Date): boolean {
  if (a.frequencia === "SEMANAL") return (d.getDay() + 6) % 7 === a.dia_semana; // JS: 0 = domingo
  if (a.frequencia === "MENSAL") return d.getDate() === a.dia_mes;
  return true;
}

// Próximos `n` horários depois de `depois` (relógio do navegador; o agente usa o da máquina, normalmente o mesmo fuso)
export function proximasOcorrencias(a: AgendaBackup, n = 3, depois: Date = new Date()): Date[] {
  const ag = normalizarAgenda(a);
  const saida: Date[] = [];
  const dia = new Date(depois.getFullYear(), depois.getMonth(), depois.getDate());
  for (let i = 0; i < 400 && saida.length < n; i++) {
    if (ocorreNoDia(ag, dia)) {
      const h = new Date(dia.getFullYear(), dia.getMonth(), dia.getDate(), ag.hora, ag.minuto);
      if (h > depois) saida.push(h);
    }
    dia.setDate(dia.getDate() + 1);
  }
  return saida;
}
