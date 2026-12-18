"""A partida da API não espera a gravação das imagens das câmeras (18/12/2026).

Antes, `_iniciar_tarefas_de_fundo` aguardava `sincronizar_imagens_existentes` e a API ficava uns 5 min sem atender a
cada deploy. Agora a gravação roda numa tarefa própria, e o histórico e a retenção só começam depois dela.
"""
import asyncio
import threading
import time

import main
import services.storage_service as storage


def test_partida_nao_espera_as_imagens(monkeypatch):
    liberar = threading.Event()
    iniciados = []

    def sincronizar_lento(_session_factory):
        liberar.wait(5)
        return {"gravadas": 0, "falhas": 0}

    monkeypatch.setattr(storage, "sincronizar_imagens_existentes", sincronizar_lento)
    monkeypatch.setattr(main, "_iniciar", lambda descricao, funcao, intervalo: iniciados.append(descricao))
    monkeypatch.setattr(main, "_tarefas", [])

    async def cenario():
        inicio = time.monotonic()
        await main._iniciar_tarefas_de_fundo()
        demora = time.monotonic() - inicio
        # Atende na hora: a partida não ficou presa na gravação
        assert demora < 1
        assert "do histórico" not in iniciados
        # Quando a gravação termina, o histórico e a retenção começam
        liberar.set()
        await asyncio.wait_for(asyncio.gather(*main._tarefas), timeout=5)
        assert "do histórico" in iniciados
        assert "de retenção dos backups" in iniciados

    asyncio.run(cenario())
