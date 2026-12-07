"""Tarefa de vigia: religa o serviço parado sem pedido (CFTV 03 - Navarro, 06/12/2026, partida falhou após queda de
energia), e não religa quando a parada foi pedida, há atualização em andamento ou o Windows acabou de ligar."""
import os
import subprocess
import sys
import tempfile
import time
import unittest
import xml.dom.minidom
from pathlib import Path
from unittest import mock

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from src.application import vigia


@unittest.skipUnless(os.name == "nt", "o script é PowerShell do Windows")
class TestScriptVigia(unittest.TestCase):
    """Roda o script de verdade, com os comandos do Windows substituídos por funções."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.raiz = Path(tmp.name)
        self.dir = self.raiz / "Trilan NVR Backup Agent"
        (self.dir / "logs").mkdir(parents=True)
        self.script = self.raiz / "vigia.ps1"
        self.script.write_text(vigia.SCRIPT_VIGIA, encoding="utf-8-sig")

    def _iniciou(self, status="Stopped", min_desde_boot=60, modo="Auto") -> bool:
        iniciado = self.raiz / "iniciado"
        comando = (
            f"function Get-Service {{ param($Name, $ErrorAction) [pscustomobject]@{{Status='{status}'}} }}; "
            "function Get-CimInstance { param($ClassName, $Filter) "
            f"if ($ClassName -eq 'Win32_Service') {{ [pscustomobject]@{{StartMode='{modo}'}} }} "
            f"else {{ [pscustomobject]@{{LastBootUpTime=(Get-Date).AddMinutes(-{min_desde_boot})}} }} }}; "
            f"function Start-Service {{ param($Name) Set-Content -Path '{iniciado}' -Value ok }}; "
            f". '{self.script}'"
        )
        res = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                              "-Command", comando], capture_output=True, timeout=60,
                             env={**os.environ, "ProgramData": str(self.raiz)})
        self.assertEqual(res.stderr, b"", res.stderr.decode("cp850", errors="replace"))
        return iniciado.exists()

    def _marca(self, nome, minutos_atras=0):
        p = self.dir / nome
        p.write_text("")
        quando = time.time() - minutos_atras * 60
        os.utime(p, (quando, quando))

    def test_servico_parado_sem_pedido_e_iniciado_e_registrado(self):
        self.assertTrue(self._iniciou())
        self.assertIn("iniciado pela tarefa de vigia", (self.dir / "logs" / "vigia.log").read_text(encoding="utf-8-sig"))

    def test_servico_rodando_ou_iniciando_fica_como_esta(self):
        self.assertFalse(self._iniciou(status="Running"))
        self.assertFalse(self._iniciou(status="StartPending"))

    def test_parada_a_pedido_depois_do_boot_e_respeitada(self):
        self._marca(vigia.MARCA_PARADO, minutos_atras=10)
        self.assertFalse(self._iniciou(min_desde_boot=60))

    def test_parada_pedida_antes_do_boot_nao_vale_mais(self):
        self._marca(vigia.MARCA_PARADO, minutos_atras=120)
        self.assertTrue(self._iniciou(min_desde_boot=60))

    def test_atualizacao_em_andamento_e_respeitada_mas_nao_para_sempre(self):
        self._marca(vigia.MARCA_ATUALIZANDO, minutos_atras=2)
        self.assertFalse(self._iniciou())
        self._marca(vigia.MARCA_ATUALIZANDO, minutos_atras=40)
        self.assertTrue(self._iniciou())

    def test_logo_apos_o_boot_ou_desabilitado_nao_mexe(self):
        self.assertFalse(self._iniciou(min_desde_boot=3))
        self.assertFalse(self._iniciou(modo="Disabled"))


class TestTarefaEMarcas(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.raiz = Path(tmp.name)
        env = mock.patch.dict(os.environ, {"ProgramData": str(self.raiz / "pd")})
        env.start()
        self.addCleanup(env.stop)

    def test_marcar_e_limpar(self):
        vigia.marcar_parado()
        (vigia.pasta_marcas() / vigia.MARCA_ATUALIZANDO).write_text("")
        self.assertTrue((vigia.pasta_marcas() / vigia.MARCA_PARADO).exists())
        vigia.limpar_marcas()
        self.assertEqual(list(vigia.pasta_marcas().iterdir()), [])
        vigia.limpar_marcas()  # sem marcas também não falha

    def test_xml_roda_como_system_mesmo_em_nobreak(self):
        doc = xml.dom.minidom.parseString(
            vigia.xml_da_tarefa(Path(r"C:\A & B\vigia.ps1")).encode("utf-16"))

        def texto(tag):
            return doc.getElementsByTagName(tag)[0].firstChild.data

        self.assertEqual(texto("UserId"), "S-1-5-18")
        self.assertEqual(texto("DisallowStartIfOnBatteries"), "false")
        self.assertEqual(texto("Interval"), "PT5M")
        self.assertIn('-File "C:\\A & B\\vigia.ps1"', texto("Arguments"))

    def test_instalar_grava_na_pasta_do_agente_e_cria_a_tarefa(self):
        with mock.patch.object(vigia.subprocess, "run",
                               return_value=mock.Mock(returncode=0, stderr=b"")) as run:
            self.assertTrue(vigia.instalar_tarefa(self.raiz))
        self.assertTrue((self.raiz / "vigia.ps1").exists())
        self.assertEqual(run.call_args.args[0][:4], ["schtasks.exe", "/Create", "/TN", vigia.NOME_TAREFA])

    def test_falha_do_schtasks_nao_levanta_erro(self):
        with mock.patch.object(vigia.subprocess, "run", side_effect=OSError("sem schtasks")):
            self.assertFalse(vigia.instalar_tarefa(self.raiz))


if __name__ == "__main__":
    unittest.main()
