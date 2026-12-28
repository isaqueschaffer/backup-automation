"""Endpoint MCP (POST /mcp, Streamable HTTP sem estado, respostas JSON) e as rotas dos tokens em "Minha conta"."""
import asyncio
import base64
import json
import logging
from datetime import datetime
from types import SimpleNamespace
from typing import Any, Optional
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from auth import Contexto, get_contexto_sem_bloqueio
from database import SessionLocal, get_db
from models import McpToken, Usuario
from services.dashboards.compartilhamento import ip_do_cliente

from . import executor, imagens
from .ferramentas import catalogo
from .tokens import PAPEIS_MCP, PREFIXO_PESSOAL, base_url, gerar, validar_access

logger = logging.getLogger("trilan.mcp")

VERSOES = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
LIMITE_TEXTO = 80_000
LIMITE_IMAGEM = 2 * 1024 * 1024
# Resposta maior que isto não é aberta (protege a memória do servidor: a VM tem 5 GB e 1 CPU)
LIMITE_RESPOSTA = 15 * 1024 * 1024
# Ferramentas que listam câmeras: chamadas sempre sem as fotos (ver_imagem_camera mostra a de um canal)
SEM_IMAGENS = {"get_nvr_cameras"}
# Chamadas simultâneas das IAs (os apps disparam várias em paralelo; o pool do banco tem 15 conexões)
_limite_chamadas = asyncio.Semaphore(3)

INSTRUCOES = """Trilan Integrations: sistema que faz backup automático da configuração de equipamentos (gravadores de câmeras,
OLTs, Mikrotik, centrais de alarme, antenas...) e monitora o estado deles (câmeras online/offline e gravando, ONUs,
antenas, alarmes, saúde das máquinas).

HIERARQUIA: Conta (integrador ou cliente final) > Cliente/Setor (ex.: "Navarro") > Máquina (computador ou Mikrotik
com o agente instalado; um Cliente costuma ter VÁRIAS) > Equipamento > Câmera. Os backups, os testes e a leitura do
status são feitos pelo agente de cada máquina.

TIPOS DE EQUIPAMENTO (campo "tipo"):
- NVR (gravador NVR/DVR) e DIGIFORT (software VMS): exclusivamente de câmeras; sempre têm câmeras.
- DEFENSE (Intelbras Defense IA): visualização de câmeras e/ou centrais de alarme; PODE NÃO TER câmeras.
- HIKCENTRAL (VMS Hikvision): pode ter câmeras; com a leitura ligada traz alarmes, saúde, gravadores e licença. CAMERA: câmera avulsa; o status dela vem do gravador da máquina.
- OLT/ONU (fibra), MIKROTIK (roteador), PABX (telefonia Issabel: ramais, troncos, filas e saúde), ANTENA (rádios Wi-Fi): não têm câmeras.
ATENÇÃO: "nvr_count" nas máquinas e Clientes conta equipamentos de QUALQUER tipo, não gravadores nem câmeras.
Câmera OFFLINE = sem comunicação; SEM_GRAVACAO = online, mas não gravou hoje; com sem_gravacao_prolongada = true, não gravou em nenhum dos últimos 5 dias (caso grave).

REGRAS PARA NÃO ERRAR:
1. Pergunta sobre um Cliente: considere TODAS as máquinas e TODOS os equipamentos dele, nunca só uma parte.
   Use visao_geral_cliente (aceita o nome, ex.: cliente="Navarro"): uma chamada já percorre tudo e traz totais e
   problemas. Para câmeras (quantas/quais offline, sem gravação, onde está a câmera X) use consultar_cameras.
   STATUS DAS CÂMERAS: consultar_cameras e visao_geral_cliente mandam os agentes ler o online/offline NA HORA (pode
   levar até 45 s; deixe atualizar=true). Consulte de novo a cada pergunta e diga se algum equipamento não pôde ser
   lido agora ('leitura_na_hora'). panorama_da_conta, buscar_no_sistema e get_nvr_cameras mostram dados guardados:
   não os use para dizer se uma câmera está online agora.
   Para a conta inteira ("como estão os clientes?") use panorama_da_conta. Para achar ids por nome, buscar_no_sistema.
   Para ONUs/OLTs (status, sem energia, sinal, "a ONU X está online?") use SEMPRE consultar_onus: ela manda o agente
   ler a OLT na hora (pode levar até 45 s; lista recebida há menos de 45 s já vale e volta na hora) e diz se os
   dados são de agora; não use get_olt_status (lista guardada, sem dizer se é de agora).
   Para AUTORIZAR/CONFIGURAR uma ONU nova (OLT FiberHome) use provisionar_onu: ela ALTERA a OLT na hora. Antes,
   rode consultar_onus para achar machine_id, equipamento_id (id) e olt_ip; ela também traz, por OLT,
   `nao_autorizadas` (ONUs ligadas na PON esperando autorização, com slot, pon, tipo e serial). Confirme com o
   usuário slot, PON, serial, modelo e o modo (SO_AUTORIZAR, PPPOE, DHCP ou BRIDGE, com VLAN). Mostre o resultado comando a comando;
   se parou num erro, o que veio antes já ficou aplicado. Nunca repita a senha PPPoE na resposta. O NOME da ONU
   (ex.: "BLOCO 07 - AP 7201") vai no campo `nome` de provisionar_onu; para trocar o nome de uma ONU que já existe,
   use renomear_onu (grava na UNM2000, não mexe na OLT; confira `nome_aplicado`).
   Para PABX/telefonia (ramal online/offline, troncos/linhas, filas, saúde do PABX) use SEMPRE consultar_pabx: ela
   manda o agente ler o PABX na hora (poucos segundos, até 45 s) e diz se os dados são de agora; não use
   get_pabx_status nem os resumos de visao_geral_cliente/panorama_da_conta para dizer se um ramal está online agora.
   Para o hardware dos computadores (processador, geração, memória DDR, slots, placa de vídeo, Windows) use
   consultar_hardware.
2. Prefira essas consultas (categoria Consultas) às rotas de listagem crua: list_equipamentos e get_nvr_cameras
   trazem o histórico de cada câmera e podem passar do limite e chegar CORTADAS.
3. Se uma resposta vier com "[RESPOSTA CORTADA" ou com erro, os dados estão INCOMPLETOS: não conte nem conclua a
   partir dela; use uma consulta consolidada ou filtros. Nunca diga "0" ou "nenhum" sem ter consultado tudo.
4. Ao responder, diga o escopo (ex.: "5 máquinas, 3 gravadores, 210 câmeras") e liste os itens com problema
   (máquina > equipamento > câmera, e há quanto tempo). Se alguma máquina estiver offline, avise que os dados dela
   podem estar desatualizados.
5. Pergunta de acompanhamento ("e agora?", repetir a pergunta): consulte de novo; não repita a resposta anterior.

Você age em nome do usuário conectado, com as mesmas permissões dele no painel; tudo o que alterar fica na
Auditoria como "<e-mail> (IA via MCP)". Antes de excluir algo ou de agir em todas as máquinas, confirme com o
usuário. Todas as rotas do painel estão disponíveis como ferramentas (a descrição de cada uma traz a rota).
Imagens de câmera chegam como imagem anexada e/ou num quadro de fotos, sempre com um link temporário (não como
texto): foto ao vivo com test_equipamento_rtsp; foto salva (referência ou da noite) de um canal com
ver_imagem_camera (get_nvr_cameras lista os canais sem as fotos). Mostre a imagem ao usuário no chat; se o app não
exibir a imagem, passe o link como link clicável em Markdown."""

router = APIRouter(tags=["MCP"])
tokens_router = APIRouter(prefix="/api/v1/mcp", tags=["MCP"])


def _metadados_recurso(request: Request) -> str:
    return f"{base_url(request)}/.well-known/oauth-protected-resource/mcp"


def _nao_autorizado(request: Request, motivo: str = "") -> Response:
    desafio = f'Bearer resource_metadata="{_metadados_recurso(request)}"'
    if motivo:  # cabeçalho HTTP: só ASCII
        desafio += ', error="invalid_token", error_description="Token invalido, vencido ou revogado"'
    return JSONResponse(
        {"error": "invalid_token", "error_description": motivo or "Conecte-se com o login do Trilan Integrations."},
        status_code=401,
        headers={"WWW-Authenticate": desafio},
    )


def _erro(id_: Any, codigo: int, mensagem: str) -> dict:
    return {"jsonrpc": "2.0", "id": id_, "error": {"code": codigo, "message": mensagem}}


def _ok(id_: Any, resultado: dict) -> dict:
    return {"jsonrpc": "2.0", "id": id_, "result": resultado}


def _autenticar(bruto: str):
    with SessionLocal() as db:
        achado = validar_access(db, bruto)
        if not achado:
            return None
        _, u = achado
        # cópia simples: a sessão fecha aqui e o objeto do ORM não pode ser usado depois
        return SimpleNamespace(id=u.id, email=u.email, papel=u.papel, token_versao=u.token_versao)


def _texto_resultado(resp: executor.Resposta, base: str = "", chatgpt: bool = False) -> dict:
    if resp.status >= 400:
        try:
            detalhe = json.loads(resp.corpo).get("detail")
        except Exception:
            detalhe = resp.corpo[:2000].decode(errors="replace")
        if not isinstance(detalhe, str):
            detalhe = json.dumps(detalhe, ensure_ascii=False, default=str)
        return {"content": [{"type": "text", "text": f"Erro {resp.status}: {detalhe}"}], "isError": True}
    if not resp.corpo:
        return {"content": [{"type": "text", "text": f"OK ({resp.status}, sem conteúdo)."}]}
    if len(resp.corpo) > LIMITE_RESPOSTA:
        return {"content": [{"type": "text", "text": (
            f"Resposta grande demais ({len(resp.corpo) // (1024 * 1024)} MB). Use filtros, paginação ou uma "
            "ferramenta mais específica (ex.: ver_imagem_camera para a foto de um canal).")}], "isError": True}
    if resp.tipo.startswith("image/") and len(resp.corpo) <= LIMITE_IMAGEM:
        achadas = [{"mime": resp.tipo, "b64": base64.b64encode(resp.corpo).decode(), "rotulo": "imagem"}]
        blocos, aviso, widget = imagens.anexar(achadas, base, blocos_imagem=not chatgpt)
        return {"content": [{"type": "text", "text": aviso}, *blocos], "structuredContent": {"imagens": widget}}
    if resp.tipo == "application/json" or resp.tipo.startswith("text/"):
        texto = resp.corpo.decode(errors="replace")
        blocos: list = []
        widget: list = []
        aviso = ""
        if resp.tipo == "application/json":
            try:
                # fotos em base64 saem do JSON e vão como imagem/link (como texto, os apps cortam a resposta)
                dados, achadas = imagens.separar(json.loads(texto))
                blocos, aviso, widget = imagens.anexar(achadas, base, blocos_imagem=not chatgpt)
                texto = json.dumps(dados, ensure_ascii=False, default=str)
            except Exception:
                pass
        if len(texto) > LIMITE_TEXTO:
            texto = texto[:LIMITE_TEXTO] + (
                f"\n\n[RESPOSTA CORTADA: só vieram {LIMITE_TEXTO} de {len(texto)} caracteres. Os dados acima estão "
                "INCOMPLETOS: não conte nem conclua nada a partir deles. Use uma consulta consolidada "
                "(visao_geral_cliente, consultar_cameras, panorama_da_conta) ou filtros.]")
        if aviso:
            texto += "\n\n" + aviso
        resultado = {"content": [{"type": "text", "text": texto}, *blocos]}
        if widget:
            resultado["structuredContent"] = {"imagens": widget}
        return resultado
    nome = resp.headers.get("content-disposition", "")
    return {"content": [{"type": "text", "text": (
        f"A rota devolveu um arquivo ({resp.tipo or 'binário'}, {len(resp.corpo)} bytes) {nome}. "
        "Arquivos não passam pela IA: baixe pelo painel."
    )}]}


async def _tratar(msg: Any, request: Request, usuario: Usuario) -> Optional[dict]:
    if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0" or not isinstance(msg.get("method"), str):
        return _erro(msg.get("id") if isinstance(msg, dict) else None, -32600, "Pedido JSON-RPC inválido.")
    metodo = msg["method"]
    id_ = msg.get("id")
    notificacao = "id" not in msg
    params = msg.get("params") or {}
    super_admin = usuario.papel == "SUPER_ADMIN"
    chatgpt = imagens.eh_chatgpt(request.headers.get("user-agent", ""))

    if notificacao:
        return None
    if metodo == "initialize":
        pedida = params.get("protocolVersion")
        versao = pedida if pedida in VERSOES else VERSOES[0]
        return _ok(id_, {
            "protocolVersion": versao,
            "capabilities": {"tools": {"listChanged": False}, "resources": {"listChanged": False}},
            "serverInfo": {"name": "trilan-backups", "title": "Trilan Integrations", "version": "1.0.0"},
            "instructions": INSTRUCOES,
        })
    if metodo == "ping":
        return _ok(id_, {})
    if metodo == "tools/list":
        ferramentas = []
        for f in catalogo(request.app):
            if super_admin or not f.so_super:
                item = f.para_mcp(super_admin)
                if f.nome in imagens.FERRAMENTAS_WIDGET:
                    item["_meta"] = imagens.meta_ferramenta()  # quadro de fotos (MCP Apps / ChatGPT)
                ferramentas.append(item)
        return _ok(id_, {"tools": ferramentas})
    if metodo == "resources/list":
        return _ok(id_, {"resources": [imagens.recurso_lista()]})
    if metodo == "resources/read":
        if params.get("uri") != imagens.WIDGET_URI:
            return _erro(id_, -32002, f"Recurso não encontrado: {params.get('uri')}")
        return _ok(id_, {"contents": [imagens.recurso_widget(base_url(request), openai=chatgpt)]})
    if metodo in ("resources/templates/list", "prompts/list"):
        chave = "resourceTemplates" if metodo == "resources/templates/list" else "prompts"
        return _ok(id_, {chave: []})
    if metodo == "logging/setLevel":
        return _ok(id_, {})
    if metodo == "tools/call":
        nome = params.get("name")
        f = next((x for x in catalogo(request.app) if x.nome == nome), None)
        if not f or (f.so_super and not super_admin):
            return _erro(id_, -32602, f"Ferramenta desconhecida: {nome}")
        try:
            caminho, query, corpo, conta_id = f.montar_pedido(params.get("arguments") or {})
        except ValueError as e:
            return _ok(id_, {"content": [{"type": "text", "text": str(e)}], "isError": True})
        if not super_admin:
            conta_id = None
        if f.nome in SEM_IMAGENS:
            query["incluir_imagens"] = False  # listas de câmeras: as fotos (dezenas de MB) não passam pela IA
        logger.info("MCP %s %s %s (%s) [%s]", usuario.email, f.metodo, caminho, f.nome,
                    request.headers.get("user-agent", "")[:80])
        async with _limite_chamadas:
            resp = await executor.chamar(request.app, usuario, f.metodo, caminho, query, corpo, conta_id,
                                         ip=ip_do_cliente(request))
        return _ok(id_, _texto_resultado(resp, base_url(request), chatgpt))
    return _erro(id_, -32601, f"Método não suportado: {metodo}")


@router.post("/mcp", include_in_schema=False)
async def mcp(request: Request):
    cab = request.headers.get("authorization", "")
    bruto = cab[7:].strip() if cab.lower().startswith("bearer ") else ""
    if not bruto:
        return _nao_autorizado(request)
    usuario = await run_in_threadpool(_autenticar, bruto)
    if not usuario:
        return _nao_autorizado(request, "Token inválido, vencido ou revogado.")
    try:
        corpo = await request.json()
    except Exception:
        return JSONResponse(_erro(None, -32700, "JSON inválido."), status_code=400)

    if isinstance(corpo, list):
        respostas = [r for r in [await _tratar(m, request, usuario) for m in corpo] if r is not None]
        return JSONResponse(respostas) if respostas else Response(status_code=202)
    resposta = await _tratar(corpo, request, usuario)
    if resposta is None:
        return Response(status_code=202)
    return JSONResponse(resposta)


@router.get("/mcp/imagem/{token}", include_in_schema=False)
def imagem_temporaria(token: str):
    """Foto de câmera devolvida a uma IA pelo MCP. Sem login: o token é aleatório e vence em 30 min."""
    achada = imagens.obter(token)
    if not achada:
        return Response("Link vencido ou inválido. Peça a foto de novo à IA.", status_code=404,
                        media_type="text/plain; charset=utf-8")
    mime, dados = achada
    return Response(dados, media_type=mime, headers={
        "Cache-Control": "private, max-age=1800", "X-Content-Type-Options": "nosniff",
        "Referrer-Policy": "no-referrer", "Access-Control-Allow-Origin": "*"})


@router.get("/mcp", include_in_schema=False)
@router.delete("/mcp", include_in_schema=False)
async def mcp_sem_stream():
    # Sem estado e sem notificações do servidor: não há stream SSE nem sessão para encerrar
    return Response(status_code=405, headers={"Allow": "POST"})


# ─── Tokens em "Minha conta" ─────────────────────────────────────────────
class NovoToken(BaseModel):
    nome: str = Field(min_length=1, max_length=100)


def _exigir_admin_com_usuario(ctx: Contexto) -> None:
    if ctx.via == "mcp":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="A IA não gerencia os próprios acessos.")
    if ctx.usuario_id is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                            detail="Entre com um usuário com e-mail para conectar uma IA.")
    if ctx.papel not in PAPEIS_MCP:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="Só administradores podem conectar uma IA ao sistema.")


def _exigir_mcp_liberado(ctx: Contexto) -> None:
    """Gerar acesso novo depende do grupo "mcp" da conta; listar e revogar os que existem continuam liberados."""
    if not ctx.pode_operacao("mcp"):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="A conexão com IA não está liberada para esta conta. Fale com a Trilan.")


def _resumo(t: McpToken) -> dict:
    return {
        "id": str(t.id), "tipo": t.tipo, "nome": t.nome, "criado_em": t.criado_em,
        "ultimo_uso": t.ultimo_uso, "expira_em": t.refresh_expira_em if t.tipo == "OAUTH" else None,
    }


@tokens_router.get("/info")
def info_mcp(request: Request, ctx: Contexto = Depends(get_contexto_sem_bloqueio)):
    return {
        "url": f"{base_url(request)}/mcp",
        "pode_usar": ctx.usuario_id is not None and ctx.papel in PAPEIS_MCP and ctx.pode_operacao("mcp"),
        "bloqueado_na_conta": not ctx.pode_operacao("mcp"),
    }


@tokens_router.get("/tokens")
def listar_tokens(ctx: Contexto = Depends(get_contexto_sem_bloqueio), db: Session = Depends(get_db)):
    _exigir_admin_com_usuario(ctx)
    agora = datetime.utcnow()
    tokens = (
        db.query(McpToken)
        .filter(McpToken.usuario_id == ctx.usuario_id, McpToken.revogado == False)  # noqa: E712
        .order_by(McpToken.criado_em.desc())
        .all()
    )
    return [_resumo(t) for t in tokens if t.tipo == "PESSOAL" or (t.refresh_expira_em and t.refresh_expira_em > agora)]


@tokens_router.post("/tokens", status_code=201)
def criar_token(body: NovoToken, ctx: Contexto = Depends(get_contexto_sem_bloqueio), db: Session = Depends(get_db)):
    _exigir_admin_com_usuario(ctx)
    _exigir_mcp_liberado(ctx)
    usuario = db.query(Usuario).filter(Usuario.id == ctx.usuario_id).first()
    bruto, h = gerar(PREFIXO_PESSOAL)
    t = McpToken(usuario_id=usuario.id, tipo="PESSOAL", nome=body.nome.strip(), token_hash=h,
                 token_versao=usuario.token_versao)
    db.add(t)
    db.commit()
    db.refresh(t)
    return {**_resumo(t), "token": bruto}


@tokens_router.delete("/tokens/{token_id}", status_code=204)
def revogar_token(token_id: UUID, ctx: Contexto = Depends(get_contexto_sem_bloqueio), db: Session = Depends(get_db)):
    _exigir_admin_com_usuario(ctx)
    t = db.query(McpToken).filter(McpToken.id == token_id, McpToken.usuario_id == ctx.usuario_id).first()
    if not t:
        raise HTTPException(status_code=404, detail="Acesso não encontrado.")
    t.revogado = True
    db.commit()
    return Response(status_code=204)
