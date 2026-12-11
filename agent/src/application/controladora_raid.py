"""Controladora RAID Dell PERC / LSI MegaRAID lida pelo utilitário de linha de comando, só no Windows.

Atrás de uma PERC o Windows só enxerga o disco virtual (Get-PhysicalDisk com BusType RAID, modelo "Dell VIRTUAL
DISK") e esconde o SMART dos discos de verdade. O utilitário da própria controladora mostra o que interessa:
- estado de cada disco virtual (Optimal, Degraded, Offline) e o nível de RAID;
- estado de cada disco físico (Online, Failed, Rebuild, hot spare), falha prevista, alerta SMART, erros de mídia e
  temperatura;
- a bateria (BBU) do cache.

O agente NÃO traz o utilitário (é programa da Dell/Broadcom): o técnico copia para a pasta `ferramentas` do agente
(ou instala o pacote da Dell) e o agente usa o primeiro que achar, nesta ordem:
- `perccli64.exe` (Dell, PERC H330/H730/H740 em diante) e `storcli64.exe` (Broadcom): mesma sintaxe, saída em JSON;
- `MegaCli64.exe`/`MegaCli.exe` (LSI): o que atende PERC 6/i e H700 (servidores 11ª geração, como o R410).

Só leitura: nenhum comando que mude a controladora. Sem utilitário, `ler()` devolve None e nada muda."""
import json
import logging
import os
import re
import subprocess
from pathlib import Path
from typing import List, Optional, Tuple

TIMEOUT_S = 60

# Estados (perccli abrevia; MegaCli escreve por extenso) -> (rótulo em português, nível)
ESTADOS_VD = {
    "OPTL": ("Ótimo", "ok"), "OPTIMAL": ("Ótimo", "ok"),
    "DGRD": ("Degradado", "err"), "DEGRADED": ("Degradado", "err"),
    "PDGD": ("Parcialmente degradado", "err"), "PARTIALLY DEGRADED": ("Parcialmente degradado", "err"),
    "OFLN": ("Offline", "err"), "OFFLINE": ("Offline", "err"),
    "REC": ("Recuperando", "warn"), "CAC": ("Cache pendente", "warn"),
}
ESTADOS_PD = {
    "ONLN": ("Online", "ok"), "ONLINE": ("Online", "ok"),
    "GHS": ("Reserva (hot spare)", "ok"), "DHS": ("Reserva (hot spare)", "ok"), "HOTSPARE": ("Reserva (hot spare)", "ok"),
    "UGOOD": ("Livre", "ok"), "UNCONFIGURED(GOOD)": ("Livre", "ok"), "JBOD": ("JBOD", "ok"),
    "RBLD": ("Reconstruindo", "warn"), "REBUILD": ("Reconstruindo", "warn"), "CPYBCK": ("Copiando", "warn"),
    "COPYBACK": ("Copiando", "warn"),
    "OFFLN": ("Offline", "err"), "OFFLINE": ("Offline", "err"), "FAILED": ("Com falha", "err"),
    "UBAD": ("Com defeito", "err"), "UNCONFIGURED(BAD)": ("Com defeito", "err"), "MSNG": ("Ausente", "err"),
    "MISSING": ("Ausente", "err"),
}
_ORDEM = {"ok": 0, "warn": 1, "err": 2}


# ─── Onde procurar o utilitário ──────────────────────────────────────────────────────────

def _pastas() -> List[Path]:
    """Só pastas que exigem administrador para gravar: o serviço roda como SYSTEM e executa o que achar aqui, então
    nada solto na raiz do disco (qualquer usuário cria pasta lá) nem do PATH."""
    pastas = []
    try:
        from src.core.config import DIR_AGENT
        pastas.append(Path(DIR_AGENT) / "ferramentas")
    except Exception:
        pass
    pf = os.environ.get("ProgramFiles", r"C:\Program Files")
    pf86 = os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")
    pastas += [Path(pf) / "Dell" / "PERCCLI", Path(pf) / "Dell" / "SysMgt" / "perccli", Path(pf) / "Broadcom" / "StorCLI",
               Path(pf) / "MegaRAID Storage Manager", Path(pf86) / "MegaRAID Storage Manager"]
    return pastas


def localizar() -> Optional[Tuple[str, Path]]:
    """(tipo, caminho) do primeiro utilitário encontrado; tipo é 'perccli' (perccli/storcli) ou 'megacli'."""
    nomes = (("perccli64.exe", "perccli"), ("storcli64.exe", "perccli"), ("perccli.exe", "perccli"),
             ("storcli.exe", "perccli"), ("MegaCli64.exe", "megacli"), ("MegaCli.exe", "megacli"))
    for nome, tipo in nomes:
        for pasta in _pastas():
            caminho = pasta / nome
            if caminho.is_file():
                return tipo, caminho
    return None


def _rodar(exe: Path, args: List[str]) -> str:
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
    # cwd na pasta do utilitário: o MegaCli grava MegaSAS.log ali (o -NoLog evita, mas nem toda versão respeita)
    proc = subprocess.run([str(exe)] + args, capture_output=True, timeout=TIMEOUT_S, creationflags=flags,
                          cwd=str(exe.parent))
    return proc.stdout.decode("utf-8", errors="replace")


# ─── Utilidades de texto ─────────────────────────────────────────────────────────────────

def tamanho_bytes(texto) -> Optional[float]:
    """'1.817 TB', '558.375 GB', '278.875 GB [0x...]' (unidades binárias da controladora) -> bytes."""
    m = re.search(r"([\d.,]+)\s*([KMGTP])B", str(texto or ""), re.I)
    if not m:
        return None
    try:
        valor = float(m.group(1).replace(",", "."))
    except ValueError:
        return None
    return valor * 1024 ** ("KMGTP".index(m.group(2).upper()) + 1)


def _temperatura(texto) -> Optional[int]:
    m = re.search(r"(\d+)\s*C\b", str(texto or ""))
    if not m:
        return None
    t = int(m.group(1))
    return t if 0 < t < 150 else None


def _inteiro(texto) -> Optional[int]:
    m = re.search(r"\d+", str(texto if texto is not None else ""))
    return int(m.group(0)) if m else None


def _estado(tabela: dict, texto) -> Tuple[str, str]:
    bruto = str(texto or "").strip()
    chave = bruto.upper().split(",")[0].replace(" ", "") if bruto else ""
    for k, v in tabela.items():
        if chave == k.replace(" ", ""):
            return v
    return (bruto or "Desconhecido", "warn")


def _nivel_raid_megacli(texto: str) -> Optional[str]:
    """'Primary-1, Secondary-0, RAID Level Qualifier-0' -> 'RAID 1' (Primary-1 + Secondary-3 é RAID 10)."""
    m = re.search(r"Primary-(\d+)(?:,\s*Secondary-(\d+))?", texto or "")
    if not m:
        return None
    primario, secundario = m.group(1), m.group(2)
    if primario == "1" and secundario == "3":
        return "RAID 10"
    if primario in ("5", "6") and secundario == "3":
        return f"RAID {primario}0"
    return f"RAID {primario}"


# ─── Montagem comum ──────────────────────────────────────────────────────────────────────

def _disco_fisico(ctrl: int, slot: str, modelo: str, serial: str, estado_txt, midia: str, interface: str,
                  tamanho, temperatura, falha_prevista: int, alerta_smart: bool, erros_midia: Optional[int],
                  outros_erros: Optional[int], vd: Optional[str]) -> dict:
    estado, nivel = _estado(ESTADOS_PD, estado_txt)
    motivos = []
    if nivel == "err":
        motivos.append(f"Disco {estado.lower()} na controladora (slot {slot})")
    elif nivel == "warn":
        motivos.append(f"Disco {estado.lower()} (slot {slot})")
    if alerta_smart:
        motivos.append("SMART prevê falha do disco")
        nivel = "err"
    if falha_prevista:
        motivos.append(f"Controladora prevê falha do disco ({falha_prevista} aviso(s))")
        nivel = "err"
    tipo = "SSD" if "SOLID" in midia.upper() or midia.upper() == "SSD" else ("HDD" if midia else "")
    modelo = re.sub(r"\s+", " ", modelo or "").strip() or "Disco"
    return {
        "id": f"c{ctrl}-{slot.replace(':', '-')}".lower(), "modelo": modelo if serial else f"{modelo} (slot {slot})",
        "serial": serial or "", "midia": tipo or "Unspecified", "barramento": interface or "", "tipo": tipo,
        "tamanho": tamanho, "saude": "", "temperatura": temperatura, "nivel": nivel, "motivos": motivos,
        "smart_lido": True, "unidades": [], "raid": False, "virtual": False, "na_controladora": True,
        "slot": slot, "estado": estado, "vd_membro": vd, "erros_midia": erros_midia, "outros_erros": outros_erros,
        "falha_prevista": bool(falha_prevista or alerta_smart),
    }


def _bateria(texto_estado: Optional[str], trocar: bool, saude_ruim: bool) -> Optional[dict]:
    if texto_estado is None and not trocar and not saude_ruim:
        return None
    estado = (texto_estado or "").strip()
    ok = estado.upper() in ("OPTIMAL", "OPTL", "OK", "") and not trocar and not saude_ruim
    aprendendo = "LEARN" in estado.upper() or "CHARG" in estado.upper()
    if trocar:
        rotulo = "Precisa trocar"
    elif ok:
        rotulo = "Ótima"
    elif aprendendo:
        rotulo = "Em ciclo de carga"
    else:
        rotulo = estado or "Com problema"
    return {"estado": rotulo, "ok": ok or aprendendo}


# ─── perccli / storcli (JSON) ────────────────────────────────────────────────────────────

def _json(saida: str) -> dict:
    i = saida.find("{")
    return json.loads(saida[i:]) if i >= 0 else {}


def parse_perccli(resumo: dict, detalhe: Optional[dict]) -> dict:
    """`perccli64 /call show J` (resumo) e `perccli64 /call/eall/sall show all J` (detalhe de cada disco)."""
    extra = {}
    for c in (detalhe or {}).get("Controllers") or []:
        dados = c.get("Response Data") or {}
        for chave, valor in dados.items():
            m = re.match(r"Drive (/c\d+/e\d+/s\d+|/c\d+/s\d+)( - Detailed Information)?$", chave)
            if m and m.group(2) and isinstance(valor, dict):
                info = extra.setdefault(m.group(1), {})
                for sub, conteudo in valor.items():
                    if isinstance(conteudo, dict):
                        info.update(conteudo)
    controladoras, discos, virtuais = [], [], []
    for c in resumo.get("Controllers") or []:
        status = c.get("Command Status") or {}
        dados = c.get("Response Data") or {}
        if str(status.get("Status", "")).lower() != "success" or not dados:
            continue
        ctrl = _inteiro(status.get("Controller")) or 0
        info_basica = dados.get("Basics") or {}
        modelo = dados.get("Product Name") or info_basica.get("Model") or "Controladora RAID"
        bbu = None
        for chave in ("BBU_Info", "Cachevault_Info"):
            for b in dados.get(chave) or []:
                if isinstance(b, dict):
                    bbu = _bateria(str(b["State"]) if b.get("State") else None, False, False)
        controladoras.append({"modelo": str(modelo).strip(), "bateria": bbu})
        for v in dados.get("VD LIST") or []:
            grupo = str(v.get("DG/VD") or "")
            dg, _, vdn = grupo.partition("/")
            estado, nivel = _estado(ESTADOS_VD, v.get("State"))
            virtuais.append({"vd": f"c{ctrl}/v{vdn or dg}", "dg": dg, "raid": str(v.get("TYPE") or "").replace("RAID", "RAID "),
                             "estado": estado, "nivel": nivel, "tamanho": tamanho_bytes(v.get("Size")),
                             "nome": str(v.get("Name") or "").strip(), "membros": 0})
        for p in dados.get("PD LIST") or []:
            slot = str(p.get("EID:Slt") or "").strip()
            eid, _, s = slot.partition(":")
            caminho = f"/c{ctrl}/e{eid}/s{s}" if eid.strip() else f"/c{ctrl}/s{s}"
            x = extra.get(caminho, {})
            dg = str(p.get("DG") if p.get("DG") is not None else "").strip()
            vd = next((v["vd"] for v in virtuais if v["dg"] == dg and v["vd"].startswith(f"c{ctrl}/")), None)
            discos.append(_disco_fisico(
                ctrl, slot or s, str(x.get("Model Number") or p.get("Model") or ""), str(x.get("SN") or "").strip(),
                p.get("State"), str(p.get("Med") or ""), str(p.get("Intf") or ""), tamanho_bytes(p.get("Size")),
                _temperatura(x.get("Drive Temperature")), _inteiro(x.get("Predictive Failure Count")) or 0,
                str(x.get("S.M.A.R.T alert flagged by drive") or "").strip().lower() == "yes",
                _inteiro(x.get("Media Error Count")), _inteiro(x.get("Other Error Count")), vd))
    return {"controladoras": controladoras, "virtuais": virtuais, "discos": discos}


# ─── MegaCli (texto) ─────────────────────────────────────────────────────────────────────

def _blocos(texto: str, inicio: str) -> List[Tuple[int, str]]:
    """Divide a saída por adaptador ('Adapter #0' / 'Adapter 0 --') e depois por bloco que começa com `inicio`."""
    saida = []
    partes = re.split(r"(?m)^\s*Adapter\s*#?\s*(\d+)", texto)
    for i in range(1, len(partes) - 1, 2):
        ctrl = int(partes[i])
        for bloco in re.split(rf"(?m)^(?={re.escape(inicio)})", partes[i + 1]):
            if bloco.strip().startswith(inicio):
                saida.append((ctrl, bloco))
    return saida


def _campo(bloco: str, nome: str) -> Optional[str]:
    m = re.search(rf"(?mi)^\s*{re.escape(nome)}\s*:\s*(.*?)\s*$", bloco)
    return m.group(1) if m else None


def parse_megacli(pdlist: str, ldinfo: str, bbu: str, adp: str, ldpd: str = "") -> dict:
    """`-PDList -aALL`, `-LDInfo -Lall -aALL`, `-AdpBbuCmd -GetBbuStatus -aALL`, `-AdpAllInfo -aALL` e
    `-LdPdInfo -aALL` (que liga cada disco físico ao disco virtual)."""
    modelos = {}
    for m in re.finditer(r"(?ms)^\s*Adapter\s*#\s*(\d+).*?^\s*Product Name\s*:\s*(.*?)\s*$", adp):
        modelos.setdefault(int(m.group(1)), m.group(2))

    virtuais = []
    for ctrl, bloco in _blocos(ldinfo, "Virtual Drive:"):
        n = _inteiro(_campo(bloco, "Virtual Drive"))
        estado, nivel = _estado(ESTADOS_VD, _campo(bloco, "State"))
        virtuais.append({"vd": f"c{ctrl}/v{n}", "dg": str(n), "raid": _nivel_raid_megacli(_campo(bloco, "RAID Level") or ""),
                         "estado": estado, "nivel": nivel, "tamanho": tamanho_bytes(_campo(bloco, "Size")),
                         "nome": (_campo(bloco, "Name") or "").strip(), "membros": 0})

    # Disco físico -> disco virtual: na saída do -LdPdInfo, cada "Virtual Drive:" é seguido dos seus "PD:"
    membro = {}
    for ctrl, bloco in _blocos(ldpd, "Virtual Drive:"):
        n = _inteiro(_campo(bloco, "Virtual Drive"))
        for pd in re.split(r"(?m)^(?=PD:)", bloco)[1:]:
            enc, slot = _inteiro(_campo(pd, "Enclosure Device ID")), _inteiro(_campo(pd, "Slot Number"))
            if slot is not None:
                membro[(ctrl, enc, slot)] = f"c{ctrl}/v{n}"

    discos = []
    for ctrl, bloco in _blocos(pdlist, "Enclosure Device ID"):
        enc, slot = _inteiro(_campo(bloco, "Enclosure Device ID")), _inteiro(_campo(bloco, "Slot Number"))
        if slot is None:
            continue
        rotulo = f"{enc}:{slot}" if enc is not None else str(slot)
        inquiry = re.sub(r"\s+", " ", _campo(bloco, "Inquiry Data") or "").strip()
        discos.append(_disco_fisico(
            ctrl, rotulo, inquiry, "", _campo(bloco, "Firmware state"), _campo(bloco, "Media Type") or "",
            _campo(bloco, "PD Type") or "", tamanho_bytes(_campo(bloco, "Raw Size")),
            _temperatura(_campo(bloco, "Drive Temperature")), _inteiro(_campo(bloco, "Predictive Failure Count")) or 0,
            (_campo(bloco, "Drive has flagged a S.M.A.R.T alert") or "").strip().lower() == "yes",
            _inteiro(_campo(bloco, "Media Error Count")), _inteiro(_campo(bloco, "Other Error Count")),
            membro.get((ctrl, enc, slot))))

    baterias = {}
    for m in re.finditer(r"(?ms)BBU status for Adapter\s*:\s*(\d+)(.*?)(?=BBU status for Adapter|\Z)", bbu):
        ctrl, bloco = int(m.group(1)), m.group(2)
        if re.search(r"(?i)(not present|absent|Get BBU Status Failed)", bloco):
            continue
        trocar = (_campo(bloco, "Battery Replacement required") or "").strip().lower() == "yes"
        soh = (_campo(bloco, "isSOHGood") or "").strip().lower() == "no"
        estado = _campo(bloco, "Battery State")
        baterias[ctrl] = _bateria(estado, trocar, soh)

    ctrls = sorted(set(modelos) | {c for c, _ in _blocos(ldinfo, "Virtual Drive:")} | {int(v["vd"][1:].split("/")[0]) for v in virtuais})
    controladoras = [{"modelo": str(modelos.get(c) or "Controladora RAID").strip(), "bateria": baterias.get(c)} for c in ctrls]
    return {"controladoras": controladoras, "virtuais": virtuais, "discos": discos}


# ─── Leitura e junção com o que o Windows viu ────────────────────────────────────────────

def ler() -> Optional[dict]:
    """Lê a controladora pelo utilitário encontrado. None quando não há utilitário ou nenhuma controladora."""
    achado = localizar()
    if not achado:
        return None
    tipo, exe = achado
    if tipo == "perccli":
        resumo = _json(_rodar(exe, ["/call", "show", "J"]))
        try:
            detalhe = _json(_rodar(exe, ["/call/eall/sall", "show", "all", "J"]))
        except Exception as e:
            logging.info(f"Controladora RAID: detalhe dos discos indisponível ({e}).")
            detalhe = None
        dados = parse_perccli(resumo, detalhe)
    else:
        def mc(*args):
            return _rodar(exe, list(args) + ["-NoLog"])
        dados = parse_megacli(mc("-PDList", "-aALL"), mc("-LDInfo", "-Lall", "-aALL"),
                              mc("-AdpBbuCmd", "-GetBbuStatus", "-aALL"), mc("-AdpAllInfo", "-aALL"),
                              mc("-LdPdInfo", "-aALL"))
    if not dados["controladoras"] and not dados["virtuais"] and not dados["discos"]:
        logging.info(f"Controladora RAID: {exe.name} não encontrou controladora.")
        return None
    dados["ferramenta"] = exe.name
    return dados


def aplicar(discos: List[dict], raid: dict) -> List[dict]:
    """Junta a leitura da controladora aos discos do Windows: cada disco virtual (BusType RAID) ganha o estado do
    RAID e vira ok/warn/err, e os discos físicos da controladora entram na lista logo depois dele. Um disco virtual
    que o Windows não mostrou entra como item próprio."""
    virtuais = list(raid.get("virtuais") or [])
    baterias_ruins = [c for c in raid.get("controladoras") or [] if c.get("bateria") and not c["bateria"]["ok"]]
    for v in virtuais:
        v["membros"] = sum(1 for d in raid.get("discos") or [] if d.get("vd_membro") == v["vd"])
    windows_raid = [d for d in discos if d.get("raid")]
    casados = {}
    livres = list(virtuais)
    for d in windows_raid:
        if not livres:
            break
        if len(windows_raid) == 1 and len(livres) == 1:
            escolhido = livres[0]
        else:
            tam = d.get("tamanho") or 0
            candidatos = [v for v in livres if v.get("tamanho") and tam and abs(v["tamanho"] - tam) / tam < 0.03]
            escolhido = candidatos[0] if candidatos else None
        if escolhido:
            casados[id(d)] = escolhido
            livres.remove(escolhido)

    def enriquecer(d: dict, v: dict) -> None:
        motivos = list(d.get("motivos") or [])
        nivel = v["nivel"]
        rotulo = (v.get("raid") or "RAID").strip()
        if nivel != "ok":
            motivos.append(f"{rotulo} {v['estado'].lower()}" + (" (sem redundância: trocar o disco com falha)" if nivel == "err" else ""))
        for c in baterias_ruins:
            motivos.append(f"Bateria da controladora: {c['bateria']['estado'].lower()} (cache de escrita pode estar desligado)")
            nivel = max(nivel, "warn", key=_ORDEM.get)
        d.update(nivel=max(nivel, d.get("nivel") if d.get("nivel") in _ORDEM else "ok", key=_ORDEM.get),
                 motivos=motivos, vd=v["vd"], raid_nivel=v.get("raid"), raid_estado=v["estado"],
                 raid_membros=v["membros"], smart_lido=True)

    saida = []
    membros_por_vd = {}
    for p in raid.get("discos") or []:
        membros_por_vd.setdefault(p.get("vd_membro"), []).append(p)
    for d in discos:
        saida.append(d)
        v = casados.get(id(d))
        if v:
            enriquecer(d, v)
            saida.extend(membros_por_vd.pop(v["vd"], []))
    for v in livres:
        d = {"id": v["vd"].replace("/", "-"), "modelo": f"Disco virtual {v.get('raid') or ''}".strip(), "serial": "",
             "midia": "Unspecified", "barramento": "RAID", "tipo": "", "tamanho": v.get("tamanho"), "unidades": [],
             "raid": True, "virtual": False, "motivos": [], "nivel": "ok"}
        enriquecer(d, v)
        saida.append(d)
        saida.extend(membros_por_vd.pop(v["vd"], []))
    for resto in membros_por_vd.values():        # discos fora de RAID (reserva, livres) ficam no fim
        saida.extend(resto)
    return saida


def resumo_controladoras(raid: dict) -> List[dict]:
    return [{"modelo": str(c.get("modelo") or "")[:80], "bateria": c.get("bateria"),
             "ferramenta": raid.get("ferramenta")} for c in raid.get("controladoras") or []]
