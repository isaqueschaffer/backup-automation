"""Backup "só quando pedido" (1.1.96): modo da rodada, envio em partes que retoma e o ZIP pendente."""
import hashlib
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from src.application import api_client, backup_job


class _Resp:
    def __init__(self, status, dados=None):
        self.status_code = status
        self._dados = dados or {}
        self.text = str(dados)

    def json(self):
        return self._dados

    def raise_for_status(self):
        if self.status_code >= 400:
            import requests
            raise requests.HTTPError(f"HTTP {self.status_code}", response=self)


class ServidorFalso:
    """Imita o servidor: guarda os bytes recebidos e responde 409 com `recebido` fora de ordem."""

    def __init__(self, falhar_parte=None, recebido_inicial=0, dados=b""):
        self.recebido = bytearray(dados[:recebido_inicial])
        self.falhar_parte = set(falhar_parte or [])
        self.chamadas_put = 0
        self.concluido = False
        self.inicio_payload = None

    def post(self, conf, caminho, **kw):
        if caminho.endswith("/envio"):
            self.inicio_payload = kw["json"]
            return _Resp(200, {"envio_id": "abc", "recebido": len(self.recebido)})
        if caminho.endswith("/concluir"):
            self.concluido = True
            return _Resp(200, {"ok": True})
        raise AssertionError(caminho)

    def requisitar(self, conf, metodo, caminho, **kw):
        assert metodo == "PUT"
        self.chamadas_put += 1
        if self.chamadas_put in self.falhar_parte:
            import requests
            raise requests.ConnectionError("caiu")
        inicio = kw["params"]["inicio"]
        if inicio != len(self.recebido):
            return _Resp(409, {"recebido": len(self.recebido)})
        self.recebido.extend(kw["data"])
        return _Resp(200, {"recebido": len(self.recebido)})


class EnvioEmPartesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.dados = bytes(range(256)) * 40   # 10 240 bytes
        self.zip = self.tmp / "backup_digifort_X_20261211.zip"
        self.zip.write_bytes(self.dados)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _enviar(self, servidor, **kw):
        with mock.patch.object(api_client, "_post", servidor.post), \
             mock.patch.object(api_client, "_requisitar", servidor.requisitar), \
             mock.patch.object(api_client.time, "sleep"):
            return api_client.enviar_backup_guardado({}, "eq1", self.zip, parte_bytes=1000, **kw)

    def test_envia_todas_as_partes_e_conclui(self):
        s = ServidorFalso()
        self.assertTrue(self._enviar(s))
        self.assertEqual(bytes(s.recebido), self.dados)
        self.assertTrue(s.concluido)
        self.assertEqual(s.inicio_payload["sha256"], hashlib.sha256(self.dados).hexdigest())
        self.assertEqual(s.inicio_payload["tamanho"], len(self.dados))

    def test_retoma_de_onde_o_servidor_parou(self):
        s = ServidorFalso(recebido_inicial=4000, dados=self.dados)
        self.assertTrue(self._enviar(s))
        self.assertEqual(bytes(s.recebido), self.dados)
        self.assertEqual(s.chamadas_put, 7)   # 6240 bytes restantes em partes de 1000

    def test_falha_temporaria_tenta_de_novo(self):
        s = ServidorFalso(falhar_parte={2, 3})
        self.assertTrue(self._enviar(s))
        self.assertEqual(bytes(s.recebido), self.dados)

    def test_409_ressincroniza(self):
        s = ServidorFalso()
        original = s.requisitar

        def com_parte_perdida(conf, metodo, caminho, **kw):
            r = original(conf, metodo, caminho, **kw)
            if s.chamadas_put == 3:
                # o servidor gravou, mas a resposta se perdeu: o agente reenvia e recebe 409 com o certo
                import requests
                raise requests.ConnectionError("resposta perdida")
            return r

        s.requisitar = com_parte_perdida
        self.assertTrue(self._enviar(s))
        self.assertEqual(bytes(s.recebido), self.dados)

    def test_desiste_depois_das_tentativas(self):
        s = ServidorFalso(falhar_parte=set(range(1, 100)))
        self.assertFalse(self._enviar(s, esperas=(1, 1)))
        self.assertFalse(s.concluido)


class ModoGuardadoTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.patch = mock.patch.object(backup_job, "DIR_GUARDADO", self.tmp)
        self.patch.start()

    def tearDown(self):
        self.patch.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_equipamento_comum(self):
        self.assertIsNone(backup_job.modo_guardado({"id": "a", "tipo": "DIGIFORT"}, "scheduled"))

    def test_primeiro_agendado_faz_o_completo(self):
        eq = {"id": "a", "backup_sob_demanda": True, "backup_guardado_em": None}
        self.assertEqual(backup_job.modo_guardado(eq, "scheduled"), "completo")

    def test_agendado_com_guardado_so_verifica(self):
        eq = {"id": "a", "backup_sob_demanda": True, "backup_guardado_em": "2026-12-11T03:00:00"}
        self.assertEqual(backup_job.modo_guardado(eq, "scheduled"), "verificar")

    def test_agendado_com_envio_pendente_so_verifica(self):
        (self.tmp / "a").mkdir()
        (self.tmp / "a" / "x.zip").write_bytes(b"1")
        eq = {"id": "a", "backup_sob_demanda": True}
        self.assertEqual(backup_job.modo_guardado(eq, "scheduled"), "verificar")

    def test_pedido_manual_refaz_o_completo(self):
        eq = {"id": "a", "backup_sob_demanda": True, "backup_guardado_em": "2026-12-11T03:00:00"}
        self.assertEqual(backup_job.modo_guardado(eq, "manual_dashboard"), "completo")

    def test_preparar_substitui_pendente_e_enviar_limpa(self):
        antigo = self.tmp / "a"
        antigo.mkdir()
        (antigo / "velho.zip").write_bytes(b"velho")
        trabalho = self.tmp / "trabalho"
        trabalho.mkdir()
        (trabalho / "dados.bin").write_bytes(b"conteudo")
        eq = {"id": "a", "tipo": "DIGIFORT", "name": "Servidor 1", "backup_sob_demanda": True}

        caminho = backup_job._preparar_guardado(eq, trabalho, "senha")
        self.assertTrue(caminho.is_file())
        self.assertEqual([p.name for p in antigo.iterdir()], [caminho.name])

        with mock.patch.object(backup_job, "enviar_backup_guardado", return_value=False) as envio:
            backup_job.enviar_guardados({}, [eq])
        envio.assert_called_once()
        self.assertTrue(caminho.is_file())   # falhou: fica para a próxima rodada

        with mock.patch.object(backup_job, "enviar_backup_guardado", return_value=True):
            backup_job.enviar_guardados({}, [eq])
        self.assertFalse(antigo.exists())


class SomenteVerificarTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        from datetime import datetime
        self.origem = self.tmp / "origem"
        self.origem.mkdir()
        hoje = datetime.now().strftime("%Y%m%d")
        (self.origem / f"{hoje}_030000_allback.zip").write_bytes(b"x" * 5000)
        self.destino = self.tmp / "destino"

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _processar(self, **extra):
        from src.backup.file_manager.manager import FileManager
        eq = {"name": "UNM", "tipo": "OLT", "ip": "127.0.0.1",
              "config_extra": {"pasta_origem": str(self.origem)}, **extra}
        with mock.patch("src.backup.file_manager.validators.time.sleep"):
            return FileManager(check_hash=False).process_equipment(eq, self.destino, "UNM2000", None)

    def test_so_verifica_nao_copia(self):
        res = self._processar(_somente_verificar=True)
        self.assertEqual(res["status"], "OK", res)
        self.assertIn("Só verificação", res["motivo"])
        self.assertFalse(any(self.destino.iterdir()))

    def test_sem_a_marca_copia_como_antes(self):
        res = self._processar()
        self.assertEqual(res["status"], "OK", res)
        self.assertEqual(len(list(self.destino.iterdir())), 1)


if __name__ == "__main__":
    unittest.main()
