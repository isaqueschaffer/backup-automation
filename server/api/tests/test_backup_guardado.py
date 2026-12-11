"""Backup completo guardado no servidor (11/12/2026): envio em partes que retoma, conferência do SHA-256, troca do
arquivo anterior e link assinado. Caso real: backups do Digifort de 2 a 8 GB que passavam do limite de 1 GB do envio
comum. SQLite em memória e pasta temporária."""
import asyncio
import hashlib
import io
import time
import uuid
import zipfile
from datetime import datetime

import pytest
import pyzipper
from fastapi import HTTPException
from sqlalchemy import JSON
from sqlalchemy.dialects.postgresql import ARRAY

from auth import Contexto
from config import settings
from database import Base, SessionLocal, engine
from models import AgentLog, Backup, Conta, Customer, Machine, NVR
from routers import backup_guardado as rotas
from routers.agent import equipamento_para_agente
from routers.customers import create_customer, update_customer
from routers.equipamentos import create_equipamento, list_equipamentos, update_equipamento
from schemas import CustomerCreate, CustomerUpdate, NVRCreate, NVRResponse, NVRUpdate
from services import backup_guardado as guardado
from services.crypto_service import encrypt
from services.storage_service import get_backup_dir

DADOS = b"0123456789" * 1000   # 10 kB
SHA = hashlib.sha256(DADOS).hexdigest()


@pytest.fixture()
def cenario(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "BACKUP_STORAGE_PATH", str(tmp_path))
    tabelas = [Base.metadata.tables[n] for n in (
        "contas", "client_groups", "clients", "nvrs", "nvr_cameras", "customer_backup_runs", "backups", "agent_logs",
    )]
    for tabela in tabelas:
        for coluna in tabela.columns:
            if isinstance(coluna.type, ARRAY):
                coluna.type = JSON()
    Base.metadata.create_all(bind=engine, tables=tabelas)
    db = SessionLocal()
    for modelo in (AgentLog, Backup, NVR, Machine, Customer, Conta):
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


def _ctx_da_conta(conta: Conta) -> Contexto:
    return Contexto(
        usuario_id=None, nome="Admin", email="admin@teste.local",
        papel="ADMIN", conta_id=conta.id, conta=conta, somente_leitura=False,
    )


async def _ler_streaming(resp) -> bytes:
    partes = []
    async for chunk in resp.body_iterator:
        partes.append(chunk if isinstance(chunk, bytes) else chunk.encode())
    return b"".join(partes)


def test_cliente_sob_demanda_heranca_e_trava_no_put(cenario):
    db, maquina, nvr = cenario
    conta = db.get(Conta, maquina.conta_id)
    ctx = _ctx_da_conta(conta)

    # CRUD de Customer.backup_sob_demanda
    criado = create_customer(CustomerCreate(name="Cliente Sob Demanda", backup_sob_demanda=True), db=db, ctx=ctx)
    assert criado.backup_sob_demanda is True
    atualizado = update_customer(criado.id, CustomerUpdate(backup_sob_demanda=False), db=db, ctx=ctx)
    assert atualizado.backup_sob_demanda is False

    # Cliente da máquina ativado -> equipamento comum NVR (sem DIGIFORT/segredos) e câmera
    cliente = maquina.customer
    cliente.backup_sob_demanda = True
    nvr_comum = create_equipamento(
        maquina.id,
        NVRCreate(tipo="NVR", name="NVR Portaria", ip="10.0.0.10", username="a", password="x", backup_sob_demanda=False),
        db=db, ctx=ctx,
    )
    cam = create_equipamento(
        maquina.id,
        NVRCreate(tipo="CAMERA", name="Cam Rua", ip="10.0.0.11", username="a", password="x", backup_sob_demanda=True),
        db=db, ctx=ctx,
    )
    assert cam.backup_sob_demanda is False

    # list_equipamentos e NVRResponse preenchem backup_sob_demanda_herdado mesmo para NVR comum sem segredos
    listados = {item.id: NVRResponse.model_validate(item) for item in list_equipamentos(maquina.id, tipo=None, db=db, ctx=ctx)}
    assert listados[nvr_comum.id].backup_sob_demanda_herdado is True
    assert listados[nvr_comum.id].backup_sob_demanda is False
    assert listados[cam.id].backup_sob_demanda_herdado is False

    # equipamento_para_agente herda do cliente (exceto CAMERA/ANTENA)
    assert equipamento_para_agente(maquina, nvr_comum).backup_sob_demanda is True
    assert equipamento_para_agente(maquina, cam).backup_sob_demanda is False

    # Trava HTTP 400 no PUT do equipamento tentando mudar backup_sob_demanda quando o cliente impõe
    with pytest.raises(HTTPException) as err:
        update_equipamento(maquina.id, nvr_comum.id, NVRUpdate(backup_sob_demanda=True), db=db, ctx=ctx)
    assert err.value.status_code == 400
    assert cliente.name in err.value.detail

    # Omitir ou manter o mesmo valor no PUT é permitido
    ok = update_equipamento(maquina.id, nvr_comum.id, NVRUpdate(name="NVR Portaria Novo"), db=db, ctx=ctx)
    assert ok.name == "NVR Portaria Novo"
    ok2 = update_equipamento(maquina.id, nvr_comum.id, NVRUpdate(backup_sob_demanda=False), db=db, ctx=ctx)
    assert NVRResponse.model_validate(ok2).backup_sob_demanda_herdado is True


def test_download_individual_de_zip_encriptado_e_preferencia_guardado(cenario):
    db, maquina, nvr = cenario
    conta = db.get(Conta, maquina.conta_id)
    ctx = _ctx_da_conta(conta)

    maquina.zip_password = encrypt("SenhaZip#123")
    nvr_comum = NVR(
        id=uuid.uuid4(), machine_id=maquina.id, tipo="NVR", name="NVR Entrada 1",
        ip="10.0.0.20", username="a", password=encrypt("x"), active=True, backup_sob_demanda=False,
    )
    outro_eq = NVR(
        id=uuid.uuid4(), machine_id=maquina.id, tipo="OLT", name="OLT Centro",
        ip="10.0.0.21", username="a", password=encrypt("x"), active=True, backup_sob_demanda=False,
    )
    db.add_all([nvr_comum, outro_eq])
    db.commit()

    # Cria ZIP da máquina encriptado com AES contendo backup.zip aninhado (sem senha) para os 2 equipamentos
    pasta_maq = get_backup_dir(maquina.id, maquina.name, "", "", customer=maquina.customer)
    zip_nome = "backup_SERVER_CFTV_4_11-12-2026.zip"
    zip_caminho = pasta_maq / zip_nome

    buf_nvr = io.BytesIO()
    with zipfile.ZipFile(buf_nvr, "w", compression=zipfile.ZIP_DEFLATED) as zn:
        zn.writestr("config.bin", b"CFG-NVR-BIN")
        zn.writestr("planilha.xlsx", b"XLSX-NVR")

    buf_olt = io.BytesIO()
    with zipfile.ZipFile(buf_olt, "w", compression=zipfile.ZIP_DEFLATED) as zo:
        zo.writestr("olt.conf", b"OLT-CONF")

    with pyzipper.AESZipFile(str(zip_caminho), "w", compression=pyzipper.ZIP_DEFLATED, encryption=pyzipper.WZ_AES) as zm:
        zm.setpassword(b"SenhaZip#123")
        zm.writestr("NVR/backup_nvr_NVR_Entrada_1/backup.zip", buf_nvr.getvalue())
        zm.writestr("OLT/backup_olt_OLT_Centro/backup.zip", buf_olt.getvalue())

    bk = Backup(
        id=uuid.uuid4(), machine_id=maquina.id,
        started_at=datetime(2026, 12, 11, 2, 0), finished_at=datetime(2026, 12, 11, 2, 5),
        status="OK", zip_filename=zip_nome, zip_size=zip_caminho.stat().st_size,
        created_at=datetime(2026, 12, 11, 2, 5),
    )
    db.add(bk)
    db.commit()

    # Sem guardado -> /backup/link retorna link individual da máquina
    link_resp = rotas.link_do_backup_individual(maquina.id, nvr_comum.id, db=db, ctx=ctx)
    assert link_resp["origem"] == "maquina"
    assert link_resp["tamanho"] is None
    assert link_resp["url"].startswith(f"/api/v1/backup-individual/{nvr_comum.id}?")

    # Token de backup-individual não serve para /backup-guardado e vice-versa
    exp = link_resp["expira"]
    tok_ind = link_resp["url"].split("t=")[1]
    assert not guardado.link_valido(str(nvr_comum.id), exp, tok_ind)
    with pytest.raises(HTTPException) as erro_403:
        rotas.baixar_backup_guardado(nvr_comum.id, e=exp, t=tok_ind, db=db)
    assert erro_403.value.status_code == 403

    tok_guardado = guardado.assinatura_download(str(nvr_comum.id), exp, contexto="guardado")
    with pytest.raises(HTTPException) as erro_403_ind:
        rotas.baixar_backup_individual(nvr_comum.id, e=exp, t=tok_guardado, db=db)
    assert erro_403_ind.value.status_code == 403

    # Download individual extrai só o equipamento e desempacota backup.zip aninhado
    stream_resp = rotas.baixar_backup_individual(nvr_comum.id, e=exp, t=tok_ind, db=db)
    zip_bytes = asyncio.run(_ler_streaming(stream_resp))
    with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as z_out:
        assert set(z_out.namelist()) == {"config.bin", "planilha.xlsx"}
        assert z_out.read("config.bin") == b"CFG-NVR-BIN"

    # Quando há arquivo guardado, /backup/link prefere o guardado
    r = guardado.iniciar_envio(maquina, nvr_comum, "NVR_Entrada_1.zip", len(DADOS), SHA)
    guardado.caminho_parcial(maquina, nvr_comum, r["envio_id"], 0)[0].write_bytes(DADOS)
    guardado.concluir_envio(maquina, nvr_comum, r["envio_id"])
    db.commit()

    link_pref = rotas.link_do_backup_individual(maquina.id, nvr_comum.id, db=db, ctx=ctx)
    assert link_pref["origem"] == "guardado"
    assert link_pref["tamanho"] == len(DADOS)
    assert link_pref["url"].startswith(f"/api/v1/backup-guardado/{nvr_comum.id}?")

    # Equipamento sem nenhum backup recebe 404
    eq_sem = NVR(
        id=uuid.uuid4(), machine_id=maquina.id, tipo="PABX", name="PABX Inexistente",
        ip="10.0.0.30", username="a", password=encrypt("x"), active=True,
    )
    db.add(eq_sem)
    db.commit()
    with pytest.raises(HTTPException) as erro_404:
        rotas.link_do_backup_individual(maquina.id, eq_sem.id, db=db, ctx=ctx)
    assert erro_404.value.status_code == 404


def test_envio_em_fluxo_tunel_salva_guardado(cenario, mesma_thread):
    db, maquina, nvr = cenario
    resp = asyncio.run(
        rotas.enviar_fluxo(
            nvr.id,
            _Pedido([DADOS[:4000], DADOS[4000:]]),
            nome="Digifort Tunel.zip",
            machine=maquina,
            db=db,
        )
    )
    assert resp["status"] == "ok" and resp["tamanho"] == len(DADOS)
    db.refresh(nvr)
    assert nvr.backup_guardado["sha256"] == SHA
    assert nvr.backup_guardado["arquivo"] == "Digifort_Tunel.zip"
    assert guardado.arquivo_guardado(maquina, nvr).read_bytes() == DADOS


def test_extracao_individual_protege_zip_slip_e_trata_senha_errada(cenario):
    db, maquina, nvr = cenario
    conta = db.get(Conta, maquina.conta_id)
    ctx = _ctx_da_conta(conta)

    maquina.zip_password = encrypt("SenhaCerta#1")
    nvr_comum = NVR(
        id=uuid.uuid4(), machine_id=maquina.id, tipo="NVR", name="NVR Slip",
        ip="10.0.0.40", username="a", password=encrypt("x"), active=True,
    )
    db.add(nvr_comum)
    db.commit()

    pasta_maq = get_backup_dir(maquina.id, maquina.name, "", "", customer=maquina.customer)
    zip_nome = "backup_SERVER_CFTV_4_11-12-2026.zip"
    zip_caminho = pasta_maq / zip_nome

    with pyzipper.AESZipFile(str(zip_caminho), "w", compression=pyzipper.ZIP_DEFLATED, encryption=pyzipper.WZ_AES) as zm:
        zm.setpassword(b"SenhaCerta#1")
        zm.writestr("NVR/backup_nvr_NVR_Slip/../../etc/passwd", b"malicioso")
        zm.writestr("NVR/backup_nvr_NVR_Slip/ok.bin", b"CONTEUDO-SEGURO")

    bk = Backup(
        id=uuid.uuid4(), machine_id=maquina.id,
        started_at=datetime(2026, 12, 11, 2, 0), finished_at=datetime(2026, 12, 11, 2, 5),
        status="OK", zip_filename=zip_nome, zip_size=zip_caminho.stat().st_size,
        created_at=datetime(2026, 12, 11, 2, 5),
    )
    db.add(bk)
    db.commit()

    link = rotas.link_do_backup_individual(maquina.id, nvr_comum.id, db=db, ctx=ctx)
    tok = link["url"].split("t=")[1]
    stream_resp = rotas.baixar_backup_individual(nvr_comum.id, e=link["expira"], t=tok, db=db)
    zip_bytes = asyncio.run(_ler_streaming(stream_resp))
    with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as z_out:
        assert z_out.namelist() == ["ok.bin"]

    # Senha divergente na máquina -> HTTP 422 (nunca 500)
    maquina.zip_password = encrypt("SenhaErrada#2")
    db.commit()
    with pytest.raises(HTTPException) as erro_422:
        rotas.baixar_backup_individual(nvr_comum.id, e=link["expira"], t=tok, db=db)
    assert erro_422.value.status_code == 422
