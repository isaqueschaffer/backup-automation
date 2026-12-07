"""
Descoberta da porta HTTPS da API do Intelbras Defense IA (nginx), para quando a porta cadastrada muda no servidor.
Só vale com o agente na própria máquina do Defense: as candidatas são as portas que o nginx local escuta (não há
varredura de rede). Cada porta é conferida só com o primeiro passo do login, que não leva senha: não bloqueia usuário.
"""
from __future__ import annotations

import logging
from typing import Optional

import requests

MAX_CANDIDATAS = 40
_descobertas: dict = {}  # (ip, porta cadastrada) -> porta encontrada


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


def _ip_desta_maquina(ip: str) -> bool:
    if ip == "localhost" or ip.startswith("127."):
        return True
    try:
        import psutil
        return any(end.address == ip for lista in psutil.net_if_addrs().values() for end in lista)
    except Exception:
        return False


def portas_do_defense() -> list:
    """Portas TCP em escuta pelo nginx desta máquina; sem nginx, por programas instalados na pasta do Defense."""
    try:
        import psutil
        escutas = [(c.laddr.port, c.pid) for c in psutil.net_connections("tcp")
                   if c.status == psutil.CONN_LISTEN and c.pid]
    except Exception as e:
        logging.warning(f"  [DEFENSE] Não foi possível listar as portas em escuta ({type(e).__name__}).")
        return []
    nginx, da_pasta = set(), set()
    for porta, pid in escutas:
        try:
            processo = psutil.Process(pid)
            if "nginx" in processo.name().lower():
                nginx.add(porta)
            elif "defense" in processo.exe().lower():
                da_pasta.add(porta)
        except Exception:
            continue
    return sorted(nginx or da_pasta)[:MAX_CANDIDATAS]


def porta_em_uso(ip: str, cadastrada: int) -> int:
    """Porta a tentar primeiro: a já descoberta para este cadastro ou a própria cadastrada."""
    return _descobertas.get((ip, cadastrada), cadastrada)


def outra_porta(ip: str, tentada: int, cadastrada: int) -> Optional[int]:
    """Chamar depois de uma falha na porta `tentada`. Devolve a porta certa, ou None se `tentada` responde como a API
    (o problema é outro: não repetir o login) ou se não há outra."""
    if responde_api(ip, tentada):
        return None
    _descobertas.pop((ip, cadastrada), None)
    if not _ip_desta_maquina(ip):
        return None
    candidatas = [p for p in dict.fromkeys([cadastrada, *portas_do_defense()]) if p != tentada]
    for porta in candidatas:
        if responde_api(ip, porta):
            if porta != cadastrada:
                _descobertas[(ip, cadastrada)] = porta
                logging.warning(f"  [DEFENSE] A API não está na porta cadastrada ({cadastrada}); usando a porta "
                                f"{porta}, encontrada no servidor. Atualize o cadastro do equipamento no painel.")
            return porta
    logging.warning(f"  [DEFENSE] Nenhuma porta respondeu como a API em {ip}. Testadas: "
                    f"{', '.join(map(str, [tentada, *candidatas]))}.")
    return None
