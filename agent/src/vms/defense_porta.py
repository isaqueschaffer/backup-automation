"""
Descoberta das portas do Intelbras Defense IA (API HTTPS no nginx e painel de alarmes), para quando a porta cadastrada
muda no servidor. Só vale com o agente na própria máquina do Defense: as candidatas são portas que programas locais
escutam (não há varredura de rede). A conferência de cada porta não leva senha: não bloqueia usuário.
"""
from __future__ import annotations

import logging
from typing import Optional

import requests

MAX_CANDIDATAS = 40
# O painel de alarmes é Next.js (node); em contêiner, quem escuta é o Docker/WSL
PROGRAMAS_ALARMES = ("node", "docker", "wslrelay")
_descobertas: dict = {}  # (serviço, ip, porta cadastrada) -> porta encontrada


def responde_api(ip: str, porta: int, timeout: int = 4) -> bool:
    """A porta devolve `realm` e `randomKey` como a API do Defense? Pergunta sempre pelo usuário `system`, nativo do
    Defense: com um usuário cadastrado errado a resposta não traz esses campos e a porta certa pareceria errada."""
    try:
        with requests.Session() as sessao:
            sessao.verify = False
            resp = sessao.post(f"https://{ip}:{porta}/brms/api/v1.0/accounts/authorize",
                               json={"userName": "system", "clientType": "WINPC_V2"}, timeout=timeout)
        corpo = resp.json()
        dados = corpo if corpo.get("realm") else (corpo.get("data") or {})
        return bool(dados.get("realm") and dados.get("randomKey"))
    except Exception:
        return False


def responde_alarmes(ip: str, porta: int, timeout: int = 4) -> bool:
    """A porta é a do painel de alarmes? Um login sem o cookie CSRF é barrado (403) antes de qualquer credencial."""
    try:
        resp = requests.post(f"http://{ip}:{porta}/api/auth/login", json={}, timeout=timeout)
        return resp.status_code == 403 and "csrf" in resp.text.lower()
    except Exception:
        return False


def _ip_desta_maquina(ip: str) -> bool:
    if ip == "localhost" or ip.startswith("127."):
        return True
    try:
        import psutil
        return any(end.address == ip for lista in psutil.net_if_addrs().values() for end in lista)
    except Exception:
        return False


def _escutas() -> list:
    """(porta, nome do programa, caminho do programa) de cada porta TCP em escuta nesta máquina."""
    try:
        import psutil
        conexoes = [(c.laddr.port, c.pid) for c in psutil.net_connections("tcp")
                    if c.status == psutil.CONN_LISTEN and c.pid]
    except Exception as e:
        logging.warning(f"  [DEFENSE] Não foi possível listar as portas em escuta ({type(e).__name__}).")
        return []
    saida = []
    for porta, pid in conexoes:
        try:
            processo = psutil.Process(pid)
            nome = processo.name().lower()
        except Exception:
            continue
        try:
            caminho = processo.exe().lower()
        except Exception:
            caminho = ""
        saida.append((porta, nome, caminho))
    return saida


def portas_do_defense() -> list:
    """Portas em escuta pelo nginx desta máquina; sem nginx, por programas instalados na pasta do Defense."""
    escutas = _escutas()
    nginx = {porta for porta, nome, _ in escutas if "nginx" in nome}
    da_pasta = {porta for porta, _, caminho in escutas if "defense" in caminho}
    return sorted(nginx or da_pasta)[:MAX_CANDIDATAS]


def portas_dos_alarmes() -> list:
    return sorted({porta for porta, nome, _ in _escutas()
                   if any(p in nome for p in PROGRAMAS_ALARMES)})[:MAX_CANDIDATAS]


def porta_em_uso(ip: str, cadastrada: int, servico: str = "api") -> int:
    """Porta a tentar primeiro: a já descoberta para este cadastro ou a própria cadastrada."""
    return _descobertas.get((servico, ip, cadastrada), cadastrada)


def outra_porta(ip: str, tentada: int, cadastrada: int, servico: str = "api") -> Optional[int]:
    """Chamar depois de uma falha na porta `tentada` (`servico`: "api" ou "alarmes"). Devolve a porta certa, ou None se
    `tentada` é mesmo a do serviço (o problema é outro: não repetir o login), se o servidor é outra máquina ou se não
    há outra."""
    responde, listar = ((responde_alarmes, portas_dos_alarmes) if servico == "alarmes"
                        else (responde_api, portas_do_defense))
    if not _ip_desta_maquina(ip) or responde(ip, tentada):
        return None
    chave = (servico, ip, cadastrada)
    _descobertas.pop(chave, None)
    candidatas = [p for p in dict.fromkeys([cadastrada, *listar()]) if p != tentada]
    rotulo = "O painel de alarmes" if servico == "alarmes" else "A API"
    for porta in candidatas:
        if responde(ip, porta):
            if porta != cadastrada:
                _descobertas[chave] = porta
                logging.warning(f"  [DEFENSE] {rotulo} não está na porta cadastrada ({cadastrada}); usando a porta "
                                f"{porta}, encontrada no servidor. Atualize o cadastro do equipamento no painel.")
            return porta
    logging.warning(f"  [DEFENSE] {rotulo}: nenhuma porta respondeu em {ip}. Testadas: "
                    f"{', '.join(map(str, [tentada, *candidatas]))}.")
    return None
