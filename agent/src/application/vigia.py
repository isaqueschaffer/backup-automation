"""Tarefa agendada que religa o serviço do agente quando ele está parado sem ninguém ter pedido.

Motivo (CFTV 03 - Navarro, 06/12/2026): depois de uma queda de energia o Windows não conseguiu iniciar o serviço
dentro dos 30 s (eventos 7009/7000) e nunca mais tentou: a recuperação do SCM só vale para o serviço que caiu depois
de iniciado. A máquina ficou 25 h sem agente, até alguém reiniciar na mão.

A tarefa roda a cada 5 min como SYSTEM e **não** religa quando:
- o serviço foi parado a pedido (bandeja, services.msc) desde o último boot: marca `parado_a_pedido`;
- há uma atualização OTA em andamento: marca `atualizando` (ignorada depois de 20 min, caso o script tenha morrido);
- o Windows acabou de ligar (a partida atrasada do próprio SCM ainda não rodou) ou o serviço está desabilitado.

O script e o XML ficam na pasta de instalação (só administrador grava): em ProgramData um usuário comum poderia
trocar o conteúdo de algo executado como SYSTEM.
"""
import logging
import os
import subprocess
from pathlib import Path

NOME_TAREFA = "TrilanAgentVigia"
SERVICO = "TrilanAgentNVR"
MARCA_PARADO = "parado_a_pedido"
MARCA_ATUALIZANDO = "atualizando"
MINUTOS_APOS_BOOT = 8       # a partida atrasada do Windows acontece uns 5 min depois do boot
MINUTOS_ATUALIZACAO = 20

SCRIPT_VIGIA = rf"""$ErrorActionPreference = 'Stop'
$svc = '{SERVICO}'
$dir = Join-Path $env:ProgramData 'Trilan NVR Backup Agent'
$log = Join-Path $dir 'logs\vigia.log'
function L($m) {{ try {{ Add-Content -Path $log -Encoding UTF8 -Value ("[{{0}}] {{1}}" -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $m) }} catch {{}} }}

$s = Get-Service -Name $svc -ErrorAction SilentlyContinue
if (-not $s -or "$($s.Status)" -ne 'Stopped') {{ exit 0 }}
$boot = (Get-CimInstance Win32_OperatingSystem).LastBootUpTime
if (((Get-Date) - $boot).TotalMinutes -lt {MINUTOS_APOS_BOOT}) {{ exit 0 }}
$atualizando = Join-Path $dir '{MARCA_ATUALIZANDO}'
if ((Test-Path $atualizando) -and ((Get-Date) - (Get-Item $atualizando).LastWriteTime).TotalMinutes -lt {MINUTOS_ATUALIZACAO}) {{ exit 0 }}
$parado = Join-Path $dir '{MARCA_PARADO}'
if ((Test-Path $parado) -and (Get-Item $parado).LastWriteTime -gt $boot) {{ exit 0 }}
if ((Get-CimInstance Win32_Service -Filter "Name='$svc'").StartMode -eq 'Disabled') {{ exit 0 }}
try {{ Start-Service -Name $svc; L 'Servico estava parado e foi iniciado pela tarefa de vigia.' }}
catch {{ L "Falha ao iniciar o servico: $($_.Exception.Message)" }}
"""

_XML_TAREFA = """<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo><Description>Religa o servico do Trilan Agente Backup quando ele esta parado sem ter sido pedido.</Description></RegistrationInfo>
  <Triggers>
    <TimeTrigger>
      <Repetition><Interval>PT5M</Interval><StopAtDurationEnd>false</StopAtDurationEnd></Repetition>
      <StartBoundary>2026-01-01T00:00:00</StartBoundary>
      <Enabled>true</Enabled>
    </TimeTrigger>
  </Triggers>
  <Principals><Principal id="Author"><UserId>S-1-5-18</UserId><RunLevel>HighestAvailable</RunLevel></Principal></Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <StartWhenAvailable>true</StartWhenAvailable>
    <ExecutionTimeLimit>PT5M</ExecutionTimeLimit>
    <Hidden>true</Hidden>
    <Enabled>true</Enabled>
  </Settings>
  <Actions Context="Author">
    <Exec>
      <Command>powershell.exe</Command>
      <Arguments>-NoProfile -NonInteractive -ExecutionPolicy Bypass -File "__SCRIPT__"</Arguments>
    </Exec>
  </Actions>
</Task>
"""


def pasta_marcas() -> Path:
    return Path(os.environ.get("ProgramData", "C:\\ProgramData")) / "Trilan NVR Backup Agent"


def marcar_parado() -> None:
    """Chamado quando o Windows entrega um pedido de parada (não vale para desligamento). Nunca levanta erro."""
    try:
        pasta_marcas().mkdir(parents=True, exist_ok=True)
        (pasta_marcas() / MARCA_PARADO).write_text("", encoding="ascii")
    except OSError as e:
        logging.warning(f"Nao foi possivel marcar a parada do servico: {e}")


def limpar_marcas() -> None:
    """O serviço está de pé: nenhuma marca antiga pode impedir a tarefa de religá-lo depois."""
    for nome in (MARCA_PARADO, MARCA_ATUALIZANDO):
        try:
            (pasta_marcas() / nome).unlink(missing_ok=True)
        except OSError:
            pass


def xml_da_tarefa(caminho_script: Path) -> str:
    caminho = str(caminho_script).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    return _XML_TAREFA.replace("__SCRIPT__", caminho)


def instalar_tarefa(diretorio: Path) -> bool:
    """Grava o script e o XML na pasta de instalação e (re)cria a tarefa. Idempotente: roda a cada início do
    serviço, para as máquinas atualizadas por OTA ganharem a tarefa sem reinstalar. Nunca levanta erro."""
    try:
        script = Path(diretorio) / "vigia.ps1"
        xml = Path(diretorio) / "vigia_tarefa.xml"
        script.write_text(SCRIPT_VIGIA, encoding="utf-8-sig")
        xml.write_text(xml_da_tarefa(script), encoding="utf-16")
        res = subprocess.run(
            ["schtasks.exe", "/Create", "/TN", NOME_TAREFA, "/XML", str(xml), "/F"],
            capture_output=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), timeout=30,
        )
        if res.returncode != 0:
            erro = (res.stderr or b"").decode("cp850", errors="replace").strip()
            logging.warning(f"Tarefa de vigia do servico nao criada (codigo {res.returncode}): {erro}")
            return False
        return True
    except Exception as e:
        logging.warning(f"Tarefa de vigia do servico nao criada: {e}")
        return False
