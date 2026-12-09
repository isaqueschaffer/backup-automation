import sys
import unittest
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from src.application.controladora_raid import parse_megacli, parse_perccli, tamanho_bytes
from src.application.discos_fisicos import montar
from src.application.smartctl_discos import converter

# Saídas reduzidas do MegaCli64 numa PERC H700 (R410) com RAID 5 de 3 discos, um deles com falha
PDLIST = """
Adapter #0

Enclosure Device ID: 32
Slot Number: 0
Drive's position: DiskGroup: 0, Span: 0, Arm: 0
Enclosure position: N/A
Device Id: 0
Media Error Count: 0
Other Error Count: 0
Predictive Failure Count: 0
PD Type: SAS
Raw Size: 931.512 GB [0x74706db0 Sectors]
Firmware state: Online, Spun Up
Inquiry Data: SEAGATE ST1000NM0001    PS069XG4ABCD
Media Type: Hard Disk Device
Drive Temperature :34C (93.20 F)
Drive has flagged a S.M.A.R.T alert : No

Enclosure Device ID: 32
Slot Number: 1
Device Id: 1
Media Error Count: 12
Other Error Count: 3
Predictive Failure Count: 2
PD Type: SAS
Raw Size: 931.512 GB [0x74706db0 Sectors]
Firmware state: Online, Spun Up
Inquiry Data: SEAGATE ST1000NM0001    PS069XG4EFGH
Media Type: Hard Disk Device
Drive Temperature :36C (96.80 F)
Drive has flagged a S.M.A.R.T alert : No

Enclosure Device ID: 32
Slot Number: 2
Device Id: 2
Media Error Count: 0
Other Error Count: 0
Predictive Failure Count: 0
PD Type: SAS
Raw Size: 931.512 GB [0x74706db0 Sectors]
Firmware state: Failed
Inquiry Data: SEAGATE ST1000NM0001    PS069XG4IJKL
Media Type: Hard Disk Device
Drive Temperature :N/A
Drive has flagged a S.M.A.R.T alert : No
"""

LDINFO = """
Adapter 0 -- Virtual Drive Information:
Virtual Drive: 0 (Target Id: 0)
Name                :
RAID Level          : Primary-5, Secondary-0, RAID Level Qualifier-3
Size                : 1.817 TB
State               : Degraded
Number Of Drives    : 3
"""

LDPD = """
Adapter #0

Number of Virtual Disks: 1
Virtual Drive: 0 (Target Id: 0)
Name                :
RAID Level          : Primary-5, Secondary-0, RAID Level Qualifier-3
State               : Degraded
Span: 0 - Number of PDs: 3

PD: 0 Information
Enclosure Device ID: 32
Slot Number: 0

PD: 1 Information
Enclosure Device ID: 32
Slot Number: 1

PD: 2 Information
Enclosure Device ID: 32
Slot Number: 2
"""

BBU = """
BBU status for Adapter: 0

BatteryType: BBU
Battery State: Optimal
  Battery Replacement required            : Yes
"""

ADP = """
Adapter #0

==============================================================================
                    Versions
                ================
Product Name    : PERC H700 Integrated
Serial No       : 12345
"""


def _windows_vd():
    return {"id": "0", "modelo": "Dell VIRTUAL DISK", "serial": "6842b2b0", "midia": "Unspecified",
            "barramento": "RAID", "saude": "Healthy", "tamanho": 1997998653440.0, "smart_lido": False,
            "unidades": ["C:", "D:"]}


class TestMegaCli(unittest.TestCase):
    def setUp(self):
        self.raid = parse_megacli(PDLIST, LDINFO, BBU, ADP, LDPD)

    def test_estrutura(self):
        self.assertEqual(self.raid["controladoras"][0]["modelo"], "PERC H700 Integrated")
        self.assertEqual(self.raid["controladoras"][0]["bateria"], {"estado": "Precisa trocar", "ok": False})
        vd = self.raid["virtuais"][0]
        self.assertEqual((vd["vd"], vd["raid"], vd["estado"], vd["nivel"]), ("c0/v0", "RAID 5", "Degradado", "err"))
        self.assertEqual([d["vd_membro"] for d in self.raid["discos"]], ["c0/v0"] * 3)

    def test_estado_dos_discos(self):
        a, b, c = self.raid["discos"]
        self.assertEqual((a["nivel"], a["temperatura"], a["estado"], a["tipo"]), ("ok", 34, "Online", "HDD"))
        self.assertEqual(b["nivel"], "err")
        self.assertIn("Controladora prevê falha do disco (2 aviso(s))", b["motivos"])
        self.assertEqual((b["erros_midia"], b["outros_erros"]), (12, 3))
        self.assertEqual((c["nivel"], c["estado"]), ("err", "Com falha"))
        self.assertIn("(slot 32:2)", c["modelo"])
        self.assertEqual(c["id"], "c0-32-2")

    def test_junta_com_o_windows(self):
        r = montar({"discos": [_windows_vd()], "modelo_maquina": "PowerEdge R410"}, self.raid)
        self.assertFalse(r["maquina_virtual"])
        self.assertTrue(r["disponivel"])
        vd = r["discos"][0]
        self.assertEqual((vd["nivel"], vd["raid_nivel"], vd["raid_estado"], vd["raid_membros"]),
                         ("err", "RAID 5", "Degradado", 3))
        self.assertTrue(any("RAID 5 degradado" in m for m in vd["motivos"]))
        self.assertTrue(any("Bateria da controladora" in m for m in vd["motivos"]))
        self.assertEqual(len(r["discos"]), 4)
        self.assertEqual(r["controladoras"][0]["modelo"], "PERC H700 Integrated")


class TestSemUtilitario(unittest.TestCase):
    def test_volume_da_perc_nao_e_maquina_virtual(self):
        r = montar({"discos": [_windows_vd()], "modelo_maquina": "PowerEdge R410"})
        self.assertFalse(r["maquina_virtual"])
        self.assertEqual(r["motivo"], "Controladora RAID esconde o SMART dos discos")
        self.assertTrue(r["sem_utilitario_raid"])
        self.assertEqual(r["discos"][0]["nivel"], "indisponivel")


def _windows_sas6():
    """Como o R410 com SAS 6/iR informa o volume: barramento SAS e saúde "Healthy"."""
    return {"id": "0", "modelo": "Dell VIRTUAL DISK", "serial": "", "midia": "Unspecified", "barramento": "SAS",
            "saude": "Healthy", "tamanho": 1999844147200, "smart_lido": True, "unidades": ["C:", "D:"]}


def _json_smartctl(serial, tamanho=2000398934016, realocados=0, passou=True):
    return {"model_name": "ST2000DM008", "serial_number": serial, "user_capacity": {"bytes": tamanho},
            "rotation_rate": 7200, "smart_status": {"passed": passou}, "temperature": {"current": 33},
            "power_on_time": {"hours": 1200},
            "ata_smart_attributes": {"table": [{"id": 5, "value": 100, "raw": {"value": realocados}}]}}


class TestSmartctl(unittest.TestCase):
    def _montar(self, *jsons):
        membros = [converter(f"/dev/csmi0,{i}", j) for i, j in enumerate(jsons)]
        return montar({"discos": [_windows_sas6()], "modelo_maquina": "PowerEdge R410"}, None, membros)

    def test_volume_da_sas6_nao_e_maquina_virtual(self):
        r = montar({"discos": [_windows_sas6()], "modelo_maquina": "PowerEdge R410"})
        self.assertFalse(r["maquina_virtual"])
        self.assertTrue(r["discos"][0]["raid"])
        self.assertTrue(r["sem_utilitario_raid"])

    def test_espelho_com_um_disco_ruim(self):
        r = self._montar(_json_smartctl("AAA"), _json_smartctl("BBB", realocados=150))
        volume, a, b = r["discos"]
        self.assertEqual((volume["raid_nivel"], volume["raid_membros"], volume["nivel"]), ("RAID 1", 2, "indisponivel"))
        self.assertEqual((a["nivel"], a["slot"], a["temperatura"], a["horas_ligado"], a["tipo"]),
                         ("ok", "0", 33, 1200, "HDD"))
        self.assertEqual((b["nivel"], b["setores_realocados"], b["vd_membro"]), ("err", 150, volume["vd"]))
        self.assertTrue(r["disponivel"] and r["smartctl"])

    def test_r410_real(self):
        """Saída do R410 em 07/12/2026: dois ST2000DM001 sem setor ruim, 8 anos ligados; o CSMI não responde ao
        comando de status e o smartctl decide o PASSED pelos atributos."""
        def disco(serie, horas, temp):
            tabela = [(5, 100, 0), (9, 20, horas), (187, 100, 0), (188, 100, 0), (192, 100, 51), (194, 25, 38654705689),
                      (197, 100, 0), (198, 100, 0), (199, 200, 0)]
            return {"smartctl": {"exit_status": 4}, "model_name": "ST2000DM001-1ER164", "serial_number": serie,
                    "user_capacity": {"bytes": 2000398934016}, "rotation_rate": 7200, "smart_status": {"passed": True},
                    "temperature": {"current": temp}, "power_on_time": {"hours": horas},
                    "ata_smart_attributes": {"table": [{"id": i, "value": v, "raw": {"value": c}} for i, v, c in tabela]}}
        volume, a, b = self._montar(disco("Z56046DS", 70775, 25), disco("Z56046C3", 70756, 26))["discos"]
        self.assertEqual(volume["raid_nivel"], "RAID 1")
        self.assertEqual((a["nivel"], a["motivos"]), ("warn", ["HD com 8,1 anos ligado (vida útil típica: 5 anos)"]))
        self.assertEqual((a["temperatura"], a["setores_realocados"], a["setores_pendentes"], a["erros_crc"]),
                         (25, 0, 0, 0))
        self.assertEqual((b["serial"], b["temperatura"], b["nivel"]), ("Z56046C3", 26, "warn"))

    def test_falha_prevista_e_disco_mudo(self):
        _, a, b = self._montar(_json_smartctl("AAA", passou=False), {})["discos"]
        self.assertEqual(a["nivel"], "err")
        self.assertEqual((b["nivel"], b["motivos"]), ("warn", ["Disco não respondeu à leitura do SMART"]))

    def test_raid_0_e_espelho_sem_um_disco(self):
        meio = 1000204886016
        r = self._montar(_json_smartctl("AAA", meio), _json_smartctl("BBB", meio))
        self.assertEqual(r["discos"][0]["raid_nivel"], "RAID 0")
        r = self._montar(_json_smartctl("AAA"))
        self.assertEqual(r["discos"][0]["nivel"], "err")
        self.assertIn("Só 1 disco", r["discos"][0]["motivos"][0])


class TestPerccli(unittest.TestCase):
    RESUMO = {"Controllers": [{
        "Command Status": {"Controller": 0, "Status": "Success"},
        "Response Data": {
            "Product Name": "PERC H730P Mini",
            "VD LIST": [{"DG/VD": "0/0", "TYPE": "RAID1", "State": "Optl", "Size": "558.375 GB", "Name": "SO"}],
            "PD LIST": [
                {"EID:Slt": "32:0", "DID": 0, "State": "Onln", "DG": 0, "Size": "558.375 GB", "Intf": "SAS",
                 "Med": "HDD", "Model": "ST600MM0006     "},
                {"EID:Slt": "32:1", "DID": 1, "State": "Rbld", "DG": 0, "Size": "558.375 GB", "Intf": "SAS",
                 "Med": "HDD", "Model": "ST600MM0006     "},
                {"EID:Slt": "32:2", "DID": 2, "State": "GHS", "DG": "-", "Size": "558.375 GB", "Intf": "SAS",
                 "Med": "SSD", "Model": "MZ7LH480"},
            ],
            "BBU_Info": [{"Model": "BBU", "State": "Optimal"}],
        }}]}
    DETALHE = {"Controllers": [{
        "Command Status": {"Controller": 0, "Status": "Success"},
        "Response Data": {
            "Drive /c0/e32/s0": [{"EID:Slt": "32:0"}],
            "Drive /c0/e32/s0 - Detailed Information": {
                "Drive /c0/e32/s0 State": {"Media Error Count": 0, "Other Error Count": 0,
                                           "Drive Temperature": " 31C (87.80 F)", "Predictive Failure Count": 0,
                                           "S.M.A.R.T alert flagged by drive": "No"},
                "Drive /c0/e32/s0 Device attributes": {"SN": "S0M1ABCD", "Model Number": "ST600MM0006"},
            },
        }}]}

    def test_leitura(self):
        r = parse_perccli(self.RESUMO, self.DETALHE)
        self.assertEqual(r["controladoras"][0], {"modelo": "PERC H730P Mini", "bateria": {"estado": "Ótima", "ok": True}})
        self.assertEqual((r["virtuais"][0]["raid"], r["virtuais"][0]["nivel"]), ("RAID 1", "ok"))
        a, b, c = r["discos"]
        self.assertEqual((a["serial"], a["temperatura"], a["modelo"], a["vd_membro"]), ("S0M1ABCD", 31, "ST600MM0006", "c0/v0"))
        self.assertEqual((b["nivel"], b["estado"]), ("warn", "Reconstruindo"))
        self.assertEqual((c["nivel"], c["tipo"], c["vd_membro"]), ("ok", "SSD", None))

    def test_tamanho(self):
        self.assertAlmostEqual(tamanho_bytes("1.817 TB") / 1e12, 1.998, places=2)
        self.assertIsNone(tamanho_bytes("N/A"))


if __name__ == "__main__":
    unittest.main()
