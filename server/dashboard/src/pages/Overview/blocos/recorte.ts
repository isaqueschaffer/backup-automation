import { Machine } from "../../../api/types";
import { WidgetInstancia } from "../../Dashboards/types";

// Máquinas dos Clientes escolhidos no componente (nenhum escolhido = todas)
export function maquinasDoRecorte(machines: Machine[], widget: WidgetInstancia): Machine[] {
  if (!widget.clientes?.length) return machines;
  const ids = new Set(widget.clientes);
  return machines.filter((m) => m.customer_id != null && ids.has(m.customer_id));
}
