"""Leitura de câmeras e gravações pedida pelo painel (src/application/leitura_cameras.py)."""
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.application import estado, leitura_cameras as lc  # noqa: E402

TASK = {"task_id": "t1", "tipo": "NVR", "name": "NVR 1", "ip": "10.0.0.2", "username": "a", "password": "segredo"}
CAMERAS = {1: {"nome": "Portaria", "ip": "10.0.0.9", "online": True}}


class Leitura(unittest.TestCase):
    def setUp(self):
        self.envios = []
        estado.backup_em_andamento = False

    def _rodar(self, task=TASK):
        return lc.executar_leitura_cameras(task, {}, self.envios.append)

    def test_nvr_manda_a_lista_e_depois_a_gravacao(self):
        final = [{"canal": 1, "nome": "Portaria", "mapa": "█" * 15, "status_gravacao": "COM_GRAVACAO"}]
        with mock.patch("src.nvr.factory.buscar_cameras", return_value=(CAMERAS, "NVR", None)), \
                mock.patch("src.nvr.factory.verificar_gravacao_nvr", return_value=(final, "NVR")):
            self.assertTrue(self._rodar()["ok"])
        lista, fim = self.envios
        self.assertEqual((lista["etapa"], lista["concluido"]), ("lista", False))
        self.assertEqual(lista["cameras"][0]["status_gravacao"], "NAO_VERIFICADO")
        self.assertEqual((fim["etapa"], fim["concluido"], fim["ok"], fim["cameras"]), ("final", True, True, final))

    def test_somente_status_nao_verifica_gravacao(self):
        with mock.patch("src.nvr.factory.buscar_cameras", return_value=(CAMERAS, "NVR", None)), \
                mock.patch("src.nvr.factory.verificar_gravacao_nvr") as verificar:
            self.assertTrue(self._rodar({**TASK, "somente_status": True})["ok"])
        verificar.assert_not_called()
        (envio,) = self.envios
        self.assertEqual((envio["etapa"], envio["concluido"], envio["cameras"][0]["online"]), ("status", True, True))

    def test_somente_status_digifort_faz_ping_nas_cameras_com_ip(self):
        task = {**TASK, "tipo": "DIGIFORT", "somente_status": True,
                "cameras_config": [{"canal": 1, "nome": "A", "ip": "10.0.0.5"}, {"canal": 2, "nome": "B", "ip": ""}]}
        with mock.patch("src.application.webhook_digifort.ping_camera", return_value=False):
            self.assertTrue(self._rodar(task)["ok"])
        self.assertEqual([(c["nome"], c["online"]) for c in self.envios[0]["cameras"]], [("A", False)])

    def test_digifort_com_backup_em_andamento_responde_na_hora(self):
        estado.backup_em_andamento = True
        try:
            with mock.patch("src.backup.file_manager.manager.FileManager._status_cameras_digifort") as ler:
                r = self._rodar({**TASK, "tipo": "DIGIFORT"})
            ler.assert_not_called()
        finally:
            estado.backup_em_andamento = False
        self.assertEqual((r["ok"], r["mensagem"]), (True, lc.MSG_DIGIFORT_EM_BACKUP))
        self.assertIsNone(self.envios[-1]["cameras"])   # nada a gravar: o servidor mantém as câmeras como estão

    def test_digifort_nao_enfileira_um_segundo_pedido(self):
        # Caso real (10/12/2026): 6 cliques em "Ler câmeras" viraram 6 leituras de 15 min seguidas
        with lc._TRAVA_GRAVACAO, \
                mock.patch("src.backup.file_manager.manager.FileManager._status_cameras_digifort") as ler:
            r = self._rodar({**TASK, "tipo": "DIGIFORT"})
        ler.assert_not_called()
        self.assertEqual((r["ok"], r["mensagem"]), (True, lc.MSG_DIGIFORT_EM_ANDAMENTO))
        self.assertFalse(lc._TRAVA_GRAVACAO.locked())

    def test_digifort_libera_a_trava_depois_de_ler(self):
        cams = [{"nome": "A", "status_gravacao": "COM_GRAVACAO"}]
        with mock.patch("src.backup.file_manager.manager.FileManager._status_cameras_digifort", return_value=cams):
            r = self._rodar({**TASK, "tipo": "DIGIFORT"})
        self.assertTrue(r["ok"])
        self.assertFalse(lc._TRAVA_GRAVACAO.locked())

    def test_nvr_inacessivel(self):
        with mock.patch("src.nvr.factory.buscar_cameras", return_value=({}, "DESCONHECIDO", None)):
            self.assertFalse(self._rodar()["ok"])
        self.assertEqual(len(self.envios), 1)
        self.assertTrue(self.envios[0]["concluido"] and self.envios[0]["cameras"] is None)

    def test_com_backup_em_andamento_so_a_lista(self):
        estado.backup_em_andamento = True
        try:
            with mock.patch("src.nvr.factory.buscar_cameras", return_value=(CAMERAS, "NVR", None)), \
                    mock.patch("src.nvr.factory.verificar_gravacao_nvr") as verificar:
                self.assertTrue(self._rodar()["ok"])
            verificar.assert_not_called()
        finally:
            estado.backup_em_andamento = False

    def test_erro_nao_vaza_a_senha(self):
        with mock.patch("src.nvr.factory.buscar_cameras", side_effect=RuntimeError("falha em segredo")):
            r = self._rodar()
        self.assertFalse(r["ok"])
        self.assertNotIn("segredo", r["mensagem"])


if __name__ == "__main__":
    unittest.main()
