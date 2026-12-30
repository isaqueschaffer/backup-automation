"""GET /agent/config e as rotas do agente que pareiam câmeras não trazem as fotos do banco (30/12/2026: cada pedido
de configuração carregava todas as fotos das câmeras da máquina, até 98 MB, e a API passava de 1,8 GB de memória)."""
import uuid
from datetime import datetime

import pytest
from sqlalchemy import JSON, event
from sqlalchemy.dialects.postgresql import ARRAY

from database import Base, SessionLocal, engine
from models import Conta, Machine, NVR, NVRCamera
from routers import agent
from schemas import NVRCameraNightImage
from services.camera_offline import cameras_sem_fotos, ids_com_foto_de_referencia
from services.crypto_service import encrypt

FOTO = "RkZEOA=="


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
    maquina = Machine(id=mid, conta_id=conta.id, name="Servidor", api_key_hash=mid.hex, api_key_prefix="sk_t", active=True)
    vms = NVR(id=uuid.uuid4(), machine_id=mid, tipo="DIGIFORT", name="VMS", ip="10.0.0.1", username="u",
              password=encrypt("s"), active=True, analise_imagem_ativa=True)
    db.add_all([conta, maquina, vms])
    db.add_all([
        NVRCamera(id=uuid.uuid4(), nvr_id=vms.id, canal=2, nome="Garagem", ip="10.0.0.12", canal_rtsp=4,
                  night_image_base64=FOTO, night_image_date=datetime(2026, 12, 29, 2)),
        NVRCamera(id=uuid.uuid4(), nvr_id=vms.id, canal=1, nome="Portaria", ip="10.0.0.11", pasta_gravacao="P1",
                  perfect_image_base64=FOTO, perfect_image_hora="10:30", night_image_base64=FOTO,
                  night_image_date=datetime(2026, 12, 29, 2), referencia_noite_base64=FOTO,
                  referencia_noite_date=datetime(2026, 12, 20)),
    ])
    db.commit()
    ids = mid, vms.id
    db.close()

    db = SessionLocal()  # sessão nova, como numa requisição: nada carregado antes
    consultas = []

    def anotar(conn, cursor, statement, *_):
        consultas.append(statement)

    event.listen(engine, "before_cursor_execute", anotar)
    yield db, db.get(Machine, ids[0]), ids[1], consultas
    event.remove(engine, "before_cursor_execute", anotar)
    db.close()


def _colunas_de_foto(consultas):
    """Consultas que TRAZEM uma foto (a coluna no SELECT; `IS NOT NULL` no WHERE não traz)."""
    return [q for q in consultas if q.lstrip().upper().startswith("SELECT")
            and "image_base64" in q.lower().split("from")[0]]


def test_config_do_agente_nao_busca_fotos_e_mantem_o_conteudo(cenario):
    db, maquina, _, consultas = cenario
    r = agent.get_agent_config(machine=maquina, db=db)
    assert _colunas_de_foto(consultas) == []
    eq = r.equipamentos[0]
    assert [(c["canal"], c["nome"], c["ip"], c["canal_rtsp"], c["pasta_gravacao"]) for c in eq.cameras_config] == [
        (1, "Portaria", "10.0.0.11", None, "P1"), (2, "Garagem", "10.0.0.12", 4, None)]
    # Só a Portaria tem referência (de dia e de noite); a foto da noite sozinha não põe a câmera na verificação
    assert eq.analise_imagem == [{"canal": 1, "nome": "Portaria", "noite": True, "noite_data": "2026-12-29",
                                  "dia_hora": "10:30", "dia_data": None}]


def test_foto_continua_disponivel_quando_lida(cenario):
    db, _, nid, consultas = cenario
    nvr = db.get(NVR, nid)
    cams = {c.canal: c for c in cameras_sem_fotos(nvr)}
    assert _colunas_de_foto(consultas) == []
    assert nvr.cameras_status and _colunas_de_foto(consultas) == []  # a relação já está carregada, sem as fotos
    assert ids_com_foto_de_referencia(nvr, list(cams.values())) == {cams[1].id}
    assert cams[1].perfect_image_base64 == FOTO and cams[2].perfect_image_base64 is None


def test_imagem_da_noite_do_vms_grava_na_camera_certa_sem_buscar_as_fotos(cenario):
    db, maquina, nid, consultas = cenario
    db.get(NVR, nid).analise_imagem_ativa = False  # a análise compara as fotos daquela câmera: fica fora deste teste
    db.commit()
    consultas.clear()
    corpo = NVRCameraNightImage(nvr_name="VMS", canal=9, nome="Garagem", ip="10.0.0.12", canal_rtsp=4,
                                image_base64="Tk9WQQ==", night_image_date=datetime(2026, 12, 30, 2))
    assert agent.receive_night_image(corpo, machine=maquina, db=db) == {"status": "ok"}
    assert _colunas_de_foto(consultas) == []
    db.expire_all()
    fotos = {c.canal: c.night_image_base64 for c in db.query(NVRCamera).filter(NVRCamera.nvr_id == nid)}
    assert fotos == {1: FOTO, 2: "Tk9WQQ=="}


def test_objeto_fora_da_sessao_usa_o_que_ja_tem():
    cam = NVRCamera(id=uuid.uuid4(), canal=1, nome="A", perfect_image_base64=FOTO)
    nvr = NVR(id=uuid.uuid4(), tipo="NVR", name="N", cameras_status=[cam])
    assert cameras_sem_fotos(nvr) == [cam] and ids_com_foto_de_referencia(nvr, [cam]) == {cam.id}
