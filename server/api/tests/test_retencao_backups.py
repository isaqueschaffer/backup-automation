"""Retenção dos backups antigos (14/12/2026): apaga os ZIPs vencidos de cada máquina, guarda sempre os mais novos,
não toca em GUARDADO/ nem em imagens, entende os formatos de nome que existem no disco. SQLite em memória."""
import os
import time
import uuid
from datetime import datetime, timedelta

import pytest
from sqlalchemy import JSON
from sqlalchemy.dialects.postgresql import ARRAY

from config import settings
from database import Base, SessionLocal, engine
from models import Conta, Customer, Machine, Setting
from services import retencao_backups as ret
from services.storage_service import get_backup_dir

AGORA = datetime(2026, 12, 14, 12, 0)


@pytest.fixture()
def cenario(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "BACKUP_STORAGE_PATH", str(tmp_path))
    tabelas = [Base.metadata.tables[n] for n in ("contas", "client_groups", "clients", "settings")]
    for tabela in tabelas:
        for coluna in tabela.columns:
            if isinstance(coluna.type, ARRAY):
                coluna.type = JSON()
    Base.metadata.create_all(bind=engine, tables=tabelas)
    db = SessionLocal()
    for modelo in (Setting, Machine, Customer, Conta):
        db.query(modelo).delete()
    conta = Conta(id=uuid.uuid4(), nome="Conta", tipo="INTEGRADOR")
    cliente = Customer(id=uuid.uuid4(), conta_id=conta.id, name="Quinta", backup_hour=2, backup_minute=0, email_to=[])
    mid = uuid.uuid4()
    maquina = Machine(id=mid, conta_id=conta.id, name="SERVER", api_key_hash=mid.hex, api_key_prefix="sk",
                      backup_hour=2, backup_minute=0, active=True, customer_id=cliente.id, email_to=[],
                      created_at=datetime.utcnow())
    db.add_all([conta, cliente, maquina, Setting(key="retention_days", value="30")])
    db.commit()
    pasta = get_backup_dir(mid, maquina.name, "", "", customer=cliente)
    yield db, maquina, pasta
    db.close()


def _zip(pasta, nome, data=None):
    arq = pasta / nome
    arq.parent.mkdir(parents=True, exist_ok=True)
    arq.write_bytes(b"x" * 10)
    if data is not None:
        t = time.mktime(data.timetuple())
        os.utime(arq, (t, t))
    return arq


def _dias_atras(n):
    return (AGORA - timedelta(days=n)).strftime("%d-%m-%Y")


def test_apaga_vencidos_e_guarda_os_mais_novos(cenario):
    db, _, pasta = cenario
    novos = [_zip(pasta, f"backup_SERVER_{_dias_atras(n)}.zip") for n in range(0, 8)]
    velhos = [_zip(pasta, f"backup_SERVER_{_dias_atras(n)}.zip") for n in (40, 60)]
    sublinha = _zip(pasta, f"backup_{_dias_atras(50).replace('-', '_')}.zip")        # formato DD_MM_AAAA
    do_dia = _zip(pasta, f"{_dias_atras(45)}/BACKUP_X_{_dias_atras(45)}.zip")         # pasta do dia
    sem_data = _zip(pasta, "backup_manual.zip", AGORA - timedelta(days=90))           # vale a modificação
    guardado = _zip(pasta, "GUARDADO/CFTV_1/CFTV.zip", AGORA - timedelta(days=200))
    imagem = pasta / "CAM 01.jpg"
    imagem.write_bytes(b"jpg")

    resumo = ret.aplicar_retencao(db, AGORA)

    assert resumo["arquivos"] == 5 and resumo["dias"] == 30
    assert all(a.exists() for a in novos)
    assert not any(a.exists() for a in velhos + [sublinha, do_dia, sem_data])
    assert not do_dia.parent.exists()            # pasta do dia vazia saiu
    assert guardado.exists() and imagem.exists()


def test_guarda_minimo_por_maquina_mesmo_vencido(cenario):
    db, _, pasta = cenario
    zips = [_zip(pasta, f"backup_SERVER_{_dias_atras(100 + n)}.zip") for n in range(9)]
    ret.aplicar_retencao(db, AGORA)
    assert sum(a.exists() for a in zips) == ret.MINIMO_POR_MAQUINA
    assert all(a.exists() for a in zips[: ret.MINIMO_POR_MAQUINA])   # os mais novos ficam


@pytest.mark.parametrize("valor,esperado", [("", None), ("0", None), ("abc", None), ("3", 7), ("90", 90)])
def test_dias_de_retencao(cenario, valor, esperado):
    db, _, _ = cenario
    db.query(Setting).filter(Setting.key == "retention_days").update({"value": valor})
    db.commit()
    assert ret.dias_de_retencao(db) == esperado


def test_desligada_nao_apaga_e_contagem_nao_apaga(cenario):
    db, _, pasta = cenario
    velhos = [_zip(pasta, f"backup_SERVER_{_dias_atras(60 + n)}.zip") for n in range(10)]
    resumo = ret.aplicar_retencao(db, AGORA, apagar=False)
    assert resumo["arquivos"] == 3 and all(a.exists() for a in velhos)
    db.query(Setting).filter(Setting.key == "retention_days").update({"value": "0"})
    db.commit()
    assert ret.aplicar_retencao(db, AGORA)["arquivos"] == 0
    assert all(a.exists() for a in velhos)
