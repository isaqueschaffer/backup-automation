// Visualizador / Somente leitura: o que o usuário vê no painel (desde 22/12/2026) e, só para o Visualizador, se pode
// editar as seções (28/12/2026). O administrador sempre vê tudo.
export default function TelasUsuarioCampo({
  papel, soVisaoGeral, onSoVisaoGeral, podePersonalizar, onPodePersonalizar, podeEditarSecoes, onPodeEditarSecoes, secoesLiberadas,
}: {
  papel: "VISUALIZADOR" | "LEITURA";
  soVisaoGeral: boolean;
  onSoVisaoGeral: (v: boolean) => void;
  podePersonalizar: boolean;
  onPodePersonalizar: (v: boolean) => void;
  podeEditarSecoes: boolean;
  onPodeEditarSecoes: (v: boolean) => void;
  // false = o grupo "Seções" está bloqueado para a conta (a permissão do usuário fica sem efeito)
  secoesLiberadas: boolean;
}) {
  return (
    <div className="form-group">
      <label className="form-label">Telas do painel</label>
      <label style={{ display: "flex", alignItems: "flex-start", gap: 8, cursor: "pointer", marginBottom: 6 }}>
        <input type="checkbox" checked={soVisaoGeral} onChange={(e) => onSoVisaoGeral(e.target.checked)} style={{ marginTop: 3 }} />
        <span className="text-sm">
          Só a Visão Geral
          <span className="text-xs text-muted" style={{ display: "block" }}>
            O menu mostra só Visão Geral, Minha conta e Sair. Um equipamento clicado na Visão Geral abre a janela dele
            ali mesmo, sem ir à página da máquina.
          </span>
        </span>
      </label>
      <label style={{ display: "flex", alignItems: "flex-start", gap: 8, cursor: "pointer", marginBottom: 6 }}>
        <input type="checkbox" checked={podePersonalizar} onChange={(e) => onPodePersonalizar(e.target.checked)} style={{ marginTop: 3 }} />
        <span className="text-sm">
          Pode personalizar a Visão Geral
          <span className="text-xs text-muted" style={{ display: "block" }}>
            Desmarcado, o botão “Personalizar” some e o usuário vê a Visão Geral como está.
          </span>
        </span>
      </label>
      {papel === "VISUALIZADOR" && (
        <label style={{ display: "flex", alignItems: "flex-start", gap: 8, cursor: "pointer" }}>
          <input type="checkbox" checked={podeEditarSecoes} onChange={(e) => onPodeEditarSecoes(e.target.checked)} style={{ marginTop: 3 }} />
          <span className="text-sm">
            Pode editar as seções
            <span className="text-xs text-muted" style={{ display: "block" }}>
              Mostra a tela Seções no menu (mesmo com “Só a Visão Geral”), para criar, alterar e apagar as seções das
              máquinas que o usuário vê. As máquinas e os equipamentos ele continua sem alterar.
            </span>
            {!secoesLiberadas && (
              <span className="text-xs" style={{ display: "block", marginTop: 2, color: "var(--warn)" }}>
                As seções não estão liberadas para esta conta: a permissão só passa a valer quando a Trilan liberar.
              </span>
            )}
          </span>
        </label>
      )}
    </div>
  );
}
