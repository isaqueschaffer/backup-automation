import { useMemo, type MouseEvent, type ReactNode } from "react";
import { AlertTriangle, ArrowDown, ArrowUp, CheckCircle2, ChevronDown } from "lucide-react";
import { EquipamentoPontos, Machine, MaquinaSemBackup } from "../../api/types";
import StatusBadge from "../../components/StatusBadge";
import { useRotulos } from "../../contexts/AuthContext";
import { fmtDate } from "../../utils/date";
import {
  Telemetry,
  fmtAgo,
  fmtMbps,
  levelOf,
  parseTelemetry,
  physicalLevel,
  worstDisk,
} from "../Machines/MachineDetail/telemetry";
import { usePontosAtencao } from "./dados";
import { Tom, fmtAtraso, gravidadeDa } from "./gravidade";
import { Medidor } from "./MaquinaResumida";

// Box "uma por linha" da Visão Geral: nome, se está online, situação do backup, pontos de atenção e a saúde lado a
// lado. "Expandir" abre, embaixo, os pontos de cada equipamento ativo (a altura do box acompanha o conteúdo).

interface Ponto {
  texto: string;
  tom: "err" | "warn";
}

// Pontos de atenção da própria máquina (agente, backup e saúde), a partir do que a tela já tem
function pontosDaMaquina(m: Machine, semBackup: MaquinaSemBackup | undefined, t: Telemetry | null, nowMs: number): Ponto[] {
  if (!m.active) return [];
  const pontos: Ponto[] = [];
  if (!m.is_online) {
    const visto = m.last_seen ? new Date(m.last_seen.endsWith("Z") ? m.last_seen : `${m.last_seen}Z`).getTime() : null;
    pontos.push({
      texto: visto ? `Agente offline (último contato ${fmtAgo(nowMs - visto)})` : "Agente offline (nunca se conectou)",
      tom: "err",
    });
  }
  if (semBackup) {
    const atrasados = semBackup.equipamentos?.length ? `: ${semBackup.equipamentos.join(", ")}` : "";
    pontos.push({ texto: `Sem backup há ${fmtAtraso(semBackup.minutos_de_atraso)}${atrasados}`, tom: "err" });
  }
  const st = (m.last_backup_status || "").toUpperCase();
  if (st === "ERROR") pontos.push({ texto: "Último backup com erro", tom: "err" });
  if (st === "PARTIAL") pontos.push({ texto: "Último backup parcial (algum equipamento falhou)", tom: "warn" });
  if (t) {
    const uso = (rotulo: string, pct: number | null) => {
      const nivel = levelOf(pct);
      if (pct !== null && (nivel === "warn" || nivel === "err")) {
        pontos.push({ texto: `${rotulo} em ${Math.round(pct)}%`, tom: nivel });
      }
    };
    uso("CPU", t.cpuPercent);
    uso("Memória", t.ramPercent);
    for (const d of t.disks) uso(`Disco ${d.device}`, d.percent);
    const fisico = physicalLevel(t.physical);
    if (fisico === "warn" || fisico === "err") {
      pontos.push({ texto: "Disco físico com alerta de saúde (SMART)", tom: fisico });
    }
  }
  return pontos;
}

function Equipamento({ eq }: { eq: EquipamentoPontos }) {
  const comProblema = eq.problemas.length > 0;
  return (
    <div className={`linha-equip${comProblema ? " com-problema" : ""}`}>
      <div className="linha-equip-topo">
        <span className={`dot ${comProblema ? "warn" : "ok"}`} />
        <span className="linha-equip-nome texto-cortado" title={eq.nome}>{eq.nome}</span>
        <span className="linha-equip-tipo">{eq.tipo}</span>
      </div>
      {eq.destaque && <div className="text-xs text-muted">{eq.destaque}</div>}
      <div className="text-xs text-muted">
        Backup: {fmtDate(eq.ultimo_backup_em, { short: true, empty: "nunca" })}
        {eq.conexao_ok === false && " · teste de conexão falhou"}
      </div>
      {comProblema ? (
        <ul className="linha-pontos">
          {eq.problemas.map((p, i) => (
            <li key={i} className="warn">
              <AlertTriangle size={12} style={{ flexShrink: 0, marginTop: 2 }} />
              <span>{p}</span>
            </li>
          ))}
        </ul>
      ) : (
        <div className="linha-equip-ok text-xs">
          <CheckCircle2 size={12} style={{ flexShrink: 0 }} /> Sem pontos de atenção
        </div>
      )}
    </div>
  );
}

interface Props {
  machine: Machine;
  semBackup?: MaquinaSemBackup;
  nowMs: number;
  // Ações do modo edição (mover, tirar da tela): na edição o box não expande
  barra?: ReactNode;
}

export default function MaquinaLinha({ machine, semBackup, nowMs, barra }: Props) {
  const { singularMin } = useRotulos();
  const { pontos, expandidas, alternar } = usePontosAtencao();
  const t = useMemo(() => parseTelemetry(machine.telemetry), [machine.telemetry]);
  const semBackupMap = useMemo(
    () => new Map(semBackup ? [[machine.id, semBackup]] : []),
    [machine.id, semBackup]
  );
  const g = gravidadeDa(machine, semBackupMap);
  const cliente = machine.customer_name || `Sem ${singularMin}`;
  const situacao = semBackup && g.nivel === 1 ? `Sem backup há ${fmtAtraso(semBackup.minutos_de_atraso)}` : g.rotulo;
  const disco = t ? worstDisk(t.disks) : null;
  const rede = t?.networks.find((n) => !n.virtual) ?? t?.networks[0];
  const ultimo = fmtDate(machine.last_backup_at, { short: true, empty: "nunca" });

  const daMaquina = pontosDaMaquina(machine, semBackup, t, nowMs);
  const doServidor = pontos?.maquinas[machine.id];
  const equipamentos = doServidor?.equipamentos ?? [];
  const pontosEquip = machine.active ? equipamentos.reduce((s, e) => s + e.problemas.length, 0) : 0;
  const totalPontos = daMaquina.length + pontosEquip;
  const tomPontos: Tom = totalPontos === 0 ? "ok" : daMaquina.some((p) => p.tom === "err") ? "err" : "warn";
  const resumoPontos = [
    ...daMaquina.map((p) => p.texto),
    ...equipamentos.flatMap((e) => e.problemas.map((p) => `${e.nome}: ${p}`)),
  ];

  const conexao = !machine.active
    ? { tom: "muted" as Tom, texto: "Desativada" }
    : machine.is_online
      ? { tom: "ok" as Tom, texto: "Online" }
      : { tom: "err" as Tom, texto: "Offline" };

  const aberta = !barra && expandidas.has(machine.id);
  const alternarAberta = (e: MouseEvent) => {
    e.stopPropagation(); // o box inteiro abre a máquina
    alternar(machine.id);
  };

  return (
    <div className={`client-card maquina-box maquina-linha borda-${g.tom}${barra ? " com-barra" : ""}${aberta ? " aberta" : ""}`}>
      {barra}
      <div className="maquina-linha-miolo">
        <div className="maquina-linha-nome">
          <span className={`dot ${g.tom}`} />
          <div style={{ minWidth: 0 }}>
            <div className="client-name texto-cortado" title={machine.name}>{machine.name}</div>
            <div className="text-xs text-muted texto-cortado" title={cliente}>{cliente}</div>
          </div>
        </div>
        <span className={`maquina-linha-conexao ${conexao.tom}`} title={machine.last_seen ? `Último contato: ${fmtDate(machine.last_seen)}` : undefined}>
          <span className={`dot ${conexao.tom}`} /> {conexao.texto}
        </span>
        {/* Offline e desativada já aparecem na conexão */}
        {g.nivel !== 0 && g.nivel !== 6 && <span className={`badge ${g.tom} maquina-linha-situacao`}>{situacao}</span>}
        <div className="maquina-linha-backup" title={`Último backup: ${ultimo}`}>
          <span className="text-muted">Backup</span>
          <span>{ultimo}</span>
          {machine.last_backup_status && <StatusBadge status={machine.last_backup_status} />}
        </div>
        <span
          className={`maquina-linha-pontos ${tomPontos}`}
          title={resumoPontos.length ? resumoPontos.join("\n") : "Nenhum ponto de atenção"}
        >
          {totalPontos === 0 ? <CheckCircle2 size={13} /> : <AlertTriangle size={13} />}
          {totalPontos === 0
            ? "Sem pontos de atenção"
            : `${totalPontos} ${totalPontos === 1 ? "ponto de atenção" : "pontos de atenção"}`}
        </span>
        <div className="maquina-linha-medidores">
          {t ? (
            <>
              <Medidor rotulo="CPU" pct={t.cpuPercent} />
              <Medidor rotulo="RAM" pct={t.ramPercent} />
              <Medidor rotulo={disco?.device || "Disco"} pct={disco?.percent ?? null} />
            </>
          ) : (
            <span className="text-xs text-muted" style={{ fontStyle: "italic" }}>Sem dados de saúde</span>
          )}
        </div>
        {rede && (
          <div className="maquina-linha-rede text-xs" title={rede.name}>
            <ArrowUp size={11} color="var(--cyan)" /> {fmtMbps(rede.sentMbps)}
            <ArrowDown size={11} color="var(--ok)" /> {fmtMbps(rede.recvMbps)}
          </div>
        )}
        <span className="text-xs text-muted maquina-linha-equip">{machine.nvr_count} equip.</span>
        {!barra && (
          <button
            type="button"
            className="maquina-linha-expandir"
            aria-expanded={aberta}
            onClick={alternarAberta}
            title={aberta ? "Recolher os equipamentos" : "Ver os pontos de cada equipamento"}
          >
            {aberta ? "Recolher" : "Expandir"}
            <ChevronDown size={14} className={aberta ? "girado" : undefined} />
          </button>
        )}
      </div>

      {aberta && (
        // Ler ou selecionar o texto daqui não abre a máquina (a faixa de cima abre)
        <div className="maquina-linha-detalhe" onClick={(e) => e.stopPropagation()}>
          {daMaquina.length > 0 && (
            <div>
              <div className="linha-detalhe-titulo">Máquina</div>
              <ul className="linha-pontos">
                {daMaquina.map((p, i) => (
                  <li key={i} className={p.tom}>
                    <AlertTriangle size={12} style={{ flexShrink: 0, marginTop: 2 }} />
                    <span>{p.texto}</span>
                  </li>
                ))}
              </ul>
            </div>
          )}
          <div>
            <div className="linha-detalhe-titulo">
              Equipamentos ativos{doServidor ? ` (${equipamentos.length})` : ""}
            </div>
            {!pontos ? (
              <span className="spinner" />
            ) : equipamentos.length === 0 ? (
              <span className="text-xs text-muted">Nenhum equipamento ativo.</span>
            ) : (
              <div className="linha-equip-grade">
                {equipamentos.map((eq) => (
                  <Equipamento key={eq.id} eq={eq} />
                ))}
              </div>
            )}
            {!!doServidor?.cameras_avulsas && (
              <div className="text-xs text-muted" style={{ marginTop: 6 }}>
                + {doServidor.cameras_avulsas}{" "}
                {doServidor.cameras_avulsas === 1 ? "câmera avulsa" : "câmeras avulsas"} (o status vem do gravador)
              </div>
            )}
            {!machine.is_online && machine.active && (
              <div className="text-xs text-muted" style={{ marginTop: 6 }}>
                A máquina está offline: os dados dos equipamentos são da última comunicação.
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
