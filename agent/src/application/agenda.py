"""Agenda do backup por equipamento (agente >= 1.1.75), usada pelo serviço do Windows e pelo agente Linux (Mikrotik).

O servidor manda em `GET /agent/config`, para cada equipamento, o `id` e a `agenda` que vale para ele (a própria ou a
herdada da Máquina/Cliente): {frequencia: DIARIA|SEMANAL|MENSAL, hora, minuto, dia_semana (0=segunda..6=domingo),
dia_mes (1..28)}. Em cada horário o agente faz o backup só dos equipamentos agendados nele; os que caem no mesmo
horário saem juntos (mesmo ZIP e mesmo relatório). Servidor antigo (sem `agenda`): todos, todo dia em
backup_hour:backup_minute, como antes. Tudo na hora local da máquina (naive), igual ao agendamento antigo.
"""
from datetime import date, datetime, time, timedelta
from typing import List, Optional, Tuple

from src.core.config import equipamentos_do_config

TIPOS_SEM_BACKUP = ("CAMERA", "ANTENA")  # só monitoramento
FREQUENCIAS = ("DIARIA", "SEMANAL", "MENSAL")
DIAS_SEMANA = ("segunda", "terça", "quarta", "quinta", "sexta", "sábado", "domingo")
_BUSCA_MAX_DIAS = 40


def _int(valor) -> Optional[int]:
    if isinstance(valor, bool):
        return None
    try:
        return int(valor)
    except (TypeError, ValueError):
        return None


def montar(frequencia, hora, minuto, dia_semana=None, dia_mes=None) -> Optional[dict]:
    """Agenda normalizada (mesma regra do servidor, services/agenda.py). Horário inválido: None."""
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
        agenda["dia_mes"] = dm if dm is not None and 1 <= dm <= 28 else 1
    return agenda


def padrao(server_cfg: dict) -> dict:
    """Agenda da máquina como os agentes antigos a entendem: todo dia em backup_hour:backup_minute (02:00 sem config)."""
    cfg = server_cfg or {}
    return montar("DIARIA", cfg.get("backup_hour", 2), cfg.get("backup_minute", 0)) or montar("DIARIA", 2, 0)


def do_equipamento(eq: dict, agenda_padrao: dict) -> dict:
    """Agenda que o servidor mandou para o equipamento; sem ela (ou inválida), a padrão da máquina."""
    dados = eq.get("agenda") if isinstance(eq, dict) else None
    if isinstance(dados, dict):
        ag = montar(dados.get("frequencia"), dados.get("hora"), dados.get("minuto"), dados.get("dia_semana"),
                    dados.get("dia_mes"))
        if ag is not None:
            return ag
    return agenda_padrao


def descrever(agenda: Optional[dict]) -> str:
    """Texto curto da agenda para o log (ex.: 'segunda as 02:00')."""
    if not agenda:
        return "sem agenda"
    hora = f"{agenda['hora']:02d}:{agenda['minuto']:02d}"
    if agenda["frequencia"] == "SEMANAL":
        return f"{DIAS_SEMANA[agenda['dia_semana']]} as {hora}"
    if agenda["frequencia"] == "MENSAL":
        return f"dia {agenda['dia_mes']} as {hora}"
    return f"diario as {hora}"


def _ocorre_no_dia(agenda: dict, dia: date) -> bool:
    if agenda["frequencia"] == "SEMANAL":
        return dia.weekday() == agenda["dia_semana"]
    if agenda["frequencia"] == "MENSAL":
        return dia.day == agenda["dia_mes"]
    return True


def proxima(agenda: dict, depois: datetime) -> Optional[datetime]:
    """Próximo horário da agenda estritamente depois de `depois` (hora local)."""
    dia = depois.date()
    for _ in range(_BUSCA_MAX_DIAS):
        if _ocorre_no_dia(agenda, dia):
            horario = datetime.combine(dia, time(agenda["hora"], agenda["minuto"]))
            if horario > depois:
                return horario
        dia += timedelta(days=1)
    return None


def equipamentos_com_backup(server_cfg: dict) -> List[dict]:
    """Equipamentos que entram no backup (sem os só de monitoramento)."""
    return [eq for eq in equipamentos_do_config(server_cfg) if str(eq.get("tipo") or "NVR").upper() not in TIPOS_SEM_BACKUP]


def proximo_disparo(server_cfg: dict, depois: datetime) -> Tuple[datetime, Optional[List[str]], List[str]]:
    """(horário, ids, nomes) do próximo backup agendado depois de `depois`. `ids` None = todos os equipamentos (todos
    caem nesse horário, ou o servidor é antigo e não manda id). Sem equipamento: o horário padrão da máquina."""
    agenda_padrao = padrao(server_cfg)
    candidatos = []
    for eq in equipamentos_com_backup(server_cfg):
        quando = proxima(do_equipamento(eq, agenda_padrao), depois)
        if quando is not None:
            candidatos.append((quando, eq))
    if not candidatos:
        return proxima(agenda_padrao, depois), None, []
    horario = min(q for q, _ in candidatos)
    do_horario = [eq for q, eq in candidatos if q == horario]
    nomes = [str(eq.get("name") or "?") for eq in do_horario]
    if len(do_horario) == len(candidatos) or any(not eq.get("id") for eq in do_horario):
        return horario, None, nomes
    return horario, [str(eq["id"]) for eq in do_horario], nomes


def assinatura(server_cfg: dict) -> tuple:
    """O que muda o agendamento: serve para saber se a config nova exige recalcular o próximo horário."""
    agenda_padrao = padrao(server_cfg)
    return tuple(sorted(
        (str(eq.get("id") or eq.get("name")), tuple(sorted(do_equipamento(eq, agenda_padrao).items())))
        for eq in equipamentos_com_backup(server_cfg)
    )) + (tuple(sorted(agenda_padrao.items())),)


def juntar_pedidos(pedidos: List[Optional[List[str]]]) -> Optional[List[str]]:
    """Vários pedidos de backup do painel viram um: algum de todos (None) = todos; senão a união dos ids."""
    ids: List[str] = []
    for p in pedidos:
        if p is None:
            return None
        for i in p:
            if str(i) not in ids:
                ids.append(str(i))
    return ids


def filtrar(equipamentos: List[dict], somente: Optional[List[str]]) -> List[dict]:
    """Os equipamentos do backup: todos (somente None) ou só os ids pedidos."""
    if somente is None:
        return list(equipamentos)
    alvo = {str(i) for i in somente}
    return [eq for eq in equipamentos if str(eq.get("id")) in alvo]
