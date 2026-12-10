"""Leitura de câmeras e gravações pedida pelo painel, sem backup (agente >= 1.1.78).

O servidor manda no ping (`cameras_task`) o equipamento como em /agent/config (com a senha aberta) e um `task_id`.
No NVR e no Defense vai primeiro a lista de câmeras (nomes e online/offline, em segundos) e depois a verificação de
gravação, com as mesmas rotinas do backup; no Digifort sai tudo de uma vez. Cada envio vai para
`/agent/cameras/leitura`, que grava no equipamento sem contar como backup.

Com `somente_status` (>= 1.1.79, consultas das IAs; chega em `status_cameras_tasks`) só lê online/offline, sem
verificar gravação, e responde numa única etapa "status".

Nada aqui grava a senha em log: as mensagens de erro passam por `_sem_senha`.
"""
import logging
import tempfile
import threading
from pathlib import Path
from typing import Callable, Optional

from src.application import estado, log_remoto
from src.application.log_remoto import ocultar_senha
from src.core.config import parse_config_extra

# A verificação de gravação é pesada para o equipamento (e para o Mikrotik): uma de cada vez
_TRAVA_GRAVACAO = threading.Lock()
# Pedidos "só status" são leves, mas chegam todos juntos: no máximo 4 equipamentos por vez
_VAGAS_STATUS = threading.BoundedSemaphore(4)

MSG_EM_BACKUP = ("Backup em andamento nesta máquina: a lista de câmeras foi atualizada e as gravações chegam com o "
                 "relatório dele.")
# Digifort: sem a primeira etapa (lista), a verificação é toda das pastas de gravação
MSG_DIGIFORT_EM_BACKUP = ("Backup em andamento nesta máquina: a verificação das gravações do Digifort roda junto com ele "
                          "e o resultado chega com o relatório.")
MSG_DIGIFORT_EM_ANDAMENTO = ("Já há uma verificação de gravações em andamento nesta máquina (leva até 15 min na primeira "
                             "vez). O resultado aparece quando ela terminar; não é preciso pedir de novo.")


class _Falha(Exception):
    """Leitura que não deu certo: a mensagem vai para o painel."""


_sem_senha = ocultar_senha


def _status_comunicacao(online) -> str:
    return "ONLINE" if online is True else "OFFLINE" if online is False else "NAO_VERIFICADO"


def _entrada_da_lista(canal, nome, ip, online) -> dict:
    """Câmera da primeira etapa: ainda sem gravação verificada."""
    return {"canal": canal, "nome": nome, "ip": ip, "online": online, "status_comunicacao": _status_comunicacao(online),
            "status_gravacao": "NAO_VERIFICADO", "total_dias": 0, "mapa": "", "dias_com_gravacao": []}


def _lista_nvr(eq: dict) -> list:
    """Câmeras do NVR com online/offline, sem gravação."""
    from src.nvr.factory import _canal_numerico_motorola, buscar_cameras

    marca = parse_config_extra(eq).get("marca")
    cameras, tipo, _ = buscar_cameras(eq["ip"], eq["username"], eq["password"], marca)
    if not cameras:
        raise _Falha("Nenhuma câmera lida: NVR inacessível, usuário ou senha recusados, ou sem canais. "
                     "Confira o cadastro com \"Testar\".")
    lista = []
    for canal_id, cam in cameras.items():
        motorola = tipo == "MOTOROLA"
        entrada = _entrada_da_lista(_canal_numerico_motorola(canal_id) if motorola else canal_id,
                                    cam.get("nome"), cam.get("ip"), cam.get("online"))
        if motorola:
            entrada["canal_guid"] = canal_id
        lista.append(entrada)
    return lista


def _ler_nvr(eq: dict, enviar_lista: Callable[[list], None]) -> tuple:
    """(cameras com gravação ou None, mensagem)."""
    from src.nvr.factory import verificar_gravacao_nvr

    marca = parse_config_extra(eq).get("marca")
    enviar_lista(_lista_nvr(eq))

    if estado.backup_em_andamento:
        return None, MSG_EM_BACKUP
    with _TRAVA_GRAVACAO:
        resultados, _ = verificar_gravacao_nvr(eq["ip"], eq["username"], eq["password"], marca)
    if not resultados:
        raise _Falha("A lista de câmeras foi lida, mas o NVR parou de responder na verificação das gravações. "
                     "Tente \"Atualizar\" daqui a pouco.")
    return resultados, f"{len(resultados)} câmera(s) com a gravação verificada."


def _lista_defense(eq: dict) -> list:
    """Câmeras do Defense com online/offline, sem gravação."""
    from src.vms import defense

    status_dict, cameras_api, _ = defense._consultar_api_defense(eq, incluir_gravacoes=False)
    if not status_dict:
        raise _Falha("A API do Defense não respondeu: confira IP, porta, usuário e senha com \"Testar\".")
    casadas = defense._casar_cameras_defense(eq.get("cameras_config") or [], status_dict, cameras_api)
    if not casadas:
        raise _Falha("O Defense não devolveu nenhuma câmera.")
    return [_entrada_da_lista(c["canal"], c["nome"], c["ip"], c["online"]) for c in casadas]


def _ler_defense(eq: dict, enviar_lista: Callable[[list], None]) -> tuple:
    from src.vms import defense

    enviar_lista(_lista_defense(eq))

    if estado.backup_em_andamento:
        return None, MSG_EM_BACKUP
    with _TRAVA_GRAVACAO:
        resultados = defense._montar_status_cameras_defense(eq)
    if not resultados:
        raise _Falha("A lista de câmeras foi lida, mas o Defense não respondeu na consulta das gravações.")
    return resultados, f"{len(resultados)} câmera(s) lidas."


def _ler_digifort(eq: dict, conf: dict) -> tuple:
    from src.backup.file_manager.manager import FileManager

    # Cada pedido esperava a vez na trava e lia de novo por até 15 min: cliques repetidos viravam uma fila de
    # horas disputando o disco com o backup. Agora o pedido que chega com outra verificação em curso volta na hora.
    if estado.backup_em_andamento:
        return None, MSG_DIGIFORT_EM_BACKUP
    if not _TRAVA_GRAVACAO.acquire(blocking=False):
        return None, MSG_DIGIFORT_EM_ANDAMENTO
    try:
        with tempfile.TemporaryDirectory(prefix="trilan_leitura_") as pasta:
            # A pasta temporária só recebe a cópia do CSV de quedas que a rotina do backup faz
            resultados = FileManager(check_hash=False)._status_cameras_digifort(
                eq, Path(pasta), conf, [], capturar_imagens=False)
    finally:
        _TRAVA_GRAVACAO.release()
    if not resultados:
        raise _Falha("Nenhuma câmera encontrada no Digifort: importe a planilha das câmeras (ou configure o local de "
                     "gravação) e tente de novo.")
    return resultados, f"{len(resultados)} câmera(s) lidas."


def _lista_digifort(eq: dict) -> list:
    """Online/offline do Digifort por ping: câmeras do export (se configurado) e as da Galeria que têm IP."""
    from concurrent.futures import ThreadPoolExecutor
    from src.application.webhook_digifort import get_status_cameras, ping_camera

    export = parse_config_extra(eq).get("caminho_csv") or ""
    status = get_status_cameras(export) if export else {}
    por_nome = {nome.strip().lower(): _entrada_da_lista(None, nome, "", valor == "OK")
                for nome, valor in status.items()}
    galeria = [c for c in eq.get("cameras_config") or []
               if (c.get("nome") or "").strip() and (c.get("ip") or "").strip() not in ("", "N/A")
               and c["nome"].strip().lower() not in por_nome]
    with ThreadPoolExecutor(max_workers=16) as pool:
        for cam, online in zip(galeria, pool.map(ping_camera, [c["ip"].strip() for c in galeria])):
            por_nome[cam["nome"].strip().lower()] = _entrada_da_lista(
                cam.get("canal"), cam["nome"], cam["ip"].strip(), online)
    if not por_nome:
        raise _Falha("Nenhuma câmera com IP no Digifort: importe a planilha das câmeras para testar o status.")
    return list(por_nome.values())


def _ler_status(tipo: str, eq: dict) -> tuple:
    """(câmeras só com online/offline, mensagem)."""
    leitores = {"NVR": _lista_nvr, "DEFENSE": _lista_defense, "DIGIFORT": _lista_digifort}
    if tipo not in leitores:
        raise _Falha(f"O tipo {tipo} não tem câmeras para ler.")
    with _VAGAS_STATUS:
        lista = leitores[tipo](eq)
    online = sum(1 for c in lista if c["online"] is True)
    return lista, f"{len(lista)} câmera(s) lidas, {online} online."


def executar_leitura_cameras(task: dict, conf: dict, enviar: Callable[[dict], None]) -> dict:
    """Lê e envia. Retorna {"ok", "mensagem"}; nunca levanta."""
    task_id = task.get("task_id")
    senha = task.get("password") or ""
    nome = task.get("name", "equipamento")
    tipo = (task.get("tipo") or "NVR").upper()

    def publicar(etapa: str, cameras: Optional[list] = None, concluido: bool = False, ok: Optional[bool] = None,
                 mensagem: Optional[str] = None):
        try:
            enviar({"task_id": task_id, "etapa": etapa, "cameras": cameras, "concluido": concluido, "ok": ok,
                    "mensagem": mensagem})
        except Exception as e:  # falha de envio não derruba a leitura: o servidor encerra pelo prazo
            logging.warning(f"[CAMERAS] Falha ao enviar a leitura de {nome}: {type(e).__name__}")

    def enviar_lista(lista: list):
        publicar("lista", lista, mensagem=f"{len(lista)} câmera(s) encontradas; verificando as gravações...")

    somente_status = bool(task.get("somente_status"))

    with log_remoto.equipamento_atual(nome):
        try:
            if somente_status:
                cameras, mensagem = _ler_status(tipo, task)
            elif tipo == "NVR":
                cameras, mensagem = _ler_nvr(task, enviar_lista)
            elif tipo == "DEFENSE":
                cameras, mensagem = _ler_defense(task, enviar_lista)
            elif tipo == "DIGIFORT":
                cameras, mensagem = _ler_digifort(task, conf)
            else:
                raise _Falha(f"O tipo {tipo} não tem câmeras para ler.")
            ok = True
        except _Falha as e:
            cameras, ok, mensagem = None, False, _sem_senha(e, senha)
        except Exception as e:
            logging.warning(f"[CAMERAS] Erro ao ler {nome}: {_sem_senha(type(e).__name__, senha)}")
            cameras, ok, mensagem = None, False, _sem_senha(f"Erro na leitura: {type(e).__name__}: {e}", senha)
        publicar("status" if somente_status else "final", cameras, concluido=True, ok=ok, mensagem=mensagem)
    return {"ok": ok, "mensagem": mensagem}
