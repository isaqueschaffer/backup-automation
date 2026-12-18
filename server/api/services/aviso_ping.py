"""Acorda na hora o ping que está esperando pedidos (long-polling do agente, `POST /agent/ping`).

O ping fica parado no servidor por alguns segundos esperando um pedido para a máquina (teste de conexão, leitura de
câmeras, RTSP, alarme). Antes ele conferia as filas a cada 1 s; agora quem cria um pedido chama `acordar(machine_id)`
e o ping responde no mesmo instante. A conferência periódica continua como rede de segurança.

As rotas que criam pedidos rodam em thread (rotas `def`), e o ping espera no laço de eventos: por isso o evento é
disparado com `call_soon_threadsafe`. LIMITAÇÃO (a mesma das filas): vive na memória do processo, então pede 1 worker.
"""
import asyncio
import threading
from typing import Dict, Optional, Set

_lock = threading.Lock()
_esperando: Dict[str, Set[asyncio.Event]] = {}
_laco: Optional[asyncio.AbstractEventLoop] = None


def registrar(machine_id: str) -> asyncio.Event:
    """Evento do ping desta máquina (chamar de dentro do laço de eventos; devolver com `remover`)."""
    global _laco
    evento = asyncio.Event()
    with _lock:
        _laco = asyncio.get_running_loop()
        _esperando.setdefault(str(machine_id), set()).add(evento)
    return evento


def remover(machine_id: str, evento: asyncio.Event) -> None:
    with _lock:
        eventos = _esperando.get(str(machine_id))
        if eventos is not None:
            eventos.discard(evento)
            if not eventos:
                _esperando.pop(str(machine_id), None)


def acordar(machine_id) -> None:
    """Há pedido novo para a máquina: o ping que estiver esperando responde já. Pode ser chamada de qualquer thread."""
    with _lock:
        eventos = list(_esperando.get(str(machine_id), ()))
        laco = _laco
    if not eventos or laco is None:
        return

    def disparar():
        for evento in eventos:
            evento.set()

    try:
        atual = asyncio.get_running_loop()
    except RuntimeError:
        atual = None
    if atual is laco:
        disparar()
        return
    try:
        laco.call_soon_threadsafe(disparar)
    except RuntimeError:
        pass  # laço já encerrado (servidor parando)


async def esperar(evento: asyncio.Event, segundos: float) -> bool:
    """True se foi acordado antes do prazo."""
    if segundos <= 0:
        return evento.is_set()
    try:
        await asyncio.wait_for(evento.wait(), timeout=segundos)
        return True
    except asyncio.TimeoutError:
        return False
