"""Leitura do HikCentral Professional pela API interna do próprio web client (`/ISAPI/Bumblebee/...`).

Não é a OpenAPI de integração (que precisa ser instalada à parte): é o que as telas de Manutenção usam, visto no
HikCentral V2.6.0 em 04/12/2026. Toda chamada é um POST com `?SID=<sessão>&MT=GET` (o método real vai em `MT`); o
agente só usa `MT=GET`, além do próprio login e logout. A senha vai cifrada com a chave RSA que o servidor entrega.
Não lemos `PhysicalResource/Devices`: a resposta traz a senha dos gravadores."""
import base64
import hashlib
import logging
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional
from urllib.parse import urlsplit

import requests
from Crypto.Cipher import PKCS1_v1_5
from Crypto.PublicKey import RSA

from src.core.config import parse_config_extra

TIMEOUT_S = 20
ENDERECO_PADRAO = "https://127.0.0.1"
RAIZ = "/ISAPI/Bumblebee/"
POR_PAGINA = 100
MAX_PAGINAS = 30
DIAS_ALARMES = 30
DIAS_DISPONIBILIDADE = 7
MAX_ALARMES_RECENTES = 40
MAX_LISTA = 100
# Depois de uma recusa de login o ciclo automático espera: o HikCentral bloqueia o usuário após poucas tentativas.
ESPERA_APOS_RECUSA_S = 6 * 3600
FREQUENCIAS_BACKUP = {1: "diario", 2: "semanal", 3: "mensal"}  # 3 conferido no HikCentral real; 1 e 2 deduzidos

_sessoes: Dict[tuple, str] = {}
_recusas: Dict[tuple, tuple] = {}


class ErroHikCentral(Exception):
    """Falha ao falar com o HikCentral (rede, resposta inesperada ou erro devolvido pela API)."""


class LoginRecusado(ErroHikCentral):
    """O HikCentral recusou o usuário/senha (ou o usuário está bloqueado)."""


def leitura_ativa(equipamento: dict) -> bool:
    """Só lê a API de quem marcou a opção no cadastro (os HikCentral antigos só têm a pasta de backup)."""
    return bool(parse_config_extra(equipamento).get("ler_api"))


def acesso_do_cadastro(equipamento: dict) -> tuple:
    """(endereço, usuário, senha) do web client. Ficam em `config_extra` (`api_*`) e não no usuário/senha do
    equipamento, que a leitura da pasta de backup usa como reserva no acesso SMB."""
    cfg = parse_config_extra(equipamento)
    usuario, senha = str(cfg.get("api_usuario") or "").strip(), str(cfg.get("api_senha") or "")
    if not usuario or not senha:
        raise ErroHikCentral("informe o usuário e a senha do HikCentral no cadastro do equipamento")
    return cfg.get("api_url"), usuario, senha


def normalizar_endereco(valor: Optional[str]) -> str:
    texto = (valor or "").strip().rstrip("/")
    if not texto:
        return ENDERECO_PADRAO
    if "://" not in texto:
        texto = "https://" + texto
    partes = urlsplit(texto)
    if partes.scheme not in ("http", "https") or not partes.netloc:
        raise ErroHikCentral(f"endereço do HikCentral inválido: {valor}")
    # Cola da barra de endereços do navegador (".../#/portal"): só o protocolo, o servidor e a porta valem
    return f"{partes.scheme}://{partes.netloc.rsplit('@', 1)[-1]}"


def cifrar_senha(senha: str, chave_publica: str) -> str:
    """Mesmo resultado do `JSEncrypt` do web client: RSA PKCS#1 v1.5 em base64."""
    chave = (chave_publica or "").strip()
    if not chave:
        raise ErroHikCentral("o HikCentral não devolveu a chave para cifrar a senha")
    material = chave if "-----" in chave else base64.b64decode(chave)
    cifra = PKCS1_v1_5.new(RSA.import_key(material))
    return base64.b64encode(cifra.encrypt(senha.encode("utf-8"))).decode("ascii")


class ClienteHikCentral:
    def __init__(self, endereco: str, usuario: str, senha: str, sessao=None):
        self.base = normalizar_endereco(endereco)
        self.usuario = (usuario or "").strip()
        self.senha = senha or ""
        self.http = sessao or requests.Session()
        self.http.verify = False  # o HikCentral usa certificado próprio
        self.sid: Optional[str] = None

    @property
    def chave(self) -> tuple:
        return self.base, self.usuario, hashlib.sha256(self.senha.encode("utf-8")).hexdigest()

    def _chamar(self, caminho: str, corpo=None, metodo: str = "GET", sid: Optional[str] = None) -> Any:
        # CT=0 como o web client: no login, um número diferente é recusado (erro 18)
        params = {"MT": metodo}
        if sid:
            params.update(SID=sid, CT=0)
        try:
            r = self.http.post(self.base + RAIZ + caminho, params=params, json=corpo, timeout=TIMEOUT_S)
            r.raise_for_status()
            status = r.json()["ResponseStatus"]
        except requests.RequestException as e:
            # sem o texto da exceção: ele traz a URL com o SID da sessão
            raise ErroHikCentral(f"sem resposta do HikCentral em {self.base} ({e.__class__.__name__})") from None
        except (ValueError, KeyError, TypeError):
            raise ErroHikCentral(f"resposta inesperada de {self.base}: não parece o HikCentral") from None
        codigo = status.get("ErrorCode")
        if codigo:
            raise ErroHikCentral(f"erro {status.get('ErrorModule')}/{codigo} em {caminho}")
        return status.get("Data") or {}

    def versao(self) -> Optional[str]:
        """Única leitura que é um GET de verdade (e sem sessão)."""
        try:
            r = self.http.get(self.base + RAIZ + "Platform/V0/Version", timeout=TIMEOUT_S)
            r.raise_for_status()
            return r.json()["ResponseStatus"]["Data"]["Version"]["SoftVersion"]
        except (requests.RequestException, ValueError, KeyError, TypeError):
            raise ErroHikCentral("não foi possível ler a versão") from None

    def entrar(self) -> None:
        cripto = self._chamar("Platform/V0/Security/Crypto").get("CryptoResponse") or {}
        pedido = {
            "UserName": self.usuario,
            "Password": cifrar_senha(self.senha, cripto.get("CryptoKey")),
            "LoginAddress": urlsplit(self.base).hostname,
            "LoginModel": 3 if ("/" in self.usuario or "\\" in self.usuario) else 1,
            "IsRSMWebLogin": 0,
        }
        try:
            dados = self._chamar("Platform/V0/Login", {"LoginRequest": pedido}, "POST", cripto.get("SID"))
        except ErroHikCentral as e:
            if str(e).startswith("erro "):
                raise LoginRecusado(f"o HikCentral recusou o login ({str(e).split(' em ')[0]}): confira usuário "
                                    f"e senha, e se o usuário não está bloqueado") from None
            raise
        self.sid = (dados.get("Login") or {}).get("SID")
        if not self.sid:
            raise LoginRecusado("o HikCentral não abriu a sessão (confira usuário e senha)")

    def sair(self) -> None:
        if not self.sid:
            return
        try:
            self._chamar("Platform/V0/Logout", {}, "POST", self.sid)
        except ErroHikCentral:
            pass
        self.sid = None

    def ler(self, caminho: str, corpo=None) -> Any:
        return self._chamar(caminho, corpo, "GET", self.sid)

    def paginas(self, caminho: str, pedido: str, extra: dict, lista: str, item: str) -> List[dict]:
        itens: List[dict] = []
        for pagina in range(1, MAX_PAGINAS + 1):
            corpo = {pedido: {"PageIndex": pagina, "PageSize": POR_PAGINA, **extra}}
            bloco = (self.ler(caminho, corpo).get(lista) or {})
            novos = bloco.get(item) or []
            itens.extend(novos)
            total = bloco.get("TotalNum")
            if len(novos) < POR_PAGINA or (total is not None and len(itens) >= total):
                break
        return itens


def abrir(endereco: str, usuario: str, senha: str, reaproveitar: bool = True, sessao=None) -> ClienteHikCentral:
    """Cliente já logado. `reaproveitar` usa a sessão do ciclo anterior (evita um login a cada leitura no registro
    de operação do HikCentral) e respeita a espera depois de um login recusado."""
    cliente = ClienteHikCentral(endereco, usuario, senha, sessao)
    if reaproveitar:
        recusa = _recusas.get(cliente.chave)
        if recusa and time.monotonic() - recusa[0] < ESPERA_APOS_RECUSA_S:
            raise LoginRecusado(recusa[1])
        sid = _sessoes.get(cliente.chave)
        if sid:
            cliente.sid = sid
            try:
                cliente.ler("Platform/V0/License/TimeInfo")
                return cliente
            except ErroHikCentral:
                _sessoes.pop(cliente.chave, None)
                cliente.sid = None
    try:
        cliente.entrar()
    except LoginRecusado as e:
        _recusas[cliente.chave] = (time.monotonic(), str(e))
        raise
    _recusas.pop(cliente.chave, None)
    if reaproveitar:
        _sessoes[cliente.chave] = cliente.sid
    return cliente


# ---------- datas (o servidor grava UTC sem fuso) ----------

def _utc_iso(valor: datetime) -> str:
    return valor.astimezone(timezone.utc).replace(tzinfo=None).isoformat(timespec="seconds")


def data_com_fuso(texto: Optional[str]) -> Optional[str]:
    try:
        valor = datetime.fromisoformat(str(texto).replace("Z", "+00:00"))
    except ValueError:
        return None
    return _utc_iso(valor) if valor.tzinfo else None


def data_local(texto: Optional[str], fuso) -> Optional[str]:
    """"2026-12-01 00:00:38" no relógio do servidor HikCentral, convertida pelo fuso que ele mesmo informa."""
    try:
        valor = datetime.strptime(str(texto), "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return None
    return _utc_iso(valor.replace(tzinfo=fuso) if fuso else valor.astimezone())


def _fuso_de(textos) -> Optional[timezone]:
    for texto in textos:
        try:
            deslocamento = datetime.fromisoformat(str(texto)).utcoffset()
        except ValueError:
            continue
        if deslocamento is not None:
            return timezone(deslocamento)
    return None


def _nome(valor) -> str:
    return " ".join(str(valor or "").split()) or "Sem nome"


# ---------- leitura de cada bloco ----------

def ler_cameras(c: ClienteHikCentral) -> List[dict]:
    return c.paginas(
        "ResourceMaintain/V0/StatusMonitor/CameraElements", "CameraElementStatusRequest",
        {"SearchCriteria": {"AreaID": -1, "SiteID": 0, "Alias": "", "DepthTraversal": 0}, "StatusType": -1,
         "Sort": {"SortField": -1, "SortType": False}},
        "CameraElementStatusList", "CameraElementStatus")


def resumir_cameras(cameras: List[dict]) -> dict:
    offline = [x for x in cameras if x.get("NetStatus") == 0]
    return {
        "total": len(cameras),
        "offline": len(offline),
        "lista_offline": [{"nome": _nome(x.get("Name")), "gravador": _nome(x.get("DeviceName"))}
                          for x in offline[:MAX_LISTA]],
    }


def ler_gravadores(c: ClienteHikCentral) -> List[dict]:
    return c.paginas(
        "ResourceMaintain/V0/StatusMonitor/EncodeDevices", "EncodeDeviceStatusRequest",
        {"SearchCriteria": {"SiteID": 0, "Alias": ""}, "StatusType": -1,
         "Sort": {"SortField": -1, "SortType": False}},
        "EncodeDeviceStatusList", "EncodeDeviceStatus")


def resumir_gravadores(dispositivos: List[dict]) -> List[dict]:
    """`TimingState`: 1 normal, 2 exceção. Disco: `Status` 2 = anômalo; `HDDStatus` do aparelho: 0 = exceção."""
    saida = []
    for d in dispositivos[:MAX_LISTA]:
        discos = ((d.get("HDDDetailsList") or {}).get("HDDDetails")) or []
        online = d.get("NetStatus") == 1
        saida.append({
            "nome": _nome(d.get("Name")),
            "ip": d.get("Address"),
            "online": online,
            "hora_ok": {1: True, 2: False}.get(d.get("TimingState")) if online else None,
            "discos_ok": {1: True, 0: False}.get(d.get("HDDStatus")) if online else None,
            "discos_total": len(discos),
            "discos_anomalos": [x.get("Position") for x in discos if x.get("Status") == 2][:64],
            "uso_disco": d.get("HDDUsage") if online else None,
        })
    return saida


def ler_entradas_alarme(c: ClienteHikCentral) -> dict:
    entradas = c.paginas(
        "ResourceMaintain/V0/StatusMonitor/AlarmInputElements", "AlarmInputElementStatusRequest",
        {"SearchCriteria": {"AreaID": -1, "SiteID": 0, "Alias": "", "DepthTraversal": 0, "DeviceCategorys": ""},
         "StatusType": -1, "Sort": {"SortField": -1, "SortType": False}},
        "AlarmInputElementStatusList", "AlarmInputElementStatus")
    ruins = [x for x in entradas if x.get("NetStatus") == 0]
    return {
        "total": len(entradas),
        "com_excecao": [{"nome": _nome(x.get("Name")), "gravador": _nome(x.get("DeviceName"))}
                        for x in ruins[:MAX_LISTA]],
        "total_excecao": len(ruins),
    }


def ler_servidor(c: ClienteHikCentral) -> tuple:
    """(uso do servidor, falha do último backup próprio)."""
    vsm = ((c.ler("ResourceMaintain/V0/StatusMonitor/OverView", {"OverViewStatusRequest": {"FieldList": "VSM"}})
            .get("OverViewStatus") or {}).get("VSM")) or {}
    sistema = vsm.get("SYS") or {}
    servidor = {"cpu": sistema.get("CPUUsage"), "memoria": sistema.get("MemoryUsage"),
                "disco": sistema.get("DiskUsage")}
    return servidor, (vsm.get("BackUp") or {}).get("IsFail")


def ler_backup(c: ClienteHikCentral, falhou, fuso) -> dict:
    agenda = c.ler("Platform/V0/Maintenance/DatabaseBackup").get("DatabaseBackUp") or {}
    lista = (((c.ler("Platform/V0/Maintenance/DatabaseRestore").get("DatabaseRestore") or {})
              .get("BackUpFileList") or {}).get("BackUpFile")) or []
    datas = sorted((str(x.get("BackUpTime")) for x in lista if x.get("BackUpTime")), reverse=True)
    return {
        "frequencia": FREQUENCIAS_BACKUP.get(agenda.get("HowOften")),
        "dia": agenda.get("WhichDay"),
        "hora": agenda.get("Time"),
        "mantidos": agenda.get("BackupFileCount"),
        "pasta": agenda.get("SavePath"),
        "ultimo_em": data_local(datas[0], fuso) if datas else None,
        "total": len(lista),
        "falhou": None if falhou is None else bool(falhou),
    }


def ler_licenca(c: ClienteHikCentral) -> dict:
    detalhes = c.ler("Platform/V1/License/GetLicenseDetails").get("LicenseDictionaryDetails") or {}
    itens = ((detalhes.get("CapacityList") or {}).get("Item")) or []
    canais = next((x for x in itens if x.get("ItemKey") == "DEVICE_CHANNEL"), {})
    manutencao = detalhes.get("MaintenanceInfo") or {}
    return {
        "canais_usados": canais.get("UseCount"),
        "canais_total": canais.get("TotalCount"),
        "validade": detalhes.get("ActiveCodeEndTime") or None,
        "suporte_ate": manutencao.get("SSPTime") or manutencao.get("SUPTime") or None,
    }


def ler_disponibilidade(c: ClienteHikCentral, cameras: List[dict], hoje: datetime) -> dict:
    inicio = (hoje - timedelta(days=DIAS_DISPONIBILIDADE - 1)).strftime("%Y-%m-%d 00:00:00")
    fim = hoje.strftime("%Y-%m-%d 23:59:59")
    gravadores = {x.get("ID"): _nome(x.get("DeviceName")) for x in cameras}
    offline = ((c.ler("ResourceMaintain/V0/StatusStatistic/OnlineStatus/OverView/CameraElements",
                      {"CameraElementsOnlineOverViewRequest": {
                          "StatisticType": 1, "StatisticPeriodType": 1,
                          "Field": "OnlineRateDataList,OfflineCameraElementList", "BeginTime": inicio,
                          "EndTime": fim, "SortType": 0, "TopNum": 20}})
                .get("CameraElementsOnlineOverViewData") or {}).get("OfflineCameraElementList") or {})
    dias = ((c.ler("ResourceMaintain/V0/StatusStatistic/RecordStatus/OverView/CameraElements",
                   {"SystemRecordStatisticRequest": {"SearchCriteria": {"BeginTime": inicio, "EndTime": fim}}})
             .get("SystemRecordStatisticList") or {}).get("SystemRecordStatistic")) or []
    dia_de_hoje = hoje.strftime("%Y-%m-%d")
    return {
        "dias": DIAS_DISPONIBILIDADE,
        "cameras": [{"nome": _nome(x.get("Name")), "gravador": gravadores.get(x.get("ID")),
                     "segundos_offline": x.get("OfflineTotalTime"), "quedas": x.get("OfflineCount")}
                    for x in (offline.get("OfflineCameraElement") or [])[:20]],
        # o dia corrente fica de fora: o HikCentral ainda não calculou e mostra 0%
        "gravacao": [{"dia": str(x.get("BeginTime"))[:10], "taxa": x.get("RecordIntegrityRate")}
                     for x in dias if str(x.get("BeginTime"))[:10] != dia_de_hoje],
    }


def resumir_alarmes(registros: List[dict], limitado: bool) -> dict:
    itens = []
    for a in registros:
        origem = (a.get("EventSourceList") or [{}])[0]
        chave = origem.get("EventKey") or {}
        configuracao = a.get("AlarmConfigInfo") or {}
        itens.append({
            "nome": _nome(configuracao.get("Name") or chave.get("EventTypeName")),
            "tipo": chave.get("EventTypeName"),
            "fonte": (origem.get("SourceInfo") or {}).get("SourceName"),
            "gravador": _nome((origem.get("DeviceInfo") or {}).get("Name")),
            "inicio_em": data_com_fuso((a.get("LogTime") or {}).get("StartTimeLocal")),
            "confirmado": bool((a.get("AlarmAffirmInfo") or {}).get("IsAffirmed")),
        })
    por_nome: Dict[str, dict] = {}
    for item in itens:
        grupo = por_nome.setdefault(item["nome"], {"nome": item["nome"], "total": 0, "sem_confirmar": 0,
                                                   "ultimo_em": None})
        grupo["total"] += 1
        grupo["sem_confirmar"] += 0 if item["confirmado"] else 1
        if item["inicio_em"] and item["inicio_em"] > (grupo["ultimo_em"] or ""):
            grupo["ultimo_em"] = item["inicio_em"]
    return {
        "dias": DIAS_ALARMES,
        "total": len(itens),
        "sem_confirmar": sum(1 for x in itens if not x["confirmado"]),
        "limitado": limitado,
        "por_nome": sorted(por_nome.values(), key=lambda x: (-x["total"], x["nome"]))[:30],
        "recentes": sorted(itens, key=lambda x: x["inicio_em"] or "", reverse=True)[:MAX_ALARMES_RECENTES],
    }


def ler_alarmes(c: ClienteHikCentral, agora: datetime) -> dict:
    formato = "%Y-%m-%dT%H:%M:%SZ"
    fim = agora.astimezone(timezone.utc)
    registros: List[dict] = []
    paginas_maximas = 5
    cheia = False
    for pagina in range(1, paginas_maximas + 1):
        corpo = {"RequestAlarmLogList": {
            "PageSize": POR_PAGINA, "PageIndex": pagina,
            "Filter": {"TimeRange": {"BeginTime": (fim - timedelta(days=DIAS_ALARMES)).strftime(formato),
                                     "EndTime": (fim + timedelta(days=1)).strftime(formato), "TimeType": 0},
                       "IsTriggerAlarm": 1, "FilterPermission": 2},
            "NeedAlarmState": 1, "Sort": {"SortField": "TriggeringTime", "OrderType": 1}, "Language": "pt"}}
        novos = ((c.ler("AlarmPlugin/V1/Alarm/AlarmLog/Sort", corpo).get("ResponseAlarmLogList") or {})
                 .get("AlarmLogList")) or []
        registros.extend(novos)
        cheia = len(novos) >= POR_PAGINA
        if not cheia:
            break
    return resumir_alarmes(registros, cheia)


def coletar(cliente: ClienteHikCentral, agora: Optional[datetime] = None) -> dict:
    """Lê tudo o que o usuário do HikCentral tem permissão de ver. Um bloco negado vira aviso e não derruba os
    outros (um usuário só de leitura costuma não ver a licença ou o backup)."""
    agora = agora or datetime.now().astimezone()
    resultado: Dict[str, Any] = {}
    avisos: List[str] = []

    def bloco(rotulo: str, funcao):
        try:
            return funcao()
        except ErroHikCentral as e:
            avisos.append(f"{rotulo}: {e}")
        except Exception as e:
            logging.warning(f"  [HIKCENTRAL] Resposta inesperada em {rotulo}: {e.__class__.__name__}: {e}")
            avisos.append(f"{rotulo}: resposta inesperada ({e.__class__.__name__})")
        return None

    resultado["versao"] = bloco("versão", cliente.versao)
    servidor = bloco("saúde do servidor", lambda: ler_servidor(cliente))
    resultado["servidor"] = servidor[0] if servidor else None
    cameras = bloco("câmeras", lambda: ler_cameras(cliente))
    resultado["cameras"] = bloco("câmeras", lambda: resumir_cameras(cameras)) if cameras is not None else None
    gravadores = bloco("gravadores", lambda: ler_gravadores(cliente))
    resultado["gravadores"] = (bloco("gravadores", lambda: resumir_gravadores(gravadores))
                               if gravadores is not None else None)
    fuso = _fuso_de([x.get("PatrolTime") for x in (gravadores or []) + (cameras or [])[:5]])
    resultado["backup"] = bloco("backup do HikCentral",
                                lambda: ler_backup(cliente, servidor[1] if servidor else None, fuso))
    resultado["licenca"] = bloco("licença", lambda: ler_licenca(cliente))
    resultado["entradas_alarme"] = bloco("entradas de alarme", lambda: ler_entradas_alarme(cliente))
    resultado["disponibilidade"] = bloco(
        "disponibilidade", lambda: ler_disponibilidade(cliente, cameras or [],
                                                       agora.astimezone(fuso) if fuso else agora))
    resultado["alarmes"] = bloco("alarmes", lambda: ler_alarmes(cliente, agora))

    if all(v is None for k, v in resultado.items() if k != "versao"):
        raise ErroHikCentral("o HikCentral não liberou nenhuma informação para este usuário: " + "; ".join(avisos[:3]))
    resultado["avisos"] = avisos[:20]
    return resultado


def coletar_equipamento(equipamento: dict) -> dict:
    return coletar(abrir(*acesso_do_cadastro(equipamento)))
