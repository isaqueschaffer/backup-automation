"""Backup completo guardado no servidor (11/12/2026): envio em partes que retoma, conferência do SHA-256, troca do
arquivo anterior e link assinado. Caso real: backups do Digifort de 2 a 8 GB que passavam do limite de 1 GB do envio
comum. SQLite em memória e pasta temporária."""
import asyncio
import hashlib
import time
import uuid
from datetime import datetime

import pytest
from fastapi import HTTPException
from sqlalchemy import JSON
from sqlalchemy.dialects.postgresql import ARRAY

from config import settings
from database import Base, SessionLocal, engine
from models import Conta, Customer, Machine, NVR
from routers import backup_guardado as rotas
from routers.agent import equipamento_para_agente
from services import backup_guardado as guardado
from services.crypto_service import encrypt

DADOS = b"0123456789" * 1000   # 10 kB
SHA = hashlib.sha256(DADOS).hexdigest()


@pytest.fixture()
def cenario(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "BACKUP_STORAGE_PATH", str(tmp_path))
    tabelas = [Base.metadata.tables[n] for n in ("contas", "client_groups", "clients", "nvrs", "nvr_cameras")]
    for tabela in tabelas:
        for coluna in tabela.columns:
            if isinstance(coluna.type, ARRAY):
                coluna.type = JSON()
    Base.metadata.create_all(bind=engine, tables=tabelas)
    db = SessionLocal()
    for modelo in (NVR, Machine, Customer, Conta):
        db.query(modelo).delete()
    conta = Conta(id=uuid.uuid4(), nome="Conta", tipo="INTEGRADOR")
    cliente = Customer(id=uuid.uuid4(), conta_id=conta.id, name="Quinta", backup_hour=2, backup_minute=0, email_to=[])
    mid = uuid.uuid4()
    maquina = Machine(id=mid, conta_id=conta.id, name="SERVER CFTV 4", api_key_hash=mid.hex, api_key_prefix="sk",
                      backup_hour=2, backup_minute=0, active=True, customer_id=cliente.id, email_to=[],
                      created_at=datetime.utcnow())
    nvr = NVR(id=uuid.uuid4(), machine_id=mid, tipo="DIGIFORT", name="CFTV 4", ip="127.0.0.1", username="a",
              password=encrypt("x"), active=True, backup_sob_demanda=True)
    db.add_all([conta, cliente, maquina, nvr])
    db.commit()
    yield db, maquina, nvr
    db.close()


def test_envio_em_partes_retoma_e_guarda(cenario):
    db, maquina, nvr = cenario
    r = guardado.iniciar_envio(maquina, nvr, "CFTV 4.zip", len(DADOS), SHA)
    assert r["recebido"] == 0
    parcial, total = guardado.caminho_parcial(maquina, nvr, r["envio_id"], 0)
    parcial.write_bytes(DADOS[:4000])   # a conexão caiu depois de 4000 bytes

    retomado = guardado.iniciar_envio(maquina, nvr, "CFTV 4.zip", len(DADOS), SHA)
    assert retomado == {"envio_id": r["envio_id"], "recebido": 4000}
    with pytest.raises(guardado.ErroEnvio) as fora:
        guardado.caminho_parcial(maquina, nvr, r["envio_id"], 0)   # parte repetida
    assert (fora.value.status, fora.value.recebido) == (409, 4000)

    with open(parcial, "ab") as f:
        f.write(DADOS[4000:])
    fim = guardado.concluir_envio(maquina, nvr, r["envio_id"])
    assert fim["tamanho"] == len(DADOS)
    caminho = guardado.arquivo_guardado(maquina, nvr)
    assert caminho.read_bytes() == DADOS and caminho.name == "CFTV_4.zip"
    assert nvr.backup_guardado["sha256"] == SHA and nvr.backup_guardado_envio is None
    assert caminho.parent.parent.name == guardado.PASTA


def test_novo_backup_substitui_o_anterior(cenario):
    db, maquina, nvr = cenario
    for conteudo, nome in ((DADOS, "velho.zip"), (DADOS[::-1], "novo.zip")):
        r = guardado.iniciar_envio(maquina, nvr, nome, len(conteudo), hashlib.sha256(conteudo).hexdigest())
        guardado.caminho_parcial(maquina, nvr, r["envio_id"], 0)[0].write_bytes(conteudo)
        guardado.concluir_envio(maquina, nvr, r["envio_id"])
    pasta = guardado.pasta_do_equipamento(maquina, nvr)
    assert [p.name for p in pasta.iterdir()] == ["novo.zip"]


def test_sha_errado_descarta_o_envio(cenario):
    db, maquina, nvr = cenario
    r = guardado.iniciar_envio(maquina, nvr, "x.zip", len(DADOS), SHA)
    guardado.caminho_parcial(maquina, nvr, r["envio_id"], 0)[0].write_bytes(b"x" * len(DADOS))
    with pytest.raises(guardado.ErroEnvio) as erro:
        guardado.concluir_envio(maquina, nvr, r["envio_id"])
    assert erro.value.status == 422
    assert nvr.backup_guardado is None and nvr.backup_guardado_envio is None
    assert not list(guardado.pasta_do_equipamento(maquina, nvr).iterdir())


def test_incompleto_nao_conclui(cenario):
    db, maquina, nvr = cenario
    r = guardado.iniciar_envio(maquina, nvr, "x.zip", len(DADOS), SHA)
    guardado.caminho_parcial(maquina, nvr, r["envio_id"], 0)[0].write_bytes(DADOS[:10])
    with pytest.raises(guardado.ErroEnvio) as erro:
        guardado.concluir_envio(maquina, nvr, r["envio_id"])
    assert (erro.value.status, erro.value.recebido) == (409, 10)


def test_sem_espaco_recusa(cenario, monkeypatch):
    db, maquina, nvr = cenario
    monkeypatch.setattr(guardado.shutil, "disk_usage", lambda p: type("U", (), {"free": 1024})())
    with pytest.raises(guardado.ErroEnvio) as erro:
        guardado.iniciar_envio(maquina, nvr, "x.zip", len(DADOS), SHA)
    assert erro.value.status == 507


@pytest.fixture()
def mesma_thread(monkeypatch):
    """SQLite em memória não aceita a sessão em outra thread: a rota roda o trecho do banco direto."""
    import starlette.concurrency

    async def direto(func, *args, **kwargs):
        return func(*args, **kwargs)
    monkeypatch.setattr(starlette.concurrency, "run_in_threadpool", direto)


class _Pedido:
    def __init__(self, partes):
        self.partes = partes

    async def stream(self):
        for p in self.partes:
            yield p


def test_rotas_do_agente_gravam_em_partes(cenario, mesma_thread):
    db, maquina, nvr = cenario
    inicio = rotas.iniciar_envio(nvr.id, rotas.InicioEnvio(nome="b.zip", tamanho=len(DADOS), sha256=SHA),
                                 machine=maquina, db=db)
    envio = inicio["envio_id"]
    r1 = asyncio.run(rotas.enviar_parte(nvr.id, envio, _Pedido([DADOS[:3000], DADOS[3000:6000]]), inicio=0,
                                        machine=maquina, db=db))
    assert r1 == {"recebido": 6000}
    fora = asyncio.run(rotas.enviar_parte(nvr.id, envio, _Pedido([DADOS[6000:]]), inicio=0, machine=maquina, db=db))
    assert fora.status_code == 409
    db2 = SessionLocal()
    asyncio.run(rotas.enviar_parte(nvr.id, envio, _Pedido([DADOS[6000:]]), inicio=6000, machine=maquina, db=db2))
    db3 = SessionLocal()
    assert rotas.concluir_envio(nvr.id, envio, machine=maquina, db=db3)["tamanho"] == len(DADOS)
    db3.refresh(db3.get(NVR, nvr.id))
    assert db3.get(NVR, nvr.id).backup_guardado["sha256"] == SHA


def test_parte_alem_do_tamanho_e_recusada(cenario, mesma_thread):
    db, maquina, nvr = cenario
    inicio = rotas.iniciar_envio(nvr.id, rotas.InicioEnvio(nome="b.zip", tamanho=100, sha256=SHA),
                                 machine=maquina, db=db)
    with pytest.raises(HTTPException) as erro:
        asyncio.run(rotas.enviar_parte(nvr.id, inicio["envio_id"], _Pedido([b"x" * 200]), inicio=0,
                                       machine=maquina, db=db))
    assert erro.value.status_code == 413
    parcial = guardado.pasta_do_equipamento(maquina, nvr) / f".{inicio['envio_id']}.parcial"
    assert parcial.stat().st_size == 0


def test_link_assinado(cenario):
    db, maquina, nvr = cenario
    caminho, expira = guardado.link_download(str(nvr.id))
    t = caminho.split("t=")[1]
    assert guardado.link_valido(str(nvr.id), expira, t)
    assert not guardado.link_valido(str(uuid.uuid4()), expira, t)        # outro equipamento
    assert not guardado.link_valido(str(nvr.id), int(time.time()) - 1, guardado.assinatura_download(
        str(nvr.id), int(time.time()) - 1))                                  # expirado
    with pytest.raises(HTTPException) as erro:
        rotas.baixar_backup_guardado(nvr.id, e=expira, t="errada", db=db)
    assert erro.value.status_code == 403


def test_agente_recebe_a_opcao_e_a_data_do_guardado(cenario):
    db, maquina, nvr = cenario
    eq = equipamento_para_agente(maquina, nvr)
    assert eq.backup_sob_demanda is True and eq.backup_guardado_em is None
    nvr.backup_guardado = {"arquivo": "a.zip", "tamanho": 1, "sha256": SHA, "recebido_em": "2026-12-11T10:00:00"}
    assert equipamento_para_agente(maquina, nvr).backup_guardado_em == datetime(2026, 12, 11, 10, 0)
