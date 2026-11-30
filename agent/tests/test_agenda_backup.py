"""Agenda do backup por equipamento (1.1.75): próximo horário, quais equipamentos entram e pedidos do painel."""
import sys
import unittest
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.application import agenda  # noqa: E402


def _cfg(*equipamentos, hora=2, minuto=0):
    return {"backup_hour": hora, "backup_minute": minuto, "equipamentos": list(equipamentos)}


def _eq(id_, nome, agenda_=None, tipo="NVR"):
    eq = {"id": id_, "name": nome, "tipo": tipo}
    if agenda_ is not None:
        eq["agenda"] = agenda_
    return eq


DIARIA_2H = {"frequencia": "DIARIA", "hora": 2, "minuto": 0}
SEMANAL_SEG_3H = {"frequencia": "SEMANAL", "hora": 3, "minuto": 0, "dia_semana": 0}
MENSAL_DIA1_4H = {"frequencia": "MENSAL", "hora": 4, "minuto": 30, "dia_mes": 1}


class TestAgenda(unittest.TestCase):
    def test_proxima_semanal_e_mensal(self):
        # 30/11/2026 é segunda-feira
        self.assertEqual(agenda.proxima(agenda.montar(**SEMANAL_SEG_3H), datetime(2026, 11, 30, 2, 0)),
                         datetime(2026, 11, 30, 3, 0))
        self.assertEqual(agenda.proxima(agenda.montar(**SEMANAL_SEG_3H), datetime(2026, 11, 30, 3, 0)),
                         datetime(2026, 12, 7, 3, 0))
        self.assertEqual(agenda.proxima(agenda.montar(**MENSAL_DIA1_4H), datetime(2026, 11, 30, 10, 0)),
                         datetime(2026, 12, 1, 4, 30))

    def test_dia_do_mes_fora_da_faixa_vira_dia_1(self):
        self.assertEqual(agenda.montar("MENSAL", 1, 0, dia_mes=31)["dia_mes"], 1)
        self.assertIsNone(agenda.montar("DIARIA", 24, 0))

    def test_so_os_equipamentos_do_horario(self):
        cfg = _cfg(_eq("a", "NVR 1", DIARIA_2H), _eq("b", "HikCentral", MENSAL_DIA1_4H), _eq("c", "OLT", SEMANAL_SEG_3H))
        quando, ids, nomes = agenda.proximo_disparo(cfg, datetime(2026, 11, 30, 2, 30))
        self.assertEqual((quando, ids, nomes), (datetime(2026, 11, 30, 3, 0), ["c"], ["OLT"]))
        quando, ids, _ = agenda.proximo_disparo(cfg, datetime(2026, 11, 30, 23, 0))
        self.assertEqual((quando, ids), (datetime(2026, 12, 1, 2, 0), ["a"]))
        quando, ids, _ = agenda.proximo_disparo(cfg, datetime(2026, 12, 1, 2, 0))
        self.assertEqual((quando, ids), (datetime(2026, 12, 1, 4, 30), ["b"]))

    def test_todos_no_mesmo_horario_vira_todos(self):
        cfg = _cfg(_eq("a", "NVR 1"), _eq("b", "NVR 2", DIARIA_2H), _eq("cam", "Cam", tipo="CAMERA"))
        quando, ids, _ = agenda.proximo_disparo(cfg, datetime(2026, 11, 30, 1, 0))
        self.assertEqual((quando, ids), (datetime(2026, 11, 30, 2, 0), None))

    def test_servidor_antigo_sem_agenda_e_sem_id(self):
        cfg = {"backup_hour": 23, "backup_minute": 15, "equipamentos": [{"name": "NVR", "tipo": "NVR"}]}
        self.assertEqual(agenda.proximo_disparo(cfg, datetime(2026, 11, 30, 10, 0))[:2],
                         (datetime(2026, 11, 30, 23, 15), None))
        self.assertEqual(agenda.proximo_disparo({}, datetime(2026, 11, 30, 10, 0))[0], datetime(2026, 12, 1, 2, 0))

    def test_assinatura_muda_com_a_agenda(self):
        a = _cfg(_eq("a", "NVR 1", DIARIA_2H))
        b = _cfg(_eq("a", "NVR 1", SEMANAL_SEG_3H))
        self.assertNotEqual(agenda.assinatura(a), agenda.assinatura(b))
        self.assertEqual(agenda.assinatura(a), agenda.assinatura(_cfg(_eq("a", "NVR 1", DIARIA_2H))))

    def test_juntar_pedidos_e_filtrar(self):
        self.assertIsNone(agenda.juntar_pedidos([["a"], None]))
        self.assertEqual(agenda.juntar_pedidos([["a"], ["b", "a"]]), ["a", "b"])
        eqs = [_eq("a", "A"), _eq("b", "B")]
        self.assertEqual([e["id"] for e in agenda.filtrar(eqs, ["b"])], ["b"])
        self.assertEqual(len(agenda.filtrar(eqs, None)), 2)


if __name__ == "__main__":
    unittest.main()
