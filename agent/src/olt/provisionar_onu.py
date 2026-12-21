"""Provisionamento de ONU numa OLT FiberHome pedido pelo painel/IA (`onu_task` do ping, agente >= 1.2.2).

O servidor manda os comandos prontos das duas familias de CLI (services/provisionamento_onu.py); aqui o agente faz o
login como na leitura (unm_telnet.abrir_sessao, que ja deixa a CLI no diretorio `onu` da familia classica ou no modo
`config` da AN6000), escolhe a lista da familia detectada e roda um comando por vez, parando no primeiro que a OLT
recusar ou nao responder. A senha PPPoE (lista `mascarar`) nunca vai ao log nem volta ao servidor.

Nome da ONU (agente >= 1.2.4, recurso "renomear_onu"): a tarefa com `nome` grava, depois dos comandos, o nome na
UNM2000 (banco MySQL local, unm_nomes.gravar_nome); a tarefa com `acao` = "RENOMEAR" so grava o nome, sem Telnet.
Com `reiniciar_unm2000` (>= 1.2.5), depois do nome gravado reinicia os servicos da UNM2000 (unm_servico), que so
mostra o nome novo na tela depois de recarregar.

Reinicio avulso (agente >= 1.2.9, recurso "reiniciar_unm2000"): a tarefa com `acao` = "REINICIAR_UNM2000" (botao do
super admin no painel) so reinicia os servicos da UNM2000, sem Telnet nem nome: usada quando a UNM2000 para de exportar
o backup automatico."""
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


def _gravar_nome(task: dict, gravar=None):
    from src.olt.unm_nomes import gravar_nome
    try:
        return (gravar or gravar_nome)(task.get("serial") or "", task.get("nome") or "", task.get("banco_nomes") or None)
    except Exception as e:  # gravar_nome nao levanta; isto protege uma injecao de teste
        return False, str(e)


def _reiniciar_unm(task: dict, reiniciar=None) -> str:
    """Com `reiniciar_unm2000` na tarefa (>= 1.2.5), reinicia a UNM2000 para a tela dela mostrar o nome novo."""
    if not task.get("reiniciar_unm2000"):
        return ""
    from src.olt.unm_servico import reiniciar_unm2000
    try:
        nomes = task.get("servicos_unm2000") if isinstance(task.get("servicos_unm2000"), list) else None
        ok, msg = reiniciar() if reiniciar else reiniciar_unm2000(nomes=nomes)
    except Exception as e:
        ok, msg = False, str(e)
    return f" UNM2000: {msg}." if ok else f" UNM2000 NAO reiniciada: {msg}."


def executar_renomeacao(task: dict, gravar=None, reiniciar=None) -> dict:
    """So o nome da ONU na UNM2000 (`acao` = RENOMEAR). Nunca levanta erro."""
    ok, msg = _gravar_nome(task, gravar)
    extra = _reiniciar_unm(task, reiniciar) if ok else ""
    return {"sucesso": ok, "familia": None, "saida": [], "nome_aplicado": ok,
            "mensagem": (f"ONU {task.get('indice')}: {msg}.{extra}" if ok else f"Nome nao gravado: {msg}.")[:500]}


def executar_reinicio(task: dict, reiniciar=None) -> dict:
    """So o reinicio dos servicos da UNM2000 (`acao` = REINICIAR_UNM2000). O reinicio roda em segundo plano: o
    resultado diz se foi disparado e quais servicos; o andamento vai ao log. Nunca levanta erro."""
    from src.olt.unm_servico import reiniciar_unm2000
    try:
        nomes = task.get("servicos_unm2000") if isinstance(task.get("servicos_unm2000"), list) else None
        ok, msg = reiniciar() if reiniciar else reiniciar_unm2000(nomes=nomes)
    except Exception as e:
        ok, msg = False, str(e)
    logging.info(f"[UNM2000] Reinicio pedido pelo painel: {msg}")
    return {"sucesso": ok, "familia": None, "saida": [], "nome_aplicado": None,
            "mensagem": (f"UNM2000: {msg}." if ok else f"UNM2000 NAO reiniciada: {msg}.")[:500]}


def executar_provisionamento(task: dict, abrir=abrir_sessao, gravar=None, reiniciar=None) -> dict:
    """{'sucesso', 'mensagem', 'familia', 'saida': [{'comando', 'resposta', 'ok'}], 'nome_aplicado'}. Nunca levanta
    erro. Com `nome` na tarefa, grava o nome na UNM2000 depois que a OLT aceitou todos os comandos."""
    if task.get("acao") == "REINICIAR_UNM2000":
        return executar_reinicio(task, reiniciar)
    if task.get("acao") == "RENOMEAR":
        return executar_renomeacao(task, gravar, reiniciar)
    resultado = _executar_comandos(task, abrir)
    if resultado.get("sucesso") and task.get("nome"):
        ok, msg = _gravar_nome(task, gravar)
        resultado["nome_aplicado"] = ok
        resultado["mensagem"] = (f"{resultado['mensagem']} Nome: {msg}.{_reiniciar_unm(task, reiniciar)}" if ok else
                                 f"{resultado['mensagem']} O nome NAO foi gravado: {msg}.")[:500]
    return resultado


def _executar_comandos(task: dict, abrir) -> dict:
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
                antes = (" Os comandos anteriores ja foram aplicados." if len(saida) > 1 else
                         " Nada foi aplicado.")
                return {"sucesso": False, "familia": familia, "saida": saida,
                        "mensagem": mascarar(f"Parou no comando '{cmd}': {motivo}.{antes}", segredos)[:500]}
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
