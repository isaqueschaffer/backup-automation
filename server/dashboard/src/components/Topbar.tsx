import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { Bell, Moon, Search, Server, Sun, Users } from "lucide-react";
import { useAuth, useRotulos } from "../contexts/AuthContext";
import { fetchCustomers, fetchMachines } from "../api/client";
import type { Customer, Machine } from "../api/types";
import { casaBusca } from "../utils/busca";
import { useTema } from "../utils/tema";

// Barra superior: busca rápida (máquinas e Clientes), atalho para notificações e o usuário logado.
// Atalho Ctrl+K (ou ⌘K) foca a busca de qualquer tela.

function iniciais(nome: string): string {
  const partes = nome.trim().split(/\s+/).filter(Boolean);
  const letras = (partes[0]?.[0] ?? "") + (partes.length > 1 ? partes[partes.length - 1][0] : "");
  return letras.toUpperCase() || "?";
}

type Resultado = { tipo: "maquina" | "cliente"; id: string; nome: string };

export default function Topbar() {
  const { me } = useAuth();
  const { singular } = useRotulos();
  const navigate = useNavigate();
  const { tema, alternar } = useTema();
  const campo = useRef<HTMLInputElement>(null);
  const [texto, setTexto] = useState("");
  const [aberta, setAberta] = useState(false);
  const [indice, setIndice] = useState(0);
  const [dados, setDados] = useState<{ maquinas: Machine[]; clientes: Customer[] } | null>(null);

  // Carrega a lista só na primeira vez que a busca é usada
  const carregar = () => {
    if (dados) return;
    Promise.all([fetchMachines().catch(() => []), fetchCustomers().catch(() => [])]).then(([maquinas, clientes]) =>
      setDados({ maquinas, clientes })
    );
  };

  useEffect(() => {
    const fn = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        campo.current?.focus();
      }
    };
    document.addEventListener("keydown", fn);
    return () => document.removeEventListener("keydown", fn);
  }, []);

  const resultados = useMemo<Resultado[]>(() => {
    const q = texto.trim();
    if (!q || !dados) return [];
    const maquinas = dados.maquinas
      .filter((m) => casaBusca(q, [m.name]))
      .slice(0, 6)
      .map((m) => ({ tipo: "maquina" as const, id: m.id, nome: m.name }));
    const clientes = dados.clientes
      .filter((c) => casaBusca(q, [c.name]))
      .slice(0, 4)
      .map((c) => ({ tipo: "cliente" as const, id: c.id, nome: c.name }));
    return [...clientes, ...maquinas];
  }, [texto, dados]);

  const abrir = (r: Resultado) => {
    navigate(r.tipo === "maquina" ? `/maquinas/${r.id}` : `/clientes/${r.id}`);
    setTexto("");
    setAberta(false);
    campo.current?.blur();
  };

  const nome = me?.usuario.nome ?? "";
  const subtitulo = me?.usuario.email ?? me?.conta?.nome ?? "";

  // "Só a Visão Geral": sem a busca de máquinas/clientes e sem o atalho das Notificações (telas que ele não abre)
  const soVisaoGeral = !!me?.so_visao_geral;

  return (
    <header className="topbar">
      {soVisaoGeral ? <div className="topbar-busca" aria-hidden="true" style={{ visibility: "hidden" }} /> : (
      <div className="topbar-busca">
        <Search size={17} className="topbar-busca-lupa" aria-hidden="true" />
        <input
          ref={campo}
          type="search"
          placeholder="Buscar máquina ou cliente"
          aria-label="Buscar máquina ou cliente"
          value={texto}
          onFocus={() => {
            carregar();
            setAberta(true);
          }}
          onBlur={() => window.setTimeout(() => setAberta(false), 150)}
          onChange={(e) => {
            setTexto(e.target.value);
            setIndice(0);
            setAberta(true);
          }}
          onKeyDown={(e) => {
            if (e.key === "ArrowDown") {
              e.preventDefault();
              setIndice((i) => Math.min(i + 1, resultados.length - 1));
            } else if (e.key === "ArrowUp") {
              e.preventDefault();
              setIndice((i) => Math.max(i - 1, 0));
            } else if (e.key === "Enter" && resultados[indice]) {
              abrir(resultados[indice]);
            } else if (e.key === "Escape") {
              setTexto("");
              campo.current?.blur();
            }
          }}
        />
        <kbd className="topbar-atalho">Ctrl K</kbd>
        {aberta && texto.trim() && (
          <div className="topbar-resultados" role="listbox">
            {!dados && <div className="topbar-resultado-vazio">Carregando…</div>}
            {dados && resultados.length === 0 && <div className="topbar-resultado-vazio">Nada encontrado.</div>}
            {resultados.map((r, i) => (
              <button
                key={`${r.tipo}-${r.id}`}
                type="button"
                role="option"
                aria-selected={i === indice}
                className={`topbar-resultado${i === indice ? " ativo" : ""}`}
                onMouseDown={(e) => e.preventDefault()}
                onClick={() => abrir(r)}
              >
                <span className="topbar-resultado-icone">{r.tipo === "maquina" ? <Server size={14} /> : <Users size={14} />}</span>
                <span className="texto-cortado">{r.nome}</span>
                <span className="topbar-resultado-tipo">{r.tipo === "maquina" ? "Máquina" : singular}</span>
              </button>
            ))}
          </div>
        )}
      </div>
      )}

      <div className="topbar-acoes">
        <button
          type="button"
          className="topbar-icone topbar-tema"
          onClick={alternar}
          title={tema === "escuro" ? "Usar tema claro" : "Usar tema escuro"}
          aria-label={tema === "escuro" ? "Usar tema claro" : "Usar tema escuro"}
        >
          {tema === "escuro" ? <Sun size={18} /> : <Moon size={18} />}
        </button>
        {!soVisaoGeral && (
          <button type="button" className="topbar-icone" title="Notificações" aria-label="Notificações" onClick={() => navigate("/notificacoes")}>
            <Bell size={18} />
          </button>
        )}
        {me && (
          <button type="button" className="topbar-usuario" onClick={() => navigate("/minha-conta")} title="Minha conta">
            <span className="topbar-avatar" aria-hidden="true">
              {iniciais(nome)}
            </span>
            <span className="topbar-usuario-texto">
              <span className="topbar-usuario-nome">{nome}</span>
              {subtitulo && <span className="topbar-usuario-email">{subtitulo}</span>}
            </span>
          </button>
        )}
      </div>
    </header>
  );
}
