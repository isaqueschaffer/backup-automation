"""Leitura do HikCentral pela API do web client: login cifrado, blocos independentes e proteção contra bloqueio."""
import base64
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from Crypto.Cipher import PKCS1_v1_5
from Crypto.PublicKey import RSA

from src.application.status_hikcentral import coletar_status_hikcentral
from src.vms import hikcentral_api as h

CHAVE = RSA.generate(2048)
PUBLICA = base64.b64encode(CHAVE.publickey().export_key("DER", pkcs=1)).decode()
AGORA = datetime(2026, 12, 4, 15, 0, tzinfo=timezone(timedelta(hours=-3)))


class Resposta:
    def __init__(self, dados, codigo=0):
        self.corpo = {"ResponseStatus": {"ErrorModule": 0, "ErrorCode": codigo, "Data": dados}}

    def raise_for_status(self):
        pass

    def json(self):
        return self.corpo


class HikFalso:
    """Faz o papel do requests.Session."""

    def __init__(self, senha="segredo", negados=()):
        self.senha, self.negados, self.chamadas, self.logins = senha, negados, [], 0
        self.verify = True

    def get(self, url, timeout=None):
        return Resposta({"Version": {"SoftVersion": "V2.6.0.0"}})

    def post(self, url, params=None, json=None, timeout=None):
        caminho = url.split("/ISAPI/Bumblebee/")[1]
        self.chamadas.append((caminho, dict(params)))
        if caminho.endswith("Security/Crypto"):
            return Resposta({"CryptoResponse": {"SID": "s0", "CryptoKey": PUBLICA}})
        if caminho.endswith("V0/Login"):
            self.logins += 1
            cifrada = base64.b64decode(json["LoginRequest"]["Password"])
            if PKCS1_v1_5.new(CHAVE).decrypt(cifrada, b"").decode() != self.senha:
                return Resposta("", 13)
            return Resposta({"Login": {"SID": f"sid{self.logins}"}})
        if any(n in caminho for n in self.negados):
            return Resposta("", 17)
        return Resposta(self.dados(caminho))

    def dados(self, caminho):
        if caminho.endswith("CameraElements") and "StatusMonitor" in caminho:
            return {"CameraElementStatusList": {"CameraElementStatus": [
                {"ID": 1, "Name": "Portaria ", "DeviceName": "NVR 1 ", "NetStatus": 1,
                 "PatrolTime": "2026-12-04T12:06:31-03:00"},
                {"ID": 2, "Name": "Garagem", "DeviceName": "NVR 1", "NetStatus": 0}]}}
        if caminho.endswith("EncodeDevices"):
            return {"EncodeDeviceStatusList": {"EncodeDeviceStatus": [
                {"Name": "NVR 1", "Address": "10.0.0.2", "NetStatus": 1, "TimingState": 2, "HDDStatus": 0,
                 "HDDUsage": 100, "PatrolTime": "2026-12-04T12:06:31-03:00",
                 "HDDDetailsList": {"HDDDetails": [{"Position": 1, "Status": 0}, {"Position": 4, "Status": 2}]}}]}}
        if caminho.endswith("StatusMonitor/OverView"):
            return {"OverViewStatus": {"VSM": {"SYS": {"CPUUsage": 5, "MemoryUsage": 35, "DiskUsage": 40},
                                               "BackUp": {"IsFail": 0}}}}
        if caminho.endswith("DatabaseBackup"):
            return {"DatabaseBackUp": {"HowOften": 3, "WhichDay": 1, "Time": "0:00", "BackupFileCount": 5,
                                       "SavePath": "D:/BACKUP"}}
        if caminho.endswith("DatabaseRestore"):
            return {"DatabaseRestore": {"BackUpFileList": {"BackUpFile": [
                {"BackUpTime": "2026-11-01 00:00:45"}, {"BackUpTime": "2026-12-01 00:00:38"}]}}}
        if caminho.endswith("GetLicenseDetails"):
            return {"LicenseDictionaryDetails": {
                "ActiveCodeEndTime": "2099-12-31", "MaintenanceInfo": {"SSPTime": "2029-08-27"},
                "CapacityList": {"Item": [{"ItemKey": "DEVICE_CHANNEL", "UseCount": 320, "TotalCount": 321}]}}}
        if caminho.endswith("AlarmLog/Sort"):
            return {"ResponseAlarmLogList": {"AlarmLogList": [
                {"AlarmConfigInfo": {"Name": "Porta de emergência"}, "AlarmAffirmInfo": {"IsAffirmed": 0},
                 "LogTime": {"StartTimeLocal": "2026-12-02T16:34:37-03:00"},
                 "EventSourceList": [{"EventKey": {"EventTypeName": "Entrada acionada"},
                                      "SourceInfo": {"SourceName": "D1"}, "DeviceInfo": {"Name": "NVR 1"}}]}]}}
        if "OnlineStatus" in caminho:
            return {"CameraElementsOnlineOverViewData": {"OfflineCameraElementList": {"OfflineCameraElement": [
                {"ID": 2, "Name": "Garagem", "OfflineTotalTime": 3600, "OfflineCount": 4}]}}}
        if "RecordStatus" in caminho:
            return {"SystemRecordStatisticList": {"SystemRecordStatistic": [
                {"BeginTime": "2026-12-03 00:00:00", "RecordIntegrityRate": 100},
                {"BeginTime": "2026-12-04 00:00:00", "RecordIntegrityRate": 0}]}}
        return {}


class TestHikCentralApi(unittest.TestCase):
    def setUp(self):
        h._sessoes.clear()
        h._recusas.clear()

    def test_endereco_colado_do_navegador(self):
        self.assertEqual(h.normalizar_endereco(""), "https://127.0.0.1")
        self.assertEqual(h.normalizar_endereco("host.exemplo:7006/#/portal"), "https://host.exemplo:7006")
        self.assertEqual(h.normalizar_endereco("http://10.0.0.1/"), "http://10.0.0.1")
        with self.assertRaises(h.ErroHikCentral):
            h.normalizar_endereco("ftp://10.0.0.1")

    def test_login_como_o_navegador_e_so_leitura_depois(self):
        falso = HikFalso()
        cliente = h.abrir("", "leitor", "segredo", sessao=falso)
        h.coletar(cliente, AGORA)
        login = next(p for c, p in falso.chamadas if c.endswith("V0/Login"))
        self.assertEqual((login["MT"], login["CT"], login["SID"]), ("POST", 0, "s0"))
        escritas = [c for c, p in falso.chamadas if p["MT"] != "GET"]
        self.assertEqual(escritas, ["Platform/V0/Login"])
        self.assertFalse(any("PhysicalResource" in c for c, _ in falso.chamadas))

    def test_coleta_completa(self):
        r = h.coletar(h.abrir("", "leitor", "segredo", sessao=HikFalso()), AGORA)
        self.assertEqual(r["versao"], "V2.6.0.0")
        self.assertEqual(r["cameras"], {"total": 2, "offline": 1,
                                        "lista_offline": [{"nome": "Garagem", "gravador": "NVR 1"}]})
        self.assertEqual(r["gravadores"][0]["discos_anomalos"], [4])
        self.assertIs(r["gravadores"][0]["hora_ok"], False)
        # 00:00:38 no relógio do servidor (-03:00) vira 03:00:38 UTC sem fuso
        self.assertEqual(r["backup"]["ultimo_em"], "2026-12-01T03:00:38")
        self.assertEqual(r["backup"]["frequencia"], "mensal")
        self.assertEqual(r["licenca"]["canais_usados"], 320)
        self.assertEqual(r["alarmes"]["sem_confirmar"], 1)
        self.assertEqual(r["alarmes"]["recentes"][0]["inicio_em"], "2026-12-02T19:34:37")
        self.assertEqual(r["disponibilidade"]["gravacao"], [{"dia": "2026-12-03", "taxa": 100}])
        self.assertEqual(r["avisos"], [])

    def test_bloco_sem_permissao_vira_aviso(self):
        falso = HikFalso(negados=("GetLicenseDetails", "Maintenance/DatabaseBackup"))
        r = h.coletar(h.abrir("", "leitor", "segredo", sessao=falso), AGORA)
        self.assertIsNone(r["licenca"])
        self.assertIsNone(r["backup"])
        self.assertEqual(r["alarmes"]["total"], 1)
        self.assertEqual(len(r["avisos"]), 2)

    def test_senha_recusada_nao_e_repetida_no_ciclo(self):
        falso = HikFalso()
        for _ in range(3):
            with self.assertRaises(h.LoginRecusado):
                h.abrir("", "leitor", "errada", sessao=falso)
        self.assertEqual(falso.logins, 1)
        # o teste de conexão tenta de novo, e a senha corrigida vale na hora
        with self.assertRaises(h.LoginRecusado):
            h.abrir("", "leitor", "errada", reaproveitar=False, sessao=falso)
        self.assertEqual(falso.logins, 2)
        self.assertTrue(h.abrir("", "leitor", "segredo", sessao=falso).sid)

    def test_reaproveita_a_sessao(self):
        falso = HikFalso()
        primeiro = h.abrir("", "leitor", "segredo", sessao=falso)
        segundo = h.abrir("", "leitor", "segredo", sessao=falso)
        self.assertEqual((falso.logins, segundo.sid), (1, primeiro.sid))

    def test_sessao_vencida_faz_novo_login(self):
        falso = HikFalso()
        h.abrir("", "leitor", "segredo", sessao=falso)
        falso.negados = ("License/TimeInfo",)
        self.assertEqual(h.abrir("", "leitor", "segredo", sessao=falso).sid, "sid2")

    def test_ciclo_so_le_quem_ligou_a_opcao(self):
        equipamentos = [
            {"name": "sem leitura", "tipo": "HIKCENTRAL", "config_extra": {"pasta_origem": "x"}},
            {"name": "inativo", "tipo": "HIKCENTRAL", "active": False, "config_extra": {"ler_api": True}},
            {"name": "nvr", "tipo": "NVR", "config_extra": {"ler_api": True}},
            {"name": "bom", "tipo": "HIKCENTRAL", "config_extra": {"ler_api": True}},
        ]
        self.assertEqual(coletar_status_hikcentral(equipamentos, lambda eq: {"versao": "x"}),
                         [{"nome": "bom", "versao": "x"}])

    def test_sem_usuario_vira_erro_do_equipamento(self):
        r = coletar_status_hikcentral([{"name": "a", "tipo": "HIKCENTRAL", "username": "hikcentral",
                                        "password": "hikcentral", "config_extra": {"ler_api": True}}])
        self.assertIn("usuário", r[0]["erro"])


if __name__ == "__main__":
    unittest.main()
