import type { ReactNode } from "react";
import Modal from "../../components/Modal";
import { IdModelo, MODELOS, Modelo } from "./modelos";

// Janela "Modelos" da edição da Visão Geral: uma miniatura esquemática de cada modelo pronto.
// Clicar aplica no rascunho (dá para desfazer com Ctrl+Z ou descartar antes de salvar).

const COR = {
  fundo: "var(--bg-elevated)",
  bloco: "var(--border)",
  destaque: "var(--accent)",
  erro: "var(--err)",
  aviso: "var(--warn)",
  ok: "var(--ok)",
};

const R = ({ x, y, w, h, cor = COR.bloco, r = 3 }: { x: number; y: number; w: number; h: number; cor?: string; r?: number }) => (
  <rect x={x} y={y} width={w} height={h} rx={r} style={{ fill: cor }} />
);

// Box normal: cabeçalho + três anéis
const BoxNormal = ({ x, y, cor }: { x: number; y: number; cor: string }) => (
  <g>
    <R x={x} y={y} w={52} h={58} cor={COR.bloco} />
    <R x={x + 5} y={y + 5} w={26} h={5} cor={cor} r={2} />
    {[0, 1, 2].map((i) => (
      <circle key={i} cx={x + 11 + i * 15} cy={y + 30} r={5.5} style={{ fill: "none", stroke: cor, strokeWidth: 2 }} />
    ))}
    <R x={x + 5} y={y + 47} w={40} h={3} cor={COR.fundo} r={1} />
  </g>
);

// Box compacto: nome + três barrinhas
const BoxCompacto = ({ x, y, cor }: { x: number; y: number; cor: string }) => (
  <g>
    <R x={x} y={y} w={34} h={28} />
    <R x={x} y={y} w={2} h={28} cor={cor} r={1} />
    <R x={x + 5} y={y + 4} w={18} h={4} cor={cor} r={1} />
    {[0, 1, 2].map((i) => (
      <R key={i} x={x + 5} y={y + 12 + i * 5} w={8 + ((i * 7) % 18)} h={2.5} cor={COR.ok} r={1} />
    ))}
  </g>
);

// Linha: ponto, nome, situação, barrinhas lado a lado
const Linha = ({ y, cor }: { y: number; cor: string }) => (
  <g>
    <R x={8} y={y} w={224} h={13} />
    <circle cx={15} cy={y + 6.5} r={2.5} style={{ fill: cor }} />
    <R x={21} y={y + 4} w={30} h={5} cor={COR.fundo} r={1} />
    <R x={58} y={y + 3.5} w={24} h={6} cor={cor} r={3} />
    {[0, 1, 2].map((i) => (
      <R key={i} x={96 + i * 36} y={y + 5} w={28} h={3} cor={COR.ok} r={1} />
    ))}
    <R x={206} y={y + 4.5} w={20} h={4} cor={COR.fundo} r={1} />
  </g>
);

const Numeros = ({ y }: { y: number }) => (
  <g>
    {[0, 1, 2, 3, 4, 5].map((i) => (
      <R key={i} x={8 + i * 38} y={y} w={34} h={16} />
    ))}
  </g>
);

const DESENHOS: Record<IdModelo, ReactNode> = {
  padrao: (
    <>
      <Numeros y={8} />
      <R x={8} y={28} w={224} h={22} />
      <R x={14} y={34} w={70} h={4} cor={COR.erro} r={1} />
      {[0, 1, 2, 3].map((i) => (
        <BoxNormal key={i} x={8 + i * 57} y={56} cor={i === 0 ? COR.erro : COR.ok} />
      ))}
    </>
  ),
  abas_clientes: (
    <>
      <Numeros y={8} />
      {[0, 1, 2, 3].map((i) => (
        <R key={i} x={8 + i * 44} y={29} w={40} h={9} r={4.5} cor={i === 1 ? COR.destaque : COR.bloco} />
      ))}
      {[0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11].map((i) => (
        <BoxCompacto
          key={i}
          x={8 + (i % 6) * 38}
          y={44 + Math.floor(i / 6) * 33}
          cor={i === 0 ? COR.erro : i === 1 ? COR.aviso : COR.ok}
        />
      ))}
    </>
  ),
  plantao_backup: (
    <>
      <R x={8} y={8} w={224} h={40} />
      {[0, 1, 2].map((i) => (
        <g key={i}>
          <R x={13} y={13 + i * 11} w={214} h={8} cor={COR.fundo} r={2} />
          <R x={13} y={13 + i * 11} w={2} h={8} cor={i === 2 ? COR.aviso : COR.erro} r={1} />
        </g>
      ))}
      <R x={8} y={53} w={224} h={20} />
      <R x={14} y={59} w={70} h={4} cor={COR.erro} r={1} />
      {[0, 1, 2, 3].map((i) => (
        <Linha key={i} y={78 + i * 16} cor={i < 2 ? COR.erro : COR.ok} />
      ))}
    </>
  ),
  linhas: (
    <>
      <Numeros y={8} />
      {[0, 1, 2, 3, 4, 5, 6].map((i) => (
        <Linha key={i} y={30 + i * 16} cor={i === 0 ? COR.erro : i === 1 ? COR.aviso : COR.ok} />
      ))}
    </>
  ),
};

interface Props {
  onEscolher: (modelo: Modelo) => void;
  onClose: () => void;
}

export default function ModalModelos({ onEscolher, onClose }: Props) {
  return (
    <Modal title="Modelos prontos" onClose={onClose} width={760}>
      <p className="text-xs text-muted" style={{ marginTop: 0, marginBottom: 12 }}>
        O modelo troca os componentes e a arrumação das máquinas no rascunho. Suas máquinas continuam as mesmas. Dá
        para desfazer (Ctrl+Z) ou descartar antes de salvar, e depois ajustar o que quiser.
      </p>
      <div className="modelos-grade">
        {MODELOS.map((m) => (
          <button key={m.id} type="button" className="modelo-cartao" onClick={() => onEscolher(m)}>
            <svg viewBox="0 0 240 150" className="modelo-miniatura" role="img" aria-label={`Miniatura: ${m.nome}`}>
              <rect x={0} y={0} width={240} height={150} style={{ fill: COR.fundo }} />
              {DESENHOS[m.id]}
            </svg>
            <div style={{ fontWeight: 600, fontSize: 14 }}>{m.nome}</div>
            <div className="text-xs text-muted">{m.descricao}</div>
          </button>
        ))}
      </div>
    </Modal>
  );
}
