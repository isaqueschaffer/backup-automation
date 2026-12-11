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


class SomenteVerificarTodosTiposTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.destino = self.tmp / "destino"
        self.destino.mkdir()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_nvr_so_verifica_coleta_cameras_e_telemetria_sem_baixar_ou_gerar_planilha(self):
        cams = [{"canal": 1, "nome": "Cam 1", "status_gravacao": "COM_GRAVACAO"}]
        tel = {"cpu": 12}
        eq = {"name": "NVR 1", "ip": "10.0.0.10", "username": "admin", "password": "123", "_somente_verificar": True}
        with mock.patch.object(backup_job, "verificar_gravacao_nvr", return_value=(cams, "NVR")), \
                mock.patch.object(backup_job, "coletar_telemetria_nvr", return_value=tel), \
                mock.patch.object(backup_job.backup_hikvision, "baixar_antes_da_gravacao") as antes, \
                mock.patch.object(backup_job.backup_hikvision, "completar") as completar, \
                mock.patch.dict(backup_job.PLANILHAS_NVR, {"NVR": mock.Mock()}, clear=True):
            res = backup_job.processar_nvr(eq, "zip", self.destino)
            planilha_fn = backup_job.PLANILHAS_NVR["NVR"]
        self.assertEqual(res["status"], "OK")
        self.assertTrue(res["motivo"].startswith("Só verificação:"))
        self.assertEqual(res["cameras"], cams)
        self.assertEqual(res["telemetria"], tel)
        self.assertNotIn("_planilha", res)
        antes.assert_not_called()
        completar.assert_not_called()
        planilha_fn.assert_not_called()
        self.assertFalse(any(self.destino.iterdir()))

    def test_nvr_so_verifica_inacessivel_retorna_erro(self):
        eq = {"name": "NVR 1", "ip": "10.0.0.10", "username": "admin", "password": "123", "_somente_verificar": True}
        with mock.patch.object(backup_job, "verificar_gravacao_nvr", return_value=([], "DESCONHECIDO")):
            res = backup_job.processar_nvr(eq, "zip", self.destino)
        self.assertEqual(res["status"], "ERRO")

    def test_pabx_so_verifica_windows_e_tunel(self):
        from src.pabx import issabel
        eq = {"name": "PABX", "ip": "10.0.0.20", "username": "u", "password": "p", "_somente_verificar": True}
        with mock.patch.object(issabel, "login", return_value=True) as login_m, \
                mock.patch.object(issabel, "disparar_backup") as disp_m, \
                mock.patch.object(issabel, "baixar_backup") as baix_m:
            res_win = issabel.realizar_backup_issabel(eq, self.destino)
            res_tun = issabel.preparar_backup_issabel_tunel(eq, 1024 * 1024)
        self.assertEqual(res_win["status"], "OK")
        self.assertTrue(res_win["motivo"].startswith("Só verificação:"))
        self.assertEqual(res_tun["status"], "OK")
        self.assertTrue(res_tun["motivo"].startswith("Só verificação:"))
        self.assertNotIn("arquivos_origem", res_tun)
        self.assertEqual(login_m.call_count, 2)
        disp_m.assert_not_called()
        baix_m.assert_not_called()
        self.assertFalse(any(self.destino.iterdir()))

        with mock.patch.object(issabel, "login", return_value=False):
            res_err = issabel.realizar_backup_issabel(eq, self.destino)
        self.assertEqual(res_err["status"], "ERRO")

    def test_mikrotik_so_verifica_windows_e_tunel(self):
        from src.mikrotik import routeros
        from src.backup import sftp_origem
        eq = {"name": "MK 1", "ip": "10.0.0.30", "username": "admin", "password": "p", "_somente_verificar": True}
        ssh_mock = mock.Mock()
        with mock.patch("src.mikrotik.routeros.paramiko.SSHClient", return_value=ssh_mock):
            res_win = routeros.realizar_backup_mikrotik(eq, self.destino)
        self.assertEqual(res_win["status"], "OK")
        self.assertTrue(res_win["motivo"].startswith("Só verificação:"))
        ssh_mock.connect.assert_called_once()
        ssh_mock.exec_command.assert_not_called()
        ssh_mock.open_sftp.assert_not_called()
        self.assertFalse(any(self.destino.iterdir()))

        ssh_err = mock.Mock()
        ssh_err.connect.side_effect = OSError("sem rota")
        with mock.patch("src.mikrotik.routeros.paramiko.SSHClient", return_value=ssh_err):
            res_err = routeros.realizar_backup_mikrotik(eq, self.destino)
        self.assertEqual(res_err["status"], "ERRO")

        con_mock = mock.Mock()
        with mock.patch.object(sftp_origem, "obter_conexao", return_value=con_mock):
            res_tun = routeros.preparar_backup_mikrotik_tunel(eq)
        self.assertEqual(res_tun["status"], "OK")
        self.assertTrue(res_tun["motivo"].startswith("Só verificação:"))
        self.assertNotIn("arquivos_origem", res_tun)
        con_mock.ssh.exec_command.assert_not_called()

    def test_defense_so_verifica_pasta_e_mysql(self):
        from src.vms import defense
        cams = [{"canal": 1, "nome": "Portaria", "online": True}]
        origem = self.tmp / "def_bak"
        origem.mkdir()
        (origem / "backup_hoje.zip").write_bytes(b"dados")
        eq_pasta = {
            "name": "Def Pasta", "ip": "127.0.0.1", "_somente_verificar": True,
            "config_extra": {"pasta_origem": str(origem), "disparar_backup": True},
        }
        with mock.patch.object(defense, "_montar_status_cameras_defense", return_value=cams), \
                mock.patch.object(defense, "_disparar_backup_nativo") as disp:
            res = defense.realizar_backup_defense(eq_pasta, self.destino)
        self.assertEqual(res["status"], "OK")
        self.assertTrue(res["motivo"].startswith("Só verificação:"))
        self.assertEqual(res["cameras"], cams)
        disp.assert_not_called()
        self.assertFalse(any(self.destino.iterdir()))

        # Sem arquivo recente -> ERRO com câmeras mantidas
        (origem / "backup_hoje.zip").unlink()
        with mock.patch.object(defense, "_montar_status_cameras_defense", return_value=cams), \
                mock.patch.object(defense, "_disparar_backup_nativo") as disp:
            res_sem = defense.realizar_backup_defense(eq_pasta, self.destino)
        self.assertEqual(res_sem["status"], "ERRO")
        self.assertEqual(res_sem["cameras"], cams)
        disp.assert_not_called()

        # Modo 2 MySQL: apenas TCP, sem mysqldump
        eq_mysql = {"name": "Def SQL", "ip": "10.0.0.50", "_somente_verificar": True, "config_extra": {"db_port": 3307}}
        sock_ctx = mock.MagicMock()
        with mock.patch.object(defense, "_montar_status_cameras_defense", return_value=cams), \
                mock.patch("src.vms.defense.socket.create_connection", return_value=sock_ctx) as tcp, \
                mock.patch.object(defense.subprocess, "run") as dump_run:
            res_sql = defense.realizar_backup_defense(eq_mysql, self.destino)
        self.assertEqual(res_sql["status"], "OK")
        self.assertTrue(res_sql["motivo"].startswith("Só verificação:"))
        self.assertEqual(res_sql["cameras"], cams)
        tcp.assert_called_once_with(("10.0.0.50", 3307), timeout=5)
        dump_run.assert_not_called()
        self.assertFalse(any(self.destino.iterdir()))

        with mock.patch.object(defense, "_montar_status_cameras_defense", return_value=cams), \
                mock.patch("src.vms.defense.socket.create_connection", side_effect=OSError("recusado")):
            res_sql_err = defense.realizar_backup_defense(eq_mysql, self.destino)
        self.assertEqual(res_sql_err["status"], "ERRO")
        self.assertEqual(res_sql_err["cameras"], cams)

    def test_vsol_so_verifica_nao_baixa_config(self):
        from src.olt import vsol
        eq = {"name": "VSOL 1", "ip": "10.0.0.60", "username": "admin", "password": "123", "_somente_verificar": True}
        with mock.patch.object(vsol, "_fazer_login", return_value=True) as login_m, \
                mock.patch.object(vsol, "_baixar_backup") as baix_m:
            res = vsol.realizar_backup_vsol(eq, self.destino)
        self.assertEqual(res["status"], "OK")
        self.assertTrue(res["motivo"].startswith("Só verificação:"))
        login_m.assert_called_once()
        baix_m.assert_not_called()
        self.assertFalse(any(self.destino.iterdir()))

        with mock.patch.object(vsol, "_fazer_login", return_value=False):
            res_err = vsol.realizar_backup_vsol(eq, self.destino)
        self.assertEqual(res_err["status"], "ERRO")

    def test_huawei_ativo_so_verifica_sem_ftp_nem_comando_backup(self):
        from src.olt import huawei_active
        shell = mock.Mock()
        respostas = [b"OLT>", b"OLT#"]
        shell.recv_ready.side_effect = lambda: bool(respostas)
        shell.recv.side_effect = lambda n: respostas.pop(0)
        ssh = mock.Mock()
        ssh.invoke_shell.return_value = shell
        eq = {"name": "Huawei 1", "ip": "10.0.0.70", "username": "root", "password": "x", "_somente_verificar": True}
        with mock.patch.object(huawei_active, "FTPServer") as ftp_srv, \
                mock.patch.object(huawei_active, "abrir_ssh_huawei", return_value=ssh), \
                mock.patch("src.olt.huawei_sessao.sair_da_olt"), \
                mock.patch("src.olt.huawei_active.time.sleep"):
            res = huawei_active.realizar_backup_huawei_ativo(eq, self.destino)
        self.assertEqual(res["status"], "OK")
        self.assertTrue(res["motivo"].startswith("Só verificação:"))
        ftp_srv.assert_not_called()
        enviados = "".join(c.args[0] for c in shell.send.call_args_list)
        self.assertIn("enable", enviados)
        self.assertNotIn("backup configuration", enviados)
        self.assertNotIn("backup data", enviados)

    def test_nvr_parcial_modo_completo_guarda_com_planilha_sem_zip_global(self):
        import pyzipper
        eq = {
            "id": "nvr1", "name": "NVR Principal", "tipo": "NVR", "ip": "10.0.0.10",
            "username": "admin", "password": "123", "backup_sob_demanda": True,
        }
        server_cfg = {
            "client_name": "Maquina X", "customer_name": "Cliente Y",
            "zip_password": "segredo-zip", "equipamentos": [eq],
        }
        enviados = []

        def fake_proc(eq_proc, zip_password, pasta_trabalho, conf, trigger):
            (pasta_trabalho / "CONFIG_NVR_20261211.bin").write_bytes(b"binario")
            planilha = pasta_trabalho / "PLANILHA_NVR_Principal.xlsx"
            planilha.write_bytes(b"xlsx")
            return {
                "nome": eq_proc["name"], "status": "PARCIAL",
                "cameras": [{"nome": "c1"}], "motivo": "faltou xls",
                "_planilha": planilha,
            }

        def fake_enviar(conf, eq_id, zip_path):
            with pyzipper.AESZipFile(zip_path, "r") as zf:
                zf.setpassword(b"segredo-zip")
                enviados.append((eq_id, sorted(zf.namelist())))
            return True

        dir_guardado = self.tmp / "guardado"
        with mock.patch.object(backup_job, "DIR_AGENT", self.tmp), \
                mock.patch.object(backup_job, "DIR_GUARDADO", dir_guardado), \
                mock.patch.object(backup_job, "load_conf", return_value={}), \
                mock.patch.object(backup_job, "fetch_server_config", return_value=server_cfg), \
                mock.patch.object(backup_job, "processar_equipamento", side_effect=fake_proc), \
                mock.patch.object(backup_job, "post_report", return_value="bkp-1") as post_m, \
                mock.patch.object(backup_job, "upload_zip") as upload_m, \
                mock.patch.object(backup_job, "enviar_backup_guardado", side_effect=fake_enviar):
            backup_job.run_backup(trigger="scheduled")

        post_m.assert_called_once()
        upload_m.assert_not_called()
        self.assertEqual(enviados, [("nvr1", ["CONFIG_NVR_20261211.bin", "PLANILHA_NVR_Principal.xlsx"])])

    def test_tunel_prepara_modo_verificar_e_completo(self):
        from src.backup import sftp_origem, tunel
        from src.olt import huawei_texto
        from src.vms import defense

        eq_nvr_ver = {
            "id": "n1", "name": "NVR MK", "tipo": "NVR", "ip": "10.0.0.10",
            "username": "u", "password": "p", "backup_sob_demanda": True,
            "backup_guardado_em": "2026-12-11T03:00:00",
        }
        eq_huawei_ver = {
            "id": "h1", "name": "HW MK", "tipo": "OLT", "fabricante": "huawei", "ip": "10.0.0.70",
            "username": "u", "password": "p", "backup_sob_demanda": True,
            "backup_guardado_em": "2026-12-11T03:00:00",
        }
        eq_vsol_ver = {
            "id": "v1", "name": "VS MK", "tipo": "OLT", "fabricante": "vsol", "ip": "10.0.0.60",
            "username": "u", "password": "p", "backup_sob_demanda": True,
            "backup_guardado_em": "2026-12-11T03:00:00",
        }
        eq_def_ver = {
            "id": "d1", "name": "DEF MK", "tipo": "DEFENSE", "ip": "10.0.0.80",
            "username": "u", "password": "p", "backup_sob_demanda": True,
            "backup_guardado_em": "2026-12-11T03:00:00",
            "config_extra": {"pasta_origem": "D:\\Defense\\bak", "acesso_remoto": "sftp"},
        }
        origem_unm = self.tmp / "unm"
        origem_unm.mkdir()
        from datetime import datetime
        hoje = datetime.now().strftime("%Y%m%d")
        (origem_unm / f"{hoje}_030000_allback.zip").write_bytes(b"x" * 5000)
        eq_unm_ver = {
            "id": "u1", "name": "UNM MK", "tipo": "OLT", "fabricante": "unm2000", "ip": "10.0.0.90",
            "backup_sob_demanda": True, "backup_guardado_em": "2026-12-11T03:00:00",
            "config_extra": {"pasta_origem": str(origem_unm)},
        }

        shell_hw = mock.Mock()
        resps_hw = [b"HW>", b"HW#"]
        shell_hw.recv_ready.side_effect = lambda: bool(resps_hw)
        shell_hw.recv.side_effect = lambda n: resps_hw.pop(0)
        ssh_hw = mock.Mock()
        ssh_hw.invoke_shell.return_value = shell_hw

        sftp_entry = mock.Mock(is_dir=False, mtime=datetime.now().timestamp(), size=100, path="/bkp.zip")
        sftp_entry.name = "bkp.zip"

        class FakePastaSftp(sftp_origem.PastaSftp):
            def __init__(self, con, raiz):
                self.raiz = raiz

            def listar(self):
                return [sftp_entry]

        with mock.patch("src.nvr.factory.verificar_gravacao_nvr", return_value=([{"nome": "c1"}], "NVR")), \
                mock.patch("src.nvr.factory.coletar_telemetria_nvr", return_value={"cpu": 5}), \
                mock.patch("src.nvr.hikvision.backup.baixar_antes_da_gravacao") as hik_antes, \
                mock.patch("src.backup.sftp_origem.abrir_ssh", return_value=ssh_hw), \
                mock.patch("src.olt.huawei_sessao.sair_da_olt"), \
                mock.patch.object(huawei_texto, "ler_config_por_shell") as hw_ler, \
                mock.patch("src.olt.vsol._fazer_login", return_value=True), \
                mock.patch("src.olt.vsol._baixar_backup") as vsol_baix, \
                mock.patch("src.backup.sftp_origem.conexao_do_cadastro", return_value=(mock.Mock(), "ok")), \
                mock.patch("src.backup.sftp_origem.PastaSftp", FakePastaSftp), \
                mock.patch.object(defense, "_montar_status_cameras_defense", return_value=[{"nome": "dcam"}]), \
                mock.patch("src.backup.file_manager.validators.time.sleep"):
            res = tunel.preparar_equipamentos(
                [eq_nvr_ver, eq_huawei_ver, eq_vsol_ver, eq_def_ver, eq_unm_ver],
                {}, "scheduled", "senha",
            )

        self.assertEqual([r["status"] for r in res], ["OK", "OK", "OK", "OK", "OK"], res)
        for r in res:
            self.assertTrue(r["motivo"].startswith("Só verificação:"), r)
            self.assertNotIn("arquivos_origem", r)
        self.assertEqual(res[0]["cameras"], [{"nome": "c1"}])
        self.assertEqual(res[0]["telemetria"], {"cpu": 5})
        self.assertEqual(res[3]["cameras"], [{"nome": "dcam"}])
        hik_antes.assert_not_called()
        hw_ler.assert_not_called()
        vsol_baix.assert_not_called()

        # No modo completo no túnel (1º agendado ou manual), prepara normalmente como PRONTO sem disco
        eq_vsol_completo = {**eq_vsol_ver, "backup_guardado_em": None}
        with mock.patch("src.olt.vsol._fazer_login", return_value=True), \
                mock.patch("src.olt.vsol._baixar_backup", return_value=mock.Mock(content=b"cfg_valido_" * 10)):
            res_full = tunel.preparar_equipamentos([eq_vsol_completo], {}, "scheduled", "senha")
        self.assertEqual(res_full[0]["status"], "PRONTO")
        self.assertIn("arquivos_origem", res_full[0])

    def test_tunel_envia_guardado_em_fluxo_separado_do_zip_global(self):
        from datetime import datetime
        from src.backup import tunel
        from src.backup.file_manager.models import BackupFile

        bf_comum = BackupFile(path=Path("c.bin"), file_type="NVR_CONFIG", dados=b"COMUM")
        bf_guardado = BackupFile(path=Path("g.bin"), file_type="OLT_VSOL", dados=b"GUARDADO-CONF")
        resultados = [
            {
                "nome": "NVR Comum", "tipo": "NVR", "status": "PRONTO",
                "pasta_zip": "NVR/backup_nvr_NVR_Comum",
                "arquivos_origem": [(bf_comum, "c.bin")],
                "_equipamento_id": "id-c",
            },
            {
                "nome": "OLT Guardada", "tipo": "OLT", "status": "PRONTO",
                "pasta_zip": "OLT/backup_olt_OLT_Guardada",
                "arquivos_origem": [(bf_guardado, "g.bin")],
                "_equipamento_id": "id-g",
                "_modo_guardado": "completo",
            },
        ]
        enviados_comum = []
        enviados_guardado = []

        def fake_global(conf, backup_id, nome_zip, prontos, senha, extras=None):
            enviados_comum.append(([r["nome"] for r in prontos], extras))
            return True, None

        def fake_guardado(conf, eq_id, nome_zip, res, senha, extras=None):
            enviados_guardado.append((eq_id, res["nome"], nome_zip))
            return True, None

        with mock.patch("src.application.api_client.post_report", return_value="bkp-tunel-1"), \
                mock.patch.object(tunel, "enviar_em_tunel", side_effect=fake_global), \
                mock.patch.object(tunel, "enviar_guardado_em_tunel", side_effect=fake_guardado):
            tunel._enviar({}, {"client_name": "MK1"}, resultados, "senha-zip", "MK1", datetime.utcnow(), "scheduled")

        self.assertEqual(len(enviados_comum), 1)
        self.assertEqual(enviados_comum[0][0], ["NVR Comum"])
        self.assertEqual(len(enviados_guardado), 1)
        self.assertEqual(enviados_guardado[0][:2], ("id-g", "OLT Guardada"))

    def test_defense_db_port_vazio_usa_padrao_3307(self):
        from src.vms import defense
        eq = {
            "name": "DEF MySQL", "tipo": "DEFENSE", "ip": "10.0.0.80",
            "username": "root", "password": "pw", "_somente_verificar": True,
            "config_extra": {"db_port": None},
        }
        with mock.patch.object(defense, "_montar_status_cameras_defense", return_value=[]), \
                mock.patch("socket.create_connection") as conn_m:
            res = defense.realizar_backup_defense(eq, self.tmp / "dest")
        self.assertEqual(res["status"], "OK")
        conn_m.assert_called_once_with(("10.0.0.80", 3307), timeout=5)


if __name__ == "__main__":
    unittest.main()
