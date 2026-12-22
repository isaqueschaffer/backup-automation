import { LinkEquipamento } from "../../../components/JanelaEquipamento";
import { DadosSecao, LinkObjetoSecao, NivelStatus, WidgetInstancia } from "../types";
import { COR_NIVEL, Linha, Vazio } from "./statusComum";

interface Props {
  dados: DadosSecao;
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

// Componente "Seção": contagem e lista dos objetos escolhidos de um equipamento (problemas primeiro)
export default function SecaoWidget({ dados }: Props) {
  if (dados.vazia) return <Vazio texto="Escolha a seção nas configurações do componente." />;
  if (dados.nao_encontrada) return <Vazio texto="Seção não encontrada (foi apagada ou o equipamento saiu deste painel)." />;
  const objetos = dados.objetos ?? [];
  const grupos = new Set(objetos.map((o) => o.grupo));

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 8, minHeight: 0 }}>
      <div>
        <div style={{ fontSize: 11, color: "var(--text-muted)" }}>
          {dados.equipamento} · {dados.maquina}
        </div>
        <div style={{ display: "flex", gap: 12, flexWrap: "wrap", marginTop: 4 }}>
          {dados.por_estado ? (
            <>
              {dados.fora_do_ar != null && (
                <Contador valor={dados.fora_do_ar} rotulo="fora do ar" cor={COR_NIVEL.critico} />
              )}
              {dados.por_estado.map((e) => (
                <Contador key={e.estado} valor={e.total} rotulo={e.estado} cor={corDoEstado(e.nivel, e.destaque)} />
              ))}
            </>
          ) : (
            <>
              <Contador valor={dados.ok ?? 0} rotulo="ok" cor={COR_NIVEL.ok} />
              <Contador valor={dados.atencao ?? 0} rotulo="em atenção" cor={COR_NIVEL.atencao} />
              <Contador valor={dados.critico ?? 0} rotulo="com problema" cor={COR_NIVEL.critico} />
              <Contador valor={dados.sem_dados ?? 0} rotulo="sem dados" cor={COR_NIVEL.neutro} />
            </>
          )}
        </div>
      </div>
      {objetos.length === 0 ? (
        <Vazio texto={dados.so_problemas && (dados.total ?? 0) > 0
          ? "Tudo certo: nenhum objeto com problema ou em atenção."
          : "Nenhum objeto nesta seção."} />
      ) : (
        <div style={{ display: "flex", flexDirection: "column", gap: 2 }}>
          {objetos.map((o, i) => {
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
                detalhe={[grupos.size > 1 ? o.grupo : null, o.detalhe].filter(Boolean).join(" · ") || null}
                direita={<span style={{ color: o.nivel === "ok" ? "var(--text-secondary)" : corDoEstado(o.nivel, o.destaque) }}>{o.estado}</span>}
              />
            );
          })}
        </div>
      )}
    </div>
  );
}
