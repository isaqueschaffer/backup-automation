"""Consultas consolidadas (somente leitura), pensadas para as IAs via MCP: cada uma percorre todas as máquinas do
escopo e devolve contagens prontas, sem fotos nem histórico. Lógica em services/consultas.py."""
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from auth import Contexto, get_contexto
from database import get_db
from services import consultas, consultas_cameras_agora, consultas_onus, consultas_pabx

router = APIRouter(prefix="/api/v1/consultas", tags=["Consultas"])


@router.get("/visao-geral")
def visao_geral_cliente(
    cliente: str = Query(..., description="Id do Cliente ou o nome (inteiro ou parte; ex.: 'Navarro')"),
    atualizar: bool = Query(True, description=(
        "true (padrão): os agentes leem AGORA o online/offline das câmeras antes de responder (até 45 s)")),
    db: Session = Depends(get_db),
    ctx: Contexto = Depends(get_contexto),
):
    """COMECE POR AQUI para qualquer pergunta sobre um Cliente ("como está o Navarro?", "quantas câmeras offline
    no X?"). Percorre TODAS as máquinas do Cliente e devolve: totais (máquinas online, equipamentos por tipo,
    câmeras total/online/offline/sem gravação), a lista de problemas (máquina offline, backup com falha, câmera
    offline ou sem gravação, ONU fora, antena fora, alarme disparado, teste de conexão com falha) e o resumo de cada
    máquina e equipamento. Aceita o nome do Cliente: não precisa listar antes. Para os nomes de cada câmera com
    problema, use consultar_cameras. O online/offline das câmeras é lido NA HORA (veja 'leitura_na_hora'); a
    gravação é a da última verificação."""
    leituras = consultas_cameras_agora.atualizar(db, ctx, cliente=cliente) if atualizar else None
    return consultas_cameras_agora.anexar(consultas.visao_geral_cliente(db, ctx, cliente), leituras)


@router.get("/cameras")
def consultar_cameras(
    cliente: Optional[str] = Query(None, description="Id ou nome do Cliente (vazio = todos os Clientes da conta)"),
    machine_id: Optional[UUID] = Query(None, description="Só esta máquina"),
    equipamento_id: Optional[UUID] = Query(None, description="Só este equipamento (NVR, Digifort, Defense...)"),
    situacao: str = Query("PROBLEMAS", description=(
        "PROBLEMAS (offline + sem gravação, padrão), OFFLINE, SEM_GRAVACAO, ONLINE ou TODAS")),
    busca: Optional[str] = Query(None, description="Parte do nome ou o IP da câmera"),
    limite: int = Query(consultas.LIMITE_PADRAO_CAMERAS, ge=1, le=5000, description="Máximo de câmeras na lista"),
    atualizar: bool = Query(True, description=(
        "true (padrão): os agentes leem AGORA o online/offline das câmeras antes de responder (até 45 s)")),
    db: Session = Depends(get_db),
    ctx: Contexto = Depends(get_contexto),
):
    """USE PARA QUALQUER PERGUNTA SOBRE O STATUS DAS CÂMERAS: por padrão pede aos agentes a leitura do online/offline
    NA HORA (NVR, DIGIFORT e DEFENSE; sem verificar gravação) e espera até 45 s. Diga ao usuário se os dados são de
    agora ('lido_agora') e, quando não, o motivo ('leitura_na_hora.sem_leitura'). A situação de gravação
    (SEM_GRAVACAO) é a da última verificação, não é relida aqui. SEM_GRAVACAO = não gravou hoje; com
    sem_gravacao_prolongada = true, não gravou em nenhum dos últimos 5 dias. Diga qual dos dois casos é.
    Câmeras de TODOS os gravadores/VMS (NVR, DIGIFORT, DEFENSE, HIKCENTRAL) de todas as máquinas do escopo, numa
    lista enxuta (cliente, máquina, equipamento, canal, nome, IP, situação, offline desde/há quanto tempo, dias com
    gravação). Use para "quantas/quais câmeras offline", "câmeras sem gravação", "onde está a câmera X". Os totais
    (total, online, offline, gravando, sem_gravacao, nao_verificado; sem_gravacao_prolongada já está dentro de
    sem_gravacao) contam todas as câmeras do escopo, com ou sem
    filtro, e vêm também por máquina e por equipamento. Sem 'cliente' = a conta inteira."""
    consultas.validar_situacao(situacao)  # erro de parâmetro sai antes de esperar os agentes
    leituras = (consultas_cameras_agora.atualizar(db, ctx, cliente, machine_id, equipamento_id)
                if atualizar else None)
    return consultas_cameras_agora.anexar(
        consultas.consultar_cameras(db, ctx, cliente, machine_id, equipamento_id, situacao, busca, limite), leituras)


@router.get("/hardware")
def consultar_hardware(
    cliente: Optional[str] = Query(None, description="Id ou nome do Cliente (vazio = todas as máquinas da conta)"),
    machine_id: Optional[UUID] = Query(None, description="Só esta máquina"),
    busca: Optional[str] = Query(None, description=(
        "Parte do nome da máquina, processador, geração, placa de vídeo, Windows, fabricante, modelo ou disco")),
    tipo_memoria: Optional[str] = Query(None, description="DDR2, DDR3, DDR4, DDR5, LPDDR4..."),
    memoria_ate_gb: Optional[float] = Query(None, gt=0, description="Só máquinas com até esta memória total (GB)"),
    db: Session = Depends(get_db),
    ctx: Contexto = Depends(get_contexto),
):
    """USE PARA PERGUNTAS SOBRE O HARDWARE DOS COMPUTADORES ("qual o processador do servidor X?", "quais máquinas
    usam DDR3 ou têm pouca memória?", "tem placa de vídeo?", "qual Windows?"). Inventário por máquina: processador e
    geração, memória (tipo, velocidade, pentes, slots livres, máximo), placas de vídeo e driver, sistema, fabricante,
    placa-mãe, BIOS e discos físicos. Vem do agente 1.1.81 ou mais novo; 'sem_dados' diz por que falta. Máquina
    virtual mostra o hardware virtual (sem pentes nem slots). Disco com 'volume_raid' é o disco virtual de uma
    controladora RAID e os com 'no_raid' são os discos que o formam: não somar os tamanhos. Dados da última
    comunicação ('visto_em')."""
    return consultas.consultar_hardware(db, ctx, cliente, machine_id, busca, tipo_memoria, memoria_ate_gb)


@router.get("/onus")
def consultar_onus(
    cliente: Optional[str] = Query(None, description="Id ou nome do Cliente (vazio = todas as OLTs da conta)"),
    machine_id: Optional[UUID] = Query(None, description="Só as OLTs desta máquina"),
    equipamento_id: Optional[UUID] = Query(None, description="Só esta OLT (equipamento tipo OLT)"),
    situacao: str = Query("TODAS", description=(
        "TODAS (padrão), PROBLEMAS (fora do ar + sinal ruim), ONLINE, OFFLINE, SEM_ENERGIA, FALHA (fibra "
        "desconectada) ou SINAL_RUIM")),
    busca: Optional[str] = Query(None, description="Nome, serial, MAC, índice slot/PON/ONU (ex.: 1/2/14) ou modelo"),
    atualizar: bool = Query(True, description="true (padrão): o agente lê a OLT AGORA antes de responder (até 45 s)"),
    limite: int = Query(consultas_onus.LIMITE_PADRAO_ONUS, ge=1, le=5000, description="Máximo de ONUs na lista"),
    db: Session = Depends(get_db),
    ctx: Contexto = Depends(get_contexto),
):
    """USE PARA QUALQUER PERGUNTA SOBRE ONUs/OLTs ("como estão as ONUs do X?", "a ONU do quarto 229 está online?",
    "quais ONUs sem energia?"). Por padrão pede ao agente da máquina a leitura da OLT NA HORA e espera até 45 s
    (uma OLT com ~200 ONUs leva ~30 s; se o agente mandou a lista há menos de 45 s, responde na hora com ela e
    'lido_ha_s'); se não der (máquina offline, OLT sem resposta, agente antigo), devolve a
    última lista guardada com 'aviso' e 'dados_de'. Traz totais por OLT (online, fora do ar, sinal ruim) e a lista
    filtrada (nome, serial/MAC, índice, modelo, estado, sinal em dBm). Sempre diga ao usuário se os dados são de
    agora ('lido_agora') ou de quando ('dados_de')."""
    return consultas_onus.consultar_onus(db, ctx, cliente, machine_id, equipamento_id, situacao, busca, atualizar, limite)


@router.get("/pabx")
def consultar_pabx(
    cliente: Optional[str] = Query(None, description="Id ou nome do Cliente (vazio = todos os PABX da conta)"),
    machine_id: Optional[UUID] = Query(None, description="Só os PABX desta máquina"),
    equipamento_id: Optional[UUID] = Query(None, description="Só este PABX (equipamento tipo PABX)"),
    situacao: str = Query("PROBLEMAS", description=(
        "Filtro de ramais e troncos: PROBLEMAS (só os offline, padrão), TODOS, OFFLINE ou ONLINE")),
    busca: Optional[str] = Query(None, description="Número ou nome do ramal, nome do tronco, IP ou aparelho"),
    atualizar: bool = Query(True, description="true (padrão): o agente lê o PABX AGORA antes de responder (até 45 s)"),
    limite: int = Query(consultas_pabx.LIMITE_PADRAO_RAMAIS, ge=1, le=1000, description="Máximo de ramais na lista"),
    db: Session = Depends(get_db),
    ctx: Contexto = Depends(get_contexto),
):
    """USE PARA QUALQUER PERGUNTA SOBRE PABX/TELEFONIA ("o ramal 2010 está online?", "quais ramais caíram?", "os
    troncos/linhas estão no ar?", "tem gente esperando na fila?", "como está o PABX do X?"). Por padrão pede ao agente
    da máquina a leitura do PABX Issabel NA HORA e espera até 45 s (leva poucos segundos; se o agente leu há menos de
    20 s, responde na hora com essa leitura e 'lido_ha_s'); se não der (máquina offline, agente antigo, PABX sem
    resposta), devolve a última leitura guardada com 'aviso' e 'dados_de'. Traz, por PABX: Asterisk (versão, chamadas
    em curso), resumo (ramais online/offline, troncos fora, filas), problemas, ramais e troncos filtrados (situação,
    desde quando estão fora, IP, aparelho, se avisam), registros no provedor, filas (esperando, atendidas, membros) e
    saúde (memória, disco, relógio, backups guardados no PABX). Sempre diga ao usuário se os dados são de agora
    ('lido_agora') ou de quando ('dados_de')."""
    return consultas_pabx.consultar_pabx(db, ctx, cliente, machine_id, equipamento_id, situacao, busca, atualizar,
                                         limite)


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
