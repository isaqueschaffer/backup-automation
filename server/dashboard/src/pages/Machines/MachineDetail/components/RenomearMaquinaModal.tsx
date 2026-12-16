import { useState } from "react";
import Modal from "../../../../components/Modal";
import { useToast } from "../../../../components/Toast";
import { renomearMachine } from "../../../../api/client";
import { Machine } from "../../../../api/types";
import { apiErrorMessage } from "../../../../utils/errors";

// Renomear a máquina (só o nome): o que o VISUALIZADOR pode alterar. O nome vale para todos e aparece nos e-mails.
export default function RenomearMaquinaModal({ machine, onClose, onSalvo }: {
  machine: Machine;
  onClose: () => void;
  onSalvo: (m: Machine) => void;
}) {
  const { toast } = useToast();
  const [nome, setNome] = useState(machine.name);
  const [salvando, setSalvando] = useState(false);
  const limpo = nome.trim();

  const salvar = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!limpo || limpo === machine.name) { onClose(); return; }
    setSalvando(true);
    try {
      onSalvo(await renomearMachine(machine.id, limpo));
      toast("Nome da máquina alterado.", "success");
      onClose();
    } catch (err) {
      toast(apiErrorMessage(err, "Não foi possível renomear a máquina."), "error");
    } finally {
      setSalvando(false);
    }
  };

  return (
    <Modal title="Renomear máquina" onClose={onClose} width={460}>
      <form onSubmit={salvar}>
        <div className="form-group">
          <label className="form-label" htmlFor="renomear-maquina">Nome da máquina</label>
          <input id="renomear-maquina" className="form-input" value={nome} maxLength={255} autoFocus
            onChange={e => setNome(e.target.value)} />
          <div className="text-xs text-muted" style={{ marginTop: 4 }}>
            O nome muda para todos os usuários e aparece nos relatórios e e-mails.
          </div>
        </div>
        <div className="flex gap-3 mt-4" style={{ justifyContent: "flex-end" }}>
          <button type="button" className="btn btn-secondary" onClick={onClose}>Cancelar</button>
          <button type="submit" className="btn btn-primary" disabled={salvando || !limpo}>
            {salvando ? <span className="spinner spinner-sm" /> : null} Salvar
          </button>
        </div>
      </form>
    </Modal>
  );
}
