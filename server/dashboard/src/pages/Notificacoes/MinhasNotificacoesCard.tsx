import { useEffect, useState } from "react";
import { Mail } from "lucide-react";
import { fetchMinhasNotificacoes, MinhasNotificacoes, salvarMinhasNotificacoes } from "../../api/client";
import { TipoNotificacao } from "../../api/types";
import { useToast } from "../../components/Toast";
import { apiErrorMessage } from "../../utils/errors";
import NotificacoesUsuarioCampo from "../Contas/NotificacoesUsuarioCampo";

// "Meus e-mails": o próprio usuário (ADMIN ou VISUALIZADOR) escolhe se recebe as notificações por e-mail e quais
// tipos (só os dos equipamentos cadastrados na conta: `disponiveis`; null = todos). Não muda nada para os outros
// usuários da conta.
export default function MinhasNotificacoesCard({ disponiveis = null }: { disponiveis?: TipoNotificacao[] | null }) {
  const { toast } = useToast();
  const [salvo, setSalvo] = useState<MinhasNotificacoes | null>(null);
  const [ativo, setAtivo] = useState(false);
  const [tipos, setTipos] = useState<string[] | null>(null);
  const [salvando, setSalvando] = useState(false);

  useEffect(() => {
    fetchMinhasNotificacoes()
      .then(p => { setSalvo(p); setAtivo(p.notif_email); setTipos(p.notif_tipos); })
      .catch(() => setSalvo(null));
  }, []);

  if (!salvo) return null;
  const mudou = ativo !== salvo.notif_email || JSON.stringify(ativo ? tipos : null) !== JSON.stringify(salvo.notif_email ? salvo.notif_tipos : null);

  const salvar = async () => {
    if (ativo && tipos !== null && tipos.length === 0) {
      toast("Marque pelo menos um tipo de notificação, ou escolha \"Todos os tipos\".", "error");
      return;
    }
    setSalvando(true);
    try {
      const novo = await salvarMinhasNotificacoes({ notif_email: ativo, notif_tipos: ativo ? tipos : null });
      setSalvo(novo); setAtivo(novo.notif_email); setTipos(novo.notif_tipos);
      toast("Preferências de e-mail salvas.", "success");
    } catch (e) {
      toast(apiErrorMessage(e, "Não foi possível salvar as preferências de e-mail."), "error");
    } finally {
      setSalvando(false);
    }
  };

  return (
    <div className="card">
      <div className="section-title"><Mail size={15} />O que eu recebo por e-mail</div>
      <p className="text-sm text-muted" style={{ marginBottom: 10 }}>
        Os avisos chegam juntos, em um e-mail por dia, às 7h, com o relatório das últimas 24 horas em PDF (das máquinas
        que você vê); o e-mail sai todo dia, mesmo sem avisos. Esta escolha vale só para você.
      </p>
      <NotificacoesUsuarioCampo ativo={ativo} onAtivo={setAtivo} tipos={tipos} onTipos={setTipos} disponiveis={disponiveis}
        rotuloAtivo="Receber as notificações no meu e-mail" />
      <div className="flex gap-3" style={{ justifyContent: "flex-end" }}>
        <button className="btn btn-primary" onClick={salvar} disabled={salvando || !mudou}>
          {salvando ? <span className="spinner spinner-sm" /> : null} Salvar
        </button>
      </div>
    </div>
  );
}
