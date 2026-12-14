"""Atualização do agente Windows (1.1.95, 11/12/2026): plataforma windows7, cópia da API quando o GitHub falha e volta
à versão anterior quando o serviço novo não sobe.

Casos reais de 10/12/2026: o CFTV 1 (Windows 7) recebeu o executável comum, que não abre lá, e ficou offline; o
CFTV 3 não alcança o GitHub."""
import hashlib
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.application import updater  # noqa: E402

NOVO = b"executavel novo"
SHA_NOVO = hashlib.sha256(NOVO).hexdigest()


class TestPlataforma(unittest.TestCase):
    def test_windows7_e_server_2008_r2(self):
        with mock.patch.object(updater.sys, "platform", "win32"), \
                mock.patch.object(updater.sys, "getwindowsversion", create=True, return_value=(6, 1, 7601)):
            self.assertEqual(updater.plataforma(), "windows7")

    def test_windows_8_em_diante(self):
        for versao in ((6, 2, 9200), (6, 3, 9600), (10, 0, 26200)):
            with mock.patch.object(updater.sys, "platform", "win32"), \
                    mock.patch.object(updater.sys, "getwindowsversion", create=True, return_value=versao):
                self.assertEqual(updater.plataforma(), "windows")


def _baixa(conteudo_por_url):
    """_download_file falso: grava o conteúdo da URL, ou falha (None) como rede bloqueada."""
    def baixar(url, destino):
        dados = conteudo_por_url.get(url)
        if dados is None:
            return False
        Path(destino).write_bytes(dados)
        return True
    return baixar


class TestDownload(unittest.TestCase):
    def setUp(self):
        self.pasta = tempfile.mkdtemp()
        self.destino = os.path.join(self.pasta, "novo.exe")

    def test_github_bloqueado_usa_a_copia_da_api(self):
        urls = {"https://api/ota/x": NOVO}   # GitHub ausente = falha
        with mock.patch.object(updater, "_download_file", side_effect=_baixa(urls)) as baixar:
            ok = updater._baixar_conferindo(["https://github/x", "https://api/ota/x"], self.destino, SHA_NOVO, "SERVICE")
        self.assertTrue(ok)
        self.assertEqual([c.args[0] for c in baixar.call_args_list], ["https://github/x", "https://api/ota/x"])

    def test_copia_com_hash_errado_e_recusada(self):
        urls = {"https://api/ota/x": b"adulterado"}
        with mock.patch.object(updater, "_download_file", side_effect=_baixa(urls)):
            self.assertFalse(updater._baixar_conferindo([None, "https://api/ota/x"], self.destino, SHA_NOVO, "SERVICE"))

    def test_url_sem_https_e_ignorada(self):
        with mock.patch.object(updater, "_download_file") as baixar:
            self.assertFalse(updater._baixar_conferindo(["http://x", ""], self.destino, SHA_NOVO, "SERVICE"))
        baixar.assert_not_called()


class _Resposta:
    def __init__(self, dados):
        self.dados = dados

    def raise_for_status(self):
        pass

    def json(self):
        return self.dados


class TestAplicar(unittest.TestCase):
    def setUp(self):
        updater._last_update_check = 0.0
        self.pasta_tmp = tempfile.mkdtemp()

    def _aplicar(self, oferta, urls, plat="windows"):
        conf = {"server_url": "https://api", "client_id": "c", "api_key": "k"}
        with mock.patch.object(updater.requests, "get", return_value=_Resposta(oferta)) as checar, \
                mock.patch.object(updater, "_download_file", side_effect=_baixa(urls)), \
                mock.patch.object(updater, "plataforma", return_value=plat), \
                mock.patch.object(updater.tempfile, "mkdtemp", return_value=self.pasta_tmp), \
                mock.patch.object(updater.subprocess, "Popen") as rodar:
            ok = updater.check_and_apply_update(conf)
        return ok, checar, rodar

    def test_informa_a_plataforma_e_monta_o_bat_com_volta(self):
        oferta = {"has_update": True, "version": "1.1.95", "url_service": "https://github/s", "sha256_service": SHA_NOVO,
                  "url_service_espelho": "https://api/ota/s"}
        ok, checar, rodar = self._aplicar(oferta, {"https://api/ota/s": NOVO}, plat="windows7")
        self.assertTrue(ok)
        self.assertEqual(checar.call_args.kwargs["params"]["plataforma"], "windows7")
        rodar.assert_called_once()
        bat = Path(self.pasta_tmp, "apply_update.bat").read_text()
        anterior = os.path.join(self.pasta_tmp, "TrilanAgentService_anterior.exe")
        # Guarda o atual antes de copiar o novo, e a falha ao iniciar volta para ele
        self.assertLess(bat.index(f'copy /y "{sys.executable}" "{anterior}"'), bat.index(":copia\n"))
        self.assertIn("goto volta", bat.split(":inicia_falha")[1].split(":inicia_ok")[0])
        volta = bat.split(":volta\n")[1]
        self.assertIn(f'copy /y "{anterior}" "{sys.executable}"', volta)
        self.assertIn("sc start TrilanAgentNVR", volta)
        # Sucesso não passa pela volta
        self.assertIn("Atualizacao concluida", bat.split(":volta\n")[0])
        self.assertIn("goto fim", bat.split(":volta\n")[0])

    def test_sem_github_nem_copia_nao_atualiza(self):
        oferta = {"has_update": True, "version": "1.1.95", "url_service": "https://github/s", "sha256_service": SHA_NOVO}
        ok, _, rodar = self._aplicar(oferta, {})
        self.assertFalse(ok)
        rodar.assert_not_called()


if __name__ == "__main__":
    unittest.main()
