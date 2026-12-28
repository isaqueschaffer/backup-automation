import { useMemo, useState } from "react";
import Modal from "../../components/Modal";
import SelecaoTodos from "./SelecaoTodos";
import TelemetriaConfigEditor from "./TelemetriaConfigEditor";
import { OpcoesDashboard, WidgetInstancia } from "./types";
import { CampoWidget, definicaoDe } from "./widgets/registry";
import { useRotulos } from "../../contexts/AuthContext";

interface Props {
  widget: WidgetInstancia;
  opcoes: OpcoesDashboard | null;
  onSalvar: (patch: { titulo: string | null; config: Record<string, unknown>; clientes?: string[] }) => void;
  onClose: () => void;
  visaoGeral?: boolean;
}

// Modal de configuração individual das propriedades e filtros de um componente
export default function WidgetConfigModal({
  widget,
  opcoes,
  onSalvar,
  onClose,
  visaoGeral,
}: Props) {
  const { singularMin, plural } = useRotulos();
  const [clientes, setClientes] = useState<string[]>(() => widget.clientes ?? []);
  const filtraClientes = visaoGeral && widget.tipo !== "visao_numeros" && widget.tipo !== "texto";
  const def = definicaoDe(widget.tipo);
  const rotulo = def?.rotulo || "Componente";

  const [titulo, setTitulo] = useState<string>(widget.titulo ?? "");
  const [config, setConfig] = useState<Record<string, unknown>>(() =>
    structuredClone(widget.config || {})
  );

  const tiposDisponiveis = useMemo(() => {
    if (!opcoes) return [];
    const set = new Set<string>();
    for (const eq of opcoes.equipamentos) {
      if (eq.tipo) set.add(eq.tipo.toUpperCase());
    }
    return Array.from(set).sort();
  }, [opcoes]);

  const handleAplicar = () => {
    const limpo = titulo.trim();
    onSalvar({
      titulo: limpo.length > 0 ? limpo : null,
      config,
      ...(visaoGeral ? { clientes } : {}),
    });
    onClose();
  };

  const alternarItemArray = (chave: string, id: string) => {
    const atual = Array.isArray(config[chave]) ? (config[chave] as string[]) : [];
    const proximo = atual.includes(id)
      ? atual.filter((x) => x !== id)
      : [...atual, id];
    setConfig((c) => ({ ...c, [chave]: proximo }));
  };

  // "Selecionar todos"/"Limpar" de uma lista: mexe só nos itens que ela mostra
  const definirItens = (chave: string, ids: string[], marcar: boolean) => {
    setConfig((c) => {
      const atual = Array.isArray(c[chave]) ? (c[chave] as string[]) : [];
      const fora = atual.filter((x) => !ids.includes(x));
      return { ...c, [chave]: marcar ? [...fora, ...ids] : fora };
    });
  };

  const barraTodos = (chave: string, ids: string[], marcados: string[], compacta?: boolean) => (
    <SelecaoTodos
      total={ids.length}
      marcados={ids.filter((id) => marcados.includes(id)).length}
      onTodos={() => definirItens(chave, ids, true)}
      onLimpar={() => definirItens(chave, ids, false)}
      compacta={compacta}
    />
  );

  const renderCampo = (campo: CampoWidget) => {
    if (campo.tipo === "maquinas") {
      if (!opcoes) {
        return (
          <div style={{ padding: 14, textAlign: "center" }}>
            <span className="spinner" />
          </div>
        );
      }
      const marcadas = Array.isArray(config[campo.chave])
        ? (config[campo.chave] as string[])
        : [];
      return (
        <div>
          {barraTodos(campo.chave, opcoes.maquinas.map((m) => m.id), marcadas)}
          <div
            style={{
              maxHeight: 180,
              overflowY: "auto",
              border: "1px solid var(--border)",
              borderRadius: 6,
              padding: 8,
              background: "var(--surface)",
            }}
          >
            {opcoes.maquinas.length === 0 ? (
              <span style={{ fontSize: 12, color: "var(--text-muted)" }}>
                Nenhuma máquina cadastrada.
              </span>
            ) : (
              opcoes.maquinas.map((m) => (
                <label
                  key={m.id}
                  style={{
                    display: "flex",
                    alignItems: "center",
                    gap: 8,
                    padding: "4px 0",
                    cursor: "pointer",
                    fontSize: 13,
                  }}
                >
                  <input
                    type="checkbox"
                    checked={marcadas.includes(m.id)}
                    onChange={() => alternarItemArray(campo.chave, m.id)}
                  />
                  <span>{m.nome}</span>
                </label>
              ))
            )}
          </div>
          <div style={{ fontSize: 12, color: "var(--text-muted)", marginTop: 4 }}>
            Nenhuma marcada = todas as máquinas{visaoGeral ? "." : ` do ${singularMin}.`}
          </div>
        </div>
      );
    }

    if (campo.tipo === "equipamentos") {
      if (!opcoes) {
        return (
          <div style={{ padding: 14, textAlign: "center" }}>
            <span className="spinner" />
          </div>
        );
      }
      const marcados = Array.isArray(config[campo.chave])
        ? (config[campo.chave] as string[])
        : [];

      const tiposFiltro =
        campo.tipos && campo.tipos.length > 0
          ? new Set(campo.tipos.map((t) => t.toUpperCase()))
          : null;

      const eqsFiltrados = tiposFiltro
        ? opcoes.equipamentos.filter(
            (eq) => eq.tipo && tiposFiltro.has(eq.tipo.toUpperCase())
          )
        : opcoes.equipamentos;

      const gruposMap = new Map<
        string,
        { chave: string; maquina: string; itens: typeof opcoes.equipamentos }
      >();
      for (const eq of eqsFiltrados) {
        const chave = eq.maquina_id || eq.maquina;
        if (!gruposMap.has(chave)) {
          gruposMap.set(chave, { chave, maquina: eq.maquina || "Sem máquina", itens: [] });
        }
        gruposMap.get(chave)!.itens.push(eq);
      }
      const grupos = Array.from(gruposMap.values());

      return (
        <div>
          {barraTodos(campo.chave, eqsFiltrados.map((eq) => eq.id), marcados)}
          <div
            style={{
              maxHeight: 220,
              overflowY: "auto",
              border: "1px solid var(--border)",
              borderRadius: 6,
              padding: 8,
              background: "var(--surface)",
            }}
          >
            {grupos.length === 0 ? (
              <span style={{ fontSize: 12, color: "var(--text-muted)" }}>
                {tiposFiltro
                  ? `Nenhum equipamento deste tipo neste ${singularMin}.`
                  : "Nenhum equipamento cadastrado."}
              </span>
            ) : (
              grupos.map((g) => (
                <div key={g.chave} style={{ marginBottom: 8 }}>
                  <div
                    style={{
                      display: "flex",
                      alignItems: "center",
                      justifyContent: "space-between",
                      gap: 8,
                      fontSize: 12,
                      fontWeight: 600,
                      color: "var(--text-secondary)",
                      marginBottom: 4,
                      paddingBottom: 2,
                      borderBottom: "1px solid var(--border)",
                    }}
                  >
                    <span>{g.maquina}</span>
                    {g.itens.length > 1 && barraTodos(campo.chave, g.itens.map((eq) => eq.id), marcados, true)}
                  </div>
                  {g.itens.map((eq) => (
                    <label
                      key={eq.id}
                      style={{
                        display: "flex",
                        alignItems: "center",
                        gap: 8,
                        padding: "3px 0 3px 8px",
                        cursor: "pointer",
                        fontSize: 13,
                      }}
                    >
                      <input
                        type="checkbox"
                        checked={marcados.includes(eq.id)}
                        onChange={() => alternarItemArray(campo.chave, eq.id)}
                      />
                      <span>
                        {eq.nome}{" "}
                        <span style={{ color: "var(--text-muted)", fontSize: 12 }}>
                          ({eq.tipo})
                        </span>
                      </span>
                    </label>
                  ))}
                </div>
              ))
            )}
          </div>
          <div style={{ fontSize: 12, color: "var(--text-muted)", marginTop: 4 }}>
            Nenhum marcado = todos os equipamentos {tiposFiltro ? "deste tipo." : "com câmeras."}
          </div>
        </div>
      );
    }

    if (campo.tipo === "secoes") {
      if (!opcoes) {
        return (
          <div style={{ padding: 14, textAlign: "center" }}>
            <span className="spinner" />
          </div>
        );
      }
      const secoes = opcoes.secoes ?? [];
      const marcadas = Array.isArray(config[campo.chave]) ? (config[campo.chave] as string[]) : [];
      const porCliente = new Map<string, typeof secoes>();
      for (const s of secoes) {
        const chave = s.cliente ?? `Sem ${singularMin}`;
        porCliente.set(chave, [...(porCliente.get(chave) ?? []), s]);
      }
      return (
        <div>
          {barraTodos(campo.chave, secoes.map((s) => s.id), marcadas)}
          <div
            style={{
              maxHeight: 220,
              overflowY: "auto",
              border: "1px solid var(--border)",
              borderRadius: 6,
              padding: 8,
              background: "var(--surface)",
            }}
          >
            {secoes.length === 0 && (
              <span style={{ fontSize: 12, color: "var(--text-muted)" }}>Nenhuma seção criada.</span>
            )}
            {Array.from(porCliente.entries()).map(([cliente, lista]) => (
              <div key={cliente} style={{ marginBottom: 8 }}>
                {visaoGeral && (
                  <div
                    style={{
                      display: "flex",
                      alignItems: "center",
                      justifyContent: "space-between",
                      gap: 8,
                      fontSize: 12,
                      fontWeight: 600,
                      color: "var(--text-secondary)",
                      marginBottom: 4,
                      paddingBottom: 2,
                      borderBottom: "1px solid var(--border)",
                    }}
                  >
                    <span>{cliente}</span>
                    {lista.length > 1 && barraTodos(campo.chave, lista.map((s) => s.id), marcadas, true)}
                  </div>
                )}
                {lista.map((s) => (
                  <label
                    key={s.id}
                    style={{ display: "flex", alignItems: "center", gap: 8, padding: "3px 0 3px 8px", cursor: "pointer", fontSize: 13 }}
                  >
                    <input
                      type="checkbox"
                      checked={marcadas.includes(s.id)}
                      onChange={() => alternarItemArray(campo.chave, s.id)}
                    />
                    <span>
                      {s.nome} <span style={{ color: "var(--text-muted)", fontSize: 12 }}>({s.total})</span>
                    </span>
                  </label>
                ))}
              </div>
            ))}
          </div>
          <div style={{ fontSize: 12, color: "var(--text-muted)", marginTop: 4 }}>
            Nenhuma marcada = todas as seções, inclusive as que forem criadas depois.
          </div>
        </div>
      );
    }

    if (campo.tipo === "tipos") {
      if (!opcoes) {
        return (
          <div style={{ padding: 14, textAlign: "center" }}>
            <span className="spinner" />
          </div>
        );
      }
      const marcados = Array.isArray(config[campo.chave])
        ? (config[campo.chave] as string[])
        : [];
      return (
        <div>
          {barraTodos(campo.chave, tiposDisponiveis, marcados)}
          <div
            style={{
              maxHeight: 180,
              overflowY: "auto",
              border: "1px solid var(--border)",
              borderRadius: 6,
              padding: 8,
              background: "var(--surface)",
            }}
          >
            {tiposDisponiveis.length === 0 ? (
              <span style={{ fontSize: 12, color: "var(--text-muted)" }}>
                Nenhum tipo disponível.
              </span>
            ) : (
              tiposDisponiveis.map((t) => (
                <label
                  key={t}
                  style={{
                    display: "flex",
                    alignItems: "center",
                    gap: 8,
                    padding: "4px 0",
                    cursor: "pointer",
                    fontSize: 13,
                  }}
                >
                  <input
                    type="checkbox"
                    checked={marcados.includes(t)}
                    onChange={() => alternarItemArray(campo.chave, t)}
                  />
                  <span>{t}</span>
                </label>
              ))
            )}
          </div>
          <div style={{ fontSize: 12, color: "var(--text-muted)", marginTop: 4 }}>
            Nenhum marcado = todos os tipos.
          </div>
        </div>
      );
    }

    if (campo.tipo === "periodo") {
      const valor = (config[campo.chave] as string) || "";
      return (
        <select
          className="form-input"
          value={valor}
          onChange={(e) =>
            setConfig((c) => ({
              ...c,
              [campo.chave]: e.target.value ? e.target.value : null,
            }))
          }
        >
          <option value="">Usar o filtro geral do dashboard</option>
          <option value="24h">Últimas 24 horas</option>
          <option value="7d">Últimos 7 dias</option>
          <option value="30d">Últimos 30 dias</option>
        </select>
      );
    }

    if (campo.tipo === "opcao") {
      const valor = (config[campo.chave] as string) ?? "";
      return (
        <select
          className="form-input"
          value={valor}
          onChange={(e) =>
            setConfig((c) => ({ ...c, [campo.chave]: e.target.value }))
          }
        >
          {campo.opcoes.map((op) => (
            <option key={op.valor} value={op.valor}>
              {op.rotulo}
            </option>
          ))}
        </select>
      );
    }

    if (campo.tipo === "booleano") {
      return (
        <label
          style={{
            display: "flex",
            alignItems: "center",
            gap: 8,
            cursor: "pointer",
            fontSize: 13,
            userSelect: "none",
          }}
        >
          <input
            type="checkbox"
            checked={Boolean(config[campo.chave])}
            onChange={(e) =>
              setConfig((c) => ({ ...c, [campo.chave]: e.target.checked }))
            }
          />
          <span>{campo.rotulo}</span>
        </label>
      );
    }

    if (campo.tipo === "texto") {
      const texto = typeof config[campo.chave] === "string" ? (config[campo.chave] as string) : "";
      return (
        <div>
          <textarea
            className="form-input"
            rows={6}
            maxLength={campo.max}
            value={texto}
            onChange={(e) =>
              setConfig((c) => ({ ...c, [campo.chave]: e.target.value }))
            }
          />
          <div
            style={{
              fontSize: 12,
              color: "var(--text-muted)",
              textAlign: "right",
              marginTop: 4,
            }}
          >
            {texto.length}/{campo.max}
          </div>
        </div>
      );
    }

    if (campo.tipo === "telemetria") {
      return (
        <TelemetriaConfigEditor
          config={config}
          setConfig={setConfig}
          opcoes={opcoes}
        />
      );
    }

    return null;
  };

  const campos = def?.campos || [];

  return (
    <Modal title={`Configurar: ${rotulo}`} onClose={onClose} width={560}>
      <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
        <div>
          <label
            style={{
              display: "block",
              fontSize: 13,
              fontWeight: 500,
              marginBottom: 6,
              color: "var(--text-secondary)",
            }}
          >
            Título (opcional)
          </label>
          <input
            type="text"
            className="form-input"
            maxLength={80}
            value={titulo}
            onChange={(e) => setTitulo(e.target.value)}
            placeholder={rotulo}
          />
        </div>

        {filtraClientes && (
          <div>
            <label
              style={{ display: "block", fontSize: 13, fontWeight: 500, marginBottom: 6, color: "var(--text-secondary)" }}
            >
              {plural} somados
            </label>
            {!opcoes ? (
              <span className="spinner" />
            ) : (
              <>
                <SelecaoTodos
                  total={(opcoes.clientes ?? []).length}
                  marcados={(opcoes.clientes ?? []).filter((c) => clientes.includes(c.id)).length}
                  onTodos={() => setClientes((opcoes.clientes ?? []).map((c) => c.id))}
                  onLimpar={() => setClientes([])}
                />
                <div
                  style={{ maxHeight: 160, overflowY: "auto", border: "1px solid var(--border)", borderRadius: 6, padding: 8, background: "var(--surface)" }}
                >
                  {(opcoes.clientes ?? []).map((c) => (
                    <label key={c.id} style={{ display: "flex", alignItems: "center", gap: 8, padding: "4px 0", cursor: "pointer", fontSize: 13 }}>
                      <input
                        type="checkbox"
                        checked={clientes.includes(c.id)}
                        onChange={() =>
                          setClientes((a) => (a.includes(c.id) ? a.filter((x) => x !== c.id) : [...a, c.id]))
                        }
                      />
                      <span>{c.nome}</span>
                    </label>
                  ))}
                </div>
              </>
            )}
            <div style={{ fontSize: 12, color: "var(--text-muted)", marginTop: 4 }}>Nenhum marcado = todos.</div>
          </div>
        )}

        {campos.map((campo) => (
          <div key={campo.chave}>
            {campo.tipo !== "booleano" && (
              <label
                style={{
                  display: "block",
                  fontSize: 13,
                  fontWeight: 500,
                  marginBottom: 6,
                  color: "var(--text-secondary)",
                }}
              >
                {campo.rotulo}
              </label>
            )}
            {renderCampo(campo)}
          </div>
        ))}

        <div
          style={{
            display: "flex",
            justifyContent: "flex-end",
            gap: 8,
            marginTop: 12,
            paddingTop: 12,
            borderTop: "1px solid var(--border)",
          }}
        >
          <button type="button" className="btn btn-secondary" onClick={onClose}>
            Cancelar
          </button>
          <button type="button" className="btn btn-primary" onClick={handleAplicar}>
            Aplicar
          </button>
        </div>
      </div>
    </Modal>
  );
}
