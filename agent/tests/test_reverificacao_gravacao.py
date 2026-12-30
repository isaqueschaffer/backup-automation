"""Nova checagem da gravação depois do backup, só das câmeras não verificadas (NVR 03 da Horizontes, 30/12/2026: o NVR
parava de responder no meio do backup e 6 câmeras ficavam "não verificadas" até o dia seguinte)."""
import os
import sys
import time
import unittest
from datetime import datetime, timedelta
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.application import backup_job, estado, reverificacao_gravacao as rv  # noqa: E402
from src.nvr import factory  # noqa: E402

HOJE = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
EQ = {"id": "e1", "name": "NVR 03", "tipo": "NVR", "ip": "192.168.5.4", "username": "admin", "password": "segredo",
      "config_extra": None}


def _dia(n):
    return HOJE - timedelta(days=n)


def _txt(n):
    return _dia(n).strftime("%Y-%m-%d")


def _camera(canal, faltam, total=30, **extra):
    return {"canal": canal, "nome": f"C{canal}", "dias_nao_verificados": [_txt(n) for n in faltam],
            "dias_gravados": total, **extra}


def _resultado(*cameras, nome="NVR 03", tipo_nvr="NVR"):
    return {"nome": nome, "tipo": "NVR", "status": "OK", "cameras": list(cameras), "_tipo_nvr": tipo_nvr}


class Base(unittest.TestCase):
    def setUp(self):
        self.enviados, self.servidor_ok = [], True
        rv._pendencias.clear()
        rv._laco_ativo = False
        self.dormir = mock.Mock()
        for p in (mock.patch.object(rv.threading, "Thread"),
                  mock.patch.object(rv.time, "sleep", self.dormir),
                  mock.patch.object(rv, "fetch_server_config", lambda conf: {"equipamentos": [EQ]}),
                  mock.patch.object(rv, "send_gravacao_reverificada", self._receber),
                  mock.patch.object(estado, "backup_em_andamento", False)):
            iniciado = p.start()
            self.addCleanup(p.stop)
            if p.attribute == "Thread":
                self.thread = iniciado
        self.addCleanup(rv._pendencias.clear)

    def _receber(self, conf, eq_id, cameras):
        if self.servidor_ok:
            self.enviados.append((eq_id, {c["canal"]: c for c in cameras}))
        return self.servidor_ok

    def _agendar(self, *cameras, **kw):
        rv.agendar({}, [EQ], [_resultado(*cameras, **kw)])
        return rv._pendencias.get("e1")

    def _tentar(self, p, no_dia, entre=None):
        with mock.patch.object(factory, "tem_gravacao_no_dia", side_effect=no_dia), \
                mock.patch.object(factory, "tem_gravacao_entre", side_effect=entre or (lambda *a: True)):
            return rv._tentar({}, p)


class TestAgendar(Base):
    def test_so_cameras_com_dia_nao_verificado_viram_pendencia(self):
        p = self._agendar(_camera("1", []), _camera("9", [0, 1]), _camera("10", []))
        self.assertEqual([c.canal for c in p.cameras], ["9"])
        self.assertEqual(p.cameras[0].dias, {_dia(0), _dia(1)})
        self.thread.assert_called_once()

    def test_tudo_verificado_nao_cria_thread(self):
        self.assertIsNone(self._agendar(_camera("1", [])))
        self.thread.assert_not_called()

    def test_backup_novo_substitui_a_pendencia_do_mesmo_nvr_e_mantem_a_dos_outros(self):
        outro = {**EQ, "id": "e2", "name": "NVR 04"}
        rv.agendar({}, [EQ, outro], [_resultado(_camera("9", [0])), _resultado(_camera("1", [0]), nome="NVR 04")])
        rv.agendar({}, [EQ], [_resultado(_camera("9", []))])
        self.assertEqual(list(rv._pendencias), ["e2"])
        self.thread.assert_called_once()  # a mesma thread cuida de todas

    def test_backup_novo_que_nao_leu_o_nvr_mantem_a_pendencia(self):
        p = self._agendar(_camera("9", [0]))
        rv.agendar({}, [EQ], [{"nome": "NVR 03", "tipo": "NVR", "status": "ERRO"}])
        self.assertIs(rv._pendencias["e1"], p)

    def test_outros_tipos_e_resultado_estranho_nao_derrubam_o_backup(self):
        rv.agendar({}, [{"id": "d", "name": "D"}], [{"nome": "D", "tipo": "DIGIFORT", "cameras": [_camera("1", [0])]}])
        rv.agendar({}, [EQ], [_resultado({"canal": "1", "dias_nao_verificados": ["data ruim"]})])
        self.assertEqual(rv._pendencias, {})


class TestTentativa(Base):
    def test_busca_so_o_que_falta_comecando_por_hoje_e_uma_por_vez(self):
        p = self._agendar(_camera("1", []), _camera("9", [0, 3]), _camera("10", [0, 1]))
        buscas = []

        def no_dia(ip, u, s, canal, dia):
            buscas.append((canal, (HOJE - dia).days))
            return canal == "9"

        self.assertFalse(self._tentar(p, no_dia))  # tudo verificado: a pendência acaba
        self.assertEqual(buscas, [("9", 0), ("10", 0), ("10", 1), ("9", 3)])
        self.assertEqual(self.dormir.call_count, 4)  # pausa depois de cada busca
        eq_id, cams = self.enviados[0]
        self.assertEqual(eq_id, "e1")
        self.assertEqual(cams["9"], {"canal": "9", "dias_com_gravacao": [_txt(3), _txt(0)], "dias_sem_gravacao": [],
                                     "dias_gravados": None})
        self.assertEqual(cams["10"]["dias_sem_gravacao"], [_txt(1), _txt(0)])

    def test_nvr_que_trava_de_novo_encerra_a_tentativa_e_a_proxima_continua_de_onde_parou(self):
        p = self._agendar(*[_camera(str(c), range(15)) for c in range(9, 15)])
        buscas = []

        def trava_na_quinta(ip, u, s, canal, dia):
            buscas.append(canal)
            return True if len(buscas) <= 4 else None

        self.assertTrue(self._tentar(p, trava_na_quinta))
        self.assertEqual(len(buscas), 4 + rv.BUSCAS_SEGUIDAS_SEM_RESPOSTA)
        self.assertEqual(sorted(self.enviados[0][1]), ["10", "11", "12", "9"])  # o que respondeu já foi enviado
        self.assertEqual((p.tentativa, p.proxima - p.fim_backup), (1, 3600))
        restantes = []
        self.assertFalse(self._tentar(p, lambda ip, u, s, canal, dia: restantes.append(canal) or True))
        self.assertEqual(restantes[:2], ["13", "14"])  # hoje dos que faltavam vem antes dos dias antigos
        self.assertEqual(len(restantes), 6 * 15 - 4)

    def test_desiste_depois_da_ultima_tentativa(self):
        p = self._agendar(_camera("9", [0]))
        self.assertEqual([self._tentar(p, lambda *a: None) for _ in rv.ESPERAS_S], [True, True, False])
        self.assertEqual(self.enviados, [])

    def test_backup_em_andamento_interrompe_sem_gastar_a_tentativa(self):
        p = self._agendar(_camera("9", [0, 1, 2]))
        buscas = []

        def no_dia(*a):
            buscas.append(a)
            estado.backup_em_andamento = True
            return True

        self.assertTrue(self._tentar(p, no_dia))
        self.assertEqual((len(buscas), p.tentativa), (1, 0))
        self.assertEqual(self.enviados[0][1]["9"]["dias_com_gravacao"], [_txt(0)])

    def test_servidor_fora_guarda_o_resultado_e_reenvia_sem_consultar_o_nvr_de_novo(self):
        p = self._agendar(_camera("9", [0]))
        self.servidor_ok = False
        self.assertTrue(self._tentar(p, lambda *a: True))
        self.servidor_ok = True
        self.assertFalse(self._tentar(p, mock.Mock(side_effect=AssertionError("não era para buscar"))))
        self.assertEqual(self.enviados[0][1]["9"]["dias_com_gravacao"], [_txt(0)])

    def test_total_de_dias_gravados_so_e_buscado_quando_tambem_faltava(self):
        p = self._agendar(_camera("9", [0], total=None), _camera("10", [0], total=33))
        canais = []
        self._tentar(p, lambda *a: True, lambda ip, u, s, canal, i, f: canais.append(canal) or True)
        self.assertEqual(set(canais), {"9"})
        cams = self.enviados[0][1]
        self.assertEqual((cams["9"]["dias_gravados"], cams["10"]["dias_gravados"]), (factory.DIAS_MAX_RETENCAO, None))

    def test_equipamento_fora_do_cadastro_cancela(self):
        p = self._agendar(_camera("9", [0]))
        with mock.patch.object(rv, "fetch_server_config", lambda conf: {"equipamentos": []}):
            self.assertFalse(self._tentar(p, mock.Mock(side_effect=AssertionError("não era para buscar"))))

    def test_motorola_usa_uma_consulta_por_camera(self):
        p = self._agendar(_camera(1, range(15), total=None, canal_guid="{00000001-0}"), tipo_nvr="MOTOROLA")
        with mock.patch.object(factory, "buscar_cameras", return_value=({"{00000001-0}": {}}, "MOTOROLA", "s")), \
                mock.patch.object(factory, "buscar_datas_gravacao_motorola",
                                  return_value=([_dia(20), _dia(1), _dia(0)], True)) as datas:
            self.assertFalse(rv._tentar({}, p))
        datas.assert_called_once_with(EQ["ip"], "s", "{00000001-0}")
        cam = self.enviados[0][1][1]
        self.assertEqual((cam["dias_com_gravacao"], len(cam["dias_sem_gravacao"]), cam["dias_gravados"]),
                         ([_txt(1), _txt(0)], 13, 21))


class TestLaco(Base):
    def test_espera_a_hora_e_o_fim_do_backup_e_termina_sozinho(self):
        p = self._agendar(_camera("9", [0]))
        rv._laco_ativo = True
        relogio = [p.fim_backup]
        estado.backup_em_andamento = True

        def dormir(s):
            relogio[0] += s
            if relogio[0] > p.fim_backup + 1200:
                estado.backup_em_andamento = False

        feitas = []
        self.dormir.side_effect = dormir
        with mock.patch.object(rv.time, "monotonic", lambda: relogio[0]), \
                mock.patch.object(rv, "_tentar", side_effect=lambda c, x: bool(feitas.append(relogio[0]))):
            rv._laco({})
        self.assertEqual(len(feitas), 1)
        self.assertGreater(feitas[0], p.fim_backup + 1200)  # o backup em andamento segurou a tentativa
        self.assertEqual((rv._pendencias, rv._laco_ativo), ({}, False))

    def test_erro_inesperado_nao_prende_o_laco(self):
        p = self._agendar(_camera("9", [0]))
        relogio = [p.fim_backup]
        self.dormir.side_effect = lambda s: relogio.__setitem__(0, relogio[0] + s)
        with mock.patch.object(rv.time, "monotonic", lambda: relogio[0]), \
                mock.patch.object(rv, "_tentar", side_effect=RuntimeError("x")) as tentar:
            rv._laco({})
        self.assertEqual(tentar.call_count, len(rv.ESPERAS_S))
        self.assertGreaterEqual(relogio[0], p.fim_backup + rv.ESPERAS_S[-1])


class TestDepoisDoEnvio(unittest.TestCase):
    """A checagem só é agendada com o relatório e o ZIP já enviados (é o envio do ZIP que dispara o e-mail)."""
    CFG = {"client_name": "PC", "customer_name": "Cliente", "zip_password": "s", "equipamentos": [EQ]}

    def test_agente_windows(self):
        import tempfile
        from pathlib import Path
        ordem = []
        res = {k: v for k, v in _resultado(_camera("9", [0])).items() if k != "tipo"}

        def processar(eq, senha, pasta, conf, trigger):
            (pasta / "CONFIG.bin").write_bytes(b"x")
            return dict(res)

        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(backup_job, "DIR_AGENT", Path(tmp)), \
                mock.patch.object(backup_job, "setup_logging"), \
                mock.patch.object(backup_job, "load_conf", return_value={}), \
                mock.patch.object(backup_job, "fetch_server_config", return_value=self.CFG), \
                mock.patch.object(backup_job, "processar_equipamento", side_effect=processar), \
                mock.patch.object(backup_job, "post_report", side_effect=lambda *a: ordem.append("relatorio") or "b1"), \
                mock.patch.object(backup_job, "criar_zip", side_effect=lambda origem, nome, *a, **k: Path(nome)), \
                mock.patch.object(backup_job, "upload_zip", side_effect=lambda *a, **k: ordem.append("zip")), \
                mock.patch.object(rv, "agendar", side_effect=lambda c, e, r: ordem.append(("checagem", r[0]["_tipo_nvr"]))):
            # O ZIP interno é simulado; o pacote global precisa de ao menos um arquivo para ser enviado
            (Path(tmp) / "tmp_backup_final").mkdir()
            with mock.patch.object(Path, "rglob", return_value=[Path(__file__)]):
                backup_job.run_backup("manual")
        self.assertEqual(ordem, ["relatorio", "zip", ("checagem", "NVR")])

    def test_agente_do_mikrotik(self):
        from src.backup import tunel
        ordem = []
        with mock.patch("src.core.config.load_conf", return_value={}), \
                mock.patch("src.application.api_client.fetch_server_config", return_value=self.CFG), \
                mock.patch.object(tunel, "preparar_equipamentos", return_value=[_resultado(_camera("9", [0]))]), \
                mock.patch.object(tunel, "_enviar", side_effect=lambda *a: ordem.append("envio")), \
                mock.patch.object(rv, "agendar", side_effect=lambda c, e, r: ordem.append((e[0]["id"], r[0]["nome"]))):
            tunel.executar_backup_tunel("manual")
        self.assertEqual(ordem, ["envio", ("e1", "NVR 03")])


class TestDentroDoBackup(unittest.TestCase):
    def test_backup_faz_uma_repeticao_e_o_painel_duas(self):
        cameras = {"9": {"nome": "C9", "ip": "x", "online": True}}

        def rodadas(**kw):
            with mock.patch.object(factory, "buscar_cameras", return_value=(cameras, "NVR", None)), \
                    mock.patch.object(factory, "tem_gravacao_no_dia", return_value=None), \
                    mock.patch.object(factory, "tem_gravacao_entre", return_value=None), \
                    mock.patch.object(factory.time, "sleep") as dormir:
                factory.verificar_gravacao_nvr("10.0.0.1", "u", "p", "HIKVISION", **kw)
            return dormir.call_count

        self.assertEqual(rodadas(novas_verificacoes=factory.NOVAS_VERIFICACOES_BACKUP), 1)
        self.assertEqual(rodadas(), 2)

    def test_processar_nvr_pede_uma_repeticao_e_informa_o_tipo(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(backup_job, "verificar_gravacao_nvr", return_value=([{"nome": "c"}], "NVR")) as v, \
                mock.patch.object(backup_job, "coletar_telemetria_nvr", return_value=None):
            r = backup_job.processar_nvr({**EQ, "_somente_verificar": True}, None, Path(tmp))
        self.assertEqual(v.call_args.kwargs["novas_verificacoes"], factory.NOVAS_VERIFICACOES_BACKUP)
        self.assertEqual(r["_tipo_nvr"], "NVR")

    def test_motorola_sem_resposta_fica_com_dias_nao_verificados(self):
        with mock.patch.object(factory, "buscar_cameras",
                               return_value=({"{00000001-0}": {"nome": "M", "ip": "x", "online": True}}, "MOTOROLA", "s")), \
                mock.patch.object(factory, "buscar_datas_gravacao_motorola", return_value=([], False)):
            (cam,), _ = factory.verificar_gravacao_nvr("10.0.0.1", "u", "p", "MOTOROLA")
        self.assertEqual((cam["mapa"], len(cam["dias_nao_verificados"]), cam["status_gravacao"]),
                         ("?" * 15, 15, "NAO_VERIFICADO"))


if __name__ == "__main__":
    unittest.main()
