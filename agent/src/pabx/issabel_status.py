"""Estado do PABX Issabel lido pela interface web, só com consultas: o menu "Asterisk CLI" (comandos `show`), os
quadros do painel do sistema e as telas de data/hora e de backup. Nada é alterado no equipamento.

Devolve ramais, troncos, registros no provedor, filas e saúde (memória, disco, relógio, último backup guardado).
Telefones completos não saem daqui: membro de fila que é número externo vira "Número externo"."""
import html
import json
import re
import time
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional

import requests

from src.pabx.issabel import ErroPabx, listar_backups, tela_de_login

_ANSI = re.compile(r"\x1b\[[0-9;]*m")
_MAX_ITENS = 1000
_DIGITOS_DE_TELEFONE = 7      # interface de fila com tantos dígitos é um número externo, não um ramal
_ESTADOS_MEMBRO = ("Ring+Inuse", "Not in use", "In use", "Unavailable", "Ringing", "On Hold", "Busy", "Invalid", "Unknown")
_MESES = {m: i for i, m in enumerate(
    ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"), start=1)}


class SessaoExpirada(ErroPabx):
    """O Issabel devolveu a tela de login no meio da leitura."""


# ─── acesso ─────────────────────────────────────────────────────────────

def comando(session: requests.Session, host: str, cmd: str) -> str:
    """Roda um comando de consulta no menu Asterisk CLI e devolve a saída em texto."""
    r = session.post(f"{host}/index.php?menu=asterisk_cli", data={"txtCommand": cmd}, verify=False, timeout=30)
    if tela_de_login(r.text):
        raise SessaoExpirada("a sessão do Issabel expirou")
    blocos = re.findall(r"(?s)<pre[^>]*>(.*?)</pre>", r.text)
    if not blocos:
        raise ErroPabx("o usuário não tem acesso ao menu Asterisk CLI do Issabel")
    return _ANSI.sub("", html.unescape(re.sub(r"<[^>]+>", "", "\n".join(blocos))))


def _pagina(session: requests.Session, host: str, caminho: str) -> str:
    r = session.get(f"{host}/index.php?{caminho}", verify=False, timeout=60)
    if tela_de_login(r.text):
        raise SessaoExpirada("a sessão do Issabel expirou")
    r.raise_for_status()
    return r.text


def _quadro(session: requests.Session, host: str, nome: str) -> str:
    texto = _pagina(session, host, f"menu=sysdash&rawmode=yes&applet={nome}&action=getContent")
    try:
        return json.loads(texto).get("html") or ""
    except (ValueError, AttributeError):
        return ""


# ─── interpretação das saídas ───────────────────────────────────────────

def duracao_s(texto: str) -> Optional[int]:
    """'11 weeks, 4 days, 3 hours' ou '189 dia(s) 7 minuto(s)' -> segundos."""
    unidades = (("year|ano|año", 31_536_000), ("week|semana", 604_800), ("day|dia|día", 86_400),
                ("hour|hora", 3_600), ("minute|minuto", 60), ("second|segundo", 1))
    total, achou = 0, False
    for padrao, valor in unidades:
        for n in re.findall(rf"(\d+)\s*(?:{padrao})", texto or "", re.IGNORECASE):
            total, achou = total + int(n) * valor, True
    return total if achou else None


def ler_versao(texto: str) -> Optional[str]:
    m = re.search(r"Asterisk\s+([\w.\-]+)", texto)
    return m.group(1) if m else None


def ler_uptime(texto: str) -> Optional[int]:
    m = re.search(r"System uptime:\s*(.+)", texto)
    return duracao_s(m.group(1)) if m else None


def ler_canais(texto: str) -> Dict[str, Optional[int]]:
    canais = re.search(r"(\d+)\s+active channels?", texto)
    chamadas = re.search(r"(\d+)\s+active calls?", texto)
    return {"canais": int(canais.group(1)) if canais else None,
            "chamadas": int(chamadas.group(1)) if chamadas else None}


_RE_PEER = re.compile(
    r"^(?P<nome>\S+)\s+(?P<host>\(Unspecified\)|[0-9A-Fa-f.:]+)\s+.*?\s(?P<porta>\d+)\s+"
    r"(?P<estado>OK \((?P<ok>\d+) ms\)|LAGGED \((?P<lag>\d+) ms\)|UNKNOWN|UNREACHABLE|Unmonitored)")


def ler_peers_sip(texto: str) -> List[Dict[str, Any]]:
    """`sip show peers` -> [{nome, ip, status ONLINE|OFFLINE|SEM_MONITORAMENTO, latencia_ms, lento}]."""
    peers = []
    for linha in texto.splitlines():
        m = _RE_PEER.match(linha.rstrip())
        if not m:
            continue
        estado = m.group("estado")
        ip = None if m.group("host") == "(Unspecified)" else m.group("host")
        if estado.startswith(("OK", "LAGGED")):
            status = "ONLINE"
        elif estado == "Unmonitored":
            status = "SEM_MONITORAMENTO" if ip else "OFFLINE"
        else:
            status = "OFFLINE"
        ms = m.group("ok") or m.group("lag")
        peers.append({"nome": m.group("nome").split("/")[0], "ip": ip, "status": status,
                      "latencia_ms": int(ms) if ms else None, "lento": estado.startswith("LAGGED")})
    return peers[:_MAX_ITENS]


def ler_endpoints_pjsip(texto: str) -> List[Dict[str, Any]]:
    """`pjsip show endpoints` -> mesmo formato de `ler_peers_sip`."""
    saida: List[Dict[str, Any]] = []
    for linha in texto.splitlines():
        m = re.match(r"^\s*Endpoint:\s+(?P<nome>[^\s<]+)\s+(?P<estado>\S.*?)\s+\d+ of ", linha)
        if m:
            saida.append({"nome": m.group("nome").split("/")[0], "ip": None, "latencia_ms": None, "lento": False,
                          "status": "OFFLINE" if m.group("estado").strip() in ("Unavailable", "Invalid") else "ONLINE"})
            continue
        contato = re.match(r"^\s*Contact:\s+\S+@(?P<ip>[0-9.]+)", linha)
        if contato and saida and not saida[-1]["ip"]:
            saida[-1]["ip"] = contato.group("ip")
    return saida[:_MAX_ITENS]


def ler_registros_sip(texto: str) -> List[Dict[str, Any]]:
    """`sip show registry` -> [{servidor, estado, ok}] (o usuário do registro não sai: costuma ser o telefone)."""
    saida = []
    for linha in texto.splitlines():
        m = re.match(r"^(?P<servidor>\S+:\d+)\s+[YN]\s+\S+\s+\d+\s+(?P<estado>[A-Z][A-Za-z. ]+?)(?:\s{2,}|\s*$)", linha)
        if m:
            estado = m.group("estado").strip()
            saida.append({"servidor": m.group("servidor"), "estado": estado, "ok": estado == "Registered"})
    return saida[:100]


def ler_nomes_dos_ramais(texto: str) -> Dict[str, str]:
    """`database show AMPUSER` -> {ramal: nome}."""
    return {m.group(1): m.group(2).strip() for m in
            re.finditer(r"^/AMPUSER/([\w-]+)/cidname\s*:\s*(.*?)\s*$", texto, re.MULTILINE)}


def ler_troncos_das_rotas(texto: str) -> Dict[str, bool]:
    """`dialplan show globals` -> {peer usado como tronco: desativado} pelas variáveis OUT_n do IssabelPBX."""
    desativados = {n: v.lower() == "on" for n, v in re.findall(r"OUTDISABLE_(\d+)\s*=\s*(\w+)", texto)}
    saida: Dict[str, bool] = {}
    for n, valor in re.findall(r"\bOUT_(\d+)\s*=\s*(\S+)", texto):
        m = re.search(r"(?:PJ)?SIP/\$OUTNUM\$@([\w.-]+)", valor) or re.search(r"(?:PJ)?SIP/([\w.-]+)", valor)
        if m:
            saida[m.group(1)] = desativados.get(n, False)
    return saida


_RE_FILA = re.compile(
    r"^(?P<numero>\S+) has (?P<esperando>\d+) calls? \(max [^)]*\) in '(?P<estrategia>\w+)' strategy "
    r"\((?P<espera>\d+)s holdtime, (?P<conversa>\d+)s talktime\), W:\d+, C:(?P<atendidas>\d+), "
    r"A:(?P<abandonadas>\d+), SL:(?P<sl>[\d.]+)%")


def _membro(linha: str, nomes: Dict[str, str]) -> Optional[Dict[str, Any]]:
    m = re.search(r"(?:Local|SIP|PJSIP|IAX2|Agent)/([\w.-]+)", linha)
    if not m:
        return None
    interface = m.group(1)
    externo = interface.isdigit() and len(interface) >= _DIGITOS_DE_TELEFONE
    antes = linha[:m.start()].rstrip(" (").strip()
    nome = "Número externo" if externo else (antes or nomes.get(interface) or interface)
    estado = next((e for e in _ESTADOS_MEMBRO if f"({e})" in linha), None)
    return {"nome": nome[:80], "ramal": None if externo else interface[:20], "estado": estado,
            "pausado": "(paused" in linha}


def ler_filas(texto: str, nomes: Optional[Dict[str, str]] = None) -> List[Dict[str, Any]]:
    """`queue show` -> filas com contadores e membros. A fila "default" sem membros é ignorada."""
    nomes = nomes or {}
    filas: List[Dict[str, Any]] = []
    secao = None
    for linha in texto.splitlines():
        m = _RE_FILA.match(linha)
        if m:
            filas.append({
                "numero": m.group("numero"), "estrategia": m.group("estrategia"),
                "esperando": int(m.group("esperando")), "atendidas": int(m.group("atendidas")),
                "abandonadas": int(m.group("abandonadas")), "nivel_servico": float(m.group("sl")),
                "tempo_espera_s": int(m.group("espera")), "tempo_conversa_s": int(m.group("conversa")), "membros": [],
            })
            secao = None
            continue
        limpa = linha.strip()
        if limpa.startswith("Members:"):
            secao = "membros"
        elif limpa.startswith(("Callers:", "No Callers", "No Members")):
            secao = None
        elif secao == "membros" and filas and limpa:
            membro = _membro(limpa, nomes)
            if membro and len(filas[-1]["membros"]) < 200:
                filas[-1]["membros"].append(membro)
    return [f for f in filas if f["numero"] != "default" or f["membros"] or f["atendidas"]][:100]


def limpar_aparelho(texto: str) -> Optional[str]:
    """User-Agent do aparelho sem MAC nem número de série."""
    t = re.sub(r"(?i)\b(?:[0-9a-f]{2}[:-]){5}[0-9a-f]{2}\b", "", texto or "")
    t = re.sub(r"(?i)\bSN[:=]\S+", "", t)
    return " ".join(t.split())[:80] or None


def ler_aparelho(texto: str) -> Optional[str]:
    # Só espaços e tabs em volta: com "\s*" um Useragent vazio (Asterisk 11) pegava a linha seguinte ("Reg. Contact")
    m = re.search(r"^[ \t]*Useragent[ \t]*:[ \t]*(.*)$", texto, re.MULTILINE)
    return limpar_aparelho(m.group(1)) if m else None


def ler_quadro_recursos(conteudo: str) -> Dict[str, Any]:
    """Quadro "Recursos do Sistema": memória e swap em % e há quanto tempo o servidor está ligado."""
    saida: Dict[str, Any] = {}
    for chave, campo in (("memoria_pct", "memgauge"), ("swap_pct", "swapgauge")):
        m = re.search(rf"{campo}_value[\"'][^>]*value=[\"']([\d.]+)[\"']", conteudo)
        if m:
            saida[chave] = round(float(m.group(1)) * 100, 1)
    for descricao in re.findall(r"neo-applet-tdesc[\"']>([^<]*)<", conteudo):
        if re.search(r"\d+\s*(?:ano|year|dia|day|día|hora|hour|minut)", descricao, re.IGNORECASE):
            saida["servidor_ligado_s"] = duracao_s(descricao)
            break
    return saida


def ler_quadro_disco(conteudo: str) -> Dict[str, Any]:
    """Quadro "Discos": uso e tamanho da partição principal."""
    saida: Dict[str, Any] = {}
    uso = re.search(r"\bvalue:\s*([\d.]+)", conteudo)
    if uso:
        saida["disco_pct"] = round(float(uso.group(1)), 1)
    tamanho = re.search(r"</strong>\s*([\d.,]+\s*[GT]B)", conteudo)
    if tamanho:
        saida["disco_tamanho"] = tamanho.group(1)
    return saida


def ler_relogio(pagina: str) -> Dict[str, Any]:
    """Tela Data/Hora: o horário local que o PABX está usando (texto sem fuso) e o fuso configurado."""
    data = re.search(r"name=[\"']date[\"'][^>]*value=[\"'](\d{1,2}) (\w{3}) (\d{4})[\"']", pagina)

    def selecionado(nome: str) -> Optional[str]:
        bloco = re.search(rf"(?s)<select[^>]*name=[\"']?{nome}[\"']?[^>]*>(.*?)</select>", pagina)
        if not bloco:
            return None
        m = re.search(r"<option[^>]*value=[\"']([^\"']*)[\"'][^>]*\bselected\b", bloco.group(1))
        return m.group(1) if m else None

    hms = [selecionado(f"ServerDate_{p}") for p in ("Hour", "Minute", "Second")]
    if not data or data.group(2) not in _MESES or not all(h and h.isdigit() for h in hms):
        return {}
    try:
        hora = datetime(int(data.group(3)), _MESES[data.group(2)], int(data.group(1)), *map(int, hms))
    except ValueError:
        return {}
    saida = {"relogio_hora": hora.strftime("%Y-%m-%dT%H:%M:%S")}
    if selecionado("TimeZone"):
        saida["relogio_fuso"] = selecionado("TimeZone")[:64]
    return saida


def data_do_backup(nome: str) -> Optional[str]:
    m = re.search(r"backup-(\d{14})-", nome or "")
    if not m:
        return None
    try:
        return datetime.strptime(m.group(1), "%Y%m%d%H%M%S").strftime("%Y-%m-%dT%H:%M:%S")
    except ValueError:
        return None


# ─── leitura completa ───────────────────────────────────────────────────

def montar_ramais_e_troncos(peers: list, nomes: Dict[str, str], das_rotas: Dict[str, bool]) -> tuple:
    """Separa os peers em ramais e troncos. É ramal quem tem cadastro de usuário (AMPUSER) ou, sem essa lista, nome
    numérico; é tronco quem não é ramal e quem uma rota de saída usa (um ramal de gateway FXO aparece nos dois)."""
    ramais, troncos = [], []
    for p in peers:
        nome = p["nome"]
        eh_ramal = nome in nomes if nomes else nome.isdigit()
        if eh_ramal:
            ramais.append({"numero": nome, "nome": nomes.get(nome) or nome, **{k: p[k] for k in
                           ("status", "ip", "latencia_ms", "lento")}})
        if not eh_ramal or nome in das_rotas:
            troncos.append({"nome": nomes.get(nome) if eh_ramal and nomes.get(nome, nome) != nome else nome,
                            "peer": nome, "ramal": eh_ramal, "desativado": das_rotas.get(nome, False),
                            **{k: p[k] for k in ("status", "ip", "latencia_ms", "lento")}})
    return ramais, troncos


def ler_pabx(session: requests.Session, host: str, aparelho: Optional[Callable[[str, Optional[str]], Optional[str]]] = None,
             ultimo_backup: Optional[Callable[[], Optional[dict]]] = None,
             saude_guardada: Optional[dict] = None) -> Dict[str, Any]:
    """Estado completo do PABX numa sessão já autenticada. `aparelho(numero, ip)`, `ultimo_backup()` e
    `saude_guardada` (memória, disco e relógio lidos há pouco) deixam o chamador guardar o que é caro de ler. Uma parte
    que falhe vira aviso; sem o Asterisk CLI a leitura inteira falha."""
    avisos: List[str] = []

    def opcional(descricao: str, funcao: Callable[[], Any], padrao: Any) -> Any:
        try:
            return funcao()
        except SessaoExpirada:
            raise
        except Exception as e:
            avisos.append(f"{descricao}: {type(e).__name__}")
            return padrao

    versao = comando(session, host, "core show version")
    parado = "Unable to connect to remote asterisk" in versao
    asterisk: Dict[str, Any] = {"ativo": not parado}
    ramais, troncos, registros, filas = [], [], [], []
    if not parado:
        asterisk["versao"] = ler_versao(versao)
        asterisk["ligado_s"] = opcional("tempo ligado", lambda: ler_uptime(comando(session, host, "core show uptime")), None)
        asterisk.update(opcional("canais", lambda: ler_canais(comando(session, host, "core show channels count")), {}))
        nomes = opcional("nomes dos ramais",
                         lambda: ler_nomes_dos_ramais(comando(session, host, "database show AMPUSER")), {})
        peers = ler_peers_sip(comando(session, host, "sip show peers"))
        peers += [p for p in opcional(
            "endpoints PJSIP", lambda: ler_endpoints_pjsip(comando(session, host, "pjsip show endpoints")), [])
            if p["nome"] not in {x["nome"] for x in peers}]
        das_rotas = opcional("rotas de saída",
                             lambda: ler_troncos_das_rotas(comando(session, host, "dialplan show globals")), {})
        ramais, troncos = montar_ramais_e_troncos(peers, nomes, das_rotas)
        registros = opcional("registros no provedor",
                             lambda: ler_registros_sip(comando(session, host, "sip show registry")), [])
        filas = opcional("filas", lambda: ler_filas(comando(session, host, "queue show"), nomes), [])
        if aparelho:
            for r in ramais:
                if r["status"] != "OFFLINE":
                    r["aparelho"] = opcional("aparelho", lambda r=r: aparelho(r["numero"], r["ip"]), None)

    if saude_guardada is not None:
        saude: Dict[str, Any] = dict(saude_guardada)
    else:
        saude = {}
        saude.update(opcional("memória", lambda: ler_quadro_recursos(_quadro(session, host, "SystemResources")), {}))
        saude.update(opcional("disco", lambda: ler_quadro_disco(_quadro(session, host, "HardDrives")), {}))
        saude.update(opcional("relógio", lambda: ler_relogio(_pagina(session, host, "menu=time_config")), {}))
        relogio_lido_em = time.monotonic()
        if saude.get("relogio_hora"):
            # O servidor compara com o relógio dele: informa há quanto tempo o horário foi lido
            saude["relogio_lido_ha_s"] = int(time.monotonic() - relogio_lido_em)
    if ultimo_backup:
        saude.update(opcional("backups guardados", ultimo_backup, None) or {})

    return {"asterisk": asterisk, "ramais": ramais, "troncos": troncos, "registros": registros, "filas": filas,
            "saude": saude, "avisos": list(dict.fromkeys(avisos))[:20]}


def backups_guardados(session: requests.Session, host: str) -> Optional[dict]:
    """O backup mais novo guardado na tela do Issabel (None se a tela não pôde ser lida)."""
    nomes = listar_backups(session, host)
    if nomes is None:
        return None
    datas = sorted(filter(None, map(data_do_backup, nomes)), reverse=True)
    return {"ultimo_backup_no_pabx": datas[0] if datas else None, "backups_no_pabx": len(nomes)}
