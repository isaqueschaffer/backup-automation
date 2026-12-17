import base64
import logging
import re
import socket
import urllib.parse
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from typing import Dict, Any

from src.vms.defense_senhas import testar_com_senha_do_defense

def _mascarar(txt: str) -> str:
    """Oculta credenciais de URLs (rtsp://user:senha@host) antes de logar/enviar stderr do ffmpeg."""
    return re.sub(r'//[^@/\s]*@', '//***@', txt or "")


def _ffmpeg_exe() -> str:
    """ffmpeg do sistema (Linux/Mikrotik: o imageio-ffmpeg não traz binário ARM); no Windows, o do imageio-ffmpeg."""
    import shutil
    if sys.platform != "win32":
        achado = shutil.which("ffmpeg")
        if achado:
            return achado
    import imageio_ffmpeg
    return imageio_ffmpeg.get_ffmpeg_exe()


def _capturar_frame_ffmpeg(ffmpeg_exe: str, rtsp_url: str, transport: str = "tcp",
                           skip_nokey: bool = True, timeout: int = 6) -> tuple:
    """Executa o ffmpeg para capturar 1 frame via RTSP. Retorna (bytes_jpeg | None, stderr_str)."""
    cmd = [
        ffmpeg_exe, "-y",
        "-rtsp_transport", transport,
        "-timeout", "5000000",
    ]
    if skip_nokey:
        cmd.extend(["-skip_frame", "nokey"])
    cmd.extend([
        "-i", rtsp_url,
        "-vframes", "1",
        "-update", "1",
        "-f", "image2pipe",
        "-vcodec", "mjpeg",
        "-"
    ])
    try:
        res = subprocess.run(cmd, capture_output=True, timeout=timeout)
        if res.returncode == 0 and len(res.stdout) > 1000:
            return res.stdout, ""
        stderr_txt = _mascarar(res.stderr.decode('utf-8', errors='ignore')) if res.stderr else "ffmpeg retornou vazio"
        return None, stderr_txt
    except subprocess.TimeoutExpired as e:
        # A última linha do ffmpeg diz até onde chegou (conectou? achou o vídeo?): sem ela o motivo era só o tempo
        ultima = _ultima_linha(e.stderr)
        return None, f"Tempo esgotado ({timeout}s) via {transport.upper()}" + (f" [ffmpeg: {ultima}]" if ultima else "")
    except Exception as e:
        return None, _mascarar(str(e))


def _quadro_do_playback(ffmpeg_exe: str, rtsp_url: str, timeout: int) -> tuple:
    """1 quadro-chave de um playback RTSP (TCP). Retorna (bytes_jpeg | None, stderr sem credenciais).
    subprocess.TimeoutExpired sobe para quem chamou (cada captura trata o tempo esgotado do seu jeito)."""
    cmd = [ffmpeg_exe, "-y", "-rtsp_transport", "tcp", "-skip_frame", "nokey",
           "-i", rtsp_url, "-vframes", "1", "-update", "1", "-f", "image2pipe", "-vcodec", "mjpeg", "-"]
    result = subprocess.run(cmd, capture_output=True, timeout=timeout)
    if result.returncode == 0 and len(result.stdout) > 1000:
        return result.stdout, ""
    return None, _mascarar(result.stderr.decode('utf-8', errors='ignore'))


def _ultima_linha(stderr) -> str:
    """Última linha não vazia da saída do ffmpeg, sem credenciais e curta (vai para o motivo no painel)."""
    if isinstance(stderr, bytes):
        stderr = stderr.decode("utf-8", errors="ignore")
    linhas = [linha.strip() for linha in (stderr or "").splitlines() if linha.strip()]
    return _mascarar(linhas[-1])[:90] if linhas else ""


def _foto_hikvision(ip: str, usuario: str, senha: str, canal) -> tuple:
    """Foto da câmera pela API HTTP da Hikvision (ISAPI), sem RTSP: a câmera gera o JPEG na hora, então não depende
    de quadro-chave nem da taxa de quadros (DS-2CD1101-I do CFTV 01 - Navarro: RTSP sempre em tempo esgotado e a
    API HTTP respondendo). Retorna (bytes_jpeg | None, motivo)."""
    import requests
    from src.utils.http import fazer_get

    ch = int(canal) if canal else 1
    motivo = "a câmera não devolveu imagem"
    for caminho in (f"/ISAPI/Streaming/channels/{ch}01/picture", f"/Streaming/channels/{ch}01/picture"):
        try:
            r = fazer_get(f"http://{ip}{caminho}", usuario, senha, timeout=5)
        except requests.RequestException as e:
            return None, f"sem resposta HTTP ({e.__class__.__name__})"
        if r.status_code == 200 and r.content[:2] == b"\xff\xd8" and len(r.content) > 1000:
            return r.content, ""
        if r.status_code in (401, 403):
            return None, "usuário ou senha recusados"  # para aqui: outra tentativa errada pode bloquear o usuário
        motivo = f"HTTP {r.status_code}"
    return None, motivo


def _porta_rtsp_aberta(ip: str) -> bool:
    """A porta RTSP (554) aceita conexão? Usar só depois de uma captura falhar (ver test_rtsp_camera)."""
    try:
        socket.create_connection((ip, 554), timeout=5).close()
        return True
    except OSError:
        return False


# Tecvoz: o caminho RTSP muda por linha de modelo (prefixo). Fontes não oficiais (camlytics/iSpyConnect); a raiz
# para a linha HLC e para os modelos sem caminho publicado foi informada pelo usuário.
_CAMINHOS_TECVOZ = (("HLC-", "/"), ("THK-ICB", "/Streaming/Channels/1"), ("THK-IDM", "/cam1/onvif-h264"))


def _caminhos_tecvoz(modelo: str) -> list:
    """Caminhos a tentar: o do prefixo do modelo primeiro; sem prefixo conhecido ("Tecvoz"), todos em ordem."""
    modelo = modelo.upper()
    certos = [caminho for prefixo, caminho in _CAMINHOS_TECVOZ if prefixo in modelo]
    return list(dict.fromkeys(certos + [caminho for _, caminho in _CAMINHOS_TECVOZ]))


def test_rtsp_camera(task: Dict[str, Any]) -> Dict[str, Any]:
    """Testa a conexão RTSP da câmera localmente pelo agente e retorna a imagem em base64.
    Tenta até 4 URLs candidatas via TCP (com fallback seletivo para UDP em falhas de conexão/tempo)
    e acumula os motivos das tentativas, respeitando prazo total e interrompendo em 401."""
    senha_pura = task.get("password", "navarro@123")
    senha_enc = urllib.parse.quote(senha_pura, safe='')
    usuario = task.get("username", "admin")
    modelo = task.get("modelo", "")
    ip = task.get("ip", "").strip()
    canal = task.get("canal")

    if not ip or ip == "N/A":
        return {"success": False, "error_message": "Câmera sem endereço IP configurado."}

    nvr_canal = bool(canal) or bool(task.get("stream_principal"))
    marca = task.get("marca") or ""

    direct_cam = task.get("direct_camera", False)
    mod_upper = modelo.upper()
    marca_upper = marca.upper()

    eh_motorola = "MOTOROLA" in marca_upper or "MOTOROLA" in mod_upper or mod_upper.startswith("MTI")
    eh_onvif = "ONVIF" in mod_upper or "ONVIF" in marca_upper
    eh_grandstream = "GRANDSTREAM" in mod_upper or "GRANDSTREAM" in marca_upper or mod_upper.startswith("GXV")
    eh_intelbras = "INTELBRAS" in mod_upper or "INTELBRAS" in marca_upper or mod_upper.startswith("VIP")
    eh_tecvoz = any(t in f"{marca_upper} {mod_upper}" for t in ("TECVOZ", "THK-", "HLC-"))

    # Canal de DVR/NVR (Galeria do Defense/Digifort, câmera com `canal_rtsp`): o modelo padrão é ONVIF e o canal tem de
    # entrar na URL; as URLs de câmera ONVIF avulsa (profile1...) devolveriam sempre a imagem do canal 1
    gravador = bool(task.get("gravador"))

    urls_candidatas = []
    eh_hikvision = False
    if eh_onvif and gravador:
        ch = canal if canal else 1
        urls_candidatas.append(f"rtsp://{usuario}:{senha_enc}@{ip}:554/cam/realmonitor?channel={ch}&subtype=0&unicast=true&proto=Onvif")
        urls_candidatas.append(f"rtsp://{usuario}:{senha_enc}@{ip}:554/cam/realmonitor?channel={ch}&subtype=0")
        urls_candidatas.append(f"rtsp://{usuario}:{senha_enc}@{ip}:554/Streaming/Channels/{ch}01")
        urls_candidatas.append(f"rtsp://{usuario}:{senha_enc}@{ip}:554/profile{ch}")
    elif eh_tecvoz and not gravador and (direct_cam or not canal):
        # Só câmera avulsa: canal de gravador segue as URLs com canal, senão viria sempre a imagem do canal 1
        urls_candidatas += [f"rtsp://{usuario}:{senha_enc}@{ip}:554{c}" for c in _caminhos_tecvoz(modelo)]
    elif eh_motorola and not direct_cam and canal and int(canal) > 1:
        # NVR tradicional Motorola (NVMS-9000) com canais de hardware
        urls_candidatas.append(f"rtsp://{usuario}:{senha_enc}@{ip}:554/chID={canal}&streamType=main")
        urls_candidatas.append(f"rtsp://{usuario}:{senha_enc}@{ip}:554/?chID={canal}&streamType=main")
        urls_candidatas.append(f"rtsp://{usuario}:{senha_enc}@{ip}:554/profile{canal}")
    elif eh_motorola or eh_onvif:
        # Câmera IP Motorola (ex: MTIDM022603) ou ONVIF Profile S padrão
        ch = canal if canal else 1
        urls_candidatas.append(f"rtsp://{usuario}:{senha_enc}@{ip}:554/profile1")
        urls_candidatas.append(f"rtsp://{usuario}:{senha_enc}@{ip}:554/profile2")
        urls_candidatas.append(f"rtsp://{usuario}:{senha_enc}@{ip}:554/live/ch0")
        urls_candidatas.append(f"rtsp://{usuario}:{senha_enc}@{ip}:554/live/ch1")
        urls_candidatas.append(f"rtsp://{usuario}:{senha_enc}@{ip}:554/?chID={ch}&streamType=main")
        urls_candidatas.append(f"rtsp://{usuario}:{senha_enc}@{ip}:554/chID={ch}&streamType=main")
        urls_candidatas.append(f"rtsp://{usuario}:{senha_enc}@{ip}:554/onvif1")
        urls_candidatas.append(f"rtsp://{usuario}:{senha_enc}@{ip}:554/cam/realmonitor?channel={ch}&subtype=0")
    elif eh_grandstream:
        urls_candidatas.append(f"rtsp://{usuario}:{senha_enc}@{ip}:554/4")
        urls_candidatas.append(f"rtsp://{usuario}:{senha_enc}@{ip}:554/0")
    elif eh_intelbras:
        ch = canal if canal else 1
        subtype = 0 if nvr_canal else 1
        urls_candidatas.append(f"rtsp://{usuario}:{senha_enc}@{ip}:554/cam/realmonitor?channel={ch}&subtype={subtype}")
        if subtype == 0:
            urls_candidatas.append(f"rtsp://{usuario}:{senha_enc}@{ip}:554/cam/realmonitor?channel={ch}&subtype=1")
    else:
        # Hikvision e genéricos com fallback ONVIF
        eh_hikvision = True
        ch_num = canal if canal else 1
        ch_str = f"{ch_num}01" if nvr_canal else f"{ch_num}02"
        urls_candidatas.append(f"rtsp://{usuario}:{senha_enc}@{ip}:554/Streaming/Channels/{ch_str}")
        if nvr_canal:
            urls_candidatas.append(f"rtsp://{usuario}:{senha_enc}@{ip}:554/Streaming/Channels/{ch_num}02")
        urls_candidatas.append(f"rtsp://{usuario}:{senha_enc}@{ip}:554/cam/realmonitor?channel={ch_num}&subtype=0")
        urls_candidatas.append(f"rtsp://{usuario}:{senha_enc}@{ip}:554/profile1")
        urls_candidatas.append(f"rtsp://{usuario}:{senha_enc}@{ip}:554/Streaming/Channels/{ch_num}")

    # Garante remoção de URLs duplicadas preservando a ordem
    urls_candidatas = list(dict.fromkeys(urls_candidatas))

    ffmpeg_exe = _ffmpeg_exe()

    # A porta 554 só é conferida depois que a 1ª tentativa falha, nunca antes do ffmpeg: Hikvision antigas
    # (ex.: DS-2CD2012-I) ficam ~18s sem atender o RTSP depois de uma conexão TCP aberta e fechada sem
    # requisição, e a captura estourava o tempo (medido na CFTV 01 - Navarro: 0,06s sem a sonda, 18,4s com ela).
    porta_conferida = False

    # Limite rigoroso de segurança: no máximo 4 URLs diferentes
    urls = urls_candidatas[:4]
    prazo_max = time.monotonic() + 40.0
    motivos = []
    recusado = False

    for url in urls:
        caminho_curto = url.split(":554", 1)[-1]
        if prazo_max - time.monotonic() < 4.0:
            break

        # 1. Tentativa TCP
        timeout_tcp_desejado = 18 if url == urls[0] else 8
        timeout_efetivo = min(timeout_tcp_desejado, max(1, int(prazo_max - time.monotonic())))
        jpeg_bytes, stderr_txt = _capturar_frame_ffmpeg(
            ffmpeg_exe, url, transport="tcp", skip_nokey=True, timeout=timeout_efetivo
        )
        if jpeg_bytes:
            b64_str = base64.b64encode(jpeg_bytes).decode('utf-8')
            return {"success": True, "error_message": None, "image_base64": b64_str}

        stderr_txt = stderr_txt or "Falha desconhecida"
        if "401 Unauthorized" in stderr_txt:
            recusado = True
            logging.warning(f"Câmera {ip} retornou 401 Unauthorized. Abortando imediatamente para prevenir lockout.")
            motivos.append(f"TCP {caminho_curto}: Usuário ou senha RTSP recusados pela câmera (interrompido na 1ª tentativa para evitar bloqueio)")
            break

        # IP errado ou câmera desligada: para aqui em vez de esgotar todas as tentativas
        if not porta_conferida:
            porta_conferida = True
            if not _porta_rtsp_aberta(ip):
                return {"success": False, "error_message": f"Porta RTSP 554 inacessível em {ip} (IP incorreto, câmera desligada ou bloqueio de rede)"}

        motivo = stderr_txt if "Tempo esgotado" in stderr_txt else _motivo_ao_vivo(stderr_txt)
        if motivo.startswith("Caminho RTSP não encontrado"):
            motivo = "Caminho RTSP não encontrado"
        entrada_motivo = f"TCP {caminho_curto}: {motivo}"
        if not motivos or motivos[-1] != entrada_motivo:
            motivos.append(entrada_motivo)

        # Verificar se deve tentar UDP:
        # NÃO tentar UDP se erro for 401, 404 ("404 Not Found"), 400 ("400 Bad Request") ou 453/503.
        # Tentar UDP somente se a falha TCP for de tempo ("Tempo esgotado") ou de conexão.
        nao_tentar_udp = any(cod in stderr_txt for cod in [
            "401 Unauthorized", "404 Not Found", "400 Bad Request",
            "453 Not Enough Bandwidth", "503 Service Unavailable",
        ])
        erros_conexao = ["Connection reset", "Connection refused", "timed out", "Invalid data found"]
        eh_elegivel_udp = not nao_tentar_udp and ("Tempo esgotado" in stderr_txt or any(err in stderr_txt for err in erros_conexao))

        if eh_elegivel_udp:
            if prazo_max - time.monotonic() < 4.0:
                break
            timeout_udp_desejado = 8 if url == urls[0] else 6
            timeout_efetivo_udp = min(timeout_udp_desejado, max(1, int(prazo_max - time.monotonic())))
            jpeg_bytes_udp, stderr_txt_udp = _capturar_frame_ffmpeg(
                ffmpeg_exe, url, transport="udp", skip_nokey=True, timeout=timeout_efetivo_udp
            )
            if jpeg_bytes_udp:
                b64_str = base64.b64encode(jpeg_bytes_udp).decode('utf-8')
                return {"success": True, "error_message": None, "image_base64": b64_str}

            stderr_txt_udp = stderr_txt_udp or "Falha desconhecida"
            if "401 Unauthorized" in stderr_txt_udp:
                recusado = True
                logging.warning(f"Câmera {ip} retornou 401 Unauthorized. Abortando imediatamente para prevenir lockout.")
                motivos.append(f"UDP {caminho_curto}: Usuário ou senha RTSP recusados pela câmera (interrompido na 1ª tentativa para evitar bloqueio)")
                break

            motivo_udp = stderr_txt_udp if "Tempo esgotado" in stderr_txt_udp else _motivo_ao_vivo(stderr_txt_udp)
            if motivo_udp.startswith("Caminho RTSP não encontrado"):
                motivo_udp = "Caminho RTSP não encontrado"
            entrada_udp = f"UDP {caminho_curto}: {motivo_udp}"
            if not motivos or motivos[-1] != entrada_udp:
                motivos.append(entrada_udp)

    # Hikvision: o RTSP falhou (sem ser senha recusada, que já bloquearia a conta) -> foto pela API HTTP
    if eh_hikvision and not recusado:
        jpeg_http, motivo_http = _foto_hikvision(ip, usuario, senha_pura, canal)
        if jpeg_http:
            logging.info(f"Câmera {ip}: RTSP sem imagem; foto obtida pela API HTTP da Hikvision.")
            return {"success": True, "error_message": None, "image_base64": base64.b64encode(jpeg_http).decode("utf-8")}
        motivos.insert(0, f"Foto HTTP: {motivo_http}")

    if motivos:
        msg = "; ".join(motivos)
        if "Caminho RTSP não encontrado" in msg:
            msg += " (confira o modelo da câmera: Hikvision, Intelbras, Grandstream, Tecvoz ou ONVIF)"
        msg = msg[:320]
        return {"success": False, "error_message": f"FALHA RTSP ({ip}): {msg}"}

    return {"success": False, "error_message": f"FALHA RTSP ({ip}): Falha ao conectar via RTSP."}


def _motivo_ffmpeg(stderr: str) -> str:
    stderr = _mascarar(stderr)
    if "401 " in stderr or "401 Unauthorized" in stderr:
        return "Usuário/senha RTSP recusados"
    if any(e in stderr for e in ["400 Bad Request", "404 Not Found", "453 Not Enough Bandwidth"]):
        return "NVR não entregou o trecho gravado"
    if any(e in stderr for e in ["454 Session Not Found", "503 Service Unavailable"]):
        return "NVR sem sessões de playback livres"
    if "Connection refused" in stderr or "timed out" in stderr:
        return "Porta RTSP 554 inacessível"
    if "TIMEOUT_25S" in stderr:
        return "Tempo esgotado ao ler o vídeo (25s)"
    
    linhas = [line.strip() for line in stderr.split('\n') if line.strip()]
    if linhas:
        ultima_linha = linhas[-1]
        return ultima_linha[:150]
    return "Erro desconhecido"


def _motivo_ao_vivo(stderr: str) -> str:
    """Motivo legível da falha de captura ao vivo de uma câmera (sem credenciais)."""
    stderr = _mascarar(stderr)
    if "401 Unauthorized" in stderr:
        return "Usuário/senha RTSP recusados pela câmera"
    if any(e in stderr for e in ["404 Not Found", "400 Bad Request"]):
        return "Caminho RTSP não encontrado: confira o modelo da câmera (Hikvision, Intelbras, Grandstream, Tecvoz ou ONVIF)"
    if any(e in stderr for e in ["Connection refused", "timed out", "No route to host", "Network is unreachable"]):
        return "Porta RTSP 554 inacessível"
    linhas = [linha.strip() for linha in stderr.split('\n') if linha.strip()]
    if linhas:
        return "Falha ao capturar: " + linhas[-1][:150]
    return "Falha ao capturar: a câmera não retornou imagem"

# Falhas de vídeo seguidas (por câmera) antes de desistir da imagem da noite no backup
MAX_FALHAS_CAPTURA = 2

# Interpretação do horário de playback que funcionou por NVR: "local" ou "utc"
_MODO_HORARIO_MOTOROLA = {}


def _frame_motorola(ffmpeg_exe, ip, usuario, senha_enc, canal, alvo, timeout=15):
    """Lê um frame do playback RTSP Motorola em `alvo` (datetime local). Retorna (jpeg|None, stderr)."""
    rtsp_url = (
        f"rtsp://{usuario}:{senha_enc}@{ip}:554/chID={canal}"
        f"&date={alvo.strftime('%Y-%m-%d')}&time={alvo.strftime('%H:%M:%S')}&timelen=10&streamType=main"
    )
    return _quadro_do_playback(ffmpeg_exe, rtsp_url, timeout)


def capture_night_image_motorola(ip: str, usuario: str, senha_pura: str, canal: int, date_str: str, sessao=None,
                                 prazo=None) -> dict:
    """
    Captura um frame da madrugada (00h-06h) via playback RTSP de um NVR Motorola (NVMS-9000).
    Busca os trechos reais com queryChlRecLog e usa 02:00 limitado ao trecho (como no Hikvision).
    Horário sem gravação faz o NVR segurar a conexão; por isso, se a busca falhar, o fallback
    por horários fixos usa timeout curto.
    `prazo` (time.monotonic) interrompe as tentativas (captura pedida pelo painel).
    """
    from src.nvr.motorola.recordings import buscar_trechos_motorola

    result_dict = {"image": None, "horario": None, "status": "FALHA", "motivo": None}

    try:
        data_obj = datetime.strptime(date_str, "%Y-%m-%d")
    except ValueError:
        result_dict["motivo"] = "Data inválida"
        return result_dict

    senha_enc = urllib.parse.quote(senha_pura, safe='')
    ffmpeg_exe = _ffmpeg_exe()
    ideal = data_obj.replace(hour=2)

    inicio_madrugada = data_obj
    fim_madrugada = data_obj.replace(hour=6)

    # (modo, alvos): "local" = horário exibido no NVR é o do fuso local (padrão);
    # "utc" = NVR cujo relógio exibido coincide com o horário UTC cru devolvido pela busca.
    tentativas = []
    buscou_trechos = False
    if sessao is not None:
        # Janela larga, para cobrir qualquer diferença de fuso entre NVR e agente
        brutos = buscar_trechos_motorola(
            ip, sessao, canal, data_obj - timedelta(hours=6), data_obj + timedelta(hours=18), max_results=None)
        if brutos is not None:
            buscou_trechos = True
            modos = ["local", "utc"]
            if _MODO_HORARIO_MOTOROLA.get(ip) == "utc":
                modos.reverse()
            local_tinha = False
            for modo in modos:
                exibidos = []
                for st_utc, en_utc in brutos:
                    # buscar_trechos_motorola devolve horário local do agente; recupera o UTC cru
                    if modo == "local":
                        exibidos.append((st_utc, en_utc))
                    else:
                        exibidos.append((st_utc.astimezone(timezone.utc).replace(tzinfo=None),
                                         en_utc.astimezone(timezone.utc).replace(tzinfo=None)))
                na_madrugada = [t for t in exibidos if t[0] < fim_madrugada and t[1] > inicio_madrugada]
                if modo == "local":
                    local_tinha = bool(na_madrugada)
                if not na_madrugada:
                    continue
                # O modo "utc" só vale para NVR que exibe o relógio em UTC (já confirmado antes) ou quando a
                # gravação existe no horário local mas o NVR não entregou o vídeo. Sem gravação na madrugada
                # local, tentar "utc" só testa horários deslocados (~3h) onde não há gravação: cada
                # tentativa espera o timeout inteiro e falha.
                if modo == "utc" and _MODO_HORARIO_MOTOROLA.get(ip) != "utc" and not local_tinha:
                    continue

                def distancia(t):
                    if t[0] <= ideal <= t[1]:
                        return 0
                    return min(abs((t[0] - ideal).total_seconds()), abs((t[1] - ideal).total_seconds()))
                alvos = []
                for st, en in sorted(na_madrugada, key=distancia)[:1]:
                    alvo = min(max(ideal, st + timedelta(seconds=1)), max(st, en - timedelta(seconds=3)))
                    alvos.append(alvo)
                tentativas.append((modo, alvos))

    if buscou_trechos:
        if not tentativas:
            result_dict["status"] = "SEM_GRAVACAO"
            result_dict["motivo"] = "Sem gravação na madrugada (00h-06h)"
            return result_dict
    else:
        tentativas = [("local", [data_obj.replace(hour=h) for h in (2, 3, 4, 1, 5, 0)])]

    for modo, alvos in tentativas:
        for alvo in alvos:
            if prazo is not None and time.monotonic() > prazo:
                result_dict["motivo"] = result_dict["motivo"] or "Tempo limite da captura esgotado"
                return result_dict
            try:
                jpeg, stderr_text = _frame_motorola(ffmpeg_exe, ip, usuario, senha_enc, canal, alvo)
                if jpeg:
                    _MODO_HORARIO_MOTOROLA[ip] = modo
                    result_dict["image"] = base64.b64encode(jpeg).decode('utf-8')
                    result_dict["horario"] = alvo.strftime("%Y-%m-%dT%H:%M:%S")
                    result_dict["status"] = "OK"
                    result_dict["motivo"] = None
                    return result_dict
                result_dict["motivo"] = _motivo_ffmpeg(stderr_text)
                logging.warning(f"FFmpeg Motorola canal {canal} ({alvo:%H:%M:%S}, {modo}): {stderr_text[-300:]}")
            except subprocess.TimeoutExpired:
                result_dict["motivo"] = "NVR não entregou vídeo na madrugada (tempo esgotado)"
                logging.warning(f"FFmpeg Motorola timeout no canal {canal} ({alvo:%H:%M:%S}, {modo})")
            except Exception as e:
                result_dict["motivo"] = f"Erro no agente: {str(e)[:100]}"
                logging.error(f"FFmpeg Motorola exception no canal {canal}: {e}")

    return result_dict


def capture_night_image(ip: str, usuario: str, senha_pura: str, canal: int, date_str: str, prazo=None) -> dict:
    """
    Tenta conectar via RTSP no stream de playback do NVR Hikvision
    e captura um frame da madrugada. Retorna um dicionário com o status e motivo.
    """
    from src.nvr.hikvision.recordings import buscar_trechos

    result_dict = {"image": None, "horario": None, "status": "FALHA", "motivo": None}

    senha_enc = urllib.parse.quote(senha_pura, safe='')
    canal_str = f"{canal}01"
    ffmpeg_exe = _ffmpeg_exe()

    try:
        data_obj = datetime.strptime(date_str, "%Y-%m-%d")
    except ValueError:
        result_dict["motivo"] = "Data inválida"
        return result_dict

    inicio_madrugada = data_obj.replace(hour=0, minute=0, second=0)
    fim_madrugada = data_obj.replace(hour=6, minute=0, second=0)
    
    trechos = buscar_trechos(ip, usuario, senha_pura, canal, inicio_madrugada, fim_madrugada, max_results=40)
    
    horarios_tenta = []  # (início, fim, horário exibido): datetimes do relógio do NVR

    if trechos is not None:
        if len(trechos) == 0:
            result_dict["status"] = "SEM_GRAVACAO"
            result_dict["motivo"] = "Sem gravação na madrugada (00h-06h)"
            return result_dict

        for (st, end) in trechos:
            try:
                st_dt = datetime.strptime(st.replace("Z", "")[:19], "%Y-%m-%dT%H:%M:%S")
                end_dt = datetime.strptime(end.replace("Z", "")[:19], "%Y-%m-%dT%H:%M:%S")
            except ValueError:
                continue
            # Trecho que atravessa a meia-noite (ou o fim da madrugada): corta na janela, para o
            # início/fim da URL ficarem no dia certo e a imagem ser mesmo da madrugada.
            st_dt = max(st_dt, inicio_madrugada)
            end_dt = min(end_dt, fim_madrugada)

            alvo = data_obj.replace(hour=2, minute=0, second=0)
            if alvo < st_dt + timedelta(seconds=2):
                alvo = st_dt + timedelta(seconds=2)
            if alvo > end_dt - timedelta(seconds=5):
                alvo = end_dt - timedelta(seconds=5)
            if alvo < st_dt or alvo > end_dt:
                continue  # trecho curto demais para ler um quadro

            fim_alvo = min(alvo + timedelta(seconds=10), end_dt)
            horarios_tenta.append((alvo, fim_alvo, alvo.strftime("%Y-%m-%dT%H:%M:%S")))
    else:
        for h in (2, 3, 4, 1, 0, 5):
            alvo = data_obj.replace(hour=h)
            horarios_tenta.append((alvo, alvo + timedelta(seconds=5), alvo.strftime("%Y-%m-%dT%H:%M:%S")))

    if not horarios_tenta:
        result_dict["status"] = "SEM_GRAVACAO"
        result_dict["motivo"] = "Sem gravação na madrugada (00h-06h)"
        return result_dict

    falhas = 0
    for alvo, fim_alvo, hr_date in horarios_tenta:
        if prazo is not None and time.monotonic() > prazo:
            result_dict["motivo"] = result_dict["motivo"] or "Tempo limite da captura esgotado"
            break
        start_time = alvo.strftime("%Y%m%dT%H%M%SZ")
        end_time = fim_alvo.strftime("%Y%m%dT%H%M%SZ")

        rtsp_url = f"rtsp://{usuario}:{senha_enc}@{ip}:554/Streaming/tracks/{canal_str}?starttime={start_time}&endtime={end_time}"

        try:
            jpeg, stderr_text = _quadro_do_playback(ffmpeg_exe, rtsp_url, timeout=25)
            if jpeg:
                result_dict["image"] = base64.b64encode(jpeg).decode('utf-8')
                result_dict["horario"] = hr_date
                result_dict["status"] = "OK"
                result_dict["motivo"] = None
                return result_dict
            if "400 Bad Request" in stderr_text and trechos is None:
                continue  # NVR sem busca: horário fixo sem gravação responde 400 na hora; não conta como falha
            result_dict["motivo"] = _motivo_ffmpeg(stderr_text)
            result_dict["status"] = "FALHA"
            logging.warning(f"FFmpeg canal {canal} ({alvo:%H:%M:%S}): {result_dict['motivo']}")
        except subprocess.TimeoutExpired:
            result_dict["motivo"] = _motivo_ffmpeg("TIMEOUT_25S")
            result_dict["status"] = "FALHA"
            logging.warning(f"FFmpeg timeout no canal {canal} ({alvo:%H:%M:%S})")
        except Exception as e:
            result_dict["motivo"] = f"Erro no agente: {str(e)[:100]}"
            result_dict["status"] = "FALHA"
            logging.error(f"FFmpeg exception no canal {canal}: {e}")

        falhas += 1
        if falhas >= MAX_FALHAS_CAPTURA:
            # O NVR não está entregando o vídeo desta câmera: insistir só atrasa o backup (25 s cada)
            logging.warning(f"Canal {canal}: {falhas} falhas seguidas, passando para a próxima câmera.")
            break

    return result_dict


# ─── Intelbras (CGI/RTSP Dahua) ────────────────────────────────────────────
# Playback: rtsp://.../cam/playback?channel=N&subtype=0&starttime=AAAA_MM_DD_HH_MM_SS&endtime=...
# no horário do relógio do NVR; os trechos vêm da busca mediaFileFind.cgi.

def _frame_intelbras(ffmpeg_exe, ip, usuario, senha_enc, canal, alvo, fim_trecho, timeout=25, janela=10):
    """Lê um frame do playback Intelbras/Dahua em `alvo` (horário exibido no NVR). Retorna (jpeg|None, stderr)."""
    fim = max(alvo + timedelta(seconds=2), min(alvo + timedelta(seconds=janela), fim_trecho))
    rtsp_url = (
        f"rtsp://{usuario}:{senha_enc}@{ip}:554/cam/playback?channel={canal}&subtype=0"
        f"&starttime={alvo:%Y_%m_%d_%H_%M_%S}&endtime={fim:%Y_%m_%d_%H_%M_%S}"
    )
    return _quadro_do_playback(ffmpeg_exe, rtsp_url, timeout)


def capture_night_image_intelbras(ip: str, usuario: str, senha_pura: str, canal: int, date_str: str, prazo=None) -> dict:
    """Frame da madrugada (00h-06h) pelo playback RTSP de um NVR/DVR Intelbras (Dahua)."""
    from src.nvr.intelbras.recordings import buscar_trechos_intelbras

    r = {"image": None, "horario": None, "status": "FALHA", "motivo": None}
    try:
        data_obj = datetime.strptime(date_str, "%Y-%m-%d")
    except ValueError:
        r["motivo"] = "Data inválida"
        return r

    inicio, fim = data_obj, data_obj.replace(hour=6)
    trechos = buscar_trechos_intelbras(ip, usuario, senha_pura, canal, inicio, fim, max_results=40)
    alvos = []  # (alvo, fim do trecho)
    if trechos is None:
        # Busca indisponível: horários fixos, com tempo curto (horário sem gravação não entrega vídeo)
        for h in (2, 3, 4, 1, 0, 5):
            a = data_obj.replace(hour=h)
            alvos.append((a, a + timedelta(seconds=10)))
    else:
        for st, en in sorted(trechos):
            st, en = max(st, inicio), min(en, fim)
            alvo = min(max(data_obj.replace(hour=2), st + timedelta(seconds=2)), en - timedelta(seconds=5))
            if st <= alvo <= en:
                alvos.append((alvo, en))
    if not alvos:
        r.update(status="SEM_GRAVACAO", motivo="Sem gravação na madrugada (00h-06h)")
        return r

    ffmpeg_exe = _ffmpeg_exe()
    senha_enc = urllib.parse.quote(senha_pura, safe='')
    falhas = 0
    for alvo, en in alvos:
        if prazo is not None and time.monotonic() > prazo:
            r["motivo"] = r["motivo"] or "Tempo limite da captura esgotado"
            break
        try:
            jpeg, stderr = _frame_intelbras(ffmpeg_exe, ip, usuario, senha_enc, canal, alvo, en,
                                            timeout=25 if trechos is not None else 12)
        except subprocess.TimeoutExpired:
            jpeg, stderr = None, "TIMEOUT_25S"
        if jpeg:
            return {"image": base64.b64encode(jpeg).decode('utf-8'), "horario": alvo.strftime("%Y-%m-%dT%H:%M:%S"),
                    "status": "OK", "motivo": None}
        r["motivo"] = _motivo_ffmpeg(stderr)
        logging.warning(f"Playback Intelbras canal {canal} ({alvo:%Y-%m-%d %H:%M:%S}): {stderr[-300:]}")
        falhas += 1
        if falhas >= MAX_FALHAS_CAPTURA:
            break
    return r


# ─── Captura pela gravação (pedida pelo painel) ────────────────────────────
# Câmera offline não tem vídeo ao vivo, mas o NVR pode ter gravação. O servidor espera
# até 130s pela resposta; o agente encerra as tentativas em PRAZO_GRAVACAO_S.
PRAZO_GRAVACAO_S = 100
DIAS_BUSCA = 15


def _eh_motorola(task: Dict[str, Any]) -> bool:
    if task.get("direct_camera"):
        return False
    return "motorola" in (task.get("marca") or "").lower() or "motorola" in (task.get("modelo") or "").lower()


def _sem_playback(task: Dict[str, Any]) -> bool:
    """Equipamentos sem playback RTSP suportado (câmeras avulsas/outras marcas)."""
    if task.get("direct_camera"):
        return True
    modelo = (task.get("modelo") or "").upper()
    return any(m in modelo for m in ("GRANDSTREAM", "ONVIF", "MTI"))


def _eh_intelbras(task: Dict[str, Any]) -> bool:
    """NVR/DVR Intelbras (Dahua). Sem marca cadastrada, pergunta ao próprio equipamento (CGI magicBox)."""
    if task.get("direct_camera"):
        return False
    if "_intelbras" not in task:
        texto = f"{task.get('marca') or ''} {task.get('modelo') or ''}".upper()
        if "INTELBRAS" in texto or "DAHUA" in texto:
            task["_intelbras"] = True
        elif "MOTOROLA" in texto or "HIKVISION" in texto:
            task["_intelbras"] = False
        else:
            from src.nvr.intelbras.recordings import eh_nvr_intelbras
            task["_intelbras"] = eh_nvr_intelbras(task.get("ip", "").strip(), task.get("username", "admin"),
                                                  task.get("password", ""))
    return task["_intelbras"]


def _resultado(r: dict, origem: str) -> Dict[str, Any]:
    if r.get("status") == "OK" and r.get("image"):
        return {"success": True, "error_message": None, "image_base64": r["image"],
                "horario": r.get("horario"), "origem": origem}
    return {"success": False, "error_message": r.get("motivo") or "Falha ao capturar da gravação."}


def _frame_hikvision(ffmpeg_exe, ip, usuario, senha_enc, canal, alvo, fim_trecho, timeout=25, janela=10):
    """Lê um frame do playback Hikvision em `alvo` (horário exibido no NVR). Retorna (jpeg|None, stderr)."""
    fim = max(alvo, min(alvo + timedelta(seconds=janela), fim_trecho))
    rtsp_url = (
        f"rtsp://{usuario}:{senha_enc}@{ip}:554/Streaming/tracks/{canal}01"
        f"?starttime={alvo:%Y%m%dT%H%M%S}Z&endtime={fim:%Y%m%dT%H%M%S}Z"
    )
    return _quadro_do_playback(ffmpeg_exe, rtsp_url, timeout)


# Captura da gravação pedida pelo painel (modo "referência" com a câmera offline). Antes eram só os 2 trechos mais
# recentes, lidos 5 s antes do fim, com 25 s cada: no NVR 02 do Horizontes (canal 24, câmera caindo em 27/11/2026)
# os dois estouraram o tempo e o painel mostrava "Tempo esgotado ao ler o vídeo (25s)". O fim de um trecho de câmera
# que está caindo costuma ser o pedaço que o NVR não consegue entregar, e câmera com codec inteligente
# (H.264+/H.265+) manda quadro-chave a cada vários segundos: com -skip_frame nokey, 5 s sem quadro-chave deixam o
# ffmpeg esperando. Agora são até 5 tentativas (15 s cada), de trechos diferentes, com 20 s de vídeo por tentativa,
# pulando para o meio do trecho (e para trechos mais antigos) quando o fim não vem.
TENTATIVAS_GRAVACAO = 5
TIMEOUT_GRAVACAO_S = 15
JANELA_GRAVACAO_S = 20


def _alvos_trechos(trechos, fim_janela):
    """Pontos para ler um quadro, do trecho mais recente para trás: (alvo, fim do trecho). Cada trecho rende um alvo
    perto do fim (30 s antes) e, se for longo, outro no meio; trechos com menos de 3 s ficam de fora."""
    alvos = []
    for st, en in sorted(trechos, key=lambda t: t[1], reverse=True):
        en = min(en, fim_janela)
        if (en - st).total_seconds() < 3:
            continue
        perto_fim = max(st + timedelta(seconds=1), en - timedelta(seconds=JANELA_GRAVACAO_S + 10))
        alvos.append((perto_fim, en))
        meio = st + (en - st) / 2
        if (perto_fim - meio).total_seconds() > 60:
            alvos.append((meio.replace(microsecond=0), en))
    return alvos


def _gravacao_recente(task, prazo, buscar, ler_frame, rotulo) -> dict:
    """Frame do trecho gravado mais recente que o NVR entregar, buscando em janelas de 6h do agora para trás.
    `buscar(inicio, fim)` devolve [(datetime, datetime)] ou None; `ler_frame(alvo, fim_trecho)` devolve (jpeg, stderr)."""

    canal = int(task["canal"])
    r = {"image": None, "horario": None, "status": "FALHA", "motivo": None}
    tentativas = tempo_esgotado = 0
    mais_recente = None

    fim_janela = datetime.now().replace(microsecond=0)
    limite = fim_janela - timedelta(days=DIAS_BUSCA)
    while fim_janela > limite and tentativas < TENTATIVAS_GRAVACAO:
        if time.monotonic() > prazo:
            break
        inicio_janela = max(limite, fim_janela - timedelta(hours=6))
        trechos = buscar(inicio_janela, fim_janela)
        if trechos is None:
            if tentativas == 0:
                r["motivo"] = "NVR não respondeu à busca de gravações"
                return r
            break
        for alvo, en in _alvos_trechos(trechos, fim_janela):
            if tentativas >= TENTATIVAS_GRAVACAO or time.monotonic() + 3 > prazo:
                break
            mais_recente = mais_recente or alvo
            tentativas += 1
            try:
                jpeg, stderr = ler_frame(alvo, en)
            except subprocess.TimeoutExpired:
                jpeg, stderr = None, "TIMEOUT"
            if jpeg:
                return {"image": base64.b64encode(jpeg).decode('utf-8'), "horario": alvo.strftime("%Y-%m-%dT%H:%M:%S"),
                        "status": "OK", "motivo": None}
            if stderr == "TIMEOUT":
                tempo_esgotado += 1
            else:
                r["motivo"] = _motivo_ffmpeg(stderr)
                if r["motivo"].startswith("Usuário/senha"):
                    return r  # insistir pode bloquear o usuário no NVR
            logging.warning(f"Captura da gravação {rotulo} canal {canal} ({alvo}): {(stderr or '')[-300:]}")
        fim_janela = inicio_janela

    if tentativas == 0:
        if time.monotonic() > prazo:
            r["motivo"] = "Tempo limite da busca na gravação esgotado"
            return r
        r["status"] = "SEM_GRAVACAO"
        r["motivo"] = f"Sem gravação nos últimos {DIAS_BUSCA} dias"
        return r
    if tempo_esgotado == tentativas:
        r["motivo"] = (f"o NVR tem gravação (a mais recente perto de {mais_recente:%d/%m %H:%M}), mas não entregou "
                       f"o vídeo em {tentativas} tentativa{'s' if tentativas > 1 else ''} (tempo esgotado)")
    return r


def _gravacao_recente_hikvision(task, prazo) -> dict:
    """Frame da gravação mais recente de um NVR Hikvision (ver _gravacao_recente)."""
    from src.nvr.hikvision.recordings import buscar_trechos

    ip, usuario, senha = task.get("ip", "").strip(), task.get("username", "admin"), task.get("password", "")
    canal = int(task["canal"])
    ffmpeg_exe = _ffmpeg_exe()
    senha_enc = urllib.parse.quote(senha, safe='')

    def buscar(inicio, fim):
        trechos = buscar_trechos(ip, usuario, senha, canal, inicio, fim, max_results=100)
        if trechos is None:
            return None
        validos = []
        for st, en in trechos:
            try:
                validos.append((datetime.strptime(st.replace("Z", "")[:19], "%Y-%m-%dT%H:%M:%S"),
                                datetime.strptime(en.replace("Z", "")[:19], "%Y-%m-%dT%H:%M:%S")))
            except ValueError:
                continue
        return validos

    def ler(alvo, en):
        return _frame_hikvision(ffmpeg_exe, ip, usuario, senha_enc, canal, alvo, en,
                                timeout=TIMEOUT_GRAVACAO_S, janela=JANELA_GRAVACAO_S)

    return _gravacao_recente(task, prazo, buscar, ler, "Hikvision")


def _gravacao_recente_intelbras(task, prazo) -> dict:
    """Frame da gravação mais recente de um NVR Intelbras (ver _gravacao_recente)."""
    from src.nvr.intelbras.recordings import buscar_trechos_intelbras

    ip, usuario, senha = task.get("ip", "").strip(), task.get("username", "admin"), task.get("password", "")
    canal = int(task["canal"])
    ffmpeg_exe = _ffmpeg_exe()
    senha_enc = urllib.parse.quote(senha, safe='')

    def buscar(inicio, fim):
        return buscar_trechos_intelbras(ip, usuario, senha, canal, inicio, fim, max_results=100)

    def ler(alvo, en):
        return _frame_intelbras(ffmpeg_exe, ip, usuario, senha_enc, canal, alvo, en,
                                timeout=TIMEOUT_GRAVACAO_S, janela=JANELA_GRAVACAO_S)

    return _gravacao_recente(task, prazo, buscar, ler, "Intelbras")


def _gravacao_recente_motorola(task, sessao, prazo) -> dict:
    """Frame do fim do trecho gravado mais recente (queryChlRecLog dos últimos DIAS_BUSCA dias)."""
    from src.nvr.motorola.recordings import buscar_trechos_motorola

    ip, usuario, senha = task.get("ip", "").strip(), task.get("username", "admin"), task.get("password", "")
    canal = int(task["canal"])
    r = {"image": None, "horario": None, "status": "FALHA", "motivo": None}
    agora = datetime.now().replace(microsecond=0)
    brutos = buscar_trechos_motorola(ip, sessao, canal, agora - timedelta(days=DIAS_BUSCA), agora, max_results=None)
    if brutos is None:
        r["motivo"] = "NVR não respondeu à busca de gravações"
        return r
    if not brutos:
        r["status"] = "SEM_GRAVACAO"
        r["motivo"] = f"Sem gravação nos últimos {DIAS_BUSCA} dias"
        return r

    ffmpeg_exe = _ffmpeg_exe()
    senha_enc = urllib.parse.quote(senha, safe='')
    modos = ["local", "utc"]
    if _MODO_HORARIO_MOTOROLA.get(ip) == "utc":
        modos.reverse()
    for modo in modos:
        for st, en in sorted(brutos, key=lambda t: t[1], reverse=True)[:2]:
            if modo == "utc":  # mesma conversão de capture_night_image_motorola
                st = st.astimezone(timezone.utc).replace(tzinfo=None)
                en = en.astimezone(timezone.utc).replace(tzinfo=None)
            if time.monotonic() > prazo:
                r["motivo"] = r["motivo"] or "Tempo limite da busca na gravação esgotado"
                return r
            alvo = max(st + timedelta(seconds=1), en - timedelta(seconds=5))
            try:
                jpeg, stderr = _frame_motorola(ffmpeg_exe, ip, usuario, senha_enc, canal, alvo)
            except subprocess.TimeoutExpired:
                jpeg, stderr = None, "NVR não entregou o vídeo (tempo esgotado)"
            if jpeg:
                _MODO_HORARIO_MOTOROLA[ip] = modo
                return {"image": base64.b64encode(jpeg).decode('utf-8'), "horario": alvo.strftime("%Y-%m-%dT%H:%M:%S"),
                        "status": "OK", "motivo": None}
            r["motivo"] = _motivo_ffmpeg(stderr)
            logging.warning(f"Captura da gravação Motorola canal {canal} ({alvo}, {modo}): {stderr[-300:]}")
    return r


def _noite_recente(task, sessao, prazo) -> dict:
    """Imagem da madrugada (00h-06h) da noite mais recente com gravação, voltando até DIAS_BUSCA dias."""
    ip, usuario, senha = task.get("ip", "").strip(), task.get("username", "admin"), task.get("password", "")
    canal = int(task["canal"])
    agora = datetime.now()
    dia = agora if agora.hour >= 6 else agora - timedelta(days=1)  # madrugada de hoje só depois das 06h
    r = {"image": None, "horario": None, "status": "SEM_GRAVACAO",
         "motivo": f"Sem gravação na madrugada (00h-06h) nos últimos {DIAS_BUSCA} dias"}
    falhas = 0
    for _ in range(DIAS_BUSCA):
        if time.monotonic() > prazo:
            if r["status"] != "FALHA":
                r = {**r, "status": "FALHA", "motivo": "Tempo limite da busca na gravação esgotado"}
            return r
        data_str = dia.strftime("%Y-%m-%d")
        if _eh_motorola(task):
            ret = capture_night_image_motorola(ip, usuario, senha, canal, data_str, sessao=sessao, prazo=prazo)
        elif _eh_intelbras(task):
            ret = capture_night_image_intelbras(ip, usuario, senha, canal, data_str, prazo=prazo)
        else:
            ret = capture_night_image(ip, usuario, senha, canal, data_str, prazo=prazo)
        if ret["status"] == "OK":
            return ret
        if ret["status"] == "FALHA":
            r = ret
            falhas += 1
            if falhas >= 2:  # havia gravação mas o NVR não entregou o vídeo duas vezes: desiste
                return r
        dia -= timedelta(days=1)
    return r


def executar_tarefa_rtsp(task: Dict[str, Any]) -> Dict[str, Any]:
    """Tarefa de captura pedida pelo painel.
    modo "ao_vivo" (padrão): frame ao vivo. "referencia": ao vivo e, se falhar (câmera offline),
    o frame mais recente da gravação. "noite": madrugada mais recente com gravação."""
    modo = task.get("modo") or "ao_vivo"

    if task.get("direct_camera"):
        # Câmera direta da galeria de DIGIFORT/DEFENSE: sem playback de NVR, captura sempre ao vivo
        vivo = testar_com_senha_do_defense(task, test_rtsp_camera)
        if vivo.get("success"):
            return {**vivo, "origem": "ao_vivo", "horario": _agora_utc_iso()}
        return vivo

    if modo == "ao_vivo":
        return test_rtsp_camera(task)
    if not task.get("canal"):
        return {"success": False, "error_message": "Canal não informado."}

    erro_vivo = None
    if modo == "referencia":
        vivo = test_rtsp_camera(task)
        if vivo.get("success"):
            vivo.update(origem="ao_vivo", horario=None)
            return vivo
        erro_vivo = vivo.get("error_message")
        logging.info(f"Ao vivo falhou no canal {task.get('canal')} ({erro_vivo}); buscando na gravação...")

    if _sem_playback(task):
        return {"success": False, "error_message": erro_vivo or "Captura pela gravação não suportada neste equipamento."}

    prazo = time.monotonic() + PRAZO_GRAVACAO_S
    sessao = None
    if _eh_motorola(task):
        from src.nvr.motorola.cameras import buscar_cameras as login_motorola
        _, sessao = login_motorola(task.get("ip", "").strip(), task.get("username", "admin"), task.get("password", ""))
        if sessao is None:
            return {"success": False, "error_message": "Falha no login do NVR Motorola."}

    if modo == "noite":
        return _resultado(_noite_recente(task, sessao, prazo), "gravacao")

    if _eh_motorola(task):
        ret = _gravacao_recente_motorola(task, sessao, prazo)
    elif _eh_intelbras(task):
        ret = _gravacao_recente_intelbras(task, prazo)
    else:
        ret = _gravacao_recente_hikvision(task, prazo)
    res = _resultado(ret, "gravacao")
    if not res["success"]:
        res["error_message"] = f"Ao vivo: câmera sem vídeo. Gravação: {ret.get('motivo') or 'falhou'}"
    return res


# ─── Imagem da noite de equipamentos VMS (DIGIFORT/DEFENSE) no backup da madrugada ─────────
# Câmeras diretas (IP próprio) não têm playback de NVR: a "imagem da noite" é capturada ao vivo,
# no stream principal, durante o próprio backup — por isso tem um orçamento de tempo total.
LIMITE_IMAGENS_NVR_S = 20 * 60


def _agora_utc_iso() -> str:
    """Hora da captura ao vivo de câmera direta (VMS), em UTC sem fuso (REGRA-001): o painel converte para o
    fuso do navegador, então mandar a hora local deslocaria o horário mostrado."""
    return datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%S")


def capturar_imagens_noite_vms(equipamento_nome: str, cameras_lista: list, conf: dict, prazo=None) -> None:
    """Captura (ao vivo, stream principal) e envia a imagem da noite de cada câmera com IP de um
    equipamento DIGIFORT/DEFENSE. Mutila cada item de `cameras_lista` com `imagem_noite` (status/motivo/horario),
    do mesmo jeito que o relatório de NVR comum."""
    from src.application.api_client import upload_night_image

    if prazo is None:
        prazo = time.monotonic() + LIMITE_IMAGENS_NVR_S

    for cam in cameras_lista:
        ip = (cam.get("ip") or "").strip()
        if "." not in ip:
            continue
        if time.monotonic() > prazo:
            cam["imagem_noite"] = {"status": "FALHA", "motivo": "Tempo limite da captura esgotado", "horario": None}
            continue

        if cam.get("ip_compartilhado") and not cam.get("canal_rtsp"):
            cam["imagem_noite"] = {"status": "FALHA", "motivo": "IP compartilhado por várias câmeras: informe o canal da câmera no equipamento, na Galeria", "horario": None}
            continue

        res = testar_com_senha_do_defense({
            "ip": ip,
            "username": cam.get("username") or "admin",
            "password": cam.get("password") or "navarro@123",
            "modelo": cam.get("modelo") or "Hikvision",
            "marca": cam.get("marca") or "",
            "canal": cam.get("canal_rtsp"),
            "stream_principal": True,
            "gravador": bool(cam.get("canal_rtsp")),
        }, test_rtsp_camera)

        if res.get("success") and res.get("image_base64"):
            horario_iso = _agora_utc_iso()
            enviado = upload_night_image(conf, {
                "nvr_name": equipamento_nome,
                "canal": cam.get("canal"),
                "nome": cam.get("nome") or f"Canal {cam.get('canal')}",
                "image_base64": res["image_base64"],
                "night_image_date": horario_iso,
                "ip": ip,
                "modelo": cam.get("modelo") or "Hikvision",
                "canal_rtsp": cam.get("canal_rtsp"),
            })
            cam["imagem_noite"] = (
                {"status": "OK", "motivo": None, "horario": horario_iso} if enviado
                else {"status": "FALHA", "motivo": "Falha ao enviar a imagem para o servidor", "horario": None}
            )
        else:
            cam["imagem_noite"] = {"status": "FALHA", "motivo": res.get("error_message") or "Falha ao capturar a imagem.", "horario": None}


# ─── Verificação diária das imagens (src/application/verificacao_imagens.py) ───────────────
# O servidor compara a imagem do dia com a referência ideal e a da noite com a referência noturna. As duas vêm da
# gravação do NVR, numa data/horário definidos (e não "a mais recente"), para a luz ser parecida com a da referência.
JANELA_HORARIO_MIN = 45


def _login_motorola(task):
    from src.nvr.motorola.cameras import buscar_cameras as login_motorola
    _, sessao = login_motorola(task.get("ip", "").strip(), task.get("username", "admin"), task.get("password", ""))
    return sessao


def capturar_noite_da_data(task: Dict[str, Any], data_str: str, prazo=None) -> dict:
    """Imagem da madrugada (00h-06h) de `data_str` (AAAA-MM-DD, relógio do NVR), pela marca do NVR."""
    ip, usuario, senha = task.get("ip", "").strip(), task.get("username", "admin"), task.get("password", "")
    canal = int(task["canal"])
    if _eh_motorola(task):
        return capture_night_image_motorola(ip, usuario, senha, canal, data_str, sessao=_login_motorola(task), prazo=prazo)
    if _eh_intelbras(task):
        return capture_night_image_intelbras(ip, usuario, senha, canal, data_str, prazo=prazo)
    return capture_night_image(ip, usuario, senha, canal, data_str, prazo=prazo)


def _trechos_perto(task, inicio, fim, sessao):
    """Trechos gravados (datetimes naive, relógio do NVR) entre `inicio` e `fim`, ou None se a busca falhou."""
    ip, usuario, senha = task.get("ip", "").strip(), task.get("username", "admin"), task.get("password", "")
    canal = int(task["canal"])
    if _eh_motorola(task):
        from src.nvr.motorola.recordings import buscar_trechos_motorola
        if sessao is None:
            return None
        brutos = buscar_trechos_motorola(ip, sessao, canal, inicio, fim, max_results=None)
        return None if brutos is None else [(a.replace(tzinfo=None), b.replace(tzinfo=None)) for a, b in brutos]
    if _eh_intelbras(task):
        from src.nvr.intelbras.recordings import buscar_trechos_intelbras
        return buscar_trechos_intelbras(ip, usuario, senha, canal, inicio, fim, max_results=40)
    from src.nvr.hikvision.recordings import buscar_trechos
    trechos = buscar_trechos(ip, usuario, senha, canal, inicio, fim, max_results=40)
    if trechos is None:
        return None
    out = []
    for st, en in trechos:
        try:
            out.append((datetime.strptime(st.replace("Z", "")[:19], "%Y-%m-%dT%H:%M:%S"),
                        datetime.strptime(en.replace("Z", "")[:19], "%Y-%m-%dT%H:%M:%S")))
        except ValueError:
            continue
    return out


def capturar_no_horario(task: Dict[str, Any], alvo: datetime, prazo=None) -> dict:
    """Quadro da gravação o mais perto possível de `alvo` (relógio do NVR), no máximo JANELA_HORARIO_MIN antes ou
    depois. Retorna {"image", "horario", "status" (OK | SEM_GRAVACAO | FALHA), "motivo"}."""
    r = {"image": None, "horario": None, "status": "FALHA", "motivo": None}
    if _sem_playback(task):
        r["motivo"] = "Captura pela gravação não suportada neste equipamento."
        return r
    sessao = _login_motorola(task) if _eh_motorola(task) else None
    if _eh_motorola(task) and sessao is None:
        r["motivo"] = "Falha no login do NVR Motorola."
        return r
    janela = timedelta(minutes=JANELA_HORARIO_MIN)
    trechos = _trechos_perto(task, alvo - janela, alvo + janela, sessao)
    if trechos is None:
        candidatos = [(alvo, alvo + timedelta(seconds=10))]  # busca indisponível: tenta o horário direto
    else:
        def distancia(t):
            if t[0] <= alvo <= t[1]:
                return 0
            return min(abs((t[0] - alvo).total_seconds()), abs((t[1] - alvo).total_seconds()))
        candidatos = []
        for st, en in sorted(trechos, key=distancia)[:2]:
            if (en - st).total_seconds() < 8:
                continue
            ponto = min(max(alvo, st + timedelta(seconds=2)), en - timedelta(seconds=5))
            candidatos.append((ponto, en))
        if not candidatos:
            r.update(status="SEM_GRAVACAO", motivo=f"Sem gravação perto das {alvo:%H:%M} de {alvo:%d/%m}")
            return r

    ip, usuario = task.get("ip", "").strip(), task.get("username", "admin")
    senha_enc = urllib.parse.quote(task.get("password", ""), safe='')
    canal = int(task["canal"])
    ffmpeg_exe = _ffmpeg_exe()
    for ponto, en in candidatos:
        if prazo is not None and time.monotonic() > prazo:
            r["motivo"] = r["motivo"] or "Tempo limite da captura esgotado"
            break
        try:
            if _eh_motorola(task):
                jpeg, stderr = _frame_motorola(ffmpeg_exe, ip, usuario, senha_enc, canal, ponto)
            elif _eh_intelbras(task):
                jpeg, stderr = _frame_intelbras(ffmpeg_exe, ip, usuario, senha_enc, canal, ponto, en, timeout=25)
            else:
                jpeg, stderr = _frame_hikvision(ffmpeg_exe, ip, usuario, senha_enc, canal, ponto, en, timeout=25)
        except subprocess.TimeoutExpired:
            jpeg, stderr = None, "TIMEOUT_25S"
        if jpeg:
            return {"image": base64.b64encode(jpeg).decode("utf-8"), "horario": ponto.strftime("%Y-%m-%dT%H:%M:%S"),
                    "status": "OK", "motivo": None}
        r["motivo"] = _motivo_ffmpeg(stderr)
        logging.warning(f"Verificação: quadro do canal {canal} em {ponto:%d/%m %H:%M:%S}: {(stderr or '')[-300:]}")
        if r["motivo"].startswith("Usuário/senha"):
            break
    return r


def capturar_ao_vivo_vms(cam: dict) -> Dict[str, Any]:
    """Quadro ao vivo (stream principal) de uma câmera direta da Galeria de DIGIFORT/DEFENSE."""
    return testar_com_senha_do_defense({
        "ip": (cam.get("ip") or "").strip(),
        "username": cam.get("username") or "admin",
        "password": cam.get("password") or "navarro@123",
        "modelo": cam.get("modelo") or "Hikvision",
        "marca": cam.get("marca") or "",
        "canal": cam.get("canal_rtsp"),
        "stream_principal": True,
        "gravador": bool(cam.get("canal_rtsp")),
    }, test_rtsp_camera)
