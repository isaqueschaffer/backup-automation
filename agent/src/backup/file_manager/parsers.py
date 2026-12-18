import logging
import re
from pathlib import Path
from typing import Dict, List, Optional

from src.backup.file_manager.models import BackupFile, BackupGroup
from src.backup.file_manager.utils import parse_backup_date

EXTENSOES_COMPACTADAS = {".zip", ".tar", ".gz", ".7z"}


class BaseParser:
    def find_backups(self, pasta_origem) -> List[BackupGroup]:
        raise NotImplementedError


def _mais_recente_primeiro(grupos: List[BackupGroup]) -> List[BackupGroup]:
    grupos.sort(key=lambda x: x.date, reverse=True)
    return grupos


class UNM2000Parser(BaseParser):
    """Backups do UNM2000 (arquivo compactado com AAAAMMDD_HHMMSS no nome) e do Digifort (pasta AAAAMMDD), na pasta
    de origem local, SMB (SmbTarget) ou SFTP (PastaSftp, agente do Mikrotik)."""

    @staticmethod
    def _grupo(nome: str, eh_pasta: bool, path: Path, **campos) -> Optional[BackupGroup]:
        """Grupo de um item da pasta de origem; None se o nome não tiver o formato esperado."""
        if eh_pasta:
            match, tipo = re.match(r'^(\d{8})$', nome), "DIGIFORT_DIR"
        elif Path(nome).suffix.lower() in EXTENSOES_COMPACTADAS:
            match, tipo = re.search(r'(\d{8}_\d{6})', nome), "ZIP"
        else:
            return None
        if not match:
            return None
        data_obj = parse_backup_date(match.group(1))
        if not data_obj:
            return None
        return BackupGroup(date=data_obj, files=[BackupFile(path=path, file_type=tipo, **campos)],
                           group_id=match.group(1))

    def find_backups(self, pasta_origem) -> List[BackupGroup]:
        """Grupos encontrados, do mais recente para o mais antigo."""
        from src.backup.sftp_origem import PastaSftp
        if isinstance(pasta_origem, PastaSftp):
            return self._find_backups_sftp(pasta_origem)
        try:
            from src.backup.smb_storage import SmbTarget
            if isinstance(pasta_origem, SmbTarget):
                return self._find_backups_smb(pasta_origem)
        except ImportError:
            pass

        grupos = []
        try:
            if not isinstance(pasta_origem, Path):
                pasta_origem = Path(pasta_origem)

            if not pasta_origem.is_dir():
                logging.error(f"  [UNM2000] Pasta de origem não existe ou não é diretório: {pasta_origem}")
                return grupos

            for arquivo in pasta_origem.iterdir():
                eh_pasta = arquivo.is_dir()
                if not eh_pasta and not arquivo.is_file():
                    continue
                grupo = self._grupo(arquivo.name, eh_pasta, arquivo)
                if grupo:
                    grupos.append(grupo)
        except Exception as e:
            logging.error(f"  [UNM2000] Erro ao acessar a pasta de origem '{pasta_origem}': {e}")
            return grupos
        return _mais_recente_primeiro(grupos)

    def _find_backups_sftp(self, pasta) -> List[BackupGroup]:
        """Varredura via SFTP (agente do Mikrotik): mesmas regras do SMB. Só lê; o tamanho da pasta é calculado só
        para a escolhida."""
        grupos = []
        try:
            for entry in pasta.listar():
                grupo = self._grupo(entry.name, entry.is_dir, Path(entry.name), remote_path=entry.path,
                                    is_sftp=True, sftp=pasta, _size=None if entry.is_dir else entry.size)
                if grupo:
                    grupos.append(grupo)
        except Exception as e:
            logging.error(f"  [UNM2000/SFTP] Erro ao acessar a pasta de origem remota '{pasta.raiz}': {e}")
            return grupos
        return _mais_recente_primeiro(grupos)

    def _find_backups_smb(self, target) -> List[BackupGroup]:
        """Varredura via conexão SMB."""
        from src.backup.smb_storage import SmbStorage
        grupos = []
        try:
            for entry in SmbStorage().scandir(target):
                grupo = self._grupo(entry.name, entry.is_dir, Path(entry.name), remote_path=entry.unc_path,
                                    is_smb=True, _size=entry.size)
                if grupo:
                    grupos.append(grupo)
        except Exception as e:
            logging.error(f"  [UNM2000/SMB] Erro ao acessar a pasta de origem remota '{target.unc_path}': {e}")
            return grupos
        return _mais_recente_primeiro(grupos)


# Pasta de backup do HikCentral Professional (VSM): VSM_V2.6.0.0_BACKUP_20261127123703_42904
# (versão, data e hora AAAAMMDDHHMMSS, sufixo final). O sufixo final nem sempre é numérico: um backup manual
# disparado pelo próprio HikCentral veio com sufixo hexadecimal (ex.: 20261130105241_0EADE, 30/11/2026); por isso
# aceita qualquer sufixo alfanumérico, não só dígitos. Cada backup é uma pasta com vários arquivos; um arquivo
# compactado com o mesmo nome também vale.
PADRAO_HIKCENTRAL = re.compile(r'^VSM_V[\w.\-]*?_BACKUP_(\d{14})(?:_\w+)?(?:\.(?:zip|tar|gz|7z))?$', re.IGNORECASE)


class HikCentralParser(BaseParser):
    """Backups do HikCentral na pasta de origem (local, SMB ou SFTP). Pasta -> `DIGIFORT_DIR` (cópia recursiva, já
    tratada pelo copiador, pelo SMB e pelo túnel); arquivo compactado -> `ZIP`."""

    @staticmethod
    def _grupo(nome: str, eh_pasta: bool, **campos):
        match = PADRAO_HIKCENTRAL.match(nome)
        if not match:
            return None
        if not eh_pasta and Path(nome).suffix.lower() not in EXTENSOES_COMPACTADAS:
            return None
        data_obj = parse_backup_date(match.group(1))
        if not data_obj:
            return None
        bf = BackupFile(path=Path(nome), file_type="DIGIFORT_DIR" if eh_pasta else "ZIP", **campos)
        return BackupGroup(date=data_obj, files=[bf], group_id=nome)

    def find_backups(self, pasta_origem) -> List[BackupGroup]:
        from src.backup.sftp_origem import PastaSftp
        grupos = []
        try:
            if isinstance(pasta_origem, PastaSftp):
                for e in pasta_origem.listar():
                    g = self._grupo(e.name, e.is_dir, remote_path=e.path, is_sftp=True, sftp=pasta_origem,
                                    _size=None if e.is_dir else e.size)
                    if g:
                        grupos.append(g)
            else:
                from src.backup.smb_storage import SmbStorage, SmbTarget
                if isinstance(pasta_origem, SmbTarget):
                    for e in SmbStorage().scandir(pasta_origem):
                        g = self._grupo(e.name, e.is_dir, remote_path=e.unc_path, is_smb=True, _size=e.size)
                        if g:
                            grupos.append(g)
                else:
                    pasta = Path(pasta_origem)
                    if not pasta.is_dir():
                        logging.error(f"  [HIKCENTRAL] Pasta de origem não existe ou não é diretório: {pasta}")
                        return grupos
                    for item in pasta.iterdir():
                        g = self._grupo(item.name, item.is_dir()) if (item.is_dir() or item.is_file()) else None
                        if g:
                            g.files[0].path = item
                            grupos.append(g)
        except Exception as e:
            logging.error(f"  [HIKCENTRAL] Erro ao acessar a pasta de origem '{pasta_origem}': {e}")
            return grupos
        return _mais_recente_primeiro(grupos)


class HuaweiParser(BaseParser):
    def find_backups(self, pasta_origem: Path) -> List[BackupGroup]:
        """
        Encontra backups da OLT Huawei. 
        Precisa encontrar os pares: CONFIGURATION e DB com mesmo IP e Data.
        """
        grupos_dict: Dict[str, BackupGroup] = {}
        
        try:
            if not pasta_origem.is_dir():
                logging.error(f"  [HUAWEI] Pasta de origem não existe ou não é diretório: {pasta_origem}")
                return []

            # Exemplo: CONFIGURATION_10.11.104.2-2026-09-17-033011-1206916249.txt
            # Exemplo: DB_10.11.104.2-2026-09-17-030011-1206736256.dat
            padrao = r'^(CONFIGURATION|DB)_(\d{1,3}(?:\.\d{1,3}){3})-(\d{4}-\d{2}-\d{2})-(\d{6})-\d+\.(txt|dat)$'

            for arquivo in pasta_origem.iterdir():
                if not arquivo.is_file():
                    continue
                    
                match = re.match(padrao, arquivo.name, re.IGNORECASE)
                if not match:
                    continue
                
                tipo = match.group(1).upper()
                ip = match.group(2)
                data_str = f"{match.group(3)}-{match.group(4)}" # YYYY-MM-DD-HHMMSS
                
                data_obj = parse_backup_date(data_str)
                if not data_obj:
                    continue
                    
                # A chave de agrupamento será IP e Data (ignorando a hora para o agrupamento pois CONFIG e DB podem ter horas ligeiramente diferentes)
                data_pura_str = match.group(3)
                chave = f"{ip}_{data_pura_str}"
                
                if chave not in grupos_dict:
                    grupos_dict[chave] = BackupGroup(date=data_obj, files=[], ip=ip, group_id=chave)
                    
                # Se já existir, a data no BackupGroup pode ser de qualquer um dos arquivos, isso será validado depois se for mto discrepante.
                # Aqui, apenas adicionamos o arquivo ao grupo.
                bf = BackupFile(path=arquivo, file_type=tipo)
                grupos_dict[chave].files.append(bf)
        except Exception as e:
            logging.error(f"  [HUAWEI] Erro ao acessar a pasta de origem '{pasta_origem}': {e}")
            return []

        # Do mais recente para o mais antigo (pela data de um dos arquivos do grupo)
        return _mais_recente_primeiro(list(grupos_dict.values()))
