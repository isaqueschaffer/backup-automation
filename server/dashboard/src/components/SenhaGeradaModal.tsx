import { useState } from "react";
import { Check, Copy, KeyRound } from "lucide-react";
import Modal from "./Modal";

// Mostra UMA vez a senha provisória que o servidor gerou (cadastro, "Redefinir senha" ou troca de e-mail), com o
// botão de copiar e se ela também saiu por e-mail. O usuário troca a senha no primeiro login.
export default function SenhaGeradaModal({ nome, email, senha, emailEnviado, onClose }: {
  nome: string;
  email: string;
  senha: string;
  emailEnviado: boolean | null | undefined;
  onClose: () => void;
}) {
  const [copiado, setCopiado] = useState(false);
  const copiar = async () => {
    try {
      await navigator.clipboard.writeText(senha);
      setCopiado(true);
      window.setTimeout(() => setCopiado(false), 2000);
    } catch {
      // sem acesso à área de transferência: a senha continua visível para copiar à mão
    }
  };

  return (
    <Modal title="Senha provisória" onClose={onClose}>
      <p className="text-sm" style={{ marginTop: 0 }}>
        Senha gerada para <strong>{nome}</strong> ({email}). Ela aparece só agora: no primeiro acesso o painel pede que
        o usuário crie uma senha nova.
      </p>
      <div style={{
        display: "flex", alignItems: "center", gap: 10, padding: "12px 14px", margin: "12px 0",
        border: "1px solid var(--border)", borderRadius: 8, background: "var(--surface-50)",
      }}>
        <KeyRound size={18} color="var(--primary)" style={{ flexShrink: 0 }} />
        <code style={{ fontSize: 18, fontWeight: 700, letterSpacing: 1, flex: 1, userSelect: "all" }}>{senha}</code>
        <button type="button" className="btn btn-secondary btn-sm" onClick={copiar}>
          {copiado ? <Check size={14} /> : <Copy size={14} />} {copiado ? "Copiada" : "Copiar"}
        </button>
      </div>
      {emailEnviado ? (
        <div className="text-sm" style={{ color: "var(--ok)" }}>A senha também foi enviada para {email}.</div>
      ) : (
        <div className="text-sm" style={{ color: "var(--warn)" }}>
          O e-mail com a senha não saiu (envio de e-mail não configurado ou com falha). Passe a senha ao usuário
          por um canal seguro.
        </div>
      )}
      <div className="flex gap-3 mt-4" style={{ justifyContent: "flex-end" }}>
        <button type="button" className="btn btn-primary" onClick={onClose}>Fechar</button>
      </div>
    </Modal>
  );
}
