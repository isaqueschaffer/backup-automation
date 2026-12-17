"""Verificação diária das imagens das câmeras (services/analise_imagem.py e rotas da Galeria/agente).
Imagens sintéticas (Pillow); banco SQLite em memória."""
import base64
import io
import random
import uuid
from datetime import datetime
from types import SimpleNamespace

import pytest
from PIL import Image, ImageDraw, ImageFilter

from database import Base, SessionLocal, engine
from models import AgentLog, Conta, Customer, Machine, NVR, NVRCamera
from services import analise_imagem as ai

_TABELAS = [Base.metadata.tables[n] for n in ("contas", "client_groups", "clients", "nvrs", "nvr_cameras", "agent_logs")]


def _cena(seed=1, tamanho=(640, 360)):
    r = random.Random(seed)
    img = Image.new("RGB", tamanho, (90, 110, 130))
    d = ImageDraw.Draw(img)
    w, h = tamanho
    for _ in range(300):
        x, y = r.randrange(w), r.randrange(h)
        c = tuple(r.randrange(256) for _ in range(3))
        (d.rectangle if r.random() < .5 else d.ellipse)([x, y, x + r.randrange(5, 60), y + r.randrange(5, 60)], fill=c)
    for _ in range(120):
        d.line([r.randrange(w), r.randrange(h), r.randrange(w), r.randrange(h)], fill=(r.randrange(256),) * 3, width=2)
    return img


def _b64(img):
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=88)
    return base64.b64encode(buf.getvalue()).decode()


REF = _cena(1)
REF_B64 = _b64(REF)


# ─── Comparação ────────────────────────────────────────────────────────────

def test_mesma_cena_esta_ok_mesmo_com_brilho_diferente():
    assert ai.comparar(REF_B64, REF_B64, "dia")["status"] == "OK"
    mais_claro = Image.eval(REF, lambda v: min(255, int(v * 1.15)))
    r = ai.comparar(_b64(mais_claro), REF_B64, "dia")
    assert r["status"] == "OK" and r["semelhanca"] >= 95


def test_lente_suja_ou_desfocada():
    r = ai.comparar(_b64(REF.filter(ImageFilter.GaussianBlur(5))), REF_B64, "dia")
    assert r["status"] == "PROBLEMA"
    assert any("Nitidez caiu" in m for m in r["motivos"])


def test_tampada_ou_preta():
    r = ai.comparar(_b64(Image.new("RGB", REF.size, (4, 4, 4))), REF_B64, "noite")
    assert r["status"] == "PROBLEMA"
    assert any("Imagem lisa" in m for m in r["motivos"])


def test_camera_virada_cena_diferente():
    r = ai.comparar(_b64(_cena(2)), REF_B64, "dia")
    assert r["status"] == "PROBLEMA"
    assert any("Cena diferente" in m for m in r["motivos"])


def test_veu_do_infravermelho_a_noite():
    veu = Image.blend(REF, Image.new("RGB", REF.size, (230, 230, 230)), 0.55)
    r = ai.comparar(_b64(veu), REF_B64, "noite")
    assert any("Véu claro" in m for m in r["motivos"])


def test_mato_na_frente_de_dia():
    mato = REF.copy()
    d = ImageDraw.Draw(mato)
    rr = random.Random(5)
    for _ in range(1500):
        x, y = rr.randrange(0, 350), rr.randrange(0, 360)
        d.line([x, y, x + rr.randrange(-10, 10), y - rr.randrange(5, 30)], fill=(30, 120 + rr.randrange(80), 30), width=2)
    r = ai.comparar(_b64(mato), REF_B64, "dia")
    assert r["status"] in ("ATENCAO", "PROBLEMA")
    assert any("Mais verde" in m for m in r["motivos"])


def test_imagem_corrompida_e_sem_referencia():
    assert ai.comparar(base64.b64encode(b"\xff\xd8lixo").decode(), REF_B64, "dia")["status"] == "PROBLEMA"
    assert ai.comparar(REF_B64, None, "dia")["status"] == "SEM_REFERENCIA"


def test_resolucoes_diferentes_comparam():
    maior = REF.resize((1280, 720))
    assert ai.comparar(_b64(maior), REF_B64, "dia")["status"] == "OK"


# ─── Histórico e dias seguidos ─────────────────────────────────────────────

def _camera(**kw):
    base = dict(id=uuid.uuid4(), perfect_image_base64=REF_B64, referencia_noite_base64=REF_B64,
                day_image_base64=None, day_image_date=None, night_image_base64=None, night_image_date=None,
                analise_imagem=None)
    base.update(kw)
    return SimpleNamespace(**base)


def test_seguidos_conta_dias_com_problema_e_zera_no_ok():
    preta = _b64(Image.new("RGB", REF.size, (4, 4, 4)))
    cam = _camera()
    for dia in (15, 16, 17):
        cam.day_image_base64, cam.day_image_date = preta, datetime(2026, 12, dia, 10, 30)
        r = ai.analisar_camera(cam, "dia")
    assert r["status"] == "PROBLEMA" and r["seguidos"] == 3
    # mesma data de novo não conta duas vezes
    assert ai.analisar_camera(cam, "dia")["seguidos"] == 3
    cam.day_image_base64, cam.day_image_date = REF_B64, datetime(2026, 12, 18, 10, 30)
    r = ai.analisar_camera(cam, "dia")
    assert r["status"] == "OK" and r["seguidos"] == 0
    assert [h["dia"] for h in cam.analise_imagem["dia"]["historico"]] == [
        "2026-12-15", "2026-12-16", "2026-12-17", "2026-12-18"]
    assert ai.resumo(cam)["dia"]["status"] == "OK"
    assert "historico" not in ai.resumo(cam)["dia"]


def test_limpar_analise_so_do_periodo():
    cam = _camera(night_image_base64=REF_B64, night_image_date=datetime(2026, 12, 17, 2),
                  day_image_base64=REF_B64, day_image_date=datetime(2026, 12, 17, 10))
    ai.analisar_camera(cam, "noite")
    ai.analisar_camera(cam, "dia")
    ai.limpar_analise(cam, "dia")
    assert set(cam.analise_imagem) == {"noite"}


# ─── Rotas ─────────────────────────────────────────────────────────────────

@pytest.fixture
def db():
    Base.metadata.create_all(bind=engine, tables=_TABELAS)
    s = SessionLocal()
    try:
        yield s
    finally:
        s.close()


def _ctx():
    return SimpleNamespace(super_admin=True, conta_id=None, feito_por="teste@trilan", email="teste@trilan",
                           maquinas_permitidas=None)


def _cenario(db, ativa=True):
    conta = Conta(id=uuid.uuid4(), nome=f"Conta {uuid.uuid4().hex[:6]}", tipo="INTEGRADOR")
    cliente = Customer(id=uuid.uuid4(), conta_id=conta.id, name="Navarro")
    mid = uuid.uuid4()
    maquina = Machine(id=mid, conta_id=conta.id, customer_id=cliente.id, name="Servidor", api_key_hash=mid.hex,
                      api_key_prefix="sk_t", backup_hour=2, backup_minute=0, active=True)
    nvr = NVR(id=uuid.uuid4(), machine_id=mid, tipo="NVR", name="NVR Portaria", ip="127.0.0.1", username="x",
              password="x", active=True, analise_imagem_ativa=ativa)
    cam = NVRCamera(id=uuid.uuid4(), nvr_id=nvr.id, canal=3, nome="Portão", perfect_image_base64=REF_B64,
                    perfect_image_hora="10:30", night_image_base64=REF_B64, night_image_date=datetime(2026, 12, 17, 2))
    db.add_all([conta, cliente, maquina, nvr, cam])
    db.commit()
    return maquina, nvr, cam


def test_referencia_noturna_e_config_do_agente(db):
    from routers import equipamentos as rotas
    from routers.agent import _analise_imagem_para_agente
    from schemas import NVRCameraReferenciaNoite
    maquina, nvr, cam = _cenario(db)

    r = rotas.definir_referencia_noite(maquina.id, nvr.id, NVRCameraReferenciaNoite(canal=3), db=db, ctx=_ctx())
    assert r["tem_referencia_noite"] is True
    assert r["analise_imagem"]["noite"]["status"] == "OK"
    assert db.query(AgentLog).filter(AgentLog.message.like("%referência noturna%")).count() == 1

    db.refresh(nvr)
    itens = _analise_imagem_para_agente(nvr)
    assert itens == [{"canal": 3, "nome": "Portão", "noite": True, "noite_data": "2026-12-17", "dia_hora": "10:30",
                      "dia_data": None}]
    nvr.analise_imagem_ativa = False
    assert _analise_imagem_para_agente(nvr) is None

    r = rotas.definir_referencia_noite(maquina.id, nvr.id, NVRCameraReferenciaNoite(canal=3, remover=True),
                                       db=db, ctx=_ctx())
    assert r["tem_referencia_noite"] is False and r["analise_imagem"] is None


def test_referencia_noturna_sem_imagem_da_noite_recusa(db):
    from fastapi import HTTPException
    from routers import equipamentos as rotas
    from schemas import NVRCameraReferenciaNoite
    maquina, nvr, cam = _cenario(db)
    cam.night_image_base64 = None
    db.commit()
    with pytest.raises(HTTPException) as e:
        rotas.definir_referencia_noite(maquina.id, nvr.id, NVRCameraReferenciaNoite(canal=3), db=db, ctx=_ctx())
    assert e.value.status_code == 409


def test_ligar_verificacao_so_em_gravador_e_vms(db):
    from fastapi import HTTPException
    from routers import equipamentos as rotas
    from schemas import AnaliseImagemConfig
    maquina, nvr, _ = _cenario(db, ativa=False)
    assert rotas.configurar_analise_imagem(maquina.id, nvr.id, AnaliseImagemConfig(ativa=True), db=db, ctx=_ctx()) == {"ativa": True}
    nvr.tipo = "OLT"
    db.commit()
    with pytest.raises(HTTPException):
        rotas.configurar_analise_imagem(maquina.id, nvr.id, AnaliseImagemConfig(ativa=False), db=db, ctx=_ctx())


def test_agente_envia_imagem_do_dia_e_servidor_compara(db):
    from routers.agent import receive_night_image
    from schemas import NVRCameraNightImage
    maquina, nvr, cam = _cenario(db)
    preta = _b64(Image.new("RGB", REF.size, (4, 4, 4)))
    corpo = NVRCameraNightImage(nvr_name=nvr.name, canal=3, nome="Portão", image_base64=preta,
                                night_image_date=datetime(2026, 12, 17, 10, 30, 2), periodo="dia")
    assert receive_night_image(corpo, machine=maquina, db=db) == {"status": "ok"}
    db.refresh(cam)
    assert cam.day_image_base64 == preta and cam.night_image_base64 == REF_B64  # a da noite não muda
    assert cam.analise_imagem["dia"]["status"] == "PROBLEMA"
    assert cam.analise_imagem["dia"]["data_imagem"] == "2026-12-17T10:30:02"


def test_imagem_do_dia_de_canal_sem_galeria_e_ignorada(db):
    from routers.agent import receive_night_image
    from schemas import NVRCameraNightImage
    maquina, nvr, _ = _cenario(db)
    corpo = NVRCameraNightImage(nvr_name=nvr.name, canal=9, nome="X", image_base64=REF_B64,
                                night_image_date=datetime(2026, 12, 17, 10, 30), periodo="dia")
    assert receive_night_image(corpo, machine=maquina, db=db)["status"] == "ignored"
    assert db.query(NVRCamera).filter(NVRCamera.nvr_id == nvr.id, NVRCamera.canal == 9).count() == 0


def test_nova_referencia_de_dia_guarda_horario_e_zera_o_dia(db, monkeypatch):
    from routers import equipamentos as rotas
    from schemas import NVRCameraSetPerfect
    monkeypatch.setattr(rotas, "salvar_imagem_referencia", lambda *a, **k: None)
    maquina, nvr, cam = _cenario(db)
    cam.day_image_base64, cam.day_image_date = REF_B64, datetime(2026, 12, 17, 10, 30)
    cam.analise_imagem = {"dia": {"status": "OK"}, "noite": {"status": "OK"}}
    db.commit()

    corpo = NVRCameraSetPerfect(canal=3, nome="Portão", image_base64=REF_B64, origem="gravacao",
                                horario="2026-12-16T14:05:09")
    r = rotas.set_perfect_image(maquina.id, nvr.id, corpo, db=db, ctx=_ctx())
    assert r["perfect_image_hora"] == "14:05"
    assert r["tem_imagem_dia"] is False
    assert set(r["analise_imagem"]) == {"noite"}

    corpo = NVRCameraSetPerfect(canal=3, nome="Portão", image_base64=REF_B64, origem="arquivo")
    assert rotas.set_perfect_image(maquina.id, nvr.id, corpo, db=db, ctx=_ctx())["perfect_image_hora"] is None
