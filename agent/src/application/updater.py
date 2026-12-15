"""
Módulo de Auto-Atualização OTA (Over The Air) do Agente Trilan.

Fluxo (serviço do Windows; o agente Linux usa updater_linux.py, que lê CURRENT_VERSION daqui):
1. A cada resposta de ping processada, no máximo uma vez por hora, pergunta ao servidor se há versão nova,
   dizendo a plataforma: "windows7" no Windows 7 / Server 2008 R2 (recebe o build próprio; >= 1.1.95) ou "windows".
2. Se houver, baixa o TrilanAgentService.exe (e o TrilanAgentTray.exe, se veio) da URL https da release; se o
   download falhar (rede do cliente sem acesso ao GitHub), tenta a cópia servida pela API (`url_*_espelho`).
3. Confere o SHA-256 de cada arquivo.
4. Um .bat fora do processo para o serviço, guarda os executáveis atuais, troca e inicia o serviço de novo
   (sc.exe). Se o serviço novo não subir, volta os executáveis anteriores e inicia de novo (>= 1.1.95).
"""
import hashlib
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

import requests

from src.application import vigia

logger = logging.getLogger("trilan.updater")

CURRENT_VERSION = "1.1.100"   # <-- Atualizar manualmente a cada build
_UPDATE_CHECK_INTERVAL = 3600  # segundos entre verificações de update (1h)
_last_update_check: float = 0.0


def get_current_version() -> str:
    return CURRENT_VERSION


def plataforma() -> str:
    """"windows7" no Windows 7 / Server 2008 R2 (NT 6.1) e anteriores, que só rodam o build próprio."""
    try:
        if sys.platform == "win32" and tuple(sys.getwindowsversion()[:2]) < (6, 2):
            return "windows7"
    except Exception:
        pass
    return "windows"


def _baixar_conferindo(urls, destino: str, hash_esperado: str, rotulo: str) -> bool:
    """Baixa da primeira URL https que der certo e tiver o SHA-256 esperado (principal e depois a cópia da API)."""
    for url in [u for u in urls if u and str(u).lower().startswith("https://")]:
        if not _download_file(url, destino):
            continue
        obtido = _sha256_file(destino)
        if obtido == hash_esperado:
            return True
        logger.error(f"[OTA] FALHA DE INTEGRIDADE NO {rotulo}! Esperado: {hash_esperado} | Recebido: {obtido}.")
    return False


def _sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _download_file(url: str, dest_path: str) -> bool:
    """Faz download de uma URL para dest_path com tratamento de erros."""
    try:
        logger.info(f"[OTA] Iniciando download: {url}")
        resp = requests.get(url, stream=True, timeout=120)
        resp.raise_for_status()
        downloaded = 0
        with open(dest_path, "wb") as f:
            for chunk in resp.iter_content(chunk_size=65536):
                if chunk:
                    f.write(chunk)
                    downloaded += len(chunk)
        logger.info(f"[OTA] Download concluído: {downloaded} bytes")
        return True
    except Exception as e:
        logger.error(f"[OTA] Falha no download: {e}")
        return False


def check_and_apply_update(conf: dict) -> bool:
    """
    Verifica se há atualização disponível no servidor.
    Se houver, baixa, verifica hash, substitui e reinicia o serviço.
    
    Retorna True se uma atualização foi iniciada (o serviço vai reiniciar).
    """
    global _last_update_check

    # Não verificar com muita frequência
    if time.time() - _last_update_check < _UPDATE_CHECK_INTERVAL:
        return False
    _last_update_check = time.time()

    server_url = conf.get("server_url", "").rstrip("/")
    headers = {
        "X-Client-ID": conf.get("client_id", ""),
        "X-API-Key": conf.get("api_key", ""),
    }

    try:
        # Certificado sempre validado, SEM o fallback do api_client (AGT-02): a resposta escolhe a URL e o SHA-256
        # do executável que será instalado; aceitar certificado inválido aqui deixaria quem intercepta a conexão
        # trocar os dois. Uma máquina com URL de certificado inválido não recebe OTA até ajustar o agent.conf.
        resp = requests.get(
            f"{server_url}/api/v1/agent/update-check",
            headers=headers,
            params={"current_version": CURRENT_VERSION, "plataforma": plataforma()},
            timeout=20,
            verify=True,
        )
        resp.raise_for_status()
        data = resp.json()
    except Exception as e:
        logger.warning(f"[OTA] Falha ao verificar atualização: {e}")
        return False

    if not data.get("has_update"):
        logger.info(f"[OTA] Versão atual ({CURRENT_VERSION}) está atualizada.")
        return False

    new_version = data.get("version", "?")
    url_service = data.get("url_service")
    expected_hash = (data.get("sha256_service") or "").lower()

    url_tray = data.get("url_tray")
    expected_tray_hash = (data.get("sha256_tray") or "").lower()
    espelho_service = data.get("url_service_espelho")
    espelho_tray = data.get("url_tray_espelho")

    if not url_service or not expected_hash:
        logger.error("[OTA] Dados de atualização incompletos recebidos do servidor.")
        return False

    if not str(url_service).lower().startswith("https://"):
        logger.error("[OTA] url_service nao usa https://. Atualização ignorada.")
        return False
    if url_tray and not str(url_tray).lower().startswith("https://"):
        logger.warning("[OTA] url_tray nao usa https://. O Tray não será atualizado.")
        url_tray = None

    logger.info(f"[OTA] Atualização encontrada! Versão atual: {CURRENT_VERSION} -> Nova versão disponível: {new_version}. Iniciando atualização...")

    # Baixa em pasta temporária
    tmp_dir = tempfile.mkdtemp(prefix="trilan_update_")
    tmp_exe = os.path.join(tmp_dir, "TrilanAgentService_new.exe")
    tmp_tray_exe = os.path.join(tmp_dir, "TrilanAgentTray_new.exe")
    aplicado = False
    try:
        # SHA-256 conferido em cada tentativa: a cópia da API só vale se for idêntica à da release
        if not _baixar_conferindo([url_service, espelho_service], tmp_exe, expected_hash, "SERVICE"):
            logger.error("[OTA] Download do serviço falhou (GitHub e cópia da API). Atualização cancelada.")
            return False

        # Download e verificação do Tray (opcional)
        has_tray_update = False
        if (url_tray or espelho_tray) and expected_tray_hash:
            logger.info("[OTA] Atualização de Tray encontrada. Iniciando download do Tray...")
            if _baixar_conferindo([url_tray, espelho_tray], tmp_tray_exe, expected_tray_hash, "TRAY"):
                has_tray_update = True
                logger.info("[OTA] Hash do Tray verificado com sucesso.")
            else:
                logger.warning("[OTA] Download do Tray falhou. Apenas o serviço será atualizado.")

        logger.info(f"[OTA] Verificações concluídas com sucesso. Construindo script de deploy...")

        # Caminho do executável atual (Service)
        current_exe = sys.executable
        base_dir = os.path.dirname(current_exe)
        tray_exe = os.path.join(base_dir, "TrilanAgentTray.exe")

        # Script batch para substituir o exe e reiniciar o serviço. Roda FORA do processo do serviço
        # (detached) para poder substituir arquivos em uso. Em vez de tempos fixos, espera o processo
        # antigo sair, copia com novas tentativas (arquivo ainda travado) e confere se o serviço subiu.
        # Pausas com "ping": o "timeout" do Windows não espera sem console (o .bat roda destacado).
        log_ota = os.path.join(os.environ.get("ProgramData", "C:\\ProgramData"),
                               "Trilan NVR Backup Agent", "logs", "atualizacao.log")

        def passo(rotulo, comando, tentativas, espera_s, em_falha=""):
            # Repete `comando` até dar certo (errorlevel 0). Sem blocos ( ): %N% não expande dentro deles.
            # `em_falha`: comandos depois do registro da falha (ex.: goto para voltar a versão anterior).
            return (
                f"set N=0\n:{rotulo}\n{comando}\n"
                f"if not errorlevel 1 goto {rotulo}_ok\n"
                f"set /a N+=1\nif %N% GEQ {tentativas} goto {rotulo}_falha\n"
                f"ping -n {espera_s + 1} 127.0.0.1 >nul\ngoto {rotulo}\n"
                f':{rotulo}_falha\necho [%date% %time%] FALHA: {rotulo} >> "{log_ota}"\n{em_falha}'
                f":{rotulo}_ok\n"
            )

        # A versão vem do servidor: só caracteres seguros no .bat (até a 1.1.34 entrava sem filtro e virava comando)
        versao_bat = re.sub(r"[^0-9A-Za-z._-]", "", str(new_version))[:40] or "?"
        bat_content = "@echo off\n"
        bat_content += f'echo [%date% %time%] Atualizando para {versao_bat}... >> "{log_ota}"\n'
        # A tarefa de vigia não pode religar o serviço enquanto o executável é trocado
        marca_atualizando = os.path.join(str(vigia.pasta_marcas()), vigia.MARCA_ATUALIZANDO)
        marca_parado = os.path.join(str(vigia.pasta_marcas()), vigia.MARCA_PARADO)
        bat_content += f'echo atualizando> "{marca_atualizando}"\n'
        bat_content += "sc stop TrilanAgentNVR >nul 2>&1\n"
        if has_tray_update:
            # Mata o Tray para destravar o arquivo e permitir a substituição
            bat_content += "taskkill /F /IM TrilanAgentTray.exe >nul 2>&1\n"
        # Espera (até ~45 s) não haver mais TrilanAgentService.exe rodando ("find" sem achar = errorlevel 1).
        # Um processo que não sai trava o arquivo e a cópia falha (a 1.1.32 entrava em laço assim): encerra
        # à força. Sem /T: este script é filho do serviço e não pode ser encerrado junto.
        bat_content += (
            "set N=0\n:espera\n"
            'tasklist /FI "IMAGENAME eq TrilanAgentService.exe" | find /I "TrilanAgentService.exe" >nul\n'
            "if errorlevel 1 goto espera_ok\n"
            "set /a N+=1\nif %N% GEQ 45 goto espera_falha\n"
            "ping -n 2 127.0.0.1 >nul\ngoto espera\n"
            f':espera_falha\necho [%date% %time%] Processo antigo nao encerrou: encerrando a forca >> "{log_ota}"\n'
            "taskkill /F /IM TrilanAgentService.exe >nul 2>&1\n"
            "ping -n 4 127.0.0.1 >nul\n"
            ":espera_ok\n"
        )
        # Guarda os executáveis atuais para voltar a eles se o novo não subir (ex.: build errado para o Windows)
        anterior_exe = os.path.join(tmp_dir, "TrilanAgentService_anterior.exe")
        anterior_tray = os.path.join(tmp_dir, "TrilanAgentTray_anterior.exe")
        bat_content += f'copy /y "{current_exe}" "{anterior_exe}" >nul 2>&1\n'
        if has_tray_update:
            bat_content += f'copy /y "{tray_exe}" "{anterior_tray}" >nul 2>&1\n'
        bat_content += passo("copia", f'copy /y "{tmp_exe}" "{current_exe}" >nul 2>&1', 15, 2)
        if has_tray_update:
            bat_content += passo("copia_tray", f'copy /y "{tmp_tray_exe}" "{tray_exe}" >nul 2>&1', 15, 2)
        bat_content += "sc config TrilanAgentNVR start= delayed-auto >nul 2>&1\n"
        bat_content += "sc failure TrilanAgentNVR reset= 86400 actions= restart/5000/restart/10000/restart/30000 >nul 2>&1\n"
        bat_content += "sc failureflag TrilanAgentNVR 1 >nul 2>&1\n"
        # Arquivos trocados: se o início abaixo falhar, a vigia pode religar (o "sc stop" acima deixou a marca)
        bat_content += f'del /q "{marca_parado}" "{marca_atualizando}" >nul 2>&1\n'
        # Serviço que sobe e cai em seguida (executável que não abre neste Windows) também conta como falha:
        # confere de novo depois de alguns segundos.
        confere_rodando = 'sc query TrilanAgentNVR | find "RUNNING" >nul'
        bat_content += passo("inicia", f'sc start TrilanAgentNVR >nul 2>&1\nping -n 4 127.0.0.1 >nul\n{confere_rodando}',
                             5, 2, em_falha="goto volta\n")
        bat_content += f"ping -n 16 127.0.0.1 >nul\n{confere_rodando}\nif errorlevel 1 goto volta\n"
        bat_content += f'echo [%date% %time%] Atualizacao concluida. >> "{log_ota}"\n'
        bat_content += "goto fim\n"
        # Volta à versão anterior: o agente continua online e a próxima oferta pode tentar de novo
        bat_content += ":volta\n"
        bat_content += f'echo [%date% %time%] Versao nova nao subiu: voltando a anterior >> "{log_ota}"\n'
        bat_content += f'echo atualizando> "{marca_atualizando}"\n'
        bat_content += "sc stop TrilanAgentNVR >nul 2>&1\n"
        bat_content += "taskkill /F /IM TrilanAgentService.exe >nul 2>&1\n"
        bat_content += "ping -n 4 127.0.0.1 >nul\n"
        bat_content += passo("volta_copia", f'copy /y "{anterior_exe}" "{current_exe}" >nul 2>&1', 15, 2)
        if has_tray_update:
            bat_content += f'copy /y "{anterior_tray}" "{tray_exe}" >nul 2>&1\n'
        bat_content += f'del /q "{marca_parado}" "{marca_atualizando}" >nul 2>&1\n'
        bat_content += passo("volta_inicia", f'sc start TrilanAgentNVR >nul 2>&1\nping -n 4 127.0.0.1 >nul\n{confere_rodando}', 5, 2)
        bat_content += f'echo [%date% %time%] Versao anterior restaurada. >> "{log_ota}"\n'
        bat_content += ":fim\n"
        bat_content += 'del "%~f0"\n'
        bat_path = os.path.join(tmp_dir, "apply_update.bat")
        with open(bat_path, "w") as f:
            f.write(bat_content)

        logger.info("[OTA] Aplicando atualização via script batch. Serviço reiniciará em instantes...")
        # Console oculto + entradas/saídas nulas (sem DETACHED_PROCESS: sem console, comandos como
        # "timeout" e o PowerShell não funcionam). O processo continua após o serviço encerrar.
        subprocess.Popen(
            ["cmd", "/c", bat_path],
            creationflags=subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP,
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )

        aplicado = True  # o .bat (destacado) ainda usa tmp_dir
        return True  # Sinaliza ao chamador que o serviço vai reiniciar
    finally:
        if not aplicado:
            shutil.rmtree(tmp_dir, ignore_errors=True)