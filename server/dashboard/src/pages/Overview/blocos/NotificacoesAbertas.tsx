import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { Bell } from "lucide-react";
import { fetchNotificacoes } from "../../../api/client";
import { Notificacao, TipoNotificacao } from "../../../api/types";
import { fmtDate } from "../../../utils/date";
import { linkNotificacao } from "../../../utils/notificacoes";
import { useEdicaoWidget } from "../../Dashboards/edicaoWidget";
import { WidgetInstancia } from "../../Dashboards/types";
import { useMaquinasVisaoGeral } from "../dados";
import { maquinasDoRecorte } from "./recorte";
import { useAbrirDestino } from "../../../components/JanelaEquipamento";

// Notificações ainda não resolvidas, as mais recentes primeiro (as mesmas da aba Notificações)
const LIMITE = 8;
const GRAVES: TipoNotificacao[] = [
  "AGENTE_OFFLINE",
  "BACKUP_FALHOU",
  "CAMERA_OFFLINE",
  "ONU_OFFLINE",
  "ANTENA_OFFLINE",
  "ALARME",
  "DISCO_SERVIDOR",
];

export default function NotificacoesAbertas({ widget }: { widget: WidgetInstancia }) {
  const { machines } = useMaquinasVisaoGeral();
  const { editando } = useEdicaoWidget();
  const navigate = useNavigate();
  // "Só a Visão Geral": a notificação de equipamento abre a janela dele aqui, e o "Ver todas" some
  const { soVisaoGeral, abrir, podeAbrir } = useAbrirDestino();
  const [lista, setLista] = useState<Notificacao[] | null>(null);
  const [erro, setErro] = useState(false);

  useEffect(() => {
    let vivo = true;
    const carregar = () =>
      fetchNotificacoes(true)
        .then((n) => {
          if (!vivo) return;
          setLista(n);
          setErro(false);
        })
        .catch(() => {
          if (vivo) setErro(true);
        });
    carregar();
    const intervalo = setInterval(carregar, 30000);
    return () => {
      vivo = false;
      clearInterval(intervalo);
    };
  }, []);

  // Com Clientes escolhidos no componente, só as notificações das máquinas deles
  const doRecorte = widget.clientes?.length ? new Set(maquinasDoRecorte(machines, widget).map((m) => m.id)) : null;
  const filtradas = (lista ?? []).filter((n) => !doRecorte || (n.machine_id != null && doRecorte.has(n.machine_id)));
  const mostradas = filtradas.slice(0, LIMITE);

  return (
    <div className="card">
      {!editando && (
        <div className="section-title" style={{ marginBottom: 10, justifyContent: "space-between" }}>
          <span style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
            <Bell size={15} /> {widget.titulo || "Notificações abertas"}
            {lista && ` (${filtradas.length})`}
          </span>
          {filtradas.length > LIMITE && !soVisaoGeral && (
            <button type="button" className="link-botao text-xs" onClick={() => navigate("/notificacoes")}>
              Ver todas
            </button>
          )}
        </div>
      )}
      {lista === null ? (
        erro ? (
          <div className="text-xs text-muted">Não foi possível carregar as notificações.</div>
        ) : (
          <span className="spinner spinner-sm" />
        )
      ) : mostradas.length === 0 ? (
        <div className="text-xs text-muted">Nenhuma notificação aberta.</div>
      ) : (
        <div className="notif-lista">
          {mostradas.map((n) => {
            const tom = GRAVES.includes(n.tipo) ? "err" : "warn";
            const conteudo = (
              <div style={{ minWidth: 0, flex: 1 }}>
                <div style={{ fontWeight: 600, fontSize: 13 }}>{n.titulo}</div>
                <div className="text-xs text-muted">{n.mensagem}</div>
              </div>
            );
            const quando = (
              <span className="text-xs text-muted" style={{ whiteSpace: "nowrap" }}>
                {fmtDate(n.criado_em, { short: true })}
              </span>
            );
            const link = linkNotificacao(n);
            const destino = link && podeAbrir(link) ? link : null;
            return destino ? (
              <button
                key={n.id}
                type="button"
                className={`notif-item ${tom}`}
                title="Ir para o equipamento"
                onClick={() => abrir(destino)}
              >
                {conteudo}
                {quando}
              </button>
            ) : (
              <div key={n.id} className={`notif-item ${tom}`}>
                {conteudo}
                {quando}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
