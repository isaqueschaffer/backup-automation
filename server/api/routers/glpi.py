"""Integração com o GLPI (helpdesk da Trilan): entidades, vínculo Cliente x entidade e histórico de chamados.

O GLPI é da Trilan, então só a equipe da plataforma usa estas rotas: o super admin ou os usuários da conta da
plataforma. Contas de integradores e clientes finais recebem 403 (não veem chamados da Trilan). O cliente HTTP
fica em services/glpi.py.
"""
import logging
from datetime import datetime
from typing import Dict, List, Literal, Optional
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from auth import Contexto, get_contexto, operacao
from config import settings
from database import get_db
from models import Machine, NVR, NVRCamera, Notificacao
from services import glpi, glpi_automatico
from services.contas import obter_conta_plataforma_id
from services.agent_logs import registrar_alteracao
from services.consultas import problemas_das_maquinas
from services.escopo import maquina_permitida, obter_cliente, obter_maquina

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


class GlpiCameraReferencia(BaseModel):
    """Câmera do Cliente para anexar a imagem de referência ao chamado manual."""
    camera_id: UUID
    maquina: str
    equipamento: str
    camera: str
    offline_ha: Optional[str] = None  # preenchido nas câmeras offline
    tem_referencia: bool = True


class GlpiSugestaoResponse(BaseModel):
    glpi_entidade_id: Optional[int] = None
    glpi_entidade_nome: Optional[str] = None
    titulo: str
    descricao: str
    # Padrão do chamado automático: categoria "Manutenção" (id, se achada no GLPI), urgência média e atribuição
    categoria_id: Optional[int] = None
    urgencia: int = glpi_automatico.URGENCIA
    atribuir_a: str = glpi_automatico.ATRIBUIR_A
    # Câmeras offline agora (a descrição já traz a lista); as com referência vêm marcadas para anexar
    cameras_offline: List[GlpiCameraReferencia] = []


class GlpiImagemAnexo(BaseModel):
    """Imagem enviada do computador/celular (JPEG/PNG/WEBP em base64); vai dentro do chamado."""
    nome: str = Field("Imagem", max_length=120)
    image_base64: str = Field(..., max_length=14_000_000)


MAX_IMAGENS_CHAMADO = 12


class GlpiNovoChamadoRequest(BaseModel):
    titulo: str = Field(..., min_length=3, max_length=250)
    descricao: str = Field(..., min_length=1, max_length=20000)
    tipo: Literal["INCIDENTE", "REQUISICAO"] = "INCIDENTE"
    urgencia: int = Field(3, ge=1, le=5)
    categoria_id: Optional[int] = Field(None, ge=1)
    # Máquina de onde o chamado foi aberto (precisa ser do Cliente); o chamado fica na Auditoria dela
    machine_id: Optional[UUID] = None
    # Imagens de referência (câmeras do Cliente) e imagens enviadas; ao todo até MAX_IMAGENS_CHAMADO
    referencias: List[UUID] = Field(default_factory=list, max_length=MAX_IMAGENS_CHAMADO)
    imagens: List[GlpiImagemAnexo] = Field(default_factory=list, max_length=MAX_IMAGENS_CHAMADO)
    # Atribui ao grupo/usuário dos chamados automáticos (controller), como o automático faz
    atribuir_controller: bool = False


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
    offline = glpi_automatico.cameras_offline_do_cliente(
        db, cliente, datetime.utcnow(), machine_id=maquina.id if maquina else None,
        maquinas_permitidas=ctx.maquinas_permitidas)
    if offline:
        # Mesmo padrão do chamado automático: lista das câmeras offline e a seção de câmeras do e-mail
        descricao = glpi_automatico.texto_cameras_offline(db, cliente, offline, datetime.utcnow(),
                                                          com_imagens=any(c["tem_referencia"] for c in offline))
    else:
        _, problemas = problemas_das_maquinas(db, ctx, cliente.id, maquina.id if maquina else None)
        descricao = glpi.sugerir_chamado(cliente.name, problemas, maquina.name if maquina else None)["descricao"]
    resposta = GlpiSugestaoResponse(
        glpi_entidade_id=cliente.glpi_entidade_id, glpi_entidade_nome=cliente.glpi_entidade_nome,
        titulo=glpi_automatico.titulo_do_chamado(cliente), descricao=descricao,
        cameras_offline=[GlpiCameraReferencia(**c) for c in offline])
    db.close()  # não segura conexão do pool enquanto pergunta a categoria ao GLPI
    try:
        resposta.categoria_id = glpi_automatico.id_da_categoria()
    except (glpi.GlpiErro, glpi.GlpiNaoConfigurado):
        pass
    return resposta


def _cameras_com_referencia(db: Session, ctx: Contexto, cliente, machine_id: Optional[UUID] = None):
    """Consulta das câmeras do Cliente (máquinas ativas que o usuário vê) com imagem de referência."""
    consulta = (db.query(NVRCamera, NVR, Machine)
                .join(NVR, NVRCamera.nvr_id == NVR.id).join(Machine, NVR.machine_id == Machine.id)
                .filter(Machine.customer_id == cliente.id, Machine.active.is_(True), NVR.active.is_(True),
                        NVRCamera.perfect_image_base64.isnot(None)))
    if machine_id is not None:
        consulta = consulta.filter(Machine.id == machine_id)
    if ctx.maquinas_permitidas is not None:
        consulta = consulta.filter(Machine.id.in_(list(ctx.maquinas_permitidas)))
    return consulta


@router.get("/api/v1/clients/{customer_id}/chamados/referencias", response_model=List[GlpiCameraReferencia])
def listar_referencias_chamado(
    customer_id: UUID,
    machine_id: Optional[UUID] = Query(None, description="Só as câmeras desta máquina do Cliente"),
    db: Session = Depends(get_db),
    ctx: Contexto = Depends(exigir_equipe_plataforma),
):
    """Câmeras do Cliente que têm imagem de referência, para escolher quais anexar a um chamado (sem as imagens:
    a miniatura de cada uma sai em .../referencias/{camera_id}/miniatura)."""
    from sqlalchemy.orm import load_only
    cliente = obter_cliente(db, ctx, customer_id)
    maquina = _maquina_do_cliente(db, ctx, cliente, machine_id)
    linhas = (_cameras_com_referencia(db, ctx, cliente, maquina.id if maquina else None)
              .options(load_only(NVRCamera.id, NVRCamera.nome, NVRCamera.canal), load_only(NVR.name), load_only(Machine.name))
              .order_by(Machine.name, NVR.name, NVRCamera.canal).all())
    return [GlpiCameraReferencia(camera_id=c.id, maquina=m.name, equipamento=n.name, camera=c.nome)
            for c, n, m in linhas]


def _referencia_do_cliente(db: Session, ctx: Contexto, cliente, camera_id: UUID):
    linha = _cameras_com_referencia(db, ctx, cliente).filter(NVRCamera.id == camera_id).first()
    if linha is None:
        raise HTTPException(status_code=404, detail="Imagem de referência não encontrada neste cliente.")
    return linha


@router.get("/api/v1/clients/{customer_id}/chamados/referencias/{camera_id}/miniatura")
def miniatura_referencia_chamado(
    customer_id: UUID,
    camera_id: UUID,
    db: Session = Depends(get_db),
    ctx: Contexto = Depends(exigir_equipe_plataforma),
):
    """Miniatura (JPEG, até 480 px) da imagem de referência de uma câmera do Cliente: prévia ao abrir o chamado."""
    import base64
    cliente = obter_cliente(db, ctx, customer_id)
    cam, _, _ = _referencia_do_cliente(db, ctx, cliente, camera_id)
    b64 = cam.perfect_image_base64
    try:
        dados = glpi.reduzir_imagem(base64.b64decode(b64.split(",", 1)[-1]), 480, 75)
    except ValueError:
        dados = None
    if dados is None:
        raise HTTPException(status_code=404, detail="A imagem de referência desta câmera não abre.")
    return Response(content=dados, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=300"})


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
    if len(body.referencias) + len(body.imagens) > MAX_IMAGENS_CHAMADO:
        raise HTTPException(status_code=422, detail=f"No máximo {MAX_IMAGENS_CHAMADO} imagens por chamado.")
    # Imagens montadas antes de soltar o banco: referência só de câmera deste Cliente (404 se não for)
    partes, recusadas = [], []
    for camera_id in dict.fromkeys(body.referencias):
        cam, nvr, maq = _referencia_do_cliente(db, ctx, cliente, camera_id)
        legenda = f"Imagem de referência: {maq.name} > {nvr.name} > {cam.nome}"
        bloco = glpi.imagem_html(cam.perfect_image_base64, legenda)
        (partes.append(bloco) if bloco else recusadas.append(cam.nome))
    for img in body.imagens:
        bloco = glpi.imagem_html(img.image_base64, img.nome.strip() or "Imagem")
        (partes.append(bloco) if bloco else recusadas.append(img.nome))
    if recusadas:
        raise HTTPException(status_code=422, detail="Imagem inválida ou grande demais: " + ", ".join(recusadas[:5]))
    descricao = f"{body.descricao.strip()}\n\nAberto pelo painel Trilan Integrations por {ctx.feito_por}."
    db.close()  # não segura conexão do pool enquanto espera o GLPI
    padrao = body.urgencia == glpi_automatico.URGENCIA
    novo = _chamar_glpi(glpi.criar_chamado, entidade_id, body.titulo, descricao, tipo=body.tipo,
                        urgencia=body.urgencia, categoria_id=body.categoria_id, html_extra="".join(partes),
                        impacto=glpi_automatico.IMPACTO if padrao else None,
                        prioridade=glpi_automatico.PRIORIDADE if padrao else None)
    if body.atribuir_controller:
        glpi_automatico._atribuir_ao_controller(novo["id"])
    logger.info("GLPI: chamado %s aberto para o Cliente %s por %s (%s imagens)", novo["id"], nome_cliente,
                ctx.feito_por, len(partes))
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


# ── Abertura automática de chamados (services/glpi_automatico.py) ───────────────────────────────

TipoProblema = Literal["CAMERA"]
ModoAutomatico = Literal["HISTORICO", "SEMPRE", "NUNCA"]


class GlpiChamadoParecido(BaseModel):
    id: int
    titulo: str
    categoria: Optional[str] = None
    tecnicos: List[str] = []
    aberto_em: Optional[datetime] = None
    link: str


class GlpiAutoTipo(BaseModel):
    tipo: TipoProblema
    rotulo: str
    modo: ModoAutomatico
    quantidade: Optional[int] = None  # chamados do tipo no histórico (None = não deu para ler o GLPI)
    abre: Optional[bool] = None       # com o modo e o histórico de agora, um alerta novo vira chamado?
    ultimo: Optional[GlpiChamadoParecido] = None  # chamado parecido mais recente feito pela equipe


class GlpiAutoRecente(BaseModel):
    notificacao_id: UUID
    titulo: str
    criado_em: datetime
    resolvido_em: Optional[datetime] = None
    glpi_chamado_id: int
    situacao: Optional[str] = None
    link: str


class GlpiAutomaticoResponse(BaseModel):
    customer_id: UUID
    glpi_entidade_id: Optional[int] = None
    ativo: bool
    desde: Optional[datetime] = None
    janela_dias: int
    minimo_chamados: int
    tipos: List[GlpiAutoTipo]
    historico_erro: Optional[str] = None
    recentes: List[GlpiAutoRecente] = []
    # Registro semanal do backup das configurações (rodada toda OK, no máximo 1 chamado a cada 7 dias)
    backup_ativo: bool = False
    backup_desde: Optional[datetime] = None
    backup_ultimo_em: Optional[datetime] = None
    backup_ultimo_id: Optional[int] = None
    backup_ultimo_link: Optional[str] = None


class GlpiAutomaticoRequest(BaseModel):
    ativo: bool
    tipos: Dict[TipoProblema, ModoAutomatico] = {}
    backup_ativo: Optional[bool] = None  # None = mantém


def _resposta_automatico(db: Session, cliente, renovar: bool = False) -> GlpiAutomaticoResponse:
    modos = glpi_automatico.modos_do_cliente(cliente)
    recentes = db.query(Notificacao).join(NVR, Notificacao.nvr_id == NVR.id).join(
        Machine, NVR.machine_id == Machine.id).filter(
        Machine.customer_id == cliente.id, Notificacao.conta_id == cliente.conta_id,
        Notificacao.glpi_chamado_id.isnot(None),
    ).order_by(Notificacao.criado_em.desc()).limit(20).all()
    resposta = GlpiAutomaticoResponse(
        customer_id=cliente.id, glpi_entidade_id=cliente.glpi_entidade_id, ativo=bool(cliente.glpi_auto_ativo),
        desde=cliente.glpi_auto_desde, janela_dias=glpi_automatico.JANELA_DIAS,
        minimo_chamados=glpi_automatico.MIN_CHAMADOS,
        tipos=[GlpiAutoTipo(tipo=t, rotulo=glpi_automatico.ROTULOS[t], modo=m) for t, m in modos.items()],
        recentes=[GlpiAutoRecente(notificacao_id=n.id, titulo=n.titulo, criado_em=n.criado_em,
                                  resolvido_em=n.resolvido_em, glpi_chamado_id=n.glpi_chamado_id,
                                  situacao=n.glpi_situacao, link=glpi.link_chamado(n.glpi_chamado_id))
                  for n in recentes],
        backup_ativo=bool(cliente.glpi_backup_ativo), backup_desde=cliente.glpi_backup_desde,
        backup_ultimo_em=cliente.glpi_backup_chamado_em, backup_ultimo_id=cliente.glpi_backup_chamado_id,
        backup_ultimo_link=glpi.link_chamado(cliente.glpi_backup_chamado_id) if cliente.glpi_backup_chamado_id else None,
    )
    entidade_id = cliente.glpi_entidade_id
    excluir = glpi_automatico.ids_automaticos(cliente)
    db.close()  # não segura conexão do pool enquanto espera o GLPI
    if entidade_id is None:
        return resposta
    try:
        analise = glpi_automatico.analisar_historico(entidade_id, renovar=renovar, excluir=excluir)
    except glpi.GlpiNaoConfigurado:
        resposta.historico_erro = "A integração com o GLPI não está configurada."
        return resposta
    except glpi.GlpiErro as e:
        resposta.historico_erro = str(e)
        return resposta
    def parecido(u: Optional[dict]) -> Optional[GlpiChamadoParecido]:
        if not u:
            return None
        return GlpiChamadoParecido(id=u["id"], titulo=u.get("titulo") or "", categoria=u.get("categoria"),
                                   tecnicos=(u.get("tecnicos") or []) + (u.get("grupos") or []),
                                   aberto_em=u.get("aberto_em"), link=u["link"])

    for item in resposta.tipos:
        a = analise[item.tipo]
        item.quantidade = a["quantidade"]
        item.abre = glpi_automatico.deve_abrir(item.modo, a)
        item.ultimo = parecido(a.get("ultimo"))
    return resposta


@router.get("/api/v1/clients/{customer_id}/glpi-automatico", response_model=GlpiAutomaticoResponse)
def obter_glpi_automatico(
    customer_id: UUID,
    atualizar: bool = Query(False, description="Relê o histórico do GLPI agora (senão vale a leitura dos últimos 30 min)"),
    db: Session = Depends(get_db),
    ctx: Contexto = Depends(exigir_equipe_plataforma),
):
    """Abertura automática de chamados do Cliente: chave, modo por tipo de problema, o que o histórico do GLPI ensina
    (quantos chamados de cada tipo, se um alerta novo abriria chamado, de qual chamado copia categoria e técnicos) e os
    últimos chamados ligados a alertas."""
    cliente = obter_cliente(db, ctx, customer_id)
    return _resposta_automatico(db, cliente, renovar=atualizar)


@router.put("/api/v1/clients/{customer_id}/glpi-automatico", response_model=GlpiAutomaticoResponse,
            dependencies=[operacao("glpi")])
def salvar_glpi_automatico(
    customer_id: UUID,
    body: GlpiAutomaticoRequest,
    db: Session = Depends(get_db),
    ctx: Contexto = Depends(exigir_equipe_plataforma),
):
    """Liga/desliga o chamado automático de câmera offline do Cliente e o modo (HISTORICO: só se a equipe já costuma
    abrir chamado de câmera; SEMPRE; NUNCA) e o registro semanal do backup (`backup_ativo`). Ligar vale dali em diante."""
    cliente = obter_cliente(db, ctx, customer_id)
    if (body.ativo or body.backup_ativo) and cliente.glpi_entidade_id is None:
        raise HTTPException(status_code=409, detail="Ligue este cliente a uma entidade do GLPI antes de ligar a abertura automática.")
    if body.backup_ativo is not None:
        if body.backup_ativo and not cliente.glpi_backup_ativo:
            cliente.glpi_backup_desde = datetime.utcnow()
        cliente.glpi_backup_ativo = body.backup_ativo
    if body.ativo and not cliente.glpi_auto_ativo:
        cliente.glpi_auto_desde = datetime.utcnow()
    cliente.glpi_auto_ativo = body.ativo
    modos = glpi_automatico.modos_do_cliente(cliente)
    modos.update(body.tipos)
    cliente.glpi_auto_tipos = dict(modos)  # objeto novo: o SQLAlchemy só detecta mudança em JSON por atribuição
    db.commit()
    logger.info("GLPI: abertura automática do Cliente %s %s (%s; backup %s) por %s", cliente.id,
                "ligada" if body.ativo else "desligada", modos, cliente.glpi_backup_ativo, ctx.feito_por)
    return _resposta_automatico(db, cliente)
