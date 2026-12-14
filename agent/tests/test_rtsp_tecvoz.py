"""Caminho RTSP das câmeras Tecvoz: pelo prefixo do modelo; sem prefixo, tenta todos."""
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import patch

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

sys.modules.setdefault("imageio_ffmpeg", types.SimpleNamespace(get_ffmpeg_exe=lambda: "ffmpeg"))

from src.camera import rtsp_client as rc


def caminhos_tentados(modelo, **extra):
    task = {"ip": "10.1.1.19", "username": "admin", "password": "x", "modelo": modelo, "canal": 1,
            "stream_principal": True, "direct_camera": True, **extra}
    usados = []

    def falha(exe, url, **kw):
        usados.append(url.split(":554", 1)[1])
        return None, "404 Not Found"

    with patch.object(rc, "_capturar_frame_ffmpeg", side_effect=falha), \
            patch.object(rc, "_porta_rtsp_aberta", return_value=True), \
            patch.object(rc, "_foto_hikvision", return_value=(None, "sem resposta HTTP")):
        rc.test_rtsp_camera(task)
    return usados


class TestCaminhosTecvoz(unittest.TestCase):
    def test_sem_prefixo_tenta_todos(self):
        self.assertEqual(caminhos_tentados("Tecvoz"), ["/", "/Streaming/Channels/1", "/cam1/onvif-h264"])

    def test_prefixo_vem_primeiro(self):
        self.assertEqual(caminhos_tentados("HLC-79AD/W")[0], "/")
        self.assertEqual(caminhos_tentados("THK-ICB13")[0], "/Streaming/Channels/1")
        self.assertEqual(caminhos_tentados("Tecvoz THK-IDM13")[0], "/cam1/onvif-h264")

    def test_camera_avulsa_sem_canal(self):
        self.assertEqual(caminhos_tentados("Tecvoz", canal=None, direct_camera=False)[0], "/")

    def test_canal_de_gravador_mantem_o_canal_na_url(self):
        usados = caminhos_tentados("Tecvoz", canal=4, gravador=True)
        self.assertNotIn("/", usados)
        self.assertIn("4", usados[0])


if __name__ == "__main__":
    unittest.main()
