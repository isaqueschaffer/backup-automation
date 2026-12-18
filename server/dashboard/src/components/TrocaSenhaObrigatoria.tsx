import { useState, type FormEvent } from "react";
import { KeyRound, LogOut } from "lucide-react";
import { trocarSenha } from "../api/contas";
import { useAuth } from "../contexts/AuthContext";
import { apiErrorMessage } from "../utils/errors";

// Primeiro acesso com a senha provisória (ou depois de uma redefinição): antes de qualquer outra tela o usuário cria
// uma senha nova. O servidor recusa as outras rotas até a troca (auth.py). A senha do login fica só na memória
// (AuthContext) para não pedir de novo; com a página recarregada, o campo da senha provisória aparece.
export default function TrocaSenhaObrigatoria() {
  const { me, logout, recarregarMe, senhaDoLogin, esquecerSenhaDoLogin } = useAuth();
  const [atual, setAtual] = useState("");
  const [nova, setNova] = useState("");
  const [confirmar, setConfirmar] = useState("");
  const [erro, setErro] = useState("");
  const [salvando, setSalvando] = useState(false);
  const pedirAtual = !senhaDoLogin;

  const enviar = async (e: FormEvent) => {
    e.preventDefault();
    const senhaAtual = senhaDoLogin || atual;
    if (!senhaAtual) return setErro("Informe a senha provisória que você recebeu.");
    if (nova.length < 10) return setErro("A nova senha precisa ter pelo menos 10 caracteres.");
    if (nova !== confirmar) return setErro("A nova senha e a confirmação não conferem.");
    if (nova === senhaAtual) return setErro("A nova senha precisa ser diferente da provisória.");
    setSalvando(true);
    setErro("");
    try {
      const r = await trocarSenha(senhaAtual, nova);
      try {
        localStorage.setItem("trilan_token", r.access_token);
      } catch {
        // localStorage indisponível
      }
      esquecerSenhaDoLogin();
      await recarregarMe();
    } catch (err) {
      setErro(apiErrorMessage(err, "Não foi possível trocar a senha."));
    } finally {
      setSalvando(false);
    }
  };

  return (
    <div className="login-page">
      <div className="login-card" role="dialog" aria-modal="true" aria-labelledby="troca-senha-titulo">
        <div style={{ display: "flex", alignItems: "center", gap: 10, marginBottom: 8 }}>
          <KeyRound size={22} color="var(--primary)" />
          <h2 id="troca-senha-titulo" style={{ margin: 0, fontSize: 18 }}>Crie a sua senha</h2>
        </div>
        <p className="text-sm text-muted" style={{ marginTop: 0 }}>
          Olá{me?.usuario.nome ? `, ${me.usuario.nome}` : ""}. Você entrou com uma senha provisória. Para continuar,
          crie uma senha nova, só sua (mínimo de 10 caracteres).
        </p>
        {erro && <div className="login-error">{erro}</div>}
        <form onSubmit={enviar}>
          {pedirAtual && (
            <div className="form-group">
              <label className="form-label">Senha provisória</label>
              <input className="form-input" type="password" autoComplete="current-password" value={atual}
                onChange={e => setAtual(e.target.value)} disabled={salvando} autoFocus />
            </div>
          )}
          <div className="form-group">
            <label className="form-label">Nova senha</label>
            <input className="form-input" type="password" autoComplete="new-password" value={nova} minLength={10}
              onChange={e => setNova(e.target.value)} disabled={salvando} autoFocus={!pedirAtual} />
          </div>
          <div className="form-group">
            <label className="form-label">Confirmar nova senha</label>
            <input className="form-input" type="password" autoComplete="new-password" value={confirmar}
              onChange={e => setConfirmar(e.target.value)} disabled={salvando} />
          </div>
          <button type="submit" className="btn btn-primary" style={{ width: "100%", justifyContent: "center" }}
            disabled={salvando}>
            {salvando ? <span className="spinner spinner-sm" /> : "Salvar senha e entrar"}
          </button>
        </form>
        <button type="button" className="btn btn-secondary" style={{ width: "100%", justifyContent: "center", marginTop: 10 }}
          onClick={logout} disabled={salvando}>
          <LogOut size={14} /> Sair
        </button>
      </div>
    </div>
  );
}
