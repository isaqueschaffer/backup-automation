import { Activity, Archive, Cable, CalendarClock, CloudLightning, Download, Edit2, FileText, FolderOpen, FolderTree, Image, MonitorCheck, Pause, Phone, PlugZap, RadioTower, RefreshCw, RotateCcw, Siren, Trash2 } from "lucide-react";
import MenuAcoes from "../../../../components/MenuAcoes";
import { useState } from "react";
import { NVR } from "../../../../api/types";
import { baixarRelatorioEquipamento, linkBackupIndividual } from "../../../../api/client";
import { extractBlobError, saveBlob } from "../../../../utils/download";
import { fmtDate } from "../../../../utils/date";
import { apiErrorMessage } from "../../../../utils/errors";
import { AgendaBackup, fmtAgenda, normalizarAgenda } from "../../../../utils/agenda";
import { eqFazBackup } from "../utils";
import { eqCor, eqIcone } from "./eqTipos";

export { eqFazBackup };

// Agenda do backup do equipamento: a própria ou a da máquina/cliente (herdada)
function SeloAgenda({ eq, agendaMaquina }: { eq: NVR; agendaMaquina?: AgendaBackup }) {
  const propria = !!eq.agenda;
  const agenda = propria ? normalizarAgenda(eq.agenda) : agendaMaquina;
  if (!agenda) return null;
  const dica = `${propria ? "Agenda própria deste equipamento" : "Segue a agenda da máquina"}.\nÚltimo backup deste equipamento: ${fmtDate(eq.ultimo_backup_em, { empty: "ainda não registrado" })}`;
  return (
    <span title={dica} style={{ display: "inline-flex", alignItems: "center", gap: 4 }}>
      <CalendarClock size={12} /> {fmtAgenda(agenda)}
      <span style={{ opacity: 0.75 }}>{propria ? "· própria" : "· da máquina"}</span>
    </span>
  );
}

const fmtTamanho = (bytes?: number) =>
  !bytes ? "—" : bytes >= 1024 ** 3 ? `${(bytes / 1024 ** 3).toFixed(2)} GB` : `${(bytes / 1024 ** 2).toFixed(0)} MB`;

// "Backup completo só quando pedido": o guardado no servidor (data, tamanho) e o envio em andamento
function BackupGuardado({ eq, herdado }: { eq: NVR; herdado?: boolean }) {
  const isHerdado = Boolean(eq.backup_sob_demanda_herdado || herdado);
  if (!eq.backup_sob_demanda && !isHerdado && !eq.backup_guardado) return null;
  const g = eq.backup_guardado;
  const envio = eq.backup_guardado_envio;
  return (
    <span style={{ display: "inline-flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}
      title={g ? `Backup completo guardado no servidor: ${g.arquivo}` : "O backup completo ainda não chegou ao servidor."}>
      <Archive size={12} />
      {g ? (
        <>
          Guardado em {fmtDate(g.recebido_em, { short: true })} · {fmtTamanho(g.tamanho)}
          {isHerdado && <span style={{ opacity: 0.85 }}>(pelo cliente)</span>}
        </>
      ) : (
        <>{isHerdado ? "Modo só quando pedido (pelo cliente) · ainda não guardado" : "Backup completo ainda não guardado"}</>
      )}
      {envio && <span style={{ color: "var(--warn)" }}>· recebendo um novo ({fmtTamanho(envio.tamanho)})</span>}
    </span>
  );
}

// Selo do último "Testar conexão" gravado no equipamento
function SeloConexao({ eq }: { eq: NVR }) {
  const st = eq.conexao_status;
  const [cor, fundo, texto] = !st
    ? ["var(--text-muted)", "rgb(var(--tinta) / 0.05)", "Conexão não testada"]
    : st.ok
      ? ["var(--ok)", "var(--ok-bg)", "Conectado"]
      : ["var(--err)", "var(--err-bg)", "Falha na conexão"];
  const dica = st
    ? `${st.mensagem || ""}
Testado em ${fmtDate(st.testado_em)}`.trim()
    : "Use \"Testar\" para o agente conferir o IP e o login deste equipamento.";
  return (
    <span title={dica} style={{
      fontSize: 11, fontWeight: 600, padding: "2px 8px", borderRadius: 999, background: fundo, color: cor,
      display: "inline-flex", alignItems: "center", gap: 5, whiteSpace: "nowrap",
    }}>
      <span style={{ width: 6, height: 6, borderRadius: "50%", background: cor }} />
      {texto}{st ? ` · ${fmtDate(st.testado_em, { short: true })}` : ""}
    </span>
  );
}

// Tipos com objetos para separar em seções (igual a services/secoes.TIPOS_COM_SECOES)
const TIPOS_COM_SECOES = ["NVR", "DIGIFORT", "DEFENSE", "MIXED", "OLT", "ANTENA", "PABX"];

/** OLT gerenciada pela UNM2000 (FiberHome): fabricante UNM2000 ou sem fabricante (o padrão do cadastro de OLT). */
function ehUnm2000(eq: NVR) {
  if (eq.tipo !== "OLT") return false;
  const fabricante = String(eq.config_extra?.fabricante_olt || "").toUpperCase();
  return !fabricante || fabricante.includes("UNM");
}

export default function EqCard({ eq, destacado = false, machineId, sobDemandaCliente, agendaMaquina, somenteLeitura, podeBackup = !somenteLeitura, podeTestar = !somenteLeitura, onDelete, onViewCameras, onViewTelemetry, onViewOlt, onTestConexao, onViewAlarmes, onViewAntenas, onViewHikCentral, onViewPabx, onViewSecoes, onEdit, onToggleActive, onBackupAgora, onReiniciarUnm }: {
  eq: NVR;
  machineId?: string;
  sobDemandaCliente?: boolean;
  // Agenda que o equipamento herda quando não tem a própria (a da máquina ou a do Cliente)
  agendaMaquina?: AgendaBackup;
  somenteLeitura?: boolean;
  // "Fazer backup só deste" (grupo Backups); o resto do menu e o Editar seguem o somenteLeitura (grupo Equipamentos)
  podeBackup?: boolean;
  podeTestar?: boolean;
  onDelete: () => void;
  /** Veio de uma notificação: o cartão fica destacado por alguns segundos */
  destacado?: boolean;
  onViewCameras?: () => void;
  onViewTelemetry?: () => void;
  onViewOlt?: () => void;
  /** Só o super admin, em OLT UNM2000: reinicia os serviços da UNM2000 (quando ela para de exportar o backup) */
  onReiniciarUnm?: () => void;
  onTestConexao?: () => void;
  onViewAlarmes?: () => void;
  onViewAntenas?: () => void;
  onViewHikCentral?: () => void;
  onViewPabx?: () => void;
  /** Tela Seções do Cliente/Setor, filtrada neste equipamento */
  onViewSecoes?: () => void;
  onEdit: () => void;
  onToggleActive: () => void;
  // "Fazer backup só deste": fora da agenda, no próximo contato do agente
  onBackupAgora?: () => void;
}) {
  const color = eqCor(eq.tipo);
  const fazBackup = eqFazBackup(eq.tipo);
  const [baixando, setBaixando] = useState(false);
  const [erroDownload, setErroDownload] = useState("");
  const mId = eq.machine_id || machineId;
  const temBackup = Boolean(eq.backup_guardado || eq.ultimo_backup_em);

  const temPdf = ["OLT", "NVR", "DIGIFORT", "DEFENSE", "PABX", "ANTENA"].includes(eq.tipo);
  const [gerandoPdf, setGerandoPdf] = useState(false);

  // PDF com a última leitura guardada (o servidor não pede leitura nova ao agente)
  const baixarPdf = async () => {
    if (!mId) return;
    setGerandoPdf(true);
    setErroDownload("");
    try {
      const { blob, nome } = await baixarRelatorioEquipamento(mId, eq.id);
      saveBlob(blob, nome, "application/pdf");
    } catch (e) {
      setErroDownload(await extractBlobError(e));
    } finally {
      setGerandoPdf(false);
    }
  };

  const baixarIndividual = async () => {
    if (!mId || !temBackup) return;
    setBaixando(true);
    setErroDownload("");
    try {
      const { url } = await linkBackupIndividual(mId, eq.id);
      window.location.assign(url);
    } catch (e) {
      setErroDownload(apiErrorMessage(e, "Nenhum backup disponível para baixar."));
    } finally {
      setBaixando(false);
    }
  };

  return (
    <div id={`eq-card-${eq.id}`} className={destacado ? "eq-destacado" : undefined} style={{
      background: "var(--surface-2, rgb(var(--tinta) / 0.03))",
      border: "1px solid var(--border)", borderRadius: "var(--radius)",
      padding: "16px 20px", display: "flex", alignItems: "center", gap: 16, flexWrap: "wrap",
      transition: "border-color 0.15s", opacity: eq.active === false ? 0.6 : 1
    }}
      onMouseEnter={e => (e.currentTarget.style.borderColor = color)}
      onMouseLeave={e => (e.currentTarget.style.borderColor = "var(--border)")}
    >
      {/* Icon */}
      <div style={{
        width: 42, height: 42, borderRadius: "var(--radius-sm)", flexShrink: 0,
        background: `${color}18`, border: `1px solid ${color}40`,
        display: "flex", alignItems: "center", justifyContent: "center", color
      }}>
        {eqIcone(eq.tipo)}
      </div>

      {/* Info */}
      <div style={{ flex: "1 1 220px", minWidth: 0 }}>
        <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 4, flexWrap: "wrap" }}>
          <span style={{ fontWeight: 700, color: "var(--text-primary)", fontSize: 14 }}>{eq.name}</span>
          <span style={{ fontSize: 11, fontWeight: 600, padding: "2px 8px", borderRadius: 999, background: `${color}18`, color, border: `1px solid ${color}30` }}>
            {eq.tipo}
          </span>
          {eq.active === false && (
            <span style={{ fontSize: 11, fontWeight: 600, padding: "2px 8px", borderRadius: 999, background: `var(--warn-bg)`, color: "var(--warn)", border: `1px solid rgba(245,158,11,0.3)` }}>
              PAUSADO
            </span>
          )}
          <SeloConexao eq={eq} />
        </div>
        <div style={{ fontSize: 12, color: "var(--text-muted)", display: "flex", alignItems: "center", gap: 12, flexWrap: "wrap" }}>
          {eq.tipo === "OLT" || eq.tipo === "DIGIFORT" || eq.tipo === "HIKCENTRAL" ? (
            <span style={{ display: "flex", alignItems: "center", gap: 4 }}>
              <FolderOpen size={12} /> {eq.config_extra?.pasta_origem || "—"}
            </span>
          ) : (
            <>
              <span style={{ fontFamily: "monospace" }}>{eq.ip}</span>
              {eq.username && <span style={{ display: "flex", alignItems: "center", gap: 3 }}>👤 {eq.username}</span>}
            </>
          )}
          {fazBackup && <SeloAgenda eq={eq} agendaMaquina={agendaMaquina} />}
          {fazBackup && <BackupGuardado eq={eq} herdado={sobDemandaCliente} />}
        </div>
      </div>

      {/* Actions */}
      <div className="eq-acoes" style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap", marginLeft: "auto" }}>
        {(eq.tipo === "NVR" || eq.tipo === "DIGIFORT" || eq.tipo === "DEFENSE") && onViewCameras && (
          <button className="btn btn-secondary btn-sm" onClick={onViewCameras}
            style={{ display: "flex", alignItems: "center", gap: 6 }}>
            <Image size={13} /> Galeria e Gravações
          </button>
        )}
        {eq.tipo === "OLT" && onViewOlt && (
          eq.config_extra?.fabricante_olt === "VSOL" || eq.config_extra?.fabricante_olt === "HUAWEI"
          || String(eq.config_extra?.olts || "").trim()
        ) && (
          <button className="btn btn-secondary btn-sm" onClick={onViewOlt}
            style={{ display: "flex", alignItems: "center", gap: 6 }}>
            <Cable size={13} /> ONUs
          </button>
        )}
        {eq.tipo === "NVR" && onViewTelemetry && (
          <button className="btn btn-secondary btn-sm" onClick={onViewTelemetry}
            style={{ display: "flex", alignItems: "center", gap: 6 }}>
            <Activity size={13} /> Saúde
          </button>
        )}
        {eq.tipo === "ANTENA" && onViewAntenas && (
          <button className="btn btn-secondary btn-sm" onClick={onViewAntenas}
            style={{ display: "flex", alignItems: "center", gap: 6 }}>
            <RadioTower size={13} /> Antenas
          </button>
        )}
        {eq.tipo === "PABX" && eq.config_extra?.monitorar !== false && onViewPabx && (
          <button className="btn btn-secondary btn-sm" onClick={onViewPabx} title="Ramais, troncos, filas e saúde do PABX"
            style={{ display: "flex", alignItems: "center", gap: 6 }}>
            <Phone size={13} /> Telefonia
          </button>
        )}
        {eq.tipo === "DEFENSE" && onViewAlarmes && (
          <button className="btn btn-secondary btn-sm" onClick={onViewAlarmes}
            style={{ display: "flex", alignItems: "center", gap: 6 }}>
            <Siren size={13} /> Alarmes
          </button>
        )}
        {eq.tipo === "HIKCENTRAL" && eq.config_extra?.ler_api && onViewHikCentral && (
          <button className="btn btn-secondary btn-sm" onClick={onViewHikCentral} title="Alarmes, saúde, backup e licença lidos do HikCentral"
            style={{ display: "flex", alignItems: "center", gap: 6 }}>
            <MonitorCheck size={13} /> Situação
          </button>
        )}
        {TIPOS_COM_SECOES.includes(eq.tipo) && onViewSecoes && (
          <button type="button" className="btn btn-secondary btn-sm" onClick={onViewSecoes}
            title="Ponha os objetos deste equipamento (ONUs, câmeras, antenas...) nas seções do Cliente/Setor, para o dashboard"
            style={{ display: "flex", alignItems: "center", gap: 6 }}>
            <FolderTree size={13} /> Seções
          </button>
        )}
        {temPdf && (
          <button type="button" className="btn btn-secondary btn-sm" onClick={baixarPdf} disabled={gerandoPdf || !mId}
            title="PDF com a última leitura guardada deste equipamento: o que está com problema, há quanto tempo, e a lista completa"
            style={{ display: "flex", alignItems: "center", gap: 6 }}>
            <FileText size={13} /> {gerandoPdf ? "Gerando..." : "PDF"}
          </button>
        )}
        {fazBackup && (
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            onClick={baixarIndividual}
            disabled={!temBackup || baixando || !mId}
            title={
              !temBackup
                ? "Nenhum backup disponível ainda"
                : eq.backup_guardado
                  ? "Baixar backup completo guardado no servidor"
                  : "Baixar último backup deste equipamento"
            }
            style={{ display: "flex", alignItems: "center", gap: 6 }}
          >
            <Download size={13} /> {baixando ? "Gerando..." : "Baixar"}
          </button>
        )}
        {podeTestar && onTestConexao && (
          <button className="btn btn-secondary btn-sm" onClick={onTestConexao} title="O agente confere se alcança o equipamento e se o login funciona"
            style={{ display: "flex", alignItems: "center", gap: 6 }}>
            <PlugZap size={13} /> Testar
          </button>
        )}
        {(!somenteLeitura || (podeBackup && fazBackup && eq.active !== false && onBackupAgora)) && (
          <>
            {!somenteLeitura && (
              <button className="btn btn-secondary btn-sm" title="Editar equipamento" onClick={onEdit}
                style={{ display: "flex", alignItems: "center", gap: 6 }}>
                <Edit2 size={13} /> Editar
              </button>
            )}
            {/* Pausar e remover no menu: a lixeira não fica colada aos botões do dia a dia */}
            <MenuAcoes compacto rotulo={`Mais ações de ${eq.name}`} acoes={[
              ...(podeBackup && fazBackup && eq.active !== false && onBackupAgora ? [{
                rotulo: "Fazer backup só deste",
                icone: <CloudLightning size={14} />,
                onClick: onBackupAgora,
              }] : []),
              ...(onReiniciarUnm && ehUnm2000(eq) ? [{
                rotulo: "Reiniciar serviços da UNM2000",
                icone: <RotateCcw size={14} />,
                onClick: onReiniciarUnm,
              }] : []),
              ...(somenteLeitura ? [] : [
                {
                  rotulo: eq.active === false ? "Retomar backup" : "Pausar backup",
                  icone: eq.active === false ? <RefreshCw size={14} /> : <Pause size={14} />,
                  onClick: onToggleActive,
                },
                { rotulo: "Remover equipamento", icone: <Trash2 size={14} />, onClick: onDelete, perigo: true },
              ]),
            ]} />
          </>
        )}
      </div>
      {erroDownload && (
        <div role="alert" style={{ flexBasis: "100%", fontSize: 12, color: "var(--err)", marginTop: -4 }}>
          {erroDownload}
        </div>
      )}
    </div>
  );
}
