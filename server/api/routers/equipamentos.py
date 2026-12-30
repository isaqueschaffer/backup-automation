"""
Router de Equipamentos de uma máquina (qualquer tipo de TIPOS_EQUIPAMENTO: NVR, OLT, DIGIFORT, DEFENSE, ANTENA...),
da Galeria de câmeras, da planilha VMS e dos pedidos ao agente (teste RTSP, "Testar conexão", leitura de câmeras,
comando de alarme). Substitui o router legado de NVRs (routers/nvrs.py).
"""
import asyncio
import copy
import logging
from datetime import datetime, timedelta
from typing import List, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.orm import Session, defer, joinedload

from auth import Contexto, exigir_super_admin, get_contexto, get_contexto_teste, operacao
from database import SessionLocal, get_db
from models import AgentLog, Machine, NVR, NVRCamera, NVRPlanilha
from routers._comum import senha_decifrada
from routers.agent import (
    equipamento_para_agente, mascarar_credenciais, pending_alarme_tasks, pending_onu_tasks, pending_rtsp_tasks,
    recursos_do_agente,
)
from routers.machines import check_machine_online
from services import leitura_cameras, teste_conexao
from schemas import (
    NVRCreate, NVRUpdate, NVRResponse, TIPOS_EQUIPAMENTO, NVRCameraResponse,
    NVRCameraSetPerfect, NVRCameraBulkImport, NVRCameraConfigItem, RTSPTestResponse,
    NVRCameraReferenciaNoite, AnaliseImagemConfig,
    NVRPlanilhaEntrada, NVRPlanilhaResposta, ConexaoTesteResponse, ComandoAlarmeRequest, ComandoAlarmeResultado,
    LeituraCamerasResponse, PosicaoDisco, PabxAvisos, ProvisionarOnuRequest, RenomearOnuRequest, ProvisionarOnuResultado,
)
from services import aviso_ping, discos_gravador, historico, provisionamento_onu, relatorio_pdf, situacao_atual
from services import analise_imagem
from services.agent_logs import registrar_alteracao
from services.agenda import TIPOS_SEM_BACKUP, agenda_de_dict, agenda_do_equipamento, descrever_agenda, faz_backup
from services.antenas import normalizar_config as normalizar_config_antena
from services import pabx as servico_pabx
from services.camera_offline import segundos_offline
from services.contas import maquina_bloqueada
from services.crypto_service import encrypt
from services.segredos_config import proteger_segredos, validar_acesso_remoto, validar_leitura_hikcentral
from services.escopo import obter_maquina
from services.gravacao_camera import sem_gravacao_prolongada
from services.licenca_unm import licenca_da_config
from services.dashboards.status_equipamentos import hikcentral_publico
from services.galeria_vms import (
    cameras_do_relatorio_sem_par,
    aprender_canais_rtsp,
    credenciais_dos_gravadores,
    canal_int as _canal_int,
    ip_valido,
    parear_cameras,
    ips_compartilhados,
    bloqueada_por_ip_compartilhado,
)
from services.planilha_vms import (
    casar_cameras_por_ip,
    gravadores_da_planilha,
    colunas_senha,
    mascarar_senhas,
    empacotar,
    desempacotar,
)
from services.storage_service import (
    salvar_imagem_referencia,
    pasta_imagens_do_nvr,
    mover_pasta_imagens,
)

logger = logging.getLogger(__name__)

TIPOS_VMS = ("DIGIFORT", "DEFENSE")
SENHA_CAMERA_PADRAO = "navarro@123"  # senha das câmeras da Galeria cadastradas sem senha

_MSG_RTSP_EM_ANDAMENTO = "Já existe um teste RTSP em andamento para esta máquina. Aguarde a conclusão e tente novamente."
_MSG_ALARME_EM_ANDAMENTO = "Já existe um comando de alarme em andamento nesta máquina. Aguarde."
_MSG_PLANILHA_SO_VMS = "Planilha só é suportada para DIGIFORT e DEFENSE."
# Consulta de câmeras que só usa nome, IP e canal: não traz as fotos do banco (centenas de kB por câmera)
_SEM_FOTOS = (defer(NVRCamera.perfect_image_base64), defer(NVRCamera.night_image_base64))

router = APIRouter(prefix="/api/v1/machines/{machine_id}/equipamentos", tags=["Equipamentos"])


def _get_machine_or_404(machine_id: UUID, db: Session, ctx: Contexto) -> Machine:
    """Máquina da conta do contexto (REGRA-010); de outra conta ou inexistente = 404."""
    return obter_maquina(db, ctx, machine_id)


def _obter_equipamento(db: Session, ctx: Contexto, machine_id: UUID, equipamento_id: UUID,
                       detail: str = "Equipamento não encontrado") -> tuple[Machine, NVR]:
    """Máquina (validada pela conta) e o equipamento dela; equipamento de outra máquina ou inexistente = 404."""
    machine = _get_machine_or_404(machine_id, db, ctx)
    eq = db.query(NVR).filter(NVR.id == equipamento_id, NVR.machine_id == machine_id).first()
    if not eq:
        raise HTTPException(status_code=404, detail=detail)
    return machine, eq


def _eh_vms(eq: NVR) -> bool:
    """DIGIFORT/DEFENSE: câmeras na Galeria, pareadas com o relatório do agente por nome/IP."""
    return (eq.tipo or "NVR").upper() in TIPOS_VMS


def _exigir_vms(eq: NVR, detail: str) -> None:
    """400 com `detail` se o equipamento não for DIGIFORT/DEFENSE."""
    if not _eh_vms(eq):
        raise HTTPException(status_code=400, detail=detail)


def _tipo_valido(tipo: str) -> str:
    """Tipo em maiúsculas; fora de TIPOS_EQUIPAMENTO = 400."""
    if tipo.upper() not in TIPOS_EQUIPAMENTO:
        raise HTTPException(status_code=400, detail=f"Tipo inválido. Tipos suportados: {TIPOS_EQUIPAMENTO}")
    return tipo.upper()


_ROTULOS_CAMPOS = {
    "tipo": "tipo", "name": "nome", "ip": "IP", "username": "usuário", "password": "senha", "active": "ativo/inativo",
    "agenda": "agenda do backup", "backup_sob_demanda": "backup só quando pedido",
}


def _agenda_do_corpo(agenda) -> Optional[dict]:
    """Agenda própria vinda do painel, normalizada (o dia que não se aplica à frequência é descartado); None = segue a
    da Máquina/Cliente."""
    return agenda_de_dict(agenda.model_dump()) if agenda is not None else None


def _config_antena(config: Optional[dict]) -> Optional[dict]:
    """Valida o cadastro de um equipamento ANTENA (MACs, porta SSH, prefixos); erro vira 400 com a mensagem do painel."""
    try:
        return normalizar_config_antena(config)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


def _config_pabx(config: Optional[dict]) -> Optional[dict]:
    """Valida o cadastro de um PABX (monitoramento e itens sem aviso); erro vira 400 com a mensagem do painel."""
    try:
        return servico_pabx.normalizar_config(config)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


def _campos_alterados(antes: dict, eq: NVR) -> List[str]:
    """Nomes dos campos do equipamento que mudaram (nunca os valores: senhas e segredos ficam fora do evento)."""
    alterados = [rotulo for campo, rotulo in _ROTULOS_CAMPOS.items() if getattr(eq, campo) != antes[campo]]
    antigo, novo = antes["config_extra"] or {}, eq.config_extra or {}
    chaves = sorted(k for k in set(antigo) | set(novo) if antigo.get(k) != novo.get(k))
    if chaves:
        alterados.append(f"configurações ({', '.join(chaves)})")
    return alterados


@router.get("", response_model=List[NVRResponse])
def list_equipamentos(
    machine_id: UUID,
    tipo: Optional[str] = Query(None, description="Filtrar por tipo: NVR, OLT, ONU, PABX"),
    db: Session = Depends(get_db),
    ctx: Contexto = Depends(get_contexto),
):
    """Lista os equipamentos de UMA máquina com a configuração e o status bruto (cada câmera com o histórico de
    gravação dia a dia): a resposta é grande e pode chegar cortada. Para contar câmeras ou ver problemas de um
    Cliente inteiro, use visao_geral_cliente ou consultar_cameras. Filtro opcional por tipo."""
    _get_machine_or_404(machine_id, db, ctx)
    q = db.query(NVR).filter(NVR.machine_id == machine_id)
    q = q.options(joinedload(NVR.machine).joinedload(Machine.customer))
    if tipo:
        q = q.filter(NVR.tipo == _tipo_valido(tipo))
    return q.all()


def _conferir_leitura_hikcentral(config) -> None:
    erro = validar_leitura_hikcentral(config)
    if erro:
        raise HTTPException(status_code=400, detail=erro)


@router.post(
    "",
    response_model=NVRResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[operacao("equipamentos")],
)
def create_equipamento(
    machine_id: UUID,
    body: NVRCreate,
    db: Session = Depends(get_db),
    ctx: Contexto = Depends(get_contexto),
):
    """Cadastra um novo equipamento para uma máquina."""
    _get_machine_or_404(machine_id, db, ctx)
    tipo = _tipo_valido(body.tipo or "NVR")

    config_extra = body.config_extra
    erro_acesso = validar_acesso_remoto(config_extra)
    if erro_acesso:
        raise HTTPException(status_code=400, detail=erro_acesso)
    if tipo == "ANTENA":
        config_extra = _config_antena(config_extra)
    elif tipo == "PABX":
        config_extra = _config_pabx(config_extra)

    config_protegida = proteger_segredos(config_extra)
    if tipo == "HIKCENTRAL":
        _conferir_leitura_hikcentral(config_protegida)

    equipamento = NVR(
        machine_id=machine_id,
        tipo=tipo,
        name=body.name,
        ip=body.ip,
        username=body.username,
        password=encrypt(body.password),
        config_extra=config_protegida,
        active=body.active,
        agenda=_agenda_do_corpo(body.agenda),
        backup_sob_demanda=False if tipo in TIPOS_SEM_BACKUP else bool(body.backup_sob_demanda),
    )
    db.add(equipamento)
    registrar_alteracao(db, machine_id, ctx.feito_por, f"cadastrou o equipamento '{body.name}' ({tipo}).", body.name)
    db.commit()
    db.refresh(equipamento)
    return equipamento


@router.put(
    "/{equipamento_id}",
    response_model=NVRResponse,
    dependencies=[operacao("equipamentos")],
)
def update_equipamento(
    machine_id: UUID,
    equipamento_id: UUID,
    body: NVRUpdate,
    db: Session = Depends(get_db),
    ctx: Contexto = Depends(get_contexto),
):
    """Atualiza um equipamento existente."""
    machine, eq = _obter_equipamento(db, ctx, machine_id, equipamento_id)

    tipo_final = _tipo_valido(body.tipo) if body.tipo else (eq.tipo or "").upper()
    if (
        tipo_final not in TIPOS_SEM_BACKUP
        and machine.customer is not None
        and machine.customer.backup_sob_demanda
        and "backup_sob_demanda" in body.model_fields_set
        and body.backup_sob_demanda is not None
        and bool(body.backup_sob_demanda) != bool(eq.backup_sob_demanda)
    ):
        raise HTTPException(
            status_code=400,
            detail=f"Backup só quando pedido definido pelo cliente '{machine.customer.name}'. Altere no cliente.",
        )

    nome_antigo = eq.name
    antes = {c: copy.deepcopy(getattr(eq, c))
             for c in ("tipo", "name", "ip", "username", "password", "active", "config_extra", "agenda",
                       "backup_sob_demanda")}

    # Agenda: ausente mantém; null explícito volta a seguir a da Máquina/Cliente
    if "agenda" in body.model_fields_set:
        eq.agenda = _agenda_do_corpo(body.agenda)

    for field, value in body.model_dump(exclude_none=True).items():
        if field == "agenda":
            continue
        if field == "password" and value:
            eq.password = encrypt(value)
        elif field == "config_extra":
            erro_acesso = validar_acesso_remoto(value)
            if erro_acesso:
                raise HTTPException(status_code=400, detail=erro_acesso)
            if (body.tipo or eq.tipo or "").upper() == "ANTENA":
                value = _config_antena(value)
            elif (body.tipo or eq.tipo or "").upper() == "PABX":
                value = _config_pabx(value)
            eq.config_extra = proteger_segredos(value, eq.config_extra)
            if (body.tipo or eq.tipo or "").upper() == "HIKCENTRAL":
                _conferir_leitura_hikcentral(eq.config_extra)
                if not (eq.config_extra or {}).get("ler_api"):
                    eq.hikcentral_status = None
        elif field == "tipo" and value:
            eq.tipo = _tipo_valido(value)
        else:
            setattr(eq, field, value)

    if (eq.tipo or "").upper() in TIPOS_SEM_BACKUP:
        eq.backup_sob_demanda = False

    alterados = _campos_alterados(antes, eq)
    if alterados:
        renomeou = f" (antes '{nome_antigo}')" if eq.name != nome_antigo else ""
        registrar_alteracao(
            db, machine_id, ctx.feito_por,
            f"alterou o equipamento '{eq.name}'{renomeou}: {', '.join(alterados)}.", eq.name,
        )
    db.commit()
    db.refresh(eq)

    if eq.name != nome_antigo:
        try:
            customer = eq.machine.customer if eq.machine else None
            mover_pasta_imagens(
                pasta_imagens_do_nvr(customer, eq.machine.name, nome_antigo),
                pasta_imagens_do_nvr(customer, eq.machine.name, eq.name),
            )
        except Exception:
            logger.exception("Falha ao mover pasta de imagens do NVR %s após renomear", eq.id)

    return eq


@router.delete(
    "/{equipamento_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[operacao("equipamentos")],
)
def delete_equipamento(
    machine_id: UUID,
    equipamento_id: UUID,
    db: Session = Depends(get_db),
    ctx: Contexto = Depends(get_contexto),
):
    """Remove um equipamento."""
    _, eq = _obter_equipamento(db, ctx, machine_id, equipamento_id)
    registrar_alteracao(db, machine_id, ctx.feito_por, f"removeu o equipamento '{eq.name}' ({eq.tipo}).", eq.name)
    db.delete(eq)
    db.commit()


@router.post("/{equipamento_id}/trigger-backup", dependencies=[operacao("backups")])
def trigger_backup_equipamento(
    machine_id: UUID,
    equipamento_id: UUID,
    db: Session = Depends(get_db),
    ctx: Contexto = Depends(get_contexto),
):
    """Pede o backup só deste equipamento, fora da agenda dele (vale no próximo ping do agente). Agentes anteriores à
    1.1.75 não sabem fazer um equipamento só e fazem o backup da máquina inteira."""
    machine, eq = _obter_equipamento(db, ctx, machine_id, equipamento_id)
    if not faz_backup(eq):
        raise HTTPException(status_code=400, detail="Este equipamento está inativo ou não tem backup (câmera/antena).")
    if machine.backup_requested and machine.backup_equipamentos is None:
        pass  # já há um backup da máquina inteira pedido: ele inclui este equipamento
    else:
        ids = list(machine.backup_equipamentos or []) if machine.backup_requested else []
        if str(eq.id) not in ids:
            ids.append(str(eq.id))
        machine.backup_equipamentos = ids  # reatribui: o JSON só é gravado se o objeto mudar
        machine.backup_requested = True
    registrar_alteracao(db, machine.id, ctx.feito_por,
                        f"solicitou o backup só do equipamento '{eq.name}' pelo painel "
                        f"(agenda: {descrever_agenda(agenda_do_equipamento(eq, machine))}).", eq.name)
    db.commit()
    return {"status": "ok", "message": f"Backup do equipamento {eq.name} solicitado"}


@router.post(
    "/{equipamento_id}/test-rtsp",
    response_model=RTSPTestResponse,
)
async def test_equipamento_rtsp(
    machine_id: UUID,
    equipamento_id: UUID,
    canal: Optional[int] = Query(None),
    modo: str = Query("ao_vivo", pattern="^(ao_vivo|referencia|noite)$"),
    nome: Optional[str] = Query(None, max_length=200),
    db: Session = Depends(get_db),
    ctx: Contexto = Depends(get_contexto_teste),
):
    """Captura um frame delegando a tarefa ao agente local via long-polling.

    modo "ao_vivo": frame ao vivo (teste de conexão).
    modo "referencia": ao vivo; se a câmera estiver offline, o frame mais recente da gravação (agente >= 1.1.6).
    modo "noite": madrugada mais recente com gravação; o servidor já salva como imagem da noite do canal.
    O VISUALIZADOR só pode o "ao_vivo", e nada da captura é gravado (nem a câmera recuperada do relatório).

    Todo acesso ao banco roda em thread (asyncio.to_thread), como no ping: consulta síncrona aqui dentro bloqueava o
    laço de eventos e, com o pool cheio, travava todos os pings (API fora do ar em 23/11/2026).
    """
    machine_id_str = str(machine_id)
    preparo = await asyncio.to_thread(
        _preparar_teste_rtsp, db, ctx, machine_id, equipamento_id, canal, modo, nome, machine_id_str
    )
    if isinstance(preparo, RTSPTestResponse):
        return preparo
    task_data, is_vms, nome_camera = preparo

    # Conferido de novo aqui, sem `await` até a inclusão: dois pedidos simultâneos podem ter passado juntos
    # pela conferência feita na thread.
    if machine_id_str in pending_rtsp_tasks:
        raise HTTPException(status_code=409, detail=_MSG_RTSP_EM_ANDAMENTO)
    event = asyncio.Event()
    entry = {"task": task_data, "event": event, "result": None, "sent": False}
    pending_rtsp_tasks[machine_id_str] = entry
    aviso_ping.acordar(machine_id_str)
    try:
        # Libera a conexão do banco durante a espera (a captura pela gravação pode levar ~2 min)
        await asyncio.to_thread(db.close)

        # Ao vivo: até 55s. Pela gravação: busca dia a dia no NVR (o agente desiste em ~100s + envio).
        espera = 55.0 if modo == "ao_vivo" else 130.0
        try:
            await asyncio.wait_for(event.wait(), timeout=espera)
        except asyncio.TimeoutError:
            return RTSPTestResponse(success=False, error_message="FALHA: O Agente local não respondeu ao comando a tempo. Verifique se o agente está online.")
    finally:
        # Sempre remove a tarefa (timeout, cancelamento ou sucesso); pop evita KeyError
        if pending_rtsp_tasks.get(machine_id_str) is entry:
            pending_rtsp_tasks.pop(machine_id_str, None)

    result = entry.get("result")
    if not result:
        return RTSPTestResponse(success=False, error_message="FALHA: Agente respondeu, mas sem dados válidos.")

    if modo == "noite":
        if result.success and not result.horario and not is_vms:
            # Agente antigo capturou ao vivo: não é imagem da noite
            return RTSPTestResponse(success=False, error_message="Atualize o agente desta máquina para a versão 1.1.6 ou superior para capturar a imagem da noite pelo painel.")
        await asyncio.to_thread(_gravar_resultado_noite, db, equipamento_id, canal, nome_camera or nome, result, is_vms)

    return result


def _preparar_teste_rtsp(db: Session, ctx: Contexto, machine_id: UUID, equipamento_id: UUID, canal: Optional[int],
                         modo: str, nome: Optional[str], machine_id_str: str):
    """Parte síncrona do teste RTSP (roda em thread): validações, câmera recuperada do relatório e auditoria.
    Devolve um RTSPTestResponse (resposta antecipada) ou (task_data, is_vms, nome_da_camera)."""
    so_testa = ctx.somente_leitura  # passou por get_contexto_teste sendo somente leitura = VISUALIZADOR
    if so_testa and modo != "ao_vivo":
        raise HTTPException(status_code=403, detail="Seu usuário só pode capturar a imagem ao vivo, sem salvar.")
    _, eq = _obter_equipamento(db, ctx, machine_id, equipamento_id)
    is_vms = _eh_vms(eq)
    if modo == "noite" and (eq.tipo or "").upper() == "DIGIFORT" and not ctx.super_admin:
        # No Digifort a "noite" é uma captura ao vivo; só a Trilan (super admin) grava a imagem da noite (16/12/2026)
        raise HTTPException(status_code=403, detail="A captura da imagem da noite do Digifort é feita só pela Trilan.")
    if is_vms and not canal:
        raise HTTPException(status_code=422, detail="Informe o canal da câmera.")
    if modo != "ao_vivo" and not canal:
        raise HTTPException(status_code=422, detail="Informe o canal para capturar da gravação.")

    # Só 1 teste RTSP por máquina por vez (o dicionário é indexado pela máquina).
    # LIMITAÇÃO: o estado fica na memória do processo; requer 1 worker uvicorn.
    if machine_id_str in pending_rtsp_tasks:
        raise HTTPException(status_code=409, detail=_MSG_RTSP_EM_ANDAMENTO)

    cam_db = None
    if is_vms:
        cam_db = db.query(NVRCamera).filter(NVRCamera.nvr_id == equipamento_id, NVRCamera.canal == canal).first()
        if not cam_db or not cam_db.ip:
            # Câmera detectada pelo agente e ainda sem IP na Galeria: usa o IP do relatório
            todas = db.query(NVRCamera).options(*_SEM_FOTOS).filter(NVRCamera.nvr_id == equipamento_id).all()
            st_cam = next((st for _, st, _c, ch in parear_cameras(todas, eq.last_recording_status or [])
                           if ch == canal and st is not None), None)
            ip_recup = ip_valido(st_cam.get("ip")) if st_cam else ""
            if ip_recup:
                mod_recup = (st_cam.get("modelo") or "").strip() or "Hikvision"
                if so_testa:
                    # VISUALIZADOR: usa o IP do relatório só nesta captura, sem cadastrar a câmera
                    cam_db = NVRCamera(nvr_id=equipamento_id, canal=canal, nome=st_cam.get("nome") or f"Canal {canal}",
                                       ip=ip_recup, username=(cam_db.username if cam_db else None) or "admin",
                                       password=(cam_db.password if cam_db else None) or encrypt(SENHA_CAMERA_PADRAO),
                                       modelo=mod_recup, canal_rtsp=cam_db.canal_rtsp if cam_db else None)
                elif not cam_db:
                    cam_db = NVRCamera(
                        nvr_id=equipamento_id,
                        canal=canal,
                        nome=st_cam.get("nome") or f"Canal {canal}",
                        ip=ip_recup,
                        username="admin",
                        password=encrypt(SENHA_CAMERA_PADRAO),
                        modelo=mod_recup
                    )
                    db.add(cam_db)
                else:
                    cam_db.ip = ip_recup
                if not so_testa:
                    db.commit()
                    db.refresh(cam_db)
            else:
                return RTSPTestResponse(success=False, error_message="Câmera sem endereço IP configurado na galeria. Importe o CSV ou configure o IP da câmera.")

        todas = db.query(NVRCamera).options(*_SEM_FOTOS).filter(NVRCamera.nvr_id == equipamento_id).all()
        if bloqueada_por_ip_compartilhado(cam_db, todas):
            return RTSPTestResponse(
                success=False,
                error_message=f"O IP {cam_db.ip} é usado por mais de uma câmera (gravador ou encoder com vários canais). Edite a câmera e informe o canal dela no equipamento.",
            )

        task_data = {
            "equipamento_id": str(eq.id),
            "ip": cam_db.ip.strip(),
            "modelo": cam_db.modelo or "Hikvision",
            "marca": cam_db.modelo or "Hikvision",
            "username": cam_db.username or "admin",
            "password": senha_decifrada(cam_db.password, SENHA_CAMERA_PADRAO),
            "canal": cam_db.canal_rtsp or 1,
            "gravador": bool(cam_db.canal_rtsp),  # canal de DVR/NVR: com modelo ONVIF o canal entra na URL
            "stream_principal": True,
            "direct_camera": True,
            "modo": modo,
        }
    else:
        marca = (eq.config_extra or {}).get("marca", "") or ""
        if not marca and any(isinstance(st, dict) and st.get("canal_guid") for st in (eq.last_recording_status or [])):
            # NVR sem marca cadastrada: o backup detecta sozinho, mas o teste RTSP precisa saber.
            # Só NVR Motorola (NVMS-9000) reporta `canal_guid` no relatório de gravação.
            marca = "Motorola"

        task_data = {
            "equipamento_id": str(eq.id),
            "ip": eq.ip.strip(),
            "modelo": (eq.config_extra or {}).get("modelo", ""),
            "marca": marca,
            "username": eq.username or "admin",
            "password": senha_decifrada(eq.password, SENHA_CAMERA_PADRAO),
            "canal": canal,
            "modo": modo,  # agentes < 1.1.6 ignoram e capturam ao vivo
        }

    # Lido antes do commit da auditoria: depois dele os objetos expiram e lê-los no laço faria SELECT lá
    nome_camera = cam_db.nome if cam_db is not None else None
    if modo == "ao_vivo":
        alvo = f"da câmera '{nome_camera}'" if cam_db is not None else ""
        registrar_alteracao(db, machine_id, ctx.feito_por,
                            f"testou a captura ao vivo {alvo} do equipamento '{eq.name}' (sem salvar).".replace("  ", " "), eq.name)
        db.commit()
    return task_data, is_vms, nome_camera


def _gravar_resultado_noite(db: Session, equipamento_id: UUID, canal: Optional[int], nome: Optional[str],
                            result: RTSPTestResponse, is_vms: bool) -> None:
    """Resultado da captura da noite (roda em thread): salva a imagem ou marca o motivo da falha na galeria."""
    if result.success:
        if not result.horario:
            # Câmera direta (DIGIFORT/DEFENSE): capturada ao vivo pelo agente, sem horário de gravação
            # (NVR sem horário já foi recusado antes, na rota)
            result.horario = datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%S")
        _salvar_imagem_noite(db, equipamento_id, canal, nome, result)
        return
    # Mostra o motivo na galeria (a imagem anterior, se houver, é mantida)
    nvr = db.query(NVR).filter(NVR.id == equipamento_id).first()
    if nvr is not None:
        _marcar_imagem_noite(db, nvr, canal, {"status": "FALHA", "motivo": mascarar_credenciais(result.error_message), "horario": None},
                             nome)
        db.commit()


def _gravadores_da_planilha_guardada(db: Session, nvr_id: UUID) -> list:
    """DVR/NVR da última planilha importada neste equipamento (lista vazia sem planilha ou se ela não puder ser lida)."""
    pl = db.query(NVRPlanilha).filter(NVRPlanilha.nvr_id == nvr_id).first()
    if pl is None:
        return []
    try:
        return gravadores_da_planilha(desempacotar(pl.dados), pl.linha_cabecalho)
    except Exception:
        logger.warning("Não foi possível ler os gravadores da planilha guardada do equipamento %s", nvr_id)
        return []


def _salvar_imagem_noite(db: Session, nvr_id: UUID, canal: int, nome: Optional[str], result: RTSPTestResponse) -> None:
    """Salva a imagem da noite capturada pelo painel, como o envio do backup faria."""
    try:
        horario = datetime.fromisoformat(result.horario)  # horário exibido no NVR (naive), igual ao backup
    except ValueError:
        horario = None
    nvr = db.query(NVR).filter(NVR.id == nvr_id).first()
    if nvr is None:
        return
    camera = db.query(NVRCamera).filter(NVRCamera.nvr_id == nvr_id, NVRCamera.canal == canal).first()
    if camera is None:
        camera = NVRCamera(nvr_id=nvr_id, canal=canal, nome=nome or f"Canal {canal}")
        db.add(camera)
    elif nome:
        camera.nome = nome
    camera.night_image_base64 = result.image_base64
    camera.night_image_date = horario
    if nvr.analise_imagem_ativa:
        analise_imagem.analisar_camera(camera, "noite")

    _marcar_imagem_noite(db, nvr, canal, {"status": "OK", "motivo": None, "horario": result.horario}, camera.nome)
    db.commit()


def _marcar_imagem_noite(db: Session, nvr: NVR, canal: int, info: dict, nome: Optional[str] = None) -> None:
    """Grava o status da captura da noite do canal em `last_recording_status` (lido pela galeria).
    Em DIGIFORT/DEFENSE o canal é o da Galeria: a entrada do relatório vem do pareamento por nome/IP."""
    relatorio = list(nvr.last_recording_status or [])
    if _eh_vms(nvr):
        cameras_db = db.query(NVRCamera).options(*_SEM_FOTOS).filter(NVRCamera.nvr_id == nvr.id).all()
        alvo = next((i for i, _st, _c, ch in parear_cameras(cameras_db, relatorio) if i is not None and ch == canal), None)
        if alvo is not None:
            relatorio[alvo] = {**relatorio[alvo], "imagem_noite": info}
        elif nome:
            relatorio.append({"canal": canal, "nome": nome, "imagem_noite": info})
    else:
        relatorio = [{**st, "imagem_noite": info} if isinstance(st, dict) and _canal_int(st.get("canal")) == canal else st
                     for st in relatorio]
    nvr.last_recording_status = relatorio


# ─── Testar conexão, leitura de câmeras e discos do gravador ───────────────

@router.post("/{equipamento_id}/testar-conexao", response_model=ConexaoTesteResponse)
def testar_conexao(
    machine_id: UUID,
    equipamento_id: UUID,
    db: Session = Depends(get_db),
    ctx: Contexto = Depends(get_contexto_teste),
):
    """Pede ao agente da máquina que teste a conexão com o equipamento (alcance do IP, login e leitura; na OLT, já
    lê e envia o status das ONUs). Volta na hora com o `task_id`; o andamento sai em GET .../testar-conexao/{task_id}.
    Pedido repetido com um teste em andamento devolve o mesmo teste."""
    machine, eq = _obter_equipamento(db, ctx, machine_id, equipamento_id)
    if not check_machine_online(machine):
        return teste_conexao.falha_imediata(
            str(eq.id), "A máquina está offline: o agente precisa estar em comunicação com o servidor para testar.")
    task = equipamento_para_agente(machine, eq).model_dump()
    resposta = teste_conexao.criar(str(machine_id), str(eq.id), task)
    registrar_alteracao(db, machine_id, ctx.feito_por, f"testou a conexão do equipamento '{eq.name}'.", eq.name)
    db.commit()
    return resposta


@router.get("/{equipamento_id}/testar-conexao/{task_id}", response_model=ConexaoTesteResponse)
def andamento_teste_conexao(
    machine_id: UUID,
    equipamento_id: UUID,
    task_id: str,
    db: Session = Depends(get_db),
    ctx: Contexto = Depends(get_contexto),
):
    """Andamento do "Testar conexão" (o painel consulta a cada segundo)."""
    _get_machine_or_404(machine_id, db, ctx)
    estado = teste_conexao.estado(str(machine_id), task_id)
    if estado is None or estado["equipamento_id"] != str(equipamento_id):
        raise HTTPException(status_code=404, detail="Teste não encontrado (expirou ou o servidor reiniciou).")
    return estado


@router.post("/{equipamento_id}/ler-cameras", response_model=LeituraCamerasResponse)
def ler_cameras(
    machine_id: UUID,
    equipamento_id: UUID,
    db: Session = Depends(get_db),
    ctx: Contexto = Depends(get_contexto_teste),
):
    """Pede ao agente que leia agora as câmeras e as gravações de um NVR, Digifort ou Defense, sem backup. A lista de
    câmeras chega em segundos e a verificação dos 15 dias depois; o andamento sai em GET .../ler-cameras.
    Pedido repetido com uma leitura em andamento devolve a mesma leitura."""
    machine, eq = _obter_equipamento(db, ctx, machine_id, equipamento_id)
    if (eq.tipo or "NVR").upper() not in leitura_cameras.TIPOS_COM_LEITURA:
        raise HTTPException(status_code=400, detail="Este tipo de equipamento não tem câmeras para ler.")
    if not eq.active:
        return leitura_cameras.falha_imediata(str(eq.id), "O equipamento está pausado: retome para ler as câmeras.")
    if maquina_bloqueada(machine):
        return leitura_cameras.falha_imediata(str(eq.id), "Conta bloqueada: leitura suspensa até a renovação.")
    if not check_machine_online(machine):
        return leitura_cameras.falha_imediata(
            str(eq.id), "A máquina está offline: o agente precisa estar em comunicação com o servidor para ler.")
    resposta, nova = leitura_cameras.criar(str(machine_id), str(eq.id), equipamento_para_agente(machine, eq).model_dump())
    if nova:
        registrar_alteracao(db, machine_id, ctx.feito_por,
                            f"pediu a leitura das câmeras e gravações do equipamento '{eq.name}'.", eq.name)
        db.commit()
    return resposta


@router.get("/{equipamento_id}/ler-cameras", response_model=Optional[LeituraCamerasResponse])
def andamento_leitura_cameras(
    machine_id: UUID,
    equipamento_id: UUID,
    db: Session = Depends(get_db),
    ctx: Contexto = Depends(get_contexto),
):
    """Leitura de câmeras e gravações em andamento (ou terminada há pouco) do equipamento; null se não há."""
    _get_machine_or_404(machine_id, db, ctx)
    return leitura_cameras.estado(str(machine_id), str(equipamento_id))


@router.post("/{equipamento_id}/discos/vazio", response_model=NVRResponse, dependencies=[operacao("equipamentos")])
def marcar_disco_vazio(
    machine_id: UUID,
    equipamento_id: UUID,
    body: PosicaoDisco,
    db: Session = Depends(get_db),
    ctx: Contexto = Depends(get_contexto),
):
    """Marca como vazia, de propósito, uma posição de HD do gravador que aparece como "disco sumiu"."""
    _, eq = _obter_equipamento(db, ctx, machine_id, equipamento_id)
    telemetria = discos_gravador.marcar_posicao_vazia(eq.last_telemetry_status, body.device)
    if telemetria is None:
        raise HTTPException(status_code=400, detail="Esta posição não está sem disco: atualize a tela e confira.")
    eq.last_telemetry_status = telemetria
    historico.sincronizar_estados(db, machine_id, "HD", {body.device: (body.device, "OK", None)}, datetime.utcnow(),
                                  equipamento=eq, prefixos_completos=[])
    registrar_alteracao(db, machine_id, ctx.feito_por,
                        f"marcou a posição '{body.device}' do equipamento '{eq.name}' como sem disco.", eq.name)
    db.commit()
    db.refresh(eq)
    return eq


# ─── Status guardado: antenas e OLTs (UNM2000) ─────────────────────────────

@router.get("/{id}/antena-status")
def get_antena_status(
    machine_id: UUID,
    id: UUID,
    db: Session = Depends(get_db),
    ctx: Contexto = Depends(get_contexto),
):
    """Último status das antenas de um equipamento ANTENA (lido pelo agente no MikroTik). Vazio se ainda não chegou."""
    _, nvr = _obter_equipamento(db, ctx, machine_id, id)
    if (nvr.tipo or "").upper() != "ANTENA":
        raise HTTPException(status_code=400, detail="Este equipamento não é do tipo ANTENA.")
    return nvr.antena_status or {"atualizado_em": None, "erro": None, "mikrotik": {}, "antenas": [], "descobertas": []}


@router.get("/{id}/olt-status")
def get_olt_status(
    machine_id: UUID,
    id: UUID,
    db: Session = Depends(get_db),
    ctx: Contexto = Depends(get_contexto),
):
    """Último status GUARDADO das OLTs/ONUs (o agente manda a cada 30 s a 5 min). Para o status de agora, use
    GET /api/v1/consultas/onus (consultar_onus), que pede a leitura da OLT na hora. Vazio se ainda não chegou."""
    _, nvr = _obter_equipamento(db, ctx, machine_id, id)
    status_olt = nvr.olt_status or {"atualizado_em": None, "olts": []}
    return {**status_olt, "licenca": licenca_da_config(nvr.config_extra)}


# ─── HikCentral ─────────────────────────────────────────────────────────────

@router.get("/{id}/hikcentral")
def get_hikcentral_status(
    machine_id: UUID,
    id: UUID,
    db: Session = Depends(get_db),
    ctx: Contexto = Depends(get_contexto),
):
    """Última leitura do HikCentral (alarmes, backup próprio, saúde, licença, gravadores), com os problemas já
    classificados. `status` null enquanto o agente não enviou ou com a leitura desligada."""
    _, nvr = _obter_equipamento(db, ctx, machine_id, id)
    agora = datetime.utcnow()
    return {
        "ler_api": bool((nvr.config_extra or {}).get("ler_api")),
        "atualizado_em": (nvr.hikcentral_status or {}).get("atualizado_em"),
        "status": hikcentral_publico(nvr.hikcentral_status, publico=False, agora=agora),
    }


# ─── PABX (Issabel) ─────────────────────────────────────────────────────────

def _obter_pabx(db: Session, ctx: Contexto, machine_id: UUID, equipamento_id: UUID) -> NVR:
    _, nvr = _obter_equipamento(db, ctx, machine_id, equipamento_id)
    if (nvr.tipo or "").upper() != "PABX":
        raise HTTPException(status_code=400, detail="Este equipamento não é do tipo PABX.")
    return nvr


def _resposta_pabx(nvr: NVR) -> dict:
    vazio = {"atualizado_em": None, "erro": None, "asterisk": {}, "ramais": [], "troncos": [], "registros": [],
             "filas": [], "saude": {}, "avisos": []}
    return {**vazio, **(nvr.pabx_status or {}), "monitorar": servico_pabx.monitorado(nvr.config_extra),
            "sem_aviso": sorted(servico_pabx.sem_aviso(nvr.config_extra))}


@router.get("/{id}/pabx-status")
def get_pabx_status(
    machine_id: UUID,
    id: UUID,
    db: Session = Depends(get_db),
    ctx: Contexto = Depends(get_contexto),
):
    """Último estado de um PABX Issabel lido pelo agente a cada 3 min: ramais (online/offline, aparelho, desde
    quando), troncos, registros no provedor, filas (atendidas, abandonadas, quem atende) e saúde (memória, disco,
    relógio, último backup guardado). Vazio se ainda não chegou."""
    return _resposta_pabx(_obter_pabx(db, ctx, machine_id, id))


@router.put("/{id}/pabx-avisos", dependencies=[operacao("equipamentos")])
def put_pabx_avisos(
    machine_id: UUID,
    id: UUID,
    body: PabxAvisos,
    db: Session = Depends(get_db),
    ctx: Contexto = Depends(get_contexto),
):
    """Define os ramais e troncos do PABX que NÃO geram notificação ("ramal:1009", "tronco:LINHA"). Lista completa."""
    from services.notificacoes import verificar_pabx_equipamento

    nvr = _obter_pabx(db, ctx, machine_id, id)
    try:
        itens = servico_pabx.normalizar_sem_aviso(body.sem_aviso)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    nvr.config_extra = {**(nvr.config_extra or {}), "sem_aviso": itens}
    registrar_alteracao(db, machine_id, ctx.feito_por,
                        f"alterou os avisos do PABX '{nvr.name}': {len(itens)} ramal(is)/tronco(s) sem aviso.", nvr.name)
    db.commit()
    try:
        verificar_pabx_equipamento(db, nvr)  # fecha na hora os avisos do que foi desmarcado
        db.commit()
    except Exception:
        logger.exception("Falha ao reavaliar os avisos do PABX '%s'", nvr.name)
        db.rollback()
    db.refresh(nvr)
    return _resposta_pabx(nvr)


# ─── Alarmes (DEFENSE) ──────────────────────────────────────────────────────

@router.get("/{id}/alarmes")
def get_alarmes_status(
    machine_id: UUID,
    id: UUID,
    db: Session = Depends(get_db),
    ctx: Contexto = Depends(get_contexto),
):
    """Último status das centrais de alarme de um DEFENSE, enviado pelo agente. Vazio se ainda não chegou."""
    _, nvr = _obter_equipamento(db, ctx, machine_id, id)
    return nvr.last_alarm_status or {"atualizado_em": None, "ip": None, "erro": None, "alarmes": [], "incendio": []}


ESPERA_COMANDO_ALARME_S = 75.0  # ping a cada 15s + login + comando no painel (o agente espera até 30s pela central)


def _registrar_comando_alarme(machine_id: UUID, nvr_nome: str, mensagem: str, nivel: str, usuario: Optional[str] = None) -> None:
    """Grava o pedido ou o resultado do comando nos logs da máquina, em sessão própria (a da rota já foi liberada).
    `usuario` só no pedido (quem clicou): é o que faz o comando aparecer na tela de Auditoria."""
    with SessionLocal() as sessao:
        sessao.add(AgentLog(machine_id=machine_id, event_type="alarme_comando", message=mensagem, nivel=nivel,
                            equipamento=nvr_nome, usuario=usuario))
        sessao.commit()


@router.post("/{id}/alarmes/comando", response_model=ComandoAlarmeResultado, dependencies=[operacao("alarmes")])
async def comandar_central_alarme(
    machine_id: UUID,
    id: UUID,
    body: ComandoAlarmeRequest,
    db: Session = Depends(get_db),
    ctx: Contexto = Depends(get_contexto),
):
    """Arma ou desarma uma central de alarme do DEFENSE pelo agente da máquina (o painel de alarmes só existe na rede
    do cliente). Só ADMIN da conta e super admin (o get_contexto barra LEITURA e conta vencida em POST). Espera o
    resultado do agente e registra o pedido e o resultado nos logs da máquina.

    Todo acesso ao banco roda em thread (asyncio.to_thread), como no ping: consulta síncrona no laço de eventos
    travava todos os pings com o pool cheio (23/11/2026)."""
    machine_id_str = str(machine_id)
    task, nvr_nome, nome_central, acao_texto = await asyncio.to_thread(
        _preparar_comando_alarme, db, ctx, machine_id, id, body, machine_id_str
    )

    # Conferido de novo aqui, sem `await` até a inclusão: dois pedidos simultâneos podem ter passado juntos pela thread
    if machine_id_str in pending_alarme_tasks:
        raise HTTPException(status_code=409, detail=_MSG_ALARME_EM_ANDAMENTO)
    entry = {"task": task, "event": asyncio.Event(), "result": None, "sent": False}
    pending_alarme_tasks[machine_id_str] = entry
    aviso_ping.acordar(machine_id_str)
    try:
        await asyncio.to_thread(db.close)  # não segura a conexão do banco durante a espera

        await asyncio.to_thread(
            _registrar_comando_alarme, machine_id, nvr_nome,
            f"{ctx.feito_por} pediu para {acao_texto} a central '{nome_central}'.", "INFO", ctx.feito_por,
        )
        try:
            await asyncio.wait_for(entry["event"].wait(), timeout=ESPERA_COMANDO_ALARME_S)
            resultado = entry["result"] or ComandoAlarmeResultado(sucesso=False, mensagem="O agente respondeu sem resultado.")
        except asyncio.TimeoutError:
            resultado = ComandoAlarmeResultado(
                sucesso=False,
                mensagem="O agente não respondeu a tempo (agente offline ou ocupado).",
            )
    finally:
        if pending_alarme_tasks.get(machine_id_str) is entry:
            pending_alarme_tasks.pop(machine_id_str, None)

    situacao = "concluído" if resultado.sucesso else "falhou"
    await asyncio.to_thread(
        _registrar_comando_alarme,
        machine_id, nvr_nome,
        f"Comando para {acao_texto} a central '{nome_central}' {situacao}" + (f": {resultado.mensagem}" if resultado.mensagem else "."),
        "INFO" if resultado.sucesso else "ERROR",
    )
    return resultado


def _preparar_comando_alarme(db: Session, ctx: Contexto, machine_id: UUID, id: UUID, body: ComandoAlarmeRequest,
                             machine_id_str: str):
    """Parte síncrona do comando de alarme (roda em thread): validações e montagem da tarefa do agente.
    Devolve (task, nome_do_equipamento, nome_da_central, acao_texto)."""
    machine, nvr = _obter_equipamento(db, ctx, machine_id, id)
    if (nvr.tipo or "").upper() != "DEFENSE":
        raise HTTPException(status_code=404, detail="Equipamento não encontrado")
    central = next((c for c in (nvr.last_alarm_status or {}).get("alarmes") or []
                    if isinstance(c, dict) and str(c.get("id")) == body.central_id), None)
    if not central:
        raise HTTPException(status_code=404, detail="Central de alarme não encontrada no último status do agente")
    if not check_machine_online(machine):
        raise HTTPException(status_code=409, detail="O agente desta máquina está offline: o comando não pode ser entregue.")

    if machine_id_str in pending_alarme_tasks:
        raise HTTPException(status_code=409, detail=_MSG_ALARME_EM_ANDAMENTO)

    try:
        porta = int((nvr.config_extra or {}).get("porta_alarme") or 3001)
    except (TypeError, ValueError):
        porta = 3001
    acao_texto = "armar" if body.acao == "ARMAR" else "desarmar"
    nome_central = central.get("nome") or body.central_id
    task = {
        "equipamento_id": str(nvr.id), "equipamento": nvr.name, "ip": nvr.ip.strip(), "porta": porta,
        "username": nvr.username or "system", "password": senha_decifrada(nvr.password, ""),
        "central_id": body.central_id, "acao": body.acao,
    }
    return task, nvr.name, nome_central, acao_texto


# ─── Provisionamento de ONU (OLT FiberHome) ─────────────────────────────────

ESPERA_PROVISIONAMENTO_S = 105.0  # ping (até 15 s) + login Telnet (com 1 nova tentativa) + comandos e o save
_MSG_ONU_EM_ANDAMENTO = "Já existe um provisionamento de ONU em andamento nesta máquina. Aguarde."


def _registrar_pedido_onu(machine_id: UUID, nvr_nome: str, mensagem: str, nivel: str, usuario: Optional[str]) -> None:
    with SessionLocal() as sessao:
        sessao.add(AgentLog(machine_id=machine_id, event_type="onu_provisionamento", message=mensagem, nivel=nivel,
                            equipamento=nvr_nome, usuario=usuario))
        sessao.commit()


def _preparar_provisionamento(db: Session, ctx: Contexto, machine_id: UUID, id: UUID, body: ProvisionarOnuRequest,
                              machine_id_str: str):
    """Parte síncrona (em thread): conta (REGRA-010), validações e a tarefa do agente. Devolve (task, nome, dados)."""
    machine, nvr = _obter_equipamento(db, ctx, machine_id, id, detail="OLT não encontrada")
    task, dados = provisionamento_onu.montar_tarefa(nvr, body)
    provisionamento_onu.ajustar_reinicio(task, getattr(machine, "agent_version", None))
    if not check_machine_online(machine):
        raise HTTPException(status_code=409, detail="O agente desta máquina está offline: o provisionamento não pode "
                                                    "ser entregue.")
    if machine_id_str in pending_onu_tasks:
        raise HTTPException(status_code=409, detail=_MSG_ONU_EM_ANDAMENTO)
    return task, nvr.name, dados


async def _executar_tarefa_onu(machine_id: UUID, machine_id_str: str, task: dict, nvr_nome: str, resumo: str,
                              ctx: Contexto, db: Session, titulo: str, pedido_texto: str) -> ProvisionarOnuResultado:
    """Entrega a tarefa no próximo ping (pending_onu_tasks), registra o pedido na Auditoria e espera o resultado."""
    if machine_id_str in pending_onu_tasks:  # conferido de novo sem `await` até a inclusão
        raise HTTPException(status_code=409, detail=_MSG_ONU_EM_ANDAMENTO)
    entry = {"task": task, "event": asyncio.Event(), "result": None, "sent": False,
             "usuario": ctx.feito_por, "resumo": resumo, "titulo": titulo}
    pending_onu_tasks[machine_id_str] = entry
    aviso_ping.acordar(machine_id_str)
    try:
        await asyncio.to_thread(db.close)
        await asyncio.to_thread(_registrar_pedido_onu, machine_id, nvr_nome,
                                f"{ctx.feito_por} pediu {pedido_texto} {resumo} na OLT {task['olt_ip']}.",
                                "INFO", ctx.feito_por)
        try:
            await asyncio.wait_for(entry["event"].wait(), timeout=ESPERA_PROVISIONAMENTO_S)
            return entry["result"] or ProvisionarOnuResultado(sucesso=False, mensagem="O agente respondeu sem resultado.")
        except asyncio.TimeoutError:
            resultado = ProvisionarOnuResultado(
                sucesso=False,
                mensagem=("O agente não respondeu a tempo: o resultado é desconhecido. Confira com consultar_onus "
                          "antes de repetir."))
            await asyncio.to_thread(_registrar_pedido_onu, machine_id, nvr_nome,
                                    f"{titulo} {resumo}: {resultado.mensagem}", "ERROR", ctx.feito_por)
            return resultado
    finally:
        if pending_onu_tasks.get(machine_id_str) is entry:
            pending_onu_tasks.pop(machine_id_str, None)


@router.post("/{id}/onus/provisionar", response_model=ProvisionarOnuResultado, dependencies=[operacao("onus")])
async def provisionar_onu(
    machine_id: UUID,
    id: UUID,
    body: ProvisionarOnuRequest,
    db: Session = Depends(get_db),
    ctx: Contexto = Depends(get_contexto),
):
    """Autoriza uma ONU nova numa OLT FiberHome (AN5516/AN5116 ou AN6000) e configura a internet dela: só autorizar,
    WAN PPPoE, WAN DHCP ou bridge (VLAN numa porta LAN), salvando na flash no fim. Executa NA HORA na OLT, pelo agente
    da máquina (Telnet), e devolve cada comando com a resposta da OLT (senha PPPoE mascarada); para no primeiro erro
    (o que já foi aplicado fica). Antes, recusa serial já autorizado ou número ocupado na última leitura e, sem `onu`,
    usa o menor número livre. Com `nome`, grava o nome da ONU na UNM2000 depois (veja `nome_aplicado`). Use
    consultar_onus para achar a OLT (equipamento_id, olt_ip) e conferir depois."""
    machine_id_str = str(machine_id)
    task, nvr_nome, dados = await asyncio.to_thread(
        _preparar_provisionamento, db, ctx, machine_id, id, body, machine_id_str)
    resultado = await _executar_tarefa_onu(machine_id, machine_id_str, task, nvr_nome,
                                           provisionamento_onu.resumo(dados), ctx, db,
                                           "Provisionamento da", "o provisionamento da")

    segredos = task.get("mascarar") or []
    mensagem = provisionamento_onu.mascarar(resultado.mensagem or "", segredos)
    nome_aplicado = resultado.nome_aplicado
    if dados.get("nome") and resultado.sucesso and nome_aplicado is None:
        if "renomear_onu" in recursos_do_agente.get(machine_id_str, frozenset()):
            # o agente 1.2.4 grava o nome mas não manda `nome_aplicado`: a mensagem dele diz se gravou
            nome_aplicado = "NAO foi gravado" not in (resultado.mensagem or "")
        else:
            nome_aplicado = False
            mensagem = (mensagem + " O nome NÃO foi gravado: o agente desta máquina é anterior à 1.2.4.").strip()[:500]
    saida = [{**passo, "comando": provisionamento_onu.mascarar(str(passo.get("comando", "")), segredos),
              "resposta": provisionamento_onu.mascarar(str(passo.get("resposta", "")), segredos)}
             for passo in resultado.saida if isinstance(passo, dict)]
    return resultado.model_copy(update={
        "saida": saida, "indice": task["indice"], "modo": dados["modo"], "mensagem": mensagem or None,
        "nome_aplicado": nome_aplicado,
    })


def _preparar_renomeacao(db: Session, ctx: Contexto, machine_id: UUID, id: UUID, body: RenomearOnuRequest,
                         machine_id_str: str):
    machine, nvr = _obter_equipamento(db, ctx, machine_id, id, detail="OLT não encontrada")
    task, resumo = provisionamento_onu.montar_tarefa_renomear(nvr, body)
    provisionamento_onu.ajustar_reinicio(task, getattr(machine, "agent_version", None))
    if not check_machine_online(machine):
        raise HTTPException(status_code=409, detail="O agente desta máquina está offline: a renomeação não pode ser "
                                                    "entregue.")
    if machine_id_str in pending_onu_tasks:
        raise HTTPException(status_code=409, detail=_MSG_ONU_EM_ANDAMENTO)
    return task, nvr.name, resumo


@router.post("/{id}/onus/renomear", response_model=ProvisionarOnuResultado, dependencies=[operacao("onus")])
async def renomear_onu(
    machine_id: UUID,
    id: UUID,
    body: RenomearOnuRequest,
    db: Session = Depends(get_db),
    ctx: Contexto = Depends(get_contexto),
):
    """Troca o NOME de uma ONU já autorizada numa OLT FiberHome (o nome que aparece no painel e na UNM2000, ex.:
    "BLOCO 07 - AP 7201"). Não mexe na OLT: o agente do servidor da UNM2000 (>= 1.2.4) grava o nome no banco dela, NA
    HORA. A ONU precisa estar na última leitura (consultar_onus). O painel mostra o nome novo na próxima leitura; a
    tela da UNM2000, depois que o agente (>= 1.2.7) reinicia o serviço dela (gerência fora por alguns minutos)."""
    machine_id_str = str(machine_id)
    task, nvr_nome, resumo = await asyncio.to_thread(
        _preparar_renomeacao, db, ctx, machine_id, id, body, machine_id_str)
    resultado = await _executar_tarefa_onu(machine_id, machine_id_str, task, nvr_nome, resumo, ctx, db,
                                           "Renomeação da", "a renomeação da")
    nome_aplicado = resultado.sucesso if resultado.nome_aplicado is None else resultado.nome_aplicado  # agente 1.2.4
    return resultado.model_copy(update={"indice": task["indice"], "modo": "RENOMEAR", "nome_aplicado": nome_aplicado})


def _preparar_reinicio_unm(db: Session, ctx: Contexto, machine_id: UUID, id: UUID, machine_id_str: str):
    machine, nvr = _obter_equipamento(db, ctx, machine_id, id, detail="OLT não encontrada")
    task, resumo = provisionamento_onu.montar_tarefa_reinicio(nvr)
    if not check_machine_online(machine):
        raise HTTPException(status_code=409, detail="O agente desta máquina está offline: o reinício não pode ser "
                                                    "entregue.")
    if machine_id_str in pending_onu_tasks:
        raise HTTPException(status_code=409, detail=_MSG_ONU_EM_ANDAMENTO)
    return task, nvr.name, resumo


@router.post("/{id}/unm2000/reiniciar", response_model=ProvisionarOnuResultado,
             dependencies=[Depends(exigir_super_admin)])
async def reiniciar_unm2000(
    machine_id: UUID,
    id: UUID,
    db: Session = Depends(get_db),
    ctx: Contexto = Depends(get_contexto),
):
    """Só o super admin: reinicia os serviços do Windows da UNM2000 no servidor dela (agente >= 1.2.9), para quando
    ela para de exportar o backup automático. O agente para cada serviço, espera parar, sobe na ordem inversa e espera
    subir, em segundo plano: a resposta diz se o reinício foi disparado e quais serviços; o andamento aparece no
    histórico de eventos da máquina. A gerência da UNM2000 fica fora alguns minutos; a OLT não para."""
    machine_id_str = str(machine_id)
    task, nvr_nome, resumo = await asyncio.to_thread(_preparar_reinicio_unm, db, ctx, machine_id, id, machine_id_str)
    resultado = await _executar_tarefa_onu(machine_id, machine_id_str, task, nvr_nome, resumo, ctx, db,
                                           "Reinício dos serviços da", "o reinício dos serviços da")
    return resultado.model_copy(update={"modo": "REINICIAR_UNM2000"})


# ─── Relatório em PDF ──────────────────────────────────────────────────────

@router.get("/{id}/relatorio-pdf", response_class=Response)
def baixar_relatorio_pdf(
    machine_id: UUID,
    id: UUID,
    db: Session = Depends(get_db),
    ctx: Contexto = Depends(get_contexto),
):
    """PDF do equipamento com a ÚLTIMA leitura guardada (sem pedir leitura nova ao agente). Começa pelo que está com
    problema e há quanto tempo (ex.: ONUs offline, sem energia, com fibra desconectada, sinal crítico ou em atenção);
    depois, a lista completa: ONUs da OLT, câmeras de NVR/DIGIFORT/DEFENSE (e as centrais de alarme do DEFENSE),
    ramais/troncos do PABX ou antenas."""
    maquina, nvr = _obter_equipamento(db, ctx, machine_id, id)
    tipo = (nvr.tipo or "").upper()
    if tipo not in relatorio_pdf.TIPOS_COM_PDF:
        raise HTTPException(status_code=400, detail="Este tipo de equipamento não tem relatório em PDF.")
    cameras = None
    if tipo == "OLT":
        dados = nvr.olt_status or {}
    elif tipo == "PABX":
        dados = nvr.pabx_status or {}
    elif tipo == "ANTENA":
        dados = nvr.antena_status or {}
    else:
        cameras = [dict(c) for c in get_nvr_cameras(machine_id, id, incluir_imagens=False, db=db, ctx=ctx)]
        dados = {"cameras": cameras, "alarmes": nvr.last_alarm_status,
                 "leitura": nvr.gravacao_lida_em.strftime("%Y-%m-%dT%H:%M:%S") if nvr.gravacao_lida_em else None}
    cliente = maquina.customer.name if maquina.customer else None
    agora = datetime.utcnow()
    situacao = situacao_atual.do_equipamento(db, nvr, agora, cameras)
    conteudo = relatorio_pdf.gerar_pdf(tipo, nvr.name, cliente, maquina.name, nvr.ip, dados, situacao, agora)
    nome = relatorio_pdf.nome_do_arquivo(tipo, nvr.name)
    return Response(content=conteudo, media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="{nome}"'})


# ─── Galeria de câmeras ────────────────────────────────────────────────────

def _campos_analise(c: Optional[NVRCamera]) -> dict:
    """Verificação diária das imagens na lista da Galeria: só datas, horário e resultado (sem as imagens)."""
    if c is None:
        return {}
    return {
        "perfect_image_hora": c.perfect_image_hora,
        "tem_referencia_noite": c.referencia_noite_date is not None,
        "referencia_noite_date": c.referencia_noite_date,
        "tem_imagem_dia": c.day_image_date is not None,
        "day_image_date": c.day_image_date,
        "analise_imagem": analise_imagem.resumo(c),
    }


def _preencher_captura(obj: dict, st: Optional[dict]) -> None:
    """Status da última captura da imagem da noite do canal (do relatório do agente); sem ele, "OK" se há foto."""
    info = (st or {}).get("imagem_noite")
    if isinstance(info, dict):
        obj["captura_status"] = info.get("status")
        obj["captura_motivo"] = mascarar_credenciais(info.get("motivo"))
        obj["captura_horario"] = info.get("horario")
    elif obj["night_image_base64"] or obj.get("tem_imagem_noite"):
        obj["captura_status"] = "OK"


_CAMPOS_GRAVACAO = ("mapa", "total_dias", "dias_gravados", "dias_nao_verificados")


def _campos_gravacao(st: Optional[dict]) -> Optional[dict]:
    """Gravação da câmera no relatório do agente, para o bloco de gravação da Galeria e Gravações."""
    if not st:
        return None
    gravacao = {"canal": _canal_int(st.get("canal")), **{k: st.get(k) for k in _CAMPOS_GRAVACAO}}
    if "pasta_gravacao" in st:  # Digifort com pasta configurada: None = nenhuma pasta com o nome da câmera
        gravacao["pasta_gravacao"] = st.get("pasta_gravacao")
    return gravacao


def _prolongada_na_galeria(nvr, st: dict) -> bool:
    """5+ dias sem gravar. Digifort sem pasta de gravação (o relatório vem sem `pasta_gravacao`) deduz o mapa
    inteiro de um único ping: não prova dias sem gravar, então nunca é prolongada."""
    if (nvr.tipo or "").upper() == "DIGIFORT" and "pasta_gravacao" not in st:
        return False
    return sem_gravacao_prolongada(st)


@router.get("/{id}/cameras", response_model=List[NVRCameraResponse])
def get_nvr_cameras(
    machine_id: UUID,
    id: UUID,
    incluir_imagens: bool = True,
    aviso_foto: bool = True,
    db: Session = Depends(get_db),
    ctx: Contexto = Depends(get_contexto),
):
    """Câmeras de UM equipamento: Galeria (nome, canal, RTSP, se tem foto) junto com o status do agente (online,
    gravação). Para contar ou listar câmeras de um Cliente inteiro ou de várias máquinas, use consultar_cameras.
    incluir_imagens=false (usado pelo MCP): não carrega as fotos (dezenas de MB num NVR grande); no lugar vem um
    aviso quando a câmera tem foto. A foto de um canal sai em GET .../cameras/{canal}/imagem.
    aviso_foto=false (usado pela Galeria do painel, junto com incluir_imagens=false): sem o aviso em texto, as fotos
    vêm nulas e só tem_imagem_referencia/tem_imagem_noite dizem se existem; o painel abre a lista na hora e busca a
    foto de cada câmera ao selecioná-la."""
    _, nvr = _obter_equipamento(db, ctx, machine_id, id, "NVR não encontrado")

    consulta = db.query(NVRCamera).filter(NVRCamera.nvr_id == id)
    tem_foto: dict = {}
    if not incluir_imagens:
        consulta = consulta.options(defer(NVRCamera.perfect_image_base64), defer(NVRCamera.night_image_base64))
        tem_foto = {
            cid: (ref, noite) for cid, ref, noite in db.query(
                NVRCamera.id,
                NVRCamera.perfect_image_base64.isnot(None),
                NVRCamera.night_image_base64.isnot(None),
            ).filter(NVRCamera.nvr_id == id)
        }

    def foto(c_db, campo: str):
        if c_db is None:
            return None
        if incluir_imagens:
            return getattr(c_db, campo)
        ref, noite = tem_foto.get(c_db.id, (False, False))
        existe = ref if campo == "perfect_image_base64" else noite
        return "[tem imagem: veja com ver_imagem_camera]" if existe and aviso_foto else None

    def tem(c_db, campo: str) -> bool:
        if c_db is None:
            return False
        if incluir_imagens:
            return bool(getattr(c_db, campo))
        ref, noite = tem_foto.get(c_db.id, (False, False))
        return bool(ref if campo == "perfect_image_base64" else noite)

    cameras_db = consulta.order_by(NVRCamera.canal).all()
    agora = datetime.utcnow()
    report_status = nvr.last_recording_status or []
    if _eh_vms(nvr):
        # Pareia relatório do agente e Galeria por nome/IP (o canal do agente não é o da Galeria)
        merged_cameras = []
        compartilhados = ips_compartilhados(cameras_db)
        for _, st, c_db, ch in parear_cameras(cameras_db, report_status):
            st = st or {}
            ip_item = (c_db.ip if c_db and c_db.ip else None) or ip_valido(st.get("ip")) or None
            seg, aprox = segundos_offline(st, agora)
            obj = {
                "id": c_db.id if c_db else None,
                "nvr_id": id,
                "canal": ch,
                "nome": (c_db.nome if c_db and c_db.nome else None) or (st.get("nome") or "").strip() or f"Canal {ch}",
                "ip": ip_item,
                "username": c_db.username if c_db else None,
                "modelo": c_db.modelo if c_db else st.get("modelo"),
                "canal_rtsp": c_db.canal_rtsp if c_db else None,
                "pasta_gravacao": c_db.pasta_gravacao if c_db else None,
                "ip_compartilhado": (ip_item or "").strip() in compartilhados,
                "has_password": bool(c_db and c_db.password),
                "perfect_image_base64": foto(c_db, "perfect_image_base64"),
                "night_image_base64": foto(c_db, "night_image_base64"),
                "tem_imagem_referencia": tem(c_db, "perfect_image_base64"),
                "tem_imagem_noite": tem(c_db, "night_image_base64"),
                "night_image_date": c_db.night_image_date if c_db else None,
                **_campos_analise(c_db),
                "updated_at": c_db.updated_at if c_db else None,
                "status_comunicacao": st.get("status_comunicacao"),
                "status_gravacao": st.get("status_gravacao"),
                "sem_gravacao_prolongada": _prolongada_na_galeria(nvr, st),
                "captura_status": None,
                "captura_motivo": None,
                "captura_horario": None,
                "offline_segundos": seg,
                "offline_aprox": aprox,
                "gravacao": _campos_gravacao(st),
            }
            _preencher_captura(obj, st)
            merged_cameras.append(obj)
        return sorted(merged_cameras, key=lambda x: x["canal"])

    # NVR tradicional (Intelbras/Hikvision/Motorola): canais físicos de hardware
    db_dict = {c.canal: c for c in cameras_db}
    report_by_ch = {}
    for st in report_status:
        ch_int = _canal_int(st.get("canal"))
        if ch_int is not None:
            report_by_ch[ch_int] = st

    canais_set = set(db_dict.keys()) | set(report_by_ch.keys())

    merged_cameras = []
    for ch in sorted(canais_set):
        c_db = db_dict.get(ch)
        c_report = report_by_ch.get(ch)
        seg, aprox = segundos_offline(c_report or {}, agora)

        obj = {
            "id": c_db.id if c_db else None,
            "nvr_id": id,
            "canal": ch,
            "nome": (c_report.get("nome") if c_report else None) or (c_db.nome if c_db else f"Canal {ch}"),
            "ip": c_db.ip if c_db else None,
            "username": c_db.username if c_db else None,
            "modelo": c_db.modelo if c_db else None,
            "canal_rtsp": None,
            "ip_compartilhado": False,
            "has_password": bool(c_db and c_db.password),
            "perfect_image_base64": foto(c_db, "perfect_image_base64"),
            "night_image_base64": foto(c_db, "night_image_base64"),
            "tem_imagem_referencia": tem(c_db, "perfect_image_base64"),
            "tem_imagem_noite": tem(c_db, "night_image_base64"),
            "night_image_date": c_db.night_image_date if c_db else None,
            **_campos_analise(c_db),
            "updated_at": c_db.updated_at if c_db else None,
            "status_comunicacao": c_report.get("status_comunicacao") if c_report else None,
            "status_gravacao": c_report.get("status_gravacao") if c_report else None,
            "sem_gravacao_prolongada": sem_gravacao_prolongada(c_report or {}),
            "captura_status": None,
            "captura_motivo": None,
            "captura_horario": None,
            "offline_segundos": seg,
            "offline_aprox": aprox,
            "gravacao": _campos_gravacao(c_report),
        }
        _preencher_captura(obj, c_report)
        merged_cameras.append(obj)

    return merged_cameras


@router.get("/{id}/cameras/{canal}/imagem")
def ver_imagem_camera(
    machine_id: UUID,
    id: UUID,
    canal: int,
    tipo: str = Query("as_duas", pattern="^(noite|referencia|as_duas|referencia_noite|dia|verificacao)$"),
    db: Session = Depends(get_db),
    ctx: Contexto = Depends(get_contexto),
):
    """Mostra a imagem salva de UMA câmera: a da noite (capturada da gravação da madrugada), a de referência
    (a "perfeita", usada para comparar) ou as duas. Da verificação diária das imagens: a referência noturna
    (referencia_noite), a imagem do dia (dia) ou as duas (verificacao). Carrega só esse canal. Para uma foto ao
    vivo use test_equipamento_rtsp; para listar os canais, get_nvr_cameras."""
    _obter_equipamento(db, ctx, machine_id, id, "NVR não encontrado")
    cam = db.query(NVRCamera).filter(NVRCamera.nvr_id == id, NVRCamera.canal == canal).first()
    if not cam:
        raise HTTPException(status_code=404, detail=f"Canal {canal} sem câmera cadastrada na galeria.")
    resp = {"canal": cam.canal, "nome": cam.nome, "night_image_date": cam.night_image_date}
    if tipo in ("noite", "as_duas"):
        resp["night_image_base64"] = cam.night_image_base64
    if tipo in ("referencia", "as_duas"):
        resp["perfect_image_base64"] = cam.perfect_image_base64
    if tipo in ("referencia_noite", "verificacao"):
        resp["referencia_noite_base64"] = cam.referencia_noite_base64
        resp["referencia_noite_date"] = cam.referencia_noite_date
    if tipo in ("dia", "verificacao"):
        resp["day_image_base64"] = cam.day_image_base64
        resp["day_image_date"] = cam.day_image_date
        resp["perfect_image_hora"] = cam.perfect_image_hora
    if tipo == "verificacao":
        resp["analise_imagem"] = analise_imagem.resumo(cam)
        return resp  # a Galeria pede as duas de uma vez; faltar uma delas não é erro
    if not any(resp.get(k) for k in ("night_image_base64", "perfect_image_base64", "referencia_noite_base64",
                                     "day_image_base64")):
        raise HTTPException(status_code=404, detail="Essa câmera não tem imagem salva desse tipo. "
                                                    "Para uma foto ao vivo, use test_equipamento_rtsp.")
    return resp


def _camera_response_dict(c: NVRCamera) -> dict:
    """Câmera da Galeria no formato de NVRCameraResponse (sem o status do relatório do agente)."""
    return {
        "id": c.id,
        "nvr_id": c.nvr_id,
        "canal": c.canal,
        "nome": c.nome,
        "ip": c.ip,
        "username": c.username,
        "modelo": c.modelo,
        "canal_rtsp": c.canal_rtsp,
        "ip_compartilhado": False,
        "has_password": bool(c.password),
        "perfect_image_base64": c.perfect_image_base64,
        "night_image_base64": c.night_image_base64,
        "tem_imagem_referencia": bool(c.perfect_image_base64),
        "tem_imagem_noite": bool(c.night_image_base64),
        "night_image_date": c.night_image_date,
        **_campos_analise(c),
        "updated_at": c.updated_at,
    }


@router.post("/{id}/cameras/import", response_model=List[NVRCameraResponse], dependencies=[operacao("equipamentos")])
def import_cameras(
    machine_id: UUID,
    id: UUID,
    payload: NVRCameraBulkImport,
    db: Session = Depends(get_db),
    ctx: Contexto = Depends(get_contexto),
):
    """Importa/sincroniza em lote as câmeras RTSP da Galeria de um equipamento DIGIFORT/DEFENSE.

    `sync_from_machine=True` copia as câmeras avulsas (tipo == "CAMERA") da máquina, em vez de usar `cameras`.
    `replace_existing=True` remove as câmeras da galeria que não vieram nesta importação."""
    machine, nvr = _obter_equipamento(db, ctx, machine_id, id)
    _exigir_vms(nvr, "Importação de câmeras RTSP só é suportada para DIGIFORT e DEFENSE.")

    if payload.sync_from_machine:
        machine_cams = [e for e in machine.equipamentos if (e.tipo or "").upper() == "CAMERA" and e.active and e.ip]
        itens = [
            NVRCameraConfigItem(
                nome=mc.name,
                ip=mc.ip,
                username=mc.username or "admin",
                password=senha_decifrada(mc.password, SENHA_CAMERA_PADRAO),
                modelo=(mc.config_extra or {}).get("modelo") or "Hikvision",
            )
            for mc in machine_cams
        ]
        if (nvr.tipo or "").upper() == "DEFENSE":
            # Câmeras que o Defense lista e a Galeria não tem (canais de DVR/NVR...), vindas do relatório do agente
            ja_tem = {(i.nome or "").strip().lower() for i in itens}
            todas_galeria = db.query(NVRCamera).filter(NVRCamera.nvr_id == id).all()
            itens += [
                NVRCameraConfigItem(**dados)
                for dados in cameras_do_relatorio_sem_par(
                    todas_galeria, nvr.last_recording_status or [], _gravadores_da_planilha_guardada(db, id))
                if dados["nome"].lower() not in ja_tem
            ]
        if not itens:
            raise HTTPException(
                status_code=400,
                detail="Nenhuma câmera para sincronizar: a máquina não tem câmeras do tipo CAMERA"
                       + (" e o Defense não informou câmeras novas (o agente precisa fazer um backup para reportá-las)."
                          if (nvr.tipo or "").upper() == "DEFENSE" else "."),
            )
    else:
        itens = payload.cameras
        if not itens:
            raise HTTPException(status_code=400, detail="Nenhuma câmera para importar.")

    cameras_db = db.query(NVRCamera).filter(NVRCamera.nvr_id == id).all()
    # Mesmo IP = mesma câmera: a da planilha nova substitui a antiga (ver casar_cameras_por_ip)
    existentes_casadas = casar_cameras_por_ip(itens, cameras_db)

    # Canais das câmeras que continuam na galeria: uma câmera nova não pode tomar o canal de uma delas
    mantidas = [c for c in cameras_db if c in existentes_casadas] if payload.replace_existing else cameras_db
    reservados = {c.canal for c in mantidas}

    usados = set()
    atualizadas = []
    cams_renomeadas = []
    for idx, (item, camera) in enumerate(zip(itens, existentes_casadas), start=1):
        canal = camera.canal if camera else (item.canal or idx)
        while canal in usados or (camera is None and canal in reservados):
            canal += 1
        usados.add(canal)

        if camera is None:
            camera = NVRCamera(nvr_id=id, canal=canal, nome=item.nome)
            db.add(camera)
        else:
            if camera.nome != item.nome:
                cams_renomeadas.append((camera, camera.nome))
            camera.canal = canal
            camera.nome = item.nome
        if item.canal_rtsp is not None:
            camera.canal_rtsp = item.canal_rtsp
        if item.pasta_gravacao:
            camera.pasta_gravacao = item.pasta_gravacao
        camera.ip = item.ip
        camera.username = item.username or "admin"
        camera.modelo = item.modelo or "Hikvision"
        if item.password:
            camera.password = encrypt(item.password)
        elif not camera.password:
            camera.password = encrypt(SENHA_CAMERA_PADRAO)
        atualizadas.append(camera)

    if (nvr.tipo or "").upper() == "DEFENSE":
        # A planilha não traz o canal do DVR/NVR: vale o que o relatório do agente informa para a câmera de mesmo nome
        aprender_canais_rtsp(atualizadas, nvr.last_recording_status or [])

    removidas = 0
    if payload.replace_existing:
        for c in cameras_db:
            if c not in atualizadas:
                db.delete(c)
                removidas += 1

    novas = sum(1 for c in existentes_casadas if c is None)
    origem = "sincronizou as câmeras da máquina" if payload.sync_from_machine else "importou câmeras"
    registrar_alteracao(
        db, machine_id, ctx.feito_por,
        f"{origem} no equipamento '{nvr.name}': {novas} nova(s), {len(atualizadas) - novas} atualizada(s)"
        + (f", {removidas} removida(s)." if removidas else "."),
        nvr.name,
    )
    db.commit()
    for c in atualizadas:
        db.refresh(c)

    for cam, antigo in cams_renomeadas:
        if cam.perfect_image_base64:
            try:
                salvar_imagem_referencia(cam, antigo)
            except Exception:
                logger.exception("Falha ao renomear imagem de referência na importação para câmera %s", cam.id)

    return [_camera_response_dict(c) for c in sorted(atualizadas, key=lambda c: c.canal)]


@router.put("/{id}/cameras/{canal}", response_model=NVRCameraResponse, dependencies=[operacao("equipamentos")])
def set_camera_rtsp(
    machine_id: UUID,
    id: UUID,
    canal: int,
    payload: NVRCameraConfigItem,
    db: Session = Depends(get_db),
    ctx: Contexto = Depends(get_contexto),
):
    """Cria ou atualiza a conexão RTSP (nome, ip, usuário, senha, modelo) de um canal da galeria."""
    _, nvr = _obter_equipamento(db, ctx, machine_id, id)

    camera = db.query(NVRCamera).filter(NVRCamera.nvr_id == id, NVRCamera.canal == canal).first()
    nome_antigo = camera.nome if camera else None
    if not camera:
        camera = NVRCamera(nvr_id=id, canal=canal, nome=payload.nome)
        db.add(camera)
    else:
        camera.nome = payload.nome
    camera.canal_rtsp = payload.canal_rtsp
    camera.ip = payload.ip
    camera.username = payload.username or "admin"
    camera.modelo = payload.modelo or "Hikvision"
    if payload.password:
        camera.password = encrypt(payload.password)
    elif not camera.password:
        camera.password = encrypt(SENHA_CAMERA_PADRAO)

    registrar_alteracao(
        db, machine_id, ctx.feito_por,
        (f"alterou a câmera '{camera.nome}'" + (f" (antes '{nome_antigo}')" if nome_antigo and nome_antigo != camera.nome else "")
         if nome_antigo is not None else f"adicionou a câmera '{camera.nome}'") + f" no equipamento '{nvr.name}'.",
        nvr.name,
    )
    db.commit()
    db.refresh(camera)

    if camera.perfect_image_base64 and camera.nome != nome_antigo:
        try:
            salvar_imagem_referencia(camera, nome_antigo)
        except Exception:
            logger.exception("Falha ao renomear imagem de referência em disco para a câmera %s", camera.id)

    return _camera_response_dict(camera)


@router.delete("/{id}/cameras", status_code=status.HTTP_204_NO_CONTENT, dependencies=[operacao("equipamentos")])
def limpar_planilha_vms(
    machine_id: UUID,
    id: UUID,
    db: Session = Depends(get_db),
    ctx: Contexto = Depends(get_contexto),
):
    """Limpa a planilha do equipamento DIGIFORT/DEFENSE: apaga todas as câmeras da galeria (com as imagens
    salvas) e a planilha guardada, para importar uma nova do zero."""
    _, nvr = _obter_equipamento(db, ctx, machine_id, id)
    _exigir_vms(nvr, "Limpar a planilha só é suportado para DIGIFORT e DEFENSE.")

    total = db.query(NVRCamera).filter(NVRCamera.nvr_id == id).delete(synchronize_session=False)
    db.query(NVRPlanilha).filter(NVRPlanilha.nvr_id == id).delete(synchronize_session=False)
    registrar_alteracao(
        db, machine_id, ctx.feito_por,
        f"limpou a planilha do equipamento '{nvr.name}' ({total} câmera(s) removida(s) da Galeria).", nvr.name,
    )
    db.commit()
    return None


@router.delete("/{id}/cameras/{canal}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[operacao("equipamentos")])
def delete_camera(
    machine_id: UUID,
    id: UUID,
    canal: int,
    db: Session = Depends(get_db),
    ctx: Contexto = Depends(get_contexto),
):
    """Remove o canal da galeria (a conexão RTSP e as imagens salvas)."""
    _, nvr = _obter_equipamento(db, ctx, machine_id, id)
    camera = db.query(NVRCamera).filter(NVRCamera.nvr_id == id, NVRCamera.canal == canal).first()
    if not camera:
        raise HTTPException(status_code=404, detail="Câmera não encontrada")
    registrar_alteracao(
        db, machine_id, ctx.feito_por, f"removeu a câmera '{camera.nome}' do equipamento '{nvr.name}'.", nvr.name,
    )
    db.delete(camera)
    db.commit()


HORAS_BRASILIA = -3


def _hora_da_referencia(payload: NVRCameraSetPerfect) -> Optional[str]:
    """HH:MM em que a referência foi tirada: agora (Brasília) ao vivo, o horário da gravação quando veio dela e
    None para imagem enviada do computador (a verificação usa 12:00)."""
    if payload.origem == "ao_vivo":
        return (datetime.utcnow() + timedelta(hours=HORAS_BRASILIA)).strftime("%H:%M")
    if payload.origem == "gravacao" and payload.horario:
        try:
            return datetime.fromisoformat(payload.horario.replace("Z", "")[:19]).strftime("%H:%M")
        except ValueError:
            return None
    return None


@router.post("/{id}/cameras/referencia-noite", response_model=NVRCameraResponse, dependencies=[operacao("equipamentos")])
def definir_referencia_noite(
    machine_id: UUID,
    id: UUID,
    payload: NVRCameraReferenciaNoite,
    db: Session = Depends(get_db),
    ctx: Contexto = Depends(get_contexto),
):
    """Usa a imagem da noite atual do canal como referência noturna da verificação diária das imagens (toda noite a
    imagem nova é comparada com ela: sujeira, teia, embaçamento). Com remover=true, tira a referência noturna."""
    _, nvr = _obter_equipamento(db, ctx, machine_id, id, "NVR não encontrado")
    camera = db.query(NVRCamera).filter(NVRCamera.nvr_id == id, NVRCamera.canal == payload.canal).first()
    if not camera:
        raise HTTPException(status_code=404, detail="Câmera não encontrada na Galeria.")
    if payload.remover:
        camera.referencia_noite_base64 = None
        camera.referencia_noite_date = None
        acao = "removeu a referência noturna"
    else:
        if not camera.night_image_base64:
            raise HTTPException(status_code=409, detail="Esta câmera ainda não tem imagem da noite: capture primeiro.")
        camera.referencia_noite_base64 = camera.night_image_base64
        camera.referencia_noite_date = camera.night_image_date or datetime.utcnow()
        acao = "definiu a referência noturna"
    analise_imagem.limpar_analise(camera, "noite")
    if not payload.remover and nvr.analise_imagem_ativa:
        analise_imagem.analisar_camera(camera, "noite")
    registrar_alteracao(db, machine_id, ctx.feito_por, f"{acao} da câmera '{camera.nome}' no equipamento '{nvr.name}'.",
                        nvr.name)
    db.commit()
    db.refresh(camera)
    return _camera_response_dict(camera)


@router.put("/{id}/analise-imagem", response_model=AnaliseImagemConfig, dependencies=[operacao("equipamentos")])
def configurar_analise_imagem(
    machine_id: UUID,
    id: UUID,
    payload: AnaliseImagemConfig,
    db: Session = Depends(get_db),
    ctx: Contexto = Depends(get_contexto),
):
    """Liga ou desliga a verificação diária das imagens do equipamento: o agente (>= 1.2.3) captura todo dia, da
    gravação, a imagem da noite das câmeras com referência noturna e a do dia (no horário da referência ideal) das
    câmeras com referência ideal; o servidor compara cada uma com a sua referência e mostra o resultado na Galeria."""
    _, nvr = _obter_equipamento(db, ctx, machine_id, id, "NVR não encontrado")
    if (nvr.tipo or "NVR").upper() not in ("NVR", "DIGIFORT", "DEFENSE"):
        raise HTTPException(status_code=400, detail="A verificação das imagens é só para gravadores, Digifort e Defense.")
    if bool(nvr.analise_imagem_ativa) != payload.ativa:
        nvr.analise_imagem_ativa = payload.ativa
        registrar_alteracao(db, machine_id, ctx.feito_por,
                            f"{'ligou' if payload.ativa else 'desligou'} a verificação diária das imagens do equipamento '{nvr.name}'.",
                            nvr.name)
        db.commit()
    return {"ativa": bool(nvr.analise_imagem_ativa)}


@router.post("/{id}/cameras/perfect-image", response_model=NVRCameraResponse, dependencies=[operacao("equipamentos")])
def set_perfect_image(
    machine_id: UUID,
    id: UUID,
    payload: NVRCameraSetPerfect,
    db: Session = Depends(get_db),
    ctx: Contexto = Depends(get_contexto),
):
    """Salva a 'Imagem Perfeita' de um canal específico."""
    _, nvr = _obter_equipamento(db, ctx, machine_id, id, "NVR não encontrado")

    camera = db.query(NVRCamera).filter(NVRCamera.nvr_id == id, NVRCamera.canal == payload.canal).first()
    nome_antigo = camera.nome if camera else None
    if not camera:
        camera = NVRCamera(
            nvr_id=id,
            canal=payload.canal,
            nome=payload.nome,
            perfect_image_base64=payload.image_base64
        )
        db.add(camera)
    else:
        camera.nome = payload.nome
        camera.perfect_image_base64 = payload.image_base64
    # Horário da referência: a imagem do dia é capturada da gravação nesse horário. Uma imagem do dia antiga
    # comparava com a referência anterior e sai junto com o histórico.
    camera.perfect_image_hora = _hora_da_referencia(payload)
    camera.day_image_base64 = None
    camera.day_image_date = None
    analise_imagem.limpar_analise(camera, "dia")

    registrar_alteracao(
        db, machine_id, ctx.feito_por,
        f"definiu a imagem de referência da câmera '{camera.nome}' no equipamento '{nvr.name}'.", nvr.name,
    )
    db.commit()
    db.refresh(camera)

    try:
        salvar_imagem_referencia(camera, nome_antigo)
    except Exception:
        logger.exception("Falha ao salvar imagem de referência em disco para a câmera %s", camera.id)

    return _camera_response_dict(camera)


# ─── Planilha VMS (DIGIFORT / DEFENSE) ─────────────────────────────────────

@router.put("/{id}/planilha", response_model=NVRPlanilhaResposta, dependencies=[operacao("equipamentos")])
def salvar_planilha(
    machine_id: UUID,
    id: UUID,
    payload: NVRPlanilhaEntrada,
    db: Session = Depends(get_db),
    ctx: Contexto = Depends(get_contexto),
):
    """Cria ou substitui a planilha importada de um equipamento VMS (DIGIFORT/DEFENSE)."""
    _, nvr = _obter_equipamento(db, ctx, machine_id, id)
    _exigir_vms(nvr, _MSG_PLANILHA_SO_VMS)

    planilha = db.query(NVRPlanilha).filter(NVRPlanilha.nvr_id == id).first()
    total = len(payload.linhas)
    dados_enc = empacotar(payload.linhas)
    agora = datetime.utcnow()

    if not planilha:
        planilha = NVRPlanilha(
            nvr_id=id,
            nome_arquivo=payload.nome_arquivo,
            linha_cabecalho=payload.linha_cabecalho,
            total_linhas=total,
            dados=dados_enc,
            importado_em=agora,
        )
        db.add(planilha)
    else:
        planilha.nome_arquivo = payload.nome_arquivo
        planilha.linha_cabecalho = payload.linha_cabecalho
        planilha.total_linhas = total
        planilha.dados = dados_enc
        planilha.importado_em = agora

    # Defense: a planilha manda no acesso aos canais de DVR/NVR que a Galeria criou sozinha (a partir do relatório do
    # agente, com a senha padrão): passam a usar o usuário e a senha da linha do gravador na planilha.
    atualizados = 0
    if (nvr.tipo or "").upper() == "DEFENSE":
        gravadores = gravadores_da_planilha(payload.linhas, payload.linha_cabecalho)
        if gravadores:
            cameras_db = db.query(NVRCamera).filter(NVRCamera.nvr_id == id).all()
            for camera, usuario, senha in credenciais_dos_gravadores(cameras_db, nvr.last_recording_status or [], gravadores):
                camera.username = usuario
                camera.password = encrypt(senha)
                atualizados += 1

    registrar_alteracao(
        db, machine_id, ctx.feito_por,
        f"importou a planilha '{payload.nome_arquivo}' ({total} linha(s)) no equipamento '{nvr.name}'"
        + (f"; usuário e senha de {atualizados} canal(is) de gravador atualizados pela planilha." if atualizados else "."),
        nvr.name,
    )
    db.commit()
    db.refresh(planilha)

    cols = colunas_senha(payload.linhas, payload.linha_cabecalho)
    linhas_mascaradas = mascarar_senhas(payload.linhas, payload.linha_cabecalho, cols)

    return NVRPlanilhaResposta(
        nome_arquivo=planilha.nome_arquivo,
        linha_cabecalho=planilha.linha_cabecalho,
        total_linhas=planilha.total_linhas,
        importado_em=planilha.importado_em,
        colunas_senha=cols,
        senhas_ocultas=True,
        linhas=linhas_mascaradas,
    )


@router.get("/{id}/planilha", response_model=NVRPlanilhaResposta)
def obter_planilha(
    machine_id: UUID,
    id: UUID,
    mostrar_senhas: bool = Query(False),
    db: Session = Depends(get_db),
    ctx: Contexto = Depends(get_contexto),
):
    """Devolve a última planilha importada no equipamento, mascarando senhas por padrão."""
    _, nvr = _obter_equipamento(db, ctx, machine_id, id)
    _exigir_vms(nvr, _MSG_PLANILHA_SO_VMS)

    planilha = db.query(NVRPlanilha).filter(NVRPlanilha.nvr_id == id).first()
    if not planilha:
        raise HTTPException(status_code=404, detail="Nenhuma planilha importada neste equipamento.")

    linhas = desempacotar(planilha.dados)
    cols = colunas_senha(linhas, planilha.linha_cabecalho)

    if not mostrar_senhas:
        linhas = mascarar_senhas(linhas, planilha.linha_cabecalho, cols)

    return NVRPlanilhaResposta(
        nome_arquivo=planilha.nome_arquivo,
        linha_cabecalho=planilha.linha_cabecalho,
        total_linhas=planilha.total_linhas,
        importado_em=planilha.importado_em,
        colunas_senha=cols,
        senhas_ocultas=not mostrar_senhas,
        linhas=linhas,
    )


@router.delete("/{id}/planilha", status_code=status.HTTP_204_NO_CONTENT, dependencies=[operacao("equipamentos")])
def remover_planilha(
    machine_id: UUID,
    id: UUID,
    db: Session = Depends(get_db),
    ctx: Contexto = Depends(get_contexto),
):
    """Remove a planilha guardada no equipamento."""
    _, nvr = _obter_equipamento(db, ctx, machine_id, id)
    _exigir_vms(nvr, _MSG_PLANILHA_SO_VMS)

    planilha = db.query(NVRPlanilha).filter(NVRPlanilha.nvr_id == id).first()
    if not planilha:
        raise HTTPException(status_code=404, detail="Nenhuma planilha importada neste equipamento.")

    registrar_alteracao(
        db, machine_id, ctx.feito_por, f"removeu a planilha guardada do equipamento '{nvr.name}'.", nvr.name,
    )
    db.delete(planilha)
    db.commit()
    return None
