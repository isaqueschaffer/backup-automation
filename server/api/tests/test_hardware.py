"""Inventário de hardware: interpretação do que o agente manda (services/hardware.py) e a consulta consolidada."""
import uuid
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from services import consultas, hardware

# O que o agente leu num notebook real (i7 de 10ª geração, 2 x 8 GB DDR4, Intel UHD e três telas virtuais)
NOTEBOOK = {
    "lido_ha_min": 3,
    "sistema": {"nome": "Microsoft Windows 10 Pro", "versao": "10.0.19045", "arquitetura": "64 bits",
                "instalado_em": "2026-11-05"},
    "maquina": {"fabricante": "LENOVO", "modelo": "20S1SA1E00", "memoria_bytes": 16919879680},
    "placa_mae": {"fabricante": "LENOVO", "modelo": "20S1SA1E00"},
    "bios": {"versao": "N2XET45W (1.35 )", "data": "2026-04-08"},
    "processadores": [{"nome": "Intel(R) Core(TM) i7-10610U CPU @ 1.80GHz", "nucleos": 4, "threads": 8, "mhz": 2304}],
    "pentes": [
        {"slot": "ChannelA-DIMM0", "bytes": 8589934592, "tipo_smbios": 26, "formato": 12, "velocidade": 3200,
         "velocidade_configurada": 2667, "fabricante": "Samsung", "modelo": "M471A1G44AB0-CWE    "},
        {"slot": "ChannelB-DIMM0", "bytes": 8589934592, "tipo_smbios": 26, "formato": 12, "velocidade": 3200,
         "velocidade_configurada": 2667, "fabricante": "0194", "modelo": "SMS4WEC8C1K0446FCG  "},
    ],
    "arranjos": [{"slots": 2, "maximo_kb": 33554432}],
    "videos": [
        {"nome": "MS Idd Device", "pnp": "MS\\IDDBUS\\1", "memoria_dedicada": None, "memoria_adaptador": 0},
        {"nome": "Intel(R) UHD Graphics", "pnp": "PCI\\VEN_8086&DEV_9B41", "driver_versao": "31.0.101.2114",
         "driver_data": "2022-08-24", "memoria_dedicada": 134217728, "memoria_adaptador": 1073741824,
         "largura": 1920, "altura": 1080},
    ],
}


@pytest.mark.parametrize("nome,esperado", [
    ("Intel(R) Core(TM) i7-10610U CPU @ 1.80GHz", "10ª geração"),
    ("Intel(R) Core(TM) i5-4590 CPU @ 3.30GHz", "4ª geração"),
    ("11th Gen Intel(R) Core(TM) i5-1135G7 @ 2.40GHz", "11ª geração"),
    ("13th Gen Intel(R) Core(TM) i5-13400", "13ª geração"),
    ("12th Gen Intel(R) Core(TM) i7-1255U", "12ª geração"),
    ("Intel(R) Core(TM) i5 CPU 750 @ 2.67GHz", None),
    ("Intel(R) Core(TM) i3 CPU       M 370  @ 2.40GHz", None),
    ("Intel(R) Core(TM) Ultra 7 155H", "Core Ultra série 1"),
    ("AMD Ryzen 5 5600G with Radeon Graphics", "Ryzen série 5000"),
    ("AMD Ryzen 7 PRO 4750U", "Ryzen série 4000"),
    ("Intel(R) Xeon(R) CPU E5-2620 v4 @ 2.10GHz", "Xeon E5 v4"),
    ("Intel(R) Xeon(R) CPU E3-1220 @ 3.10GHz", "Xeon E3 v1"),
    ("Intel(R) Xeon(R) Silver 4310 CPU @ 2.10GHz", "Xeon Scalable 3ª geração"),
    ("Intel(R) Pentium(R) CPU G3240 @ 3.10GHz", None),
    ("", None),
])
def test_geracao_do_processador(nome, esperado):
    assert hardware.geracao_do_processador(nome) == esperado


def test_normaliza_notebook():
    inv = hardware.normalizar(NOTEBOOK)
    assert inv["sistema"]["nome"] == "Windows 10 Pro"
    assert inv["processador"]["geracao"] == "10ª geração" and inv["processador"]["threads"] == 8
    mem = inv["memoria"]
    assert (mem["total_gb"], mem["tipo"], mem["formato"], mem["velocidade_mhz"]) == (16, "DDR4", "SO-DIMM", 2667)
    assert (mem["slots_total"], mem["slots_livres"], mem["maximo_gb"]) == (2, 0, 32)
    assert mem["pentes"][1]["fabricante"] is None and mem["pentes"][1]["modelo"] == "SMS4WEC8C1K0446FCG"
    assert [v["nome"] for v in inv["videos"]] == ["Intel(R) UHD Graphics"]
    video = inv["videos"][0]
    assert video["fabricante"] == "Intel" and video["memoria_compartilhada"] and video["memoria_mb"] is None
    assert video["resolucao"] == "1920 x 1080"
    assert hardware.normalizar(inv) is inv


def test_placa_dedicada_mostra_a_memoria():
    inv = hardware.normalizar({**NOTEBOOK, "videos": [{"nome": "NVIDIA GeForce RTX 3050", "pnp": "PCI\\VEN_10DE&DEV_2507",
                                                        "memoria_dedicada": 8 * 1024 ** 3,
                                                        "memoria_adaptador": 4293918720}]})
    assert inv["videos"][0]["memoria_mb"] == 8192 and inv["videos"][0]["fabricante"] == "NVIDIA"


def test_maquina_virtual_nao_inventa_pentes():
    inv = hardware.normalizar({**NOTEBOOK, "maquina": {"fabricante": "Microsoft Corporation",
                                                        "modelo": "Virtual Machine",
                                                        "memoria_bytes": 16 * 1024 ** 3}})
    assert inv["virtual"] and inv["memoria"]["total_gb"] == 16
    assert inv["memoria"]["pentes"] == [] and inv["memoria"]["tipo"] is None and inv["memoria"]["slots_total"] is None


def test_dados_ruins_da_placa_viram_nao_informado():
    inv = hardware.normalizar({**NOTEBOOK, "arranjos": [{"slots": 1, "maximo_kb": 1024}]})
    assert inv["memoria"]["slots_total"] is None and inv["memoria"]["maximo_gb"] is None


@pytest.mark.parametrize("lixo", [None, "x", [], {}, {"videos": "x", "pentes": [1]}])
def test_entrada_invalida(lixo):
    assert hardware.normalizar(lixo) is None


def test_ping_sem_inventario_mantem_o_anterior():
    primeira = hardware.aplicar({"cpu_percent": 1, "hardware": NOTEBOOK}, None)
    assert primeira["hardware"]["v"] == 1
    # agente recém-reiniciado: ainda lendo o hardware
    segunda = hardware.aplicar({"cpu_percent": 2}, primeira)
    assert segunda["hardware"] == primeira["hardware"] and segunda["cpu_percent"] == 2
    assert "hardware" not in hardware.aplicar({"cpu_percent": 3}, {"cpu_percent": 2})


def _maq(nome, telemetria, versao="1.1.81"):
    return SimpleNamespace(id=uuid.uuid4(), name=nome, active=True, customer=None, customer_id=None,
                           agente_tipo="WINDOWS", agent_version=versao, telemetry=telemetria,
                           last_seen=datetime.utcnow() - timedelta(seconds=10))


def test_consulta_de_hardware(monkeypatch):
    discos = {"discos": [{"modelo": "KINGSTON SA400", "tipo": "SSD", "tamanho": 120034123776, "nivel": "ok"}]}
    velha = {**NOTEBOOK, "pentes": [{"bytes": 4 * 1024 ** 3, "tipo_smbios": 24, "formato": 8}],
             "arranjos": [{"slots": 2, "maximo_kb": 16 * 1024 ** 2}]}
    maquinas = [
        _maq("Notebook", hardware.aplicar({"hardware": NOTEBOOK, "discos_fisicos": discos}, None)),
        _maq("Servidor antigo", hardware.aplicar({"hardware": velha}, None)),
        _maq("Sem atualizar", {"cpu_percent": 1}, versao="1.1.80"),
    ]
    monkeypatch.setattr(consultas, "_maquinas", lambda db, ctx, customer_id=None, machine_id=None: maquinas)
    r = consultas.consultar_hardware(None, None)
    assert r["totais"]["maquinas"] == 3 and r["totais"]["sem_inventario"] == 1
    assert r["totais"]["por_tipo_de_memoria"] == {"DDR4": 1, "DDR3": 1}
    assert "1.1.81" in r["maquinas"][2]["sem_dados"]
    assert r["maquinas"][0]["discos"][0]["tamanho_gb"] == 120
    assert [m["maquina"] for m in consultas.consultar_hardware(None, None, tipo_memoria="ddr3")["maquinas"]] \
        == ["Servidor antigo"]
    assert [m["maquina"] for m in consultas.consultar_hardware(None, None, memoria_ate_gb=8)["maquinas"]] \
        == ["Servidor antigo"]
    assert [m["maquina"] for m in consultas.consultar_hardware(None, None, busca="kingston")["maquinas"]] \
        == ["Notebook"]
