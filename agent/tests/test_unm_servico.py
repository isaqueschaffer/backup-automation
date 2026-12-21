"""Reinicio dos servicos da UNM2000 depois de gravar o nome da ONU (agente 1.2.5)."""
import sys
import unittest
from unittest import mock
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from src.olt import provisionar_onu as p
from src.olt import unm_servico as u


class _Servico:
    def __init__(self, nome, exibicao="", binpath="", status="running", partida="automatic"):
        self.info = {"name": nome, "display_name": exibicao, "binpath": binpath, "status": status,
                     "start_type": partida}

    def as_dict(self):
        return self.info


def _lista(*servicos):
    return lambda: list(servicos)


class TestServicosUnm(unittest.TestCase):
    def test_acha_pelo_nome_exibicao_ou_caminho_e_exclui_mysql(self):
        achados = u.servicos_unm(_lista(
            _Servico("UNMServer", "UNM2000 Server"),
            _Servico("fhdaemon", "Daemon", binpath=r"D:\unm2000\bin\daemon.exe"),
            _Servico("UNM2000_MySQL", "MySQL da UNM2000"),
            _Servico("TrilanAgentNVR", "Trilan", binpath=r"C:\Program Files\unm-nada\x.exe"),
            _Servico("Spooler", "Spooler de impressao", binpath=r"C:\Windows\spoolsv.exe"),
            _Servico("FileZilla Server", binpath=r"D:\unm2000\FileZilla\FileZilla Server.exe"),
            _Servico("Tomcat9", "Apache Tomcat", binpath=r"D:\unm2000\tomcat\bin\tomcat9.exe"),
        ))
        self.assertEqual([s["nome"] for s in achados], ["UNMServer", "fhdaemon"])

    def test_os_servicos_da_surfland_cabem_no_limite(self):
        nomes = ["icegridregistry.UnmBusIceGrid", "FileZilla Server", "icegridnode.UnmBusIceGrid.PasRpcNode1",
                 "icegridnode.UnmBusIceGrid.UnmRpcNode1", "Tomcat9", "UNMCMAgent", "UNMCMService", "UnmServiceMonitor"]
        chamadas = []
        ok, msg = u.reiniciar_unm2000(_lista(*[_Servico(n, binpath=r"D:\unm2000\x.exe") for n in nomes]),
                                      executar=lambda a, n, l: chamadas.append((a, n)) or (True, ""),
                                      em_segundo_plano=False)
        self.assertTrue(ok, msg)
        parados = [n for a, n in chamadas if a == "stop"]
        self.assertEqual(len(parados), 6)
        self.assertNotIn("Tomcat9", parados)
        self.assertNotIn("FileZilla Server", parados)
        subidos = [n for a, n in chamadas if a == "start"]
        self.assertEqual(subidos[0], "icegridregistry.UnmBusIceGrid")
        self.assertEqual(parados[-1], "icegridregistry.UnmBusIceGrid")

    def test_lista_exata_do_servidor(self):
        chamadas = []
        ok, _ = u.reiniciar_unm2000(_lista(_Servico("UnmServiceMonitor"), _Servico("Outro")),
                                    executar=lambda a, n, l: chamadas.append((a, n)) or (True, ""),
                                    em_segundo_plano=False, nomes=["unmservicemonitor", "Outro"])
        self.assertTrue(ok)
        self.assertEqual([n for a, n in chamadas if a == "stop"], ["UnmServiceMonitor", "Outro"])

    def test_para_os_em_execucao_e_sobe_tambem_os_parados(self):
        chamadas = []
        ok, msg = u.reiniciar_unm2000(
            _lista(_Servico("A unm"), _Servico("B unm"), _Servico("C unm", status="stopped"),
                   _Servico("D unm", status="stopped", partida="disabled")),
            executar=lambda acao, nome, limite: chamadas.append((acao, nome)) or (True, ""),
            em_segundo_plano=False)
        self.assertTrue(ok)
        self.assertEqual(chamadas, [("stop", "A unm"), ("stop", "B unm"), ("start", "B unm"), ("start", "A unm"),
                                    ("start", "C unm")])
        self.assertIn("A unm, B unm", msg)
        self.assertIn("parados que vao subir: C unm", msg)

    def test_smurfs_unmbus_e_cmagent_parados_sobem(self):
        """Smurfs, 21/12/2026: UnmBus (registro) e UNMCMAgent ja estavam parados e ficaram fora do reinicio."""
        servicos = [_Servico("UnmBus", status="stopped"), _Servico("icegridnode.UnmBusIceGrid.PasRpcNode1"),
                    _Servico("icegridnode.UnmBusIceGrid.UnmRpcNode1"), _Servico("UNMCMService"),
                    _Servico("UNMCMAgent", status="stopped"), _Servico("UnmServiceMonitor")]
        chamadas = []
        ok, _ = u.reiniciar_unm2000(_lista(*servicos), em_segundo_plano=False,
                                    executar=lambda a, n, l: chamadas.append((a, n)) or (True, ""))
        self.assertTrue(ok)
        subidos = [n for a, n in chamadas if a == "start"]
        self.assertEqual(subidos[0], "UnmBus")
        self.assertIn("UNMCMAgent", subidos)
        self.assertNotIn("UnmBus", [n for a, n in chamadas if a == "stop"])

    def test_so_parados_tambem_sobem(self):
        chamadas = []
        ok, _ = u.reiniciar_unm2000(_lista(_Servico("X unm", status="stopped")), em_segundo_plano=False,
                                    executar=lambda a, n, l: chamadas.append((a, n)) or (True, ""))
        self.assertTrue(ok)
        self.assertEqual(chamadas, [("start", "X unm")])

    def test_sem_servico_ou_com_muitos_nao_reinicia(self):
        nunca = lambda *a: self.fail("nao devia reiniciar")  # noqa: E731
        ok, msg = u.reiniciar_unm2000(_lista(_Servico("Spooler")), executar=nunca, em_segundo_plano=False)
        self.assertFalse(ok)
        self.assertIn("nenhum", msg)
        muitos = [_Servico(f"unm{i}") for i in range(u.MAX_SERVICOS + 1)]
        ok, msg = u.reiniciar_unm2000(_lista(*muitos), executar=nunca, em_segundo_plano=False)
        self.assertFalse(ok)
        self.assertIn("nada reiniciado", msg)


class TestReinicioNaTarefa(unittest.TestCase):
    def test_renomear_reinicia_so_com_a_opcao_e_nome_gravado(self):
        chamadas = []
        reiniciar = lambda: chamadas.append(1) or (True, "reinicio disparado")  # noqa: E731
        base = {"acao": "RENOMEAR", "serial": "FHTT00000001", "nome": "AP 1", "indice": "1/1/1"}
        r = p.executar_provisionamento({**base, "reiniciar_unm2000": True}, gravar=lambda *a: (True, "ok"),
                                       reiniciar=reiniciar)
        self.assertTrue(r["sucesso"])
        self.assertIn("UNM2000: reinicio disparado", r["mensagem"])
        p.executar_provisionamento(base, gravar=lambda *a: (True, "ok"), reiniciar=reiniciar)
        p.executar_provisionamento({**base, "reiniciar_unm2000": True}, gravar=lambda *a: (False, "x"),
                                   reiniciar=reiniciar)
        self.assertEqual(chamadas, [1])

    def test_falha_no_reinicio_nao_desfaz_o_nome(self):
        task = {"acao": "RENOMEAR", "serial": "FHTT00000001", "nome": "AP 1", "reiniciar_unm2000": True}
        r = p.executar_provisionamento(task, gravar=lambda *a: (True, "ok"), reiniciar=lambda: (False, "nenhum"))
        self.assertTrue(r["sucesso"] and r["nome_aplicado"])
        self.assertIn("NAO reiniciada", r["mensagem"])

    def test_reinicio_avulso_sem_telnet_nem_nome(self):
        """Botao do super admin (1.2.9): so reinicia; nao abre Telnet nem grava nome."""
        def abrir(*_a, **_k):
            raise AssertionError("nao deve abrir Telnet")

        def gravar(*_a):
            raise AssertionError("nao deve gravar nome")

        task = {"acao": "REINICIAR_UNM2000"}
        r = p.executar_provisionamento(task, abrir=abrir, gravar=gravar, reiniciar=lambda: (True, "reinicio disparado"))
        self.assertTrue(r["sucesso"])
        self.assertIsNone(r["nome_aplicado"])
        self.assertEqual(r["mensagem"], "UNM2000: reinicio disparado.")
        r = p.executar_provisionamento(task, abrir=abrir, gravar=gravar, reiniciar=lambda: (False, "nenhum servico"))
        self.assertFalse(r["sucesso"])
        self.assertIn("NAO reiniciada: nenhum servico", r["mensagem"])


if __name__ == "__main__":
    unittest.main()


class TestEsperaDoReinicio(unittest.TestCase):
    """Surfland, 18/12/2026: o UnmNode demorou a parar e a partida falhou com "starting or stopping"."""

    def _simular(self, demora_parar, falhas_partida=0):
        estados = {"UnmNode": "running"}
        relogio = [0.0]
        parou_em = {}
        partidas = []

        def executar(acao, nome, limite):
            if acao == "stop":
                estados[nome] = "stop_pending"
                parou_em[nome] = relogio[0] + demora_parar
                return False, "could not be stopped"
            partidas.append(relogio[0])
            if estados[nome] != "stopped":
                return False, "The service is starting or stopping."
            if len(partidas) <= falhas_partida:
                return False, "could not be started"
            estados[nome] = "running"
            return True, "started"

        def estado(nome):
            if estados[nome] == "stop_pending" and relogio[0] >= parou_em[nome]:
                estados[nome] = "stopped"
            return estados[nome]

        def dormir(s):
            relogio[0] += s

        falhas = u._reiniciar(["UnmNode"], executar, estado, dormir, lambda: relogio[0])
        return falhas, partidas, parou_em

    def test_espera_parar_antes_de_subir(self):
        falhas, partidas, parou_em = self._simular(demora_parar=60)
        self.assertEqual(falhas, [])
        self.assertGreaterEqual(partidas[0], parou_em["UnmNode"])

    def test_tenta_de_novo_quando_a_partida_falha(self):
        falhas, partidas, _ = self._simular(demora_parar=0, falhas_partida=2)
        self.assertEqual(falhas, [])
        self.assertEqual(len(partidas), 3)

    def test_avisa_quando_nao_sobe(self):
        with self.assertLogs(level="ERROR"):
            falhas, partidas, _ = self._simular(demora_parar=0, falhas_partida=5)
        self.assertEqual(falhas, ["UnmNode"])
        self.assertEqual(len(partidas), u.TENTATIVAS_SUBIR)



BINPATH_TRILAN = (r'"D:\unm2000\platform\thirdparty\win32_vc9_x86\bin\icegridregistry.exe" --service '
                  r'icegridregistry.UnmBusIceGrid --Ice.Config="D:\unm2000\server\etc\ice\defaultgrid\registry.UnmBusIceGrid"')
CONFIG_TRILAN = """IceGrid.InstanceName=UnmBusIceGrid
IceGrid.Registry.Client.Endpoints=tcp -h 192.168.91.6 -p 52001
IceGrid.Registry.Server.Endpoints=tcp -h 192.168.91.6 -p 52002
IceGrid.Registry.Internal.Endpoints=tcp -h 192.168.91.6 -p 52003
#IceModify.NAT=10.82.1.223->192.168.123.11
IceModify.PublishedBlackIPs=10.10.10.10|168.168.168.168
"""


class TestDiagnosticoRegistro(unittest.TestCase):
    """TRILAN SERVER OLT, 21/12/2026: placa das OLTs sem link, IP 192.168.91.6 sumiu, UnmBus com erro 1."""

    def _ler(self, caminho):
        self.assertEqual(caminho, r"D:\unm2000\server\etc\ice\defaultgrid\registry.UnmBusIceGrid")
        return CONFIG_TRILAN

    def test_le_os_ips_dos_endpoints(self):
        self.assertEqual(u.ips_do_registro(BINPATH_TRILAN, self._ler), ["192.168.91.6"])

    def test_ip_sumiu_com_placa_sem_link(self):
        msg = u.diagnosticar_registro(BINPATH_TRILAN, self._ler,
                                      lambda: ({"192.168.75.27", "127.0.0.1"}, ["PLACA UNM2000"]))
        self.assertIn("192.168.91.6", msg)
        self.assertIn("PLACA UNM2000", msg)

    def test_ip_presente_nao_acusa(self):
        self.assertIsNone(u.diagnosticar_registro(BINPATH_TRILAN, self._ler,
                                                  lambda: ({"192.168.91.6", "192.168.75.27"}, [])))

    def test_sem_config_nao_acusa(self):
        self.assertIsNone(u.diagnosticar_registro("icegridregistry.exe --service x", self._ler, lambda: (set(), [])))

    def test_reinicio_registra_a_causa_quando_o_registro_nao_sobe(self):
        servicos = [_Servico("icegridregistry.UnmBusIceGrid", status="stopped", binpath=BINPATH_TRILAN)]
        with mock.patch.object(u, "diagnosticar_registro", return_value="o UnmBus escuta no IP 192.168.91.6") as diag, \
                mock.patch.object(u, "_reiniciar", return_value=["icegridregistry.UnmBusIceGrid"]), \
                self.assertLogs(level="ERROR") as logs:
            u.reiniciar_unm2000(_lista(*servicos), em_segundo_plano=False, executar=lambda a, n, l: (False, ""))
        diag.assert_called_once_with(BINPATH_TRILAN)
        self.assertTrue(any("Provavel causa" in m and "192.168.91.6" in m for m in logs.output))
