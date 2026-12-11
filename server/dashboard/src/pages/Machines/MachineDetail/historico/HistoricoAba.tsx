import { useCallback, useEffect, useState } from "react";
import { RefreshCw } from "lucide-react";
import { fetchHistorico, fetchOcorrencias, Ocorrencias, PeriodoHistorico, ResumoHistorico } from "../../../../api/historico";
import { fmtDate, localDateStr } from "../../../../utils/date";
import { apiErrorMessage } from "../../../../utils/errors";
import { CATEGORIAS, fmtDuracao, numeroBr } from "./formatos";
import SecaoBackups from "./SecaoBackups";
import SecaoDisponibilidade from "./SecaoDisponibilidade";
import SecaoEquipamentos from "./SecaoEquipamentos";
import SecaoServidor from "./SecaoServidor";
import TabelaOcorrencias from "./TabelaOcorrencias";

const PERIODOS: { id: PeriodoHistorico["periodo"]; rotulo: string }[] = [
  { id: "24h", rotulo: "24 h" },
  { id: "7d", rotulo: "7 dias" },
  { id: "30d", rotulo: "30 dias" },
  { id: "90d", rotulo: "90 dias" },
  { id: "1a", rotulo: "1 ano" },
];

function SecaoOcorrencias({ machineId, periodo }: { machineId: string; periodo: PeriodoHistorico }) {
  const [categoria, setCategoria] = useState("");
  const [limite, setLimite] = useState(30);
  const [dados, setDados] = useState<Ocorrencias | null>(null);

  useEffect(() => {
    let cancelado = false;
    fetchOcorrencias(machineId, periodo, categoria, limite)
      .then((d) => { if (!cancelado) setDados(d); })
      .catch(() => { if (!cancelado) setDados({ total: 0, itens: [] }); });
    return () => { cancelado = true; };
  }, [machineId, periodo, categoria, limite]);

  return (
    <section className="card hist-secao">
      <h3 className="section-title">Linha do tempo de ocorrências</h3>
      <select className="form-input" aria-label="Tipo de ocorrência" value={categoria} style={{ maxWidth: 320, width: "100%", marginBottom: 12 }}
        onChange={(e) => { setCategoria(e.target.value); setLimite(30); }}>
        <option value="">Todos os tipos</option>
        {Object.entries(CATEGORIAS).map(([id, rotulo]) => <option key={id} value={id}>{rotulo}</option>)}
      </select>
      {!dados ? <div className="loading-state"><div className="spinner" /></div> : <TabelaOcorrencias itens={dados.itens} />}
      {dados && dados.total > dados.itens.length && limite < 2000 && (
        <button type="button" className="btn btn-secondary btn-sm" style={{ marginTop: 10 }} onClick={() => setLimite((n) => Math.min(n + 100, 2000))}>
          Ver mais ({dados.total - dados.itens.length})
        </button>
      )}
    </section>
  );
}

export default function HistoricoAba({ machineId }: { machineId: string }) {
  const [periodo, setPeriodo] = useState<PeriodoHistorico>({ periodo: "7d" });
  const [personalizado, setPersonalizado] = useState(false);
  const [datas, setDatas] = useState(() => ({ de: localDateStr(new Date(Date.now() - 7 * 86400_000)), ate: localDateStr() }));
  const [dados, setDados] = useState<ResumoHistorico | null>(null);
  const [carregando, setCarregando] = useState(true);
  const [erro, setErro] = useState("");

  useEffect(() => {
    let cancelado = false;
    setCarregando(true);
    setErro("");
    fetchHistorico(machineId, periodo)
      .then((d) => { if (!cancelado) setDados(d); })
      .catch((e) => { if (!cancelado) { setDados(null); setErro(apiErrorMessage(e, "Erro ao carregar o histórico.")); } })
      .finally(() => { if (!cancelado) setCarregando(false); });
    return () => { cancelado = true; };
  }, [machineId, periodo]);

  // Objeto novo = recarrega todas as seções
  const atualizar = useCallback(() => setPeriodo((p) => ({ ...p })), []);

  const d = dados?.disponibilidade;
  const b = dados?.backups.totais;

  return (
    <div className="historico">
      <div className="hist-filtros">
        <div className="segmentado" role="group" aria-label="Período">
          {PERIODOS.map((p) => (
            <button key={p.id} type="button" className={!personalizado && periodo.periodo === p.id ? "ativo" : ""}
              onClick={() => { setPersonalizado(false); setPeriodo({ periodo: p.id }); }}>{p.rotulo}</button>
          ))}
          <button type="button" className={personalizado ? "ativo" : ""} onClick={() => setPersonalizado(true)}>Datas</button>
        </div>
        {personalizado && (
          <>
            <input type="date" className="form-input" aria-label="Data inicial" value={datas.de} max={datas.ate}
              onChange={(e) => setDatas((x) => ({ ...x, de: e.target.value }))} />
            <input type="date" className="form-input" aria-label="Data final" value={datas.ate} min={datas.de} max={localDateStr()}
              onChange={(e) => setDatas((x) => ({ ...x, ate: e.target.value }))} />
            <button type="button" className="btn btn-primary btn-sm" disabled={!datas.de || !datas.ate}
              onClick={() => setPeriodo({ periodo: periodo.periodo, ...datas })}>Aplicar</button>
          </>
        )}
        <button type="button" className="btn btn-secondary btn-sm" onClick={atualizar} disabled={carregando}>
          <RefreshCw size={13} /> Atualizar
        </button>
      </div>

      {dados && (
        <div className="hist-nota">
          {dados.gravando_desde
            ? `O histórico é gravado desde ${fmtDate(dados.gravando_desde)}; o que aconteceu antes disso não foi registrado (os backups antigos aparecem).`
            : "O histórico começa a ser gravado em instantes."}
        </div>
      )}

      {erro && <div className="empty-state">{erro}</div>}
      {carregando && !dados && !erro && <div className="loading-state"><div className="spinner" /></div>}

      {dados && d && b && (
        <div style={{ opacity: carregando ? 0.55 : 1 }}>
          <div className="hist-numeros">
            <div className="card"><span>Disponibilidade do agente</span><strong>{d.percentual === null ? "—" : `${numeroBr(d.percentual, 2)}%`}</strong></div>
            <div className="card"><span>Tempo offline</span><strong>{d.percentual === null ? "—" : d.offline_s ? fmtDuracao(d.offline_s) : "nenhum"}</strong></div>
            <div className="card"><span>Quedas</span><strong>{d.percentual === null ? "—" : d.quedas.length}</strong></div>
            <div className="card">
              <span>Backups OK</span>
              <strong>{b.percentual_ok === null ? "—" : `${numeroBr(b.percentual_ok)}%`}</strong>
              <small>{b.ok} de {b.total}</small>
            </div>
          </div>
          <SecaoDisponibilidade dados={dados} />
          <SecaoServidor dados={dados} />
          <SecaoBackups dados={dados} />
          <SecaoEquipamentos machineId={machineId} periodo={periodo} dados={dados} />
          <SecaoOcorrencias machineId={machineId} periodo={periodo} />
        </div>
      )}
    </div>
  );
}
