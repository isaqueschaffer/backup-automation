// Visualizador / Somente leitura: o que o usuário vê no painel (desde 22/12/2026). O administrador sempre vê tudo.
export default function TelasUsuarioCampo({ soVisaoGeral, onSoVisaoGeral, podePersonalizar, onPodePersonalizar }: {
  soVisaoGeral: boolean;
  onSoVisaoGeral: (v: boolean) => void;
  podePersonalizar: boolean;
  onPodePersonalizar: (v: boolean) => void;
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
      <label style={{ display: "flex", alignItems: "flex-start", gap: 8, cursor: "pointer" }}>
        <input type="checkbox" checked={podePersonalizar} onChange={(e) => onPodePersonalizar(e.target.checked)} style={{ marginTop: 3 }} />
        <span className="text-sm">
          Pode personalizar a Visão Geral
          <span className="text-xs text-muted" style={{ display: "block" }}>
            Desmarcado, o botão “Personalizar” some e o usuário vê a Visão Geral como está.
          </span>
        </span>
      </label>
    </div>
  );
}
