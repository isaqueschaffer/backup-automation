"""Seções de um equipamento (ex.: "Bloco A" com algumas ONUs), usadas pelo componente "Seção" dos dashboards.
Criar, alterar e apagar: administrador da conta e super admin (o somente leitura só vê). Regras em services/secoes.py."""
from datetime import datetime
from typing import List, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session

from auth import Contexto, get_contexto, operacao
from database import get_db
from models import NVR, SecaoEquipamento
from services.agent_logs import registrar_alteracao
from services.escopo import obter_maquina
from services.secoes import LIMITE_OBJETOS_SECAO, LIMITE_SECOES_EQUIPAMENTO, TIPOS_COM_SECOES, objetos_do_equipamento

router = APIRouter(prefix="/api/v1/machines/{machine_id}/equipamentos/{id}/secoes", tags=["Equipamentos"])


class SecaoEntrada(BaseModel):
    nome: str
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
        return list(dict.fromkeys(s for s in (str(x).strip()[:300] for x in v) if s))


class SecaoResposta(BaseModel):
    id: UUID
    nome: str
    objetos: List[str]
    ordem: int


class ObjetoSecao(BaseModel):
    chave: str
    tipo: str
    nome: str
    grupo: str
    estado: str
    nivel: str
    detalhe: Optional[str] = None


class SecoesDoEquipamento(BaseModel):
    secoes: List[SecaoResposta]
    objetos: List[ObjetoSecao]  # o que o equipamento reporta hoje, para escolher


def _equipamento(db: Session, ctx: Contexto, machine_id: UUID, id: UUID) -> NVR:
    maquina = obter_maquina(db, ctx, machine_id)
    eq = db.query(NVR).filter(NVR.id == id, NVR.machine_id == maquina.id).first()
    if not eq:
        raise HTTPException(status_code=404, detail="Equipamento não encontrado")
    if (eq.tipo or "NVR").upper() not in TIPOS_COM_SECOES:
        raise HTTPException(status_code=422, detail="Este tipo de equipamento não tem objetos para separar em seções.")
    return eq


def _secao(db: Session, eq: NVR, secao_id: UUID) -> SecaoEquipamento:
    secao = db.query(SecaoEquipamento).filter(SecaoEquipamento.id == secao_id, SecaoEquipamento.nvr_id == eq.id).first()
    if not secao:
        raise HTTPException(status_code=404, detail="Seção não encontrada")
    return secao


def _resposta(s: SecaoEquipamento) -> SecaoResposta:
    return SecaoResposta(id=s.id, nome=s.nome, objetos=list(s.objetos or []), ordem=s.ordem or 0)


@router.get("", response_model=SecoesDoEquipamento)
def listar_secoes(machine_id: UUID, id: UUID, db: Session = Depends(get_db), ctx: Contexto = Depends(get_contexto)):
    """Seções do equipamento e os objetos que ele reporta hoje (ONUs, câmeras, antenas, ramais...)."""
    eq = _equipamento(db, ctx, machine_id, id)
    objetos = [{k: o[k] for k in ObjetoSecao.model_fields} for o in objetos_do_equipamento(eq, datetime.utcnow())]
    return {"secoes": [_resposta(s) for s in eq.secoes], "objetos": objetos}


@router.post("", response_model=SecaoResposta, status_code=status.HTTP_201_CREATED,
             dependencies=[operacao("equipamentos")])
def criar_secao(machine_id: UUID, id: UUID, body: SecaoEntrada, db: Session = Depends(get_db),
                ctx: Contexto = Depends(get_contexto)):
    """Cria uma seção no equipamento com nome e objetos escolhidos."""
    eq = _equipamento(db, ctx, machine_id, id)
    if len(eq.secoes) >= LIMITE_SECOES_EQUIPAMENTO:
        raise HTTPException(status_code=422, detail=f"O equipamento já tem {LIMITE_SECOES_EQUIPAMENTO} seções.")
    secao = SecaoEquipamento(nvr_id=eq.id, nome=body.nome, objetos=body.objetos,
                             ordem=max((s.ordem or 0 for s in eq.secoes), default=0) + 1)
    db.add(secao)
    registrar_alteracao(db, machine_id, ctx.feito_por,
                        f"criou a seção '{body.nome}' ({len(body.objetos)} objeto(s)) no equipamento '{eq.name}'.", eq.name)
    db.commit()
    db.refresh(secao)
    return _resposta(secao)


@router.put("/{secao_id}", response_model=SecaoResposta, dependencies=[operacao("equipamentos")])
def atualizar_secao(machine_id: UUID, id: UUID, secao_id: UUID, body: SecaoEntrada, db: Session = Depends(get_db),
                    ctx: Contexto = Depends(get_contexto)):
    """Altera o nome e os objetos de uma seção do equipamento."""
    eq = _equipamento(db, ctx, machine_id, id)
    secao = _secao(db, eq, secao_id)
    nome_antes = secao.nome
    secao.nome = body.nome
    secao.objetos = body.objetos
    registrar_alteracao(
        db, machine_id, ctx.feito_por,
        f"alterou a seção '{body.nome}'" + (f" (antes '{nome_antes}')" if nome_antes != body.nome else "")
        + f" do equipamento '{eq.name}': {len(body.objetos)} objeto(s).", eq.name)
    db.commit()
    db.refresh(secao)
    return _resposta(secao)


@router.delete("/{secao_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[operacao("equipamentos")])
def apagar_secao(machine_id: UUID, id: UUID, secao_id: UUID, db: Session = Depends(get_db),
                 ctx: Contexto = Depends(get_contexto)):
    """Apaga uma seção do equipamento (os componentes "Seção" que a usavam ficam vazios)."""
    eq = _equipamento(db, ctx, machine_id, id)
    secao = _secao(db, eq, secao_id)
    registrar_alteracao(db, machine_id, ctx.feito_por, f"apagou a seção '{secao.nome}' do equipamento '{eq.name}'.",
                        eq.name)
    db.delete(secao)
    db.commit()
    return None
