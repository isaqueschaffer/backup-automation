import { useEffect, useMemo, useState, FormEvent } from "react";
import { excluirConta, fetchContas } from "../../api/contas";
import { Conta, ContaDetalhe } from "../../api/types";
import Modal from "../../components/Modal";
import { useToast } from "../../components/Toast";
import { apiErrorMessage } from "../../utils/errors";

interface Props {
  conta: ContaDetalhe;
  onClose: () => void;
  onExcluida: () => void;
}

/** Exclusão da conta pelo super admin. Com Clientes ou máquinas, pede a conta que vai recebê-los antes de excluir. */
export default function ExcluirContaModal({ conta, onClose, onExcluida }: Props) {
  const { toast } = useToast();
  const temDados = conta.total_clientes > 0 || conta.total_maquinas > 0;
  const rotuloClientes = conta.tipo === "CLIENTE_FINAL" ? "Setor(es)" : "Cliente(s)";

  const [contas, setContas] = useState<Conta[]>([]);
  const [carregando, setCarregando] = useState(temDados);
  const [destinoId, setDestinoId] = useState("");
  const [nomeDigitado, setNomeDigitado] = useState("");
  const [excluindo, setExcluindo] = useState(false);

  useEffect(() => {
    if (!temDados) return;
    fetchContas()
      .then((lista) => setContas(lista.filter((c) => c.id !== conta.id)))
      .catch((err) => toast(apiErrorMessage(err, "Erro ao carregar as contas."), "error"))
      .finally(() => setCarregando(false));
  }, [temDados, conta.id, toast]);

  const nomeConfere = nomeDigitado.trim().toLowerCase() === conta.nome.trim().toLowerCase();
  const destino = useMemo(() => contas.find((c) => c.id === destinoId), [contas, destinoId]);
  const podeExcluir = nomeConfere && (!temDados || !!destino) && !excluindo;

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    if (!podeExcluir) return;
    setExcluindo(true);
    try {
      const r = await excluirConta(conta.id, temDados ? destinoId : null);
      toast(
        temDados
          ? `Conta excluída. ${r.clientes_movidos} ${rotuloClientes} e ${r.maquinas_movidas} máquina(s) foram para "${destino?.nome}".`
          : "Conta excluída.",
        "success"
      );
      onExcluida();
    } catch (err) {
      toast(apiErrorMessage(err, "Erro ao excluir a conta."), "error");
      setExcluindo(false);
    }
  };

  return (
    <Modal title="Excluir conta" onClose={() => { if (!excluindo) onClose(); }} width={520}>
      <form onSubmit={handleSubmit}>
        <p className="text-sm" style={{ marginTop: 0, color: "var(--text-primary)", lineHeight: 1.45 }}>
          A conta <strong>{conta.nome}</strong> e os seus {conta.total_usuarios} usuário(s) serão excluídos de vez,
          junto com o histórico de validade e as configurações de notificação. Não dá para desfazer.
        </p>

        {temDados && (
          <div className="form-group">
            <label className="form-label" htmlFor="excluir-conta-destino">
              Mover {conta.total_clientes} {rotuloClientes} e {conta.total_maquinas} máquina(s) para *
            </label>
            {carregando ? (
              <div className="spinner spinner-sm" />
            ) : (
              <select
                id="excluir-conta-destino"
                className="form-input"
                value={destinoId}
                onChange={(e) => setDestinoId(e.target.value)}
                required
              >
                <option value="">Escolha a conta que vai recebê-los</option>
                {contas.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.nome}{c.plataforma ? " (plataforma)" : ""}
                  </option>
                ))}
              </select>
            )}
            <div className="text-xs text-muted" style={{ marginTop: 4, lineHeight: 1.35 }}>
              Equipamentos, câmeras, backups e alertas em aberto vão junto com as máquinas. Os usuários não são
              movidos: cadastre-os na outra conta, se precisarem do acesso.
            </div>
          </div>
        )}

        <div className="form-group">
          <label className="form-label" htmlFor="excluir-conta-nome">
            Para confirmar, digite o nome da conta: <strong>{conta.nome}</strong>
          </label>
          <input
            id="excluir-conta-nome"
            className="form-input"
            type="text"
            autoComplete="off"
            value={nomeDigitado}
            onChange={(e) => setNomeDigitado(e.target.value)}
          />
        </div>

        <div className="flex gap-3 mt-4" style={{ justifyContent: "flex-end" }}>
          <button type="button" className="btn btn-secondary" onClick={onClose} disabled={excluindo}>
            Cancelar
          </button>
          <button type="submit" className="btn btn-danger" disabled={!podeExcluir}>
            {excluindo ? <span className="spinner spinner-sm" /> : "Excluir conta"}
          </button>
        </div>
      </form>
    </Modal>
  );
}
