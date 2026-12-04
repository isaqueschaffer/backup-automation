"""Revisão de src/backup, src/olt, src/mikrotik e src/pabx: bugs corrigidos e regressões da limpeza."""
import io
import shutil
import sys
import tempfile
import tokenize
import unittest
from pathlib import Path
from unittest import mock

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from src.backup.file_manager.copier import SafeCopier
from src.backup.file_manager.models import BackupStatus
from src.backup.file_manager.parsers import UNM2000Parser

PASTAS_REVISADAS = ("src/backup", "src/olt", "src/mikrotik", "src/pabx", "ferramentas")


def _fstrings_incompativeis_com_311(fonte: str) -> list:
    """Linhas com f-string que o Python 3.11 recusa: barra invertida dentro de `{...}` ou aspa igual à da f-string
    de fora (o agente do Mikrotik com imagem antiga roda Python 3.11; só o 3.12+ aceita essas formas)."""
    problemas, pilha = [], []      # pilha: [profundidade de chaves, delimitador da f-string]
    for tok in tokenize.generate_tokens(io.StringIO(fonte).readline):
        dentro = bool(pilha) and pilha[-1][0] > 0
        if tok.type == tokenize.FSTRING_START:
            delim = tok.string.lstrip("rRbBfFuU")
            if dentro and delim.startswith(pilha[-1][1]):
                problemas.append(tok.start[0])
            pilha.append([0, delim])
        elif tok.type == tokenize.FSTRING_END:
            pilha.pop()
        elif pilha and tok.type == tokenize.OP and tok.string == "{":
            pilha[-1][0] += 1
        elif pilha and tok.type == tokenize.OP and tok.string == "}":
            pilha[-1][0] -= 1
        elif dentro and tok.type == tokenize.STRING:
            if "\\" in tok.string or tok.string.lstrip("rRbBuU").startswith(pilha[-1][1]):
                problemas.append(tok.start[0])
    return problemas


@unittest.skipIf(sys.version_info < (3, 12), "no 3.11 a própria importação já reprova essas f-strings")
class TestCompatibilidadePython311(unittest.TestCase):
    def test_detector_reconhece_as_formas_recusadas(self):
        self.assertEqual(_fstrings_incompativeis_com_311('x = f"{a.rstrip(\'\\\\\')}"\n'), [1])
        self.assertEqual(_fstrings_incompativeis_com_311('x = f"{a["k"]}"\n'), [1])
        self.assertEqual(_fstrings_incompativeis_com_311('x = f"{a[\'k\']}\\\\{b}"\n'), [])
        self.assertEqual(_fstrings_incompativeis_com_311('x = f"""{a.strftime("%Y")}"""\n'), [])

    def test_fstrings_da_particao_rodam_no_python_311(self):
        # smb_storage.py tinha f"{remote_unc.rstrip('\\')}\\{item.name}" (SyntaxError no 3.11)
        for pasta in PASTAS_REVISADAS:
            for arq in sorted((BASE_DIR / pasta).rglob("*.py")):
                with self.subTest(arquivo=str(arq.relative_to(BASE_DIR))):
                    self.assertEqual(_fstrings_incompativeis_com_311(arq.read_text(encoding="utf-8")), [])


class TestSmbCopiaRecursiva(unittest.TestCase):
    def test_monta_o_caminho_unc_das_subpastas(self):
        from src.backup import smb_storage

        def item(nome, pasta):
            m = mock.MagicMock()
            m.name = nome
            m.is_dir.return_value = pasta
            return m

        arvore = {
            "\\\\srv\\D$\\Dig\\20261117": [item("sub", True), item("a.dat", False)],
            "\\\\srv\\D$\\Dig\\20261117\\sub": [item("b.dat", False)],
        }
        destino = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, destino, True)
        with mock.patch.object(smb_storage, "smbclient") as smb:
            smb.scandir.side_effect = lambda caminho: arvore[caminho]
            smb.open_file.side_effect = lambda caminho, mode="rb": io.BytesIO(caminho.encode())
            smb_storage.SmbStorage()._copy_dir_recursive("\\\\srv\\D$\\Dig\\20261117", destino)
        self.assertEqual((destino / "a.dat").read_bytes(), b"\\\\srv\\D$\\Dig\\20261117\\a.dat")
        self.assertEqual((destino / "sub" / "b.dat").read_bytes(), b"\\\\srv\\D$\\Dig\\20261117\\sub\\b.dat")


class TestSafeCopierPasta(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.origem = self.tmp / "20261117"
        (self.origem / "sub").mkdir(parents=True)
        (self.origem / "sub" / "a.dat").write_bytes(b"x" * 10)
        self.destino = self.tmp / "dest" / "20261117"
        self.destino.parent.mkdir()

    def test_falha_no_meio_da_copia_da_pasta_vira_erro_e_limpa_o_temporario(self):
        # Antes: o `except` fazia unlink() na pasta temporária e levantava IsADirectoryError/PermissionError
        def copia_parcial(origem, destino, dirs_exist_ok=False):
            Path(destino, "parcial").mkdir(parents=True)
            raise OSError("rede caiu")

        with mock.patch("src.backup.file_manager.copier.shutil.copytree", side_effect=copia_parcial):
            ok, status = SafeCopier().copy_file(self.origem, self.destino)
        self.assertEqual((ok, status), (False, BackupStatus.ERRO))
        self.assertFalse(self.destino.with_suffix(".tmp").exists())

    def test_pasta_de_destino_que_sobrou_e_substituida(self):
        # Antes: unlink() na pasta de destino existente levantava erro e a cópia virava ERRO
        (self.destino / "velho").mkdir(parents=True)
        ok, status = SafeCopier().copy_file(self.origem, self.destino)
        self.assertEqual((ok, status), (True, BackupStatus.OK))
        self.assertEqual((self.destino / "sub" / "a.dat").read_bytes(), b"x" * 10)
        self.assertFalse((self.destino / "velho").exists())

    def test_copia_de_arquivo_continua_igual(self):
        origem = self.origem / "sub" / "a.dat"
        destino = self.tmp / "dest" / "a.dat"
        self.assertEqual(SafeCopier().copy_file(origem, destino), (True, BackupStatus.OK))
        self.assertEqual(destino.read_bytes(), b"x" * 10)


class TestParserUnm2000(unittest.TestCase):
    """A varredura local, SMB e SFTP passou a usar uma regra só (`UNM2000Parser._grupo`)."""

    def test_pasta_local(self):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        (tmp / "backup_20261116_030000.zip").write_bytes(b"a")
        (tmp / "backup_20261117_030000.tar").write_bytes(b"bb")
        (tmp / "backup_20261118_030000.txt").write_bytes(b"ignorado: extensao")
        (tmp / "sem_data.zip").write_bytes(b"ignorado: sem data")
        (tmp / "20261115").mkdir()
        (tmp / "pasta_qualquer").mkdir()
        grupos = UNM2000Parser().find_backups(tmp)
        self.assertEqual([g.group_id for g in grupos], ["20261117_030000", "20261116_030000", "20261115"])
        self.assertEqual([g.files[0].file_type for g in grupos], ["ZIP", "ZIP", "DIGIFORT_DIR"])
        self.assertEqual(grupos[0].files[0].path, tmp / "backup_20261117_030000.tar")

    def test_sftp_e_smb(self):
        from src.backup.sftp_origem import EntradaSftp, PastaSftp
        from src.backup.smb_storage import SmbEntry, SmbTarget

        pasta = mock.MagicMock(spec=PastaSftp)
        pasta.listar.return_value = [
            EntradaSftp("x_20261117_030000.zip", False, 50, 0.0, "/D:/b/x_20261117_030000.zip"),
            EntradaSftp("20261116", True, 0, 0.0, "/D:/b/20261116"),
            EntradaSftp("leia.txt", False, 1, 0.0, "/D:/b/leia.txt"),
        ]
        grupos = UNM2000Parser().find_backups(pasta)
        self.assertEqual([(g.group_id, g.files[0].file_type, g.files[0]._size, g.files[0].is_sftp) for g in grupos],
                         [("20261117_030000", "ZIP", 50, True), ("20261116", "DIGIFORT_DIR", None, True)])

        alvo = SmbTarget("srv", "D$", "b", "\\\\srv\\D$\\b")
        entradas = [SmbEntry("x_20261117_030000.7z", "\\\\srv\\D$\\b\\x_20261117_030000.7z", False, 70),
                    SmbEntry("20261116", "\\\\srv\\D$\\b\\20261116", True, 0)]
        with mock.patch("src.backup.smb_storage.SmbStorage.scandir", return_value=entradas):
            grupos = UNM2000Parser().find_backups(alvo)
        self.assertEqual([(g.group_id, g.files[0].remote_path, g.files[0]._size, g.files[0].is_smb) for g in grupos],
                         [("20261117_030000", "\\\\srv\\D$\\b\\x_20261117_030000.7z", 70, True),
                          ("20261116", "\\\\srv\\D$\\b\\20261116", 0, True)])


class TestIssabel(unittest.TestCase):
    def test_sem_ip_devolve_erro_em_vez_de_levantar(self):
        # Antes: AttributeError em `ip.startswith` (None) fora do try
        from src.pabx import issabel
        with mock.patch.object(issabel.requests, "Session") as sessao:
            res = issabel.realizar_backup_issabel({"name": "PABX", "username": "admin"}, Path("."))
        self.assertEqual(res, {"nome": "PABX", "status": "ERRO", "cameras": None, "motivo": "IP do PABX não informado"})
        sessao.assert_not_called()

    def test_url_de_download_igual_nas_duas_rotas(self):
        from src.pabx import issabel
        self.assertEqual(issabel._url_base("10.0.0.5"), "https://10.0.0.5")
        self.assertEqual(issabel._url_base("http://10.0.0.5"), "http://10.0.0.5")
        self.assertEqual(issabel._url_download("https://h", "issabelbackup-1.tar"),
                         "https://h/index.php?menu=backup_restore&action=download_file"
                         "&file_name=issabelbackup-1.tar&rawmode=yes")


class TestVsolSessao(unittest.TestCase):
    def test_sessao_http_e_fechada_mesmo_com_login_recusado(self):
        from src.olt import vsol
        with mock.patch.object(vsol.requests, "Session") as Sessao, \
                mock.patch.object(vsol, "_fazer_login", return_value=False):
            res = vsol.realizar_backup_vsol({"name": "OLT", "ip": "10.0.0.9", "username": "u", "password": "p"},
                                            Path("."), em_memoria=True)
        self.assertEqual(res["status"], "ERRO")
        Sessao.return_value.close.assert_called_once()


if __name__ == "__main__":
    unittest.main()
