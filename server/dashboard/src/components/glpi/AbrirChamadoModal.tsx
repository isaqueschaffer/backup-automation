import { FormEvent, useEffect, useMemo, useRef, useState } from "react";
import { ExternalLink, ImagePlus, Images, Upload, X } from "lucide-react";
import {
  abrirChamadoGlpi, fetchGlpiCategorias, fetchMiniaturaReferencia, fetchReferenciasChamado, fetchSugestaoChamado,
  GlpiCameraReferencia, GlpiCategoria, GlpiTipoChamado,
} from "../../api/glpi";
import Modal from "../Modal";
import { useToast } from "../Toast";
import { apiErrorMessage } from "../../utils/errors";
import { casaBusca } from "../../utils/busca";

const URGENCIAS = [
  { valor: 1, rotulo: "Muito baixa" },
  { valor: 2, rotulo: "Baixa" },
  { valor: 3, rotulo: "Média" },
  { valor: 4, rotulo: "Alta" },
  { valor: 5, rotulo: "Muito alta" },
];
const MAX_IMAGENS = 12;            // o servidor recusa mais que isso
const MAX_LADO = 1600;             // fotos do celular/computador são reduzidas antes de enviar
const MAX_ARQUIVO = 25 * 1024 * 1024;

type Anexo =
  | { chave: string; tipo: "ref"; camera: GlpiCameraReferencia }
  | { chave: string; tipo: "arquivo"; nome: string; base64: string };

const legendaCamera = (c: GlpiCameraReferencia) => `${c.maquina} > ${c.equipamento} > ${c.camera}`;

// Converte a foto escolhida em JPEG base64 (sem o prefixo data:), com o lado maior em até MAX_LADO
function fotoParaJpegBase64(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const url = URL.createObjectURL(file);
    const img = new window.Image();
    img.onload = () => {
      URL.revokeObjectURL(url);
      const escala = Math.min(1, MAX_LADO / Math.max(img.naturalWidth, img.naturalHeight));
      const canvas = document.createElement("canvas");
      canvas.width = Math.round(img.naturalWidth * escala);
      canvas.height = Math.round(img.naturalHeight * escala);
      const ctx = canvas.getContext("2d");
      if (!ctx) { reject(new Error("O navegador não conseguiu processar a imagem.")); return; }
      ctx.drawImage(img, 0, 0, canvas.width, canvas.height);
      resolve(canvas.toDataURL("image/jpeg", 0.85).split(",")[1]);
    };
    img.onerror = () => { URL.revokeObjectURL(url); reject(new Error(`"${file.name}" não é uma imagem válida.`)); };
    img.src = url;
  });
}

// Abre um chamado no GLPI para o Cliente (ou para uma máquina dele), no mesmo padrão do chamado automático: título
// "<Cliente> POP", urgência média, categoria Manutenção, atribuído ao controller e, havendo câmeras offline, a
// relação delas na descrição com as imagens de referência já anexadas. Quem abre revisa antes de enviar.
export default function AbrirChamadoModal({ customerId, machineId, onAberto, onClose }: {
  customerId: string;
  machineId?: string | null;
  onAberto?: () => void;
  onClose: () => void;
}) {
  const { toast } = useToast();
  const [carregando, setCarregando] = useState(true);
  const [erro, setErro] = useState<string | null>(null);
  const [entidade, setEntidade] = useState<string | null>(null);
  const [semEntidade, setSemEntidade] = useState(false);
  const [categorias, setCategorias] = useState<GlpiCategoria[]>([]);
  const [titulo, setTitulo] = useState("");
  const [descricao, setDescricao] = useState("");
  const [tipo, setTipo] = useState<GlpiTipoChamado>("INCIDENTE");
  const [urgencia, setUrgencia] = useState(3);
  const [categoriaId, setCategoriaId] = useState("");
  const [atribuirA, setAtribuirA] = useState("controller");
  const [atribuir, setAtribuir] = useState(true);
  const [offline, setOffline] = useState<GlpiCameraReferencia[]>([]);
  const [anexos, setAnexos] = useState<Anexo[]>([]);
  const [miniaturas, setMiniaturas] = useState<Record<string, string | null>>({});
  const [escolher, setEscolher] = useState(false);
  const [referencias, setReferencias] = useState<GlpiCameraReferencia[] | null>(null);
  const [buscaRef, setBuscaRef] = useState("");
  const [zoom, setZoom] = useState<{ src: string; titulo: string } | null>(null);
  const [enviando, setEnviando] = useState(false);
  const [aberto, setAberto] = useState<{ id: number; link: string } | null>(null);
  const arquivoInput = useRef<HTMLInputElement>(null);
  const urlsCriadas = useRef<string[]>([]);

  useEffect(() => () => { urlsCriadas.current.forEach((u) => URL.revokeObjectURL(u)); }, []);

  useEffect(() => {
    let vivo = true;
    Promise.all([fetchSugestaoChamado(customerId, machineId), fetchGlpiCategorias().catch(() => [])])
      .then(([s, cats]) => {
        if (!vivo) return;
        setSemEntidade(s.glpi_entidade_id === null);
        setEntidade(s.glpi_entidade_nome);
        setTitulo(s.titulo);
        setDescricao(s.descricao);
        setUrgencia(s.urgencia ?? 3);
        setCategorias(cats);
        if (s.categoria_id && cats.some((c) => c.id === s.categoria_id)) setCategoriaId(String(s.categoria_id));
        if (s.atribuir_a) setAtribuirA(s.atribuir_a);
        const off = s.cameras_offline ?? [];
        setOffline(off);
        setAnexos(off.filter((c) => c.tem_referencia).slice(0, MAX_IMAGENS)
          .map((c) => ({ chave: `ref:${c.camera_id}`, tipo: "ref" as const, camera: c })));
      })
      .catch((e) => { if (vivo) setErro(apiErrorMessage(e, "Não foi possível preparar o chamado.")); })
      .finally(() => { if (vivo) setCarregando(false); });
    return () => { vivo = false; };
  }, [customerId, machineId]);

  // Miniaturas das referências escolhidas, uma vez por câmera
  useEffect(() => {
    const faltam = anexos.filter((a): a is Extract<Anexo, { tipo: "ref" }> => a.tipo === "ref")
      .map((a) => a.camera.camera_id).filter((id) => !(id in miniaturas));
    if (faltam.length === 0) return;
    setMiniaturas((m) => ({ ...m, ...Object.fromEntries(faltam.map((id) => [id, null])) }));
    faltam.forEach((id) => {
      fetchMiniaturaReferencia(customerId, id)
        .then((url) => { urlsCriadas.current.push(url); setMiniaturas((m) => ({ ...m, [id]: url })); })
        .catch(() => setMiniaturas((m) => ({ ...m, [id]: "" })));
    });
  }, [anexos, miniaturas, customerId]);

  const abrirEscolha = () => {
    setEscolher((v) => !v);
    if (referencias === null) {
      fetchReferenciasChamado(customerId, machineId)
        .then(setReferencias)
        .catch((e) => { setReferencias([]); toast(apiErrorMessage(e, "Erro ao listar as imagens de referência."), "error"); });
    }
  };

  const escolhidas = useMemo(() => new Set(anexos.filter((a) => a.tipo === "ref")
    .map((a) => (a as Extract<Anexo, { tipo: "ref" }>).camera.camera_id)), [anexos]);

  const alternarReferencia = (c: GlpiCameraReferencia) => {
    if (escolhidas.has(c.camera_id)) {
      setAnexos((l) => l.filter((a) => a.chave !== `ref:${c.camera_id}`));
      return;
    }
    if (anexos.length >= MAX_IMAGENS) { toast(`No máximo ${MAX_IMAGENS} imagens por chamado.`, "error"); return; }
    setAnexos((l) => [...l, { chave: `ref:${c.camera_id}`, tipo: "ref", camera: c }]);
  };

  const adicionarArquivos = async (files: FileList | null) => {
    if (!files?.length) return;
    const lista = Array.from(files);
    const livres = MAX_IMAGENS - anexos.length;
    if (lista.length > livres) toast(`No máximo ${MAX_IMAGENS} imagens por chamado: só ${Math.max(0, livres)} entraram.`, "info");
    const novos: Anexo[] = [];
    for (const f of lista.slice(0, Math.max(0, livres))) {
      if (!f.type.startsWith("image/")) { toast(`"${f.name}" não é imagem.`, "error"); continue; }
      if (f.size > MAX_ARQUIVO) { toast(`"${f.name}" passa de 25 MB.`, "error"); continue; }
      try {
        novos.push({ chave: `arq:${Date.now()}:${f.name}:${novos.length}`, tipo: "arquivo", nome: f.name, base64: await fotoParaJpegBase64(f) });
      } catch (e) {
        toast(e instanceof Error ? e.message : "Imagem inválida.", "error");
      }
    }
    if (novos.length) setAnexos((l) => [...l, ...novos]);
  };

  const srcDo = (a: Anexo) => a.tipo === "arquivo" ? `data:image/jpeg;base64,${a.base64}` : (miniaturas[a.camera.camera_id] || "");
  const tituloDo = (a: Anexo) => a.tipo === "arquivo" ? a.nome : legendaCamera(a.camera);

  const enviar = async (ev: FormEvent) => {
    ev.preventDefault();
    if (titulo.trim().length < 3) { toast("Escreva um título com pelo menos 3 letras.", "error"); return; }
    if (!descricao.trim()) { toast("Descreva o problema.", "error"); return; }
    setEnviando(true);
    try {
      const r = await abrirChamadoGlpi(customerId, {
        titulo: titulo.trim(),
        descricao,
        tipo,
        urgencia,
        categoria_id: categoriaId ? Number(categoriaId) : null,
        machine_id: machineId ?? null,
        referencias: anexos.filter((a) => a.tipo === "ref").map((a) => (a as Extract<Anexo, { tipo: "ref" }>).camera.camera_id),
        imagens: anexos.filter((a) => a.tipo === "arquivo").map((a) => {
          const arq = a as Extract<Anexo, { tipo: "arquivo" }>;
          return { nome: arq.nome.slice(0, 120), image_base64: arq.base64 };
        }),
        atribuir_controller: atribuir,
      });
      setAberto(r);
      toast(`Chamado #${r.id} aberto no GLPI.`, "success");
      onAberto?.();
    } catch (e) {
      toast(apiErrorMessage(e, "Erro ao abrir o chamado no GLPI."), "error");
    } finally {
      setEnviando(false);
    }
  };

  const fechar = () => { if (!enviando) onClose(); };
  const refsFiltradas = (referencias ?? []).filter((c) => casaBusca(buscaRef, [c.maquina, c.equipamento, c.camera]));

  return (
    <Modal title="Abrir chamado no GLPI" onClose={fechar} width={760}>
      {carregando ? (
        <div className="loading-state"><div className="spinner" /></div>
      ) : erro ? (
        <div className="empty-state" style={{ padding: 24 }}>{erro}</div>
      ) : semEntidade ? (
        <div className="empty-state" style={{ padding: 24 }}>
          Este cliente ainda não está ligado a uma entidade do GLPI. Faça o vínculo na seção "Chamados do GLPI" da
          tela do cliente.
        </div>
      ) : aberto ? (
        <div style={{ textAlign: "center", padding: "16px 0" }}>
          <p style={{ marginBottom: 16 }}>Chamado <strong>#{aberto.id}</strong> aberto em {entidade}.</p>
          <div style={{ display: "flex", justifyContent: "center", gap: 10 }}>
            <a className="btn btn-secondary" href={aberto.link} target="_blank" rel="noopener noreferrer">
              <ExternalLink size={14} /> Ver no GLPI
            </a>
            <button type="button" className="btn btn-primary" onClick={onClose}>Fechar</button>
          </div>
        </div>
      ) : (
        <form onSubmit={enviar}>
          <p className="text-sm text-muted" style={{ margin: "0 0 12px 0" }}>
            Entidade: <strong>{entidade}</strong>. Preenchido no padrão do chamado automático
            {offline.length > 0 ? <> com as <strong>{offline.length} câmera(s) offline</strong> de agora</> : null}.
            Revise antes de enviar.
          </p>
          <div className="form-group">
            <label className="form-label" htmlFor="glpi-titulo">Título *</label>
            <input id="glpi-titulo" className="form-input" maxLength={250} value={titulo}
              onChange={(e) => setTitulo(e.target.value)} required />
          </div>
          <div className="form-group">
            <label className="form-label" htmlFor="glpi-descricao">Descrição *</label>
            <textarea id="glpi-descricao" className="form-input" rows={10} maxLength={20000} value={descricao}
              style={{ fontFamily: "inherit" }}
              placeholder="Descreva o problema ou o pedido..." onChange={(e) => setDescricao(e.target.value)} required />
          </div>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(160px, 1fr))", gap: 12 }}>
            <div className="form-group">
              <label className="form-label" htmlFor="glpi-tipo">Tipo</label>
              <select id="glpi-tipo" className="form-input" value={tipo}
                onChange={(e) => setTipo(e.target.value as GlpiTipoChamado)}>
                <option value="INCIDENTE">Incidente</option>
                <option value="REQUISICAO">Requisição</option>
              </select>
            </div>
            <div className="form-group">
              <label className="form-label" htmlFor="glpi-urgencia">Urgência</label>
              <select id="glpi-urgencia" className="form-input" value={urgencia}
                onChange={(e) => setUrgencia(Number(e.target.value))}>
                {URGENCIAS.map((u) => <option key={u.valor} value={u.valor}>{u.rotulo}</option>)}
              </select>
            </div>
            <div className="form-group">
              <label className="form-label" htmlFor="glpi-categoria">Categoria</label>
              <select id="glpi-categoria" className="form-input" value={categoriaId}
                onChange={(e) => setCategoriaId(e.target.value)}>
                <option value="">Sem categoria</option>
                {categorias.map((c) => <option key={c.id} value={c.id}>{c.nome}</option>)}
              </select>
            </div>
          </div>
          <label style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 13, margin: "2px 0 14px" }}>
            <input type="checkbox" checked={atribuir} onChange={(e) => setAtribuir(e.target.checked)} />
            Atribuir a <strong>{atribuirA}</strong> (como o chamado automático)
          </label>

          {/* Imagens anexadas ao chamado */}
          <div style={{ border: "1px solid var(--border)", borderRadius: 8, padding: 12, marginBottom: 12 }}>
            <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap", marginBottom: 10 }}>
              <Images size={16} />
              <strong style={{ fontSize: 13 }}>Imagens do chamado ({anexos.length}/{MAX_IMAGENS})</strong>
              <div style={{ marginLeft: "auto", display: "flex", gap: 8, flexWrap: "wrap" }}>
                <button type="button" className="btn btn-secondary btn-sm" onClick={abrirEscolha}
                  style={{ display: "flex", alignItems: "center", gap: 6 }}>
                  <ImagePlus size={14} /> Imagens de referência
                </button>
                <button type="button" className="btn btn-secondary btn-sm" onClick={() => arquivoInput.current?.click()}
                  disabled={anexos.length >= MAX_IMAGENS} style={{ display: "flex", alignItems: "center", gap: 6 }}>
                  <Upload size={14} /> Enviar do computador/celular
                </button>
                <input ref={arquivoInput} type="file" accept="image/*" multiple style={{ display: "none" }}
                  onChange={(e) => { const f = e.target.files; adicionarArquivos(f).finally(() => { e.target.value = ""; }); }} />
              </div>
            </div>

            {escolher && (
              <div style={{ border: "1px solid var(--border)", borderRadius: 6, padding: 8, marginBottom: 10, background: "var(--surface-50)" }}>
                <input className="form-input" placeholder="Pesquisar máquina, equipamento ou câmera..." value={buscaRef}
                  onChange={(e) => setBuscaRef(e.target.value)} style={{ marginBottom: 6 }} />
                <div style={{ maxHeight: 200, overflowY: "auto" }}>
                  {referencias === null ? (
                    <div className="text-sm text-muted" style={{ padding: 6 }}>Carregando...</div>
                  ) : refsFiltradas.length === 0 ? (
                    <div className="text-sm text-muted" style={{ padding: 6 }}>Nenhuma câmera com imagem de referência.</div>
                  ) : refsFiltradas.map((c) => {
                    const off = offline.find((o) => o.camera_id === c.camera_id);
                    return (
                      <label key={c.camera_id} style={{ display: "flex", alignItems: "center", gap: 8, padding: "4px 6px", fontSize: 13, cursor: "pointer" }}>
                        <input type="checkbox" checked={escolhidas.has(c.camera_id)} onChange={() => alternarReferencia(c)} />
                        <span>{legendaCamera(c)}</span>
                        {off && <span className="badge err" style={{ fontSize: 10 }}>offline {off.offline_ha}</span>}
                      </label>
                    );
                  })}
                </div>
              </div>
            )}

            {anexos.length === 0 ? (
              <div className="text-sm text-muted">
                {offline.length > 0
                  ? "As câmeras offline não têm imagem de referência cadastrada. Escolha outras ou envie fotos."
                  : "Nenhuma imagem. Escolha imagens de referência ou envie fotos."}
              </div>
            ) : (
              <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(150px, 1fr))", gap: 10 }}>
                {anexos.map((a) => {
                  const src = srcDo(a);
                  return (
                    <div key={a.chave} style={{ position: "relative", border: "1px solid var(--border)", borderRadius: 6, overflow: "hidden", background: "var(--surface)" }}>
                      <div style={{ aspectRatio: "16/9", background: "#000", display: "flex", alignItems: "center", justifyContent: "center", cursor: src ? "zoom-in" : "default" }}
                        onClick={() => src && setZoom({ src, titulo: tituloDo(a) })}>
                        {src ? <img src={src} alt={tituloDo(a)} style={{ width: "100%", height: "100%", objectFit: "contain" }} />
                          : <span className="text-xs text-muted">{a.tipo === "ref" && miniaturas[a.camera.camera_id] === "" ? "sem prévia" : "carregando..."}</span>}
                      </div>
                      <div style={{ fontSize: 11, padding: "4px 6px", lineHeight: 1.3, overflowWrap: "anywhere" }} title={tituloDo(a)}>
                        {a.tipo === "ref" ? <>{a.camera.camera}<div className="text-muted">{a.camera.equipamento}</div></> : <>{a.nome}<div className="text-muted">enviada</div></>}
                      </div>
                      <button type="button" aria-label="Remover imagem" title="Remover"
                        onClick={() => setAnexos((l) => l.filter((x) => x.chave !== a.chave))}
                        style={{ position: "absolute", top: 4, right: 4, width: 22, height: 22, borderRadius: "50%", border: "none", background: "rgba(0,0,0,0.65)", color: "#fff", cursor: "pointer", display: "flex", alignItems: "center", justifyContent: "center" }}>
                        <X size={13} />
                      </button>
                    </div>
                  );
                })}
              </div>
            )}
          </div>

          <div style={{ display: "flex", justifyContent: "flex-end", gap: 10, marginTop: 12 }}>
            <button type="button" className="btn btn-secondary" disabled={enviando} onClick={onClose}>Cancelar</button>
            <button type="submit" className="btn btn-primary" disabled={enviando}>
              {enviando ? <><span className="spinner spinner-sm" /> Abrindo...</> : "Abrir chamado"}
            </button>
          </div>
        </form>
      )}

      {zoom && (
        <div onClick={() => setZoom(null)} style={{ position: "fixed", inset: 0, background: "rgba(0,0,0,0.9)", zIndex: 999999, display: "flex", flexDirection: "column", alignItems: "center", justifyContent: "center", padding: 20, cursor: "zoom-out" }}>
          <div style={{ color: "#fff", marginBottom: 12, fontWeight: 600, textAlign: "center" }}>{zoom.titulo}</div>
          <img src={zoom.src} alt={zoom.titulo} style={{ maxWidth: "100%", maxHeight: "85vh", objectFit: "contain", borderRadius: 6 }} />
        </div>
      )}
    </Modal>
  );
}
