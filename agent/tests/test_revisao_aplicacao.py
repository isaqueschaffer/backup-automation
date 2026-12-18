"""Testes da revisão de src/application, src/core e src/utils (bugs corrigidos e helpers novos)."""
import logging
import os
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.application import log_remoto  # noqa: E402
from src.application.teste_conexao import executar_teste_conexao  # noqa: E402
from src.core.config import equipamentos_do_config  # noqa: E402
from src.utils.xml_parser import limpar_xml  # noqa: E402


class TestPastaSmbSemUsuario(unittest.TestCase):
    """Bug: `_pasta` usava `os.environ` sem importar `os`; pasta SMB sem usuário no cadastro dava NameError."""

    def test_pasta_smb_sem_usuario_nem_senha(self):
        alvo = SimpleNamespace(unc_path=r"\\servidor\backups")
        storage = mock.Mock()
        storage.test_connection.return_value = (True, "ok", 3)
        task = {"task_id": "t1", "tipo": "DIGIFORT", "name": "Digifort", "ip": "",
                "config_extra": {"pasta_origem": r"\\servidor\backups", "smb_host": "servidor"}}
        with mock.patch("src.backup.smb_storage.is_smb_path", return_value=True), \
                mock.patch("src.backup.smb_storage.parse_smb_target", return_value=alvo) as parse, \
                mock.patch("src.backup.smb_storage.SmbStorage", return_value=storage), \
                mock.patch("src.backup.smb_ssh_provisioner.usa_provisionamento_ssh", return_value=False), \
                mock.patch.dict(os.environ, {"TRILAN_SMB_USER": "u_env", "TRILAN_SMB_PASSWORD": "s_env"}):
            r = executar_teste_conexao(task, {}, lambda estado: None)
        self.assertTrue(r["ok"], r)
        self.assertEqual(parse.call_args.kwargs["user"], "u_env")
        self.assertEqual(parse.call_args.kwargs["password"], "s_env")


class TestFilaLogRemotoCheia(unittest.TestCase):
    """Bug: com a fila cheia durante o envio, o deque descartava os enviados mais antigos e os demais enviados
    ficavam na fila (iam de novo, duplicados)."""

    def setUp(self):
        self._anterior = log_remoto._instancia
        log_remoto._instancia = log_remoto.ManipuladorLogRemoto()

    def tearDown(self):
        log_remoto._instancia = self._anterior

    def _item(self, n):
        return {"nivel": "INFO", "mensagem": f"m{n}", "equipamento": None, "detalhe": True, "_t": 0.0}

    def test_enviados_nao_voltam_quando_a_fila_transborda(self):
        fila = log_remoto._instancia.fila
        for n in range(log_remoto.MAX_FILA):
            fila.append(self._item(n))

        def enviar(conf, logs):
            # Durante o envio chegam linhas novas: o deque cheio descarta as 10 mais antigas (já em envio)
            for n in range(10):
                fila.append(self._item(f"novo{n}"))
            return True

        with mock.patch("src.application.api_client.send_logs", side_effect=enviar):
            self.assertEqual(log_remoto.enviar_pendentes({}), log_remoto.MAX_POR_ENVIO)
        mensagens = [i["mensagem"] for i in fila]
        self.assertEqual(mensagens[0], f"m{log_remoto.MAX_POR_ENVIO}")
        # 10 enviados saíram pelo transbordo e os outros 90 saíram depois do envio; as 10 novas ficam no fim
        self.assertEqual(len(fila), log_remoto.MAX_FILA - (log_remoto.MAX_POR_ENVIO - 10))
        self.assertEqual(mensagens[-1], "mnovo9")

    def test_envio_normal_remove_so_os_enviados(self):
        fila = log_remoto._instancia.fila
        for n in range(5):
            fila.append(self._item(n))
        with mock.patch("src.application.api_client.send_logs", return_value=True):
            self.assertEqual(log_remoto.enviar_pendentes({}), 5)
        self.assertEqual(len(fila), 0)

    def test_falha_no_envio_mantem_a_fila(self):
        fila = log_remoto._instancia.fila
        for n in range(3):
            fila.append(self._item(n))
        with mock.patch("src.application.api_client.send_logs", return_value=False):
            self.assertEqual(log_remoto.enviar_pendentes({}), 0)
        self.assertEqual(len(fila), 3)


class TestOcultarSenha(unittest.TestCase):
    def test_troca_e_corta(self):
        self.assertEqual(log_remoto.ocultar_senha("erro abc123 aqui", "abc123"), "erro *** aqui")
        self.assertEqual(log_remoto.ocultar_senha("ab", "ab"), "ab")  # senha curta demais não é trocada
        self.assertEqual(len(log_remoto.ocultar_senha("x" * 1000, "")), 700)


class TestEquipamentosDoConfig(unittest.TestCase):
    def test_campo_novo_legado_e_vazio(self):
        self.assertEqual(equipamentos_do_config({"equipamentos": [1], "nvrs": [2]}), [1])
        self.assertEqual(equipamentos_do_config({"equipamentos": [], "nvrs": [2]}), [2])
        self.assertEqual(equipamentos_do_config({}), [])
        self.assertEqual(equipamentos_do_config(None), [])


class TestLimparXml(unittest.TestCase):
    def test_remove_so_caracteres_invalidos(self):
        bruto = "<a>ok\x00\x01\x1f\t\n\r fim \ud7ff\ue000\ufffd\U0001f600</a>".encode("utf-8", "surrogatepass")
        self.assertEqual(limpar_xml(bruto), "<a>ok\t\n\r fim \ud7ff\ue000\ufffd\U0001f600</a>")


if __name__ == "__main__":
    logging.disable(logging.CRITICAL)
    unittest.main()
