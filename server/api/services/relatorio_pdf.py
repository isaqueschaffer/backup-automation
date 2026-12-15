"""PDF de um equipamento (botão "PDF" do card): ONUs de uma OLT, câmeras de um NVR/Digifort/Defense e ramais/troncos
de um PABX, sempre a partir da ÚLTIMA leitura guardada (sem pedir leitura nova ao agente). O cabeçalho mostra a hora
dessa leitura em horário de Brasília (UTC-3, o servidor guarda UTC; REGRA-001/005).

Este módulo só monta o PDF a partir de dicionários: quem busca os dados é a rota (routers/equipamentos.py).
Fonte Helvetica (padrão do PDF, cobre os acentos do português), então não depende de fonte instalada no servidor."""
from datetime import datetime, timedelta
from io import BytesIO
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

AZUL = colors.HexColor("#1e3a5f")
CINZA = colors.HexColor("#f1f4f8")
VERDE = "#15803d"
VERMELHO = "#b91c1c"
AMBAR = "#b45309"
LARGURA = A4[0] - 30 * mm
FUSO_BRASILIA = timedelta(hours=3)

TIPOS_COM_PDF = ("OLT", "NVR", "DIGIFORT", "DEFENSE", "PABX")

_ss = getSampleStyleSheet()
_TITULO = ParagraphStyle("titulo", parent=_ss["Title"], textColor=AZUL, fontSize=18, alignment=0, spaceAfter=2)
_SUB = ParagraphStyle("sub", parent=_ss["Normal"], textColor=colors.grey, fontSize=9)
_SECAO = ParagraphStyle("secao", parent=_ss["Heading2"], textColor=AZUL, fontSize=12, spaceBefore=10, spaceAfter=4)
_CELULA = ParagraphStyle("celula", parent=_ss["Normal"], fontSize=8, leading=10)
_CABECALHO = ParagraphStyle("cabecalho", parent=_CELULA, textColor=colors.white, fontName="Helvetica-Bold")


def _t(valor: Any, vazio: str = "—") -> str:
    texto = "" if valor is None else str(valor).strip()
    return escape(texto) if texto else vazio


def hora_brasilia(texto: Any) -> str:
    """'2026-12-15T17:31:00' (UTC) -> '15/12/2026 14:31'. Sem data válida: 'sem leitura'."""
    try:
        data = datetime.strptime(str(texto or "")[:19], "%Y-%m-%dT%H:%M:%S")
    except ValueError:
        return "sem leitura"
    return (data - FUSO_BRASILIA).strftime("%d/%m/%Y %H:%M")


def _status(rotulo: str, cor: str) -> str:
    return f"<font color='{cor}'><b>{escape(rotulo)}</b></font>"


def _resumo(itens: Sequence[Tuple[str, Any, str]]) -> Table:
    celulas = [[Paragraph(
        f"<font size=16 color='{cor}'><b>{valor}</b></font><br/><font size=7.5 color='grey'>{escape(rotulo)}</font>",
        _ss["Normal"]) for rotulo, valor, cor in itens]]
    tabela = Table(celulas, colWidths=[LARGURA / len(itens)] * len(itens))
    tabela.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), CINZA), ("BOX", (0, 0), (-1, -1), .5, colors.lightgrey),
        ("INNERGRID", (0, 0), (-1, -1), .5, colors.white),
        ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
    ]))
    return tabela


def _tabela(cabecalho: Sequence[str], linhas: Sequence[Sequence[str]], pesos: Sequence[float]) -> Table:
    """Células em HTML simples (já escapado por quem monta); o cabeçalho se repete em cada página."""
    dados = [[Paragraph(c, _CABECALHO) for c in cabecalho]]
    dados += [[Paragraph(c, _CELULA) for c in linha] for linha in linhas]
    tabela = Table(dados, colWidths=[LARGURA * p for p in pesos], repeatRows=1)
    tabela.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), AZUL), ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, CINZA]),
        ("GRID", (0, 0), (-1, -1), .25, colors.lightgrey), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
    ]))
    return tabela


def _cabecalho_pagina(titulo: str, partes: Iterable[Optional[str]]) -> List[Any]:
    return [Paragraph(escape(titulo), _TITULO), Paragraph("  |  ".join(escape(p) for p in partes if p), _SUB),
            Spacer(1, 4 * mm)]


def _vazio(texto: str) -> Paragraph:
    return Paragraph(escape(texto), _SUB)


# ─── OLT ────────────────────────────────────────────────────────────────

_ESTADOS_ONU = {"ONLINE": ("Online", VERDE), "OFFLINE": ("Offline", VERMELHO),
                "SEM_ENERGIA": ("Sem energia", AMBAR), "FALHA": ("Falha", VERMELHO)}


def _porta(onu: Dict[str, Any]) -> str:
    slot, pon, numero = onu.get("slot"), onu.get("pon"), onu.get("onu")
    partes = [str(p) for p in (slot, pon, numero) if p is not None]
    return "/".join(partes) if partes else "—"


def _dbm(valor: Any) -> str:
    return f"{valor} dBm" if isinstance(valor, (int, float)) else "—"


def _blocos_olt(status: Dict[str, Any], equipamento: str, contexto: List[Optional[str]]) -> List[Any]:
    olts = [o for o in (status.get("olts") or []) if isinstance(o, dict)]
    historia: List[Any] = []
    if not olts:
        return _cabecalho_pagina(f"OLT {equipamento}", contexto) + [_vazio("O agente ainda não enviou a lista de ONUs.")]
    for i, olt in enumerate(olts):
        if i:
            historia.append(PageBreak())
        onus = [o for o in (olt.get("onus") or []) if isinstance(o, dict)]
        fora = [o for o in onus if o.get("estado") in ("OFFLINE", "SEM_ENERGIA", "FALHA")]
        online = [o for o in onus if o.get("estado") == "ONLINE"]
        outras = len(onus) - len(fora) - len(online)

        def chave(o):
            return (str(o.get("nome") or "").lower(), str(o.get("mac") or o.get("serial") or ""))

        titulo = f"OLT {olt.get('nome') or equipamento}"
        historia += _cabecalho_pagina(titulo, contexto + [f"IP {olt['ip']}" if olt.get("ip") else None,
                                                          f"Leitura de {hora_brasilia(olt.get('coletado_em') or status.get('atualizado_em'))}"])
        if olt.get("erro"):
            historia.append(Paragraph(f"<font color='{VERMELHO}'>Erro na última leitura: {_t(olt['erro'])}</font>", _CELULA))
            historia.append(Spacer(1, 3 * mm))
        resumo = [("ONUs", len(onus), "#1e3a5f"), ("Online", len(online), VERDE), ("Offline / sem energia / falha", len(fora), VERMELHO)]
        if outras:
            resumo.append(("Sem estado", outras, AMBAR))
        historia.append(_resumo(resumo))

        historia.append(Paragraph(f"ONUs offline ({len(fora)})", _SECAO))
        if fora:
            linhas = [[_t(o.get("nome")), _t(o.get("mac") or o.get("serial")), _porta(o),
                       _status(*_ESTADOS_ONU[o["estado"]])] for o in sorted(fora, key=chave)]
            historia.append(_tabela(["Nome", "MAC / Serial", "Porta", "Status"], linhas, [.42, .26, .14, .18]))
        else:
            historia.append(_vazio("Nenhuma ONU offline."))

        historia.append(Paragraph(f"ONUs online ({len(online)})", _SECAO))
        if online:
            linhas = [[_t(o.get("nome")), _t(o.get("mac") or o.get("serial")), _porta(o), _status("Online", VERDE),
                       _dbm(o.get("sinal_onu_dbm"))] for o in sorted(online, key=chave)]
            historia.append(_tabela(["Nome", "MAC / Serial", "Porta", "Status", "Sinal"], linhas, [.36, .24, .12, .12, .16]))
        else:
            historia.append(_vazio("Nenhuma ONU online."))
    return historia


# ─── Câmeras (NVR, Digifort, Defense) ───────────────────────────────────

def _situacao_camera(c: Dict[str, Any]) -> str:
    """OFFLINE, SEM_GRAVACAO, ONLINE (gravando) ou ONLINE_SEM_INFO (online, gravação não verificada)."""
    comunicacao = str(c.get("status_comunicacao") or "").upper()
    if comunicacao != "ONLINE":
        return "OFFLINE" if comunicacao == "OFFLINE" else "SEM_LEITURA"
    return "SEM_GRAVACAO" if c.get("status_gravacao") == "SEM_GRAVACAO" else "ONLINE"


def _tempo(segundos: Any) -> str:
    if not isinstance(segundos, (int, float)) or segundos <= 0:
        return ""
    minutos = int(segundos // 60)
    if minutos < 60:
        return f"{max(minutos, 1)} min"
    horas = minutos // 60
    return f"{horas} h" if horas < 48 else f"{horas // 24} dias"


def _blocos_cameras(cameras: List[Dict[str, Any]], equipamento: str, tipo: str, contexto: List[Optional[str]],
                    leitura: Optional[str]) -> List[Any]:
    rotulo = {"NVR": "NVR/DVR", "DIGIFORT": "Digifort", "DEFENSE": "Defense IA"}.get(tipo, tipo)
    # O online/offline vem do agente o tempo todo, sem hora guardada; só a verificação da gravação tem hora
    verificada = f"Gravação verificada em {hora_brasilia(leitura)}" if leitura else "Gravação ainda não verificada"
    blocos = _cabecalho_pagina(f"{rotulo} {equipamento}", contexto + [verificada])
    if not cameras:
        return blocos + [_vazio("Nenhuma câmera reportada para este equipamento ainda.")]
    situacoes = [_situacao_camera(c) for c in cameras]
    online = situacoes.count("ONLINE") + situacoes.count("SEM_GRAVACAO")
    resumo = [("Câmeras", len(cameras), "#1e3a5f"), ("Online", online, VERDE),
              ("Offline", situacoes.count("OFFLINE"), VERMELHO), ("Sem gravação", situacoes.count("SEM_GRAVACAO"), AMBAR)]
    if situacoes.count("SEM_LEITURA"):
        resumo.append(("Sem leitura", situacoes.count("SEM_LEITURA"), "#6b7280"))
    blocos.append(_resumo(resumo))
    blocos.append(Paragraph("Câmeras", _SECAO))
    ordem = {"OFFLINE": 0, "SEM_GRAVACAO": 1, "SEM_LEITURA": 2, "ONLINE": 3}
    linhas = []
    for c, s in sorted(zip(cameras, situacoes), key=lambda p: (ordem[p[1]], p[0].get("canal") or 0)):
        if s == "OFFLINE":
            status = _status("Offline", VERMELHO) + (f" há {_tempo(c.get('offline_segundos'))}" if _tempo(c.get("offline_segundos")) else "")
        elif s == "SEM_LEITURA":
            status = "—"
        else:
            status = _status("Online", VERDE)
        gravacao = "—" if s in ("OFFLINE", "SEM_LEITURA") else (
            _status("Sem gravação", AMBAR) if s == "SEM_GRAVACAO" else
            ("Gravando" if c.get("status_gravacao") == "COM_GRAVACAO" else "—"))
        linhas.append([_t(c.get("canal")), _t(c.get("nome")), _t(c.get("ip")), status, gravacao])
    blocos.append(_tabela(["Canal", "Nome da câmera", "IP", "Status", "Gravação"], linhas, [.09, .37, .2, .18, .16]))
    return blocos


# ─── PABX ───────────────────────────────────────────────────────────────

_SITUACAO_PABX = {"ONLINE": ("Online", VERDE), "OFFLINE": ("Offline", VERMELHO),
                  "SEM_MONITORAMENTO": ("Sem monitoramento", "#6b7280")}


def _status_pabx(item: Dict[str, Any]) -> str:
    rotulo, cor = _SITUACAO_PABX.get(str(item.get("status") or "").upper(), ("—", "#6b7280"))
    return _status(rotulo, cor) if rotulo != "—" else "—"


def _blocos_pabx(status: Dict[str, Any], equipamento: str, contexto: List[Optional[str]]) -> List[Any]:
    blocos = _cabecalho_pagina(f"PABX {equipamento}", contexto + [f"Leitura de {hora_brasilia(status.get('atualizado_em'))}"])
    ramais = [r for r in (status.get("ramais") or []) if isinstance(r, dict)]
    troncos = [t for t in (status.get("troncos") or []) if isinstance(t, dict) and not t.get("desativado")]
    if not ramais and not troncos:
        return blocos + [_vazio("O agente ainda não enviou a leitura deste PABX.")]
    if status.get("erro"):
        blocos.append(Paragraph(f"<font color='{VERMELHO}'>Erro na última leitura: {_t(status['erro'])}</font>", _CELULA))
        blocos.append(Spacer(1, 3 * mm))
    fora = sum(1 for r in ramais if r.get("status") == "OFFLINE")
    troncos_fora = sum(1 for t in troncos if t.get("status") == "OFFLINE")
    blocos.append(_resumo([("Ramais", len(ramais), "#1e3a5f"), ("Online", sum(1 for r in ramais if r.get("status") == "ONLINE"), VERDE),
                           ("Offline", fora, VERMELHO),
                           ("Troncos fora", f"{troncos_fora}/{len(troncos)}", VERMELHO if troncos_fora else VERDE)]))
    blocos.append(Paragraph(f"Ramais ({len(ramais)})", _SECAO))
    if ramais:
        ordem = sorted(ramais, key=lambda r: (r.get("status") != "OFFLINE", str(r.get("numero") or "")))
        linhas = [[_t(r.get("numero")), _t(r.get("nome")), _t(r.get("ip")), _status_pabx(r)] for r in ordem]
        blocos.append(_tabela(["Ramal", "Nome", "IP", "Status"], linhas, [.14, .4, .26, .2]))
    else:
        blocos.append(_vazio("Nenhum ramal na leitura."))
    blocos.append(Paragraph(f"Troncos ({len(troncos)})", _SECAO))
    if troncos:
        linhas = [[_t(t.get("nome") or t.get("peer")), _t(t.get("ip")), _status_pabx(t)]
                  for t in sorted(troncos, key=lambda t: t.get("status") != "OFFLINE")]
        blocos.append(_tabela(["Tronco", "IP", "Status"], linhas, [.45, .3, .25]))
    else:
        blocos.append(_vazio("Nenhum tronco na leitura."))
    return blocos


# ─── Montagem ───────────────────────────────────────────────────────────

def gerar_pdf(tipo: str, equipamento: str, cliente: Optional[str], maquina: Optional[str], ip: Optional[str],
              dados: Dict[str, Any], agora: Optional[datetime] = None) -> bytes:
    """`dados`: OLT -> `olt_status`; PABX -> `pabx_status`; câmeras -> {"cameras": [...], "leitura": "<iso UTC>"}.
    Levanta ValueError para tipo sem relatório."""
    tipo = (tipo or "").upper()
    if tipo not in TIPOS_COM_PDF:
        raise ValueError(f"Tipo sem relatório em PDF: {tipo}")
    contexto = [f"Cliente: {cliente}" if cliente else None, f"Máquina: {maquina}" if maquina else None,
                f"IP {ip}" if ip and tipo not in ("OLT",) else None]
    if tipo == "OLT":
        blocos = _blocos_olt(dados or {}, equipamento, contexto[:2])
    elif tipo == "PABX":
        blocos = _blocos_pabx(dados or {}, equipamento, contexto)
    else:
        blocos = _blocos_cameras((dados or {}).get("cameras") or [], equipamento, tipo, contexto, (dados or {}).get("leitura"))

    gerado = ((agora or datetime.utcnow()) - FUSO_BRASILIA).strftime("%d/%m/%Y %H:%M")

    def rodape(canvas, doc):
        canvas.saveState()
        canvas.setFont("Helvetica", 7.5)
        canvas.setFillColor(colors.grey)
        canvas.drawString(15 * mm, 9 * mm, f"Trilan Integrations - relatório gerado em {gerado} (horário de Brasília)")
        canvas.drawRightString(A4[0] - 15 * mm, 9 * mm, f"Página {doc.page}")
        canvas.restoreState()

    saida = BytesIO()
    SimpleDocTemplate(saida, pagesize=A4, leftMargin=15 * mm, rightMargin=15 * mm, topMargin=15 * mm,
                      bottomMargin=16 * mm, title=f"{tipo} {equipamento}").build(blocos, onFirstPage=rodape, onLaterPages=rodape)
    return saida.getvalue()


def nome_do_arquivo(tipo: str, equipamento: str, agora: Optional[datetime] = None) -> str:
    base = "".join(c if c.isalnum() else "_" for c in f"{tipo}_{equipamento}").strip("_") or "equipamento"
    return f"{base}_{((agora or datetime.utcnow()) - FUSO_BRASILIA).strftime('%Y-%m-%d')}.pdf"
