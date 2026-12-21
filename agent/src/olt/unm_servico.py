"""Reinicio dos servicos do Windows da UNM2000 (agente >= 1.2.5).

O servidor da UNM2000 carrega os objetos (OLTs, ONUs e os nomes delas) na memoria ao subir: o nome que o agente grava
no banco (unm_nomes.gravar_nome) so aparece na tela da UNM2000 depois que o servico reinicia (Surfland, 17/12/2026).
Por pedido do usuario, todo nome gravado reinicia a UNM2000 (tarefa com `reiniciar_unm2000`).

Os servicos sao achados pelo texto "unm" no nome, no nome de exibicao ou no caminho do executavel; o MySQL (o banco
precisa continuar no ar), o proprio agente e o que so mora na pasta da UNM2000 sem ser o servidor dela (FileZilla, o FTP
dos backups das OLTs, e Tomcat, a web) ficam de fora. Na Surfland (1.2.5, 17/12/2026) sobram: icegridregistry.
UnmBusIceGrid, icegridnode.UnmBusIceGrid.UnmRpcNode1/PasRpcNode1, UNMCMService, UNMCMAgent e UnmServiceMonitor. A tarefa
pode trazer a lista exata (`servicos_unm2000`, >= 1.2.6), que vale no lugar da busca. Por seguranca, com mais de MAX_SERVICOS candidatos nada e
reiniciado (so listado). Desde a 1.2.10 os servicos da UNM2000 que ja estavam parados (e nao desativados) tambem
sobem (Smurfs, 21/12/2026: UNMCMAgent e UnmBus parados). O reinicio roda em segundo plano: para cada servico em execucao, `net stop /y` (para tambem
os dependentes) esperando o estado STOPPED, e depois `net start` na ordem inversa esperando RUNNING, com ate 3 partidas
por servico (>= 1.2.7; a 1.2.6 nao esperava e deixou 4 servicos parados na Surfland em 18/12/2026). O resultado vai ao
log do agente. O servidor so pede o reinicio com REINICIAR_UNM2000 ligado (provisionamento_onu.py)."""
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
_RE_EXCLUIR = re.compile(r"mysql|maria|trilan|filezilla|tomcat", re.I)
_SEM_JANELA = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def servicos_unm(listar: Optional[Callable] = None, filtrar: bool = True) -> List[dict]:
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
        if not filtrar or (_RE_UNM.search(texto) and not _RE_EXCLUIR.search(texto)):
            saida.append({"nome": info.get("name"), "exibicao": info.get("display_name"), "status": info.get("status"),
                          "partida": info.get("start_type"), "binpath": info.get("binpath")})
    return saida


def _net(acao: str, nome: str, limite_s: int) -> Tuple[bool, str]:
    args = ["net", acao, nome] + (["/y"] if acao == "stop" else [])
    try:
        r = subprocess.run(args, capture_output=True, text=True, timeout=limite_s, creationflags=_SEM_JANELA)
        return r.returncode == 0, (r.stdout + r.stderr).strip()[-300:]
    except Exception as e:
        return False, str(e)


def _estado_real(nome: str) -> Optional[str]:
    """Estado do servico no Windows ('running', 'stopped', 'stop_pending', 'start_pending'...) ou None."""
    try:
        import psutil
        return psutil.win_service_get(nome).status()
    except Exception:
        return None


def _aguardar(estado: Callable, nome: str, alvos: Tuple[str, ...], limite_s: int, dormir=time.sleep,
              relogio=time.monotonic) -> Optional[str]:
    """Espera o servico chegar a um dos `alvos` (ou o limite). Devolve o ultimo estado lido (None = nao sabe)."""
    fim = relogio() + limite_s
    atual = estado(nome)
    while atual is not None and atual not in alvos and relogio() < fim:
        dormir(3)
        atual = estado(nome)
    return atual


TENTATIVAS_SUBIR = 3


def _reiniciar(nomes: List[str], executar=_net, estado: Optional[Callable] = None, dormir=time.sleep,
               relogio=time.monotonic, subir: Optional[List[str]] = None) -> List[str]:
    """Para os servicos e os sobe de novo, ESPERANDO cada um chegar a STOPPED/RUNNING (o `net stop` desiste em ~30 s
    e o UnmNode leva mais: Surfland, 18/12/2026). Na volta, ate TENTATIVAS_SUBIR partidas por servico. `subir`: ordem
    de partida (padrao: a inversa da parada); pode trazer servicos que ja estavam parados. Devolve os que nao subiram."""
    if estado is None:
        estado = _estado_real if executar is _net else (lambda _n: None)
    inicio = relogio()
    for nome in nomes:
        ok, saida = executar("stop", nome, ESPERA_PARAR_S)
        final = _aguardar(estado, nome, ("stopped",), ESPERA_PARAR_S, dormir, relogio)
        logging.info(f"[UNM2000] Parando o servico '{nome}': {'ok' if ok else 'falhou'} {saida}"
                     + (f" (estado: {final})" if final else ""))
    falhas = []
    for nome in (subir if subir is not None else list(reversed(nomes))):
        subiu, saida = False, ""
        for tentativa in range(1, TENTATIVAS_SUBIR + 1):
            antes = _aguardar(estado, nome, ("stopped", "running"), ESPERA_PARAR_S, dormir, relogio)
            if antes == "running":
                subiu = True
                logging.info(f"[UNM2000] Servico '{nome}' ja esta em execucao (subiu junto com outro).")
                break
            ok, saida = executar("start", nome, ESPERA_SUBIR_S)
            depois = _aguardar(estado, nome, ("running", "stopped"), ESPERA_SUBIR_S, dormir, relogio)
            if depois is None:
                subiu = ok or "already been started" in saida or "foi iniciado" in saida
            else:
                subiu = depois == "running"
            logging.info(f"[UNM2000] Iniciando o servico '{nome}' (tentativa {tentativa}): "
                         f"{'ok' if subiu else 'falhou'} {saida}" + (f" (estado: {depois})" if depois else ""))
            if subiu:
                break
            dormir(10)
        if not subiu:
            falhas.append(nome)
    duracao = int(relogio() - inicio)
    if falhas:
        logging.error(f"[UNM2000] Reinicio terminou em {duracao} s, mas nao subiram: {', '.join(falhas)}. "
                      "Inicie-os no services.msc.")
    else:
        logging.info(f"[UNM2000] Reinicio da UNM2000 concluido em {duracao} s.")
    return falhas


_RE_ICE_CONFIG = re.compile(r'--Ice\.Config\s*=\s*"?([^"]+?)"?(?:\s+--|\s*$)', re.I)
_RE_HOST = re.compile(r"-h\s+([0-9]{1,3}(?:\.[0-9]{1,3}){3})")


def ips_do_registro(binpath: str, ler: Optional[Callable] = None) -> List[str]:
    """IPs fixos (`-h`) em que o registro do IceGrid escuta, lidos do arquivo de `--Ice.Config` do servico."""
    m = _RE_ICE_CONFIG.search(binpath or "")
    if not m:
        return []
    try:
        texto = ler(m.group(1).strip()) if ler else open(m.group(1).strip(), "rb").read().decode("latin-1")
    except Exception:
        return []
    ips = []
    for linha in texto.splitlines():
        if linha.lstrip().startswith("#") or "endpoints" not in linha.lower():
            continue
        for ip in _RE_HOST.findall(linha):
            if ip not in ips and ip not in ("0.0.0.0", "127.0.0.1"):
                ips.append(ip)
    return ips


def _placas():
    """({ips da maquina}, [placas sem link]) pelo psutil."""
    import psutil
    import socket
    ips = {a.address for addrs in psutil.net_if_addrs().values() for a in addrs if a.family == socket.AF_INET}
    sem_link = [nome for nome, st in psutil.net_if_stats().items()
                if not st.isup and "*" not in nome  # "Conexao Local* 1": adaptadores virtuais do Windows
                and not any(x in nome.lower() for x in ("loopback", "isatap", "teredo", "bluetooth"))]
    return ips, sem_link


def diagnosticar_registro(binpath: str, ler: Optional[Callable] = None, placas: Optional[Callable] = None) -> Optional[str]:
    """O UnmBus nao subiu: o IP fixo em que ele escuta ainda esta na maquina? Na TRILAN SERVER OLT (21/12/2026) a placa
    das OLTs ficou sem link, o Windows tirou o IP 192.168.91.6 e o registro saia com "service specific error 1"
    (WSAEADDRNOTAVAIL). Devolve a mensagem para o historico ou None (nao e esse o caso / nao deu para ver)."""
    try:
        ips = ips_do_registro(binpath, ler)
        if not ips:
            return None
        da_maquina, sem_link = (placas or _placas)()
        faltando = [ip for ip in ips if ip not in da_maquina]
        if not faltando:
            return None
        texto = (f"o UnmBus escuta no IP {', '.join(faltando)}, que nao esta em nenhuma placa de rede desta maquina; "
                 "sem ele nenhum servico da UNM2000 sobe.")
        if sem_link:
            texto += (f" Placa(s) sem link (cabo desconectado): {', '.join(sem_link)}. Verifique o cabo, o switch e a "
                      "porta da placa ligada as OLTs; com o link de volta o IP volta e o reinicio funciona.")
        else:
            texto += " Confira se o IP da placa ligada as OLTs foi trocado (deve ser IP fixo)."
        return texto
    except Exception:
        return None


def reiniciar_unm2000(listar: Optional[Callable] = None, executar=None, em_segundo_plano: bool = True,
                     nomes: Optional[List[str]] = None, estado: Optional[Callable] = None) -> Tuple[bool, str]:
    """Dispara o reinicio dos servicos da UNM2000 em execucao. `nomes`: lista exata vinda do servidor (so os servicos
    com esses nomes, sem o filtro de "unm"). Devolve (disparou, mensagem). Nunca levanta erro."""
    try:
        if nomes:
            pedidos = {str(n).strip().lower() for n in nomes if str(n).strip()}
            achados = [s for s in servicos_unm(listar, filtrar=False) if str(s["nome"]).lower() in pedidos]
        else:
            achados = servicos_unm(listar)
    except Exception as e:
        return False, f"nao foi possivel listar os servicos do Windows: {e}"
    nomes_achados = ", ".join(str(s["nome"]) for s in achados) or "nenhum"
    # O registro do IceGrid (barramento da UNM2000) para por ultimo e sobe primeiro: os nos dependem dele
    registro = lambda n: "registry" in n.lower() or "unmbus" == n.lower()  # noqa: E731
    rodando = sorted((str(s["nome"]) for s in achados if s.get("status") == "running"), key=registro)
    # Os que ja estavam parados (e nao desativados) sobem tambem: na Smurfs (1.2.9, 21/12/2026) o UNMCMAgent e o
    # UnmBus estavam parados, ficaram fora do reinicio e a UNM2000 continuou sem exportar o backup
    parados = [str(s["nome"]) for s in achados
               if s.get("status") != "running" and str(s.get("partida") or "").lower() != "disabled"]
    if not rodando and not parados:
        return False, f"nenhum servico da UNM2000 para reiniciar (servicos com 'unm': {nomes_achados})"
    if len(achados) > MAX_SERVICOS:
        return False, (f"{len(achados)} servicos com 'unm' (mais que {MAX_SERVICOS}): nada reiniciado por seguranca. "
                       f"Servicos: {nomes_achados}")
    subir = list(reversed(rodando)) + parados
    subir = [n for n in subir if registro(n)] + [n for n in subir if not registro(n)]
    binpath_registro = next((str(s.get("binpath") or "") for s in achados if registro(str(s["nome"]))), "")

    def alvo():
        falhas = _reiniciar(rodando, executar or _net, estado, subir=subir)
        if binpath_registro and any(registro(n) for n in falhas):
            motivo = diagnosticar_registro(binpath_registro)
            if motivo:
                logging.error(f"[UNM2000] Provavel causa: {motivo}")
        return falhas
    if em_segundo_plano:
        threading.Thread(target=alvo, name="reinicio-unm2000", daemon=True).start()
    else:
        alvo()
    extra = f"; parados que vao subir: {', '.join(parados)}" if parados else ""
    return True, (f"reinicio da UNM2000 disparado ({', '.join(rodando) or 'nenhum em execucao'}{extra}); cada servico "
                  "parando e subindo aparece no historico de eventos da maquina")
