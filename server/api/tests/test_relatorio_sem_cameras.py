"""Relatório de backup sem câmeras (POST /agent/backup/report): os agentes mandam [] tanto quando não conseguiram ler
as câmeras quanto quando o equipamento não tem nenhuma. Só o relatório OK pode esvaziar a lista conhecida."""
from datetime import datetime, timedelta

import pytest

from models import Backup
from routers.agent import receive_backup_report
from schemas import BackupReportCreate, NVRResult
from tests.test_leitura_cameras import _banco, _camera, _maquina_e_nvr

LIDA_EM = datetime(2026, 12, 29, 16, 4)
MOTIVO = "câmeras e gravação não lidas (o NVR parou de responder depois da configuração)"


def _relatorio(status, cameras, tipo="NVR", motivo=None):
    """Envia o relatório de um equipamento que já tinha duas câmeras conhecidas; devolve (db, equipamento)."""
    db = _banco()
    machine, nvr = _maquina_e_nvr(db)
    nvr.tipo = tipo
    nvr.last_recording_status = [
        {**_camera(9, mapa="█" * 15, gravacao="COM_GRAVACAO"), "imagem_noite": "OK"},
        {**_camera(11, online=False, mapa="░" * 15, gravacao="SEM_GRAVACAO"), "offline_desde": "2026-12-20T10:00:00"},
    ]
    nvr.gravacao_lida_em = LIDA_EM
    db.commit()
    agora = datetime.utcnow()
    receive_backup_report(BackupReportCreate(
        started_at=agora - timedelta(minutes=5), finished_at=agora, status="OK" if status == "OK" else "PARTIAL",
        nvr_results=[NVRResult(nome=nvr.name, tipo=tipo, status=status, cameras=cameras, motivo=motivo)],
        trigger="scheduled"), machine, db)
    db.refresh(nvr)
    return db, nvr


@pytest.mark.parametrize("status,cameras,tipo", [
    ("PARCIAL", [], "NVR"),            # NVR entregou a configuração e travou antes de listar as câmeras
    ("PARCIAL", None, "NVR"),
    ("ERRO", [], "NVR"),
    ("SEM_ARQUIVOS", [], "DEFENSE"),   # sem arquivo de backup e sem resposta da API das câmeras
])
def test_cameras_nao_lidas_mantem_a_lista_como_nao_verificada(status, cameras, tipo):
    db, nvr = _relatorio(status, cameras, tipo, MOTIVO)
    lista = nvr.last_recording_status
    assert [c["canal"] for c in lista] == [9, 11]
    assert all(c["status_gravacao"] == c["status_comunicacao"] == "NAO_VERIFICADO" and c["online"] is None for c in lista)
    # O que já se sabia continua: mapa, imagem da noite e desde quando está offline
    assert lista[0]["mapa"] == "█" * 15 and lista[0]["imagem_noite"] == "OK"
    assert lista[1]["offline_desde"] == "2026-12-20T10:00:00"
    # A gravação não foi lida agora, mas o backup conta
    assert nvr.gravacao_lida_em == LIDA_EM and nvr.ultimo_backup_em is not None
    resultado = db.query(Backup).filter(Backup.machine_id == nvr.machine_id).one().nvr_results[0]
    assert resultado["status"] == status and resultado["motivo"] == MOTIVO
    db.close()


def test_relatorio_ok_sem_cameras_esvazia_a_lista():
    db, nvr = _relatorio("OK", [])
    assert nvr.last_recording_status == [] and nvr.gravacao_lida_em > LIDA_EM
    db.close()


def test_parcial_com_cameras_continua_substituindo_a_lista():
    db, nvr = _relatorio("PARCIAL", [_camera(9, mapa="█" * 15, gravacao="COM_GRAVACAO")])
    assert [(c["canal"], c["status_gravacao"]) for c in nvr.last_recording_status] == [(9, "COM_GRAVACAO")]
    assert nvr.gravacao_lida_em > LIDA_EM
    db.close()
