"""Inventário de hardware e uso das placas de vídeo."""
import sys
import unittest
from pathlib import Path
from unittest import mock

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from src.application import gpu_uso, hardware

INTEL = "pid_{}_luid_0x00000000_0x0001C5A2_phys_0_eng_{}_engtype_{}"
SOFTWARE = "pid_1_luid_0x00000000_0x0001CA1B_phys_0_eng_0_engtype_3D"
NOMES = {0x1C5A2: "Intel(R) UHD Graphics", 0x1CA1B: "Microsoft Basic Render Driver"}


class TestInventario(unittest.TestCase):
    def test_montar_aceita_um_item_so_e_nada(self):
        saida = hardware.montar({"pentes": {"slot": "A"}, "videos": None, "processadores": [{"nome": "x"}, 3]})
        self.assertEqual(saida["pentes"], [{"slot": "A"}])
        self.assertEqual((saida["videos"], saida["arranjos"]), ([], []))
        self.assertEqual(saida["processadores"], [{"nome": "x"}])

    def test_inventario_linux(self):
        textos = {"/proc/cpuinfo": "processor\t: 0\nmodel name\t: ARMv7 Processor rev 0\n",
                  "/proc/meminfo": "MemTotal:        1048576 kB\n"}
        with mock.patch.object(hardware, "_ler_texto", lambda caminho: textos[caminho]):
            saida = hardware.coletar_linux()
        self.assertEqual(saida["processadores"][0]["nome"], "ARMv7 Processor rev 0")
        self.assertEqual((saida["maquina"]["memoria_bytes"], saida["videos"]), (1024 ** 3, []))


class TestUsoDeVideo(unittest.TestCase):
    def test_uso_e_o_do_motor_mais_ocupado(self):
        usos = [(INTEL.format(1, 0, "3D"), 20.0), (INTEL.format(2, 0, "3D"), 15.0),
                (INTEL.format(1, 3, "VideoDecode"), 30.0), (SOFTWARE, 90.0)]
        memorias = [("luid_0x00000000_0x0001C5A2_phys_0", 64 * 1024 ** 2)]
        self.assertEqual(gpu_uso.agregar(usos, memorias, NOMES),
                         [{"nome": "Intel(R) UHD Graphics", "uso_percent": 35.0, "mem_usada_mb": 64}])

    def test_sem_nvidia_a_placa_mais_ocupada_vira_a_principal(self):
        t = {}
        gpu_uso.completar(t, [{"nome": "Intel(R) UHD Graphics", "uso_percent": 5.0},
                              {"nome": "AMD Radeon RX 580", "uso_percent": 40.0}])
        self.assertEqual((t["gpu_name"], t["gpu_percent"]), ("AMD Radeon RX 580", 40.0))
        self.assertEqual([p["nome"] for p in t["gpus"]], ["Intel(R) UHD Graphics"])

    def test_com_nvidia_as_outras_entram_na_lista(self):
        t = {"gpu_name": "NVIDIA GeForce RTX 3050", "gpu_percent": 7.0}
        gpu_uso.completar(t, [{"nome": "NVIDIA GeForce RTX 3050", "uso_percent": 7.0},
                              {"nome": "Intel(R) UHD Graphics", "uso_percent": 2.0}])
        self.assertEqual(t["gpu_name"], "NVIDIA GeForce RTX 3050")
        self.assertEqual([p["nome"] for p in t["gpus"]], ["Intel(R) UHD Graphics"])

    def test_sem_medidas_nao_mexe(self):
        t = {}
        gpu_uso.completar(t, [])
        self.assertEqual(t, {})


if __name__ == "__main__":
    unittest.main()
