"""Contas (inquilinos): validade do plano e conta da plataforma."""
import logging
import math
from datetime import datetime, timedelta
from typing import Optional, Tuple
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import func
from sqlalchemy.orm import Session

from models import Conta, ContaRenovacao, Customer, Machine, Plano, Setting, Usuario
from services import senhas
from services.datas import para_utc_naive

logger = logging.getLogger("trilan.contas")

TIPOS_CONTA = ("INTEGRADOR", "CLIENTE_FINAL")
PAPEIS = ("SUPER_ADMIN", "ADMIN", "VISUALIZADOR", "LEITURA")
# Faixa de aviso no painel a partir de DIAS_AVISO; vermelha a partir de DIAS_CRITICO
DIAS_AVISO = 15
DIAS_CRITICO = 3
STATUS_BLOQUEIO = ("VENCIDA", "SUSPENSA")
# Settings: id da conta que recebe os dados anteriores ao multi-contas (conta da plataforma)
SETTING_CONTA_PLATAFORMA = "conta_plataforma_id"
NOME_CONTA_PLATAFORMA = "Trilan"
PLANOS_INICIAIS = (("Teste", 15), ("Mensal", 30), ("Trimestral", 90), ("Semestral", 180), ("Anual", 365))


def dias_restantes(expira_em: Optional[datetime], agora: datetime) -> Optional[int]:
    """Dias até o vencimento, arredondados para cima (1 = vence em até 24 h).
    Vencida: 0 nas primeiras 24 h depois do vencimento e negativo depois (-1, -2...)."""
    if expira_em is None:
        return None
    segundos = (expira_em - agora).total_seconds()
    if segundos > 0:
        return math.ceil(segundos / 86400)
    return -int(-segundos // 86400)


def status_da_conta(conta, agora: Optional[datetime] = None) -> Tuple[str, Optional[int]]:
    """(status, dias_restantes). Status: SUSPENSA, VITALICIA, VENCIDA, CRITICO, AVISO ou OK."""
    agora = agora or datetime.utcnow()
    dias = dias_restantes(conta.expira_em, agora)
    if not conta.ativo:
        return "SUSPENSA", dias
    if dias is None:
        return "VITALICIA", None
    if conta.expira_em <= agora:
        return "VENCIDA", dias
    if dias <= DIAS_CRITICO:
        return "CRITICO", dias
    if dias <= DIAS_AVISO:
        return "AVISO", dias
    return "OK", dias


def conta_bloqueada(conta, agora: Optional[datetime] = None) -> bool:
    """Conta vencida ou suspensa: painel só leitura e backups parados."""
    return status_da_conta(conta, agora)[0] in STATUS_BLOQUEIO


def obter_conta_plataforma_id(db: Session) -> Optional[UUID]:
    """Id da conta da plataforma (Settings), ou None se ausente/inválido."""
    row = db.query(Setting).filter(Setting.key == SETTING_CONTA_PLATAFORMA).first()
    if not row or not row.value:
        return None
    try:
        return UUID(row.value)
    except (ValueError, AttributeError, TypeError):
        return None


def garantir_conta_plataforma(db: Session) -> UUID:
    """Garante a conta da plataforma (INTEGRADOR, sem validade) e grava o id em Settings. Não faz commit."""
    conta_id = obter_conta_plataforma_id(db)
    if conta_id is not None and db.query(Conta.id).filter(Conta.id == conta_id).first():
        return conta_id
    conta = Conta(
        nome=NOME_CONTA_PLATAFORMA,
        tipo="INTEGRADOR",
        expira_em=None,
        avisos_enviados=[],
        observacoes="Conta da plataforma: recebe os dados anteriores ao multi-contas.",
    )
    db.add(conta)
    db.flush()
    row = db.query(Setting).filter(Setting.key == SETTING_CONTA_PLATAFORMA).first()
    if row:
        row.value = str(conta.id)
    else:
        db.add(Setting(key=SETTING_CONTA_PLATAFORMA, value=str(conta.id)))
    logger.info("Conta da plataforma criada: %s", conta.id)
    return conta.id


def rotulos_da_conta(conta) -> dict:
    """Rótulos da hierarquia conforme o tipo da conta."""
    tipo = getattr(conta, "tipo", None) if conta else None
    if tipo == "CLIENTE_FINAL":
        return {"grupo_singular": "Setor", "grupo_plural": "Setores"}
    return {"grupo_singular": "Cliente", "grupo_plural": "Clientes"}


def resumo_da_conta(conta, plataforma_id: Optional[UUID]) -> dict:
    """Dicionário com os campos de ContaResumo."""
    status, dias = status_da_conta(conta)
    plano_nome = conta.plano.nome if getattr(conta, "plano", None) else None
    return {
        "id": conta.id,
        "nome": conta.nome,
        "tipo": conta.tipo,
        "plano_nome": plano_nome,
        "expira_em": conta.expira_em,
        "dias_restantes": dias,
        "status": status,
        "bloqueada": status in STATUS_BLOQUEIO,
        "plataforma": (conta.id == plataforma_id) if plataforma_id else False,
    }


def contagens_por_conta(db: Session) -> dict[UUID, tuple[int, int, int]]:
    """Devolve {conta_id: (total_clientes, total_maquinas, total_usuarios)} para todas as contas."""
    res: dict[UUID, list[int]] = {}
    for posicao, modelo in enumerate((Customer, Machine, Usuario)):
        linhas = (
            db.query(modelo.conta_id, func.count(modelo.id))
            .filter(modelo.conta_id.isnot(None))
            .group_by(modelo.conta_id)
            .all()
        )
        for cid, cnt in linhas:
            if cid:
                res.setdefault(cid, [0, 0, 0])[posicao] = cnt

    return {cid: (vals[0], vals[1], vals[2]) for cid, vals in res.items()}


def renovar_conta(db: Session, conta: Conta, plano: Plano, feito_por: Optional[str] = None) -> ContaRenovacao:
    """Registra uma renovação de plano para a conta e estende sua validade. Não faz commit."""
    agora = datetime.utcnow()
    base = max(agora, conta.expira_em or agora)
    nova = base + timedelta(days=plano.duracao_dias)
    renovacao = ContaRenovacao(
        conta_id=conta.id,
        plano_id=plano.id,
        plano_nome=plano.nome,
        dias=plano.duracao_dias,
        expira_em_anterior=conta.expira_em,
        expira_em_nova=nova,
        feito_por=feito_por,
    )
    db.add(renovacao)
    conta.expira_em = nova
    conta.plano_id = plano.id
    conta.avisos_enviados = []
    return renovacao


def ajustar_validade(db: Session, conta: Conta, nova: datetime, feito_por: Optional[str] = None) -> ContaRenovacao:
    """Ajusta manualmente a validade da conta. Não faz commit."""
    nova = para_utc_naive(nova)
    agora = datetime.utcnow()
    dias = round((nova - (conta.expira_em or agora)).total_seconds() / 86400)
    renovacao = ContaRenovacao(
        conta_id=conta.id,
        plano_id=None,
        plano_nome="Ajuste manual",
        dias=dias,
        expira_em_anterior=conta.expira_em,
        expira_em_nova=nova,
        feito_por=feito_por,
    )
    db.add(renovacao)
    conta.expira_em = nova
    conta.avisos_enviados = []
    return renovacao


def maquina_bloqueada(machine) -> bool:
    """A conta da máquina está vencida ou suspensa (backups parados)."""
    return machine.conta is not None and conta_bloqueada(machine.conta)


def atualizar_credenciais_usuario(
    db: Session,
    usuario: Usuario,
    *,
    email_informado: bool,
    novo_email: Optional[str],
    redefinir_senha: bool = False,
) -> Tuple[bool, Optional[str]]:
    """Atualiza o e-mail e/ou redefine a senha de um usuário. Devolve (alguma credencial mudou, senha gerada).

    Redefinir a senha ou trocar o e-mail gera uma senha provisória aleatória (`senhas.gerar_senha_provisoria`), que
    o usuário troca no próximo login (Usuario.senha_provisoria). Quem chama mostra a senha uma vez e a manda por
    e-mail (`services.senha_provisoria`). Antes de 17/12/2026 a troca de e-mail aplicava a senha fixa "senha12345".
    """
    mudou_email = False
    mudou_seguranca = False

    if email_informado:
        email_limpo = (novo_email or "").strip().lower()
        if not email_limpo:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Informe um e-mail válido.",
            )
        if email_limpo != usuario.email:
            if db.query(Usuario.id).filter(Usuario.email == email_limpo, Usuario.id != usuario.id).first():
                raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="E-mail já cadastrado.")
            usuario.email = email_limpo
            mudou_email = True
            mudou_seguranca = True

    senha_gerada = None
    if redefinir_senha or mudou_email:
        senha_gerada = aplicar_senha_provisoria(usuario)
        mudou_seguranca = True

    return mudou_seguranca, senha_gerada


def aplicar_senha_provisoria(usuario: Usuario) -> str:
    """Gera a senha provisória, grava o hash e marca a troca obrigatória. Devolve a senha (mostrar uma vez só)."""
    senha = senhas.gerar_senha_provisoria()
    usuario.senha_hash = senhas.gerar_hash(senha)
    usuario.senha_provisoria = True
    return senha

