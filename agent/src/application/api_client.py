"""Chamadas do agente à API do servidor Trilan (/api/v1/agent/...): config, ping, relatórios, uploads e status."""
import logging
import math
import ssl
import threading
import time
import requests
from pathlib import Path
from datetime import datetime
from urllib.parse import urlsplit

TIMEOUT_SERVER = 120

# ── Conexão com o servidor da Trilan (AGT-02, auditoria de 25/11/2026) ─────────────────────────────────────
# Todas as chamadas à API do servidor (conf["server_url"]) passam por _requisitar: uma Session única, os cabeçalhos
# de autenticação montados num lugar só e o certificado VALIDADO. Os equipamentos da LAN (NVR, câmeras, OLT...) têm
# certificado autoassinado e continuam com verify=False nos módulos deles: isto aqui vale só para o servidor.
#
# Fallback: um agente em campo pode estar com https:// para um endereço cujo certificado não valida (IP, domínio
# interno). Exigir a validação de uma vez cortaria o contato dele com o servidor e com a OTA, sem conserto remoto.
# Por isso, na primeira falha de VERIFICAÇÃO do certificado, o processo avisa no log (uma vez) e segue sem validar
# até reiniciar, como nas versões anteriores. Os avisos chegam ao painel (log remoto) e mostram quais máquinas
# precisam de ajuste antes de a validação passar a ser obrigatória. Outros erros de TLS (conexão caída no meio do
# handshake etc.) não ligam o modo inseguro: são passageiros e desligar a validação não os resolve.
log = logging.getLogger("trilan.api")

_sessao: requests.Session | None = None
_trava = threading.Lock()
_tls_inseguro = False          # True depois da 1ª falha de certificado: o processo segue sem validar
_avisos_dados: set[str] = set()


def _obter_sessao() -> requests.Session:
    global _sessao
    with _trava:
        if _sessao is None:
            _sessao = requests.Session()
        return _sessao


def _cabecalhos(conf: dict, extra: dict | None = None) -> dict:
    headers = {"X-Client-ID": conf["client_id"], "X-API-Key": conf["api_key"]}
    if extra:
        headers.update(extra)
    return headers


def _url(conf: dict, caminho: str) -> str:
    return f"{str(conf['server_url']).rstrip('/')}{caminho}"


def _avisar_uma_vez(chave: str, mensagem: str) -> None:
    with _trava:
        if chave in _avisos_dados:
            return
        _avisos_dados.add(chave)
    # O aviso pode nascer dentro do envio de logs (send_logs), onde o log remoto descarta tudo para não entrar em
    # laço. Enfileirar não faz HTTP, então liberamos só esta linha para ela chegar ao painel.
    try:
        from src.application import log_remoto
        ctx = log_remoto._contexto_thread
    except Exception:
        ctx = None
    anterior = getattr(ctx, "enviando_logs", False) if ctx is not None else False
    try:
        if ctx is not None:
            ctx.enviando_logs = False
        log.warning(mensagem, extra={"enviar_servidor": True})
    finally:
        if ctx is not None:
            ctx.enviando_logs = anterior


def _cadeia_de_excecoes(exc: BaseException):
    """A exceção e as que estão dentro dela (__cause__, __context__, `reason` e args), cada uma uma vez só. O requests
    embrulha o erro real: requests -> urllib3 (MaxRetryError) -> NewConnectionError/ssl."""
    vistos = set()
    pendentes = [exc]
    while pendentes:
        e = pendentes.pop()
        if e is None or id(e) in vistos:
            continue
        vistos.add(id(e))
        yield e
        pendentes.extend([getattr(e, "__cause__", None), getattr(e, "__context__", None),
                          getattr(e, "reason", None)])
        pendentes.extend(a for a in getattr(e, "args", ()) if isinstance(a, BaseException))


def _falha_de_certificado(exc: BaseException) -> bool:
    """True quando o SSLError é a verificação do certificado (autoassinado, CA desconhecida, vencido, nome/IP que
    não bate)."""
    for e in _cadeia_de_excecoes(exc):
        if isinstance(e, ssl.SSLCertVerificationError) or type(e).__name__ == "CertificateError":
            return True
        texto = str(e).lower()
        if "certificate verify failed" in texto or "hostname mismatch" in texto or "doesn't match" in texto:
            return True
    return False


def _ativar_tls_inseguro(url: str, exc: BaseException) -> None:
    global _tls_inseguro
    with _trava:
        _tls_inseguro = True
    host = urlsplit(url).netloc or url
    _avisar_uma_vez(
        "tls-inseguro",
        f"[TLS] O certificado do servidor {host} não pôde ser validado ({type(exc).__name__}). O agente vai "
        f"continuar SEM validar o certificado até reiniciar (modo inseguro, como nas versões anteriores). "
        f"Ajuste a URL do servidor no agent.conf para https://server.suportetrilan.com.br (ou instale um "
        f"certificado válido): uma versão futura vai exigir a validação e esta máquina perderá o contato.",
    )


def _requisitar(conf: dict, metodo: str, caminho: str, *, headers_extra: dict | None = None,
                ao_repetir=None, **kwargs) -> requests.Response:
    """Chamada à API do servidor. `ao_repetir` (opcional) prepara o corpo para a 2ª tentativa (ex.: f.seek(0))."""
    url = _url(conf, caminho)
    headers = _cabecalhos(conf, headers_extra)
    sessao = _obter_sessao()
    if url.lower().startswith("http://"):
        _avisar_uma_vez(
            "http",
            f"[TLS] A URL do servidor ({urlsplit(url).netloc}) usa http://, sem criptografia: a API Key e os "
            f"backups trafegam abertos na rede. Troque para https://server.suportetrilan.com.br no agent.conf.",
        )
        return sessao.request(metodo, url, headers=headers, **kwargs)
    if _tls_inseguro:
        return sessao.request(metodo, url, headers=headers, verify=False, **kwargs)
    try:
        return sessao.request(metodo, url, headers=headers, verify=True, **kwargs)
    except requests.exceptions.SSLError as e:
        if not _falha_de_certificado(e):
            raise
        # A verificação falha no handshake, antes de o corpo sair: um iterador (upload em fluxo) ainda está intacto.
        _ativar_tls_inseguro(url, e)
        if ao_repetir is not None:
            ao_repetir()
        return sessao.request(metodo, url, headers=headers, verify=False, **kwargs)


def _post(conf: dict, caminho: str, **kwargs) -> requests.Response:
    return _requisitar(conf, "POST", caminho, **kwargs)


def _get(conf: dict, caminho: str, **kwargs) -> requests.Response:
    return _requisitar(conf, "GET", caminho, **kwargs)


# ── Novas tentativas no fim do backup (26/11/2026) ─────────────────────────────────────────────────────────────
# Na Horizontes, uma queda de DNS de menos de 1 minuto bem no fim do backup fez o relatório falhar e o agente
# descartou a rodada inteira (6 equipamentos OK). O relatório e o ZIP agora são tentados de novo, mas SÓ quando o
# pedido com certeza não chegou ao servidor: DNS, conexão recusada, tempo de conexão esgotado, ou 502/503 do proxy
# (Dokploy/Traefik com o backend fora). Um tempo de leitura esgotado ou uma conexão que caiu no meio não entram:
# o servidor pode ter gravado o relatório, e repetir criaria um backup duplicado e avançaria a fila do Cliente duas
# vezes.
ESPERAS_NOVA_TENTATIVA_S = (30, 60, 120, 240)  # ~7,5 min no total, além das 5 tentativas
_STATUS_SEM_PROCESSAR = (502, 503)


def _nao_chegou_ao_servidor(exc: BaseException) -> bool:
    """True quando o erro é anterior ao envio do pedido (nada foi processado no servidor). Percorre a cadeia de
    exceções (requests -> urllib3 MaxRetryError -> NewConnectionError/NameResolutionError)."""
    from urllib3.exceptions import ConnectTimeoutError, NewConnectionError

    if isinstance(exc, requests.exceptions.ConnectTimeout):
        return True
    if not isinstance(exc, requests.exceptions.ConnectionError) or isinstance(exc, requests.exceptions.SSLError):
        return False
    # NameResolutionError (urllib3 2.x) é subclasse de NewConnectionError
    if any(isinstance(e, (NewConnectionError, ConnectTimeoutError)) for e in _cadeia_de_excecoes(exc)):
        return True
    texto = str(exc)
    return any(t in texto for t in ("NameResolutionError", "NewConnectionError", "getaddrinfo failed",
                                    "Failed to resolve"))


def _com_novas_tentativas_servidor(fazer, descricao: str, esperas=None) -> requests.Response:
    """Roda `fazer()` (uma chamada ao servidor que devolve a Response) e repete após cada espera de
    `ESPERAS_NOVA_TENTATIVA_S` enquanto o pedido não chegou ao servidor. Esgotadas as tentativas, levanta o último
    erro ou devolve a última resposta (502/503), para quem chamou tratar como antes."""
    esperas = ESPERAS_NOVA_TENTATIVA_S if esperas is None else esperas
    for tentativa in range(len(esperas) + 1):
        ultima = tentativa == len(esperas)
        try:
            r = fazer()
        except Exception as e:
            if ultima or not _nao_chegou_ao_servidor(e):
                raise
            motivo = f"{type(e).__name__}: servidor inacessível"
        else:
            if ultima or r.status_code not in _STATUS_SEM_PROCESSAR:
                return r
            motivo = f"HTTP {r.status_code}"
        espera = esperas[tentativa]
        logging.warning(f"  {descricao}: {motivo}. Nova tentativa em {espera}s "
                        f"({tentativa + 2}/{len(esperas) + 1}).")
        time.sleep(espera)
    raise AssertionError("inalcançável")


def fetch_server_config(conf: dict) -> dict:
    """GET /agent/config: equipamentos (com senhas), agenda, senha do ZIP e nomes da máquina/cliente."""
    r = _get(conf, "/api/v1/agent/config", timeout=30)
    r.raise_for_status()
    try:
        return r.json()
    except ValueError as e:
        logging.error("Resposta do servidor nao é um JSON valido. Verifique a URL do servidor e a porta.")
        logging.error(f"URL acessada: {_url(conf, '/api/v1/agent/config')}")
        logging.error(f"Status Code: {r.status_code}")
        logging.error(f"Conteudo recebido: {r.text[:200]}")
        raise RuntimeError("Servidor retornou uma resposta invalida (provavelmente HTML em vez de JSON).") from e

def _gb(n_bytes) -> float:
    return round(n_bytes / (1024 ** 3), 2)


def _get_telemetry() -> dict:
    """Telemetria do ping: CPU (mede 1 s), rede por placa, RAM, discos, GPUs, hardware, SMART e estado do backup."""
    telemetry = {}
    try:
        import psutil

        # Rede por placa: duas leituras com 1 s entre elas (o tempo da medição da CPU)
        net_start = psutil.net_io_counters(pernic=True)
        telemetry["cpu_percent"] = psutil.cpu_percent(interval=1)
        net_end = psutil.net_io_counters(pernic=True)
        stats = psutil.net_if_stats()

        networks = []
        for nic, start_io in net_start.items():
            if not stats.get(nic) or not stats[nic].isup:
                continue
            if "Loopback" in nic or "Pseudo" in nic:
                continue
            end_io = net_end.get(nic)
            if not end_io:
                continue
            networks.append({
                "name": nic,
                "mbps_sent": round(((end_io.bytes_sent - start_io.bytes_sent) * 8) / 1_000_000, 2),
                "mbps_recv": round(((end_io.bytes_recv - start_io.bytes_recv) * 8) / 1_000_000, 2),
            })
        telemetry["networks"] = networks

        mem = psutil.virtual_memory()
        telemetry["ram_percent"] = mem.percent
        telemetry["ram_total_gb"] = _gb(mem.total)
        telemetry["ram_used_gb"] = _gb(mem.used)

        # Todos os discos / partições montadas
        disks = []
        try:
            partitions = psutil.disk_partitions(all=False)
        except Exception as e:
            logging.error(f"Erro ao listar particoes de disco: {e}")
            partitions = []

        seen_mountpoints = set()
        for p in partitions:
            norm_mount = (p.mountpoint or "").strip().upper()
            if not norm_mount or norm_mount in seen_mountpoints:
                continue
            if 'cdrom' in p.opts or not p.fstype:
                continue
            try:
                usage = psutil.disk_usage(p.mountpoint)
                seen_mountpoints.add(norm_mount)
                device_name = (p.device.rstrip('\\') if p.device else p.mountpoint.rstrip('\\')) or p.mountpoint
                disks.append({
                    "device": device_name, "mountpoint": p.mountpoint, "fstype": p.fstype, "percent": usage.percent,
                    "total_gb": _gb(usage.total), "used_gb": _gb(usage.used), "free_gb": _gb(usage.free),
                })
            except Exception:
                continue

        if not disks:
            try:
                disk = psutil.disk_usage('C:\\')
                disks.append({
                    "device": "C:", "mountpoint": "C:\\", "fstype": "NTFS", "percent": disk.percent,
                    "total_gb": _gb(disk.total), "used_gb": _gb(disk.used), "free_gb": _gb(disk.free),
                })
            except Exception:
                pass
        # Campos de um disco só (o C:, ou o primeiro): compatibilidade com versões anteriores da UI/API
        if disks:
            c_disk = next((d for d in disks if d["mountpoint"].upper().startswith("C:")), disks[0])
            telemetry["disk_percent"] = c_disk["percent"]
            telemetry["disk_total_gb"] = c_disk["total_gb"]
            telemetry["disk_free_gb"] = c_disk["free_gb"]

        telemetry["disks"] = disks
    except Exception as e:
        logging.error(f"Erro ao coletar psutil: {e}")
        
    try:
        import GPUtil
        gpus = GPUtil.getGPUs()
        if gpus:
            gpu = gpus[0]
            telemetry["gpu_percent"] = round(gpu.load * 100, 1)
            telemetry["gpu_memory_total"] = gpu.memoryTotal
            telemetry["gpu_memory_used"] = gpu.memoryUsed
            telemetry["gpu_name"] = gpu.name
            telemetry["gpu_temperature"] = gpu.temperature
            if len(gpus) > 1:
                telemetry["gpus"] = [{"nome": g.name, "uso_percent": round(g.load * 100, 1), "temperatura": g.temperature,
                                      "mem_usada_mb": g.memoryUsed, "mem_total_mb": g.memoryTotal} for g in gpus[1:]]
    except Exception:
        pass  # sem GPUtil, sem nvidia-smi ou sem placa NVIDIA

    # Placas Intel/AMD (contadores do Windows) e inventário de hardware (agente >= 1.1.81)
    try:
        from src.application import gpu_uso
        gpu_uso.completar(telemetry)
    except Exception as e:
        logging.warning(f"Uso das placas de vídeo ignorado neste ping: {e}")
    try:
        from src.application import hardware
        inventario = hardware.obter()
        if inventario is not None:
            telemetry["hardware"] = inventario
    except Exception as e:
        logging.warning(f"Inventário de hardware ignorado neste ping: {e}")

    # SMART dos discos físicos (só Windows; lido em segundo plano a cada 30 min, agente >= 1.1.76)
    try:
        from src.application import discos_fisicos
        fisicos = discos_fisicos.obter()
        if fisicos is not None:
            telemetry["discos_fisicos"] = fisicos
    except Exception as e:
        logging.warning(f"SMART dos discos ignorado neste ping: {e}")

    # O servidor não fecha a rodada do Cliente enquanto a máquina ainda está fazendo o backup
    from src.application import estado
    telemetry["backup_em_andamento"] = estado.backup_em_andamento
    # Há quanto tempo: o servidor deixa de esperar um backup que passou do razoável (travado) para reiniciar
    telemetry["backup_ha_min"] = estado.backup_ha_min()
    return telemetry

def _json_safe(obj):
    """Troca NaN/infinito por None: o GPUtil devolve NaN nos campos "[N/A]" do nvidia-smi e NaN quebra o JSON
    (derrubaria o ping inteiro)."""
    if isinstance(obj, float):
        return obj if math.isfinite(obj) else None
    if isinstance(obj, dict):
        return {k: _json_safe(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_json_safe(v) for v in obj]
    return obj

# Cadência do ping. Servidor que confirma "ping_longo" (>= 1.1.82) segura o ping até ~13 s esperando pedidos e responde
# na hora em que um aparece: o agente manda o seguinte logo depois (sempre há um ping aberto, então o pedido do painel
# ou da IA chega sem esperar). Sem a confirmação (servidor antigo ou falha), um ping a cada PING_INTERVALO_S, como antes.
PING_INTERVALO_S = 15
PING_LONGO_MIN_S = 2  # intervalo mínimo entre pings emendados (proteção contra laço apertado)


def espera_ate_o_proximo_ping(inicio: float, resposta, agora: float) -> float:
    """Segundos até o próximo ping. `inicio` = time.monotonic() do começo do ping anterior."""
    longo = isinstance(resposta, dict) and resposta.get("ping_longo") is True
    return max(0.0, inicio + (PING_LONGO_MIN_S if longo else PING_INTERVALO_S) - agora)


def ping_server(conf: dict, recursos_extra: tuple = ()) -> dict:
    """Ping com a telemetria: mantém a máquina online e traz os pedidos do painel. Com "ping_longo" o servidor segura
    a resposta até ~13 s esperando um pedido (long-polling)."""
    try:
        telemetry = _json_safe(_get_telemetry())
    except Exception as e:
        logging.error(f"Telemetria ignorada neste ping: {e}")
        telemetry = None
    from src.application.updater import CURRENT_VERSION
    # "recursos": o servidor só entrega cada tipo de pedido a quem declara saber executá-lo ("teste_conexao" >= 1.1.44;
    # "ping_longo" >= 1.1.82, ver espera_ate_o_proximo_ping). `recursos_extra`: os que o chamador acrescenta (os dois
    # serviços mandam "comando_alarme", >= 1.1.50). "versao": o painel mostra em Configuração da Máquina (>= 1.1.49).
    payload = {"telemetry": telemetry,
               "recursos": ["teste_conexao", "leitura_cameras", "status_cameras", "ping_longo", *recursos_extra],
               "versao": CURRENT_VERSION}
    r = _post(conf, "/api/v1/agent/ping", timeout=40, json=payload)
    r.raise_for_status()
    return r.json()


def _enviar_json(conf: dict, caminho: str, payload, timeout: int, erro: str) -> bool:
    """POST com JSON que só precisa saber se deu certo. Falha vira `logging.error("<erro>: <exceção>")` e False."""
    try:
        r = _post(conf, caminho, json=payload, timeout=timeout)
        r.raise_for_status()
        return True
    except Exception as e:
        logging.error(f"{erro}: {e}")
        return False


def send_rtsp_result(conf: dict, result: dict) -> bool:
    """Resultado do teste/captura RTSP pedido pelo painel."""
    return _enviar_json(conf, "/api/v1/agent/rtsp-result", result, 60, "Erro ao enviar resultado RTSP")


def send_conexao_progresso(conf: dict, estado: dict) -> bool:
    """Andamento do "Testar conexão" (estado inteiro a cada etapa)."""
    return _enviar_json(conf, "/api/v1/agent/conexao-progresso", estado, 20,
                        "Erro ao enviar o progresso do teste de conexao")


def send_leitura_cameras(conf: dict, envio: dict) -> bool:
    """Câmeras lidas a pedido do painel (lista e, depois, com a gravação verificada)."""
    return _enviar_json(conf, "/api/v1/agent/cameras/leitura", _json_safe(envio), 60,
                        "Erro ao enviar a leitura das cameras")


def send_gravacao_reverificada(conf: dict, equipamento_id: str, cameras: list) -> bool:
    """Dias de gravação que faltavam no relatório e foram checados depois do backup. Repetir não duplica nada."""
    return _enviar_json(conf, "/api/v1/agent/cameras/gravacao", {"equipamento_id": equipamento_id, "cameras": cameras},
                        60, "Erro ao enviar a nova checagem da gravacao")


def upload_night_image(conf: dict, payload: dict) -> bool:
    try:
        r = _post(conf, "/api/v1/agent/nvr-cameras/night-image", json=payload, timeout=60)
        r.raise_for_status()
        data = r.json()
        if data.get("status") == "error":
            logging.error(f"Erro na API (night image): {data.get('message')}")
            return False
        return True
    except Exception as e:
        logging.error(f"Erro ao enviar night image: {e}")
        return False


def send_presenca_cameras(conf: dict, equipamentos: list) -> bool:
    return _enviar_json(conf, "/api/v1/agent/cameras/status", {"equipamentos": equipamentos}, 60,
                        "Erro ao enviar presenca de cameras")


def send_status_olts(conf: dict, equipamentos: list) -> bool:
    return _enviar_json(conf, "/api/v1/agent/olt/status", {"equipamentos": equipamentos}, 60,
                        "Erro ao enviar status das OLTs")


def send_status_antenas(conf: dict, equipamentos: list) -> bool:
    return _enviar_json(conf, "/api/v1/agent/antenas/status", {"equipamentos": equipamentos}, 60,
                        "Erro ao enviar status das antenas")


def send_status_pabx(conf: dict, equipamentos: list) -> bool:
    return _enviar_json(conf, "/api/v1/agent/pabx/status", {"equipamentos": equipamentos}, 60,
                        "Erro ao enviar status do PABX")


def send_status_alarmes(conf: dict, equipamentos: list) -> bool:
    return _enviar_json(conf, "/api/v1/agent/defense/alarmes/status", {"equipamentos": equipamentos}, 60,
                        "Erro ao enviar status dos alarmes")


def send_status_hikcentral(conf: dict, equipamentos: list) -> bool:
    return _enviar_json(conf, "/api/v1/agent/hikcentral/status", {"equipamentos": equipamentos}, 60,
                        "Erro ao enviar a leitura do HikCentral")


def send_resultado_comando_alarme(conf: dict, sucesso: bool, mensagem: str) -> bool:
    return _enviar_json(conf, "/api/v1/agent/defense/alarmes/comando-resultado",
                        {"sucesso": bool(sucesso), "mensagem": str(mensagem or "")[:500]}, 30,
                        "Erro ao enviar resultado do comando de alarme")


def send_resultado_provisionamento_onu(conf: dict, resultado: dict) -> bool:
    """Resultado do provisionamento de ONU (`onu_task`), ja com a senha PPPoE mascarada."""
    payload = {"sucesso": bool(resultado.get("sucesso")), "mensagem": str(resultado.get("mensagem") or "")[:500],
               "familia": resultado.get("familia"), "saida": list(resultado.get("saida") or [])[:40]}
    if resultado.get("nome_aplicado") is not None:  # >= 1.2.5 (a 1.2.4 gravava o nome mas nao mandava este campo)
        payload["nome_aplicado"] = bool(resultado["nome_aplicado"])
    return _enviar_json(conf, "/api/v1/agent/olt/onu/provisionamento-resultado", payload, 30,
                        "Erro ao enviar resultado do provisionamento de ONU")


def post_report(conf: dict, started_at: datetime, finished_at: datetime,
                resultados: list, trigger: str, agendado_para: datetime | None = None) -> str | None:
    payload = {
        "started_at": started_at.isoformat(),
        "finished_at": finished_at.isoformat(),
        "status": (
            "OK" if all(r["status"] == "OK" for r in resultados) else
            "ERROR" if all(r["status"] == "ERRO" for r in resultados) else "PARTIAL"
        ),
        # campo nvr_results mantido por compatibilidade com o servidor; inclui tipo do equipamento
        "nvr_results": [
            {
                "nome": r["nome"],
                "tipo": r.get("tipo") or "NVR",
                "status": r["status"],
                "cameras": r.get("cameras") or [],
                "telemetria": r.get("telemetria"),
                # Por que não ficou OK (1.1.69): o painel mostra; servidor antigo ignora o campo
                **({"motivo": str(r["motivo"])[:500]} if r.get("motivo") else {}),
            }
            for r in resultados
        ],
        "trigger": trigger,
    }
    if agendado_para is not None:
        # Horário da agenda (hora local): o servidor separa a rodada/e-mail do Cliente por horário (1.1.75)
        payload["agendado_para"] = agendado_para.replace(second=0, microsecond=0).isoformat()
    try:
        r = _com_novas_tentativas_servidor(
            lambda: _post(conf, "/api/v1/agent/backup/report", json=payload, timeout=30),
            "Envio do relatorio",
        )
        r.raise_for_status()
        try:
            resp_data = r.json()
            backup_id = resp_data["backup_id"]
        except ValueError:
            logging.error(f"  Resposta nao-JSON ao enviar relatorio. Conteudo: {r.text[:200]}")
            return None
            
        logging.info(f"  Relatorio enviado. backup_id={backup_id}")
        return backup_id
    except Exception as e:
        logging.error(f"  Erro ao enviar relatorio: {e}")
        return None

def upload_zip(conf: dict, backup_id: str, zip_path: Path, device_type: str = "NVR") -> bool:
    def _enviar():
        with open(zip_path, "rb") as f:
            # O requests lê o arquivo ao montar o corpo: se a 1ª tentativa cair no fallback de TLS, volta ao início
            return _post(
                conf, f"/api/v1/agent/backup/upload/{backup_id}",
                params={"device_type": device_type},
                files={"file": (zip_path.name, f, "application/zip")},
                timeout=TIMEOUT_SERVER,
                ao_repetir=lambda: f.seek(0),
            )

    try:
        # Cada nova tentativa reabre o arquivo (o corpo é lido do início)
        r = _com_novas_tentativas_servidor(_enviar, f"Envio do ZIP ({device_type})")
        r.raise_for_status()
        try:
            resp_json = r.json()
        except ValueError:
            resp_json = r.text[:100]
        logging.info(f"  ZIP ({device_type}) enviado ao servidor. Resposta: {resp_json}")
        return True
    except Exception as e:
        logging.error(f"  Erro ao enviar ZIP ({device_type}): {e}")
        return False


# ── Backup guardado no servidor (equipamento com "backup só quando pedido", 1.1.96) ───────────────────────────
# Backups de vários GB (Digifort da Quinta do Golfe: 2 a 8 GB) caíam num POST único (413 / conexão abortada). Este
# envio vai em partes de 32 MB e retoma: o servidor guarda o arquivo parcial e diz quanto já recebeu (409 com
# `recebido` quando a parte não começa onde ele parou). Uma parte repetida não duplica nada.
PARTE_GUARDADO_BYTES = 32 * 1024 * 1024
ESPERAS_PARTE_GUARDADO_S = (10, 30, 60, 120, 300)


def sha256_arquivo(caminho: Path) -> str:
    import hashlib
    h = hashlib.sha256()
    with open(caminho, "rb") as f:
        for bloco in iter(lambda: f.read(1024 * 1024), b""):
            h.update(bloco)
    return h.hexdigest()


def _recebido_do_409(r: requests.Response):
    try:
        valor = r.json().get("recebido")
        return int(valor) if valor is not None else None
    except (ValueError, AttributeError, TypeError):
        return None


def enviar_backup_guardado(conf: dict, equipamento_id: str, caminho_zip: Path, sha256: str | None = None,
                           esperas=ESPERAS_PARTE_GUARDADO_S, parte_bytes: int = PARTE_GUARDADO_BYTES) -> bool:
    """Envia o ZIP do equipamento em partes e conclui (o servidor confere o SHA-256 e troca o guardado).
    Devolve True quando concluiu. Em falha, devolve False: a próxima rodada chama de novo e o servidor retoma
    do ponto em que parou (mesmo nome, tamanho e SHA-256)."""
    caminho_zip = Path(caminho_zip)
    base = f"/api/v1/agent/backup-guardado/{equipamento_id}"
    tamanho = caminho_zip.stat().st_size
    sha256 = sha256 or sha256_arquivo(caminho_zip)
    try:
        r = _com_novas_tentativas_servidor(
            lambda: _post(conf, f"{base}/envio", json={"nome": caminho_zip.name, "tamanho": tamanho,
                                                       "sha256": sha256}, timeout=TIMEOUT_SERVER),
            "Início do envio do backup guardado")
        r.raise_for_status()
        dados = r.json()
        envio_id, recebido = dados["envio_id"], int(dados.get("recebido") or 0)
    except Exception as e:
        logging.error(f"  Backup guardado: não foi possível iniciar o envio: {e}")
        return False
    if recebido:
        logging.info(f"  Backup guardado: retomando o envio em {_gb(recebido)} de {_gb(tamanho)} GB.")

    falhas = 0
    ultimo_log = time.monotonic()
    with open(caminho_zip, "rb") as f:
        while recebido < tamanho:
            f.seek(recebido)
            parte = f.read(parte_bytes)
            try:
                r = _requisitar(conf, "PUT", f"{base}/envio/{envio_id}", params={"inicio": recebido},
                                data=parte, timeout=TIMEOUT_SERVER * 3,
                                headers_extra={"Content-Type": "application/octet-stream"})
                if r.status_code == 409:
                    novo = _recebido_do_409(r)
                    if novo is None:
                        r.raise_for_status()
                    recebido = novo
                    continue
                r.raise_for_status()
                recebido = int(r.json().get("recebido", recebido + len(parte)))
                falhas = 0
            except Exception as e:
                status = getattr(getattr(e, "response", None), "status_code", None)
                if status in (404, 413, 422) or falhas >= len(esperas):
                    logging.error(f"  Backup guardado: envio interrompido em {_gb(recebido)} de {_gb(tamanho)} GB "
                                  f"({e}). Continua na próxima rodada.")
                    return False
                espera = esperas[falhas]
                falhas += 1
                logging.warning(f"  Backup guardado: falha numa parte ({type(e).__name__}). Nova tentativa em "
                                f"{espera}s ({falhas}/{len(esperas)}).")
                time.sleep(espera)
                continue
            if time.monotonic() - ultimo_log >= 60:
                ultimo_log = time.monotonic()
                logging.info(f"  Backup guardado: {_gb(recebido)} de {_gb(tamanho)} GB enviados.")

    try:
        r = _com_novas_tentativas_servidor(
            lambda: _post(conf, f"{base}/envio/{envio_id}/concluir", timeout=TIMEOUT_SERVER * 5),
            "Conclusão do backup guardado")
        if r.status_code >= 400:
            logging.error(f"  Backup guardado: o servidor recusou a conclusão (HTTP {r.status_code}): {r.text[:200]}")
            return False
    except Exception as e:
        logging.error(f"  Backup guardado: erro ao concluir o envio: {e}")
        return False
    logging.info(f"  Backup guardado no servidor: {caminho_zip.name} ({_gb(tamanho)} GB).")
    return True


def enviar_backup_guardado_fluxo(conf: dict, equipamento_id: str, nome_zip: str, pedacos) -> bool:
    """Envio em fluxo (túnel do Mikrotik) de backup completo sob demanda, sem gravar no roteador."""
    try:
        r = _requisitar(
            conf, "PUT", f"/api/v1/agent/backup-guardado/{equipamento_id}/fluxo",
            headers_extra={"Content-Type": "application/zip"},
            params={"nome": nome_zip},
            data=pedacos,
            timeout=TIMEOUT_SERVER * 5,
        )
        r.raise_for_status()
        logging.info(f"  Backup guardado no servidor (fluxo): {nome_zip}.")
        return True
    except Exception as e:
        logging.error(f"  Backup guardado: falha no envio em fluxo: {e}")
        return False


def upload_zip_stream(conf: dict, backup_id: str, nome_zip: str, pedacos, device_type: str = "MIXED") -> bool:
    """Envio em túnel (agente do Mikrotik): `pedacos` é um iterador de bytes (o ZIP sendo montado) e o corpo vai em
    pedaços (Transfer-Encoding: chunked), sem arquivo no disco. Se o iterador falhar no meio, a conexão cai e o
    servidor descarta o que recebeu."""
    try:
        r = _requisitar(
            conf, "PUT", f"/api/v1/agent/backup/upload-stream/{backup_id}",
            headers_extra={"Content-Type": "application/zip"},
            params={"device_type": device_type, "nome": nome_zip},
            data=pedacos,
            timeout=TIMEOUT_SERVER,
        )
        r.raise_for_status()
        try:
            resp_json = r.json()
        except ValueError:
            resp_json = r.text[:100]
        logging.info(f"  ZIP ({device_type}) enviado ao servidor em fluxo. Resposta: {resp_json}")
        return True
    except Exception as e:
        logging.error(f"  Erro ao enviar ZIP em fluxo ({device_type}): {e}")
        return False


def corrigir_resultado(conf: dict, backup_id: str, nome: str, status: str) -> bool:
    """Corrige no servidor o status de um equipamento do relatório (o do túnel sai antes do envio, provisório)."""
    try:
        r = _post(conf, f"/api/v1/agent/backup/{backup_id}/resultado", json={"nome": nome, "status": status},
                  timeout=30)
        r.raise_for_status()
        return True
    except Exception as e:
        logging.error(f"  Erro ao corrigir o resultado de {nome}: {e}")
        return False


def send_eventos_sistema(conf: dict, eventos: list) -> bool:
    """Eventos de disco, NTFS e energia do log do Windows (agrupados por hora)."""
    try:
        r = _post(conf, "/api/v1/agent/eventos-sistema", json={"eventos": eventos}, timeout=60)
        r.raise_for_status()
        return True
    except Exception as e:
        logging.warning(f"Eventos do Windows nao enviados (tenta de novo): {e}")
        return False


def send_logs(conf: dict, logs: list) -> bool:
    """Envia lote de logs do agente para a API do servidor."""
    try:
        r = _post(conf, "/api/v1/agent/logs", json={"logs": logs}, timeout=30)
        r.raise_for_status()
        return True
    except Exception:
        # Crucial: NUNCA chamar logging.error aqui para evitar laço de log infinito (o aviso único de TLS de
        # _requisitar só enfileira a linha, sem HTTP)
        return False
