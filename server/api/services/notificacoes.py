"""Notificações operacionais: as automáticas (licença da UNM2000 vencendo, backup com falha, agente offline, disco do
servidor com problema no SMART), as
opt-in por item (câmera offline, alarmes das centrais do DEFENSE) e as personalizadas (criadas pelo usuário). Geradas periodicamente (chamado por `main.py` a cada 15 min), aparecem no
painel (pop-up ao logar + aba Notificações) e, quando configurado, por e-mail: um só por dia e por pessoa, às 7h de
Brasília, com todos os avisos (fila em NotificacaoEmailFila; ver `enviar_resumo_diario`)."""
import html
import logging
from datetime import date, datetime, timedelta
from email.message import EmailMessage
from typing import Optional

from sqlalchemy import or_
from sqlalchemy.orm import Session, selectinload

from models import (ConfiguracaoNotificacao, Conta, Machine, NotificacaoEmailFila, NotificacaoEmailReenvio,
                    NotificacaoPersonalizada, NVR, NVRCamera, Notificacao, Setting, Usuario)
from services import eventos_sistema
from services import pabx as servico_pabx
from services.camera_offline import formatar_offline_ha, opcoes_cameras_sem_fotos, segundos_offline
from services.datas import FORMATO_STATUS, para_utc_naive
from services.datas import ler_data_status as _data_status
from services.email_service import _clean_recipients, _smtp_config, _smtp_send
from services.galeria_vms import status_por_camera
from services.licenca_unm import licenca_da_config

logger = logging.getLogger("trilan.notificacoes")

TIPOS = ("LICENCA_UNM2000", "BACKUP_FALHOU", "AGENTE_OFFLINE", "DISCO_SERVIDOR", "PABX", "PABX_RAMAL")  # tipos com preferência geral por conta (ConfiguracaoNotificacao)
# Todos os tipos que a aba Notificações e "O que eu recebo por e-mail" podem mostrar, na ordem da tela
TODOS_OS_TIPOS = ("BACKUP_FALHOU", "AGENTE_OFFLINE", "DISCO_SERVIDOR", "CAMERA_OFFLINE", "ONU_OFFLINE", "SINAL_OPTICO",
                  "LICENCA_UNM2000", "ALARME", "ANTENA_OFFLINE", "PABX", "PABX_RAMAL", "PERSONALIZADA")
LIMIAR_LICENCA_DIAS = 10          # a partir de quantos dias antes do vencimento o alerta (e o e-mail diário) começam
LIMIAR_AGENTE_OFFLINE_MIN = 15    # máquina ativa sem contato por mais que isso = notificação (o status "ao vivo" usa 180s)
LIMIAR_CAMERA_OFFLINE_MIN = 15    # câmera marcada para notificar, offline por mais que isso = notificação
LIMIAR_ALARME_SEM_DADOS_MIN = 20  # status dos alarmes mais velho que isso (agente coleta a cada 5 min) não abre nem fecha alerta
LIMIAR_ANTENA_OFFLINE_MIN = 10    # antena marcada para notificar, fora do ar por mais que isso = notificação (o agente coleta a cada 3 min)
LIMIAR_ANTENA_SEM_DADOS_MIN = 20  # status das antenas mais velho que isso não abre nem fecha alerta
LIMIAR_PABX_RAMAL_MIN = 10        # ramal offline por mais que isso = notificação (o agente coleta a cada 3 min)
LIMIAR_PABX_MIN = 5               # tronco/registro fora ou Asterisk parado por mais que isso
LIMIAR_PABX_FALHA_MIN = 10        # PABX sem leitura por mais que isso
LIMIAR_PABX_SEM_DADOS_MIN = 20    # status do PABX mais velho que isso não abre nem fecha alerta
LIMIAR_OLT_MIN = 10              # ONU offline/sinal crítico por mais que isso entra no alerta da OLT (o agente coleta a cada 30 s a 5 min)
LIMIAR_OLT_SEM_DADOS_MIN = 20    # status da OLT mais velho que isso não abre nem fecha alerta
LIMIAR_DISCO_SEM_DADOS_MIN = 90  # SMART lido há mais que isso (agente lê a cada 30 min) ou máquina sem ping: não abre nem fecha
REFERENCIA_EVENTOS_WINDOWS = "eventos-windows"  # notificação DISCO_SERVIDOR dos erros no log do Windows


def tipo_ativo(db: Session, conta_id, tipo: str) -> bool:
    """Preferência da conta para esse tipo (ausente no banco = ativo)."""
    cfg = db.query(ConfiguracaoNotificacao).filter_by(conta_id=conta_id, tipo=tipo).first()
    return cfg.ativo if cfg else True


def _preferencias(db: Session, tipo: str):
    """`tipo_ativo` com memória por conta, para os laços que passam por todas as máquinas (1 consulta por conta)."""
    cache: dict = {}

    def ativo(conta_id) -> bool:
        if conta_id not in cache:
            cache[conta_id] = tipo_ativo(db, conta_id, tipo)
        return cache[conta_id]

    return ativo


def _notificacao_aberta(db: Session, conta_id, tipo: str, machine_id=None, nvr_id=None, definicao_id=None, camera_id=None,
                        referencia=None) -> Optional[Notificacao]:
    return db.query(Notificacao).filter(
        Notificacao.conta_id == conta_id, Notificacao.tipo == tipo, Notificacao.resolvido_em.is_(None),
        Notificacao.machine_id == machine_id, Notificacao.nvr_id == nvr_id, Notificacao.definicao_id == definicao_id,
        Notificacao.camera_id == camera_id, Notificacao.referencia == referencia,
    ).first()


def abrir_ou_atualizar(db: Session, conta_id, tipo: str, titulo: str, mensagem: str, machine_id=None, nvr_id=None, definicao_id=None,
                       camera_id=None, referencia=None) -> Notificacao:
    """Cria a notificação se não houver uma aberta igual; se já houver, só atualiza o texto (ex.: dias restantes)."""
    titulo = (titulo or "")[:255]
    existente = _notificacao_aberta(db, conta_id, tipo, machine_id, nvr_id, definicao_id, camera_id, referencia)
    if existente:
        existente.titulo, existente.mensagem = titulo, mensagem
        existente.atualizado_em = datetime.utcnow()
        return existente
    nova = Notificacao(conta_id=conta_id, tipo=tipo, titulo=titulo, mensagem=mensagem, machine_id=machine_id,
                       nvr_id=nvr_id, definicao_id=definicao_id, camera_id=camera_id, referencia=referencia)
    db.add(nova)
    return nova


def resolver(db: Session, conta_id, tipo: str, machine_id=None, nvr_id=None, definicao_id=None, camera_id=None,
             referencia=None) -> None:
    """Fecha a notificação aberta (se houver) quando a condição deixou de valer."""
    existente = _notificacao_aberta(db, conta_id, tipo, machine_id, nvr_id, definicao_id, camera_id, referencia)
    if existente:
        existente.resolvido_em = datetime.utcnow()


def encerrar_sem_alvo(db: Session, agora: Optional[datetime] = None) -> int:
    """Fecha os alertas abertos cujo alvo deixou de ser monitorado: máquina ou equipamento desativado, câmera
    desmarcada e notificação personalizada desativada. As verificações só percorrem o que está ativo e marcado, então
    sem isto o alerta ficava aberto para sempre, com o texto parado. Retorna quantos fechou."""
    agora = agora or datetime.utcnow()
    maquinas_fora = db.query(Machine.id).filter(Machine.active.isnot(True))
    equipamentos_fora = db.query(NVR.id).join(Machine, NVR.machine_id == Machine.id).filter(
        or_(NVR.active.isnot(True), Machine.active.isnot(True)))
    cameras_fora = db.query(NVRCamera.id).filter(NVRCamera.notificar_offline.isnot(True))
    definicoes_fora = db.query(NotificacaoPersonalizada.id).filter(NotificacaoPersonalizada.ativo.isnot(True))
    sobrando = db.query(Notificacao).filter(
        Notificacao.resolvido_em.is_(None),
        or_(
            Notificacao.machine_id.in_(maquinas_fora),
            Notificacao.nvr_id.in_(equipamentos_fora),
            Notificacao.camera_id.in_(cameras_fora),
            Notificacao.definicao_id.in_(definicoes_fora),
        ),
    ).all()
    for notif in sobrando:
        notif.resolvido_em = agora
    return len(sobrando)


def destinatarios_notificacao(db: Session, conta: Conta, tipo: Optional[str] = None, machine_id=None) -> list:
    """Quem recebe o e-mail de uma notificação: o e-mail de contato da conta (sempre) + os usuários ativos da conta com
    `notif_email` ligado que aceitam esse tipo (`notif_tipos` None = todos) e enxergam a máquina (ADMIN vê todas;
    VISUALIZADOR/LEITURA sem máquinas marcadas veem todas). O e-mail de backup é outro: lista de cada máquina/cliente."""
    emails = [conta.email_contato] if conta.email_contato else []
    usuarios = db.query(Usuario).filter(
        Usuario.conta_id == conta.id, Usuario.ativo == True, Usuario.notif_email == True,  # noqa: E712
    ).order_by(Usuario.email.asc()).all()
    for u in usuarios:
        if tipo and u.notif_tipos is not None and tipo not in u.notif_tipos:
            continue
        if machine_id is not None and u.papel != "ADMIN" and u.maquinas and machine_id not in u.maquinas:
            continue
        emails.append(u.email)
    return _clean_recipients(emails)


def _enviar_email(db: Session, conta: Conta, assunto: str, texto_puro: str, corpo_html: str, contexto: str,
                  tipo: Optional[str] = None, machine_id=None) -> bool:
    """Põe o aviso na fila do e-mail diário (NotificacaoEmailFila) em vez de mandar na hora: cada pessoa recebe um
    e-mail só por dia, às 7h de Brasília, com todos os avisos (ver `enviar_resumo_diario`). Retorna True quando
    enfileirou, para quem chama marcar o aviso como dado (ultimo_email_em), como fazia com o envio. Sem SMTP
    configurado ou sem nenhum destinatário, não enfileira (False), como antes."""
    if _smtp_config(db) is None:
        return False
    if not destinatarios_notificacao(db, conta, tipo, machine_id):
        logger.warning("%s (conta %s) sem destinatários para o e-mail.", contexto, conta.id)
        return False
    db.add(NotificacaoEmailFila(
        conta_id=conta.id, tipo=tipo, machine_id=machine_id, assunto=(assunto or "")[:255],
        texto=texto_puro or "", corpo_html=corpo_html or "",
    ))
    return True


# ─── Tipos disponíveis na conta ────────────────────────────────────────────────────────────────────────────
TIPOS_COM_CAMERAS = ("NVR", "DIGIFORT", "DEFENSE")   # os mesmos do card "Câmeras offline" (routers/notificacoes.py)


def tipos_disponiveis(db: Session, conta_id) -> list:
    """Tipos de notificação que fazem sentido para a conta, pelas máquinas e equipamentos ativos cadastrados nela
    (desde 17/12/2026; a aba Notificações só mostra estes, menos para o super admin, que vê todos):
    máquina -> backup com erro e agente offline; máquina Windows -> disco do servidor; NVR/Digifort/Defense ->
    câmera offline; OLT -> ONU offline e sinal óptico (e licença, se for UNM2000 ou sem fabricante, como nos
    cadastros antigos); Defense -> alarmes; antena; PABX -> PABX e ramal. Personalizada vale sempre."""
    tipos = {"PERSONALIZADA"}
    maquinas = db.query(Machine.agente_tipo).filter(Machine.conta_id == conta_id, Machine.active == True).all()  # noqa: E712
    if maquinas:
        tipos |= {"BACKUP_FALHOU", "AGENTE_OFFLINE"}
    if any((agente or "WINDOWS").upper() != "MIKROTIK" for (agente,) in maquinas):
        tipos.add("DISCO_SERVIDOR")
    equipamentos = db.query(NVR.tipo, NVR.config_extra).join(Machine, NVR.machine_id == Machine.id).filter(
        Machine.conta_id == conta_id, Machine.active == True, NVR.active == True,  # noqa: E712
    ).all()
    for tipo, extra in equipamentos:
        tipo = (tipo or "").upper()
        if tipo in TIPOS_COM_CAMERAS:
            tipos.add("CAMERA_OFFLINE")
        if tipo == "DEFENSE":
            tipos.add("ALARME")
        if tipo == "OLT":
            tipos |= {"ONU_OFFLINE", "SINAL_OPTICO"}
            fabricante = str((extra or {}).get("fabricante_olt") or "") if isinstance(extra, dict) else ""
            if not fabricante or "unm" in fabricante.lower():
                tipos.add("LICENCA_UNM2000")
        if tipo == "ANTENA":
            tipos.add("ANTENA_OFFLINE")
        if tipo == "PABX":
            tipos |= {"PABX", "PABX_RAMAL"}
    return [t for t in TODOS_OS_TIPOS if t in tipos]


# ─── E-mail diário ─────────────────────────────────────────────────────────────────────────────────────────
HORA_RESUMO_UTC = 10        # 7h em Brasília (UTC-3, sem horário de verão)
GUARDA_FILA_DIAS = 30       # linhas já enviadas ficam esse tempo (consulta de "o que foi no e-mail") e são apagadas
LIMITE_ITENS_EMAIL = 300    # mais que isso num dia: lista os primeiros e diz quantos ficaram de fora
INTERVALO_REENVIO = timedelta(hours=1)  # e-mail diário recusado pelo SMTP: tenta de novo 1 h depois...
TENTATIVAS_EMAIL = 3                    # ...até 3 tentativas no total (a das 7h + 2)


def corte_do_resumo(agora: datetime) -> datetime:
    """Último horário de envio (7h de Brasília) que já passou: entra no e-mail o que foi enfileirado antes dele."""
    corte = agora.replace(hour=HORA_RESUMO_UTC, minute=0, second=0, microsecond=0)
    return corte if agora >= corte else corte - timedelta(days=1)


def _hora_brasilia(momento: datetime) -> str:
    return (momento - timedelta(hours=3)).strftime("%d/%m %H:%M")


def _montar_resumo(itens: list, dia: str, relatorio: Optional[str] = None) -> tuple:
    """(assunto, texto, html) do e-mail diário com os avisos `itens` (NotificacaoEmailFila), do mais antigo ao mais
    novo. `relatorio`: frase sobre o PDF de 24 h anexado (None = sem anexo). Sem avisos, o e-mail diz isso e só leva
    o relatório."""
    total = len(itens)
    mostrados = itens[:LIMITE_ITENS_EMAIL]
    assunto = f"Resumo das notificações de {dia}: " + (f"{total} aviso(s)" if total else "nenhum aviso")
    linhas, partes = [], []
    if relatorio:
        linhas += [relatorio, ""]
        partes.append(f"<p>📎 {html.escape(relatorio)}</p>")
    if not total:
        linhas.append("Nenhum aviso nas últimas 24 horas.")
        partes.append("<p>Nenhum aviso nas últimas 24 horas.</p>")
    else:
        linhas += [f"Avisos das últimas 24 horas ({total}):", ""]
        partes += [f"<p>Avisos das últimas 24 horas (<strong>{total}</strong>):</p>",
                   "<table style='border-collapse:collapse;width:100%;font-family:Arial,sans-serif;font-size:14px'>"]
        for item in mostrados:
            hora = _hora_brasilia(item.criado_em)
            linhas += [f"[{hora}] {item.assunto}", item.texto, ""]
            partes.append(
                "<tr><td style='vertical-align:top;padding:8px 10px;border-top:1px solid #ddd;color:#666;white-space:nowrap'>"
                f"{html.escape(hora)}</td><td style='padding:8px 10px;border-top:1px solid #ddd'>"
                f"<strong>{html.escape(item.assunto)}</strong>{item.corpo_html}</td></tr>"
            )
        partes.append("</table>")
        if total > len(mostrados):
            resto = total - len(mostrados)
            linhas.append(f"E mais {resto} aviso(s). Veja todos na aba Notificações do painel.")
            partes.append(f"<p>E mais {resto} aviso(s). Veja todos na aba Notificações do painel.</p>")
    rodape = "Este é o resumo diário das notificações. Para escolher o que recebe, abra a aba Notificações do painel."
    linhas += ["", rodape]
    partes.append(f"<p style='color:#888;font-size:12px'>{rodape}</p>")
    return assunto, "\n".join(linhas), "".join(partes)


def _mensagem(cfg: dict, para: list, assunto: str, texto: str, corpo: str,
              anexo: Optional[bytes] = None, anexo_nome: Optional[str] = None) -> EmailMessage:
    msg = EmailMessage()
    msg["Subject"], msg["From"], msg["To"] = assunto, cfg["email"], ", ".join(para)
    msg.set_content(texto)
    msg.add_alternative(corpo, subtype="html")
    if anexo:
        msg.add_attachment(anexo, maintype="application", subtype="pdf", filename=anexo_nome or "relatorio.pdf")
    return msg


def _tentar_envio(cfg: dict, para: list, assunto: str, texto: str, corpo: str,
                  anexo: Optional[bytes] = None, anexo_nome: Optional[str] = None) -> bool:
    try:
        return bool(_smtp_send(_mensagem(cfg, para, assunto, texto, corpo, anexo, anexo_nome), cfg, para))
    except Exception:
        logger.exception("Falha ao enviar o e-mail diário das notificações")
        return False


def reenviar_resumos_pendentes(db: Session, cfg: dict, agora: datetime) -> int:
    """Tenta de novo os e-mails diários que o SMTP recusou, quando chega a hora (1 h depois da tentativa anterior).
    Na 3ª tentativa sem sucesso, desiste e deixa no log. Retorna quantos saíram."""
    devidos = (
        db.query(NotificacaoEmailReenvio)
        .filter(NotificacaoEmailReenvio.proxima_tentativa_em <= agora)
        .with_for_update(skip_locked=True)
        .all()
    )
    if not devidos:
        return 0
    pacotes = [([e for e in r.para.split(",") if e], r.assunto, r.texto, r.corpo_html, r.anexo, r.anexo_nome,
                r.tentativas_feitas) for r in devidos]
    for r in devidos:  # sai da fila antes do SMTP (até ~100 s): a falha recoloca com a próxima tentativa
        db.delete(r)
    db.commit()
    enviados = 0
    for para, assunto, texto, corpo, anexo, anexo_nome, feitas in pacotes:
        if _tentar_envio(cfg, para, assunto, texto, corpo, anexo, anexo_nome):
            enviados += 1
            continue
        feitas += 1
        if feitas >= TENTATIVAS_EMAIL:
            logger.error("E-mail diário das notificações desistido depois de %d tentativas (%d destinatário(s)).",
                         feitas, len(para))
            continue
        db.add(NotificacaoEmailReenvio(para=",".join(para), assunto=assunto, texto=texto, corpo_html=corpo,
                                       anexo=anexo, anexo_nome=anexo_nome, tentativas_feitas=feitas,
                                       proxima_tentativa_em=agora + INTERVALO_REENVIO))
        db.commit()
    return enviados


# ─── Relatório de 24 h no e-mail diário (desde 17/12/2026) ──────────────────────────────────────────────
# Todo dia, às 7h, quem recebe as notificações por e-mail ganha o PDF das últimas 24 h (o mesmo do botão Relatório
# da aba Clientes/Setores), mesmo sem avisos. Cada pessoa recebe as máquinas que vê: e-mail de contato da conta,
# ADMIN e usuário sem máquinas marcadas, todas as da conta; os demais, só as liberadas. Conta vencida ou suspensa
# não recebe o relatório (os avisos continuam). A Setting guarda o último horário das 7h já atendido.
CHAVE_RELATORIO_DIARIO = "notificacoes_relatorio_diario"


def _escopo_por_email(db: Session, conta: Conta) -> dict:
    """{e-mail: None (todas as máquinas da conta) ou frozenset das máquinas que a pessoa vê}."""
    escopos: dict = {}
    usuarios = db.query(Usuario).filter(Usuario.conta_id == conta.id, Usuario.ativo == True).all()  # noqa: E712
    for u in usuarios:
        email = (u.email or "").strip().lower()
        if email:
            escopos[email] = None if u.papel == "ADMIN" or not u.maquinas else frozenset(u.maquinas)
    for email in _clean_recipients([conta.email_contato]):  # o contato pode ter vários endereços
        escopos[email.lower()] = None
    return escopos


def _relatorio_24h(db: Session, conta: Conta, escopo, agora: datetime) -> tuple:
    """(pdf, nome do arquivo, frase para o e-mail) do relatório das últimas 24 h das máquinas ativas da conta no
    `escopo`; (None, None, None) se não houver máquina ou o PDF falhar (o e-mail sai sem anexo)."""
    from services import relatorio_pdf, relatorio_periodo
    from services.contas import rotulos_da_conta
    from services.historico_consulta import resolver_periodo

    maquinas = db.query(Machine).filter(Machine.conta_id == conta.id, Machine.active == True).all()  # noqa: E712
    if escopo is not None:
        maquinas = [m for m in maquinas if m.id in escopo]
    if not maquinas:
        return None, None, None
    try:
        rotulos = rotulos_da_conta(conta)
        periodo = resolver_periodo("24h", None, None, agora)
        dados = relatorio_periodo.montar(db, relatorio_periodo.agrupar_por_cliente(maquinas, rotulos["grupo_singular"]),
                                         periodo, agora)
        pdf = relatorio_pdf.gerar_pdf_periodo(rotulos, dados, agora)
    except Exception:
        logger.exception("Falha ao gerar o relatório de 24 h da conta %s para o e-mail diário", conta.id)
        return None, None, None
    nome = f"Relatorio_24h_{(agora - timedelta(hours=3)).strftime('%Y-%m-%d')}.pdf"
    return pdf, nome, f"Em anexo, o relatório das últimas 24 horas ({len(maquinas)} máquina(s))."


def _vez_do_relatorio(db: Session, corte: datetime) -> bool:
    """O relatório deste horário das 7h ainda não saiu? Na primeira vez (sem a Setting), marca o horário atual como
    feito: assim a publicação desta mudança não dispara e-mails no meio do dia; o primeiro sai no dia seguinte."""
    linha = db.query(Setting).filter(Setting.key == CHAVE_RELATORIO_DIARIO).with_for_update().first()
    texto = corte.strftime(FORMATO_STATUS)
    if linha is None:
        db.add(Setting(key=CHAVE_RELATORIO_DIARIO, value=texto))
        return False
    return (linha.value or "") < texto


def _marcar_relatorio(db: Session, corte: datetime) -> None:
    linha = db.get(Setting, CHAVE_RELATORIO_DIARIO)
    linha.value = corte.strftime(FORMATO_STATUS)


def _contas_do_relatorio(db: Session, agora: datetime) -> list:
    """Contas com máquina ativa, sem as vencidas ou suspensas."""
    from services.contas import conta_bloqueada

    ids = {cid for (cid,) in db.query(Machine.conta_id).filter(Machine.active == True).distinct().all() if cid}  # noqa: E712
    contas = db.query(Conta).filter(Conta.id.in_(ids)).all() if ids else []
    return [c for c in contas if not conta_bloqueada(c, agora)]


def enviar_resumo_diario(db: Session, agora: Optional[datetime] = None) -> int:
    """Uma vez por dia (passou das 7h de Brasília): junta os avisos da fila enfileirados antes desse horário e manda
    um e-mail por destinatário, só com os avisos que ele recebe (tipo e máquina, como `destinatarios_notificacao`),
    com o relatório das últimas 24 h em PDF anexado (as máquinas que a pessoa vê). Desde 17/12/2026 sai todo dia,
    mesmo sem avisos, para quem recebe as notificações por e-mail. Quem recebe exatamente os mesmos avisos e as
    mesmas máquinas vai no mesmo e-mail. A fila e a Setting são marcadas antes de gerar os PDFs e de enviar (o SMTP
    pode levar até ~100 s e não deve segurar a transação); se o SMTP falhar, o e-mail daquele grupo é tentado de
    novo 1 hora depois, até 3 tentativas no total (`reenviar_resumos_pendentes`). Retorna quantos e-mails saíram."""
    agora = agora or datetime.utcnow()
    corte = corte_do_resumo(agora)
    cfg = _smtp_config(db)
    reenviados = reenviar_resumos_pendentes(db, cfg, agora) if cfg else 0
    db.query(NotificacaoEmailFila).filter(
        NotificacaoEmailFila.enviado_em < agora - timedelta(days=GUARDA_FILA_DIAS)
    ).delete(synchronize_session=False)
    if cfg is None:  # sem SMTP: a fila espera e o relatório deste dia fica para quando houver
        db.commit()
        return 0
    relatorio = _vez_do_relatorio(db, corte)
    pendentes = (
        db.query(NotificacaoEmailFila)
        .filter(NotificacaoEmailFila.enviado_em.is_(None), NotificacaoEmailFila.criado_em < corte)
        .order_by(NotificacaoEmailFila.criado_em.asc())
        .with_for_update(skip_locked=True)
        .all()
    )
    if not pendentes and not relatorio:
        db.commit()
        return reenviados

    por_conta: dict = {}
    for item in pendentes:
        por_conta.setdefault(item.conta_id, []).append(item)
    contas_relatorio = {c.id: c for c in _contas_do_relatorio(db, agora)} if relatorio else {}
    for conta_id in contas_relatorio:
        por_conta.setdefault(conta_id, [])

    envios = []  # (conta, destinatários, itens, escopo do relatório ou False sem relatório)
    for conta_id, itens in por_conta.items():
        conta = contas_relatorio.get(conta_id) or db.get(Conta, conta_id)
        if not conta:
            continue
        cache: dict = {}
        por_pessoa: dict = {}
        for item in itens:
            chave = (item.tipo, item.machine_id)
            if chave not in cache:
                cache[chave] = destinatarios_notificacao(db, conta, item.tipo, item.machine_id)
            for email in cache[chave]:
                por_pessoa.setdefault(email, []).append(item)
        com_relatorio = conta_id in contas_relatorio
        escopos = _escopo_por_email(db, conta) if com_relatorio else {}
        if com_relatorio:  # todo dia, mesmo sem avisos, para quem recebe as notificações por e-mail
            for email in destinatarios_notificacao(db, conta, None, None):
                por_pessoa.setdefault(email, [])
        grupos: dict = {}
        for email, lista in por_pessoa.items():
            # E-mail que não é de ninguém da conta (não deveria acontecer): nenhuma máquina, nunca todas
            escopo = escopos.get(email.strip().lower(), frozenset()) if com_relatorio else False
            grupos.setdefault((tuple(i.id for i in lista), escopo), (lista, escopo, []))[2].append(email)
        envios += [(conta, emails, lista, escopo) for lista, escopo, emails in grupos.values()]

    for item in pendentes:
        item.enviado_em = agora
    if relatorio:
        _marcar_relatorio(db, corte)
    db.commit()

    dia = _hora_brasilia(corte)[:5]
    pdfs: dict = {}
    enviados = reenviados
    for conta, emails, itens, escopo in envios:
        anexo = anexo_nome = frase = None
        if escopo is not False:
            chave = (conta.id, escopo)
            if chave not in pdfs:
                pdfs[chave] = _relatorio_24h(db, conta, escopo, agora)
            anexo, anexo_nome, frase = pdfs[chave]
        if not itens and not anexo:
            continue  # sem avisos e sem relatório (nenhuma máquina, ou o PDF falhou): nada a dizer
        assunto, texto, corpo = _montar_resumo(itens, dia, frase)
        if _tentar_envio(cfg, emails, assunto, texto, corpo, anexo, anexo_nome):
            enviados += 1
            continue
        logger.warning("E-mail diário das notificações recusado para %d destinatário(s); nova tentativa em 1 h.",
                       len(emails))
        db.add(NotificacaoEmailReenvio(para=",".join(emails), assunto=assunto[:255], texto=texto, corpo_html=corpo,
                                       anexo=anexo, anexo_nome=anexo_nome, tentativas_feitas=1,
                                       proxima_tentativa_em=agora + INTERVALO_REENVIO))
        db.commit()
    return enviados


def _origem_equipamento(nvr: NVR) -> str:
    """Retorna a identificação de origem do equipamento: 'do cliente <Nome>' ou 'da máquina <Nome>'."""
    machine = getattr(nvr, "machine", None)
    customer = getattr(machine, "customer", None) if machine else None
    if customer and getattr(customer, "name", None):
        return f"do cliente '{customer.name}'"
    if machine and getattr(machine, "name", None):
        return f"da máquina '{machine.name}'"
    return ""


def _sufixo_origem(nvr: NVR) -> str:
    """' do cliente <Nome>' / ' da máquina <Nome>' para completar títulos e mensagens; vazio sem origem."""
    origem = _origem_equipamento(nvr)
    return f" {origem}" if origem else ""


def _enviar_email_licenca(db: Session, conta: Conta, nvr: NVR, dias_restantes: int) -> bool:
    origem = _origem_equipamento(nvr)
    sufixo = f" {origem}" if origem else ""
    nome_escapado = html.escape(nvr.name)
    origem_escapada = html.escape(origem)
    sufixo_html = f" {origem_escapada}" if origem_escapada else ""
    if dias_restantes < 0:
        assunto = f"Licença da UNM2000 '{nvr.name}'{sufixo} vencida"
        texto_puro = f"A licença da UNM2000 '{nvr.name}'{sufixo} venceu há {-dias_restantes} dia(s). Renove para não perder o monitoramento."
        corpo_html = f"<p>A licença da UNM2000 <strong>{nome_escapado}</strong>{sufixo_html} venceu há {-dias_restantes} dia(s). Renove para não perder o monitoramento.</p>"
    else:
        assunto = f"Licença da UNM2000 '{nvr.name}'{sufixo} vence em {dias_restantes} dia(s)"
        texto_puro = f"A licença da UNM2000 '{nvr.name}'{sufixo} vence em {dias_restantes} dia(s). Renove para não perder o monitoramento."
        corpo_html = f"<p>A licença da UNM2000 <strong>{nome_escapado}</strong>{sufixo_html} vence em {dias_restantes} dia(s). Renove para não perder o monitoramento.</p>"
    return _enviar_email(db, conta, assunto, texto_puro, corpo_html, f"Licença da UNM2000 '{nvr.name}'{sufixo}",
                         "LICENCA_UNM2000", nvr.machine_id)


def _enviar_email_camera_offline(db: Session, conta: Conta, nvr: NVR, camera_nome: str, tempo_texto: str) -> bool:
    origem = _origem_equipamento(nvr)
    sufixo = f" {origem}" if origem else ""
    nome_eq, nome_cam = html.escape(nvr.name), html.escape(camera_nome)
    origem_escapada = html.escape(origem)
    sufixo_html = f" {origem_escapada}" if origem_escapada else ""
    assunto = f"Câmera '{camera_nome}' offline em '{nvr.name}'{sufixo}"
    texto_puro = f"A câmera '{camera_nome}' do equipamento '{nvr.name}'{sufixo} está offline {tempo_texto}."
    corpo_html = f"<p>A câmera <strong>{nome_cam}</strong> do equipamento <strong>{nome_eq}</strong>{sufixo_html} está offline {tempo_texto}.</p>"
    return _enviar_email(db, conta, assunto, texto_puro, corpo_html, f"Câmera offline '{camera_nome}' em '{nvr.name}'{sufixo}",
                         "CAMERA_OFFLINE", nvr.machine_id)


def _enviar_email_alarme(db: Session, conta: Conta, titulo: str, mensagem: str, tipo: str = "ALARME", machine_id=None) -> bool:
    return _enviar_email(db, conta, titulo, mensagem, f"<p>{html.escape(mensagem)}</p>", f"Alarme '{titulo}'", tipo, machine_id)


def _enviar_email_personalizada(db: Session, conta: Conta, definicao: NotificacaoPersonalizada, titulo: str, mensagem: str) -> bool:
    texto_puro = f"{mensagem}\n\n(Notificação personalizada criada no painel: '{definicao.titulo}'.)"
    corpo_html = f"<p>{html.escape(mensagem)}</p><p style='color:#888;font-size:12px'>Notificação personalizada criada no painel: '{html.escape(definicao.titulo)}'.</p>"
    return _enviar_email(db, conta, titulo, texto_puro, corpo_html, f"Notificação personalizada '{definicao.titulo}'",
                         "PERSONALIZADA")


def verificar_licencas_unm2000(db: Session, hoje: Optional[date] = None) -> int:
    """Abre/atualiza/resolve a notificação de cada OLT com `licenca_fim` cadastrada; envia o e-mail diário
    enquanto faltar <= LIMIAR_LICENCA_DIAS. Retorna quantos e-mails foram enviados nesta chamada."""
    hoje = hoje or date.today()
    enviados = 0
    nvrs = db.query(NVR).join(Machine, NVR.machine_id == Machine.id).filter(
        NVR.tipo == "OLT", NVR.active == True, Machine.active == True
    ).all()
    for nvr in nvrs:
        try:
            licenca = licenca_da_config(nvr.config_extra)
            conta_id = nvr.machine.conta_id
            if not licenca or not tipo_ativo(db, conta_id, "LICENCA_UNM2000"):
                resolver(db, conta_id, "LICENCA_UNM2000", nvr_id=nvr.id)
                continue
            dias = licenca["dias_restantes"]
            if dias > LIMIAR_LICENCA_DIAS:
                resolver(db, conta_id, "LICENCA_UNM2000", nvr_id=nvr.id)
                continue

            sufixo = _sufixo_origem(nvr)
            if dias < 0:
                titulo = f"Licença da UNM2000 '{nvr.name}'{sufixo} vencida"
                mensagem = f"A licença da UNM2000 '{nvr.name}'{sufixo} venceu há {-dias} dia(s) (validade {licenca['fim']})."
            else:
                titulo = f"Licença da UNM2000 '{nvr.name}'{sufixo} vence em {dias} dia(s)"
                mensagem = f"A licença da UNM2000 '{nvr.name}'{sufixo} vence em {dias} dia(s) ({licenca['fim']})."
            notif = abrir_ou_atualizar(db, conta_id, "LICENCA_UNM2000", titulo, mensagem, nvr_id=nvr.id)

            if notif.ultimo_email_em != hoje:
                conta = nvr.machine.conta
                if conta and _enviar_email_licenca(db, conta, nvr, dias):
                    notif.ultimo_email_em = hoje
                    enviados += 1
        except Exception:
            logger.exception("Falha ao verificar a licença da UNM2000 '%s' (nvr %s)", getattr(nvr, "name", ""), getattr(nvr, "id", None))
    return enviados


def verificar_backups_falhos(db: Session) -> None:
    """Abre/resolve a notificação de backup com falha pelo último status conhecido da Máquina."""
    maquinas = db.query(Machine).filter(Machine.active == True).all()
    ativo = _preferencias(db, "BACKUP_FALHOU")
    for m in maquinas:
        try:
            if not ativo(m.conta_id):
                resolver(db, m.conta_id, "BACKUP_FALHOU", machine_id=m.id)
                continue
            if m.last_backup_status == "ERROR":
                abrir_ou_atualizar(
                    db, m.conta_id, "BACKUP_FALHOU",
                    f"Backup com falha em '{m.name}'",
                    f"O último backup de '{m.name}' terminou com erro.",
                    machine_id=m.id,
                )
            else:
                resolver(db, m.conta_id, "BACKUP_FALHOU", machine_id=m.id)
        except Exception:
            logger.exception("Falha ao verificar o backup da máquina '%s' (%s)", getattr(m, "name", ""), getattr(m, "id", None))


def verificar_agentes_offline(db: Session, agora: Optional[datetime] = None) -> None:
    """Abre/resolve a notificação de agente offline (sem contato há mais de LIMIAR_AGENTE_OFFLINE_MIN minutos).
    Máquina que nunca chegou a conectar (`last_seen` nulo) não entra: ainda não é uma queda, é uma instalação pendente."""
    agora = agora or datetime.utcnow()
    limite = agora - timedelta(minutes=LIMIAR_AGENTE_OFFLINE_MIN)
    maquinas = db.query(Machine).filter(Machine.active == True, Machine.last_seen.isnot(None)).all()
    ativo = _preferencias(db, "AGENTE_OFFLINE")
    for m in maquinas:
        try:
            if not ativo(m.conta_id):
                resolver(db, m.conta_id, "AGENTE_OFFLINE", machine_id=m.id)
                continue
            if para_utc_naive(m.last_seen) < limite:  # REGRA-001: last_seen pode voltar do banco com fuso
                abrir_ou_atualizar(
                    db, m.conta_id, "AGENTE_OFFLINE",
                    f"Agente offline em '{m.name}'",
                    f"'{m.name}' está sem contato desde "
                    f"{(para_utc_naive(m.last_seen) - timedelta(hours=3)).strftime('%d/%m/%Y %H:%M')} (horário de Brasília).",
                    machine_id=m.id,
                )
            else:
                resolver(db, m.conta_id, "AGENTE_OFFLINE", machine_id=m.id)
        except Exception:
            logger.exception("Falha ao verificar o contato da máquina '%s' (%s)", getattr(m, "name", ""), getattr(m, "id", None))


def verificar_cameras_offline(db: Session, agora: Optional[datetime] = None) -> int:
    """Abre/atualiza/resolve a notificação de câmera offline (CAMERA_OFFLINE) para cada câmera marcada com
    `NVRCamera.notificar_offline=True` que estiver offline há mais que LIMIAR_CAMERA_OFFLINE_MIN minutos,
    segundo o `last_recording_status` do equipamento. Vale para NVR, DIGIFORT e DEFENSE — o pareamento de
    cada câmera com o relatório do agente usa a mesma regra de cada tipo (`services.galeria_vms.status_por_camera`:
    nome/pasta para DIGIFORT/DEFENSE, canal físico para NVR). Retorna quantos e-mails foram enviados nesta chamada."""
    agora = agora or datetime.utcnow()
    limite_s = LIMIAR_CAMERA_OFFLINE_MIN * 60
    enviados = 0
    # Sem as fotos das câmeras (base64 grande): aqui só importam nome, canal, pasta e a marcação de notificar
    nvrs = db.query(NVR).join(Machine, NVR.machine_id == Machine.id).filter(
        NVR.tipo.in_(("NVR", "DIGIFORT", "DEFENSE")), NVR.active == True, Machine.active == True
    ).options(*opcoes_cameras_sem_fotos(), selectinload(NVR.machine)).all()
    for nvr in nvrs:
        try:
            cameras = list(nvr.cameras_status)
            if not any(c.notificar_offline for c in cameras):
                continue
            conta_id = nvr.machine.conta_id
            status_por_camera_id = status_por_camera(cameras, nvr.tipo, nvr.last_recording_status or [])
            for camera in cameras:
                if not camera.notificar_offline:
                    resolver(db, conta_id, "CAMERA_OFFLINE", nvr_id=nvr.id, camera_id=camera.id)
                    continue
                st = status_por_camera_id.get(camera.id)
                segundos, aprox = segundos_offline(st, agora) if st else (None, False)
                if segundos is None or segundos < limite_s:
                    resolver(db, conta_id, "CAMERA_OFFLINE", nvr_id=nvr.id, camera_id=camera.id)
                    continue
                sufixo = _sufixo_origem(nvr)
                tempo_texto = formatar_offline_ha(segundos, aprox)
                titulo = f"Câmera '{camera.nome}' offline em '{nvr.name}'{sufixo}"
                mensagem = f"A câmera '{camera.nome}' do equipamento '{nvr.name}'{sufixo} está offline {tempo_texto}."
                notif = abrir_ou_atualizar(db, conta_id, "CAMERA_OFFLINE", titulo, mensagem, nvr_id=nvr.id, camera_id=camera.id)
                if notif.ultimo_email_em != agora.date():
                    conta = nvr.machine.conta
                    if conta and _enviar_email_camera_offline(db, conta, nvr, camera.nome, tempo_texto):
                        notif.ultimo_email_em = agora.date()
                        enviados += 1
        except Exception:
            logger.exception("Falha ao verificar câmeras offline de '%s' (%s)", getattr(nvr, "name", ""), getattr(nvr, "id", None))
    return enviados


def _id_texto(valor, reserva) -> str:
    texto = str(valor).strip() if valor is not None else ""
    return texto or str(reserva or "").strip()


def id_central(central: dict) -> str:
    """Chave da central de alarme em `NVR.alarmes_notificar`: o id do painel (texto) ou, sem id, o nome."""
    return _id_texto(central.get("id"), central.get("nome"))


def situacoes_alarme(nvr: NVR) -> Optional[dict]:
    """{referencia: (titulo, mensagem)} do que está errado agora nas centrais marcadas (`NVR.alarmes_notificar`)
    de um DEFENSE, pelo último `last_alarm_status`. None quando a consulta falhou: aí só a referência "FALHA" vale,
    e o estado das centrais fica como estava (não dá para saber se o disparo já passou)."""
    marcadas = {str(c) for c in (nvr.alarmes_notificar or [])}
    status = nvr.last_alarm_status or {}
    if not marcadas:
        return {}
    if status.get("erro"):
        return None
    saida = {}
    sufixo = _sufixo_origem(nvr)
    for central in status.get("alarmes") or []:
        if not isinstance(central, dict):
            continue
        cid = id_central(central)
        if cid not in marcadas:
            continue
        nome_c = central.get("nome") or "Central sem nome"
        if central.get("status") != 1:
            saida[f"{cid}:DESCONECTADA"] = (
                f"Central de alarme '{nome_c}' desconectada{sufixo}",
                f"A central de alarme '{nome_c}' do equipamento '{nvr.name}'{sufixo} está desconectada.",
            )
        for particao in central.get("particoes") or []:
            if not isinstance(particao, dict):
                continue
            pid = _id_texto(particao.get("id"), particao.get("nome"))
            nome_p = particao.get("nome") or "Partição"
            if particao.get("disparada"):
                saida[f"{cid}:{pid}:DISPARO"] = (
                    f"Alarme disparado: '{nome_c}' / '{nome_p}'{sufixo}",
                    f"A partição '{nome_p}' da central '{nome_c}' ({nvr.name}){sufixo} está em disparo.",
                )
            if not particao.get("armada"):
                saida[f"{cid}:{pid}:DESARMADA"] = (
                    f"Partição desarmada: '{nome_c}' / '{nome_p}'{sufixo}",
                    f"A partição '{nome_p}' da central '{nome_c}' ({nvr.name}){sufixo} está desarmada.",
                )
    return saida


def verificar_alarmes_equipamento(db: Session, nvr: NVR, agora: Optional[datetime] = None) -> int:
    """Abre/atualiza/resolve as notificações ALARME de um DEFENSE (uma por situação, separadas por `referencia`)
    e manda o e-mail diário de cada alerta aberto. Chamada ao receber o relatório do agente (o disparo aparece na
    hora) e no ciclo periódico (pega mudanças de opt-in). Relatório velho demais não muda nada: a queda do agente
    já tem a própria notificação. Retorna quantos e-mails foram enviados."""
    agora = agora or datetime.utcnow()
    conta_id = nvr.machine.conta_id
    abertas = db.query(Notificacao).filter(
        Notificacao.conta_id == conta_id, Notificacao.tipo == "ALARME", Notificacao.nvr_id == nvr.id,
        Notificacao.resolvido_em.is_(None),
    ).all()

    status = nvr.last_alarm_status or {}
    coletado = _data_status(status.get("atualizado_em"))  # tolerante: valor fora do formato = sem dados
    if nvr.alarmes_notificar and (coletado is None or agora - coletado > timedelta(minutes=LIMIAR_ALARME_SEM_DADOS_MIN)):
        return 0

    situacoes = situacoes_alarme(nvr)
    falhou = situacoes is None
    if falhou:
        sufixo = _sufixo_origem(nvr)
        situacoes = {"FALHA": (
            f"Falha ao consultar alarmes em '{nvr.name}'{sufixo}",
            f"O agente não conseguiu consultar o painel de alarmes de '{nvr.name}'{sufixo}: {status.get('erro')}",
        )}

    for notif in abertas:
        manter = notif.referencia in situacoes or (falhou and notif.referencia != "FALHA")
        if not manter:
            notif.resolvido_em = agora

    enviados = 0
    for referencia, (titulo, mensagem) in situacoes.items():
        titulo = titulo[:255]
        notif = abrir_ou_atualizar(db, conta_id, "ALARME", titulo, mensagem, nvr_id=nvr.id, referencia=referencia[:120])
        if notif.ultimo_email_em != agora.date():
            conta = nvr.machine.conta
            if conta and _enviar_email_alarme(db, conta, titulo, mensagem, "ALARME", nvr.machine_id):
                notif.ultimo_email_em = agora.date()
                enviados += 1
    return enviados


def verificar_alarmes(db: Session, agora: Optional[datetime] = None) -> int:
    """Roda `verificar_alarmes_equipamento` em todos os DEFENSE ativos. Retorna quantos e-mails saíram."""
    enviados = 0
    nvrs = db.query(NVR).join(Machine, NVR.machine_id == Machine.id).filter(
        NVR.tipo == "DEFENSE", NVR.active == True, Machine.active == True
    ).all()
    for nvr in nvrs:
        try:
            enviados += verificar_alarmes_equipamento(db, nvr, agora)
        except Exception:
            logger.exception("Falha ao verificar alarmes de '%s' (%s)", getattr(nvr, "name", ""), getattr(nvr, "id", None))
    return enviados


def verificar_personalizadas(db: Session, agora: Optional[datetime] = None, hoje: Optional[date] = None) -> int:
    """Verifica as definições personalizadas ativas de todas as contas. `mostrar_popup`/`enviar_email` não mudam
    o que é gravado aqui: a notificação sempre fica registrada e visível na aba Notificações; quem decide o que
    aparece no pop-up de login é o router (só os com `mostrar_popup=True`), e o e-mail só sai se `enviar_email=True`.
    - Modo DATA: comporta-se como a licença (1 notificação aberta, atualizada a cada ciclo) enquanto faltar
      <= dias_antes para data_alvo; depois que a data passa continua aberta avisando "venceu há N dias" até o
      usuário desativar ou apagar a definição (não se resolve sozinha). E-mail: 1 por dia corrido, se `enviar_email`.
    - Modo RECORRENTE: dispara a cada `intervalo_dias` (desde o último disparo, ou desde a criação se nunca
      disparou). Cada disparo fecha o alerta anterior (se houver) e cria um novo — fica um histórico. E-mail no
      momento do disparo, se `enviar_email` (sem dedup: o próprio intervalo evita repetição).
    Retorna quantos e-mails foram enviados nesta chamada."""
    agora = agora or datetime.utcnow()
    hoje = hoje or date.today()
    enviados = 0
    definicoes = db.query(NotificacaoPersonalizada).filter(NotificacaoPersonalizada.ativo == True).all()
    for defi in definicoes:
        try:
            conta_id = defi.conta_id
            if defi.modo == "DATA":
                if not defi.data_alvo:
                    continue
                dias = (defi.data_alvo - hoje).days
                limiar = defi.dias_antes if defi.dias_antes is not None else 0
                if dias > limiar:
                    resolver(db, conta_id, "PERSONALIZADA", definicao_id=defi.id)
                    continue
                if dias < 0:
                    titulo = f"{defi.titulo} (venceu há {-dias} dia(s))"
                else:
                    titulo = f"{defi.titulo} (faltam {dias} dia(s))"
                notif = abrir_ou_atualizar(db, conta_id, "PERSONALIZADA", titulo, defi.mensagem, definicao_id=defi.id)
                if defi.enviar_email and notif.ultimo_email_em != hoje:
                    conta = db.get(Conta, conta_id)
                    if conta and _enviar_email_personalizada(db, conta, defi, titulo, defi.mensagem):
                        notif.ultimo_email_em = hoje
                        enviados += 1
            elif defi.modo == "RECORRENTE":
                if not defi.intervalo_dias or defi.intervalo_dias < 1:
                    continue
                base = defi.ultimo_disparo_em or defi.criado_em
                if agora < base + timedelta(days=defi.intervalo_dias):
                    continue
                resolver(db, conta_id, "PERSONALIZADA", definicao_id=defi.id)  # fecha o disparo anterior (histórico)
                defi.ultimo_disparo_em = agora
                notif = Notificacao(
                    conta_id=conta_id, tipo="PERSONALIZADA", titulo=defi.titulo, mensagem=defi.mensagem,
                    definicao_id=defi.id,
                )
                db.add(notif)
                if defi.enviar_email:
                    conta = db.get(Conta, conta_id)
                    if conta and _enviar_email_personalizada(db, conta, defi, defi.titulo, defi.mensagem):
                        enviados += 1
        except Exception:
            logger.exception("Falha ao verificar a notificação personalizada '%s' (%s)", getattr(defi, "titulo", ""), getattr(defi, "id", None))
    return enviados


def _enviar_email_antena(db: Session, conta: Conta, titulo: str, mensagem: str, machine_id=None) -> bool:
    return _enviar_email(db, conta, titulo, mensagem, f"<p>{html.escape(mensagem)}</p>", f"Antena '{titulo}'",
                         "ANTENA_OFFLINE", machine_id)


def situacoes_antena(nvr: NVR, agora: datetime) -> Optional[dict]:
    """{referencia: (titulo, mensagem)} das antenas cadastradas que estão fora do ar há mais de LIMIAR_ANTENA_OFFLINE_MIN
    minutos (só as marcadas para notificar), pelo último `antena_status`. None quando o agente não conseguiu ler o MikroTik:
    aí só a referência "FALHA" vale e as antenas ficam como estavam (não dá para saber se voltaram)."""
    status = nvr.antena_status or {}
    if status.get("erro"):
        return None
    saida = {}
    sufixo = _sufixo_origem(nvr)
    for a in status.get("antenas") or []:
        if not isinstance(a, dict) or a.get("status") == "ONLINE" or a.get("notificar") is False:
            continue
        desde = _data_status(a.get("offline_desde"))
        if desde is None or agora - desde < timedelta(minutes=LIMIAR_ANTENA_OFFLINE_MIN):
            continue
        nome = a.get("nome") or a.get("mac") or "Antena"
        onde = f" (MAC {a.get('mac')}" + (f", IP {a['ip']}" if a.get("ip") else "") + ")"
        tempo = formatar_offline_ha(int((agora - desde).total_seconds()))
        saida[str(a.get("mac") or nome)[:120]] = (
            f"Antena '{nome}' offline em '{nvr.name}'{sufixo}",
            f"A antena '{nome}'{onde} do equipamento '{nvr.name}'{sufixo} está offline {tempo}.",
        )
    return saida


def verificar_antenas_equipamento(db: Session, nvr: NVR, agora: Optional[datetime] = None) -> int:
    """Abre/atualiza/resolve as notificações ANTENA_OFFLINE de um equipamento ANTENA (uma por antena, separadas por
    `referencia` = MAC; "FALHA" quando o MikroTik não respondeu ao agente) e manda o e-mail diário de cada alerta aberto.
    Quando um alerta que já tinha e-mail fecha porque a antena voltou, manda também o e-mail de "voltou". Relatório
    velho demais não muda nada: a queda do agente já tem a própria notificação. Retorna quantos e-mails saíram."""
    agora = agora or datetime.utcnow()
    conta_id = nvr.machine.conta_id
    abertas = db.query(Notificacao).filter(
        Notificacao.conta_id == conta_id, Notificacao.tipo == "ANTENA_OFFLINE", Notificacao.nvr_id == nvr.id,
        Notificacao.resolvido_em.is_(None),
    ).all()

    status = nvr.antena_status or {}
    coletado = _data_status(status.get("atualizado_em"))
    if coletado is None or agora - coletado > timedelta(minutes=LIMIAR_ANTENA_SEM_DADOS_MIN):
        return 0

    situacoes = situacoes_antena(nvr, agora)
    falhou = situacoes is None
    sufixo = _sufixo_origem(nvr)
    if falhou:
        situacoes = {"FALHA": (
            f"Falha ao ler o MikroTik de '{nvr.name}'{sufixo}",
            f"O agente não conseguiu ler o MikroTik do equipamento '{nvr.name}'{sufixo}: {status.get('erro')}",
        )}

    enviados = 0
    conta = nvr.machine.conta
    for notif in abertas:
        manter = notif.referencia in situacoes or (falhou and notif.referencia != "FALHA")
        if manter:
            continue
        notif.resolvido_em = agora
        if notif.ultimo_email_em is not None and conta:
            antena = next((a for a in status.get("antenas") or [] if isinstance(a, dict) and a.get("mac") == notif.referencia), None)
            if notif.referencia == "FALHA":
                titulo, msg = f"MikroTik de '{nvr.name}'{sufixo} voltou a responder", f"O agente voltou a ler o MikroTik do equipamento '{nvr.name}'{sufixo}."
            elif antena and antena.get("status") == "ONLINE":
                nome = antena.get("nome") or notif.referencia
                titulo, msg = f"Antena '{nome}' voltou em '{nvr.name}'{sufixo}", f"A antena '{nome}' do equipamento '{nvr.name}'{sufixo} voltou a responder."
            else:
                continue  # removida do cadastro ou desligada da notificação: fecha sem avisar "voltou"
            if _enviar_email_antena(db, conta, titulo, msg, nvr.machine_id):
                enviados += 1

    for referencia, (titulo, mensagem) in situacoes.items():
        titulo = titulo[:255]
        notif = abrir_ou_atualizar(db, conta_id, "ANTENA_OFFLINE", titulo, mensagem, nvr_id=nvr.id, referencia=referencia[:120])
        if notif.ultimo_email_em != agora.date():
            if conta and _enviar_email_antena(db, conta, titulo, mensagem, nvr.machine_id):
                notif.ultimo_email_em = agora.date()
                enviados += 1
    return enviados


def verificar_antenas(db: Session, agora: Optional[datetime] = None) -> int:
    """Roda `verificar_antenas_equipamento` em todos os equipamentos ANTENA ativos. Retorna quantos e-mails saíram."""
    enviados = 0
    nvrs = db.query(NVR).join(Machine, NVR.machine_id == Machine.id).filter(
        NVR.tipo == "ANTENA", NVR.active == True, Machine.active == True
    ).all()
    for nvr in nvrs:
        try:
            enviados += verificar_antenas_equipamento(db, nvr, agora)
        except Exception:
            logger.exception("Falha ao verificar as antenas de '%s' (%s)", getattr(nvr, "name", ""), getattr(nvr, "id", None))
    return enviados


# ─── PABX Issabel: troncos, ramais, serviço, disco e relógio ──────────────────────────────

def _enviar_email_pabx(db: Session, conta: Conta, assunto: str, linhas: list, tipo: str, machine_id=None) -> bool:
    corpo = "".join(f"<p>{html.escape(linha)}</p>" for linha in linhas)
    return _enviar_email(db, conta, assunto[:200], "\n".join(linhas), corpo, f"PABX '{assunto}'", tipo, machine_id)


def _fora_ha(item: dict, agora: datetime, limiar_min: int, campo: str = "offline_desde") -> Optional[str]:
    """Texto "há X" se o item está fora há pelo menos `limiar_min`; None caso contrário."""
    desde = _data_status(item.get(campo))
    if desde is None or agora - desde < timedelta(minutes=limiar_min):
        return None
    return formatar_offline_ha(int((agora - desde).total_seconds()))


def situacoes_pabx(nvr: NVR, agora: datetime) -> tuple:
    """({referencia: (tipo, titulo, mensagem)}, avaliavel). `avaliavel(referencia)` diz se a leitura atual permite
    fechar um alerta: sem ler o PABX (ou com o Asterisk parado) não dá para saber se um ramal voltou."""
    status = nvr.pabx_status or {}
    saida: dict = {}
    sufixo = _sufixo_origem(nvr)
    onde = f"do PABX '{nvr.name}'{sufixo}"

    def alerta(referencia: str, titulo: str, mensagem: str, tipo: str = "PABX") -> None:
        saida[referencia[:120]] = (tipo, titulo[:255], mensagem)

    if status.get("erro"):
        ha = _fora_ha(status, agora, LIMIAR_PABX_FALHA_MIN, "erro_desde")
        if ha:
            alerta("FALHA", f"PABX '{nvr.name}'{sufixo} sem leitura",
                   f"O agente não consegue ler o estado {onde} {ha}: {status.get('erro')}")
        return saida, lambda referencia: False

    asterisk = status.get("asterisk") or {}
    parado = asterisk.get("ativo") is False
    ignorados = servico_pabx.sem_aviso(nvr.config_extra)
    como_tronco = servico_pabx.ramais_que_sao_tronco(status)
    if parado:
        ha = _fora_ha(asterisk, agora, LIMIAR_PABX_MIN, "parado_desde")
        if ha:
            alerta("ASTERISK", f"Telefonia parada no PABX '{nvr.name}'{sufixo}",
                   f"O serviço Asterisk {onde} está parado {ha}.")
    else:
        for t in servico_pabx.dicionarios(status.get("troncos"), servico_pabx.MAX_TRONCOS):
            if t.get("status") != "OFFLINE" or t.get("desativado") or f"tronco:{t.get('peer')}" in ignorados:
                continue
            ha = _fora_ha(t, agora, LIMIAR_PABX_MIN)
            if ha:
                nome = t.get("nome") or t.get("peer")
                alerta(f"TRONCO:{t.get('peer')}", f"Tronco '{nome}' fora no PABX '{nvr.name}'{sufixo}",
                       f"O tronco '{nome}' {onde} está sem comunicação {ha}.")
        for r in servico_pabx.dicionarios(status.get("registros"), servico_pabx.MAX_REGISTROS):
            if r.get("ok") is True:
                continue
            ha = _fora_ha(r, agora, LIMIAR_PABX_MIN)
            if ha:
                alerta(f"REGISTRO:{r.get('servidor')}", f"Registro no provedor falhando no PABX '{nvr.name}'{sufixo}",
                       f"O registro em {r.get('servidor')} {onde} está com a situação '{r.get('estado')}' {ha}.")
        for r in servico_pabx.dicionarios(status.get("ramais"), servico_pabx.MAX_RAMAIS):
            numero = str(r.get("numero"))
            if r.get("status") != "OFFLINE" or f"ramal:{numero}" in ignorados or numero in como_tronco:
                continue
            if not r.get("ultimo_online"):
                continue  # nunca visto online desde o início do monitoramento (ex.: ramal sem aparelho): não avisa
            ha = _fora_ha(r, agora, LIMIAR_PABX_RAMAL_MIN)
            if ha:
                nome = r.get("nome") or numero
                rotulo = numero if nome == numero else f"{numero} ({nome})"
                alerta(numero, f"Ramal {rotulo} offline no PABX '{nvr.name}'{sufixo}",
                       f"O ramal {rotulo} {onde} está offline {ha}.", "PABX_RAMAL")

    saude = status.get("saude") or {}
    if servico_pabx.disco_cheio(saude):
        alerta("DISCO", f"Disco quase cheio no PABX '{nvr.name}'{sufixo}",
               f"O disco {onde} está com {saude['disco_pct']:.0f}% de uso.")
    if servico_pabx.relogio_errado(saude):
        alerta("RELOGIO", f"Relógio errado no PABX '{nvr.name}'{sufixo}",
               f"O relógio {onde} está {servico_pabx.texto_diferenca(saude['relogio_diferenca_s'])} em relação ao "
               "horário de Brasília. Relatórios de ligação e regras de horário saem errados.")

    def avaliavel(referencia: str) -> bool:
        if referencia in ("FALHA", "ASTERISK"):
            return True
        if referencia == "DISCO":
            return servico_pabx.numero(saude.get("disco_pct")) is not None
        if referencia == "RELOGIO":
            return servico_pabx.numero(saude.get("relogio_diferenca_s")) is not None
        return not parado

    return saida, avaliavel


def _voltou_pabx(nvr: NVR, referencia: str, tipo: str) -> Optional[str]:
    """Frase de "normalizou" para o alerta fechado; None quando ele fechou por sair do cadastro ou ser desmarcado."""
    status = nvr.pabx_status or {}
    onde = f"do PABX '{nvr.name}'{_sufixo_origem(nvr)}"
    if tipo == "PABX_RAMAL":
        r = next((x for x in status.get("ramais") or [] if str(x.get("numero")) == referencia), None)
        return f"O ramal {referencia} {onde} voltou." if r and r.get("status") != "OFFLINE" else None
    if referencia.startswith("TRONCO:"):
        peer = referencia[7:]
        t = next((x for x in status.get("troncos") or [] if x.get("peer") == peer), None)
        if t and t.get("status") != "OFFLINE":
            return f"O tronco '{t.get('nome') or peer}' {onde} voltou."
        return None
    if referencia.startswith("REGISTRO:"):
        return f"O registro em {referencia[9:]} {onde} voltou."
    textos = {"FALHA": f"A leitura {onde} voltou.", "ASTERISK": f"O serviço Asterisk {onde} voltou.",
              "DISCO": f"O disco {onde} voltou a ter espaço.", "RELOGIO": f"O relógio {onde} voltou ao normal."}
    return textos.get(referencia)


def verificar_pabx_equipamento(db: Session, nvr: NVR, agora: Optional[datetime] = None) -> int:
    """Abre/atualiza/resolve as notificações de um PABX (tipo PABX: serviço, troncos, registros, disco, relógio e
    falha de leitura; PABX_RAMAL: um alerta por ramal, com um e-mail só juntando os ramais) e manda o e-mail diário de
    cada alerta aberto. Leitura velha não muda nada: a queda do agente já tem a própria notificação. Retorna quantos
    e-mails saíram."""
    agora = agora or datetime.utcnow()
    conta_id = nvr.machine.conta_id
    abertas = db.query(Notificacao).filter(
        Notificacao.conta_id == conta_id, Notificacao.tipo.in_(("PABX", "PABX_RAMAL")), Notificacao.nvr_id == nvr.id,
        Notificacao.resolvido_em.is_(None),
    ).all()
    ativos = {t: tipo_ativo(db, conta_id, t) for t in ("PABX", "PABX_RAMAL")}
    monitorando = servico_pabx.monitorado(nvr.config_extra)
    for notif in abertas:
        if not monitorando or not ativos[notif.tipo]:  # desligado no equipamento ou para a conta
            notif.resolvido_em = agora
    abertas = [n for n in abertas if n.resolvido_em is None]
    if not monitorando:
        return 0

    coletado = _data_status((nvr.pabx_status or {}).get("atualizado_em"))
    if coletado is None or agora - coletado > timedelta(minutes=LIMIAR_PABX_SEM_DADOS_MIN):
        return 0

    situacoes, avaliavel = situacoes_pabx(nvr, agora)
    conta, machine_id, nome_pabx = nvr.machine.conta, nvr.machine_id, nvr.name
    sufixo = _sufixo_origem(nvr)
    ignorados = servico_pabx.sem_aviso(nvr.config_extra)
    voltaram: dict = {"PABX": [], "PABX_RAMAL": []}
    for notif in abertas:
        if notif.referencia in situacoes:
            continue
        desmarcado = (f"ramal:{notif.referencia}" in ignorados if notif.tipo == "PABX_RAMAL"
                      else notif.referencia.startswith("TRONCO:") and f"tronco:{notif.referencia[7:]}" in ignorados)
        if not desmarcado and not avaliavel(notif.referencia):
            continue
        notif.resolvido_em = agora
        frase = None if desmarcado else _voltou_pabx(nvr, notif.referencia, notif.tipo)
        if frase and notif.ultimo_email_em is not None:
            voltaram[notif.tipo].append(frase)

    avisar: dict = {"PABX": [], "PABX_RAMAL": []}
    for referencia, (tipo, titulo, mensagem) in situacoes.items():
        if not ativos[tipo]:
            continue
        notif = abrir_ou_atualizar(db, conta_id, tipo, titulo, mensagem, nvr_id=nvr.id, referencia=referencia)
        if notif.ultimo_email_em != agora.date():
            avisar[tipo].append((notif, titulo, mensagem))
    if not conta:
        return 0

    enviados = 0
    # Um e-mail por problema do PABX; os ramais vão juntos num só, para uma queda geral não virar dezenas de e-mails
    lotes = [[item] for item in avisar["PABX"]]
    if avisar["PABX_RAMAL"]:
        lotes.append(avisar["PABX_RAMAL"])
    for lote in lotes:
        tipo = "PABX_RAMAL" if lote is avisar["PABX_RAMAL"] else "PABX"
        assunto = lote[0][1] if len(lote) == 1 else f"{len(lote)} ramais offline no PABX '{nome_pabx}'{sufixo}"
        if _enviar_email_pabx(db, conta, assunto, [m for _, _, m in lote], tipo, machine_id):
            enviados += 1
            for notif, _, _ in lote:
                notif.ultimo_email_em = agora.date()
    for tipo, frases in voltaram.items():
        if not frases:
            continue
        grupos = [frases] if tipo == "PABX_RAMAL" else [[f] for f in frases]
        for grupo in grupos:
            assunto = grupo[0] if len(grupo) == 1 else f"{len(grupo)} ramais voltaram no PABX '{nome_pabx}'{sufixo}"
            if _enviar_email_pabx(db, conta, assunto, grupo, tipo, machine_id):
                enviados += 1
    return enviados


def verificar_pabx(db: Session, agora: Optional[datetime] = None) -> int:
    """Roda `verificar_pabx_equipamento` em todos os PABX ativos. Retorna quantos e-mails saíram."""
    enviados = 0
    nvrs = db.query(NVR).join(Machine, NVR.machine_id == Machine.id).filter(
        NVR.tipo == "PABX", NVR.active == True, Machine.active == True  # noqa: E712
    ).all()
    for nvr in nvrs:
        try:
            enviados += verificar_pabx_equipamento(db, nvr, agora)
        except Exception:
            logger.exception("Falha ao verificar o PABX '%s' (%s)", getattr(nvr, "name", ""), getattr(nvr, "id", None))
    return enviados


# ─── OLT: ONUs offline e sinal óptico crítico (opt-in por equipamento OLT, NVR.olt_notificar) ───────────────

ESTADOS_ONU_OFFLINE = {"SEM_ENERGIA": "sem energia", "FALHA": "fibra desconectada", "OFFLINE": "offline"}
MAX_ONUS_NA_MENSAGEM = 15
# (categoria em NVR.olt_alertas, tipo da notificação, chave em NVR.olt_notificar)
CATEGORIAS_OLT = (("onu", "ONU_OFFLINE", "onu_offline"), ("sinal", "SINAL_OPTICO", "sinal_critico"))


def _chave_onu(onu: dict) -> str:
    if onu.get("indice"):
        return str(onu["indice"])
    return "/".join(str(onu.get(c)) for c in ("slot", "pon", "onu"))


def _rotulo_onu(onu: dict) -> str:
    posicao = "/".join(str(onu.get(c)) for c in ("slot", "pon", "onu") if onu.get(c) is not None)
    nome = onu.get("nome") or onu.get("serial") or (f"ONU {posicao}" if posicao else "ONU")
    return f"{nome} ({posicao})" if posicao and nome != f"ONU {posicao}" else nome


def _dbm_onu(onu: dict):
    for campo in ("sinal_olt_dbm", "sinal_onu_dbm"):
        if isinstance(onu.get(campo), (int, float)):
            return onu[campo]
    return None


def _onu_no_problema(categoria: str, onu: dict) -> bool:
    if categoria == "onu":
        return onu.get("estado") in ESTADOS_ONU_OFFLINE
    return onu.get("estado") == "ONLINE" and onu.get("qualidade") == "RUIM"


def _texto_alerta_olt(categoria: str, nvr: NVR, nome_olt: str, onus: list) -> tuple:
    """(titulo, mensagem) do alerta de uma OLT com as ONUs que estão no problema há mais do limiar."""
    sufixo = _sufixo_origem(nvr)
    onde = nome_olt if nome_olt == nvr.name else f"{nome_olt} ({nvr.name})"
    lista = []
    for o in onus[:MAX_ONUS_NA_MENSAGEM]:
        if categoria == "onu":
            lista.append(f"{_rotulo_onu(o)}: {ESTADOS_ONU_OFFLINE[o['estado']]}")
        else:
            dbm = _dbm_onu(o)
            lista.append(f"{_rotulo_onu(o)}: {dbm:.1f} dBm".replace(".", ",") if dbm is not None else _rotulo_onu(o))
    resto = f" (+{len(onus) - MAX_ONUS_NA_MENSAGEM} outras)" if len(onus) > MAX_ONUS_NA_MENSAGEM else ""
    if categoria == "onu":
        contagem = {}
        for o in onus:
            contagem[o["estado"]] = contagem.get(o["estado"], 0) + 1
        partes = ", ".join(f"{n} {ESTADOS_ONU_OFFLINE[e]}" for e, n in contagem.items())
        titulo = f"{len(onus)} ONU(s) offline na OLT '{onde}'{sufixo}"
        mensagem = f"{len(onus)} ONU(s) offline na OLT '{onde}'{sufixo} há mais de {LIMIAR_OLT_MIN} min ({partes}): {'; '.join(lista)}{resto}."
    else:
        titulo = f"{len(onus)} ONU(s) com sinal óptico crítico na OLT '{onde}'{sufixo}"
        mensagem = (f"{len(onus)} ONU(s) com sinal óptico crítico (-27 dBm ou pior) na OLT '{onde}'{sufixo} há mais de {LIMIAR_OLT_MIN} min: "
                    f"{'; '.join(lista)}{resto}.")
    return titulo[:255], mensagem


def verificar_olt_equipamento(db: Session, nvr: NVR, agora: Optional[datetime] = None) -> int:
    """Abre/atualiza/resolve as notificações ONU_OFFLINE e SINAL_OPTICO de um equipamento OLT: uma por OLT do
    equipamento (`referencia` = nome da OLT), com as ONUs que estão no problema há mais de LIMIAR_OLT_MIN minutos.
    Quando a ONU entra no problema, o momento fica em `NVR.olt_alertas`; o e-mail sai quando o alerta abre e quando
    entram ONUs que ainda não foram avisadas (não repete diariamente). OLT que não respondeu nesta leitura mantém o
    alerta como estava. Relatório velho demais não muda nada. Retorna quantos e-mails saíram."""
    agora = agora or datetime.utcnow()
    status = nvr.olt_status or {}
    coletado = _data_status(status.get("atualizado_em"))
    if coletado is None or agora - coletado > timedelta(minutes=LIMIAR_OLT_SEM_DADOS_MIN):
        return 0
    opcoes = nvr.olt_notificar or {}
    conta_id = nvr.machine.conta_id
    conta = nvr.machine.conta
    estado_antigo = nvr.olt_alertas or {}
    estado_novo = {"avisadas": {}}
    agora_txt = agora.strftime(FORMATO_STATUS)
    olts = [o for o in status.get("olts") or [] if isinstance(o, dict)]
    enviados = 0

    for categoria, tipo, opcao in CATEGORIAS_OLT:
        abertas = db.query(Notificacao).filter(
            Notificacao.conta_id == conta_id, Notificacao.tipo == tipo, Notificacao.nvr_id == nvr.id,
            Notificacao.resolvido_em.is_(None),
        ).all()
        if not opcoes.get(opcao):
            for notif in abertas:
                notif.resolvido_em = agora
            continue

        desde_antes = estado_antigo.get(categoria) or {}
        avisadas_antes = (estado_antigo.get("avisadas") or {}).get(categoria) or {}
        desde_agora, avisadas_agora, problemas, sem_resposta = {}, {}, {}, set()
        for olt in olts:
            nome_olt = str(olt.get("nome") or olt.get("ip") or nvr.name)
            prefixo = f"{nome_olt}|"
            if olt.get("erro"):
                sem_resposta.add(nome_olt)  # leitura falhou: mantém o que se sabia dessa OLT
                desde_agora.update({k: v for k, v in desde_antes.items() if k.startswith(prefixo)})
                if nome_olt in avisadas_antes:
                    avisadas_agora[nome_olt] = avisadas_antes[nome_olt]
                continue
            vencidas = []
            for onu in olt.get("onus") or []:
                if not isinstance(onu, dict) or not _onu_no_problema(categoria, onu):
                    continue
                chave = prefixo + _chave_onu(onu)
                desde_agora[chave] = desde_antes.get(chave) or agora_txt
                inicio = _data_status(desde_agora[chave])
                if inicio is not None and agora - inicio >= timedelta(minutes=LIMIAR_OLT_MIN):
                    vencidas.append((chave, onu))
            if vencidas:
                problemas[nome_olt] = vencidas

        for notif in abertas:
            if notif.referencia not in problemas and notif.referencia not in sem_resposta:
                notif.resolvido_em = agora

        for nome_olt, vencidas in problemas.items():
            titulo, mensagem = _texto_alerta_olt(categoria, nvr, nome_olt, [o for _, o in vencidas])
            notif = abrir_ou_atualizar(db, conta_id, tipo, titulo, mensagem, nvr_id=nvr.id, referencia=nome_olt[:120])
            chaves = sorted(k for k, _ in vencidas)
            ja_avisadas = set(avisadas_antes.get(nome_olt) or [])
            if set(chaves) - ja_avisadas:
                if conta and _enviar_email_alarme(db, conta, titulo, mensagem, tipo, nvr.machine_id):
                    notif.ultimo_email_em = agora.date()
                    enviados += 1
                    ja_avisadas = set(chaves)
            # só as que continuam no problema: uma ONU que voltou e caiu de novo é avisada de novo
            avisadas_agora[nome_olt] = sorted(ja_avisadas & set(chaves))

        estado_novo[categoria] = desde_agora
        estado_novo["avisadas"][categoria] = avisadas_agora

    nvr.olt_alertas = estado_novo  # objeto novo: o SQLAlchemy só detecta mudança em JSON por atribuição
    return enviados


def verificar_olts(db: Session, agora: Optional[datetime] = None) -> int:
    """Roda `verificar_olt_equipamento` nas OLTs ativas com algum aviso ligado. Retorna quantos e-mails saíram."""
    enviados = 0
    nvrs = db.query(NVR).join(Machine, NVR.machine_id == Machine.id).filter(
        NVR.tipo == "OLT", NVR.active == True, Machine.active == True
    ).all()
    for nvr in nvrs:
        if not (nvr.olt_notificar or nvr.olt_alertas):
            continue
        try:
            enviados += verificar_olt_equipamento(db, nvr, agora)
        except Exception:
            logger.exception("Falha ao verificar as ONUs de '%s' (%s)", getattr(nvr, "name", ""), getattr(nvr, "id", None))
    return enviados


# ─── Discos físicos do servidor (SMART, telemetria do agente >= 1.1.76) ─────────────────────────────

def situacoes_discos(machine: Machine) -> Optional[dict]:
    """{referencia: (titulo, mensagem)} dos discos físicos da máquina com problema (nivel warn/err, classificado pelo
    agente em `telemetry.discos_fisicos`). None quando não há leitura (agente antigo, Linux, ainda lendo): aí nada muda."""
    fisicos = (machine.telemetry or {}).get("discos_fisicos") if isinstance(machine.telemetry, dict) else None
    if not isinstance(fisicos, dict) or not isinstance(fisicos.get("discos"), list):
        return None
    lido_ha = fisicos.get("lido_ha_min")
    if isinstance(lido_ha, (int, float)) and lido_ha > LIMIAR_DISCO_SEM_DADOS_MIN:
        return None
    saida = {}
    for d in fisicos["discos"]:
        if not isinstance(d, dict) or d.get("nivel") not in ("warn", "err"):
            continue
        modelo = str(d.get("modelo") or "Disco").strip()
        serial = str(d.get("serial") or "").strip().rstrip(".")
        referencia = (serial or f"disco-{d.get('id')}")[:120]
        motivos = "; ".join(str(m) for m in (d.get("motivos") or [])) or "estado fora do normal"
        gravidade = "crítico" if d.get("nivel") == "err" else "em atenção"
        ident = f"'{modelo}'" + (f" (série {serial})" if serial else "")
        saida[referencia] = (
            f"Disco {gravidade} em '{machine.name}'",
            f"O disco {ident} do servidor '{machine.name}' está {gravidade}: {motivos}.",
        )
    return saida


def _enviar_email_disco(db: Session, conta: Conta, titulo: str, mensagem: str, machine_id=None) -> bool:
    return _enviar_email(db, conta, titulo, mensagem, f"<p>{html.escape(mensagem)}</p>", f"Disco '{titulo}'",
                         "DISCO_SERVIDOR", machine_id)


def verificar_discos_maquina(db: Session, m: Machine, agora: Optional[datetime] = None) -> int:
    """Abre/atualiza/resolve as notificações DISCO_SERVIDOR de uma máquina (uma por disco, `referencia` = nº de série,
    e uma para os erros graves de disco no log do Windows) e manda o e-mail ao abrir e depois uma vez por dia enquanto
    continuar. Máquina sem ping recente não muda nada (a queda do agente tem a própria notificação) e, sem leitura do
    SMART, os alertas de disco abertos ficam como estão. Retorna quantos e-mails saíram."""
    agora = agora or datetime.utcnow()
    abertas = db.query(Notificacao).filter(
        Notificacao.conta_id == m.conta_id, Notificacao.tipo == "DISCO_SERVIDOR", Notificacao.machine_id == m.id,
        Notificacao.resolvido_em.is_(None),
    ).all()
    if not tipo_ativo(db, m.conta_id, "DISCO_SERVIDOR"):
        for notif in abertas:
            notif.resolvido_em = agora
        return 0
    if m.last_seen is None or para_utc_naive(m.last_seen) < agora - timedelta(minutes=LIMIAR_DISCO_SEM_DADOS_MIN):
        return 0
    smart = situacoes_discos(m)
    situacoes = dict(smart or {})
    alerta_windows = eventos_sistema.alerta_de_disco(db, m, agora)
    if alerta_windows:
        situacoes[REFERENCIA_EVENTOS_WINDOWS] = alerta_windows
    for notif in abertas:
        # Os eventos do Windows estão no banco (sempre dá para avaliar); o SMART só quando veio leitura
        avaliavel = notif.referencia == REFERENCIA_EVENTOS_WINDOWS or smart is not None
        if avaliavel and notif.referencia not in situacoes:
            notif.resolvido_em = agora
    enviados = 0
    for referencia, (titulo, mensagem) in situacoes.items():
        notif = abrir_ou_atualizar(db, m.conta_id, "DISCO_SERVIDOR", titulo, mensagem, machine_id=m.id,
                                   referencia=referencia)
        if notif.ultimo_email_em != agora.date() and m.conta:
            if _enviar_email_disco(db, m.conta, titulo, mensagem, m.id):
                notif.ultimo_email_em = agora.date()
                enviados += 1
    return enviados


def verificar_discos_servidor(db: Session, agora: Optional[datetime] = None) -> int:
    """Roda `verificar_discos_maquina` em todas as máquinas ativas. Retorna quantos e-mails saíram."""
    enviados = 0
    for m in db.query(Machine).filter(Machine.active == True).all():  # noqa: E712
        try:
            enviados += verificar_discos_maquina(db, m, agora)
        except Exception:
            logger.exception("Falha ao verificar os discos da máquina '%s' (%s)", getattr(m, "name", ""), getattr(m, "id", None))
    return enviados


def _abertura_automatica_glpi(db: Session) -> int:
    from services.glpi_automatico import processar  # import tardio: o GLPI é opcional
    return processar(db)


def verificar_notificacoes(db: Session) -> dict:
    """Roda as verificações (cada uma isolada: uma falhar não impede as outras) e salva. Usada pela tarefa
    de fundo do main.py. Retorna um pequeno resumo para o log."""
    resumo = {"emails_licenca": 0, "emails_personalizadas": 0, "emails_camera_offline": 0, "emails_alarme": 0,
              "emails_antena": 0, "emails_olt": 0, "emails_disco": 0, "emails_pabx": 0, "resumos_enviados": 0, "chamados_glpi": 0}
    etapas = [
        (None, encerrar_sem_alvo, "alertas sem alvo"),
        ("emails_licenca", verificar_licencas_unm2000, "licenças da UNM2000"),
        (None, verificar_backups_falhos, "backups com falha"),
        (None, verificar_agentes_offline, "agentes offline"),
        ("emails_camera_offline", verificar_cameras_offline, "câmeras offline"),
        ("emails_alarme", verificar_alarmes, "alarmes"),
        ("emails_olt", verificar_olts, "ONUs das OLTs"),
        ("emails_antena", verificar_antenas, "antenas"),
        ("emails_pabx", verificar_pabx, "PABX"),
        ("emails_disco", verificar_discos_servidor, "discos dos servidores"),
        ("emails_personalizadas", verificar_personalizadas, "notificações personalizadas"),
        ("resumos_enviados", enviar_resumo_diario, "e-mail diário das notificações"),
        # Por último: abre/acompanha chamados no GLPI com os alertas que as etapas acima acabaram de gravar
        ("chamados_glpi", _abertura_automatica_glpi, "abertura automática de chamados no GLPI"),
    ]
    for chave, verificar, descricao in etapas:
        # Cada etapa grava o seu resultado. Se falhar, desfaz só a parte dela: sem o rollback a sessão ficava em
        # estado de erro (PendingRollbackError) e derrubava as etapas seguintes (pool esgotado em 24/11/2026).
        try:
            resultado = verificar(db)
            db.commit()
            if chave:
                resumo[chave] = resultado
        except Exception:
            logger.exception("Falha geral ao verificar %s", descricao)
            db.rollback()
    return resumo
