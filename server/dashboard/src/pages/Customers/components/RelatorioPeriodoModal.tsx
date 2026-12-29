import { useMemo, useState } from "react";
import { ChevronDown, ChevronRight, Download, Search } from "lucide-react";
import { baixarRelatorioPeriodo } from "../../../api/client";
import { PeriodoHistorico } from "../../../api/historico";
import { Customer } from "../../../api/types";
import Modal from "../../../components/Modal";
import { useToast } from "../../../components/Toast";
import { useRotulos } from "../../../contexts/AuthContext";
import { extractBlobError, saveBlob } from "../../../utils/download";
import { localDateStr } from "../../../utils/date";

const PERIODOS: { id: PeriodoHistorico["periodo"]; rotulo: string }[] = [
  { id: "24h", rotulo: "24 h" },
  { id: "7d", rotulo: "Semanal" },
  { id: "30d", rotulo: "Mensal" },
  { id: "90d", rotulo: "90 dias" },
  { id: "1a", rotulo: "1 ano" },
];

// Relatório de período (botão Relatório da Visão Geral; até 23/12/2026 ficava na aba Clientes/Setores): a pessoa marca Clientes inteiros ou máquinas soltas e escolhe o
// período como no Histórico da máquina. Sai um PDF só, com uma parte por Cliente, gerado na hora pelo servidor.
// Cliente com todas as máquinas marcadas vai como Cliente inteiro (URL curta); os demais, máquina a máquina.
export default function RelatorioPeriodoModal({ customers, onClose }: { customers: Customer[]; onClose: () => void }) {
  const { toast } = useToast();
  const { singularMin, pluralMin } = useRotulos();
  const [marcadas, setMarcadas] = useState<Set<string>>(() => new Set());
  const [abertos, setAbertos] = useState<Set<string>>(() => new Set());
  const [busca, setBusca] = useState("");
  const [periodo, setPeriodo] = useState<PeriodoHistorico["periodo"]>("30d");
  const [personalizado, setPersonalizado] = useState(false);
  const [datas, setDatas] = useState(() => ({ de: localDateStr(new Date(Date.now() - 30 * 86400_000)), ate: localDateStr() }));
  const [gerando, setGerando] = useState(false);

  const comMaquinas = useMemo(() => customers.filter(c => c.machines.length > 0), [customers]);
  const visiveis = useMemo(() => {
    const termo = busca.trim().toLowerCase();
    if (!termo) return comMaquinas;
    return comMaquinas.filter(c => c.name.toLowerCase().includes(termo) || c.machines.some(m => m.name.toLowerCase().includes(termo)));
  }, [comMaquinas, busca]);

  const alternar = (ids: string[], marcar: boolean) => setMarcadas(atual => {
    const novo = new Set(atual);
    ids.forEach(id => (marcar ? novo.add(id) : novo.delete(id)));
    return novo;
  });
  const alternarAberto = (id: string) => setAbertos(atual => {
    const novo = new Set(atual);
    if (novo.has(id)) novo.delete(id); else novo.add(id);
    return novo;
  });

  const todasVisiveis = visiveis.flatMap(c => c.machines.map(m => m.id));
  const tudoMarcado = todasVisiveis.length > 0 && todasVisiveis.every(id => marcadas.has(id));
  const datasOk = !personalizado || (!!datas.de && !!datas.ate && datas.de <= datas.ate);

  const baixar = async () => {
    const clientes: string[] = [];
    const maquinas: string[] = [];
    for (const c of comMaquinas) {
      const ids = c.machines.map(m => m.id).filter(id => marcadas.has(id));
      if (ids.length === c.machines.length) clientes.push(c.id);
      else maquinas.push(...ids);
    }
    if (!clientes.length && !maquinas.length) return;
    setGerando(true);
    try {
      const { blob, nome } = await baixarRelatorioPeriodo({ clientes, maquinas },
        personalizado ? { periodo, de: datas.de, ate: datas.ate } : { periodo });
      saveBlob(blob, nome, "application/pdf");
      onClose();
    } catch (e) {
      toast(await extractBlobError(e), "error");
    } finally {
      setGerando(false);
    }
  };

  return (
    <Modal title="Relatório" width={640} onClose={() => { if (!gerando) onClose(); }}>
      <p className="text-sm text-muted" style={{ marginTop: 0, marginBottom: 14 }}>
        PDF das máquinas escolhidas, separado por {singularMin}. Começa pela situação atual: o que está com problema
        (ONUs, câmeras, ramais, antenas, alarmes) e há quanto tempo. No final vem o histórico do período:
        disponibilidade do agente, ocorrências e o resumo de cada equipamento e do servidor.
      </p>

      <div className="form-group">
        <label className="form-label">Período</label>
        <div className="hist-filtros" style={{ marginBottom: 0 }}>
          <div className="segmentado" role="group" aria-label="Período">
            {PERIODOS.map(p => (
              <button key={p.id} type="button" className={!personalizado && periodo === p.id ? "ativo" : ""}
                onClick={() => { setPersonalizado(false); setPeriodo(p.id); }}>{p.rotulo}</button>
            ))}
            <button type="button" className={personalizado ? "ativo" : ""} onClick={() => setPersonalizado(true)}>Datas</button>
          </div>
          {personalizado && (
            <>
              <input type="date" className="form-input" aria-label="Data inicial" value={datas.de} max={datas.ate}
                onChange={e => setDatas(x => ({ ...x, de: e.target.value }))} />
              <input type="date" className="form-input" aria-label="Data final" value={datas.ate} min={datas.de} max={localDateStr()}
                onChange={e => setDatas(x => ({ ...x, ate: e.target.value }))} />
            </>
          )}
        </div>
      </div>

      <div className="form-group">
        <div className="flex" style={{ justifyContent: "space-between", alignItems: "center", marginBottom: 6 }}>
          <label className="form-label" style={{ marginBottom: 0 }}>
            {pluralMin.charAt(0).toUpperCase() + pluralMin.slice(1)} e máquinas
          </label>
          <span className="text-xs text-muted">{marcadas.size} máquina(s) marcada(s)</span>
        </div>
        <div className="flex gap-2" style={{ marginBottom: 8, alignItems: "center" }}>
          <div style={{ position: "relative", flex: 1 }}>
            <Search size={14} style={{ position: "absolute", left: 10, top: "50%", transform: "translateY(-50%)", color: "var(--text-muted)" }} />
            <input className="form-input" style={{ paddingLeft: 30 }} placeholder={`Buscar ${singularMin} ou máquina`}
              value={busca} onChange={e => setBusca(e.target.value)} aria-label="Buscar" />
          </div>
          <button type="button" className="btn btn-secondary btn-sm" disabled={!todasVisiveis.length}
            onClick={() => alternar(todasVisiveis, !tudoMarcado)}>
            {tudoMarcado ? "Desmarcar todos" : "Marcar todos"}
          </button>
        </div>
        <div style={{ maxHeight: 320, overflowY: "auto", border: "1px solid var(--border)", borderRadius: 8, padding: "4px 0" }}>
          {visiveis.length === 0 ? (
            <div className="text-sm text-muted" style={{ padding: 14 }}>
              {comMaquinas.length ? "Nada encontrado." : `Nenhum ${singularMin} com máquinas.`}
            </div>
          ) : visiveis.map(c => {
            const ids = c.machines.map(m => m.id);
            const qtd = ids.filter(id => marcadas.has(id)).length;
            const aberto = abertos.has(c.id) || !!busca.trim();
            return (
              <div key={c.id}>
                <div className="flex gap-2" style={{ alignItems: "center", padding: "5px 10px" }}>
                  <button type="button" className="btn-icon" aria-label={aberto ? "Recolher" : "Ver máquinas"}
                    onClick={() => alternarAberto(c.id)} style={{ padding: 2 }}>
                    {aberto ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
                  </button>
                  <label className="flex gap-2" style={{ alignItems: "center", cursor: "pointer", flex: 1, margin: 0 }}>
                    <input type="checkbox" checked={qtd === ids.length}
                      ref={el => { if (el) el.indeterminate = qtd > 0 && qtd < ids.length; }}
                      onChange={e => alternar(ids, e.target.checked)} />
                    <span style={{ fontWeight: 600 }}>{c.name}</span>
                  </label>
                  <span className="text-xs text-muted">{qtd ? `${qtd}/${ids.length}` : `${ids.length} máquina(s)`}</span>
                </div>
                {aberto && c.machines.map(m => (
                  <label key={m.id} className="flex gap-2" style={{ alignItems: "center", padding: "3px 10px 3px 52px", cursor: "pointer", margin: 0 }}>
                    <input type="checkbox" checked={marcadas.has(m.id)} onChange={e => alternar([m.id], e.target.checked)} />
                    <span className="text-sm">{m.name}</span>
                  </label>
                ))}
              </div>
            );
          })}
        </div>
      </div>

      <div className="flex gap-3 mt-4" style={{ justifyContent: "flex-end" }}>
        <button type="button" className="btn btn-secondary" onClick={onClose} disabled={gerando}>Cancelar</button>
        <button type="button" className="btn btn-primary" onClick={baixar} disabled={gerando || !marcadas.size || !datasOk}>
          {gerando ? <span className="spinner spinner-sm" /> : <Download size={15} />} Baixar PDF
        </button>
      </div>
    </Modal>
  );
}
