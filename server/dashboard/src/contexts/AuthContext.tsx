import {
  createContext,
  useContext,
  useState,
  useCallback,
  useEffect,
  type ReactNode,
} from "react";
import { login as apiLogin, renovarSessao, CONTA_KEY, NOTIF_POPUP_KEY } from "../api/client";
import { fetchMe } from "../api/contas";
import type { GrupoOperacao, Me } from "../api/types";

export interface AuthCtx {
  isAuthenticated: boolean;
  me: Me | null; // null enquanto carrega ou sem login
  login: (email: string | null, password: string) => Promise<void>;
  logout: () => void;
  recarregarMe: () => Promise<void>;
  // Senha digitada no login, só na memória: a troca obrigatória da senha provisória não pede de novo
  senhaDoLogin: string | null;
  esquecerSenhaDoLogin: () => void;
  contaSelecionadaId: string | null; // só super admin
  escolherConta: (contaId: string | null) => void;
}

const AuthContext = createContext<AuthCtx>({} as AuthCtx);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [isAuthenticated, setIsAuthenticated] = useState<boolean>(() => {
    try {
      return !!localStorage.getItem("trilan_token");
    } catch {
      return false;
    }
  });

  const [me, setMe] = useState<Me | null>(null);
  const [senhaDoLogin, setSenhaDoLogin] = useState<string | null>(null);
  const esquecerSenhaDoLogin = useCallback(() => setSenhaDoLogin(null), []);

  const [contaSelecionadaId, setContaSelecionadaId] = useState<string | null>(() => {
    try {
      return localStorage.getItem(CONTA_KEY);
    } catch {
      return null;
    }
  });

  const recarregarMe = useCallback(async () => {
    try {
      const data = await fetchMe();
      setMe(data);
    } catch {
      // O interceptor de 401 já leva ao login; se falhar por outro motivo, mantém estado atual
    }
  }, []);

  const login = useCallback(
    async (email: string | null, password: string) => {
      const data = await apiLogin(email, password);
      setSenhaDoLogin(data.trocar_senha ? password : null);
      try {
        localStorage.setItem("trilan_token", data.access_token);
        sessionStorage.removeItem(NOTIF_POPUP_KEY); // login novo: o pop-up de notificações deve aparecer de novo
      } catch {
        // localStorage/sessionStorage indisponível
      }
      setIsAuthenticated(true);
      await recarregarMe();
    },
    [recarregarMe]
  );

  const logout = useCallback(() => {
    try {
      localStorage.removeItem("trilan_token");
      localStorage.removeItem(CONTA_KEY);
    } catch {
      // localStorage indisponível
    }
    setMe(null);
    setSenhaDoLogin(null);
    setContaSelecionadaId(null);
    setIsAuthenticated(false);
  }, []);

  const escolherConta = useCallback((contaId: string | null) => {
    try {
      if (contaId) {
        localStorage.setItem(CONTA_KEY, contaId);
      } else {
        localStorage.removeItem(CONTA_KEY);
      }
    } catch {
      // localStorage indisponível
    }
    setContaSelecionadaId(contaId);
    window.location.assign("/");
  }, []);

  useEffect(() => {
    if (!isAuthenticated) {
      setMe(null);
      return;
    }

    void recarregarMe();

    const handleFocus = () => {
      void recarregarMe();
    };

    // A cada 10 min e no evento focus da janela, recarrega os dados do me
    const intervalId = window.setInterval(() => {
      void recarregarMe();
    }, 10 * 60 * 1000);

    window.addEventListener("focus", handleFocus);

    return () => {
      window.clearInterval(intervalId);
      window.removeEventListener("focus", handleFocus);
    };
  }, [isAuthenticated, recarregarMe]);

  // Renovação da sessão: com o painel aberto (tela de monitoramento) o token é trocado a cada 30 min e nunca vence.
  // A verificação roda a cada minuto (e ao voltar à aba) para pegar também o computador que acordou do descanso.
  useEffect(() => {
    if (!isAuthenticated) return;
    let ultima = 0; // 0 = renova logo ao abrir (o token salvo pode estar perto de vencer)
    let parar = false; // login só com senha: o servidor não renova
    let emAndamento = false;
    const renovar = () => {
      if (parar || emAndamento || Date.now() - ultima < 30 * 60 * 1000) return;
      emAndamento = true;
      renovarSessao()
        .then((d) => {
          ultima = Date.now();
          try {
            localStorage.setItem("trilan_token", d.access_token);
          } catch {
            // localStorage indisponível
          }
        })
        .catch((err) => {
          if (err?.response?.status === 400) parar = true;
          // rede fora: tenta de novo no próximo minuto; 401 o interceptor já leva ao login
        })
        .finally(() => {
          emAndamento = false;
        });
    };
    renovar();
    const t = window.setInterval(renovar, 60 * 1000);
    const aoVoltar = () => {
      if (!document.hidden) renovar();
    };
    document.addEventListener("visibilitychange", aoVoltar);
    return () => {
      window.clearInterval(t);
      document.removeEventListener("visibilitychange", aoVoltar);
    };
  }, [isAuthenticated]);

  return (
    <AuthContext.Provider
      value={{
        isAuthenticated,
        me,
        login,
        logout,
        recarregarMe,
        senhaDoLogin,
        esquecerSenhaDoLogin,
        contaSelecionadaId,
        escolherConta,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export const useAuth = () => useContext(AuthContext);

// Rótulo do agrupamento: "Cliente/Clientes" (integrador) ou "Setor/Setores" (cliente final)
export function useRotulos() {
  const { me } = useAuth();
  const singular = me?.rotulos.grupo_singular ?? "Cliente";
  const plural = me?.rotulos.grupo_plural ?? "Clientes";
  return { singular, plural, singularMin: singular.toLowerCase(), pluralMin: plural.toLowerCase() };
}

// Sem grupo: o usuário é somente leitura (papel ou conta vencida). Com grupo: também quando o super admin bloqueou
// esse grupo de operação para a conta (o botão some; o servidor responde 403). O super admin nunca é bloqueado.
export const useSomenteLeitura = (grupo?: GrupoOperacao) => {
  const me = useAuth().me;
  return !!me?.somente_leitura || (!!grupo && !!me?.operacoes_bloqueadas?.includes(grupo));
};

// O grupo de operação está liberado para a conta (independe do papel; o VISUALIZADOR usa no "Renomear")
export const useOperacaoLiberada = (grupo: GrupoOperacao) => !useAuth().me?.operacoes_bloqueadas?.includes(grupo);

// Criar, alterar e apagar seções: além do ADMIN com o grupo liberado, o VISUALIZADOR com "Pode editar as seções" no
// cadastro. Servidor antigo sem `pode_editar_secoes`: vale a regra dos outros grupos.
export const useEditaSecoes = () => {
  const somenteLeitura = useSomenteLeitura("secoes");
  return useAuth().me?.pode_editar_secoes ?? !somenteLeitura;
};

// Testes do painel (captura ao vivo sem salvar, "Testar conexão", atualizar ONUs): ADMIN e VISUALIZADOR.
// Servidor antigo sem `pode_testar`: vale o contrário do somente leitura.
export const usePodeTestar = () => {
  const me = useAuth().me;
  return me ? (me.pode_testar ?? !me.somente_leitura) : false;
};

export const useSuperAdmin = () => useAuth().me?.usuario.papel === "SUPER_ADMIN";
