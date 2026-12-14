// Telemetria enviada pelo agente no ping: leitura tolerante a agentes antigos, níveis de uso e formatação
export const WARN_PCT = 75;
export const CRIT_PCT = 90;
export type HealthLevel = "ok" | "warn" | "err";

export interface TelemetryDisk {
  device: string;
  fstype: string | null;
  percent: number | null;
  totalGb: number | null;
  usedGb: number | null;
  freeGb: number | null;
}

export interface TelemetryNet {
  name: string;
  sentMbps: number;
  recvMbps: number;
  virtual: boolean;
}

export interface TelemetryGpu {
  name: string;
  percent: number | null;
  memUsedMb: number | null;
  memTotalMb: number | null;
  temperatura: number | null; // só NVIDIA (agente >= 1.1.81)
}

// SMART dos discos físicos do servidor (agente >= 1.1.76, só Windows). O agente já classifica cada disco.
export type PhysicalDiskLevel = HealthLevel | "indisponivel";

export interface PhysicalDisk {
  modelo: string;
  serial: string | null;
  tipo: string; // "HDD", "SSD" ou "" (desconhecido)
  barramento: string | null;
  tamanhoBytes: number | null;
  nivel: PhysicalDiskLevel;
  motivos: string[];
  saude: string | null;
  temperatura: number | null;
  horasLigado: number | null;
  vidaRestante: number | null; // % de vida útil restante do SSD (atributo do fabricante ou NVMe); null em HD
  setoresRealocados: number | null;
  setoresPendentes: number | null;
  setoresIncorrigiveis: number | null;
  // Contadores desde a fábrica, só informativos (agente >= 1.1.80; só discos com tabela SMART)
  errosCrc: number | null;
  comandosExpirados: number | null;
  errosNaoCorrigidos: number | null;
  desligamentosBruscos: number | null;
  errosLeitura: number | null;
  errosEscrita: number | null;
  raid: boolean;
  virtual: boolean;
  unidades: string[]; // letras das partições neste disco ("C:", "D:"), agente >= 1.1.77
  // Controladora RAID lida pelo perccli/MegaCli (agente >= 1.1.89)
  naControladora: boolean; // disco de verdade atrás da controladora
  estado: string | null; // "Online", "Com falha", "Reconstruindo"...
  slot: string | null; // "32:1"
  vd: string | null; // disco virtual do Windows casado com a controladora ("c0/v0")
  vdMembro: string | null; // disco virtual de que este disco faz parte
  raidNivel: string | null; // "RAID 5"
  raidEstado: string | null; // "Ótimo", "Degradado"
  raidMembros: number | null;
  errosMidia: number | null;
  outrosErros: number | null;
}

export interface RaidController {
  modelo: string;
  ferramenta: string | null;
  bateria: { estado: string; ok: boolean } | null;
}

export interface PhysicalDisks {
  disponivel: boolean;
  motivo: string | null;
  lidoHaMin: number | null;
  discos: PhysicalDisk[];
  controladoras: RaidController[];
  semUtilitarioRaid: boolean; // há RAID, mas o agente não achou como ler os discos
  peloSmartctl: boolean; // discos lidos pelo smartmontools (agente >= 1.1.90): sem o estado do RAID
}

export interface Telemetry {
  cpuPercent: number | null;
  ramPercent: number | null;
  ramUsedGb: number | null;
  ramTotalGb: number | null;
  disks: TelemetryDisk[];
  networks: TelemetryNet[];
  gpu: TelemetryGpu | null;
  otherGpus: TelemetryGpu[]; // demais placas de vídeo (agente >= 1.1.81)
  physical: PhysicalDisks | null;
}

export const LEVEL_COLOR: Record<HealthLevel, string> = {
  ok: "var(--ok)",
  warn: "var(--warn)",
  err: "var(--err)",
};

export const LEVEL_LABEL: Record<HealthLevel, string> = {
  ok: "Saudável",
  warn: "Atenção",
  err: "Crítico",
};

function num(v: unknown): number | null {
  return typeof v === "number" && Number.isFinite(v) ? v : null;
}

export function isVirtualNic(name: string): boolean {
  return /vEthernet|VMware|VirtualBox|Hyper-V|Loopback|isatap|Teredo|Bluetooth|TAP-|WireGuard|Npcap|ZeroTier|Tailscale|Docker|WSL/i.test(name);
}

const PHYSICAL_LEVELS: PhysicalDiskLevel[] = ["ok", "warn", "err", "indisponivel"];

export function parsePhysicalDisks(raw: unknown): PhysicalDisks | null {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) return null;
  const r = raw as Record<string, any>;
  if (!Array.isArray(r.discos)) return null;
  const str = (v: unknown) => (typeof v === "string" && v.trim().length > 0 ? v.trim() : null);
  const discos: PhysicalDisk[] = [];
  for (const d of r.discos) {
    if (!d || typeof d !== "object") continue;
    discos.push({
      modelo: str(d.modelo) ?? "Disco",
      serial: str(d.serial),
      tipo: str(d.tipo) ?? "",
      barramento: str(d.barramento),
      tamanhoBytes: num(d.tamanho),
      nivel: PHYSICAL_LEVELS.includes(d.nivel) ? d.nivel : "indisponivel",
      motivos: Array.isArray(d.motivos) ? d.motivos.filter((m: unknown) => typeof m === "string") : [],
      saude: str(d.saude),
      temperatura: num(d.temperatura),
      horasLigado: num(d.horas_ligado),
      vidaRestante: num(d.vida_restante),
      setoresRealocados: num(d.setores_realocados),
      setoresPendentes: num(d.setores_pendentes),
      setoresIncorrigiveis: num(d.setores_incorrigiveis),
      errosCrc: num(d.erros_crc),
      comandosExpirados: num(d.comandos_expirados),
      errosNaoCorrigidos: num(d.erros_nao_corrigidos_smart),
      desligamentosBruscos: num(d.desligamentos_bruscos),
      raid: d.raid === true || String(d.barramento ?? "").toUpperCase() === "RAID",
      virtual: d.virtual === true,
      unidades: Array.isArray(d.unidades)
        ? d.unidades.filter((u: unknown) => typeof u === "string").map((u: string) => u.toUpperCase())
        : [],
      errosLeitura: num(d.erros_leitura),
      errosEscrita: num(d.erros_escrita),
      naControladora: d.na_controladora === true,
      estado: str(d.estado),
      slot: str(d.slot),
      vd: str(d.vd),
      vdMembro: str(d.vd_membro),
      raidNivel: str(d.raid_nivel),
      raidEstado: str(d.raid_estado),
      raidMembros: num(d.raid_membros),
      errosMidia: num(d.erros_midia),
      outrosErros: num(d.outros_erros),
    });
  }
  const controladoras: RaidController[] = [];
  if (Array.isArray(r.controladoras)) {
    for (const c of r.controladoras) {
      if (!c || typeof c !== "object") continue;
      const b = c.bateria && typeof c.bateria === "object" ? c.bateria : null;
      controladoras.push({
        modelo: str(c.modelo) ?? "Controladora RAID",
        ferramenta: str(c.ferramenta),
        bateria: b ? { estado: str(b.estado) ?? "—", ok: b.ok === true } : null,
      });
    }
  }
  return {
    disponivel: r.disponivel === true,
    motivo: str(r.motivo),
    lidoHaMin: num(r.lido_ha_min),
    discos,
    controladoras,
    semUtilitarioRaid: r.sem_utilitario_raid === true,
    peloSmartctl: r.smartctl === true,
  };
}

// Nível geral dos discos físicos (null = sem SMART para avaliar)
export function physicalLevel(p: PhysicalDisks | null): HealthLevel | null {
  if (!p) return null;
  const niveis = p.discos.map((d) => d.nivel);
  if (niveis.includes("err")) return "err";
  if (niveis.includes("warn")) return "warn";
  if (niveis.includes("ok")) return "ok";
  return null;
}

export const PHYSICAL_LABEL: Record<PhysicalDiskLevel, string> = {
  ok: "Saudável",
  warn: "Atenção",
  err: "Crítico",
  indisponivel: "Sem SMART",
};

export interface SmartContadoresInput {
  setoresRealocados?: number | null;
  setoresPendentes?: number | null;
  setoresIncorrigiveis?: number | null;
  errosCrc?: number | null;
  comandosExpirados?: number | null;
  errosNaoCorrigidos?: number | null;
  desligamentosBruscos?: number | null;
}

// Soma dos setores ruins (realocados + pendentes + incorrigíveis); null quando o disco não informa nenhum deles
export function setoresRuins(d: SmartContadoresInput): number | null {
  const v = [d.setoresRealocados, d.setoresPendentes, d.setoresIncorrigiveis].filter(
    (x): x is number => typeof x === "number" && Number.isFinite(x)
  );
  return v.length ? v.reduce((a, b) => a + b, 0) : null;
}

// Formata setores ruins e contadores informativos do SMART (compartilhado entre servidor e NVR)
export function smartContadoresFatos(d: SmartContadoresInput): string[] {
  const fatos: string[] = [];
  const ruins = setoresRuins(d);
  if (ruins !== null) {
    fatos.push(ruins === 0 ? "nenhum setor ruim" : `${ruins.toLocaleString("pt-BR")} setor(es) ruim(ns)`);
  }
  const contadores: [number | null | undefined, string][] = [
    [d.errosCrc, "erro(s) de cabo (CRC)"],
    [d.comandosExpirados, "comando(s) expirado(s)"],
    [d.errosNaoCorrigidos, "erro(s) não corrigível(is)"],
    [d.desligamentosBruscos, "desligamento(s) brusco(s)"],
  ];
  for (const [n, texto] of contadores) {
    if (n) fatos.push(`${n.toLocaleString("pt-BR")} ${texto}`);
  }
  return fatos;
}

export interface DiskGroup {
  fisico: PhysicalDisk | null; // null = partições que não casaram com nenhum disco físico
  particoes: TelemetryDisk[];
  membros: PhysicalDisk[]; // discos de verdade do RAID, quando `fisico` é o disco virtual da controladora
}

// Junta cada partição (C:, D:) ao disco físico onde ela está. null quando o agente não informa as unidades
// (agente < 1.1.77, Linux ou sem SMART): aí o painel mostra partições e discos físicos separados, como antes.
export function groupDisks(t: Telemetry): DiskGroup[] | null {
  const p = t.physical;
  if (!p || !p.discos.some((d) => d.unidades.length > 0)) return null;
  const letra = (dev: string) => dev.trim().toUpperCase().slice(0, 2);
  const usadas = new Set<number>();
  // Discos de um RAID ficam dentro do grupo do disco virtual, não como grupo próprio
  const vds = new Set(p.discos.map((d) => d.vd).filter(Boolean));
  const grupos: DiskGroup[] = p.discos
    .filter((d) => !(d.vdMembro && vds.has(d.vdMembro)))
    .map((d) => {
      const particoes = t.disks.filter((part, i) => {
        if (usadas.has(i) || !d.unidades.includes(letra(part.device))) return false;
        usadas.add(i);
        return true;
      });
      const membros = d.vd ? p.discos.filter((m) => m.vdMembro === d.vd) : [];
      return { fisico: d, particoes, membros };
    });
  const soltas = t.disks.filter((_, i) => !usadas.has(i));
  if (soltas.length) grupos.push({ fisico: null, particoes: soltas, membros: [] });
  return grupos;
}

// Discos de verdade: o disco virtual de um RAID conta pelos discos que o formam, não como um a mais
export function contarFisicos(grupos: DiskGroup[]): number {
  return grupos.reduce((n, g) => n + (!g.fisico ? 0 : g.membros.length > 0 ? g.membros.length : 1), 0);
}

export function fmtHoras(h: number | null): string {
  if (h === null || !Number.isFinite(h)) return "—";
  if (h >= 24 * 365) {
    return `${(h / (24 * 365)).toLocaleString("pt-BR", { maximumFractionDigits: 1 })} anos`;
  }
  if (h >= 48) return `${Math.round(h / 24).toLocaleString("pt-BR")} dias`;
  return `${Math.round(h)} h`;
}

export function fmtBytes(b: number | null): string {
  if (b === null || !Number.isFinite(b) || b <= 0) return "—";
  const gb = b / 1e9; // tamanho de disco é anunciado em base 10
  return gb >= 1000
    ? `${(gb / 1000).toLocaleString("pt-BR", { maximumFractionDigits: 1 })} TB`
    : `${Math.round(gb).toLocaleString("pt-BR")} GB`;
}

export function parseTelemetry(raw: Record<string, any> | null | undefined): Telemetry | null {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) return null;

  const disks: TelemetryDisk[] = [];
  if (Array.isArray(raw.disks) && raw.disks.length > 0) {
    raw.disks.forEach((d, i) => {
      if (!d || typeof d !== "object") return;
      const rawDevice = (typeof d.device === "string" && d.device)
        || (typeof d.mountpoint === "string" && d.mountpoint)
        || `Disco ${i + 1}`;
      const device = rawDevice.replace(/\\+$/, "");
      const fstype = typeof d.fstype === "string" && d.fstype.trim().length > 0 ? d.fstype.trim() : null;
      const percent = num(d.percent);
      const totalGb = num(d.total_gb);
      const freeGb = num(d.free_gb);
      const usedGb = num(d.used_gb) ?? (totalGb !== null && freeGb !== null ? totalGb - freeGb : null);
      disks.push({ device, fstype, percent, totalGb, usedGb, freeGb });
    });
  } else if (num(raw.disk_percent) !== null || num(raw.disk_free_gb) !== null) {
    const totalGb = num(raw.disk_total_gb);
    const freeGb = num(raw.disk_free_gb);
    const usedGb = totalGb !== null && freeGb !== null ? totalGb - freeGb : null;
    disks.push({
      device: "C:",
      fstype: null,
      percent: num(raw.disk_percent),
      totalGb,
      freeGb,
      usedGb,
    });
  }

  const networks: TelemetryNet[] = [];
  if (Array.isArray(raw.networks)) {
    for (const n of raw.networks) {
      if (n && typeof n === "object" && typeof n.name === "string" && n.name.trim().length > 0) {
        networks.push({
          name: n.name.trim(),
          sentMbps: num(n.mbps_sent) ?? 0,
          recvMbps: num(n.mbps_recv) ?? 0,
          virtual: isVirtualNic(n.name),
        });
      }
    }
    networks.sort((a, b) => {
      if (a.virtual !== b.virtual) {
        return a.virtual ? 1 : -1;
      }
      const trafficA = a.sentMbps + a.recvMbps;
      const trafficB = b.sentMbps + b.recvMbps;
      return trafficB - trafficA;
    });
  }

  let gpu: TelemetryGpu | null = null;
  if (typeof raw.gpu_name === "string" && raw.gpu_name.trim().length > 0) {
    gpu = {
      name: raw.gpu_name.trim(),
      percent: num(raw.gpu_percent),
      memUsedMb: num(raw.gpu_memory_used),
      memTotalMb: num(raw.gpu_memory_total),
      temperatura: num(raw.gpu_temperature),
    };
  }
  const otherGpus: TelemetryGpu[] = (Array.isArray(raw.gpus) ? raw.gpus : [])
    .filter((g: any) => g && typeof g.nome === "string" && g.nome.trim())
    .map((g: any) => ({
      name: g.nome.trim(),
      percent: num(g.uso_percent),
      memUsedMb: num(g.mem_usada_mb),
      memTotalMb: num(g.mem_total_mb),
      temperatura: num(g.temperatura),
    }));

  const cpuPercent = num(raw.cpu_percent);
  const ramPercent = num(raw.ram_percent);
  const ramUsedGb = num(raw.ram_used_gb);
  const ramTotalGb = num(raw.ram_total_gb);

  const physical = parsePhysicalDisks(raw.discos_fisicos);

  if (cpuPercent === null && ramPercent === null && disks.length === 0 && networks.length === 0 && !gpu && !physical) {
    return null;
  }

  return {
    cpuPercent,
    ramPercent,
    ramUsedGb,
    ramTotalGb,
    disks,
    networks,
    gpu,
    otherGpus,
    physical,
  };
}

export function levelOf(p: number | null): HealthLevel | null {
  if (p === null || !Number.isFinite(p)) return null;
  if (p > CRIT_PCT) return "err";
  if (p > WARN_PCT) return "warn";
  return "ok";
}

export function overallLevel(t: Telemetry): HealthLevel | null {
  const levels: HealthLevel[] = [];

  const cpu = levelOf(t.cpuPercent);
  if (cpu) levels.push(cpu);

  const ram = levelOf(t.ramPercent);
  if (ram) levels.push(ram);

  for (const d of t.disks) {
    const l = levelOf(d.percent);
    if (l) levels.push(l);
  }

  if (t.gpu) {
    const gpuL = levelOf(t.gpu.percent);
    if (gpuL) levels.push(gpuL);
  }

  const fisico = physicalLevel(t.physical);
  if (fisico) levels.push(fisico);

  if (levels.length === 0) return null;
  if (levels.includes("err")) return "err";
  if (levels.includes("warn")) return "warn";
  return "ok";
}

export function worstDisk(disks: TelemetryDisk[]): TelemetryDisk | null {
  if (disks.length === 0) return null;
  let best: TelemetryDisk | null = null;
  for (const d of disks) {
    if (d.percent !== null) {
      if (!best || (best.percent !== null && d.percent > best.percent)) {
        best = d;
      }
    }
  }
  return best ?? disks[0];
}

export function fmtPct(v: number | null): string {
  if (v === null || !Number.isFinite(v)) return "—";
  return `${Math.round(v)}%`;
}

export function fmtGb(v: number | null): string {
  if (v === null || !Number.isFinite(v)) return "—";
  if (v >= 1024) {
    return `${(v / 1024).toLocaleString("pt-BR", { maximumFractionDigits: 2 })} TB`;
  }
  return `${v.toLocaleString("pt-BR", { maximumFractionDigits: 1 })} GB`;
}

export function fmtMb(v: number | null): string {
  if (v === null || !Number.isFinite(v)) return "—";
  if (v >= 1024) {
    return `${(v / 1024).toLocaleString("pt-BR", { maximumFractionDigits: 1 })} GB`;
  }
  return `${Math.round(v)} MB`;
}

export function fmtMbps(v: number): string {
  if (!Number.isFinite(v) || v <= 0) return "0 Mbps";
  if (v >= 1000) {
    return `${(v / 1000).toLocaleString("pt-BR", { maximumFractionDigits: 2 })} Gbps`;
  }
  if (v >= 1) {
    return `${v.toLocaleString("pt-BR", { maximumFractionDigits: 1 })} Mbps`;
  }
  return `${Math.round(v * 1000)} kbps`;
}

export function fmtAgo(ms: number): string {
  const s = Math.max(0, Math.floor(ms / 1000));
  if (s < 5) return "agora";
  if (s < 60) return `há ${s} s`;
  if (s < 3600) return `há ${Math.floor(s / 60)} min`;
  if (s < 86400) return `há ${Math.floor(s / 3600)} h`;
  return `há ${Math.floor(s / 86400)} d`;
}

export function fmtUptime(seconds: number | null): string {
  if (seconds === null || !Number.isFinite(seconds) || seconds < 0) return "—";
  const totalHours = Math.floor(seconds / 3600);
  if (totalHours < 1) return "<1 h";
  if (totalHours < 24) return `${totalHours} h`;
  const d = Math.floor(totalHours / 24);
  const h = totalHours % 24;
  if (h === 0) return `${d} d`;
  return `${d} d ${h} h`;
}

export function fmtIdade(dias: number | null): string {
  if (dias === null || !Number.isFinite(dias) || dias < 0) return "—";
  const d = Math.floor(dias);
  if (d === 0) return "menos de 1 dia";
  if (d < 30) return d === 1 ? "1 dia" : `${d} dias`;

  const anos = Math.floor(d / 365);
  const meses = Math.min(11, Math.floor((d % 365) / 30));

  const anosLabel = anos === 1 ? "1 ano" : `${anos} anos`;
  const mesesLabel = meses === 1 ? "1 mês" : `${meses} meses`;

  if (anos === 0) {
    return mesesLabel;
  }
  if (meses === 0) {
    return anosLabel;
  }
  return `${anosLabel} e ${mesesLabel}`;
}

export const TEMP_HD_ATENCAO = 50;
export const TEMP_HD_CRITICA = 60;

export function nivelTemperaturaHd(c: number | null): HealthLevel | null {
  if (c === null || !Number.isFinite(c)) return null;
  if (c > TEMP_HD_CRITICA) return "err";
  if (c > TEMP_HD_ATENCAO) return "warn";
  return "ok";
}

export const TEMP_HD_ESCALA_MAX = 70;
