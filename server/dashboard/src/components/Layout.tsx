import { useEffect, useRef, useState, type ReactNode } from "react";
import { observarTabelasCartoes } from "../utils/tabelaCartoes";
import { useLocation } from "react-router-dom";
import { Menu } from "lucide-react";
import logoTrilan from "../assets/logo-trilan.svg";
import Sidebar from "./Sidebar";
import Topbar from "./Topbar";
import AvisoConta from "./AvisoConta";
import NotificacoesPopup from "./NotificacoesPopup";
import SemConexao from "./SemConexao";
import { JanelaEquipamentoProvider } from "./JanelaEquipamento";

const CHAVE_MENU = "trilan.menu.oculto";

export default function Layout({ children }: { children: ReactNode }) {
  // No celular a barra lateral vira gaveta; no desktop o estado é ignorado (CSS).
  const [menuAberto, setMenuAberto] = useState(false);
  const { pathname } = useLocation();
  // No computador o menu pode ser ocultado para o conteúdo usar a tela inteira (lembrado no navegador)
  const [menuOculto, setMenuOculto] = useState(() => {
    try {
      return localStorage.getItem(CHAVE_MENU) === "1";
    } catch {
      return false;
    }
  });
  const ocultar = (v: boolean) => {
    setMenuOculto(v);
    try {
      localStorage.setItem(CHAVE_MENU, v ? "1" : "0");
    } catch {
      // sem armazenamento: vale só nesta aba
    }
  };

  useEffect(() => {
    setMenuAberto(false);
  }, [pathname]);

  useEffect(() => {
    if (!menuAberto) return;
    const fn = (e: KeyboardEvent) => {
      if (e.key === "Escape") setMenuAberto(false);
    };
    document.addEventListener("keydown", fn);
    return () => document.removeEventListener("keydown", fn);
  }, [menuAberto]);

  const mainRef = useRef<HTMLElement>(null);
  useEffect(() => (mainRef.current ? observarTabelasCartoes(mainRef.current) : undefined), []);

  return (
    <div className={`app-layout${menuOculto ? " menu-oculto" : ""}`}>
      {menuOculto && (
        <button type="button" className="menu-mostrar" onClick={() => ocultar(false)} title="Mostrar o menu" aria-label="Mostrar o menu">
          <Menu size={18} />
        </button>
      )}
      <header className="mobile-topbar">
        <button
          type="button"
          className="mobile-menu-btn"
          aria-label={menuAberto ? "Fechar menu" : "Abrir menu"}
          aria-expanded={menuAberto}
          aria-controls="menu-lateral"
          onClick={() => setMenuAberto((v) => !v)}
        >
          <Menu size={22} />
        </button>
        <span className="mobile-topbar-title">
          <img src={logoTrilan} alt="" className="mobile-topbar-logo" /> TRILAN INTEGRATIONS
        </span>
      </header>
      <div
        className={`sidebar-backdrop${menuAberto ? " visivel" : ""}`}
        onClick={() => setMenuAberto(false)}
        aria-hidden="true"
      />
      <Sidebar aberta={menuAberto} onFechar={() => setMenuAberto(false)} onOcultar={() => ocultar(true)} />
      <main className="main-content" ref={mainRef}>
        <JanelaEquipamentoProvider>
          <Topbar />
          <AvisoConta />
          <NotificacoesPopup />
          {children}
          <SemConexao />
        </JanelaEquipamentoProvider>
      </main>
    </div>
  );
}
