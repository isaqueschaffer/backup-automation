"""Consulta das ONUs para as IAs (MCP): pede ao agente a leitura da OLT NA HORA (o mesmo pedido do "Testar conexão",
entregue no ping) e espera até ESPERA_MAXIMA_S. Se não vier a tempo (máquina offline, agente antigo, OLT sem
resposta), devolve a última lista guardada, com a hora dela e o motivo. Sem isso a IA respondia com a lista que o
agente manda sozinho (a cada 5 min até o agente 1.1.81; a partir do 1.1.82, de 30 s em 30 s ou mais em OLT lenta).

Lista recebida há menos de LEITURA_RECENTE_S, sem erro, já vale como leitura de agora: responde na hora, sem pedir
outra leitura à OLT."""
import time
import unicodedata
from datetime import datetime, timedelta
from typing import Any, Callable, Dict, List, Optional
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy.orm import Session

from auth import Contexto
from models import NVR
from routers.machines import check_machine_online
from services import teste_conexao
from services.consultas import _maquinas, resolver_cliente

ESPERA_MAXIMA_S = 45  # 03/12/2026: era 90 s; o cliente MCP desistia antes
LEITURA_RECENTE_S = 45
INTERVALO_CONSULTA_S = 1.0
LIMITE_PADRAO_ONUS = 500
SITUACOES = ("TODAS", "PROBLEMAS", "ONLINE", "OFFLINE", "SEM_ENERGIA", "FALHA", "SINAL_RUIM")
ESTADOS_FORA = ("OFFLINE", "SEM_ENERGIA", "FALHA")


def _normalizar(texto: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", texto) if unicodedata.category(c) != "Mn").lower()


def casa_busca(termo: Optional[str], campos: List[Any]) -> bool:
    """Cada palavra precisa aparecer em algum campo (sem acento/maiúscula; MAC/serial também sem separadores)."""
    palavras = _normalizar(termo or "").split()
    if not palavras:
        return True
    alvo = _normalizar(" | ".join(str(c) for c in campos if c not in (None, "", False)))
    compacto = alvo.replace(":", "").replace(".", "").replace("-", "").replace(" ", "")
    return all(p in alvo or p.replace(":", "").replace(".", "").replace("-", "") in compacto for p in palavras)


def _casa_situacao(onu: dict, situacao: str) -> bool:
    estado, qualidade = onu.get("estado"), onu.get("qualidade")
    if situacao == "TODAS":
        return True
    if situacao == "PROBLEMAS":
        return estado in ESTADOS_FORA or qualidade == "RUIM"
    if situacao == "SINAL_RUIM":
        return qualidade == "RUIM"
    return estado == situacao


def _onu_publica(onu: dict) -> Dict[str, Any]:
    campos = ("indice", "nome", "serial", "mac", "tipo", "estado", "qualidade", "sinal_olt_dbm", "sinal_onu_dbm",
              "temperatura_onu", "medido_em")
    return {k: onu[k] for k in campos if onu.get(k) not in (None, "")}


def _olts_do_escopo(db: Session, ctx: Contexto, cliente: Optional[str], machine_id: Optional[UUID],
                    equipamento_id: Optional[UUID]) -> List[tuple]:
    customer_id = resolver_cliente(db, ctx, cliente).id if cliente else None
    pares = []
    for m in _maquinas(db, ctx, customer_id, machine_id):
        for e in m.equipamentos:
            if (e.tipo or "").upper() != "OLT" or not e.active:
                continue
            if equipamento_id is not None and e.id != equipamento_id:
                continue
            pares.append((m, e))
    if equipamento_id is not None and not pares:
        raise HTTPException(status_code=404, detail="OLT não encontrada nesta conta.")
    return pares


def idade_da_lista(status: Optional[dict], agora: Optional[datetime] = None) -> Optional[float]:
    """Segundos desde a última lista recebida da OLT, ou None se não houver lista completa (sem erro)."""
    status = status or {}
    olts = [o for o in status.get("olts") or [] if isinstance(o, dict)]
    if not olts or any(o.get("erro") for o in olts):
        return None
    try:
        recebida = datetime.strptime(str(status.get("atualizado_em"))[:19], "%Y-%m-%dT%H:%M:%S")
    except ValueError:
        return None
    return max(0.0, ((agora or datetime.utcnow()) - recebida) / timedelta(seconds=1))


def _pedir_leituras(pares: List[tuple], pode_testar: bool, montar_tarefa: Callable, idade: Optional[Callable] = None,
                    recente_s: float = LEITURA_RECENTE_S, guardada: str = "lista guardada") -> Dict[str, Dict[str, Any]]:
    """Cria um pedido de leitura por equipamento cuja máquina está online (OLT por padrão; o PABX passa a própria
    `idade`). {equipamento_id: {"task_id"|"motivo"|"ok"}}."""
    idade = idade or (lambda e: idade_da_lista(e.olt_status))
    pedidos: Dict[str, Dict[str, Any]] = {}
    for m, e in pares:
        lida_ha = idade(e)
        if lida_ha is not None and lida_ha <= recente_s:
            pedidos[str(e.id)] = {"ok": True, "lido_ha_s": int(lida_ha)}
        elif not pode_testar:
            pedidos[str(e.id)] = {"motivo": f"o seu perfil não pode pedir leituras ao agente; {guardada}"}
        elif not check_machine_online(m):
            pedidos[str(e.id)] = {"motivo": f"a máquina está offline; {guardada} da última leitura"}
        else:
            resposta = teste_conexao.criar(str(m.id), str(e.id), montar_tarefa(m, e))
            pedidos[str(e.id)] = {"task_id": resposta["task_id"], "machine_id": str(m.id)}
    return pedidos


def _esperar(pedidos: Dict[str, Dict[str, Any]], espera_s: float, dormir: Callable = time.sleep,
             equipamento: str = "a OLT", guardada: str = "lista guardada") -> None:
    """Espera os pedidos terminarem (ou o prazo). Preenche "ok"/"motivo" em cada pedido."""
    limite = time.monotonic() + espera_s
    pendentes = {k for k, p in pedidos.items() if p.get("task_id")}
    while pendentes:
        for eq_id in list(pendentes):
            p = pedidos[eq_id]
            estado = teste_conexao.estado(p["machine_id"], p["task_id"])
            if estado is None:
                p["motivo"] = f"o pedido de leitura expirou; {guardada}"
                pendentes.discard(eq_id)
            elif estado["concluido"]:
                p["ok"] = bool(estado["ok"])
                if not estado["ok"]:
                    p["motivo"] = f"a leitura na hora falhou ({estado.get('mensagem') or 'sem detalhe'}); {guardada}"
                pendentes.discard(eq_id)
        if not pendentes:
            break
        if time.monotonic() >= limite:
            for eq_id in pendentes:
                pedidos[eq_id]["motivo"] = (f"{equipamento} não respondeu em {int(espera_s)} s; {guardada} da última "
                                            "leitura (a leitura continua e atualiza o painel quando terminar)")
            break
        dormir(INTERVALO_CONSULTA_S)


def consultar_onus(db: Session, ctx: Contexto, cliente: Optional[str] = None, machine_id: Optional[UUID] = None,
                   equipamento_id: Optional[UUID] = None, situacao: str = "TODAS", busca: Optional[str] = None,
                   atualizar: bool = True, limite: int = LIMITE_PADRAO_ONUS, espera_s: float = ESPERA_MAXIMA_S,
                   montar_tarefa: Optional[Callable] = None, dormir: Callable = time.sleep) -> Dict[str, Any]:
    situacao = (situacao or "TODAS").upper()
    if situacao not in SITUACOES:
        raise HTTPException(status_code=400, detail=f"situacao inválida; use {', '.join(SITUACOES)}")
    pares = _olts_do_escopo(db, ctx, cliente, machine_id, equipamento_id)

    pedidos: Dict[str, Dict[str, Any]] = {}
    if atualizar and pares:
        if montar_tarefa is None:
            from routers.agent import equipamento_para_agente
            montar_tarefa = lambda m, e: equipamento_para_agente(m, e).model_dump()  # noqa: E731
        pedidos = _pedir_leituras(pares, ctx.pode_testar, montar_tarefa)
        _esperar(pedidos, espera_s, dormir)
        db.expire_all()  # o agente gravou o status novo em outra requisição: reler do banco

    saida, restantes = [], limite
    totais_gerais = {"onus": 0, "online": 0, "fora": 0, "sinal_ruim": 0, "na_lista": 0, "nao_autorizadas": 0}
    for m, e in pares:
        e = db.get(NVR, e.id) or e
        status = e.olt_status or {}
        pedido = pedidos.get(str(e.id), {})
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
            item["aviso"] = pedido.get("motivo") or "lista guardada da última leitura"
        olts = []
        for olt in status.get("olts") or []:
            onus = olt.get("onus") or []
            fora = sum(1 for o in onus if o.get("estado") in ESTADOS_FORA)
            ruins = sum(1 for o in onus if o.get("qualidade") == "RUIM")
            online = sum(1 for o in onus if o.get("estado") == "ONLINE")
            achadas = [o for o in onus if _casa_situacao(o, situacao) and casa_busca(busca, [
                o.get("nome"), o.get("serial"), o.get("mac"), o.get("indice"), o.get("tipo"), o.get("estado"),
                o.get("qualidade"), f"{o.get('slot')}/{o.get('pon')}",
            ])]
            lista = achadas[:max(restantes, 0)]
            restantes -= len(lista)
            totais_gerais["onus"] += len(onus)
            totais_gerais["online"] += online
            totais_gerais["fora"] += fora
            totais_gerais["sinal_ruim"] += ruins
            totais_gerais["na_lista"] += len(achadas)
            pendentes = olt.get("nao_autorizadas")
            if isinstance(pendentes, list):
                pendentes = [{k: n.get(k) for k in ("slot", "pon", "tipo", "serial")} for n in pendentes
                             if isinstance(n, dict)]
                totais_gerais["nao_autorizadas"] += len(pendentes)
            olts.append({
                "olt": olt.get("nome") or olt.get("ip"),
                "ip": olt.get("ip"),
                "modelo": olt.get("modelo"),
                "erro": olt.get("erro"),
                "coletado_em": olt.get("coletado_em"),
                "totais": {"total": len(onus), "online": online, "fora_do_ar": fora, "sinal_ruim": ruins,
                           "encontradas_no_filtro": len(achadas)},
                "onus": [_onu_publica(o) for o in lista],
                # ONUs na PON esperando autorização (agente >= 1.2.8, OLT FiberHome AN5516/AN5116); None = não lido
                "nao_autorizadas": pendentes if isinstance(pendentes, list) else None,
                **({"lista_cortada": f"mostrando {len(lista)} de {len(achadas)}; use 'busca' ou 'situacao'"}
                   if len(lista) < len(achadas) else {}),
            })
        item["olts"] = olts
        if not olts:
            item["aviso"] = item.get("aviso") or "esta OLT ainda não tem leitura de ONUs"
        saida.append(item)

    return {
        "escopo": {"cliente": cliente, "machine_id": str(machine_id) if machine_id else None,
                   "equipamento_id": str(equipamento_id) if equipamento_id else None, "situacao": situacao,
                   "busca": busca, "olts": len(pares)},
        "totais": totais_gerais,
        "equipamentos": saida,
        "observacao": ("'lido_agora'=true: lista lida da OLT nesta consulta (ou há menos de "
                       f"{LEITURA_RECENTE_S} s, indicado em 'lido_ha_s'). false: veja 'aviso' e 'dados_de' (hora da "
                       "lista guardada). Diga ao usuário de quando são os dados. 'fora_do_ar' = offline + sem energia + "
                       "fibra desconectada (FALHA). 'nao_autorizadas' = ONUs ligadas na PON esperando autorização (slot, pon, "
                       "tipo e serial, prontos para provisionar_onu); null = esta OLT/agente não lê essa lista."),
        "consultado_em": datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
