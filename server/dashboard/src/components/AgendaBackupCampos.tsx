import { CalendarClock } from "lucide-react";
import {
  AgendaBackup, DIAS_SEMANA, DIA_MES_MAX, FrequenciaBackup, normalizarAgenda, proximasOcorrencias,
} from "../utils/agenda";

const FREQUENCIAS: { valor: FrequenciaBackup; rotulo: string }[] = [
  { valor: "DIARIA", rotulo: "Diária" },
  { valor: "SEMANAL", rotulo: "Semanal" },
  { valor: "MENSAL", rotulo: "Mensal" },
];

const fmtProximo = (d: Date) =>
  d.toLocaleString("pt-BR", { weekday: "short", day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });

// Editor da agenda do backup (Cliente, Máquina e Equipamento): frequência, dia (semanal/mensal) e horário, com a
// prévia dos próximos backups.
export default function AgendaBackupCampos({ value, onChange, disabled }: {
  value: AgendaBackup;
  onChange: (a: AgendaBackup) => void;
  disabled?: boolean;
}) {
  const a = normalizarAgenda(value);
  const mudar = (parcial: Partial<AgendaBackup>) => onChange(normalizarAgenda({ ...a, ...parcial }));
  const horario = `${String(a.hora).padStart(2, "0")}:${String(a.minuto).padStart(2, "0")}`;
  const proximos = proximasOcorrencias(a, 3);
  const rotulo = { fontSize: 11 } as const;

  return (
    <div>
      <div className="segmentado" role="group" aria-label="Frequência do backup" style={{ marginBottom: 10 }}>
        {FREQUENCIAS.map(f => (
          <button key={f.valor} type="button" disabled={disabled} className={a.frequencia === f.valor ? "ativo" : ""}
            aria-pressed={a.frequencia === f.valor} onClick={() => mudar({ frequencia: f.valor })}>
            {f.rotulo}
          </button>
        ))}
      </div>
      <div style={{ display: "grid", gridTemplateColumns: a.frequencia === "DIARIA" ? "1fr" : "1fr 1fr", gap: 12 }}>
        {a.frequencia === "SEMANAL" && (
          <div>
            <label className="form-label" style={rotulo}>Dia da semana</label>
            <select className="form-input" value={a.dia_semana ?? 0} disabled={disabled}
              onChange={e => mudar({ dia_semana: +e.target.value })}>
              {DIAS_SEMANA.map((d, i) => <option key={d} value={i}>{d}</option>)}
            </select>
          </div>
        )}
        {a.frequencia === "MENSAL" && (
          <div>
            <label className="form-label" style={rotulo}>Dia do mês</label>
            <select className="form-input" value={a.dia_mes ?? 1} disabled={disabled}
              onChange={e => mudar({ dia_mes: +e.target.value })}>
              {Array.from({ length: DIA_MES_MAX }, (_, i) => i + 1).map(d => <option key={d} value={d}>Dia {d}</option>)}
            </select>
          </div>
        )}
        <div>
          <label className="form-label" style={rotulo}>Horário</label>
          <input className="form-input" type="time" step={60} value={horario} disabled={disabled} required
            onChange={e => {
              const [h, m] = e.target.value.split(":").map(Number);
              if (!isNaN(h) && !isNaN(m)) mudar({ hora: h, minuto: m });
            }} />
        </div>
      </div>
      {a.frequencia === "MENSAL" && (
        <div className="text-xs text-muted" style={{ marginTop: 6 }}>
          Até o dia 28, para cair em todos os meses (inclusive fevereiro).
        </div>
      )}
      {!disabled && proximos.length > 0 && (
        <div className="text-xs text-muted" style={{ marginTop: 8, display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
          <CalendarClock size={13} /> Próximos: {proximos.map(fmtProximo).join(" · ")}
        </div>
      )}
    </div>
  );
}
