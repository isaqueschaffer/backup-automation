"""Provisionamento de ONU numa OLT FiberHome pelo agente (Telnet, a mesma sessão da leitura das ONUs): autorizar a ONU
(whitelist) e, conforme o modo, configurar a WAN PPPoE/DHCP ou a VLAN em bridge numa porta LAN, e salvar.

O servidor valida os dados e monta os comandos das DUAS famílias de CLI (o agente descobre a família depois do login,
como na leitura, e roda a lista dela, parando no primeiro erro). Assim, ajustar a sintaxe não exige agente novo.
- classico (AN5516/AN5116, firmware V104): o agente entra já no diretório `onu`. O `set whitelist` foi conferido com
  `?` numa AN5516 real (Surfland, 17/12/2026): o parâmetro é `pon`, não `link` (com `link` a OLT responde
  "% Unknown command."). O resto (`set wancfg`/`set wanbind`/`apply`, `cd lan` + `set epon ... vlan_mode`) vem da skill
  olt-fiberhome-config e ainda não foi conferido.
- config (AN6000/AN6001, V105): o agente entra já no modo `config`. Sintaxe do "AN6000 Series CLI Configuration
  Guide" versão B (whitelist add, interface pon, onu wan-cfg, onu port vlan, save).

Tudo o que vai para a linha de comando passa por lista de caracteres permitidos (sem espaço, `?` nem aspas): um valor
com espaço viraria outro parâmetro e o `?` abre a ajuda da CLI no meio do comando.

Nome da ONU (agente >= 1.2.4): a OLT não guarda nome; o que aparece no painel vem do banco da UNM2000
(`t_ontdevice.cobjectname`, lido pelo agente). Com `nome`, o agente grava esse campo depois da autorização; a tarefa
RENOMEAR (montar_tarefa_renomear) só grava o nome de uma ONU que já existe. O nome não vai à CLI. A tela da UNM2000
só mostra o nome depois de reiniciar o serviço dela; a pedido do usuário (17/12/2026) toda tarefa com nome leva
`reiniciar_unm2000` e o agente >= 1.2.5 reinicia a UNM2000 depois de gravar (a gerência fica fora alguns minutos).
Desde 18/12/2026 só para agentes >= 1.2.7 (ajustar_reinicio): a 1.2.6 deixou serviços parados na Surfland."""
import re
from typing import Any, Dict, List, Optional, Tuple

from fastapi import HTTPException

from schemas import ProvisionarOnuRequest, RenomearOnuRequest
from services.padroes_unm2000 import com_padroes
from services.segredos_config import config_extra_para_agente

PORTAS_WAN_PADRAO = ["fe1", "fe2", "fe3", "fe4", "ssid1"]
TPID = 33024  # 0x8100
LIMITE_COMANDO_S = 15
LIMITE_SALVAR_S = 120
MASCARA = "****"

_RE_SERIAL_GPON = re.compile(r"^[A-Z]{4}[0-9A-F]{8}$")
_RE_MAC = re.compile(r"^[0-9A-F]{12}$")
_RE_TIPO = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.\-/]{0,31}$")
_RE_PPPOE = re.compile(r"^[!#-&(-/0-9:;<=>@A-Z\[\]^_`a-z{|}~]{1,64}$")  # ASCII visível sem " ' ? \ e espaço
_RE_NOME_ONU = re.compile(r"^[^\x00-\x1f\x7f]{1,64}$")
_RE_HOST = re.compile(r"^\s*(?:(?P<nome>[^=]+?)\s*=\s*)?(?P<ip>[A-Za-z0-9][A-Za-z0-9.\-_]*)\s*$")


def normalizar_serial(serial: str) -> str:
    """'fhtt-1234abcd' -> 'FHTT1234ABCD'; MAC sem separadores. ValueError se não for serial GPON nem MAC."""
    s = re.sub(r"[\s:.\-]", "", serial or "").upper()
    if not (_RE_SERIAL_GPON.match(s) or _RE_MAC.match(s)):
        raise ValueError("Serial inválido: use o serial GPON (4 letras + 8 hexadecimais, ex.: FHTT1234ABCD) ou o MAC "
                         "de 12 dígitos da ONU.")
    return s


def serial_cli_classico(serial: str) -> str:
    """Serial como a AN5516 aceita no `set whitelist`: o hexadecimal em minúsculas ('FHTT969EBFE8' -> 'FHTT969ebfe8').
    Conferido na Surfland (17/12/2026): em maiúsculas a OLT responde "[Error -598]: Invalid Physical ID.", e
    `show discovery`/`show authorization` listam o serial assim. MAC (EPON, 12 hexadecimais) segue como veio."""
    gpon = _RE_SERIAL_GPON.match(serial) and not _RE_MAC.match(serial)
    return serial[:4] + serial[4:].lower() if gpon else serial


def normalizar_nome(nome: Optional[str]) -> Optional[str]:
    """Nome da ONU com os espaços normalizados; None se vazio. HTTPException 400 se tiver caractere de controle."""
    texto = " ".join(str(nome or "").split())
    if not texto:
        return None
    if not _RE_NOME_ONU.match(texto):
        raise HTTPException(status_code=400, detail="nome inválido: até 64 caracteres, sem caracteres de controle.")
    return texto


def hosts_da_config(cfg: dict) -> List[Dict[str, str]]:
    """OLTs do equipamento (campo `olts`: uma por linha, 'IP' ou 'Nome=IP'), como o agente lê (unm_telnet.parse_hosts)."""
    valor = cfg.get("olts")
    partes = [str(p) for p in valor] if isinstance(valor, (list, tuple)) else re.split(r"[\n,;]+", str(valor or ""))
    saida, vistos = [], set()
    for parte in partes:
        m = _RE_HOST.match(parte)
        if not m or m.group("ip") in vistos:
            continue
        vistos.add(m.group("ip"))
        saida.append({"nome": (m.group("nome") or m.group("ip")).strip(), "ip": m.group("ip")})
    return saida


def fabricante_olt(cfg: dict) -> str:
    """Mesma regra do agente (status_olt._fabricante_olt): campo explícito ou 'unm2000' quando há `olts`."""
    fabricante = str(cfg.get("fabricante_olt") or cfg.get("fabricante") or "").lower().strip()
    return fabricante or ("unm2000" if cfg.get("olts") else "")


def validar(p: ProvisionarOnuRequest) -> Dict[str, Any]:
    """Confere as regras que o esquema não cobre. Devolve os dados normalizados; erro = HTTPException 400."""
    try:
        serial = normalizar_serial(p.serial)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if not _RE_TIPO.match(p.tipo_onu or ""):
        raise HTTPException(status_code=400, detail="tipo_onu inválido: use o modelo como a OLT mostra, sem espaços "
                                                    "(letras, números, '-', '_', '.', '/').")
    dados = {"slot": p.slot, "pon": p.pon, "onu": p.onu, "serial": serial, "tipo": p.tipo_onu, "modo": p.modo,
             "vlan": p.vlan, "cos": p.cos, "porta_lan": p.porta_lan, "salvar": p.salvar,
             "portas": list(dict.fromkeys(p.portas_wan or PORTAS_WAN_PADRAO)), "usuario": None, "senha": None,
             "nome": normalizar_nome(p.nome)}
    if p.modo != "SO_AUTORIZAR" and p.vlan is None:
        raise HTTPException(status_code=400, detail=f"Informe a vlan de serviço para o modo {p.modo}.")
    if p.modo == "PPPOE":
        for campo, valor in (("pppoe_usuario", p.pppoe_usuario), ("pppoe_senha", p.pppoe_senha)):
            if not valor:
                raise HTTPException(status_code=400, detail=f"Informe {campo} para o modo PPPOE.")
            if not _RE_PPPOE.match(valor):
                raise HTTPException(status_code=400, detail=f"{campo} inválido: até 64 caracteres, sem espaço, aspas, "
                                                            "'?' nem barra invertida (a CLI da OLT não aceita).")
        dados["usuario"], dados["senha"] = p.pppoe_usuario, p.pppoe_senha
    elif p.pppoe_usuario or p.pppoe_senha:
        raise HTTPException(status_code=400, detail="Usuário e senha PPPoE só valem no modo PPPOE.")
    return dados


def _comandos_classico(d: dict) -> List[Tuple[str, int]]:
    s, p, n = d["slot"], d["pon"], d["onu"]
    cmds = [f"set whitelist phy_addr address {serial_cli_classico(d['serial'])} password null action add slot {s} "
            f"pon {p} onu {n} type {d['tipo']}"]
    if d["modo"] in ("PPPOE", "DHCP"):
        dsp = (f"pppoe proxy disable {d['usuario']} {d['senha']} null auto" if d["modo"] == "PPPOE" else "dhcp")
        cmds += [
            f"set wancfg slot {s} {p} {n} index 1 mode internet type route {d['vlan']} {d['cos']} nat enable "
            f"qos disable dsp {dsp} active enable",
            f"set wanbind slot {s} {p} {n} index 1 entries {len(d['portas'])} {' '.join(d['portas'])}",
            f"apply wancfg slot {s} {p} {n}",
            f"apply wanbind slot {s} {p} {n}",
        ]
    elif d["modo"] == "BRIDGE":
        lan = d["porta_lan"]
        cmds += [
            "cd lan",
            f"set epon slot {s} pon {p} onu {n} port {lan} service number 1",
            f"set epon slot {s} pon {p} onu {n} port {lan} service 1 vlan_mode tag {d['cos']} {TPID} {d['vlan']}",
            f"apply onu {s} {p} {n} vlan",
            "cd ..",
        ]
    saida = [(c, LIMITE_COMANDO_S) for c in cmds]
    if d["salvar"]:
        saida += [("cd ..", LIMITE_COMANDO_S), ("save", LIMITE_SALVAR_S), ("cd onu", LIMITE_COMANDO_S)]
    return saida


def _comandos_config(d: dict) -> List[Tuple[str, int]]:
    s, p, n = d["slot"], d["pon"], d["onu"]
    cmds = [f"whitelist add phy-id {d['serial']} type {d['tipo']} slot {s} pon {p} onuid {n}"]
    if d["modo"] in ("PPPOE", "DHCP", "BRIDGE"):
        cmds.append(f"interface pon 1/{s}/{p}")
        if d["modo"] == "BRIDGE":
            lan = d["porta_lan"]
            cmds += [f"onu port vlan {n} eth {lan} service count 1",
                     f"onu port vlan {n} eth {lan} service 1 tag priority {d['cos']} tpid {TPID} vid {d['vlan']}"]
        else:
            dsp = (f"pppoe proxy disable {d['usuario']} {d['senha']} null auto" if d["modo"] == "PPPOE" else "dhcp")
            cmds.append(f"onu wan-cfg {n} index 1 mode internet type route {d['vlan']} {d['cos']} nat enable "
                        f"qos disable dsp {dsp} active enable entries {len(d['portas'])} {' '.join(d['portas'])}")
        cmds.append("exit")
    saida = [(c, LIMITE_COMANDO_S) for c in cmds]
    if d["salvar"]:
        saida.append(("save", LIMITE_SALVAR_S))
    return saida


def montar_comandos(dados: dict) -> Dict[str, List[Tuple[str, int]]]:
    """{'classico': [(comando, limite_s)], 'config': [...]} na ordem em que o agente roda."""
    return {"classico": _comandos_classico(dados), "config": _comandos_config(dados)}


def mascarar(texto: str, segredos: List[str]) -> str:
    for s in segredos:
        if s:
            texto = texto.replace(s, MASCARA)
    return texto


def _onus_da_olt(olt_status: Optional[dict], ip: str) -> Optional[List[dict]]:
    """ONUs da última leitura dessa OLT, ou None se não houver leitura sem erro."""
    for olt in (olt_status or {}).get("olts") or []:
        if isinstance(olt, dict) and olt.get("ip") == ip:
            return None if olt.get("erro") else [o for o in olt.get("onus") or [] if isinstance(o, dict)]
    return None


def conferir_na_ultima_leitura(dados: dict, onus: Optional[List[dict]]) -> None:
    """Recusa (409) serial já autorizado ou número ocupado na última leitura e escolhe o número livre se veio vazio.
    Sem leitura: só segue com o número informado."""
    if onus is None:
        if dados["onu"] is None:
            raise HTTPException(status_code=400, detail="Esta OLT ainda não tem leitura de ONUs: informe o número da "
                                                        "ONU (onu) ou consulte as ONUs antes.")
        return
    for o in onus:
        serial = re.sub(r"[\s:.\-]", "", str(o.get("serial") or o.get("mac") or "")).upper()
        if serial and serial == dados["serial"]:
            raise HTTPException(status_code=409, detail=f"A ONU {dados['serial']} já está autorizada nesta OLT "
                                                        f"(posição {o.get('indice')}).")
    ocupados = {int(o["onu"]) for o in onus
                if str(o.get("slot")) == str(dados["slot"]) and str(o.get("pon")) == str(dados["pon"])
                and str(o.get("onu", "")).isdigit()}
    if dados["onu"] is None:
        livre = next((n for n in range(1, 129) if n not in ocupados), None)
        if livre is None:
            raise HTTPException(status_code=409, detail="A PON não tem número de ONU livre (1 a 128).")
        dados["onu"] = livre
    elif dados["onu"] in ocupados:
        raise HTTPException(status_code=409, detail=f"O número {dados['slot']}/{dados['pon']}/{dados['onu']} já está "
                                                    "ocupado na última leitura da OLT; escolha outro ou deixe vazio.")


def _olt_do_pedido(equipamento, olt_ip: Optional[str]) -> Tuple[dict, Dict[str, str]]:
    """(config para o agente, OLT escolhida). HTTPException se não for OLT FiberHome lida por Telnet."""
    if (equipamento.tipo or "").upper() != "OLT":
        raise HTTPException(status_code=400, detail="O equipamento não é uma OLT.")
    cfg = com_padroes(equipamento.tipo, config_extra_para_agente(equipamento.config_extra or {}) or {})
    if "unm" not in fabricante_olt(cfg):
        raise HTTPException(status_code=400, detail="Provisionamento de ONU só existe para OLT FiberHome lida por "
                                                    "Telnet (cadastro UNM2000 com a lista de OLTs).")
    hosts = hosts_da_config(cfg)
    if not hosts:
        raise HTTPException(status_code=400, detail="Cadastre a lista de OLTs no equipamento antes.")
    if olt_ip:
        host = next((h for h in hosts if h["ip"] == olt_ip.strip()), None)
        if host is None:
            raise HTTPException(status_code=404, detail=f"A OLT {olt_ip} não está neste equipamento; OLTs: "
                                                        + ", ".join(h["ip"] for h in hosts))
    elif len(hosts) == 1:
        host = hosts[0]
    else:
        raise HTTPException(status_code=400, detail="Este equipamento tem mais de uma OLT: informe olt_ip ("
                                                    + ", ".join(h["ip"] for h in hosts) + ").")
    return cfg, host


def montar_tarefa(equipamento, p: ProvisionarOnuRequest) -> Tuple[dict, dict]:
    """Valida tudo e monta a tarefa do agente (com as credenciais Telnet). Devolve (tarefa, dados normalizados)."""
    cfg, host = _olt_do_pedido(equipamento, p.olt_ip)
    usuario = str(cfg.get("telnet_usuario") or "").strip()
    if not usuario:
        raise HTTPException(status_code=400, detail="Cadastre a lista de OLTs e o usuário Telnet no equipamento antes.")
    dados = validar(p)
    conferir_na_ultima_leitura(dados, _onus_da_olt(equipamento.olt_status, host["ip"]))
    try:
        porta = int(cfg.get("telnet_porta") or 23)
    except (TypeError, ValueError):
        porta = 23
    senha = cfg.get("telnet_senha") or ""
    tarefa = {
        "equipamento_id": str(equipamento.id), "equipamento": equipamento.name,
        "olt": host["nome"], "olt_ip": host["ip"], "porta": porta,
        "usuario": usuario, "senha": senha, "enable": cfg.get("telnet_enable") or senha,
        "indice": f"{dados['slot']}/{dados['pon']}/{dados['onu']}", "modo": dados["modo"],
        "comandos": {k: [list(c) for c in v] for k, v in montar_comandos(dados).items()},
        "mascarar": [dados["senha"]] if dados["senha"] else [],
    }
    if dados["nome"]:
        tarefa.update(serial=dados["serial"], nome=dados["nome"], banco_nomes=(cfg.get("nomes_db_nome") or None),
                      reiniciar_unm2000=REINICIAR_UNM2000)
    return tarefa, dados


# Reinício da UNM2000 depois de gravar o nome. Desligado em 18/12/2026 (a 1.2.6 não esperou o UnmNode/UnmPasNode
# pararem e deixou 4 serviços parados na Surfland) e religado no mesmo dia SÓ para agentes >= 1.2.7, que esperam
# cada serviço parar e subir (ajustar_reinicio, chamada pelas rotas com a versão da máquina).
REINICIAR_UNM2000 = True
VERSAO_MIN_REINICIO = (1, 2, 7)


def _versao(texto) -> Tuple[int, ...]:
    try:
        return tuple(int(p) for p in str(texto or "").strip().split(".")[:3])
    except ValueError:
        return ()


def ajustar_reinicio(tarefa: dict, versao_agente) -> dict:
    """Tira o pedido de reinício da UNM2000 se o agente for anterior à VERSAO_MIN_REINICIO."""
    if tarefa.get("reiniciar_unm2000") and _versao(versao_agente) < VERSAO_MIN_REINICIO:
        tarefa["reiniciar_unm2000"] = False
    return tarefa


def montar_tarefa_renomear(equipamento, p: RenomearOnuRequest) -> Tuple[dict, str]:
    """Tarefa RENOMEAR (só o nome na UNM2000, sem Telnet) para uma ONU da última leitura. Devolve (tarefa, resumo)."""
    cfg, host = _olt_do_pedido(equipamento, p.olt_ip)
    try:
        serial = normalizar_serial(p.serial)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    nome = normalizar_nome(p.nome)
    if not nome:
        raise HTTPException(status_code=400, detail="Informe o nome.")
    onus = _onus_da_olt(equipamento.olt_status, host["ip"])
    achada = next((o for o in onus or []
                   if re.sub(r"[\s:.\-]", "", str(o.get("serial") or o.get("mac") or "")).upper() == serial), None)
    if achada is None:
        raise HTTPException(status_code=404, detail=f"A ONU {serial} não está na última leitura da OLT {host['ip']}: "
                                                    "confira com consultar_onus.")
    tarefa = {
        "acao": "RENOMEAR", "equipamento_id": str(equipamento.id), "equipamento": equipamento.name,
        "olt": host["nome"], "olt_ip": host["ip"], "indice": str(achada.get("indice") or ""), "modo": "RENOMEAR",
        "serial": serial, "nome": nome, "banco_nomes": cfg.get("nomes_db_nome") or None, "mascarar": [],
        "reiniciar_unm2000": REINICIAR_UNM2000,
    }
    anterior = achada.get("nome")
    return tarefa, (f"ONU {serial} em {tarefa['indice']}: nome \"{nome}\""
                    + (f" (antes: \"{anterior}\")" if anterior else ""))


def montar_tarefa_reinicio(equipamento) -> Tuple[dict, str]:
    """Tarefa REINICIAR_UNM2000 (botão do super admin; agente >= 1.2.9): o agente do servidor da UNM2000 só reinicia
    os serviços dela, sem Telnet nem nome. Serve para quando a UNM2000 para de exportar o backup automático.
    Devolve (tarefa, resumo)."""
    if (equipamento.tipo or "").upper() != "OLT":
        raise HTTPException(status_code=400, detail="O equipamento não é uma OLT.")
    cfg = com_padroes(equipamento.tipo, config_extra_para_agente(equipamento.config_extra or {}) or {})
    fabricante = fabricante_olt(cfg)
    if fabricante and "unm" not in fabricante:
        raise HTTPException(status_code=400, detail="Só a UNM2000 (FiberHome) tem serviços para reiniciar.")
    hosts = hosts_da_config(cfg)
    tarefa = {
        "acao": "REINICIAR_UNM2000", "equipamento_id": str(equipamento.id), "equipamento": equipamento.name,
        "olt": "UNM2000", "olt_ip": hosts[0]["ip"] if hosts else (equipamento.ip or ""), "indice": "",
        "modo": "REINICIAR_UNM2000", "mascarar": [],
    }
    return tarefa, f"UNM2000 '{equipamento.name}'"


def resumo(dados: dict) -> str:
    """Texto curto (sem senha) para o log da máquina e a Auditoria."""
    extra = "" if dados["modo"] == "SO_AUTORIZAR" else f", VLAN {dados['vlan']}"
    if dados["modo"] == "PPPOE":
        extra += f", usuário PPPoE {dados['usuario']}"
    if dados["modo"] == "BRIDGE":
        extra += f", porta LAN {dados['porta_lan']}"
    if dados.get("nome"):
        extra += f", nome \"{dados['nome']}\""
    return (f"ONU {dados['serial']} ({dados['tipo']}) em {dados['slot']}/{dados['pon']}/{dados['onu']}, "
            f"modo {dados['modo']}{extra}")
