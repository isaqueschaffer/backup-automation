"""Reinicio dos servicos do Windows da UNM2000 (agente >= 1.2.5).

O servidor da UNM2000 carrega os objetos (OLTs, ONUs e os nomes delas) na memoria ao subir: o nome que o agente grava
no banco (unm_nomes.gravar_nome) so aparece na tela da UNM2000 depois que o servico reinicia (Surfland, 17/12/2026).
Por pedido do usuario, todo nome gravado reinicia a UNM2000 (tarefa com `reiniciar_unm2000`).

Os servicos sao achados pelo texto "unm" no nome, no nome de exibicao ou no caminho do executavel; o MySQL (o banco
precisa continuar no ar) e o proprio agente ficam de fora. Por seguranca, com mais de MAX_SERVICOS candidatos nada e
reiniciado (so listado). O reinicio roda em segundo plano: para cada servico em execucao, `net stop /y` (para tambem
os dependentes) e depois `net start` na ordem inversa; o resultado vai ao log do agente."""
import logging
import re
import subprocess
import threading
import time
from typing import Callable, List, Optional, Tuple

MAX_SERVICOS = 6
ESPERA_PARAR_S = 180
ESPERA_SUBIR_S = 300
_RE_UNM = re.compile(r"unm", re.I)
_RE_EXCLUIR = re.compile(r"mysql|maria|trilan", re.I)
_SEM_JANELA = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def servicos_unm(listar: Optional[Callable] = None) -> List[dict]:
    """Servicos do Windows da UNM2000: [{'nome', 'exibicao', 'status'}]. Lista vazia fora do Windows."""
    if listar is None:
        import psutil
        listar = getattr(psutil, "win_service_iter", None)
        if listar is None:
            return []
    saida = []
    for servico in listar():
        try:
            info = servico.as_dict()
        except Exception:
            continue
        texto = " ".join(str(info.get(k) or "") for k in ("name", "display_name", "binpath"))
        if _RE_UNM.search(texto) and not _RE_EXCLUIR.search(texto):
            saida.append({"nome": info.get("name"), "exibicao": info.get("display_name"), "status": info.get("status")})
    return saida


def _net(acao: str, nome: str, limite_s: int) -> Tuple[bool, str]:
    args = ["net", acao, nome] + (["/y"] if acao == "stop" else [])
    try:
        r = subprocess.run(args, capture_output=True, text=True, timeout=limite_s, creationflags=_SEM_JANELA)
        return r.returncode == 0, (r.stdout + r.stderr).strip()[-300:]
    except Exception as e:
        return False, str(e)


def _reiniciar(nomes: List[str], executar=_net) -> None:
    inicio = time.monotonic()
    for nome in nomes:
        ok, saida = executar("stop", nome, ESPERA_PARAR_S)
        logging.info(f"[UNM2000] Parando o servico '{nome}': {'ok' if ok else 'falhou'} {saida}")
    falhas = []
    for nome in reversed(nomes):
        ok, saida = executar("start", nome, ESPERA_SUBIR_S)
        if not ok and "already been started" not in saida and "foi iniciado" not in saida:
            falhas.append(nome)
        logging.info(f"[UNM2000] Iniciando o servico '{nome}': {'ok' if ok else 'falhou'} {saida}")
    duracao = int(time.monotonic() - inicio)
    if falhas:
        logging.error(f"[UNM2000] Reinicio terminou em {duracao} s, mas nao subiram: {', '.join(falhas)}.")
    else:
        logging.info(f"[UNM2000] Reinicio da UNM2000 concluido em {duracao} s.")


def reiniciar_unm2000(listar: Optional[Callable] = None, executar=None, em_segundo_plano: bool = True) -> Tuple[bool, str]:
    """Dispara o reinicio dos servicos da UNM2000 em execucao. Devolve (disparou, mensagem). Nunca levanta erro."""
    try:
        achados = servicos_unm(listar)
    except Exception as e:
        return False, f"nao foi possivel listar os servicos do Windows: {e}"
    nomes_achados = ", ".join(str(s["nome"]) for s in achados) or "nenhum"
    rodando = [str(s["nome"]) for s in achados if s.get("status") == "running"]
    if not rodando:
        return False, f"nenhum servico da UNM2000 em execucao (servicos com 'unm': {nomes_achados})"
    if len(achados) > MAX_SERVICOS:
        return False, (f"{len(achados)} servicos com 'unm' (mais que {MAX_SERVICOS}): nada reiniciado por seguranca. "
                       f"Servicos: {nomes_achados}")
    alvo = (lambda: _reiniciar(rodando, executar or _net))
    if em_segundo_plano:
        threading.Thread(target=alvo, name="reinicio-unm2000", daemon=True).start()
    else:
        alvo()
    return True, f"reinicio da UNM2000 disparado ({', '.join(rodando)}); a tela mostra o nome quando ela voltar"
