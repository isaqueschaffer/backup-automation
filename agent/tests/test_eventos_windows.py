import sys
import unittest
from datetime import datetime
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from src.application.eventos_windows import agrupar, inicio_da_leitura


def _ev(numero, provedor, em="2026-12-01T10:05:00", texto="", dados=""):
    return {"id": numero, "provedor": provedor, "em": em, "texto": texto, "dados": dados}


class TestEventosWindows(unittest.TestCase):
    def test_repetidos_da_mesma_hora_viram_um_grupo(self):
        texto = r"O dispositivo, \Device\Harddisk1\DR1, tem um bloco defeituoso."
        r = agrupar([_ev(7, "disk", f"2026-12-01T10:{m:02d}:00", texto) for m in (5, 6, 40)]
                    + [_ev(7, "disk", "2026-12-01T11:00:01", texto)])
        self.assertEqual([g["quantidade"] for g in r], [1, 3])          # mais novo primeiro
        self.assertTrue(r[1]["grave"])
        self.assertEqual(r[1]["titulo"], r"Bloco defeituoso no disco (\Device\Harddisk1\DR1)")
        self.assertEqual((r[1]["primeiro"], r[1]["ultimo"]), ("2026-12-01T10:05:00", "2026-12-01T10:40:00"))

    def test_origens_que_usam_o_mesmo_numero_sao_ignoradas(self):
        r = agrupar([_ev(55, "Microsoft-Windows-Kernel-Processor-Power"), _ev(7, "Microsoft-Windows-Hyper-V-VmSwitch"),
                     _ev(129, "Microsoft-Windows-Hyper-V-Hypervisor"), _ev(153, "Microsoft-Windows-Kernel-Boot")])
        self.assertEqual(r, [])

    def test_gravidade_e_dispositivo(self):
        r = agrupar([_ev(55, "Ntfs", texto="Corrupção na estrutura do sistema de arquivos no volume D:."),
                     _ev(153, "disk", texto="A operação de E/S para o Disco 2 foi repetida."),
                     _ev(129, "storahci", texto=r"Reiniciado o dispositivo \Device\RaidPort0.")])
        por_titulo = {g["titulo"]: g["grave"] for g in r}
        self.assertEqual(por_titulo, {"Sistema de arquivos corrompido (NTFS) (D:)": True,
                                      "Leitura ou gravação repetida no disco (Disco 2)": False,
                                      r"Controladora de disco reiniciada (\Device\RaidPort0)": False})

    def test_6008_da_mesma_queda_do_41_nao_conta_duas_vezes(self):
        r = agrupar([_ev(41, "Microsoft-Windows-Kernel-Power", "2026-12-01T10:00:00"),
                     _ev(6008, "EventLog", "2026-12-01T10:00:20"),
                     _ev(6008, "EventLog", "2026-12-02T08:00:00")])
        self.assertEqual([g["quantidade"] for g in r], [1, 1])
        self.assertTrue(all(g["categoria"] == "energia" for g in r))

    def test_janela_comeca_em_hora_cheia_e_descarta_o_anterior(self):
        agora = datetime(2026, 12, 3, 12, 34, 56)
        self.assertEqual(inicio_da_leitura(False, agora), datetime(2026, 12, 1, 12))
        self.assertEqual(inicio_da_leitura(True, agora), datetime(2026, 9, 4, 12))
        r = agrupar([_ev(41, "Microsoft-Windows-Kernel-Power", "2026-12-01T11:59:50"),
                     _ev(6008, "EventLog", "2026-12-01T12:00:10")], datetime(2026, 12, 1, 12))
        self.assertEqual(r, [])


if __name__ == "__main__":
    unittest.main()
