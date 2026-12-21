import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { fetchSettings, updateSettings } from "../api/client";
import { useToast } from "../components/Toast";
import { apiErrorMessage } from "../utils/errors";
import { Save, Mail, Lock, Database, UploadCloud, Network } from "lucide-react";

// Configurações da plataforma (só administrador da plataforma). Desde 26/11/2026 só o que é configuração:
// e-mail de envio, retenção e senha. As versões do agente têm página própria (/versoes-agente).
type Form = {
  smtp_server: string;
  smtp_port: string;
  smtp_email: string;
  smtp_password: string;
  retention_days: string;
  admin_password_hash: string; // nome do campo no contrato da API: recebe a NOVA senha em texto (vira hash lá)
  unm2000_api_usuario: string;
  unm2000_api_senha: string; // só vai quando digitada; o GET nunca devolve
};

const VAZIO: Form = {
  smtp_server: "", smtp_port: "587", smtp_email: "", smtp_password: "",
  retention_days: "30", admin_password_hash: "", unm2000_api_usuario: "Admin", unm2000_api_senha: "",
};

export default function Settings() {
  const [form, setForm] = useState<Form>(VAZIO);
  const [salvo, setSalvo] = useState<Form>(VAZIO);
  const [loading, setLoading] = useState(true);
  const [loadFailed, setLoadFailed] = useState(false);
  const [saving, setSaving] = useState(false);
  const [resend, setResend] = useState<{ ativo: boolean; remetente: string | null }>({ ativo: false, remetente: null });
  const [senhaUnmDefinida, setSenhaUnmDefinida] = useState(false);
  const { toast } = useToast();

  const carregar = () => {
    setLoading(true);
    setLoadFailed(false);
    fetchSettings()
      .then((data: Record<string, string | boolean | null>) => {
        // resend_* só informam (vêm das variáveis do servidor) e ficam fora do formulário
        const { resend_ativo, resend_remetente, unm2000_api_senha_definida, ...campos } = data;
        setSenhaUnmDefinida(unm2000_api_senha_definida === true);
        setResend({ ativo: resend_ativo === true, remetente: typeof resend_remetente === "string" ? resend_remetente : null });
        const lido = { ...VAZIO, ...Object.fromEntries(Object.entries(campos).filter(([, v]) => v !== null)) } as Form;
        setForm(lido);
        setSalvo(lido);
      })
      .catch(() => setLoadFailed(true))
      .finally(() => setLoading(false));
  };

  useEffect(() => { carregar(); }, []);

  const alterado = useMemo(
    () => (Object.keys(form) as (keyof Form)[]).some(k => form[k] !== salvo[k]),
    [form, salvo],
  );

  const mudar = (k: keyof Form) => (e: React.ChangeEvent<HTMLInputElement>) => setForm(f => ({ ...f, [k]: e.target.value }));

  const handleSave = async (e?: React.FormEvent) => {
    e?.preventDefault();
    setSaving(true);
    try {
      // Só o que mudou; senhas em branco = manter as atuais
      const payload: Record<string, string> = {};
      for (const k of Object.keys(form) as (keyof Form)[]) {
        if (form[k] && form[k] !== salvo[k]) payload[k] = form[k];
      }
      await updateSettings(payload);
      if (payload.unm2000_api_senha) setSenhaUnmDefinida(true);
      const limpo = { ...form, smtp_password: "", admin_password_hash: "", unm2000_api_senha: "" };
      setForm(limpo);
      setSalvo(limpo);
      toast("Configurações salvas!", "success");
    } catch (err) {
      // Mostra o motivo (ex.: "A senha deve ter pelo menos 10 caracteres."), não só a falha genérica
      toast(apiErrorMessage(err, "Erro ao salvar."), "error");
    } finally {
      setSaving(false);
    }
  };

  if (loading) return <div className="loading-state"><div className="spinner" /></div>;
  if (loadFailed) {
    return (
      <div className="empty-state">
        <div>Não foi possível carregar as configurações.</div>
        <button className="btn btn-secondary mt-2" onClick={carregar}>Tentar novamente</button>
      </div>
    );
  }

  return (
    <form onSubmit={handleSave}>
      <div className="page-header">
        <div>
          <h1 className="page-title">Configurações</h1>
          <p className="page-subtitle">E-mail de envio dos relatórios, tempo de guarda dos backups, acesso padrão da UNM2000 e senha da plataforma</p>
        </div>
        <div className="flex gap-2" style={{ alignItems: "center" }}>
          {alterado && <span className="text-sm text-muted">Alterações não salvas</span>}
          <button type="submit" className="btn btn-primary" disabled={saving || !alterado}>
            {saving ? <span className="spinner spinner-sm" /> : <><Save size={15} /> Salvar</>}
          </button>
        </div>
      </div>

      <div style={{ display: "grid", gap: 20, maxWidth: 680 }}>
        <section className="card" aria-labelledby="cfg-email">
          <div className="section-title" id="cfg-email"><Mail size={15} />E-mail de envio dos relatórios</div>
          <p className="text-sm text-muted" style={{ marginTop: -4, marginBottom: 14 }}>
            Conta usada para mandar os relatórios de backup e os alertas aos clientes.
          </p>
          {resend.ativo && (
            <p className="text-sm" role="status" style={{ marginTop: -6, marginBottom: 14 }}>
              Os e-mails estão saindo pelo <b>Resend</b>{resend.remetente ? <> (remetente {resend.remetente})</> : null}.
              O SMTP abaixo fica como reserva, usado só se o Resend falhar.
            </p>
          )}
          <div className="flex gap-3" style={{ flexWrap: "wrap" }}>
            <div className="form-group" style={{ flex: "2 1 220px" }}>
              <label className="form-label" htmlFor="cfg-smtp-servidor">Servidor de envio (SMTP)</label>
              <input id="cfg-smtp-servidor" className="form-input" placeholder="smtp.gmail.com" autoComplete="off"
                value={form.smtp_server} onChange={mudar("smtp_server")} />
            </div>
            <div className="form-group" style={{ flex: "1 1 100px" }}>
              <label className="form-label" htmlFor="cfg-smtp-porta">Porta</label>
              <input id="cfg-smtp-porta" className="form-input" placeholder="587" inputMode="numeric"
                value={form.smtp_port} onChange={mudar("smtp_port")} />
            </div>
          </div>
          <div className="form-group">
            <label className="form-label" htmlFor="cfg-smtp-email">E-mail remetente</label>
            <input id="cfg-smtp-email" className="form-input" type="email" placeholder="noreply@empresa.com" autoComplete="off"
              value={form.smtp_email} onChange={mudar("smtp_email")} />
          </div>
          <div className="form-group" style={{ marginBottom: 0 }}>
            <label className="form-label" htmlFor="cfg-smtp-senha">Senha do e-mail (no Gmail, a senha de app)</label>
            <input id="cfg-smtp-senha" className="form-input" type="password" autoComplete="new-password"
              placeholder="Em branco = manter a senha atual"
              value={form.smtp_password} onChange={mudar("smtp_password")} />
          </div>
        </section>

        <section className="card" aria-labelledby="cfg-retencao">
          <div className="section-title" id="cfg-retencao"><Database size={15} />Tempo de guarda dos backups</div>
          <div className="form-group">
            <label className="form-label" htmlFor="cfg-dias">Manter os backups por (dias)</label>
            <input id="cfg-dias" className="form-input" type="number" min={0} max={365}
              value={form.retention_days} onChange={mudar("retention_days")} style={{ maxWidth: 120 }} />
          </div>
          <p className="text-sm text-muted">
            Backups mais antigos que isso são apagados sozinhos do disco do servidor (a cada 6 h). Os 7 mais novos
            de cada máquina e os backups guardados ficam sempre; o mínimo é 7 dias e 0 desliga. A cópia no OneDrive
            não é apagada.
          </p>
        </section>

        <section className="card" aria-labelledby="cfg-unm2000">
          <div className="section-title" id="cfg-unm2000"><Network size={15} />UNM2000: login padrão da API</div>
          <p className="text-sm text-muted" style={{ marginTop: -4, marginBottom: 14 }}>
            Quando o backup acha a cópia da UNM2000 antiga, o agente (1.2.11 ou mais novo) entra na API da UNM2000 com
            este login e pede uma exportação nova. Vale para os equipamentos UNM2000 sem login próprio no cadastro.
            O Telnet das OLTs usa GEPON / GEPON / enable GEPON quando o equipamento não tem os seus.
          </p>
          <div className="flex gap-3" style={{ flexWrap: "wrap" }}>
            <div className="form-group" style={{ flex: "1 1 180px", marginBottom: 0 }}>
              <label className="form-label" htmlFor="cfg-unm-usuario">Usuário</label>
              <input id="cfg-unm-usuario" className="form-input" autoComplete="off"
                value={form.unm2000_api_usuario} onChange={mudar("unm2000_api_usuario")} />
            </div>
            <div className="form-group" style={{ flex: "1 1 180px", marginBottom: 0 }}>
              <label className="form-label" htmlFor="cfg-unm-senha">Senha</label>
              <input id="cfg-unm-senha" className="form-input" type="password" autoComplete="new-password"
                placeholder={senhaUnmDefinida ? "•••••• (em branco = manter)" : "Não definida: sem exportação automática"}
                value={form.unm2000_api_senha} onChange={mudar("unm2000_api_senha")} />
            </div>
          </div>
        </section>

        <section className="card" aria-labelledby="cfg-seguranca">
          <div className="section-title" id="cfg-seguranca"><Lock size={15} />Senha do administrador da plataforma</div>
          <div className="form-group">
            <label className="form-label" htmlFor="cfg-senha-admin">Nova senha</label>
            <input id="cfg-senha-admin" className="form-input" type="password" autoComplete="new-password"
              placeholder="Em branco = manter a senha atual"
              value={form.admin_password_hash} onChange={mudar("admin_password_hash")} />
          </div>
          <p className="text-sm text-muted">Use pelo menos 10 caracteres, misturando letras, números e símbolos.</p>
        </section>

        <section className="card" aria-labelledby="cfg-versoes">
          <div className="section-title" id="cfg-versoes"><UploadCloud size={15} />Versões do agente</div>
          <p className="text-sm text-muted">
            A atualização automática dos agentes fica na página <Link to="/versoes-agente">Versões do agente</Link>.
          </p>
        </section>
      </div>
    </form>
  );
}
