"""E-mail diário das notificações (services/notificacoes.py): os avisos vão para a fila (NotificacaoEmailFila) em vez
de sair na hora, e às 7h de Brasília cada destinatário recebe um e-mail só, com os avisos que ele recebe (tipo e
máquina). SQLite em memória, como tests/test_destinatarios_notificacao.py."""
import os
import sys
import uuid
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

API_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(API_DIR))

os.environ["SECRET_KEY"] = "test_secret_key_1234567890123456789012"
os.environ["FERNET_KEY"] = "dGVzdF9mZXJuZXRfa2V5XzMyX2J5dGVzX2xvbmdfISE="  # 32 bytes válidos
os.environ["DATABASE_URL"] = "sqlite:///:memory:"
os.environ.setdefault("ADMIN_PASSWORD", "senha_de_teste")

import pytest
from sqlalchemy import JSON
from sqlalchemy.dialects.postgresql import ARRAY

from database import Base, engine, SessionLocal
from models import Conta, Machine, NotificacaoEmailFila, NotificacaoEmailReenvio, Usuario, UsuarioMaquina
from schemas import MinhasNotificacoes
from services import notificacoes as servico

_TABELAS = [Base.metadata.tables[n] for n in ("contas", "clients", "usuarios", "usuario_maquinas", "notificacoes_email_fila",
                                                   "notificacoes_email_reenvio")]
_SMTP = {"server": "x", "port": 25, "email": "envio@x.com", "password": None}


def _db():
    for tabela in _TABELAS:
        for coluna in tabela.columns:
            if isinstance(coluna.type, ARRAY):
                coluna.type = JSON()
    Base.metadata.create_all(bind=engine, tables=_TABELAS)
    db = SessionLocal()
    for modelo in (NotificacaoEmailReenvio, NotificacaoEmailFila, UsuarioMaquina, Usuario, Machine, Conta):  # banco em memória compartilhado
        db.query(modelo).delete()
    db.commit()
    return db


def _cenario():
    db = _db()
    conta = Conta(id=uuid.uuid4(), nome=f"Conta {uuid.uuid4().hex[:6]}", tipo="INTEGRADOR", email_contato="contato@x.com")
    db.add(conta)
    maquinas = []
    for nome in ("M1", "M2"):
        mid = uuid.uuid4()
        maquinas.append(Machine(id=mid, conta_id=conta.id, name=nome, api_key_hash=mid.hex, api_key_prefix="sk_t",
                                backup_hour=2, backup_minute=0, active=True))
    db.add_all(maquinas)
    db.add(Usuario(id=uuid.uuid4(), conta_id=conta.id, nome="olt", email="so-olt@x.com", senha_hash="x",
                   papel="VISUALIZADOR", ativo=True, notif_email=True, notif_tipos=["ONU_OFFLINE"]))
    db.commit()
    return db, conta, maquinas


def _enfileirar(db, conta, assunto, tipo, machine_id, quando):
    with patch.object(servico, "_smtp_config", return_value=_SMTP):
        assert servico._enviar_email(db, conta, assunto, f"texto {assunto}", f"<p>{assunto}</p>", "teste", tipo, machine_id)
    db.flush()
    item = db.query(NotificacaoEmailFila).filter_by(assunto=assunto).one()
    item.criado_em = quando
    db.commit()


def _resumo(db, agora, smtp_ok=True):
    enviados = []
    with patch.object(servico, "_smtp_config", return_value=_SMTP), \
         patch.object(servico, "_smtp_send", side_effect=lambda msg, cfg, para: enviados.append((msg, list(para))) or smtp_ok):
        total = servico.enviar_resumo_diario(db, agora)
    return total, enviados


def test_corte_e_as_7h_de_brasilia():
    assert servico.corte_do_resumo(datetime(2026, 12, 16, 10, 0)) == datetime(2026, 12, 16, 10, 0)
    assert servico.corte_do_resumo(datetime(2026, 12, 16, 9, 59)) == datetime(2026, 12, 15, 10, 0)
    assert servico.corte_do_resumo(datetime(2026, 12, 16, 23, 0)) == datetime(2026, 12, 16, 10, 0)


def test_nao_envia_na_hora_e_junta_tudo_num_email_por_pessoa():
    db, conta, (m1, _) = _cenario()
    _enfileirar(db, conta, "Câmera A offline", "CAMERA_OFFLINE", m1.id, datetime(2026, 12, 15, 14, 0))
    _enfileirar(db, conta, "Câmera B offline", "CAMERA_OFFLINE", m1.id, datetime(2026, 12, 15, 18, 0))
    _enfileirar(db, conta, "ONU X offline", "ONU_OFFLINE", m1.id, datetime(2026, 12, 16, 2, 0))

    # Antes das 7h de Brasília: nada sai
    assert _resumo(db, datetime(2026, 12, 16, 9, 30)) == (0, [])

    total, enviados = _resumo(db, datetime(2026, 12, 16, 10, 5))
    por_pessoa = {tuple(para): msg for msg, para in enviados}
    assert total == 2
    contato = por_pessoa[("contato@x.com",)]
    corpo = contato.get_body(("plain",)).get_content()
    assert "3 aviso(s)" in contato["Subject"]
    assert "Câmera A offline" in corpo and "Câmera B offline" in corpo and "ONU X offline" in corpo
    so_olt = por_pessoa[("so-olt@x.com",)].get_body(("plain",)).get_content()
    assert "ONU X offline" in so_olt and "Câmera" not in so_olt  # só o tipo que ele escolheu

    # Uma vez por dia: a rodada seguinte não manda de novo
    assert _resumo(db, datetime(2026, 12, 16, 10, 20)) == (0, [])
    assert db.query(NotificacaoEmailFila).filter(NotificacaoEmailFila.enviado_em.is_(None)).count() == 0


def test_aviso_depois_das_7h_fica_para_o_dia_seguinte():
    db, conta, (m1, _) = _cenario()
    _enfileirar(db, conta, "Câmera tarde", "CAMERA_OFFLINE", m1.id, datetime(2026, 12, 16, 15, 0))
    assert _resumo(db, datetime(2026, 12, 16, 20, 0)) == (0, [])
    total, enviados = _resumo(db, datetime(2026, 12, 17, 10, 0))
    assert total == 1 and "Câmera tarde" in enviados[0][0].get_body(("plain",)).get_content()


def test_sem_smtp_nao_enfileira():
    db, conta, (m1, _) = _cenario()
    with patch.object(servico, "_smtp_config", return_value=None):
        assert servico._enviar_email(db, conta, "x", "x", "<p>x</p>", "teste", "ALARME", m1.id) is False
    assert db.query(NotificacaoEmailFila).count() == 0


def test_minhas_notificacoes_exige_um_tipo_ou_todos():
    assert MinhasNotificacoes(notif_email=True, notif_tipos=None).notif_tipos is None
    assert MinhasNotificacoes(notif_email=True, notif_tipos=["ALARME", "ALARME"]).notif_tipos == ["ALARME"]
    with pytest.raises(ValueError):
        MinhasNotificacoes(notif_email=True, notif_tipos=[])
    with pytest.raises(ValueError):
        MinhasNotificacoes(notif_email=True, notif_tipos=["INVENTADO"])


def test_smtp_falhou_tenta_de_novo_1h_depois_mais_2_vezes():
    db, conta, (m1, _) = _cenario()
    _enfileirar(db, conta, "Câmera A offline", "CAMERA_OFFLINE", m1.id, datetime(2026, 12, 15, 14, 0))
    sete = datetime(2026, 12, 16, 10, 0)
    total, tentados = _resumo(db, sete, smtp_ok=False)
    assert total == 0 and len(tentados) == 1  # só o contato recebe CAMERA_OFFLINE
    assert db.query(NotificacaoEmailReenvio).one().tentativas_feitas == 1

    # Antes de 1 h não tenta de novo
    assert _resumo(db, datetime(2026, 12, 16, 10, 45), smtp_ok=False) == (0, [])
    # 2ª tentativa (1 h depois), falha de novo
    total, tentados = _resumo(db, datetime(2026, 12, 16, 11, 0), smtp_ok=False)
    assert total == 0 and len(tentados) == 1
    assert db.query(NotificacaoEmailReenvio).one().tentativas_feitas == 2
    # 3ª e última, falha: desiste
    total, tentados = _resumo(db, datetime(2026, 12, 16, 12, 0), smtp_ok=False)
    assert len(tentados) == 1 and db.query(NotificacaoEmailReenvio).count() == 0
    assert _resumo(db, datetime(2026, 12, 16, 13, 0), smtp_ok=False) == (0, [])


def test_reenvio_que_da_certo_sai_da_fila():
    db, conta, (m1, _) = _cenario()
    _enfileirar(db, conta, "Câmera A offline", "CAMERA_OFFLINE", m1.id, datetime(2026, 12, 15, 14, 0))
    _resumo(db, datetime(2026, 12, 16, 10, 0), smtp_ok=False)
    total, tentados = _resumo(db, datetime(2026, 12, 16, 11, 0), smtp_ok=True)
    assert total == 1 and tentados[0][1] == ["contato@x.com"]
    assert "Câmera A offline" in tentados[0][0].get_body(("plain",)).get_content()
    assert db.query(NotificacaoEmailReenvio).count() == 0
