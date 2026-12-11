"""Agenda diária/semanal/mensal por Cliente, Máquina e Equipamento (30/11/2026): herança, último horário perdido,
equipamentos atrasados (recuperação e Visão Geral) e as máquinas esperadas na rodada de cada horário."""
from datetime import datetime
from types import SimpleNamespace

from services.agenda import (
    agenda_do_equipamento,
    descrever_agenda,
    equipamentos_atrasados,
    maquinas_do_horario,
    montar_agenda,
    proxima_ocorrencia,
    sem_backup_desde_o_agendado,
    ultima_ocorrencia,
)

UTC0 = {"utc_offset_min": 0}


def _eq(nome, agenda=None, tipo="NVR", ultimo=None, active=True, id_=None):
    return SimpleNamespace(id=id_ or nome, name=nome, tipo=tipo, agenda=agenda, ultimo_backup_em=ultimo, active=active)


def _maquina(equipamentos, customer=None, **kw):
    base = dict(id="m1", name="Servidor", active=True, equipamentos=equipamentos, customer=customer,
                customer_id=None, backup_hour=2, backup_minute=0, agenda_frequencia="DIARIA", agenda_dia_semana=None,
                agenda_dia_mes=None, telemetry=UTC0, last_backup_at=None, last_backup_status=None, last_seen=None,
                created_at=datetime(2026, 1, 1))
    base.update(kw)
    return SimpleNamespace(**base)


def test_montar_normaliza():
    assert montar_agenda("SEMANAL", 3, 0) == {"frequencia": "SEMANAL", "hora": 3, "minuto": 0, "dia_semana": 0,
                                              "dia_mes": None}
    assert montar_agenda("MENSAL", 3, 0, dia_semana=4, dia_mes=31)["dia_mes"] == 1
    assert montar_agenda("XPTO", 3, 0)["frequencia"] == "DIARIA"
    assert montar_agenda("DIARIA", 24, 0) is None


def test_ultima_e_proxima_ocorrencia():
    semanal = montar_agenda("SEMANAL", 3, 0, dia_semana=0)  # segunda
    mensal = montar_agenda("MENSAL", 4, 30, dia_mes=1)
    # 30/11/2026 é segunda
    assert ultima_ocorrencia(semanal, datetime(2026, 11, 30, 3, 20)) == datetime(2026, 11, 23, 3, 0)
    assert ultima_ocorrencia(semanal, datetime(2026, 11, 30, 3, 31)) == datetime(2026, 11, 30, 3, 0)
    assert ultima_ocorrencia(mensal, datetime(2026, 11, 30, 10, 0)) == datetime(2026, 11, 1, 4, 30)
    assert proxima_ocorrencia(mensal, datetime(2026, 11, 30, 10, 0)) == datetime(2026, 12, 1, 4, 30)


def test_heranca_cliente_maquina_equipamento():
    cliente = SimpleNamespace(name="C", backup_hour=23, backup_minute=0, agenda_frequencia="SEMANAL",
                              agenda_dia_semana=6, agenda_dia_mes=None)
    m = _maquina([], customer=cliente)
    assert agenda_do_equipamento(_eq("a"), m)["dia_semana"] == 6  # sem agenda própria: a do Cliente
    propria = {"frequencia": "MENSAL", "hora": 1, "minuto": 0, "dia_mes": 15}
    assert agenda_do_equipamento(_eq("b", propria), m)["dia_mes"] == 15
    assert descrever_agenda(agenda_do_equipamento(_eq("a"), m)) == "todo domingo às 23:00"
    assert descrever_agenda(montar_agenda("MENSAL", 1, 0, dia_mes=15)) == "todo dia 15 às 01:00"


def test_mensal_nao_fica_atrasado_entre_um_mes_e_outro():
    agora = datetime(2026, 11, 30, 12, 0)  # UTC = hora local (UTC0)
    mensal = {"frequencia": "MENSAL", "hora": 4, "minuto": 30, "dia_mes": 1}
    eqs = [_eq("nvr", ultimo=datetime(2026, 11, 30, 2, 10)), _eq("hik", mensal, ultimo=datetime(2026, 11, 1, 4, 40))]
    assert equipamentos_atrasados(_maquina(eqs), agora, 0, 30) == []
    # O mensal de 01/11 não rodou: só ele está atrasado (o diário rodou hoje)
    eqs[1].ultimo_backup_em = datetime(2026, 10, 1, 4, 40)
    atrasados = equipamentos_atrasados(_maquina(eqs), agora, 0, 30)
    assert [(e.name, p) for e, p in atrasados] == [("hik", datetime(2026, 11, 1, 4, 30))]


def test_camera_antena_e_inativo_nao_contam():
    agora = datetime(2026, 11, 30, 12, 0)
    eqs = [_eq("cam", tipo="CAMERA"), _eq("ant", tipo="ANTENA"), _eq("off", active=False)]
    assert equipamentos_atrasados(_maquina(eqs), agora, 0, 30) == []


def test_sem_registro_por_equipamento_usa_o_da_maquina():
    agora = datetime(2026, 11, 30, 12, 0)
    m = _maquina([_eq("nvr")], last_backup_at=datetime(2026, 11, 30, 2, 5))
    assert equipamentos_atrasados(m, agora, 0, 30) == []
    m.last_backup_at = datetime(2026, 11, 29, 2, 5)
    s = sem_backup_desde_o_agendado(m, agora)
    assert s["agendado_em"] == datetime(2026, 11, 30, 2, 0) and s["equipamentos"] == ["nvr"]


def test_maquinas_esperadas_no_horario():
    semanal = {"frequencia": "SEMANAL", "hora": 3, "minuto": 0, "dia_semana": 0}
    m1 = _maquina([_eq("a")], id="m1")  # diário 02:00
    m2 = _maquina([_eq("b", semanal)], id="m2")  # segunda 03:00
    m3 = _maquina([_eq("c")], id="m3", active=False)
    assert maquinas_do_horario([m1, m2, m3], datetime(2026, 11, 30, 2, 0)) == ["m1"]
    assert maquinas_do_horario([m1, m2, m3], datetime(2026, 11, 30, 3, 0)) == ["m2"]
    assert maquinas_do_horario([m1, m2, m3], datetime(2026, 12, 1, 3, 0)) == []
    # Fuso da máquina: 02:00 em Brasília = 05:00 UTC
    m4 = _maquina([_eq("d")], id="m4", telemetry={"utc_offset_min": -180})
    assert maquinas_do_horario([m4], datetime(2026, 11, 30, 5, 0)) == ["m4"]
