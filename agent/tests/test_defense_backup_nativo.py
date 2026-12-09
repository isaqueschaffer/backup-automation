import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from src.vms import defense
from src.vms.defense import _disparar_backup_nativo, realizar_backup_defense


class TestBackupNativoDefense(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        raiz = Path(self._tmp.name) / "Defense Server"
        self.origem = raiz / "bak" / "db_backup"
        self.origem.mkdir(parents=True)
        (raiz / "bin").mkdir()
        self.script = raiz / "bin" / "db_backup_basic_data_job.bat"
        self.script.write_text("@echo off\n")
        self.destino = Path(self._tmp.name) / "destino"
        self.destino.mkdir()
        self.eq = {
            "name": "Defense", "ip": "127.0.0.1",
            "config_extra": {"pasta_origem": str(self.origem), "disparar_backup": True},
        }

    def _roda(self, rc=0, gera=None):
        def falso(args, **kw):
            if gera:
                (self.origem / gera).write_bytes(b"dados")
            return MagicMock(returncode=rc, stdout="", stderr="falhou feio")
        return falso

    def _backup(self, falso):
        with patch.object(defense, "_montar_status_cameras_defense", return_value=[]), \
                patch.object(defense.subprocess, "run", side_effect=falso) as run:
            return realizar_backup_defense(self.eq, self.destino), run

    def test_roda_script_com_banco_e_copia_arquivo_novo(self):
        r, run = self._backup(self._roda(gera="127.0.0.1_oseadb_dml_1.zip.enc"))
        self.assertEqual(r["status"], "OK")
        self.assertTrue((self.destino / "127.0.0.1_oseadb_dml_1.zip.enc").exists())
        self.assertEqual(run.call_args.args[0], [str(self.script), "oseadb"])

    def test_script_com_erro_nao_copia_arquivo_velho(self):
        velho = self.origem / "velho.zip.enc"
        velho.write_bytes(b"x")
        os.utime(velho, (time.time() - 86400, time.time() - 86400))
        r, _ = self._backup(self._roda(rc=1))
        self.assertEqual(r["status"], "ERRO")
        self.assertFalse((self.destino / "velho.zip.enc").exists())

    def test_script_ok_mas_sem_arquivo_novo_nao_usa_o_velho(self):
        velho = self.origem / "velho.zip.enc"
        velho.write_bytes(b"x")
        os.utime(velho, (time.time() - 86400, time.time() - 86400))
        r, _ = self._backup(self._roda(rc=0))
        self.assertEqual(r["status"], "SEM_ARQUIVOS")
        self.assertFalse((self.destino / "velho.zip.enc").exists())

    def test_sem_disparar_backup_mantem_o_comportamento_antigo(self):
        self.eq["config_extra"]["disparar_backup"] = False
        (self.origem / "antigo.zip.enc").write_bytes(b"x")
        r, run = self._backup(self._roda())
        self.assertEqual(r["status"], "OK")
        run.assert_not_called()

    def test_texto_false_nao_liga(self):
        self.eq["config_extra"]["disparar_backup"] = "false"
        (self.origem / "antigo.zip.enc").write_bytes(b"x")
        _, run = self._backup(self._roda())
        run.assert_not_called()

    def test_banco_invalido_e_recusado(self):
        ok, msg, _ = _disparar_backup_nativo({"banco_backup": "x & calc"}, self.origem)
        self.assertFalse(ok)
        self.assertIn("inválido", msg)

    def test_pasta_de_rede_e_recusada(self):
        with patch("subprocess.run") as run:
            ok, msg, _ = _disparar_backup_nativo({}, Path(r"\\servidor\share\bak\db_backup"))
        self.assertFalse(ok)
        self.assertIn("pasta de rede", msg)
        run.assert_not_called()

    def test_script_inexistente(self):
        self.script.unlink()
        ok, msg, _ = _disparar_backup_nativo({}, self.origem)
        self.assertFalse(ok)
        self.assertIn("não encontrado", msg)

    def test_timeout_vira_erro(self):
        def estoura(*a, **kw):
            raise subprocess.TimeoutExpired(cmd="x", timeout=1)
        r, _ = self._backup(estoura)
        self.assertEqual(r["status"], "ERRO")


if __name__ == "__main__":
    unittest.main()
