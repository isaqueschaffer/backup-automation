"""Eventos do log "Sistema" do Windows que contam a saúde dos discos e da energia do servidor (só Windows).

Coleta: erros de disco (blocos defeituosos, controladora, E/S repetida, disco removido), corrupção do NTFS, reinício
da controladora de armazenamento e desligamento sem encerrar o Windows (queda de energia, travamento). Os repetidos
são agrupados por origem, número, dispositivo e hora (um HD com defeito gera milhares de linhas iguais) e enviados a
`POST /api/v1/agent/eventos-sistema`, que grava no histórico da máquina sem duplicar.

A leitura roda numa thread: a primeira depois de o serviço subir busca DIAS_PRIMEIRA_LEITURA dias; as seguintes, a
cada INTERVALO_S, só as últimas HORAS_RELEITURA horas, a partir de uma hora cheia (assim as contagens por hora não
diminuem)."""
import json
import logging
import re
import subprocess
import sys
import threading
import time
from datetime import datetime, timedelta
from typing import Callable, List, Optional

INTERVALO_S = 15 * 60
NOVA_TENTATIVA_S = 5 * 60
TIMEOUT_S = 180
DIAS_PRIMEIRA_LEITURA = 90
HORAS_RELEITURA = 48
MAX_LIDOS = 5000            # linhas do log por leitura (as mais novas)
MAX_GRUPOS = 1000           # grupos enviados por leitura (os mais novos)
MAX_MENSAGEM = 300
MARGEM_ENERGIA = timedelta(minutes=15)   # o 6008 repete o 41 da mesma queda: os dois saem no boot seguinte

FORMATO = "%Y-%m-%dT%H:%M:%S"

_DISCO = {
    7: ("Bloco defeituoso no disco", True),
    11: ("Erro de controladora no disco", True),
    51: ("Erro de disco durante a paginação", True),
    153: ("Leitura ou gravação repetida no disco", False),
    157: ("Disco removido sem aviso", False),
}
_NTFS = {
    55: ("Sistema de arquivos corrompido (NTFS)", True),
    140: ("Falha ao gravar no sistema de arquivos (NTFS)", False),
}
_CONTROLADORAS = re.compile(r"(?i)^(storahci|stornvme|iastor|lsi_|megasas|percsas|hpcissas|vhdmp|amdsata|amd_sata|"
                            r"amdxata|nvraid|nvstor|rcraid|arcsas|mpi3mr|smartpqi)")
_ENERGIA = {("microsoft-windows-kernel-power", 41), ("eventlog", 6008)}
_TITULO_ENERGIA = "Computador desligado sem encerrar o Windows"

_SCRIPT = r"""
$ErrorActionPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$t = "TimeCreated[@SystemTime&gt;='__DESDE__']"
$consulta = "<QueryList><Query Id='0' Path='System'>" +
  "<Select Path='System'>*[System[Provider[@Name='disk'] and (EventID=7 or EventID=11 or EventID=51 or EventID=153 or EventID=157) and $t]]</Select>" +
  "<Select Path='System'>*[System[Provider[@Name='Ntfs' or @Name='Microsoft-Windows-Ntfs'] and (EventID=55 or EventID=140) and $t]]</Select>" +
  "<Select Path='System'>*[System[EventID=129 and $t]]</Select>" +
  "<Select Path='System'>*[System[Provider[@Name='Microsoft-Windows-Kernel-Power'] and EventID=41 and $t]]</Select>" +
  "<Select Path='System'>*[System[Provider[@Name='EventLog'] and EventID=6008 and $t]]</Select>" +
  "</Query></QueryList>"
$erro = $null
$lidos = @(Get-WinEvent -FilterXml ([xml]$consulta) -MaxEvents __MAXIMO__ -ErrorAction SilentlyContinue -ErrorVariable erro)
if ($erro -and $lidos.Count -eq 0 -and $erro[0].FullyQualifiedErrorId -notlike 'NoMatchingEventsFound*') {
  [Console]::Error.WriteLine([string]$erro[0]); exit 1
}
$saida = foreach ($e in $lidos) {
  [pscustomobject]@{
    id = $e.Id; provedor = [string]$e.ProviderName; em = $e.TimeCreated.ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ss')
    texto = [string]$e.Message; dados = (@($e.Properties | Select-Object -First 4 | ForEach-Object { [string]$_.Value }) -join ' ')
  }
}
[pscustomobject]@{ eventos = @($saida) } | ConvertTo-Json -Depth 3 -Compress
"""

_lock = threading.Lock()
_primeira_feita = False
_proxima_em = 0.0
_rodando = False


def _classe(provedor: str, numero: int) -> Optional[tuple]:
    """(categoria, título, grave) do evento, ou None se não interessa (o mesmo número é usado por outras origens)."""
    p = provedor.lower()
    if p == "disk" and numero in _DISCO:
        return ("disco", *_DISCO[numero])
    if p in ("ntfs", "microsoft-windows-ntfs") and numero in _NTFS:
        return ("disco", *_NTFS[numero])
    if numero == 129 and _CONTROLADORAS.match(provedor):
        return ("disco", "Controladora de disco reiniciada", False)
    if (p, numero) in _ENERGIA:
        return ("energia", _TITULO_ENERGIA, False)
    return None


def _dispositivo(texto: str) -> str:
    achado = re.search(r"\\Device\\[A-Za-z0-9_]+(?:\\[A-Za-z0-9_]+)?", texto)
    if achado:
        return achado.group(0)
    achado = re.search(r"(?i)\b(?:disco|disk)\s+(\d+)\b", texto)
    if achado:
        return f"Disco {achado.group(1)}"
    achado = re.search(r"\b([A-Z]:)(?![\\\w])", texto)
    return achado.group(1) if achado else ""


def _data(texto) -> Optional[datetime]:
    try:
        return datetime.strptime(str(texto or "")[:19], FORMATO)
    except ValueError:
        return None


def agrupar(lidos: list, desde: Optional[datetime] = None) -> List[dict]:
    """Das linhas do log aos grupos enviados ao servidor. `desde` descarta o que for anterior (a leitura pede uma
    hora a mais, só para casar o 6008 com o 41)."""
    eventos = []
    for e in lidos:
        if not isinstance(e, dict):
            continue
        provedor, numero, em = str(e.get("provedor") or ""), e.get("id"), _data(e.get("em"))
        classe = _classe(provedor, numero) if em and isinstance(numero, int) else None
        if classe:
            eventos.append((em, provedor, numero, classe, e))
    quedas = [em for em, _, numero, classe, _e in eventos if classe[0] == "energia" and numero == 41]
    grupos = {}
    for em, provedor, numero, (categoria, titulo, grave), e in sorted(eventos, key=lambda x: x[0]):
        if categoria == "energia" and numero == 6008 and any(abs(em - q) <= MARGEM_ENERGIA for q in quedas):
            continue
        if desde and em < desde:
            continue
        mensagem = " ".join(str(e.get("texto") or e.get("dados") or "").split())
        dispositivo = "" if categoria == "energia" else _dispositivo(f"{mensagem} {e.get('dados') or ''}")
        origem = "energia" if categoria == "energia" else f"{provedor}|{numero}|{dispositivo}"
        chave = f"{origem}|{em.strftime('%Y-%m-%dT%H')}"[:200]
        grupo = grupos.get(chave)
        if grupo is None:
            nome = f"{titulo} ({dispositivo})" if dispositivo else titulo
            grupo = grupos[chave] = {"chave": chave, "categoria": categoria, "titulo": nome[:255], "grave": grave,
                                     "primeiro": em.strftime(FORMATO), "quantidade": 0}
        grupo["quantidade"] += 1
        grupo["ultimo"] = em.strftime(FORMATO)
        grupo["mensagem"] = f"{provedor} {numero}: {mensagem}"[:MAX_MENSAGEM]
    return sorted(grupos.values(), key=lambda g: g["ultimo"], reverse=True)[:MAX_GRUPOS]


def inicio_da_leitura(primeira: bool, agora: datetime) -> datetime:
    """Começo da janela lida (UTC), sempre numa hora cheia."""
    atras = timedelta(days=DIAS_PRIMEIRA_LEITURA) if primeira else timedelta(hours=HORAS_RELEITURA)
    return (agora - atras).replace(minute=0, second=0, microsecond=0)


def ler(desde: datetime) -> List[dict]:
    """Grupos de eventos desde `desde` (UTC). Levanta exceção se o PowerShell falhar."""
    consulta_desde = (desde - timedelta(hours=1)).strftime(FORMATO) + ".000Z"
    script = _SCRIPT.replace("__DESDE__", consulta_desde).replace("__MAXIMO__", str(MAX_LIDOS))
    proc = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", script],
        capture_output=True, timeout=TIMEOUT_S, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000),
    )
    saida = proc.stdout.decode("utf-8-sig", errors="replace")
    if proc.returncode != 0 or "{" not in saida:
        erro = proc.stderr.decode("utf-8", errors="replace").strip()[:300]
        raise RuntimeError(f"PowerShell saiu com código {proc.returncode}: {erro or 'sem saída'}")
    lidos = json.loads(saida[saida.find("{"):]).get("eventos") or []
    return agrupar([lidos] if isinstance(lidos, dict) else lidos, desde)


def _rodar(enviar: Callable[[list], bool]):
    global _primeira_feita, _proxima_em, _rodando
    ok = False
    try:
        eventos = ler(inicio_da_leitura(not _primeira_feita, datetime.utcnow()))
        ok = not eventos or bool(enviar(eventos))
    except Exception as e:
        logging.warning(f"Falha ao ler os eventos de disco do Windows: {e}")
    with _lock:
        _primeira_feita = _primeira_feita or ok
        _proxima_em = time.time() + (INTERVALO_S if ok else NOVA_TENTATIVA_S)
        _rodando = False


def disparar(enviar: Callable[[list], bool]) -> bool:
    """Chamado a cada ping: quando vence o intervalo, lê e envia em segundo plano. Nunca segura quem chama."""
    global _rodando
    if sys.platform != "win32":
        return False
    with _lock:
        if _rodando or time.time() < _proxima_em:
            return False
        _rodando = True
    threading.Thread(target=_rodar, args=(enviar,), name="eventos-windows", daemon=True).start()
    return True
