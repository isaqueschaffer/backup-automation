import { useCallback, useEffect, useMemo, useState } from "react";
import { Plus, Trash2 } from "lucide-react";
import Modal from "../../../../components/Modal";
import CampoBusca from "../../../../components/CampoBusca";
import { useConfirm } from "../../../../components/ConfirmDialog";
import { useToast } from "../../../../components/Toast";
import { useSomenteLeitura } from "../../../../contexts/AuthContext";
import { apiErrorMessage } from "../../../../utils/errors";
import { casaBusca } from "../../../../utils/busca";
import {
  apagarSecao, criarSecao, listarSecoes, salvarSecao,
  ObjetoDoEquipamento, SecaoEquipamento,
} from "../../../../api/secoes";
import { COR_NIVEL } from "../../../Dashboards/widgets/statusComum";

// Seções de um equipamento: o admin dá um nome (ex.: "Bloco A") e marca os objetos dele (ONUs, câmeras, antenas,
// ramais, centrais de alarme). No dashboard, o componente "Seção" mostra só esses objetos.
export default function SecoesModal({ machineId, eqId, eqNome, onClose }: {
  machineId: string;
  eqId: string;
  eqNome: string;
  onClose: () => void;
}) {
  const somenteLeitura = useSomenteLeitura("equipamentos");
  const confirmar = useConfirm();
  const { toast } = useToast();
  const [secoes, setSecoes] = useState<SecaoEquipamento[] | null>(null);
  const [objetos, setObjetos] = useState<ObjetoDoEquipamento[]>([]);
  const [erro, setErro] = useState("");
  // null = nenhuma aberta; "" = nova seção
  const [aberta, setAberta] = useState<string | null>(null);
  const [nome, setNome] = useState("");
  const [marcados, setMarcados] = useState<string[]>([]);
  const [busca, setBusca] = useState("");
  const [salvando, setSalvando] = useState(false);

  const carregar = useCallback(async () => {
    try {
      const r = await listarSecoes(machineId, eqId);
      setSecoes(r.secoes);
      setObjetos(r.objetos);
      setErro("");
    } catch (e) {
      setErro(apiErrorMessage(e, "Não foi possível carregar as seções."));
    }
  }, [machineId, eqId]);

  useEffect(() => { carregar(); }, [carregar]);

  const abrir = (s: SecaoEquipamento | null) => {
    setAberta(s ? s.id : "");
    setNome(s ? s.nome : "");
    setMarcados(s ? s.objetos : []);
    setBusca("");
  };

  const porChave = useMemo(() => new Map(objetos.map((o) => [o.chave, o])), [objetos]);
  // Objetos marcados que o equipamento não reporta mais continuam na lista (para poder tirá-los)
  const todos = useMemo(() => {
    const sumidos = marcados.filter((c) => !porChave.has(c)).map<ObjetoDoEquipamento>((c) => ({
      chave: c, tipo: c.split(":")[0], nome: c.split(/[:|]/).pop() || c, grupo: "Sem dados agora",
      estado: "Sem dados", nivel: "neutro", detalhe: null,
    }));
    return [...objetos, ...sumidos];
  }, [objetos, marcados, porChave]);
  const visiveis = todos.filter((o) => casaBusca(busca, [o.nome, o.grupo, o.estado, o.detalhe]));
  const grupos = useMemo(() => {
    const mapa = new Map<string, ObjetoDoEquipamento[]>();
    for (const o of visiveis) mapa.set(o.grupo, [...(mapa.get(o.grupo) ?? []), o]);
    return Array.from(mapa.entries());
  }, [visiveis]);

  const alternar = (chave: string) =>
    setMarcados((m) => (m.includes(chave) ? m.filter((c) => c !== chave) : [...m, chave]));
  const marcarTodos = (lista: ObjetoDoEquipamento[], marcar: boolean) => {
    const chaves = lista.map((o) => o.chave);
    setMarcados((m) => (marcar ? [...m.filter((c) => !chaves.includes(c)), ...chaves] : m.filter((c) => !chaves.includes(c))));
  };

  const salvar = async () => {
    if (!nome.trim()) {
      toast("Dê um nome à seção.", "error");
      return;
    }
    setSalvando(true);
    try {
      if (aberta) await salvarSecao(machineId, eqId, aberta, nome.trim(), marcados);
      else await criarSecao(machineId, eqId, nome.trim(), marcados);
      toast("Seção salva.", "success");
      setAberta(null);
      await carregar();
    } catch (e) {
      toast(apiErrorMessage(e, "Não foi possível salvar a seção."), "error");
    } finally {
      setSalvando(false);
    }
  };

  const apagar = async (s: SecaoEquipamento) => {
    if (!(await confirmar({
      title: "Apagar seção",
      message: `Apagar a seção "${s.nome}"? Os componentes do dashboard que a mostram ficam vazios.`,
      confirmLabel: "Apagar",
      variant: "danger",
    }))) return;
    try {
      await apagarSecao(machineId, eqId, s.id);
      toast("Seção apagada.", "success");
      if (aberta === s.id) setAberta(null);
      await carregar();
    } catch (e) {
      toast(apiErrorMessage(e, "Não foi possível apagar a seção."), "error");
    }
  };

  const editando = aberta !== null && !somenteLeitura;
  const secaoAberta = secoes?.find((s) => s.id === aberta) ?? null;

  return (
    <Modal wide title={`Seções — ${eqNome}`} onClose={onClose}>
      <p style={{ fontSize: 12, color: "var(--text-muted)", marginTop: 0 }}>
        Separe os objetos deste equipamento em seções com o nome que quiser (ex.: "Bloco A"). No dashboard, o
        componente "Seção de equipamento" mostra só os objetos da seção escolhida. O backup e a coleta não mudam.
      </p>
      {erro && <div className="empty-state" style={{ color: "var(--err)" }}>{erro}</div>}
      {!secoes && !erro && <div style={{ display: "flex", justifyContent: "center", padding: 30 }}><span className="spinner" /></div>}
      {secoes && (
        <div style={{ display: "flex", gap: 16, flexWrap: "wrap", alignItems: "flex-start" }}>
          <div style={{ flex: "0 0 240px", display: "flex", flexDirection: "column", gap: 6 }}>
            {secoes.length === 0 && <div style={{ fontSize: 12, color: "var(--text-muted)" }}>Nenhuma seção ainda.</div>}
            {secoes.map((s) => (
              <div key={s.id} style={{ display: "flex", alignItems: "center", gap: 6 }}>
                <button type="button" className={`btn btn-sm ${aberta === s.id ? "btn-primary" : "btn-secondary"}`}
                  style={{ flex: 1, justifyContent: "space-between", display: "flex" }} onClick={() => abrir(s)}>
                  <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{s.nome}</span>
                  <span style={{ opacity: 0.7 }}>{s.objetos.length}</span>
                </button>
                {!somenteLeitura && (
                  <button type="button" className="btn btn-secondary btn-sm" title="Apagar a seção" onClick={() => apagar(s)}>
                    <Trash2 size={13} />
                  </button>
                )}
              </div>
            ))}
            {!somenteLeitura && (
              <button type="button" className="btn btn-secondary btn-sm" onClick={() => abrir(null)}
                style={{ display: "flex", alignItems: "center", gap: 6, justifyContent: "center" }}
                disabled={objetos.length === 0} title={objetos.length === 0 ? "O equipamento ainda não reportou objetos" : undefined}>
                <Plus size={13} /> Nova seção
              </button>
            )}
          </div>

          <div style={{ flex: "1 1 360px", minWidth: 0 }}>
            {aberta === null ? (
              <div style={{ fontSize: 12, color: "var(--text-muted)", padding: 8 }}>
                {objetos.length === 0
                  ? "O equipamento ainda não reportou objetos (ONUs, câmeras, antenas...). Aguarde a próxima leitura do agente."
                  : somenteLeitura ? "Escolha uma seção para ver os objetos dela." : "Escolha uma seção para editar, ou crie uma nova."}
              </div>
            ) : (
              <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
                {editando ? (
                  <input className="form-input" placeholder="Nome da seção (ex.: Bloco A)" maxLength={80}
                    value={nome} onChange={(e) => setNome(e.target.value)} autoFocus />
                ) : (
                  <div style={{ fontWeight: 600 }}>{secaoAberta?.nome}</div>
                )}
                <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                  <CampoBusca valor={busca} onChange={setBusca} largura={260} achados={visiveis.length} total={todos.length}
                    placeholder="Pesquisar nome, estado, OLT..." />
                  <span style={{ fontSize: 12, color: "var(--text-muted)" }}>{marcados.length} na seção</span>
                  {editando && (
                    <>
                      <button type="button" className="btn btn-secondary btn-sm" onClick={() => marcarTodos(visiveis, true)}>
                        Marcar os {busca ? "achados" : "todos"}
                      </button>
                      <button type="button" className="btn btn-secondary btn-sm" onClick={() => marcarTodos(visiveis, false)}>
                        Desmarcar os {busca ? "achados" : "todos"}
                      </button>
                    </>
                  )}
                </div>
                <div style={{ maxHeight: "50vh", overflowY: "auto", border: "1px solid var(--border)", borderRadius: 6, padding: 8 }}>
                  {grupos.length === 0 && <div style={{ fontSize: 12, color: "var(--text-muted)" }}>Nada encontrado.</div>}
                  {grupos.map(([grupo, lista]) => {
                    const daLista = editando ? lista : lista.filter((o) => marcados.includes(o.chave));
                    if (daLista.length === 0) return null;
                    return (
                      <div key={grupo} style={{ marginBottom: 8 }}>
                        <div style={{ display: "flex", justifyContent: "space-between", fontSize: 12, fontWeight: 600,
                          color: "var(--text-secondary)", borderBottom: "1px solid var(--border)", marginBottom: 4 }}>
                          <span>{grupo}</span>
                          {editando && lista.length > 1 && (
                            <button type="button" className="link-sublinha" style={{ background: "none", border: "none", cursor: "pointer", fontSize: 11, color: "var(--accent)" }}
                              onClick={() => marcarTodos(lista, !lista.every((o) => marcados.includes(o.chave)))}>
                              {lista.every((o) => marcados.includes(o.chave)) ? "desmarcar o grupo" : "marcar o grupo"}
                            </button>
                          )}
                        </div>
                        {daLista.map((o) => (
                          <label key={o.chave} style={{ display: "flex", alignItems: "center", gap: 8, padding: "2px 0 2px 6px", fontSize: 13, cursor: editando ? "pointer" : "default" }}>
                            {editando && <input type="checkbox" checked={marcados.includes(o.chave)} onChange={() => alternar(o.chave)} />}
                            <span style={{ width: 8, height: 8, borderRadius: "50%", background: COR_NIVEL[o.nivel], flexShrink: 0 }} />
                            <span style={{ flex: 1, minWidth: 0, overflowWrap: "anywhere" }}>
                              {o.nome}
                              {o.detalhe && <span style={{ color: "var(--text-muted)", fontSize: 11 }}> · {o.detalhe}</span>}
                            </span>
                            <span style={{ fontSize: 11, color: o.nivel === "ok" ? "var(--text-muted)" : COR_NIVEL[o.nivel] }}>{o.estado}</span>
                          </label>
                        ))}
                      </div>
                    );
                  })}
                </div>
                {editando && (
                  <div style={{ display: "flex", gap: 8, justifyContent: "flex-end" }}>
                    <button type="button" className="btn btn-secondary" onClick={() => setAberta(null)} disabled={salvando}>Cancelar</button>
                    <button type="button" className="btn btn-primary" onClick={salvar} disabled={salvando}>
                      {salvando ? "Salvando..." : "Salvar seção"}
                    </button>
                  </div>
                )}
              </div>
            )}
          </div>
        </div>
      )}
    </Modal>
  );
}
