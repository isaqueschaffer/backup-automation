"""Testes unitários da extração de contadores SMART nos drivers de telemetria NVR."""
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

AGENT_DIR = Path(__file__).resolve().parent.parent
if str(AGENT_DIR) not in sys.path:
    sys.path.insert(0, str(AGENT_DIR))

from src.nvr.hikvision.telemetry import coletar_telemetria_hikvision  # noqa: E402
from src.nvr.motorola.telemetry import coletar_telemetria_motorola  # noqa: E402
from src.nvr.smart_comum import extrair_contadores_smart, parse_raw_smart  # noqa: E402


def _resp(status_code=200, text=""):
    r = MagicMock()
    r.status_code = status_code
    r.content = text.encode("utf-8")
    r.text = text
    return r


def test_parse_raw_smart_lida_com_decimal_hex_e_absurdo():
    assert parse_raw_smart("0") == 0
    assert parse_raw_smart("78") == 78
    assert parse_raw_smart("0x004e") == 78
    assert parse_raw_smart("281474976710656") == 0  # bits altos zerados, 32 bits baixos = 0
    assert parse_raw_smart("9999999") is None       # >= 1_000_000 descartado
    assert parse_raw_smart("-1") is None
    assert parse_raw_smart("") is None
    assert parse_raw_smart(None) is None


def test_extrair_contadores_smart_ignora_illegal_e_preserva_zero():
    dados = extrair_contadores_smart([
        ("0", "99", "ok"),
        ("", "99", "ok"),
        ("5", "0", "ok"),
        ("197", "12", "illegal"),
        ("198", "0", "normal"),
        ("192", "78", "normal"),
        ("199", "1", "normal"),
    ])
    assert dados == {
        "setores_realocados": 0,
        "setores_pendentes": None,
        "setores_incorrigiveis": 0,
        "erros_crc": 1,
        "desligamentos_bruscos": 78,
    }


def test_hikvision_coleta_smart_com_namespace_e_sem_tabela():
    hdd_xml = """<?xml version="1.0" encoding="UTF-8"?>
    <hddList xmlns="http://www.hikvision.com/ver20/XMLSchema">
      <hdd>
        <id>1</id>
        <capacity>3815447</capacity>
        <freeSpace>0</freeSpace>
        <status>ok</status>
      </hdd>
      <hdd>
        <id>2</id>
        <capacity>3815447</capacity>
        <freeSpace>1024</freeSpace>
        <status>ok</status>
      </hdd>
    </hddList>"""

    smart_1 = """<?xml version="1.0" encoding="UTF-8"?>
    <SMARTStatus xmlns="http://www.hikvision.com/ver20/XMLSchema">
      <powerOnDay>410</powerOnDay>
      <temprature>39</temprature>
      <TestResultList>
        <TestResult><attributeID>5</attributeID><rawValue>0</rawValue><status>normal</status></TestResult>
        <TestResult><attributeID>197</attributeID><rawValue>0</rawValue><status>normal</status></TestResult>
        <TestResult><attributeID>198</attributeID><rawValue>0</rawValue><status>normal</status></TestResult>
        <TestResult><attributeID>192</attributeID><rawValue>78</rawValue><status>normal</status></TestResult>
        <TestResult><attributeID>199</attributeID><rawValue>1</rawValue><status>normal</status></TestResult>
      </TestResultList>
    </SMARTStatus>"""

    smart_2 = """<?xml version="1.0" encoding="UTF-8"?>
    <SMARTStatus xmlns="http://www.hikvision.com/ver20/XMLSchema">
      <powerOnDay>100</powerOnDay>
      <temprature>35</temprature>
    </SMARTStatus>"""

    def fake_get(url, usuario, senha, timeout=10):
        if url.endswith("/ISAPI/ContentMgmt/Storage/hdd"):
            return _resp(200, hdd_xml)
        if url.endswith("/hdd/1/SMARTTest/status"):
            return _resp(200, smart_1)
        if url.endswith("/hdd/2/SMARTTest/status"):
            return _resp(200, smart_2)
        return _resp(404, "")

    with patch("src.nvr.hikvision.telemetry.fazer_get", side_effect=fake_get):
        tel = coletar_telemetria_hikvision("192.168.1.10", "admin", "123")

    d1, d2 = tel["disks"]
    assert d1["power_on_days"] == 410
    assert d1["temperature_c"] == 39
    assert d1["setores_realocados"] == 0
    assert d1["setores_pendentes"] == 0
    assert d1["setores_incorrigiveis"] == 0
    assert d1["desligamentos_bruscos"] == 78
    assert d1["erros_crc"] == 1

    assert d2["power_on_days"] == 100
    assert "setores_realocados" not in d2


def test_motorola_coleta_smart_items():
    dev_xml = """<response><status>success</status><content><diskList>
      <item id="d1"><slotIndex>1</slotIndex><size>3815447</size></item>
    </diskList></content></response>"""
    st_xml = """<response><status>success</status><content><item id="d1">read/write</item></content></response>"""
    smart_xml = """<response><status>success</status><content>
      <powerOnDays>200</powerOnDays>
      <temperature>41</temperature>
      <diskStatus>good</diskStatus>
      <smartItems>
        <item id="5"><rawValue>0</rawValue><smartStatus>good</smartStatus></item>
        <item id="197"><rawValue>2</rawValue><smartStatus>good</smartStatus></item>
        <item id="198"><rawValue>0</rawValue><smartStatus>good</smartStatus></item>
        <item id="192"><rawValue>14</rawValue><smartStatus>good</smartStatus></item>
        <item id="199"><rawValue>3</rawValue><smartStatus>good</smartStatus></item>
      </smartItems>
    </content></response>"""

    sessao = MagicMock()
    sessao.tvt_token = ""

    def fake_post(url, **kwargs):
        if url.endswith("/queryStorageDevInfo"):
            return _resp(200, dev_xml)
        if url.endswith("/queryDiskStatus"):
            return _resp(200, st_xml)
        if url.endswith("/queryDiskSmartInfo"):
            return _resp(200, smart_xml)
        return _resp(404, "")

    sessao.post.side_effect = fake_post

    with patch("src.nvr.motorola.telemetry.abrir_sessao_motorola", return_value=sessao), \
         patch("src.nvr.motorola.telemetry.time.sleep"):
        tel = coletar_telemetria_motorola("192.168.1.20", "admin", "123")

    d1 = tel["disks"][0]
    assert d1["device"] == "HDD1"
    assert d1["status"] == "OK"
    assert d1["power_on_days"] == 200
    assert d1["temperature_c"] == 41
    assert d1["setores_realocados"] == 0
    assert d1["setores_pendentes"] == 2
    assert d1["setores_incorrigiveis"] == 0
    assert d1["desligamentos_bruscos"] == 14
    assert d1["erros_crc"] == 3
