"""E-mail diário das notificações (services/notificacoes.py): os avisos vão para a fila (NotificacaoEmailFila) em vez
de sair na hora, e às 7h de Brasília cada destinatário recebe um e-mail só, com os avisos que ele recebe (tipo e
máquina) e, desde 17/12/2026, o relatório das últimas 24 h em PDF (as máquinas que ele vê), todo dia, mesmo sem
avisos. SQLite em memória, como tests/test_destinatarios_notificacao.py."""
import os
import sys
import uuid
from datetime import datetime, timedelta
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
from models import Conta, Machine, NotificacaoEmailFila, NotificacaoEmailReenvio, Setting, Usuario, UsuarioMaquina
from schemas import MinhasNotificacoes
from services import notificacoes as servico

_TABELAS = [Base.metadata.tables[n] for n in ("contas", "clients", "usuarios", "usuario_maquinas", "notificacoes_email_fila",
                                                   "notificacoes_email_reenvio", "settings")]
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
    db.query(Setting).filter(Setting.key == servico.CHAVE_RELATORIO_DIARIO).delete()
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


RELATORIOS = []  # (conta, escopo) de cada PDF de 24 h pedido; o PDF de verdade é testado em test_relatorio_periodo.py


def _relatorio_falso(db, conta, escopo, agora):
    RELATORIOS.append((conta.id, escopo))
    return b"%PDF-falso", "Relatorio_24h.pdf", "Em anexo, o relatório das últimas 24 horas (2 máquina(s))."


def _resumo(db, agora, smtp_ok=True):
    enviados = []
    with patch.object(servico, "_smtp_config", return_value=_SMTP), \
         patch.object(servico, "_relatorio_24h", side_effect=_relatorio_falso), \
         patch.object(servico, "_smtp_send", side_effect=lambda msg, cfg, para: enviados.append((msg, list(para))) or smtp_ok):
        total = servico.enviar_resumo_diario(db, agora)
    return total, enviados


def _anexos(msg):
    return [(p.get_filename(), p.get_content()) for p in msg.iter_attachments()]


def _ja_mandou_ate(db, corte):
    """Como se o relatório de `corte` já tivesse saído (a primeira rodada só marca o horário, sem mandar)."""
    db.merge(Setting(key=servico.CHAVE_RELATORIO_DIARIO, value=corte.strftime("%Y-%m-%dT%H:%M:%S")))
    db.commit()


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
    por_pessoa = {tuple(para): msg for msg, para in enviados}
    # O contato recebe o aviso; quem só escolheu ONU recebe só o relatório do dia
    assert total == 2 and "Câmera tarde" in por_pessoa[("contato@x.com",)].get_body(("plain",)).get_content()
    assert "Nenhum aviso" in por_pessoa[("so-olt@x.com",)].get_body(("plain",)).get_content()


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


def test_relatorio_de_24h_todo_dia_mesmo_sem_avisos():
    db, conta, (m1, m2) = _cenario()
    RELATORIOS.clear()
    # Primeira rodada depois da publicação (sem a Setting): só marca o horário, não manda nada no meio do dia
    assert _resumo(db, datetime(2026, 12, 16, 18, 0)) == (0, [])
    # Às 7h do dia seguinte: sem avisos, quem recebe as notificações por e-mail ganha o relatório
    total, enviados = _resumo(db, datetime(2026, 12, 17, 10, 1))
    assert total == 1
    msg, para = enviados[0]
    assert sorted(para) == ["contato@x.com", "so-olt@x.com"]  # mesmas máquinas (todas) e mesmos avisos (nenhum)
    assert "nenhum aviso" in msg["Subject"] and "Em anexo, o relatório" in msg.get_body(("plain",)).get_content()
    assert _anexos(msg) == [("Relatorio_24h.pdf", b"%PDF-falso")]
    assert RELATORIOS == [(conta.id, None)]
    # Uma vez por dia
    assert _resumo(db, datetime(2026, 12, 17, 15, 0)) == (0, [])


def test_relatorio_so_com_as_maquinas_que_a_pessoa_ve():
    db, conta, (m1, m2) = _cenario()
    restrito = Usuario(id=uuid.uuid4(), conta_id=conta.id, nome="r", email="restrito@x.com", senha_hash="x",
                       papel="VISUALIZADOR", ativo=True, notif_email=True, notif_tipos=None)
    db.add(restrito)
    db.add(UsuarioMaquina(usuario_id=restrito.id, machine_id=m2.id))
    db.commit()
    _ja_mandou_ate(db, datetime(2026, 12, 16, 10, 0))
    RELATORIOS.clear()
    total, enviados = _resumo(db, datetime(2026, 12, 17, 10, 0))
    por_pessoa = {tuple(sorted(para)): msg for msg, para in enviados}
    assert total == 2 and set(por_pessoa) == {("contato@x.com", "so-olt@x.com"), ("restrito@x.com",)}
    assert sorted(RELATORIOS, key=str) == sorted([(conta.id, None), (conta.id, frozenset({m2.id}))], key=str)


def test_conta_vencida_nao_recebe_o_relatorio():
    db, conta, _ = _cenario()
    conta.expira_em = datetime(2026, 12, 1)
    db.commit()
    _ja_mandou_ate(db, datetime(2026, 12, 16, 10, 0))
    assert _resumo(db, datetime(2026, 12, 17, 10, 0)) == (0, [])


def test_reenvio_guarda_o_relatorio_anexado():
    db, conta, (m1, _) = _cenario()
    _ja_mandou_ate(db, datetime(2026, 12, 16, 10, 0))
    _resumo(db, datetime(2026, 12, 17, 10, 0), smtp_ok=False)
    assert db.query(NotificacaoEmailReenvio).one().anexo == b"%PDF-falso"
    total, tentados = _resumo(db, datetime(2026, 12, 17, 11, 0), smtp_ok=True)
    assert total == 1 and _anexos(tentados[0][0]) == [("Relatorio_24h.pdf", b"%PDF-falso")]
