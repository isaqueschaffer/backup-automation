import { createContext, useContext } from "react";

// Deixa um componente saber se o painel está em edição e gravar a própria config no rascunho
export interface EdicaoWidget {
  editando: boolean;
  atualizarConfig: (id: string, config: Record<string, unknown>) => void;
}

export const EdicaoWidgetContext = createContext<EdicaoWidget>({
  editando: false,
  atualizarConfig: () => {},
});

export const useEdicaoWidget = () => useContext(EdicaoWidgetContext);
