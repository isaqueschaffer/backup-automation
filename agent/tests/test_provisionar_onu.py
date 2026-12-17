"""Provisionamento de ONU (onu_task, agente 1.2.2): escolhe a lista da familia de CLI detectada no login, roda um
comando por vez, para no primeiro erro e nunca deixa a senha PPPoE sair no resultado."""
import sys
import unittest
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from src.olt import provisionar_onu as p


class SessaoFalsa:
    def __init__(self, respostas=None, sem_prompt=()):
        self.respostas = respostas or {}
        self.sem_prompt = set(sem_prompt)
        self.enviados = []
        self.chegou_prompt = True
        self.saiu = self.fechou = False

    def comando(self, cmd, limite_s=8, limpar=False):
        self.enviados.append((cmd, limite_s))
        self.chegou_prompt = cmd not in self.sem_prompt
        return self.respostas.get(cmd, "")

    def sair(self):
        self.saiu = True

    def fechar(self):
        self.fechou = True


def _task(senha="s3gr3d0"):
    return {
        "olt_ip": "10.0.0.1", "porta": 23, "usuario": "GEPON", "senha": "x", "enable": "y", "indice": "1/2/3",
        "comandos": {
            "classico": [["set whitelist phy_addr address FHTT00000001", 15], [f"set wancfg pppoe u {senha}", 15],
                         ["save", 120]],
            "config": [["whitelist add phy-id FHTT00000001", 15], ["save", 120]],
        },
        "mascarar": [senha],
    }


class TestProvisionarOnu(unittest.TestCase):
    def _rodar(self, familia, sessao, task=None):
        abrir = lambda ip, u, s, e, porta: (sessao, familia)  # noqa: E731
        return p.executar_provisionamento(task or _task(), abrir=abrir)

    def test_roda_a_lista_da_familia_e_mascara_a_senha(self):
        sessao = SessaoFalsa()
        r = self._rodar("classico", sessao)
        self.assertTrue(r["sucesso"])
        self.assertEqual(r["familia"], "classico")
        self.assertEqual([c for c, _ in sessao.enviados][0], "set whitelist phy_addr address FHTT00000001")
        self.assertEqual(sessao.enviados[-1], ("save", 120.0))
        self.assertNotIn("s3gr3d0", str(r))
        self.assertIn("****", r["saida"][1]["comando"])
        self.assertTrue(sessao.saiu and sessao.fechou)

        sessao = SessaoFalsa()
        r = self._rodar("config", sessao)
        self.assertTrue(r["sucesso"])
        self.assertEqual([c for c, _ in sessao.enviados], ["whitelist add phy-id FHTT00000001", "save"])

    def test_para_no_primeiro_erro(self):
        sessao = SessaoFalsa(respostas={"set wancfg pppoe u s3gr3d0": "Unknown command: s3gr3d0\n          ^"})
        r = self._rodar("classico", sessao)
        self.assertFalse(r["sucesso"])
        self.assertEqual(len(r["saida"]), 2)
        self.assertNotIn("save", [c for c, _ in sessao.enviados])
        self.assertIn("recusou", r["mensagem"])
        self.assertNotIn("s3gr3d0", str(r))

    def test_sem_prompt_e_erro(self):
        sessao = SessaoFalsa(sem_prompt={"whitelist add phy-id FHTT00000001"})
        r = self._rodar("config", sessao)
        self.assertFalse(r["sucesso"])
        self.assertIn("nao respondeu", r["mensagem"])

    def test_login_falhou(self):
        def abrir(*a):
            raise PermissionError("login recusado pela OLT")
        r = p.executar_provisionamento(_task(), abrir=abrir)
        self.assertFalse(r["sucesso"])
        self.assertIn("login", r["mensagem"])

    def test_comando_com_quebra_de_linha_e_descartado(self):
        task = _task()
        task["comandos"]["config"] = [["whitelist add\nreboot", 15], ["save", 999]]
        sessao = SessaoFalsa()
        self._rodar("config", sessao, task)
        self.assertEqual(sessao.enviados, [("save", 180.0)])

    def test_resposta_com_erro(self):
        self.assertTrue(p.resposta_com_erro("% Invalid input"))
        self.assertTrue(p.resposta_com_erro("set whitelist failed"))
        self.assertTrue(p.resposta_com_erro("the onu already exist"))
        self.assertFalse(p.resposta_com_erro("Command executes success."))
        self.assertFalse(p.resposta_com_erro("Trying save configuration to flash, please wait ......"))

    def test_envio_leva_nome_aplicado(self):
        from src.application import api_client
        enviados = []
        original = api_client._enviar_json
        api_client._enviar_json = lambda conf, rota, payload, *a: enviados.append(payload) or True
        try:
            api_client.send_resultado_provisionamento_onu({}, {"sucesso": True, "nome_aplicado": True})
            api_client.send_resultado_provisionamento_onu({}, {"sucesso": True})
        finally:
            api_client._enviar_json = original
        self.assertIs(enviados[0]["nome_aplicado"], True)
        self.assertNotIn("nome_aplicado", enviados[1])

    def test_atender_envia_o_resultado(self):
        enviados = []
        ok = p.atender_provisionamento_onu(_task(), {}, executar=lambda t: {"sucesso": True, "saida": []},
                                           enviar_resultado=lambda conf, r: enviados.append(r))
        self.assertTrue(ok)
        self.assertEqual(enviados, [{"sucesso": True, "saida": []}])

    def test_nome_gravado_depois_dos_comandos(self):
        chamadas = []
        task = {**_task(), "serial": "FHTT969EBFE8", "nome": "BLOCO 07 - AP 7201"}
        gravar = lambda serial, nome, banco: chamadas.append((serial, nome)) or (True, "nome gravado")  # noqa: E731
        r = p.executar_provisionamento(task, abrir=lambda *a: (SessaoFalsa(), "classico"), gravar=gravar)
        self.assertTrue(r["sucesso"] and r["nome_aplicado"])
        self.assertEqual(chamadas, [("FHTT969EBFE8", "BLOCO 07 - AP 7201")])

    def test_nome_nao_gravado_se_a_olt_recusou(self):
        chamadas = []
        task = {**_task(), "serial": "FHTT969EBFE8", "nome": "AP 1"}
        sessao = SessaoFalsa(respostas={"set whitelist phy_addr address FHTT00000001": "[Error -598]: Invalid"})
        r = p.executar_provisionamento(task, abrir=lambda *a: (sessao, "classico"),
                                       gravar=lambda *a: chamadas.append(a) or (True, ""))
        self.assertFalse(r["sucesso"])
        self.assertEqual(chamadas, [])
        self.assertIn("Nada foi aplicado", r["mensagem"])

    def test_renomear_nao_abre_telnet(self):
        def abrir(*a):
            raise AssertionError("RENOMEAR nao usa Telnet")
        task = {"acao": "RENOMEAR", "serial": "FHTT969EBFE8", "nome": "AP 1", "indice": "1/5/21"}
        r = p.executar_provisionamento(task, abrir=abrir, gravar=lambda *a: (False, "sem linha"))
        self.assertFalse(r["sucesso"])
        self.assertFalse(r["nome_aplicado"])
        self.assertIn("sem linha", r["mensagem"])


class _Cursor:
    def __init__(self, banco):
        self.banco, self.resultado = banco, []

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def execute(self, sql, args):
        self.banco.sqls.append((sql.split()[0], args))
        if sql.startswith("SELECT"):
            self.banco.selects += 1
            self.resultado = list(self.banco.linhas) if self.banco.selects >= self.banco.aparece_no else []
        else:
            self.banco.linhas = [(i, args[0]) for i, _ in self.banco.linhas]

    def fetchall(self):
        return self.resultado


class _BancoFalso:
    def __init__(self, linhas, aparece_no=1):
        self.linhas, self.aparece_no, self.selects, self.sqls, self.commits = linhas, aparece_no, 0, [], 0
        self.fechou = False

    def cursor(self):
        return _Cursor(self)

    def commit(self):
        self.commits += 1

    def close(self):
        self.fechou = True


class TestGravarNome(unittest.TestCase):
    def setUp(self):
        from src.olt import unm_nomes
        self.u = unm_nomes

    def test_atualiza_so_o_serial(self):
        banco = _BancoFalso([(196673694, "PON[5]-AN5506-04-FA[21]")])
        ok, msg = self.u.gravar_nome("FHTT969EBFE8", " BLOCO 07 -  AP 7201 ", conectar=lambda b, p: banco)
        self.assertTrue(ok, msg)
        self.assertEqual(banco.sqls[1], ("UPDATE", ("BLOCO 07 - AP 7201", "fhtt969ebfe8")))
        self.assertTrue(banco.fechou)

    def test_espera_a_linha_aparecer(self):
        banco, relogio = _BancoFalso([(1, "PON[1]-X[1]")], aparece_no=3), [0.0]
        def dormir(s):
            relogio[0] += s
        ok, _ = self.u.gravar_nome("FHTT00000001", "AP", conectar=lambda b, p: banco, dormir=dormir,
                                   relogio=lambda: relogio[0])
        self.assertTrue(ok)
        self.assertEqual(banco.selects, 3)

    def test_desiste_sem_a_linha(self):
        banco, relogio = _BancoFalso([], aparece_no=1), [0.0]
        def dormir(s):
            relogio[0] += s
        ok, msg = self.u.gravar_nome("FHTT00000001", "AP", espera_s=9, conectar=lambda b, p: banco, dormir=dormir,
                                     relogio=lambda: relogio[0])
        self.assertFalse(ok)
        self.assertIn("nao apareceu", msg)
        self.assertFalse(any(s == "UPDATE" for s, _ in banco.sqls))

    def test_nome_invalido(self):
        for nome in ("com\x01controle", "x" * 65, "   "):
            self.assertEqual(self.u.gravar_nome("FHTT00000001", nome, conectar=lambda b, p: None),
                             (False, "serial ou nome invalido"))

if __name__ == "__main__":
    unittest.main()
