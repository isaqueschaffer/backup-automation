"""Verificação diária da imagem das câmeras: compara a imagem do dia com a referência de dia (a "ideal") e a imagem
da noite com a referência noturna, para achar lente suja, teia, embaçamento, mato na frente, câmera virada ou imagem
corrompida.

Tudo com Pillow (já vem com o reportlab), sem numpy: as duas imagens são reduzidas para LARGURA x ALTURA em tons de
cinza e comparadas por blocos. Os limites são heurísticos: na fase de observação o resultado só aparece na Galeria
(nenhum aviso); depois de conferidos com câmeras reais, viram aviso e chamado.

Cada período ("dia" ou "noite") guarda em `NVRCamera.analise_imagem[periodo]` o último resultado e um histórico curto
(um por data), de onde sai `seguidos`: quantos dias seguidos com problema, para avisar só o que se repete.
"""
from __future__ import annotations

import base64
import binascii
import io
import logging
from datetime import datetime
from typing import Optional

from PIL import Image, ImageChops, ImageFilter, ImageStat

logger = logging.getLogger(__name__)

PERIODOS = ("dia", "noite")
LARGURA, ALTURA = 320, 180
GRADE_X, GRADE_Y = 8, 6  # 48 blocos de 40 x 30
HISTORICO_MAX = 14
HORA_PADRAO_DIA = "12:00"  # referência sem horário conhecido (enviada do computador ou anterior a esta versão)

# Limites (fase de observação: ajustar com as câmeras reais)
DESVIO_UNIFORME = 6.0         # desvio padrão do cinza abaixo disso: imagem lisa (tampada, preta, sem vídeo)
NITIDEZ_PROBLEMA = 0.45       # nitidez atual / referência
NITIDEZ_ATENCAO = 0.65
CONTRASTE_VEU = 0.6           # contraste atual / referência com o brilho subindo: véu (sujeira com infravermelho)
BRILHO_VEU = 1.1
REFLEXO_PP = 4.0              # aumento (pontos percentuais) de pixels estourados (>= 245): teia, inseto, sujeira
VERDE_PP = 12.0               # aumento (pontos percentuais) de pixels verdes de dia: mato, galho
CORR_BLOCO = 0.45             # correlação mínima de um bloco com textura para contar como "igual"
CENA_PROBLEMA = 0.5           # fração de blocos diferentes
CENA_ATENCAO = 0.25
LISO_BLOCO = 3.0              # desvio do bloco abaixo disso: bloco sem detalhe
LISO_PP = 30.0                # aumento (pontos percentuais) de blocos sem detalhe: cobertura ou imagem corrompida

_LAPLACE = ImageFilter.Kernel((3, 3), [0, 1, 0, 1, -4, 1, 0, 1, 0], scale=1, offset=128)


def abrir(b64: Optional[str]) -> Optional[Image.Image]:
    """Imagem do base64 (com ou sem prefixo data:), já carregada; None se não abrir."""
    if not b64:
        return None
    try:
        dados = base64.b64decode(b64.split(",", 1)[1] if b64.startswith("data:") else b64, validate=False)
        img = Image.open(io.BytesIO(dados))
        img.load()
        return img.convert("RGB")
    except (binascii.Error, ValueError, OSError, Image.DecompressionBombError):
        return None


def _caixas() -> list:
    """Retângulos (esquerda, topo, direita, base) dos blocos da grade, linha a linha."""
    bw, bh = LARGURA // GRADE_X, ALTURA // GRADE_Y
    return [(gx * bw, gy * bh, (gx + 1) * bw, (gy + 1) * bh) for gy in range(GRADE_Y) for gx in range(GRADE_X)]


def _bloco(a: Image.Image, b: Image.Image, caixa) -> tuple:
    """(desvio do bloco em `a`, desvio em `b`, correlação de Pearson entre eles ou None se um é liso). A correlação
    não muda com brilho e contraste: mede se a cena é a mesma. Cálculo pelo Pillow (C): E[ab] sai de multiply,
    que divide por 255 e trunca (corrigido somando 0,5 em média)."""
    ba, bb = a.crop(caixa), b.crop(caixa)
    sa, sb = ImageStat.Stat(ba), ImageStat.Stat(bb)
    da, db = sa.stddev[0], sb.stddev[0]
    if da < LISO_BLOCO or db < LISO_BLOCO:
        return da, db, None
    e_ab = (ImageStat.Stat(ImageChops.multiply(ba, bb)).mean[0] + 0.5) * 255.0  # multiply trunca: +0,5 em média
    cov = e_ab - sa.mean[0] * sb.mean[0]
    return da, db, max(-1.0, min(1.0, cov / (da * db)))


def _pct(mascara: Image.Image) -> float:
    """Percentual (0-100) de pixels acesos (255) numa máscara de tons de cinza."""
    return ImageStat.Stat(mascara).mean[0] / 2.55


def _verde(img: Image.Image) -> Image.Image:
    """Máscara dos pixels claramente verdes (G passa R e B em mais de 15): folhagem."""
    r, g, b = img.split()
    acima = lambda x: x.point(lambda p: 255 if p > 15 else 0)  # noqa: E731
    return ImageChops.multiply(acima(ImageChops.subtract(g, r)), acima(ImageChops.subtract(g, b)))


def medir(img: Image.Image) -> dict:
    """Métricas de uma imagem só (já reduzida pelo chamador)."""
    cinza = img.convert("L")
    st = ImageStat.Stat(cinza)
    nitidez = ImageStat.Stat(cinza.filter(_LAPLACE)).var[0]
    pequena = img.resize((LARGURA // 2, ALTURA // 2))
    return {
        "brilho": round(st.mean[0], 1),
        "contraste": round(st.stddev[0], 1),
        "nitidez": round(nitidez, 1),
        "estourados_pct": round(_pct(cinza.point(lambda p: 255 if p >= 245 else 0)), 2),
        "verde_pct": round(_pct(_verde(pequena)), 2),
    }


def comparar(atual_b64: Optional[str], referencia_b64: Optional[str], periodo: str) -> dict:
    """Compara a imagem do período com a referência dele. Devolve status (OK | ATENCAO | PROBLEMA | SEM_REFERENCIA),
    motivos (texto para o painel), semelhanca (0-100) e as métricas usadas."""
    if not referencia_b64:
        return {"status": "SEM_REFERENCIA", "motivos": [], "semelhanca": None, "metricas": {}}
    atual = abrir(atual_b64)
    if atual is None:
        return {"status": "PROBLEMA", "motivos": ["Imagem corrompida: o arquivo capturado não abre"],
                "semelhanca": 0, "metricas": {}}
    ref = abrir(referencia_b64)
    if ref is None:
        return {"status": "SEM_REFERENCIA", "motivos": ["A imagem de referência não abre: defina de novo"],
                "semelhanca": None, "metricas": {}}

    atual = atual.resize((LARGURA, ALTURA))
    ref = ref.resize((LARGURA, ALTURA))
    m_at, m_ref = medir(atual), medir(ref)

    cinza_at, cinza_ref = atual.convert("L"), ref.convert("L")
    correlacoes, diferentes, com_textura = [], 0, 0
    lisos_at = lisos_ref = 0
    caixas = _caixas()
    for caixa in caixas:
        da, dr, c = _bloco(cinza_at, cinza_ref, caixa)
        lisos_at += da < LISO_BLOCO
        lisos_ref += dr < LISO_BLOCO
        if dr < LISO_BLOCO:
            continue  # céu, parede lisa: não diz nada sobre a cena
        com_textura += 1
        correlacoes.append(max(0.0, c or 0.0))
        if c is None or c < CORR_BLOCO:
            diferentes += 1
    total = len(caixas)
    cena_dif = diferentes / com_textura if com_textura else 0.0
    semelhanca = round(100 * sum(correlacoes) / len(correlacoes)) if correlacoes else None
    lisos_pp = 100.0 * (lisos_at - lisos_ref) / total

    nitidez_rel = m_at["nitidez"] / m_ref["nitidez"] if m_ref["nitidez"] > 1 else None
    contraste_rel = m_at["contraste"] / m_ref["contraste"] if m_ref["contraste"] > 1 else None
    brilho_rel = m_at["brilho"] / m_ref["brilho"] if m_ref["brilho"] > 1 else None

    problemas, atencao = [], []
    if m_at["contraste"] < DESVIO_UNIFORME and m_ref["contraste"] >= DESVIO_UNIFORME * 2:
        problemas.append("Imagem lisa (tampada, preta ou sem vídeo)")
    if lisos_pp >= LISO_PP:
        problemas.append(f"{round(lisos_pp)}% da imagem sem detalhe (coberta ou corrompida)")
    if nitidez_rel is not None and nitidez_rel < NITIDEZ_PROBLEMA:
        problemas.append(f"Nitidez caiu {round(100 * (1 - nitidez_rel))}% (lente suja, embaçada ou desfocada)")
    elif nitidez_rel is not None and nitidez_rel < NITIDEZ_ATENCAO:
        atencao.append(f"Nitidez caiu {round(100 * (1 - nitidez_rel))}%")
    if periodo == "noite":
        if contraste_rel is not None and brilho_rel is not None and contraste_rel < CONTRASTE_VEU and brilho_rel > BRILHO_VEU:
            problemas.append("Véu claro na imagem (sujeira ou umidade na lente refletindo o infravermelho)")
        reflexo = m_at["estourados_pct"] - m_ref["estourados_pct"]
        if reflexo >= REFLEXO_PP:
            atencao.append(f"Pontos de reflexo do infravermelho (+{round(reflexo, 1)}% da imagem): teia, inseto ou sujeira perto da lente")
    else:
        verde = m_at["verde_pct"] - m_ref["verde_pct"]
        if verde >= VERDE_PP:
            atencao.append(f"Mais verde que na referência (+{round(verde)}% da imagem): possível mato ou galho na frente")
    if com_textura >= 6:
        if cena_dif >= CENA_PROBLEMA:
            problemas.append(f"Cena diferente da referência em {round(100 * cena_dif)}% da imagem (câmera virada ou obstruída)")
        elif cena_dif >= CENA_ATENCAO:
            atencao.append(f"Parte da imagem diferente da referência ({round(100 * cena_dif)}%)")

    status = "PROBLEMA" if problemas else "ATENCAO" if atencao else "OK"
    return {
        "status": status,
        "motivos": problemas + atencao,
        "semelhanca": semelhanca,
        "metricas": {
            "atual": m_at, "referencia": m_ref,
            "nitidez_rel": round(nitidez_rel, 2) if nitidez_rel is not None else None,
            "contraste_rel": round(contraste_rel, 2) if contraste_rel is not None else None,
            "cena_diferente_pct": round(100 * cena_dif), "lisos_pp": round(lisos_pp, 1),
        },
    }


def _referencia(camera, periodo: str) -> Optional[str]:
    return camera.perfect_image_base64 if periodo == "dia" else camera.referencia_noite_base64


def _imagem(camera, periodo: str) -> Optional[str]:
    return camera.day_image_base64 if periodo == "dia" else camera.night_image_base64


def _data_da_imagem(camera, periodo: str) -> Optional[datetime]:
    return camera.day_image_date if periodo == "dia" else camera.night_image_date


def analisar_camera(camera, periodo: str, agora: Optional[datetime] = None) -> Optional[dict]:
    """Compara a imagem atual do período com a referência dele e guarda o resultado em `camera.analise_imagem`.
    Sem imagem do período, não faz nada (None). Sem referência, guarda SEM_REFERENCIA. Não faz commit."""
    if periodo not in PERIODOS or not _imagem(camera, periodo):
        return None
    try:
        r = comparar(_imagem(camera, periodo), _referencia(camera, periodo), periodo)
    except Exception:
        logger.exception("Falha ao analisar a imagem (%s) da câmera %s", periodo, getattr(camera, "id", None))
        return None
    agora = agora or datetime.utcnow()
    quando = _data_da_imagem(camera, periodo) or agora
    r["data_imagem"] = quando.strftime("%Y-%m-%dT%H:%M:%S")
    r["analisado_em"] = agora.strftime("%Y-%m-%dT%H:%M:%S")

    todos = dict(camera.analise_imagem or {})
    anterior = todos.get(periodo) or {}
    dia = quando.strftime("%Y-%m-%d")
    historico = [h for h in (anterior.get("historico") or []) if h.get("dia") != dia]
    if r["status"] != "SEM_REFERENCIA":
        historico.append({"dia": dia, "status": r["status"], "semelhanca": r["semelhanca"]})
    historico = sorted(historico, key=lambda h: h["dia"])[-HISTORICO_MAX:]
    seguidos = 0
    for h in reversed(historico):
        if h["status"] == "OK":
            break
        seguidos += 1
    r["seguidos"] = seguidos if r["status"] not in ("OK", "SEM_REFERENCIA") else 0
    r["historico"] = historico
    todos[periodo] = r
    camera.analise_imagem = todos  # atribuição nova: o SQLAlchemy só grava JSON trocado
    return r


def limpar_analise(camera, periodo: str) -> None:
    """Referência trocada: o histórico do período comparava com a antiga e deixa de valer."""
    todos = dict(camera.analise_imagem or {})
    if todos.pop(periodo, None) is not None:
        camera.analise_imagem = todos or None


def resumo(camera) -> Optional[dict]:
    """O que a Galeria mostra: por período, status, motivos, semelhança, dias seguidos e data da imagem."""
    dados = camera.analise_imagem or {}
    out = {}
    for p in PERIODOS:
        r = dados.get(p)
        if r:
            out[p] = {k: r.get(k) for k in ("status", "motivos", "semelhanca", "seguidos", "data_imagem", "analisado_em")}
    return out or None
