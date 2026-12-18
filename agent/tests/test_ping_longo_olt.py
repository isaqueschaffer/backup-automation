"""1.1.82: ping emendado quando o servidor segura o ping, e leitura das OLTs de 30 s em 30 s (intervalo que se
ajusta à OLT lenta, prioridade da leitura pedida e nomes guardados)."""
import threading
import time
import unittest
import uuid
from unittest import mock

from src.application import status_olt
from src.application.api_client import PING_INTERVALO_S, PING_LONGO_MIN_S, espera_ate_o_proximo_ping


def _olt(nome="OLT"):
    return {"id": str(uuid.uuid4()), "name": nome, "tipo": "OLT", "active": True, "ip": "10.0.0.1",
            "username": "u", "password": "p", "fabricante": "huawei"}


class TestCadenciaDoPing(unittest.TestCase):
    def test_servidor_com_ping_longo_emenda(self):
        self.assertEqual(espera_ate_o_proximo_ping(100.0, {"ping_longo": True}, 100.5), PING_LONGO_MIN_S - 0.5)
        self.assertEqual(espera_ate_o_proximo_ping(100.0, {"ping_longo": True}, 114.0), 0.0)

    def test_servidor_antigo_ou_falha_mantem_15_s(self):
        self.assertEqual(espera_ate_o_proximo_ping(100.0, {"status": "ok"}, 106.0), PING_INTERVALO_S - 6)
        self.assertEqual(espera_ate_o_proximo_ping(100.0, None, 101.0), PING_INTERVALO_S - 1)


class TestIntervaloDaOlt(unittest.TestCase):
    def test_proxima_espera(self):
        self.assertEqual(status_olt.proxima_espera(3, True), 30)
        self.assertEqual(status_olt.proxima_espera(35, True), 70)
        self.assertEqual(status_olt.proxima_espera(400, True), 300)
        self.assertEqual(status_olt.proxima_espera(0, False), 300)

    def test_periodica_pula_equipamento_lido_ha_pouco(self):
        eq = _olt()
        chamadas = []
        fake = lambda *a: chamadas.append(a) or {"ip": a[0], "onus": []}  # noqa: E731
        status_olt.coletar_status_olts([eq], coletar_huawei=fake)  # leitura pedida (teste de conexão)
        self.assertEqual(status_olt.coletar_status_olts([eq], coletar_huawei=fake, periodico=True), [])
        self.assertEqual(len(chamadas), 1)
        # Passado o intervalo, a periódica lê
        r = status_olt.coletar_status_olts([eq], coletar_huawei=fake, periodico=True,
                                           agora=lambda: time.monotonic() + status_olt.INTERVALO_OLT_S + 1)
        self.assertEqual(len(chamadas), 2)
        self.assertIn("duracao_s", r[0]["olts"][0])

    def test_pedido_durante_leitura_usa_o_resultado_dela(self):
        eq = _olt()
        liberar, comecou = threading.Event(), threading.Event()
        chamadas = []

        def lenta(*a):
            chamadas.append(a)
            comecou.set()
            liberar.wait(5)
            return {"ip": a[0], "onus": [{"serial": "X"}]}

        periodica = threading.Thread(target=status_olt.coletar_status_olts, args=([eq],),
                                     kwargs={"coletar_huawei": lenta, "periodico": True})
        periodica.start()
        comecou.wait(5)
        resultado = []
        pedido = threading.Thread(target=lambda: resultado.extend(
            status_olt.coletar_status_olts([eq], coletar_huawei=lenta)))
        pedido.start()
        time.sleep(0.2)
        liberar.set()
        periodica.join(5)
        pedido.join(5)
        self.assertEqual(len(chamadas), 1)  # não logou de novo na OLT
        self.assertEqual(resultado[0]["olts"][0]["onus"], [{"serial": "X"}])

    def test_nomes_guardados_so_na_periodica(self):
        cfg = {"nomes_db_host": f"h-{uuid.uuid4()}"}
        with mock.patch("src.olt.unm_nomes.consultar_nomes", return_value=({"S": "N"}, [])) as consultar:
            self.assertEqual(status_olt._nomes(cfg, None, usar_cache=True), ({"S": "N"}, []))
            self.assertEqual(status_olt._nomes(cfg, None, usar_cache=True), ({"S": "N"}, []))
            self.assertEqual(consultar.call_count, 1)
            status_olt._nomes(cfg, None, usar_cache=False)
            self.assertEqual(consultar.call_count, 2)

    def test_cadastro_guardado(self):
        relogio = [0.0]
        buscar = mock.Mock(return_value=[1])
        cadastro = status_olt.CadastroGuardado(buscar, validade_s=120, relogio=lambda: relogio[0])
        cadastro()
        relogio[0] = 60
        cadastro()
        self.assertEqual(buscar.call_count, 1)
        relogio[0] = 121
        cadastro()
        self.assertEqual(buscar.call_count, 2)

    def test_ciclo_periodico(self):
        enviados = []
        relogio = iter([0.0, 40.0])
        espera = status_olt.ciclo_periodico(lambda: [_olt()], enviados.append, relogio=lambda: next(relogio),
                                            coletar=lambda eqs, periodico: [{"nome": "OLT"}])
        self.assertEqual(espera, 80)
        self.assertEqual(enviados, [[{"nome": "OLT"}]])
        self.assertEqual(status_olt.ciclo_periodico(lambda: [], enviados.append, coletar=lambda e, periodico: []),
                         status_olt.INTERVALO_SEM_OLT_S)


if __name__ == "__main__":
    unittest.main()
