import unittest
from unittest.mock import patch

from src.vms import defense, defense_porta as dp

EQ = {"ip": "127.0.0.1", "username": "system", "password": "x", "config_extra": {"porta_api": 4433}}


class TestDefensePorta(unittest.TestCase):
    def setUp(self):
        dp._descobertas.clear()
        self.abertas = {3344}
        p = patch.object(dp, "responde_api", lambda ip, porta, timeout=4: porta in self.abertas)
        q = patch.object(dp, "portas_do_defense", lambda: [80, 3344])
        for x in (p, q):
            x.start()
            self.addCleanup(x.stop)

    def test_acha_a_porta_nova_e_lembra(self):
        self.assertEqual(dp.outra_porta("127.0.0.1", 4433, 4433), 3344)
        self.assertEqual(dp.porta_em_uso("127.0.0.1", 4433), 3344)

    def test_porta_certa_nao_muda(self):
        self.abertas = {4433, 3344}
        self.assertIsNone(dp.outra_porta("127.0.0.1", 4433, 4433))

    def test_servidor_remoto_nao_e_varrido(self):
        self.assertIsNone(dp.outra_porta("203.0.113.9", 4433, 4433))

    def test_volta_para_a_cadastrada(self):
        dp.outra_porta("127.0.0.1", 4433, 4433)
        self.abertas = {4433}
        self.assertEqual(dp.outra_porta("127.0.0.1", 3344, 4433), 4433)
        self.assertEqual(dp.porta_em_uso("127.0.0.1", 4433), 4433)

    def test_consulta_refeita_na_porta_nova(self):
        usadas = []

        def api(**kw):
            usadas.append(kw["porta_api"])
            return ({"cam": True}, [], {}) if kw["porta_api"] == 3344 else ({}, [], {})

        with patch.object(defense, "consultar_status_cameras_defense_api", api):
            self.assertTrue(defense._consultar_api_defense(EQ)[0])
            defense._consultar_api_defense(EQ)
        self.assertEqual(usadas, [4433, 3344, 3344])

    def test_senha_errada_nao_repete_o_login(self):
        self.abertas = {4433}
        usadas = []

        def api(**kw):
            usadas.append(kw["porta_api"])
            return {}, [], {}

        with patch.object(defense, "consultar_status_cameras_defense_api", api):
            defense._consultar_api_defense(EQ)
        self.assertEqual(usadas, [4433])


if __name__ == "__main__":
    unittest.main()
