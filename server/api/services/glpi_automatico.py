"""Chamados automáticos no GLPI, ligados por Cliente. Por enquanto, dois casos:

Preenchimento fixo (pedido de 17/12/2026): título "<Cliente> POP", categoria "Manutenção", urgência, impacto e
prioridade médias e atribuição ao grupo (ou usuário) "controller" do GLPI. O histórico só decide se abre (modo HISTORICO).

1. Câmera offline (`Customer.glpi_auto_ativo`): o alerta CAMERA_OFFLINE (câmeras marcadas para notificar) vira chamado,
   com a imagem de referência da câmera no texto. Modo em `Customer.glpi_auto_tipos["CAMERA"]`:
   - HISTORICO (padrão): aprende pelo histórico do GLPI da entidade e só abre se a equipe já costuma abrir chamado de
     câmera para o Cliente (MIN_CHAMADOS chamados com palavras de câmera no título ou na categoria nos últimos
     JANELA_DIAS dias, sem contar os abertos por esta automação, guardados em `Customer.glpi_auto_chamados`);
   - SEMPRE / NUNCA.
   Não duplica: se
   já houver chamado aberto do mesmo problema (aberto por aqui para o mesmo equipamento, ou à mão com o nome do
   equipamento no título), o alerta entra nele como acompanhamento. Quando o alerta fecha, o chamado recebe o aviso de
   normalizado (quem soluciona é o técnico). Só alertas criados depois de ligar (`glpi_auto_desde`).
2. Registro semanal do backup das configurações (`Customer.glpi_backup_ativo`): na primeira rodada de backup do Cliente
   toda OK depois de 7 dias do último registro, abre um chamado com o resumo da rodada e as câmeras offline (com as
   imagens de referência). Sem câmera offline o chamado já sai solucionado; com câmera offline fica aberto.

Roda na tarefa de notificações (main.py, a cada 10 min), como última etapa de services/notificacoes.verificar_notificacoes.
"""
import logging
import re
import time
import unicodedata
from datetime import datetime, timedelta
from typing import Dict, List, Optional

from sqlalchemy.orm import Session, load_only

from models import Customer, CustomerBackupRun, Machine, NVR, NVRCamera, Notificacao
from services import glpi
from services.agent_logs import registrar_alteracao

logger = logging.getLogger("trilan.glpi_automatico")

# Tipo de problema -> tipos de notificação que ele cobre (por enquanto só câmera offline)
TIPOS_PROBLEMA: Dict[str, tuple] = {"CAMERA": ("CAMERA_OFFLINE",)}
ROTULOS = {"CAMERA": "Câmeras offline"}
MODOS = ("HISTORICO", "SEMPRE", "NUNCA")
MODO_PADRAO = "HISTORICO"
# Palavras (sem acento, palavra inteira) que dizem que um chamado do histórico é daquele tipo
PALAVRAS = {
    "CAMERA": ("camera", "cameras", "cftv", "nvr", "dvr", "gravador", "gravacao", "digifort", "defense", "imagem"),
}
SUFIXO_TITULO = "POP"       # título de todo chamado automático: "<Cliente> POP"
URGENCIA = IMPACTO = PRIORIDADE = 3  # média
CATEGORIA = "Manutenção"    # categoria do GLPI de todo chamado automático (achada pelo nome, sem acento/maiúsculas)
ATRIBUIR_A = "controller"   # grupo (ou login de usuário) do GLPI que recebe os chamados automáticos
MAX_IDS_GUARDADOS = 300     # ids dos chamados abertos aqui, por Cliente (para não contarem como histórico da equipe)
MIN_CHAMADOS = 2
JANELA_DIAS = 180
LIMITE_HISTORICO = 200      # chamados lidos do GLPI por entidade para a análise
CACHE_HISTORICO_S = 1800    # a análise de uma entidade vale 30 min (a tarefa roda a cada 10)
MAX_POR_CICLO = 10          # chamados abertos/acompanhados por rodada: um apagão geral não vira enxurrada
HORAS_BRASILIA = -3         # o texto do chamado mostra a hora de Brasília (sem horário de verão desde 2019)

INTERVALO_BACKUP_DIAS = 7   # registro do backup: no máximo um chamado por semana por Cliente
LIMIAR_CAMERA_OFFLINE_MIN = 15
MAX_IMAGENS_BACKUP = 6      # imagens de câmeras offline no chamado do backup (o resto vai só por nome)
TIPOS_COM_CAMERAS = ("NVR", "DIGIFORT", "DEFENSE")

SITUACAO_CHAMADO = "CHAMADO"
SITUACAO_ACOMPANHAMENTO = "ACOMPANHAMENTO"
SITUACAO_NORMALIZADO = "NORMALIZADO"

_cache_historico: dict = {}  # entidade_id -> (monotonic, análise)


def tipo_problema(tipo_notificacao: str) -> Optional[str]:
    for tipo, notificacoes in TIPOS_PROBLEMA.items():
        if tipo_notificacao in notificacoes:
            return tipo
    return None


def modos_do_cliente(cliente: Customer) -> Dict[str, str]:
    """Modo de cada tipo de problema (o que não foi salvo fica no padrão)."""
    salvos = cliente.glpi_auto_tipos if isinstance(cliente.glpi_auto_tipos, dict) else {}
    return {t: salvos.get(t) if salvos.get(t) in MODOS else MODO_PADRAO for t in TIPOS_PROBLEMA}


def _normalizar(texto: Optional[str]) -> str:
    sem_acento = unicodedata.normalize("NFKD", texto or "")
    return "".join(c for c in sem_acento if not unicodedata.combining(c)).lower()


def tipos_do_chamado(titulo: Optional[str], categoria: Optional[str]) -> set:
    """Tipos (CAMERA) de que um chamado trata, pelas palavras do título e da categoria."""
    palavras = set(re.findall(r"[a-z0-9]+", _normalizar(f"{titulo or ''} {categoria or ''}")))
    return {tipo for tipo, chaves in PALAVRAS.items() if palavras & set(chaves)}


def titulo_do_chamado(cliente: Customer) -> str:
    return f"{cliente.name} {SUFIXO_TITULO}"[:250]


def ids_automaticos(cliente: Customer) -> set:
    ids = cliente.glpi_auto_chamados if isinstance(cliente.glpi_auto_chamados, list) else []
    return {i for i in ids if isinstance(i, int)}


def _guardar_id(cliente: Customer, chamado_id: int) -> None:
    ids = [i for i in (cliente.glpi_auto_chamados or []) if isinstance(i, int)]
    cliente.glpi_auto_chamados = (ids + [int(chamado_id)])[-MAX_IDS_GUARDADOS:]  # lista nova: o JSON só muda por atribuição


def analisar_historico(entidade_id: int, agora: Optional[datetime] = None, renovar: bool = False,
                       excluir: Optional[set] = None) -> dict:
    """{tipo: {quantidade, abre_pelo_historico, ultimo}} pelos chamados da entidade nos últimos
    JANELA_DIAS dias, sem os ids de `excluir` (os abertos por esta automação). `ultimo` é o chamado parecido mais
    recente feito pela equipe (mostrado na tela). A lista lida do GLPI fica 30 min em memória."""
    guardado = _cache_historico.get(entidade_id)
    if guardado and not renovar and time.monotonic() - guardado[0] < CACHE_HISTORICO_S:
        chamados = guardado[1]
    else:
        chamados = glpi.chamados_para_historico(entidade_id, limite=LIMITE_HISTORICO)
        _cache_historico[entidade_id] = (time.monotonic(), chamados)
    excluir = excluir or set()
    agora = agora or datetime.utcnow()
    inicio = agora - timedelta(days=JANELA_DIAS)
    analise = {t: {"quantidade": 0, "abre_pelo_historico": False, "ultimo": None} for t in PALAVRAS}
    for c in chamados:
        if c["id"] in excluir or c.get("aberto_em") is None or c["aberto_em"] < inicio:
            continue
        for tipo in tipos_do_chamado(c.get("titulo"), c.get("categoria")):
            a = analise[tipo]
            a["quantidade"] += 1
            if a["ultimo"] is None:  # a lista vem do mais novo para o mais antigo
                a["ultimo"] = c
    for a in analise.values():
        a["abre_pelo_historico"] = a["quantidade"] >= MIN_CHAMADOS
    return analise


def deve_abrir(modo: str, analise_tipo: dict) -> bool:
    if modo == "SEMPRE":
        return True
    if modo == "NUNCA":
        return False
    return bool(analise_tipo.get("abre_pelo_historico"))


def _hora_brasilia(dt: datetime) -> str:
    return (dt + timedelta(hours=HORAS_BRASILIA)).strftime("%d/%m/%Y %H:%M")


def _imagem_referencia(db: Session, camera_id) -> Optional[str]:
    """Base64 da imagem de referência da câmera (só essa coluna, sob demanda)."""
    if camera_id is None:
        return None
    linha = db.query(NVRCamera.perfect_image_base64).filter(NVRCamera.id == camera_id).first()
    return linha[0] if linha else None


def _nome_camera(notif: Notificacao) -> str:
    achado = re.match(r"Câmera '(.+?)' offline", notif.titulo or "")
    return achado.group(1) if achado else "—"


def _html_imagem_camera(db: Session, notif: Notificacao) -> str:
    return glpi.imagem_html(_imagem_referencia(db, notif.camera_id), "Imagem de referência da câmera")


def _atribuir_ao_controller(chamado_id: int) -> None:
    """Atribui o chamado ao ATRIBUIR_A (grupo ou usuário do GLPI). Falha só vai para o log: o chamado já existe."""
    try:
        membro = glpi.achar_grupo_ou_usuario(ATRIBUIR_A)
        if membro is None:
            logger.warning("GLPI automático: grupo/usuário '%s' não encontrado no GLPI; chamado %s sem atribuição",
                           ATRIBUIR_A, chamado_id)
            return
        glpi.atribuir(chamado_id, membro["tipo"], membro["id"])
    except glpi.GlpiErro as e:
        logger.warning("GLPI automático: não atribuiu o chamado %s a '%s': %s", chamado_id, ATRIBUIR_A, e)
    except Exception:  # o chamado já foi aberto: falha na atribuição nunca vira erro para quem abriu
        logger.exception("GLPI automático: erro inesperado ao atribuir o chamado %s a '%s'", chamado_id, ATRIBUIR_A)


_categoria: dict = {"id": None, "em": 0.0}


def id_da_categoria() -> Optional[int]:
    """Id da categoria CATEGORIA no GLPI (nome ou último nível do nome completo; 10 min em memória). None se não
    achar: o chamado sai sem categoria e o log avisa."""
    if _categoria["em"] and time.monotonic() - _categoria["em"] < 600:
        return _categoria["id"]
    alvo = _normalizar(CATEGORIA).strip()
    achada = None
    for c in glpi.listar_categorias():
        nome = _normalizar(c.get("nome")).strip()
        if nome == alvo or nome.split(">")[-1].strip() == alvo:
            achada = c["id"]
            break
    if achada is None:
        logger.warning("GLPI automático: categoria '%s' não encontrada no GLPI; chamados sem categoria", CATEGORIA)
    _categoria.update(id=achada, em=time.monotonic())
    return achada


def _criar(cliente: Customer, descricao: str, tipo: str, html_extra: str) -> dict:
    return glpi.criar_chamado(cliente.glpi_entidade_id, titulo_do_chamado(cliente), descricao, tipo=tipo,
                              urgencia=URGENCIA, impacto=IMPACTO, prioridade=PRIORIDADE, categoria_id=id_da_categoria(),
                              html_extra=html_extra)


# ── Câmera offline ──────────────────────────────────────────────────────────────────────────────

def _chamado_aberto_do_mesmo_problema(db: Session, notif: Notificacao, tipo: str, nome_equipamento: str,
                                      entidade_id: int, abertos_da_entidade: dict) -> Optional[int]:
    """Chamado ainda aberto do mesmo problema: primeiro o que esta automação abriu para o mesmo equipamento; depois um
    aberto à mão com o nome do equipamento no título e do mesmo tipo de problema."""
    anterior = db.query(Notificacao).filter(
        Notificacao.conta_id == notif.conta_id, Notificacao.nvr_id == notif.nvr_id,
        Notificacao.tipo.in_(TIPOS_PROBLEMA[tipo]), Notificacao.glpi_chamado_id.isnot(None),
    ).order_by(Notificacao.criado_em.desc()).first()
    if anterior is not None:
        try:
            chamado = glpi.obter_chamado(anterior.glpi_chamado_id)
            if chamado.get("aberto") and chamado.get("entidade_id") == entidade_id:
                return anterior.glpi_chamado_id
        except glpi.GlpiErro:
            pass  # apagado ou sem acesso: segue procurando
    if entidade_id not in abertos_da_entidade:
        abertos_da_entidade[entidade_id] = glpi.listar_chamados(entidade_id, limite=50, so_abertos=True)
    nome = _normalizar(nome_equipamento).strip()
    if len(nome) < 4:
        return None  # nome curto demais ("NVR") acharia chamado errado
    for c in abertos_da_entidade[entidade_id]:
        if nome in _normalizar(c.get("titulo")) and tipo in tipos_do_chamado(c.get("titulo"), c.get("categoria")):
            return c["id"]
    return None


# Linhas só de traço (as barras ─/═ do e-mail, ---, ___): fora do chamado, a pedido (17/12/2026)
_SO_TRACO = re.compile(r"^\s*[─═\-_=]{3,}\s*$")


def sem_tracos(texto: str) -> str:
    """Tira as linhas de separação e junta as linhas em branco repetidas."""
    saida: List[str] = []
    for linha in texto.split("\n"):
        if _SO_TRACO.match(linha):
            continue
        if not linha.strip() and saida and not saida[-1].strip():
            continue
        saida.append(linha)
    return "\n".join(saida).strip()


def _cabecalho(titulo: str, quando: datetime) -> str:
    from services.email_service import _b
    return f"{_b(titulo)}\n\nData e hora: {(quando + timedelta(hours=HORAS_BRASILIA)).strftime('%d/%m/%Y – %H:%M')}\n"


def _descricao(notif: Notificacao, cliente: Customer, maquina: Machine, nvr: NVR, tipo: str, modo: str,
               analise_tipo: dict) -> str:
    """Texto no formato do e-mail do backup: cabeçalho, máquina e a seção "Verificação de Câmeras" do equipamento
    (último status das câmeras mandado pelo agente), sem as linhas de traço. Negrito com as marcas do e-mail."""
    from services.email_service import _b, _build_camera_section

    texto = _cabecalho(f"{cliente.name} - Câmera offline", notif.criado_em)
    texto += (f"Alerta: {notif.mensagem or notif.titulo}\n"
              f"\n{_b(f'Máquina: {maquina.name}')}\n"
              f"Equipamento: {nvr.name}\nCâmera: {_nome_camera(notif)}\n")
    cameras = nvr.last_recording_status if isinstance(nvr.last_recording_status, list) else []
    if cameras:
        texto += _build_camera_section([{"nome": nvr.name, "tipo": nvr.tipo, "status": "OK", "cameras": cameras}], 1)
    if modo == "HISTORICO":
        texto += (f"\nAberto automaticamente pelo painel Trilan Integrations: este cliente teve "
                  f"{analise_tipo.get('quantidade', 0)} chamados de {ROTULOS[tipo].lower()} nos últimos "
                  f"{JANELA_DIAS} dias.\n")
    else:
        texto += "\nAberto automaticamente pelo painel Trilan Integrations.\n"
    return sem_tracos(texto)


def _abrir_ou_acompanhar(db: Session, notif: Notificacao, nvr: NVR, maquina: Machine, cliente: Customer,
                         abertos_da_entidade: dict) -> bool:
    """Abre o chamado da notificação (ou acompanha um aberto do mesmo problema). True se mexeu no GLPI."""
    tipo = tipo_problema(notif.tipo)
    modo = modos_do_cliente(cliente)[tipo]
    if modo == "NUNCA":
        return False
    entidade_id = cliente.glpi_entidade_id
    analise_tipo = analisar_historico(entidade_id, excluir=ids_automaticos(cliente))[tipo]
    if not deve_abrir(modo, analise_tipo):
        return False

    imagem = _html_imagem_camera(db, notif)
    existente = _chamado_aberto_do_mesmo_problema(db, notif, tipo, nvr.name, entidade_id, abertos_da_entidade)
    if existente is not None:
        glpi.adicionar_acompanhamento(existente, f"Novo alerta do mesmo problema ({_hora_brasilia(notif.criado_em)}, "
                                                 f"horário de Brasília):\n{notif.mensagem or notif.titulo}\n\n"
                                                 "Registrado automaticamente pelo painel Trilan Integrations.",
                                      html_extra=imagem)
        notif.glpi_chamado_id, notif.glpi_situacao = existente, SITUACAO_ACOMPANHAMENTO
        registrar_alteracao(db, maquina.id, "GLPI automático",
                            f"acrescentou ao chamado #{existente} do GLPI: {notif.titulo}", equipamento=nvr.name)
        db.commit()  # grava já: se a próxima falhar, este não é repetido
        logger.info("GLPI automático: alerta %s acompanhado no chamado %s", notif.id, existente)
        return True

    novo = _criar(cliente, _descricao(notif, cliente, maquina, nvr, tipo, modo, analise_tipo), "INCIDENTE", imagem)
    notif.glpi_chamado_id, notif.glpi_situacao = novo["id"], SITUACAO_CHAMADO
    _guardar_id(cliente, novo["id"])
    registrar_alteracao(db, maquina.id, "GLPI automático", f"abriu o chamado #{novo['id']} no GLPI: {notif.titulo}",
                        equipamento=nvr.name)
    db.commit()  # grava antes de atribuir: uma falha na atribuição não pode abrir o chamado de novo
    abertos_da_entidade.pop(entidade_id, None)
    _atribuir_ao_controller(novo["id"])
    logger.info("GLPI automático: chamado %s aberto para o alerta %s (%s)", novo["id"], notif.id, cliente.name)
    return True


def _avisar_normalizados(db: Session) -> int:
    """Escreve nos chamados ainda abertos que o alerta fechou (o problema normalizou)."""
    feitos = 0
    pendentes = db.query(Notificacao).filter(
        Notificacao.resolvido_em.isnot(None), Notificacao.glpi_chamado_id.isnot(None),
        Notificacao.glpi_situacao.in_((SITUACAO_CHAMADO, SITUACAO_ACOMPANHAMENTO)),
    ).order_by(Notificacao.resolvido_em.asc()).limit(MAX_POR_CICLO * 3).all()
    for notif in pendentes:
        try:
            chamado = glpi.obter_chamado(notif.glpi_chamado_id)
            if chamado.get("aberto"):
                glpi.adicionar_acompanhamento(
                    notif.glpi_chamado_id,
                    f"Problema normalizado em {_hora_brasilia(notif.resolvido_em)} (horário de Brasília): "
                    f"{notif.titulo}\n\nRegistrado automaticamente pelo painel Trilan Integrations. "
                    "Confira e solucione o chamado se nada mais estiver pendente.")
                feitos += 1
        except glpi.GlpiErro as e:
            if "não encontrado" not in str(e):
                logger.warning("GLPI automático: não avisou a normalização no chamado %s: %s", notif.glpi_chamado_id, e)
                continue  # GLPI fora do ar: tenta na próxima rodada
        notif.glpi_situacao = SITUACAO_NORMALIZADO
        db.commit()
    return feitos


def _cameras_offline(db: Session, agora: datetime) -> int:
    tipos_notificacao = [t for ts in TIPOS_PROBLEMA.values() for t in ts]
    linhas = db.query(Notificacao, NVR, Machine, Customer).join(
        NVR, Notificacao.nvr_id == NVR.id).join(Machine, NVR.machine_id == Machine.id).join(
        Customer, Machine.customer_id == Customer.id).filter(
        Notificacao.resolvido_em.is_(None), Notificacao.tipo.in_(tipos_notificacao),
        Notificacao.glpi_chamado_id.is_(None),
        Customer.glpi_auto_ativo.is_(True), Customer.glpi_entidade_id.isnot(None),
        Customer.glpi_auto_desde.isnot(None), Notificacao.criado_em >= Customer.glpi_auto_desde,
    ).order_by(Notificacao.criado_em.asc()).all()

    abertos_da_entidade: dict = {}
    entidades_com_erro: set = set()
    mexidos = 0
    for notif, nvr, maquina, cliente in linhas:
        if mexidos >= MAX_POR_CICLO:
            logger.info("GLPI automático: limite de %s chamados por rodada; o resto fica para a próxima", MAX_POR_CICLO)
            break
        if cliente.glpi_entidade_id in entidades_com_erro:
            continue
        try:
            if _abrir_ou_acompanhar(db, notif, nvr, maquina, cliente, abertos_da_entidade):
                mexidos += 1
        except glpi.GlpiErro as e:
            db.rollback()
            entidades_com_erro.add(cliente.glpi_entidade_id)
            logger.warning("GLPI automático: falha no alerta %s (%s): %s", notif.id, cliente.name, e)
    return mexidos


# ── Registro semanal do backup das configurações ────────────────────────────────────────────────

def cameras_offline_do_cliente(db: Session, cliente: Customer, agora: datetime, machine_id=None,
                               maquinas_permitidas=None) -> List[dict]:
    """[{maquina, maquina_id, equipamento, nvr_id, camera, canal, offline_ha, camera_id, tem_referencia}] das câmeras
    offline há LIMIAR_CAMERA_OFFLINE_MIN+ min nos gravadores ativos do Cliente (ou só de `machine_id`), pelo último
    status mandado pelo agente. `maquinas_permitidas` (ids): usuário que só vê algumas máquinas."""
    from services.camera_offline import formatar_offline_ha, segundos_offline
    from services.galeria_vms import status_por_camera

    consulta = db.query(NVR).join(Machine, NVR.machine_id == Machine.id).filter(
        Machine.customer_id == cliente.id, Machine.active.is_(True), NVR.active.is_(True),
        NVR.tipo.in_(TIPOS_COM_CAMERAS),
    )
    if machine_id is not None:
        consulta = consulta.filter(Machine.id == machine_id)
    if maquinas_permitidas is not None:
        consulta = consulta.filter(Machine.id.in_(list(maquinas_permitidas)))
    nvrs = consulta.order_by(Machine.name, NVR.name).all()
    saida = []
    for nvr in nvrs:
        com_referencia = {cid for (cid,) in db.query(NVRCamera.id).filter(
            NVRCamera.nvr_id == nvr.id, NVRCamera.perfect_image_base64.isnot(None))}
        cameras = db.query(NVRCamera).options(load_only(
            NVRCamera.id, NVRCamera.nvr_id, NVRCamera.canal, NVRCamera.nome, NVRCamera.pasta_gravacao,
        )).filter(NVRCamera.nvr_id == nvr.id).order_by(NVRCamera.canal).all()
        if not cameras:
            continue
        status = status_por_camera(cameras, nvr.tipo, nvr.last_recording_status or [])
        for cam in cameras:
            st = status.get(cam.id)
            segundos, aprox = segundos_offline(st, agora) if st else (None, False)
            if segundos is None or segundos < LIMIAR_CAMERA_OFFLINE_MIN * 60:
                continue
            saida.append({"maquina": nvr.machine.name, "maquina_id": nvr.machine_id, "equipamento": nvr.name,
                          "nvr_id": nvr.id, "camera": cam.nome, "canal": cam.canal,
                          "offline_ha": formatar_offline_ha(segundos, aprox), "camera_id": cam.id,
                          "tem_referencia": cam.id in com_referencia})
    return saida


def texto_cameras_offline(db: Session, cliente: Customer, offline: List[dict], quando: datetime,
                          com_imagens: bool = True) -> str:
    """Descrição do chamado manual de câmeras offline no padrão do automático (formato do e-mail, sem traços):
    cabeçalho, a lista das câmeras offline e, por máquina, a seção "Verificação de Câmeras" de cada gravador.
    Texto simples (sem as marcas de negrito): o painel mostra num campo de texto para revisar."""
    from services.email_service import _b, _build_camera_section

    texto = _cabecalho(f"{cliente.name} - Câmeras offline", quando)
    texto += f"\n{_b(f'Câmeras offline agora ({len(offline)}):')}\n"
    texto += "".join(f"❌ {c['maquina']} > {c['equipamento']} > {c['camera']} (offline {c['offline_ha']})\n"
                     for c in offline)
    por_maquina: Dict[str, List] = {}
    for c in offline:
        lista = por_maquina.setdefault(c["maquina"], [])
        if c["nvr_id"] not in lista:
            lista.append(c["nvr_id"])
    for nome_maquina, nvr_ids in por_maquina.items():
        texto += "\n" + _b(f"Máquina: {nome_maquina}") + "\n"
        numero = 1
        for nvr in db.query(NVR).filter(NVR.id.in_(nvr_ids)).order_by(NVR.name).all():
            cameras = nvr.last_recording_status if isinstance(nvr.last_recording_status, list) else []
            if cameras:
                texto += _build_camera_section([{"nome": nvr.name, "tipo": nvr.tipo, "status": "OK", "cameras": cameras}],
                                               numero)
                numero += 1
    if com_imagens:
        texto += "\nImagens de referência abaixo.\n"
    return sem_tracos(texto).replace("\x01", "").replace("\x02", "")


def _texto_backup(db: Session, cliente: Customer, rodada: CustomerBackupRun, offline: List[dict]) -> str:
    """Texto no formato do e-mail da rodada (cabeçalho, serviço executado e, por máquina, as seções de câmeras e de
    backup dos equipamentos), sem as linhas de traço, mais as câmeras offline de agora (das imagens abaixo)."""
    from services.backup_runs import run_entries
    from services.email_service import (
        _b, _build_backup_section, _build_camera_section, _overall_status, _texto_servico, _tem_cameras,
        _tipo, _tipos_cadastrados, _titulo_relatorio,
    )

    entradas = [e for e in run_entries(db, rodada) if e["backup"] is not None]
    tipos = {_tipo(r) for e in entradas for r in (e["backup"].nvr_results or []) if isinstance(r, dict)}
    tipos |= _tipos_cadastrados(db, [e["machine_id"] for e in entradas])
    texto = _cabecalho(f"{cliente.name} - {_titulo_relatorio(tipos)}", rodada.closed_at)
    texto += f"Serviço executado:\n{_texto_servico(tipos)}\n"
    for e in entradas:
        resultados = [r for r in (e["backup"].nvr_results or []) if isinstance(r, dict)]
        texto += "\n" + _b(f"Máquina: {e['name']}") + "\n"
        numero = 1
        if any(_tem_cameras(r) for r in resultados):
            texto += _build_camera_section(resultados, numero)
            numero += 1
        texto += _build_backup_section(resultados, _overall_status(resultados), numero)
    if offline:
        texto += f"\n{_b(f'Câmeras offline agora ({len(offline)}):')}\n"
        texto += "".join(f"❌ {c['maquina']} > {c['equipamento']} > {c['camera']} (offline {c['offline_ha']})\n"
                         for c in offline)
        if len(offline) > MAX_IMAGENS_BACKUP:
            texto += f"Imagens de referência das {MAX_IMAGENS_BACKUP} primeiras abaixo.\n"
        else:
            texto += "Imagens de referência abaixo.\n"
    texto += "\nRegistro semanal aberto automaticamente pelo painel Trilan Integrations.\n"
    return sem_tracos(texto)


def _registro_backup_do_cliente(db: Session, cliente: Customer, rodada: CustomerBackupRun, agora: datetime) -> None:
    offline = cameras_offline_do_cliente(db, cliente, agora)
    imagens = "".join(
        glpi.imagem_html(_imagem_referencia(db, c["camera_id"]), f"{c['equipamento']} > {c['camera']} (referência)")
        for c in offline[:MAX_IMAGENS_BACKUP])
    novo = _criar(cliente, _texto_backup(db, cliente, rodada, offline), "REQUISICAO", imagens)
    cliente.glpi_backup_chamado_em, cliente.glpi_backup_chamado_id = agora, novo["id"]
    _guardar_id(cliente, novo["id"])
    maquinas = [m for m in cliente.machines if m.active]
    if maquinas:
        registrar_alteracao(db, maquinas[0].id, "GLPI automático",
                            f"abriu o chamado #{novo['id']} no GLPI: registro semanal do backup")
    db.commit()  # grava antes do resto: uma falha depois não abre o registro de novo
    _atribuir_ao_controller(novo["id"])
    if not offline:
        try:
            glpi.solucionar(novo["id"], "Backup das configurações conferido: todas as máquinas OK e nenhuma câmera "
                                        "offline. Solucionado automaticamente pelo painel Trilan Integrations.")
        except glpi.GlpiErro as e:
            logger.warning("GLPI automático: não solucionou o registro de backup %s: %s", novo["id"], e)
    logger.info("GLPI automático: registro de backup %s aberto para %s (%s câmeras offline)", novo["id"],
                cliente.name, len(offline))


def _registros_backup(db: Session, agora: datetime) -> int:
    clientes = db.query(Customer).filter(
        Customer.glpi_backup_ativo.is_(True), Customer.glpi_entidade_id.isnot(None),
        Customer.glpi_backup_desde.isnot(None),
    ).all()
    feitos = 0
    for cliente in clientes:
        if cliente.glpi_backup_chamado_em and agora - cliente.glpi_backup_chamado_em < timedelta(days=INTERVALO_BACKUP_DIAS):
            continue
        desde = max(cliente.glpi_backup_desde, cliente.glpi_backup_chamado_em or cliente.glpi_backup_desde)
        rodada = db.query(CustomerBackupRun).filter(
            CustomerBackupRun.customer_id == cliente.id, CustomerBackupRun.closed_at.isnot(None),
            CustomerBackupRun.closed_at >= desde, CustomerBackupRun.status == "OK",
        ).order_by(CustomerBackupRun.closed_at.desc()).first()
        if rodada is None:
            continue
        try:
            _registro_backup_do_cliente(db, cliente, rodada, agora)
            feitos += 1
        except glpi.GlpiErro as e:
            db.rollback()
            logger.warning("GLPI automático: falha no registro de backup de %s: %s", cliente.name, e)
    return feitos


def processar(db: Session, agora: Optional[datetime] = None) -> int:
    """Uma rodada dos chamados automáticos. Retorna quantos chamados foram abertos, acompanhados ou avisados."""
    if not glpi.configurado():
        return 0
    agora = agora or datetime.utcnow()
    feitos = _avisar_normalizados(db)
    feitos += _cameras_offline(db, agora)
    feitos += _registros_backup(db, agora)
    return feitos
