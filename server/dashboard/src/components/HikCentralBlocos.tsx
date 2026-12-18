import { useState, type ReactNode } from "react";
import { HikCentralDados } from "../api/types";
import { COR_NIVEL, Linha } from "../pages/Dashboards/widgets/statusComum";
import { fmtDate } from "../utils/date";

// Blocos da leitura do HikCentral, usados na janela do equipamento e no widget do Dashboard por Cliente.
// Cada bloco só aparece se o servidor mandou os dados dele (o link público não recebe backup, licença nem IPs).

const apagado = { fontSize: 11, color: "var(--text-muted)" } as const;

const FREQUENCIA = { diario: "Diário", semanal: "Semanal", mensal: "Mensal" } as const;

function duracao(segundos: number): string {
  const dias = Math.floor(segundos / 86400);
  const horas = Math.floor((segundos % 86400) / 3600);
  if (dias > 0) return `${dias} d ${horas} h`;
  const minutos = Math.floor((segundos % 3600) / 60);
  return horas > 0 ? `${horas} h ${minutos} min` : `${minutos} min`;
}

// "2027-08-29" -> "29/08/2027" (data sem hora: não passa por fuso)
const dataCurta = (s: string | null | undefined) => (s ? s.slice(0, 10).split("-").reverse().join("/") : "—");

function Bloco({ titulo, resumo, children }: { titulo: string; resumo?: ReactNode; children?: ReactNode }) {
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 2, minWidth: 0 }}>
      <div style={{ display: "flex", justifyContent: "space-between", gap: 8, flexWrap: "wrap", alignItems: "baseline" }}>
        <span style={{ fontSize: 11, fontWeight: 700, textTransform: "uppercase", letterSpacing: "0.5px", color: "var(--text-muted)" }}>{titulo}</span>
        {resumo && <span style={{ fontSize: 11, color: "var(--text-secondary)" }}>{resumo}</span>}
      </div>
      {children}
    </div>
  );
}

// Mostra os primeiros itens e um botão para abrir o resto
function ListaCurta<T>({ itens, limite, render }: { itens: T[]; limite: number; render: (item: T, i: number) => ReactNode }) {
  const [tudo, setTudo] = useState(false);
  return (
    <>
      {(tudo ? itens : itens.slice(0, limite)).map(render)}
      {itens.length > limite && (
        <button type="button" onClick={() => setTudo(v => !v)}
          style={{ alignSelf: "flex-start", background: "none", border: "none", padding: "2px 0", cursor: "pointer", fontSize: 11, color: "var(--accent)" }}>
          {tudo ? "Mostrar menos" : `Mostrar mais ${itens.length - limite}`}
        </button>
      )}
    </>
  );
}

export default function HikCentralBlocos({ dados, limite = 5 }: { dados: Partial<HikCentralDados>; limite?: number }) {
  const { problemas = [], alarmes, gravadores = [], cameras, entradas_alarme: entradas, servidor, disponibilidade, backup, licenca } = dados;
  const uso = (rotulo: string, v: number | null) => (v == null ? null : `${rotulo} ${v}%`);

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
      {problemas.length > 0 ? (
        <Bloco titulo="Pontos de atenção">
          <ListaCurta itens={problemas} limite={Math.max(limite, 6)} render={(p, i) => <Linha key={i} nivel={p.nivel} nome={p.texto} />} />
        </Bloco>
      ) : (
        !dados.falha_leitura && <Linha nivel="ok" nome="Nenhum problema na última leitura" />
      )}

      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(min(240px, 100%), 1fr))", gap: 14 }}>
        {alarmes && (
          <Bloco titulo={`Alarmes (${alarmes.dias} dias)`}
            resumo={
              <>
                {alarmes.limitado ? "mais de " : ""}{alarmes.total}
                {alarmes.sem_confirmar > 0 && <span style={{ color: "var(--warn)" }}> · {alarmes.sem_confirmar} sem confirmar</span>}
              </>
            }>
            {alarmes.total === 0 && <span style={apagado}>Nenhum alarme no período.</span>}
            <ListaCurta itens={alarmes.por_nome} limite={limite} render={(a, i) => (
              <Linha key={`${a.nome}-${i}`} nivel={a.sem_confirmar > 0 ? "atencao" : "neutro"} nome={a.nome}
                detalhe={`último ${fmtDate(a.ultimo_em, { short: true })}`}
                direita={<span style={{ fontWeight: 600 }}>{a.total}×</span>} />
            )} />
            {alarmes.recentes.length > 0 && (
              <>
                <span style={{ ...apagado, marginTop: 4 }}>Mais recentes</span>
                <ListaCurta itens={alarmes.recentes} limite={3} render={(a, i) => (
                  <Linha key={`${a.inicio_em}-${i}`} nivel={a.confirmado ? "neutro" : "atencao"} nome={a.nome}
                    detalhe={[a.tipo, a.gravador].filter(Boolean).join(" · ")}
                    direita={<span style={{ color: "var(--text-muted)" }}>{fmtDate(a.inicio_em, { short: true })}</span>} />
                )} />
              </>
            )}
          </Bloco>
        )}

        {gravadores.length > 0 && (
          <Bloco titulo="Gravadores" resumo={`${gravadores.filter(g => g.online).length} de ${gravadores.length} online`}>
            <ListaCurta itens={gravadores} limite={Math.max(limite, 8)} render={(g, i) => {
              const detalhes = [
                g.ip,
                g.discos_anomalos.length > 0 ? `disco anômalo: ${g.discos_anomalos.join(", ")}` : g.discos_ok === false ? "exceção de disco" : null,
                g.hora_ok === false ? "hora fora de sincronia" : null,
              ].filter(Boolean).join(" · ");
              return (
                <Linha key={`${g.nome}-${i}`} nivel={g.nivel} nome={g.nome} detalhe={detalhes}
                  direita={
                    <span style={{ color: g.online ? "var(--text-muted)" : "var(--err)" }}>
                      {!g.online ? "offline" : g.uso_disco == null ? "online" : `disco ${g.uso_disco}%`}
                    </span>
                  } />
              );
            }} />
          </Bloco>
        )}

        {cameras && (
          <Bloco titulo="Câmeras no HikCentral"
            resumo={cameras.offline > 0
              ? <span style={{ color: "var(--warn)" }}>{cameras.offline} offline de {cameras.total}</span>
              : `${cameras.total} online`}>
            <ListaCurta itens={cameras.lista_offline} limite={limite} render={(c, i) => (
              <Linha key={`${c.nome}-${i}`} nivel="atencao" nome={c.nome} detalhe={c.gravador} />
            )} />
          </Bloco>
        )}

        {(servidor || entradas) && (
          <Bloco titulo="Servidor e entradas de alarme">
            {servidor && (
              <span style={{ fontSize: 12 }}>
                {[uso("CPU", servidor.cpu), uso("Memória", servidor.memoria), uso("Disco", servidor.disco)].filter(Boolean).join(" · ") || "Sem leitura do servidor."}
              </span>
            )}
            {entradas && (
              <>
                <span style={{ fontSize: 12, color: entradas.total_excecao > 0 ? "var(--warn)" : "var(--text-primary)" }}>
                  {entradas.total} entrada(s) de alarme{entradas.total_excecao > 0 ? `, ${entradas.total_excecao} com exceção` : ""}
                </span>
                <ListaCurta itens={entradas.com_excecao || []} limite={limite} render={(c, i) => (
                  <Linha key={`${c.nome}-${i}`} nivel="atencao" nome={c.nome} detalhe={c.gravador} />
                )} />
              </>
            )}
          </Bloco>
        )}

        {disponibilidade && (
          <Bloco titulo={`Disponibilidade (${disponibilidade.dias} dias)`}>
            {disponibilidade.gravacao.length > 0 && (
              <>
                <span style={apagado}>Integridade da gravação por dia</span>
                <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
                  {disponibilidade.gravacao.map((d, i) => (
                    <span key={`${d.dia}-${i}`} style={{ fontSize: 11, display: "flex", flexDirection: "column", alignItems: "center" }}>
                      <span style={{ fontWeight: 600, color: d.taxa != null && d.taxa < 99 ? COR_NIVEL.atencao : COR_NIVEL.ok }}>
                        {d.taxa == null ? "—" : `${Math.floor(d.taxa * 10) / 10}%`}
                      </span>
                      <span style={{ color: "var(--text-muted)" }}>{dataCurta(d.dia).slice(0, 5)}</span>
                    </span>
                  ))}
                </div>
              </>
            )}
            {disponibilidade.cameras.length > 0 && (
              <>
                <span style={{ ...apagado, marginTop: 4 }}>Câmeras que mais ficaram fora</span>
                <ListaCurta itens={disponibilidade.cameras} limite={limite} render={(c, i) => (
                  <Linha key={`${c.nome}-${i}`} nivel="neutro" nome={c.nome} detalhe={c.quedas > 0 ? `${c.quedas} queda(s)` : null}
                    direita={duracao(c.segundos_offline)} />
                )} />
              </>
            )}
          </Bloco>
        )}

        {(backup || licenca) && (
          <Bloco titulo="Backup e licença do HikCentral">
            {backup && (
              <>
                <Linha nivel={backup.falhou ? "critico" : backup.frequencia === "mensal" ? "atencao" : "ok"}
                  nome={`Agenda: ${backup.frequencia ? FREQUENCIA[backup.frequencia] : "não informada"}${backup.frequencia === "mensal" && backup.dia != null ? ` (dia ${backup.dia})` : ""}${backup.hora ? ` às ${backup.hora}` : ""}`}
                  detalhe={backup.mantidos != null ? `guarda ${backup.mantidos}` : null} />
                <span style={apagado}>
                  Último: {fmtDate(backup.ultimo_em, { empty: "nenhum encontrado" })}{backup.falhou ? " · falhou" : ""}
                  {backup.pasta ? ` · ${backup.pasta}` : ""}
                </span>
              </>
            )}
            {licenca && (
              <span style={{ fontSize: 12, marginTop: 4 }}>
                Câmeras licenciadas: {licenca.canais_usados ?? "—"} de {licenca.canais_total ?? "—"}
                <span style={{ ...apagado, display: "block" }}>
                  Licença {licenca.validade?.startsWith("2099") ? "sem prazo" : `até ${dataCurta(licenca.validade)}`}
                  {" · "}suporte até {dataCurta(licenca.suporte_ate)}
                </span>
              </span>
            )}
          </Bloco>
        )}
      </div>
    </div>
  );
}
