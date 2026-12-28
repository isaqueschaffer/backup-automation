"""Rotas administrativas de Contas (inquilinos), Planos e Super Admins (só SUPER_ADMIN)."""
from typing import List, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from auth import Contexto, exigir_super_admin
from database import get_db
from models import NVR, Conta, Customer, Machine, Notificacao, Plano, Secao, Usuario
from schemas import (
    ContaCreate,
    ContaCriadaResponse,
    ContaDetalheResponse,
    ContaResponse,
    ContaUpdate,
    GrupoOperacaoResponse,
    MoverContaRequest,
    PlanoCreate,
    PlanoResponse,
    PlanoUpdate,
    RenovarRequest,
    SuperAdminCreate,
    SuperAdminUpdate,
    UsuarioCriadoResponse,
    UsuarioResponse,
)
from routers.conta import montar_conta_detalhe as _montar_conta_detalhe, resposta_com_senha
from services.senha_provisoria import enviar_senha_provisoria
from services.permissoes import GRUPOS_BLOQUEADOS_DE_INICIO, GRUPOS_OPERACAO
from services.contas import (
    ajustar_validade,
    aplicar_senha_provisoria,
    atualizar_credenciais_usuario,
    contagens_por_conta,
    obter_conta_plataforma_id,
    renovar_conta,
    resumo_da_conta,
)

router = APIRouter(prefix="/api/v1/admin", tags=["Contas"])


def _conta_ou_404(db: Session, id: UUID) -> Conta:
    """Conta pelo id (rotas do super admin: qualquer conta); inexistente = 404."""
    conta = db.query(Conta).filter(Conta.id == id).first()
    if not conta:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conta não encontrada.")
    return conta


def _plano_ativo_ou_422(db: Session, plano_id: UUID) -> Plano:
    """Plano ativo pelo id; inexistente ou inativo = 422."""
    plano = db.query(Plano).filter(Plano.id == plano_id, Plano.ativo == True).first()  # noqa: E712
    if not plano:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Plano inválido.")
    return plano


def _recusar_conta_plataforma(conta: Conta, plataforma_id, detail: str) -> None:
    """409 com `detail` se for a conta da plataforma (sem validade e sem suspensão)."""
    if conta.id == plataforma_id:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=detail)


def _email_livre(db: Session, email: str) -> None:
    """409 se o e-mail já for de algum usuário (de qualquer conta)."""
    if db.query(Usuario.id).filter(Usuario.email == email).first():
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="E-mail já cadastrado.")


# ─── Planos ───────────────────────────────────────────────────────────────────

@router.get("/planos", response_model=List[PlanoResponse])
def listar_planos(
    ctx: Contexto = Depends(exigir_super_admin),
    db: Session = Depends(get_db),
):
    """Só administrador da plataforma: lista os planos (limites de máquinas, equipamentos e usuários)."""
    return db.query(Plano).order_by(Plano.duracao_dias.asc()).all()


@router.post("/planos", status_code=status.HTTP_201_CREATED, response_model=PlanoResponse)
def criar_plano(
    body: PlanoCreate,
    ctx: Contexto = Depends(exigir_super_admin),
    db: Session = Depends(get_db),
):
    """Só administrador da plataforma: cria um plano."""
    ja_existe = db.query(Plano).filter(func.lower(Plano.nome) == body.nome.lower()).first()
    if ja_existe:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Já existe um plano com esse nome.",
        )
    plano = Plano(nome=body.nome, duracao_dias=body.duracao_dias)
    db.add(plano)
    db.commit()
    db.refresh(plano)
    return plano


@router.put("/planos/{id}", response_model=PlanoResponse)
def atualizar_plano(
    id: UUID,
    body: PlanoUpdate,
    ctx: Contexto = Depends(exigir_super_admin),
    db: Session = Depends(get_db),
):
    """Só administrador da plataforma: altera um plano."""
    plano = db.query(Plano).filter(Plano.id == id).first()
    if not plano:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Plano não encontrado.")

    if body.nome is not None:
        conflito = (
            db.query(Plano)
            .filter(Plano.id != id, func.lower(Plano.nome) == body.nome.lower())
            .first()
        )
        if conflito:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Já existe um plano com esse nome.",
            )

    if "nome" in body.model_fields_set and body.nome is not None:
        plano.nome = body.nome
    if "duracao_dias" in body.model_fields_set and body.duracao_dias is not None:
        plano.duracao_dias = body.duracao_dias
    if "ativo" in body.model_fields_set and body.ativo is not None:
        plano.ativo = body.ativo

    db.commit()
    db.refresh(plano)
    return plano


# ─── Contas ───────────────────────────────────────────────────────────────────

@router.get("/operacoes", response_model=List[GrupoOperacaoResponse])
def listar_grupos_operacao(ctx: Contexto = Depends(exigir_super_admin)):
    """Só administrador da plataforma: os grupos de operação que podem ser liberados ou bloqueados em cada conta
    (campo `operacoes_bloqueadas` de PUT /admin/contas/{id})."""
    return [{"chave": k, "rotulo": r, "descricao": d} for k, (r, d) in GRUPOS_OPERACAO.items()]


@router.get("/contas", response_model=List[ContaResponse])
def listar_contas(
    ctx: Contexto = Depends(exigir_super_admin),
    db: Session = Depends(get_db),
):
    """Só administrador da plataforma: lista as contas (integradores e clientes finais) com plano, validade e
    uso. Use o id em contexto_conta_id para agir numa conta."""
    plataforma_id = obter_conta_plataforma_id(db)
    contagens = contagens_por_conta(db)
    contas = db.query(Conta).order_by(Conta.nome.asc()).all()
    resultado = []
    for c in contas:
        resumo = resumo_da_conta(c, plataforma_id)
        cli, mac, usr = contagens.get(c.id, (0, 0, 0))
        resultado.append(ContaResponse(
            **resumo,
            documento=c.documento,
            email_contato=c.email_contato,
            telefone=c.telefone,
            observacoes=c.observacoes,
            plano_id=c.plano_id,
            ativo=c.ativo,
            criado_em=c.criado_em,
            total_clientes=cli,
            total_maquinas=mac,
            total_usuarios=usr,
        ))
    return resultado


@router.post("/contas", status_code=status.HTTP_201_CREATED, response_model=ContaCriadaResponse)
def criar_conta(
    body: ContaCreate,
    ctx: Contexto = Depends(exigir_super_admin),
    db: Session = Depends(get_db),
):
    """Só administrador da plataforma: cria uma conta."""
    plano = _plano_ativo_ou_422(db, body.plano_id)
    email_admin = body.admin.email.strip().lower()
    _email_livre(db, email_admin)

    conta = Conta(
        nome=body.nome,
        tipo=body.tipo,
        documento=body.documento,
        email_contato=body.email_contato,
        telefone=body.telefone,
        observacoes=body.observacoes,
        plano_id=body.plano_id,
        expira_em=None,
        avisos_enviados=[],
        operacoes_bloqueadas=list(GRUPOS_BLOQUEADOS_DE_INICIO),
    )
    db.add(conta)
    db.flush()

    renovar_conta(db, conta, plano, feito_por=ctx.feito_por)

    usuario = Usuario(
        nome=body.admin.nome,
        email=email_admin,
        senha_hash="",
        papel="ADMIN",
        conta_id=conta.id,
        ativo=True,
    )
    senha = aplicar_senha_provisoria(usuario)
    db.add(usuario)
    db.commit()
    db.refresh(conta)

    plataforma_id = obter_conta_plataforma_id(db)
    detalhe = _montar_conta_detalhe(conta, db, plataforma_id)
    return ContaCriadaResponse(
        **detalhe.model_dump(),
        admin_senha_gerada=senha,
        admin_email_enviado=enviar_senha_provisoria(db, usuario, senha, "novo"),
    )


@router.get("/contas/{id}", response_model=ContaDetalheResponse)
def obter_conta(
    id: UUID,
    ctx: Contexto = Depends(exigir_super_admin),
    db: Session = Depends(get_db),
):
    """Só administrador da plataforma: detalhes de uma conta."""
    conta = _conta_ou_404(db, id)
    plataforma_id = obter_conta_plataforma_id(db)
    return _montar_conta_detalhe(conta, db, plataforma_id)


@router.put("/contas/{id}", response_model=ContaDetalheResponse)
def atualizar_conta(
    id: UUID,
    body: ContaUpdate,
    ctx: Contexto = Depends(exigir_super_admin),
    db: Session = Depends(get_db),
):
    """Só administrador da plataforma: altera uma conta."""
    conta = _conta_ou_404(db, id)

    plataforma_id = obter_conta_plataforma_id(db)

    if "expira_em" in body.model_fields_set:
        _recusar_conta_plataforma(conta, plataforma_id, "A conta da plataforma não tem validade.")
        if body.expira_em is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Informe a data de validade.",
            )
        ajustar_validade(db, conta, body.expira_em, feito_por=ctx.feito_por)

    if "nome" in body.model_fields_set and body.nome is not None:
        conta.nome = body.nome
    if "tipo" in body.model_fields_set and body.tipo is not None:
        conta.tipo = body.tipo
    if "documento" in body.model_fields_set:
        conta.documento = body.documento
    if "email_contato" in body.model_fields_set:
        conta.email_contato = body.email_contato
    if "telefone" in body.model_fields_set:
        conta.telefone = body.telefone
    if "observacoes" in body.model_fields_set:
        conta.observacoes = body.observacoes
    if body.operacoes_bloqueadas:
        _recusar_conta_plataforma(conta, plataforma_id, "A conta da plataforma tem todas as operações liberadas.")
    if body.operacoes_bloqueadas is not None:
        conta.operacoes_bloqueadas = body.operacoes_bloqueadas

    db.commit()
    db.refresh(conta)
    return _montar_conta_detalhe(conta, db, plataforma_id)


@router.post("/contas/{id}/renovar", response_model=ContaDetalheResponse)
def renovar_plano_conta(
    id: UUID,
    body: RenovarRequest,
    ctx: Contexto = Depends(exigir_super_admin),
    db: Session = Depends(get_db),
):
    """Só administrador da plataforma: renova a validade do plano de uma conta."""
    conta = _conta_ou_404(db, id)

    plataforma_id = obter_conta_plataforma_id(db)
    _recusar_conta_plataforma(conta, plataforma_id, "A conta da plataforma não tem validade.")
    plano = _plano_ativo_ou_422(db, body.plano_id)

    renovar_conta(db, conta, plano, feito_por=ctx.feito_por)
    db.commit()
    db.refresh(conta)
    return _montar_conta_detalhe(conta, db, plataforma_id)


@router.post("/contas/{id}/suspender", response_model=ContaDetalheResponse)
def suspender_conta(
    id: UUID,
    ctx: Contexto = Depends(exigir_super_admin),
    db: Session = Depends(get_db),
):
    """Só administrador da plataforma: suspende uma conta (ela fica somente leitura)."""
    conta = _conta_ou_404(db, id)

    plataforma_id = obter_conta_plataforma_id(db)
    _recusar_conta_plataforma(conta, plataforma_id, "A conta da plataforma não pode ser suspensa.")

    conta.ativo = False
    db.commit()
    db.refresh(conta)
    return _montar_conta_detalhe(conta, db, plataforma_id)


@router.post("/contas/{id}/reativar", response_model=ContaDetalheResponse)
def reativar_conta(
    id: UUID,
    ctx: Contexto = Depends(exigir_super_admin),
    db: Session = Depends(get_db),
):
    """Só administrador da plataforma: reativa uma conta suspensa."""
    conta = _conta_ou_404(db, id)

    plataforma_id = obter_conta_plataforma_id(db)
    _recusar_conta_plataforma(conta, plataforma_id, "A conta da plataforma não pode ser suspensa.")

    conta.ativo = True
    db.commit()
    db.refresh(conta)
    return _montar_conta_detalhe(conta, db, plataforma_id)


@router.delete("/contas/{id}")
def excluir_conta(
    id: UUID,
    mover_para: Optional[UUID] = Query(
        None,
        description="Conta que recebe os Clientes e as máquinas antes da exclusão. Obrigatória quando a conta tem "
                    "Clientes ou máquinas.",
    ),
    ctx: Contexto = Depends(exigir_super_admin),
    db: Session = Depends(get_db),
):
    """Só administrador da plataforma: exclui uma conta e os usuários dela (a conta da plataforma, nunca). Com
    Clientes ou máquinas, `mover_para` é obrigatório: eles passam para essa conta (com equipamentos, backups e alertas
    em aberto) e só então a conta é excluída; sem ele, 409 com as contagens."""
    conta = _conta_ou_404(db, id)
    plataforma_id = obter_conta_plataforma_id(db)
    _recusar_conta_plataforma(conta, plataforma_id, "A conta da plataforma não pode ser excluída.")

    clientes = db.query(Customer).filter(Customer.conta_id == conta.id).all()
    maquinas = db.query(Machine).filter(Machine.conta_id == conta.id).all()
    if clientes or maquinas:
        if mover_para is None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"A conta tem {len(clientes)} Cliente(s) e {len(maquinas)} máquina(s): escolha outra conta "
                       "para movê-los antes de excluir.",
            )
        if mover_para == conta.id:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Escolha uma conta diferente da que será excluída.",
            )
        destino = db.query(Conta).filter(Conta.id == mover_para).first()
        if not destino:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conta de destino não encontrada.")
        if any(c.queue_active for c in clientes):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Aguarde a fila de backup dos Clientes terminar.",
            )
        for c in clientes:
            c.conta_id = destino.id
        ids_maquinas = [m.id for m in maquinas]
        for m in maquinas:
            m.conta_id = destino.id
        db.query(Secao).filter(Secao.conta_id == conta.id).update({Secao.conta_id: destino.id}, synchronize_session=False)
        if ids_maquinas:
            # Os alertas das máquinas vão junto; sem isso sumiriam com a conta (CASCADE)
            ids_equipamentos = db.query(NVR.id).filter(NVR.machine_id.in_(ids_maquinas))
            db.query(Notificacao).filter(
                Notificacao.conta_id == conta.id,
                or_(Notificacao.machine_id.in_(ids_maquinas), Notificacao.nvr_id.in_(ids_equipamentos)),
            ).update({Notificacao.conta_id: destino.id}, synchronize_session=False)

    # Usuários antes da conta: sem cascade no ORM, ele tentaria anular conta_id (barrado pelo CHECK do papel)
    usuarios = list(conta.usuarios)
    for u in usuarios:
        db.delete(u)
    db.flush()
    db.delete(conta)
    db.commit()
    return {
        "status": "ok",
        "clientes_movidos": len(clientes),
        "maquinas_movidas": len(maquinas),
        "usuarios_excluidos": len(usuarios),
    }


# ─── Usuários ─────────────────────────────────────────────────────────────────

@router.delete("/usuarios/{id}")
def excluir_usuario(
    id: UUID,
    ctx: Contexto = Depends(exigir_super_admin),
    db: Session = Depends(get_db),
):
    """Só administrador da plataforma: exclui um usuário de qualquer conta ou outro administrador da plataforma.
    Recusa o próprio usuário, o último administrador da plataforma ativo e o último administrador ativo de uma conta
    (promova outro antes, ou exclua a conta)."""
    usuario = db.query(Usuario).filter(Usuario.id == id).first()
    if not usuario:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Usuário não encontrado.")
    if usuario.id == ctx.usuario_id:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Você não pode excluir o próprio usuário.")

    if usuario.ativo and usuario.papel in ("SUPER_ADMIN", "ADMIN"):
        restantes = db.query(Usuario).filter(
            Usuario.papel == usuario.papel,
            Usuario.conta_id == usuario.conta_id if usuario.conta_id else Usuario.conta_id.is_(None),
            Usuario.ativo == True,  # noqa: E712
            Usuario.id != usuario.id,
        ).count()
        if restantes == 0:
            detail = (
                "É preciso manter pelo menos um administrador da plataforma ativo."
                if usuario.papel == "SUPER_ADMIN"
                else "A conta precisa de pelo menos um administrador ativo: promova outro usuário antes, ou exclua a conta."
            )
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=detail)

    db.delete(usuario)
    db.commit()
    return {"status": "ok"}


# ─── Clientes ─────────────────────────────────────────────────────────────────

@router.post("/clientes/{customer_id}/mover-conta")
def mover_cliente_de_conta(
    customer_id: UUID,
    body: MoverContaRequest,
    ctx: Contexto = Depends(exigir_super_admin),
    db: Session = Depends(get_db),
):
    """Só administrador da plataforma: move um Cliente (com as máquinas) para outra conta."""
    customer = db.query(Customer).filter(Customer.id == customer_id).first()
    if not customer:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Cliente não encontrado.",
        )

    conta_destino = db.query(Conta).filter(Conta.id == body.conta_id).first()
    if not conta_destino:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Conta não encontrada",
        )

    if customer.queue_active:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Aguarde a fila de backup do Cliente terminar.",
        )

    customer.conta_id = conta_destino.id
    for machine in customer.machines:
        machine.conta_id = conta_destino.id
    db.query(Secao).filter(Secao.customer_id == customer.id).update(
        {Secao.conta_id: conta_destino.id}, synchronize_session=False)

    db.commit()
    return {"status": "ok", "maquinas_movidas": len(customer.machines)}


# ─── Super Admins ─────────────────────────────────────────────────────────────

@router.get("/super-admins", response_model=List[UsuarioResponse])
def listar_super_admins(
    ctx: Contexto = Depends(exigir_super_admin),
    db: Session = Depends(get_db),
):
    """Só administrador da plataforma: lista os administradores da plataforma."""
    return db.query(Usuario).filter(Usuario.papel == "SUPER_ADMIN").order_by(Usuario.nome.asc()).all()


@router.post("/super-admins", status_code=status.HTTP_201_CREATED, response_model=UsuarioCriadoResponse)
def criar_super_admin(
    body: SuperAdminCreate,
    ctx: Contexto = Depends(exigir_super_admin),
    db: Session = Depends(get_db),
):
    """Só administrador da plataforma: cria um administrador da plataforma."""
    email = body.email.strip().lower()
    _email_livre(db, email)

    usuario = Usuario(
        nome=body.nome,
        email=email,
        senha_hash="",
        papel="SUPER_ADMIN",
        conta_id=None,
        ativo=True,
    )
    senha = aplicar_senha_provisoria(usuario)
    db.add(usuario)
    db.commit()
    db.refresh(usuario)
    return resposta_com_senha(db, usuario, senha, "novo")


@router.put("/super-admins/{id}", response_model=UsuarioCriadoResponse)
def atualizar_super_admin(
    id: UUID,
    body: SuperAdminUpdate,
    ctx: Contexto = Depends(exigir_super_admin),
    db: Session = Depends(get_db),
):
    """Só administrador da plataforma: altera um administrador da plataforma."""
    usuario = db.query(Usuario).filter(Usuario.id == id, Usuario.papel == "SUPER_ADMIN").first()
    if not usuario:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Usuário não encontrado.",
        )

    if body.ativo is False and usuario.id == ctx.usuario_id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Você não pode desativar o próprio usuário.",
        )

    email_antes = usuario.email
    mudou_seguranca, senha = atualizar_credenciais_usuario(
        db,
        usuario,
        email_informado="email" in body.model_fields_set,
        novo_email=body.email,
        redefinir_senha=body.redefinir_senha,
    )

    if body.ativo is not None and body.ativo != usuario.ativo:
        usuario.ativo = body.ativo
        mudou_seguranca = True

    if mudou_seguranca:
        usuario.token_versao += 1

    if "nome" in body.model_fields_set and body.nome is not None:
        usuario.nome = body.nome

    db.commit()
    db.refresh(usuario)
    return resposta_com_senha(db, usuario, senha, "email" if usuario.email != email_antes else "redefinida")
