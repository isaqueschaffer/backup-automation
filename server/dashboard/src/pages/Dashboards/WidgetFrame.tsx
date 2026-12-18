import type { ReactNode } from "react";
import { AlertCircle } from "lucide-react";
import { DadosWidget, WidgetInstancia } from "./types";
import { alturaAutomaticaDe, definicaoDe, escalaDe } from "./widgets/registry";
import Escala, { EscalaContext } from "./Escala";

interface Props {
  widget: WidgetInstancia;
  dados?: DadosWidget;
  acoes?: ReactNode;
  children?: ReactNode;
  // Em edição, o cabeçalho inteiro serve de alça para arrastar o componente
  arrastavel?: boolean;
  // Na grade o conteúdo escala com o tamanho da caixa (empilhado no celular, não)
  escalar?: boolean;
}

export default function WidgetFrame({ widget, dados, acoes, children, arrastavel, escalar }: Props) {
  const def = definicaoDe(widget.tipo);
  const Icone = def?.icone || AlertCircle;
  const titulo = widget.titulo || def?.rotulo || "Widget";
  const escala = escalar && def ? escalaDe(def, widget.config || {}) : null;
  const comEscala = (conteudo: ReactNode) => (escala ? <Escala {...escala}>{conteudo}</Escala> : conteudo);

  // Box de máquina: o próprio cartão é o componente; na edição ele inteiro serve de alça
  if (def?.cartaoProprio) {
    return (
      <div
        data-widget-corpo
        data-drag-handle={arrastavel ? "" : undefined}
        className="widget-proprio"
        style={{
          height: "100%",
          minWidth: 0,
          cursor: arrastavel ? "grab" : undefined,
          userSelect: arrastavel ? "none" : undefined,
          touchAction: arrastavel ? "none" : undefined,
        }}
      >
        <div data-widget-conteudo style={{ height: alturaAutomaticaDe(widget) ? "auto" : "100%", minWidth: 0 }}>
          <EscalaContext.Provider value={escala}>
            {def.renderizar(undefined, widget, acoes)}
          </EscalaContext.Provider>
        </div>
      </div>
    );
  }

  // Blocos da Visão Geral fora da edição: só o conteúdo
  if (def?.semMoldura && !acoes) {
    return (
      <div data-widget-corpo className="widget-livre" style={{ height: "100%", minWidth: 0, overflow: "hidden" }}>
        <div data-widget-conteudo style={{ minWidth: 0, display: "flow-root" }}>
          {comEscala(def.renderizar(undefined, widget))}
        </div>
      </div>
    );
  }

  return (
    <div
      className="card"
      style={{
        display: "flex",
        flexDirection: "column",
        height: "100%",
        padding: "12px 14px",
        minHeight: 0,
        minWidth: 0,
        boxSizing: "border-box",
      }}
    >
      {/* Cabeçalho do widget */}
      <div
        data-drag-handle={arrastavel ? "" : undefined}
        title={arrastavel ? "Arraste pelo cabeçalho para mover" : undefined}
        style={{
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          gap: 8,
          marginBottom: 10,
          minHeight: 20,
          cursor: arrastavel ? "grab" : undefined,
          userSelect: arrastavel ? "none" : undefined,
          touchAction: arrastavel ? "none" : undefined,
        }}
      >
        <div
          style={{
            display: "flex",
            alignItems: "center",
            gap: 7,
            minWidth: 0,
            flex: 1,
          }}
        >
          <Icone
            size={16}
            style={{ color: "var(--accent)", flexShrink: 0 }}
          />
          <span
            style={{
              fontSize: "calc(13px * var(--fator-grade, 1))",
              fontWeight: 600,
              color: "var(--text-primary)",
              whiteSpace: "nowrap",
              overflow: "hidden",
              textOverflow: "ellipsis",
            }}
            title={titulo}
          >
            {titulo}
          </span>
        </div>

        {acoes && <div style={{ flexShrink: 0 }}>{acoes}</div>}
      </div>

      {/* Corpo do widget: rola só quando o conteúdo passa da caixa; sem rolagem (ou no fim dela)
          a roda do mouse passa para a página. Não usar overscroll-behavior: contain aqui: ele
          prende a roda no widget mesmo quando não há nada para rolar. */}
      <div
        data-widget-corpo
        style={{
          flex: 1,
          minHeight: 0,
          minWidth: 0,
          overflow: "auto",
        }}
      >
        <div
          data-widget-conteudo
          className={def?.semMoldura ? "widget-livre" : undefined}
          style={{ height: alturaAutomaticaDe(widget) ? "auto" : "100%", minWidth: 0, display: "flow-root" }}
        >
          {!def ? (
            <div
              style={{
                height: "100%",
                display: "flex",
                alignItems: "center",
                justifyContent: "center",
                color: "var(--text-muted)",
                fontSize: 12,
              }}
            >
              Tipo de widget não disponível.
            </div>
          ) : def.semDados ? (
            comEscala(def.renderizar(undefined, widget))
          ) : dados === undefined ? (
            <div
              style={{
                height: "100%",
                display: "flex",
                alignItems: "center",
                justifyContent: "center",
              }}
            >
              <span className="spinner" />
            </div>
          ) : dados.ok === false ? (
            <div
              style={{
                height: "100%",
                display: "flex",
                alignItems: "center",
                justifyContent: "center",
                gap: 6,
                color: "var(--text-muted)",
                fontSize: 12,
                padding: "0 8px",
                textAlign: "center",
              }}
            >
              <AlertCircle size={14} style={{ flexShrink: 0 }} />
              <span>{dados.erro || "Falha ao carregar dados do widget"}</span>
            </div>
          ) : children ? (
            children
          ) : (
            comEscala(def.renderizar(dados.dados, widget))
          )}
        </div>
      </div>
    </div>
  );
}
