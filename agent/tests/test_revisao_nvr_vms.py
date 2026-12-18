"""Revisão de src/nvr, src/camera e src/vms: bugs corrigidos e comportamento mantido nas partes reorganizadas."""
import subprocess
import sys
import tempfile
import types
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

sys.modules.setdefault("imageio_ffmpeg", types.SimpleNamespace(get_ffmpeg_exe=lambda: "ffmpeg"))

from src.camera import rtsp_client as rc
from src.nvr.hikvision import cameras as hik_cameras
from src.nvr.hikvision import recordings as hik_rec
from src.nvr.intelbras import recordings as ir
from src.vms import defense


class TestDumpDefenseSemArquivoOrfao(unittest.TestCase):
    """O mysqldump que nem chega a rodar (não instalado) ou falha de outro jeito deixava um .sql vazio na pasta do
    backup, que seguia junto com o resto dos arquivos."""

    def _backup(self, erro):
        equipamento = {"name": "Defense X", "ip": "10.0.0.9", "username": "root", "password": "p", "config_extra": {}}
        with tempfile.TemporaryDirectory() as pasta, \
                mock.patch.object(defense, "_montar_status_cameras_defense", return_value=[]), \
                mock.patch.object(defense.subprocess, "run", side_effect=erro):
            res = defense.realizar_backup_defense(equipamento, Path(pasta))
            return res, list(Path(pasta).iterdir())

    def test_mysqldump_ausente_nao_deixa_sql_vazio(self):
        res, arquivos = self._backup(FileNotFoundError("mysqldump"))
        self.assertEqual(res["status"], "ERRO")
        self.assertEqual(arquivos, [])

    def test_erro_inesperado_nao_deixa_sql_vazio(self):
        res, arquivos = self._backup(RuntimeError("falhou"))
        self.assertEqual(res["status"], "ERRO")
        self.assertEqual(arquivos, [])

    def test_codigo_de_erro_continua_apagando(self):
        res, arquivos = self._backup(subprocess.CalledProcessError(2, "mysqldump", stderr="acesso negado"))
        self.assertEqual(res["status"], "ERRO")
        self.assertEqual(arquivos, [])


class TestIndiceDefense(unittest.TestCase):
    def test_chaves_por_nome_canal_dispositivo_e_ip(self):
        destino = {}
        cam = {"nome": "DVR - Portao", "canal_nome_original": "Portao", "dev_name": "DVR",
               "ip": "10.0.0.5", "is_single_channel": True}
        defense._indexar_camera(destino, cam, True)
        self.assertEqual(set(destino), {"DVR - Portao", "dvr - portao", "Portao", "portao", "DVR", "dvr", "10.0.0.5"})

    def test_varios_canais_nao_indexa_dispositivo_nem_ip(self):
        destino = {}
        defense._indexar_camera(destino, {"nome": "A", "dev_name": "DVR", "ip": "10.0.0.5"}, False)
        self.assertEqual(destino, {"A": False, "a": False})


class _Resp:
    def __init__(self, text, status_code=200):
        self.text, self.status_code = text, status_code


def _cgi(next_text="found=1\r\n", create_ok=True, find_ok=True, erro_no_next=False, chamadas=None):
    def get(url, params=None, **_):
        acao = (params or {}).get("action") or url.split("action=")[1].split("&")[0]
        if chamadas is not None:
            chamadas.append(acao)
        if acao == "findNextFile" and erro_no_next:
            raise ir.requests.exceptions.ReadTimeout("tempo")
        return {"factory.create": _Resp("result=77\r\n" if create_ok else "Error\r\n", 200 if create_ok else 500),
                "findFile": _Resp("OK\r\n" if find_ok else "Error\r\n"),
                "findNextFile": _Resp(next_text), "destroy": _Resp("OK\r\n")}[acao]
    return get


class TestBuscaIntelbras(unittest.TestCase):
    dia = datetime(2026, 11, 22)

    def test_no_dia_mantem_falso_em_falha(self):
        with mock.patch.object(ir.requests, "get", _cgi(find_ok=False)):
            self.assertIs(ir.tem_gravacao_no_dia("ip", "u", "p", 1, self.dia), False)
        with mock.patch.object(ir.requests, "get", _cgi(erro_no_next=True)):
            self.assertIs(ir.tem_gravacao_no_dia("ip", "u", "p", 1, self.dia), False)
        with mock.patch.object(ir.requests, "get", _cgi("found=3\r\n")):
            self.assertIs(ir.tem_gravacao_no_dia("ip", "u", "p", 1, self.dia), True)

    def test_entre_distingue_sem_gravacao_de_falha(self):
        fim = datetime(2026, 11, 22, 23, 59, 59)
        with mock.patch.object(ir.requests, "get", _cgi("found=0\r\n")):
            self.assertIs(ir.tem_gravacao_entre("ip", "u", "p", 1, self.dia, fim), False)
        with mock.patch.object(ir.requests, "get", _cgi("sem contagem")):
            self.assertIsNone(ir.tem_gravacao_entre("ip", "u", "p", 1, self.dia, fim))
        with mock.patch.object(ir.requests, "get", _cgi(create_ok=False)):
            self.assertIsNone(ir.tem_gravacao_entre("ip", "u", "p", 1, self.dia, fim))

    def test_busca_sempre_destruida_mesmo_com_erro(self):
        chamadas = []
        with mock.patch.object(ir.requests, "get", _cgi(erro_no_next=True, chamadas=chamadas)):
            self.assertIsNone(ir.tem_gravacao_entre("ip", "u", "p", 1, self.dia, self.dia))
        self.assertEqual(chamadas, ["factory.create", "findFile", "findNextFile", "destroy"])


class TestHikvision(unittest.TestCase):
    XML_BUSCA = (b'<?xml version="1.0"?><CMSearchResult xmlns="http://www.hikvision.com/ver20/XMLSchema">'
                 b'<numOfMatches>1</numOfMatches><matchList><searchMatchItem><timeSpan>'
                 b'<startTime>2026-11-22T01:00:00Z</startTime><endTime>2026-11-22T02:00:00Z</endTime>'
                 b'</timeSpan></searchMatchItem></matchList></CMSearchResult>')

    def test_trechos_com_e_sem_namespace(self):
        for conteudo in (self.XML_BUSCA, self.XML_BUSCA.replace(b' xmlns="http://www.hikvision.com/ver20/XMLSchema"', b"")):
            resp = mock.Mock(status_code=200, content=conteudo)
            with mock.patch.object(hik_rec.requests, "post", return_value=resp):
                self.assertEqual(hik_rec.buscar_trechos("ip", "u", "p", "1", datetime(2026, 11, 22),
                                                        datetime(2026, 11, 22, 6)),
                                 [("2026-11-22T01:00:00Z", "2026-11-22T02:00:00Z")])
                self.assertIs(hik_rec.tem_gravacao_no_dia("ip", "u", "p", "1", datetime(2026, 11, 22, 15)), True)

    def test_cameras_do_nvr_com_status(self):
        ns = b' xmlns="http://www.hikvision.com/ver20/XMLSchema"'
        config = (b"<InputProxyChannelList" + ns + b"><InputProxyChannel><id>1</id><name>Portao</name>"
                  b"<sourceInputPortDescriptor><ipAddress>10.0.0.5</ipAddress></sourceInputPortDescriptor>"
                  b"</InputProxyChannel><InputProxyChannel><id>2</id><name>Fundos</name></InputProxyChannel>"
                  b"</InputProxyChannelList>")
        status = (b"<InputProxyChannelStatusList" + ns + b"><InputProxyChannelStatus><id>1</id><online>true</online>"
                  b"</InputProxyChannelStatus><InputProxyChannelStatus><id>2</id><online>false</online>"
                  b"</InputProxyChannelStatus></InputProxyChannelStatusList>")
        respostas = [mock.Mock(status_code=200, content=config), mock.Mock(status_code=200, content=status)]
        with mock.patch.object(hik_cameras, "fazer_get", side_effect=respostas):
            self.assertEqual(hik_cameras.buscar_cameras_nvr("nvr", "u", "p"), {
                "1": {"nome": "Portao", "ip": "10.0.0.5", "online": True},
                "2": {"nome": "Fundos", "ip": "", "online": False},
            })

    def test_canais_do_dvr_sem_namespace(self):
        xml = (b"<VideoInputChannelList><VideoInputChannel><id>1</id><name>A</name><resDesc>NO VIDEO</resDesc>"
               b"</VideoInputChannel><VideoInputChannel><id>2</id><name>B</name></VideoInputChannel>"
               b"</VideoInputChannelList>")
        with mock.patch.object(hik_cameras, "fazer_get", return_value=mock.Mock(status_code=200, content=xml)):
            self.assertEqual(hik_cameras.buscar_cameras_dvr("dvr", "u", "p"), {
                "1": {"nome": "A", "ip": "dvr", "online": False},
                "2": {"nome": "B", "ip": "dvr", "online": True},
            })


class TestQuadroDoPlayback(unittest.TestCase):
    def test_jpeg_e_stderr_mascarado(self):
        ok = mock.Mock(returncode=0, stdout=b"\xff" * 2000, stderr=b"")
        falha = mock.Mock(returncode=1, stdout=b"", stderr=b"rtsp://admin:senha@10.0.0.1 404 Not Found")
        with mock.patch.object(rc.subprocess, "run", side_effect=[ok, falha]):
            self.assertEqual(rc._quadro_do_playback("ffmpeg", "rtsp://x", 5), (b"\xff" * 2000, ""))
            jpeg, stderr = rc._quadro_do_playback("ffmpeg", "rtsp://x", 5)
        self.assertIsNone(jpeg)
        self.assertNotIn("senha", stderr)


if __name__ == "__main__":
    unittest.main()
