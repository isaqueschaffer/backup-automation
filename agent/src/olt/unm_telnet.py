"""Status das OLTs FiberHome (UNM2000) por Telnet (porta 23), com os comandos de leitura `show` do CLI da OLT.

Duas familias de CLI, detectadas pelo menu depois do login (formatos conferidos em OLTs reais):
- classica (diretorios `onu`, `device`...): estado por `show onu_state`, tipo e serial por `show authorization` e sinal
  optico por `show optic_module`.
- por `config` (so o diretorio `config` na raiz): lista tudo em `show authorization` e le o estado de cada PON em
  `interface pon F/S/P` + `show onu active-state all`; o sinal optico vem de `show onu optical-info N` dentro da
  interface da PON. E a familia das series AN6000/AN6001 (conferido: AN6000-7 firmware V105R002, controladora HSCA
  RP1200, e AN6001-G16 firmware V101R001, controladora HSCP RP1100). A serie 5000 (AN5516, V104R002, controladora
  HSUB RP1800) usa a familia classica. O formato da resposta muda com o software da controladora (slot 9): na RP1100
  `show onu optical-info` e uma lista NOME : VALOR; na RP1200 e uma tabela com uma linha por ONU. Ambos sao lidos.
So comandos de consulta; nada e alterado na OLT.
"""
import logging
import re
import socket
import time
from datetime import datetime

PORTA_PADRAO = 23
TIMEOUT_CONEXAO_S = 10
TIMEOUT_COMANDO_S = 8
MAX_SLOT = 16
MAX_PON = 16
REVER_SLOTS_S = 6 * 3600       # de quanto em quanto tempo procura de novo as placas autorizadas
ORCAMENTO_OPTICO_S = 60        # tempo por ciclo para ler, ONU a ONU, os detalhes opticos (sinal na ONU, temperatura); rodizio
SLOT_CONTROLADORA = 9          # placa HSUB/HSCA/HSCP; o software dela (RPxxxx) muda o formato de algumas respostas
LIMITE_SINAL_BOM_DBM = -25.5       # acima disso = Bom (verde)
LIMITE_SINAL_CRITICO_DBM = -27.0   # a partir daqui (igual ou abaixo) = Ruim (vermelho); entre os dois = Atencao (amarelo)

# "link loss" (perda do link optico, ex.: fibra) = FALHA, igual a familia config; conferido no AN5516 V104 da Hot Beach
# You em 22/12/2026, que saia como DESCONHECIDO
ESTADOS_ONU = {"active": "ONLINE", "inactive": "OFFLINE", "power down": "SEM_ENERGIA", "link loss": "FALHA"}
CONTADOR = {"ONLINE": "online", "FALHA": "falha", "OFFLINE": "offline", "SEM_ENERGIA": "sem_energia"}

_PADRAO_HOST = re.compile(r"^\s*(?:(?P<nome>[^=]+?)\s*=\s*)?(?P<ip>[A-Za-z0-9][A-Za-z0-9.\-_]*)\s*$")
_RE_ESTADO = re.compile(r"SLOT\s+(\d+)\s+PON\s+(\d+)\s+ONU\s+(\d+)\s+status\s*:\s*([A-Za-z ]+?)\s*\.?\s*$", re.M)
_RE_AUTORIZACAO = re.compile(r"^\s*(\d+)\s+(\d+)\s+(\d+)\s+(\S+)\s+([APR])\s+\d+\s+\w+\s+(\S+)", re.M)
# Prompt do modo privilegiado, com qualquer nome de equipamento (o padrao da fabrica e "Admin", mas ha OLTs com outro,
# ex.: "fiberhome#"): Admin#, Admin\onu#, Admin(config)#, Admin(config-if-pon-1/1/1)#, fiberhome#. So vale na ultima
# linha do que chegou e o nome nao tem espaco, para nao confundir com um "#" no meio da resposta.
_RE_PROMPT = re.compile(r"(?:^|\n)[A-Za-z][\w.\-]*[^\s#]*#\s*$")
_RE_ATIVO = re.compile(r"^\s*onu\s+(\d+)\s+is\s+([a-z ]+?)\s*\.\s*$", re.M | re.I)
_RE_TABELA_PON = re.compile(r"SLOT\s*=\s*(\d+)\s*,\s*PON\s*=\s*(\d+)")
_RE_VERSAO = re.compile(r"device version is\s*:?\s*(V(\d+)R\d+)", re.I)
_RE_HARDWARE = re.compile(r"hardware version\s*:?\s*(V[\w.]+)", re.I)
_RE_PLACA = re.compile(r"^\s*(\d+)\s+([A-Za-z]\w+)\s+(\S+)\s+(\S+)\s*$", re.M)
# Familia de comandos por versao do firmware (V<maior>R<n>); versao fora da tabela: decide pelo menu da OLT
FAMILIA_POR_VERSAO = {104: "classico", 105: "config"}
ESTADOS_ATIVO = {"active": "ONLINE", "no power": "SEM_ENERGIA", "inactive": "OFFLINE", "link loss": "FALHA"}

# slots autorizados por OLT: {ip: (quando, [slots])}
_slots_por_olt: dict = {}
# ultimas leituras opticas por ONU: {(ip, slot, pon, onu): {...}}
_cache_optico: dict = {}


def parse_hosts(texto) -> list:
    """OLTs configuradas: uma por linha (ou separadas por virgula/ponto e virgula), 'IP' ou 'Nome=IP'.
    Aceita tambem uma lista. Retorna [{'nome': ..., 'ip': ...}] sem repetir IP."""
    if isinstance(texto, (list, tuple)):
        partes = [str(p) for p in texto]
    else:
        partes = re.split(r"[\n,;]+", str(texto or ""))
    saida, vistos = [], set()
    for parte in partes:
        m = _PADRAO_HOST.match(parte)
        if not m or m.group("ip") in vistos:
            continue
        vistos.add(m.group("ip"))
        saida.append({"nome": (m.group("nome") or m.group("ip")).strip(), "ip": m.group("ip")})
    return saida


# ── interpretacao das respostas ────────────────────────────────────────────────

def parse_onu_state(texto: str) -> list:
    """[{'slot','pon','onu','estado'}] de `show onu_state slot S pon P`."""
    return [{"slot": int(s), "pon": int(p), "onu": int(o), "estado": ESTADOS_ONU.get(e.strip().lower(), "DESCONHECIDO")}
            for s, p, o, e in _RE_ESTADO.findall(texto or "")]


def parse_version(texto: str) -> dict:
    """Firmware, hardware e placas de `show version`: {'firmware': 'V104R002', 'maior': 104, 'hardware': 'V1.2',
    'placas': [{'slot','tipo','hardware','software'}]}. Vazio se a resposta nao for de versao."""
    m = _RE_VERSAO.search(texto or "")
    if not m:
        return {}
    h = _RE_HARDWARE.search(texto)
    return {
        "firmware": m.group(1).upper(), "maior": int(m.group(2)), "hardware": h.group(1) if h else None,
        "placas": [{"slot": int(n), "tipo": t, "hardware": hw, "software": sw}
                   for n, t, hw, sw in _RE_PLACA.findall(texto) if not t.startswith("-")],
    }


def parse_active_state(texto: str, slot: int, pon: int) -> list:
    """[{'slot','pon','onu','estado'}] de `show onu active-state all` (modo config). Ignora 'not authorized!'."""
    saida = []
    for onu, estado in _RE_ATIVO.findall(texto or ""):
        estado = estado.strip().lower()
        if estado in ESTADOS_ATIVO:
            saida.append({"slot": slot, "pon": pon, "onu": int(onu), "estado": ESTADOS_ATIVO[estado]})
    return saida


def pons_da_autorizacao(texto: str) -> list:
    """[(slot, pon)] que aparecem no `show authorization` (cabecalho 'SLOT = S, PON = P')."""
    return sorted({(int(s), int(p)) for s, p in _RE_TABELA_PON.findall(texto or "")})


_RE_DESCOBERTA = re.compile(r"^\s*\d+\s+(\S+)\s+(\S+)", re.M)


def parse_discovery(texto: str) -> list:
    """ONUs nao autorizadas de `show discovery slot all pon all` (familia classica; conferido no AN5516 V104 da
    Surfland em 17/12/2026). Cada PON vem numa tabela "ONU Unauth Table, SLOT = 1, PON = 5, ITEM = 1" com as colunas
    No, OnuType, PhyId (serial), PhyPwd, LogicId, LogicPwd e Why. As senhas nao sao guardadas.
    Devolve [{'slot', 'pon', 'tipo', 'serial'}]."""
    saida, slot, pon = [], None, None
    for linha in (texto or "").splitlines():
        cab = _RE_TABELA_PON.search(linha)
        if cab:
            slot, pon = int(cab.group(1)), int(cab.group(2))
            continue
        m = _RE_DESCOBERTA.match(linha)
        if slot is not None and m:
            saida.append({"slot": slot, "pon": pon, "tipo": m.group(1), "serial": m.group(2)})
    return saida


def _ler_nao_autorizadas(sessao):
    """Lista das ONUs que estao na PON esperando autorizacao; None se a OLT nao tem o comando (so leitura)."""
    try:
        resposta = sessao.comando("show discovery slot all pon all", limite_s=30, limpar=True)
    except Exception as e:
        logging.info(f"[OLT] ONUs nao autorizadas nao lidas: {e}")
        return None
    if "Unknown command" in resposta or "% " in resposta:
        return None
    return parse_discovery(resposta)


def parse_authorization(texto: str) -> dict:
    """{(slot, pon, onu): {'tipo', 'serial'}} de `show authorization slot S pon P`."""
    return {(int(s), int(p), int(o)): {"tipo": tipo, "serial": serial}
            for s, p, o, tipo, _, serial in _RE_AUTORIZACAO.findall(texto or "")}


_RE_MODELO = re.compile(r"-{3,}\s*(AN\d+(?:-[A-Za-z0-9]+)*)\s*-{3,}", re.I)
# colunas da tabela de `show onu optical-info`, na ordem em que a OLT as imprime
_COLUNAS_OPTICO = ("id", "tipo_km", "temperatura_onu", "tensao", "corrente", "tx_onu_dbm", "sinal_onu_dbm", "sinal_olt_dbm")


def parse_modelo(texto: str):
    """Modelo do chassi (ex.: 'AN6000-7') do cabecalho de `show card`; None se nao houver."""
    m = _RE_MODELO.search(texto or "")
    return m.group(1).upper() if m else None


def parse_controladora(placas: list, slot: int = SLOT_CONTROLADORA):
    """Placa do slot da controladora (HSUB/HSCA/HSCP...) com seu software (RPxxxx), do `show version`."""
    for p in placas or []:
        if p.get("slot") == slot:
            return {"slot": slot, "tipo": p.get("tipo"), "software": p.get("software")}
    return None


def _decimal(padrao: str, texto: str):
    m = re.search(padrao, texto or "", re.M | re.I)
    return float(m.group(1)) if m else None


def parse_optico(texto: str) -> dict:
    """Sinal optico de `show optic_module slot S pon P onu N`. Vazio se a ONU nao respondeu (ex.: inativa)."""
    tabela = re.search(r"^\s*\d+((?:\s+-?\d+(?:\.\d+)?){7})\s*$", texto or "", re.M)
    if tabela:  # firmware com uma linha por ONU: ID TIPO TEMP TENSAO CORRENTE TX RX RX_NA_OLT
        v = [float(x) for x in tabela.group(1).split()]
        leitura = dict(zip(_COLUNAS_OPTICO[1:], v))
        return {k: leitura[k] for k in ("sinal_olt_dbm", "sinal_onu_dbm", "tx_onu_dbm", "temperatura_onu")}
    leitura = {
        "sinal_olt_dbm": _decimal(r"^\s*OLT RECV POWER\s*:\s*(-?\d+(?:\.\d+)?)", texto),
        "sinal_onu_dbm": _decimal(r"^\s*RECV POWER\s*:\s*(-?\d+(?:\.\d+)?)", texto),
        "tx_onu_dbm": _decimal(r"^\s*SEND POWER\s*:\s*(-?\d+(?:\.\d+)?)", texto),
        "temperatura_onu": _decimal(r"^\s*TEMPERATURE\s*:\s*(-?\d+(?:\.\d+)?)", texto),
    }
    return {k: v for k, v in leitura.items() if v is not None}


_RE_ONU_POTENCIA = re.compile(r"^\s*(\d+)\s+(-?\d+(?:\.\d+)?)\s*\(Dbm\)", re.M | re.I)


def parse_pon_optico(texto: str) -> dict:
    """Modulo optico de uma PON e o sinal recebido na OLT de cada ONU dela, de uma so consulta:
    `show optic_module_para slot S pon P` (serie 5000, dentro de `card`) ou `show optical info` (serie 6000, dentro da
    interface da PON). {'tx_dbm', 'temperatura', 'sinal_onus': {onu: dBm}}; vazio se a resposta nao for desse modulo."""
    if "PON OPTIC MODULE" not in (texto or "").upper():
        return {}
    numero = r":\s*(-?\d+(?:\.\d+)?)"
    leitura = {
        "tx_dbm": _decimal(r"^\s*SEND POWER\s*" + numero, texto),
        "temperatura": _decimal(r"^\s*TEMPERATURE\s*" + numero, texto),
    }
    saida = {k: v for k, v in leitura.items() if v is not None}
    saida["sinal_onus"] = {int(n): float(v) for n, v in _RE_ONU_POTENCIA.findall(texto)}
    return saida


def qualidade_sinal(dbm):
    """Sinal recebido na OLT: BOM acima de -25,5 dBm; ATENCAO de -25,5 a -27; RUIM a partir de -27 (igual ou abaixo).
    None sem leitura."""
    if dbm is None:
        return None
    if dbm > LIMITE_SINAL_BOM_DBM:
        return "BOM"
    if dbm > LIMITE_SINAL_CRITICO_DBM:
        return "ATENCAO"
    return "RUIM"


def resumir_onus(onus: list) -> tuple:
    """(totais, por_pon) das ONUs [{'slot','pon','estado', 'qualidade'?}]."""
    totais = {"total": len(onus), "online": 0, "offline": 0, "falha": 0, "sem_energia": 0, "sinal_ruim": 0}
    por_pon = {}
    for onu in onus:
        campo = CONTADOR.get(onu["estado"])
        ruim = onu.get("qualidade") == "RUIM"
        if campo:
            totais[campo] += 1
        totais["sinal_ruim"] += ruim
        pon = por_pon.setdefault((onu["slot"], onu["pon"]), {
            "slot": onu["slot"], "pon": onu["pon"], "total": 0, "online": 0, "offline": 0, "falha": 0,
            "sem_energia": 0, "sinal_ruim": 0})
        pon["total"] += 1
        pon["sinal_ruim"] += ruim
        if campo:
            pon[campo] += 1
    return totais, sorted(por_pon.values(), key=lambda p: (p["slot"], p["pon"]))


# ── sessao Telnet ──────────────────────────────────────────────────────────────

TIMEOUT_LOGIN_S = 20           # cada passo do login (a OLT ocupada demora a mostrar o pedido)
ESPERA_NOVA_TENTATIVA_S = 5    # login que falhou por demora/falta de vaga: tenta mais uma vez depois disso
_RE_PEDE_LOGIN = re.compile(r"Login:\s*$")
_RE_PEDE_SENHA = re.compile(r"Password:\s*$")
INTERVALO_DIGITACAO_S = 0.05   # entre as letras da senha enable "digitada" (ver SessaoOlt._enviar_enable)
# OLTs em que a senha enable so foi aceita digitada letra a letra (lembrado ate o agente reiniciar)
_enable_digitado: set = set()
_RECUSA = ("incorrect", "failed", "invalid", "wrong", "denied")
_SEM_VAGA = ("exceed", "too many", "maximum", "limit", "busy", "no more")  # so lidos se o prompt nao veio


class OltNaoRespondeu(TimeoutError):
    """A OLT nao mostrou o pedido de login/senha (ou o prompt) a tempo."""


class OltSemVaga(RuntimeError):
    """A OLT avisou que nao aceita mais sessoes Telnet agora."""


def _recusou(texto: str) -> bool:
    baixo = (texto or "").lower()
    return any(r in baixo for r in _RECUSA)


def _sem_vaga(texto: str) -> bool:
    baixo = (texto or "").lower()
    return any(r in baixo for r in _SEM_VAGA)


def _trecho(texto: str, n: int = 160) -> str:
    """Fim da resposta da OLT numa linha so, para o log (mostra o que a OLT disse; a senha nao tem eco)."""
    limpo = " ".join((texto or "").split())
    return ("..." + limpo[-n:]) if len(limpo) > n else (limpo or "(sem resposta)")


def _limpar_telnet(dados: bytes) -> str:
    """Remove as negociacoes Telnet (IAC) e deixa so texto imprimivel."""
    saida, i, n = [], 0, len(dados)
    while i < n:
        b = dados[i]
        if b == 255:  # IAC
            if i + 1 < n and dados[i + 1] in (251, 252, 253, 254):
                i += 3
                continue
            if i + 1 < n and dados[i + 1] == 250:  # subnegociacao ate IAC SE
                i += 2
                while i < n and dados[i] != 240:
                    i += 1
                i += 1
                continue
            i += 2
            continue
        if b in (9, 10, 13) or 32 <= b <= 126:
            saida.append(chr(b))
        i += 1
    return "".join(saida)


class SessaoOlt:
    def __init__(self, ip, porta=PORTA_PADRAO):
        self.ip = ip
        self.sock = socket.create_connection((ip, porta), timeout=TIMEOUT_CONEXAO_S)
        self.sock.settimeout(1.0)
        self.versao = {}
        self.modelo = None
        self.pons_opticos = {}  # {(slot, pon): parse_pon_optico(...)} da ultima coleta
        self.nao_autorizadas = None  # parse_discovery(...) da ultima coleta (None = nao lida)
        self.chegou_prompt = True  # o ultimo `comando` terminou no prompt (False = a OLT nao respondeu a tempo)

    def fechar(self):
        try:
            self.sock.close()
        except OSError:
            pass

    def _ler_ate(self, fim, limite_s) -> str:
        """Le ate `fim(texto)` ser verdadeiro ou passar `limite_s`."""
        buf, prazo = "", time.monotonic() + limite_s
        while time.monotonic() < prazo:
            try:
                pedaco = self.sock.recv(4096)
            except socket.timeout:
                continue
            if not pedaco:
                break
            buf += _limpar_telnet(pedaco)
            if fim(buf):
                break
        return buf

    def enviar(self, texto):
        self.sock.sendall((texto + "\r\n").encode("latin-1", "replace"))

    def _enviar_enable(self, enable, digitado) -> str:
        """Manda a senha enable e devolve a resposta (ate o prompt ou um novo pedido de senha).
        `digitado`: letra a letra e so um CR no fim, como uma pessoa no terminal. A OLT FiberHome com o prompt
        `fiberhome#` (Hot Beach You, firmware novo) recusava a senha enable mandada inteira com CR LF, mas aceitava
        a mesma senha digitada (17/12/2026, agente 1.2.1)."""
        if digitado:
            for letra in enable:
                self.sock.sendall(letra.encode("latin-1", "replace"))
                time.sleep(INTERVALO_DIGITACAO_S)
            self.sock.sendall(b"\r")
        else:
            self.enviar(enable)
        return self._ler_ate(lambda b: bool(_RE_PROMPT.search(b)) or bool(_RE_PEDE_SENHA.search(b)), TIMEOUT_LOGIN_S)

    def esperar(self, *trechos, limite_s=8) -> str:
        return self._ler_ate(lambda b: any(t in b for t in trechos), limite_s)

    def _drenar(self):
        """Descarta o que sobrou no socket (resposta atrasada de um comando anterior)."""
        self.sock.settimeout(0.1)
        try:
            while self.sock.recv(4096):
                pass
        except OSError:
            pass
        finally:
            self.sock.settimeout(1.0)

    def comando(self, cmd, limite_s=TIMEOUT_COMANDO_S, limpar=False) -> str:
        """Executa um comando e devolve a resposta (sem o eco e sem o prompt), passando as paginas se houver."""
        if limpar:
            self._drenar()
        self.enviar(cmd)
        resposta, fim = "", time.monotonic() + limite_s
        while time.monotonic() < fim:
            bloco = self._ler_ate(lambda b: bool(_RE_PROMPT.search(b)) or "--Press any key" in b, limite_s)
            resposta += bloco
            if "--Press any key" in bloco:
                self.sock.sendall(b" ")
                continue
            break
        self.chegou_prompt = bool(_RE_PROMPT.search(resposta))
        linhas = resposta.replace("\r", "").split("\n")
        return "\n".join(l for l in linhas[1:] if not _RE_PROMPT.search(l) and "--Press any key" not in l)

    def sair(self):
        """Encerra a sessao no CLI antes de fechar o socket, para a OLT liberar a vaga na hora (o limite de sessoes
        Telnet e baixo e a leitura periodica loga a cada 30 s). So melhor esforco: sai do `config` e da sessao."""
        try:
            for cmd in ("exit", "quit", "logout"):
                self.enviar(cmd)
                self._ler_ate(lambda b: bool(_RE_PROMPT.search(b)), 1.0)
        except OSError:
            pass

    def _passo_login(self, esperado, limite_s, etapa) -> str:
        """Espera o pedido `esperado` ("Login:"/"Password:") no fim do que a OLT mandou, ou um aviso de falta de vaga."""
        fim = re.compile(re.escape(esperado) + r"\s*$")
        resposta = self._ler_ate(lambda b: bool(fim.search(b)), limite_s)
        if not fim.search(resposta):
            if _sem_vaga(resposta):
                raise OltSemVaga(f"a OLT recusou nova sessao Telnet (limite de sessoes): {_trecho(resposta)}")
            raise OltNaoRespondeu(f"a OLT nao respondeu ao login em {limite_s} s ({etapa}): {_trecho(resposta)}")
        return resposta

    def entrar(self, usuario, senha, enable) -> str:
        """Faz login e enable e prepara o CLI. Retorna a familia do CLI: 'classico' ou 'config'.

        Antes da 1.1.91 cada espera tinha 8 s e o usuario/senha eram enviados mesmo sem o pedido da OLT: com a OLT
        ocupada (AN6000 com ~550 ONUs) a senha ia no lugar do usuario e o erro saia como "login recusado", que na
        verdade era demora. Agora so envia depois de ver o pedido e separa recusa de senha, falta de vaga e demora."""
        self._passo_login("Login:", TIMEOUT_LOGIN_S, "pedido de usuario")
        self.enviar(usuario)
        self._passo_login("Password:", TIMEOUT_LOGIN_S, "pedido de senha")
        self.enviar(senha)
        resposta = self._ler_ate(
            lambda b: "User>" in b or bool(_RE_PROMPT.search(b)) or bool(_RE_PEDE_LOGIN.search(b)) or _recusou(b),
            TIMEOUT_LOGIN_S)
        if "User>" not in resposta and not _RE_PROMPT.search(resposta):
            if _sem_vaga(resposta):
                raise OltSemVaga(f"a OLT recusou nova sessao Telnet (limite de sessoes): {_trecho(resposta)}")
            if _RE_PEDE_LOGIN.search(resposta) or _recusou(resposta):
                raise PermissionError(f"login recusado pela OLT (usuario ou senha): {_trecho(resposta)}")
            raise OltNaoRespondeu(f"a OLT nao respondeu ao login em {TIMEOUT_LOGIN_S} s: {_trecho(resposta)}")
        if "User>" in resposta:
            self.enviar("enable")
            self._passo_login("Password:", TIMEOUT_LOGIN_S, "senha enable")
            ip = getattr(self, "ip", None)
            digitado = ip in _enable_digitado
            resposta = self._enviar_enable(enable, digitado)
            if not _RE_PROMPT.search(resposta) and not digitado and _RE_PEDE_SENHA.search(resposta):
                # A OLT pediu a senha de novo na mesma sessao (limite de 5 erros por sessao; aqui sao no maximo 2):
                # tenta mais uma vez digitando, e lembra que esta OLT precisa assim.
                logging.info(f"[OLT] {ip}: senha enable recusada; tentando de novo letra a letra")
                resposta = self._enviar_enable(enable, True)
                if _RE_PROMPT.search(resposta):
                    _enable_digitado.add(ip)
            if not _RE_PROMPT.search(resposta):
                # Mostra o que a OLT disse: sem isso, "senha errada" e "prompt que nao reconhecemos" ficam iguais
                raise PermissionError(f"senha enable recusada pela OLT: {_trecho(resposta)}")
        tem_onu = bool(re.search(r"<DIR>\s+onu\b", self.comando("dir"), re.I))
        no_config = False
        versao = parse_version(self.comando("show version"))
        if not versao:  # alguns firmwares so respondem a `show version` dentro do config
            self.comando("config")
            no_config = True
            versao = parse_version(self.comando("show version"))
        familia = FAMILIA_POR_VERSAO.get(versao.get("maior")) or ("classico" if tem_onu else "config")
        if familia == "classico":
            if no_config:
                self.comando("exit")
            for cmd in ("cd service", "terminal length 0", "cd ..", "cd onu"):
                self.comando(cmd)
        else:
            if not no_config:
                self.comando("config")
            self.comando("terminal length 0")
        self.versao = versao
        return familia


def _slots_autorizados(sessao, ip, agora) -> list:
    quando, slots = _slots_por_olt.get(ip, (0, []))
    if slots and agora - quando < REVER_SLOTS_S:
        return slots
    slots, desconhecido = [], False
    for slot in range(1, MAX_SLOT + 1):
        resposta = sessao.comando(f"show onu_state slot {slot} pon 1")
        desconhecido = desconhecido or "Unknown command" in resposta
        if "ERR" not in resposta and "% " not in resposta:  # "card is not authorized" etc.
            slots.append(slot)
    if not slots and desconhecido:
        raise RuntimeError("modelo de OLT nao reconhecido (comando 'show onu_state' ausente)")
    _slots_por_olt[ip] = (agora, slots)
    return slots


def _agora_utc() -> str:
    return datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%S")


def _mais_antigas_primeiro(ip, onus_online) -> list:
    """ONUs online na ordem do rodizio optico: as de leitura mais antiga (ou nunca lidas) primeiro."""
    return sorted(onus_online, key=lambda o: _cache_optico.get((ip, o["slot"], o["pon"], o["onu"]), {}).get("t", 0))


def _guardar_optico(ip, o, leitura) -> None:
    if leitura:
        _cache_optico[(ip, o["slot"], o["pon"], o["onu"])] = {**leitura, "t": time.monotonic(), "medido_em": _agora_utc()}


def _ler_opticos(sessao, ip, onus_online, orcamento_s):
    """Le o sinal das ONUs online, as de leitura mais antiga primeiro; guarda em cache e para no orcamento."""
    fim = time.monotonic() + orcamento_s
    for o in _mais_antigas_primeiro(ip, onus_online):
        if time.monotonic() >= fim:
            break
        _guardar_optico(ip, o, parse_optico(
            sessao.comando(f"show optic_module slot {o['slot']} pon {o['pon']} onu {o['onu']}")))


def _ler_pons_classico(sessao, pons):
    """Modulo optico e sinal de todas as ONUs de cada PON, um comando por PON (diretorio `card` da serie 5000)."""
    resultado = {}
    if not pons:
        return resultado
    sessao.comando("cd /")
    sessao.comando("cd card")
    try:
        for slot, pon in pons:
            leitura = parse_pon_optico(sessao.comando(f"show optic_module_para slot {slot} pon {pon}", limite_s=15, limpar=True))
            if leitura:
                resultado[(slot, pon)] = leitura
    finally:
        sessao.comando("cd /")
        sessao.comando("cd onu")
    return resultado


def _coletar_classico(sessao, ip):
    slots = _slots_autorizados(sessao, ip, time.monotonic())
    onus, cadastro = [], {}
    for slot in slots:
        for pon in range(1, MAX_PON + 1):
            estados = parse_onu_state(sessao.comando(f"show onu_state slot {slot} pon {pon}"))
            if not estados:
                continue
            onus += estados
            cadastro.update(parse_authorization(sessao.comando(f"show authorization slot {slot} pon {pon}")))
    sessao.nao_autorizadas = _ler_nao_autorizadas(sessao)
    online = [o for o in onus if o["estado"] == "ONLINE"]
    sessao.pons_opticos = _ler_pons_classico(sessao, sorted({(o["slot"], o["pon"]) for o in online}))
    _ler_opticos(sessao, ip, online, ORCAMENTO_OPTICO_S)
    return onus, cadastro


def _ler_opticos_config(sessao, ip, onus_online, orcamento_s):
    """Sinal optico no modo config: `show onu optical-info N` dentro de `interface pon 1/S/P`. As mais antigas primeiro."""
    fim, pon_aberta = time.monotonic() + orcamento_s, None
    try:
        for o in _mais_antigas_primeiro(ip, onus_online):
            if time.monotonic() >= fim:
                break
            if pon_aberta != (o["slot"], o["pon"]):
                if pon_aberta:
                    sessao.comando("exit")
                    pon_aberta = None
                sessao.comando(f"interface pon 1/{o['slot']}/{o['pon']}")
                pon_aberta = (o["slot"], o["pon"])
            _guardar_optico(ip, o, parse_optico(sessao.comando(f"show onu optical-info {o['onu']}")))
    finally:
        if pon_aberta:
            sessao.comando("exit")


def _coletar_config(sessao, ip):
    autorizacao = sessao.comando("show authorization")
    if "Unknown command" in autorizacao:
        raise RuntimeError("modelo de OLT nao reconhecido (comando 'show authorization' ausente)")
    cadastro = parse_authorization(autorizacao)
    onus = []
    sessao.pons_opticos = {}
    for slot, pon in pons_da_autorizacao(autorizacao):
        sessao.comando(f"interface pon 1/{slot}/{pon}")
        try:
            da_pon = parse_active_state(sessao.comando("show onu active-state all"), slot, pon)
            onus += da_pon
            if any(o["estado"] == "ONLINE" for o in da_pon):
                leitura = parse_pon_optico(sessao.comando("show optical info", limite_s=15, limpar=True))
                if leitura:
                    sessao.pons_opticos[(slot, pon)] = leitura
        finally:
            sessao.comando("exit")
    _ler_opticos_config(sessao, ip, [o for o in onus if o["estado"] == "ONLINE"], ORCAMENTO_OPTICO_S)
    sessao.modelo = parse_modelo(sessao.comando("show card"))
    return onus, cadastro


def abrir_sessao(ip, usuario, senha, enable, porta, espera=time.sleep):
    """Conecta e faz login. Se a OLT demorou ou estava sem vaga (ou, uma vez, recusou o login: com a OLT ocupada a
    recusa pode ser a senha chegando fora de hora), tenta de novo depois de ESPERA_NOVA_TENTATIVA_S.
    Devolve (sessao, familia)."""
    for tentativa in (1, 2):
        sessao = SessaoOlt(ip, porta)
        try:
            return sessao, sessao.entrar(usuario, senha, enable)
        except (OltNaoRespondeu, OltSemVaga, PermissionError, socket.timeout) as e:
            sessao.fechar()
            if tentativa == 2 or (isinstance(e, PermissionError) and "enable" in str(e)):
                raise
            logging.info(f"[OLT] {ip}: login falhou ({e}); nova tentativa em {ESPERA_NOVA_TENTATIVA_S} s")
            espera(ESPERA_NOVA_TENTATIVA_S)
        except Exception:
            sessao.fechar()
            raise


def _coletar(ip, usuario, senha, enable, porta) -> dict:
    sessao, familia = abrir_sessao(ip, usuario, senha, enable, porta)
    try:
        versao = sessao.versao
        onus, cadastro = (_coletar_classico if familia == "classico" else _coletar_config)(sessao, ip)
    finally:
        sessao.sair()
        sessao.fechar()

    pons_opticos = sessao.pons_opticos
    agora = _agora_utc()
    saida = []
    for o in onus:
        cad = cadastro.get((o["slot"], o["pon"], o["onu"]), {})
        item = {
            "indice": f"{o['slot']}/{o['pon']}/{o['onu']}", "slot": o["slot"], "pon": o["pon"], "onu": o["onu"],
            "estado": o["estado"], "tipo": cad.get("tipo"), "serial": cad.get("serial"),
        }
        leitura = _cache_optico.get((ip, o["slot"], o["pon"], o["onu"]))
        if leitura and o["estado"] == "ONLINE":
            item.update({k: v for k, v in leitura.items() if k != "t"})
        # o sinal na OLT lido de uma vez por PON e mais recente que a leitura ONU a ONU
        da_pon = pons_opticos.get((o["slot"], o["pon"]), {}).get("sinal_onus", {})
        if o["estado"] == "ONLINE" and o["onu"] in da_pon:
            item["sinal_olt_dbm"] = da_pon[o["onu"]]
            item.setdefault("medido_em", agora)
        if "sinal_olt_dbm" in item:
            item["qualidade"] = qualidade_sinal(item["sinal_olt_dbm"])
        saida.append(item)
    totais, por_pon = resumir_onus(saida)
    for p in por_pon:
        modulo = pons_opticos.get((p["slot"], p["pon"]), {})
        p["tx_dbm"] = modulo.get("tx_dbm")
        p["temperatura_gbic"] = modulo.get("temperatura")
    return {
        "ip": ip,
        "coletado_em": agora,
        "firmware": versao.get("firmware"),
        "hardware": versao.get("hardware"),
        "modelo": sessao.modelo,
        "controladora": parse_controladora(versao.get("placas")),
        "placas": versao.get("placas") or [],
        "totais": totais,
        "por_pon": por_pon,
        "onus": saida,
        # ONUs na PON esperando autorizacao (>= 1.2.8; None = a OLT nao foi consultada, ex.: familia `config`)
        "nao_autorizadas": [{**n, "indice_pon": f"{n['slot']}/{n['pon']}"} for n in sessao.nao_autorizadas]
                           if sessao.nao_autorizadas is not None else None,
    }


def coletar_olt(ip: str, usuario: str, senha: str, enable: str, porta: int = PORTA_PADRAO) -> dict:
    """Status de uma OLT. Nunca levanta erro: em falha devolve {'ip', 'erro'}."""
    try:
        return _coletar(ip, usuario, senha, enable, porta)
    except Exception as e:
        logging.warning(f"[OLT] Falha ao consultar {ip} por Telnet: {e}")
        return {"ip": ip, "erro": str(e) or e.__class__.__name__}
