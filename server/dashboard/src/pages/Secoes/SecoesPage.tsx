import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { Plus, Trash2 } from "lucide-react";
import CampoBusca from "../../components/CampoBusca";
import { useConfirm } from "../../components/ConfirmDialog";
import { useToast } from "../../components/Toast";
import { useEditaSecoes, useRotulos } from "../../contexts/AuthContext";
import {
  apagarSecao, criarSecao, listarClientesDasSecoes, listarSecoes, salvarSecao,
  ClienteComSecoes, ObjetoDaSecao, Secao, SecoesDoCliente,
} from "../../api/secoes";
import { apiErrorMessage } from "../../utils/errors";
import { casaBusca } from "../../utils/busca";
import { lerFiltro, useFiltrosNaUrl } from "../../utils/filtrosNaUrl";
import ListaObjetos from "./components/ListaObjetos";

// Valor de "máquinas sem Cliente/Setor" no seletor e no endereço (?cliente=sem)
const SEM_CLIENTE = "sem";
const idDoCliente = (valor: string) => (valor === SEM_CLIENTE ? null : valor);

const ROTULO_TIPO: Record<string, string> = {
  camera: "Câmeras", onu: "ONUs", antena: "Antenas", ramal: "Ramais", tronco: "Troncos", central: "Centrais de alarme",
};

interface Edicao {
  id: string | null; // null = seção nova
  nome: string;
  marcados: Set<string>;
  alterada: boolean;
  ocultos: number; // objetos em máquinas que o usuário não vê: continuam na seção ao salvar
}

// Seções de cada Cliente/Setor: um nome (ex.: "Bloco A") e os objetos dele, de qualquer equipamento e máquina do mesmo
// Cliente. Nos dashboards, o componente "Seções" mostra só esses objetos. O endereço aceita ?cliente= e ?equipamento=
// (botão "Seções" do equipamento, na tela da máquina).
export default function SecoesPage() {
  const { singular, singularMin } = useRotulos();
  const somenteLeitura = !useEditaSecoes();
  const confirmar = useConfirm();
  const { toast } = useToast();
  const [params] = useSearchParams();
  const [clientes, setClientes] = useState<ClienteComSecoes[] | null>(null);
  const [cliente, setCliente] = useState(() => lerFiltro(params, "cliente"));
  const [equipamento, setEquipamento] = useState(() => lerFiltro(params, "equipamento"));
  const [dados, setDados] = useState<SecoesDoCliente | null>(null);
  const [erro, setErro] = useState("");
  const [edicao, setEdicao] = useState<Edicao | null>(null);
  const [busca, setBusca] = useState("");
  const [tipo, setTipo] = useState("");
  const [salvando, setSalvando] = useState(false);
  const pedido = useRef(0);
  useFiltrosNaUrl({ cliente, equipamento });

  const carregarClientes = useCallback(async () => {
    try {
      const lista = await listarClientesDasSecoes();
      setClientes(lista);
      setCliente((atual) => atual || (lista.length ? lista[0].cliente_id ?? SEM_CLIENTE : ""));
    } catch (e) {
      setErro(apiErrorMessage(e, "Não foi possível carregar as seções."));
    }
  }, []);

  const carregar = useCallback(async () => {
    if (!cliente) return;
    const seq = ++pedido.current;
    try {
      const r = await listarSecoes(idDoCliente(cliente));
      if (seq !== pedido.current) return; // resposta atrasada de outro Cliente
      setDados(r);
      setErro("");
    } catch (e) {
      if (seq === pedido.current) setErro(apiErrorMessage(e, "Não foi possível carregar as seções."));
    }
  }, [cliente]);

  useEffect(() => { carregarClientes(); }, [carregarClientes]);
  useEffect(() => { setDados(null); carregar(); }, [carregar]);

  const podeSair = async () =>
    !edicao?.alterada || confirmar({
      title: "Descartar alterações",
      message: "A seção aberta tem alterações que não foram salvas.",
      confirmLabel: "Descartar",
      variant: "warning",
    });

  const abrir = async (s: Secao | null) => {
    if (!(await podeSair())) return;
    setEdicao({ id: s?.id ?? null, nome: s?.nome ?? "", marcados: new Set(s?.objetos ?? []), alterada: false, ocultos: s?.ocultos ?? 0 });
    setBusca("");
  };

  const trocarCliente = async (valor: string) => {
    if (!(await podeSair())) return;
    setEdicao(null);
    setEquipamento("");
    setTipo("");
    setBusca("");
    setCliente(valor);
  };

  const marcar = (chaves: string[], sim: boolean) =>
    setEdicao((e) => {
      if (!e) return e;
      const marcados = new Set(e.marcados);
      for (const c of chaves) {
        if (sim) marcados.add(c);
        else marcados.delete(c);
      }
      return { ...e, marcados, alterada: true };
    });

  const equipamentos = useMemo(() => dados?.equipamentos ?? [], [dados]);
  const objetos = useMemo(() => dados?.objetos ?? [], [dados]);
  const tipos = useMemo(() => Array.from(new Set(objetos.map((o) => o.tipo))), [objetos]);
  // O equipamento do endereço pode não ter reportado nada ainda (ou não ser deste Cliente): aí o filtro não vale
  const filtroEquipamento = equipamentos.some((e) => e.id === equipamento) ? equipamento : "";
  const visiveis = useMemo(() => {
    const porId = new Map(equipamentos.map((e) => [e.id, e]));
    return objetos.filter((o: ObjetoDaSecao) => {
      if (filtroEquipamento && o.equipamento_id !== filtroEquipamento) return false;
      if (tipo && o.tipo !== tipo) return false;
      const e = porId.get(o.equipamento_id);
      return casaBusca(busca, [o.nome, o.grupo, o.estado, o.detalhe, e?.nome, e?.maquina]);
    });
  }, [objetos, equipamentos, filtroEquipamento, tipo, busca]);

  const salvar = async () => {
    if (!edicao) return;
    const nome = edicao.nome.trim();
    if (!nome) {
      toast("Dê um nome à seção.", "error");
      return;
    }
    setSalvando(true);
    try {
      const marcados = Array.from(edicao.marcados);
      if (edicao.id) await salvarSecao(edicao.id, nome, marcados);
      else await criarSecao(idDoCliente(cliente), nome, marcados);
      toast("Seção salva.", "success");
      setEdicao(null);
      await Promise.all([carregar(), carregarClientes()]);
    } catch (e) {
      toast(apiErrorMessage(e, "Não foi possível salvar a seção."), "error");
    } finally {
      setSalvando(false);
    }
  };

  const apagar = async (s: Secao) => {
    if (!(await confirmar({
      title: "Apagar seção",
      message: `Apagar a seção "${s.nome}"? Ela some dos dashboards que a mostram. Os equipamentos não mudam.`,
      confirmLabel: "Apagar",
      variant: "danger",
    }))) return;
    try {
      await apagarSecao(s.id);
      toast("Seção apagada.", "success");
      if (edicao?.id === s.id) setEdicao(null);
      await Promise.all([carregar(), carregarClientes()]);
    } catch (e) {
      toast(apiErrorMessage(e, "Não foi possível apagar a seção."), "error");
    }
  };

  const opcoesCliente = (clientes ?? []).map((c) => ({
    valor: c.cliente_id ?? SEM_CLIENTE,
    rotulo: `${c.nome ?? `Sem ${singularMin}`}${c.secoes ? ` (${c.secoes})` : ""}`,
  }));
  // Veio pelo endereço um Cliente que não tem o que separar em seções
  if (clientes && cliente && !opcoesCliente.some((o) => o.valor === cliente)) {
    opcoesCliente.unshift({ valor: cliente, rotulo: dados?.cliente ?? `Sem ${singularMin}` });
  }
  const filtrando = !!(busca.trim() || tipo || filtroEquipamento);

  return (
    <>
      <div className="page-header">
        <div>
          <h1 className="page-title">Seções</h1>
          <p className="page-subtitle">
            Separe as ONUs, câmeras, antenas, ramais e centrais de cada {singularMin} em grupos com o nome que quiser
            (ex.: “Bloco A”), juntando equipamentos diferentes. O componente “Seções” dos dashboards mostra esses grupos.
          </p>
        </div>
        {opcoesCliente.length > 0 && (
          <label style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 13 }}>
            <span className="text-muted">{singular}</span>
            <select className="form-input" style={{ minWidth: 220 }} value={cliente} onChange={(e) => trocarCliente(e.target.value)}>
              {opcoesCliente.map((o) => <option key={o.valor} value={o.valor}>{o.rotulo}</option>)}
            </select>
          </label>
        )}
      </div>

      {erro ? (
        <div className="empty-state">
          <div>{erro}</div>
          <button type="button" className="btn btn-secondary mt-2" onClick={() => { setErro(""); carregarClientes(); carregar(); }}>
            Tentar novamente
          </button>
        </div>
      ) : clientes?.length === 0 && !cliente ? (
        <div className="empty-state">
          Nenhum equipamento com objetos para separar (OLT, gravador, Digifort, Defense, antenas ou PABX).
        </div>
      ) : !dados ? (
        <div style={{ display: "flex", justifyContent: "center", padding: 60 }}><span className="spinner" /></div>
      ) : (
        <div style={{ display: "flex", gap: 16, flexWrap: "wrap", alignItems: "flex-start" }}>
          <div className="card" style={{ flex: "1 1 240px", maxWidth: 340, padding: 14, display: "flex", flexDirection: "column", gap: 6 }}>
            {dados.secoes.length === 0 && <div className="text-xs text-muted">Nenhuma seção ainda.</div>}
            {dados.secoes.map((s) => (
              <div key={s.id} style={{ display: "flex", alignItems: "center", gap: 6 }}>
                <button type="button" className={`btn btn-sm ${edicao?.id === s.id ? "btn-primary" : "btn-secondary"}`}
                  style={{ flex: 1, minWidth: 0, justifyContent: "space-between", display: "flex" }} onClick={() => abrir(s)} title={s.nome}>
                  <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{s.nome}</span>
                  <span style={{ opacity: 0.7 }}>{s.objetos.length}</span>
                </button>
                {!somenteLeitura && (
                  <button type="button" className="btn btn-secondary btn-sm" aria-label={`Apagar a seção ${s.nome}`} onClick={() => apagar(s)}
                    disabled={!!s.ocultos} title={s.ocultos ? "Tem objetos de máquinas que você não vê: só o administrador pode apagar" : "Apagar a seção"}>
                    <Trash2 size={13} />
                  </button>
                )}
              </div>
            ))}
            {!somenteLeitura && (
              <button type="button" className="btn btn-secondary btn-sm" onClick={() => abrir(null)} disabled={objetos.length === 0}
                style={{ display: "flex", alignItems: "center", gap: 6, justifyContent: "center" }}>
                <Plus size={13} /> Nova seção
              </button>
            )}
          </div>

          <div className="card" style={{ flex: "3 1 420px", minWidth: 0, padding: 16 }}>
            {equipamento && !filtroEquipamento && objetos.length > 0 && (
              <div className="text-xs text-muted" style={{ marginBottom: 10 }}>
                O equipamento escolhido ainda não reportou objetos: mostrando os demais do {singularMin}.
              </div>
            )}
            {!edicao ? (
              <div className="text-sm text-muted">
                {objetos.length === 0
                  ? "Os equipamentos daqui ainda não reportaram objetos (ONUs, câmeras, antenas...). Aguarde a próxima leitura do agente."
                  : somenteLeitura ? "Escolha uma seção para ver os objetos dela." : "Escolha uma seção para editar, ou crie uma nova."}
              </div>
            ) : (
              <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
                {somenteLeitura ? (
                  <div style={{ fontWeight: 600 }}>{edicao.nome}</div>
                ) : (
                  <input className="form-input" placeholder="Nome da seção (ex.: Bloco A)" aria-label="Nome da seção" maxLength={80} autoFocus
                    value={edicao.nome} onChange={(e) => setEdicao({ ...edicao, nome: e.target.value, alterada: true })} />
                )}
                <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                  <CampoBusca valor={busca} onChange={setBusca} largura={240} achados={visiveis.length} total={objetos.length}
                    placeholder="Pesquisar nome, estado, equipamento..." />
                  {tipos.length > 1 && (
                    <select className="form-input" style={{ width: "auto" }} aria-label="Tipo de objeto" value={tipo} onChange={(e) => setTipo(e.target.value)}>
                      <option value="">Todos os tipos</option>
                      {tipos.map((t) => <option key={t} value={t}>{ROTULO_TIPO[t] ?? t}</option>)}
                    </select>
                  )}
                  {equipamentos.length > 1 && (
                    <select className="form-input" style={{ width: "auto", maxWidth: 260 }} aria-label="Equipamento" value={filtroEquipamento}
                      onChange={(e) => setEquipamento(e.target.value)}>
                      <option value="">Todos os equipamentos</option>
                      {equipamentos.map((e) => <option key={e.id} value={e.id}>{e.nome} · {e.maquina}</option>)}
                    </select>
                  )}
                </div>
                <div style={{ display: "flex", alignItems: "center", gap: 12, flexWrap: "wrap", fontSize: 12 }}>
                  <span className="text-muted">
                    {edicao.marcados.size} na seção
                    {edicao.ocultos > 0 && ` (e mais ${edicao.ocultos} em máquinas que você não vê, que continuam nela)`}
                  </span>
                  {!somenteLeitura && (
                    <>
                      <button type="button" className="link-botao" style={{ color: "var(--accent-light)" }} disabled={visiveis.length === 0}
                        onClick={() => marcar(visiveis.map((o) => o.chave), true)}>
                        Marcar {filtrando ? `os ${visiveis.length} filtrados` : "todos"}
                      </button>
                      <button type="button" className="link-botao" style={{ color: "var(--accent-light)" }} disabled={visiveis.length === 0}
                        onClick={() => marcar(visiveis.map((o) => o.chave), false)}>
                        Desmarcar {filtrando ? "os filtrados" : "todos"}
                      </button>
                    </>
                  )}
                </div>
                <div style={{ maxHeight: "55vh", overflowY: "auto", border: "1px solid var(--border)", borderRadius: 6, padding: 10 }}>
                  <ListaObjetos key={edicao.id ?? "nova"} equipamentos={equipamentos} objetos={visiveis} marcados={edicao.marcados}
                    onMarcar={somenteLeitura ? undefined : marcar} abrirTodos={!!busca.trim()} />
                </div>
                {!somenteLeitura && (
                  <div style={{ display: "flex", gap: 8, justifyContent: "flex-end" }}>
                    <button type="button" className="btn btn-secondary" onClick={async () => { if (await podeSair()) setEdicao(null); }} disabled={salvando}>
                      Cancelar
                    </button>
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
    </>
  );
}
