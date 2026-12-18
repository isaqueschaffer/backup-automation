"""Imagens nas respostas do MCP.

As rotas do painel devolvem fotos de câmera em base64 dentro do JSON (image_base64, perfect_image_base64,
night_image_base64). Como texto, uma foto Full HD passa de 300 mil caracteres e os apps de IA cortam a resposta.
Aqui elas saem do JSON (no lugar fica um aviso curto) e seguem por três caminhos, porque cada app mostra de um jeito:
- bloco de imagem do MCP: o Claude mostra no chat (o ChatGPT não: recebe vazio e diz que a ferramenta não devolveu
  nada, por isso não vai para ele);
- link temporário (/mcp/imagem/<token>, vale LINK_VALIDADE): qualquer app mostra como link clicável;
- widget (MCP Apps / ChatGPT Apps): a ferramenta aponta para o recurso ui:// de WIDGET_URI, que desenha as fotos
  pelos links (structuredContent.imagens).
Resposta com muitas fotos (galeria inteira) não anexa todas: a IA pede a foto de um canal com ver_imagem_camera.
"""
import base64
import binascii
import re
import secrets
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

MAX_IMAGENS = 4
MAX_BYTES_TOTAL = 6 * 1024 * 1024
MIN_CHARS = 500  # string menor que isso não é foto

# Links temporários: só na memória do processo (a API roda com 1 worker uvicorn, como o resto do sistema)
LINK_VALIDADE = 30 * 60
LINK_MAX_BYTES = 40 * 1024 * 1024
_links: Dict[str, Tuple[float, str, bytes]] = {}
_trava = threading.Lock()

_DATA_URL = re.compile(r"^data:(image/[a-zA-Z0-9.+-]+);base64,(.*)$", re.S)

NOME_FERRAMENTA = "ver_imagem_camera"
# Ferramentas cujo resultado é desenhado pelo widget de fotos
FERRAMENTAS_WIDGET = {"ver_imagem_camera", "test_equipamento_rtsp"}
WIDGET_URI = "ui://trilan/fotos-camera.html"


def _decodificar(valor: str) -> Optional[Tuple[str, str]]:
    """(mime, base64 limpo) se a string for uma imagem em base64; senão None."""
    m = _DATA_URL.match(valor)
    if m:
        mime, b64 = m.group(1), m.group(2)
    else:
        mime, b64 = None, valor
    b64 = re.sub(r"\s+", "", b64)
    try:
        cabeca = base64.b64decode(b64[:64] + "=" * (-len(b64[:64]) % 4), validate=False)
    except (binascii.Error, ValueError):
        return None
    if cabeca.startswith(b"\xff\xd8"):
        mime = "image/jpeg"
    elif cabeca.startswith(b"\x89PNG"):
        mime = "image/png"
    elif cabeca[:4] == b"RIFF" and cabeca[8:12] == b"WEBP":
        mime = "image/webp"
    elif cabeca[:3] == b"GIF":
        mime = "image/gif"
    if not mime:
        return None
    return mime, b64


def _rotulo(pai: dict, chave: str) -> str:
    tipo = {"perfect_image_base64": "referência", "night_image_base64": "noite"}.get(chave, "ao vivo")
    partes = [str(pai[c]) for c in ("nome",) if pai.get(c)]
    if pai.get("canal") is not None:
        partes.append(f"canal {pai['canal']}")
    return (" — ".join(partes) + f" ({tipo})") if partes else f"imagem ({tipo})"


def separar(dados: Any) -> Tuple[Any, List[dict]]:
    """Tira as imagens do JSON. Devolve (JSON com avisos no lugar, lista de {mime, b64, rotulo})."""
    achadas: List[dict] = []

    def visitar(no: Any, pai: Optional[dict] = None, chave: str = "") -> Any:
        if isinstance(no, dict):
            return {k: visitar(v, no, k) for k, v in no.items()}
        if isinstance(no, list):
            return [visitar(x, pai, chave) for x in no]
        if isinstance(no, str) and len(no) >= MIN_CHARS and ("image" in chave.lower() or no.startswith("data:image/")):
            dec = _decodificar(no)
            if dec:
                achadas.append({"mime": dec[0], "b64": dec[1], "rotulo": _rotulo(pai or {}, chave)})
                return f"[IMAGEM {len(achadas)}]"
        return no

    return visitar(dados), achadas


def _limpar_vencidos(agora: float) -> None:
    for t in [t for t, (exp, _, _) in _links.items() if exp <= agora]:
        del _links[t]


def guardar(mime: str, b64: str) -> Optional[str]:
    """Guarda a foto para o link temporário e devolve o token (None se não decodificar)."""
    try:
        dados = base64.b64decode(b64 + "=" * (-len(b64) % 4))
    except (binascii.Error, ValueError):
        return None
    token = secrets.token_urlsafe(24)
    agora = time.time()
    with _trava:
        _limpar_vencidos(agora)
        _links[token] = (agora + LINK_VALIDADE, mime, dados)
        # Teto de memória: descarta os mais antigos (a VM tem 5 GB)
        while sum(len(d) for _, _, d in _links.values()) > LINK_MAX_BYTES and len(_links) > 1:
            del _links[min(_links, key=lambda t: _links[t][0])]
    return token


def obter(token: str) -> Optional[Tuple[str, bytes]]:
    with _trava:
        item = _links.get(token)
        if not item or item[0] <= time.time():
            _links.pop(token, None)
            return None
        return item[1], item[2]


def anexar(achadas: List[dict], base: str = "", blocos_imagem: bool = True) -> Tuple[List[dict], str, List[dict]]:
    """(blocos de imagem do MCP, texto explicando o que foi anexado, lista {rotulo, url, mime} para o widget).

    Com `base` (endereço público da API) cada foto anexada ganha um link temporário. `blocos_imagem=False` não
    manda os blocos de imagem (o ChatGPT descarta a resposta inteira quando eles vêm)."""
    blocos: List[dict] = []
    linhas: List[str] = []
    widget: List[dict] = []
    total = 0
    for i, img in enumerate(achadas, 1):
        tamanho = len(img["b64"]) * 3 // 4
        if len(widget) < MAX_IMAGENS and total + tamanho <= MAX_BYTES_TOTAL:
            total += tamanho
            url = ""
            if base:
                token = guardar(img["mime"], img["b64"])
                url = f"{base}/mcp/imagem/{token}" if token else ""
            if blocos_imagem:
                blocos.append({"type": "image", "mimeType": img["mime"], "data": img["b64"]})
            widget.append({"rotulo": img["rotulo"], "url": url, "mime": img["mime"]})
            desc = f"[IMAGEM {i}] {img['rotulo']} ({tamanho // 1024} KB)"
            if blocos_imagem:
                desc += ": anexada abaixo"
            if url:
                desc += f"{'; ' if blocos_imagem else ': '}ver em {url} (link válido por {LINK_VALIDADE // 60} min)"
            linhas.append(desc + ".")
        else:
            linhas.append(f"[IMAGEM {i}] {img['rotulo']}: não anexada (muitas imagens). Use {NOME_FERRAMENTA}.")
    if widget and any(w["url"] for w in widget) and not blocos_imagem:
        linhas.append("Mostre a foto ao usuário: o quadro de fotos da ferramenta já a exibe; se não aparecer, "
                      "passe o link acima como link clicável em Markdown.")
    return blocos, "\n".join(linhas), widget


WIDGET_HTML = """<!doctype html>
<html lang="pt-BR"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<style>
:root{color-scheme:light dark;font-family:system-ui,-apple-system,"Segoe UI",sans-serif}
body{margin:0;padding:8px;background:transparent}
.grade{display:grid;gap:10px;grid-template-columns:repeat(auto-fit,minmax(260px,1fr))}
figure{margin:0;border-radius:10px;overflow:hidden;border:1px solid rgba(127,127,127,.3)}
img{display:block;width:100%;height:auto;background:#111}
figcaption{padding:6px 10px;font-size:13px;opacity:.85}
a{color:inherit}
.vazio{font-size:13px;opacity:.7;padding:8px}
</style></head><body>
<div id="fotos" class="grade"><div class="vazio">Carregando a foto da câmera…</div></div>
<script>
(function(){
  var alvo=document.getElementById("fotos");
  function mostrar(sc){
    var lista=(sc&&sc.imagens)||[];
    if(!lista.length){alvo.innerHTML='<div class="vazio">Sem foto nesta resposta.</div>';return;}
    alvo.innerHTML="";
    lista.forEach(function(f){
      if(!f.url)return;
      var fig=document.createElement("figure");
      var a=document.createElement("a");a.href=f.url;a.target="_blank";a.rel="noopener";
      var img=document.createElement("img");img.src=f.url;img.alt=f.rotulo||"Foto da câmera";
      img.onerror=function(){fig.innerHTML='<figcaption>Link vencido: peça a foto de novo.</figcaption>';};
      a.appendChild(img);fig.appendChild(a);
      var cap=document.createElement("figcaption");cap.textContent=f.rotulo||"";fig.appendChild(cap);
      alvo.appendChild(fig);
    });
    avisarTamanho();
  }
  function avisarTamanho(){
    try{window.parent.postMessage({jsonrpc:"2.0",method:"ui/notifications/size-changed",
      params:{height:document.documentElement.scrollHeight}},"*");}catch(e){}
  }
  // ChatGPT (Apps SDK): window.openai.toolOutput é o structuredContent
  function doOpenAI(){
    if(window.openai&&window.openai.toolOutput){mostrar(window.openai.toolOutput);return true;}
    return false;
  }
  if(!doOpenAI()){
    window.addEventListener("openai:set_globals",function(){doOpenAI();});
  }
  // MCP Apps (padrão aberto): handshake e notificação com o resultado da ferramenta
  var idInit=1;
  window.addEventListener("message",function(ev){
    var m=ev.data;if(!m||m.jsonrpc!=="2.0")return;
    if(m.id===idInit&&m.result){
      window.parent.postMessage({jsonrpc:"2.0",method:"ui/notifications/initialized",params:{}},"*");
    }
    if(m.method==="ui/notifications/tool-result"&&m.params){
      mostrar(m.params.structuredContent);
    }
  });
  try{window.parent.postMessage({jsonrpc:"2.0",id:idInit,method:"ui/initialize",params:{
    protocolVersion:"2025-11-21",appInfo:{name:"trilan-fotos",version:"1.0.0"},appCapabilities:{}}},"*");}catch(e){}
  window.addEventListener("resize",avisarTamanho);
})();
</script></body></html>"""


def recurso_widget(base: str, openai: bool = False) -> dict:
    """Conteúdo do recurso ui:// (MCP Apps e ChatGPT) com a política de conteúdo liberando as fotos da API."""
    return {
        "uri": WIDGET_URI,
        "mimeType": "text/html+skybridge" if openai else "text/html;profile=mcp-app",
        "text": WIDGET_HTML,
        "_meta": {
            "ui": {"csp": {"resourceDomains": [base], "connectDomains": []}, "prefersBorder": False},
            "openai/widgetCSP": {"resource_domains": [base], "connect_domains": []},
            "openai/widgetDescription": "Mostra as fotos da câmera pedidas ao Trilan Integrations.",
        },
    }


def recurso_lista() -> dict:
    return {"uri": WIDGET_URI, "name": "fotos-camera", "title": "Fotos da câmera",
            "mimeType": "text/html;profile=mcp-app"}


def eh_chatgpt(user_agent: str) -> bool:
    """O conector do ChatGPT se identifica como openai-mcp/<versão>."""
    return "openai" in (user_agent or "").lower()


def meta_ferramenta() -> dict:
    return {"ui": {"resourceUri": WIDGET_URI}, "openai/outputTemplate": WIDGET_URI,
            "openai/toolInvocation/invoking": "Buscando a foto…", "openai/toolInvocation/invoked": "Foto pronta"}
