import { LinkEquipamento } from "../../../components/JanelaEquipamento";
import { DadosSecoes, DadosUmaSecao, LinkObjetoSecao, NivelStatus, WidgetInstancia } from "../types";
import { COR_NIVEL, Linha, Vazio } from "./statusComum";

interface Props {
  dados: DadosSecoes;
  widget: WidgetInstancia;
}

// Endereço que abre o objeto na tela da máquina: a câmera na Galeria e Gravações; ONU, antena, ramal/tronco e
// central de alarme na janela do equipamento, já pesquisando por ele
export function linkDoObjeto(l: LinkObjetoSecao): string {
  const busca = new URLSearchParams();
  if (l.abrir === "galeria") {
    busca.set("galeria", l.equipamento_id);
    if (l.canal != null) busca.set("canal", String(l.canal));
    if (l.camera) busca.set("camera", l.camera);
  } else {
    busca.set("equipamento", l.equipamento_id);
    busca.set("abrir", l.abrir);
    if (l.olt) busca.set("olt", l.olt);
    if (l.busca) busca.set("busca", l.busca);
  }
  return `/maquinas/${l.maquina_id}?${busca.toString()}`;
}

function Contador({ valor, rotulo, cor }: { valor: number; rotulo: string; cor: string }) {
  if (!valor) return null;
  return (
    <span style={{ fontSize: 12, fontWeight: 700, color: cor, whiteSpace: "nowrap" }}>
      {valor} {rotulo}
    </span>
  );
}

// Cor do estado: a do nível, menos a ONU online com sinal crítico, em roxo para não confundir com as fora do ar
const COR_SINAL = "var(--sinal)";
function corDoEstado(nivel: NivelStatus, destaque?: string | null): string {
  return destaque === "sinal" ? COR_SINAL : COR_NIVEL[nivel];
}

// De onde vêm os objetos: "OLT 1 · Portaria" (um equipamento) ou "Navarro · 3 equipamentos"
function origemDaSecao(s: DadosUmaSecao): string {
  if (s.origens.length === 1) return `${s.origens[0].equipamento} · ${s.origens[0].maquina}`;
  return [s.cliente, s.origens.length ? `${s.origens.length} equipamentos` : null].filter(Boolean).join(" · ");
}

function BlocoSecao({ secao: s, mostrarNome, unica }: { secao: DadosUmaSecao; mostrarNome: boolean; unica: boolean }) {
  const variosEquipamentos = s.origens.length > 1;
  const grupos = new Set(s.objetos.map((o) => o.grupo));
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 8, minHeight: 0 }}>
      <div>
        {mostrarNome && <div style={{ fontSize: 13, fontWeight: 600, color: "var(--text-primary)", overflowWrap: "anywhere" }}>{s.secao}</div>}
        <div style={{ fontSize: 11, color: "var(--text-muted)" }}
          title={variosEquipamentos ? s.origens.map((o) => `${o.equipamento} · ${o.maquina}`).join("\n") : undefined}>
          {origemDaSecao(s)}
        </div>
        <div style={{ display: "flex", gap: 12, flexWrap: "wrap", marginTop: 4 }}>
          {s.fora_do_ar != null && <Contador valor={s.fora_do_ar} rotulo="fora do ar" cor={COR_NIVEL.critico} />}
          {s.por_estado.map((e) => (
            <Contador key={e.estado} valor={e.total} rotulo={e.estado} cor={corDoEstado(e.nivel, e.destaque)} />
          ))}
        </div>
      </div>
      {s.objetos.length === 0 ? (
        // Com várias seções, a que está em ordem fica só com a contagem
        (unica || s.total === 0) && (
          <Vazio texto={s.so_problemas && s.total > 0
            ? "Tudo certo: nenhum objeto com problema ou em atenção."
            : "Nenhum objeto nesta seção."} />
        )
      ) : (
        <div style={{ display: "flex", flexDirection: "column", gap: 2 }}>
          {s.objetos.map((o, i) => {
            const nome = o.link ? (
              <LinkEquipamento to={linkDoObjeto(o.link)} className="link-sublinha" style={{ color: "inherit", textDecoration: "none" }}
                title={`${o.nome}: abrir os detalhes`}>
                {o.nome}
              </LinkEquipamento>
            ) : (
              o.nome
            );
            return (
              <Linha
                key={`${o.nome}-${i}`}
                nivel={o.nivel}
                cor={o.destaque === "sinal" ? COR_SINAL : undefined}
                nome={nome}
                detalhe={[variosEquipamentos ? o.equipamento : grupos.size > 1 ? o.grupo : null, o.detalhe].filter(Boolean).join(" · ") || null}
                direita={<span style={{ color: o.nivel === "ok" ? "var(--text-secondary)" : corDoEstado(o.nivel, o.destaque) }}>{o.estado}</span>}
              />
            );
          })}
        </div>
      )}
    </div>
  );
}

// Componente "Seções": contagem e lista dos objetos de cada seção marcada; sem nenhuma marcada, de todas as do painel
export default function SecaoWidget({ dados, widget }: Props) {
  if (dados.nao_encontrada) return <Vazio texto="Seção não encontrada (foi apagada ou o equipamento saiu deste painel)." />;
  const secoes = dados.secoes ?? [];
  if (secoes.length === 0) return <Vazio texto="Nenhuma seção criada ainda. Crie na tela Seções." />;
  const unica = secoes.length === 1;
  const titulo = (widget.titulo ?? "").trim().toLowerCase();

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 14, minHeight: 0 }}>
      {secoes.map((s, i) => (
        <div key={s.id} style={i ? { borderTop: "1px solid var(--border)", paddingTop: 12 } : undefined}>
          <BlocoSecao secao={s} unica={unica} mostrarNome={!unica || titulo !== s.secao.trim().toLowerCase()} />
        </div>
      ))}
    </div>
  );
}
