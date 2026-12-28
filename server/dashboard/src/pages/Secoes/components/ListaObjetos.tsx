import { useState } from "react";
import { ChevronDown, ChevronRight } from "lucide-react";
import type { EquipamentoDasSecoes, ObjetoDaSecao } from "../../../api/secoes";
import { Linha } from "../../Dashboards/widgets/statusComum";

interface Props {
  equipamentos: EquipamentoDasSecoes[];
  /** Objetos já filtrados pela busca */
  objetos: ObjetoDaSecao[];
  marcados: Set<string>;
  /** Sem ela a lista só mostra (e só o que está na seção) */
  onMarcar?: (chaves: string[], marcar: boolean) => void;
  /** Abre todos os equipamentos (busca em andamento) */
  abrirTodos: boolean;
}

// Objetos para escolher (ONUs, câmeras, antenas...), agrupados por equipamento. Os grupos começam fechados, menos os
// que já têm objeto na seção: um Cliente pode ter milhares de ONUs e câmeras.
export default function ListaObjetos({ equipamentos, objetos, marcados, onMarcar, abrirTodos }: Props) {
  const [abertos, setAbertos] = useState<Record<string, boolean>>({});

  const porEquipamento = new Map<string, ObjetoDaSecao[]>();
  for (const o of objetos) {
    if (!onMarcar && !marcados.has(o.chave)) continue;
    const lista = porEquipamento.get(o.equipamento_id);
    if (lista) lista.push(o);
    else porEquipamento.set(o.equipamento_id, [o]);
  }
  const visiveis = equipamentos.filter((e) => porEquipamento.has(e.id));

  if (visiveis.length === 0) {
    return <div className="text-xs text-muted">{abrirTodos ? "Nada encontrado." : "Nenhum objeto nesta seção."}</div>;
  }

  return (
    <>
      {visiveis.map((e) => {
        const lista = porEquipamento.get(e.id) ?? [];
        const chaves = lista.map((o) => o.chave);
        const nMarcados = chaves.filter((c) => marcados.has(c)).length;
        const aberto = abrirTodos || (abertos[e.id] ?? (visiveis.length === 1 || nMarcados > 0));
        const grupos = Array.from(new Set(lista.map((o) => o.grupo)));
        return (
          <div key={e.id} style={{ marginBottom: 8 }}>
            <div style={{ display: "flex", alignItems: "center", gap: 8, borderBottom: "1px solid var(--border)", paddingBottom: 4 }}>
              <button
                type="button"
                className="link-botao"
                aria-expanded={aberto}
                disabled={abrirTodos}
                onClick={() => setAbertos((a) => ({ ...a, [e.id]: !aberto }))}
                style={{ flex: 1, minWidth: 0, display: "flex", alignItems: "center", gap: 6, fontSize: 13, opacity: 1, color: "var(--text-primary)" }}
              >
                {aberto ? <ChevronDown size={14} style={{ flexShrink: 0 }} /> : <ChevronRight size={14} style={{ flexShrink: 0 }} />}
                <span style={{ minWidth: 0, overflowWrap: "anywhere" }}>
                  {e.nome} <span className="text-xs text-muted" style={{ fontWeight: 400 }}>· {e.maquina}</span>
                </span>
              </button>
              <span className="text-xs text-muted" style={{ whiteSpace: "nowrap" }}>
                {onMarcar ? `${nMarcados} de ${lista.length}` : lista.length}
              </span>
              {onMarcar && (
                <button type="button" className="link-botao" style={{ fontSize: 11, color: "var(--accent-light)", whiteSpace: "nowrap" }}
                  onClick={() => onMarcar(chaves, nMarcados < chaves.length)}>
                  {nMarcados < chaves.length ? "marcar" : "desmarcar"}
                </button>
              )}
            </div>
            {aberto && grupos.map((g) => (
              <div key={g} style={{ paddingLeft: 6, marginTop: 4 }}>
                {grupos.length > 1 && <div className="text-xs text-muted" style={{ fontWeight: 600 }}>{g}</div>}
                {lista.filter((o) => o.grupo === g).map((o) => (
                  <label key={o.chave} style={{ display: "flex", alignItems: "center", gap: 8, cursor: onMarcar ? "pointer" : "default" }}>
                    {onMarcar && (
                      <input type="checkbox" checked={marcados.has(o.chave)}
                        onChange={(ev) => onMarcar([o.chave], ev.target.checked)} />
                    )}
                    <span style={{ flex: 1, minWidth: 0 }}>
                      <Linha nivel={o.nivel} nome={o.nome} detalhe={o.detalhe} direita={o.estado} />
                    </span>
                  </label>
                ))}
              </div>
            ))}
          </div>
        );
      })}
    </>
  );
}
