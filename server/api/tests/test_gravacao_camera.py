"""Sem gravação hoje (amarelo) x sem gravação há 5+ dias (vermelho), em todos os lugares que mostram a câmera."""
from datetime import datetime
from types import SimpleNamespace
from uuid import uuid4

import pytest

from services.gravacao_camera import (
    ROTULO_SEM_GRAVACAO_HOJE,
    ROTULO_SEM_GRAVACAO_PROLONGADA,
    rotulo_sem_gravacao,
    sem_gravacao_prolongada,
    texto_contagem_sem_gravacao,
)


def _cam(nome, mapa=None, status="SEM_GRAVACAO", com="ONLINE", canal=1):
    return {"canal": canal, "nome": nome, "ip": "10.0.0.1", "online": com == "ONLINE", "status_comunicacao": com,
            "status_gravacao": status, "mapa": mapa}


HOJE = _cam("SoHoje", "█" * 14 + "░", canal=1)
CINCO = _cam("CincoDias", "█" * 10 + "░" * 5, canal=2)
GRAVANDO = _cam("Gravando", "█" * 15, status="COM_GRAVACAO", canal=3)
FORA = _cam("Fora", "░" * 15, com="OFFLINE", canal=4)
TODAS = [HOJE, CINCO, GRAVANDO, FORA]


@pytest.mark.parametrize("mapa, esperado", [
    ("█" * 14 + "░", False),
    ("█" * 11 + "░" * 4, False),            # 4 dias ainda é amarelo
    ("█" * 10 + "░" * 5, True),             # hoje e os 4 anteriores
    ("░" * 15, True),
    ("█" * 10 + "▒░░░░", False),            # gravou um pouco há 4 dias
    ("█" * 10 + "?░░░░", False),            # dia não verificado não prova que não gravou
    ("█" * 10 + "·░░░░", False),            # dia ainda não lido (Digifort)
    ("░░░", False), ("", False), (None, False),
])
def test_regra_dos_cinco_dias(mapa, esperado):
    cam = _cam("X", mapa)
    assert sem_gravacao_prolongada(cam) is esperado
    assert rotulo_sem_gravacao(cam) == (ROTULO_SEM_GRAVACAO_PROLONGADA if esperado else ROTULO_SEM_GRAVACAO_HOJE)


@pytest.mark.parametrize("status", ["COM_GRAVACAO", "NAO_VERIFICADO", None])
def test_so_vale_para_camera_sem_gravacao(status):
    assert sem_gravacao_prolongada(_cam("X", "░" * 15, status=status)) is False


def test_texto_da_contagem():
    assert texto_contagem_sem_gravacao(0, 0) == ""
    assert texto_contagem_sem_gravacao(2, 0) == "2 sem gravação hoje"
    assert texto_contagem_sem_gravacao(3, 1) == "2 sem gravação hoje · 1 sem gravação há 5+ dias"
    assert texto_contagem_sem_gravacao(1, 1) == "1 sem gravação há 5+ dias"


def test_contadores_e_consulta_da_ia():
    from services import consultas
    from services.dashboards import widgets

    eq = SimpleNamespace(last_recording_status=TODAS)
    for cnt in (consultas.contar_cameras(TODAS), widgets.contar_cameras(eq), widgets.contar_status_cameras(eq)):
        assert (cnt["total"], cnt["offline"], cnt["sem_gravacao"], cnt["sem_gravacao_prolongada"]) == (4, 1, 2, 1)

    m = SimpleNamespace(id=uuid4(), name="M", customer=None)
    e = SimpleNamespace(id=uuid4(), name="D", tipo="DIGIFORT")
    cam = consultas._camera_publica(CINCO, m, e, datetime.utcnow())
    assert cam["situacao"] == "SEM_GRAVACAO"  # o código e o filtro continuam os mesmos
    assert cam["sem_gravacao_prolongada"] is True and cam["sem_gravacao_texto"] == ROTULO_SEM_GRAVACAO_PROLONGADA
    assert "sem_gravacao_prolongada" not in consultas._camera_publica(FORA, m, e, datetime.utcnow())


def test_secoes_nivel_critico():
    from services.secoes import objetos_do_equipamento
    nvr = SimpleNamespace(tipo="NVR", name="N", last_recording_status=TODAS)
    vistos = {o["nome"]: (o["estado"], o["nivel"]) for o in objetos_do_equipamento(nvr, datetime.utcnow())}
    assert vistos["SoHoje"] == (ROTULO_SEM_GRAVACAO_HOJE, "atencao")
    assert vistos["CincoDias"] == (ROTULO_SEM_GRAVACAO_PROLONGADA, "critico")
    assert vistos["Fora"][0] == "Offline"


def test_email_separa_os_dois_casos():
    from services.email_service import _build_camera_section
    antigo = {"canal": 5, "nome": "AgenteAntigo", "online": True, "mapa": "░" * 15}  # sem status_gravacao
    sem_ip = _cam("SemIp", "░" * 15, com="NAO_VERIFICADO")
    texto = _build_camera_section([{"nome": "D", "tipo": "DIGIFORT", "status": "OK", "cameras": TODAS + [antigo, sem_ip]}], 2)
    assert "⚠️ SoHoje: Online, mas sem gravação hoje" in texto
    assert "❌ CincoDias: Online, mas sem gravação há 5+ dias" in texto
    assert "❌ AgenteAntigo: Online, mas sem gravação há 5+ dias" in texto
    assert "❌ SemIp: Sem gravação há 5+ dias (comunicação não verificada)" in texto
    assert "Câmeras online sem gravação hoje: 1\n" in texto and "Câmeras online sem gravação há 5+ dias: 2\n" in texto


def test_pdf_conta_e_gera_com_os_dois_casos():
    from services import situacao_atual
    from services.relatorio_pdf import _texto_problemas, gerar_pdf
    nvr = SimpleNamespace(id=uuid4(), name="D", tipo="NVR", gravacao_lida_em=None)
    bloco = situacao_atual._cameras(nvr, TODAS, datetime.utcnow(), {})
    totais = {s["chave"]: s["total"] for s in bloco["situacoes"]}
    assert totais == {"OFFLINE": 1, "SEM_GRAVACAO_PROLONGADA": 1, "SEM_GRAVACAO": 1}
    texto = _texto_problemas(bloco)
    assert f"{ROTULO_SEM_GRAVACAO_HOJE}: 1" in texto and f"{ROTULO_SEM_GRAVACAO_PROLONGADA}: 1" in texto
    assert gerar_pdf("NVR", "D", None, None, None, {"cameras": TODAS}, [bloco]).startswith(b"%PDF")


def test_galeria_digifort_sem_pasta_nunca_e_prolongada():
    """Sem pasta de gravação, o agente deduz o mapa inteiro de um ping: não prova 5 dias sem gravar."""
    from routers.equipamentos import _prolongada_na_galeria
    digifort, defense = SimpleNamespace(tipo="DIGIFORT"), SimpleNamespace(tipo="DEFENSE")
    assert _prolongada_na_galeria(digifort, CINCO) is False
    assert _prolongada_na_galeria(digifort, {**CINCO, "pasta_gravacao": "17"}) is True
    assert _prolongada_na_galeria(defense, CINCO) is True
