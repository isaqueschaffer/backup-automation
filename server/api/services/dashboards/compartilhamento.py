"""Link público do dashboard (token `dsh_`), limitador de requisições por IP e o IP de origem do pedido."""
import hashlib
import ipaddress
import logging
import secrets
import threading
import time
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Deque, Dict, Optional

from fastapi import Depends, Header, HTTPException, Request
from sqlalchemy.orm import Session

from database import get_db
from models import CustomerDashboard
from services.contas import conta_bloqueada

logger = logging.getLogger(__name__)

PREFIXO_TOKEN = "dsh_"


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def gerar_token() -> tuple:
    """Retorna (token em texto puro, hash para gravar). 256 bits aleatórios, imprevisível."""
    bruto = PREFIXO_TOKEN + secrets.token_urlsafe(32)
    return bruto, hash_token(bruto)


class LimitadorJanela:
    """Limite de eventos por chave numa janela deslizante (em memória: vale para 1 worker uvicorn).

    Chaves sem evento dentro da janela são apagadas: ao podar uma fila que esvazia e, a cada `varredura_s` segundos,
    numa varredura de todas as chaves ociosas (não depende de a memória crescer até um limite)."""

    def __init__(self, maximo: int, janela_s: int, varredura_s: float = 60.0):
        self.maximo = maximo
        self.janela_s = janela_s
        self.varredura_s = varredura_s
        self._eventos: Dict[str, Deque[float]] = {}
        self._trava = threading.Lock()
        self._ultima_varredura = time.monotonic()

    def _podar(self, fila: Deque[float], agora: float) -> None:
        while fila and agora - fila[0] > self.janela_s:
            fila.popleft()

    def _varrer_se_preciso(self, agora: float) -> None:
        """Chamar com a trava tomada. Apaga as chaves cujo último evento já saiu da janela."""
        if agora - self._ultima_varredura < self.varredura_s:
            return
        self._ultima_varredura = agora
        for k in [k for k, f in self._eventos.items() if not f or agora - f[-1] > self.janela_s]:
            del self._eventos[k]

    def disponivel(self, chave: str) -> bool:
        """True se a chave ainda não atingiu o máximo (não registra evento nem cria entrada)."""
        agora = time.monotonic()
        with self._trava:
            self._varrer_se_preciso(agora)
            fila = self._eventos.get(chave)
            if fila is None:
                return self.maximo > 0
            self._podar(fila, agora)
            if not fila:
                del self._eventos[chave]
                return self.maximo > 0
            return len(fila) < self.maximo

    def registrar(self, chave: str) -> None:
        agora = time.monotonic()
        with self._trava:
            self._varrer_se_preciso(agora)
            fila = self._eventos.get(chave)
            if fila is None:
                fila = self._eventos[chave] = deque()
            self._podar(fila, agora)
            fila.append(agora)

    def total_chaves(self) -> int:
        """Quantas chaves estão guardadas na memória (para testes e diagnóstico)."""
        with self._trava:
            return len(self._eventos)


def chave_limite_ip(ip: str) -> str:
    """Chave do limite por IP. IPv6 vale pelo prefixo /64 (um endereço novo dentro do /64 não é pessoa nova),
    IPv4 mapeado em IPv6 (::ffff:1.2.3.4) vale como o IPv4 e valor que não é IP (ex.: "desconhecido") fica como está.
    Usar só como chave de limitador: o que vai para log e auditoria continua sendo o IP inteiro."""
    try:
        endereco = ipaddress.ip_address((ip or "").strip().split("%", 1)[0])
    except ValueError:
        return ip
    if endereco.version == 6:
        if endereco.ipv4_mapped is not None:
            return str(endereco.ipv4_mapped)
        return str(ipaddress.ip_network(f"{endereco}/64", strict=False))
    return str(endereco)


# Requisições por IP e tentativas com token inválido por IP
limite_requisicoes = LimitadorJanela(maximo=240, janela_s=60)
limite_falhas = LimitadorJanela(maximo=10, janela_s=300)


def ip_do_cliente(request: Request) -> str:
    """IP de origem: último salto de X-Forwarded-For (o do proxy mais próximo) ou o do socket."""
    encaminhado = request.headers.get("x-forwarded-for", "")
    if encaminhado:
        return encaminhado.split(",")[-1].strip() or "desconhecido"
    return request.client.host if request.client else "desconhecido"


@dataclass
class AcessoDashboard:
    dashboard: CustomerDashboard
    pode_editar: bool


def acesso_publico(
    request: Request,
    x_dashboard_token: Optional[str] = Header(None, alias="X-Dashboard-Token"),
    db: Session = Depends(get_db),
) -> AcessoDashboard:
    """Autoriza o acesso público pelo token do link. Qualquer falha devolve o mesmo 404 genérico."""
    ip = chave_limite_ip(ip_do_cliente(request))
    limite_requisicoes.registrar(ip)
    if not limite_requisicoes.disponivel(ip) or not limite_falhas.disponivel(ip):
        raise HTTPException(status_code=429, detail="Muitas requisições. Tente novamente em alguns minutos.")

    dashboard = None
    token = (x_dashboard_token or "").strip()
    if 20 <= len(token) <= 200:
        dashboard = db.query(CustomerDashboard).filter(
            CustomerDashboard.share_token_hash == hash_token(token)
        ).first()

    agora = datetime.utcnow()
    valido = (
        dashboard is not None
        and dashboard.share_enabled
        and (dashboard.share_expires_at is None or dashboard.share_expires_at > agora)
        and dashboard.customer is not None
        and dashboard.customer.active
        and not (dashboard.customer.conta is not None and conta_bloqueada(dashboard.customer.conta))
    )
    if not valido:
        limite_falhas.registrar(ip)
        raise HTTPException(status_code=404, detail="Link inválido ou expirado.")

    if dashboard.last_viewed_at is None or agora - dashboard.last_viewed_at > timedelta(minutes=1):
        dashboard.last_viewed_at = agora
        db.commit()
    return AcessoDashboard(dashboard=dashboard, pode_editar=bool(dashboard.share_allow_edit))
