"""Leitura de câmeras e gravações pedida pelo painel, sem backup (painel -> servidor -> agente -> servidor).

Fluxo: o painel (ou o "Testar conexão" que deu certo) cria a leitura (`criar`); o ping do agente leva o pedido
(`proxima_para`); o agente (>= 1.1.78) manda primeiro a lista de câmeras e depois a verificação de gravação
(`registrar`); o painel consulta o andamento (`estado`). O que chega do agente é gravado no equipamento pelo router.

Há também o pedido "só status" (`somente_status`, agente >= 1.1.79), feito pelas consultas das IAs: só lista as
câmeras com online/offline, sem verificar gravação. Fica em fila separada (não atrapalha a leitura do painel) e todos
os pendentes da máquina saem no mesmo ping.

LIMITAÇÃO (a mesma do `teste_conexao`): vive na memória do processo, então pede 1 worker uvicorn.
"""
import threading
import time
import uuid
from typing import Optional, Tuple

from services import aviso_ping

TIPOS_COM_LEITURA = ("NVR", "DIGIFORT", "DEFENSE")

ESPERA_ENTREGA_S = 45       # o agente não buscou o pedido: máquina offline ou sem comunicação
ESPERA_LISTA_S = 300        # entregue e sem a lista de câmeras (agente reiniciando ou equipamento travado)
ESPERA_STATUS_S = 120       # pedido "só status" entregue e sem resposta
LIMITE_LEITURA_S = 3600     # a verificação de gravação de um gravador grande (com novas tentativas) demora
STATUS_RECENTE_S = 30      # "só status" concluído há menos que isso é reaproveitado (sem pedir de novo ao agente)
GUARDA_S = 600              # quanto tempo o resultado fica disponível para o painel consultar

VERSAO_MINIMA_STATUS = "1.1.79"
MSG_VERSAO_STATUS = (f"o agente desta máquina é anterior à {VERSAO_MINIMA_STATUS} e não lê o status na hora; a "
                     "atualização chega sozinha em até 1 h depois que a versão for liberada no painel")

VERSAO_MINIMA = "1.1.78"
MSG_VERSAO = (f"O agente desta máquina é anterior à {VERSAO_MINIMA} e só envia as câmeras no backup. "
              "A atualização chega sozinha em até 1 h depois que a versão for liberada no painel.")

_lock = threading.Lock()
_tarefas: dict = {}  # equipamento_id (+ ":status" no pedido só de status) -> leitura mais recente


def _concluir(entry: dict, ok: bool, mensagem: Optional[str], agora: float) -> None:
    entry.update(concluido=True, ok=ok, mensagem=mensagem, terminado_em=agora)
    entry["task"] = None  # a senha do equipamento não fica guardada depois do fim


def _aplicar_prazos(entry: dict, agora: float) -> None:
    if entry["concluido"]:
        return
    if entry["enviado_em"] is None:
        if agora - entry["criado_em"] > ESPERA_ENTREGA_S:
            _concluir(entry, False, f"O agente não buscou o pedido em {ESPERA_ENTREGA_S} s: a máquina está offline "
                                    "ou sem comunicação com o servidor.", agora)
    elif entry["somente_status"] and agora - entry["enviado_em"] > ESPERA_STATUS_S:
        _concluir(entry, False, "o agente recebeu o pedido, mas não devolveu o status das câmeras", agora)
    elif not entry["lista_recebida"] and agora - entry["enviado_em"] > ESPERA_LISTA_S:
        _concluir(entry, False, "O agente recebeu o pedido, mas não enviou as câmeras (pode estar reiniciando). "
                                "Tente de novo em instantes.", agora)
    elif agora - entry["criado_em"] > LIMITE_LEITURA_S:
        _concluir(entry, False, f"A verificação das gravações passou de {LIMITE_LEITURA_S // 60} minutos sem terminar.",
                  agora)


def _manter(agora: float) -> None:
    for chave, entry in list(_tarefas.items()):
        _aplicar_prazos(entry, agora)
        if entry["concluido"] and agora - entry["terminado_em"] > GUARDA_S:
            _tarefas.pop(chave, None)


def _publico(entry: dict, agora: float) -> dict:
    if entry["concluido"]:
        fase = "concluido"
    elif entry["enviado_em"] is None:
        fase = "aguardando"
    elif not entry["lista_recebida"]:
        fase = "lendo_cameras"
    else:
        fase = "verificando_gravacao"
    return {
        "task_id": entry["task_id"],
        "equipamento_id": entry["equipamento_id"],
        "fase": fase,
        "lista_recebida": entry["lista_recebida"],
        "concluido": entry["concluido"],
        "ok": entry["ok"],
        "mensagem": entry["mensagem"],
        "segundos": int((entry["terminado_em"] or agora) - entry["criado_em"]),
    }


def criar(machine_id: str, equipamento_id: str, task: dict, somente_status: bool = False) -> Tuple[dict, bool]:
    """(leitura, nova?). Com uma leitura em andamento para o equipamento, devolve ela mesma. `task` é o equipamento
    como o agente o recebe em /agent/config (com a senha aberta): só sai daqui pelo ping do próprio agente."""
    agora = time.monotonic()
    chave = f"{equipamento_id}:status" if somente_status else equipamento_id
    with _lock:
        _manter(agora)
        atual = _tarefas.get(chave)
        if atual is not None and not atual["concluido"]:
            return _publico(atual, agora), False
        # Status lido com sucesso há pouco (ex.: a IA perguntou de novo): vale como leitura de agora
        if (somente_status and atual is not None and atual["ok"]
                and agora - atual["terminado_em"] <= STATUS_RECENTE_S):
            return _publico(atual, agora), False
        task_id = uuid.uuid4().hex
        _tarefas[chave] = {
            "task_id": task_id,
            "somente_status": somente_status,
            "machine_id": machine_id,
            "equipamento_id": equipamento_id,
            "task": {**task, "task_id": task_id, "equipamento_id": equipamento_id,
                     **({"somente_status": True} if somente_status else {})},
            "criado_em": agora,
            "enviado_em": None,
            "lista_recebida": False,
            "concluido": False,
            "terminado_em": None,
            "ok": None,
            "mensagem": None,
        }
        resposta = _publico(_tarefas[chave], agora)
    aviso_ping.acordar(machine_id)
    return resposta, True


def falha_imediata(equipamento_id: str, mensagem: str) -> dict:
    """Resposta de uma leitura que nem começa (ex.: máquina offline), sem guardar estado."""
    return {"task_id": None, "equipamento_id": equipamento_id, "fase": "concluido", "lista_recebida": False,
            "concluido": True, "ok": False, "mensagem": mensagem, "segundos": 0}


def _nao_entregues(machine_id: str, somente_status: bool) -> list:
    return [e for e in _tarefas.values() if e["machine_id"] == machine_id and e["somente_status"] == somente_status
            and e["enviado_em"] is None and not e["concluido"]]


def proxima_para(machine_id: str) -> Optional[dict]:
    """Pedido ainda não entregue para esta máquina (marca como entregue)."""
    agora = time.monotonic()
    with _lock:
        _manter(agora)
        for entry in _nao_entregues(machine_id, False):
            entry["enviado_em"] = agora
            return entry["task"]
    return None


def proximas_status(machine_id: str) -> list:
    """Todos os pedidos "só status" não entregues desta máquina (marca como entregues)."""
    agora = time.monotonic()
    with _lock:
        _manter(agora)
        entradas = _nao_entregues(machine_id, True)
        for entry in entradas:
            entry["enviado_em"] = agora
        return [entry["task"] for entry in entradas]


def recusar_pendentes(machine_id: str, somente_status: bool = False) -> None:
    """Agente sem suporte (não declarou o recurso no ping): encerra os pedidos dele sem entregar."""
    agora = time.monotonic()
    with _lock:
        for entry in _nao_entregues(machine_id, somente_status):
            _concluir(entry, False, MSG_VERSAO_STATUS if somente_status else MSG_VERSAO, agora)


def equipamento_da(machine_id: str, task_id: str) -> Optional[str]:
    """Equipamento de uma leitura ainda aberta desta máquina; None se desconhecida, de outra ou já encerrada."""
    agora = time.monotonic()
    with _lock:
        _manter(agora)
        entry = next((e for e in _tarefas.values() if e["task_id"] == task_id), None)
        if entry is None or entry["machine_id"] != machine_id or entry["concluido"]:
            return None
        return entry["equipamento_id"]


def estado_tarefa(task_id: str) -> Optional[dict]:
    """Andamento de um pedido pelo id; None se não existe mais."""
    agora = time.monotonic()
    with _lock:
        _manter(agora)
        entry = next((e for e in _tarefas.values() if e["task_id"] == task_id), None)
        return _publico(entry, agora) if entry else None


def registrar(machine_id: str, task_id: str, concluido: bool, ok: Optional[bool],
              mensagem: Optional[str], tem_cameras: bool) -> Optional[str]:
    """Aplica o andamento enviado pelo agente. Devolve o id do equipamento quando o envio vale (o router grava as
    câmeras nele); None se a leitura é desconhecida, de outra máquina ou já encerrada."""
    agora = time.monotonic()
    with _lock:
        entry = next((e for e in _tarefas.values() if e["task_id"] == task_id), None)
        if entry is None or entry["machine_id"] != machine_id or entry["concluido"]:
            return None
        if tem_cameras:
            entry["lista_recebida"] = True
        entry["mensagem"] = mensagem
        if concluido:
            _concluir(entry, bool(ok), mensagem, agora)
        return entry["equipamento_id"]


def estado(machine_id: str, equipamento_id: str) -> Optional[dict]:
    """Leitura mais recente do equipamento (em andamento ou terminada há pouco); None se não há."""
    agora = time.monotonic()
    with _lock:
        _manter(agora)
        entry = _tarefas.get(equipamento_id)
        if entry is None or entry["machine_id"] != machine_id:
            return None
        return _publico(entry, agora)
