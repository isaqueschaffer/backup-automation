import sys
import unittest
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from src.application.discos_fisicos import atributos_smart, montar


def _tabela(**attrs):
    """Tabela crua do SMART (VendorSpecific): attrs = {"a5": (valor normalizado, cru)}."""
    t = [16, 0] + [0] * 360
    for i, (nome, (atual, cru)) in enumerate(attrs.items()):
        o = 2 + i * 12
        t[o], t[o + 3], t[o + 4] = int(nome[1:]), atual, atual
        t[o + 5:o + 11] = list(cru.to_bytes(6, "little"))
    return t


def _disco(**kw):
    base = {"id": "0", "modelo": "WDC WD40PURZ", "midia": "HDD", "barramento": "SATA", "saude": "Healthy",
            "temperatura": 38, "horas_ligado": 12000, "desgaste": None, "erros_leitura": 0, "erros_escrita": 0,
            "falha_prevista": False, "smart_lido": True}
    base.update(kw)
    return base


class TestDiscosFisicos(unittest.TestCase):
    def test_contadores_informativos_nao_mudam_o_estado(self):
        hd = _disco(tabela_smart=_tabela(a199=(200, 12), a188=(100, (7 << 16) | 3), a187=(100, 2), a192=(200, 41)))
        ssd = _disco(id="1", midia="SSD", tabela_smart=_tabela(a174=(100, 5), a192=(100, 900)))
        a, b = montar({"discos": [hd, ssd]})["discos"]
        self.assertEqual((a["erros_crc"], a["comandos_expirados"], a["erros_nao_corrigidos_smart"],
                          a["desligamentos_bruscos"]), (12, 3, 2, 41))
        self.assertEqual((a["nivel"], a["motivos"]), ("ok", []))
        self.assertEqual((b["desligamentos_bruscos"], b["erros_crc"]), (5, None))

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

    def test_erros_e_vida_do_ssd_pelo_atributo_do_fabricante(self):
        r = montar({"discos": [_disco(erros_leitura=3),
                               _disco(id="1", midia="SSD", desgaste=0, tabela_smart=_tabela(a231=(15, 15))),
                               _disco(id="2", midia="SSD", desgaste=0, tabela_smart=_tabela(a202=(8, 0))),
                               _disco(id="3", midia="SSD", desgaste=0, tabela_smart=_tabela(a177=(97, 40)))]})
        self.assertEqual([d["nivel"] for d in r["discos"]], ["warn", "warn", "err", "ok"])
        self.assertEqual([d["vida_restante"] for d in r["discos"]], [None, 15, 8, 97])
        self.assertEqual(r["discos"][3]["desgaste"], 3)

    def test_wear_do_windows_so_vale_no_nvme(self):
        r = montar({"discos": [_disco(midia="SSD", desgaste=0), _disco(id="1", midia="SSD", barramento="NVMe", desgaste=12)]})
        self.assertIsNone(r["discos"][0]["vida_restante"])
        self.assertIsNone(r["discos"][0]["desgaste"])
        self.assertEqual(r["discos"][1]["vida_restante"], 88)

    def test_setores_ruins_e_idade_do_hd(self):
        r = montar({"discos": [
            _disco(tabela_smart=_tabela(a5=(100, 8))),
            _disco(id="1", tabela_smart=_tabela(a5=(90, 250))),
            _disco(id="2", tabela_smart=_tabela(a197=(100, 2), a198=(100, 2))),
            _disco(id="3", horas_ligado=50000),
            _disco(id="4", midia="SSD", horas_ligado=60000),
        ]})
        self.assertEqual([d["nivel"] for d in r["discos"]], ["warn", "err", "warn", "warn", "ok"])
        self.assertEqual(r["discos"][0]["setores_realocados"], 8)
        self.assertIn("5,7 anos", r["discos"][3]["motivos"][0])

    def test_horas_e_temperatura_vem_da_tabela_quando_o_windows_nao_informa(self):
        r = montar({"discos": [_disco(horas_ligado=None, temperatura=None, smart_lido=False,
                                      tabela_smart=_tabela(a9=(80, 12000), a194=(40, 0x1E0000002A)))]})
        d = r["discos"][0]
        self.assertEqual((d["horas_ligado"], d["temperatura"], d["nivel"]), (12000, 42, "ok"))

    def test_tabela_crua_e_unidades(self):
        attrs = atributos_smart(_tabela(a5=(100, 3), a9=(99, 70000)))
        self.assertEqual(attrs[5], (100, 3))
        self.assertEqual(attrs[9][1], 70000)
        self.assertEqual(atributos_smart(None), {})
        r = montar({"discos": [_disco(unidades=["D:", "C:"]), _disco(id="1", unidades=None)]})
        self.assertEqual([d["unidades"] for d in r["discos"]], [["C:", "D:"], []])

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
