"""
Trilan — bandeja do agente (TrilanAgentTray.exe): mostra se o serviço está rodando e dá atalhos para backup manual,
iniciar/parar/reiniciar o serviço e ver o log. Rodar com: pythonw tray.py
"""
import os
import time
import threading
import subprocess
from pathlib import Path

import win32event
import win32con
import pystray
from PIL import Image, ImageDraw
from pystray import MenuItem as item

SERVICO = "TrilanAgentNVR"
PASTA_LOG = Path(os.environ.get("ProgramData", "C:\\ProgramData")) / "Trilan NVR Backup Agent" / "logs"
ARQUIVO_LOG = PASTA_LOG / "servico.log"
EVENTO_BACKUP_MANUAL = r"Global\TrilanAgentNVR_RunNow"
NO_WINDOW = subprocess.CREATE_NO_WINDOW
_mutex = None  # mantém o mutex vivo enquanto a bandeja roda


# ─────────────────────────────────────────────────────────────
# ÍCONE
# ─────────────────────────────────────────────────────────────
def criar_icone(status_ok: bool = True):
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    cor = (40, 200, 80) if status_ok else (220, 50, 50)
    d.rectangle((8, 10, 56, 24), outline=(180, 180, 180), width=2, fill=(30, 30, 40))
    d.rectangle((8, 28, 56, 42), outline=(180, 180, 180), width=2, fill=(30, 30, 40))
    d.ellipse((14, 14, 20, 20), fill=cor)
    d.ellipse((14, 32, 20, 38), fill=cor)
    d.line((32, 46, 32, 58), fill=(180, 180, 180), width=3)
    d.line((32, 58, 26, 52), fill=(180, 180, 180), width=3)
    d.line((32, 58, 38, 52), fill=(180, 180, 180), width=3)
    return img


# ─────────────────────────────────────────────────────────────
# CONTROLE DO SERVIÇO
# ─────────────────────────────────────────────────────────────
def cmd_servico(acao):
    try:
        import ctypes
        # "runas" força a janela de elevação de permissão do Windows (UAC) para esse comando
        ctypes.windll.shell32.ShellExecuteW(None, "runas", "sc.exe", f"{acao} {SERVICO}", None, 0)
    except Exception as e:
        print(f"Erro ShellExecuteW {acao}: {e}")


def servico_rodando() -> bool:
    try:
        r = subprocess.run(["sc.exe", "query", SERVICO], capture_output=True,
                           text=True, creationflags=NO_WINDOW)
        return "RUNNING" in r.stdout
    except Exception:
        return False


def reiniciar_servico(icone, _):
    # Um único comando elevado (1 confirmação do UAC) que espera o serviço parar antes de iniciar de novo.
    # Antes eram dois "sc" separados com 2 s de intervalo: o "start" rodava com o serviço ainda parando e falhava.
    try:
        import ctypes
        ctypes.windll.shell32.ShellExecuteW(
            None, "runas", "powershell.exe",
            f'-NoProfile -WindowStyle Hidden -Command "Restart-Service -Name {SERVICO} -Force"', None, 0)
    except Exception as e:
        icone.notify(f"Erro ao reiniciar o servico: {e}", "Trilan Agente NVR")


def monitorar_servico(icone, stop_event: threading.Event):
    while not stop_event.is_set():
        try:
            ok = servico_rodando()
            status = "em execucao" if ok else "PARADO"
            icone.title = f"Trilan Agente NVR — {status}"
            icone.icon = criar_icone(ok)
        except Exception:
            pass
        stop_event.wait(10)


# ─────────────────────────────────────────────────────────────
# AÇÕES DO MENU
# ─────────────────────────────────────────────────────────────
def executar_backup_agora(icone, _):
    try:
        ev = win32event.OpenEvent(win32con.EVENT_MODIFY_STATE, False, EVENTO_BACKUP_MANUAL)
        win32event.SetEvent(ev)
        ev.Close()
        icone.notify("Backup solicitado ao servico.", "Trilan Agente NVR")
    except Exception as e:
        icone.notify(f"Erro: {e}\nO servico esta rodando?", "Trilan Agente NVR")


def abrir_log_tempo_real(icone, _):
    try:
        ARQUIVO_LOG.parent.mkdir(parents=True, exist_ok=True)
        if not ARQUIVO_LOG.exists():
            ARQUIVO_LOG.touch()

        # Abre uma janela interativa do PowerShell lendo o arquivo em tempo real (-Wait)
        comando = f'$Host.UI.RawUI.WindowTitle="Trilan Logs em Tempo Real"; Get-Content "{ARQUIVO_LOG}" -Wait -Tail 50'
        subprocess.Popen(
            ["powershell.exe", "-NoProfile", "-Command", comando],
            creationflags=subprocess.CREATE_NEW_CONSOLE
        )
    except Exception as e:
        icone.notify(f"Erro ao abrir log: {e}", "Trilan Agente NVR")


def criar_menu():
    return pystray.Menu(
        item("Executar backup agora", executar_backup_agora),
        pystray.Menu.SEPARATOR,
        item("Iniciar servico", lambda i, j: cmd_servico("start")),
        item("Parar servico", lambda i, j: cmd_servico("stop")),
        item("Reiniciar servico", reiniciar_servico),
        pystray.Menu.SEPARATOR,
        item("Ver Logs (Tempo Real)", abrir_log_tempo_real),
        pystray.Menu.SEPARATOR,
        item("Sair", lambda i, j: i.stop()),
    )


# ─────────────────────────────────────────────────────────────
# MAIN
# ─────────────────────────────────────────────────────────────
def ja_esta_aberta() -> bool:
    """Evita ícones duplicados (atalho de inicialização + 'iniciar agora' do instalador)."""
    global _mutex
    import ctypes
    # use_last_error preserva o código de erro entre a chamada e a leitura (GetLastError direto não é confiável)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW.restype = ctypes.c_void_p
    _mutex = kernel32.CreateMutexW(None, False, r"Local\TrilanAgentTray")
    return ctypes.get_last_error() == 183  # ERROR_ALREADY_EXISTS


def _encerrar(icone, stop_event):
    """Para o monitor do serviço e o ícone (se existirem)."""
    if stop_event is not None:
        stop_event.set()
    if icone is not None:
        try:
            icone.stop()
        except Exception:
            pass


def main():
    if ja_esta_aberta():
        return
    while True:
        icone = stop_event = None
        try:
            stop_event = threading.Event()
            icone = pystray.Icon("TrilanAgentNVR", criar_icone(), "Trilan Agente NVR", criar_menu())
            threading.Thread(target=monitorar_servico, args=(icone, stop_event), daemon=True).start()
            icone.run()
            stop_event.set()
            break
        except Exception as e:
            print(f"Erro na bandeja: {e} — reiniciando em 5s")
            _encerrar(icone, stop_event)
            time.sleep(5)


if __name__ == "__main__":
    main()
