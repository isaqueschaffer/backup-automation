"""Verificação diária das imagens: o que capturar a cada dia e a captura da gravação num horário."""
import sys
import unittest
from datetime import date, datetime
from pathlib import Path
from unittest.mock import patch

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from src.application import verificacao_imagens as vi
from src.camera import rtsp_client


def _nvr(**cam):
    base = {"canal": 1, "nome": "Portaria", "noite": True, "noite_data": None, "dia_hora": "10:30", "dia_data": None}
    base.update(cam)
    return {"tipo": "NVR", "name": "NVR 01", "ip": "10.0.0.5", "username": "admin", "password": "x",
            "config_extra": {"marca": "Hikvision"}, "active": True, "analise_imagem": [base]}


class TestPendentes(unittest.TestCase):
    def setUp(self):
        vi._tentativas.clear()

    def test_alvos(self):
        self.assertEqual(vi.alvo_noite(datetime(2026, 12, 17, 6, 59)), date(2026, 12, 16))
        self.assertEqual(vi.alvo_noite(datetime(2026, 12, 17, 7, 0)), date(2026, 12, 17))
        self.assertEqual(vi.alvo_dia("10:30", datetime(2026, 12, 17, 10, 44)), datetime(2026, 12, 16, 10, 30))
        self.assertEqual(vi.alvo_dia("10:30", datetime(2026, 12, 17, 10, 45)), datetime(2026, 12, 17, 10, 30))
        self.assertIsNone(vi.alvo_dia("25:00", datetime(2026, 12, 17, 10, 45)))

    def test_noite_e_dia_pendentes(self):
        p = vi.pendentes([_nvr()], datetime(2026, 12, 17, 11, 0))
        self.assertEqual([(x[2], x[3]) for x in p],
                         [("noite", date(2026, 12, 17)), ("dia", datetime(2026, 12, 17, 10, 30))])

    def test_servidor_ja_tem(self):
        eq = _nvr(noite_data="2026-12-17", dia_data="2026-12-17")
        self.assertEqual(vi.pendentes([eq], datetime(2026, 12, 17, 11, 0)), [])

    def test_sem_referencia_noturna_nao_captura_noite(self):
        p = vi.pendentes([_nvr(noite=False, dia_hora=None)], datetime(2026, 12, 17, 11, 0))
        self.assertEqual(p, [])

    def test_vms_dia_so_perto_do_horario(self):
        eq = {"tipo": "DIGIFORT", "name": "D", "active": True,
              "analise_imagem": [{"canal": 2, "noite": True, "dia_hora": "10:30", "dia_data": None}]}
        self.assertEqual(vi.pendentes([eq], datetime(2026, 12, 17, 9, 0)), [])  # nem a noite (rotina própria)
        p = vi.pendentes([eq], datetime(2026, 12, 17, 10, 50))
        self.assertEqual([(x[2], x[3]) for x in p], [("dia", datetime(2026, 12, 17, 10, 30))])
        self.assertEqual(vi.pendentes([eq], datetime(2026, 12, 17, 11, 40)), [])

    def test_falha_repete_ate_o_limite(self):
        agora = datetime(2026, 12, 17, 11, 0)
        eq = _nvr(dia_hora=None)
        with patch.object(vi, "capturar", return_value=False) as cap:
            for i in range(5):
                with patch.object(vi.time, "monotonic", return_value=10_000.0 * (i + 1)):
                    vi.executar_ciclo([eq], {}, agora=agora)
        self.assertEqual(cap.call_count, vi.MAX_TENTATIVAS)

    def test_enviado_nao_repete_no_dia(self):
        agora = datetime(2026, 12, 17, 11, 0)
        with patch.object(vi, "capturar", return_value=True) as cap:
            self.assertEqual(vi.executar_ciclo([_nvr()], {}, agora=agora), 2)
            self.assertEqual(vi.executar_ciclo([_nvr()], {}, agora=agora), 0)
        self.assertEqual(cap.call_count, 2)

    def test_captura_envia_periodo(self):
        enviados = []
        with patch.object(rtsp_client, "capturar_no_horario",
                          return_value={"status": "OK", "image": "QUJD", "horario": "2026-12-17T10:30:02"}), \
             patch("src.application.api_client.upload_night_image", side_effect=lambda c, p: enviados.append(p) or True):
            ok = vi.capturar(_nvr(), _nvr()["analise_imagem"][0], "dia", datetime(2026, 12, 17, 10, 30), {})
        self.assertTrue(ok)
        self.assertEqual(enviados[0]["periodo"], "dia")
        self.assertEqual(enviados[0]["night_image_date"], "2026-12-17T10:30:02")
        self.assertEqual(enviados[0]["nvr_name"], "NVR 01")


class TestCapturaNoHorario(unittest.TestCase):
    def _task(self):
        return {"ip": "10.0.0.5", "username": "admin", "password": "x", "marca": "Hikvision", "canal": 3}

    def test_escolhe_o_trecho_do_horario(self):
        alvo = datetime(2026, 12, 17, 10, 30)
        trechos = [(datetime(2026, 12, 17, 9, 50), datetime(2026, 12, 17, 10, 0)),
                   (datetime(2026, 12, 17, 10, 20), datetime(2026, 12, 17, 10, 40))]
        lidos = []

        def frame(ffmpeg, ip, u, s, canal, ponto, en, timeout=25, janela=10):
            lidos.append(ponto)
            return b"\xff\xd8jpeg", ""
        with patch.object(rtsp_client, "_trechos_perto", return_value=trechos), \
             patch.object(rtsp_client, "_ffmpeg_exe", return_value="ffmpeg"), \
             patch.object(rtsp_client, "_frame_hikvision", side_effect=frame):
            r = rtsp_client.capturar_no_horario(self._task(), alvo)
        self.assertEqual(r["status"], "OK")
        self.assertEqual(lidos, [alvo])
        self.assertEqual(r["horario"], "2026-12-17T10:30:00")

    def test_fora_do_trecho_vai_para_a_borda(self):
        alvo = datetime(2026, 12, 17, 10, 30)
        trechos = [(datetime(2026, 12, 17, 10, 45), datetime(2026, 12, 17, 11, 0))]
        lidos = []
        with patch.object(rtsp_client, "_trechos_perto", return_value=trechos), \
             patch.object(rtsp_client, "_ffmpeg_exe", return_value="ffmpeg"), \
             patch.object(rtsp_client, "_frame_hikvision",
                          side_effect=lambda *a, **k: lidos.append(a[5]) or (b"\xff\xd8", "")):
            rtsp_client.capturar_no_horario(self._task(), alvo)
        self.assertEqual(lidos, [datetime(2026, 12, 17, 10, 45, 2)])

    def test_sem_gravacao(self):
        with patch.object(rtsp_client, "_trechos_perto", return_value=[]):
            r = rtsp_client.capturar_no_horario(self._task(), datetime(2026, 12, 17, 10, 30))
        self.assertEqual(r["status"], "SEM_GRAVACAO")

    def test_sem_playback(self):
        task = {**self._task(), "modelo": "Grandstream GVR"}
        r = rtsp_client.capturar_no_horario(task, datetime(2026, 12, 17, 10, 30))
        self.assertEqual(r["status"], "FALHA")


if __name__ == "__main__":
    unittest.main()
