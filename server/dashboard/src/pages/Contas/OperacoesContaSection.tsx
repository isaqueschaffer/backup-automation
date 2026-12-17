import { useEffect, useState } from "react";
import { ShieldCheck } from "lucide-react";
import { fetchGruposOperacao, salvarOperacoesBloqueadas } from "../../api/contas";
import { ContaDetalhe, GrupoOperacao, GrupoOperacaoInfo } from "../../api/types";
import { useToast } from "../../components/Toast";
import { apiErrorMessage } from "../../utils/errors";

// Tela da conta (só super admin): o que o ADMIN da conta pode fazer, por grupo. Desmarcado = bloqueado para todos os
// usuários da conta (o botão some e o servidor recusa). O super admin, ao entrar na conta, continua podendo tudo.
// Ver, consultar, testar conexão e escolher os próprios e-mails são sempre liberados.
export default function OperacoesContaSection({ conta, onSalvo }: {
  conta: ContaDetalhe;
  onSalvo: (c: ContaDetalhe) => void;
}) {
  const { toast } = useToast();
  const [grupos, setGrupos] = useState<GrupoOperacaoInfo[]>([]);
  const salvas = conta.operacoes_bloqueadas ?? [];
  const [bloqueadas, setBloqueadas] = useState<GrupoOperacao[]>(salvas);
  const [salvando, setSalvando] = useState(false);

  useEffect(() => { fetchGruposOperacao().then(setGrupos).catch(() => setGrupos([])); }, []);
  useEffect(() => { setBloqueadas(conta.operacoes_bloqueadas ?? []); }, [conta.operacoes_bloqueadas]);

  const mudou = [...bloqueadas].sort().join() !== [...salvas].sort().join();
  const alternar = (g: GrupoOperacao) =>
    setBloqueadas(atual => atual.includes(g) ? atual.filter(x => x !== g) : [...atual, g]);

  const salvar = async () => {
    setSalvando(true);
    try {
      onSalvo(await salvarOperacoesBloqueadas(conta.id, bloqueadas));
      toast("Operações da conta salvas.", "success");
    } catch (e) {
      toast(apiErrorMessage(e, "Não foi possível salvar as operações da conta."), "error");
    } finally {
      setSalvando(false);
    }
  };

  if (grupos.length === 0) return null;
  return (
    <div className="card">
      <div className="section-title"><ShieldCheck size={15} />O que o administrador da conta pode fazer</div>
      <p className="text-sm text-muted" style={{ marginBottom: 12 }}>
        O que ficar desmarcado é bloqueado para todos os usuários desta conta: o botão some do painel. Ver, consultar,
        testar conexão e escolher os próprios e-mails continuam liberados. Você, como administrador da plataforma,
        continua podendo tudo ao entrar na conta.
      </p>
      <div style={{ display: "grid", gap: 8 }}>
        {grupos.map(g => (
          <label key={g.chave} style={{ display: "flex", gap: 10, alignItems: "flex-start", cursor: "pointer" }}>
            <input type="checkbox" style={{ marginTop: 3 }} checked={!bloqueadas.includes(g.chave)} onChange={() => alternar(g.chave)} />
            <span>
              <span style={{ fontWeight: 600 }}>{g.rotulo}</span>
              <span className="text-xs text-muted" style={{ display: "block" }}>{g.descricao}</span>
            </span>
          </label>
        ))}
      </div>
      <div className="flex gap-3 mt-4" style={{ justifyContent: "flex-end" }}>
        {mudou && (
          <button className="btn btn-secondary" onClick={() => setBloqueadas(salvas)} disabled={salvando}>Desfazer</button>
        )}
        <button className="btn btn-primary" onClick={salvar} disabled={salvando || !mudou}>
          {salvando ? <span className="spinner spinner-sm" /> : null} Salvar
        </button>
      </div>
    </div>
  );
}
