"""Abertura automática de chamados no GLPI (services/glpi_automatico.py): aprende pelo histórico, copia categoria e
técnicos, não duplica e avisa a normalização. O GLPI é simulado; o banco é SQLite em memória."""
import uuid
from datetime import datetime, timedelta
from unittest.mock import patch

import pytest

from database import Base, SessionLocal, engine
import base64

from models import AgentLog, Backup, Conta, Customer, CustomerBackupRun, Machine, Notificacao, NVR, NVRCamera
from services import glpi, glpi_automatico as auto

AGORA = datetime(2026, 12, 16, 12, 0, 0)
_ACHAR_ORIGINAL = glpi.achar_grupo_ou_usuario  # a fixture abaixo troca a função nos outros testes
_TABELAS = [Base.metadata.tables[n] for n in (
    "contas", "client_groups", "clients", "nvrs", "nvr_cameras", "notificacoes", "agent_logs",
    "customer_backup_runs", "backups")]


def _chamado(id_, titulo, dias_atras=10, categoria="CFTV", categoria_id=7, urgencia=4, aberto=False, atribuidos=None):
    return {"id": id_, "titulo": titulo, "categoria": categoria, "categoria_id": categoria_id, "urgencia": urgencia,
            "aberto": aberto, "aberto_em": AGORA - timedelta(days=dias_atras), "tecnicos": ["Jose"], "grupos": [],
            "atribuidos": atribuidos if atribuidos is not None else [{"tipo": "User", "id": 95, "nome": "Jose"}],
            "link": f"https://glpi/{id_}"}


HISTORICO = [
    _chamado(50, "Câmera do portão sem imagem", dias_atras=5),
    _chamado(40, "NVR sem gravar", dias_atras=40, categoria_id=8),
    _chamado(30, "Navarro POP", dias_atras=2),  # aberto pela automação (id guardado no Cliente): não conta
    _chamado(20, "Antena do galpão caiu", dias_atras=300),              # fora da janela
    _chamado(10, "Backup das configurações", dias_atras=15, categoria="Backup", categoria_id=9),
]


@pytest.fixture(autouse=True)
def _limpa_cache(monkeypatch):
    auto._cache_historico.clear()
    monkeypatch.setattr(glpi, "configurado", lambda: True)
    yield
    auto._cache_historico.clear()


@pytest.fixture
def db():
    Base.metadata.create_all(bind=engine, tables=_TABELAS)
    s = SessionLocal()
    try:
        yield s
    finally:
        s.close()


def _cenario(db, ativo=True, tipos=None, desde=AGORA - timedelta(days=1)):
    conta = Conta(id=uuid.uuid4(), nome=f"Conta {uuid.uuid4().hex[:6]}", tipo="INTEGRADOR")
    cliente = Customer(id=uuid.uuid4(), conta_id=conta.id, name="Navarro", glpi_entidade_id=16,
                       glpi_entidade_nome="Navarro", glpi_auto_ativo=ativo, glpi_auto_tipos=tipos,
                       glpi_auto_desde=desde, glpi_auto_chamados=[30])  # o #30 do histórico foi aberto aqui
    mid = uuid.uuid4()
    maquina = Machine(id=mid, conta_id=conta.id, customer_id=cliente.id, name="Servidor", api_key_hash=mid.hex,
                      api_key_prefix="sk_t", backup_hour=2, backup_minute=0, active=True)
    nvr = NVR(id=uuid.uuid4(), machine_id=mid, tipo="NVR", name="NVR Portaria", ip="127.0.0.1", username="x",
              password="x", active=True)
    db.add_all([conta, cliente, maquina, nvr])
    db.commit()
    return conta, cliente, maquina, nvr


def _alerta(db, conta, nvr, tipo="CAMERA_OFFLINE", criado_em=AGORA - timedelta(minutes=20), **extra):
    n = Notificacao(id=uuid.uuid4(), conta_id=conta.id, tipo=tipo, titulo=f"Câmera 'P1' offline em '{nvr.name}'",
                    mensagem="A câmera 'P1' está offline há 20 min.", nvr_id=nvr.id, criado_em=criado_em, **extra)
    db.add(n)
    db.commit()
    return n


def test_historico_conta_so_chamados_da_equipe_na_janela():
    with patch.object(glpi, "chamados_para_historico", return_value=HISTORICO):
        a = auto.analisar_historico(16, agora=AGORA, excluir={30})
    assert a["CAMERA"]["quantidade"] == 2 and a["CAMERA"]["abre_pelo_historico"] is True
    assert a["CAMERA"]["ultimo"]["id"] == 50  # o mais novo feito pela equipe (o #30 da automação é ignorado)
    assert set(a) == {"CAMERA"}


def test_palavras_sem_acento_e_inteiras():
    assert auto.tipos_do_chamado("Câmeras paradas", None) == {"CAMERA"}
    assert auto.tipos_do_chamado("Bônus do contrato", "Financeiro") == set()  # "onu" dentro de "bonus" não vale
    assert auto.tipos_do_chamado("Rotina de backups", "Rede") == set()


@pytest.fixture(autouse=True)
def _controller(monkeypatch):
    auto._categoria.update(id=None, em=0.0)
    monkeypatch.setattr(glpi, "listar_categorias", lambda: [{"id": 7, "nome": "CFTV"}, {"id": 21, "nome": "Suporte > Manutenção"}])
    monkeypatch.setattr(glpi, "achar_grupo_ou_usuario",
                        lambda nome: {"tipo": "Group", "id": 12, "nome": "controller"} if nome == "controller" else None)


def test_abre_chamado_com_titulo_pop_prioridade_media_e_controller(db):
    conta, cliente, maquina, nvr = _cenario(db)
    n = _alerta(db, conta, nvr)
    with patch.object(glpi, "chamados_para_historico", return_value=HISTORICO), \
         patch.object(glpi, "listar_chamados", return_value=[]), \
         patch.object(glpi, "criar_chamado", return_value={"id": 900, "link": "x"}) as criar, \
         patch.object(glpi, "atribuir") as atribuir:
        assert auto.processar(db, AGORA) == 1
    args, kwargs = criar.call_args
    assert args[0] == 16 and args[1] == "Navarro POP"
    assert kwargs["categoria_id"] == 21  # "Manutenção", não a do histórico (#50 é CFTV)
    assert kwargs["urgencia"] == 3 and kwargs["impacto"] == 3 and kwargs["prioridade"] == 3
    assert "2 chamados" in args[2]
    atribuir.assert_called_once_with(900, "Group", 12)
    assert "Câmera: P1" in args[2] and "Categoria copiada" not in args[2]
    db.refresh(cliente)
    assert cliente.glpi_auto_chamados == [30, 900]
    db.refresh(n)
    assert n.glpi_chamado_id == 900 and n.glpi_situacao == "CHAMADO"
    assert db.query(AgentLog).filter_by(machine_id=maquina.id).count() == 1


def test_historico_fraco_nao_abre_mas_sempre_abre(db):
    conta, cliente, _, nvr = _cenario(db)
    n = _alerta(db, conta, nvr)
    fraco = [HISTORICO[0]]  # só 1 chamado de câmera
    with patch.object(glpi, "chamados_para_historico", return_value=fraco), \
         patch.object(glpi, "listar_chamados", return_value=[]), \
         patch.object(glpi, "criar_chamado", return_value={"id": 901, "link": "x"}) as criar, \
         patch.object(glpi, "atribuir"):
        assert auto.processar(db, AGORA) == 0
        criar.assert_not_called()
        cliente.glpi_auto_tipos = {"CAMERA": "SEMPRE"}
        db.commit()
        assert auto.processar(db, AGORA) == 1
    db.refresh(n)
    assert n.glpi_chamado_id == 901


def test_desligado_nunca_ou_alerta_anterior_a_ligacao_nao_abrem(db):
    conta, cliente, _, nvr = _cenario(db, tipos={"CAMERA": "NUNCA"})
    _alerta(db, conta, nvr)
    _alerta(db, conta, nvr, tipo="ANTENA_OFFLINE")  # antena não abre chamado
    conta3, _, _, nvr3 = _cenario(db, tipos={"CAMERA": "SEMPRE"})
    _alerta(db, conta3, nvr3, criado_em=AGORA - timedelta(days=3))  # antes de ligar
    conta2, _, _, nvr2 = _cenario(db, ativo=False, tipos={"CAMERA": "SEMPRE"})
    _alerta(db, conta2, nvr2)
    with patch.object(glpi, "chamados_para_historico", return_value=HISTORICO), \
         patch.object(glpi, "criar_chamado") as criar:
        assert auto.processar(db, AGORA) == 0
    criar.assert_not_called()


def test_nao_duplica_acompanha_o_chamado_aberto_do_mesmo_equipamento(db):
    conta, _, _, nvr = _cenario(db)
    _alerta(db, conta, nvr, criado_em=AGORA - timedelta(hours=5), resolvido_em=AGORA - timedelta(hours=4),
            glpi_chamado_id=900, glpi_situacao="NORMALIZADO")
    n = _alerta(db, conta, nvr)
    with patch.object(glpi, "chamados_para_historico", return_value=HISTORICO), \
         patch.object(glpi, "obter_chamado", return_value={"aberto": True, "entidade_id": 16}), \
         patch.object(glpi, "adicionar_acompanhamento") as acomp, \
         patch.object(glpi, "criar_chamado") as criar:
        assert auto.processar(db, AGORA) == 1
    criar.assert_not_called()
    assert acomp.call_args.args[0] == 900
    db.refresh(n)
    assert n.glpi_chamado_id == 900 and n.glpi_situacao == "ACOMPANHAMENTO"


def test_nao_duplica_chamado_manual_com_o_nome_do_equipamento(db):
    conta, _, _, nvr = _cenario(db)
    n = _alerta(db, conta, nvr)
    manual = [_chamado(777, "NVR Portaria: câmera P1 sem imagem", aberto=True)]
    with patch.object(glpi, "chamados_para_historico", return_value=HISTORICO), \
         patch.object(glpi, "listar_chamados", return_value=manual), \
         patch.object(glpi, "adicionar_acompanhamento") as acomp, \
         patch.object(glpi, "criar_chamado") as criar:
        auto.processar(db, AGORA)
    criar.assert_not_called()
    assert acomp.call_args.args[0] == 777
    db.refresh(n)
    assert n.glpi_chamado_id == 777


def test_normalizado_escreve_no_chamado_aberto_uma_vez(db):
    conta, _, _, nvr = _cenario(db)
    n = _alerta(db, conta, nvr, resolvido_em=AGORA - timedelta(minutes=5), glpi_chamado_id=900,
                glpi_situacao="CHAMADO")
    with patch.object(glpi, "obter_chamado", return_value={"aberto": True, "entidade_id": 16}), \
         patch.object(glpi, "adicionar_acompanhamento") as acomp, \
         patch.object(glpi, "chamados_para_historico", return_value=HISTORICO):
        assert auto.processar(db, AGORA) == 1
        assert auto.processar(db, AGORA) == 0
    assert acomp.call_count == 1 and "normalizado em 16/12/2026 08:55" in acomp.call_args.args[1]
    db.refresh(n)
    assert n.glpi_situacao == "NORMALIZADO"


def test_glpi_fora_do_ar_nao_marca_nada(db):
    conta, _, _, nvr = _cenario(db)
    n = _alerta(db, conta, nvr)
    with patch.object(glpi, "chamados_para_historico", side_effect=glpi.GlpiErro("fora")):
        assert auto.processar(db, AGORA) == 0
    db.refresh(n)
    assert n.glpi_chamado_id is None  # tenta de novo na próxima rodada


def test_membro_da_equipe_pelo_href():
    assert glpi._membro_equipe({"role": "assigned", "display_name": "Equipe SP", "href": "/front/group.form.php?id=3"}) \
        == {"tipo": "Group", "id": 3, "nome": "Equipe SP"}
    assert glpi._membro_equipe({"type": "User", "id": 95, "name": "jose"}) == {"tipo": "User", "id": 95, "nome": "jose"}


def _ctx():
    from types import SimpleNamespace
    return SimpleNamespace(super_admin=True, conta_id=None, feito_por="teste@trilan", email="teste@trilan")


def test_rota_liga_exige_entidade_e_marca_desde(db):
    from fastapi import HTTPException
    from routers import glpi as rotas
    conta, cliente, _, nvr = _cenario(db, ativo=False, desde=None)
    corpo = rotas.GlpiAutomaticoRequest(ativo=True, tipos={"CAMERA": "SEMPRE"}, backup_ativo=True)
    with patch.object(rotas, "obter_cliente", return_value=cliente), \
         patch.object(glpi, "chamados_para_historico", return_value=HISTORICO):
        r = rotas.salvar_glpi_automatico(cliente.id, corpo, db=db, ctx=_ctx())
        assert r.ativo is True and r.desde is not None
        modos = {t.tipo: (t.modo, t.quantidade, t.abre) for t in r.tipos}
        assert modos == {"CAMERA": ("SEMPRE", 2, True)}
        assert r.tipos[0].ultimo.id == 50 and r.backup_ativo is True and r.backup_desde is not None
        desde = r.desde
        r = rotas.salvar_glpi_automatico(cliente.id, corpo, db=db, ctx=_ctx())
        assert r.desde == desde  # salvar de novo com a chave ligada não move o "desde"
        cliente.glpi_entidade_id = None
        cliente.glpi_auto_ativo = False
        db.commit()
        with pytest.raises(HTTPException) as e:
            rotas.salvar_glpi_automatico(cliente.id, corpo, db=db, ctx=_ctx())
        assert e.value.status_code == 409


JPEG = base64.b64encode(b"\xff\xd8\xff\xe0" + b"x" * 50).decode()


def test_imagem_de_referencia_vai_no_chamado_da_camera(db):
    conta, _, _, nvr = _cenario(db)
    cam = NVRCamera(id=uuid.uuid4(), nvr_id=nvr.id, canal=1, nome="P1", notificar_offline=True,
                    perfect_image_base64="data:image/jpeg;base64," + JPEG)
    db.add(cam)
    db.commit()
    _alerta(db, conta, nvr, camera_id=cam.id)
    with patch.object(glpi, "chamados_para_historico", return_value=HISTORICO), \
         patch.object(glpi, "listar_chamados", return_value=[]), \
         patch.object(glpi, "criar_chamado", return_value={"id": 900, "link": "x"}) as criar, \
         patch.object(glpi, "atribuir"):
        auto.processar(db, AGORA)
    extra = criar.call_args.kwargs["html_extra"]
    assert f'src="data:image/jpeg;base64,{JPEG}"' in extra and "Imagem de referência" in extra


def test_imagem_invalida_ou_nao_imagem_fica_de_fora():
    assert glpi.imagem_html("nao-e-base64!!", "x") == ""
    assert glpi.imagem_html(base64.b64encode(b"<script>").decode(), "x") == ""
    assert glpi.imagem_html(None, "x") == ""


def _rodada(db, cliente, maquina, status="OK", fechada=AGORA - timedelta(hours=2)):
    r = CustomerBackupRun(id=uuid.uuid4(), customer_id=cliente.id, trigger="scheduled", started_at=fechada - timedelta(hours=1),
                          deadline_at=fechada, closed_at=fechada, status=status, expected_machine_ids=[str(maquina.id)])
    db.add(r)
    db.add(Backup(id=uuid.uuid4(), machine_id=maquina.id, status="OK", finished_at=fechada, zip_size=2 * 1024 * 1024,
                  run_id=r.id, nvr_results=[{"nome": "NVR Portaria", "status": "OK"}]))
    db.commit()
    return r


def test_registro_semanal_do_backup_ok_solucionado_e_so_uma_vez_por_semana(db):
    conta, cliente, maquina, nvr = _cenario(db, ativo=False)
    cliente.glpi_backup_ativo, cliente.glpi_backup_desde = True, AGORA - timedelta(days=1)
    db.commit()
    _rodada(db, cliente, maquina, status="PARCIAL", fechada=AGORA - timedelta(hours=5))
    _rodada(db, cliente, maquina)
    with patch.object(glpi, "chamados_para_historico", return_value=HISTORICO), \
         patch.object(glpi, "criar_chamado", return_value={"id": 950, "link": "x"}) as criar, \
         patch.object(glpi, "atribuir") as atribuir, patch.object(glpi, "solucionar") as solucionar:
        assert auto.processar(db, AGORA) == 1
        assert auto.processar(db, AGORA + timedelta(days=3)) == 0          # dentro da semana
        _rodada(db, cliente, maquina, fechada=AGORA + timedelta(days=7, hours=1))
        assert auto.processar(db, AGORA + timedelta(days=7, hours=2)) == 1  # semana seguinte
    args, kwargs = criar.call_args_list[0]
    assert args[1] == "Navarro POP" and kwargs["urgencia"] == kwargs["impacto"] == kwargs["prioridade"] == 3
    texto = args[2]
    assert "\x01Máquina: Servidor\x02" in texto and "✅ NVR Portaria: OK" in texto  # como no e-mail, negrito marcado
    assert "Backup de Equipamentos" in texto and "Data e hora: 16/12/2026" in texto
    assert not any(set(l.strip()) <= set("─═-_=") and len(l.strip()) >= 3 for l in texto.splitlines())  # sem traços
    assert kwargs["categoria_id"] == 21 and kwargs["tipo"] == "REQUISICAO"
    assert atribuir.call_args.args == (950, "Group", 12)
    assert solucionar.call_count == 2
    db.refresh(cliente)
    assert cliente.glpi_backup_chamado_id == 950


def test_registro_do_backup_com_camera_offline_fica_aberto_com_a_imagem(db):
    conta, cliente, maquina, nvr = _cenario(db, ativo=False)
    cliente.glpi_backup_ativo, cliente.glpi_backup_desde = True, AGORA - timedelta(days=1)
    nvr.last_recording_status = [{"canal": 1, "nome": "P1", "status_comunicacao": "OFFLINE",
                                  "offline_desde": (AGORA - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%S")}]
    db.add(NVRCamera(id=uuid.uuid4(), nvr_id=nvr.id, canal=1, nome="P1", perfect_image_base64=JPEG))
    db.commit()
    _rodada(db, cliente, maquina)
    with patch.object(glpi, "chamados_para_historico", return_value=HISTORICO), \
         patch.object(glpi, "criar_chamado", return_value={"id": 951, "link": "x"}) as criar, \
         patch.object(glpi, "atribuir"), patch.object(glpi, "solucionar") as solucionar:
        assert auto.processar(db, AGORA) == 1
    args, kwargs = criar.call_args
    assert args[1] == "Navarro POP" and "Câmeras offline agora (1)" in args[2] and "NVR Portaria > P1" in args[2]
    assert JPEG in kwargs["html_extra"]
    solucionar.assert_not_called()


def test_backup_desligado_ou_rodada_antes_de_ligar_nao_abre(db):
    conta, cliente, maquina, _ = _cenario(db, ativo=False)
    _rodada(db, cliente, maquina)  # chave desligada
    conta2, cliente2, maquina2, _ = _cenario(db, ativo=False)
    cliente2.glpi_backup_ativo, cliente2.glpi_backup_desde = True, AGORA - timedelta(hours=1)
    db.commit()
    _rodada(db, cliente2, maquina2)  # fechou antes de ligar
    with patch.object(glpi, "chamados_para_historico", return_value=HISTORICO), \
         patch.object(glpi, "criar_chamado") as criar:
        assert auto.processar(db, AGORA) == 0
    criar.assert_not_called()


def test_sem_controller_no_glpi_abre_sem_atribuir(db, monkeypatch):
    monkeypatch.setattr(glpi, "achar_grupo_ou_usuario", lambda nome: None)
    conta, cliente, _, nvr = _cenario(db, tipos={"CAMERA": "SEMPRE"})
    _alerta(db, conta, nvr)
    with patch.object(glpi, "chamados_para_historico", return_value=[]), \
         patch.object(glpi, "listar_chamados", return_value=[]), \
         patch.object(glpi, "criar_chamado", return_value={"id": 990, "link": "x"}), \
         patch.object(glpi, "atribuir") as atribuir:
        assert auto.processar(db, AGORA) == 1
    atribuir.assert_not_called()


def test_acha_controller_como_grupo_ou_login(monkeypatch):
    glpi._membros_por_nome.clear()
    respostas = {"/Administration/Group": [{"id": 3, "name": "Equipe SP"}, {"id": 12, "name": "Controller"}]}
    monkeypatch.setattr(glpi, "_get", lambda caminho, params=None: respostas.get(caminho, []))
    assert _ACHAR_ORIGINAL("controller") == {"tipo": "Group", "id": 12, "nome": "Controller"}
    glpi._membros_por_nome.clear()
    respostas = {"/Administration/User": [{"id": 40, "username": "controller", "firstname": "Central"}]}
    assert _ACHAR_ORIGINAL("controller") == {"tipo": "User", "id": 40, "nome": "Central"}
    glpi._membros_por_nome.clear()


def test_sem_categoria_manutencao_abre_sem_categoria(monkeypatch):
    auto._categoria.update(id=None, em=0.0)
    monkeypatch.setattr(glpi, "listar_categorias", lambda: [{"id": 7, "nome": "CFTV"}])
    assert auto.id_da_categoria() is None
    monkeypatch.setattr(glpi, "listar_categorias", lambda: [{"id": 5, "nome": "MANUTENCAO"}])
    auto._categoria.update(id=None, em=0.0)
    assert auto.id_da_categoria() == 5  # sem acento e em maiúsculas também vale
    auto._categoria.update(id=None, em=0.0)


def test_texto_sem_tracos_e_negrito_no_html():
    assert auto.sem_tracos("A\n" + "─" * 40 + "\n\n\n" + "═" * 58 + "\n___\n----\nB") == "A\n\nB"
    assert glpi._html("\x01Máquina: X\x02 <b>") == "<p><strong>Máquina: X</strong> &lt;b&gt;</p>"


def test_chamado_da_camera_traz_a_secao_de_cameras_do_email(db):
    conta, _, _, nvr = _cenario(db, tipos={"CAMERA": "SEMPRE"})
    nvr.last_recording_status = [
        {"canal": 1, "nome": "P1", "status_comunicacao": "OFFLINE", "status_gravacao": "SEM_GRAVACAO",
         "offline_desde": (AGORA - timedelta(minutes=30)).strftime("%Y-%m-%dT%H:%M:%S")},
        {"canal": 2, "nome": "P2", "status_comunicacao": "ONLINE", "status_gravacao": "COM_GRAVACAO"}]
    db.commit()
    _alerta(db, conta, nvr)
    with patch.object(glpi, "chamados_para_historico", return_value=[]), \
         patch.object(glpi, "listar_chamados", return_value=[]), \
         patch.object(glpi, "criar_chamado", return_value={"id": 991, "link": "x"}) as criar, \
         patch.object(glpi, "atribuir"):
        auto.processar(db, AGORA)
    texto = criar.call_args.args[2]
    assert "Verificação de Câmeras dos CFTVs" in texto and "Total de câmeras: 2" in texto
    assert "Câmeras offline: 1" in texto and "❌ P1: (OFFLINE)" in texto
    assert "─" not in texto and "═" not in texto


# ── Chamado manual no padrão do automático ──────────────────────────────────────────────────────

def _ctx_rota():
    from types import SimpleNamespace
    return SimpleNamespace(super_admin=True, conta_id=None, feito_por="teste@trilan", email="teste@trilan",
                           maquinas_permitidas=None)


def _foto(largura=64, altura=36, ruido=False, formato="JPEG"):
    import io
    import os
    from PIL import Image
    img = (Image.frombytes("RGB", (largura, altura), os.urandom(largura * altura * 3)) if ruido
           else Image.new("RGB", (largura, altura), (40, 120, 200)))
    saida = io.BytesIO()
    img.save(saida, formato)
    return base64.b64encode(saida.getvalue()).decode()


def _cenario_manual(db):
    conta, cliente, maquina, nvr = _cenario(db, ativo=False)
    desde = (datetime.utcnow() - timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M:%S")
    nvr.last_recording_status = [
        {"canal": 1, "nome": "P1", "status_comunicacao": "OFFLINE", "status_gravacao": "SEM_GRAVACAO", "offline_desde": desde},
        {"canal": 2, "nome": "P2", "status_comunicacao": "OFFLINE", "status_gravacao": "SEM_GRAVACAO", "offline_desde": desde},
        {"canal": 3, "nome": "P3", "status_comunicacao": "ONLINE", "status_gravacao": "COM_GRAVACAO"}]
    p1 = NVRCamera(id=uuid.uuid4(), nvr_id=nvr.id, canal=1, nome="P1", perfect_image_base64=_foto())
    p2 = NVRCamera(id=uuid.uuid4(), nvr_id=nvr.id, canal=2, nome="P2")
    p3 = NVRCamera(id=uuid.uuid4(), nvr_id=nvr.id, canal=3, nome="P3", perfect_image_base64="data:image/jpeg;base64," + _foto())
    db.add_all([p1, p2, p3])
    db.commit()
    return cliente, maquina, p1, p2, p3


def test_sugestao_manual_no_padrao_do_automatico_com_as_cameras_offline(db):
    from routers import glpi as rotas
    cliente, _, p1, p2, _ = _cenario_manual(db)
    with patch.object(rotas, "obter_cliente", return_value=cliente), \
         patch.object(auto, "id_da_categoria", return_value=21):
        s = rotas.sugerir_chamado_cliente(cliente.id, machine_id=None, db=db, ctx=_ctx_rota())
    assert s.titulo == "Navarro POP" and s.urgencia == 3 and s.categoria_id == 21 and s.atribuir_a == "controller"
    assert [(c.camera, c.tem_referencia) for c in s.cameras_offline] == [("P1", True), ("P2", False)]
    assert "Câmeras offline agora (2):" in s.descricao and "❌ Servidor > NVR Portaria > P1" in s.descricao
    assert "Máquina: Servidor" in s.descricao and "Verificação de Câmeras dos CFTVs" in s.descricao
    assert "Imagens de referência abaixo." in s.descricao
    assert "\x01" not in s.descricao and "─" not in s.descricao and "═" not in s.descricao


def test_sugestao_manual_sem_camera_offline_lista_os_problemas(db):
    from routers import glpi as rotas
    _, cliente, _, _ = _cenario(db, ativo=False)
    with patch.object(rotas, "obter_cliente", return_value=cliente), \
         patch.object(rotas, "problemas_das_maquinas", return_value=(None, [{"maquina": "Servidor", "problema": "agente offline"}])), \
         patch.object(auto, "id_da_categoria", side_effect=glpi.GlpiErro("fora")):
        s = rotas.sugerir_chamado_cliente(cliente.id, machine_id=None, db=db, ctx=_ctx_rota())
    assert s.titulo == "Navarro POP" and s.cameras_offline == [] and s.categoria_id is None
    assert "Servidor: agente offline" in s.descricao


def test_referencias_so_do_cliente_e_miniatura_em_jpeg(db):
    from fastapi import HTTPException
    from routers import glpi as rotas
    cliente, _, p1, _, p3 = _cenario_manual(db)
    _, outro, _, nvr_outro = _cenario(db, ativo=False)
    alheia = NVRCamera(id=uuid.uuid4(), nvr_id=nvr_outro.id, canal=1, nome="Alheia", perfect_image_base64=_foto())
    db.add(alheia)
    db.commit()
    with patch.object(rotas, "obter_cliente", return_value=cliente):
        lista = rotas.listar_referencias_chamado(cliente.id, machine_id=None, db=db, ctx=_ctx_rota())
        assert [c.camera for c in lista] == ["P1", "P3"]
        r = rotas.miniatura_referencia_chamado(cliente.id, p3.id, db=db, ctx=_ctx_rota())
        assert r.media_type == "image/jpeg" and r.body[:2] == b"\xff\xd8"
        with pytest.raises(HTTPException) as e:
            rotas.miniatura_referencia_chamado(cliente.id, alheia.id, db=db, ctx=_ctx_rota())
        assert e.value.status_code == 404


def test_abrir_manual_anexa_referencias_e_fotos_e_atribui(db):
    from fastapi import HTTPException
    from routers import glpi as rotas
    cliente, _, p1, _, _ = _cenario_manual(db)
    _, outro, _, nvr_outro = _cenario(db, ativo=False)
    alheia = NVRCamera(id=uuid.uuid4(), nvr_id=nvr_outro.id, canal=1, nome="Alheia", perfect_image_base64=_foto())
    db.add(alheia)
    db.commit()
    alheia_id = alheia.id  # a rota fecha a sessão antes de falar com o GLPI
    grande = _foto(1400, 1000, ruido=True, formato="PNG")  # passa de 1,5 MB: é reduzida, não descartada
    assert len(base64.b64decode(grande)) > glpi.TAMANHO_MAX_IMAGEM
    corpo = rotas.GlpiNovoChamadoRequest(
        titulo="Navarro POP", descricao="Câmeras offline", urgencia=3, categoria_id=21,
        referencias=[p1.id, p1.id], imagens=[rotas.GlpiImagemAnexo(nome="foto do poste.png", image_base64=grande)],
        atribuir_controller=True)
    with patch.object(rotas, "obter_cliente", return_value=cliente), \
         patch.object(glpi, "criar_chamado", return_value={"id": 777, "link": "x"}) as criar, \
         patch.object(auto, "_atribuir_ao_controller") as atribuir:
        r = rotas.abrir_chamado_cliente(cliente.id, corpo, db=db, ctx=_ctx_rota())
    assert r == {"id": 777, "link": "x"}
    kw = criar.call_args.kwargs
    assert kw["urgencia"] == kw["impacto"] == kw["prioridade"] == 3 and kw["categoria_id"] == 21
    extra = kw["html_extra"]
    assert extra.count("<img ") == 2  # referência repetida entra uma vez
    assert "Imagem de referência: Servidor &gt; NVR Portaria &gt; P1" in extra and "foto do poste.png" in extra
    assert 'src="data:image/jpeg;base64,' in extra.split("foto do poste.png", 1)[1]
    atribuir.assert_called_once_with(777)

    with patch.object(rotas, "obter_cliente", return_value=cliente), \
         patch.object(glpi, "criar_chamado") as criar:
        with pytest.raises(HTTPException) as e:
            rotas.abrir_chamado_cliente(cliente.id, rotas.GlpiNovoChamadoRequest(
                titulo="Navarro POP", descricao="x", referencias=[alheia_id]), db=db, ctx=_ctx_rota())
        assert e.value.status_code == 404
        with pytest.raises(HTTPException) as e:
            rotas.abrir_chamado_cliente(cliente.id, rotas.GlpiNovoChamadoRequest(
                titulo="Navarro POP", descricao="x",
                imagens=[rotas.GlpiImagemAnexo(nome="texto.txt", image_base64=base64.b64encode(b"oi").decode())]),
                db=db, ctx=_ctx_rota())
        assert e.value.status_code == 422 and "texto.txt" in e.value.detail
    criar.assert_not_called()


def test_chamado_com_muitas_imagens_fica_abaixo_do_teto_do_glpi(monkeypatch):
    """17/12/2026: 12 imagens grandes (5,8 MB de texto) deixaram os chamados #1069 a #1071 sem abrir no GLPI. Cada
    imagem vira miniatura e o total de imagens do texto tem teto (hoje 0: nenhuma vai); as que passam ficam de fora,
    com aviso."""
    grande = _foto(1920, 1080, ruido=True, formato="PNG")
    bloco = glpi.imagem_html(grande, "Câmera 1")
    assert bloco and 'src="data:image/jpeg;base64,' in bloco
    assert len(base64.b64decode(bloco.split("base64,", 1)[1].split('"', 1)[0])) <= glpi.TAMANHO_MAX_IMAGEM_CHAMADO
    extra = "".join(glpi.imagem_html(grande, f"Câmera {i}") for i in range(12))

    # Teto atual (0): nenhuma imagem no texto do chamado, só o aviso
    with patch.object(glpi, "_pedir", return_value={"id": 5}) as pedir:
        glpi.criar_chamado(1, "t", "d", html_extra=extra)
    conteudo = pedir.call_args.kwargs["corpo"]["content"]
    assert "<img" not in conteudo and "12 imagem(ns) de referência não foram anexadas" in conteudo
    assert len(conteudo) < 1000

    # Com um teto liberado, entra só o que cabe
    monkeypatch.setattr(glpi, "LIMITE_HTML_IMAGENS", 200_000)
    limitado = glpi.limitar_imagens(extra)
    mantidas = limitado.count("<img ")
    assert len(limitado) <= 200_000 + 300
    assert 1 <= mantidas < 12 and f"{12 - mantidas} imagem(ns)" in limitado
