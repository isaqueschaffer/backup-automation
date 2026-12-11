"""Coleta periódica do que o HikCentral sabe (alarmes, backup próprio, saúde, licença, gravadores e câmeras), pela
API do web client, nos equipamentos HIKCENTRAL com a leitura ligada no cadastro (`config_extra.ler_api`)."""
import logging
from typing import Any, Dict, List

INTERVALO_HIKCENTRAL_S = 300


def coletar_status_hikcentral(equipamentos: list, coletar=None) -> List[Dict[str, Any]]:
    """[{'nome': equipamento, ...blocos} ou {'nome', 'erro'}]. `coletar(equipamento)` é injetável para teste.
    Nunca levanta erro: o motivo da falha vai para o painel."""
    from src.vms.hikcentral_api import ErroHikCentral, coletar_equipamento, leitura_ativa
    coletar = coletar or coletar_equipamento
    resultado = []
    for eq in equipamentos or []:
        try:
            if not eq.get("active", True) or (eq.get("tipo") or "").upper() != "HIKCENTRAL" or not leitura_ativa(eq):
                continue
            resultado.append({"nome": eq.get("name"), **coletar(eq)})
        except ErroHikCentral as e:
            logging.warning(f"  [HIKCENTRAL] {eq.get('name')}: {e}")
            resultado.append({"nome": eq.get("name"), "erro": str(e)[:500]})
        except Exception as e:
            logging.warning(f"Erro ao ler o HikCentral {eq.get('name')}: {e.__class__.__name__}", exc_info=True)
            resultado.append({"nome": eq.get("name"), "erro": f"erro inesperado no agente ({e.__class__.__name__})"})
    return resultado
