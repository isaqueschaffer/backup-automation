"""Status das câmeras NA HORA para as consultas das IAs (MCP): antes de responder, pede a cada agente o online/offline
das câmeras (pedido "só status", sem verificar gravação, entregue no ping) e espera até ESPERA_MAXIMA_S. O agente
grava o resultado no equipamento e a consulta normal (services/consultas.py) lê em seguida. O que não puder ser lido
(máquina offline, agente antigo, tipo sem leitura) sai com o motivo e a lista guardada.
"""
import time
from typing import Any, Callable, Dict, List, Optional
from uuid import UUID

from sqlalchemy.orm import Session

from auth import Contexto
from routers.machines import check_machine_online
from services import leitura_cameras
from services.consultas import TIPOS_COM_CAMERAS, _maquinas, cameras_do_equipamento, resolver_cliente
from services.contas import maquina_bloqueada
from services.escopo import obter_maquina

ESPERA_MAXIMA_S = 45  # 03/12/2026: era 90 s; o cliente MCP desistia antes
INTERVALO_CONSULTA_S = 1.0


def _motivo_para_nao_pedir(ctx: Contexto, m, tipo: str) -> Optional[str]:
    if tipo not in leitura_cameras.TIPOS_COM_LEITURA:
        return f"o tipo {tipo} não tem leitura na hora (só no backup)"
    if not ctx.pode_testar:
        return "o seu perfil não pode pedir leituras ao agente"
    if not m.active:
        return "a máquina está desativada no painel"
    if maquina_bloqueada(m):
        return "conta bloqueada: leituras suspensas até a renovação"
    if not check_machine_online(m):
        return "a máquina está offline"
    return None


def atualizar(db: Session, ctx: Contexto, cliente: Optional[str] = None, machine_id: Optional[UUID] = None,
              equipamento_id: Optional[UUID] = None, espera_s: float = ESPERA_MAXIMA_S,
              montar_tarefa: Optional[Callable] = None, dormir: Callable = time.sleep) -> List[Dict[str, Any]]:
    """Pede e espera a leitura de todos os equipamentos de câmera do escopo. Devolve uma linha por equipamento:
    {maquina, equipamento, equipamento_id, lido_agora, detalhe}."""
    customer_id = resolver_cliente(db, ctx, cliente).id if cliente else None
    if machine_id is not None:
        obter_maquina(db, ctx, machine_id)
    if montar_tarefa is None:
        from routers.agent import equipamento_para_agente
        montar_tarefa = lambda m, e: equipamento_para_agente(m, e).model_dump()  # noqa: E731

    linhas: List[Dict[str, Any]] = []
    for m in _maquinas(db, ctx, customer_id, machine_id):
        for e in m.equipamentos:
            tipo = (e.tipo or "NVR").upper()
            if not e.active or tipo not in TIPOS_COM_CAMERAS:
                continue
            if equipamento_id is not None and e.id != equipamento_id:
                continue
            if tipo not in leitura_cameras.TIPOS_COM_LEITURA and not cameras_do_equipamento(e):
                continue
            linha = {"maquina": m.name, "equipamento": e.name, "equipamento_id": str(e.id), "lido_agora": False}
            motivo = _motivo_para_nao_pedir(ctx, m, tipo)
            if motivo:
                linha["detalhe"] = motivo
            else:
                pedido, _ = leitura_cameras.criar(str(m.id), str(e.id), montar_tarefa(m, e), somente_status=True)
                linha["task_id"] = pedido["task_id"]
            linhas.append(linha)

    if any("task_id" in linha for linha in linhas):
        db.rollback()  # devolve a conexão ao pool durante a espera (os pings dos agentes precisam dela)
        _esperar(linhas, espera_s, dormir)
        db.expire_all()  # o agente gravou o status novo em outra requisição: reler do banco
    return linhas


def _esperar(linhas: List[Dict[str, Any]], espera_s: float, dormir: Callable) -> None:
    limite = time.monotonic() + espera_s
    pendentes = [linha for linha in linhas if "task_id" in linha]
    while pendentes:
        for linha in list(pendentes):
            estado = leitura_cameras.estado_tarefa(linha["task_id"])
            if estado is None or estado["concluido"]:
                linha["lido_agora"] = bool(estado and estado["ok"])
                linha["detalhe"] = (estado or {}).get("mensagem") or "o pedido de leitura expirou"
                pendentes.remove(linha)
        if not pendentes:
            break
        if time.monotonic() >= limite:
            for linha in pendentes:
                linha["detalhe"] = f"o agente não respondeu em {int(espera_s)} s"
            break
        dormir(INTERVALO_CONSULTA_S)
    for linha in linhas:
        linha.pop("task_id", None)


def anexar(resultado: Dict[str, Any], leituras: Optional[List[Dict[str, Any]]]) -> Dict[str, Any]:
    """Marca no resultado de consultar_cameras/visao_geral_cliente o que foi lido agora e o que é dado guardado."""
    if leituras is None:
        return resultado
    lidos = {linha["equipamento_id"] for linha in leituras if linha["lido_agora"]}
    for m in resultado.get("por_maquina") or resultado.get("maquinas") or []:
        for e in m.get("equipamentos") or []:
            if "total" in e or e.get("cameras") is not None:
                e["lido_agora"] = e["equipamento_id"] in lidos
    cameras = resultado.get("cameras")
    if isinstance(cameras, list):
        for cam in cameras:
            cam["lido_agora"] = cam["equipamento_id"] in lidos
    sem = [{k: linha[k] for k in ("maquina", "equipamento", "equipamento_id", "detalhe")}
           for linha in leituras if not linha["lido_agora"]]
    resultado["leitura_na_hora"] = {
        "equipamentos_lidos_agora": len(lidos),
        "lidos": [f"{linha['maquina']} > {linha['equipamento']}: {linha['detalhe']}"
                  for linha in leituras if linha["lido_agora"]],
        "sem_leitura": sem,
        "aviso": ("Só o online/offline é lido na hora; a gravação é a da última verificação. Os equipamentos em "
                  "'sem_leitura' mostram a lista guardada: diga isso ao usuário." if sem else
                  "Online/offline lido agora em todos os equipamentos de câmera do escopo; a gravação é a da última "
                  "verificação."),
    }
    return resultado
