"""
Trilan — serviço do Windows do agente (TrilanAgentService.exe, serviço TrilanAgentNVR).
Faz o backup na agenda (agent.py), atende os pedidos que chegam no ping (backup, RTSP, teste de conexão, câmeras,
alarme, reinício, OTA) e roda as coletas periódicas (presença das câmeras, OLTs, antenas, alarmes, imagem da noite).

Instalar:  python service.py install
Iniciar:   python service.py start
Parar:     python service.py stop
Remover:   python service.py remove
"""
import os
import queue
import subprocess
import sys
import threading
import time
import traceback
import logging
from datetime import datetime, timedelta
from pathlib import Path

import win32event
import win32service
import win32serviceutil
import servicemanager
import win32security


def _pyinstaller_hidden_imports():
    """Mantém imports explícitos visíveis ao bytecode do PyInstaller sem atrasar o StartServiceCtrlDispatcher no boot."""
    import src.camera.rtsp_client  # noqa: F401
    import src.application.api_client  # noqa: F401
    import src.application.presenca_cameras  # noqa: F401
    import src.application.captura_noite_vms  # noqa: F401
    import src.application.verificacao_imagens  # noqa: F401
    import src.application.status_olt  # noqa: F401
    import src.application.status_antena  # noqa: F401
    import src.application.status_pabx  # noqa: F401
    import src.mikrotik.antenas  # noqa: F401
    import src.application.teste_conexao  # noqa: F401
    import src.application.leitura_cameras  # noqa: F401
    import src.application.reverificacao_gravacao  # noqa: F401
    import src.olt.unm_telnet  # noqa: F401
    import src.olt.unm_nomes  # noqa: F401
    import src.application.log_remoto  # noqa: F401
    import src.application.vigia  # noqa: F401


DIRETORIO = Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent
EVENTO_BACKUP_MANUAL = r"Global\TrilanAgentNVR_RunNow"
# O dashboard estima o "Próximo contato" como last_seen + este intervalo (AGENT_PING_INTERVAL_MS). Com o ping longo
# (>= 1.1.82) o intervalo real fica parecido (~14 s), mas um ping está sempre aberto esperando pedidos.
PING_INTERVAL_S = 15
# Releitura da config para a agenda por equipamento (1.1.75): mudar a agenda no painel não exige reiniciar o agente
INTERVALO_AGENDA_S = 300
# Backup que passa disto está travado (nenhum backup normal leva tanto): o vigia reinicia o serviço
LIMITE_BACKUP_S = 6 * 3600

# Tarefas do ping que levam usuário/senha: no log só vão estes campos (na ordem em que aparecem no resumo)
_CAMPOS_TAREFA_PING = {
    "rtsp_task": ("equipamento_id", "ip", "canal", "modo"),
    "conexao_task": ("task_id", "tipo", "name", "ip"),
    "cameras_task": ("task_id", "tipo", "name", "ip"),
    "status_cameras_tasks": ("task_id", "tipo", "name", "ip"),
    "alarme_task": ("equipamento", "central_id", "acao"),
    "onu_task": ("equipamento", "olt_ip", "indice", "modo"),
}

# Usa ProgramData para logs — gravavel sem privilegios de admin
PASTA_LOG = Path(os.environ.get("ProgramData", "C:\\ProgramData")) / "Trilan NVR Backup Agent" / "logs"
ARQUIVO_LOG = PASTA_LOG / "servico.log"
_LOGGING_CONFIGURADO = False


def _garantir_logging():
    global _LOGGING_CONFIGURADO
    if _LOGGING_CONFIGURADO:
        return
    try:
        PASTA_LOG.mkdir(parents=True, exist_ok=True)
        logging.basicConfig(
            filename=str(ARQUIVO_LOG),
            level=logging.INFO,
            format="[%(asctime)s] %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )
        _LOGGING_CONFIGURADO = True
    except Exception:
        pass


def log(msg, is_error=False, enviar=False, remoto=True):
    """enviar=True: marco (guardado como evento principal no servidor). remoto=False: só no arquivo local,
    para linhas repetitivas que o servidor já registra por conta própria (ex.: ping bem-sucedido)."""
    _garantir_logging()
    if is_error:
        logging.error(msg)
    elif enviar:
        logging.info(msg, extra={"enviar_servidor": True})
    elif not remoto:
        logging.info(msg, extra={"enviar_servidor": False})
    else:
        logging.info(msg)
    try:
        if is_error:
            servicemanager.LogErrorMsg(str(msg))
        else:
            servicemanager.LogInfoMsg(str(msg))
    except Exception:
        pass


# Janela após a troca do TrilanAgentTray.exe em que o serviço ainda a reabre ao iniciar.
# Só reabre se o arquivo foi trocado agora (atualização), para não reabrir uma bandeja que o usuário fechou.
JANELA_REABRIR_BANDEJA_S = 15 * 60


def reabrir_bandeja_atualizada():
    """A atualização OTA fecha a bandeja para trocar o arquivo e não a abre de novo.

    O serviço roda como SYSTEM na sessão 0 e não consegue mostrar janelas; por isso a bandeja é
    iniciada como o usuário de cada sessão logada (console ou RDP) que ainda não a tem aberta.
    """
    tray = DIRETORIO / "TrilanAgentTray.exe"
    try:
        if not tray.exists() or time.time() - tray.stat().st_mtime > JANELA_REABRIR_BANDEJA_S:
            return
        import win32process
        import win32profile
        import win32ts

        servidor = win32ts.WTS_CURRENT_SERVER_HANDLE
        com_bandeja = {
            sessao for (sessao, _pid, nome, _sid) in win32ts.WTSEnumerateProcesses(servidor, 1, 0)
            if (nome or "").lower() == "trilanagenttray.exe"
        }
        for info in win32ts.WTSEnumerateSessions(servidor, 1, 0):
            sessao = info["SessionId"]
            if sessao == 0 or sessao in com_bandeja:
                continue
            if info["State"] not in (win32ts.WTSActive, win32ts.WTSDisconnected):
                continue
            token = None
            try:
                token = win32ts.WTSQueryUserToken(sessao)  # requer SYSTEM (privilégio SE_TCB)
                ambiente = win32profile.CreateEnvironmentBlock(token, False)
                si = win32process.STARTUPINFO()
                si.lpDesktop = "winsta0\\default"
                win32process.CreateProcessAsUser(
                    token, str(tray), None, None, None, False,
                    win32process.CREATE_UNICODE_ENVIRONMENT | win32process.NORMAL_PRIORITY_CLASS,
                    ambiente, str(DIRETORIO), si,
                )
                log(f"Bandeja reaberta apos atualizacao na sessao {sessao}.")
            except Exception as e:
                log(f"Nao foi possivel reabrir a bandeja na sessao {sessao}: {e}", is_error=True)
            finally:
                if token is not None:
                    token.Close()
    except Exception as e:
        log(f"Falha ao verificar a bandeja apos atualizacao: {e}", is_error=True)


# Script que religa o serviço depois do "Reiniciar" do painel. Roda fora do processo do serviço.
# Espera o processo antigo sair de verdade (o executável leva alguns segundos para encerrar),
# tenta iniciar até 5 vezes, confere se subiu e registra tudo em reinicio.log.
SCRIPT_REINICIO = r"""
$svc = 'TrilanAgentNVR'
$log = '__LOG__'
function L($m) { Add-Content -Path $log -Encoding UTF8 -Value ("[{0}] {1}" -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $m) }
$antigo = __PID__
L "Reinicio pedido pelo painel. Aguardando o processo $antigo encerrar..."
$t = 0
while ($t -lt 90 -and (Get-Process -Id $antigo -ErrorAction SilentlyContinue)) { Start-Sleep -Seconds 1; $t++ }
L "Processo antigo encerrado apos ${t}s."
for ($i = 1; $i -le 5; $i++) {
    Start-Sleep -Seconds 3
    $st = (Get-Service -Name $svc -ErrorAction SilentlyContinue).Status
    if ($st -eq 'Running') { L "Servico em execucao (tentativa $i)."; exit 0 }
    try { Start-Service -Name $svc -ErrorAction Stop; L "Start-Service enviado (tentativa $i)." }
    catch { L "Falha ao iniciar (tentativa $i): $($_.Exception.Message)" }
}
$st = (Get-Service -Name $svc -ErrorAction SilentlyContinue).Status
if ($st -eq 'Running') { L 'Servico em execucao.' } else { L "ERRO: servico nao voltou (status: $st). A recuperacao do Windows ainda pode reinicia-lo." }
"""


def _configurar_recuperacao_servico():
    """
    Garante que o serviço esteja configurado com:
    - start= delayed-auto (evita timeout de 30s do SCM / Erro 1053 durante descompactação do PyInstaller --onefile no boot)
    - failure actions (reiniciar automaticamente em caso de queda)
    - failureflag= 1 (aciona recuperação mesmo se o serviço encerrar com código de erro Win32)
    Executado tanto no install/update quanto no próprio SvcDoRun (auto-cura para agentes atualizados via OTA).
    """
    no_window = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        res = subprocess.run(
            ["sc.exe", "config", "TrilanAgentNVR", "start=", "delayed-auto"],
            capture_output=True,
            creationflags=no_window,
            timeout=10,
        )
        if res.returncode != 0:
            subprocess.run(
                ["sc.exe", "config", "TrilanAgentNVR", "start=", "auto"],
                capture_output=True,
                creationflags=no_window,
                timeout=10,
            )
        subprocess.run(
            [
                "sc.exe",
                "failure",
                "TrilanAgentNVR",
                "reset=",
                "86400",
                "actions=",
                "restart/5000/restart/10000/restart/30000",
            ],
            capture_output=True,
            creationflags=no_window,
            timeout=10,
        )
        subprocess.run(
            ["sc.exe", "failureflag", "TrilanAgentNVR", "1"],
            capture_output=True,
            creationflags=no_window,
            timeout=10,
        )
        # Nome exibido em services.msc (máquinas instaladas com o nome antigo atualizam sozinhas)
        subprocess.run(
            ["sc.exe", "config", "TrilanAgentNVR", "DisplayName=", "Trilan — Agente Backup"],
            capture_output=True,
            creationflags=no_window,
            timeout=10,
        )
    except Exception:
        pass


class TrilanAgentService(win32serviceutil.ServiceFramework):
    _svc_name_ = "TrilanAgentNVR"
    _svc_display_name_ = "Trilan — Agente Backup"
    _svc_description_ = "Executa backups automaticos de NVRs e envia os arquivos ao servidor Trilan."
    _svc_start_type_ = win32service.SERVICE_AUTO_START

    def __init__(self, args):
        super().__init__(args)
        self.stop_requested = False
        # Manual-reset: a thread de ping e o loop principal esperam no mesmo evento de parada
        self.hWaitStop = win32event.CreateEvent(None, 1, 0, None)
        self.hPingResp = win32event.CreateEvent(None, 0, 0, None)
        self.ping_responses = queue.Queue()
        self.last_backup_finished_at = 0.0
        self.schedule_hour = 2
        self.schedule_minute = 0
        # Última config do servidor: a agenda de cada equipamento (1.1.75) sai dela
        self.server_cfg = {}
        self.config_loaded = False
        self.schedule_updated = False
        self.threads_iniciadas = False
        # Reinício pedido pelo painel: o processo termina com erro para a recuperação do Windows religar
        self.reiniciar_pelo_windows = False
        # Atualização OTA baixada: o processo sai na hora para o script de troca copiar o executável novo
        self.sair_apos_atualizacao = False

        sec_desc = win32security.SECURITY_DESCRIPTOR()
        sec_desc.SetSecurityDescriptorDacl(1, None, 0)
        sec_attr = win32security.SECURITY_ATTRIBUTES()
        sec_attr.SECURITY_DESCRIPTOR = sec_desc
        self.hBackupManual = win32event.CreateEvent(sec_attr, 0, 0, EVENTO_BACKUP_MANUAL)

    def SvcStop(self):
        self.ReportServiceStatus(win32service.SERVICE_STOP_PENDING)
        log("Parada solicitada.")
        # Parada a pedido: a tarefa de vigia não religa. No desligamento do Windows (SvcShutdown) não há marca.
        from src.application import vigia
        vigia.marcar_parado()
        self.stop_requested = True
        win32event.SetEvent(self.hWaitStop)

    def SvcShutdown(self):
        # Chamado pelo Windows quando o servidor é desligado/reiniciado (SERVICE_CONTROL_SHUTDOWN)
        self.ReportServiceStatus(win32service.SERVICE_STOP_PENDING)
        log("Desligamento do Windows detectado (SvcShutdown). Encerrando servico de forma limpa...")
        self.stop_requested = True
        win32event.SetEvent(self.hWaitStop)

    def SvcDoRun(self):
        # Reporta SERVICE_RUNNING imediatamente ao SCM para evitar timeout de inicialização no boot
        self.ReportServiceStatus(win32service.SERVICE_RUNNING)
        _garantir_logging()
        from src.application import vigia
        vigia.limpar_marcas()
        # Tarefa que religa o serviço se a partida falhar (só no executável instalado, nunca rodando do código)
        if getattr(sys, "frozen", False):
            threading.Thread(target=vigia.instalar_tarefa, args=(DIRETORIO,), daemon=True).start()

        # Auto-cura em background: aplica delayed-auto e políticas de falha mesmo em máquinas atualizadas via OTA
        threading.Thread(target=_configurar_recuperacao_servico, daemon=True).start()

        # Tenta carregar a versão do updater se possível
        try:
            from src.application.updater import get_current_version
            v = get_current_version()
        except Exception:
            v = "Desconhecida"

        log("=" * 60)
        log(f"TRILAN AGENT NVR INICIADO (Versão: {v})")
        log(f"Diretorio: {DIRETORIO}")
        # Em thread: nunca atrasa nem derruba a inicialização do serviço
        threading.Thread(target=reabrir_bandeja_atualizada, daemon=True).start()
        # Loop de resiliência: se ocorrer erro inesperado no boot (ex.: rede/disco ainda subindo),
        # não encerra o processo com código 0 (o que impediria o Windows SCM de reiniciar o serviço).
        while not self.stop_requested:
            try:
                self._load_schedule_and_run()
                if not self.stop_requested:
                    log("Ciclo principal encerrou sem solicitacao de parada. Reiniciando em 10s...", is_error=True)
            except Exception:
                log(f"ERRO FATAL (tentando recuperar em 10s):\n{traceback.format_exc()}", is_error=True)

            if not self.stop_requested:
                if self._esperar_parada(10):
                    break

        log("TRILAN AGENT NVR ENCERRADO")
        log("=" * 60)
        if self.reiniciar_pelo_windows:
            # Termina sem avisar "parado" ao Windows: ele trata como falha e a recuperação configurada
            # (_configurar_recuperacao_servico) religa o serviço em 5 s. É a segunda garantia, caso o
            # script de reinício (SCRIPT_REINICIO) não consiga.
            logging.shutdown()
            os._exit(1)
        if self.sair_apos_atualizacao:
            # Saindo normalmente, o Python espera threads e pools pendentes antes de terminar; o processo
            # antigo seguia vivo, travava o TrilanAgentService.exe e a cópia falhava (a 1.1.32 voltava em laço).
            # Avisa "parado" antes de sair: sem isso a recuperação do Windows religaria a versão antiga.
            self.ReportServiceStatus(win32service.SERVICE_STOPPED)
            logging.shutdown()
            os._exit(0)

    def _init_webhooks(self, server_cfg: dict):
        """Inicializa integrações locais de webhook (Digifort / Defense) de forma segura."""
        from src.core.config import equipamentos_do_config, parse_config_extra
        for eq in equipamentos_do_config(server_cfg):
            tipo = (eq.get("tipo") or "").upper()
            if tipo == "DIGIFORT":
                cfg_ext = parse_config_extra(eq)
                caminho_csv = cfg_ext.get("caminho_csv", "")
                caminho_log = cfg_ext.get("caminho_log_csv", "")
                try:
                    from src.application.webhook_digifort import start_webhook
                    start_webhook(caminho_csv, caminho_log, eq.get("cameras_config"))
                    log("Monitoramento Digifort por Ping ICMP iniciado com sucesso.")
                except Exception as e:
                    log(f"Falha ao iniciar monitoramento Digifort por Ping: {e}", is_error=True)
            elif tipo == "DEFENSE":
                try:
                    from src.application.webhook_defense import start_webhook_defense
                    start_webhook_defense()
                    log("Agente Webhook Defense IA iniciado com sucesso na porta 8181.")
                except Exception as e:
                    log(f"Falha ao iniciar Agente Webhook Defense IA: {e}", is_error=True)

    def _load_schedule_and_run(self):
        """Lê o agent.conf e a config do servidor (agenda e webhooks) e roda o loop principal."""
        if str(DIRETORIO) not in sys.path:
            sys.path.insert(0, str(DIRETORIO))

        from src.core.config import load_conf, ConfigError
        from src.application.api_client import fetch_server_config

        log(f"Lendo configuracoes de: {DIRETORIO / 'agent.conf'}")
        try:
            conf = load_conf()
        except ConfigError as e:
            log(str(e), is_error=True)
            return

        log(f"Servidor configurado: {conf['server_url']}")
        log(f"Client ID: {conf['client_id']}")

        log(f"Testando comunicacao com o servidor: {conf['server_url']}/api/v1/agent/config ...")
        try:
            server_cfg = fetch_server_config(conf)
            self.schedule_hour = int(server_cfg.get("backup_hour", 2))
            self.schedule_minute = int(server_cfg.get("backup_minute", 0))
            self.server_cfg = server_cfg
            self.config_loaded = True
            log("COMUNICACAO BEM SUCEDIDA! Configuracoes do servidor recebidas.")
            self._init_webhooks(server_cfg)
        except Exception as e:
            log(f"FALHA na comunicacao com o servidor: {e}", is_error=True)
            log("Usando horario padrao 02:00 para o proximo backup (sincronizara automaticamente quando a conexao voltar).")
            self.schedule_hour, self.schedule_minute = 2, 0
            self.config_loaded = False

        self._run_loop(conf)

    def _restart_service(self):
        """Reinício pedido pelo painel, por dois caminhos independentes:
        1) SCRIPT_REINICIO (fora deste processo) espera o processo do serviço sair e o inicia de novo;
        2) o processo termina com erro e a recuperação do Windows o religa em 5 s.
        """
        pid_servico = os.getpid()
        try:
            # No executável de arquivo único quem o Windows acompanha é o processo pai (o bootloader)
            import psutil
            pai = psutil.Process(pid_servico).parent()
            if pai is not None and pai.name().lower() == "trilanagentservice.exe":
                pid_servico = pai.pid
        except Exception:
            pass
        script = (SCRIPT_REINICIO.replace("__LOG__", str(PASTA_LOG / "reinicio.log"))
                  .replace("__PID__", str(pid_servico)))
        try:
            # Console oculto + entradas/saídas nulas. NÃO usar DETACHED_PROCESS: sem console o PowerShell
            # fecha na hora sem executar o script (era por isso que o serviço não voltava no reinício).
            subprocess.Popen(
                ["powershell.exe", "-ExecutionPolicy", "Bypass", "-NoProfile", "-NonInteractive", "-Command", script],
                creationflags=subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP,
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
        except Exception as e:
            log(f"Falha ao iniciar o script de reinicio (a recuperacao do Windows vai religar): {e}", is_error=True)
        self.reiniciar_pelo_windows = True
        self.stop_requested = True
        win32event.SetEvent(self.hWaitStop)

    @staticmethod
    def _resumo_ping(ping_resp) -> str:
        """Resumo do ping seguro para log (as tarefas *_task contem usuario/senha): delas só vão os campos de
        _CAMPOS_TAREFA_PING."""
        if not isinstance(ping_resp, dict):
            return "<resposta invalida>"
        resumo = {k: v for k, v in ping_resp.items() if k not in _CAMPOS_TAREFA_PING}
        for chave, campos in _CAMPOS_TAREFA_PING.items():
            task = ping_resp.get(chave)
            if chave == "status_cameras_tasks":
                if isinstance(task, list) and task:
                    resumo[chave] = [{k: t.get(k) for k in campos} for t in task if isinstance(t, dict)]
            elif task:
                t = task if isinstance(task, dict) else {}
                resumo[chave] = {k: t.get(k) for k in campos}
        return str(resumo)

    @staticmethod
    def _disparar_conexao(ping_resp: dict, conf: dict):
        """Teste de conexão pedido pelo painel: roda em thread, na hora (também durante um backup)."""
        task = ping_resp.get("conexao_task") if isinstance(ping_resp, dict) else None
        if not isinstance(task, dict):
            return
        log(f"Teste de conexao solicitado pelo painel: {task.get('tipo')} {task.get('name')}")
        from src.application.api_client import send_conexao_progresso
        from src.application.teste_conexao import executar_teste_conexao

        def rodar(task=task):
            try:
                r = executar_teste_conexao(task, conf, lambda estado: send_conexao_progresso(conf, estado))
                log(f"Teste de conexao de {task.get('name')} concluido: ok={r['ok']} - {r['mensagem']}")
            except Exception as e:
                log(f"Falha no teste de conexao: {e}", is_error=True)

        threading.Thread(target=rodar, daemon=True).start()

    @staticmethod
    def _disparar_leitura_cameras(ping_resp: dict, conf: dict):
        """Cameras pedidas pelo painel (com gravacao) ou pelas IAs (so status), sem backup: em threads, na hora."""
        if not isinstance(ping_resp, dict):
            return
        tasks = [ping_resp.get("cameras_task"), *(ping_resp.get("status_cameras_tasks") or [])]
        tasks = [t for t in tasks if isinstance(t, dict)]
        if not tasks:
            return
        from src.application.api_client import send_leitura_cameras
        from src.application.leitura_cameras import executar_leitura_cameras

        def rodar(task):
            try:
                r = executar_leitura_cameras(task, conf, lambda envio: send_leitura_cameras(conf, envio))
                log(f"Leitura de cameras de {task.get('name')} concluida: ok={r['ok']} - {r['mensagem']}")
            except Exception as e:
                log(f"Falha na leitura de cameras: {e}", is_error=True)

        for task in tasks:
            pedido = "status das cameras" if task.get("somente_status") else "cameras e gravacoes"
            log(f"Leitura de {pedido} solicitada: {task.get('tipo')} {task.get('name')}")
            threading.Thread(target=rodar, args=(task,), daemon=True).start()

    @staticmethod
    def _disparar_comando_alarme(ping_resp: dict, conf: dict):
        """Armar/desarmar central de alarme pedido pelo painel: roda em thread a partir do proprio ping, para nao
        esperar o loop principal (que fica preso durante o backup)."""
        task = ping_resp.get("alarme_task")
        if not isinstance(task, dict):
            return
        log(f"Comando de alarme solicitado pelo painel: {task.get('acao')} central {task.get('central_id')} "
            f"({task.get('equipamento')}).")
        from src.application.status_alarmes_defense import atender_comando_alarme

        def executar(task=task):
            sucesso = atender_comando_alarme(task, conf)
            log(f"Comando de alarme {task.get('acao')} concluido: sucesso={sucesso}", is_error=not sucesso)

        threading.Thread(target=executar, daemon=True).start()

    @staticmethod
    def _disparar_provisionamento_onu(ping_resp: dict, conf: dict):
        """Autorizar/configurar ONU pedido pelo painel ou pela IA: roda em thread, como o comando de alarme."""
        task = ping_resp.get("onu_task")
        if not isinstance(task, dict):
            return
        reinicio = task.get("acao") == "REINICIAR_UNM2000"
        if reinicio:
            log(f"Reinicio dos servicos da UNM2000 solicitado ({task.get('equipamento')}).")
        else:
            log(f"Provisionamento de ONU solicitado: {task.get('indice')} modo {task.get('modo')} na OLT "
                f"{task.get('olt_ip')} ({task.get('equipamento')}).")
        from src.olt.provisionar_onu import atender_provisionamento_onu

        def executar(task=task):
            sucesso = atender_provisionamento_onu(task, conf)
            if reinicio:
                log(f"Pedido de reinicio da UNM2000 atendido: sucesso={sucesso}", is_error=not sucesso)
            else:
                log(f"Provisionamento da ONU {task.get('indice')} concluido: sucesso={sucesso}", is_error=not sucesso)

        threading.Thread(target=executar, daemon=True).start()

    def _ping_loop(self, conf: dict):
        """Pinga independente de backups em andamento no loop principal: um a cada 15 s (início a início) ou, se o
        servidor segura o ping ("ping_longo", >= 1.1.82), um logo depois do outro."""
        from src.application.api_client import espera_ate_o_proximo_ping, ping_server, send_eventos_sistema
        from src.application import estado, eventos_windows

        last_successful_ping = time.monotonic()
        while not self.stop_requested:
            inicio = time.monotonic()
            ping_resp = None
            try:
                # "comando_alarme": o servidor só entrega o alarme_task (leva a senha do DEFENSE) a quem declara
                # "provisionar_onu" (>= 1.2.2): idem para o onu_task (leva a senha Telnet da OLT e a do PPPoE);
                # "renomear_onu" (>= 1.2.4): grava o nome da ONU no banco da UNM2000 (onu_task com nome ou RENOMEAR)
                # "reiniciar_unm2000" (>= 1.2.9): onu_task REINICIAR_UNM2000, so reinicia os servicos da UNM2000
                ping_resp = ping_server(conf, recursos_extra=("comando_alarme", "provisionar_onu", "renomear_onu",
                                                              "reiniciar_unm2000"))
                if ping_resp:
                    # O servidor já registra cada ping: esta linha fica só no arquivo local
                    log(f"Ping recebido pelo servidor. Instrucoes: {self._resumo_ping(ping_resp)}", remoto=False)
                    self._disparar_conexao(ping_resp, conf)
                    self._disparar_leitura_cameras(ping_resp, conf)
                    # Erros de disco/NTFS e desligamentos inesperados do log do Windows (a cada 15 min, em 2º plano)
                    eventos_windows.disparar(lambda eventos: send_eventos_sistema(conf, eventos))
                    if time.monotonic() - last_successful_ping > 300:
                        log("Servidor voltou a responder apos periodo de desconexao!")
                    last_successful_ping = time.monotonic()
                    if ping_resp.get("restart") and estado.backup_em_andamento:
                        # O servidor só manda reiniciar com backup em andamento quando ele passou do razoável:
                        # o loop principal está preso nele e nunca leria este comando
                        self._reinicio_forcado("reinicio pedido pelo painel com backup travado.")
                    self._disparar_comando_alarme(ping_resp, conf)
                    self._disparar_provisionamento_onu(ping_resp, conf)
                    self.ping_responses.put(ping_resp)
                    win32event.SetEvent(self.hPingResp)
                else:
                    log("Ping enviado, mas resposta vazia.")
            except Exception as e:
                log(f"Falha ao enviar ping para o servidor (tentara novamente em {PING_INTERVAL_S}s): {e}", is_error=True)

            espera = espera_ate_o_proximo_ping(inicio, ping_resp, time.monotonic())
            if self._esperar_parada(espera):
                return

    def _esperar_parada(self, segundos: float) -> bool:
        """Espera `segundos` ou a parada do serviço. True = o serviço está parando."""
        return win32event.WaitForSingleObject(self.hWaitStop, int(segundos * 1000)) == win32event.WAIT_OBJECT_0

    def _ciclo_loop(self, conf: dict, espera_inicial_s: int, intervalo_s: int, coletar, enviar, erro: str,
                    aviso_em_backup: str = None):
        """Coleta periódica: lê os equipamentos do servidor, `coletar(equipamentos)` e `enviar(conf, lista)`.
        A espera inicial não sobrecarrega a subida do serviço. Com `aviso_em_backup`, o ciclo é pulado (e o aviso vai
        ao log) enquanto há backup em andamento."""
        from src.application import estado
        from src.application.api_client import fetch_server_config
        from src.core.config import equipamentos_do_config

        if self._esperar_parada(espera_inicial_s):
            return
        while not self.stop_requested:
            try:
                if aviso_em_backup and estado.backup_em_andamento:
                    log(aviso_em_backup)
                else:
                    lista = coletar(equipamentos_do_config(fetch_server_config(conf)))
                    if lista:
                        enviar(conf, lista)
            except Exception as e:
                log(f"{erro}: {e}", is_error=True)
            if self._esperar_parada(intervalo_s):
                return

    def _presenca_loop(self, conf: dict):
        """Coleta periodicamente o status de presença das câmeras e envia ao servidor."""
        from src.application.api_client import send_presenca_cameras
        from src.application.presenca_cameras import coletar_presenca, INTERVALO_PRESENCA_S
        self._ciclo_loop(conf, 90, INTERVALO_PRESENCA_S, coletar_presenca, send_presenca_cameras,
                         "Falha no ciclo de presença de câmeras", "Presença de câmeras ignorada: backup em andamento.")

    def _reinicio_forcado(self, motivo: str):
        """Reinício com o loop principal preso num backup: ele não processa pings nem para sozinho, então
        pede o reinício (script externo + recuperação do Windows) e encerra o processo na hora."""
        log(f"Reiniciando o servico a forca: {motivo}", is_error=True, enviar=True)
        try:
            self._restart_service()
        except Exception as e:
            log(f"Falha ao preparar o reinicio forcado: {e}", is_error=True)
        time.sleep(3)  # dá tempo de o log chegar ao disco e ao servidor
        logging.shutdown()
        os._exit(1)

    def _vigia_backup_loop(self):
        """Backup travado (equipamento que não responde, sem limite de tempo) prendia o loop principal
        por dias: sem reinício pelo painel, sem atualização (OTA) e sem o backup seguinte."""
        from src.application import estado

        while not self.stop_requested:
            if self._esperar_parada(60):
                return
            minutos = estado.backup_ha_min()
            if minutos is not None and minutos * 60 >= LIMITE_BACKUP_S:
                self._reinicio_forcado(f"backup em andamento ha {minutos} min (limite {LIMITE_BACKUP_S // 3600} h).")

    def _noite_loop(self, conf: dict):
        """Imagem da noite das câmeras DIGIFORT/DEFENSE: captura ao vivo só na janela 19h30-4h."""
        from src.application import estado
        from src.application.api_client import fetch_server_config
        from src.application.captura_noite_vms import INTERVALO_CICLO_S, capturar_noite_vms, na_janela_noite
        from src.core.config import equipamentos_do_config

        if self._esperar_parada(120):
            return

        while not self.stop_requested:
            try:
                if na_janela_noite(datetime.now()) and not estado.backup_em_andamento:
                    capturar_noite_vms(equipamentos_do_config(fetch_server_config(conf)), conf)
            except Exception as e:
                log(f"Falha no ciclo da imagem da noite: {e}", is_error=True)

            if self._esperar_parada(INTERVALO_CICLO_S):
                return

    def _verificacao_loop(self, conf: dict):
        """Verificação diária das imagens: captura da gravação a imagem do dia e a da noite das câmeras com
        referência (equipamentos com a verificação ligada no painel), fora do backup, uma câmera por vez."""
        from src.application import estado
        from src.application.api_client import fetch_server_config
        from src.application.verificacao_imagens import INTERVALO_CICLO_S, executar_ciclo
        from src.core.config import equipamentos_do_config

        if self._esperar_parada(180):
            return

        while not self.stop_requested:
            try:
                if not estado.backup_em_andamento:
                    executar_ciclo(equipamentos_do_config(fetch_server_config(conf)), conf,
                                   parar=lambda: self.stop_requested or estado.backup_em_andamento)
            except Exception as e:
                log(f"Falha no ciclo da verificação das imagens: {e}", is_error=True)

            if self._esperar_parada(INTERVALO_CICLO_S):
                return

    def _olt_loop(self, conf: dict):
        """Status das OLTs (ONUs e sinal), independente do backup diário: de 30 s em 30 s, ou mais em OLT lenta
        (`status_olt.proxima_espera`); a leitura pedida pelo painel ou pela IA tem prioridade."""
        from src.application.api_client import fetch_server_config, send_status_olts
        from src.application.status_olt import (
            ESPERA_INICIAL_S, INTERVALO_SEM_OLT_S, CadastroGuardado, ciclo_periodico,
        )
        from src.core.config import equipamentos_do_config

        if self._esperar_parada(ESPERA_INICIAL_S):
            return

        cadastro = CadastroGuardado(lambda: equipamentos_do_config(fetch_server_config(conf)))
        while not self.stop_requested:
            espera = INTERVALO_SEM_OLT_S
            try:
                espera = ciclo_periodico(cadastro, lambda lista: send_status_olts(conf, lista))
            except Exception as e:
                log(f"Falha no ciclo de status das OLTs: {e}", is_error=True)

            if self._esperar_parada(espera):
                return

    def _antena_loop(self, conf: dict):
        """Status das antenas (equipamento ANTENA) lido pelo MikroTik por SSH, mais o ping de cada uma."""
        from src.application.api_client import send_status_antenas
        from src.application.status_antena import INTERVALO_ANTENA_S, coletar_status_antenas
        self._ciclo_loop(conf, 90, INTERVALO_ANTENA_S, coletar_status_antenas, send_status_antenas,
                         "Falha no ciclo de status das antenas")

    def _pabx_loop(self, conf: dict):
        """Ramais, troncos, filas e saúde dos PABX Issabel, lidos pela interface web (só consultas): de 30 s em 30 s,
        ou mais em PABX lento (`status_pabx.proxima_espera`); a leitura pedida pelo painel ou pela IA tem prioridade."""
        from src.application.api_client import fetch_server_config, send_status_pabx
        from src.application.status_olt import CadastroGuardado
        from src.application.status_pabx import ESPERA_INICIAL_S, INTERVALO_SEM_PABX_S, ciclo_periodico
        from src.core.config import equipamentos_do_config

        if self._esperar_parada(ESPERA_INICIAL_S):
            return
        cadastro = CadastroGuardado(lambda: equipamentos_do_config(fetch_server_config(conf)))
        while not self.stop_requested:
            espera = INTERVALO_SEM_PABX_S
            try:
                espera = ciclo_periodico(cadastro, lambda lista: send_status_pabx(conf, lista))
            except Exception as e:
                log(f"Falha no ciclo de status do PABX: {e}", is_error=True)
            if self._esperar_parada(espera):
                return

    def _alarmes_loop(self, conf: dict):
        """Alarmes das centrais Intelbras cadastradas nos equipamentos DEFENSE, independente do backup diário."""
        from src.application.api_client import send_status_alarmes
        from src.application.status_alarmes_defense import INTERVALO_ALARMES_S, coletar_status_alarmes
        self._ciclo_loop(conf, 150, INTERVALO_ALARMES_S, coletar_status_alarmes, send_status_alarmes,
                         "Falha no ciclo de alarmes do DEFENSE")

    def _hikcentral_loop(self, conf: dict):
        """Leitura do HikCentral (alarmes, backup próprio, saúde, gravadores) nos equipamentos com ela ligada."""
        from src.application.api_client import send_status_hikcentral
        from src.application.status_hikcentral import INTERVALO_HIKCENTRAL_S, coletar_status_hikcentral
        self._ciclo_loop(conf, 120, INTERVALO_HIKCENTRAL_S, coletar_status_hikcentral, send_status_hikcentral,
                         "Falha no ciclo de leitura do HikCentral")

    def _logs_loop(self, conf: dict):
        """Envia periodicamente os logs acumulados do agente ao servidor."""
        from src.application import log_remoto

        try:
            log_remoto.instalar(conf)
        except Exception:
            pass

        while not self.stop_requested:
            try:
                while not self.stop_requested:
                    enviados = log_remoto.enviar_pendentes(conf)
                    if enviados < log_remoto.MAX_POR_ENVIO:
                        break
            except Exception:
                pass

            if self._esperar_parada(log_remoto.INTERVALO_ENVIO_S):
                break

        # Ao sair do laço (parada do serviço), faz uma última tentativa de envio
        try:
            log_remoto.enviar_pendentes(conf)
        except Exception:
            pass

    def _disparar_rtsp(self, ping_resp: dict, conf: dict):
        """Dispara em thread o teste RTSP pedido pelo dashboard, se houver."""
        task = ping_resp.get("rtsp_task")
        if not task:
            return
        log("Teste RTSP solicitado pelo dashboard! Iniciando teste local...")
        from src.camera.rtsp_client import executar_tarefa_rtsp
        from src.application.api_client import send_rtsp_result

        def run_and_send_rtsp(task=task):
            try:
                result = executar_tarefa_rtsp(task)
                send_rtsp_result(conf, result)
                log(f"Teste RTSP concluído e enviado: sucesso={result['success']}")
            except Exception as e:
                log(f"Falha no teste RTSP: {e}", is_error=True)

        threading.Thread(target=run_and_send_rtsp, daemon=True).start()

    def _process_ping_responses(self, agent_mod, conf: dict) -> bool:
        """Executa as instruções recebidas nos pings. Retorna True se o serviço deve encerrar."""
        from src.application.updater import check_and_apply_update

        while True:
            try:
                ping_resp = self.ping_responses.get_nowait()
            except queue.Empty:
                return False

            # Se ligou sem internet/servidor, busca a configuração em memória sem derrubar o serviço
            if not self.config_loaded:
                log("Servidor voltou a responder! Sincronizando configuracoes em execucao...")
                try:
                    from src.application.api_client import fetch_server_config
                    server_cfg = fetch_server_config(conf)
                    self._init_webhooks(server_cfg)
                    self.config_loaded = True
                    if self._atualizar_agenda(server_cfg):
                        log("Agenda de backup atualizada com a configuracao do servidor.")
                    else:
                        log("Configuracoes e agendamento sincronizados com sucesso.")
                except Exception as e:
                    log(f"Falha ao sincronizar configuracoes apos reconexao: {e}", is_error=True)

            self._disparar_rtsp(ping_resp, conf)

            if ping_resp.get("restart"):
                log("Reinicio solicitado pelo dashboard. Agendando reinicio do servico...")
                self._restart_service()
                return True

            if ping_resp.get("backup"):
                from src.application.agenda import juntar_pedidos
                somente = juntar_pedidos([ping_resp.get("backup_equipamentos")])
                seguinte = False
                while True:
                    if somente is None:
                        log("Geracao de backup manual solicitada pelo dashboard!")
                    else:
                        log(f"Backup manual de {len(somente)} equipamento(s) solicitado pelo dashboard!")
                    # O pedido que chegou durante o backup anterior não é repetição: passa pela trava de 60 s
                    self._executar_backup(agent_mod, "manual_dashboard", somente=somente, forcar=seguinte)
                    seguinte = True
                    # Pedidos de backup que chegaram durante a execução: os já atendidos por este backup são
                    # descartados; um equipamento ainda não feito (ou "todos", depois de um backup parcial) roda em seguida
                    pendentes = []
                    while not self.ping_responses.empty():
                        try:
                            discarded = self.ping_responses.get_nowait()
                            self._disparar_rtsp(discarded, conf)
                            if discarded.get("restart"):
                                self._restart_service()
                                return True
                            if discarded.get("backup"):
                                pendentes.append(discarded.get("backup_equipamentos"))
                        except queue.Empty:
                            break
                    proximo = juntar_pedidos(pendentes) if pendentes else []
                    if somente is None:
                        proximo = []  # o backup que terminou fez todos: nada do que chegou fica de fora
                    elif proximo is not None:
                        proximo = [i for i in proximo if i not in somente]
                    if pendentes and (proximo is None or proximo):
                        log(f"{len(pendentes)} pedido(s) de backup chegaram durante a execucao; executando o que falta.")
                        somente = proximo
                        continue
                    if pendentes:
                        log(f"Descartadas {len(pendentes)} instrucoes repetidas de backup acumuladas durante a execucao.")
                    break

            try:
                atualizou = check_and_apply_update(conf)
            except Exception:
                log(f"[OTA] Erro inesperado na verificacao de atualizacao:\n{traceback.format_exc()}", is_error=True)
                atualizou = False
            if atualizou:
                log("[OTA] Nova versao baixada e aplicada. Aguardando reinicio do servico...")
                self.sair_apos_atualizacao = True
                self.stop_requested = True
                win32event.SetEvent(self.hWaitStop)
                return True

    def _run_loop(self, conf: dict):
        """Sobe as threads (uma vez por processo) e espera o próximo backup agendado, o backup manual da bandeja ou
        as respostas de ping."""
        import agent as agent_mod

        if not self.threads_iniciadas:
            self.threads_iniciadas = True
            threading.Thread(target=self._ping_loop, args=(conf,), daemon=True).start()
            threading.Thread(target=self._presenca_loop, args=(conf,), daemon=True).start()
            threading.Thread(target=self._noite_loop, args=(conf,), daemon=True).start()
            threading.Thread(target=self._verificacao_loop, args=(conf,), daemon=True).start()
            threading.Thread(target=self._olt_loop, args=(conf,), daemon=True).start()
            threading.Thread(target=self._alarmes_loop, args=(conf,), daemon=True).start()
            threading.Thread(target=self._antena_loop, args=(conf,), daemon=True).start()
            threading.Thread(target=self._hikcentral_loop, args=(conf,), daemon=True).start()
            threading.Thread(target=self._pabx_loop, args=(conf,), daemon=True).start()
            threading.Thread(target=self._vigia_backup_loop, daemon=True).start()
            threading.Thread(target=self._logs_loop, args=(conf,), daemon=True).start()
            threading.Thread(target=self._agenda_loop, args=(conf,), daemon=True).start()

        from src.application import agenda as agenda_mod
        # Último horário executado: o próximo é calculado depois dele, para não pular um horário que passou
        # enquanto um backup demorado rodava (ex.: 02:00 terminou às 02:40 e havia outro equipamento às 02:30)
        ultimo_disparo = None
        while not self.stop_requested:
            agora = datetime.now()
            base = ultimo_disparo if ultimo_disparo is not None and agora - ultimo_disparo < timedelta(hours=12) else agora
            proximo, somente, nomes = agenda_mod.proximo_disparo(self.server_cfg, base)
            if proximo is None:
                proximo = agora.replace(hour=self.schedule_hour, minute=self.schedule_minute, second=0, microsecond=0)
                if proximo <= agora:
                    proximo += timedelta(days=1)
            quais = "todos os equipamentos" if somente is None else ", ".join(nomes)
            log(f"Proximo backup: {proximo.strftime('%d/%m/%Y %H:%M')} ({quais})")

            while not self.stop_requested:
                # Se as configurações foram atualizadas dinamicamente, recalcula o próximo backup
                if self.schedule_updated:
                    self.schedule_updated = False
                    break

                segundos = (proximo - datetime.now()).total_seconds()
                if segundos <= 0:
                    ultimo_disparo = proximo
                    self._executar_backup(agent_mod, "scheduled", somente=somente, agendado_para=proximo)
                    break

                # Reduzido de 60s para 5s para que o Agente consiga capturar os pings e comandos RTSP a tempo
                espera_ms = int(min(segundos, 5) * 1000)
                resultado = win32event.WaitForMultipleObjects(
                    [self.hWaitStop, self.hBackupManual, self.hPingResp], False, espera_ms
                )
                if resultado == win32event.WAIT_OBJECT_0:
                    return
                elif resultado == win32event.WAIT_OBJECT_0 + 1:
                    self._executar_backup(agent_mod, "manual")
                elif resultado == win32event.WAIT_OBJECT_0 + 2:
                    if self._process_ping_responses(agent_mod, conf):
                        return

    def _atualizar_agenda(self, server_cfg: dict) -> bool:
        """Guarda a config nova; se a agenda mudou, o loop principal recalcula o próximo backup. Retorna se mudou."""
        from src.application import agenda as agenda_mod
        mudou = agenda_mod.assinatura(server_cfg) != agenda_mod.assinatura(self.server_cfg)
        self.server_cfg = server_cfg
        self.schedule_hour = int(server_cfg.get("backup_hour", self.schedule_hour))
        self.schedule_minute = int(server_cfg.get("backup_minute", self.schedule_minute))
        if mudou:
            self.schedule_updated = True
        return mudou

    def _agenda_loop(self, conf: dict):
        """Relê a config a cada 5 min (1.1.75): a agenda de um equipamento muda sem reiniciar o agente."""
        from src.application.api_client import fetch_server_config
        while not self._esperar_parada(INTERVALO_AGENDA_S):
            if not self.config_loaded:
                continue  # a reconexão em _process_ping_responses carrega a config
            try:
                if self._atualizar_agenda(fetch_server_config(conf)):
                    log("Agenda de backup alterada no painel; recalculando o proximo backup.")
            except Exception as e:
                log(f"Falha ao reler a agenda de backup (tentara de novo em {INTERVALO_AGENDA_S // 60} min): {e}",
                    remoto=False)

    def _executar_backup(self, agent_mod, trigger: str, somente=None, agendado_para=None, forcar=False):
        """Roda o backup marcando o estado compartilhado (o ping avisa o servidor; o vigia mede o tempo)."""
        if self.stop_requested:
            return
        agora = time.monotonic()
        # O agendado não se repete (o loop avança de horário); a trava de 60 s é para pedidos repetidos do painel
        if not forcar and trigger != "scheduled" and agora - self.last_backup_finished_at < 60:
            log(f"IGNORANDO BACKUP DUPLICADO ({trigger}) — Ultimo backup finalizou ha menos de 60 segundos.")
            return

        from src.application import estado
        log(f"INICIANDO BACKUP — {trigger.upper()}", enviar=True)
        estado.backup_inicio = time.monotonic()
        estado.backup_em_andamento = True
        try:
            agent_mod.run_backup(trigger, somente=somente, agendado_para=agendado_para)
            self.last_backup_finished_at = time.monotonic()
            log("BACKUP FINALIZADO.", enviar=True)
        except Exception:
            self.last_backup_finished_at = time.monotonic()
            log(f"ERRO NO BACKUP:\n{traceback.format_exc()}", is_error=True)
        finally:
            estado.backup_em_andamento = False


if __name__ == "__main__":
    if len(sys.argv) == 1:
        servicemanager.Initialize()
        servicemanager.PrepareToHostSingle(TrilanAgentService)
        servicemanager.StartServiceCtrlDispatcher()
    else:
        # Identifica o comando real ignorando flags como --startup=...
        acoes_cli = [a.lower() for a in sys.argv[1:] if not a.startswith("-")]
        acao_cli = acoes_cli[0] if acoes_cli else ""
        # Se for install ou update e não especificou --startup, define como delayed por padrão (opções devem vir antes da ação)
        if acao_cli in ("install", "update") and not any(a.startswith("--startup") for a in sys.argv):
            sys.argv.insert(1, "--startup=delayed")
        win32serviceutil.HandleCommandLine(TrilanAgentService)
        # Após install ou update, garante inicialização delayed-auto e recuperação de falhas no Windows SCM
        if acao_cli in ("install", "update"):
            _configurar_recuperacao_servico()