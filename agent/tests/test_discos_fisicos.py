import sys
import unittest
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from src.application.discos_fisicos import montar


def _disco(**kw):
    base = {"id": "0", "modelo": "WDC WD40PURZ", "midia": "HDD", "barramento": "SATA", "saude": "Healthy",
            "temperatura": 38, "horas_ligado": 12000, "desgaste": None, "erros_leitura": 0, "erros_escrita": 0,
            "falha_prevista": False, "smart_lido": True}
    base.update(kw)
    return base


class TestDiscosFisicos(unittest.TestCase):
    def test_disco_saudavel(self):
        r = montar({"discos": [_disco()], "modelo_maquina": "OptiPlex 7090"})
        self.assertTrue(r["disponivel"])
        self.assertEqual(r["discos"][0]["nivel"], "ok")
        self.assertEqual(r["discos"][0]["motivos"], [])

    def test_um_disco_so_vem_como_objeto(self):
        r = montar({"discos": _disco(), "modelo_maquina": ""})
        self.assertEqual(len(r["discos"]), 1)

    def test_falha_prevista_e_nao_integro_sao_criticos(self):
        r = montar({"discos": [_disco(falha_prevista=True), _disco(id="1", saude="Unhealthy")]})
        self.assertEqual([d["nivel"] for d in r["discos"]], ["err", "err"])
        self.assertIn("SMART prevê falha do disco", r["discos"][0]["motivos"])

    def test_temperatura_por_tipo(self):
        r = montar({"discos": [_disco(temperatura=58), _disco(id="1", midia="SSD", temperatura=58),
                               _disco(id="2", temperatura=66), _disco(id="3", midia="Unspecified",
                                                                     barramento="NVMe", temperatura=82)]})
        self.assertEqual([d["nivel"] for d in r["discos"]], ["warn", "ok", "err", "err"])

    def test_erros_e_desgaste(self):
        r = montar({"discos": [_disco(erros_leitura=3), _disco(id="1", midia="SSD", desgaste=85),
                               _disco(id="2", midia="SSD", desgaste=95)]})
        self.assertEqual([d["nivel"] for d in r["discos"]], ["warn", "warn", "err"])

    def test_maquina_virtual_fica_indisponivel(self):
        r = montar({"discos": [_disco(modelo="Msft Virtual Disk", midia="Unspecified", barramento="SAS",
                                      temperatura=None, smart_lido=False)], "modelo_maquina": "Virtual Machine"})
        self.assertFalse(r["disponivel"])
        self.assertTrue(r["maquina_virtual"])
        self.assertEqual(r["discos"][0]["nivel"], "indisponivel")
        self.assertIn("Máquina virtual", r["motivo"])

    def test_raid_sem_smart(self):
        r = montar({"discos": [_disco(barramento="RAID", modelo="PERC H330", smart_lido=False, temperatura=None)]})
        self.assertFalse(r["disponivel"])
        self.assertIn("RAID", r["motivo"])

    def test_raid_com_volume_nao_integro_e_critico(self):
        r = montar({"discos": [_disco(barramento="RAID", saude="Unhealthy", smart_lido=False)]})
        self.assertEqual(r["discos"][0]["nivel"], "err")
        self.assertTrue(r["disponivel"])


if __name__ == "__main__":
    unittest.main()
