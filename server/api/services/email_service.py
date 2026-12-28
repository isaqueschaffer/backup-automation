import base64
import binascii
import html
import re
import smtplib
import logging
import time
from datetime import datetime, timedelta
from email.message import EmailMessage
from email.utils import make_msgid
from pathlib import Path
from typing import List, Optional
from uuid import UUID

import requests
from sqlalchemy.orm import Session

from config import settings
from database import encerrar_transacao
from models import NVR, NVRCamera, Setting
from services.camera_offline import formatar_offline_ha, segundos_offline
from services.galeria_vms import canal_int as _canal_int, parear_cameras
from services.gravacao_camera import (
    ROTULO_SEM_GRAVACAO_HOJE,
    ROTULO_SEM_GRAVACAO_PROLONGADA,
    rotulo_sem_gravacao,
    sem_gravacao_prolongada,
)
from services.saude_email import montar_saude_email
from services.smtp_segredo import obter_senha_smtp

logger = logging.getLogger(__name__)

LIMIT_ATTACH_BYTES = 5 * 1024 * 1024  # 5 MB
MAX_OFFLINE_IMAGES = 10  # máx. de imagens de referência (câmeras offline) anexadas por e-mail

# Tipos de equipamento que têm câmeras: só eles geram a seção de câmeras e as linhas de monitoramento
TIPOS_COM_CAMERAS = ("NVR", "DIGIFORT", "DEFENSE", "CAMERA")
# Ordem e rótulo dos tipos no e-mail (mesma ordem do painel, eqTipos.tsx); tipo fora da lista vai ao final
ORDEM_TIPOS = ("NVR", "DIGIFORT", "DEFENSE", "HIKCENTRAL", "CAMERA", "OLT", "ONU", "MIKROTIK", "PABX", "MIXED")
ROTULO_TIPO = {
    "NVR": "NVR/DVR",
    "DIGIFORT": "Digifort",
    "DEFENSE": "Defense IA",
    "HIKCENTRAL": "HikCentral",
    "CAMERA": "Câmeras",
    "OLT": "OLT",
    "ONU": "ONU",
    "MIKROTIK": "Mikrotik",
    "PABX": "PABX",
    "MIXED": "Misto",
}


BARRA = "═" * 58
LINHA = "─" * 40


def _b(texto: str) -> str:
    """Marca o trecho como negrito (vira <b> no HTML e some no texto puro)."""
    return f"\x01{texto}\x02"


def _set_body(msg: EmailMessage, body: str) -> None:
    """Define o corpo: texto puro (sem marcas) + versão HTML com os trechos em negrito."""
    plain = body.replace("\x01", "").replace("\x02", "")
    # Sem `white-space:pre-wrap`: o Outlook desktop (motor do Word) ignora esse estilo e juntaria tudo
    # num parágrafo. Quebras viram <br> e espaços viram &nbsp; (vale também no Gmail).
    html_body = html.escape(body.replace("\r\n", "\n"), quote=False)
    html_body = re.sub(r" {2,}|^ ", lambda m: "&nbsp;" * len(m.group(0)), html_body, flags=re.M)
    html_body = html_body.replace("\n", "<br>\n").replace("\x01", "<b>").replace("\x02", "</b>")
    msg.set_content(plain)
    msg.add_alternative(
        "<html><body><div style=\"font-family:Consolas,'Courier New',monospace;font-size:13px\">"
        f"<font face=\"Consolas,'Courier New',monospace\" size=\"2\">{html_body}</font></div></body></html>",
        subtype="html",
    )


def _norm_status(r: dict) -> str:
    """Normaliza o status de um resultado de equipamento para OK / PARCIAL / ERRO.

    Aceita PARTIAL/ERROR (inglês) e PARCIAL/ERRO; demais valores (ex: SEM_ARQUIVOS)
    são mantidos em maiúsculas. Status ausente vira string vazia.
    """
    st = str(r.get("status") or "").strip().upper()
    if st == "PARTIAL":
        return "PARCIAL"
    if st == "ERROR":
        return "ERRO"
    return st


def _tipo(r: dict) -> str:
    """Tipo do equipamento do resultado (NVR, MIKROTIK...).

    Resultado antigo sem `tipo`: NVR se trouxe câmeras, senão vazio (tipo desconhecido).
    """
    t = str(r.get("tipo") or "").strip().upper()
    if t:
        return t
    return "NVR" if r.get("cameras") else ""


def _tem_cameras(r: dict) -> bool:
    """O equipamento é de câmeras (NVR, Digifort, Defense, câmera avulsa) ou trouxe câmeras."""
    return _tipo(r) in TIPOS_COM_CAMERAS or bool(r.get("cameras"))


def _com_cameras(tipos) -> bool:
    """Algum dos tipos tem câmeras."""
    return any(t in TIPOS_COM_CAMERAS for t in tipos)


def _rotulos_tipos(tipos) -> List[str]:
    """Rótulos dos tipos presentes, na ordem do painel (vazios ignorados; desconhecidos ao final)."""
    presentes = {t for t in tipos if t}
    ordenados = [t for t in ORDEM_TIPOS if t in presentes] + sorted(t for t in presentes if t not in ORDEM_TIPOS)
    return [ROTULO_TIPO.get(t, t) for t in ordenados]


def _tipos_cadastrados(db: Session, machine_ids) -> set:
    """Tipos dos equipamentos ativos cadastrados nas máquinas (o que o cliente possui, mesmo sem reportar)."""
    ids = set()
    for machine_id in machine_ids or []:
        try:
            ids.add(machine_id if isinstance(machine_id, UUID) else UUID(str(machine_id)))
        except ValueError:
            continue  # None ou id inválido: como antes, não contribui com tipos
    if not ids:
        return set()
    # Uma consulta só, e só da coluna `tipo` (antes: uma por máquina, com a linha inteira do equipamento)
    linhas = db.query(NVR.tipo).filter(NVR.machine_id.in_(ids), NVR.active == True).all()  # noqa: E712
    return {str(tipo or "NVR").strip().upper() for (tipo,) in linhas}


def _titulo_relatorio(tipos) -> str:
    """Título do assunto/cabeçalho: só cita câmeras se houver equipamento com câmeras."""
    if _com_cameras(tipos):
        return "Verificação de câmeras e Backup dos equipamentos"
    return "Backup dos equipamentos"


def _texto_servico(tipos) -> str:
    """Linha de "Serviço executado", citando só os tipos presentes."""
    rotulos = _rotulos_tipos(tipos)
    lista = f" ({', '.join(rotulos)})" if rotulos else ""
    if _com_cameras(tipos):
        return f"Backup das configurações dos equipamentos{lista} e verificação das câmeras e gravações."
    return f"Backup das configurações dos equipamentos{lista}."


def _comunicacao_ou_offline(cam: dict) -> str:
    """`status_comunicacao` da câmera; agente antigo (só `online`): ONLINE se online, senão OFFLINE."""
    return cam.get("status_comunicacao") or ("ONLINE" if cam.get("online") else "OFFLINE")


def _status_gravacao(cam: dict) -> str:
    """`status_gravacao` da câmera; agente antigo: gravou hoje pelo último dia do mapa (ou por `total_dias`)."""
    status = cam.get("status_gravacao")
    if status:
        return status
    mapa = cam.get("mapa", "")
    gravou_hoje = (mapa[-1] in ("█", "▒")) if mapa else (cam.get("total_dias", 0) > 0)
    return "COM_GRAVACAO" if gravou_hoje else "SEM_GRAVACAO"


def _build_backup_section(nvr_results: List[dict], overall: str, numero: int) -> str:
    """Seção de backup dos equipamentos (lista única; o título cita só os tipos presentes)."""
    rotulos = _rotulos_tipos(_tipo(r) for r in nvr_results)
    titulo = f"Backup de Equipamentos ({', '.join(rotulos)})" if rotulos else "Backup de Equipamentos"

    # _norm_status já converte PARTIAL/ERROR em PARCIAL/ERRO
    icon_map = {"OK": "✅", "PARCIAL": "⚠️", "ERRO": "❌", "SEM_ARQUIVOS": "ℹ️"}

    def _linha(r: dict) -> str:
        st = _norm_status(r)
        if st == "OK":
            texto = "OK"
        elif st == "SEM_ARQUIVOS":
            texto = "Gravações OK (Backup de config. não suportado)"
        else:
            texto = "FALHA — " + (st or "DESCONHECIDO")
        return f"{icon_map.get(st, '❓')} {r.get('nome', '?')}: {texto}"

    lines = "\n".join(_linha(r) for r in nvr_results)

    return (
        f"\n{_b(f'{numero}. {titulo}')}\n"
        f"{LINHA}\n"
        f"Backup de configurações de todos os equipamentos:\n"
        f"{_b('Resultado por equipamento:')}\n{lines}\n"
    )


def _build_camera_section(nvr_results: List[dict], numero: int) -> str:
    """Seção de verificação de câmeras e gravações (só equipamentos com câmeras)."""
    cam_results = [r for r in nvr_results if _tem_cameras(r)]
    total_cameras = 0
    cameras_online = 0
    cameras_offline = 0
    cameras_online_sem_gravacao = 0  # inclui as prolongadas
    cameras_sem_gravacao_prolongada = 0
    problemas_por_nvr: dict[str, list[str]] = {}

    for r in cam_results:
        cameras = r.get("cameras") or []
        nvr_nome = r.get("nome", "?")
        problemas: list[str] = []

        if not cameras and _norm_status(r) == "ERRO":
            problemas.append("❌ Câmeras não verificadas (equipamento sem resposta ou falha no login)")

        for cam in cameras:
            total_cameras += 1
            cam_nome = cam.get("nome", f"Canal {cam.get('canal', '?')}")

            # Mesmo critério do resultado e dos anexos: sem `status_comunicacao` nem `online` = OFFLINE
            status_comunicacao = _comunicacao_ou_offline(cam)
            status_gravacao = _status_gravacao(cam)
            cam = {**cam, "status_gravacao": status_gravacao}  # agente antigo não manda o campo

            if status_comunicacao == "ONLINE":
                cameras_online += 1
                if status_gravacao == "SEM_GRAVACAO":
                    cameras_online_sem_gravacao += 1
                    if sem_gravacao_prolongada(cam):
                        cameras_sem_gravacao_prolongada += 1
                        problemas.append(f"❌ {cam_nome}: Online, mas {rotulo_sem_gravacao(cam).lower()}")
                    else:
                        problemas.append(f"⚠️ {cam_nome}: Online, mas {rotulo_sem_gravacao(cam).lower()}")
                elif status_gravacao == "NAO_VERIFICADO":
                    problemas.append(f"⚠️ {cam_nome}: Online, mas falhou ao verificar histórico de gravação")
            elif status_comunicacao == "NAO_VERIFICADO":
                # Sem IP para o ping (ex.: câmera do Digifort só com pasta de gravação): não é queda
                if status_gravacao == "SEM_GRAVACAO":
                    icone = "❌" if sem_gravacao_prolongada(cam) else "⚠️"
                    problemas.append(f"{icone} {cam_nome}: {rotulo_sem_gravacao(cam)} (comunicação não verificada)")
            else:
                cameras_offline += 1
                linha_offline = f"❌ {cam_nome}: ({status_comunicacao})"
                if cam.get("offline_desde"):
                    seg, aprox = segundos_offline(cam, datetime.utcnow())
                    if seg is not None:
                        linha_offline += f" — offline {formatar_offline_ha(seg, aprox)}"
                problemas.append(linha_offline)

        if problemas:
            problemas_por_nvr[nvr_nome] = problemas

    # Uma linha por tipo (NVR/DVR, Digifort...), no lugar de "equipamentos com câmeras"
    contagem: dict[str, int] = {}
    for r in cam_results:
        t = _tipo(r) or "NVR"
        contagem[t] = contagem.get(t, 0) + 1
    ordem = [t for t in ORDEM_TIPOS if t in contagem] + sorted(t for t in contagem if t not in ORDEM_TIPOS)
    linhas_tipos = "".join(f"Total de {ROTULO_TIPO.get(t, t)}: {contagem[t]}\n" for t in ordem)

    section = (
        f"\n{_b(f'{numero}. Verificação de Câmeras dos CFTVs')}\n"
        f"{LINHA}\n"
        f"Verificação das câmeras dos equipamentos compatíveis\n"
        f"{linhas_tipos}"
        f"Total de câmeras: {total_cameras}\n"
        f"Câmeras online: {cameras_online}\n"
        f"Câmeras offline: {cameras_offline}\n"
        f"Câmeras online {ROTULO_SEM_GRAVACAO_HOJE.lower()}: "
        f"{cameras_online_sem_gravacao - cameras_sem_gravacao_prolongada}\n"
        f"Câmeras online {ROTULO_SEM_GRAVACAO_PROLONGADA.lower()}: {cameras_sem_gravacao_prolongada}\n"
    )

    if problemas_por_nvr:
        section += f"\n{_b('Câmeras com problemas:')}\n"
        for nvr_nome, probs in problemas_por_nvr.items():
            section += f"\n{_b(f'{nvr_nome}:')}\n"
            section += "\n".join(probs) + "\n"
    elif total_cameras > 0:
        section += f"\n✅ Todas as câmeras estão online e gravando.\n"
    else:
        section += f"\nℹ️ Nenhuma câmera informada pelos equipamentos neste ciclo.\n"

    return section


def _build_result_section(nvr_results: List[dict], numero: int) -> str:
    """Seção Resultado do Serviço (linhas de câmeras/gravações só se houver equipamento com câmeras)."""
    has_cameras = any(_tem_cameras(r) for r in nvr_results)

    backup_ok = all(_norm_status(r) == "OK" for r in nvr_results)
    has_unsupported_backup = any(_norm_status(r) == "SEM_ARQUIVOS" for r in nvr_results)
    
    if backup_ok:
        backup_icon = "✅ Concluído"
    elif has_unsupported_backup and all(_norm_status(r) in ("OK", "SEM_ARQUIVOS") for r in nvr_results):
        backup_icon = "ℹ️ Concluído (alguns equipamentos não suportam backup de arquivo)"
    else:
        backup_icon = "⚠️ Concluído com ressalvas"

    if has_cameras:
        any_nao_verificado = any(_tem_cameras(r) and not r.get("cameras") and _norm_status(r) == "ERRO" for r in nvr_results)
        all_cameras = [cam for r in nvr_results for cam in (r.get("cameras") or [])]
        any_offline = False
        any_no_rec = False
        
        for cam in all_cameras:
            status_comunicacao = _comunicacao_ou_offline(cam)

            if status_comunicacao == "NAO_VERIFICADO":
                # Mesmo critério da seção de câmeras: sem IP para o ping não é queda; só conta a falta de gravação
                if cam.get("status_gravacao") == "SEM_GRAVACAO":
                    any_no_rec = True
                continue

            if status_comunicacao != "ONLINE":
                any_offline = True
            elif _status_gravacao(cam) in ("SEM_GRAVACAO", "NAO_VERIFICADO"):
                any_no_rec = True

        cam_icon = "⚠️ Concluída com problemas" if (any_offline or any_nao_verificado) else "✅ Concluída"
        rec_icon = "⚠️ Concluída com problemas" if (any_offline or any_no_rec or any_nao_verificado) else "✅ Concluída"

    section = (
        f"\n{numero}. Resultado do Serviço\n"
        f"{'─' * 40}\n"
        f"Backup das configurações: {backup_icon}\n"
    )
    if has_cameras:
        section += (
            f"Monitoramento (Câmeras): {cam_icon}\n"
            f"Monitoramento (Gravações): {rec_icon}\n"
        )
    return section


def _cam_is_online(cam: dict) -> bool:
    """Mesmo critério da seção de câmeras: só ONLINE conta como online."""
    return _comunicacao_ou_offline(cam) == "ONLINE"


def _image_filename(cam_nome: str, used: set) -> str:
    """Nome do arquivo = nome da câmera (sem caracteres inválidos); repetidos ganham sufixo."""
    base = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", cam_nome).strip(" .") or "camera"
    name = f"{base}.jpg"
    n = 2
    while name.lower() in used:
        name = f"{base} ({n}).jpg"
        n += 1
    used.add(name.lower())
    return name


def _imagens_de_referencia(db: Session, nvr, cameras: list):
    """Função (índice no relatório, câmera) -> foto de referência da Galeria. NVR: pelo canal. DIGIFORT/DEFENSE:
    o canal do agente não é o da Galeria, então pareia por pasta/nome/IP (`parear_cameras`, a mesma regra da
    Galeria e dos alertas); antes pegava pelo canal e podia anexar a foto de outra câmera."""
    if nvr is None:
        return lambda i, cam: None
    cameras_db = db.query(NVRCamera).filter(NVRCamera.nvr_id == nvr.id).all()
    if (nvr.tipo or "").upper() in ("DIGIFORT", "DEFENSE"):
        por_indice = {i: c.perfect_image_base64 for i, _, c, _ in parear_cameras(cameras_db, cameras)
                      if i is not None and c is not None and c.perfect_image_base64}
        return lambda i, cam: por_indice.get(i)
    por_canal = {c.canal: c.perfect_image_base64 for c in cameras_db if c.perfect_image_base64}
    return lambda i, cam: por_canal.get(_canal_int(cam.get("canal")))


def _collect_offline_images(db: Session, groups: List[tuple]) -> dict:
    """Imagem de referência (perfeita) das câmeras offline.

    `groups`: lista de (machine_id, nvr_results). O NVR é achado por máquina + nome,
    como no recebimento do relatório (routers/agent.py). Retorna `attachments`
    (no máx. MAX_OFFLINE_IMAGES, como (filename, bytes)), `with_image` (offline com
    imagem cadastrada) e `without_image` (offline sem imagem).
    """
    attachments: List[tuple] = []
    used: set = set()
    with_image = 0
    without_image = 0

    for machine_id, nvr_results in groups:
        for r in nvr_results or []:
            # Comunicação não verificada (sem IP para o ping) não é queda: sem imagem de câmera offline
            cameras = r.get("cameras") or []
            offline = [(i, c) for i, c in enumerate(cameras) if isinstance(c, dict)
                       and not _cam_is_online(c) and c.get("status_comunicacao") != "NAO_VERIFICADO"]
            if not offline:
                continue
            nvr = None
            if machine_id is not None:
                nvr = (db.query(NVR).filter(NVR.machine_id == machine_id, NVR.name == r.get("nome"))
                       .order_by(NVR.active.desc()).first())
            imagem_de = _imagens_de_referencia(db, nvr, cameras)
            for i, cam in offline:
                b64 = imagem_de(i, cam)
                if not b64:
                    without_image += 1
                    continue
                with_image += 1
                try:
                    data = base64.b64decode(b64.split(",", 1)[-1], validate=False)
                except (binascii.Error, ValueError):
                    logger.warning(f"Imagem de referência inválida: {r.get('nome')} / canal {cam.get('canal')}")
                    with_image -= 1
                    without_image += 1
                    continue
                cam_nome = cam.get("nome") or f"Canal {cam.get('canal', '?')}"
                attachments.append((_image_filename(cam_nome, used), data))

    return {"attachments": attachments, "with_image": with_image, "without_image": without_image}


def _offline_images_note(info: dict) -> str:
    """Texto do corpo sobre as imagens anexadas (vazio se não houver câmera offline)."""
    total = info["with_image"] + info["without_image"]
    if total == 0:
        return ""
    total_anexos = len(info["attachments"])
    if total_anexos <= MAX_OFFLINE_IMAGES:
        note = f"\n📷 Imagens de referência das câmeras offline: {total_anexos} em anexo.\n"
    else:
        restantes = total_anexos - MAX_OFFLINE_IMAGES
        note = (
            f"\n📷 Imagens de referência das câmeras offline: {MAX_OFFLINE_IMAGES} de {total_anexos} em anexo "
            f"(as demais {restantes} imagem(ns) foram enviadas em resposta a este e-mail).\n"
        )
    if info["without_image"]:
        note += f"{info['without_image']} câmera(s) offline sem imagem de referência cadastrada.\n"
    return note


def _attach_offline_images(msg: EmailMessage, info_or_list) -> None:
    attachments = info_or_list["attachments"] if isinstance(info_or_list, dict) else info_or_list
    for filename, data in attachments:
        msg.add_attachment(data, maintype="image", subtype="jpeg", filename=filename)


def _send_offline_images_replies(
    cfg: dict,
    clean_recipients: List[str],
    original_subject: str,
    parent_msg_id: str,
    remaining_attachments: List[tuple],
    context_name: str,
    total_images: int,
) -> bool:
    """Envia e-mails de resposta encadeados (In-Reply-To/References) com os lotes restantes de imagens."""
    all_ok = True
    current_start = MAX_OFFLINE_IMAGES + 1
    re_subject = original_subject if original_subject.lower().startswith("re:") else f"Re: {original_subject}"

    for i in range(0, len(remaining_attachments), MAX_OFFLINE_IMAGES):
        batch = remaining_attachments[i : i + MAX_OFFLINE_IMAGES]
        batch_end = current_start + len(batch) - 1

        reply_msg = EmailMessage()
        reply_msg["From"] = cfg["email"]
        reply_msg["To"] = ", ".join(clean_recipients)
        reply_msg["Subject"] = re_subject
        reply_msg["In-Reply-To"] = parent_msg_id
        reply_msg["References"] = parent_msg_id
        reply_msg["Message-ID"] = make_msgid()

        body = (
            f"{BARRA}\n"
            f"  {context_name} - Imagens de Câmeras Offline (Continuação)\n"
            f"{BARRA}\n\n"
            f"📷 Imagens de referência das câmeras offline: {current_start} a {batch_end} de {total_images} em anexo.\n\n"
            f"{BARRA}\n"
            f"  Relatório gerado automaticamente — Trilan\n"
            f"{BARRA}\n"
        )
        _set_body(reply_msg, body)
        _attach_offline_images(reply_msg, batch)

        sent = _smtp_send(reply_msg, cfg, clean_recipients)
        if not sent:
            logger.error(f"[SMTP] Falha ao enviar resposta encadeada ({current_start}-{batch_end}) para {clean_recipients}")
            all_ok = False

        current_start += len(batch)

    return all_ok


RESEND_URL = "https://api.resend.com/emails"


def resend_ativo() -> bool:
    """O envio pelo Resend está ligado (variável RESEND_API_KEY no ambiente do Backend)."""
    return bool((settings.RESEND_API_KEY or "").strip())


def _smtp_config(db: Session) -> Optional[dict]:
    """Configuração de envio. Com RESEND_API_KEY, o provedor é o Resend (API HTTP) e o SMTP, se configurado, vira
    reserva (`cfg["smtp"]`); sem ela, só SMTP. O remetente do Resend é RESEND_FROM ou, se vazio, o e-mail do SMTP
    (o domínio precisa estar verificado no Resend). Retorna None (com aviso no log) se não houver como enviar."""
    smtp_cfg = _smtp_config_puro(db)
    if resend_ativo():
        remetente = (settings.RESEND_FROM or "").strip() or (smtp_cfg or {}).get("email")
        if remetente:
            return {
                "provider": "resend",
                "api_key": settings.RESEND_API_KEY.strip(),
                "email": remetente,
                "server": "api.resend.com",
                "port": 443,
                "password": None,
                "smtp": smtp_cfg,
            }
        logger.warning("[Resend] RESEND_API_KEY definida, mas sem remetente (RESEND_FROM ou e-mail do SMTP); usando SMTP.")
    if smtp_cfg is None:
        logger.warning("Envio de e-mail não configurado (nem Resend nem SMTP) — e-mail ignorado.")
    return smtp_cfg


def _smtp_config_puro(db: Session) -> Optional[dict]:
    """Lê a configuração SMTP (tabela settings com fallback para variáveis de ambiente).

    Retorna None se servidor ou e-mail remetente não estiverem configurados.
    """
    smtp_server_setting = db.query(Setting).filter_by(key="smtp_server").first()
    smtp_email_setting = db.query(Setting).filter_by(key="smtp_email").first()
    smtp_port_setting = db.query(Setting).filter_by(key="smtp_port").first()

    smtp_server = smtp_server_setting.value if smtp_server_setting and smtp_server_setting.value else settings.SMTP_SERVER
    smtp_email = smtp_email_setting.value if smtp_email_setting and smtp_email_setting.value else settings.SMTP_EMAIL

    try:
        smtp_port = int(smtp_port_setting.value) if smtp_port_setting and smtp_port_setting.value else settings.SMTP_PORT
    except ValueError:
        smtp_port = settings.SMTP_PORT

    smtp_password = obter_senha_smtp(db)  # decifrada (aceita legado em texto puro; cai na variável SMTP_PASSWORD)

    if not smtp_server or not smtp_email:
        logger.info(f"SMTP não configurado (server='{smtp_server}', email='{smtp_email}').")
        return None

    return {"server": smtp_server, "port": smtp_port, "email": smtp_email, "password": smtp_password}


def _clean_recipients(recipients: Optional[List[str]]) -> List[str]:
    """Limpa e valida destinatários (aceita vários e-mails na mesma entrada, separados por , ou ;)."""
    clean_recipients: List[str] = []
    for r in (recipients or []):
        if not r:
            continue
        parts = str(r).replace(";", ",").split(",")
        for part in parts:
            item = part.strip()
            if item and "@" in item and "." in item:
                if item not in clean_recipients:
                    clean_recipients.append(item)
    return clean_recipients


def _overall_status(nvr_results: List[dict]) -> str:
    """Status geral do backup de uma máquina (texto usado na seção 2)."""
    if any(_norm_status(r) == "ERRO" for r in nvr_results):
        return "❌ COM ERROS"
    if any(_norm_status(r) == "PARCIAL" for r in nvr_results):
        return "⚠️ PARCIAL"
    return "✅ SUCESSO"


def _payload_resend(msg: EmailMessage, clean_recipients: List[str]) -> dict:
    """Converte o EmailMessage montado para o SMTP no JSON da API do Resend (texto, HTML, anexos e os cabeçalhos
    de encadeamento, para as respostas com as imagens restantes continuarem na mesma conversa)."""
    payload: dict = {
        "from": str(msg["From"]),
        "to": clean_recipients,
        "subject": str(msg["Subject"] or ""),
    }
    anexos = []
    for parte in msg.walk():
        if parte.is_multipart():
            continue
        nome = parte.get_filename()
        if nome or parte.get_content_disposition() == "attachment":
            dados = parte.get_payload(decode=True) or b""
            anexos.append({"filename": nome or "anexo", "content": base64.b64encode(dados).decode("ascii")})
        elif parte.get_content_type() == "text/plain" and "text" not in payload:
            payload["text"] = parte.get_content()
        elif parte.get_content_type() == "text/html" and "html" not in payload:
            payload["html"] = parte.get_content()
    if anexos:
        payload["attachments"] = anexos
    cabecalhos = {k: str(msg[k]) for k in ("Message-ID", "In-Reply-To", "References") if msg[k]}
    if cabecalhos:
        payload["headers"] = cabecalhos
    return payload


def _resend_send(msg: EmailMessage, cfg: dict, clean_recipients: List[str]) -> bool:
    """Envio pela API do Resend com retentativas (erro de rede, 429 e 5xx). Erro 4xx de dados não repete.
    A Idempotency-Key (Message-ID) evita e-mail duplicado se uma tentativa chegou ao Resend e a resposta se perdeu."""
    payload = _payload_resend(msg, clean_recipients)
    headers = {"Authorization": f"Bearer {cfg['api_key']}", "Content-Type": "application/json"}
    if msg["Message-ID"]:
        headers["Idempotency-Key"] = str(msg["Message-ID"]).strip("<>")[:256]
    max_retries = 3
    last_error = None
    for attempt in range(1, max_retries + 1):
        try:
            logger.info(f"[Resend] Tentativa {attempt}/{max_retries} para {clean_recipients}...")
            resp = requests.post(RESEND_URL, json=payload, headers=headers, timeout=30)
            if resp.status_code < 300:
                logger.info(f"[Resend] E-mail enviado para {clean_recipients} (id {resp.json().get('id')}).")
                return True
            last_error = f"HTTP {resp.status_code}: {resp.text[:300]}"
            if resp.status_code != 429 and resp.status_code < 500:
                break
        except Exception as exc:  # rede/timeout
            last_error = exc
        logger.warning(f"[Resend] Tentativa {attempt}/{max_retries} falhou: {last_error}")
        if attempt < max_retries:
            time.sleep(2 * attempt)
    logger.error(f"[Resend] Falha no envio para {clean_recipients}: {last_error}")
    return False


def _smtp_send(msg: EmailMessage, cfg: dict, clean_recipients: List[str]) -> bool:
    """Envia o e-mail pelo provedor configurado: Resend (com o SMTP de reserva, se houver) ou SMTP.
    Retorna True em caso de sucesso."""
    if cfg.get("provider") == "resend":
        if _resend_send(msg, cfg, clean_recipients):
            return True
        reserva = cfg.get("smtp")
        if not reserva:
            return False
        logger.warning("[Resend] Falhou; tentando pelo SMTP de reserva.")
        del msg["From"]
        msg["From"] = reserva["email"]
        cfg = reserva
    return _smtp_send_puro(msg, cfg, clean_recipients)


def _smtp_send_puro(msg: EmailMessage, cfg: dict, clean_recipients: List[str]) -> bool:
    """Envio SMTP com retentativas e suporte a SSL/STARTTLS. Retorna True em caso de sucesso."""
    smtp_server, smtp_port = cfg["server"], cfg["port"]
    max_retries = 3
    last_error = None
    timeout_s = 30

    for attempt in range(1, max_retries + 1):
        try:
            logger.info(f"[SMTP] Tentativa {attempt}/{max_retries} para {clean_recipients} via {smtp_server}:{smtp_port}...")
            if smtp_port == 465:
                server = smtplib.SMTP_SSL(smtp_server, smtp_port, timeout=timeout_s)
            else:
                server = smtplib.SMTP(smtp_server, smtp_port, timeout=timeout_s)
                server.ehlo()
                if server.has_extn("STARTTLS"):
                    server.starttls()
                    server.ehlo()

            with server:
                if cfg["password"]:
                    server.login(cfg["email"], cfg["password"])
                server.send_message(msg)

            logger.info(f"[SMTP] E-mail enviado com sucesso para {clean_recipients} na tentativa {attempt}.")
            return True
        except Exception as exc:
            last_error = exc
            logger.warning(f"[SMTP] Tentativa {attempt}/{max_retries} falhou: {exc}")
            if attempt < max_retries:
                time.sleep(2 * attempt)

    logger.error(f"[SMTP] Falha definitiva no envio de e-mail para {clean_recipients} após {max_retries} tentativas: {last_error}")
    return False


def send_backup_report(
    machine_name: str,
    date_str: str,
    nvr_results: List[dict],
    recipients: List[str],
    db: Session,
    zip_path: Optional[Path] = None,
    backup_id: Optional[str] = None,
    base_url: Optional[str] = None,
    public_url: Optional[str] = None,
    machine_id=None,
    incluir_saude: bool = False,
) -> bool:
    """Send backup report email (máquina sem Cliente). Returns True on success.

    Com `machine_id`, anexa a imagem de referência das câmeras offline (máx. MAX_OFFLINE_IMAGES).
    """
    cfg = _smtp_config(db)
    if cfg is None:
        return False

    # ── Limpeza e validação de destinatários ──
    clean_recipients = _clean_recipients(recipients)
    if not clean_recipients:
        logger.warning(f"No valid recipients configured for '{machine_name}' (received: {recipients}) — skipping email.")
        return False

    # ── Overall backup status ──
    overall = _overall_status(nvr_results)
    tipos = {_tipo(r) for r in nvr_results} | _tipos_cadastrados(db, [machine_id])
    titulo = _titulo_relatorio(tipos)

    # ── Date/time formatting (BRT = UTC-3, independente do fuso do container) ──
    now = datetime.utcnow() - timedelta(hours=3)
    date_hora_str = now.strftime("%d/%m/%Y – %H:%M")

    # ── Build email ──
    msg = EmailMessage()
    msg_id = make_msgid()
    msg["Message-ID"] = msg_id
    msg["From"] = cfg["email"]
    msg["To"] = ", ".join(clean_recipients)
    msg["Subject"] = f"{machine_name} POP - {titulo} — {date_str}"

    # ── Header ──
    body = (
        f"{BARRA}\n"
        f"{_b(f'{machine_name} POP - {titulo}')}\n"
        f"{BARRA}\n\n"
        f"Data e hora: {date_hora_str}\n"
        f"Serviço executado:\n"
        f"{_texto_servico(tipos)}\n\n"
    )

    # ── Câmeras e Gravações (só se a máquina tiver equipamento com câmeras) ──
    numero = 1
    offline_images = _collect_offline_images(db, [(machine_id, nvr_results)])
    if any(_tem_cameras(r) for r in nvr_results):
        body += _build_camera_section(nvr_results, numero)
        body += _offline_images_note(offline_images)
        numero += 1

    # ── Backup ──
    body += _build_backup_section(nvr_results, overall, numero)
    numero += 1

    # ── Download links / attachment ──
    attach = False
    if zip_path and zip_path.exists():
        size = zip_path.stat().st_size
        if size <= LIMIT_ATTACH_BYTES:
            attach = True
            body += "\n📎 O arquivo ZIP protegido está em anexo.\n"
        else:
            body += f"\n⚠️ O ZIP excede o limite de anexo (5 MB) e não pôde ser anexado.\n"

    if backup_id:
        body += f"\n🔗 LINKS PARA BAIXAR O BACKUP DIRETAMENTE:\n"
        link_public = None
        if public_url:
            link_public = f"{public_url.rstrip('/')}/api/v1/backups/public-download/{backup_id}"
            body += f"  Acesso: {link_public}\n"
        if base_url:
            link_ddns = f"{base_url.rstrip('/')}/api/v1/backups/public-download/{backup_id}"
            # Evita repetir o mesmo link quando base_url coincide com a URL pública
            if link_ddns != link_public:
                body += f"  Acesso: {link_ddns}\n"
        body += f"\n  O link não requer senha do painel e pode ser acessado de qualquer navegador.\n"
    elif zip_path and not attach:
        body += f"\n  Arquivado no servidor: {zip_path.name}\n"

    # ── Saúde dos Equipamentos ──
    if incluir_saude:
        body += montar_saude_email(db, machine_id, nvr_results, numero)
        numero += 1

    # ── Resultado do Serviço ──
    body += _build_result_section(nvr_results, numero)

    # ── Footer ──
    body += (
        f"\n{BARRA}\n"
        f"  Relatório gerado automaticamente — Trilan\n"
        f"{BARRA}\n"
    )

    _set_body(msg, body)

    # Daqui em diante só disco e SMTP (até ~100 s): devolve a conexão do banco ao pool antes
    encerrar_transacao(db)

    if attach and zip_path:
        msg.add_attachment(
            zip_path.read_bytes(),
            maintype="application",
            subtype="zip",
            filename=zip_path.name,
        )
    all_attachments = offline_images.get("attachments") or []
    first_batch = all_attachments[:MAX_OFFLINE_IMAGES]
    remaining_batch = all_attachments[MAX_OFFLINE_IMAGES:]

    _attach_offline_images(msg, first_batch)

    sent = _smtp_send(msg, cfg, clean_recipients)
    if not sent:
        return False

    if remaining_batch:
        _send_offline_images_replies(
            cfg=cfg,
            clean_recipients=clean_recipients,
            original_subject=msg["Subject"],
            parent_msg_id=msg_id,
            remaining_attachments=remaining_batch,
            context_name=machine_name,
            total_images=len(all_attachments),
        )

    return True


# ─── E-mail único por rodada do Cliente ────────────────────────────────────

def send_customer_report(
    customer_name: str,
    run_id: str,
    run_trigger: str,
    started_at: Optional[datetime],
    entries: List[dict],
    recipients: List[str],
    db: Session,
    has_zip: bool = False,
    public_url: Optional[str] = None,
    base_url: Optional[str] = None,
    manual_machine_name: Optional[str] = None,
    incluir_saude: bool = False,
) -> bool:
    """Envia o e-mail único da rodada do Cliente. Retorna True em caso de sucesso.

    `entries`: uma por máquina esperada (ordem da rodada), com chaves
    `name`, `status` (status do backup ou None se não executou), `nvr_results` e,
    opcionalmente, `machine_id`.
    O ZIP unificado da rodada fica disponível por link público (não vai anexo); anexos
    são só as imagens de referência das câmeras offline (máx. MAX_OFFLINE_IMAGES no e-mail).
    """
    cfg = _smtp_config(db)
    if cfg is None:
        return False

    clean_recipients = _clean_recipients(recipients)
    if not clean_recipients:
        logger.warning(f"No valid recipients configured for customer '{customer_name}' (received: {recipients}) — skipping email.")
        return False

    # Datas em BRT (UTC-3); started_at é UTC naive (REGRA-001)
    ref = (started_at or datetime.utcnow()) - timedelta(hours=3)
    date_str = ref.strftime("%d-%m-%Y")
    date_hora_str = ref.strftime("%d/%m/%Y – %H:%M")

    reported = [e for e in entries if e.get("status")]
    tipos = {_tipo(r) for e in reported for r in (e.get("nvr_results") or [])}
    tipos |= _tipos_cadastrados(db, [e.get("machine_id") for e in entries])
    titulo = _titulo_relatorio(tipos)

    subject = f"{customer_name} - {titulo} — {date_str}"
    if run_trigger == "manual_machine" and manual_machine_name:
        subject += f" (backup avulso: {manual_machine_name})"

    msg = EmailMessage()
    msg_id = make_msgid()
    msg["Message-ID"] = msg_id
    msg["From"] = cfg["email"]
    msg["To"] = ", ".join(clean_recipients)
    msg["Subject"] = subject

    # ── Cabeçalho ──
    body = (
        f"{BARRA}\n"
        f"{_b(f'{customer_name} - {titulo}')}\n"
        f"{BARRA}\n\n"
        f"Data e hora: {date_hora_str}\n"
        f"Serviço executado:\n"
        f"{_texto_servico(tipos)}\n"
    )

    # ── Só avisa das máquinas que não reportaram ──
    faltando = [e.get("name") or "?" for e in entries if not e.get("status")]
    if faltando:
        body += (
            f"\n❌ Sem retorno ({len(reported)}/{len(entries)} máquina(s) reportaram): "
            f"{', '.join(faltando)}\n"
        )

    # ── Bloco por máquina que reportou ──
    for e in reported:
        nvr_results = e.get("nvr_results") or []
        nome_maquina = e.get("name") or "?"
        body += (
            f"\n{BARRA}\n"
            f"{_b(f'Máquina: {nome_maquina}')}\n"
            f"{BARRA}\n"
        )
        numero = 1
        if any(_tem_cameras(r) for r in nvr_results):
            body += _build_camera_section(nvr_results, numero)
            numero += 1
        body += _build_backup_section(nvr_results, _overall_status(nvr_results), numero)
        numero += 1
        if incluir_saude:
            body += montar_saude_email(db, e.get("machine_id"), nvr_results, numero)

    # ── Imagens de referência das câmeras offline (todas as máquinas) ──
    offline_images = _collect_offline_images(
        db, [(e.get("machine_id"), e.get("nvr_results") or []) for e in reported]
    )
    body += _offline_images_note(offline_images)

    # ── Link do ZIP unificado da rodada ──
    if has_zip:
        links = []
        if public_url:
            links.append(f"{public_url.rstrip('/')}/api/v1/backups/public-run-download/{run_id}")
        if base_url:
            link_base = f"{base_url.rstrip('/')}/api/v1/backups/public-run-download/{run_id}"
            if link_base not in links:
                links.append(link_base)
        if links:
            body += f"\n\n🔗 LINK PARA BAIXAR O ZIP DA RODADA (todas as máquinas):\n"
            for link in links:
                body += f"  Acesso: {link}\n"
            body += f"\n  O link não requer senha do painel e pode ser acessado de qualquer navegador.\n"
        else:
            body += "\n\n📦 ZIP disponível no painel.\n"

    # ── Rodapé ──
    body += (
        f"\n{BARRA}\n"
        f"  Relatório gerado automaticamente — Trilan\n"
        f"{BARRA}\n"
    )

    _set_body(msg, body)

    # Daqui em diante só SMTP (até ~100 s): devolve a conexão do banco ao pool antes
    encerrar_transacao(db)

    all_attachments = offline_images.get("attachments") or []
    first_batch = all_attachments[:MAX_OFFLINE_IMAGES]
    remaining_batch = all_attachments[MAX_OFFLINE_IMAGES:]

    _attach_offline_images(msg, first_batch)

    sent = _smtp_send(msg, cfg, clean_recipients)
    if not sent:
        return False

    if remaining_batch:
        _send_offline_images_replies(
            cfg=cfg,
            clean_recipients=clean_recipients,
            original_subject=msg["Subject"],
            parent_msg_id=msg_id,
            remaining_attachments=remaining_batch,
            context_name=customer_name,
            total_images=len(all_attachments),
        )

    return True
