"""Galeria: a lista de câmeras sai sem as fotos (incluir_imagens=false, aviso_foto=false) e diz só se cada câmera
tem foto; a foto de um canal sai em GET .../cameras/{canal}/imagem. SQLite em memória, como test_discos_gravador."""
import os
import sys
import uuid
from datetime import datetime
from pathlib import Path

API_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(API_DIR))

os.environ["SECRET_KEY"] = "test_secret_key_1234567890123456789012"
os.environ["FERNET_KEY"] = "dGVzdF9mZXJuZXRfa2V5XzMyX2J5dGVzX2xvbmdfISE="
os.environ["DATABASE_URL"] = "sqlite:///:memory:"
os.environ.setdefault("ADMIN_PASSWORD", "senha_de_teste")

import pytest
from sqlalchemy import JSON
from sqlalchemy.dialects.postgresql import ARRAY

from auth import Contexto
from database import Base, engine, SessionLocal
from models import Conta, Machine, NVR, NVRCamera
from routers import equipamentos as rotas


@pytest.fixture()
def cenario():
    for tabela in Base.metadata.tables.values():
        for coluna in tabela.columns:
            if isinstance(coluna.type, ARRAY):
                coluna.type = JSON()
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    conta = Conta(id=uuid.uuid4(), nome="Conta", tipo="INTEGRADOR")
    mid = uuid.uuid4()
    m = Machine(id=mid, conta_id=conta.id, name="Servidor", api_key_hash=mid.hex, api_key_prefix="sk_t", active=True)
    nvr = NVR(id=uuid.uuid4(), machine_id=mid, tipo="NVR", name="NVR 01", ip="10.0.0.1", username="u", password="x",
              active=True)
    db.add_all([conta, m, nvr])
    db.add_all([
        NVRCamera(id=uuid.uuid4(), nvr_id=nvr.id, canal=1, nome="Portaria", perfect_image_base64="UkVG",
                  night_image_base64="Tk9JVEU=", night_image_date=datetime(2026, 12, 17, 3, 0)),
        NVRCamera(id=uuid.uuid4(), nvr_id=nvr.id, canal=2, nome="Garagem"),
    ])
    db.commit()
    ctx = Contexto(usuario_id=None, nome="a", email=None, papel="ADMIN", conta_id=conta.id, conta=None,
                   somente_leitura=False)
    yield db, ctx, mid, nvr.id
    db.close()


def test_galeria_lista_sem_fotos_e_diz_quem_tem(cenario):
    db, ctx, mid, nid = cenario
    cams = rotas.get_nvr_cameras(mid, nid, incluir_imagens=False, aviso_foto=False, db=db, ctx=ctx)
    c1, c2 = cams
    assert c1["perfect_image_base64"] is None and c1["night_image_base64"] is None
    assert c1["tem_imagem_referencia"] and c1["tem_imagem_noite"]
    assert c1["captura_status"] == "OK"  # sem a foto na resposta, o status da noite continua certo
    assert not c2["tem_imagem_referencia"] and not c2["tem_imagem_noite"]


def test_mcp_continua_com_o_aviso_e_lista_completa_com_as_fotos(cenario):
    db, ctx, mid, nid = cenario
    mcp = rotas.get_nvr_cameras(mid, nid, incluir_imagens=False, db=db, ctx=ctx)
    assert mcp[0]["perfect_image_base64"].startswith("[tem imagem")
    completa = rotas.get_nvr_cameras(mid, nid, db=db, ctx=ctx)
    assert completa[0]["perfect_image_base64"] == "UkVG" and completa[0]["tem_imagem_referencia"]
    assert completa[1]["tem_imagem_referencia"] is False


def test_foto_de_um_canal(cenario):
    db, ctx, mid, nid = cenario
    resp = rotas.ver_imagem_camera(mid, nid, 1, tipo="as_duas", db=db, ctx=ctx)
    assert resp["perfect_image_base64"] == "UkVG" and resp["night_image_base64"] == "Tk9JVEU="
