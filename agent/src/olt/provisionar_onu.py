"""Provisionamento de ONU numa OLT FiberHome pedido pelo painel/IA (`onu_task` do ping, agente >= 1.2.2).

O servidor manda os comandos prontos das duas familias de CLI (services/provisionamento_onu.py); aqui o agente faz o
login como na leitura (unm_telnet.abrir_sessao, que ja deixa a CLI no diretorio `onu` da familia classica ou no modo
`config` da AN6000), escolhe a lista da familia detectada e roda um comando por vez, parando no primeiro que a OLT
recusar ou nao responder. A senha PPPoE (lista `mascarar`) nunca vai ao log nem volta ao servidor."""
import logging
import re

from src.olt.unm_telnet import abrir_sessao

LIMITE_PADRAO_S = 15
MAX_RESPOSTA = 1500
MASCARA = "****"
# Respostas de erro da CLI FiberHome (as duas familias); "^" sozinho na linha marca a posicao do erro de sintaxe
_RE_ERRO = re.compile(
    r"unknown command|command not found|invalid|incomplete|parameter error|\berror\b|\bfail|not exist|"
    r"unrecogni[sz]ed|wrong|denied|already exist|^\s*%|^\s*\^\s*$",
    re.I | re.M,
)


def mascarar(texto, segredos) -> str:
    texto = str(texto or "")
    for s in segredos or []:
        if s:
            texto = texto.replace(s, MASCARA)
    return texto


def resposta_com_erro(resposta: str) -> bool:
    return bool(_RE_ERRO.search(resposta or ""))


def _comandos_da_familia(task: dict, familia: str) -> list:
    saida = []
    for item in (task.get("comandos") or {}).get(familia) or []:
        if isinstance(item, (list, tuple)) and item:
            cmd, limite = str(item[0]), (item[1] if len(item) > 1 else LIMITE_PADRAO_S)
        else:
            cmd, limite = str(item), LIMITE_PADRAO_S
        try:
            limite = max(1.0, min(float(limite), 180.0))
        except (TypeError, ValueError):
            limite = LIMITE_PADRAO_S
        if cmd.strip() and "\n" not in cmd and "\r" not in cmd:
            saida.append((cmd.strip(), limite))
    return saida


def executar_provisionamento(task: dict, abrir=abrir_sessao) -> dict:
    """{'sucesso', 'mensagem', 'familia', 'saida': [{'comando', 'resposta', 'ok'}]}. Nunca levanta erro."""
    segredos = task.get("mascarar") or []
    ip = task.get("olt_ip")
    try:
        porta = int(task.get("porta") or 23)
    except (TypeError, ValueError):
        porta = 23
    saida, familia = [], None
    try:
        sessao, familia = abrir(ip, task.get("usuario") or "", task.get("senha") or "",
                                task.get("enable") or task.get("senha") or "", porta)
    except Exception as e:
        return {"sucesso": False, "mensagem": mascarar(f"Falha no login na OLT {ip}: {e}", segredos)[:500],
                "familia": None, "saida": []}
    try:
        comandos = _comandos_da_familia(task, familia)
        if not comandos:
            return {"sucesso": False, "familia": familia, "saida": [],
                    "mensagem": f"O servidor nao mandou comandos para a CLI '{familia}' desta OLT."}
        for cmd, limite in comandos:
            resposta = sessao.comando(cmd, limite_s=limite, limpar=True)
            sem_prompt = not getattr(sessao, "chegou_prompt", True)
            ok = not sem_prompt and not resposta_com_erro(resposta)
            saida.append({"comando": mascarar(cmd, segredos), "ok": ok,
                          "resposta": mascarar(resposta.strip(), segredos)[-MAX_RESPOSTA:]})
            if not ok:
                motivo = "a OLT nao respondeu a tempo" if sem_prompt else "a OLT recusou o comando"
                return {"sucesso": False, "familia": familia, "saida": saida,
                        "mensagem": mascarar(f"Parou no comando '{cmd}': {motivo}. Os comandos anteriores ja foram "
                                             "aplicados.", segredos)[:500]}
        return {"sucesso": True, "familia": familia, "saida": saida,
                "mensagem": f"ONU {task.get('indice')} provisionada ({len(saida)} comandos, CLI {familia})."}
    except Exception as e:
        logging.warning(f"[OLT] {ip}: falha no provisionamento da ONU {task.get('indice')}: {mascarar(e, segredos)}")
        return {"sucesso": False, "familia": familia, "saida": saida,
                "mensagem": mascarar(f"Falha na sessao com a OLT: {e}", segredos)[:500]}
    finally:
        try:
            sessao.sair()
        finally:
            sessao.fechar()


def atender_provisionamento_onu(task: dict, conf: dict, executar=None, enviar_resultado=None) -> bool:
    """Executa o `onu_task` e devolve o resultado ao servidor. Nunca levanta erro. Dependencias injetaveis para teste."""
    from src.application.api_client import send_resultado_provisionamento_onu
    executar = executar or executar_provisionamento
    enviar_resultado = enviar_resultado or send_resultado_provisionamento_onu
    try:
        resultado = executar(task)
    except Exception as e:  # executar_provisionamento nao levanta; isto protege uma injecao de teste
        resultado = {"sucesso": False, "mensagem": mascarar(e, task.get("mascarar"))[:500], "saida": []}
    enviar_resultado(conf, resultado)
    return bool(resultado.get("sucesso"))
