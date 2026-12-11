"""Inventário de hardware das máquinas: interpreta o que o agente (>= 1.1.81) lê do Windows ou do Linux.

O agente manda os dados como o sistema informa (`telemetry.hardware`); aqui saem a geração do processador, o tipo de
memória, os slots livres e só as placas de vídeo de verdade. O resultado (marcado com `v`) é o que fica gravado na
máquina e o que o painel, a planilha e o MCP mostram."""
import re
from typing import Any, Dict, List, Optional

VERSAO_FORMATO = 1
MAX_PENTES, MAX_VIDEOS = 64, 8

# SMBIOS "Memory Device — Type" e "Form Factor" (valores do Win32_PhysicalMemory)
_TIPOS_MEMORIA = {20: "DDR", 21: "DDR2", 22: "DDR2", 24: "DDR3", 26: "DDR4", 27: "LPDDR", 28: "LPDDR2",
                  29: "LPDDR3", 30: "LPDDR4", 34: "DDR5", 35: "LPDDR5"}
_FORMATOS = {8: "DIMM", 12: "SO-DIMM"}
_FABRICANTES_VIDEO = {"10DE": "NVIDIA", "8086": "Intel", "1002": "AMD", "1022": "AMD", "102B": "Matrox",
                      "1A03": "ASPEED", "15AD": "VMware", "1414": "Microsoft"}
_VIRTUAL = ("VIRTUAL", "VMWARE", "QEMU", "VBOX", "XEN", "KVM", "PROXMOX", "RED HAT")
# "Placas" que são programas: acesso remoto, tela virtual, espelhamento
_VIDEO_FALSO = re.compile(r"(?i)\bidd\b|indirect display|mirror|virtual display|remote display|citrix|parsec|"
                          r"spacedesk|dameware|radmin|usb display|displaylink")
_VAZIOS = ("", "UNKNOWN", "UNDEFINED", "NOT SPECIFIED", "NONE", "N/A", "TO BE FILLED BY O.E.M.", "DEFAULT STRING",
           "SYSTEM MANUFACTURER", "SYSTEM PRODUCT NAME")


def _texto(v: Any, limite: int = 120) -> Optional[str]:
    t = " ".join(str(v or "").split())
    return None if t.upper() in _VAZIOS else t[:limite]


def _numero(v: Any) -> Optional[float]:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v or v <= 0:
        return None
    return v


def _inteiro(v: Any) -> Optional[int]:
    n = _numero(v)
    return int(n) if n is not None else None


def _gb(octetos: Any) -> Optional[float]:
    n = _numero(octetos)
    if n is None:
        return None
    valor = round(n / (1024 ** 3), 1)
    return int(valor) if valor == int(valor) else valor


def _dict(v: Any) -> dict:
    return v if isinstance(v, dict) else {}


def _lista(v: Any, limite: int) -> List[dict]:
    return [i for i in v if isinstance(i, dict)][:limite] if isinstance(v, list) else []


def geracao_do_processador(nome: Optional[str]) -> Optional[str]:
    """Geração pelo nome comercial (o sistema não informa). None quando o nome não permite dizer."""
    t = re.sub(r"\((?:R|TM)\)", "", nome or "", flags=re.IGNORECASE)
    t = " ".join(t.split())
    achado = re.search(r"\bCore Ultra [3579] (?:Pro )?(\d)\d{2}", t, re.IGNORECASE)
    if achado:
        return f"Core Ultra série {achado.group(1)}"
    achado = re.search(r"\bCore i[3579][ -]+(\d{3,5})", t, re.IGNORECASE)
    if achado:
        n = achado.group(1)
        if len(n) == 5 or (len(n) == 4 and n[:2] in ("10", "11", "12", "13", "14")):
            geracao = int(n[:2])
        elif len(n) == 4:
            geracao = int(n[0])
        else:
            geracao = 1
        return f"{geracao}ª geração"
    achado = re.search(r"\bCore [357] (\d)\d{2}[A-Z]*\b", t, re.IGNORECASE)
    if achado:
        return f"Core série {achado.group(1)}"
    if re.search(r"\bRyzen AI\b", t, re.IGNORECASE):
        return "Ryzen AI"
    achado = re.search(r"\bRyzen [3579] (?:PRO )?(\d)\d{3}", t, re.IGNORECASE)
    if achado:
        return f"Ryzen série {achado.group(1)}000"
    achado = re.search(r"\bXeon.*?\b(E[357])-\s?\d{4}[A-Z]*(?:\s*v(\d))?", t, re.IGNORECASE)
    if achado:
        return f"Xeon {achado.group(1).upper()} v{achado.group(2) or 1}"
    achado = re.search(r"\bXeon (?:Bronze|Silver|Gold|Platinum) \d([1-6])\d{2}", t, re.IGNORECASE)
    if achado:
        return f"Xeon Scalable {achado.group(1)}ª geração"
    return None


def _processador(itens: List[dict]) -> Optional[dict]:
    if not itens:
        return None
    nome = _texto(itens[0].get("nome"))
    nucleos = sum(_inteiro(i.get("nucleos")) or 0 for i in itens)
    threads = sum(_inteiro(i.get("threads")) or 0 for i in itens)
    return {"nome": nome, "geracao": geracao_do_processador(nome), "nucleos": nucleos or None,
            "threads": threads or None, "mhz": _inteiro(itens[0].get("mhz")), "quantidade": len(itens)}


def _unico(valores: list) -> Optional[str]:
    distintos = sorted({v for v in valores if v})
    return " + ".join(distintos) if distintos else None


def _memoria(bruto: dict, virtual: bool) -> dict:
    pentes = []
    for p in [] if virtual else _lista(bruto.get("pentes"), MAX_PENTES):
        fabricante = _texto(p.get("fabricante"), 60)
        if fabricante and re.fullmatch(r"(?:0x)?[0-9A-Fa-f]{4,}", fabricante):   # código JEDEC sem o nome
            fabricante = None
        nominal = _inteiro(p.get("velocidade"))
        pentes.append({
            "slot": _texto(p.get("slot"), 40) or _texto(p.get("banco"), 40),
            "gb": _gb(p.get("bytes")),
            "tipo": _TIPOS_MEMORIA.get(_inteiro(p.get("tipo_smbios"))),
            "formato": _FORMATOS.get(_inteiro(p.get("formato"))),
            "velocidade_mhz": _inteiro(p.get("velocidade_configurada")) or nominal,
            "velocidade_nominal_mhz": nominal,
            "fabricante": fabricante,
            "modelo": _texto(p.get("modelo"), 60),
        })
    instalada = sum(_numero(p.get("bytes")) or 0 for p in ([] if virtual else _lista(bruto.get("pentes"), MAX_PENTES)))
    total = _gb(instalada) or _gb(_dict(bruto.get("maquina")).get("memoria_bytes"))
    arranjos = [] if virtual else _lista(bruto.get("arranjos"), 16)
    slots = sum(_inteiro(a.get("slots")) or 0 for a in arranjos)
    slots = slots if pentes and slots >= len(pentes) else None
    maximo = _gb(sum(_numero(a.get("maximo_kb")) or 0 for a in arranjos) * 1024)
    if maximo is not None and (total is None or maximo < total):    # placa que preenche o campo errado
        maximo = None
    velocidades = [p["velocidade_mhz"] for p in pentes if p["velocidade_mhz"]]
    return {"total_gb": total, "tipo": _unico([p["tipo"] for p in pentes]),
            "formato": _unico([p["formato"] for p in pentes]),
            "velocidade_mhz": min(velocidades) if velocidades else None,
            "slots_total": slots, "slots_livres": slots - len(pentes) if slots is not None else None,
            "maximo_gb": maximo, "pentes": pentes}


def _videos(itens: List[dict]) -> List[dict]:
    saida = []
    for v in itens:
        nome = _texto(v.get("nome"))
        if not nome or _VIDEO_FALSO.search(nome):
            continue
        vendedor = re.search(r"VEN_([0-9A-Fa-f]{4})", str(v.get("pnp") or ""))
        fabricante = _FABRICANTES_VIDEO.get(vendedor.group(1).upper()) if vendedor else None
        dedicada = _numero(v.get("memoria_dedicada"))
        octetos = dedicada or _numero(v.get("memoria_adaptador"))
        mb = round(octetos / (1024 ** 2)) if octetos else None
        # Vídeo integrado reserva pouca memória própria e usa a RAM do computador
        compartilhada = fabricante in ("Intel", "AMD") and dedicada is not None and dedicada < 600 * 1024 ** 2
        largura, altura = _inteiro(v.get("largura")), _inteiro(v.get("altura"))
        saida.append({"nome": nome, "fabricante": fabricante, "memoria_mb": None if compartilhada else mb,
                      "memoria_compartilhada": compartilhada, "driver_versao": _texto(v.get("driver_versao"), 40),
                      "driver_data": _texto(v.get("driver_data"), 10),
                      "resolucao": f"{largura} x {altura}" if largura and altura else None})
    return saida[:MAX_VIDEOS]


def normalizar(bruto: Any) -> Optional[dict]:
    """Do que o agente manda ao inventário gravado. None quando não dá para aproveitar nada."""
    if not isinstance(bruto, dict):
        return None
    if bruto.get("v") == VERSAO_FORMATO:
        return bruto
    maquina, sistema = _dict(bruto.get("maquina")), _dict(bruto.get("sistema"))
    placa, bios = _dict(bruto.get("placa_mae")), _dict(bruto.get("bios"))
    fabricante, modelo = _texto(maquina.get("fabricante"), 80), _texto(maquina.get("modelo"), 80)
    marca = f"{fabricante or ''} {modelo or ''}".upper()
    virtual = any(v in marca for v in _VIRTUAL)
    nome_so = _texto(sistema.get("nome"), 100)
    saida = {
        "v": VERSAO_FORMATO,
        "lido_ha_min": bruto.get("lido_ha_min") if isinstance(bruto.get("lido_ha_min"), int) else None,
        "virtual": virtual,
        "sistema": {"nome": re.sub(r"^Microsoft\s+", "", nome_so) if nome_so else None,
                    "versao": _texto(sistema.get("versao"), 60), "arquitetura": _texto(sistema.get("arquitetura"), 20),
                    "instalado_em": _texto(sistema.get("instalado_em"), 10)},
        "equipamento": {"fabricante": fabricante, "modelo": modelo},
        "placa_mae": {"fabricante": _texto(placa.get("fabricante"), 80), "modelo": _texto(placa.get("modelo"), 80)},
        "bios": {"versao": _texto(bios.get("versao"), 60), "data": _texto(bios.get("data"), 10)},
        "processador": _processador(_lista(bruto.get("processadores"), 8)),
        "memoria": _memoria(bruto, virtual),
        "videos": _videos(_lista(bruto.get("videos"), 32)),
    }
    if not (saida["processador"] or saida["memoria"]["total_gb"] or saida["sistema"]["nome"]):
        return None
    return saida


def aplicar(nova: Dict[str, Any], anterior: Any) -> Dict[str, Any]:
    """Telemetria do ping a gravar: interpreta o inventário recebido ou mantém o anterior. O agente demora alguns
    segundos para ler o hardware depois de iniciar, e a telemetria é substituída inteira a cada ping."""
    saida = dict(nova)
    inventario = None
    try:
        inventario = normalizar(saida.get("hardware"))
    except Exception:   # inventário estranho nunca derruba o ping
        inventario = None
    if inventario is None:
        antigo = anterior.get("hardware") if isinstance(anterior, dict) else None
        inventario = antigo if isinstance(antigo, dict) and antigo.get("v") == VERSAO_FORMATO else None
    if inventario is None:
        saida.pop("hardware", None)
    else:
        saida["hardware"] = inventario
    return saida


def da_maquina(telemetria: Any) -> Optional[dict]:
    inventario = telemetria.get("hardware") if isinstance(telemetria, dict) else None
    return inventario if isinstance(inventario, dict) and inventario.get("v") == VERSAO_FORMATO else None


def discos_da_maquina(telemetria: Any) -> List[dict]:
    """Discos físicos (SMART) em formato de inventário. O volume de uma controladora RAID vem marcado
    (`volume_raid`) e os discos que o formam também (`no_raid`): somar os três daria o dobro ou o triplo do real."""
    fisicos = telemetria.get("discos_fisicos") if isinstance(telemetria, dict) else None
    saida = []
    for d in _lista(_dict(fisicos).get("discos"), 60):
        saida.append({"modelo": _texto(d.get("modelo")), "tipo": _texto(d.get("tipo"), 10),
                      "tamanho_gb": round(d["tamanho"] / 1e9) if _numero(d.get("tamanho")) else None,
                      "nivel": _texto(d.get("nivel"), 15),
                      **({"volume_raid": True} if d.get("raid") is True else {}),
                      **({"no_raid": True} if d.get("vd_membro") else {})})
    return saida
