"""Uso das placas de vídeo Intel e AMD no Windows (a NVIDIA vem do nvidia-smi, pelo GPUtil, em `api_client`).

Usa os contadores de desempenho do próprio Windows ("GPU Engine" e "GPU Adapter Memory", Windows 10 1709 ou
Server 2019 em diante) pela PDH, dentro do processo, com os nomes em inglês (valem em qualquer idioma). Os contadores
de uso são uma taxa: a consulta fica aberta e cada ping mede o intervalo desde o ping anterior, então a primeira
leitura não traz nada. O registro do DirectX diz o nome de cada adaptador (LUID). Sem os contadores (Windows antigo,
máquina virtual sem vídeo), desiste na primeira tentativa e não volta a tentar."""
import ctypes
import logging
import re
import sys
import threading
from ctypes import wintypes
from typing import Dict, List, Optional

_PDH_FMT_DOUBLE = 0x00000200
_PDH_MORE_DATA = 0x800007D2
_CONTADOR_USO = r"\GPU Engine(*)\Utilization Percentage"
_CONTADOR_MEMORIA = r"\GPU Adapter Memory(*)\Dedicated Usage"
_RE_MOTOR = re.compile(r"luid_0x([0-9a-f]+)_0x([0-9a-f]+)_phys_\d+_eng_(\d+)", re.IGNORECASE)
_RE_ADAPTADOR = re.compile(r"luid_0x([0-9a-f]+)_0x([0-9a-f]+)", re.IGNORECASE)
# Adaptadores que não são placa de vídeo (desenho por software)
_IGNORADOS = ("MICROSOFT BASIC RENDER", "MICROSOFT REMOTE", "IDD")


class _Valor(ctypes.Union):
    _fields_ = [("longValue", ctypes.c_long), ("doubleValue", ctypes.c_double),
                ("largeValue", ctypes.c_longlong), ("ponteiro", ctypes.c_void_p)]


class _Formatado(ctypes.Structure):
    _fields_ = [("CStatus", wintypes.DWORD), ("valor", _Valor)]


class _Item(ctypes.Structure):
    _fields_ = [("nome", wintypes.LPWSTR), ("formatado", _Formatado)]


_lock = threading.Lock()
_consulta = None          # (pdh, consulta, contador_uso, contador_memoria)
_desistiu = False


def _abrir():
    pdh = ctypes.WinDLL("pdh")
    alca = wintypes.HANDLE
    pdh.PdhOpenQueryW.argtypes = [wintypes.LPCWSTR, ctypes.c_size_t, ctypes.POINTER(alca)]
    pdh.PdhAddEnglishCounterW.argtypes = [alca, wintypes.LPCWSTR, ctypes.c_size_t, ctypes.POINTER(alca)]
    pdh.PdhCollectQueryData.argtypes = [alca]
    pdh.PdhGetFormattedCounterArrayW.argtypes = [alca, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD),
                                                 ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
    pdh.PdhCloseQuery.argtypes = [alca]
    for f in (pdh.PdhOpenQueryW, pdh.PdhAddEnglishCounterW, pdh.PdhCollectQueryData,
              pdh.PdhGetFormattedCounterArrayW, pdh.PdhCloseQuery):
        f.restype = wintypes.DWORD
    consulta, uso, memoria = alca(), alca(), alca()
    if pdh.PdhOpenQueryW(None, 0, ctypes.byref(consulta)) != 0:
        raise OSError("PdhOpenQuery falhou")
    if pdh.PdhAddEnglishCounterW(consulta, _CONTADOR_USO, 0, ctypes.byref(uso)) != 0:
        pdh.PdhCloseQuery(consulta)
        raise OSError("este Windows não tem os contadores de GPU")
    if pdh.PdhAddEnglishCounterW(consulta, _CONTADOR_MEMORIA, 0, ctypes.byref(memoria)) != 0:
        memoria = None
    pdh.PdhCollectQueryData(consulta)    # primeira amostra: as próximas medem a partir dela
    return pdh, consulta, uso, memoria


def _valores(pdh, contador) -> List[tuple]:
    """[(instância, valor)] de um contador com curinga."""
    tamanho, quantidade = wintypes.DWORD(0), wintypes.DWORD(0)
    status = pdh.PdhGetFormattedCounterArrayW(contador, _PDH_FMT_DOUBLE, ctypes.byref(tamanho),
                                              ctypes.byref(quantidade), None)
    if status != _PDH_MORE_DATA or not tamanho.value:
        return []
    buffer = ctypes.create_string_buffer(tamanho.value)
    if pdh.PdhGetFormattedCounterArrayW(contador, _PDH_FMT_DOUBLE, ctypes.byref(tamanho),
                                        ctypes.byref(quantidade), buffer) != 0:
        return []
    itens = ctypes.cast(buffer, ctypes.POINTER(_Item))
    return [(itens[i].nome, itens[i].formatado.valor.doubleValue) for i in range(quantidade.value)
            if itens[i].formatado.CStatus in (0, 1)]


def adaptadores() -> Dict[int, str]:
    """{LUID: nome} dos adaptadores de vídeo, do registro do DirectX."""
    import winreg

    saida: Dict[int, str] = {}
    try:
        raiz = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\DirectX")
    except OSError:
        return saida
    with raiz:
        for i in range(winreg.QueryInfoKey(raiz)[0]):
            try:
                with winreg.OpenKey(raiz, winreg.EnumKey(raiz, i)) as chave:
                    nome = str(winreg.QueryValueEx(chave, "Description")[0])
                    saida[int(winreg.QueryValueEx(chave, "AdapterLuid")[0])] = nome
            except (OSError, ValueError):
                continue
    return saida


def _luid(alto: str, baixo: str) -> int:
    return (int(alto, 16) << 32) | int(baixo, 16)


def agregar(usos: List[tuple], memorias: List[tuple], nomes: Dict[int, str]) -> List[dict]:
    """Junta os contadores por placa. O uso de uma placa é o do motor mais ocupado (3D, vídeo, cópia...), somando os
    processos de cada motor, como o Gerenciador de Tarefas."""
    motores: Dict[tuple, float] = {}
    for instancia, valor in usos:
        achado = _RE_MOTOR.search(instancia or "")
        if achado:
            chave = (_luid(achado.group(1), achado.group(2)), achado.group(3))
            motores[chave] = motores.get(chave, 0.0) + max(0.0, valor)
    por_luid: Dict[int, float] = {}
    for (luid, _motor), valor in motores.items():
        por_luid[luid] = max(por_luid.get(luid, 0.0), valor)
    dedicada: Dict[int, float] = {}
    for instancia, valor in memorias:
        achado = _RE_ADAPTADOR.search(instancia or "")
        if achado:
            dedicada[_luid(achado.group(1), achado.group(2))] = valor
    saida: Dict[str, dict] = {}
    for luid, uso in por_luid.items():
        nome = nomes.get(luid)
        if not nome or any(i in nome.upper() for i in _IGNORADOS):
            continue
        placa = {"nome": nome, "uso_percent": round(min(uso, 100.0), 1)}
        if luid in dedicada:
            placa["mem_usada_mb"] = round(dedicada[luid] / (1024 ** 2))
        anterior = saida.get(nome)
        if anterior is None or placa["uso_percent"] > anterior["uso_percent"]:
            saida[nome] = placa
    return sorted(saida.values(), key=lambda p: p["nome"])


def medir() -> List[dict]:
    """Placas com o uso desde a leitura anterior. Lista vazia na primeira vez ou sem contadores."""
    global _consulta, _desistiu
    if sys.platform != "win32":
        return []
    with _lock:
        if _desistiu:
            return []
        try:
            if _consulta is None:
                _consulta = _abrir()
                return []
            pdh, consulta, uso, memoria = _consulta
            if pdh.PdhCollectQueryData(consulta) != 0:
                return []
            return agregar(_valores(pdh, uso), _valores(pdh, memoria) if memoria else [], adaptadores())
        except Exception as e:
            _desistiu = True
            logging.info(f"Uso das placas de vídeo Intel/AMD indisponível: {e}")
            return []


def completar(telemetria: dict, medidas: Optional[List[dict]] = None) -> None:
    """Acrescenta à telemetria do ping o uso das placas que o nvidia-smi não cobre. Sem NVIDIA, a placa mais ocupada
    vira a principal (`gpu_name`/`gpu_percent`), que o painel e o histórico já mostram."""
    medidas = medir() if medidas is None else medidas
    outras = [p for p in medidas if "NVIDIA" not in p["nome"].upper()]
    if not outras:
        return
    if not telemetria.get("gpu_name"):
        principal = max(outras, key=lambda p: p["uso_percent"])
        telemetria["gpu_name"] = principal["nome"]
        telemetria["gpu_percent"] = principal["uso_percent"]
        outras = [p for p in outras if p is not principal]
    if outras:
        telemetria["gpus"] = list(telemetria.get("gpus") or []) + outras
