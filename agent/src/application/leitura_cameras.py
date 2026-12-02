"""Leitura de câmeras e gravações pedida pelo painel, sem backup (agente >= 1.1.78).

O servidor manda no ping (`cameras_task`) o equipamento como em /agent/config (com a senha aberta) e um `task_id`.
No NVR e no Defense vai primeiro a lista de câmeras (nomes e online/offline, em segundos) e depois a verificação de
gravação, com as mesmas rotinas do backup; no Digifort sai tudo de uma vez. Cada envio vai para
`/agent/cameras/leitura`, que grava no equipamento sem contar como backup.

Nada aqui grava a senha em log: as mensagens de erro passam por `_sem_senha`.
"""
import logging
import tempfile
import threading
from pathlib import Path
from typing import Callable, Optional

from src.application import estado, log_remoto
from src.core.config import parse_config_extra

# A verificação de gravação é pesada para o equipamento (e para o Mikrotik): uma de cada vez
_TRAVA_GRAVACAO = threading.Lock()

MSG_EM_BACKUP = ("Backup em andamento nesta máquina: a lista de câmeras foi atualizada e as gravações chegam com o "
                 "relatório dele.")


class _Falha(Exception):
    """Leitura que não deu certo: a mensagem vai para o painel."""


def _sem_senha(texto, senha: str) -> str:
    texto = str(texto)
    if senha and len(senha) >= 3:
        texto = texto.replace(senha, "***")
    return texto[:700]


def _status_comunicacao(online) -> str:
    return "ONLINE" if online is True else "OFFLINE" if online is False else "NAO_VERIFICADO"


def _entrada_da_lista(canal, nome, ip, online) -> dict:
    """Câmera da primeira etapa: ainda sem gravação verificada."""
    return {"canal": canal, "nome": nome, "ip": ip, "online": online, "status_comunicacao": _status_comunicacao(online),
            "status_gravacao": "NAO_VERIFICADO", "total_dias": 0, "mapa": "", "dias_com_gravacao": []}


def _ler_nvr(eq: dict, enviar_lista: Callable[[list], None]) -> tuple:
    """(cameras com gravação ou None, mensagem)."""
    from src.nvr.factory import _canal_numerico_motorola, buscar_cameras, verificar_gravacao_nvr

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
    enviar_lista(lista)

    if estado.backup_em_andamento:
        return None, MSG_EM_BACKUP
    with _TRAVA_GRAVACAO:
        resultados, _ = verificar_gravacao_nvr(eq["ip"], eq["username"], eq["password"], marca)
    if not resultados:
        raise _Falha("A lista de câmeras foi lida, mas o NVR parou de responder na verificação das gravações. "
                     "Tente \"Atualizar\" daqui a pouco.")
    return resultados, f"{len(resultados)} câmera(s) com a gravação verificada."


def _ler_defense(eq: dict, enviar_lista: Callable[[list], None]) -> tuple:
    from src.vms import defense

    status_dict, cameras_api, _ = defense._consultar_api_defense(eq, incluir_gravacoes=False)
    if not status_dict:
        raise _Falha("A API do Defense não respondeu: confira IP, porta, usuário e senha com \"Testar\".")
    casadas = defense._casar_cameras_defense(eq.get("cameras_config") or [], status_dict, cameras_api)
    if not casadas:
        raise _Falha("O Defense não devolveu nenhuma câmera.")
    enviar_lista([_entrada_da_lista(c["canal"], c["nome"], c["ip"], c["online"]) for c in casadas])

    if estado.backup_em_andamento:
        return None, MSG_EM_BACKUP
    with _TRAVA_GRAVACAO:
        resultados = defense._montar_status_cameras_defense(eq)
    if not resultados:
        raise _Falha("A lista de câmeras foi lida, mas o Defense não respondeu na consulta das gravações.")
    return resultados, f"{len(resultados)} câmera(s) lidas."


def _ler_digifort(eq: dict, conf: dict) -> tuple:
    from src.backup.file_manager.manager import FileManager

    with _TRAVA_GRAVACAO, tempfile.TemporaryDirectory(prefix="trilan_leitura_") as pasta:
        # A pasta temporária só recebe a cópia do CSV de quedas que a rotina do backup faz
        resultados = FileManager(check_hash=False)._status_cameras_digifort(
            eq, Path(pasta), conf, [], capturar_imagens=False)
    if not resultados:
        raise _Falha("Nenhuma câmera encontrada no Digifort: importe a planilha das câmeras (ou configure o local de "
                     "gravação) e tente de novo.")
    return resultados, f"{len(resultados)} câmera(s) lidas."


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

    with log_remoto.equipamento_atual(nome):
        try:
            if tipo == "NVR":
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
        publicar("final", cameras, concluido=True, ok=ok, mensagem=mensagem)
    return {"ok": ok, "mensagem": mensagem}
