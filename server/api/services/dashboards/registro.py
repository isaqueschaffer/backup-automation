"""Registro dos tipos de widget: cada módulo de widgets chama `registrar` ao ser importado."""
from dataclasses import dataclass
from typing import Any, Callable, Dict, Type

from pydantic import BaseModel


@dataclass(frozen=True)
class TipoWidget:
    tipo: str
    rotulo: str
    descricao: str
    config_model: Type[BaseModel]
    largura_padrao: int
    altura_padrao: int
    # construir(contexto, config_validada) -> dict serializável em JSON
    construir: Callable[[Any, BaseModel], Dict[str, Any]]
    # Blocos que só existem na Visão Geral (a tela os desenha com os dados dela): o Dashboard por Cliente os recusa
    so_visao_geral: bool = False


REGISTRO: Dict[str, TipoWidget] = {}


def registrar(tipo_widget: TipoWidget) -> None:
    REGISTRO[tipo_widget.tipo] = tipo_widget
