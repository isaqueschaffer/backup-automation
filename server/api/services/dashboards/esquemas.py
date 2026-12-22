"""Esquemas de entrada e saída das rotas de dashboard (por Cliente, link público e Visão Geral)."""
from datetime import datetime
from typing import Any, Dict, List, Optional
from uuid import UUID

from pydantic import BaseModel, Field

from services.datas import para_utc_naive  # noqa: F401  (routers/dashboards.py importa daqui)

from .layout import DashboardLayout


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


class OpcaoSecao(BaseModel):
    id: UUID
    nome: str
    equipamento_id: UUID
    equipamento: str
    maquina: str
    total: int


class OpcoesResposta(BaseModel):
    maquinas: List[OpcaoMaquina]
    equipamentos: List[OpcaoEquipamento]
    secoes: List[OpcaoSecao] = Field(default_factory=list)  # seções dos equipamentos (componente "Seção")
    clientes: List[OpcaoMaquina] = Field(default_factory=list)  # só nas opções da Visão Geral


class VisaoGeralResposta(BaseModel):
    layout: DashboardLayout
    version: int
    salvo: bool  # False = o usuário ainda não salvou a dele (layout padrão)
    # O layout mostrado é o padrão da conta, montado pelo super admin (o usuário ainda não salvou a dele)
    padrao_da_conta: bool = False
    # O super admin está numa conta de cliente: o que ele salva vira o padrão da conta
    editando_padrao_da_conta: bool = False
