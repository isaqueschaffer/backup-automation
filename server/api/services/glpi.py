"""Cliente da API v2 do GLPI (helpdesk da Trilan): entidades e chamados.

Login OAuth2 com o grant "password" (cliente OAuth + usuário GLPI_USUARIO), configurado pelas variáveis GLPI_* do
`config.py`. O token (1 h) fica em memória e é renovado sozinho; uma resposta 401 força um token novo e repete o
pedido uma vez. Datas do GLPI chegam com fuso (-03:00) e saem daqui em UTC sem fuso (REGRA-001).
"""
import html
import logging
import threading
import time
from datetime import datetime
from typing import Any, Optional

import requests

from config import settings
from services.datas import para_utc_naive

logger = logging.getLogger(__name__)

TIMEOUT_S = 20
_MARGEM_TOKEN_S = 60  # renova o token um minuto antes de vencer
_LIMITE_ENTIDADES = 1000
# O GLPI fica atrás do Cloudflare, que barra o User-Agent padrão do requests ("python-requests") com 403
USER_AGENT = "TrilanBackups/1.0"

# Status do chamado no GLPI: 1 novo, 10 aprovação, 2/3 em atendimento, 4 pendente (abertos); 5 solucionado, 6 fechado
STATUS_ABERTOS = (1, 10, 2, 3, 4)
# Tipo do chamado no GLPI
TIPOS_CHAMADO = {"INCIDENTE": 1, "REQUISICAO": 2}


class GlpiNaoConfigurado(Exception):
    """Faltam variáveis GLPI_* no ambiente."""


class GlpiErro(Exception):
    """O GLPI não respondeu ou recusou o pedido (mensagem pronta para o usuário)."""


_trava = threading.Lock()
_token: dict = {"valor": None, "vence_em": 0.0}


def configurado() -> bool:
    return all((settings.GLPI_URL, settings.GLPI_CLIENT_ID, settings.GLPI_CLIENT_SECRET,
                settings.GLPI_USUARIO, settings.GLPI_SENHA))


def _base() -> str:
    return settings.GLPI_URL.rstrip("/")


def link_chamado(chamado_id: int) -> str:
    """Endereço do chamado na tela do GLPI."""
    return f"{_base()}/front/ticket.form.php?id={chamado_id}"


def _novo_token() -> str:
    try:
        r = requests.post(
            f"{_base()}/api.php/token",
            data={
                "grant_type": "password",
                "client_id": settings.GLPI_CLIENT_ID,
                "client_secret": settings.GLPI_CLIENT_SECRET,
                "username": settings.GLPI_USUARIO,
                "password": settings.GLPI_SENHA,
                "scope": "api",
            },
            headers={"User-Agent": USER_AGENT},
            timeout=TIMEOUT_S,
        )
    except requests.RequestException as e:
        logger.warning("GLPI: falha ao pedir token: %s", type(e).__name__)
        raise GlpiErro("Não foi possível falar com o GLPI. Tente de novo em instantes.") from e
    if r.status_code != 200:
        logger.warning("GLPI: token recusado (HTTP %s)", r.status_code)
        raise GlpiErro("O GLPI recusou o login da integração. Confira o usuário e a senha nas variáveis GLPI_*.")
    dados = r.json()
    _token["valor"] = dados["access_token"]
    _token["vence_em"] = time.monotonic() + float(dados.get("expires_in") or 3600) - _MARGEM_TOKEN_S
    return _token["valor"]


def _token_atual(renovar: bool = False) -> str:
    with _trava:
        if renovar or not _token["valor"] or time.monotonic() >= _token["vence_em"]:
            return _novo_token()
        return _token["valor"]


def _pedir(metodo: str, caminho: str, params: Optional[dict] = None, corpo: Optional[dict] = None,
           entidade_id: Optional[int] = None) -> Any:
    """Pedido à API v2 (caminho a partir de /api.php/v2). Repete uma vez com token novo se vier 401 (o GLPI recusa
    o 401 antes de processar, então repetir um POST não duplica nada). `entidade_id` vai no cabeçalho GLPI-Entity:
    é ele que define a entidade de um chamado novo (o campo `entity` do corpo é só leitura)."""
    if not configurado():
        raise GlpiNaoConfigurado()
    url = f"{_base()}/api.php/v2{caminho}"
    for tentativa in range(2):
        token = _token_atual(renovar=tentativa > 0)
        cabecalhos = {"Authorization": f"Bearer {token}", "Accept": "application/json", "User-Agent": USER_AGENT}
        if entidade_id is not None:
            cabecalhos["GLPI-Entity"] = str(int(entidade_id))
            cabecalhos["GLPI-Entity-Recursive"] = "false"
        try:
            r = requests.request(metodo, url, params=params, json=corpo, headers=cabecalhos, timeout=TIMEOUT_S)
        except requests.RequestException as e:
            logger.warning("GLPI: falha em %s %s: %s", metodo, caminho, type(e).__name__)
            raise GlpiErro("Não foi possível falar com o GLPI. Tente de novo em instantes.") from e
        if r.status_code == 401 and tentativa == 0:
            continue
        if r.status_code in (200, 201, 206):  # 206 = página de uma lista maior
            return r.json()
        if r.status_code == 404:
            raise GlpiErro("Registro não encontrado no GLPI (ou o usuário da integração não tem acesso a ele).")
        if r.status_code == 403:
            raise GlpiErro("O usuário da integração não tem permissão no GLPI para isso.")
        logger.warning("GLPI: %s %s respondeu HTTP %s", metodo, caminho, r.status_code)
        raise GlpiErro(f"O GLPI respondeu com erro (HTTP {r.status_code}).")
    raise GlpiErro("O GLPI recusou o login da integração. Confira o usuário e a senha nas variáveis GLPI_*.")


def _get(caminho: str, params: Optional[dict] = None) -> Any:
    return _pedir("GET", caminho, params=params)


def _data(texto: Any) -> Optional[datetime]:
    if not texto:
        return None
    try:
        return para_utc_naive(datetime.fromisoformat(str(texto)))
    except ValueError:
        return None


def _nome(item: Any) -> Optional[str]:
    return item.get("name") if isinstance(item, dict) else None


def listar_entidades() -> list:
    """Entidades que o usuário da integração enxerga, em ordem de nome completo."""
    itens = _get("/Administration/Entity", {"limit": _LIMITE_ENTIDADES})
    entidades = [
        {"id": e["id"], "nome": e.get("name") or "", "nome_completo": e.get("completename") or e.get("name") or ""}
        for e in itens if isinstance(e, dict) and "id" in e
    ]
    return sorted(entidades, key=lambda e: e["nome_completo"].lower())


def obter_entidade(entidade_id: int) -> dict:
    """Uma entidade pelo id (GlpiErro se não existir ou não for visível)."""
    e = _get(f"/Administration/Entity/{int(entidade_id)}")
    return {"id": e["id"], "nome": e.get("name") or "", "nome_completo": e.get("completename") or e.get("name") or ""}


def _resumo_chamado(t: dict) -> dict:
    equipe = t.get("team") or []
    tecnicos = [m.get("display_name") or m.get("name") for m in equipe
                if m.get("role") == "assigned" and "/user." in (m.get("href") or "")]
    grupos = [m.get("display_name") or m.get("name") for m in equipe
              if m.get("role") == "assigned" and "/group." in (m.get("href") or "")]
    requerentes = [m.get("display_name") or m.get("name") for m in equipe if m.get("role") == "requester"]
    status = t.get("status") or {}
    return {
        "id": t["id"],
        "titulo": t.get("name") or "",
        "status_id": status.get("id"),
        "status": status.get("name") or "",
        "aberto": status.get("id") in STATUS_ABERTOS,
        "prioridade": t.get("priority"),
        "categoria": _nome(t.get("category")),
        "entidade": _nome(t.get("entity")),
        "aberto_em": _data(t.get("date") or t.get("date_creation")),
        "atualizado_em": _data(t.get("date_mod")),
        "solucionado_em": _data(t.get("date_solve")),
        "fechado_em": _data(t.get("date_close")),
        "tecnicos": [x for x in tecnicos if x],
        "grupos": [x for x in grupos if x],
        "requerentes": [x for x in requerentes if x],
        "link": link_chamado(t["id"]),
    }


def listar_chamados(entidade_id: int, limite: int = 50, so_abertos: bool = False) -> list:
    """Chamados da entidade (só dela, sem as entidades filhas), do mais novo para o mais antigo."""
    filtro = f"entity.id=={int(entidade_id)}"
    if so_abertos:
        filtro += ";status.id=in=(" + ",".join(str(s) for s in STATUS_ABERTOS) + ")"
    itens = _get("/Assistance/Ticket", {"filter": filtro, "sort": "date_creation:desc", "limit": int(limite)})
    return [_resumo_chamado(t) for t in itens if isinstance(t, dict) and "id" in t]


def listar_categorias() -> list:
    """Categorias de chamado. Sem permissão para ler a lista do GLPI (perfil técnico), usa as que aparecem nos
    últimos chamados."""
    try:
        itens = _get("/Dropdowns/ITILCategory", {"limit": 500})
        cats = {c["id"]: c.get("completename") or c.get("name") or "" for c in itens if isinstance(c, dict) and "id" in c}
    except GlpiErro:
        itens = _get("/Assistance/Ticket", {"sort": "date_creation:desc", "limit": 200})
        cats = {}
        for t in itens:
            c = t.get("category") if isinstance(t, dict) else None
            if isinstance(c, dict) and c.get("id"):
                cats[c["id"]] = c.get("name") or ""
    return sorted(({"id": i, "nome": n} for i, n in cats.items() if n), key=lambda c: c["nome"].lower())


def _html(texto: str) -> str:
    """Texto simples para o HTML do conteúdo do chamado (escapado; uma linha vira um parágrafo)."""
    linhas = [html.escape(l) for l in (texto or "").splitlines()]
    return "".join(f"<p>{l}</p>" if l.strip() else "<p>&nbsp;</p>" for l in linhas) or "<p></p>"


def criar_chamado(entidade_id: int, titulo: str, descricao: str, tipo: str = "INCIDENTE", urgencia: int = 3,
                  categoria_id: Optional[int] = None) -> dict:
    """Abre um chamado na entidade (requerente = usuário da integração). Devolve {id, link}."""
    corpo: dict = {
        "name": titulo.strip(),
        "content": _html(descricao),
        "type": TIPOS_CHAMADO.get(tipo, 1),
        "urgency": int(urgencia),
    }
    if categoria_id:
        corpo["category"] = {"id": int(categoria_id)}
    r = _pedir("POST", "/Assistance/Ticket", corpo=corpo, entidade_id=entidade_id)
    chamado_id = int(r["id"])
    return {"id": chamado_id, "link": link_chamado(chamado_id)}


def sugerir_chamado(cliente: str, problemas: list, maquina: Optional[str] = None) -> dict:
    """Título e descrição sugeridos para o chamado, a partir dos problemas que o painel enxerga agora
    (formato de services/consultas.problemas_das_maquinas). Quem abre revisa antes de enviar."""
    alvo = f"{cliente} - {maquina}" if maquina else cliente
    if not problemas:
        return {"titulo": alvo, "descricao": ""}
    titulo = f"{alvo}: {problemas[0]['problema']}"
    if len(problemas) > 1:
        titulo += f" (+{len(problemas) - 1})"
    linhas = ["Problemas vistos no painel Trilan Backups:"]
    for p in problemas:
        onde = " > ".join(x for x in (p.get("maquina"), p.get("equipamento")) if x)
        linhas.append(f"- {onde}: {p['problema']}" if onde else f"- {p['problema']}")
    return {"titulo": titulo[:250], "descricao": "\n".join(linhas)}
