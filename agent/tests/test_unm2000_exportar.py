"""UNM2000: cópia antiga na pasta pede uma exportação pela API e confere de novo (agente 1.2.11)."""
import sys
import unittest
from pathlib import Path
from unittest import mock

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from src.olt import unm2000
from src.olt import unm2000_api as api

ANTIGO = {"nome": "UNM2000", "status": "BACKUP_ANTIGO", "cameras": None}
OK = {"nome": "UNM2000", "status": "SUCESSO", "cameras": None}


def _eq(**cfg):
    base = {"fabricante_olt": "UNM2000", "pasta_origem": r"D:\unm2000\emsback"}
    base.update(cfg)
    return {"tipo": "OLT", "name": "UNM2000", "ip": "127.0.0.1", "username": "unm2000", "password": "unm2000",
            "config_extra": base}


class TestCredenciais(unittest.TestCase):
    def test_usa_api_usuario_e_senha_do_config(self):
        self.assertEqual(api.credenciais_api(_eq(api_usuario="Admin", api_senha="x")), ("Admin", "x"))

    def test_sem_api_e_sem_opcao_antiga_nao_tem_credencial(self):
        self.assertIsNone(api.credenciais_api(_eq()))

    def test_opcao_antiga_usa_usuario_do_equipamento(self):
        self.assertEqual(api.credenciais_api(_eq(exportar_no_manual=True)), ("unm2000", "unm2000"))

    def test_sem_credencial_nao_chama_a_api(self):
        with mock.patch.object(api, "_login", side_effect=AssertionError("nao devia logar")):
            self.assertIsNone(api.exportar_configuracao_unm2000(_eq()))


class TestCopiaAntiga(unittest.TestCase):
    def _rodar(self, eq, resultados, gerou, trigger="scheduled", somente_preparar=False):
        fm = mock.Mock()
        fm.process_equipment.side_effect = list(resultados)
        with mock.patch.object(unm2000, "FileManager", return_value=fm), \
                mock.patch.object(unm2000, "exportar_configuracao_unm2000", return_value=gerou) as exp:
            r = unm2000.realizar_backup_olt(eq, Path("."), {}, trigger, somente_preparar=somente_preparar)
        return r, exp, fm

    def test_antigo_pede_exportacao_e_copia_a_nova(self):
        r, exp, fm = self._rodar(_eq(api_usuario="Admin", api_senha="x"), [ANTIGO, OK], True)
        self.assertEqual(r["status"], "SUCESSO")
        exp.assert_called_once()
        self.assertEqual(fm.process_equipment.call_count, 2)

    def test_backup_em_dia_nao_pede_exportacao(self):
        r, exp, _ = self._rodar(_eq(api_usuario="Admin", api_senha="x"), [OK], True)
        self.assertEqual(r["status"], "SUCESSO")
        exp.assert_not_called()

    def test_falha_na_exportacao_fica_antigo_com_motivo(self):
        r, _, fm = self._rodar(_eq(api_usuario="Admin", api_senha="x"), [ANTIGO], False)
        self.assertEqual(r["status"], "BACKUP_ANTIGO")
        self.assertIn("reiniciar os serviços", r["motivo"])
        self.assertEqual(fm.process_equipment.call_count, 1)

    def test_sem_credencial_fica_antigo_como_antes(self):
        r, _, _ = self._rodar(_eq(), [ANTIGO], None)
        self.assertEqual(r, ANTIGO)

    def test_agente_do_mikrotik_nao_pede(self):
        r, exp, _ = self._rodar(_eq(api_usuario="Admin", api_senha="x"), [ANTIGO], True, somente_preparar=True)
        exp.assert_not_called()
        self.assertEqual(r["status"], "BACKUP_ANTIGO")

    def test_manual_sem_opcao_antiga_nao_exporta_antes(self):
        r, exp, _ = self._rodar(_eq(api_usuario="Admin", api_senha="x"), [OK], True, trigger="manual")
        exp.assert_not_called()


if __name__ == "__main__":
    unittest.main()
