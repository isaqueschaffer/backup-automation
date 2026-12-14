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
    with patch.object(glpi.requests, "get") as get, pytest.raises(glpi.GlpiNaoConfigurado):
        glpi.listar_entidades()
    get.assert_not_called()


def test_resumo_do_chamado_em_utc_sem_fuso(glpi_configurado):
    with patch.object(glpi.requests, "post", return_value=_resposta(200, {"access_token": "t", "expires_in": 3600})), \
         patch.object(glpi.requests, "get", return_value=_resposta(206, [CHAMADO])) as get:
        chamados = glpi.listar_chamados(16, limite=10, so_abertos=True)
    params = get.call_args.kwargs["params"]
    assert params["filter"] == "entity.id==16;status.id=in=(1,2,3,4)"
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
    with patch.object(glpi.requests, "post", post), patch.object(glpi.requests, "get", get):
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
