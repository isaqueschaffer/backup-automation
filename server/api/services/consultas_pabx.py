"""Consulta dos PABX para as IAs (MCP): pede ao agente a leitura do PABX NA HORA (o mesmo pedido do "Testar conexão",
com `leitura_status`, que reaproveita a sessão web do agente sem novo login) e espera até ESPERA_MAXIMA_S. Se não
vier a tempo (máquina offline, agente antigo, PABX sem resposta), devolve a última leitura guardada, com a hora dela e
o motivo.

Leitura recebida há menos de LEITURA_RECENTE_S, sem erro, já vale como de agora (o agente lê sozinho de 30 em 30 s
desde a 1.1.86). Datas em UTC naive (REGRA-001)."""
import time
from datetime import datetime, timedelta
from typing import Any, Callable, Dict, List, Optional
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy.orm import Session

from auth import Contexto
from models import NVR
from routers.machines import check_machine_online
from services import pabx as servico_pabx
from services.consultas import _maquinas, resolver_cliente
from services.consultas_onus import _esperar, _pedir_leituras, casa_busca
from services.datas import ler_data_status

ESPERA_MAXIMA_S = 45
LEITURA_RECENTE_S = 20
LIMITE_PADRAO_RAMAIS = 300
SITUACOES = ("PROBLEMAS", "TODOS", "OFFLINE", "ONLINE")


def idade_do_status(status: Optional[dict], agora: Optional[datetime] = None) -> Optional[float]:
    """Segundos desde a última leitura boa do PABX; None se não houver ou se a última falhou."""
    status = status if isinstance(status, dict) else {}
    recebida = ler_data_status(status.get("atualizado_em"))
    if recebida is None or status.get("erro"):
        return None
    return max(0.0, ((agora or datetime.utcnow()) - recebida) / timedelta(seconds=1))


def _pabx_do_escopo(db: Session, ctx: Contexto, cliente: Optional[str], machine_id: Optional[UUID],
                    equipamento_id: Optional[UUID]) -> List[tuple]:
    customer_id = resolver_cliente(db, ctx, cliente).id if cliente else None
    maquinas = _maquinas(db, ctx, customer_id, machine_id)
    if machine_id is not None and not maquinas:
        raise HTTPException(status_code=404, detail="Máquina não encontrada nesta conta.")
    pares = []
    for m in maquinas:
        for e in m.equipamentos:
            if (e.tipo or "").upper() != "PABX" or not e.active or not servico_pabx.monitorado(e.config_extra):
                continue
            if equipamento_id is not None and e.id != equipamento_id:
                continue
            pares.append((m, e))
    if equipamento_id is not None and not pares:
        raise HTTPException(status_code=404, detail="PABX monitorado não encontrado nesta conta.")
    return pares


def _minutos(desde: Any, agora: datetime) -> Optional[int]:
    data = ler_data_status(desde)
    return int((agora - data).total_seconds() // 60) if data else None


def _casa(item: dict, situacao: str) -> bool:
    fora = item.get("status") == "OFFLINE"
    return (situacao == "TODOS" or (situacao in ("PROBLEMAS", "OFFLINE") and fora)
            or (situacao == "ONLINE" and not fora))


def _ramal(r: dict, ignorados: set, como_tronco: set, agora: datetime) -> Dict[str, Any]:
    numero = str(r.get("numero"))
    if numero in como_tronco:
        avisa = "conta como tronco"
    elif f"ramal:{numero}" in ignorados:
        avisa = "aviso desligado"
    elif r.get("status") == "OFFLINE" and not r.get("ultimo_online"):
        avisa = "nunca visto online desde o início do monitoramento: não avisa"
    else:
        avisa = "sim"
    saida = {k: r.get(k) for k in ("numero", "nome", "status", "ip", "aparelho", "latencia_ms", "lento",
                                   "offline_desde", "ultimo_online") if r.get(k) not in (None, "", False)}
    if r.get("status") == "OFFLINE":
        saida["offline_ha_min"] = _minutos(r.get("offline_desde"), agora)
    saida["avisa"] = avisa
    return saida


def _tronco(t: dict, ignorados: set, agora: datetime) -> Dict[str, Any]:
    saida = {k: t.get(k) for k in ("nome", "peer", "status", "ip", "latencia_ms", "offline_desde", "desativado")
             if t.get(k) not in (None, "", False)}
    if t.get("status") == "OFFLINE":
        saida["offline_ha_min"] = _minutos(t.get("offline_desde"), agora)
    saida["avisa"] = "aviso desligado" if f"tronco:{t.get('peer')}" in ignorados else "sim"
    return saida


def consultar_pabx(db: Session, ctx: Contexto, cliente: Optional[str] = None, machine_id: Optional[UUID] = None,
                   equipamento_id: Optional[UUID] = None, situacao: str = "PROBLEMAS", busca: Optional[str] = None,
                   atualizar: bool = True, limite: int = LIMITE_PADRAO_RAMAIS, espera_s: float = ESPERA_MAXIMA_S,
                   montar_tarefa: Optional[Callable] = None, dormir: Callable = time.sleep) -> Dict[str, Any]:
    situacao = (situacao or "PROBLEMAS").upper()
    if situacao not in SITUACOES:
        raise HTTPException(status_code=400, detail=f"situacao inválida; use {', '.join(SITUACOES)}")
    pares = _pabx_do_escopo(db, ctx, cliente, machine_id, equipamento_id)

    pedidos: Dict[str, Dict[str, Any]] = {}
    pedido_em = datetime.utcnow()
    if atualizar and pares:
        if montar_tarefa is None:
            from routers.agent import equipamento_para_agente
            montar_tarefa = lambda m, e: {**equipamento_para_agente(m, e).model_dump(), "leitura_status": True}  # noqa: E731
        pedidos = _pedir_leituras(pares, ctx.pode_testar, montar_tarefa,
                                  idade=lambda e: idade_do_status(e.pabx_status), recente_s=LEITURA_RECENTE_S,
                                  guardada="leitura guardada")
        _esperar(pedidos, espera_s, dormir, equipamento="o PABX", guardada="leitura guardada")
        db.expire_all()  # o agente gravou o status novo em outra requisição: reler do banco

    agora = datetime.utcnow()
    saida, restantes = [], limite
    totais = {"pabx": len(pares), "ramais": 0, "ramais_offline": 0, "troncos": 0, "troncos_fora": 0}
    for m, e in pares:
        e = db.get(NVR, e.id) or e
        status = e.pabx_status if isinstance(e.pabx_status, dict) else {}
        pedido = pedidos.get(str(e.id), {})
        if pedido.get("task_id") and pedido.get("ok"):
            # Agente anterior à 1.1.85 responde ao teste sem ler o PABX: só vale se o status chegou depois do pedido
            recebida = ler_data_status(status.get("atualizado_em"))
            if recebida is None or recebida < pedido_em - timedelta(seconds=1) or status.get("erro"):
                pedido["ok"] = False
                pedido["motivo"] = ("o agente respondeu, mas não mandou uma leitura nova do PABX (agente anterior à "
                                    "1.1.85 ou falha na leitura); leitura guardada")
        ignorados = servico_pabx.sem_aviso(e.config_extra)
        como_tronco = servico_pabx.ramais_que_sao_tronco(status)
        item: Dict[str, Any] = {
            "cliente": m.customer.name if m.customer else None,
            "maquina": m.name,
            "machine_id": str(m.id),
            "equipamento": e.name,
            "equipamento_id": str(e.id),
            "maquina_online": check_machine_online(m),
            "dados_de": status.get("atualizado_em"),
            "lido_agora": bool(pedido.get("ok")),
        }
        if "lido_ha_s" in pedido:
            item["lido_ha_s"] = pedido["lido_ha_s"]
        if atualizar and not pedido.get("ok"):
            item["aviso"] = pedido.get("motivo") or "leitura guardada da última coleta"
        if not status:
            item["aviso"] = item.get("aviso") or "este PABX ainda não tem leitura"
            saida.append(item)
            continue
        if status.get("erro"):
            item["erro_leitura"] = status["erro"]
            item["erro_desde"] = status.get("erro_desde")
        resumo = servico_pabx.resumo(status) or {}
        totais["ramais"] += resumo.get("ramais", 0)
        totais["ramais_offline"] += resumo.get("ramais_offline", 0)
        totais["troncos"] += resumo.get("troncos", 0)
        totais["troncos_fora"] += resumo.get("troncos_fora", 0)

        ramais = sorted(servico_pabx.dicionarios(status.get("ramais"), servico_pabx.MAX_RAMAIS),
                        key=lambda r: (r.get("status") != "OFFLINE", str(r.get("numero"))))
        achados = [r for r in ramais if _casa(r, situacao) and casa_busca(busca, [
            r.get("numero"), r.get("nome"), r.get("ip"), r.get("aparelho"), r.get("status")])]
        lista = achados[:max(restantes, 0)]
        restantes -= len(lista)
        troncos = [t for t in servico_pabx.dicionarios(status.get("troncos"), servico_pabx.MAX_TRONCOS)
                   if _casa(t, situacao) and casa_busca(busca, [t.get("nome"), t.get("peer"), t.get("ip"),
                                                                t.get("status")])]
        item.update({
            "asterisk": status.get("asterisk"),
            "resumo": resumo,
            "problemas": servico_pabx.problemas(status, e.config_extra),
            "ramais": [_ramal(r, ignorados, como_tronco, agora) for r in lista],
            "ramais_no_filtro": len(achados),
            "troncos": [_tronco(t, ignorados, agora) for t in troncos],
            "registros": servico_pabx.dicionarios(status.get("registros"), servico_pabx.MAX_REGISTROS),
            "filas": servico_pabx.dicionarios(status.get("filas"), servico_pabx.MAX_FILAS),
            "saude": status.get("saude"),
        })
        if status.get("avisos"):
            item["partes_nao_lidas"] = status["avisos"]
        if len(lista) < len(achados):
            item["lista_cortada"] = f"mostrando {len(lista)} de {len(achados)} ramais; use 'busca' ou 'situacao'"
        saida.append(item)

    return {
        "escopo": {"cliente": cliente, "machine_id": str(machine_id) if machine_id else None,
                   "equipamento_id": str(equipamento_id) if equipamento_id else None, "situacao": situacao,
                   "busca": busca, "pabx": len(pares)},
        "totais": totais,
        "equipamentos": saida,
        "observacao": ("'lido_agora'=true: PABX lido nesta consulta (ou há menos de "
                       f"{LEITURA_RECENTE_S} s, indicado em 'lido_ha_s'). false: veja 'aviso' e 'dados_de' (hora da "
                       "leitura guardada). Diga ao usuário de quando são os dados. Horários em UTC, exceto "
                       "saude.relogio_hora e saude.ultimo_backup_no_pabx (horário local do PABX). "
                       "'offline_ha_min' = há quantos minutos o item está fora; 'avisa' = se gera notificação. "
                       "Ramais e troncos com 'situacao'=PROBLEMAS (padrão) trazem só os offline; use TODOS para a lista "
                       "inteira."),
        "consultado_em": datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
