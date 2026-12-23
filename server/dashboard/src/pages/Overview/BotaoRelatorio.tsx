import { lazy, Suspense, useState } from "react";
import { FileBarChart } from "lucide-react";
import { fetchCustomers } from "../../api/client";
import { Customer } from "../../api/types";
import { useToast } from "../../components/Toast";
import { useOperacaoLiberada } from "../../contexts/AuthContext";
import { apiErrorMessage } from "../../utils/errors";

// A janela fica no pacote da tela de Clientes: só baixa quando alguém pede o relatório
const RelatorioPeriodoModal = lazy(() => import("../Customers/components/RelatorioPeriodoModal"));

// Botão "Relatório" da Visão Geral (desde 23/12/2026; antes ficava na aba Clientes/Setores): relatório de período em
// PDF dos Clientes/Setores e máquinas que a pessoa escolher. Some quando o super admin bloqueia "Relatórios" na conta.
export default function BotaoRelatorio() {
  const liberado = useOperacaoLiberada("relatorios");
  const { toast } = useToast();
  const [clientes, setClientes] = useState<Customer[] | null>(null);
  const [carregando, setCarregando] = useState(false);

  if (!liberado) return null;

  const abrir = async () => {
    setCarregando(true);
    try {
      setClientes(await fetchCustomers());
    } catch (err) {
      toast(apiErrorMessage(err, "Não foi possível carregar a lista para o relatório."), "error");
    } finally {
      setCarregando(false);
    }
  };

  return (
    <>
      <button type="button" className="btn btn-secondary" onClick={abrir} disabled={carregando}
        title="Relatório em PDF com o histórico dos clientes e máquinas que você escolher, no período escolhido">
        {carregando ? <span className="spinner spinner-sm" /> : <FileBarChart size={15} />} Relatório
      </button>
      {clientes && (
        <Suspense fallback={null}>
          <RelatorioPeriodoModal customers={clientes} onClose={() => setClientes(null)} />
        </Suspense>
      )}
    </>
  );
}
