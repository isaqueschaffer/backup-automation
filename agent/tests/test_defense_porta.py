import unittest
from unittest.mock import patch

from src.vms import defense, defense_alarmes, defense_porta as dp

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

    def _alarmes(self):
        for nome, valor in (("responde_alarmes", lambda ip, porta, timeout=4: porta in self.abertas),
                            ("portas_dos_alarmes", lambda: [3002])):
            p = patch.object(dp, nome, valor)
            p.start()
            self.addCleanup(p.stop)

    def _consultar(self, usadas):
        def consultar(ip, usuario, senha, porta):
            usadas.append(porta)
            if porta != 3002:
                raise ValueError("sem conexão")
            return {"alarmes": [], "incendio": []}
        return consultar

    def test_alarmes_acha_a_porta_nova(self):
        self._alarmes()
        self.abertas = {3002}
        usadas = []
        for _ in range(2):
            res = defense_alarmes.coletar_alarmes_equipamento(EQ, self._consultar(usadas))
        self.assertEqual(usadas, [3001, 3002, 3002])
        self.assertNotIn("erro", res)
        self.assertEqual(dp.porta_em_uso("127.0.0.1", 3001, "alarmes"), 3002)
        self.assertEqual(dp.porta_em_uso("127.0.0.1", 3001), 3001)  # não mistura com a API

    def test_alarmes_porta_certa_nao_repete_o_login(self):
        self._alarmes()
        self.abertas = {3001, 3002}
        usadas = []
        res = defense_alarmes.coletar_alarmes_equipamento(EQ, self._consultar(usadas))
        self.assertEqual(usadas, [3001])
        self.assertIn("erro", res)


if __name__ == "__main__":
    unittest.main()
