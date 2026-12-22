"""Canal do DVR/NVR das câmeras da Galeria do Defense: a planilha não o traz, então a importação e a leitura das
câmeras o completam pelo relatório do agente (sem ele, canal de IP repetido não captura)."""
import sys
import uuid
from pathlib import Path
from types import SimpleNamespace

API_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(API_DIR))

from services.galeria_vms import aprender_canais_rtsp, bloqueada_por_ip_compartilhado, canal_do_relatorio


def _cam(nome, canal, ip, canal_rtsp=None):
    return SimpleNamespace(id=uuid.uuid4(), nome=nome, canal=canal, ip=ip, canal_rtsp=canal_rtsp)


RELATORIO = [
    {"nome": "TERRENO 01", "ip": "192.168.75.10"},
    {"nome": "DVR-CATANDUVA - FRENTE ENTRADA", "ip": "10.0.40.47", "canal_rtsp": 1},
    {"nome": "DVR-CATANDUVA - LATERAL CASA 01", "ip": "10.0.40.47", "canal_rtsp": 2},
    {"nome": "ESTOQUE CATANDUVA - GARAGEM INTERNA", "ip": "10.0.40.41", "canal_rtsp": "6"},
]


def test_canais_de_ip_repetido_aprendem_o_canal_e_deixam_de_ser_bloqueados():
    frente = _cam("DVR-CATANDUVA - FRENTE ENTRADA", 12, "10.0.40.47")
    lateral = _cam("dvr catanduva - lateral casa 01", 13, "10.0.40.47")  # pontuação e maiúsculas não importam
    galeria = [frente, lateral]
    assert bloqueada_por_ip_compartilhado(frente, galeria)
    assert aprender_canais_rtsp(galeria, RELATORIO) == 2
    assert (frente.canal_rtsp, lateral.canal_rtsp) == (1, 2)
    assert not bloqueada_por_ip_compartilhado(frente, galeria)


def test_canal_unico_do_gravador_tambem_aprende():
    # Sem o canal, a câmera sozinha no IP do gravador capturava sempre o canal 1 dele
    garagem = _cam("ESTOQUE CATANDUVA - GARAGEM INTERNA", 17, "10.0.40.41")
    assert aprender_canais_rtsp([garagem], RELATORIO) == 1
    assert garagem.canal_rtsp == 6


def test_nao_troca_canal_informado_nem_inventa():
    manual = _cam("DVR-CATANDUVA - FRENTE ENTRADA", 12, "10.0.40.47", canal_rtsp=3)
    ipc = _cam("TERRENO 01", 3, "192.168.75.10")
    outra = _cam("DVR-CATANDUVA - FRENTE", 14, "10.0.40.47")  # nome só parecido
    assert aprender_canais_rtsp([manual, ipc, outra], RELATORIO) == 0
    assert (manual.canal_rtsp, ipc.canal_rtsp, outra.canal_rtsp) == (3, None, None)


def test_ip_diferente_ou_canal_invalido_nao_vale():
    assert canal_do_relatorio("DVR-CATANDUVA - FRENTE ENTRADA", "10.0.40.99", RELATORIO) is None
    assert canal_do_relatorio("X", "1.1.1.1", [{"nome": "X", "ip": "1.1.1.1", "canal_rtsp": 0}]) is None
    assert canal_do_relatorio("X", "1.1.1.1", [{"nome": "X", "ip": "1.1.1.1", "canal_rtsp": 999}]) is None
    # relatório sem IP (N/A) casa só pelo nome
    assert canal_do_relatorio("X", "1.1.1.1", [{"nome": "X", "ip": "N/A", "canal_rtsp": 4}]) == 4
    assert canal_do_relatorio("X", "1.1.1.1", None) is None
