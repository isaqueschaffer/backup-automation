"""Seções de cada Cliente/Setor (ex.: "Bloco A" com ONUs de uma OLT e câmeras de um gravador), usadas pelo componente
"Seções" dos dashboards. Criar, alterar e apagar: super admin e, com o grupo liberado na conta, o administrador e o
VISUALIZADOR com "Pode editar as seções"; os demais só veem. Regras em services/secoes.py."""
from dataclasses import dataclass
from datetime import datetime
from typing import Dict, List, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func
from sqlalchemy.orm import Session

from auth import Contexto, get_contexto, get_contexto_secoes, operacao
from database import get_db
from models import NVR, Customer, Machine, Secao
from services.agent_logs import registrar_alteracao
from services.escopo import (
    conta_para_criacao, filtrar_maquinas, filtrar_por_conta, maquina_permitida, maquinas_visiveis, obter_cliente,
)
from services.secoes import (
    LIMITE_OBJETOS_SECAO,
    LIMITE_SECOES_CLIENTE,
    TIPOS_COM_SECOES,
    equipamento_da_referencia,
    objeto_sem_dados,
    objetos_do_equipamento,
    referencia,
)

router = APIRouter(prefix="/api/v1/secoes", tags=["Seções"])


class SecaoEntrada(BaseModel):
    nome: str
    # Cada objeto como veio em `objetos[].chave` da listagem: "<id do equipamento>/<chave>"
    objetos: List[str] = Field(default_factory=list, max_length=LIMITE_OBJETOS_SECAO)

    @field_validator("nome")
    @classmethod
    def _nome(cls, v: str) -> str:
        v = (v or "").strip()
        if not v:
            raise ValueError("Dê um nome à seção.")
        if len(v) > 80:
            raise ValueError("O nome da seção pode ter no máximo 80 caracteres.")
        return v

    @field_validator("objetos")
    @classmethod
    def _objetos(cls, v: List[str]) -> List[str]:
        return list(dict.fromkeys(s for s in (str(x).strip()[:350] for x in v) if s))


class SecaoNova(SecaoEntrada):
    cliente_id: Optional[UUID] = None  # sem ele: seção das máquinas sem Cliente/Setor


class SecaoResposta(BaseModel):
    id: UUID
    nome: str
    objetos: List[str]
    ordem: int
    # Quantos objetos dela são de máquinas que o usuário não vê: ficam como estão ao salvar e impedem de apagar
    ocultos: int = 0


class EquipamentoDasSecoes(BaseModel):
    id: UUID
    nome: str
    tipo: str
    maquina: str


class ObjetoSecao(BaseModel):
    chave: str
    equipamento_id: UUID
    tipo: str
    nome: str
    grupo: str
    estado: str
    nivel: str
    detalhe: Optional[str] = None


class SecoesDoCliente(BaseModel):
    cliente_id: Optional[UUID] = None
    cliente: Optional[str] = None
    secoes: List[SecaoResposta]
    equipamentos: List[EquipamentoDasSecoes]
    objetos: List[ObjetoSecao]  # o que os equipamentos reportam hoje, para escolher


class ClienteComSecoes(BaseModel):
    cliente_id: Optional[UUID] = None  # null = máquinas sem Cliente/Setor
    nome: Optional[str] = None
    secoes: int


@dataclass
class _Escopo:
    conta_id: UUID
    cliente: Optional[Customer]
    maquinas: List[Machine]  # só as que o usuário vê
    maquinas_ocultas: List[Machine]  # as outras do mesmo Cliente (vazio para quem vê todas)

    @property
    def ids_equipamentos(self) -> set:
        return {str(e.id) for m in self.maquinas for e in m.equipamentos}

    def objetos_ocultos(self, secao: Secao) -> List[str]:
        """Objetos da seção que são de máquinas que o usuário não vê."""
        ids = {str(e.id) for m in self.maquinas_ocultas for e in m.equipamentos}
        return [ref for ref in secao.objetos or [] if equipamento_da_referencia(ref) in ids]

    def mostra(self, secao: Secao, ctx: Contexto) -> bool:
        """Quem não vê todas as máquinas do Cliente não vê a seção que só tem objetos das outras."""
        if ctx.maquinas_permitidas is None:
            return True
        ids = self.ids_equipamentos
        return any(equipamento_da_referencia(ref) in ids for ref in secao.objetos) if secao.objetos else bool(self.maquinas)


def _escopo(db: Session, ctx: Contexto, cliente_id: Optional[UUID]) -> _Escopo:
    """Cliente/Setor (404 se o usuário não o vê) ou, sem id, as máquinas da conta que estão sem Cliente."""
    if cliente_id is not None:
        cliente = obter_cliente(db, ctx, cliente_id)
        conta_id, todas = cliente.conta_id, cliente.machines
    else:
        cliente, conta_id = None, conta_para_criacao(db, ctx)
        todas = db.query(Machine).filter(Machine.conta_id == conta_id, Machine.customer_id.is_(None)).order_by(Machine.name).all()
    return _Escopo(conta_id, cliente, maquinas_visiveis(ctx, todas), [m for m in todas if not maquina_permitida(ctx, m.id)])


def _secoes(db: Session, escopo: _Escopo):
    return db.query(Secao).filter(Secao.conta_id == escopo.conta_id,
                                  Secao.customer_id == (escopo.cliente.id if escopo.cliente else None))


def _secao(db: Session, ctx: Contexto, secao_id: UUID) -> tuple:
    """(seção, escopo dela); 404 se é de outra conta, de um Cliente ou só de máquinas que o usuário não vê."""
    secao = filtrar_por_conta(db.query(Secao).filter(Secao.id == secao_id), Secao.conta_id, ctx).first()
    escopo = _escopo(db, ctx, secao.customer_id) if secao else None
    if not secao or not escopo.mostra(secao, ctx):
        raise HTTPException(status_code=404, detail="Seção não encontrada")
    return secao, escopo


def _conferir_objetos(escopo: _Escopo, objetos: List[str]) -> None:
    ids = escopo.ids_equipamentos
    if any("/" not in ref or equipamento_da_referencia(ref) not in ids for ref in objetos):
        raise HTTPException(status_code=422, detail="A seção só pode ter objetos dos equipamentos deste Cliente/Setor. "
                                                    "Atualize a página e escolha de novo.")


def _registrar(db: Session, ctx: Contexto, escopo: _Escopo, objetos: List[str], mensagem: str) -> None:
    """Auditoria: o evento é sempre de uma máquina; fica na primeira que tem objeto na seção (ou na primeira do
    Cliente). Sem máquina nenhuma, não há onde registrar."""
    ids = {equipamento_da_referencia(ref) for ref in objetos}
    maquina = next((m for m in escopo.maquinas if any(str(e.id) in ids for e in m.equipamentos)),
                   escopo.maquinas[0] if escopo.maquinas else None)
    if maquina is not None:
        onde = f"em '{escopo.cliente.name}'" if escopo.cliente else "nas máquinas sem Cliente/Setor"
        registrar_alteracao(db, maquina.id, ctx.feito_por, f"{mensagem} {onde}.")


def _resposta(s: Secao, escopo: _Escopo) -> SecaoResposta:
    ids = escopo.ids_equipamentos
    return SecaoResposta(id=s.id, nome=s.nome, ordem=s.ordem or 0,
                         objetos=[ref for ref in s.objetos or [] if equipamento_da_referencia(ref) in ids],
                         ocultos=len(escopo.objetos_ocultos(s)))


@router.get("/clientes", response_model=List[ClienteComSecoes])
def listar_clientes_das_secoes(db: Session = Depends(get_db), ctx: Contexto = Depends(get_contexto)):
    """Clientes/Setores que podem ter seções (têm OLT, gravador, antena, PABX... ou já têm seção) e quantas têm."""
    maquinas = filtrar_maquinas(filtrar_por_conta(
        db.query(Machine.customer_id, Customer.name).select_from(Machine)
        .outerjoin(Customer, Customer.id == Machine.customer_id),
        Machine.conta_id, ctx), Machine.id, ctx)
    nomes = dict(maquinas.distinct().all())
    com_equipamento = {c for c, _ in maquinas.join(NVR, NVR.machine_id == Machine.id).filter(
        func.upper(func.coalesce(NVR.tipo, "NVR")).in_(TIPOS_COM_SECOES)).distinct()}
    contagem: Dict[Optional[UUID], int] = dict(
        filtrar_por_conta(db.query(Secao.customer_id, func.count(Secao.id)), Secao.conta_id, ctx)
        .group_by(Secao.customer_id).all())
    saida = [{"cliente_id": c, "nome": nome, "secoes": contagem.get(c, 0)}
             for c, nome in nomes.items() if c in com_equipamento or contagem.get(c)]
    return sorted(saida, key=lambda x: (x["cliente_id"] is None, (x["nome"] or "").lower()))


@router.get("", response_model=SecoesDoCliente)
def listar_secoes(cliente_id: Optional[UUID] = None, db: Session = Depends(get_db),
                  ctx: Contexto = Depends(get_contexto)):
    """Seções de um Cliente/Setor (sem `cliente_id`: das máquinas sem Cliente) e os objetos que os equipamentos dele
    reportam hoje (ONUs, câmeras, antenas, ramais...), para escolher."""
    escopo = _escopo(db, ctx, cliente_id)
    secoes = [_resposta(s, escopo) for s in _secoes(db, escopo).order_by(Secao.ordem, Secao.nome) if escopo.mostra(s, ctx)]
    nas_secoes: Dict[str, dict] = {}
    for r in secoes:
        for ref in r.objetos:
            nas_secoes.setdefault(equipamento_da_referencia(ref), {})[ref.split("/", 1)[1]] = True

    agora = datetime.utcnow()
    equipamentos, objetos = [], []
    for m in escopo.maquinas:
        for e in sorted(m.equipamentos, key=lambda e: (e.name or "").lower()):
            tipo = (e.tipo or "NVR").upper()
            if tipo not in TIPOS_COM_SECOES:
                continue
            atuais = objetos_do_equipamento(e, agora) if m.active and e.active else []
            chaves = {o["chave"] for o in atuais}
            # O que está numa seção e não é mais reportado continua na lista, para poder tirar
            atuais += [objeto_sem_dados(c) for c in nas_secoes.get(str(e.id), {}) if c not in chaves]
            if not atuais:
                continue
            equipamentos.append({"id": e.id, "nome": e.name, "tipo": tipo, "maquina": m.name})
            for o in atuais:
                campos = {k: o[k] for k in ("tipo", "nome", "grupo", "estado", "nivel", "detalhe")}
                objetos.append({"chave": referencia(e.id, o["chave"]), "equipamento_id": e.id, **campos})
    return {"cliente_id": escopo.cliente.id if escopo.cliente else None,
            "cliente": escopo.cliente.name if escopo.cliente else None,
            "secoes": secoes, "equipamentos": equipamentos, "objetos": objetos}


@router.post("", response_model=SecaoResposta, status_code=status.HTTP_201_CREATED,
             dependencies=[operacao("secoes", get_contexto_secoes)])
def criar_secao(body: SecaoNova, db: Session = Depends(get_db), ctx: Contexto = Depends(get_contexto_secoes)):
    """Cria uma seção no Cliente/Setor, com objetos de um ou mais equipamentos dele."""
    escopo = _escopo(db, ctx, body.cliente_id)
    if ctx.maquinas_permitidas is not None and not escopo.maquinas:
        raise HTTPException(status_code=404, detail="Seu usuário não vê nenhuma máquina sem Cliente/Setor.")
    _conferir_objetos(escopo, body.objetos)
    ordens = [o or 0 for (o,) in _secoes(db, escopo).with_entities(Secao.ordem)]
    if len(ordens) >= LIMITE_SECOES_CLIENTE:
        raise HTTPException(status_code=422, detail=f"Já existem {LIMITE_SECOES_CLIENTE} seções aqui, que é o máximo.")
    secao = Secao(conta_id=escopo.conta_id, customer_id=body.cliente_id, nome=body.nome, objetos=body.objetos,
                  ordem=max(ordens, default=0) + 1)
    db.add(secao)
    _registrar(db, ctx, escopo, body.objetos, f"criou a seção '{body.nome}' ({len(body.objetos)} objeto(s))")
    db.commit()
    db.refresh(secao)
    return _resposta(secao, escopo)


@router.put("/{secao_id}", response_model=SecaoResposta, dependencies=[operacao("secoes", get_contexto_secoes)])
def atualizar_secao(secao_id: UUID, body: SecaoEntrada, db: Session = Depends(get_db),
                    ctx: Contexto = Depends(get_contexto_secoes)):
    """Altera o nome e os objetos de uma seção: a lista enviada substitui a anterior, menos os objetos de máquinas que o
    usuário não vê, que continuam nela."""
    secao, escopo = _secao(db, ctx, secao_id)
    _conferir_objetos(escopo, body.objetos)
    objetos = body.objetos + escopo.objetos_ocultos(secao)
    if len(objetos) > LIMITE_OBJETOS_SECAO:
        raise HTTPException(status_code=422, detail=f"A seção pode ter no máximo {LIMITE_OBJETOS_SECAO} objetos.")
    nome_antes = secao.nome
    secao.nome = body.nome
    secao.objetos = objetos
    _registrar(db, ctx, escopo, body.objetos,
               f"alterou a seção '{body.nome}'" + (f" (antes '{nome_antes}')" if nome_antes != body.nome else "")
               + f" ({len(objetos)} objeto(s))")
    db.commit()
    db.refresh(secao)
    return _resposta(secao, escopo)


@router.delete("/{secao_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[operacao("secoes", get_contexto_secoes)])
def apagar_secao(secao_id: UUID, db: Session = Depends(get_db), ctx: Contexto = Depends(get_contexto_secoes)):
    """Apaga uma seção (os componentes dos dashboards deixam de mostrá-la)."""
    secao, escopo = _secao(db, ctx, secao_id)
    if escopo.objetos_ocultos(secao):
        raise HTTPException(status_code=403, detail="Esta seção também tem objetos de máquinas que você não vê. "
                                                    "Peça ao administrador da conta para apagá-la.")
    _registrar(db, ctx, escopo, list(secao.objetos or []), f"apagou a seção '{secao.nome}'")
    db.delete(secao)
    db.commit()
    return None
