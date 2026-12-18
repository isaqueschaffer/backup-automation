"""Cliente da API v2 do GLPI (helpdesk da Trilan): entidades e chamados.

Login OAuth2 com o grant "password" (cliente OAuth + usuário GLPI_USUARIO), configurado pelas variáveis GLPI_* do
`config.py`. O token (1 h) fica em memória e é renovado sozinho; uma resposta 401 força um token novo e repete o
pedido uma vez. Datas do GLPI chegam com fuso (-03:00) e saem daqui em UTC sem fuso (REGRA-001).
"""
import base64
import binascii
import html
import io
import logging
import re
import threading
import time
from datetime import datetime
from html.parser import HTMLParser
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
        if r.status_code == 204:
            return None
        if r.status_code in (200, 201, 206):  # 206 = página de uma lista maior
            # Algumas rotas (ex.: TeamMember) respondem 201 sem corpo: o pedido deu certo, só não há o que ler
            try:
                return r.json()
            except ValueError:
                logger.warning("GLPI: %s %s respondeu HTTP %s sem JSON", metodo, caminho, r.status_code)
                return None
        if r.status_code == 404:
            raise GlpiErro("Registro não encontrado no GLPI (ou o usuário da integração não tem acesso a ele).")
        if r.status_code == 403:
            raise GlpiErro("O usuário da integração não tem permissão no GLPI para isso.")
        if r.status_code == 400:
            # Pedido recusado pelo GLPI (ex.: chamado fechado): o "detail" da resposta explica o motivo
            try:
                erro = r.json()
            except ValueError:
                erro = None
            motivo = (erro.get("detail") or erro.get("title")) if isinstance(erro, dict) else None
            logger.warning("GLPI: %s %s recusado (HTTP 400): %s", metodo, caminho, motivo)
            raise GlpiErro(f"O GLPI recusou o pedido: {motivo}" if motivo else "O GLPI recusou o pedido (HTTP 400).")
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
    # \x01...\x02 = negrito (as marcas do texto do e-mail, services/email_service._b)
    linhas = [html.escape(l).replace("\x01", "<strong>").replace("\x02", "</strong>") for l in (texto or "").splitlines()]
    return "".join(f"<p>{l}</p>" if l.strip() else "<p>&nbsp;</p>" for l in linhas) or "<p></p>"


def criar_chamado(entidade_id: int, titulo: str, descricao: str, tipo: str = "INCIDENTE", urgencia: int = 3,
                  categoria_id: Optional[int] = None, html_extra: str = "", impacto: Optional[int] = None,
                  prioridade: Optional[int] = None) -> dict:
    """Abre um chamado na entidade (requerente = usuário da integração). Devolve {id, link}. `html_extra` vai depois
    do texto, sem escapar: só HTML montado aqui (ex.: imagem_html)."""
    corpo: dict = {
        "name": titulo.strip(),
        "content": _html(descricao) + limitar_imagens(html_extra),
        "type": TIPOS_CHAMADO.get(tipo, 1),
        "urgency": int(urgencia),
    }
    if categoria_id:
        corpo["category"] = {"id": int(categoria_id)}
    if impacto:
        corpo["impact"] = int(impacto)
    if prioridade:
        corpo["priority"] = int(prioridade)
    r = _pedir("POST", "/Assistance/Ticket", corpo=corpo, entidade_id=entidade_id)
    chamado_id = int(r["id"])
    return {"id": chamado_id, "link": link_chamado(chamado_id)}


def _membro_equipe(m: dict) -> Optional[dict]:
    """{tipo: "User"|"Group", id, nome} de um membro da equipe do chamado (o id vem no item ou no href)."""
    href = m.get("href") or ""
    tipo = m.get("type") if m.get("type") in ("User", "Group") else (
        "User" if "/user." in href else "Group" if "/group." in href else None)
    membro_id = m.get("id")
    if not isinstance(membro_id, int):
        achado = re.search(r"[?&]id=(\d+)", href)
        membro_id = int(achado.group(1)) if achado else None
    if tipo is None or not membro_id:
        return None
    return {"tipo": tipo, "id": membro_id, "nome": m.get("display_name") or m.get("name") or ""}


def chamados_para_historico(entidade_id: int, limite: int = 200) -> list:
    """Últimos chamados da entidade com o que a abertura automática reaproveita: categoria (id e nome), urgência e
    técnicos/grupos atribuídos (tipo e id), do mais novo para o mais antigo."""
    itens = _get("/Assistance/Ticket", {"filter": f"entity.id=={int(entidade_id)}", "sort": "date_creation:desc",
                                        "limit": int(limite)})
    saida = []
    for t in itens if isinstance(itens, list) else []:
        if not isinstance(t, dict) or "id" not in t:
            continue
        resumo = _resumo_chamado(t)
        categoria = t.get("category") if isinstance(t.get("category"), dict) else {}
        resumo["categoria_id"] = categoria.get("id") or None
        resumo["urgencia"] = t.get("urgency")
        resumo["atribuidos"] = [x for x in (_membro_equipe(m) for m in (t.get("team") or [])
                                            if isinstance(m, dict) and m.get("role") == "assigned") if x]
        saida.append(resumo)
    return saida


def adicionar_acompanhamento(chamado_id: int, texto: str, privado: bool = False, html_extra: str = "") -> None:
    """Escreve um acompanhamento (mensagem) no chamado (`html_extra` como em criar_chamado)."""
    _pedir("POST", f"/Assistance/Ticket/{int(chamado_id)}/Timeline/Followup",
           corpo={"content": _html(texto) + limitar_imagens(html_extra), "is_private": bool(privado)})


_membros_por_nome: dict = {}  # nome -> (monotonic, membro ou None); 10 min


def achar_grupo_ou_usuario(nome: str) -> Optional[dict]:
    """{tipo: "Group"|"User", id, nome} pelo nome (sem diferenciar maiúsculas): primeiro um grupo com esse nome (ou
    nome completo), depois um usuário ativo com esse login. None se não achar."""
    chave = (nome or "").strip().lower()
    guardado = _membros_por_nome.get(chave)
    if guardado and time.monotonic() - guardado[0] < _CACHE_TECNICOS_S:
        return guardado[1]
    achado = None
    grupos = _get("/Administration/Group", {"limit": 1000})
    for g in grupos if isinstance(grupos, list) else []:
        if isinstance(g, dict) and chave in ((g.get("name") or "").strip().lower(),
                                             (g.get("completename") or "").strip().lower()):
            achado = {"tipo": "Group", "id": g["id"], "nome": g.get("completename") or g.get("name") or nome}
            break
    if achado is None:
        usuarios = _get("/Administration/User", {"filter": "is_active==true", "limit": 1000})
        for u in usuarios if isinstance(usuarios, list) else []:
            if isinstance(u, dict) and (u.get("username") or "").strip().lower() == chave:
                nome_u = " ".join(x for x in (u.get("firstname"), u.get("realname")) if x).strip() or u["username"]
                achado = {"tipo": "User", "id": u["id"], "nome": nome_u}
                break
    _membros_por_nome[chave] = (time.monotonic(), achado)
    return achado


def solucionar(chamado_id: int, texto: str) -> None:
    """Adiciona a solução ao chamado (o GLPI passa o chamado para solucionado)."""
    _pedir("POST", f"/Assistance/Ticket/{int(chamado_id)}/Timeline/Solution", corpo={"content": _html(texto)})


# A API v2 do GLPI não recebe arquivo (não há upload de documento nela): a imagem vai dentro do texto do chamado, como
# <img> com data URI (o sanitizador do GLPI aceita o esquema data: em imagens). Imagem acima disto fica de fora.
TAMANHO_MAX_IMAGEM = 1_500_000
# Mas o GLPI não abre um chamado com texto grande demais ("Ocorreu um erro inesperado": em 17/12/2026 os chamados
# #1069 a #1071, com 12 imagens e 5,8 MB de texto, ficaram sem abrir nem fechar). Por isso toda imagem vai reduzida
# (miniatura em JPEG) e o total de imagens de um texto tem teto; o que passar fica de fora, com aviso.
# Nenhum chamado com imagem embutida chegou a abrir no GLPI (os antigos com imagem eram links de 1 a 4 KB), então o
# teto está em 0 até um teste confirmar um tamanho seguro: as imagens ficam de fora e o texto avisa.
LADO_IMAGEM_CHAMADO = 640
QUALIDADE_IMAGEM_CHAMADO = 55
TAMANHO_MAX_IMAGEM_CHAMADO = 90_000          # bytes de uma imagem já reduzida
LIMITE_HTML_IMAGENS = 0                      # caracteres de todas as imagens de um texto (chamado ou acompanhamento)
_BLOCO_IMAGEM = re.compile(r"<p><strong>.*?</strong></p><p><img [^>]*></p>", re.S)


def limitar_imagens(html_extra: str) -> str:
    """Mantém as imagens de `html_extra` (blocos de imagem_html) até LIMITE_HTML_IMAGENS; avisa quantas ficaram de
    fora. O resto do HTML não muda."""
    if not html_extra or (LIMITE_HTML_IMAGENS and len(html_extra) <= LIMITE_HTML_IMAGENS):
        return html_extra
    blocos = _BLOCO_IMAGEM.findall(html_extra)
    resto = _BLOCO_IMAGEM.sub("", html_extra)
    mantidos, total = [], len(resto)
    for b in blocos:
        if total + len(b) > LIMITE_HTML_IMAGENS:
            break
        mantidos.append(b)
        total += len(b)
    fora = len(blocos) - len(mantidos)
    aviso = (f"<p><em>{fora} imagem(ns) de referência não foram anexadas para o chamado abrir no GLPI: "
             "veja-as no painel Trilan Integrations.</em></p>") if fora else ""
    return resto + "".join(mantidos) + aviso
_MIMES_IMAGEM = {b"\x89PNG": "image/png", b"\xff\xd8": "image/jpeg", b"RIFF": "image/webp"}


def reduzir_imagem(dados: bytes, lado: int = 1600, qualidade: int = 82) -> Optional[bytes]:
    """A imagem em JPEG com o lado maior em até `lado` px (None se não abrir)."""
    try:
        from PIL import Image
        img = Image.open(io.BytesIO(dados))
        img.load()
        img = img.convert("RGB")
        img.thumbnail((lado, lado))
        saida = io.BytesIO()
        img.save(saida, "JPEG", quality=qualidade)
        return saida.getvalue()
    except Exception:
        return None


def imagem_html(base64_imagem: Optional[str], legenda: str) -> str:
    """<p>legenda</p><p><img data URI></p> de uma imagem em base64 (com ou sem o prefixo data:). Vazio se não for
    PNG, JPEG ou WEBP válido ou se passar de TAMANHO_MAX_IMAGEM."""
    if not base64_imagem:
        return ""
    b64 = base64_imagem.split(",", 1)[1] if base64_imagem.startswith("data:") else base64_imagem
    b64 = "".join(b64.split())
    try:
        dados = base64.b64decode(b64, validate=True)
    except (ValueError, binascii.Error):
        return ""
    mime = next((m for assinatura, m in _MIMES_IMAGEM.items() if dados.startswith(assinatura)), None)
    if mime == "image/webp" and dados[8:12] != b"WEBP":
        mime = None
    if mime is None:
        return ""
    if len(dados) > TAMANHO_MAX_IMAGEM_CHAMADO:
        # Sempre miniatura: imagem grande dentro do texto deixa o chamado sem abrir no GLPI (ver LIMITE_HTML_IMAGENS)
        for lado, qualidade in ((LADO_IMAGEM_CHAMADO, QUALIDADE_IMAGEM_CHAMADO), (480, 45), (360, 40)):
            reduzida = reduzir_imagem(dados, lado, qualidade)
            if reduzida is not None and len(reduzida) <= TAMANHO_MAX_IMAGEM_CHAMADO:
                dados, mime = reduzida, "image/jpeg"
                break
        else:
            return ""
    b64_limpo = base64.b64encode(dados).decode("ascii")  # só caracteres base64: nada escapa do atributo
    return (f"<p><strong>{html.escape(legenda)}</strong></p>"
            f'<p><img src="data:{mime};base64,{b64_limpo}" alt="{html.escape(legenda, quote=True)}" width="640"></p>')


def atribuir(chamado_id: int, tipo: str, membro_id: int) -> None:
    """Atribui o chamado a um técnico (tipo "User") ou grupo ("Group")."""
    _pedir("POST", f"/Assistance/Ticket/{int(chamado_id)}/TeamMember",
           corpo={"type": tipo, "id": int(membro_id), "role": "assigned"})


def sugerir_chamado(cliente: str, problemas: list, maquina: Optional[str] = None) -> dict:
    """Título e descrição sugeridos para o chamado, a partir dos problemas que o painel enxerga agora
    (formato de services/consultas.problemas_das_maquinas). Quem abre revisa antes de enviar."""
    alvo = f"{cliente} - {maquina}" if maquina else cliente
    if not problemas:
        return {"titulo": alvo, "descricao": ""}
    titulo = f"{alvo}: {problemas[0]['problema']}"
    if len(problemas) > 1:
        titulo += f" (+{len(problemas) - 1})"
    linhas = ["Problemas vistos no painel Trilan Integrations:"]
    for p in problemas:
        onde = " > ".join(x for x in (p.get("maquina"), p.get("equipamento")) if x)
        linhas.append(f"- {onde}: {p['problema']}" if onde else f"- {p['problema']}")
    return {"titulo": titulo[:250], "descricao": "\n".join(linhas)}


# ── Conteúdo do chamado: descrição, linha do tempo e anexos ─────────────────────────────────────

_BLOCOS = {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "blockquote", "pre", "table", "ul", "ol"}
_MAX_ANEXOS_LIDOS = 40          # nomes de anexos buscados por chamado (uma consulta cada)
TAMANHO_MAX_ANEXO = 50 * 1024 * 1024

# Tipo do item da linha do tempo no GLPI -> rótulo do painel
TIPOS_LINHA = {"Followup": "ACOMPANHAMENTO", "Task": "TAREFA", "Solution": "SOLUCAO",
               "Document": "ANEXO", "Validation": "VALIDACAO"}


class _ExtratorTexto(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.partes: list = []
        self._ignorar = 0  # dentro de <script>/<style>: o conteúdo não é texto

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self._ignorar += 1
        if tag in _BLOCOS:
            self.partes.append("\n")
        if tag == "li":
            self.partes.append("- ")

    def handle_endtag(self, tag):
        if tag in ("script", "style") and self._ignorar:
            self._ignorar -= 1
        if tag in _BLOCOS:
            self.partes.append("\n")

    def handle_data(self, data):
        if not self._ignorar:
            self.partes.append(data)


def html_para_texto(conteudo: Optional[str]) -> str:
    """HTML do GLPI em texto simples (o painel não renderiza HTML de fora): parágrafos e quebras viram linhas."""
    if not conteudo:
        return ""
    ext = _ExtratorTexto()
    ext.feed(html.unescape(conteudo) if "&lt;" in conteudo and "<" not in conteudo else conteudo)
    ext.close()
    texto = "".join(ext.partes).replace("\xa0", " ")
    linhas = [l.rstrip() for l in texto.splitlines()]
    saida: list = []
    for l in linhas:
        if not l.strip() and (not saida or not saida[-1].strip()):
            continue  # no máximo uma linha em branco seguida
        saida.append(l)
    return "\n".join(saida).strip()


def obter_chamado(chamado_id: int) -> dict:
    """Resumo do chamado mais a descrição em texto e o id da entidade (para conferir a quem pertence)."""
    t = _get(f"/Assistance/Ticket/{int(chamado_id)}")
    resumo = _resumo_chamado(t)
    resumo["descricao"] = html_para_texto(t.get("content"))
    resumo["entidade_id"] = (t.get("entity") or {}).get("id")
    resumo["urgencia"] = t.get("urgency")
    resumo["tipo"] = "REQUISICAO" if t.get("type") == 2 else "INCIDENTE"
    resumo["observadores"] = [m.get("display_name") or m.get("name") for m in (t.get("team") or [])
                              if m.get("role") == "observer"]
    resumo["_nomes"] = {m.get("name"): m.get("display_name") or m.get("name") for m in (t.get("team") or [])
                        if "/user." in (m.get("href") or "")}
    return resumo


# Nome de exibição por id de usuário do GLPI (técnicos mudam pouco; vale até o servidor reiniciar)
_nomes_usuarios: dict = {}


def _nome_usuario(usuario_id: int, login: str) -> str:
    if usuario_id not in _nomes_usuarios:
        try:
            u = _get(f"/Administration/User/{int(usuario_id)}")
            nome = " ".join(x for x in (u.get("firstname"), u.get("realname")) if x).strip()
            _nomes_usuarios[usuario_id] = nome or login
        except GlpiErro:
            return login  # sem permissão ou fora do ar: tenta de novo na próxima vez
    return _nomes_usuarios[usuario_id]


def _autor(item: dict, nomes: dict) -> Optional[str]:
    """Nome de quem escreveu: pela equipe do chamado; se não estiver nela, pelo cadastro do usuário no GLPI."""
    u = item.get("user")
    if not isinstance(u, dict) or not u.get("name"):
        return None
    login = u["name"]
    if login in nomes:
        return nomes[login]
    return _nome_usuario(u["id"], login) if u.get("id") else login


def linha_do_tempo(chamado_id: int, nomes: Optional[dict] = None) -> list:
    """Acompanhamentos, tarefas, soluções, validações e anexos do chamado, do mais antigo ao mais novo."""
    nomes = nomes or {}
    itens = _get(f"/Assistance/Ticket/{int(chamado_id)}/Timeline")
    saida = []
    anexos_lidos = 0
    for x in itens if isinstance(itens, list) else []:
        tipo_glpi, it = x.get("type"), x.get("item") or {}
        tipo = TIPOS_LINHA.get(tipo_glpi)
        if tipo is None:
            continue
        registro = {"tipo": tipo, "id": it.get("id"), "autor": _autor(it, nomes), "privado": bool(it.get("is_private")),
                    "data": _data(it.get("date") or it.get("date_creation")), "texto": html_para_texto(it.get("content")),
                    "anexo": None}
        if tipo == "ANEXO":
            doc_id = it.get("documents_id")
            registro["texto"] = ""
            anexo = {"id": doc_id, "nome": f"Documento {doc_id}", "mime": None}
            if doc_id and anexos_lidos < _MAX_ANEXOS_LIDOS:
                anexos_lidos += 1
                try:
                    d = _get(f"/Management/Document/{int(doc_id)}")
                    anexo.update(nome=d.get("filename") or d.get("name") or anexo["nome"], mime=d.get("mime"))
                    registro["data"] = _data(d.get("date_creation"))
                    registro["autor"] = _autor(d, nomes)
                except GlpiErro:
                    pass  # sem os detalhes, o anexo segue com o nome genérico
            registro["anexo"] = anexo
        if tipo == "SOLUCAO":
            registro["status"] = it.get("status")  # 2 aguardando aprovação, 3 aprovada, 4 recusada
        if tipo == "TAREFA":
            registro["duracao_s"] = int(it.get("duration") or 0)  # tempo gasto, em segundos
            tec = it.get("user_tech")
            if isinstance(tec, dict) and tec.get("name"):
                registro["tecnico"] = nomes.get(tec["name"]) or (
                    _nome_usuario(tec["id"], tec["name"]) if tec.get("id") else tec["name"])
        saida.append(registro)
    saida.sort(key=lambda r: (r["data"] is None, r["data"] or datetime.min))
    return saida


# ── Registro de horas (tarefa com duração) ──────────────────────────────────────────────────────

# Técnicos = usuários ativos da categoria "Interno" do GLPI que têm e-mail (os sem e-mail são contas de sistema, como
# glpi, tech e post-only). A lista muda pouco: fica 10 min em memória.
CATEGORIA_TECNICOS = "interno"
_CACHE_TECNICOS_S = 600
_tecnicos: dict = {"lista": None, "em": 0.0}
# Fuso do GLPI da Trilan (as datas dele chegam com -03:00; Brasília não tem horário de verão desde 2019). A data do
# serviço vem do painel como hora de Brasília, sem fuso, e vai assim para o GLPI.
FUSO_GLPI = "-03:00"
TAREFA_FEITA = 2  # estado da tarefa no GLPI: 0 informação, 1 a fazer, 2 feita


def listar_tecnicos() -> list:
    """[{id, nome, login, emails}] dos técnicos da Trilan no GLPI, em ordem de nome."""
    if _tecnicos["lista"] is not None and time.monotonic() - _tecnicos["em"] < _CACHE_TECNICOS_S:
        return _tecnicos["lista"]
    itens = _get("/Administration/User", {"filter": "is_active==true", "limit": 1000})
    lista = []
    for u in itens if isinstance(itens, list) else []:
        if not isinstance(u, dict) or "id" not in u:
            continue
        if (_nome(u.get("category")) or "").strip().lower() != CATEGORIA_TECNICOS:
            continue
        emails = [e.get("email").strip().lower() for e in (u.get("emails") or [])
                  if isinstance(e, dict) and e.get("email")]
        if not emails:
            continue
        nome = " ".join(x for x in (u.get("firstname"), u.get("realname")) if x).strip() or u.get("username") or ""
        lista.append({"id": u["id"], "nome": nome, "login": u.get("username") or "", "emails": emails})
    lista.sort(key=lambda t: t["nome"].lower())
    _tecnicos.update(lista=lista, em=time.monotonic())
    return lista


def tecnico_do_email(tecnicos: list, email: Optional[str]) -> Optional[int]:
    """Id do técnico com esse e-mail; sem igual, o que tem a mesma parte antes do @ (o GLPI usa @ms.trilan.com.br)."""
    if not email or "@" not in email:
        return None
    email = email.strip().lower()
    for t in tecnicos:
        if email in t["emails"]:
            return t["id"]
    local = email.split("@")[0]
    for t in tecnicos:
        if local in [e.split("@")[0] for e in t["emails"]] or local == t["login"].lower():
            return t["id"]
    return None


def registrar_horas(chamado_id: int, descricao: str, minutos: int, tecnico_id: int,
                    data_local: Optional[datetime] = None, privado: bool = False) -> dict:
    """Cria no chamado uma tarefa já feita com a duração (o tempo gasto do GLPI) e o técnico. data_local é a hora de
    Brasília do serviço, sem fuso (None = agora, pelo GLPI). Devolve {id}."""
    corpo: dict = {
        "content": _html(descricao),
        "duration": int(minutos) * 60,
        "state": TAREFA_FEITA,
        "user_tech": {"id": int(tecnico_id)},
        "is_private": bool(privado),
    }
    if data_local is not None:
        corpo["date"] = data_local.strftime("%Y-%m-%dT%H:%M:%S") + FUSO_GLPI
    r = _pedir("POST", f"/Assistance/Ticket/{int(chamado_id)}/Timeline/Task", corpo=corpo)
    return {"id": int(r["id"]) if isinstance(r, dict) and r.get("id") else None}


def baixar_anexo(documento_id: int) -> tuple:
    """(conteúdo, mime, nome do arquivo) de um documento do GLPI."""
    if not configurado():
        raise GlpiNaoConfigurado()
    info = _get(f"/Management/Document/{int(documento_id)}")
    url = f"{_base()}/api.php/v2/Management/Document/{int(documento_id)}/Download"
    for tentativa in range(2):
        token = _token_atual(renovar=tentativa > 0)
        try:
            r = requests.get(url, headers={"Authorization": f"Bearer {token}", "User-Agent": USER_AGENT},
                             timeout=60, stream=True)
        except requests.RequestException as e:
            raise GlpiErro("Não foi possível falar com o GLPI. Tente de novo em instantes.") from e
        if r.status_code == 401 and tentativa == 0:
            continue
        if r.status_code != 200:
            raise GlpiErro(f"O GLPI não entregou o anexo (HTTP {r.status_code}).")
        partes, total = [], 0
        for bloco in r.iter_content(64 * 1024):
            total += len(bloco)
            if total > TAMANHO_MAX_ANEXO:
                r.close()
                raise GlpiErro("Anexo grande demais para baixar pelo painel. Abra o chamado no GLPI.")
            partes.append(bloco)
        nome = info.get("filename") or info.get("name") or f"anexo-{documento_id}"
        return b"".join(partes), info.get("mime") or "application/octet-stream", nome
    raise GlpiErro("O GLPI recusou o login da integração. Confira o usuário e a senha nas variáveis GLPI_*.")
