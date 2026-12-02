import logging
from dataclasses import replace
from typing import Any, Dict, List

from sqlalchemy.orm import Session

from auth import Contexto
from models import Customer
from .layout import DashboardLayout
from .registro import REGISTRO
from .widgets import (
    ContextoDados,
    carregar_contexto,
    carregar_contexto_visao_geral,
    equipamentos_ativos,
    iso,
    telemetria_equipamento_publica,
)

logger = logging.getLogger(__name__)


def montar_dados(db: Session, customer: Customer, layout: DashboardLayout, publico: bool = False) -> Dict[str, Any]:
    ctx = carregar_contexto(db, customer, layout.filtros.periodo, publico=publico)
    return _montar(ctx, layout, f"cliente {customer.id}")


def montar_dados_visao_geral(db: Session, ctx: Contexto, layout: DashboardLayout) -> Dict[str, Any]:
    dados = carregar_contexto_visao_geral(db, ctx, layout.filtros.periodo)

    def recorte(w):
        if not w.clientes:
            return dados
        ids = set(w.clientes)
        return replace(dados, maquinas=[m for m in dados.maquinas if m.customer_id in ids])

    return _montar(dados, layout, f"visão geral da conta {ctx.conta_id}", recorte)


def _montar(ctx: ContextoDados, layout: DashboardLayout, de_quem: str, recorte=None) -> Dict[str, Any]:
    resultado: Dict[str, Any] = {}

    for w in layout.widgets:
        tipo = REGISTRO.get(w.tipo)
        if tipo is None:
            resultado[w.id] = {"ok": False, "erro": "Não foi possível carregar este widget."}
            continue
        try:
            config = tipo.config_model.model_validate(w.config)
            resultado[w.id] = {"ok": True, "dados": tipo.construir(recorte(w) if recorte else ctx, config)}
        except Exception:
            logger.exception("Falha ao montar widget %s (tipo %s) de %s", w.id, w.tipo, de_quem)
            resultado[w.id] = {"ok": False, "erro": "Não foi possível carregar este widget."}

    return {
        "gerado_em": iso(ctx.agora),
        "widgets": resultado,
    }


def listar_opcoes(db: Session, customer: Customer) -> Dict[str, Any]:
    return _opcoes(carregar_contexto(db, customer, "7d"))


def listar_opcoes_visao_geral(db: Session, ctx: Contexto) -> Dict[str, Any]:
    dados = carregar_contexto_visao_geral(db, ctx, "7d")
    clientes = {m.customer.id: m.customer.name for m in dados.maquinas if m.customer is not None}
    opcoes = _opcoes(dados)
    opcoes["clientes"] = [{"id": i, "nome": n} for i, n in sorted(clientes.items(), key=lambda c: c[1].lower())]
    return opcoes


def _opcoes(ctx: ContextoDados) -> Dict[str, Any]:
    maquinas = [{"id": m.id, "nome": m.name} for m in ctx.maquinas]
    equipamentos = []
    for m in ctx.maquinas:
        for e in equipamentos_ativos(m):
            t = telemetria_equipamento_publica(e.last_telemetry_status)
            discos: List[str] = []
            if t and isinstance(t.get("disks"), list):
                vistos = set()
                for d in t["disks"]:
                    if isinstance(d, dict):
                        dev = d.get("device")
                        if dev and dev not in vistos:
                            vistos.add(dev)
                            discos.append(dev)
            equipamentos.append({
                "id": e.id,
                "nome": e.name,
                "tipo": e.tipo or "NVR",
                "maquina_id": m.id,
                "maquina": m.name,
                "discos": discos,
            })
    return {
        "maquinas": maquinas,
        "equipamentos": equipamentos,
    }
