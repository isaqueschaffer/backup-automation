"""Consultas consolidadas (somente leitura), pensadas para as IAs via MCP: cada uma percorre todas as máquinas do
escopo e devolve contagens prontas, sem fotos nem histórico. Lógica em services/consultas.py."""
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from auth import Contexto, get_contexto
from database import get_db
from services import consultas

router = APIRouter(prefix="/api/v1/consultas", tags=["Consultas"])


@router.get("/visao-geral")
def visao_geral_cliente(
    cliente: str = Query(..., description="Id do Cliente ou o nome (inteiro ou parte; ex.: 'Navarro')"),
    db: Session = Depends(get_db),
    ctx: Contexto = Depends(get_contexto),
):
    """COMECE POR AQUI para qualquer pergunta sobre um Cliente ("como está o Navarro?", "quantas câmeras offline
    no X?"). Percorre TODAS as máquinas do Cliente e devolve: totais (máquinas online, equipamentos por tipo,
    câmeras total/online/offline/sem gravação), a lista de problemas (máquina offline, backup com falha, câmera
    offline ou sem gravação, ONU fora, antena fora, alarme disparado, teste de conexão com falha) e o resumo de cada
    máquina e equipamento. Aceita o nome do Cliente: não precisa listar antes. Para os nomes de cada câmera com
    problema, use consultar_cameras."""
    return consultas.visao_geral_cliente(db, ctx, cliente)


@router.get("/cameras")
def consultar_cameras(
    cliente: Optional[str] = Query(None, description="Id ou nome do Cliente (vazio = todos os Clientes da conta)"),
    machine_id: Optional[UUID] = Query(None, description="Só esta máquina"),
    equipamento_id: Optional[UUID] = Query(None, description="Só este equipamento (NVR, Digifort, Defense...)"),
    situacao: str = Query("PROBLEMAS", description=(
        "PROBLEMAS (offline + sem gravação, padrão), OFFLINE, SEM_GRAVACAO, ONLINE ou TODAS")),
    busca: Optional[str] = Query(None, description="Parte do nome ou o IP da câmera"),
    limite: int = Query(consultas.LIMITE_PADRAO_CAMERAS, ge=1, le=5000, description="Máximo de câmeras na lista"),
    db: Session = Depends(get_db),
    ctx: Contexto = Depends(get_contexto),
):
    """Câmeras de TODOS os gravadores/VMS (NVR, DIGIFORT, DEFENSE, HIKCENTRAL) de todas as máquinas do escopo, numa
    lista enxuta (cliente, máquina, equipamento, canal, nome, IP, situação, offline desde/há quanto tempo, dias com
    gravação). Use para "quantas/quais câmeras offline", "câmeras sem gravação", "onde está a câmera X". Os totais
    (total, online, offline, gravando, sem_gravacao, nao_verificado) contam todas as câmeras do escopo, com ou sem
    filtro, e vêm também por máquina e por equipamento. Sem 'cliente' = a conta inteira."""
    return consultas.consultar_cameras(db, ctx, cliente, machine_id, equipamento_id, situacao, busca, limite)


@router.get("/panorama")
def panorama_da_conta(
    somente_com_problemas: bool = Query(False, description="Só os Clientes que têm algum problema"),
    db: Session = Depends(get_db),
    ctx: Contexto = Depends(get_contexto),
):
    """Panorama de TODOS os Clientes da conta numa chamada: por Cliente, máquinas (online/total), equipamentos por
    tipo, câmeras (total/online/offline/sem gravação) e a lista de problemas. Use para "como estão os clientes?",
    "quem tem problema?", "quantas câmeras offline no total?". Clientes com problema vêm primeiro."""
    return consultas.panorama(db, ctx, somente_com_problemas)


@router.get("/buscar")
def buscar_no_sistema(
    termo: str = Query(..., min_length=2, description="Parte do nome (ou IP) de Cliente, máquina, equipamento ou câmera"),
    db: Session = Depends(get_db),
    ctx: Contexto = Depends(get_contexto),
):
    """Busca por nome (ou IP) em Clientes, máquinas, equipamentos e câmeras de uma vez e devolve os ids e onde cada
    item está (cliente > máquina > equipamento). Use para achar ids a partir de um nome dito pelo usuário."""
    return consultas.buscar(db, ctx, termo)


@router.get("/tipos-equipamento")
def tipos_de_equipamento(ctx: Contexto = Depends(get_contexto)):
    """Glossário: o que é cada tipo de equipamento (NVR, DIGIFORT, DEFENSE, OLT, MIKROTIK, ANTENA...) e as regras
    para interpretar os dados (quais tipos têm câmeras, o que significa OFFLINE e SEM_GRAVACAO)."""
    return consultas.tipos_de_equipamento()
