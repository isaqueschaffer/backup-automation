"""Controladora RAID (perccli/MegaCli, agente >= 1.1.89) no filtro público do dashboard e nos alertas de disco."""
from types import SimpleNamespace

from services.dashboards.telemetria import discos_fisicos_publicos
from services.notificacoes import situacoes_discos

FISICOS = {
    "disponivel": True, "motivo": None, "lido_ha_min": 3,
    "controladoras": [{"modelo": "PERC H700 Integrated", "ferramenta": "MegaCli64.exe",
                       "bateria": {"estado": "Precisa trocar", "ok": False}}],
    "discos": [
        {"id": "0", "modelo": "Dell VIRTUAL DISK", "serial": "6842b2b0", "raid": True, "virtual": False,
         "nivel": "err", "motivos": ["RAID 5 degradado"], "vd": "c0/v0", "raid_nivel": "RAID 5",
         "raid_estado": "Degradado", "raid_membros": 3, "unidades": ["C:"]},
        {"id": "c0-32-2", "modelo": "SEAGATE ST1000NM0001 (slot 32:2)", "serial": "", "nivel": "err",
         "motivos": ["Disco com falha na controladora (slot 32:2)"], "na_controladora": True, "slot": "32:2",
         "estado": "Com falha", "vd_membro": "c0/v0", "erros_midia": 4},
    ],
}


def test_filtro_publico_leva_o_raid_sem_serie():
    p = discos_fisicos_publicos(FISICOS)
    vd, membro = p["discos"]
    assert (vd["vd"], vd["raid_nivel"], vd["raid_estado"], vd["raid_membros"]) == ("c0/v0", "RAID 5", "Degradado", 3)
    assert (membro["slot"], membro["estado"], membro["vd_membro"], membro["na_controladora"], membro["erros_midia"]) == (
        "32:2", "Com falha", "c0/v0", True, 4)
    assert "serial" not in vd and "id" not in membro
    assert p["controladoras"][0]["bateria"] == {"estado": "Precisa trocar", "ok": False}


def test_alerta_por_disco_do_raid():
    m = SimpleNamespace(name="GTR SERVER OLT", telemetry={"discos_fisicos": FISICOS})
    s = situacoes_discos(m)
    assert set(s) == {"6842b2b0", "disco-c0-32-2"}
    assert "RAID 5 degradado" in s["6842b2b0"][1]


def test_inventario_marca_o_volume_e_os_discos_do_raid():
    from services.hardware import discos_da_maquina
    tele = {"discos_fisicos": {"discos": [
        {"modelo": "Dell VIRTUAL DISK", "tamanho": 1999844147200, "raid": True, "nivel": "indisponivel"},
        {"modelo": "ST2000DM001-1ER164", "tipo": "HDD", "tamanho": 2000398934016, "vd_membro": "smartctl/v0", "nivel": "warn"},
        {"modelo": "WDC WD40PURZ", "tipo": "HDD", "tamanho": 4000787030016, "nivel": "ok"},
    ]}}
    vol, membro, avulso = discos_da_maquina(tele)
    assert (vol.get("volume_raid"), membro.get("no_raid"), membro["tamanho_gb"]) == (True, True, 2000)
    assert "volume_raid" not in avulso and "no_raid" not in avulso
