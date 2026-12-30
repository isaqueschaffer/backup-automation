"""
Rotas usadas pelo agente (Windows e Mikrotik).
O agente se autentica pelos headers X-Client-ID (id da Máquina) + X-API-Key (REGRA-003).
"""
import asyncio
import logging
import re
from datetime import datetime, timedelta
from types import SimpleNamespace
from typing import Any, Dict
from uuid import UUID

from pydantic import BaseModel, Field
from fastapi import APIRouter, Depends, UploadFile, File, HTTPException, Request, Query
from sqlalchemy.orm import Session, object_session

from auth import get_current_machine
from database import encerrar_transacao, get_db, SessionLocal
from models import Machine, Backup, NVR, NVRCamera, AgentLog
from schemas import (
    AgentConfigResponse,
    AgentEquipamento,
    BackupReportCreate,
    BackupReportResponse,
    ConexaoProgresso,
    ComandoAlarmeResultado,
    EventosSistemaReport,
    GravacaoReverificada,
    LeituraCamerasEnvio,
    LogsAgenteReport,
    NVRCameraNightImage,
    PingResponse,
    PingRequest,
    PresencaCamerasReport,
    ProvisionarOnuResultado,
    StatusAlarmeReport,
    StatusHikCentralReport,
    StatusAntenaReport,
    StatusPabxReport,
    StatusOltReport,
    RTSPTestResponse,
    TIPOS_EQUIPAMENTO,
)
from routers._comum import nome_zip_com_maquina, registrar_resultado_email, senha_decifrada
from routers.machines import check_machine_online
from services.agent_logs import EVENTO_DETALHE, podar_logs
# Horário agendado e fuso da máquina: services/agenda.py (também usado pela Visão Geral).
# `_ultimo_horario_agendado` é importado daqui pelos testes.
from services.agenda import (
    RECUPERACAO_TOLERANCIA_MIN,
    TIPOS_SEM_BACKUP,
    agenda_do_equipamento,
    descrever_agenda,
    equipamentos_atrasados,
    faz_backup,
    offset_utc_min as _offset_utc_min,
    ultimo_horario_agendado as _ultimo_horario_agendado,  # noqa: F401
)
from services.crypto_service import decrypt
from services.galeria_vms import (
    parear_cameras,
    aprender_pastas,
    aprender_canais_rtsp,
    ips_compartilhados,
    bloqueada_por_ip_compartilhado,
)
from services.storage_service import save_zip_stream, UploadTooLargeError, _sanitize_name
from services.email_service import send_backup_report
from services.backup_runs import attach_report_to_run, finish_queue_run
from services.contas import maquina_bloqueada
from services.segredos_config import config_extra_para_agente
from services.padroes_unm2000 import com_padroes
from services.camera_offline import (
    aplicar_presenca, atualizar_presenca, cameras_sem_fotos, ids_com_foto_de_referencia,
)
from services.analise_imagem import HORA_PADRAO_DIA, analisar_camera
from services import historico
from services.gravacao_camera import completar_gravacao
from services import aviso_ping, discos_gravador, eventos_sistema, hardware, leitura_cameras, teste_conexao
from config import settings

logger = logging.getLogger(__name__)
_logger_notificacoes = logging.getLogger("trilan.notificacoes")

router = APIRouter(prefix="/api/v1/agent", tags=["agent"])

_SENHA_CAMERA_PADRAO = "navarro@123"  # senha padrão das câmeras da Galeria cadastradas sem senha
_MSG_IP_COMPARTILHADO = "IP compartilhado: informe o canal da câmera na Galeria (e use um agente que envie o canal)."


def _recusar_se_bloqueada(machine: Machine) -> None:
    """Conta vencida/suspensa: 403 nas rotas que gravam dados vindos do agente."""
    if maquina_bloqueada(machine):
        raise HTTPException(status_code=403, detail="Conta bloqueada: backups suspensos até a renovação.")


def _eh_vms(nvr: NVR) -> bool:
    """DIGIFORT/DEFENSE: as câmeras são casadas pelo nome (o canal do agente não é o da Galeria)."""
    return (nvr.tipo or "NVR").upper() in ("DIGIFORT", "DEFENSE")


def _equipamento_ativo_por_nome(db: Session, machine: Machine, nome: str):
    """Equipamento ativo da máquina com esse nome (os relatórios periódicos do agente identificam pelo nome)."""
    return db.query(NVR).filter(NVR.machine_id == machine.id, NVR.name == nome, NVR.active == True).first()  # noqa: E712


def _equipamento_por_nome(db: Session, machine: Machine, nome: str):
    """Equipamento da máquina com esse nome, o ativo primeiro (com um homônimo pausado, o relatório vai para o
    ativo); só um pausado com o nome = ele mesmo, como antes."""
    return (db.query(NVR).filter(NVR.machine_id == machine.id, NVR.name == nome)
            .order_by(NVR.active.desc()).first())


def _backup_da_maquina_ou_404(db: Session, machine: Machine, backup_id: str) -> Backup:
    """Backup desta máquina pelo id (texto); id inválido ou de outra máquina = 404."""
    try:
        backup_uuid = UUID(backup_id)
    except (ValueError, AttributeError, TypeError):
        raise HTTPException(status_code=404, detail="Backup record not found")
    backup = db.query(Backup).filter(Backup.id == backup_uuid, Backup.machine_id == machine.id).first()
    if not backup:
        raise HTTPException(status_code=404, detail="Backup record not found")
    return backup


def _build_cameras_config(machine: Machine, nvr: NVR):
    """Monta a lista de câmeras RTSP (ip/usuário/senha decriptada/modelo) de um equipamento
    DIGIFORT/DEFENSE para o agente capturar a imagem da noite no backup. None para outros tipos."""
    if not _eh_vms(nvr):
        return None
    cams_db = sorted(cameras_sem_fotos(nvr), key=lambda c: c.canal)
    compartilhados = ips_compartilhados(cams_db)
    out = []
    for c in cams_db:
        if not c.ip:
            continue
        out.append({
            "canal": c.canal,
            "nome": c.nome,
            "ip": c.ip,
            "username": c.username or "admin",
            "password": senha_decifrada(c.password, _SENHA_CAMERA_PADRAO),
            "modelo": c.modelo or "Hikvision",
            "canal_rtsp": c.canal_rtsp,
            "ip_compartilhado": (c.ip or "").strip() in compartilhados,
            "pasta_gravacao": c.pasta_gravacao,
        })
    if out:
        return out
    if (nvr.tipo or "").upper() == "DEFENSE":
        # Sem câmeras na Galeria o agente descobre todas pela API do Defense; câmeras avulsas aqui
        # fariam ele reportar só elas (e com o estado/gravação casado por IP de outra câmera)
        return out
    # Fallback: usa câmeras avulsas (tipo == "CAMERA") cadastradas na máquina
    machine_cams = [e for e in machine.equipamentos if (e.tipo or "").upper() == "CAMERA" and e.active and e.ip]
    for idx, mc in enumerate(machine_cams, start=1):
        out.append({
            "canal": idx,
            "nome": mc.name,
            "ip": mc.ip,
            "username": mc.username or "admin",
            "password": senha_decifrada(mc.password, _SENHA_CAMERA_PADRAO),
            "modelo": (mc.config_extra or {}).get("modelo") or "Hikvision",
            "canal_rtsp": None,
            "ip_compartilhado": False,
        })
    return out


TIPOS_ANALISE_IMAGEM = ("NVR", "DIGIFORT", "DEFENSE")


def _analise_imagem_para_agente(nvr: NVR):
    """Câmeras da verificação diária das imagens (services/analise_imagem.py) que o agente deve capturar: a noite
    das que têm referência noturna e o dia (no horário da referência ideal) das que têm referência ideal. Com as
    datas das imagens que o servidor já tem, para o agente não capturar de novo depois de reiniciar."""
    if not getattr(nvr, "analise_imagem_ativa", False) or (nvr.tipo or "NVR").upper() not in TIPOS_ANALISE_IMAGEM:
        return None
    cameras = cameras_sem_fotos(nvr)
    com_referencia = ids_com_foto_de_referencia(nvr, cameras)
    out = []
    for c in sorted(cameras, key=lambda c: c.canal):
        noite = c.referencia_noite_date is not None
        dia = c.id in com_referencia
        if not (noite or dia):
            continue
        out.append({
            "canal": c.canal,
            "nome": c.nome,
            "noite": noite,
            "noite_data": c.night_image_date.strftime("%Y-%m-%d") if c.night_image_date else None,
            "dia_hora": (c.perfect_image_hora or HORA_PADRAO_DIA) if dia else None,
            "dia_data": c.day_image_date.strftime("%Y-%m-%d") if c.day_image_date else None,
        })
    return out


def equipamento_para_agente(machine: Machine, nvr: NVR) -> AgentEquipamento:
    """O equipamento como o agente o recebe (senha aberta): usado em /agent/config e no "Testar conexão"."""
    herdado = bool(machine.customer is not None and machine.customer.backup_sob_demanda)
    sob_demanda = False if (nvr.tipo or "").upper() in TIPOS_SEM_BACKUP else bool(nvr.backup_sob_demanda or herdado)
    return AgentEquipamento(
        tipo=nvr.tipo or "NVR",
        name=nvr.name,
        ip=nvr.ip,
        username=nvr.username,
        password=decrypt(nvr.password),
        config_extra=com_padroes(nvr.tipo, config_extra_para_agente(nvr.config_extra), object_session(nvr)),
        cameras_config=_build_cameras_config(machine, nvr),
        id=str(nvr.id),
        agenda=agenda_do_equipamento(nvr, machine),
        backup_sob_demanda=sob_demanda,
        backup_guardado_em=_guardado_em(nvr),
        analise_imagem=_analise_imagem_para_agente(nvr),
    )


def _guardado_em(nvr: NVR):
    """Quando o servidor recebeu o backup guardado do equipamento (None = nenhum: o agendado manda o 1º)."""
    try:
        return datetime.fromisoformat((nvr.backup_guardado or {})["recebido_em"])
    except (KeyError, TypeError, ValueError):
        return None


@router.get("/config", response_model=AgentConfigResponse)
def get_agent_config(machine: Machine = Depends(get_current_machine), db: Session = Depends(get_db)):
    """Return full config needed by the Windows agent."""
    bloqueada = maquina_bloqueada(machine)
    if bloqueada:
        # Conta vencida/suspensa: sem equipamentos o agente não faz backup (backup_job.py encerra com "Nenhum equipamento")
        equipamentos = []
    else:
        equipamentos = [equipamento_para_agente(machine, nvr) for nvr in machine.equipamentos if nvr.active]
    zip_pw = decrypt(machine.zip_password) if machine.zip_password else None

    # Usa horário do Cliente se a máquina pertencer a um Cliente
    backup_hour = machine.backup_hour
    backup_minute = machine.backup_minute
    if machine.customer is not None:
        backup_hour = machine.customer.backup_hour
        backup_minute = machine.customer.backup_minute

    # Update last_seen
    machine.last_seen = datetime.utcnow()
    db.commit()

    # `client_name` é campo do contrato JSON com o agente: não renomear
    return AgentConfigResponse(
        client_name=machine.name,
        customer_name=machine.customer.name if machine.customer is not None else None,
        backup_hour=backup_hour,
        backup_minute=backup_minute,
        zip_password=zip_pw,
        equipamentos=equipamentos,
        nvrs=equipamentos,  # alias de compatibilidade
    )


# Dicionário global de tarefas RTSP pendentes (long-polling entre dashboard e agente).
# Formato: { machine_id_str: {"task": dict, "event": asyncio.Event(), "result": None, "sent": bool} }
# LIMITAÇÃO: o estado vive na memória do processo, então só funciona com 1 worker
# uvicorn. Com múltiplos workers o ping do agente e o test-rtsp poderiam cair em
# processos diferentes e a tarefa nunca seria entregue.
pending_rtsp_tasks: Dict[str, Any] = {}

# Comando de armar/desarmar central de alarme (DEFENSE), mesmo esquema e mesma limitação do pending_rtsp_tasks.
pending_alarme_tasks: Dict[str, Any] = {}

# Autorizar/configurar ONU numa OLT FiberHome (MCP/painel), mesmo esquema; a entrada guarda também quem pediu e o resumo
# (o resultado vai à Auditoria mesmo se a rota já desistiu de esperar).
pending_onu_tasks: Dict[str, Any] = {}
# Recursos que o agente declarou no último ping ({machine_id: frozenset}): decide se ele recebe o onu_task
recursos_do_agente: Dict[str, frozenset] = {}


def _read_request_flags(machine_id: UUID) -> tuple[bool, bool]:
    """Lê restart/backup solicitados usando uma sessão curta (não segura conexão no long-poll)."""
    with SessionLocal() as session:
        row = session.query(
            Machine.restart_requested, Machine.backup_requested
        ).filter(Machine.id == machine_id).first()
    if not row:
        return False, False
    return bool(row[0]), bool(row[1])


_URL_COM_CREDENCIAIS = re.compile(r"//[^@/\s'\"]*@")


def mascarar_credenciais(texto):
    """Oculta usuário/senha de URLs (rtsp://user:senha@host) em mensagens vindas do agente."""
    return _URL_COM_CREDENCIAIS.sub("//***@", texto) if isinstance(texto, str) else texto


def _limpar_motivos(cameras):
    """Mascara credenciais no motivo de `imagem_noite` das câmeras do relatório."""
    saida = []
    for st in cameras or []:
        info = st.get("imagem_noite") if isinstance(st, dict) else None
        if isinstance(info, dict) and isinstance(info.get("motivo"), str):
            st = {**st, "imagem_noite": {**info, "motivo": mascarar_credenciais(info["motivo"])}}
        saida.append(st)
    return saida


def _canal_chave(valor):
    """Canal como chave de comparação: número quando der, senão texto."""
    try:
        return int(valor)
    except (ValueError, TypeError):
        return str(valor)


def _manter_imagem_noite(anterior, novo, por_nome=False):
    """Agentes >= 1.1.11 não capturam a imagem da noite no backup (ela vem da Galeria): mantém o
    status `imagem_noite` do relatório anterior nos canais em que o novo relatório não o traz
    (em DIGIFORT/DEFENSE casa pelo nome)."""
    def chave(st):
        if por_nome:
            return (st.get("nome") or "").strip().lower()
        return _canal_chave(st.get("canal"))

    antigos = {}
    for st in (anterior or []):
        if isinstance(st, dict) and st.get("imagem_noite"):
            k = chave(st)
            if por_nome and not k:
                continue
            antigos[k] = st.get("imagem_noite")

    if not antigos:
        return novo
    saida = []
    for st in novo or []:
        if isinstance(st, dict) and "imagem_noite" not in st:
            k = chave(st)
            if not (por_nome and not k):
                info = antigos.get(k)
                if info:
                    st = {**st, "imagem_noite": info}
        saida.append(st)
    return saida


# Espera do ping por pedidos. Agente >= 1.1.82 declara "ping_longo": o ping fica aberto até ESPERA_LONGA_S e o
# agente manda o próximo logo em seguida (sempre há um ping esperando: o pedido sai na hora). Os demais: 5 s, como antes.
ESPERA_CURTA_S = 5
ESPERA_LONGA_S = 13
# Com o ping longo, restart/backup (marcados no banco) são conferidos a cada tanto, e não a cada 1 s
PASSO_LONGO_S = 3

BACKUP_TRAVADO_MIN = 120  # backup em andamento há mais que isso: o painel pode reiniciar o agente mesmo assim


@router.post("/ping", response_model=PingResponse)
async def ping_agent(
    body: PingRequest | None = None,
    machine: Machine = Depends(get_current_machine),
    db: Session = Depends(get_db)
):
    """Heartbeat do agente. Usa long-polling: o ping espera até 5 s (13 s no agente >= 1.1.82, que declara "ping_longo"
    e manda o ping seguinte logo depois) e responde na hora em que aparece um pedido para a máquina (`aviso_ping`).

    Todo acesso ao banco roda em thread (asyncio.to_thread): consulta síncrona aqui dentro bloqueava o laço de
    eventos, e com o pool cheio o laço ficava 30 s parado esperando conexão enquanto as conexões presas só seriam
    devolvidas por pings que precisavam do próprio laço (impasse que derrubou a API em 23/11/2026)."""
    # Lido antes do commit: depois dele a máquina expira e ler `machine.id` faria um SELECT aqui no laço de eventos
    machine_id = machine.id
    # Commit imediato: persiste last_seen/telemetry antes de liberar a conexão para o long-polling
    await asyncio.to_thread(_iniciar_ping, db, machine, body)
    machine_id_str = str(machine_id)
    # Agente >= 1.1.8 informa que está fazendo backup: o reinício espera ele terminar (senão o backup se perde)
    # Passadas BACKUP_TRAVADO_MIN minutos (agente >= 1.1.36 informa `backup_ha_min`), o backup é tratado como
    # travado e deixa de segurar o reinício: senão um backup preso nunca liberaria o agente.
    telemetria_ping = (body.telemetry or {}) if body else {}
    suporta_teste_conexao = bool(body and "teste_conexao" in (body.recursos or []))
    suporta_comando_alarme = bool(body and "comando_alarme" in (body.recursos or []))
    suporta_leitura_cameras = bool(body and "leitura_cameras" in (body.recursos or []))
    suporta_status_cameras = bool(body and "status_cameras" in (body.recursos or []))
    ping_longo = bool(body and "ping_longo" in (body.recursos or []))
    recursos_do_agente[str(machine_id)] = frozenset((body.recursos or []) if body else [])
    em_backup = bool(telemetria_ping.get("backup_em_andamento"))
    ha_min = telemetria_ping.get("backup_ha_min")
    if em_backup and isinstance(ha_min, (int, float)) and not isinstance(ha_min, bool) and ha_min >= BACKUP_TRAVADO_MIN:
        em_backup = False

    # Libera a conexão do pool durante a espera: o long-poll não pode segurar a sessão
    # do banco por vários segundos (esgotaria o pool com muitos agentes). A mesma
    # sessão é reutilizada (nova transação) logo após o polling.
    await asyncio.to_thread(db.close)

    resposta = await _esperar_pedidos(machine_id, machine_id_str, em_backup, ping_longo, suporta_teste_conexao,
                                      suporta_comando_alarme, suporta_status_cameras, suporta_leitura_cameras)
    if resposta is None:
        resposta = await asyncio.to_thread(_concluir_ping, db, machine_id, body, em_backup)
    if ping_longo:
        resposta.ping_longo = True  # o agente só emenda os pings se o servidor confirmar que segura cada um
    return resposta


async def _esperar_pedidos(machine_id, machine_id_str: str, em_backup: bool, ping_longo: bool,
                           suporta_teste_conexao: bool, suporta_comando_alarme: bool, suporta_status_cameras: bool,
                           suporta_leitura_cameras: bool) -> PingResponse | None:
    """Long-polling: devolve o pedido assim que ele aparece, ou None (prazo vencido ou restart/backup marcado)."""
    laco = asyncio.get_running_loop()
    fim = laco.time() + (ESPERA_LONGA_S if ping_longo else ESPERA_CURTA_S)
    passo = PASSO_LONGO_S if ping_longo else 1
    evento = aviso_ping.registrar(machine_id_str)
    try:
        while True:
            # Limpo antes de conferir: um pedido criado durante a conferência deixa o evento marcado
            evento.clear()
            resposta = await _pedido_pendente(machine_id, machine_id_str, em_backup, suporta_teste_conexao,
                                              suporta_comando_alarme, suporta_status_cameras, suporta_leitura_cameras)
            if resposta is not False:
                return resposta
            restante = fim - laco.time()
            if restante <= 0:
                return None
            await aviso_ping.esperar(evento, min(passo, restante))
    finally:
        aviso_ping.remover(machine_id_str, evento)


async def _pedido_pendente(machine_id, machine_id_str: str, em_backup: bool, suporta_teste_conexao: bool,
                           suporta_comando_alarme: bool, suporta_status_cameras: bool,
                           suporta_leitura_cameras: bool) -> PingResponse | None | bool:
    """Uma conferência das filas: PingResponse = entregar já; None = restart/backup marcado (encerrar o ping);
    False = nada ainda."""
    # Há tarefa RTSP pendente (ainda não entregue) para esta máquina?
    task_data = pending_rtsp_tasks.get(machine_id_str)
    if task_data is not None and not task_data.get("sent", False):
        task_data["sent"] = True
        return PingResponse(
            status="ok",
            restart=False,
            backup=False,
            rtsp_task=task_data["task"]
        )

    # "Testar conexão" pedido pelo painel: só para o agente que declara saber executá-lo (>= 1.1.44)
    if suporta_teste_conexao:
        conexao_task = teste_conexao.proxima_para(machine_id_str)
        if conexao_task is not None:
            return PingResponse(status="ok", restart=False, backup=False, conexao_task=conexao_task)
    else:
        teste_conexao.recusar_pendentes(machine_id_str)

    # Armar/desarmar central (DEFENSE): o pedido leva a senha do equipamento e os agentes até 1.1.49 gravam no log
    # o que não reconhecem no ping; só vai a quem declara "comando_alarme" (>= 1.1.50). Os demais: recusa na hora.
    comando = pending_alarme_tasks.get(machine_id_str)
    if comando is not None and not comando.get("sent", False):
        comando["sent"] = True
        if suporta_comando_alarme:
            return PingResponse(status="ok", restart=False, backup=False, alarme_task=comando["task"])
        comando["result"] = ComandoAlarmeResultado(
            sucesso=False, mensagem="O agente desta máquina é anterior à 1.1.50 e não executa comandos de alarme.")
        comando["event"].set()

    # Provisionar ONU: leva a senha Telnet da OLT e a senha PPPoE; só vai a quem declara "provisionar_onu" (>= 1.2.2).
    # Renomear (só o nome na UNM2000, sem Telnet): só a quem declara "renomear_onu" (>= 1.2.4). Reiniciar a UNM2000
    # (botão do super admin): só a quem declara "reiniciar_unm2000" (>= 1.2.9); um agente anterior trataria a tarefa
    # como provisionamento
    pedido_onu = pending_onu_tasks.get(machine_id_str)
    if pedido_onu is not None and not pedido_onu.get("sent", False):
        pedido_onu["sent"] = True
        acao = pedido_onu["task"].get("acao")
        recurso, versao, oque = {
            "RENOMEAR": ("renomear_onu", "1.2.4", "renomeia ONU"),
            "REINICIAR_UNM2000": ("reiniciar_unm2000", "1.2.9", "reinicia a UNM2000 pelo painel"),
        }.get(acao, ("provisionar_onu", "1.2.2", "provisiona ONU"))
        if recurso in recursos_do_agente.get(machine_id_str, frozenset()):
            return PingResponse(status="ok", restart=False, backup=False, onu_task=pedido_onu["task"])
        pedido_onu["result"] = ProvisionarOnuResultado(
            sucesso=False, mensagem=f"O agente desta máquina é anterior à {versao} e não {oque}: atualize o agente.")
        pedido_onu["event"].set()

    # Status das câmeras na hora (consultas das IAs): todos os pedidos da máquina no mesmo ping
    if suporta_status_cameras:
        status_tasks = leitura_cameras.proximas_status(machine_id_str)
        if status_tasks:
            return PingResponse(status="ok", restart=False, backup=False, status_cameras_tasks=status_tasks)
    else:
        leitura_cameras.recusar_pendentes(machine_id_str, somente_status=True)

    # Ler câmeras e gravações sem backup: só para o agente que declara saber (>= 1.1.78)
    if suporta_leitura_cameras:
        cameras_task = leitura_cameras.proxima_para(machine_id_str)
        if cameras_task is not None:
            return PingResponse(status="ok", restart=False, backup=False, cameras_task=cameras_task)
    else:
        leitura_cameras.recusar_pendentes(machine_id_str)

    # Flags normais de restart/backup: só retorna imediatamente se estiverem marcadas
    restart_flag, backup_flag = await asyncio.to_thread(_read_request_flags, machine_id)
    if (restart_flag and not em_backup) or backup_flag:
        return None
    return False


def _iniciar_ping(db: Session, machine: Machine, body: PingRequest | None) -> None:
    """Parte inicial do ping (roda em thread): last_seen, telemetria, versão e histórico, já gravados."""
    agora = datetime.utcnow()
    visto_antes = machine.last_seen
    machine.last_seen = agora
    if body and body.telemetry:
        machine.telemetry = hardware.aplicar(body.telemetry, machine.telemetry)
    if body and body.versao and body.versao.strip():
        machine.agent_version = body.versao.strip()[:20]
    telemetria = body.telemetry if body else None
    historico.com_seguranca(db, "ping", lambda: historico.registrar_ping(db, machine, visto_antes, telemetria, agora))
    db.commit()


def _concluir_ping(db: Session, machine_id, body: PingRequest | None, em_backup: bool) -> PingResponse:
    """Parte final do ping (síncrona, roda em thread): restart/backup pendentes, recuperação de backup e log."""
    # Recarrega a máquina na sessão (ela foi liberada antes do polling)
    machine = db.get(Machine, machine_id)
    if machine is None:
        return PingResponse(status="ok", restart=False, backup=False)

    bloqueada = maquina_bloqueada(machine)
    should_restart = bool(machine.restart_requested) and not em_backup
    should_backup = bool(machine.backup_requested)
    # Backup pedido só de alguns equipamentos ("Fazer backup só deste"); None = todos
    backup_equipamentos = list(machine.backup_equipamentos) if should_backup and machine.backup_equipamentos else None
    if bloqueada:
        should_backup = False
        backup_equipamentos = None
        machine.backup_requested = False

    # ── Recuperação de backup perdido, por equipamento (cada um com a sua agenda) ──
    # Não aciona se should_backup já for True, se a máquina pertence a um Cliente com fila ativa (a fila comanda o
    # sequenciamento) nem com backup em andamento (o relatório dele ainda vai chegar).
    is_in_active_queue = bool(machine.customer is not None and machine.customer.queue_active)
    if (not bloqueada and not should_backup and not is_in_active_queue and not em_backup
            and machine.backup_hour is not None and machine.backup_minute is not None):
        # Tudo naive (REGRA-001): UTC do servidor + fuso local da máquina (o agente agenda pela hora local)
        offset_min = _offset_utc_min(body.telemetry if body else None, machine.telemetry)
        # Equipamento sem backup desde o último horário da agenda dele (passado há mais de 30 min). Com agendamento
        # à noite (ex.: 23:00) e o servidor fora do ar até depois da meia-noite, vale o horário de ontem.
        atrasados = equipamentos_atrasados(machine, datetime.utcnow(), offset_min, RECUPERACAO_TOLERANCIA_MIN)
        if atrasados:
            perdido_utc = min(p for _, p in atrasados)
            # Uma recuperação por horário perdido: não repete se já disparou depois dele
            already_recovered = db.query(AgentLog).filter(
                AgentLog.machine_id == machine.id,
                AgentLog.event_type == "ping_recovery",
                AgentLog.created_at >= perdido_utc
            ).first() is not None

            if not already_recovered:
                should_backup = True
                machine.backup_requested = False
                todos = [e for e in machine.equipamentos if faz_backup(e)]
                if len(atrasados) < len(todos):
                    backup_equipamentos = [str(e.id) for e, _ in atrasados]
                detalhes = "; ".join(f"{e.name} ({descrever_agenda(agenda_do_equipamento(e, machine))})"
                                     for e, _ in atrasados)
                log_msg = ("Ping recebido. Disparando BACKUP DE RECUPERACAO. Agente falhou em executar no horario "
                           f"agendado: {detalhes}.")
                db.add(AgentLog(machine_id=machine.id, event_type="ping_recovery", message=log_msg))

    if should_restart:
        machine.restart_requested = False
    if should_backup and machine.backup_requested:
        machine.backup_requested = False
    if should_backup:
        machine.backup_equipamentos = None

    log_msg = f"Ping recebido. Instruções pendentes: restart={should_restart}, backup={should_backup}"
    if should_backup and backup_equipamentos:
        log_msg += f" (só {len(backup_equipamentos)} equipamento(s))"
    db.add(AgentLog(machine_id=machine.id, event_type="ping", message=log_msg))

    # Poda dos logs: política de retenção (pings e eventos da máquina)
    podar_logs(db, machine.id, datetime.utcnow())

    db.commit()
    return PingResponse(status="ok", restart=should_restart, backup=should_backup,
                        backup_equipamentos=backup_equipamentos if should_backup else None)


@router.post("/rtsp-result")
async def receive_rtsp_result(
    result: RTSPTestResponse,
    machine: Machine = Depends(get_current_machine),
):
    """Agent posts the result of an RTSP task."""
    result.error_message = mascarar_credenciais(result.error_message)
    machine_id_str = str(machine.id)
    task_data = pending_rtsp_tasks.get(machine_id_str)
    if task_data is not None:
        task_data["result"] = result
        task_data["event"].set()
    return {"status": "ok"}


@router.post("/conexao-progresso")
def receive_conexao_progresso(
    body: ConexaoProgresso,
    machine: Machine = Depends(get_current_machine),
    db: Session = Depends(get_db),
):
    """Agente informa o andamento do "Testar conexão" (estado inteiro a cada etapa). Ao terminar, o resultado fica
    gravado no equipamento (`conexao_status`), para o selo do card."""
    for etapa in body.etapas:
        etapa.detalhe = mascarar_credenciais(etapa.detalhe)
    body.mensagem = mascarar_credenciais(body.mensagem)
    final = teste_conexao.registrar_progresso(str(machine.id), body.model_dump())
    if final is not None:
        try:
            eq_id = UUID(final["equipamento_id"])
        except (TypeError, ValueError):
            eq_id = None
        nvr = db.query(NVR).filter(NVR.id == eq_id, NVR.machine_id == machine.id).first() if eq_id else None
        if nvr is not None:
            nvr.conexao_status = {
                "ok": final["ok"],
                "mensagem": final["mensagem"],
                "etapas": final["etapas"],
                "segundos": final["segundos"],
                "testado_em": datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%S"),  # naive em UTC (REGRA-001)
            }
            db.commit()
            # Conexão confirmada: o agente já lê as câmeras e as gravações, sem esperar o backup
            if (final["ok"] and nvr.active and (nvr.tipo or "NVR").upper() in leitura_cameras.TIPOS_COM_LEITURA
                    and not maquina_bloqueada(machine)):
                leitura_cameras.criar(str(machine.id), str(nvr.id), equipamento_para_agente(machine, nvr).model_dump())
    return {"status": "ok"}


@router.post("/cameras/leitura")
def receive_leitura_cameras(
    body: LeituraCamerasEnvio,
    machine: Machine = Depends(get_current_machine),
    db: Session = Depends(get_db),
):
    """Agente envia as câmeras lidas a pedido do painel: primeiro a lista, depois com a verificação de gravação.
    Grava no equipamento como o relatório de backup faria, sem contar como backup."""
    _recusar_se_bloqueada(machine)
    eq_id = leitura_cameras.equipamento_da(str(machine.id), body.task_id)
    if eq_id is None:
        return {"status": "ignorado"}
    try:
        eq_uuid = UUID(str(eq_id))
    except ValueError:
        return {"status": "ignorado"}
    nvr = db.query(NVR).filter(NVR.id == eq_uuid, NVR.machine_id == machine.id).first()
    if nvr is not None and body.cameras:
        _aplicar_leitura(db, nvr, _limpar_motivos(body.cameras), body.etapa, datetime.utcnow())  # REGRA-001
        db.commit()
    # Só depois de gravar: quem espera a leitura (consultas das IAs) relê o banco assim que ela aparece concluída
    leitura_cameras.registrar(str(machine.id), body.task_id, body.concluido, body.ok,
                              mascarar_credenciais(body.mensagem), bool(body.cameras))
    return {"status": "ok"}


@router.post("/cameras/gravacao")
def receive_gravacao_reverificada(
    body: GravacaoReverificada,
    machine: Machine = Depends(get_current_machine),
    db: Session = Depends(get_db),
):
    """Agente checou de novo, depois do backup, as câmeras cuja gravação o NVR não tinha respondido. Completa só os
    dias que faltavam em `last_recording_status`: não conta como backup, não manda e-mail e não muda
    `gravacao_lida_em` (é a data do mapa de 15 dias, que continua sendo o do backup)."""
    _recusar_se_bloqueada(machine)
    nvr = db.query(NVR).filter(NVR.id == body.equipamento_id, NVR.machine_id == machine.id).first()
    if nvr is None or not isinstance(nvr.last_recording_status, list):
        return {"status": "ignorado", "atualizadas": 0}

    respostas = {_canal_chave(c.canal): c for c in body.cameras}
    lista, atualizadas = [], 0
    for st in nvr.last_recording_status:
        resposta = respostas.get(_canal_chave(st.get("canal"))) if isinstance(st, dict) else None
        nova = completar_gravacao(
            st, {d.isoformat() for d in resposta.dias_com_gravacao}, {d.isoformat() for d in resposta.dias_sem_gravacao},
            resposta.dias_gravados) if resposta is not None else None
        lista.append(nova or st)
        atualizadas += nova is not None
    if atualizadas:
        nvr.last_recording_status = lista
        historico.com_seguranca(db, "nova checagem da gravação", lambda: historico.registrar_cameras(
            db, nvr, lista, datetime.utcnow(), gravacao_verificada=True))  # REGRA-001
        db.commit()
    return {"status": "ok", "atualizadas": atualizadas}


def _aplicar_leitura(db: Session, nvr: NVR, cameras: list, etapa: str, agora: datetime) -> None:
    """Etapa "lista": atualiza nomes e online/offline sem apagar a gravação já conhecida (câmera nova entra sem ela).
    Etapa "final": substitui a lista, com a gravação verificada agora.
    Etapa "status": como a "lista"; no Digifort só muda online/offline das câmeras já conhecidas (o status vem de
    ping e não cobre câmera sem IP, que sumiria se a lista fosse substituída)."""
    vms = _eh_vms(nvr)
    anteriores = nvr.last_recording_status if isinstance(nvr.last_recording_status, list) else []
    if etapa == "status" and (nvr.tipo or "").upper() == "DIGIFORT" and anteriores:
        novas, _ = atualizar_presenca(anteriores, cameras, agora, por_nome=True)
    elif etapa in ("lista", "status"):
        def chave(st):
            return (st.get("nome") or "").strip().lower() if vms else _canal_chave(st.get("canal"))

        conhecidas = {chave(st): st for st in anteriores if isinstance(st, dict)}
        novas = []
        for st in cameras:
            antiga = conhecidas.get(chave(st))
            if antiga is None:
                novas.append(st)
                continue
            presenca = {}
            if st.get("online") is not None:
                presenca = {k: st[k] for k in ("online", "status_comunicacao") if k in st}
            identificacao = {k: st[k] for k in ("nome", "ip", "canal_guid", "canal_rtsp") if st.get(k)}
            novas.append({**antiga, **identificacao, **presenca})
    else:
        novas = _manter_imagem_noite(anteriores, cameras, por_nome=vms)
    novas = aplicar_presenca(anteriores, novas, agora, por_nome=vms)
    nvr.last_recording_status = novas
    if vms:
        aprender_canais_rtsp(cameras_sem_fotos(nvr), novas)
    if etapa == "final":
        nvr.gravacao_lida_em = agora
        if vms:
            aprender_pastas(cameras_sem_fotos(nvr), novas)
    historico.com_seguranca(db, "leitura das câmeras", lambda: historico.registrar_cameras(
        db, nvr, novas, agora, gravacao_verificada=etapa == "final"))


@router.post("/defense/alarmes/comando-resultado")
async def receive_alarme_comando_resultado(
    result: ComandoAlarmeResultado,
    machine: Machine = Depends(get_current_machine),
):
    """Agente devolve o resultado do comando de armar/desarmar que recebeu no ping."""
    comando = pending_alarme_tasks.get(str(machine.id))
    if comando is not None:
        comando["result"] = result
        comando["event"].set()
    return {"status": "ok"}


def _registrar_resultado_onu(machine_id, pedido: dict, result: ProvisionarOnuResultado) -> None:
    """Grava o resultado do provisionamento nos logs da máquina, com quem pediu (aparece na Auditoria)."""
    from services.provisionamento_onu import mascarar
    situacao = "concluído" if result.sucesso else "falhou"
    msg = mascarar(f"{pedido.get('titulo') or 'Provisionamento da'} {pedido.get('resumo')} {situacao}"
                   + (f": {result.mensagem}" if result.mensagem else "."), pedido["task"].get("mascarar") or [])
    with SessionLocal() as sessao:
        sessao.add(AgentLog(machine_id=machine_id, event_type="onu_provisionamento", message=msg[:2000],
                            nivel="INFO" if result.sucesso else "ERROR", equipamento=pedido["task"].get("equipamento"),
                            usuario=pedido.get("usuario")))
        sessao.commit()


@router.post("/olt/onu/provisionamento-resultado")
async def receive_provisionamento_onu_resultado(
    result: ProvisionarOnuResultado,
    machine: Machine = Depends(get_current_machine),
):
    """Agente devolve o resultado do provisionamento de ONU que recebeu no ping (comandos e respostas da OLT)."""
    pedido = pending_onu_tasks.get(str(machine.id))
    if pedido is not None and pedido.get("sent") and pedido.get("result") is None:
        pedido["result"] = result
        pedido["event"].set()
        await asyncio.to_thread(_registrar_resultado_onu, machine.id, pedido, result)
    return {"status": "ok"}


@router.post("/nvr-cameras/night-image")
def receive_night_image(
    body: NVRCameraNightImage,
    machine: Machine = Depends(get_current_machine),
    db: Session = Depends(get_db),
):
    """Agent posts the night image of an NVR channel."""
    nvr = _equipamento_ativo_por_nome(db, machine, body.nvr_name)
    if not nvr:
        return {"status": "error", "message": "NVR não encontrado ou inativo"}

    vms = _eh_vms(nvr)
    canal = body.canal
    camera = None
    if vms:
        # O canal do agente (ordem do export local) não é o da Galeria: pareia por nome/IP.
        # Sem par, a câmera nova ganha um canal livre.
        cameras_db = cameras_sem_fotos(nvr)
        entrada = [{"canal": canal, "nome": body.nome, "ip": body.ip}]
        _, _, camera, canal = parear_cameras(cameras_db, entrada)[0]

        if camera is not None:
            ip_ambiguo = bloqueada_por_ip_compartilhado(camera, cameras_db) or (
                (camera.ip or "").strip() in ips_compartilhados(cameras_db) and body.canal_rtsp != camera.canal_rtsp
            )
        else:
            body_ip = (body.ip or "").strip()
            ip_ambiguo = bool(body_ip) and any((c.ip or "").strip() == body_ip for c in cameras_db)
        if ip_ambiguo:
            return {"status": "ignored", "message": _MSG_IP_COMPARTILHADO}
    else:
        camera = db.query(NVRCamera).filter(NVRCamera.nvr_id == nvr.id, NVRCamera.canal == canal).first()

    if not camera:
        if body.periodo == "dia":
            return {"status": "ignored", "message": "Câmera sem referência na Galeria"}
        camera = NVRCamera(
            nvr_id=nvr.id,
            canal=canal,
            nome=body.nome,
            night_image_base64=body.image_base64,
            night_image_date=body.night_image_date
        )
        db.add(camera)
    else:
        if not vms:
            camera.nome = body.nome
        if body.periodo == "dia":
            camera.day_image_base64 = body.image_base64
            camera.day_image_date = body.night_image_date
        else:
            camera.night_image_base64 = body.image_base64
            camera.night_image_date = body.night_image_date

    if body.ip and not camera.ip:
        camera.ip = body.ip
        camera.modelo = body.modelo or camera.modelo or "Hikvision"

    if getattr(nvr, "analise_imagem_ativa", False):
        analisar_camera(camera, body.periodo)
    db.commit()
    return {"status": "ok"}


@router.post("/olt/status")
def receive_olt_status(
    body: StatusOltReport,
    machine: Machine = Depends(get_current_machine),
    db: Session = Depends(get_db),
):
    """Status periódico das OLTs de uma UNM2000 (ONUs, PONs, placas por SNMP)."""
    _recusar_se_bloqueada(machine)

    atualizados = 0
    for item in body.equipamentos:
        nvr = _equipamento_ativo_por_nome(db, machine, item.nome)
        if not nvr or (nvr.tipo or "").upper() != "OLT":
            continue
        # Naive em UTC (REGRA-001)
        agora = datetime.utcnow()
        nvr.olt_status = {"atualizado_em": agora.strftime("%Y-%m-%dT%H:%M:%S"), "olts": item.olts}
        historico.com_seguranca(db, "OLT", lambda: historico.registrar_olt(db, nvr, item.olts, agora))
        atualizados += 1
        if nvr.olt_notificar or nvr.olt_alertas:
            from services.notificacoes import verificar_olt_equipamento
            try:
                verificar_olt_equipamento(db, nvr)
            except Exception:
                _logger_notificacoes.exception("Falha ao verificar as ONUs de '%s'", nvr.name)
    db.commit()
    return {"status": "ok", "atualizados": atualizados}


@router.post("/antenas/status")
def receive_antenas_status(
    body: StatusAntenaReport,
    machine: Machine = Depends(get_current_machine),
    db: Session = Depends(get_db),
):
    """Status periódico das antenas de um equipamento ANTENA (lido pelo MikroTik por SSH, mais o ping do agente).
    Já verifica as notificações ANTENA_OFFLINE: a queda não espera o ciclo de 10 min das notificações."""
    from services.antenas import mesclar_status
    from services.notificacoes import verificar_antenas_equipamento

    _recusar_se_bloqueada(machine)

    agora = datetime.utcnow()  # naive em UTC (REGRA-001)
    atualizados = 0
    for item in body.equipamentos:
        nvr = _equipamento_ativo_por_nome(db, machine, item.nome)
        if not nvr or (nvr.tipo or "").upper() != "ANTENA":
            continue
        nvr.antena_status = mesclar_status(nvr.antena_status, item.model_dump(), agora)
        historico.com_seguranca(db, "antenas", lambda: historico.registrar_antenas(db, nvr, nvr.antena_status, agora))
        atualizados += 1
        try:
            verificar_antenas_equipamento(db, nvr, agora)
        except Exception:
            _logger_notificacoes.exception("Falha ao verificar as antenas de '%s'", nvr.name)
    db.commit()
    return {"status": "ok", "atualizados": atualizados}


@router.post("/pabx/status")
def receive_pabx_status(
    body: StatusPabxReport,
    machine: Machine = Depends(get_current_machine),
    db: Session = Depends(get_db),
):
    """Estado periódico dos PABX Issabel (ramais, troncos, filas e saúde), lido pelo agente na interface web.
    Já verifica as notificações PABX e PABX_RAMAL do equipamento."""
    from services.notificacoes import verificar_pabx_equipamento
    from services.pabx import mesclar_status

    _recusar_se_bloqueada(machine)

    agora = datetime.utcnow()  # naive em UTC (REGRA-001)
    atualizados = 0
    for item in body.equipamentos:
        nvr = _equipamento_ativo_por_nome(db, machine, item.nome)
        if not nvr or (nvr.tipo or "").upper() != "PABX":
            continue
        nvr.pabx_status = mesclar_status(nvr.pabx_status, item.model_dump(), agora)
        historico.com_seguranca(db, "PABX", lambda: historico.registrar_pabx(db, nvr, nvr.pabx_status, agora))
        atualizados += 1
        try:
            verificar_pabx_equipamento(db, nvr, agora)
        except Exception:
            _logger_notificacoes.exception("Falha ao verificar o PABX '%s'", nvr.name)
    db.commit()
    return {"status": "ok", "atualizados": atualizados}


@router.post("/defense/alarmes/status")
def receive_alarmes_status(
    body: StatusAlarmeReport,
    machine: Machine = Depends(get_current_machine),
    db: Session = Depends(get_db),
):
    """Status periódico das centrais de alarme Intelbras cadastradas num DEFENSE (painel de alarmes, `/api/alarm-centrals`).
    Já verifica as notificações ALARME do equipamento: um disparo não espera o ciclo de 10 min das notificações."""
    from services.notificacoes import verificar_alarmes_equipamento

    _recusar_se_bloqueada(machine)

    atualizados = 0
    agora = datetime.utcnow()  # naive em UTC (REGRA-001)
    for item in body.equipamentos:
        nvr = _equipamento_ativo_por_nome(db, machine, item.nome)
        if not nvr or (nvr.tipo or "").upper() != "DEFENSE":
            continue
        nvr.last_alarm_status = {
            "atualizado_em": agora.strftime("%Y-%m-%dT%H:%M:%S"),
            "ip": item.ip, "erro": item.erro, "alarmes": item.alarmes, "incendio": item.incendio,
        }
        historico.com_seguranca(db, "alarmes", lambda: historico.registrar_alarmes(db, nvr, nvr.last_alarm_status, agora))
        try:
            verificar_alarmes_equipamento(db, nvr, agora)
        except Exception:
            logger.exception("Falha ao verificar as notificações de alarme de '%s'", nvr.name)
        atualizados += 1
    db.commit()
    return {"status": "ok", "atualizados": atualizados}


@router.post("/hikcentral/status")
def receive_hikcentral_status(
    body: StatusHikCentralReport,
    machine: Machine = Depends(get_current_machine),
    db: Session = Depends(get_db),
):
    """Leitura periódica do HikCentral (API do web client) nos equipamentos HIKCENTRAL com a opção ligada."""
    _recusar_se_bloqueada(machine)

    atualizados = 0
    agora = datetime.utcnow()  # naive em UTC (REGRA-001)
    for item in body.equipamentos:
        nvr = _equipamento_ativo_por_nome(db, machine, item.nome)
        # leitura desligada no cadastro: um envio do ciclo anterior não ressuscita o status apagado
        if not nvr or (nvr.tipo or "").upper() != "HIKCENTRAL" or not (nvr.config_extra or {}).get("ler_api"):
            continue
        dados = item.model_dump(exclude={"nome"})
        nvr.hikcentral_status = {"atualizado_em": agora.strftime("%Y-%m-%dT%H:%M:%S"), **dados}
        atualizados += 1
    db.commit()
    return {"status": "ok", "atualizados": atualizados}


@router.post("/cameras/status")
def receive_cameras_status(
    body: PresencaCamerasReport,
    machine: Machine = Depends(get_current_machine),
    db: Session = Depends(get_db),
):
    """Heartbeat periódico de status de presença online/offline das câmeras."""
    _recusar_se_bloqueada(machine)

    agora = datetime.utcnow()
    total = 0

    for item in body.equipamentos:
        nvr = _equipamento_por_nome(db, machine, item.nome)
        if not nvr or not nvr.active or not isinstance(nvr.last_recording_status, list) or not nvr.last_recording_status:
            continue

        vms = _eh_vms(nvr)
        leituras = [c.model_dump() for c in item.cameras]
        nova_lista, qtd = atualizar_presenca(nvr.last_recording_status, leituras, agora, por_nome=vms)
        if qtd > 0:
            nvr.last_recording_status = nova_lista
            total += qtd
            historico.com_seguranca(db, "presença das câmeras", lambda: historico.registrar_cameras(
                db, nvr, nova_lista, agora, gravacao_verificada=False))

    db.commit()
    return {"status": "ok", "atualizadas": total}


def _cameras_nao_verificadas(anteriores):
    """Cópia da lista anterior de câmeras com comunicação e gravação NAO_VERIFICADO e `online` None;
    os demais campos (offline_desde, offline_desde_aprox, imagem_noite, mapa...) ficam como estavam."""
    saida = []
    for st in anteriores or []:
        if isinstance(st, dict):
            st = {**st, "status_comunicacao": "NAO_VERIFICADO", "status_gravacao": "NAO_VERIFICADO", "online": None}
        saida.append(st)
    return saida


@router.post("/backup/report", response_model=BackupReportResponse, status_code=201)
def receive_backup_report(
    body: BackupReportCreate,
    machine: Machine = Depends(get_current_machine),
    db: Session = Depends(get_db),
):
    """Agent posts the backup result. Server creates a Backup record."""
    _recusar_se_bloqueada(machine)

    # Usa a hora real do servidor, ignorando o relógio da máquina
    server_finished_at = datetime.utcnow()
    # Subtrai o tempo que a máquina diz que levou para achar o "started_at" real do servidor
    duration = body.finished_at - body.started_at
    server_started_at = server_finished_at - duration

    nvr_results_with_type = []
    for r in body.nvr_results:
        r_dict = r.model_dump()
        nvr = _equipamento_por_nome(db, machine, r.nome)
        if nvr:
            r_dict["tipo"] = nvr.tipo
            # Base do "backup perdido" por equipamento (cada um com a sua agenda)
            nvr.ultimo_backup_em = server_finished_at
            anteriores_validas = isinstance(nvr.last_recording_status, list) and bool(nvr.last_recording_status)
            if r.status != "OK" and not r.cameras and anteriores_validas:
                # Sem câmeras num relatório que não é OK = não foram lidas (inacessível, senha errada, ou o NVR entregou
                # a configuração e travou: PARCIAL). O agente manda [] também nesses casos: não apaga a lista
                # conhecida, só marca o estado de cada câmera como não verificado
                nvr.last_recording_status = _cameras_nao_verificadas(nvr.last_recording_status)
            elif r.cameras is not None:
                vms = _eh_vms(nvr)
                anteriores = nvr.last_recording_status
                novas = _manter_imagem_noite(anteriores, _limpar_motivos(r.cameras), por_nome=vms)
                novas = aplicar_presenca(anteriores, novas, server_finished_at, por_nome=vms)
                nvr.last_recording_status = novas
                if r.status != "ERRO" or novas:
                    nvr.gravacao_lida_em = server_finished_at
                if vms:
                    aprender_pastas(cameras_sem_fotos(nvr), novas)
                    aprender_canais_rtsp(cameras_sem_fotos(nvr), novas)
                historico.com_seguranca(db, "câmeras do backup", lambda: historico.registrar_cameras(
                    db, nvr, novas, server_finished_at, gravacao_verificada=True))
                if isinstance(r_dict.get("cameras"), list):
                    r_dict["cameras"] = [
                        {**orig, **{k: nova[k] for k in ("offline_desde", "offline_desde_aprox") if k in nova}}
                        if isinstance(orig, dict) and isinstance(nova, dict) else orig
                        for orig, nova in zip(r_dict["cameras"], novas)
                    ]
            if r.telemetria is not None:
                telemetria_gravador = discos_gravador.normalizar_telemetria(nvr.last_telemetry_status, r.telemetria)
                nvr.last_telemetry_status = telemetria_gravador
                historico.com_seguranca(db, "gravador", lambda: historico.registrar_gravador(
                    db, nvr, telemetria_gravador, server_finished_at))
        else:
            r_dict["tipo"] = "NVR"  # equipamento excluído depois do backup
        nvr_results_with_type.append(r_dict)

    backup = Backup(
        machine_id=machine.id,
        started_at=server_started_at,
        finished_at=server_finished_at,
        status=body.status,
        nvr_results=nvr_results_with_type,
        trigger=body.trigger,
    )
    db.add(backup)

    # Atualiza o último backup da máquina
    machine.last_backup_at = server_finished_at
    machine.last_backup_status = body.status

    db.commit()
    db.refresh(backup)

    # ── Rodada do Cliente (1 e-mail por rodada) ──
    # Antes de avançar a fila: a escolha da rodada usa o estado da fila no momento do relatório.
    # Falha aqui nunca pode derrubar o relatório do agente (o Backup já foi gravado).
    if machine.customer_id is not None:
        try:
            attach_report_to_run(db, machine, backup, body.trigger, body.agendado_para)
        except Exception:
            db.rollback()
            logger.exception("Falha ao associar o backup %s à rodada do cliente", backup.id)

    # ── Avançar fila de backup sequencial do Cliente ──
    customer = machine.customer
    if customer is not None and customer.queue_active:
        queue = sorted(
            [m for m in customer.machines if m.active],
            key=lambda m: m.queue_order
        )
        # Localiza a posição da máquina que está reportando
        try:
            reporting_idx = [m.id for m in queue].index(machine.id)
        except ValueError:
            reporting_idx = customer.queue_current_index if customer.queue_current_index is not None else 0

        next_online_machine = None
        next_idx = None
        for idx in range(reporting_idx + 1, len(queue)):
            m = queue[idx]
            if check_machine_online(m):
                next_online_machine = m
                next_idx = idx
                break
            db.add(AgentLog(
                machine_id=m.id,
                event_type="queue_backup_skipped",
                message=f"Máquina '{m.name}' está OFFLINE. Pulada na fila do Cliente '{customer.name}'."
            ))

        if next_online_machine is not None:
            customer.queue_current_index = next_idx
            next_online_machine.backup_requested = True
            next_online_machine.backup_equipamentos = None  # a fila do Cliente faz todos os equipamentos
            db.add(AgentLog(
                machine_id=next_online_machine.id,
                event_type="queue_backup",
                message=f"Backup em fila disparado pelo Cliente '{customer.name}'. Posição {next_idx + 1}/{len(queue)} ({next_online_machine.name})."
            ))
        else:
            # Nenhuma próxima máquina online ou fim da fila atingido
            customer.queue_active = False
            customer.queue_current_index = None
            # Máquinas puladas não vão reportar: fecha a rodada assim que o último ZIP chegar
            finish_queue_run(db, customer)
        db.commit()

    return BackupReportResponse(backup_id=backup.id)


def _registrar_zip_recebido(db, request, machine, backup, backup_id, zip_path, zip_size, date_str):
    """Passos de depois de gravar o ZIP: tamanho no registro, e-mail do relatório (ou rodada do Cliente).
    Compartilhado pelo envio comum (multipart) e pelo envio em túnel (corpo em pedaços). Síncrono: roda no
    threadpool, então banco, disco e SMTP (que pode levar dezenas de segundos) não bloqueiam o laço de eventos."""
    backup.zip_filename = zip_path.name
    backup.zip_size = (backup.zip_size or 0) + zip_size
    db.commit()

    # Máquina com Cliente: o e-mail sai 1 vez por rodada (ao fechar), não por upload.
    # O JSON de resposta ao agente é o mesmo (email_sent=False aqui).
    if machine.customer_id is not None and backup.run_id is not None:
        return {"status": "ok", "zip_size": zip_size, "email_sent": False}

    # Máquina sem Cliente: e-mail a cada envio
    incluir_saude = (
        bool(machine.customer.email_incluir_saude)
        if machine.customer is not None
        else bool(machine.email_incluir_saude)
    )
    email_sent = send_backup_report(
        machine_name=machine.name,
        date_str=date_str,
        nvr_results=backup.nvr_results or [],
        recipients=machine.email_to or [],
        db=db,
        zip_path=zip_path,
        backup_id=backup_id,
        base_url=str(request.base_url),
        public_url=settings.PUBLIC_URL,
        machine_id=machine.id,
        incluir_saude=incluir_saude,
    )
    backup.email_sent = email_sent or backup.email_sent
    registrar_resultado_email(db, machine, email_sent)
    db.commit()

    return {"status": "ok", "zip_size": zip_size, "email_sent": email_sent}


def _preparar_upload(db: Session, machine: Machine, backup_id: str, device_type: str, nome_arquivo: str,
                     tipo_padrao: str) -> tuple:
    """Validações do envio do ZIP (conta, backup da máquina, tipo e nome) e os dados da pasta de destino.

    Termina devolvendo a conexão ao pool (`encerrar_transacao`): o upload pode levar minutos (Mikrotik em túnel,
    disco lento) e antes a sessão ficava "idle in transaction" segurando uma conexão do pool durante todo o envio
    (pool esgotado em 24/11/2026). Por isso a pasta do Cliente vai como cópia simples (id e nome), sem lazy load.
    Retorna (backup, date_str, clean_device_type, filename, dados_da_pasta)."""
    _recusar_se_bloqueada(machine)
    backup = _backup_da_maquina_ou_404(db, machine, backup_id)

    clean_device_type = (device_type or tipo_padrao).strip().upper()
    if clean_device_type not in TIPOS_EQUIPAMENTO and clean_device_type != "MIXED":
        raise HTTPException(
            status_code=400,
            detail=f"Tipo de equipamento inválido: '{clean_device_type}'. Tipos permitidos: {TIPOS_EQUIPAMENTO} ou MIXED",
        )

    date_str = (backup.started_at or datetime.utcnow()).strftime("%d-%m-%Y")
    filename = nome_zip_com_maquina(
        _sanitize_name(machine.name), nome_arquivo or f"backup_{clean_device_type.lower()}_{date_str}.zip")

    customer = machine.customer
    pasta = {
        "machine_id": machine.id,
        "machine_name": machine.name,
        "customer": SimpleNamespace(id=customer.id, name=customer.name) if customer is not None else None,
    }
    encerrar_transacao(db)
    return backup, date_str, clean_device_type, filename, pasta


@router.post("/backup/upload/{backup_id}")
def upload_backup_zip(
    backup_id: str,
    request: Request,
    device_type: str = Query("NVR", description="Tipo de equipamento: NVR, OLT, ONU, PABX"),
    file: UploadFile = File(...),
    machine: Machine = Depends(get_current_machine),
    db: Session = Depends(get_db),
):
    """Agent uploads the ZIP file. Server stores it and sends email."""
    backup, date_str, clean_device_type, filename, pasta = _preparar_upload(
        db, machine, backup_id, device_type, file.filename, "NVR",
    )

    # Grava em streaming (chunks) com limite de tamanho; o nome é sanitizado e o
    # caminho final validado dentro do diretório da máquina (anti path traversal).
    # Sem transação aberta: a conexão do banco já voltou ao pool (_preparar_upload).
    try:
        zip_path, zip_size = save_zip_stream(
            date_str=date_str,
            device_type=clean_device_type,
            filename=filename,
            source=file.file,
            max_bytes=settings.MAX_UPLOAD_MB * 1024 * 1024,
            **pasta,
        )
    except UploadTooLargeError:
        raise HTTPException(
            status_code=413,
            detail=f"Arquivo excede o limite de {settings.MAX_UPLOAD_MB} MB",
        )
    except ValueError:
        raise HTTPException(status_code=400, detail="Nome de arquivo inválido")

    return _registrar_zip_recebido(
        db, request, machine, backup, backup_id, zip_path, zip_size, date_str,
    )


@router.put("/backup/upload-stream/{backup_id}")
async def upload_backup_zip_stream(
    backup_id: str,
    request: Request,
    device_type: str = Query("MIXED", description="Tipo de equipamento ou MIXED"),
    nome: str = Query("", description="Nome do arquivo ZIP"),
    machine: Machine = Depends(get_current_machine),
    db: Session = Depends(get_db),
):
    """Envio em túnel (agente do Mikrotik): o corpo é o ZIP, enviado enquanto é montado, sem arquivo no agente.
    Mesmas regras do envio comum; se a conexão cair no meio, nada é gravado (o `.part` é descartado)."""
    from starlette.concurrency import run_in_threadpool
    from starlette.requests import ClientDisconnect
    from services.storage_service import save_zip_async_stream

    # Banco fora do laço de eventos; a conexão volta ao pool antes do envio, que pode levar minutos
    backup, date_str, clean_device_type, filename, pasta = await run_in_threadpool(
        _preparar_upload, db, machine, backup_id, device_type, nome, "MIXED",
    )

    try:
        zip_path, zip_size = await save_zip_async_stream(
            date_str=date_str,
            device_type=clean_device_type,
            filename=filename,
            chunks=request.stream(),
            max_bytes=settings.MAX_UPLOAD_MB * 1024 * 1024,
            **pasta,
        )
    except UploadTooLargeError:
        raise HTTPException(status_code=413, detail=f"Arquivo excede o limite de {settings.MAX_UPLOAD_MB} MB")
    except ClientDisconnect:
        logger.warning("Envio em túnel interrompido pelo agente (backup %s); nada foi gravado", backup_id)
        raise HTTPException(status_code=400, detail="Envio interrompido")
    except ValueError:
        raise HTTPException(status_code=400, detail="Nome de arquivo inválido ou corpo vazio")

    return await run_in_threadpool(
        _registrar_zip_recebido, db, request, machine, backup, backup_id, zip_path, zip_size, date_str,
    )


class ResultadoEquipamento(BaseModel):
    """Correção do status de um equipamento num backup já relatado (agente em túnel)."""
    nome: str
    status: str = Field(..., min_length=1, max_length=40)


@router.post("/backup/{backup_id}/resultado")
def corrigir_resultado_equipamento(
    backup_id: str,
    body: ResultadoEquipamento,
    machine: Machine = Depends(get_current_machine),
    db: Session = Depends(get_db),
):
    """Agente em túnel (Mikrotik): o relatório sai antes do envio, com o status provisório; se a leitura ou o envio
    falhar no meio (tamanho/hash divergente, SMB caiu), o agente corrige o status do equipamento aqui."""
    backup = _backup_da_maquina_ou_404(db, machine, backup_id)

    novo = body.status.strip().upper()
    itens = [dict(i) if isinstance(i, dict) else i for i in (backup.nvr_results or [])]
    achou = False
    for item in itens:
        if isinstance(item, dict) and item.get("nome") == body.nome:
            item["status"] = novo
            achou = True
    if not achou:
        raise HTTPException(status_code=404, detail="Equipamento não consta neste backup")

    statuses = [i.get("status") for i in itens if isinstance(i, dict)]
    geral = ("OK" if all(s == "OK" for s in statuses) else
             "ERROR" if all(s == "ERRO" for s in statuses) else "PARTIAL")
    backup.nvr_results = itens          # reatribui: o JSON só é gravado se o objeto mudar
    backup.status = geral
    # Só mexe no status da máquina se este backup for o último dela
    if (machine.last_backup_at is not None and backup.finished_at is not None
            and abs((machine.last_backup_at - backup.finished_at).total_seconds()) < 1):
        machine.last_backup_status = geral
    db.commit()
    return {"status": "ok", "geral": geral}


@router.post("/eventos-sistema")
def receber_eventos_sistema(
    body: EventosSistemaReport,
    machine: Machine = Depends(get_current_machine),
    db: Session = Depends(get_db),
):
    """Recebe do agente Windows os eventos de disco, NTFS e desligamento inesperado, agrupados por hora."""
    gravados = eventos_sistema.registrar(db, machine.id, body.eventos, datetime.utcnow())
    db.commit()
    return {"status": "ok", "gravados": gravados}


@router.post("/logs")
def receive_agent_logs(
    body: LogsAgenteReport,
    machine: Machine = Depends(get_current_machine),
    db: Session = Depends(get_db),
):
    """Recebe lote de logs do agente Windows: avisos, erros e marcos ("agent_log") e, nos agentes que mandam o
    log inteiro, as demais linhas INFO ("agent_log_detalhe", podadas à parte em podar_logs)."""
    agora = datetime.utcnow()
    for item in body.logs:
        db.add(AgentLog(
            machine_id=machine.id,
            event_type=EVENTO_DETALHE if (item.detalhe and item.nivel == "INFO") else "agent_log",
            nivel=item.nivel,
            equipamento=item.equipamento,
            message=item.mensagem,
            created_at=agora - timedelta(seconds=item.segundos_atras),
        ))
    podar_logs(db, machine.id, agora)
    db.commit()
    return {"status": "ok", "gravados": len(body.logs)}
