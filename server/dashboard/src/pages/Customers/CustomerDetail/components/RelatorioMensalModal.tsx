import { useEffect, useState } from "react";
import { Download } from "lucide-react";
import { baixarRelatorioMensal, fetchMesesRelatorioMensal, MesRelatorio } from "../../../../api/client";
import Modal from "../../../../components/Modal";
import { useToast } from "../../../../components/Toast";
import { useRotulos } from "../../../../contexts/AuthContext";
import { extractBlobError, saveBlob } from "../../../../utils/download";

// Relatório mensal do Cliente/Setor: escolhe um dos meses com histórico (padrão: o último mês fechado) e baixa o
// PDF, gerado na hora pelo servidor (disponibilidade, ocorrências e equipamentos de cada máquina).
export default function RelatorioMensalModal({ customerId, customerName, onClose }: {
  customerId: string;
  customerName: string;
  onClose: () => void;
}) {
  const { toast } = useToast();
  const { singularMin } = useRotulos();
  const [meses, setMeses] = useState<MesRelatorio[] | null>(null);
  const [falhou, setFalhou] = useState(false);
  const [mes, setMes] = useState("");
  const [gerando, setGerando] = useState(false);

  useEffect(() => {
    let cancelado = false;
    fetchMesesRelatorioMensal(customerId)
      .then(lista => {
        if (cancelado) return;
        setMeses(lista);
        setMes((lista.find(m => !m.parcial) ?? lista[0])?.mes ?? "");
      })
      .catch(() => { if (!cancelado) setFalhou(true); });
    return () => { cancelado = true; };
  }, [customerId]);

  const baixar = async () => {
    if (!mes) return;
    setGerando(true);
    try {
      const { blob, nome } = await baixarRelatorioMensal(customerId, mes);
      saveBlob(blob, nome, "application/pdf");
      onClose();
    } catch (e) {
      toast(await extractBlobError(e), "error");
    } finally {
      setGerando(false);
    }
  };

  const escolhido = meses?.find(m => m.mes === mes);
  return (
    <Modal title={`Relatório mensal: ${customerName}`} onClose={() => { if (!gerando) onClose(); }}>
      <p className="text-sm text-muted" style={{ marginTop: 0, marginBottom: 16 }}>
        PDF com o histórico do mês de cada máquina do {singularMin}: disponibilidade do agente, ocorrências
        (câmeras, ONUs, alarmes...) e o resumo de cada equipamento e do servidor.
      </p>
      {falhou ? (
        <div className="empty-state" style={{ padding: 24 }}>Não foi possível carregar os meses.</div>
      ) : meses === null ? (
        <div className="loading-state"><div className="spinner" /></div>
      ) : meses.length === 0 ? (
        <div className="empty-state" style={{ padding: 24 }}>Ainda não há histórico gravado.</div>
      ) : (
        <div className="form-group">
          <label className="form-label">Mês</label>
          <select className="form-input" value={mes} onChange={e => setMes(e.target.value)} disabled={gerando}>
            {meses.map(m => (
              <option key={m.mes} value={m.mes}>
                {m.rotulo.charAt(0).toUpperCase() + m.rotulo.slice(1)}{m.parcial ? " (até hoje)" : ""}
              </option>
            ))}
          </select>
          {escolhido?.parcial && (
            <div className="text-xs text-muted" style={{ marginTop: 4 }}>
              Mês em andamento: o relatório vai do dia 1 até agora.
            </div>
          )}
        </div>
      )}
      <div className="flex gap-3 mt-4" style={{ justifyContent: "flex-end" }}>
        <button type="button" className="btn btn-secondary" onClick={onClose} disabled={gerando}>Cancelar</button>
        <button type="button" className="btn btn-primary" onClick={baixar} disabled={gerando || !mes}>
          {gerando ? <span className="spinner spinner-sm" /> : <Download size={15} />} Baixar PDF
        </button>
      </div>
    </Modal>
  );
}
