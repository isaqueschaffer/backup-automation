"""Busca de gravações em NVR/DVR Intelbras (CGI Dahua `mediaFileFind.cgi`): cria a busca, procura, lê os arquivos
achados e destrói a busca (libera memória no NVR)."""
import logging
import re
import requests
from datetime import datetime
from requests.auth import HTTPDigestAuth

TIMEOUT_S = 5
_FLAGS_GRAVACAO = {
    "condition.Flags[0]": "Timing",
    "condition.Flags[1]": "Manual",
    "condition.Flags[2]": "Event",
}


def _numero_canal(canal_id) -> int:
    """Número do canal (1-indexed); 1 se não for numérico."""
    try:
        return int(str(canal_id).strip())
    except (ValueError, TypeError):
        return 1


def _buscar_arquivos(nvr_ip, auth, condicoes: dict, quantidade=1, timeout_proximo=TIMEOUT_S):
    """Texto do `findNextFile` (até `quantidade` arquivos) da busca com `condicoes`, ou None se a busca falhou
    (sem sessão, `findFile` recusado ou HTTP diferente de 200). Erros de rede sobem; a busca é sempre destruída."""
    base = f"http://{nvr_ip}/cgi-bin/mediaFileFind.cgi"
    token = None
    try:
        # 1. Cria a sessão de busca
        r_create = requests.get(f"{base}?action=factory.create", auth=auth, timeout=TIMEOUT_S, verify=False)
        if r_create.status_code != 200 or "=" not in r_create.text:
            return None
        token = r_create.text.strip().split("=")[1].strip()

        # 2. Executa a busca
        r_find = requests.get(base, params={"action": "findFile", "object": token, **condicoes},
                              auth=auth, timeout=TIMEOUT_S, verify=False)
        if r_find.status_code != 200 or "OK" not in r_find.text:
            return None

        # 3. Lê os arquivos achados
        r_next = requests.get(f"{base}?action=findNextFile&object={token}&count={int(quantidade)}",
                              auth=auth, timeout=timeout_proximo, verify=False)
        if r_next.status_code != 200:
            return None
        return r_next.text
    finally:
        # 4. Destrói a sessão de busca para liberar memória no NVR
        if token:
            try:
                requests.get(f"{base}?action=destroy&object={token}", auth=auth, timeout=3, verify=False)
            except Exception:
                pass


def _encontrados(texto):
    """Quantidade `found=N` da resposta do findNextFile; None se ausente."""
    m = re.search(r"found=(\d+)", texto or "")
    return int(m.group(1)) if m else None


def tem_gravacao_no_dia(nvr_ip, usuario, senha, canal_id, data_ref: datetime) -> bool:
    """Há gravação no dia `data_ref` no canal (1-indexed)? Busca que falhou também devolve False."""
    ch_num = _numero_canal(canal_id)
    dt_str = data_ref.strftime("%Y-%m-%d")
    condicoes = {
        "condition.Channel": ch_num,
        "condition.StartTime": f"{dt_str} 00:00:00",
        "condition.EndTime": f"{dt_str} 23:59:59",
        **_FLAGS_GRAVACAO,
    }
    try:
        texto = _buscar_arquivos(nvr_ip, HTTPDigestAuth(usuario, senha), condicoes)
        return bool(_encontrados(texto))
    except Exception as e:
        logging.debug(f"Erro ao verificar gravacao Intelbras canal {ch_num} dia {dt_str}: {e}")
        return False


def tem_gravacao_entre(nvr_ip, usuario, senha, canal_id, inicio, fim):
    """True se há gravação entre `inicio` e `fim`, False se confirmadamente não há, None se a busca falhou ou foi
    inconclusiva."""
    ch_num = _numero_canal(canal_id)
    condicoes = {
        "condition.Channel": ch_num,
        "condition.StartTime": inicio.strftime("%Y-%m-%d %H:%M:%S"),
        "condition.EndTime": fim.strftime("%Y-%m-%d %H:%M:%S"),
        **_FLAGS_GRAVACAO,
    }
    try:
        encontrados = _encontrados(_buscar_arquivos(nvr_ip, HTTPDigestAuth(usuario, senha), condicoes))
        return None if encontrados is None else encontrados > 0
    except Exception as e:
        logging.debug(f"Erro ao verificar gravacao Intelbras canal {ch_num} entre {inicio} e {fim}: {e}")
        return None


def buscar_trechos_intelbras(nvr_ip, usuario, senha, canal_id, inicio, fim, max_results=100):
    """Trechos gravados de um canal entre `inicio` e `fim` (datetimes no relógio do NVR).
    Retorna lista de (início, fim) como datetime, [] se não há gravação, ou None se a busca falhou."""
    ch_num = _numero_canal(canal_id)
    condicoes = {
        "condition.Channel": ch_num,
        "condition.StartTime": inicio.strftime("%Y-%m-%d %H:%M:%S"),
        "condition.EndTime": fim.strftime("%Y-%m-%d %H:%M:%S"),
        "condition.Types[0]": "dav",
    }
    try:
        texto = _buscar_arquivos(nvr_ip, HTTPDigestAuth(usuario, senha), condicoes,
                                 quantidade=max_results, timeout_proximo=TIMEOUT_S * 2)
        if _encontrados(texto) is None:
            return None

        inicios, fins = {}, {}
        for idx, campo, valor in re.findall(r"items\[(\d+)\]\.(StartTime|EndTime)=([0-9: -]+)", texto):
            try:
                dt = datetime.strptime(valor.strip()[:19], "%Y-%m-%d %H:%M:%S")
            except ValueError:
                continue
            (inicios if campo == "StartTime" else fins)[idx] = dt
        return [(inicios[i], fins[i]) for i in inicios if i in fins and fins[i] > inicios[i]]
    except Exception as e:
        logging.debug(f"Erro ao buscar trechos Intelbras canal {ch_num} entre {inicio} e {fim}: {e}")
        return None


def eh_nvr_intelbras(nvr_ip, usuario, senha) -> bool:
    """O equipamento responde ao CGI Dahua/Intelbras (magicBox)?"""
    try:
        r = requests.get(f"http://{nvr_ip}/cgi-bin/magicBox.cgi?action=getDeviceType",
                         auth=HTTPDigestAuth(usuario, senha), timeout=TIMEOUT_S, verify=False)
        return r.status_code == 200 and "type=" in r.text
    except Exception:
        return False
