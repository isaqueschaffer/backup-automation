"""Nova checagem da gravação feita pelo agente depois do backup (POST /agent/cameras/gravacao)."""
import uuid
from datetime import date, datetime, timedelta

import pytest
from pydantic import ValidationError

from models import Backup
from routers.agent import receive_gravacao_reverificada
from schemas import GravacaoReverificada
from services.gravacao_camera import completar_gravacao
from tests.test_leitura_cameras import _banco, _camera, _maquina_e_nvr

HOJE = date(2026, 12, 29)
LIDA_EM = datetime(2026, 12, 29, 16, 4)


def _d(n):
    return (HOJE - timedelta(days=n)).isoformat()


def _cam(canal, mapa, **extra):
    """Câmera como o agente manda; o último caractere do mapa é HOJE."""
    n = len(mapa)
    dias = lambda s: [_d(n - 1 - i) for i in reversed(range(n)) if mapa[i] == s]  # noqa: E731
    status = {"█": "COM_GRAVACAO", "░": "SEM_GRAVACAO", "?": "NAO_VERIFICADO"}[mapa[-1]]
    return {**_camera(canal, mapa=mapa, gravacao=status), "total_dias": mapa.count("█"), "dias_com_gravacao": dias("█"),
            "dias_nao_verificados": dias("?"), "dias_gravados": None, **extra}


def test_completa_so_os_dias_que_faltavam():
    cam = _cam(11, "????????????█??")  # MURO EXTERNO 01 em 29/12
    nova = completar_gravacao(cam, {_d(0), _d(1), _d(2)}, {_d(14)}, 33)
    assert nova["mapa"] == "░???????????███"
    assert nova["status_gravacao"] == "COM_GRAVACAO" and nova["total_dias"] == 3 and nova["dias_gravados"] == 33
    assert nova["dias_com_gravacao"] == [_d(0), _d(1), _d(2)]
    assert nova["dias_nao_verificados"] == [_d(n) for n in range(3, 14)]
    assert cam["mapa"] == "????????????█??"  # não altera o original


def test_hoje_sem_gravacao_e_hoje_ainda_sem_resposta():
    assert completar_gravacao(_cam(1, "██?"), set(), {_d(0)})["status_gravacao"] == "SEM_GRAVACAO"
    so_antigo = completar_gravacao(_cam(1, "?█?"), {_d(2)}, set())
    assert so_antigo["mapa"] == "██?" and so_antigo["status_gravacao"] == "NAO_VERIFICADO"


def test_nunca_reescreve_dia_ja_verificado_nem_total_conhecido():
    assert completar_gravacao(_cam(1, "███", dias_gravados=30), set(), {_d(0), _d(1)}, 5) is None
    assert completar_gravacao(_cam(1, "░░░", dias_gravados=0), {_d(0)}, set()) is None
    # Mapa e lista que não batem (agente antigo, Digifort): não arrisca
    assert completar_gravacao({"mapa": "??", "dias_nao_verificados": []}, {_d(0)}, set()) is None
    assert completar_gravacao({"canal": 1}, {_d(0)}, set()) is None


def test_rota_atualiza_sem_contar_como_backup_e_so_na_propria_maquina():
    db = _banco()
    machine, nvr = _maquina_e_nvr(db)
    outra, _ = _maquina_e_nvr(db)
    nvr.last_recording_status = [_cam("1", "███"), _cam("11", "?█?", offline_desde=None), _cam("12", "???")]
    nvr.gravacao_lida_em = LIDA_EM
    db.commit()
    corpo = GravacaoReverificada(equipamento_id=nvr.id, cameras=[
        {"canal": "11", "dias_com_gravacao": [_d(0)], "dias_sem_gravacao": [_d(2)], "dias_gravados": 197},
        {"canal": 99, "dias_com_gravacao": [_d(0)]}])

    assert receive_gravacao_reverificada(corpo, machine=outra, db=db) == {"status": "ignorado", "atualizadas": 0}
    assert receive_gravacao_reverificada(corpo, machine=machine, db=db) == {"status": "ok", "atualizadas": 1}
    db.refresh(nvr)
    um, onze, doze = nvr.last_recording_status
    assert (onze["mapa"], onze["status_gravacao"], onze["dias_gravados"]) == ("░██", "COM_GRAVACAO", 197)
    assert um["mapa"] == "███" and doze["status_gravacao"] == "NAO_VERIFICADO"
    assert nvr.gravacao_lida_em == LIDA_EM  # é a data do mapa: não muda
    assert nvr.ultimo_backup_em is None and db.query(Backup).filter(Backup.machine_id == machine.id).count() == 0
    # Repetir o mesmo envio não muda nada
    assert receive_gravacao_reverificada(corpo, machine=machine, db=db)["atualizadas"] == 0


def test_data_invalida_e_recusada():
    with pytest.raises(ValidationError):
        GravacaoReverificada(equipamento_id=uuid.uuid4(), cameras=[{"canal": 1, "dias_com_gravacao": ["ontem"]}])
