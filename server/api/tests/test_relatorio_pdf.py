"""PDF do equipamento (services/relatorio_pdf.py): monta o PDF de OLT, câmeras e PABX a partir da última leitura."""
import pytest

from services import relatorio_pdf as r

OLT = {"atualizado_em": "2026-12-15T17:31:00", "olts": [{
    "nome": "OLT Central", "ip": "10.0.0.2", "coletado_em": "2026-12-15T17:31:00",
    "onus": [
        {"nome": "Cliente <A> & Cia", "mac": "48:57:02:A1:3C:01", "slot": 0, "pon": 1, "estado": "OFFLINE"},
        {"nome": "Cliente B", "serial": "HWTC1234", "slot": 0, "pon": 2, "estado": "ONLINE", "sinal_onu_dbm": -22.1},
        {"nome": "Cliente C", "mac": "48:57:02:A1:3C:03", "estado": "SEM_ENERGIA"},
    ]}]}
CAMERAS = [
    {"canal": 1, "nome": "Portaria", "ip": "192.168.1.31", "status_comunicacao": "ONLINE", "status_gravacao": "COM_GRAVACAO"},
    {"canal": 2, "nome": "Garagem", "ip": "192.168.1.32", "status_comunicacao": "OFFLINE", "offline_segundos": 7200},
    {"canal": 3, "nome": "Hall", "ip": None, "status_comunicacao": "ONLINE", "status_gravacao": "SEM_GRAVACAO"},
    {"canal": 4, "nome": "Sem leitura"},
]
PABX = {"atualizado_em": "2026-12-15T17:32:00", "ramais": [
    {"numero": "1001", "nome": "Recepção", "ip": "10.0.0.101", "status": "ONLINE"},
    {"numero": "1002", "nome": "Diretoria", "status": "OFFLINE"}],
    "troncos": [{"peer": "T1", "nome": "Tronco 1", "status": "ONLINE"}]}


def test_hora_em_brasilia():
    assert r.hora_brasilia("2026-12-15T17:31:00") == "15/12/2026 14:31"
    assert r.hora_brasilia(None) == "sem leitura"


@pytest.mark.parametrize("tipo,dados", [
    ("OLT", OLT), ("NVR", {"cameras": CAMERAS, "leitura": "2026-12-15T17:00:00"}),
    ("DEFENSE", {"cameras": CAMERAS}), ("DIGIFORT", {"cameras": []}), ("PABX", PABX),
    ("OLT", {}), ("PABX", {}),
])
def test_gera_pdf_valido(tipo, dados):
    pdf = r.gerar_pdf(tipo, "Equip", "Navarro", "SRV", "10.0.0.1", dados)
    assert pdf.startswith(b"%PDF")


def test_tipo_sem_relatorio():
    with pytest.raises(ValueError):
        r.gerar_pdf("ANTENA", "A", None, None, None, {})


def test_pdf_grande_tem_varias_paginas():
    onus = [{"nome": f"Cliente {i}", "mac": f"AA:{i:04X}", "estado": "ONLINE"} for i in range(400)]
    pdf = r.gerar_pdf("OLT", "OLT", None, None, None, {"olts": [{"nome": "O", "onus": onus}]})
    assert pdf.count(b"/Type /Page\n") + pdf.count(b"/Type /Page ") >= 5


def test_nome_do_arquivo():
    assert r.nome_do_arquivo("OLT", "OLT Central/1") == "OLT_OLT_Central_1_" + r.nome_do_arquivo("x", "y")[-14:]


def test_relatorio_geral_do_setor():
    from services.relatorio_pdf import gerar_pdf_setor, resumo_equipamento
    olt = {"olts": [{"nome": "A", "onus": [{"nome": "x", "estado": "ONLINE"}, {"nome": "y", "estado": "SEM_ENERGIA"}]}]}
    assert resumo_equipamento("OLT", olt) == {"onus": 2, "onus_online": 1, "onus_fora": 1}
    cams = {"cameras": [{"status_comunicacao": "ONLINE", "status_gravacao": "SEM_GRAVACAO"}, {"status_comunicacao": "OFFLINE"}]}
    assert resumo_equipamento("NVR", cams) == {"cameras": 2, "cameras_online": 1, "cameras_fora": 1, "sem_gravacao": 1,
                                              "sem_gravacao_prolongada": 0}
    maquinas = [{"nome": "PC1", "online": True, "ultimo_contato": "2026-12-16T12:00:00",
                 "equipamentos": [{"tipo": "OLT", "nome": "OLT", "ip": "1.1.1.1", "dados": olt},
                                  {"tipo": "NVR", "nome": "NVR", "ip": "2.2.2.2", "dados": cams},
                                  {"tipo": "MIKROTIK", "nome": "RB", "ip": "3", "dados": {}}]},
                {"nome": "PC2", "online": False, "ultimo_contato": None, "equipamentos": []}]
    pdf = gerar_pdf_setor("Navarro", "Setor", maquinas)
    assert pdf.startswith(b"%PDF")
    assert gerar_pdf_setor("Vazio", "Cliente", []).startswith(b"%PDF")  # sem máquinas também gera
