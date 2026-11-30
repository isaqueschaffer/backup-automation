"""Agenda do backup e o "esperado × realizado" (REGRA-001: tudo naive, UTC no banco).

Agenda = frequência + horário, nos três níveis (30/11/2026):
- DIARIA: todo dia no horário;
- SEMANAL: um dia da semana (`dia_semana` 0=segunda .. 6=domingo) no horário;
- MENSAL: um dia do mês (`dia_mes` 1..28, existe em todo mês) no horário.

Herança: Cliente -> Máquina -> Equipamento. A máquina de um Cliente usa a agenda do Cliente (é copiada para ela); o
equipamento sem agenda própria (`NVR.agenda` NULL) usa a da máquina. Câmeras e antenas não fazem backup.

O agente agenda pela hora local da máquina (`utc_offset_min` da telemetria; sem ele, Brasília). Usado pela recuperação
de backup perdido (routers/agent.py), pelas rodadas do Cliente (services/backup_runs.py) e pela Visão Geral.
"""
from datetime import date, datetime, time, timedelta
from typing import Iterable, List, Optional, Tuple

from services.datas import para_utc_naive

OFFSET_UTC_PADRAO_MIN = -180  # Brasília (UTC-3): agentes < 1.1.34 não informam o fuso
RECUPERACAO_TOLERANCIA_MIN = 30  # a recuperação só considera o horário "perdido" 30 min depois dele
ATRASO_SEM_BACKUP_MIN = 120  # a Visão Geral só aponta "sem backup" 2 h depois do horário (fila do Cliente leva tempo)
ONLINE_LIMITE_S = 180  # igual a routers/machines.check_machine_online

FREQUENCIAS = ("DIARIA", "SEMANAL", "MENSAL")
TIPOS_SEM_BACKUP = ("CAMERA", "ANTENA")  # só monitoramento: o agente não faz backup deles
DIAS_SEMANA = ("segunda", "terça", "quarta", "quinta", "sexta", "sábado", "domingo")
DIA_MES_MAX = 28
_BUSCA_MAX_DIAS = 40  # mensal: a ocorrência anterior está no máximo ~31 dias atrás


def _int(valor) -> Optional[int]:
    if isinstance(valor, bool):
        return None
    try:
        return int(valor)
    except (TypeError, ValueError):
        return None


def montar_agenda(frequencia, hora, minuto, dia_semana=None, dia_mes=None) -> Optional[dict]:
    """Agenda normalizada {frequencia, hora, minuto, dia_semana, dia_mes}. Horário inválido: None. Frequência
    desconhecida vira DIARIA; dia faltando ou fora da faixa vira o primeiro (segunda / dia 1)."""
    h, m = _int(hora), _int(minuto)
    if h is None or m is None or not (0 <= h <= 23 and 0 <= m <= 59):
        return None
    freq = str(frequencia or "DIARIA").strip().upper()
    if freq not in FREQUENCIAS:
        freq = "DIARIA"
    agenda = {"frequencia": freq, "hora": h, "minuto": m, "dia_semana": None, "dia_mes": None}
    if freq == "SEMANAL":
        ds = _int(dia_semana)
        agenda["dia_semana"] = ds if ds is not None and 0 <= ds <= 6 else 0
    elif freq == "MENSAL":
        dm = _int(dia_mes)
        agenda["dia_mes"] = dm if dm is not None and 1 <= dm <= DIA_MES_MAX else 1
    return agenda


def agenda_de_dict(dados) -> Optional[dict]:
    """Agenda própria de um equipamento (JSON do banco ou do corpo da requisição); inválida ou vazia: None."""
    if not isinstance(dados, dict):
        return None
    return montar_agenda(dados.get("frequencia"), dados.get("hora"), dados.get("minuto"),
                         dados.get("dia_semana"), dados.get("dia_mes"))


def agenda_do_registro(registro) -> Optional[dict]:
    """Agenda gravada num Cliente ou numa Máquina (horário em backup_hour/backup_minute)."""
    return montar_agenda(getattr(registro, "agenda_frequencia", None), getattr(registro, "backup_hour", None),
                         getattr(registro, "backup_minute", None), getattr(registro, "agenda_dia_semana", None),
                         getattr(registro, "agenda_dia_mes", None))


def aplicar_agenda(registro, agenda: dict) -> bool:
    """Grava a agenda num Cliente ou numa Máquina. Retorna True se algo mudou."""
    novos = {
        "backup_hour": agenda["hora"], "backup_minute": agenda["minuto"],
        "agenda_frequencia": agenda["frequencia"], "agenda_dia_semana": agenda["dia_semana"],
        "agenda_dia_mes": agenda["dia_mes"],
    }
    mudou = False
    for campo, valor in novos.items():
        if getattr(registro, campo, None) != valor:
            setattr(registro, campo, valor)
            mudou = True
    return mudou


def agenda_da_maquina(machine) -> Optional[dict]:
    """A agenda que vale para a máquina: a do Cliente, se tiver um; senão a dela."""
    customer = getattr(machine, "customer", None)
    return agenda_do_registro(customer if customer is not None else machine)


def agenda_do_equipamento(equipamento, machine=None) -> Optional[dict]:
    """A agenda própria do equipamento ou, sem ela, a da máquina."""
    propria = agenda_de_dict(getattr(equipamento, "agenda", None))
    if propria is not None:
        return propria
    machine = machine if machine is not None else getattr(equipamento, "machine", None)
    return agenda_da_maquina(machine) if machine is not None else None


def faz_backup(equipamento) -> bool:
    """Equipamento ativo que entra no backup (câmeras e antenas são só monitoramento)."""
    tipo = str(getattr(equipamento, "tipo", None) or "NVR").upper()
    return bool(getattr(equipamento, "active", False)) and tipo not in TIPOS_SEM_BACKUP


def descrever_agenda(agenda: Optional[dict]) -> str:
    """Texto curto para logs e e-mails: "diário às 02:00", "toda segunda às 02:00", "todo dia 15 às 02:00"."""
    if not agenda:
        return "sem agenda"
    hora = f"{agenda['hora']:02d}:{agenda['minuto']:02d}"
    if agenda["frequencia"] == "SEMANAL":
        dia = DIAS_SEMANA[agenda["dia_semana"]]
        return f"{'todo' if agenda['dia_semana'] >= 5 else 'toda'} {dia} às {hora}"
    if agenda["frequencia"] == "MENSAL":
        return f"todo dia {agenda['dia_mes']} às {hora}"
    return f"diário às {hora}"


def ocorre_no_dia(agenda: dict, dia: date) -> bool:
    if agenda["frequencia"] == "SEMANAL":
        return dia.weekday() == agenda["dia_semana"]
    if agenda["frequencia"] == "MENSAL":
        return dia.day == agenda["dia_mes"]
    return True


def horario_no_dia(agenda: dict, dia: date) -> datetime:
    return datetime.combine(dia, time(agenda["hora"], agenda["minuto"]))


def e_ocorrencia(agenda: Optional[dict], momento: datetime) -> bool:
    """`momento` (hora local, minuto exato) é um horário desta agenda?"""
    return bool(agenda) and ocorre_no_dia(agenda, momento.date()) and \
        (momento.hour, momento.minute) == (agenda["hora"], agenda["minuto"])


def ultima_ocorrencia(agenda: Optional[dict], agora_local: datetime,
                      tolerancia_min: int = RECUPERACAO_TOLERANCIA_MIN) -> Optional[datetime]:
    """Último horário da agenda (hora local da máquina, naive) que já passou há mais de `tolerancia_min`."""
    if not agenda:
        return None
    limite = agora_local - timedelta(minutes=tolerancia_min)
    dia = limite.date()
    for _ in range(_BUSCA_MAX_DIAS):
        if ocorre_no_dia(agenda, dia):
            horario = horario_no_dia(agenda, dia)
            if horario < limite:
                return horario
        dia -= timedelta(days=1)
    return None


def proxima_ocorrencia(agenda: Optional[dict], depois_local: datetime) -> Optional[datetime]:
    """Próximo horário da agenda estritamente depois de `depois_local` (hora local, naive)."""
    if not agenda:
        return None
    dia = depois_local.date()
    for _ in range(_BUSCA_MAX_DIAS):
        if ocorre_no_dia(agenda, dia):
            horario = horario_no_dia(agenda, dia)
            if horario > depois_local:
                return horario
        dia += timedelta(days=1)
    return None


def ultimo_horario_agendado(agora_local: datetime, hora: int, minuto: int,
                            tolerancia_min: int = RECUPERACAO_TOLERANCIA_MIN) -> Optional[datetime]:
    """Último horário diário (hora local) que já passou há mais de `tolerancia_min`: o de hoje, se já passou, senão o
    de ontem (ou anteontem, quando o de ontem ainda está dentro da tolerância)."""
    return ultima_ocorrencia(montar_agenda("DIARIA", hora, minuto), agora_local, tolerancia_min)


def horario_da_maquina(machine) -> tuple:
    """(hora, minuto) que o agente usa: o do Cliente, se a máquina tiver um; senão o dela."""
    if machine.customer is not None:
        return machine.customer.backup_hour, machine.customer.backup_minute
    return machine.backup_hour, machine.backup_minute


def offset_utc_min(telemetria_ping, telemetria_maquina) -> int:
    """Fuso local da máquina em minutos em relação ao UTC (`utc_offset_min` da telemetria, agente >= 1.1.34):
    o do corpo do ping ou, se ausente, o último gravado na máquina. Fora de -720..840 ou inválido: -180."""
    valor = None
    for tel in (telemetria_ping, telemetria_maquina):
        if isinstance(tel, dict) and tel.get("utc_offset_min") is not None:
            valor = tel.get("utc_offset_min")
            break
    if isinstance(valor, bool):
        return OFFSET_UTC_PADRAO_MIN
    try:
        offset = int(valor)
    except (TypeError, ValueError):
        return OFFSET_UTC_PADRAO_MIN
    return offset if -720 <= offset <= 840 else OFFSET_UTC_PADRAO_MIN


def equipamentos_atrasados(machine, agora_utc: datetime, offset_min: int,
                           tolerancia_min: int) -> List[Tuple[object, datetime]]:
    """Equipamentos da máquina que não fizeram backup desde o último horário da sua agenda (passado há mais de
    `tolerancia_min`): lista de (equipamento, horário perdido em UTC naive).

    "Fez backup" = um relatório trouxe o equipamento depois do horário (`ultimo_backup_em`). Equipamento ainda sem esse
    registro (antes de 30/11/2026, ou nunca reportado) usa o último backup da máquina."""
    agora_local = agora_utc + timedelta(minutes=offset_min)
    ultimo_maquina = para_utc_naive(getattr(machine, "last_backup_at", None))
    criada = para_utc_naive(getattr(machine, "created_at", None))
    saida = []
    for eq in (getattr(machine, "equipamentos", None) or []):
        if not faz_backup(eq):
            continue
        perdido_local = ultima_ocorrencia(agenda_do_equipamento(eq, machine), agora_local, tolerancia_min)
        if perdido_local is None:
            continue
        perdido_utc = perdido_local - timedelta(minutes=offset_min)
        feito = para_utc_naive(getattr(eq, "ultimo_backup_em", None)) or ultimo_maquina
        if feito is not None and feito >= perdido_utc:
            continue
        if feito is None and criada is not None and criada > perdido_utc:
            continue  # cadastrada depois do horário: o primeiro backup ainda não era esperado
        saida.append((eq, perdido_utc))
    return saida


def inicio_do_dia_brasilia_utc(agora_utc: Optional[datetime] = None) -> datetime:
    """Meia-noite de hoje em Brasília, em UTC naive (o "hoje" que o painel mostra)."""
    agora_utc = agora_utc or datetime.utcnow()
    dia_brt: date = (agora_utc + timedelta(minutes=OFFSET_UTC_PADRAO_MIN)).date()
    return datetime.combine(dia_brt, time.min) - timedelta(minutes=OFFSET_UTC_PADRAO_MIN)


def maquina_online(machine, agora_utc: datetime) -> bool:
    visto = para_utc_naive(machine.last_seen)
    return bool(machine.active and visto and (agora_utc - visto).total_seconds() < ONLINE_LIMITE_S)


def sem_backup_desde_o_agendado(machine, agora_utc: Optional[datetime] = None,
                                atraso_min: int = ATRASO_SEM_BACKUP_MIN) -> Optional[dict]:
    """Se a máquina ativa tem equipamento que não fez backup desde o último horário da agenda dele (passado há mais
    de `atraso_min`), devolve o resumo para a Visão Geral (o horário perdido mais antigo); senão None."""
    if not machine.active:
        return None
    agora_utc = agora_utc or datetime.utcnow()
    offset = offset_utc_min(None, machine.telemetry)
    atrasados = equipamentos_atrasados(machine, agora_utc, offset, atraso_min)
    if not atrasados:
        return None
    agendado_utc = min(p for _, p in atrasados)
    return {
        "machine_id": machine.id,
        "machine_name": machine.name,
        "customer_id": machine.customer_id,
        "customer_name": machine.customer.name if machine.customer is not None else None,
        "agendado_em": agendado_utc,
        "minutos_de_atraso": int((agora_utc - agendado_utc).total_seconds() // 60),
        "last_backup_at": para_utc_naive(machine.last_backup_at),
        "last_backup_status": machine.last_backup_status,
        "online": maquina_online(machine, agora_utc),
        "last_seen": para_utc_naive(machine.last_seen),
        "equipamentos": [getattr(eq, "name", "?") for eq, _ in atrasados],
    }


def maquinas_do_horario(maquinas: Iterable, agendado_utc: datetime) -> List[str]:
    """Ids (texto) das máquinas ativas com algum equipamento cuja agenda cai em `agendado_utc` (cada máquina no seu
    fuso): são as esperadas na rodada agendada desse horário."""
    ids = []
    for m in maquinas:
        if not getattr(m, "active", False):
            continue
        local = agendado_utc + timedelta(minutes=offset_utc_min(None, getattr(m, "telemetry", None)))
        if any(faz_backup(eq) and e_ocorrencia(agenda_do_equipamento(eq, m), local)
               for eq in (getattr(m, "equipamentos", None) or [])):
            ids.append(str(m.id))
    return ids
