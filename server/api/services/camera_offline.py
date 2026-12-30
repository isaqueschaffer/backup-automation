"""
Serviço para cálculo e persistência do tempo em que câmeras permanecem offline.
Funções puras sem I/O e sem acesso a banco de dados.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

from services.datas import FORMATO_STATUS as FORMATO_DATA  # `offline_desde`: texto UTC naive (REGRA-001)


def formatar_offline_ha(segundos: int, aprox: bool = False) -> str:
    """Formata o tempo em que a câmera está offline para exibição legível (ex.: 'há 3h', 'há 5 dias')."""
    s = max(0, int(segundos))
    if s < 60:
        texto = "há menos de 1 min"
    elif s < 3600:
        texto = f"há {s // 60} min"
    elif s < 86400:
        texto = f"há {s // 3600}h"
    else:
        d = s // 86400
        texto = "há 1 dia" if d == 1 else f"há {d} dias"

    if aprox and texto.startswith("há "):
        texto = "há mais de " + texto[3:]

    return texto


def _canal_chave(valor: Any) -> Any:
    """Normaliza o identificador de canal para int ou string."""
    if valor is None:
        return None
    try:
        return int(valor)
    except (ValueError, TypeError):
        pass
    try:
        # Trata GUID Motorola "{0000000N-0000-...}"
        limpo = str(valor).strip("{}")
        primeira_parte = limpo.split("-")[0]
        return int(primeira_parte, 16)
    except (ValueError, TypeError, IndexError, AttributeError):
        pass
    return str(valor)


def chave_camera(st: dict, por_nome: bool) -> Any:
    """Gera chave de pareamento para uma câmera (nome em minúsculas ou canal normalizado)."""
    if not isinstance(st, dict):
        return None
    if por_nome:
        nome = (st.get("nome") or "").strip().lower()
        return nome if nome else None
    return _canal_chave(st.get("canal"))


def comunicacao_camera(st: dict) -> Optional[str]:
    """Extrai o status de comunicação da câmera ('ONLINE', 'OFFLINE' ou None)."""
    if not isinstance(st, dict):
        return None
    com = st.get("status_comunicacao")
    if com is not None:
        return str(com)
    online = st.get("online")
    if online is True:
        return "ONLINE"
    if online is False:
        return "OFFLINE"
    return None


def _limpar_offline(destino: dict) -> None:
    destino.pop("offline_desde", None)
    destino.pop("offline_desde_aprox", None)


def _herdar_offline_desde(destino: dict, anterior: Optional[dict]) -> bool:
    """Copia `offline_desde` (e a marca de aproximado) do registro anterior. False se ele não tinha a data."""
    desde = anterior.get("offline_desde") if anterior else None
    if not (isinstance(desde, str) and desde.strip()):
        return False
    destino["offline_desde"] = desde
    if anterior.get("offline_desde_aprox"):
        destino["offline_desde_aprox"] = True
    else:
        destino.pop("offline_desde_aprox", None)
    return True


def _marcar_offline(destino: dict, anterior: Optional[dict], agora: datetime) -> None:
    """Câmera offline agora: mantém a data de início da queda ou começa a contar."""
    if _herdar_offline_desde(destino, anterior):
        return
    if anterior is not None and comunicacao_camera(anterior) == "OFFLINE":
        # Já estava offline antes de existir `offline_desde`: conta 1 dia, marcado como aproximado
        destino["offline_desde"] = (agora - timedelta(days=1)).strftime(FORMATO_DATA)
        destino["offline_desde_aprox"] = True
    else:
        # Câmera nova ou que estava ONLINE/desconhecida
        destino["offline_desde"] = agora.strftime(FORMATO_DATA)
        destino.pop("offline_desde_aprox", None)


def aplicar_presenca(
    anterior: Optional[List[Any]],
    novo: Optional[List[Any]],
    agora: datetime,
    por_nome: bool = False,
) -> List[Any]:
    """Preserva e atualiza o histórico de quando a câmera ficou offline no relatório de backup."""
    if novo is None:
        return []

    mapa_antigos: Dict[Any, dict] = {}
    for item in (anterior or []):
        if isinstance(item, dict):
            k = chave_camera(item, por_nome)
            if k is not None:
                mapa_antigos[k] = item

    saida: List[Any] = []
    for st in novo:
        if not isinstance(st, dict):
            saida.append(st)
            continue

        copia = dict(st)
        com = comunicacao_camera(copia)
        k = chave_camera(copia, por_nome)
        ant = mapa_antigos.get(k) if k is not None else None

        if com == "ONLINE":
            _limpar_offline(copia)
        elif com == "OFFLINE":
            _marcar_offline(copia, ant, agora)
        else:
            # Estado incerto (None, "ERRO_COMUNICACAO", "DESCONHECIDO"...): não zera contagem
            _herdar_offline_desde(copia, ant)

        saida.append(copia)

    return saida


def atualizar_presenca(
    anterior: Optional[List[Any]],
    leituras: Optional[List[Any]],
    agora: datetime,
    por_nome: bool = False,
) -> Tuple[List[Any], int]:
    """Atualiza a presença online/offline das câmeras a partir das leituras periódicas do agente."""
    mapa_leituras: Dict[Any, dict] = {}
    for l in (leituras or []):
        if isinstance(l, dict) and isinstance(l.get("online"), bool):
            k = chave_camera(l, por_nome)
            if k is not None:
                mapa_leituras[k] = l

    nova_lista: List[Any] = []
    qtd_atualizadas = 0

    for item in (anterior or []):
        if not isinstance(item, dict):
            nova_lista.append(item)
            continue

        entrada = dict(item)
        k = chave_camera(entrada, por_nome)
        if k is not None and k in mapa_leituras:
            leitura = mapa_leituras[k]
            is_online = leitura["online"]
            entrada["status_comunicacao"] = "ONLINE" if is_online else "OFFLINE"
            entrada["online"] = is_online

            if is_online:
                _limpar_offline(entrada)
            else:
                _marcar_offline(entrada, item, agora)

            qtd_atualizadas += 1

        nova_lista.append(entrada)

    return nova_lista, qtd_atualizadas


def segundos_offline(st: dict, agora: datetime) -> Tuple[Optional[int], bool]:
    """Calcula quantos segundos a câmera está offline e se a contagem é aproximada."""
    if not isinstance(st, dict):
        return None, False

    offline_desde = st.get("offline_desde")
    if not offline_desde or not isinstance(offline_desde, str):
        return None, False

    try:
        dt = datetime.strptime(offline_desde, FORMATO_DATA)
    except (ValueError, TypeError):
        return None, False

    if comunicacao_camera(st) != "ONLINE":
        seg = max(0, int((agora - dt).total_seconds()))
        aprox = bool(st.get("offline_desde_aprox"))
        return seg, aprox

    return None, False


def opcoes_cameras_sem_fotos() -> tuple:
    """Opções de consulta de NVR que trazem as câmeras (`cameras_status`) numa consulta só e SEM as fotos de
    referência e da noite (base64 de centenas de kB cada). Para listas e verificações que não mostram a foto;
    se alguém ler a foto depois, ela vem sob demanda daquela câmera."""
    from sqlalchemy.orm import selectinload

    from models import NVR, NVRCamera

    return (
        selectinload(NVR.cameras_status).defer(NVRCamera.perfect_image_base64).defer(NVRCamera.night_image_base64),
    )


def cameras_sem_fotos(nvr) -> list:
    """As câmeras de um equipamento SEM trazer as fotos do banco, no lugar de `nvr.cameras_status` (que traz a de
    referência e a da noite de todas: 98 MB numa máquina de produção em 30/12/2026, a cada GET /agent/config).
    Deixa a lista em `nvr.cameras_status`, então quem ler a relação depois também não busca as fotos; ler a foto de
    uma câmera busca só a dela. Objeto fora de uma sessão, ou relação já carregada: devolve o que ele já tem."""
    from sqlalchemy import inspect
    from sqlalchemy.orm import defer
    from sqlalchemy.orm.attributes import set_committed_value

    from models import NVRCamera

    estado = inspect(nvr, raiseerr=False)
    if estado is None or not estado.persistent or "cameras_status" not in estado.unloaded:
        return list(getattr(nvr, "cameras_status", None) or [])
    cameras = (
        estado.session.query(NVRCamera)
        .options(defer(NVRCamera.perfect_image_base64), defer(NVRCamera.night_image_base64))
        .filter(NVRCamera.nvr_id == nvr.id)
        .all()
    )
    set_committed_value(nvr, "cameras_status", cameras)
    return list(cameras)


def ids_com_foto_de_referencia(nvr, cameras: list) -> set:
    """Ids das câmeras que têm a foto de referência do dia. Quem responde é o banco, sem carregar as fotos."""
    from sqlalchemy import inspect

    from models import NVRCamera

    estado = inspect(nvr, raiseerr=False)
    if estado is None or not estado.persistent:
        return {c.id for c in cameras if c.perfect_image_base64 is not None}
    consulta = estado.session.query(NVRCamera.id).filter(
        NVRCamera.nvr_id == nvr.id, NVRCamera.perfect_image_base64.isnot(None))
    return {i for (i,) in consulta.all()}
