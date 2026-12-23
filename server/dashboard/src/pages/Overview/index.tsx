import { useCallback, useEffect, useRef, useState, type ComponentProps } from "react";
import { useNavigate } from "react-router-dom";
import { Server, ShieldCheck, UserCheck, Users } from "lucide-react";
import {
  fetchVisaoGeral,
  fetchVisaoGeralData,
  fetchVisaoGeralOptions,
  fetchVisaoGeralPreview,
  restoreVisaoGeral,
  saveVisaoGeral,
} from "../../api/dashboards";
import { useToast } from "../../components/Toast";
import { useAuth, useRotulos } from "../../contexts/AuthContext";
import { apiErrorMessage } from "../../utils/errors";
import DashboardWorkspace from "../Dashboards/DashboardWorkspace";
import AplicarPadraoModal from "./AplicarPadraoModal";
import BotaoRelatorio from "./BotaoRelatorio";
import { DadosDashboard, DashboardLayout } from "../Dashboards/types";
import { DadosVisaoGeralProvider, useMaquinasVisaoGeral } from "./dados";
import { comArranjoAntigo } from "./arranjo";
import { abasDosClientes, arranjarMaquinas } from "./ordenacao";

type PropsGrade = Omit<ComponentProps<typeof DashboardWorkspace>, "exibir">;

// A grade com a ordem automática dos boxes (fica dentro do provedor para ter o status das máquinas)
function GradeVisaoGeral(props: PropsGrade) {
  const { machines, semBackup } = useMaquinasVisaoGeral();
  // "Mostrar todas" vale só até sair da tela: o que fica salvo é a escolha feita em Personalizar
  const [mostrarTodas, setMostrarTodas] = useState(false);

  // Aba aberta quando a Visão Geral está em abas por Cliente (null = todos); também só nesta sessão
  const [aba, setAba] = useState<string | null>(null);
  const { singularMin, plural } = useRotulos();

  const exibir = useCallback(
    (layout: DashboardLayout) => {
      const emAbas = layout.arranjo?.agrupar === "abas_cliente" && machines.length > 0;
      const abas = emAbas ? abasDosClientes(layout, machines, semBackup, `Sem ${singularMin}`) : [];
      // A aba escolhida pode ter sumido (Cliente sem máquina na tela): volta para "Todos"
      const abaValida = aba !== null && abas.some((a) => a.id === aba) ? aba : null;
      const { layout: arrumado, ocultasOk } = arranjarMaquinas(layout, machines, semBackup, mostrarTodas, abaValida);
      const barraAbas = emAbas ? (
        <div className="abas-clientes" role="tablist" aria-label={plural}>
          <button
            type="button"
            role="tab"
            aria-selected={abaValida === null}
            className={`aba-cliente${abaValida === null ? " ativa" : ""}`}
            onClick={() => setAba(null)}
          >
            Todos <span className="aba-total">{abas.reduce((s, a) => s + a.total, 0)}</span>
          </button>
          {abas.map((a) => (
            <button
              key={a.id}
              type="button"
              role="tab"
              aria-selected={abaValida === a.id}
              className={`aba-cliente${abaValida === a.id ? " ativa" : ""}`}
              onClick={() => setAba(a.id)}
              title={a.problemas ? `${a.problemas} com problema` : "Todas OK"}
            >
              {a.problemas > 0 && <span className="dot err" />}
              {a.nome} <span className="aba-total">{a.total}</span>
            </button>
          ))}
        </div>
      ) : null;
      const soProblemas = !!layout.arranjo?.so_problemas;
      if (!soProblemas || machines.length === 0) return { layout: arrumado, aviso: barraAbas };
      const avisoFiltro = (
        <div className="aviso-arranjo">
          <ShieldCheck size={15} style={{ flexShrink: 0 }} />
          <span>
            {mostrarTodas
              ? "Mostrando todas as máquinas."
              : ocultasOk === 0
                ? "Mostrando só as máquinas com problema."
                : `Mostrando só as máquinas com problema · ${ocultasOk} ${ocultasOk === 1 ? "máquina OK oculta" : "máquinas OK ocultas"}.`}
          </span>
          {(mostrarTodas || ocultasOk > 0) && (
            <button type="button" className="link-botao" onClick={() => setMostrarTodas((v) => !v)}>
              {mostrarTodas ? "Só as com problema" : "Mostrar todas"}
            </button>
          )}
        </div>
      );
      return {
        layout: arrumado,
        aviso: (
          <>
            {barraAbas}
            {avisoFiltro}
          </>
        ),
      };
    },
    [machines, semBackup, mostrarTodas, aba, singularMin, plural]
  );

  return <DashboardWorkspace {...props} exibir={exibir} />;
}

interface Salva {
  layout: DashboardLayout;
  version: number;
}

const preparar = (r: Salva & { salvo: boolean }): Salva => ({
  layout: r.salvo ? r.layout : comArranjoAntigo(r.layout),
  version: r.version,
});

// Visão Geral: a mesma grade do Dashboard por Cliente, montada por cada usuário
export default function Overview() {
  const { plural } = useRotulos();
  const { contaSelecionadaId, me } = useAuth();
  // Cadastro do usuário (Visualizador / Somente leitura): "Personalizar" pode estar desligado, e o "Só a Visão Geral"
  // tira os atalhos para Clientes e Máquinas
  const podePersonalizar = me?.pode_personalizar ?? true;
  const soVisaoGeral = !!me?.so_visao_geral;
  const { toast } = useToast();
  const navigate = useNavigate();
  const [salva, setSalva] = useState<Salva | null>(null);
  const [editaPadraoDaConta, setEditaPadraoDaConta] = useState(false);
  const [aplicarAberto, setAplicarAberto] = useState(false);
  const [dados, setDados] = useState<DadosDashboard | null>(null);
  const [erro, setErro] = useState(false);

  const carregarDados = useCallback(() => {
    fetchVisaoGeralData()
      .then(setDados)
      .catch(() => {
        // Falha silenciosa: tenta de novo no próximo ciclo
      });
  }, []);

  const carregar = useCallback(() => {
    setErro(false);
    fetchVisaoGeral()
      .then((r) => {
        setSalva(preparar(r));
        setEditaPadraoDaConta(!!r.editando_padrao_da_conta);
        carregarDados();
      })
      .catch((e) => {
        setErro(true);
        toast(apiErrorMessage(e, "Erro ao carregar a Visão Geral."), "error");
      });
  }, [carregarDados, toast]);

  const editando = useRef(false);
  const aoMudarModo = useCallback((v: boolean) => {
    editando.current = v;
  }, []);

  useEffect(() => {
    let vivo = true;
    setSalva(null);
    setDados(null);
    carregar();
    // A cada 30 s: dados dos componentes e, fora da edição, o próprio layout (máquina nova ganha o box sozinha e o
    // que for salvo em outro computador aparece aqui)
    const intervalo = setInterval(() => {
      carregarDados();
      if (editando.current) return;
      fetchVisaoGeral()
        .then((r) => {
          if (!vivo || editando.current) return;
          const nova = preparar(r);
          setSalva((antes) => (antes && JSON.stringify(antes) === JSON.stringify(nova) ? antes : nova));
        })
        .catch(() => {});
    }, 30000);
    return () => {
      vivo = false;
      clearInterval(intervalo);
    };
  }, [carregar, carregarDados, contaSelecionadaId]);

  return (
    <>
      <div className="page-header">
        <div>
          <h1 className="page-title">Visão Geral</h1>
          <p className="page-subtitle">
            {editaPadraoDaConta
              ? "Visão Geral padrão desta conta: o que você salvar em “Personalizar” é o que os usuários dela veem até montarem a deles."
              : podePersonalizar
                ? "Status em tempo real. Monte do seu jeito em “Personalizar”."
                : "Status em tempo real."}
          </p>
        </div>
        <div className="flex gap-2">
          {editaPadraoDaConta && (
            <button type="button" className="btn btn-secondary so-computador" onClick={() => setAplicarAberto(true)}
              title="Escolha os usuários desta conta que passam a ver esta Visão Geral (quem montou a dele perde a dele)">
              <UserCheck size={15} /> Aplicar aos usuários
            </button>
          )}
          <BotaoRelatorio />
          {!soVisaoGeral && (
            <>
              <button type="button" className="btn btn-secondary so-computador" onClick={() => navigate("/clientes")}>
                <Users size={15} /> {plural}
              </button>
              <button type="button" className="btn btn-primary so-computador" onClick={() => navigate("/maquinas")}>
                <Server size={15} /> Máquinas
              </button>
            </>
          )}
        </div>
      </div>

      {erro ? (
        <div className="empty-state">
          <div>Não foi possível carregar a Visão Geral.</div>
          <button type="button" className="btn btn-secondary mt-2" onClick={carregar}>
            Tentar novamente
          </button>
        </div>
      ) : !salva ? (
        <div style={{ display: "flex", justifyContent: "center", padding: 60 }}>
          <span className="spinner" />
        </div>
      ) : (
        <DadosVisaoGeralProvider key={contaSelecionadaId ?? ""}>
          <GradeVisaoGeral
            visaoGeral
            layout={salva.layout}
            version={salva.version}
            dadosVivos={dados}
            // É a tela do próprio usuário: o somente leitura também monta a dele, se o cadastro deixar
            podeEditar={podePersonalizar}
            carregarOpcoes={fetchVisaoGeralOptions}
            previa={fetchVisaoGeralPreview}
            salvar={saveVisaoGeral}
            restaurar={restoreVisaoGeral}
            onSalvo={(r) => {
              setSalva({ layout: r.layout, version: r.version });
              carregarDados();
            }}
            onConflito={carregar}
            onModo={aoMudarModo}
          />
        </DadosVisaoGeralProvider>
      )}
      {aplicarAberto && <AplicarPadraoModal onClose={() => setAplicarAberto(false)} />}
    </>
  );
}
