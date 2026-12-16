"""Integração com o GLPI (helpdesk da Trilan): entidades, vínculo Cliente x entidade e histórico de chamados.

O GLPI é da Trilan, então só a equipe da plataforma usa estas rotas: o super admin ou os usuários da conta da
plataforma. Contas de integradores e clientes finais recebem 403 (não veem chamados da Trilan). O cliente HTTP
fica em services/glpi.py.
"""
import logging
from datetime import datetime
from typing import List, Literal, Optional
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from auth import Contexto, get_contexto, operacao
from config import settings
from database import get_db
from services import glpi
from services.contas import obter_conta_plataforma_id
from services.agent_logs import registrar_alteracao
from services.consultas import problemas_das_maquinas
from services.escopo import obter_cliente, obter_maquina

logger = logging.getLogger(__name__)

router = APIRouter(tags=["GLPI"])


class GlpiStatusResponse(BaseModel):
    configurado: bool
    url: Optional[str] = None


class GlpiEntidadeResponse(BaseModel):
    id: int
    nome: str
    nome_completo: str


class GlpiVinculoRequest(BaseModel):
    # null desfaz o vínculo
    entidade_id: Optional[int] = Field(None, ge=0)


class GlpiVinculoResponse(BaseModel):
    customer_id: UUID
    glpi_entidade_id: Optional[int] = None
    glpi_entidade_nome: Optional[str] = None


class GlpiChamadoResponse(BaseModel):
    id: int
    titulo: str
    status_id: Optional[int] = None
    status: str
    aberto: bool
    prioridade: Optional[int] = None
    categoria: Optional[str] = None
    entidade: Optional[str] = None
    aberto_em: Optional[datetime] = None
    atualizado_em: Optional[datetime] = None
    solucionado_em: Optional[datetime] = None
    fechado_em: Optional[datetime] = None
    tecnicos: List[str] = []
    grupos: List[str] = []
    requerentes: List[str] = []
    link: str


class GlpiChamadosResponse(BaseModel):
    customer_id: UUID
    glpi_entidade_id: Optional[int] = None
    glpi_entidade_nome: Optional[str] = None
    chamados: List[GlpiChamadoResponse] = []


def exigir_equipe_plataforma(ctx: Contexto = Depends(get_contexto), db: Session = Depends(get_db)) -> Contexto:
    """Só o super admin e os usuários da conta da plataforma (a Trilan) usam o GLPI."""
    if ctx.super_admin:
        return ctx
    plataforma = obter_conta_plataforma_id(db)
    if plataforma is None or ctx.conta_id != plataforma:
        raise HTTPException(status_code=403, detail="A integração com o GLPI é só da equipe da Trilan.")
    return ctx


def _chamar_glpi(funcao, *args, **kwargs):
    """Executa uma consulta ao GLPI traduzindo os erros para HTTP (503 sem configuração, 502 se o GLPI falhar)."""
    try:
        return funcao(*args, **kwargs)
    except glpi.GlpiNaoConfigurado:
        raise HTTPException(status_code=503, detail="A integração com o GLPI não está configurada (variáveis GLPI_* no servidor).")
    except glpi.GlpiErro as e:
        raise HTTPException(status_code=502, detail=str(e))


@router.get("/api/v1/glpi/status", response_model=GlpiStatusResponse)
def status_glpi(ctx: Contexto = Depends(exigir_equipe_plataforma)):
    """Diz se a integração com o GLPI está configurada no servidor."""
    if not glpi.configurado():
        return GlpiStatusResponse(configurado=False)
    return GlpiStatusResponse(configurado=True, url=settings.GLPI_URL.rstrip("/"))


@router.get("/api/v1/glpi/entidades", response_model=List[GlpiEntidadeResponse])
def listar_entidades_glpi(
    busca: Optional[str] = Query(None, max_length=100, description="Parte do nome da entidade"),
    ctx: Contexto = Depends(exigir_equipe_plataforma),
):
    """Lista as entidades do GLPI (clientes do helpdesk) para vincular a um Cliente; aceita busca por nome."""
    entidades = _chamar_glpi(glpi.listar_entidades)
    if busca:
        termo = busca.strip().lower()
        entidades = [e for e in entidades if termo in e["nome_completo"].lower()]
    return entidades


@router.put("/api/v1/clients/{customer_id}/glpi-entidade", response_model=GlpiVinculoResponse, dependencies=[operacao("glpi")])
def vincular_entidade_glpi(
    customer_id: UUID,
    body: GlpiVinculoRequest,
    db: Session = Depends(get_db),
    ctx: Contexto = Depends(exigir_equipe_plataforma),
):
    """Liga o Cliente a uma entidade do GLPI (entidade_id null desfaz o vínculo)."""
    cliente = obter_cliente(db, ctx, customer_id)
    if body.entidade_id is None:
        cliente.glpi_entidade_id = None
        cliente.glpi_entidade_nome = None
    else:
        entidade = _chamar_glpi(glpi.obter_entidade, body.entidade_id)
        cliente.glpi_entidade_id = entidade["id"]
        cliente.glpi_entidade_nome = (entidade["nome_completo"] or entidade["nome"])[:500]
    db.commit()
    logger.info("GLPI: Cliente %s ligado à entidade %s por %s", cliente.id, cliente.glpi_entidade_id, ctx.feito_por)
    return GlpiVinculoResponse(customer_id=cliente.id, glpi_entidade_id=cliente.glpi_entidade_id,
                               glpi_entidade_nome=cliente.glpi_entidade_nome)


@router.get("/api/v1/clients/{customer_id}/chamados", response_model=GlpiChamadosResponse)
def listar_chamados_cliente(
    customer_id: UUID,
    limite: int = Query(50, ge=1, le=200),
    so_abertos: bool = Query(False, description="Só chamados ainda não solucionados"),
    db: Session = Depends(get_db),
    ctx: Contexto = Depends(exigir_equipe_plataforma),
):
    """Histórico de chamados do GLPI do Cliente (da entidade ligada a ele), do mais novo para o mais antigo."""
    cliente = obter_cliente(db, ctx, customer_id)
    resposta = GlpiChamadosResponse(customer_id=cliente.id, glpi_entidade_id=cliente.glpi_entidade_id,
                                    glpi_entidade_nome=cliente.glpi_entidade_nome)
    if cliente.glpi_entidade_id is None:
        return resposta
    # Fecha a transação antes de esperar o GLPI (até 20 s): não segura conexão do pool parada (24/11/2026)
    entidade_id = cliente.glpi_entidade_id
    db.close()
    resposta.chamados = _chamar_glpi(glpi.listar_chamados, entidade_id, limite=limite, so_abertos=so_abertos)
    return resposta


# ── Abertura de chamado (etapa 2) ─────────────────────────────────────────────────────────────

class GlpiCategoriaResponse(BaseModel):
    id: int
    nome: str


class GlpiSugestaoResponse(BaseModel):
    glpi_entidade_id: Optional[int] = None
    glpi_entidade_nome: Optional[str] = None
    titulo: str
    descricao: str


class GlpiNovoChamadoRequest(BaseModel):
    titulo: str = Field(..., min_length=3, max_length=250)
    descricao: str = Field(..., min_length=1, max_length=20000)
    tipo: Literal["INCIDENTE", "REQUISICAO"] = "INCIDENTE"
    urgencia: int = Field(3, ge=1, le=5)
    categoria_id: Optional[int] = Field(None, ge=1)
    # Máquina de onde o chamado foi aberto (precisa ser do Cliente); o chamado fica na Auditoria dela
    machine_id: Optional[UUID] = None


class GlpiNovoChamadoResponse(BaseModel):
    id: int
    link: str


def _maquina_do_cliente(db: Session, ctx: Contexto, cliente, machine_id: Optional[UUID]):
    if machine_id is None:
        return None
    maquina = obter_maquina(db, ctx, machine_id)
    if maquina.customer_id != cliente.id:
        raise HTTPException(status_code=400, detail="Essa máquina não pertence a este cliente.")
    return maquina


@router.get("/api/v1/glpi/categorias", response_model=List[GlpiCategoriaResponse])
def listar_categorias_glpi(ctx: Contexto = Depends(exigir_equipe_plataforma)):
    """Lista as categorias de chamado do GLPI para escolher ao abrir um chamado."""
    return _chamar_glpi(glpi.listar_categorias)


@router.get("/api/v1/clients/{customer_id}/chamados/sugestao", response_model=GlpiSugestaoResponse)
def sugerir_chamado_cliente(
    customer_id: UUID,
    machine_id: Optional[UUID] = Query(None, description="Sugere só com os problemas desta máquina do Cliente"),
    db: Session = Depends(get_db),
    ctx: Contexto = Depends(exigir_equipe_plataforma),
):
    """Título e descrição sugeridos para um chamado do Cliente (ou de uma máquina dele), com os problemas atuais."""
    cliente = obter_cliente(db, ctx, customer_id)
    maquina = _maquina_do_cliente(db, ctx, cliente, machine_id)
    _, problemas = problemas_das_maquinas(db, ctx, cliente.id, maquina.id if maquina else None)
    texto = glpi.sugerir_chamado(cliente.name, problemas, maquina.name if maquina else None)
    return GlpiSugestaoResponse(glpi_entidade_id=cliente.glpi_entidade_id,
                                glpi_entidade_nome=cliente.glpi_entidade_nome, **texto)


@router.post("/api/v1/clients/{customer_id}/chamados", response_model=GlpiNovoChamadoResponse, status_code=201, dependencies=[operacao("glpi")])
def abrir_chamado_cliente(
    customer_id: UUID,
    body: GlpiNovoChamadoRequest,
    db: Session = Depends(get_db),
    ctx: Contexto = Depends(exigir_equipe_plataforma),
):
    """Abre um chamado no GLPI, na entidade ligada ao Cliente (409 se o Cliente não tiver entidade)."""
    cliente = obter_cliente(db, ctx, customer_id)
    if cliente.glpi_entidade_id is None:
        raise HTTPException(status_code=409, detail="Ligue este cliente a uma entidade do GLPI antes de abrir chamado.")
    maquina = _maquina_do_cliente(db, ctx, cliente, body.machine_id)
    entidade_id, nome_cliente = cliente.glpi_entidade_id, cliente.name
    maquina_id = maquina.id if maquina else None
    descricao = f"{body.descricao.strip()}\n\nAberto pelo painel Trilan Integrations por {ctx.feito_por}."
    db.close()  # não segura conexão do pool enquanto espera o GLPI
    novo = _chamar_glpi(glpi.criar_chamado, entidade_id, body.titulo, descricao, tipo=body.tipo,
                        urgencia=body.urgencia, categoria_id=body.categoria_id)
    logger.info("GLPI: chamado %s aberto para o Cliente %s por %s", novo["id"], nome_cliente, ctx.feito_por)
    if maquina_id is not None:
        registrar_alteracao(db, maquina_id, ctx.feito_por, f"abriu o chamado #{novo['id']} no GLPI: {body.titulo.strip()}")
        db.commit()
    return novo


# ── Conteúdo do chamado: descrição, mensagens e anexos ──────────────────────────────────────────

class GlpiAnexo(BaseModel):
    id: Optional[int] = None
    nome: str
    mime: Optional[str] = None


class GlpiItemLinhaDoTempo(BaseModel):
    tipo: str  # ACOMPANHAMENTO | TAREFA | SOLUCAO | VALIDACAO | ANEXO
    id: Optional[int] = None
    autor: Optional[str] = None
    data: Optional[datetime] = None
    privado: bool = False
    texto: str = ""
    anexo: Optional[GlpiAnexo] = None
    status: Optional[int] = None  # só SOLUCAO: 2 aguardando aprovação, 3 aprovada, 4 recusada
    duracao_s: Optional[int] = None  # só TAREFA: tempo gasto, em segundos
    tecnico: Optional[str] = None  # só TAREFA: técnico responsável


class GlpiChamadoDetalheResponse(GlpiChamadoResponse):
    descricao: str = ""
    tipo: str = "INCIDENTE"
    urgencia: Optional[int] = None
    observadores: List[str] = []
    linha_do_tempo: List[GlpiItemLinhaDoTempo] = []


def _chamado_do_cliente(db: Session, ctx: Contexto, customer_id: UUID, chamado_id: int) -> dict:
    """Chamado do GLPI, só se for da entidade ligada ao Cliente (senão 404: não abre chamado de outro cliente)."""
    cliente = obter_cliente(db, ctx, customer_id)
    entidade_id = cliente.glpi_entidade_id
    db.close()  # não segura conexão do pool enquanto espera o GLPI
    if entidade_id is None:
        raise HTTPException(status_code=404, detail="Chamado não encontrado neste cliente.")
    try:
        chamado = _chamar_glpi(glpi.obter_chamado, chamado_id)
    except HTTPException as e:
        if e.status_code == 502 and "não encontrado" in str(e.detail):
            raise HTTPException(status_code=404, detail="Chamado não encontrado neste cliente.")
        raise
    if chamado.get("entidade_id") != entidade_id:
        raise HTTPException(status_code=404, detail="Chamado não encontrado neste cliente.")
    return chamado


@router.get("/api/v1/clients/{customer_id}/chamados/{chamado_id:int}", response_model=GlpiChamadoDetalheResponse)
def detalhar_chamado_cliente(
    customer_id: UUID,
    chamado_id: int,
    db: Session = Depends(get_db),
    ctx: Contexto = Depends(exigir_equipe_plataforma),
):
    """Conteúdo de um chamado do GLPI do Cliente: descrição e linha do tempo (mensagens, tarefas, solução e anexos)."""
    chamado = _chamado_do_cliente(db, ctx, customer_id, chamado_id)
    nomes = chamado.pop("_nomes", {})
    chamado["linha_do_tempo"] = _chamar_glpi(glpi.linha_do_tempo, chamado_id, nomes)
    return chamado


@router.get("/api/v1/clients/{customer_id}/chamados/{chamado_id:int}/anexos/{documento_id:int}")
def baixar_anexo_chamado(
    customer_id: UUID,
    chamado_id: int,
    documento_id: int,
    db: Session = Depends(get_db),
    ctx: Contexto = Depends(exigir_equipe_plataforma),
):
    """Baixa um anexo de um chamado do GLPI do Cliente (sempre como download, nunca aberto no navegador)."""
    _chamado_do_cliente(db, ctx, customer_id, chamado_id)
    itens = _chamar_glpi(glpi.linha_do_tempo, chamado_id)
    if not any(i["tipo"] == "ANEXO" and (i.get("anexo") or {}).get("id") == documento_id for i in itens):
        raise HTTPException(status_code=404, detail="Anexo não encontrado neste chamado.")
    conteudo, _mime, nome = _chamar_glpi(glpi.baixar_anexo, documento_id)
    nome_ascii = "".join(c if c.isascii() and c not in '"\\\r\n' else "_" for c in nome) or "anexo"
    return Response(
        content=conteudo,
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": f"attachment; filename=\"{nome_ascii}\"; filename*=UTF-8''{quote(nome)}",
            "X-Content-Type-Options": "nosniff",
        },
    )


# ── Registro de horas no chamado ────────────────────────────────────────────────────────────────

STATUS_FECHADO = 6


class GlpiTecnicoResponse(BaseModel):
    id: int
    nome: str
    login: str


class GlpiTecnicosResponse(BaseModel):
    tecnicos: List[GlpiTecnicoResponse] = []
    # Técnico do GLPI com o e-mail de quem está no painel (None se não achar): vem marcado no formulário
    meu_id: Optional[int] = None


class GlpiRegistrarHorasRequest(BaseModel):
    descricao: str = Field(..., min_length=1, max_length=20000)
    minutos: int = Field(..., ge=1, le=24 * 60)
    tecnico_id: int = Field(..., ge=1)
    # Hora de Brasília em que o serviço foi feito, sem fuso (o campo datetime-local do painel); vazio = agora
    data: Optional[datetime] = None
    privado: bool = False


class GlpiRegistrarHorasResponse(BaseModel):
    id: Optional[int] = None


@router.get("/api/v1/glpi/tecnicos", response_model=GlpiTecnicosResponse)
def listar_tecnicos_glpi(ctx: Contexto = Depends(exigir_equipe_plataforma)):
    """Técnicos da Trilan no GLPI (para registrar horas), com o do usuário logado marcado quando o e-mail bate."""
    tecnicos = _chamar_glpi(glpi.listar_tecnicos)
    return GlpiTecnicosResponse(tecnicos=tecnicos, meu_id=glpi.tecnico_do_email(tecnicos, ctx.email))


@router.post("/api/v1/clients/{customer_id}/chamados/{chamado_id:int}/horas",
             response_model=GlpiRegistrarHorasResponse, status_code=201, dependencies=[operacao("glpi")])
def registrar_horas_chamado(
    customer_id: UUID,
    chamado_id: int,
    body: GlpiRegistrarHorasRequest,
    db: Session = Depends(get_db),
    ctx: Contexto = Depends(exigir_equipe_plataforma),
):
    """Registra horas num chamado do GLPI do Cliente: cria uma tarefa feita com a duração e o técnico escolhido."""
    if body.data is not None and body.data.tzinfo is not None:
        raise HTTPException(status_code=422, detail="Envie a data do serviço sem fuso (hora de Brasília).")
    chamado = _chamado_do_cliente(db, ctx, customer_id, chamado_id)
    if chamado.get("status_id") == STATUS_FECHADO:
        raise HTTPException(status_code=409, detail="Chamado fechado: o GLPI não aceita registrar horas nele.")
    tecnicos = _chamar_glpi(glpi.listar_tecnicos)
    if not any(t["id"] == body.tecnico_id for t in tecnicos):
        raise HTTPException(status_code=400, detail="Técnico não encontrado no GLPI.")
    descricao = f"{body.descricao.strip()}\n\nRegistrado pelo painel Trilan Integrations por {ctx.feito_por}."
    novo = _chamar_glpi(glpi.registrar_horas, chamado_id, descricao, body.minutos, body.tecnico_id,
                        data_local=body.data, privado=body.privado)
    logger.info("GLPI: %s min registrados no chamado %s (técnico %s) por %s", body.minutos, chamado_id,
                body.tecnico_id, ctx.feito_por)
    return novo
