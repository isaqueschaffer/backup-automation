"""Integração com o GLPI: cliente da API (token, 401, datas, resumo do chamado) e regras das rotas."""
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from uuid import uuid4

import pytest
from fastapi import HTTPException

from config import settings
from routers import glpi as rotas
from services import glpi


@pytest.fixture
def glpi_configurado(monkeypatch):
    for nome, valor in (("GLPI_URL", "https://glpi.exemplo/"), ("GLPI_CLIENT_ID", "id"),
                        ("GLPI_CLIENT_SECRET", "segredo"), ("GLPI_USUARIO", "usuario"), ("GLPI_SENHA", "senha")):
        monkeypatch.setattr(settings, nome, valor)
    glpi._token.update(valor=None, vence_em=0.0)
    yield
    glpi._token.update(valor=None, vence_em=0.0)


def _resposta(status, dados=None):
    return SimpleNamespace(status_code=status, json=lambda: dados)


CHAMADO = {
    "id": 34, "name": "Câmera parada", "priority": 3,
    "status": {"id": 2, "name": "Em atendimento (atribuído)"},
    "category": {"id": 4, "name": "Implantação"},
    "entity": {"id": 16, "name": "CHQ"},
    "date": "2026-06-12T15:02:41-03:00", "date_mod": "2026-12-09T22:19:00-03:00", "date_solve": None,
    "team": [
        {"role": "assigned", "display_name": "Equipe SP", "href": "/front/group.form.php?id=3"},
        {"role": "assigned", "display_name": "Jose Lopez", "href": "/front/user.form.php?id=95"},
        {"role": "requester", "display_name": "glpi", "href": "/front/user.form.php?id=2"},
    ],
}


def test_sem_configuracao_nao_chama_o_glpi(monkeypatch):
    monkeypatch.setattr(settings, "GLPI_URL", "")
    with patch.object(glpi.requests, "request") as get, pytest.raises(glpi.GlpiNaoConfigurado):
        glpi.listar_entidades()
    get.assert_not_called()


def test_resumo_do_chamado_em_utc_sem_fuso(glpi_configurado):
    with patch.object(glpi.requests, "post", return_value=_resposta(200, {"access_token": "t", "expires_in": 3600})), \
         patch.object(glpi.requests, "request", return_value=_resposta(206, [CHAMADO])) as get:
        chamados = glpi.listar_chamados(16, limite=10, so_abertos=True)
    params = get.call_args.kwargs["params"]
    assert params["filter"] == "entity.id==16;status.id=in=(1,10,2,3,4)"
    assert params["sort"] == "date_creation:desc" and params["limit"] == 10
    c = chamados[0]
    assert c["aberto_em"] == datetime(2026, 6, 12, 18, 2, 41) and c["aberto_em"].tzinfo is None  # REGRA-001
    assert c["aberto"] is True and c["status"] == "Em atendimento (atribuído)"
    assert c["tecnicos"] == ["Jose Lopez"] and c["grupos"] == ["Equipe SP"] and c["requerentes"] == ["glpi"]
    assert c["link"] == "https://glpi.exemplo/front/ticket.form.php?id=34"


def test_token_reaproveitado_e_renovado_apos_401(glpi_configurado):
    tokens = iter([{"access_token": "t1", "expires_in": 3600}, {"access_token": "t2", "expires_in": 3600}])
    post = MagicMock(side_effect=lambda *a, **k: _resposta(200, next(tokens)))
    respostas = iter([_resposta(200, []), _resposta(401), _resposta(200, [])])
    get = MagicMock(side_effect=lambda *a, **k: next(respostas))
    with patch.object(glpi.requests, "post", post), patch.object(glpi.requests, "request", get):
        glpi.listar_entidades()
        glpi.listar_entidades()
    assert post.call_count == 2  # o segundo token só veio por causa do 401
    assert get.call_args_list[-1].kwargs["headers"]["Authorization"] == "Bearer t2"


def test_login_recusado_vira_erro_legivel(glpi_configurado):
    with patch.object(glpi.requests, "post", return_value=_resposta(400, {"error": "invalid_grant"})), \
         pytest.raises(glpi.GlpiErro, match="recusou o login"):
        glpi.listar_entidades()


def _ctx(super_admin=False, conta_id=None):
    return SimpleNamespace(super_admin=super_admin, conta_id=conta_id, feito_por="teste")


def test_so_a_equipe_da_plataforma_usa_o_glpi():
    plataforma = uuid4()
    with patch.object(rotas, "obter_conta_plataforma_id", return_value=plataforma):
        assert rotas.exigir_equipe_plataforma(_ctx(super_admin=True), db=None)
        assert rotas.exigir_equipe_plataforma(_ctx(conta_id=plataforma), db=None)
        with pytest.raises(HTTPException) as e:
            rotas.exigir_equipe_plataforma(_ctx(conta_id=uuid4()), db=None)
    assert e.value.status_code == 403


def test_erros_do_glpi_viram_503_e_502():
    def nao_configurado():
        raise glpi.GlpiNaoConfigurado()

    def fora_do_ar():
        raise glpi.GlpiErro("Não foi possível falar com o GLPI.")

    for funcao, codigo in ((nao_configurado, 503), (fora_do_ar, 502)):
        with pytest.raises(HTTPException) as e:
            rotas._chamar_glpi(funcao)
        assert e.value.status_code == codigo


def test_vincular_grava_id_e_nome_completo():
    cliente = SimpleNamespace(id=uuid4(), glpi_entidade_id=None, glpi_entidade_nome=None)
    db = MagicMock()
    entidade = {"id": 16, "nome": "CHQ", "nome_completo": "TRILAN GROUP > CHQ"}
    with patch.object(rotas, "obter_cliente", return_value=cliente), \
         patch.object(rotas.glpi, "obter_entidade", return_value=entidade):
        r = rotas.vincular_entidade_glpi(cliente.id, rotas.GlpiVinculoRequest(entidade_id=16), db=db, ctx=_ctx(True))
        assert (r.glpi_entidade_id, r.glpi_entidade_nome) == (16, "TRILAN GROUP > CHQ")
        r = rotas.vincular_entidade_glpi(cliente.id, rotas.GlpiVinculoRequest(entidade_id=None), db=db, ctx=_ctx(True))
    assert r.glpi_entidade_id is None and cliente.glpi_entidade_nome is None
    assert db.commit.call_count == 2


def test_cliente_sem_vinculo_nao_consulta_o_glpi():
    cliente = SimpleNamespace(id=uuid4(), glpi_entidade_id=None, glpi_entidade_nome=None)
    with patch.object(rotas, "obter_cliente", return_value=cliente), \
         patch.object(rotas.glpi, "listar_chamados") as listar:
        r = rotas.listar_chamados_cliente(cliente.id, limite=50, so_abertos=False, db=MagicMock(), ctx=_ctx(True))
    assert r.chamados == []
    listar.assert_not_called()


def test_criar_chamado_vai_na_entidade_pelo_cabecalho(glpi_configurado):
    with patch.object(glpi.requests, "post", return_value=_resposta(200, {"access_token": "t", "expires_in": 3600})), \
         patch.object(glpi.requests, "request", return_value=_resposta(201, {"id": 99, "href": "/x"})) as req:
        novo = glpi.criar_chamado(16, " Câmera parada ", "linha 1\n<b>linha 2</b>", tipo="REQUISICAO", urgencia=4,
                                  categoria_id=6)
    assert novo == {"id": 99, "link": "https://glpi.exemplo/front/ticket.form.php?id=99"}
    metodo, url = req.call_args.args
    kw = req.call_args.kwargs
    assert metodo == "POST" and url.endswith("/api.php/v2/Assistance/Ticket")
    assert kw["headers"]["GLPI-Entity"] == "16"
    assert kw["json"] == {"name": "Câmera parada", "content": "<p>linha 1</p><p>&lt;b&gt;linha 2&lt;/b&gt;</p>",
                          "type": 2, "urgency": 4, "category": {"id": 6}}


def test_categorias_sem_permissao_usam_as_dos_chamados(glpi_configurado):
    respostas = iter([_resposta(403), _resposta(206, [CHAMADO, {**CHAMADO, "category": None}])])
    with patch.object(glpi.requests, "post", return_value=_resposta(200, {"access_token": "t", "expires_in": 3600})), \
         patch.object(glpi.requests, "request", side_effect=lambda *a, **k: next(respostas)):
        assert glpi.listar_categorias() == [{"id": 4, "nome": "Implantação"}]


def test_sugestao_lista_os_problemas():
    probs = [{"maquina": "SRV", "problema": "agente offline"},
             {"maquina": "SRV", "equipamento": "NVR 1", "problema": "3 câmeras offline"}]
    s = glpi.sugerir_chamado("Navarro", probs, "SRV")
    assert s["titulo"] == "Navarro - SRV: agente offline (+1)"
    assert s["descricao"].splitlines()[1:] == ["- SRV: agente offline", "- SRV > NVR 1: 3 câmeras offline"]
    assert glpi.sugerir_chamado("Navarro", []) == {"titulo": "Navarro", "descricao": ""}


def _novo(**kw):
    return rotas.GlpiNovoChamadoRequest(titulo="Câmera parada", descricao="x", **kw)


def test_abrir_chamado_exige_entidade_e_maquina_do_cliente():
    cliente = SimpleNamespace(id=uuid4(), name="Navarro", glpi_entidade_id=None)
    with patch.object(rotas, "obter_cliente", return_value=cliente), \
         patch.object(rotas.glpi, "criar_chamado") as criar:
        with pytest.raises(HTTPException) as e:
            rotas.abrir_chamado_cliente(cliente.id, _novo(), db=MagicMock(), ctx=_ctx(True))
        assert e.value.status_code == 409
        cliente.glpi_entidade_id = 16
        outra = SimpleNamespace(id=uuid4(), customer_id=uuid4())
        with patch.object(rotas, "obter_maquina", return_value=outra), pytest.raises(HTTPException) as e:
            rotas.abrir_chamado_cliente(cliente.id, _novo(machine_id=outra.id), db=MagicMock(), ctx=_ctx(True))
        assert e.value.status_code == 400
    criar.assert_not_called()


def test_abrir_chamado_da_maquina_vai_para_a_auditoria():
    cliente = SimpleNamespace(id=uuid4(), name="Navarro", glpi_entidade_id=16)
    maquina = SimpleNamespace(id=uuid4(), customer_id=cliente.id)
    db = MagicMock()
    with patch.object(rotas, "obter_cliente", return_value=cliente), \
         patch.object(rotas, "obter_maquina", return_value=maquina), \
         patch.object(rotas, "registrar_alteracao") as auditoria, \
         patch.object(rotas.glpi, "criar_chamado", return_value={"id": 99, "link": "l"}) as criar:
        r = rotas.abrir_chamado_cliente(cliente.id, _novo(machine_id=maquina.id), db=db, ctx=_ctx(True))
    assert r == {"id": 99, "link": "l"}
    assert criar.call_args.args[0] == 16 and "Aberto pelo painel Trilan Integrations por teste" in criar.call_args.args[2]
    assert auditoria.call_args.args[1] == maquina.id and "#99" in auditoria.call_args.args[3]
    db.commit.assert_called_once()


def test_html_do_glpi_vira_texto():
    html_glpi = "<p>Linha 1<br>Linha 2</p><p>&nbsp;</p><p></p><ul><li>item</li></ul><script>x</script>"
    assert glpi.html_para_texto(html_glpi) == "Linha 1\nLinha 2\n\n- item"
    assert glpi.html_para_texto("&lt;p&gt;escapado&lt;/p&gt;") == "escapado"
    assert glpi.html_para_texto(None) == ""


def test_linha_do_tempo_em_ordem_com_autor_e_anexo(glpi_configurado):
    linha = [
        {"type": "Task", "item": {"id": 2, "content": "<p>tarefa</p>", "is_private": True,
                                  "date": "2026-11-12T16:00:00-03:00", "user": {"id": 95, "name": "jose.lopez"}}},
        {"type": "Document", "item": {"id": 9, "documents_id": 1763}},
        {"type": "Followup", "item": {"id": 3, "content": "<p>resposta</p>", "date": "2026-11-10T10:00:00-03:00",
                                      "user": {"id": 2, "name": "cliente"}}},
    ]
    respostas = {
        "/Assistance/Ticket/882/Timeline": linha,
        "/Management/Document/1763": {"filename": "foto.png", "mime": "image/png",
                                      "date_creation": "2026-11-11T10:00:00-03:00"},
        "/Administration/User/95": {"firstname": "Jose", "realname": "Lopez"},
    }
    glpi._nomes_usuarios.clear()
    with patch.object(glpi, "_get", side_effect=lambda caminho, params=None: respostas[caminho]):
        itens = glpi.linha_do_tempo(882, {"cliente": "Cliente Final"})
    assert [i["tipo"] for i in itens] == ["ACOMPANHAMENTO", "ANEXO", "TAREFA"]
    assert itens[0]["autor"] == "Cliente Final" and itens[0]["texto"] == "resposta"
    assert itens[1]["anexo"] == {"id": 1763, "nome": "foto.png", "mime": "image/png"}
    assert itens[2]["autor"] == "Jose Lopez" and itens[2]["privado"] is True
    assert itens[2]["data"] == datetime(2026, 11, 12, 19, 0)  # UTC sem fuso (REGRA-001)


def test_chamado_de_outra_entidade_da_404():
    cliente = SimpleNamespace(id=uuid4(), glpi_entidade_id=16)
    with patch.object(rotas, "obter_cliente", return_value=cliente), \
         patch.object(rotas.glpi, "obter_chamado", return_value={"id": 5, "entidade_id": 99}), \
         pytest.raises(HTTPException) as e:
        rotas.detalhar_chamado_cliente(cliente.id, 5, db=MagicMock(), ctx=_ctx(True))
    assert e.value.status_code == 404


def test_anexo_so_se_for_do_chamado():
    cliente = SimpleNamespace(id=uuid4(), glpi_entidade_id=16)
    linha = [{"tipo": "ANEXO", "anexo": {"id": 1763, "nome": "a.png", "mime": "image/png"}}]
    with patch.object(rotas, "obter_cliente", return_value=cliente), \
         patch.object(rotas.glpi, "obter_chamado", return_value={"id": 5, "entidade_id": 16}), \
         patch.object(rotas.glpi, "linha_do_tempo", return_value=linha), \
         patch.object(rotas.glpi, "baixar_anexo", return_value=(b"PNG", "image/png", "foto ção.png")) as baixar:
        with pytest.raises(HTTPException) as e:
            rotas.baixar_anexo_chamado(cliente.id, 5, 1, db=MagicMock(), ctx=_ctx(True))
        assert e.value.status_code == 404
        r = rotas.baixar_anexo_chamado(cliente.id, 5, 1763, db=MagicMock(), ctx=_ctx(True))
    baixar.assert_called_once_with(1763)
    assert r.body == b"PNG" and r.media_type == "application/octet-stream"
    assert r.headers["content-disposition"].startswith('attachment; filename="foto __o.png"')


# ── Registro de horas ──────────────────────────────────────────────────────────────────────────

USUARIOS = [
    {"id": 2, "username": "glpi", "category": {"id": 3, "name": "Interno"}, "emails": []},
    {"id": 89, "username": "wellington.faria", "firstname": "Wellington", "realname": "Almeida",
     "category": {"id": 3, "name": "Interno"}, "emails": [{"email": "Wellington@ms.trilan.com.br"}]},
    {"id": 115, "username": "castelo.concierge", "category": {"id": 1, "name": "Cliente"},
     "emails": [{"email": "castelo@cliente.com"}]},
    {"id": 97, "username": "isaque.schaffer", "firstname": "Isaque", "realname": "Schaffer",
     "category": {"id": 3, "name": "Interno"}, "emails": [{"email": "isaque.schaffer@ms.trilan.com.br"}]},
]


def test_tecnicos_so_internos_com_email_e_match_pelo_email(glpi_configurado):
    glpi._tecnicos.update(lista=None, em=0.0)
    with patch.object(glpi, "_get", return_value=USUARIOS) as get:
        tecnicos = glpi.listar_tecnicos()
        glpi.listar_tecnicos()  # segunda vez vem do cache
    get.assert_called_once()
    glpi._tecnicos.update(lista=None, em=0.0)
    assert [(t["id"], t["nome"]) for t in tecnicos] == [(97, "Isaque Schaffer"), (89, "Wellington Almeida")]
    assert glpi.tecnico_do_email(tecnicos, "wellington@ms.trilan.com.br") == 89
    assert glpi.tecnico_do_email(tecnicos, "isaque.schaffer@trilan.com.br") == 97  # mesma parte antes do @
    assert glpi.tecnico_do_email(tecnicos, "outro@trilan.com.br") is None
    assert glpi.tecnico_do_email(tecnicos, None) is None


def test_registrar_horas_cria_tarefa_feita_com_duracao(glpi_configurado):
    with patch.object(glpi, "_pedir", return_value={"id": 501, "href": "x"}) as pedir:
        r = glpi.registrar_horas(34, "Troca do HD\nok", 90, 89, data_local=datetime(2026, 12, 14, 10, 30), privado=True)
    assert r == {"id": 501}
    metodo, caminho = pedir.call_args.args
    corpo = pedir.call_args.kwargs["corpo"]
    assert (metodo, caminho) == ("POST", "/Assistance/Ticket/34/Timeline/Task")
    assert corpo["duration"] == 5400 and corpo["state"] == 2 and corpo["user_tech"] == {"id": 89}
    assert corpo["is_private"] is True and corpo["date"] == "2026-12-14T10:30:00-03:00"
    assert corpo["content"] == "<p>Troca do HD</p><p>ok</p>"
    with patch.object(glpi, "_pedir", return_value={"id": 502}) as pedir:
        glpi.registrar_horas(34, "x", 15, 89)
    assert "date" not in pedir.call_args.kwargs["corpo"]  # sem data, o GLPI usa a hora atual


def test_erro_400_do_glpi_traz_o_motivo(glpi_configurado):
    glpi._token.update(valor="tok", vence_em=10**12)
    with patch.object(glpi.requests, "request", return_value=_resposta(400, {"detail": "Ticket is closed"})), \
         pytest.raises(glpi.GlpiErro) as e:
        glpi.registrar_horas(34, "x", 15, 89)
    assert "Ticket is closed" in str(e.value)


def test_atribuir_aceita_201_sem_corpo(glpi_configurado):
    """O GLPI responde a atribuição (TeamMember) com 201 e corpo vazio: não pode virar erro 500 no painel."""
    glpi._token.update(valor="tok", vence_em=10**12)

    def sem_json():
        raise ValueError("Expecting value: line 1 column 1 (char 0)")

    vazia = SimpleNamespace(status_code=201, json=sem_json)
    with patch.object(glpi.requests, "request", return_value=vazia) as req:
        assert glpi.atribuir(34, "Group", 7) is None
    assert req.call_args.args[1].endswith("/Assistance/Ticket/34/TeamMember")


def _horas(**kw):
    dados = {"descricao": "Troca do HD", "minutos": 60, "tecnico_id": 89}
    dados.update(kw)
    return rotas.GlpiRegistrarHorasRequest(**dados)


def test_rota_de_horas_confere_chamado_tecnico_e_fechado():
    cliente = SimpleNamespace(id=uuid4(), glpi_entidade_id=16)
    tecnicos = [{"id": 89, "nome": "Wellington", "login": "wellington.faria", "emails": []}]
    with patch.object(rotas, "obter_cliente", return_value=cliente), \
         patch.object(rotas.glpi, "listar_tecnicos", return_value=tecnicos), \
         patch.object(rotas.glpi, "registrar_horas", return_value={"id": 7}) as registrar:
        with patch.object(rotas.glpi, "obter_chamado", return_value={"id": 5, "entidade_id": 99}), \
             pytest.raises(HTTPException) as e:
            rotas.registrar_horas_chamado(cliente.id, 5, _horas(), db=MagicMock(), ctx=_ctx(True))
        assert e.value.status_code == 404  # chamado de outra entidade
        with patch.object(rotas.glpi, "obter_chamado", return_value={"id": 5, "entidade_id": 16, "status_id": 6}), \
             pytest.raises(HTTPException) as e:
            rotas.registrar_horas_chamado(cliente.id, 5, _horas(), db=MagicMock(), ctx=_ctx(True))
        assert e.value.status_code == 409  # fechado
        with patch.object(rotas.glpi, "obter_chamado", return_value={"id": 5, "entidade_id": 16, "status_id": 2}):
            with pytest.raises(HTTPException) as e:
                rotas.registrar_horas_chamado(cliente.id, 5, _horas(tecnico_id=1), db=MagicMock(), ctx=_ctx(True))
            assert e.value.status_code == 400  # técnico fora da lista
            registrar.assert_not_called()
            r = rotas.registrar_horas_chamado(cliente.id, 5, _horas(data="2026-12-14T10:30"), db=MagicMock(),
                                              ctx=_ctx(True))
    assert r == {"id": 7}
    args, kwargs = registrar.call_args
    assert args[0] == 5 and args[2] == 60 and args[3] == 89
    assert "Registrado pelo painel Trilan Integrations por teste" in args[1]
    assert kwargs["data_local"] == datetime(2026, 12, 14, 10, 30)


def test_linha_do_tempo_traz_duracao_e_tecnico_da_tarefa(glpi_configurado):
    linha = [{"type": "Task", "item": {"id": 2, "content": "<p>x</p>", "duration": 5400,
                                       "date": "2026-11-12T16:00:00-03:00", "user": {"id": 89, "name": "w"},
                                       "user_tech": {"id": 89, "name": "w"}}}]
    with patch.object(glpi, "_get", side_effect=lambda caminho, params=None: linha):
        itens = glpi.linha_do_tempo(1, {"w": "Wellington Almeida"})
    assert itens[0]["duracao_s"] == 5400 and itens[0]["tecnico"] == "Wellington Almeida"
