import { useState, useEffect } from "react";
import { NavLink, useNavigate } from "react-router-dom";
import { useAuth, useEditaSecoes, useRotulos, useSuperAdmin } from "../contexts/AuthContext";
import { fetchContas } from "../api/contas";
import type { Conta } from "../api/types";
import logoTrilan from "../assets/logo-trilan.svg";
import {
  LayoutDashboard,
  Users,
  Archive,
  FolderTree,
  Settings,
  UploadCloud,
  LogOut,
  Server,
  UserCircle,
  Building2,
  Bell,
  History,
  PanelLeftClose,
  ShieldCheck,
} from "lucide-react";
import pkg from "../../package.json";

function getPapelLabel(papel: string): string {
  switch (papel) {
    case "SUPER_ADMIN":
      return "Administrador da plataforma";
    case "ADMIN":
      return "Administrador";
    case "VISUALIZADOR":
      return "Visualizador";
    case "LEITURA":
      return "Somente leitura";
    default:
      return papel;
  }
}

interface SidebarProps {
  aberta?: boolean;
  onFechar?: () => void;
  onOcultar?: () => void;
}

export default function Sidebar({ aberta = false, onFechar, onOcultar }: SidebarProps) {
  const { me, logout, contaSelecionadaId, escolherConta } = useAuth();
  const { plural } = useRotulos();
  const isSuperAdmin = useSuperAdmin();
  // Quem não edita as seções ainda as vê pelo botão do Cliente ou do equipamento; o menu fica só para quem edita
  const editaSecoes = useEditaSecoes();
  const navigate = useNavigate();

  const [contas, setContas] = useState<Conta[]>([]);

  useEffect(() => {
    if (!isSuperAdmin) return;
    fetchContas()
      .then(setContas)
      .catch(() => setContas([]));
  }, [isSuperAdmin]);

  const handleLogout = () => {
    logout();
    navigate("/login");
  };

  // "Só a Visão Geral" (cadastro do usuário): o menu fica só com a Visão Geral, a Minha conta e o Sair (e as Seções,
  // para quem pode editá-las)
  const soVisaoGeral = !!me?.so_visao_geral;
  const todosItens = [
    { to: "/", icon: LayoutDashboard, label: "Visão Geral" },
    { to: "/clientes", icon: Users, label: plural },
    { to: "/maquinas", icon: Server, label: "Máquinas" },
    ...(editaSecoes ? [{ to: "/secoes", icon: FolderTree, label: "Seções" }] : []),
    { to: "/backups", icon: Archive, label: "Backups" },
    { to: "/notificacoes", icon: Bell, label: "Notificações" },
    // Quem alterou o quê: perfil somente leitura não vê
    ...(me?.usuario.papel === "LEITURA" || me?.usuario.papel === "VISUALIZADOR" ? [] : [{ to: "/auditoria", icon: History, label: "Auditoria" }]),
  ];
  const navItems = soVisaoGeral ? todosItens.filter((i) => i.to === "/" || i.to === "/secoes") : todosItens;

  const plataformaItems = [
    { to: "/contas", icon: Building2, label: "Contas" },
    { to: "/settings", icon: Settings, label: "Configurações" },
    { to: "/versoes-agente", icon: UploadCloud, label: "Versões do agente" },
  ];

  return (
    <aside id="menu-lateral" className={`sidebar${aberta ? " aberta" : ""}`}>
      <div className="sidebar-logo">
        <div className="sidebar-logo-mark">
          <div className="sidebar-logo-icon" aria-hidden="true">
            <img src={logoTrilan} alt="" />
          </div>
          <div className="sidebar-logo-text">
            <span className="sidebar-logo-title">Trilan</span>
            <span className="sidebar-logo-sub">Integrations</span>
          </div>
        </div>
        <button type="button" className="menu-ocultar" onClick={onOcultar} title="Ocultar o menu" aria-label="Ocultar o menu">
          <PanelLeftClose size={16} />
        </button>
      </div>

      {isSuperAdmin && (
        <div style={{ padding: "12px 12px 0" }}>
          <select
            className="form-input"
            style={{ width: "100%" }}
            aria-label="Conta"
            title="Conta em visualização"
            value={contaSelecionadaId ?? me?.conta?.id ?? ""}
            onChange={(e) => {
              const escolhida = contas.find((c) => c.id === e.target.value);
              escolherConta(!escolhida || escolhida.plataforma ? null : escolhida.id);
            }}
          >
            {contas.map((c) => (
              <option key={c.id} value={c.id}>
                {c.nome}
                {c.bloqueada ? " (bloqueada)" : ""}
              </option>
            ))}
          </select>
        </div>
      )}

      <nav className="sidebar-nav">
        <div className="sidebar-section-label">Menu</div>
        {navItems.map(({ to, icon: Icon, label }) => (
          <NavLink
            key={to}
            to={to}
            end={to === "/"}
            onClick={onFechar}
            className={({ isActive }) => `nav-link ${isActive ? "active" : ""}`}
          >
            <Icon size={16} style={{ flexShrink: 0 }} />
            {label}
          </NavLink>
        ))}

        {isSuperAdmin && (
          <>
            <div className="sidebar-section-label">Plataforma</div>
            {plataformaItems.map(({ to, icon: Icon, label }) => (
              <NavLink
                key={to}
                to={to}
                end={to === "/"}
                onClick={onFechar}
                className={({ isActive }) => `nav-link ${isActive ? "active" : ""}`}
              >
                <Icon size={16} style={{ flexShrink: 0 }} />
                {label}
              </NavLink>
            ))}
          </>
        )}
      </nav>

      <nav className="sidebar-nav sidebar-nav-geral" aria-label="Geral">
        <div className="sidebar-section-label">Geral</div>
        <NavLink to="/minha-conta" onClick={onFechar} className={({ isActive }) => `nav-link ${isActive ? "active" : ""}`}>
          <UserCircle size={16} style={{ flexShrink: 0 }} />
          Minha conta
        </NavLink>
        <button className="sidebar-logout" onClick={handleLogout}>
          <LogOut size={16} style={{ flexShrink: 0 }} />
          Sair
        </button>
      </nav>

      <div className="sidebar-footer">
        <div className="sidebar-cartao">
          <div className="sidebar-cartao-icone" aria-hidden="true">
            <ShieldCheck size={16} />
          </div>
          <div className="sidebar-cartao-titulo">{me?.conta?.nome ?? "Trilan Integrations"}</div>
          <div className="sidebar-cartao-texto">{me ? getPapelLabel(me.usuario.papel) : "Painel de backups"}</div>
          <div className="sidebar-cartao-versao">Versão {pkg.version}</div>
        </div>
      </div>
    </aside>
  );
}
