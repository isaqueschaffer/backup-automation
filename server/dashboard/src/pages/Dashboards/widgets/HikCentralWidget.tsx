import HikCentralBlocos from "../../../components/HikCentralBlocos";
import { DadosHikCentral, WidgetInstancia } from "../types";
import { CartaoEquipamento, ListaEquipamentos, Vazio } from "./statusComum";

interface Props {
  dados: DadosHikCentral;
  widget: WidgetInstancia;
}

export default function HikCentralWidget({ dados }: Props) {
  if (!dados.equipamentos || dados.equipamentos.length === 0) {
    return <Vazio texto="Nenhum HikCentral com a leitura ligada." />;
  }

  return (
    <ListaEquipamentos>
      {dados.equipamentos.map((eq) => {
        const semConfirmar = eq.alarmes?.sem_confirmar ?? 0;
        return (
          <CartaoEquipamento
            key={eq.id}
            eq={eq}
            aviso={eq.falha_leitura ? "Não foi possível ler o HikCentral na última tentativa." : null}
            resumo={
              semConfirmar > 0 && (
                <span style={{ fontSize: 12, fontWeight: 700, color: "var(--warn)", whiteSpace: "nowrap" }}>
                  {semConfirmar} alarme(s) sem confirmar
                </span>
              )
            }
          >
            {!eq.sem_status && <HikCentralBlocos dados={eq} limite={5} />}
          </CartaoEquipamento>
        );
      })}
    </ListaEquipamentos>
  );
}
