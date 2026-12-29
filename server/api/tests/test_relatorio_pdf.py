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


def _bloco(total, situacoes=(), **campos):
    """Bloco de services/situacao_atual.py (os de verdade são conferidos em test_situacao_atual.py)."""
    return {"nome": "Equip", "total": total, "online": 0, "rotulo_total": "ONUs", "rotulo_online": "Online", "leitura": None,
            "situacoes": list(situacoes), "problemas": sum(s["total"] for s in situacoes), "erro": None, "erro_ha": None,
            "sem_leitura": not total, **campos}


def _situacao(n, colunas=("Porta", "MAC / Serial"), **campos):
    return {"chave": "OFFLINE", "rotulo": "Offline", "nivel": "critico", "colunas": list(colunas), "total": n, "itens": [
        {"nome": f"Cliente <{i}> & Cia", "campos": ["1"] * len(colunas), "ha": "2 dias", "desde": None} for i in range(n)], **campos}


def _maquina(nome, blocos=(), online=True, **campos):
    return {"nome": nome, "online": online, "ativa": True, "offline": None if online else {"ha": "3 dias"},
            "blocos": list(blocos), **campos}


def test_hora_em_brasilia():
    assert r.hora_brasilia("2026-12-15T17:31:00") == "15/12/2026 14:31"
    assert r.hora_brasilia(None) == "sem leitura"


@pytest.mark.parametrize("tipo,dados", [
    ("OLT", OLT), ("NVR", {"cameras": CAMERAS, "leitura": "2026-12-15T17:00:00"}),
    ("DEFENSE", {"cameras": CAMERAS}), ("DIGIFORT", {"cameras": []}), ("PABX", PABX),
    ("OLT", {}), ("PABX", {}), ("ANTENA", {}),
    ("ANTENA", {"antenas": [{"nome": "Salão", "mac": "AA:BB", "status": "OFFLINE", "ping_ms": None}]}),
    ("DEFENSE", {"cameras": [], "alarmes": {"alarmes": [{"nome": "Central", "status": 1, "particoes": [{"armada": True}]}]}}),
])
def test_gera_pdf_valido(tipo, dados):
    pdf = r.gerar_pdf(tipo, "Equip", "Navarro", "SRV", "10.0.0.1", dados, [_bloco(9, [_situacao(2)])])
    assert pdf.startswith(b"%PDF")


def test_tipo_sem_relatorio():
    with pytest.raises(ValueError):
        r.gerar_pdf("MIKROTIK", "A", None, None, None, {}, [])


def test_pdf_grande_tem_varias_paginas():
    onus = [{"nome": f"Cliente {i}", "mac": f"AA:{i:04X}", "estado": "ONLINE"} for i in range(400)]
    pdf = r.gerar_pdf("OLT", "OLT", None, None, None, {"olts": [{"nome": "O", "onus": onus}]}, [_bloco(400)])
    assert pdf.count(b"/Type /Page\n") + pdf.count(b"/Type /Page ") >= 5


def test_nome_do_arquivo():
    assert r.nome_do_arquivo("OLT", "OLT Central/1") == "OLT_OLT_Central_1_" + r.nome_do_arquivo("x", "y")[-14:]


def test_relatorio_geral_do_setor():
    from services.relatorio_pdf import gerar_pdf_setor
    olt = {"olts": [{"nome": "A", "onus": [{"nome": "x", "estado": "ONLINE"}, {"nome": "y", "estado": "SEM_ENERGIA"}]}]}
    maquinas = [
        {"situacao": _maquina("PC1", [_bloco(2, [_situacao(1)]), _bloco(0, erro="sem resposta", erro_ha="2 dias")]),
         "ultimo_contato": "2026-12-16T12:00:00",
         "equipamentos": [{"tipo": "OLT", "nome": "OLT", "ip": "1.1.1.1", "dados": olt},
                          {"tipo": "NVR", "nome": "NVR", "ip": "2.2.2.2", "dados": {"cameras": CAMERAS}},
                          {"tipo": "MIKROTIK", "nome": "RB", "ip": "3", "dados": {}}]},
        {"situacao": _maquina("PC2", online=False), "ultimo_contato": None, "equipamentos": []}]
    assert gerar_pdf_setor("Navarro", "Setor", maquinas).startswith(b"%PDF")
    assert gerar_pdf_setor("Vazio", "Cliente", []).startswith(b"%PDF")  # sem máquinas também gera


def test_texto_dos_problemas_no_resumo():
    assert "Offline: 1" in r._texto_problemas(_bloco(5, [_situacao(1)]))
    assert "Sem problemas" in r._texto_problemas(_bloco(5))
    assert "Sem leitura ainda" in r._texto_problemas(_bloco(0))
    assert "Falha na leitura há 2 dias" in r._texto_problemas(_bloco(0, erro="x", erro_ha="2 dias"))


@pytest.mark.parametrize("colunas", [(), ("IP",), ("Canal", "IP"), ("Porta", "MAC / Serial", "Sinal")])
def test_lista_da_situacao_respeita_o_limite(colunas):
    historia = r._listas_do_bloco(_bloco(9, [_situacao(9, colunas)]), limite=4)
    tabela = next(f for f in historia if type(f).__name__ == "LongTable" or hasattr(f, "_cellvalues"))
    assert len(tabela._cellvalues) == 1 + 4 and len(tabela._cellvalues[0]) == len(colunas) + 3
    assert "Mostrando os 4" in historia[-1].text and abs(sum(r._LARGURAS_SITUACAO[len(colunas)]) - 1) < .001


def test_camera_da_galeria_sem_gravar_ha_5_dias_usa_o_calculo_da_rota():
    """A lista da Galeria não traz o mapa na raiz: antes o PDF nunca mostrava "há 5+ dias"."""
    assert r._prolongada({"status_gravacao": "SEM_GRAVACAO", "sem_gravacao_prolongada": True, "gravacao": {}})
    assert not r._prolongada({"status_gravacao": "SEM_GRAVACAO", "sem_gravacao_prolongada": False})
    assert r._prolongada({"status_gravacao": "SEM_GRAVACAO", "mapa": "░" * 5})
