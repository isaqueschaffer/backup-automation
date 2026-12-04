import { useCallback, useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { Server, Users } from "lucide-react";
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
import { DadosDashboard, DashboardLayout } from "../Dashboards/types";
import { DadosVisaoGeralProvider } from "./dados";
import { comArranjoAntigo } from "./arranjo";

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
  const { contaSelecionadaId } = useAuth();
  const { toast } = useToast();
  const navigate = useNavigate();
  const [salva, setSalva] = useState<Salva | null>(null);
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
          <p className="page-subtitle">Status em tempo real. Monte do seu jeito em “Personalizar”.</p>
        </div>
        <div className="flex gap-2">
          <button type="button" className="btn btn-secondary so-computador" onClick={() => navigate("/clientes")}>
            <Users size={15} /> {plural}
          </button>
          <button type="button" className="btn btn-primary so-computador" onClick={() => navigate("/maquinas")}>
            <Server size={15} /> Máquinas
          </button>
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
          <DashboardWorkspace
            visaoGeral
            layout={salva.layout}
            version={salva.version}
            dadosVivos={dados}
            // É a tela do próprio usuário: o somente leitura também monta a dele
            podeEditar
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
    </>
  );
}
