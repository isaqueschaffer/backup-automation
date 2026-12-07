import base64
import unittest
from unittest.mock import patch

from Crypto.Cipher import AES, PKCS1_v1_5
from Crypto.PublicKey import RSA
from Crypto.Util.Padding import pad

from src.vms import defense_senhas as ds

CHAVE, VETOR = b"k" * 32, b"v" * 16


def _login():
    """Resposta do login como o Defense manda: chave e vetor cifrados com a chave pública do agente."""
    cifra = PKCS1_v1_5.new(RSA.import_key(base64.b64decode(ds.chave_publica())))
    return {"secretKey": base64.b64encode(cifra.encrypt(CHAVE)).decode(),
            "secretVector": base64.b64encode(cifra.encrypt(VETOR)).decode()}


def _dev(ip, senha, usuario="admin"):
    cifrada = AES.new(CHAVE, AES.MODE_CBC, VETOR).encrypt(pad(senha.encode(), 16)).hex()
    return {"deviceIp": ip, "userName": usuario, "password": cifrada}


class TestSenhasDefense(unittest.TestCase):
    def setUp(self):
        ds._senhas.clear()
        ds._recusadas.clear()
        self.usadas = []

    def _testar(self, sucesso=True, erro=None):
        def testar(task):
            self.usadas.append((task["username"], task["password"]))
            return {"success": sucesso, "error_message": erro}
        return testar

    def _rodar(self, **kw):
        ds.testar_com_senha_do_defense({"ip": "10.0.0.1", "username": "u", "password": "galeria"}, self._testar(**kw))

    def test_usa_a_senha_do_defense(self):
        self.assertEqual(ds.guardar_senhas(_login(), [_dev("10.0.0.1", "do-defense", "op")]), 1)
        self._rodar()
        self.assertEqual(self.usadas, [("op", "do-defense")])

    def test_sem_senha_do_defense_usa_a_da_galeria(self):
        self._rodar()
        self.assertEqual(self.usadas, [("u", "galeria")])

    def test_recusada_nao_se_repete(self):
        ds.guardar_senhas(_login(), [_dev("10.0.0.1", "velha")])
        self._rodar(sucesso=False, erro="Usuário ou senha RTSP recusados pela câmera")
        self._rodar()
        self.assertEqual(self.usadas, [("admin", "velha"), ("u", "galeria")])

    def test_falha_de_rede_nao_descarta_a_senha(self):
        ds.guardar_senhas(_login(), [_dev("10.0.0.1", "certa")])
        self._rodar(sucesso=False, erro="Porta RTSP 554 inacessível")
        self._rodar()
        self.assertEqual(self.usadas, [("admin", "certa"), ("admin", "certa")])

    def test_ip_com_acessos_diferentes_fica_de_fora(self):
        ds.guardar_senhas(_login(), [_dev("10.0.0.1", "a"), _dev("10.0.0.1", "b")])
        self._rodar()
        self.assertEqual(self.usadas, [("u", "galeria")])

    def test_sem_chave_ou_resposta_estranha_nao_levanta(self):
        self.assertEqual(ds.guardar_senhas({}, [_dev("10.0.0.1", "a")]), 0)
        self.assertEqual(ds.guardar_senhas({"secretKey": "lixo", "secretVector": "lixo"}, []), 0)
        self.assertEqual(ds.guardar_senhas(None, []), 0)

    def test_senhas_nao_vao_para_o_log(self):
        with patch("src.vms.defense_senhas.logging") as log:
            ds.guardar_senhas(_login(), [_dev("10.0.0.1", "segredo-x"), {"deviceIp": "10.0.0.2", "password": "zz"}])
        self.assertNotIn("segredo-x", str(log.mock_calls))


if __name__ == "__main__":
    unittest.main()
