"""
Trilan Backup — ponto de entrada do backup no Windows.
O serviço (service.py) importa este módulo e chama `run_backup`; rodado direto, faz um backup manual.
"""
import sys

from src.application.backup_job import run_backup
from src.core.config import ConfigError

if __name__ == "__main__":
    try:
        run_backup("manual")
    except ConfigError as e:
        sys.exit(str(e))
