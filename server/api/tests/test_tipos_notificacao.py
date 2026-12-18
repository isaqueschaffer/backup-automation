"""Tipos de notificação disponíveis na conta (services/notificacoes.tipos_disponiveis e GET
/notificacoes/tipos-disponiveis): a aba Notificações só mostra os tipos dos equipamentos cadastrados; o super admin
vê todos."""
import os
import sys
import uuid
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
from database import Base, SessionLocal, engine
from models import Conta, Machine, NVR
from routers.notificacoes import listar_tipos_disponiveis
from services.notificacoes import TODOS_OS_TIPOS, tipos_disponiveis


@pytest.fixture()
def db():
    for tabela in Base.metadata.tables.values():
        for coluna in tabela.columns:
            if isinstance(coluna.type, ARRAY):
                coluna.type = JSON()
    Base.metadata.create_all(bind=engine)
    sessao = SessionLocal()
    yield sessao
    sessao.close()


def _conta(db):
    conta = Conta(id=uuid.uuid4(), nome=f"Conta {uuid.uuid4().hex[:6]}", tipo="INTEGRADOR")
    db.add(conta)
    db.commit()
    return conta


def _maquina(db, conta, agente="WINDOWS", active=True):
    mid = uuid.uuid4()
    m = Machine(id=mid, conta_id=conta.id, name=f"M {mid.hex[:4]}", api_key_hash=mid.hex, api_key_prefix="sk_t",
                active=active, agente_tipo=agente)
    db.add(m)
    db.commit()
    return m


def _equipamento(db, m, tipo, active=True, **extra):
    db.add(NVR(id=uuid.uuid4(), machine_id=m.id, tipo=tipo, name=tipo, ip="10.0.0.1", username="u", password="x",
               active=active, config_extra=extra or None))
    db.commit()


def _ctx(conta, papel="ADMIN"):
    return Contexto(usuario_id=uuid.uuid4(), nome="U", email="u@x.com", papel=papel, conta_id=conta.id, conta=conta,
                    somente_leitura=False)


def test_conta_sem_maquina_so_tem_personalizada(db):
    assert tipos_disponiveis(db, _conta(db).id) == ["PERSONALIZADA"]


def test_tipos_seguem_os_equipamentos_cadastrados(db):
    conta = _conta(db)
    m = _maquina(db, conta)
    _equipamento(db, m, "NVR")
    assert tipos_disponiveis(db, conta.id) == ["BACKUP_FALHOU", "AGENTE_OFFLINE", "DISCO_SERVIDOR", "CAMERA_OFFLINE",
                                               "PERSONALIZADA"]
    _equipamento(db, m, "OLT", fabricante_olt="vsol")      # VSOL: ONU e sinal, sem licença da UNM2000
    _equipamento(db, m, "PABX")
    _equipamento(db, m, "ANTENA", active=False)            # inativo não conta
    tipos = tipos_disponiveis(db, conta.id)
    assert {"ONU_OFFLINE", "SINAL_OPTICO", "PABX", "PABX_RAMAL"} <= set(tipos)
    assert "LICENCA_UNM2000" not in tipos and "ANTENA_OFFLINE" not in tipos and "ALARME" not in tipos
    _equipamento(db, m, "OLT", fabricante_olt="unm2000")
    _equipamento(db, m, "DEFENSE")
    tipos = tipos_disponiveis(db, conta.id)
    assert "LICENCA_UNM2000" in tipos and "ALARME" in tipos
    assert tipos == [t for t in TODOS_OS_TIPOS if t in tipos]  # na ordem da tela


def test_so_mikrotik_nao_tem_disco_do_servidor(db):
    conta = _conta(db)
    _maquina(db, conta, agente="MIKROTIK")
    _maquina(db, conta, agente="WINDOWS", active=False)   # máquina inativa não conta
    assert tipos_disponiveis(db, conta.id) == ["BACKUP_FALHOU", "AGENTE_OFFLINE", "PERSONALIZADA"]


def test_rota_super_admin_ve_todos(db):
    conta = _conta(db)
    assert listar_tipos_disponiveis(db=db, ctx=_ctx(conta)) == {"todos": False, "tipos": ["PERSONALIZADA"]}
    assert listar_tipos_disponiveis(db=db, ctx=_ctx(conta, "SUPER_ADMIN")) == {"todos": True, "tipos": list(TODOS_OS_TIPOS)}
