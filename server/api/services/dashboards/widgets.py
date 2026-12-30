"""Tipos de widget do Dashboard por Cliente e da Visão Geral: modelo da config, montagem dos dados e registro.

Os auxiliares ficam em módulos próprios (contexto, telemetria e status_equipamentos) e são reexportados aqui,
porque routers, services/consultas.py e os testes importam de `services.dashboards.widgets`.
"""
from datetime import timedelta
from typing import Any, Dict, List, Literal, Optional, Tuple
from uuid import UUID

from pydantic import BaseModel, Field, field_validator, model_validator

from models import NVR, Backup, Machine
from routers.machines import check_machine_online
from schemas import TIPOS_EQUIPAMENTO
from services import pabx as servico_pabx
from services.camera_offline import segundos_offline
from services.discos_gravador import STATUS_SEM_DISCO
from services.gravacao_camera import sem_gravacao_prolongada

from .contexto import (  # noqa: F401  (reexportados)
    PERIODO_HORAS,
    ContextoDados,
    carregar_contexto,
    carregar_contexto_visao_geral,
    equipamentos_ativos,
    filtrar_maquinas,
    iso,
    segundos_desde,
    status_equipamento,
    ultimo_backup_por_maquina,
)
from .registro import TipoWidget, registrar
from .status_equipamentos import (  # noqa: F401  (reexportados)
    CHAVES_CONTAGEM_ONU,
    ESTADOS_ONU,
    FORMATO_STATUS,
    LIMIAR_ANTENA_CRITICA_S,
    LIMIAR_LICENCA_ATENCAO_DIAS,
    LIMIAR_OLT_FORA_PCT,
    LIMITE_ALARME_DADOS_MIN,
    LIMITE_ANTENA_DADOS_MIN,
    LIMITE_HIKCENTRAL_DADOS_MIN,
    LIMITE_OLT_DADOS_MIN,
    LIMITE_ONUS_POR_OLT,
    LIMITE_PABX_DADOS_MIN,
    LIMITE_SINAL_BOM_DBM,
    LIMITE_SINAL_CRITICO_DBM,
    ORDEM_NIVEL,
    SITUACOES_ANTENA,
    alarme_publico,
    antena_publico,
    data_status,
    hikcentral_publico,
    olt_publico,
    pabx_publico,
)
from .telemetria import (  # noqa: F401  (reexportados)
    NIVEIS_DISCO_FISICO,
    STATUS_DISCO_OK,
    disco_com_problema,
    discos_fisicos_publicos,
    equipamento_tem_problema,
    numero,
    telemetria_equipamento_publica,
    telemetria_publica,
)


# ─── Contagem de câmeras ────────────────────────────────────────────────
def _comunicacao(cam: Dict[str, Any]) -> str:
    """ONLINE/OFFLINE da câmera (agentes antigos mandam só o booleano `online`)."""
    return cam.get("status_comunicacao") or ("ONLINE" if cam.get("online") else "OFFLINE")


def _contar(cams: List[Any]) -> Dict[str, int]:
    """total, online, offline e sem gravação (online sem gravar hoje) de uma lista de câmeras.
    `sem_gravacao_prolongada` (5+ dias) já está dentro de `sem_gravacao`."""
    cnt = {"total": 0, "online": 0, "offline": 0, "sem_gravacao": 0, "sem_gravacao_prolongada": 0}
    for cam in cams:
        if not isinstance(cam, dict):
            continue
        cnt["total"] += 1
        if _comunicacao(cam) == "ONLINE":
            cnt["online"] += 1
            if cam.get("status_gravacao") == "SEM_GRAVACAO":
                cnt["sem_gravacao"] += 1
                cnt["sem_gravacao_prolongada"] += int(sem_gravacao_prolongada(cam))
        else:
            cnt["offline"] += 1
    return cnt


def contar_cameras(equipamento: NVR) -> Dict[str, int]:
    raw = equipamento.last_recording_status
    return _contar(raw if isinstance(raw, list) else [])


def contar_status_cameras(equipamento: NVR) -> Dict[str, int]:
    """Situação de cada câmera para a pizza: gravando, sem gravação, não verificada ou offline.
    `sem_gravacao_prolongada` (5+ dias) já está dentro de `sem_gravacao`."""
    cnt = {"total": 0, "gravando": 0, "sem_gravacao": 0, "sem_gravacao_prolongada": 0, "nao_verificado": 0, "offline": 0}
    raw = equipamento.last_recording_status
    for cam in raw if isinstance(raw, list) else []:
        if not isinstance(cam, dict):
            continue
        cnt["total"] += 1
        gravacao = cam.get("status_gravacao")
        if _comunicacao(cam) != "ONLINE":
            cnt["offline"] += 1
        elif gravacao == "COM_GRAVACAO":
            cnt["gravando"] += 1
        elif gravacao == "SEM_GRAVACAO":
            cnt["sem_gravacao"] += 1
            cnt["sem_gravacao_prolongada"] += int(sem_gravacao_prolongada(cam))
        else:
            cnt["nao_verificado"] += 1
    return cnt


# ─── Auxiliares dos status periódicos (ANTENA, OLT, DEFENSE) ─────────────
def _atualidade(ctx: ContextoDados, raw: Any, limite_min: int) -> Dict[str, Any]:
    dt = data_status(raw.get("atualizado_em")) if isinstance(raw, dict) else None
    seg = segundos_desde(ctx.agora, dt)
    return {
        "atualizado_em": iso(dt),
        "segundos_desde_atualizacao": seg,
        "desatualizado": seg is None or seg > limite_min * 60,
    }


def _pior(niveis: List[str]) -> str:
    return min(niveis, key=lambda n: ORDEM_NIVEL.get(n, 9)) if niveis else "ok"


def equipamentos_do_tipo(ctx: ContextoDados, tipo: str, ids: List[UUID]) -> List[tuple]:
    """(máquina, equipamento) ativos do tipo, só das máquinas do contexto; ids de fora são ignorados."""
    filtro = set(ids) if ids else None
    return [
        (m, e)
        for m in ctx.maquinas
        for e in equipamentos_ativos(m)
        if (e.tipo or "").upper() == tipo and (filtro is None or e.id in filtro)
    ]


# ─── Resumo ─────────────────────────────────────────────────────────────
class ConfigResumo(BaseModel):
    model_config = {"extra": "forbid"}


def construir_resumo(ctx: ContextoDados, config: ConfigResumo) -> Dict[str, Any]:
    maquinas_total = len(ctx.maquinas)
    maquinas_online = sum(1 for m in ctx.maquinas if check_machine_online(m))
    cameras = _contar([])
    equipamentos_total = 0
    gravadores_com_telemetria = 0
    discos_total = 0
    discos_com_problema = 0
    antenas_total = 0
    antenas_online = 0

    for m in ctx.maquinas:
        for e in equipamentos_ativos(m):
            equipamentos_total += 1
            if (e.tipo or "").upper() == "ANTENA":
                ant = antena_publico(e.antena_status, ctx.agora)
                if ant:
                    antenas_total += ant["total"]
                    antenas_online += ant["online"]
            for k, v in contar_cameras(e).items():
                cameras[k] += v

            t = telemetria_equipamento_publica(e.last_telemetry_status)
            if t is not None:
                gravadores_com_telemetria += 1
                disks = [d for d in t.get("disks") or []
                         if str(d.get("status") or "").upper() not in STATUS_SEM_DISCO]
                discos_total += len(disks)
                discos_com_problema += sum(1 for d in disks if disco_com_problema(d))

    return {
        "maquinas_total": maquinas_total,
        "maquinas_online": maquinas_online,
        "maquinas_offline": maquinas_total - maquinas_online,
        "backups_ok": sum(1 for m in ctx.maquinas if m.last_backup_status == "OK"),
        "backups_com_falha": sum(1 for m in ctx.maquinas if m.last_backup_status in ("PARTIAL", "ERROR")),
        "sem_backup": sum(1 for m in ctx.maquinas if m.last_backup_status is None),
        "equipamentos_total": equipamentos_total,
        "cameras_total": cameras["total"],
        "cameras_online": cameras["online"],
        "cameras_offline": cameras["offline"],
        "cameras_sem_gravacao": cameras["sem_gravacao"],
        "cameras_sem_gravacao_prolongada": cameras["sem_gravacao_prolongada"],
        "gravadores_com_telemetria": gravadores_com_telemetria,
        "discos_total": discos_total,
        "discos_com_problema": discos_com_problema,
        "antenas_total": antenas_total,
        "antenas_online": antenas_online,
    }


# ─── Saúde do Servidor ──────────────────────────────────────────────────
class ConfigSaudeServidor(BaseModel):
    model_config = {"extra": "forbid"}
    maquinas: List[UUID] = Field(default_factory=list, max_length=200)


def construir_saude_servidor(ctx: ContextoDados, config: ConfigSaudeServidor) -> Dict[str, Any]:
    return {"maquinas": [
        {
            "id": str(m.id),
            "nome": m.name,
            "online": check_machine_online(m),
            "ultimo_contato": iso(m.last_seen),
            "segundos_desde_contato": segundos_desde(ctx.agora, m.last_seen),
            "telemetria": telemetria_publica(m.telemetry),
        }
        for m in filtrar_maquinas(ctx, config.maquinas)
    ]}


# ─── Status dos Backups ─────────────────────────────────────────────────
class ConfigStatusBackups(BaseModel):
    model_config = {"extra": "forbid"}
    maquinas: List[UUID] = Field(default_factory=list, max_length=200)


def construir_status_backups(ctx: ContextoDados, config: ConfigStatusBackups) -> Dict[str, Any]:
    ultimos = ultimo_backup_por_maquina(ctx)
    itens = []
    for m in filtrar_maquinas(ctx, config.maquinas):
        ultimo = ultimos.get(m.id)
        itens.append({
            "id": str(m.id),
            "nome": m.name,
            "status": m.last_backup_status,
            "ultimo_backup": iso(m.last_backup_at),
            "equipamentos": [
                {"nome": e.name, "tipo": e.tipo or "NVR", "status": status_equipamento(ultimo, e.name)}
                for e in equipamentos_ativos(m)
            ],
        })
    return {"maquinas": itens}


# ─── Histórico de Backups ───────────────────────────────────────────────
class ConfigHistoricoBackups(BaseModel):
    model_config = {"extra": "forbid"}
    maquinas: List[UUID] = Field(default_factory=list, max_length=200)
    periodo: Optional[Literal["24h", "7d", "30d"]] = None
    visual: Literal["grafico", "tabela"] = "grafico"


# Agrupamento diário no fuso de Brasília (UTC-3, sem horário de verão)
_FUSO_BRASILIA = timedelta(hours=3)


def construir_historico_backups(ctx: ContextoDados, config: ConfigHistoricoBackups) -> Dict[str, Any]:
    periodo_efetivo = config.periodo or ctx.periodo
    limite = ctx.agora - timedelta(hours=PERIODO_HORAS.get(periodo_efetivo, 168))
    maqs = filtrar_maquinas(ctx, config.maquinas)
    maq_nomes = {m.id: m.name for m in maqs}

    backups: List[Backup] = []
    if maq_nomes:
        backups = (
            ctx.db.query(Backup)
            .filter(Backup.machine_id.in_(list(maq_nomes)), Backup.started_at >= limite)
            .order_by(Backup.started_at.desc())
            .all()
        )

    dias_dict: Dict[str, Dict[str, Any]] = {}
    cur = (limite - _FUSO_BRASILIA).date()
    fim_brt = (ctx.agora - _FUSO_BRASILIA).date()
    while cur <= fim_brt:
        chave_data = cur.strftime("%Y-%m-%d")
        dias_dict[chave_data] = {"data": chave_data, "ok": 0, "parcial": 0, "erro": 0}
        cur += timedelta(days=1)

    coluna_por_status = {"OK": "ok", "PARTIAL": "parcial"}
    for b in backups:
        if not b.started_at:
            continue
        dia = dias_dict.get((b.started_at - _FUSO_BRASILIA).date().strftime("%Y-%m-%d"))
        if dia is not None:
            dia[coluna_por_status.get(b.status, "erro")] += 1

    recentes = [
        {
            "maquina": maq_nomes.get(b.machine_id, "Desconhecida"),
            "inicio": iso(b.started_at),
            "fim": iso(b.finished_at),
            "status": b.status,
            "duracao_s": int((b.finished_at - b.started_at).total_seconds())
            if (b.finished_at and b.started_at) else None,
        }
        for b in backups[:20]
    ]

    return {"periodo": periodo_efetivo, "dias": list(dias_dict.values()), "recentes": recentes}


# ─── Câmeras e Gravação ─────────────────────────────────────────────────
class ConfigCameras(BaseModel):
    model_config = {"extra": "forbid"}
    equipamentos: List[UUID] = Field(default_factory=list, max_length=500)
    apenas_problemas: bool = False


TIPOS_COM_CAMERAS_DASH = ("NVR", "DIGIFORT", "DEFENSE", "MIXED", "CAMERA")


def _status_camera_avulsa(m: Machine, cam_eq: NVR) -> Optional[Tuple[NVR, Dict[str, Any]]]:
    """Câmera avulsa (tipo CAMERA) não tem status próprio: quem a testa é o gravador/VMS da mesma máquina, que a
    reporta no `last_recording_status` dele. Procura por IP e, sem IP que case, pelo nome. Devolve o gravador e a
    câmera (o gravador é onde fica a Galeria e Gravações dela)."""
    ip = (cam_eq.ip or "").strip()
    nome = (cam_eq.name or "").strip().lower()
    por_nome = None
    for e in equipamentos_ativos(m):
        if e.id == cam_eq.id or not isinstance(e.last_recording_status, list):
            continue
        for cam in e.last_recording_status:
            if not isinstance(cam, dict):
                continue
            if ip and str(cam.get("ip") or "").strip() == ip:
                return e, cam
            if por_nome is None and nome and str(cam.get("nome") or "").strip().lower() == nome:
                por_nome = (e, cam)
    return por_nome


def _canal(cam: Dict[str, Any]) -> Optional[int]:
    """Canal da câmera no gravador (para abrir a Galeria nela); None se não vier um número."""
    try:
        return int(cam.get("canal"))
    except (TypeError, ValueError):
        return None


def construir_cameras(ctx: ContextoDados, config: ConfigCameras) -> Dict[str, Any]:
    agora = ctx.agora  # o mesmo relógio dos outros widgets da resposta
    filtro_ids = set(config.equipamentos) if config.equipamentos else None
    itens = []

    for m in ctx.maquinas:
        for e in equipamentos_ativos(m):
            if filtro_ids is not None and e.id not in filtro_ids:
                continue
            tipo = (e.tipo or "NVR").upper()
            if tipo not in TIPOS_COM_CAMERAS_DASH:
                continue  # Mikrotik, OLT, PABX... selecionados por engano não têm câmeras
            sem_status = False
            galeria_id = e.id  # equipamento cuja Galeria e Gravações mostra estas câmeras
            if tipo == "CAMERA":
                # Sem filtro, a câmera avulsa já aparece dentro do gravador que a reporta: só sai sozinha se escolhida
                if filtro_ids is None:
                    continue
                achado = _status_camera_avulsa(m, e)
                cams = [{**achado[1], "nome": e.name}] if achado else []
                sem_status = achado is None
                galeria_id = achado[0].id if achado else None
            else:
                raw_cams = e.last_recording_status
                cams = [c for c in raw_cams if isinstance(c, dict)] if isinstance(raw_cams, list) else []
                if not cams:
                    continue
            cams = cams[:300]

            cameras_lista = []
            tem_problema = sem_status
            for cam in cams:
                comunicacao = _comunicacao(cam)
                gravacao = cam.get("status_gravacao")
                problema = comunicacao != "ONLINE" or gravacao == "SEM_GRAVACAO"
                tem_problema = tem_problema or problema
                if config.apenas_problemas and not problema:
                    continue
                seg, aprox = segundos_offline(cam, agora)
                cameras_lista.append({
                    "nome": cam.get("nome") or "Câmera",
                    "canal": _canal(cam),
                    "comunicacao": comunicacao,
                    "gravacao": gravacao,
                    "sem_gravacao_prolongada": sem_gravacao_prolongada(cam),
                    "offline_segundos": seg,
                    "offline_aprox": aprox,
                })

            if config.apenas_problemas and not tem_problema:
                continue

            item = {
                "id": str(e.id),
                "nome": e.name,
                "tipo": tipo,
                "maquina": m.name,
                "sem_status": sem_status,
                **_contar(cams),
                "cameras": cameras_lista,
            }
            # Só no painel logado: com estes ids o clique abre a Galeria e Gravações da câmera; o link público fica
            # sem eles (as câmeras ali não são clicáveis)
            if not ctx.publico and galeria_id is not None:
                item["maquina_id"] = str(m.id)
                item["galeria_id"] = str(galeria_id)
            itens.append(item)

    return {"equipamentos": itens}


# ─── Gravadores (CPU, RAM e discos) ────────────────────────────────────
METRICAS_TELEMETRIA = (
    "cpu", "ram", "uptime",
    "disco_uso", "disco_temperatura", "disco_saude", "disco_capacidade", "disco_idade", "disco_smart",
)
MetricaTelemetria = Literal[METRICAS_TELEMETRIA]
# Campos de cada disco que cada métrica de disco mostra
_CAMPOS_DISCO = {
    "disco_uso": ("percent",),
    "disco_temperatura": ("temperature_c",),
    "disco_saude": ("status",),
    "disco_capacidade": ("total_gb", "free_gb"),
    "disco_idade": ("power_on_days",),
    "disco_smart": ("setores_realocados", "setores_pendentes", "setores_incorrigiveis", "erros_crc", "desligamentos_bruscos"),
}


class ConfigTelemetriaEquipamentos(BaseModel):
    model_config = {"extra": "forbid"}
    equipamentos: List[UUID] = Field(default_factory=list, max_length=500)
    apenas_problemas: bool = False
    metricas: List[MetricaTelemetria] = Field(default_factory=list, max_length=9)
    discos: Dict[UUID, List[str]] = Field(default_factory=dict)

    @field_validator("metricas")
    @classmethod
    def _validar_metricas(cls, metricas: List[MetricaTelemetria]) -> List[MetricaTelemetria]:
        return list(dict.fromkeys(metricas))  # sem repetidas, ordem mantida

    @field_validator("discos")
    @classmethod
    def _validar_discos(cls, discos: Dict[UUID, List[str]]) -> Dict[UUID, List[str]]:
        if len(discos) > 500:
            raise ValueError("Número de gravadores em discos não pode exceder 500")
        limpo: Dict[UUID, List[str]] = {}
        for eq_id, nomes in discos.items():
            if len(nomes) > 32:
                raise ValueError(f"Gravador {eq_id} tem mais de 32 discos")
            nomes_unicos = list(dict.fromkeys(
                s for s in ((str(n) if n is not None else "").strip()[:40] for n in nomes) if s
            ))
            if nomes_unicos:
                limpo[eq_id] = nomes_unicos
        return limpo


def construir_telemetria_equipamentos(ctx: ContextoDados, config: ConfigTelemetriaEquipamentos) -> Dict[str, Any]:
    metricas = set(config.metricas) if config.metricas else set(METRICAS_TELEMETRIA)
    campos_disco = [c for metrica, campos in _CAMPOS_DISCO.items() if metrica in metricas for c in campos]
    filtro_ids = set(config.equipamentos) if config.equipamentos else None
    itens = []

    for m in ctx.maquinas:
        for e in equipamentos_ativos(m):
            if filtro_ids is not None and e.id not in filtro_ids:
                continue
            t = telemetria_equipamento_publica(e.last_telemetry_status)
            if t is None:
                continue
            problema = equipamento_tem_problema(t)
            if config.apenas_problemas and not problema:
                continue

            discos_projetados: List[Dict[str, Any]] = []
            if campos_disco:
                escolhidos = set(config.discos.get(e.id) or [])
                discos_projetados = [
                    {"device": d.get("device"), **{c: d.get(c) for c in campos_disco}}
                    for d in t.get("disks") or []
                    if not escolhidos or d.get("device") in escolhidos
                ]

            itens.append({
                "id": str(e.id),
                "nome": e.name,
                "tipo": e.tipo or "NVR",
                "maquina": m.name,
                "atualizado_em": iso(e.updated_at),
                "cpu_percent": t["cpu_percent"] if "cpu" in metricas else None,
                "ram_percent": t["ram_percent"] if "ram" in metricas else None,
                "uptime_seconds": t["uptime_seconds"] if "uptime" in metricas else None,
                "disks": discos_projetados,
                "tem_problema": problema,
            })

    itens.sort(key=lambda item: 0 if item["tem_problema"] else 1)
    return {
        "metricas": [m for m in METRICAS_TELEMETRIA if m in metricas],
        "equipamentos": itens,
    }


# ─── Equipamentos ───────────────────────────────────────────────────────
class ConfigEquipamentos(BaseModel):
    model_config = {"extra": "forbid"}
    tipos: List[str] = Field(default_factory=list, max_length=50)
    maquinas: List[UUID] = Field(default_factory=list, max_length=200)

    @field_validator("tipos")
    @classmethod
    def _validar_tipos(cls, tipos: List[str]) -> List[str]:
        normalizados = []
        for t in tipos:
            t_norm = (t or "").strip().upper()
            if t_norm not in TIPOS_EQUIPAMENTO:
                raise ValueError(f"Tipo de equipamento inválido: {t}")
            normalizados.append(t_norm)
        return normalizados


def construir_equipamentos(ctx: ContextoDados, config: ConfigEquipamentos) -> Dict[str, Any]:
    ultimos = ultimo_backup_por_maquina(ctx)
    tipos_set = set(config.tipos) if config.tipos else None
    itens = []
    for m in filtrar_maquinas(ctx, config.maquinas):
        ultimo = ultimos.get(m.id)
        for e in equipamentos_ativos(m):
            tipo_eq = (e.tipo or "NVR").upper()
            if tipos_set is not None and tipo_eq not in tipos_set:
                continue
            itens.append({
                "id": str(e.id),
                "nome": e.name,
                "tipo": tipo_eq,
                "maquina": m.name,
                "status": status_equipamento(ultimo, e.name),
            })
    return {"equipamentos": itens}


# ─── Texto ──────────────────────────────────────────────────────────────
class ConfigTexto(BaseModel):
    model_config = {"extra": "forbid"}
    texto: str = Field("", max_length=1000)


def construir_texto(ctx: ContextoDados, config: ConfigTexto) -> Dict[str, Any]:
    return {"texto": config.texto}


# ─── Status dos NVRs (pizza) ───────────────────────────────────────────
class ConfigStatusNvr(BaseModel):
    model_config = {"extra": "forbid"}
    equipamentos: List[UUID] = Field(default_factory=list, max_length=500)
    visual: Literal["por_equipamento", "agregado"] = "por_equipamento"


def construir_status_nvr(ctx: ContextoDados, config: ConfigStatusNvr) -> Dict[str, Any]:
    filtro_ids = set(config.equipamentos) if config.equipamentos else None
    itens = []
    for m in ctx.maquinas:
        for e in equipamentos_ativos(m):
            if filtro_ids is not None and e.id not in filtro_ids:
                continue
            c = contar_status_cameras(e)
            if c["total"] == 0:
                continue
            itens.append({"id": str(e.id), "nome": e.name, "tipo": e.tipo or "NVR", "maquina": m.name, **c})

    chaves = ("total", "gravando", "sem_gravacao", "sem_gravacao_prolongada", "nao_verificado", "offline")
    return {
        "visual": config.visual,
        "total": {k: sum(i[k] for i in itens) for k in chaves},
        "equipamentos": itens,
    }


# ─── Antenas Wi-Fi (ANTENA) ─────────────────────────────────────────────
class ConfigAntenas(BaseModel):
    model_config = {"extra": "forbid"}
    equipamentos: List[UUID] = Field(default_factory=list, max_length=200)
    mostrar_latencia: bool = True


def construir_antenas(ctx: ContextoDados, config: ConfigAntenas) -> Dict[str, Any]:
    total = {"total": 0, "online": 0, "offline": 0, "sem_registro": 0, "erro": 0}
    itens = []
    for m, e in equipamentos_do_tipo(ctx, "ANTENA", config.equipamentos):
        dados = antena_publico(e.antena_status, ctx.agora)
        atual = _atualidade(ctx, e.antena_status, LIMITE_ANTENA_DADOS_MIN)
        antenas = (dados or {}).get("antenas") or []
        if not config.mostrar_latencia:
            for a in antenas:
                a.pop("ping_ms", None)
        niveis = [a["nivel"] for a in antenas]
        if dados is None or dados["falha_leitura"] or atual["desatualizado"]:
            niveis.append("atencao")
        for k in total:
            total[k] += (dados or {}).get(k, 0)
        itens.append({
            "id": str(e.id),
            "nome": e.name,
            "maquina": m.name,
            **atual,
            "sem_status": dados is None,
            "falha_leitura": bool(dados and dados["falha_leitura"]),
            "total": (dados or {}).get("total", 0),
            "online": (dados or {}).get("online", 0),
            "nivel": _pior(niveis),
            "antenas": antenas,
        })
    itens.sort(key=lambda x: (ORDEM_NIVEL[x["nivel"]], x["nome"].lower()))
    return {"mostrar_latencia": config.mostrar_latencia, "total": total, "equipamentos": itens}


# ─── OLTs e ONUs (OLT) ──────────────────────────────────────────────────
class ConfigStatusOlt(BaseModel):
    model_config = {"extra": "forbid"}
    equipamentos: List[UUID] = Field(default_factory=list, max_length=200)
    mostrar_pons: bool = True
    mostrar_licenca: bool = True
    mostrar_graficos: bool = True        # pizzas de situação (online x fora) e de qualidade do sinal
    mostrar_onus_problema: bool = True   # lista das ONUs offline ou com sinal ruim/atenção
    mostrar_todas_onus: bool = True      # lista de todas as ONUs com nome e sinal (aberta por um botão no widget)


def _licenca_publica(config_extra: Any) -> Optional[Dict[str, Any]]:
    """Fim e dias restantes da licença da UNM2000, com o nível (vencida = crítico)."""
    from services.licenca_unm import licenca_da_config

    lic = licenca_da_config(config_extra)
    if not lic:
        return None
    dias = lic["dias_restantes"]
    return {
        "fim": lic["fim"],
        "dias_restantes": dias,
        "nivel": "critico" if dias < 0 else "atencao" if dias <= LIMIAR_LICENCA_ATENCAO_DIAS else "ok",
    }


def construir_status_olt(ctx: ContextoDados, config: ConfigStatusOlt) -> Dict[str, Any]:
    modo = "todas" if config.mostrar_todas_onus else "problema" if config.mostrar_onus_problema else "nenhuma"
    total = {k: 0 for k in CHAVES_CONTAGEM_ONU}
    itens = []
    for m, e in equipamentos_do_tipo(ctx, "OLT", config.equipamentos):
        olts = olt_publico(e.olt_status, e.name, modo, ruim_pela_onu=True)
        if not config.mostrar_pons:
            for o in olts:
                o["pons"] = []
        atual = _atualidade(ctx, e.olt_status, LIMITE_OLT_DADOS_MIN)
        licenca = _licenca_publica(e.config_extra) if config.mostrar_licenca else None
        niveis = [o["nivel"] for o in olts]
        if licenca:
            niveis.append(licenca["nivel"])
        if not olts or atual["desatualizado"]:
            niveis.append("atencao")
        for o in olts:
            for k in total:
                total[k] += o["totais"][k]
        itens.append({
            "id": str(e.id),
            "nome": e.name,
            "maquina": m.name,
            **atual,
            "sem_status": not isinstance(e.olt_status, dict),
            "licenca": licenca,
            "nivel": _pior(niveis),
            "olts": olts,
        })
    itens.sort(key=lambda x: (ORDEM_NIVEL[x["nivel"]], x["nome"].lower()))
    return {
        "mostrar_graficos": config.mostrar_graficos,
        "mostrar_onus_problema": config.mostrar_onus_problema,
        "mostrar_todas_onus": config.mostrar_todas_onus,
        "total": total,
        "equipamentos": itens,
    }


# ─── Centrais de alarme (DEFENSE) ───────────────────────────────────────
class ConfigAlarmesDefense(BaseModel):
    model_config = {"extra": "forbid"}
    equipamentos: List[UUID] = Field(default_factory=list, max_length=200)
    mostrar_particoes: bool = True
    mostrar_incendio: bool = True


def construir_alarmes_defense(ctx: ContextoDados, config: ConfigAlarmesDefense) -> Dict[str, Any]:
    total = {"centrais": 0, "desconectadas": 0, "disparos": 0}
    itens = []
    for m, e in equipamentos_do_tipo(ctx, "DEFENSE", config.equipamentos):
        dados = alarme_publico(e.last_alarm_status, ctx.publico)
        atual = _atualidade(ctx, e.last_alarm_status, LIMITE_ALARME_DADOS_MIN)
        centrais = (dados or {}).get("centrais") or []
        if not config.mostrar_particoes:
            for c in centrais:
                c["particoes"] = []
        niveis = [c["nivel"] for c in centrais]
        if dados is None or dados["falha_leitura"] or atual["desatualizado"]:
            niveis.append("atencao")
        if dados:
            for k in total:
                total[k] += dados["totais"][k]
        itens.append({
            "id": str(e.id),
            "nome": e.name,
            "maquina": m.name,
            **atual,
            "sem_status": dados is None,
            "falha_leitura": bool(dados and dados["falha_leitura"]),
            "nivel": _pior(niveis),
            "centrais": centrais,
            "incendio": (dados or {}).get("incendio", []) if config.mostrar_incendio else [],
        })
    itens.sort(key=lambda x: (ORDEM_NIVEL[x["nivel"]], x["nome"].lower()))
    return {"mostra_armada": not ctx.publico, "total": total, "equipamentos": itens}


# ─── HikCentral ─────────────────────────────────────────────────────────
class ConfigHikCentral(BaseModel):
    model_config = {"extra": "forbid"}
    equipamentos: List[UUID] = Field(default_factory=list, max_length=200)
    mostrar_alarmes: bool = True
    mostrar_saude: bool = True
    mostrar_disponibilidade: bool = True
    mostrar_backup_licenca: bool = True  # nunca sai no link público


def construir_status_hikcentral(ctx: ContextoDados, config: ConfigHikCentral) -> Dict[str, Any]:
    ligadas = {"alarmes": config.mostrar_alarmes, "saude": config.mostrar_saude,
               "disponibilidade": config.mostrar_disponibilidade, "backup": config.mostrar_backup_licenca}
    total = {"equipamentos": 0, "alarmes": 0, "sem_confirmar": 0, "cameras": 0, "cameras_offline": 0}
    itens = []
    for m, e in equipamentos_do_tipo(ctx, "HIKCENTRAL", config.equipamentos):
        # sem a leitura ligada o equipamento só faz backup: não há o que mostrar
        if not (e.config_extra or {}).get("ler_api"):
            continue
        dados = hikcentral_publico(e.hikcentral_status, ctx.publico, ctx.agora)
        atual = _atualidade(ctx, e.hikcentral_status, LIMITE_HIKCENTRAL_DADOS_MIN)
        total["equipamentos"] += 1
        if dados:
            if not config.mostrar_alarmes:
                dados["alarmes"] = None
            if not config.mostrar_saude:
                dados.update(gravadores=[], cameras=None, servidor=None, entradas_alarme=None)
            if not config.mostrar_disponibilidade:
                dados["disponibilidade"] = None
            if not config.mostrar_backup_licenca:
                for chave in ("backup", "licenca"):
                    dados.pop(chave, None)
            dados["problemas"] = [p for p in dados["problemas"] if ligadas.get(p["area"], True)]
            if dados["alarmes"]:
                total["alarmes"] += dados["alarmes"]["total"]
                total["sem_confirmar"] += dados["alarmes"]["sem_confirmar"]
            if dados["cameras"]:
                total["cameras"] += dados["cameras"]["total"]
                total["cameras_offline"] += dados["cameras"]["offline"]
        niveis = [p["nivel"] for p in (dados or {}).get("problemas", [])]
        if dados is None or atual["desatualizado"]:
            niveis.append("atencao")
        itens.append({
            **(dados or {}),
            "id": str(e.id),
            "nome": e.name,
            "maquina": m.name,
            **atual,
            "sem_status": dados is None,
            "nivel": _pior(niveis),
        })
    itens.sort(key=lambda x: (ORDEM_NIVEL[x["nivel"]], x["nome"].lower()))
    return {"publico": ctx.publico, "total": total, "equipamentos": itens}


# ─── PABX (Issabel) ─────────────────────────────────────────────────────
class ConfigPabx(BaseModel):
    model_config = {"extra": "forbid"}
    equipamentos: List[UUID] = Field(default_factory=list, max_length=200)
    mostrar_ramais: bool = True
    mostrar_filas: bool = True


def construir_pabx(ctx: ContextoDados, config: ConfigPabx) -> Dict[str, Any]:
    total = {"ramais_total": 0, "ramais_online": 0, "troncos_total": 0, "troncos_online": 0}
    itens = []
    for m, e in equipamentos_do_tipo(ctx, "PABX", config.equipamentos):
        # com o monitoramento desligado o PABX só faz backup: não há o que mostrar
        if not servico_pabx.monitorado(e.config_extra):
            continue
        dados = pabx_publico(e.pabx_status, servico_pabx.sem_aviso(e.config_extra), ctx.agora)
        atual = _atualidade(ctx, e.pabx_status, LIMITE_PABX_DADOS_MIN)
        niveis = []
        if dados:
            niveis = [x["nivel"] for x in dados["ramais"] + dados["troncos"]]
            if dados["telefonia_parada"]:
                niveis.append("critico")
            if dados["registros_fora"] or dados["falha_leitura"]:
                niveis.append("atencao")
            for chave in total:
                total[chave] += dados[chave]
            if not config.mostrar_ramais:
                dados["ramais"] = []
            if not config.mostrar_filas:
                dados["filas"] = []
        if dados is None or atual["desatualizado"]:
            niveis.append("atencao")
        itens.append({
            **(dados or {}),
            "id": str(e.id),
            "nome": e.name,
            "maquina": m.name,
            **atual,
            "sem_status": dados is None,
            "nivel": _pior(niveis),
        })
    itens.sort(key=lambda x: (ORDEM_NIVEL[x["nivel"]], x["nome"].lower()))
    return {"mostrar_ramais": config.mostrar_ramais, "total": total, "equipamentos": itens}


# ─── Registro dos tipos de widget ──────────────────────────────────────────
# Tamanhos na grade do schema 3 (24 colunas, linhas de 31 px)
registrar(TipoWidget(
    tipo="resumo",
    rotulo="Resumo",
    descricao="Visão geral de máquinas, backups e câmeras do cliente",
    config_model=ConfigResumo,
    largura_padrao=24,
    altura_padrao=6,
    construir=construir_resumo,
))

registrar(TipoWidget(
    tipo="saude_servidor",
    rotulo="Saúde do servidor",
    descricao="Medidores de CPU, RAM, disco, rede e GPU das máquinas",
    config_model=ConfigSaudeServidor,
    largura_padrao=24,
    altura_padrao=18,
    construir=construir_saude_servidor,
))

registrar(TipoWidget(
    tipo="status_backups",
    rotulo="Status dos backups",
    descricao="Último status de backup por máquina e por equipamento",
    config_model=ConfigStatusBackups,
    largura_padrao=12,
    altura_padrao=12,
    construir=construir_status_backups,
))

registrar(TipoWidget(
    tipo="historico_backups",
    rotulo="Histórico de backups",
    descricao="Histórico de execuções com taxa de sucesso e duração",
    config_model=ConfigHistoricoBackups,
    largura_padrao=12,
    altura_padrao=12,
    construir=construir_historico_backups,
))

registrar(TipoWidget(
    tipo="cameras",
    rotulo="Câmeras e gravação",
    descricao="Status de comunicação e gravação das câmeras",
    config_model=ConfigCameras,
    largura_padrao=12,
    altura_padrao=12,
    construir=construir_cameras,
))

registrar(TipoWidget(
    tipo="telemetria_equipamentos",
    rotulo="Gravadores (CPU, RAM e discos)",
    descricao="Telemetria dos gravadores (NVR/DVR) personalizável: escolha CPU, memória, tempo ligado e, por disco, uso, temperatura, saúde, capacidade e idade",
    config_model=ConfigTelemetriaEquipamentos,
    largura_padrao=12,
    altura_padrao=12,
    construir=construir_telemetria_equipamentos,
))

registrar(TipoWidget(
    tipo="equipamentos",
    rotulo="Equipamentos",
    descricao="Lista de equipamentos cadastrados por tipo",
    config_model=ConfigEquipamentos,
    largura_padrao=12,
    altura_padrao=12,
    construir=construir_equipamentos,
))

registrar(TipoWidget(
    tipo="texto",
    rotulo="Texto",
    descricao="Bloco de texto livre ou aviso institucional",
    config_model=ConfigTexto,
    largura_padrao=8,
    altura_padrao=6,
    construir=construir_texto,
))

registrar(TipoWidget(
    tipo="status_nvr",
    rotulo="Status dos NVRs (pizza)",
    descricao="Gráfico de pizza com a situação das câmeras de cada NVR: gravando, sem gravação hoje, sem gravação há 5+ dias, offline e não verificado",
    config_model=ConfigStatusNvr,
    largura_padrao=12,
    altura_padrao=16,
    construir=construir_status_nvr,
))

registrar(TipoWidget(
    tipo="antenas",
    rotulo="Antenas Wi-Fi",
    descricao="Antenas online e fora do ar (com há quanto tempo), problemas primeiro",
    config_model=ConfigAntenas,
    largura_padrao=12,
    altura_padrao=12,
    construir=construir_antenas,
))

registrar(TipoWidget(
    tipo="status_olt",
    rotulo="OLTs e ONUs",
    descricao="ONUs online e fora do ar, qualidade do sinal medido na ONU, lista de ONUs com nome e sinal, PONs com problema e licença da UNM2000",
    config_model=ConfigStatusOlt,
    largura_padrao=12,
    altura_padrao=14,
    construir=construir_status_olt,
))

registrar(TipoWidget(
    tipo="alarmes_defense",
    rotulo="Centrais de alarme",
    descricao="Disparos, centrais desconectadas e partições das centrais de alarme do Defense",
    config_model=ConfigAlarmesDefense,
    largura_padrao=12,
    altura_padrao=12,
    construir=construir_alarmes_defense,
))

registrar(TipoWidget(
    tipo="status_hikcentral",
    rotulo="HikCentral",
    descricao="Alarmes, gravadores, câmeras, disponibilidade e (fora do link público) backup e licença do HikCentral",
    config_model=ConfigHikCentral,
    largura_padrao=12,
    altura_padrao=16,
    construir=construir_status_hikcentral,
))

registrar(TipoWidget(
    tipo="status_pabx",
    rotulo="PABX (telefonia)",
    descricao="Ramais online/offline, troncos (linhas) e filas de atendimento do PABX Issabel",
    config_model=ConfigPabx,
    largura_padrao=12,
    altura_padrao=14,
    construir=construir_pabx,
))


# ─── Seções dos Clientes/Setores (ONUs, câmeras, antenas... escolhidas) ─────
class ConfigSecao(BaseModel):
    model_config = {"extra": "forbid"}
    secoes: List[UUID] = Field(default_factory=list, max_length=500)  # Secao.id; vazio = todas do escopo
    # problemas = a lista mostra só os em atenção ou com problema (a contagem no topo continua de todos); padrão desde
    # 22/12/2026, a pedido do usuário; todos = a lista inteira
    mostrar: Literal["problemas", "todos"] = "problemas"

    @model_validator(mode="before")
    @classmethod
    def _uma_secao_so(cls, dados: Any) -> Any:
        """Até 28/12/2026 o componente mostrava uma seção só (`secao`): os layouts salvos assim continuam valendo."""
        if isinstance(dados, dict) and "secao" in dados:
            dados = dict(dados)
            antiga = dados.pop("secao")
            if antiga and not dados.get("secoes"):
                dados["secoes"] = [antiga]
        return dados


def construir_secao(ctx: ContextoDados, config: ConfigSecao) -> Dict[str, Any]:
    """Contagem e lista dos objetos das seções escolhidas (nenhuma = todas). Só valem as seções do escopo do dashboard
    (o Cliente ou as máquinas que o usuário vê): as de fora, ou apagadas, são ignoradas."""
    from services.secoes import montar_secao, secoes_das_maquinas

    escolhidas = set(config.secoes)
    secoes = [(s, objetos) for s, objetos in secoes_das_maquinas(ctx.db, ctx.maquinas)
              if not escolhidas or s.id in escolhidas]
    if not secoes:
        return {"nao_encontrada": True} if escolhidas else {"vazia": True}
    clientes = {} if ctx.customer else {m.customer_id: m.customer.name for m in ctx.maquinas if m.customer}
    lidos: Dict[Any, Any] = {}
    return {"secoes": [
        {**montar_secao(s, objetos, ctx.agora, ctx.publico, config.mostrar == "problemas", lidos),
         "cliente": clientes.get(s.customer_id)}  # só na Visão Geral, que junta vários Clientes
        for s, objetos in secoes
    ]}


registrar(TipoWidget(
    tipo="secao",
    rotulo="Seções",
    descricao="As seções criadas na tela Seções (ex.: as ONUs e câmeras do Bloco A): contagem e lista dos objetos, cada um com o estado",
    config_model=ConfigSecao,
    largura_padrao=8,
    altura_padrao=12,
    construir=construir_secao,
))


# ─── Blocos próprios da Visão Geral ─────────────────────────────────────
# A tela desenha estes com /stats e /machines (atualizados a cada 10 s); aqui só se valida o que fica salvo.
class ConfigVisaoSimples(BaseModel):
    model_config = {"extra": "forbid"}


class ConfigVisaoMaquina(BaseModel):
    """Um box por máquina: cada uma é um componente solto na grade."""
    model_config = {"extra": "forbid"}
    maquina: UUID
    # normal = box com os medidores; compacto = pequeno, para muitos Clientes; linha = uma máquina por linha
    estilo: Literal["normal", "compacto", "linha"] = "normal"


def construir_bloco_da_tela(ctx: ContextoDados, config: BaseModel) -> Dict[str, Any]:
    return {}


for _tipo, _rotulo, _descricao, _modelo, _altura in (
    ("visao_numeros", "Números de hoje", "Clientes, máquinas online e backups de hoje", ConfigVisaoSimples, 5),
    ("visao_sem_backup", "Sem backup", "Máquinas sem o backup do último horário agendado", ConfigVisaoSimples, 8),
    ("visao_maquinas", "Lista de máquinas", "Todas as máquinas em tabela, com os problemas primeiro", ConfigVisaoSimples, 12),
    ("visao_notificacoes", "Notificações abertas", "Alertas ainda não resolvidos, os mais recentes primeiro", ConfigVisaoSimples, 8),
    ("visao_maquina", "Máquina", "O box de uma máquina, com a saúde dela", ConfigVisaoMaquina, 15),
):
    registrar(TipoWidget(
        tipo=_tipo,
        rotulo=_rotulo,
        descricao=_descricao,
        config_model=_modelo,
        largura_padrao=6 if _tipo == "visao_maquina" else 24,
        altura_padrao=_altura,
        construir=construir_bloco_da_tela,
        so_visao_geral=True,
    ))
