from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from uuid import UUID

from pydantic import BaseModel, Field

from .layout import DashboardLayout


def para_utc_naive(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    if dt.tzinfo is not None:
        return dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


class CompartilhamentoResposta(BaseModel):
    ativo: bool
    tem_link: bool
    expira_em: Optional[datetime] = None
    permite_edicao: bool = False
    criado_em: Optional[datetime] = None
    ultimo_acesso: Optional[datetime] = None
    expirado: bool = False


class DashboardAdminResposta(BaseModel):
    id: UUID
    customer_id: UUID
    cliente_nome: str
    layout: DashboardLayout
    version: int
    atualizado_em: datetime
    compartilhamento: CompartilhamentoResposta


class SalvarLayoutEntrada(BaseModel):
    layout: DashboardLayout
    version: int = Field(ge=1)


class PreviaEntrada(BaseModel):
    layout: DashboardLayout


class LayoutSalvoResposta(BaseModel):
    layout: DashboardLayout
    version: int


class GerarLinkEntrada(BaseModel):
    expira_em: Optional[datetime] = None
    permite_edicao: bool = False


class AtualizarLinkEntrada(BaseModel):
    ativo: Optional[bool] = None
    expira_em: Optional[datetime] = None
    limpar_expiracao: bool = False
    permite_edicao: Optional[bool] = None


class LinkGeradoResposta(BaseModel):
    token: str
    caminho: str
    url: Optional[str] = None
    compartilhamento: CompartilhamentoResposta


class DadosResposta(BaseModel):
    gerado_em: str
    widgets: Dict[str, Any]


class PublicoResposta(BaseModel):
    cliente_nome: str
    layout: DashboardLayout
    version: int
    pode_editar: bool
    dados: DadosResposta


class OpcaoMaquina(BaseModel):
    id: UUID
    nome: str


class OpcaoEquipamento(BaseModel):
    id: UUID
    nome: str
    tipo: str
    maquina_id: UUID
    maquina: str
    discos: List[str] = Field(default_factory=list)


class OpcoesResposta(BaseModel):
    maquinas: List[OpcaoMaquina]
    equipamentos: List[OpcaoEquipamento]
    clientes: List[OpcaoMaquina] = Field(default_factory=list)  # só nas opções da Visão Geral


class VisaoGeralResposta(BaseModel):
    layout: DashboardLayout
    version: int
    salvo: bool  # False = o usuário ainda não salvou a dele (layout padrão)
