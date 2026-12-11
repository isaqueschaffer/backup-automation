"""Backup completo guardado no servidor (equipamento com "backup só quando pedido", 11/12/2026).

Agente (X-Client-ID + X-API-Key), envio em partes que retoma (services/backup_guardado.py):
- POST /api/v1/agent/backup-guardado/{equipamento_id}/envio                 → {envio_id, recebido}
- PUT  /api/v1/agent/backup-guardado/{equipamento_id}/envio/{id}?inicio=N   → corpo = a parte; {recebido}
- POST /api/v1/agent/backup-guardado/{equipamento_id}/envio/{id}/concluir   → confere SHA-256 e troca o guardado
- PUT  /api/v1/agent/backup-guardado/{equipamento_id}/fluxo?nome=...        → envio em fluxo (túnel do Mikrotik)
Painel:
- GET /api/v1/machines/{machine_id}/equipamentos/{equipamento_id}/backup-guardado/link → link assinado (15 min)
- GET /api/v1/backup-guardado/{equipamento_id}?e=&t=                         → o arquivo (sem login: vale a assinatura)
- GET /api/v1/machines/{machine_id}/equipamentos/{equipamento_id}/backup/link → link individual unificado
- GET /api/v1/backup-individual/{equipamento_id}?e=&t=                       → ZIP individual extraído da máquina
"""
import hashlib
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from auth import Contexto, get_contexto, get_current_machine
from database import encerrar_transacao, get_db
from models import Machine, NVR
from services import backup_guardado as guardado
from services.agenda import TIPOS_SEM_BACKUP
from services.backup_runs import iter_file
from services.escopo import obter_maquina

agent_router = APIRouter(prefix="/api/v1/agent/backup-guardado", tags=["agent-backup-guardado"])
painel_router = APIRouter(tags=["Equipamentos"])


class InicioEnvio(BaseModel):
    nome: str
    tamanho: int
    sha256: str


def _erro(e: guardado.ErroEnvio):
    corpo = {"detail": e.mensagem}
    if e.recebido is not None:
        corpo["recebido"] = e.recebido
    return JSONResponse(status_code=e.status, content=corpo)


def _equipamento_da_maquina(db: Session, machine: Machine, equipamento_id: UUID) -> NVR:
    nvr = db.query(NVR).filter(NVR.id == equipamento_id, NVR.machine_id == machine.id).first()
    if not nvr:
        raise HTTPException(status_code=404, detail="Equipamento não encontrado")
    return nvr


@agent_router.post("/{equipamento_id}/envio")
def iniciar_envio(equipamento_id: UUID, body: InicioEnvio, machine: Machine = Depends(get_current_machine),
                  db: Session = Depends(get_db)):
    nvr = _equipamento_da_maquina(db, machine, equipamento_id)
    try:
        resposta = guardado.iniciar_envio(machine, nvr, body.nome, body.tamanho, body.sha256)
    except guardado.ErroEnvio as e:
        return _erro(e)
    db.commit()
    return resposta


@agent_router.put("/{equipamento_id}/envio/{envio_id}")
async def enviar_parte(equipamento_id: UUID, envio_id: str, request: Request, inicio: int = Query(..., ge=0),
                       machine: Machine = Depends(get_current_machine), db: Session = Depends(get_db)):
    """Grava a parte no fim do arquivo parcial, em fluxo (sem a parte inteira na memória)."""
    from starlette.concurrency import run_in_threadpool

    def _preparar():
        nvr = _equipamento_da_maquina(db, machine, equipamento_id)
        caminho = guardado.caminho_parcial(machine, nvr, envio_id, inicio)
        db.close()   # a parte pode levar minutos: a conexão do banco volta ao pool
        return caminho

    try:
        parcial, tamanho_total = await run_in_threadpool(_preparar)
    except guardado.ErroEnvio as e:
        return _erro(e)

    gravado = 0
    with open(parcial, "ab") as f:
        try:
            async for bloco in request.stream():
                gravado += len(bloco)
                if gravado > guardado.LIMITE_PARTE_BYTES or inicio + gravado > tamanho_total:
                    f.truncate(inicio)
                    raise HTTPException(status_code=413, detail="Parte maior que o permitido.")
                await run_in_threadpool(f.write, bloco)
        except HTTPException:
            raise
        except Exception:
            # Conexão caiu no meio da parte: descarta o pedaço incompleto, o agente reenvia a partir de `inicio`
            f.truncate(inicio)
            raise HTTPException(status_code=400, detail="Parte interrompida")
    return {"recebido": inicio + gravado}


@agent_router.post("/{equipamento_id}/envio/{envio_id}/concluir")
def concluir_envio(equipamento_id: UUID, envio_id: str, machine: Machine = Depends(get_current_machine),
                   db: Session = Depends(get_db)):
    nvr = _equipamento_da_maquina(db, machine, equipamento_id)
    try:
        resposta = guardado.concluir_envio(machine, nvr, envio_id)
    except guardado.ErroEnvio as e:
        db.commit()   # SHA-256 errado limpa o envio
        return _erro(e)
    db.commit()
    return resposta


@agent_router.put("/{equipamento_id}/fluxo")
async def enviar_fluxo(equipamento_id: UUID, request: Request, nome: str = Query("backup.zip"),
                       machine: Machine = Depends(get_current_machine), db: Session = Depends(get_db)):
    """Recebe o backup completo em fluxo único (túnel do Mikrotik, sem gravação no roteador)."""
    from starlette.concurrency import run_in_threadpool

    def _preparar():
        nvr = _equipamento_da_maquina(db, machine, equipamento_id)
        alvo = guardado.preparar_envio_fluxo(machine, nvr, nome)
        encerrar_transacao(db)
        return alvo

    try:
        pasta, parcial, nome_arq = await run_in_threadpool(_preparar)
    except guardado.ErroEnvio as e:
        return _erro(e)

    sha256 = hashlib.sha256()
    total = 0
    try:
        with open(parcial, "wb") as f:
            async for bloco in request.stream():
                total += len(bloco)
                if total > guardado.LIMITE_TOTAL_BYTES:
                    raise HTTPException(status_code=413, detail="Arquivo maior que o permitido.")
                await run_in_threadpool(f.write, bloco)
                sha256.update(bloco)
        if total == 0:
            raise HTTPException(status_code=400, detail="Arquivo vazio.")
        return await run_in_threadpool(
            guardado.concluir_envio_fluxo, db, equipamento_id, pasta, parcial, nome_arq, total, sha256.hexdigest()
        )
    except HTTPException:
        parcial.unlink(missing_ok=True)
        raise
    except guardado.ErroEnvio as e:
        parcial.unlink(missing_ok=True)
        return _erro(e)
    except Exception:
        parcial.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail="Envio em fluxo interrompido.")


@painel_router.get("/api/v1/machines/{machine_id}/equipamentos/{equipamento_id}/backup-guardado/link")
def link_do_backup_guardado(machine_id: UUID, equipamento_id: UUID, db: Session = Depends(get_db),
                            ctx: Contexto = Depends(get_contexto)):
    """Link temporário (15 min) para baixar o backup guardado do equipamento (REGRA-010: máquina da conta)."""
    machine = obter_maquina(db, ctx, machine_id)
    nvr = db.query(NVR).filter(NVR.id == equipamento_id, NVR.machine_id == machine.id).first()
    if not nvr or guardado.arquivo_guardado(machine, nvr) is None:
        raise HTTPException(status_code=404, detail="Este equipamento não tem backup guardado.")
    caminho, expira = guardado.link_download(str(nvr.id))
    info = nvr.backup_guardado or {}
    return {"url": caminho, "expira": expira, "arquivo": info.get("arquivo"), "tamanho": info.get("tamanho")}


@painel_router.get("/api/v1/backup-guardado/{equipamento_id}")
def baixar_backup_guardado(equipamento_id: UUID, e: int = 0, t: Optional[str] = None, db: Session = Depends(get_db)):
    """Download pelo link assinado (o navegador baixa direto, sem passar o arquivo pela memória da página)."""
    if not guardado.link_valido(str(equipamento_id), e, t or ""):
        raise HTTPException(status_code=403, detail="Link expirado ou inválido. Gere outro no painel.")
    nvr = db.query(NVR).filter(NVR.id == equipamento_id).first()
    caminho = guardado.arquivo_guardado(nvr.machine, nvr) if nvr else None
    if caminho is None:
        raise HTTPException(status_code=404, detail="Backup guardado não encontrado.")
    return FileResponse(caminho, media_type="application/zip", filename=caminho.name)


@painel_router.get("/api/v1/machines/{machine_id}/equipamentos/{equipamento_id}/backup/link")
def link_do_backup_individual(machine_id: UUID, equipamento_id: UUID, db: Session = Depends(get_db),
                              ctx: Contexto = Depends(get_contexto)):
    """Link temporário (15 min) para baixar o backup mais recente do equipamento (guardado ou da máquina)."""
    machine = obter_maquina(db, ctx, machine_id)
    nvr = guardado.obter_equipamento_da_maquina(db, machine.id, equipamento_id)
    if not nvr:
        raise HTTPException(status_code=404, detail="Este equipamento não tem backup disponível no servidor.")
    machine_snap, nvr_snap = guardado.snapshot_para_busca(machine, nvr)
    guardado_info = dict(nvr.backup_guardado or {})
    tem_guardado_ref = bool(guardado_info.get("arquivo"))
    candidatos = (
        []
        if (tem_guardado_ref or (nvr_snap.tipo or "").upper() in TIPOS_SEM_BACKUP)
        else guardado.listar_candidatos_backup_individual(db, machine, nvr)
    )
    encerrar_transacao(db)

    if tem_guardado_ref and guardado.arquivo_guardado(machine_snap, nvr_snap) is not None:
        caminho, expira = guardado.link_download(str(nvr_snap.id))
        return {
            "url": caminho,
            "expira": expira,
            "arquivo": guardado_info.get("arquivo"),
            "tamanho": guardado_info.get("tamanho"),
            "origem": "guardado",
        }
    if not tem_guardado_ref and candidatos:
        achado = guardado.encontrar_backup_individual_em_candidatos(candidatos, machine_snap, nvr_snap)
        if achado is not None:
            backup, _zip_path, _entradas = achado
            caminho, expira = guardado.link_download_individual(str(nvr_snap.id))
            return {
                "url": caminho,
                "expira": expira,
                "arquivo": guardado.nome_download_individual(nvr_snap, backup),
                "tamanho": None,
                "origem": "maquina",
            }
    raise HTTPException(status_code=404, detail="Este equipamento não tem backup disponível no servidor.")


@painel_router.get("/api/v1/backup-individual/{equipamento_id}")
def baixar_backup_individual(equipamento_id: UUID, e: int = 0, t: Optional[str] = None,
                             db: Session = Depends(get_db)):
    """Download individual pelo link assinado, extraindo os arquivos do equipamento do ZIP mais recente da máquina."""
    if not guardado.link_individual_valido(str(equipamento_id), e, t or ""):
        raise HTTPException(status_code=403, detail="Link expirado ou inválido. Gere outro no painel.")
    nvr = guardado.obter_equipamento(db, equipamento_id)
    if not nvr or not nvr.machine:
        raise HTTPException(status_code=404, detail="Backup individual não encontrado.")
    machine_snap, nvr_snap = guardado.snapshot_para_busca(nvr.machine, nvr)
    candidatos = guardado.listar_candidatos_backup_individual(db, nvr.machine, nvr)
    encerrar_transacao(db)

    achado = guardado.encontrar_backup_individual_em_candidatos(candidatos, machine_snap, nvr_snap)
    if achado is None:
        raise HTTPException(status_code=404, detail="Backup individual não encontrado.")
    backup, zip_path, _entradas = achado
    try:
        tmp, nome = guardado.extrair_zip_equipamento(machine_snap, nvr_snap, backup, zip_path)
    except guardado.ErroEnvio as err:
        raise HTTPException(status_code=err.status, detail=err.mensagem)
    return StreamingResponse(
        iter_file(tmp),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{nome}"'},
    )
