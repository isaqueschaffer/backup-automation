"""Autenticação: JWT do painel (Contexto do usuário e da conta, REGRA-003/REGRA-010) e API key do agente."""
import hashlib
import hmac
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Optional
from uuid import UUID

from fastapi import Depends, Header, HTTPException, Request, Security, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials, APIKeyHeader
from jose import JWTError, jwt
from sqlalchemy.orm import Session

from config import settings
from database import get_db
from models import Conta, Machine, Usuario, UsuarioMaquina
from services.contas import conta_bloqueada, obter_conta_plataforma_id
from services.permissoes import GRUPOS_OPERACAO, bloqueadas_da_conta

# ──────────────────────────────────────────────────────────────
# JWT (Admin dashboard authentication)
# ──────────────────────────────────────────────────────────────
ALGORITHM = "HS256"
bearer_scheme = HTTPBearer()


def create_access_token(data: dict, expires_delta: Optional[timedelta] = None) -> str:
    # datetime com fuso: exceção documentada da REGRA-001 (vai só no JWT, nunca no banco)
    to_encode = data.copy()
    expire = datetime.now(timezone.utc) + (
        expires_delta or timedelta(hours=settings.ACCESS_TOKEN_EXPIRE_HOURS)
    )
    to_encode.update({"exp": expire})
    return jwt.encode(to_encode, settings.SECRET_KEY, algorithm=ALGORITHM)


def create_access_token_usuario(usuario: Usuario) -> str:
    return create_access_token({"sub": str(usuario.id), "tv": usuario.token_versao})


@dataclass
class Contexto:
    """Quem está usando o painel e em qual conta. conta_id None só se a conta da plataforma ainda não existe; super admin sem conta escolhida fica na conta da plataforma."""
    usuario_id: Optional[UUID]  # None = admin legado (login só com senha)
    nome: str
    email: Optional[str]
    papel: str  # SUPER_ADMIN | ADMIN | VISUALIZADOR | LEITURA
    conta_id: Optional[UUID]
    conta: Optional[Conta]
    somente_leitura: bool
    # Isolamento por máquina (VISUALIZADOR/LEITURA): ids das máquinas que o usuário vê; None = todas as da conta
    maquinas_permitidas: Optional[frozenset] = None
    # "mcp" quando a chamada veio de uma IA conectada pelo MCP (mcp_server/); aparece na Auditoria
    via: Optional[str] = None
    # Grupos de operação bloqueados pelo super admin para a conta (services/permissoes.py); vazio para o super admin
    operacoes_bloqueadas: frozenset = frozenset()
    # Senha provisória ainda não trocada: só as rotas da própria sessão (get_contexto_sem_bloqueio) atendem
    senha_provisoria: bool = False
    # VISUALIZADOR com "Pode editar as seções" no cadastro (conta vencida/suspensa: False)
    edita_secoes: bool = False

    def pode_operacao(self, grupo: str) -> bool:
        return self.super_admin or grupo not in self.operacoes_bloqueadas

    @property
    def pode_editar_secoes(self) -> bool:
        """Cria, altera e apaga seções: quem não é somente leitura ou o VISUALIZADOR liberado no cadastro, sempre
        abaixo do bloqueio do grupo da conta."""
        return self.pode_operacao("secoes") and (self.edita_secoes or not self.somente_leitura)

    @property
    def super_admin(self) -> bool:
        return self.papel == "SUPER_ADMIN"

    @property
    def feito_por(self) -> str:
        base = self.email or "admin"
        return f"{base} (IA via MCP)" if self.via == "mcp" else base

    @property
    def pode_testar(self) -> bool:
        """Pode rodar os testes do painel (captura ao vivo, "Testar conexão"): todos menos LEITURA; conta vencida, ninguém.
        O VISUALIZADOR é um somente leitura que pode testar, mas não altera nada."""
        if self.conta and conta_bloqueada(self.conta):
            return False
        return self.papel != "LEITURA"


def _nao_autorizado(detail: str = "Invalid or expired token") -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=detail,
        headers={"WWW-Authenticate": "Bearer"},
    )


def _decodificar(token: str) -> dict:
    try:
        return jwt.decode(token, settings.SECRET_KEY, algorithms=[ALGORITHM])
    except JWTError:
        raise _nao_autorizado()


def _montar_contexto(token: str, x_conta_id: Optional[str], db: Session) -> Contexto:
    """Valida o JWT, recarrega o usuário (inativo ou token_versao diferente = 401) e resolve a conta:
    super admin usa X-Conta-ID (sem ele, a conta da plataforma); os demais ficam na própria conta."""
    payload = _decodificar(token)
    sub = payload.get("sub")
    if not sub:
        raise _nao_autorizado()

    usuario = None
    if sub == "admin":
        usuario_id = None
        nome = "Administrador"
        email = None
        papel = "SUPER_ADMIN"
    else:
        try:
            usuario_uuid = UUID(str(sub))
        except (ValueError, AttributeError, TypeError):
            raise _nao_autorizado()

        usuario = db.query(Usuario).filter(Usuario.id == usuario_uuid).first()
        if not usuario or not usuario.ativo or payload.get("tv") != usuario.token_versao:
            raise _nao_autorizado("Sessão expirada. Entre novamente.")

        usuario_id = usuario.id
        nome = usuario.nome
        email = usuario.email
        papel = usuario.papel
    senha_provisoria = bool(usuario.senha_provisoria) if usuario is not None else False

    if papel == "SUPER_ADMIN":
        conta_id = None
        conta = None
        if x_conta_id:
            try:
                conta_uuid = UUID(str(x_conta_id).strip())
            except (ValueError, AttributeError, TypeError):
                conta_uuid = None
            conta = db.query(Conta).filter(Conta.id == conta_uuid).first() if conta_uuid else None
            if not conta:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conta não encontrada")
            conta_id = conta.id
        else:
            plataforma_id = obter_conta_plataforma_id(db)
            if plataforma_id is not None:
                conta = db.query(Conta).filter(Conta.id == plataforma_id).first()
                conta_id = conta.id if conta else None

        return Contexto(
            usuario_id=usuario_id,
            nome=nome,
            email=email,
            papel="SUPER_ADMIN",
            conta_id=conta_id,
            conta=conta,
            somente_leitura=False,
            via=payload.get("via"),
            senha_provisoria=senha_provisoria,
        )

    # Usuário ADMIN, VISUALIZADOR ou LEITURA (ignora X-Conta-ID)
    conta = usuario.conta
    if not conta:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Conta não encontrada",
        )

    somente_leitura = papel in ("LEITURA", "VISUALIZADOR") or conta_bloqueada(conta)
    maquinas_permitidas = None
    if papel in ("LEITURA", "VISUALIZADOR"):
        ids = frozenset(m for (m,) in db.query(UsuarioMaquina.machine_id).filter(UsuarioMaquina.usuario_id == usuario_id))
        maquinas_permitidas = ids or None
    return Contexto(
        usuario_id=usuario_id,
        nome=nome,
        email=email,
        papel=papel,
        conta_id=conta.id,
        conta=conta,
        somente_leitura=somente_leitura,
        maquinas_permitidas=maquinas_permitidas,
        via=payload.get("via"),
        operacoes_bloqueadas=bloqueadas_da_conta(conta),
        senha_provisoria=senha_provisoria,
        edita_secoes=papel == "VISUALIZADOR" and bool(usuario.pode_editar_secoes) and not conta_bloqueada(conta),
    )


def _exigir_senha_definitiva(ctx: Contexto) -> Contexto:
    """403 enquanto o usuário não trocar a senha provisória (cadastro/redefinição; desde 17/12/2026). Só as rotas da
    própria sessão (/auth/me, /auth/trocar-senha, /auth/renovar), que usam get_contexto_sem_bloqueio, atendem antes."""
    if ctx.senha_provisoria:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Troque a senha provisória antes de continuar.",
        )
    return ctx


def _bloquear_escrita(request: Request, ctx: Contexto) -> None:
    """403 em POST/PUT/PATCH/DELETE para quem está em somente leitura (papel ou conta vencida/suspensa)."""
    if request.method in ("POST", "PUT", "PATCH", "DELETE") and ctx.somente_leitura:
        if ctx.conta and conta_bloqueada(ctx.conta):
            detail = "Conta vencida ou suspensa: o painel está em modo somente leitura. Fale com a Trilan para renovar."
        else:
            detail = "Seu usuário tem acesso somente leitura."
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=detail)


def get_contexto(
    request: Request,
    credentials: HTTPAuthorizationCredentials = Security(bearer_scheme),
    x_conta_id: Optional[str] = Header(None, alias="X-Conta-ID"),
    db: Session = Depends(get_db),
) -> Contexto:
    """Contexto padrão das rotas do painel (REGRA-010): já barra a escrita de quem é somente leitura."""
    ctx = _exigir_senha_definitiva(_montar_contexto(credentials.credentials, x_conta_id, db))
    _bloquear_escrita(request, ctx)
    return ctx


def get_contexto_preferencia(
    credentials: HTTPAuthorizationCredentials = Security(bearer_scheme),
    x_conta_id: Optional[str] = Header(None, alias="X-Conta-ID"),
    db: Session = Depends(get_db),
) -> Contexto:
    """Como `get_contexto`, mas sem barrar o somente leitura. Só para preferências de tela do PRÓPRIO usuário
    (a Visão Geral de cada um): nunca em rota que altere cadastro ou algo que outra pessoa veja."""
    return _exigir_senha_definitiva(_montar_contexto(credentials.credentials, x_conta_id, db))


def get_contexto_teste(
    request: Request,
    credentials: HTTPAuthorizationCredentials = Security(bearer_scheme),
    x_conta_id: Optional[str] = Header(None, alias="X-Conta-ID"),
    db: Session = Depends(get_db),
) -> Contexto:
    """Para as rotas de TESTE (captura ao vivo, "Testar conexão"): como `get_contexto`, mas o VISUALIZADOR passa.
    Só usar em rota que não altera cadastro; a própria rota barra o que o VISUALIZADOR não pode (ex.: salvar imagem)."""
    ctx = _exigir_senha_definitiva(_montar_contexto(credentials.credentials, x_conta_id, db))
    if not ctx.pode_testar:
        _bloquear_escrita(request, ctx)
    return ctx


def get_contexto_visualizador(
    request: Request,
    credentials: HTTPAuthorizationCredentials = Security(bearer_scheme),
    x_conta_id: Optional[str] = Header(None, alias="X-Conta-ID"),
    db: Session = Depends(get_db),
) -> Contexto:
    """Para as poucas alterações liberadas ao VISUALIZADOR (renomear a máquina, escolher as próprias notificações):
    ADMIN e VISUALIZADOR passam; LEITURA e conta vencida/suspensa continuam barrados. A rota só pode mexer no campo
    liberado: nunca usar em rota que altera o resto do cadastro."""
    ctx = _exigir_senha_definitiva(_montar_contexto(credentials.credentials, x_conta_id, db))
    if not ctx.pode_testar:
        _bloquear_escrita(request, ctx)
    return ctx


def get_contexto_secoes(
    request: Request,
    credentials: HTTPAuthorizationCredentials = Security(bearer_scheme),
    x_conta_id: Optional[str] = Header(None, alias="X-Conta-ID"),
    db: Session = Depends(get_db),
) -> Contexto:
    """Só para as rotas que criam, alteram e apagam SEÇÕES: como `get_contexto`, mas o VISUALIZADOR com "Pode editar as
    seções" no cadastro passa. Usar junto com `operacao("secoes", get_contexto_secoes)`; nunca em outra rota."""
    ctx = _exigir_senha_definitiva(_montar_contexto(credentials.credentials, x_conta_id, db))
    if not ctx.edita_secoes:
        _bloquear_escrita(request, ctx)
    return ctx


def get_contexto_sem_bloqueio(
    credentials: HTTPAuthorizationCredentials = Security(bearer_scheme),
    x_conta_id: Optional[str] = Header(None, alias="X-Conta-ID"),
    db: Session = Depends(get_db),
) -> Contexto:
    """Sem barrar o somente leitura: sessão do próprio usuário (/auth/me, renovar, trocar senha) e tokens do MCP.
    É uma função à parte de `get_contexto_preferencia` de propósito: o catálogo do MCP (mcp_server/ferramentas.py)
    reconhece as rotas pela identidade da dependência."""
    return _montar_contexto(credentials.credentials, x_conta_id, db)


def operacao(grupo: str, base=get_contexto):
    """Dependência de rota (`dependencies=[operacao("maquinas")]`): 403 se o super admin bloqueou esse grupo de
    operação para a conta. `base` é a mesma dependência de contexto que a rota usa (o FastAPI reaproveita o contexto já
    montado, sem consulta a mais)."""
    if grupo not in GRUPOS_OPERACAO:
        raise ValueError(f"Grupo de operação desconhecido: {grupo}")

    def _exigir(ctx: Contexto = Depends(base)) -> Contexto:
        if not ctx.pode_operacao(grupo):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Operação não liberada para esta conta ({GRUPOS_OPERACAO[grupo][0]}). Fale com a Trilan.",
            )
        return ctx

    _exigir.grupo_operacao = grupo  # lido pelos testes que conferem cada rota
    return Depends(_exigir)


def exigir_super_admin(ctx: Contexto = Depends(get_contexto)) -> Contexto:
    """Rota só do administrador da plataforma."""
    if not ctx.super_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Acesso restrito ao administrador da plataforma.",
        )
    return ctx


def exigir_admin_conta(ctx: Contexto = Depends(get_contexto)) -> Contexto:
    """Gestão da conta (usuários etc.): ADMIN da conta ou super admin, com uma conta escolhida."""
    if not ctx.conta_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Selecione uma conta.",
        )
    if ctx.papel != "ADMIN" and not ctx.super_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Acesso restrito ao administrador da conta.",
        )
    return ctx


def verify_admin_token(ctx: Contexto = Depends(exigir_super_admin)) -> Contexto:
    """Compatibilidade: rotas ainda não migradas para o escopo por conta aceitam só o super admin."""
    return ctx


bearer_opcional = HTTPBearer(auto_error=False)
PUBLISH_TOKEN_HEADER = APIKeyHeader(name="X-Publish-Token", auto_error=False)


def verify_publish_or_admin(
    publish_token: Optional[str] = Security(PUBLISH_TOKEN_HEADER),
    credentials: Optional[HTTPAuthorizationCredentials] = Security(bearer_opcional),
    db: Session = Depends(get_db),
) -> dict:
    """Aceita o token de publicação (X-Publish-Token) ou o admin do painel. Só para registrar versões."""
    esperado = settings.PUBLISH_TOKEN
    if publish_token and esperado:
        if hmac.compare_digest(publish_token.encode(), esperado.encode()):
            return {"sub": "publisher"}
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid publish token")
    if credentials is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")
    ctx = _montar_contexto(credentials.credentials, None, db)
    if not ctx.super_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Acesso restrito ao administrador da plataforma.",
        )
    return {"sub": "admin"}


# ──────────────────────────────────────────────────────────────
# API Key (Agent authentication)
# ──────────────────────────────────────────────────────────────
CLIENT_ID_HEADER = APIKeyHeader(name="X-Client-ID", auto_error=False)
API_KEY_HEADER = APIKeyHeader(name="X-API-Key", auto_error=False)


def hash_api_key(raw_key: str) -> str:
    """SHA-256 da API key: só o hash vai para o banco (REGRA-003)."""
    return hashlib.sha256(raw_key.encode()).hexdigest()


def generate_api_key() -> tuple[str, str]:
    """Gera uma API key nova: (chave em texto puro, mostrada uma única vez; hash para o banco)."""
    raw = "sk_trilan_" + secrets.token_urlsafe(32)
    return raw, hash_api_key(raw)


def get_current_machine(
    client_id: Optional[str] = Security(CLIENT_ID_HEADER),
    api_key: Optional[str] = Security(API_KEY_HEADER),
    db: Session = Depends(get_db),
) -> Machine:
    """Autentica a Máquina pelos headers X-Client-ID / X-API-Key (contrato do agente: não mudar)."""
    if not client_id or not api_key:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing X-Client-ID or X-API-Key headers",
        )
    # X-Client-ID que não é UUID válido -> 401 (em vez de erro 500 no banco)
    try:
        machine_uuid = UUID(client_id)
    except (ValueError, AttributeError, TypeError):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Client not found")

    machine = db.query(Machine).filter(Machine.id == machine_uuid, Machine.active == True).first()  # noqa: E712
    if not machine:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Client not found")

    # Comparação em tempo constante do hash da API key
    if not hmac.compare_digest(machine.api_key_hash.encode(), hash_api_key(api_key).encode()):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid API key")

    return machine
