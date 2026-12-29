"""Os três relatórios em PDF: o de um equipamento (botão "PDF" do card), o geral de um Cliente/Setor e o de período
(botão "Relatório" da Visão Geral e anexo do e-mail diário). Os três começam pela situação atual: quantos itens estão
com problema, quais e há quanto tempo (services/situacao_atual.py). Depois vem o resto: a lista completa nos dois
primeiros e, no de período, o histórico, sempre no final.

Usa a ÚLTIMA leitura guardada (sem pedir leitura nova ao agente). O cabeçalho mostra a hora dessa leitura em horário
de Brasília (UTC-3, o servidor guarda UTC; REGRA-001/005).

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
from reportlab.platypus import CondPageBreak, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from services.gravacao_camera import (
    ROTULO_SEM_GRAVACAO_HOJE,
    ROTULO_SEM_GRAVACAO_PROLONGADA,
    sem_gravacao_prolongada,
)

AZUL = colors.HexColor("#1e3a5f")
CINZA = colors.HexColor("#f1f4f8")
VERDE = "#15803d"
VERMELHO = "#b91c1c"
AMBAR = "#b45309"
NEUTRO = "#6b7280"
_COR_NIVEL = {"critico": VERMELHO, "atencao": AMBAR, "neutro": NEUTRO}
LARGURA = A4[0] - 30 * mm
FUSO_BRASILIA = timedelta(hours=3)

TIPOS_COM_PDF = ("OLT", "NVR", "DIGIFORT", "DEFENSE", "PABX", "ANTENA")
MAX_ITENS_SITUACAO = 300   # por situação e equipamento, no relatório de período (os que estão assim há mais tempo)

_ss = getSampleStyleSheet()
_TITULO = ParagraphStyle("titulo", parent=_ss["Title"], textColor=AZUL, fontSize=18, alignment=0, spaceAfter=2)
_SUB = ParagraphStyle("sub", parent=_ss["Normal"], textColor=colors.grey, fontSize=9)
_SECAO = ParagraphStyle("secao", parent=_ss["Heading2"], textColor=AZUL, fontSize=12, spaceBefore=10, spaceAfter=4)
_GRUPO = ParagraphStyle("grupo", parent=_SECAO, fontSize=10.5, spaceBefore=8, spaceAfter=3)
_SITUACAO = ParagraphStyle("situacao", parent=_ss["Normal"], fontName="Helvetica-Bold", fontSize=9, leading=12,
                           spaceBefore=6, spaceAfter=3)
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
        ("INNERGRID", (0, 0), (-1, -1), .5, colors.white), ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 9),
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


# ─── Situação atual (blocos de services/situacao_atual.py) ──────────────

# Larguras de Nome + campos + "Há quanto tempo" + "Desde", conforme o número de campos da situação
_LARGURAS_SITUACAO = {0: (.66, .17, .17), 1: (.47, .2, .16, .17), 2: (.35, .14, .18, .16, .17),
                      3: (.27, .1, .18, .12, .16, .17)}


def _erro_do_bloco(b: Dict[str, Any]) -> List[Any]:
    if not b.get("erro"):
        return []
    ha = f" (há {b['erro_ha']})" if b.get("erro_ha") else ""
    return [Paragraph(f"<font color='{VERMELHO}'>Erro na última leitura{_t(ha, '')}: {_t(b['erro'])}</font>", _CELULA),
            Spacer(1, 3 * mm)]


def _tiles_do_bloco(b: Dict[str, Any]) -> Table:
    return _resumo([(b["rotulo_total"], b["total"], "#1e3a5f"), (b["rotulo_online"], b["online"], VERDE)]
                   + [(s["rotulo"], s["total"], _COR_NIVEL[s["nivel"]] if s["total"] else NEUTRO)
                      for s in b["situacoes"]])


def _listas_do_bloco(b: Dict[str, Any], limite: Optional[int] = None) -> List[Any]:
    """Uma tabela por situação com itens, do que está assim há mais tempo para o mais recente."""
    historia: List[Any] = []
    for s in b["situacoes"]:
        if not s["itens"]:
            continue
        itens = s["itens"][:limite]
        historia += [CondPageBreak(30 * mm),
                     Paragraph(f"<font color='{_COR_NIVEL[s['nivel']]}'>{escape(s['rotulo'])} ({s['total']})</font>", _SITUACAO)]
        linhas = [[_t(i["nome"]), *(_t(c) for c in i["campos"]), f"<b>{_t(i['ha'])}</b>", _t(i["desde"])] for i in itens]
        historia.append(_tabela(["Nome", *s["colunas"], "Há quanto tempo", "Desde"], linhas,
                                _LARGURAS_SITUACAO[len(s["colunas"])]))
        if len(itens) < len(s["itens"]):
            historia.append(_vazio(f"Mostrando os {len(itens)} que estão assim há mais tempo, de {s['total']}."))
    return historia


def _situacao_do_bloco(b: Dict[str, Any], limite: Optional[int] = None) -> List[Any]:
    listas = _listas_do_bloco(b, limite)
    if not listas and not b["sem_leitura"]:
        listas = [Spacer(1, 2 * mm), Paragraph(_status("Nenhum problema na última leitura.", VERDE), _CELULA)]
    return _erro_do_bloco(b) + ([] if b["sem_leitura"] else [_tiles_do_bloco(b)]) + listas


def _texto_problemas(b: Dict[str, Any]) -> str:
    """'Offline: 18, Sem energia: 9' (cada parte na cor da gravidade), para a tabela de resumo."""
    if b.get("erro"):
        falha = _status("Falha na leitura" + (f" há {b['erro_ha']}" if b.get("erro_ha") else ""), VERMELHO)
    else:
        falha = None
    partes = [_status(f"{s['rotulo']}: {s['total']}", _COR_NIVEL[s["nivel"]])
              for s in b["situacoes"] if s["total"]]
    if b["sem_leitura"] and not falha:
        return "<font color='grey'>Sem leitura ainda</font>"
    if not falha and not b["problemas"]:
        partes.insert(0, _status("Sem problemas", VERDE))
    return ", ".join(([falha] if falha else []) + partes)


def _tiles_totais(maquinas: Sequence[Dict[str, Any]]) -> Table:
    """Online/total de cada coisa em todas as máquinas (as desativadas não contam)."""
    ativas = [m for m in maquinas if m["ativa"]]
    ligadas = sum(1 for m in ativas if m["online"])
    tiles = [("Máquinas online", f"{ligadas}/{len(ativas)}", VERDE if ligadas == len(ativas) else VERMELHO)]
    for total, rotulo in (("Câmeras", "Câmeras online"), ("ONUs", "ONUs online"), ("Ramais", "Ramais online"),
                          ("Antenas", "Antenas online"), ("Centrais de alarme", "Centrais conectadas")):
        blocos = [b for m in ativas for b in m["blocos"] if b["rotulo_total"] == total and b["total"]]
        if blocos:
            online, quantos = sum(b["online"] for b in blocos), sum(b["total"] for b in blocos)
            tiles.append((rotulo, f"{online}/{quantos}", VERDE if online == quantos else VERMELHO))
    return _resumo(tiles)


def _estado_da_maquina(m: Dict[str, Any]) -> str:
    if not m["ativa"]:
        return "<font color='grey'>Desativada</font>"
    if m["online"]:
        return _status("Online", VERDE)
    return _status("Offline" + (f" há {m['offline']['ha']}" if (m.get("offline") or {}).get("ha") else ""), VERMELHO)


def _tabela_situacao(maquinas: Sequence[Dict[str, Any]]) -> Table:
    linhas = []
    for m in maquinas:
        nome = f"{_t(m['nome'])}<br/>{_estado_da_maquina(m)}"
        if not m["blocos"]:
            linhas.append([nome, "—", "—", "—"])
        for i, b in enumerate(m["blocos"]):
            linhas.append([nome if not i else "", f"{_t(b['nome'])}<br/><font color='grey'>{escape(b['rotulo_total'])}</font>",
                           f"{b['online']} de {b['total']}" if b["total"] else "—", _texto_problemas(b)])
    return _tabela(["Máquina", "Equipamento", "Online", "Com problema agora"], linhas, [.25, .27, .12, .36])


def _parte_situacao(grupos: Sequence[Dict[str, Any]], limite: Optional[int] = None) -> List[Any]:
    """Resumo de todos os equipamentos e, em seguida, o que está com problema em cada um e há quanto tempo.
    `grupos`: [{"nome", "maquinas": [situacao_atual.da_maquina(...)]}], um por Cliente/Setor."""
    historia: List[Any] = [Paragraph("Situação atual dos equipamentos", _SECAO)]
    maquinas = [m for g in grupos for m in g["maquinas"]]
    if not maquinas:
        return historia + [_vazio("Nenhuma máquina escolhida.")]
    for g in grupos:
        if not g["maquinas"]:
            continue
        if len(grupos) > 1:
            historia += [CondPageBreak(30 * mm), Paragraph(f"<b>{_t(g['nome'])}</b>", _CELULA), Spacer(1, 1 * mm)]
        historia += [_tabela_situacao(g["maquinas"]), Spacer(1, 3 * mm)]
    if any(m["ativa"] and not m["online"] and m["blocos"] for m in maquinas):
        historia.append(Paragraph(
            f"<font color='{AMBAR}'>Máquina offline: os dados dos equipamentos dela são da última leitura que chegou "
            "e podem estar desatualizados.</font>", _CELULA))

    com_problema = [(g, m, b) for g in grupos for m in g["maquinas"] for b in m["blocos"]
                    if b.get("erro") or any(s["itens"] for s in b["situacoes"])]
    historia.append(Paragraph("O que está com problema e há quanto tempo", _SECAO))
    if not com_problema:
        return historia + [Paragraph(_status("Nenhum problema na última leitura.", VERDE), _CELULA)]
    for g, m, b in com_problema:
        origem = [m["nome"]] + ([g["nome"]] if len(grupos) > 1 else []) + ([b["leitura"]] if b.get("leitura") else [])
        historia += [CondPageBreak(55 * mm), Paragraph(f"{_t(b['nome'])}: {escape(b['rotulo_total'])}", _GRUPO),
                     Paragraph("  |  ".join(_t(o) for o in origem), _SUB), Spacer(1, 2 * mm)]
        historia += _situacao_do_bloco(b, limite)
    return historia


# ─── OLT ────────────────────────────────────────────────────────────────


def _porta(onu: Dict[str, Any]) -> str:
    slot, pon, numero = onu.get("slot"), onu.get("pon"), onu.get("onu")
    partes = [str(p) for p in (slot, pon, numero) if p is not None]
    return "/".join(partes) if partes else "—"


def _dbm(valor: Any) -> str:
    return f"{valor:.1f} dBm".replace(".", ",") if isinstance(valor, (int, float)) else "—"


def _blocos_olt(status: Dict[str, Any], equipamento: str, contexto: List[Optional[str]],
                situacao: Optional[List[Dict[str, Any]]]) -> List[Any]:
    """`situacao`: um bloco por OLT, na mesma ordem de `status`; None = só a lista das ONUs online."""
    olts = [o for o in (status.get("olts") or []) if isinstance(o, dict)]
    historia: List[Any] = []
    if not olts:
        return _cabecalho_pagina(f"OLT {equipamento}", contexto) + [_vazio("O agente ainda não enviou a lista de ONUs.")]
    for i, olt in enumerate(olts):
        if i:
            historia.append(PageBreak())
        online = [o for o in (olt.get("onus") or []) if isinstance(o, dict) and o.get("estado") == "ONLINE"]

        def chave(o):
            return (str(o.get("nome") or "").lower(), str(o.get("mac") or o.get("serial") or ""))

        titulo = f"OLT {olt.get('nome') or equipamento}"
        historia += _cabecalho_pagina(titulo, contexto + [f"IP {olt['ip']}" if olt.get("ip") else None,
                                                          f"Leitura de {hora_brasilia(olt.get('coletado_em') or status.get('atualizado_em'))}"])
        if situacao is not None:
            historia += _situacao_do_bloco(situacao[i])

        historia.append(Paragraph(f"ONUs online ({len(online)})", _SECAO))
        if online:
            # O crítico/em atenção é medido na OLT quando ela informa (UNM2000); senão, na ONU
            linhas = [[_t(o.get("nome")), _t(o.get("mac") or o.get("serial")), _porta(o), _dbm(o.get("sinal_olt_dbm")),
                       _dbm(o.get("sinal_onu_dbm"))] for o in sorted(online, key=chave)]
            historia.append(_tabela(["Nome", "MAC / Serial", "Porta", "Sinal na OLT", "Sinal na ONU"], linhas,
                                    [.36, .22, .12, .15, .15]))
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


def _prolongada(c: Dict[str, Any]) -> bool:
    """5+ dias sem gravar. A lista da Galeria já traz calculado (e sem o mapa na raiz do item)."""
    return bool(c["sem_gravacao_prolongada"]) if "sem_gravacao_prolongada" in c else sem_gravacao_prolongada(c)


def _tempo(segundos: Any) -> str:
    if not isinstance(segundos, (int, float)) or segundos <= 0:
        return ""
    minutos = int(segundos // 60)
    if minutos < 60:
        return f"{max(minutos, 1)} min"
    horas = minutos // 60
    return f"{horas} h" if horas < 48 else f"{horas // 24} dias"


def _blocos_cameras(cameras: List[Dict[str, Any]], equipamento: str, tipo: str, contexto: List[Optional[str]],
                    leitura: Optional[str], alarmes: Optional[Dict[str, Any]],
                    situacao: Optional[List[Dict[str, Any]]]) -> List[Any]:
    """Câmeras, HDs do gravador e, no Defense, as centrais de alarme. `situacao` None = só as listas completas."""
    rotulo = {"NVR": "NVR/DVR", "DIGIFORT": "Digifort", "DEFENSE": "Defense IA"}.get(tipo, tipo)
    # O online/offline vem do agente o tempo todo, sem hora guardada; só a verificação da gravação tem hora
    verificada = f"Gravação verificada em {hora_brasilia(leitura)}" if leitura else "Gravação ainda não verificada"
    blocos = _cabecalho_pagina(f"{rotulo} {equipamento}", contexto + ([verificada] if cameras else []))
    com_dados = [b for b in situacao or [] if not b["sem_leitura"]]
    for b in com_dados:
        if len(com_dados) > 1:
            blocos += [CondPageBreak(45 * mm), Paragraph(escape(b["rotulo_total"]), _SECAO)]
        blocos += _situacao_do_bloco(b)
    centrais = _lista_alarmes(alarmes or {})
    if not cameras:
        return blocos + (centrais or [_vazio("Nenhuma câmera reportada para este equipamento ainda.")])
    situacoes = [_situacao_camera(c) for c in cameras]
    blocos.append(Paragraph(f"Todas as câmeras ({len(cameras)})", _SECAO))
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
            (_status(ROTULO_SEM_GRAVACAO_PROLONGADA, VERMELHO) if _prolongada(c) else _status(ROTULO_SEM_GRAVACAO_HOJE, AMBAR))
            if s == "SEM_GRAVACAO" else
            ("Gravando" if c.get("status_gravacao") == "COM_GRAVACAO" else "—"))
        linhas.append([_t(c.get("canal")), _t(c.get("nome")), _t(c.get("ip")), status, gravacao])
    blocos.append(_tabela(["Canal", "Nome da câmera", "IP", "Status", "Gravação"], linhas, [.09, .37, .2, .18, .16]))
    return blocos + centrais


def _lista_alarmes(status: Dict[str, Any]) -> List[Any]:
    centrais = [c for c in (status.get("alarmes") or []) if isinstance(c, dict)]
    if not centrais:
        return []
    linhas = []
    for c in sorted(centrais, key=lambda c: (c.get("status") == 1, str(c.get("nome") or "").lower())):
        conectada = c.get("status") == 1
        particoes = [p for p in (c.get("particoes") or []) if isinstance(p, dict)]
        armadas = sum(1 for p in particoes if p.get("armada"))
        linhas.append([_t(c.get("nome")), _status("Conectada", VERDE) if conectada else _status("Desconectada", VERMELHO),
                       f"{armadas} de {len(particoes)}" if conectada and particoes else "—"])
    return [Paragraph(f"Todas as centrais de alarme ({len(centrais)})", _SECAO),
            _tabela(["Central", "Status", "Partições armadas"], linhas, [.56, .22, .22])]


# ─── PABX ───────────────────────────────────────────────────────────────

_SITUACAO_PABX = {"ONLINE": ("Online", VERDE), "OFFLINE": ("Offline", VERMELHO),
                  "SEM_MONITORAMENTO": ("Sem monitoramento", "#6b7280")}


def _status_pabx(item: Dict[str, Any]) -> str:
    rotulo, cor = _SITUACAO_PABX.get(str(item.get("status") or "").upper(), ("—", "#6b7280"))
    return _status(rotulo, cor) if rotulo != "—" else "—"


def _blocos_pabx(status: Dict[str, Any], equipamento: str, contexto: List[Optional[str]],
                 situacao: Optional[List[Dict[str, Any]]]) -> List[Any]:
    blocos = _cabecalho_pagina(f"PABX {equipamento}", contexto + [f"Leitura de {hora_brasilia(status.get('atualizado_em'))}"])
    ramais = [r for r in (status.get("ramais") or []) if isinstance(r, dict)]
    troncos = [t for t in (status.get("troncos") or []) if isinstance(t, dict) and not t.get("desativado")]
    if not ramais and not troncos:
        return blocos + [_vazio("O agente ainda não enviou a leitura deste PABX.")]
    for b in situacao or []:
        blocos += _situacao_do_bloco(b)
    blocos.append(Paragraph(f"Todos os ramais ({len(ramais)})", _SECAO))
    if ramais:
        ordem = sorted(ramais, key=lambda r: (r.get("status") != "OFFLINE", str(r.get("numero") or "")))
        linhas = [[_t(r.get("numero")), _t(r.get("nome")), _t(r.get("ip")), _status_pabx(r)] for r in ordem]
        blocos.append(_tabela(["Ramal", "Nome", "IP", "Status"], linhas, [.14, .4, .26, .2]))
    else:
        blocos.append(_vazio("Nenhum ramal na leitura."))
    blocos.append(Paragraph(f"Todos os troncos ({len(troncos)})", _SECAO))
    if troncos:
        linhas = [[_t(t.get("nome") or t.get("peer")), _t(t.get("ip")), _status_pabx(t)]
                  for t in sorted(troncos, key=lambda t: t.get("status") != "OFFLINE")]
        blocos.append(_tabela(["Tronco", "IP", "Status"], linhas, [.45, .3, .25]))
    else:
        blocos.append(_vazio("Nenhum tronco na leitura."))
    return blocos


# ─── Antenas ────────────────────────────────────────────────────────────

_SITUACAO_ANTENA = {"ONLINE": ("Online", VERDE), "OFFLINE": ("Offline", VERMELHO),
                    "SEM_REGISTRO": ("Não encontrada", AMBAR), "ERRO": ("Erro no cadastro", AMBAR)}


def _blocos_antenas(status: Dict[str, Any], equipamento: str, contexto: List[Optional[str]],
                    situacao: Optional[List[Dict[str, Any]]]) -> List[Any]:
    titulo = equipamento if equipamento.lower().startswith("antena") else f"Antenas {equipamento}"
    blocos = _cabecalho_pagina(titulo, contexto + [f"Leitura de {hora_brasilia(status.get('atualizado_em'))}"])
    antenas = [a for a in (status.get("antenas") or []) if isinstance(a, dict)]
    for b in situacao or []:
        blocos += _situacao_do_bloco(b)
    if not antenas:
        return blocos + [_vazio("Nenhuma antena na última leitura.")]
    linhas = []
    for a in sorted(antenas, key=lambda a: (a.get("status") == "ONLINE", str(a.get("nome") or "").lower())):
        ping = a.get("ping_ms")
        linhas.append([_t(a.get("nome") or a.get("mac")), _t(a.get("marca") or a.get("marca_detectada")), _t(a.get("ip")),
                       _t(a.get("mac")), _status(*_SITUACAO_ANTENA.get(a.get("status"), ("Sem leitura", NEUTRO))),
                       ("&lt;1 ms" if ping == 0 else f"{ping} ms") if isinstance(ping, (int, float)) else "—"])
    blocos.append(Paragraph(f"Todas as antenas ({len(antenas)})", _SECAO))
    blocos.append(_tabela(["Antena", "Marca", "IP", "MAC", "Status", "Latência"], linhas, [.29, .12, .16, .19, .14, .1]))
    return blocos


# ─── Montagem ───────────────────────────────────────────────────────────

def _blocos_equipamento(tipo: str, equipamento: str, cliente: Optional[str], maquina: Optional[str], ip: Optional[str],
                        dados: Dict[str, Any], situacao: Optional[List[Dict[str, Any]]]) -> List[Any]:
    tipo = (tipo or "").upper()
    dados = dados or {}
    if tipo not in TIPOS_COM_PDF:
        raise ValueError(f"Tipo sem relatório em PDF: {tipo}")
    contexto = [f"Cliente: {cliente}" if cliente else None, f"Máquina: {maquina}" if maquina else None,
                f"IP {ip}" if ip and tipo not in ("OLT",) else None]
    if tipo == "OLT":
        return _blocos_olt(dados, equipamento, contexto[:2], situacao)
    if tipo == "PABX":
        return _blocos_pabx(dados, equipamento, contexto, situacao)
    if tipo == "ANTENA":
        return _blocos_antenas(dados, equipamento, contexto, situacao)
    return _blocos_cameras(dados.get("cameras") or [], equipamento, tipo, contexto, dados.get("leitura"),
                           dados.get("alarmes"), situacao)


def _construir(blocos: List[Any], titulo: str, agora: Optional[datetime]) -> bytes:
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
                      bottomMargin=16 * mm, title=titulo).build(blocos, onFirstPage=rodape, onLaterPages=rodape)
    return saida.getvalue()


def gerar_pdf(tipo: str, equipamento: str, cliente: Optional[str], maquina: Optional[str], ip: Optional[str],
              dados: Dict[str, Any], situacao: List[Dict[str, Any]], agora: Optional[datetime] = None) -> bytes:
    """`dados`: OLT -> `olt_status`; PABX -> `pabx_status`; ANTENA -> `antena_status`; câmeras -> {"cameras": [...],
    "leitura": "<iso UTC>", "alarmes": `last_alarm_status` (DEFENSE)}. `situacao`: situacao_atual.do_equipamento.
    Levanta ValueError para tipo sem relatório."""
    blocos = _blocos_equipamento(tipo, equipamento, cliente, maquina, ip, dados, situacao)
    return _construir(blocos, f"{(tipo or '').upper()} {equipamento}", agora)


# ─── Relatório geral do Cliente/Setor ───────────────────────────────────

def gerar_pdf_setor(nome: str, rotulo_grupo: str, maquinas: List[Dict[str, Any]], agora: Optional[datetime] = None) -> bytes:
    """Relatório geral de um Cliente/Setor: primeiro as máquinas e a situação atual (o que está com problema e há
    quanto tempo); depois, a lista completa de cada equipamento com relatório.
    `maquinas`: [{"ultimo_contato" (iso UTC ou None), "equipamentos": [{"tipo", "nome", "ip", "dados"}],
    "situacao": situacao_atual.da_maquina(...)}]. Equipamento de outro tipo (Mikrotik...) entra só na contagem."""
    situacoes = [m["situacao"] for m in maquinas]
    blocos = _cabecalho_pagina(f"Relatório geral: {nome}", [f"{rotulo_grupo}: {nome}", f"{len(maquinas)} máquina(s)"])
    blocos.append(_tiles_totais(situacoes))

    blocos.append(Paragraph(f"Máquinas ({len(maquinas)})", _SECAO))
    if maquinas:
        ordem = sorted(maquinas, key=lambda m: (m["situacao"]["online"], str(m["situacao"]["nome"] or "").lower()))
        linhas = [[_t(m["situacao"]["nome"]), _estado_da_maquina(m["situacao"]),
                   hora_brasilia(m.get("ultimo_contato")) if m.get("ultimo_contato") else "nunca",
                   str(len(m.get("equipamentos") or []))] for m in ordem]
        blocos.append(_tabela(["Máquina", "Status", "Último contato", "Equipamentos"], linhas, [.4, .2, .24, .16]))
        blocos += _parte_situacao([{"nome": nome, "maquinas": situacoes}])
    else:
        blocos.append(_vazio("Nenhuma máquina neste " + rotulo_grupo.lower() + "."))

    for m in maquinas:
        for e in m.get("equipamentos") or []:
            if (e.get("tipo") or "").upper() in TIPOS_COM_PDF:
                blocos.append(PageBreak())
                blocos += _blocos_equipamento(e["tipo"], e.get("nome") or "", None, m["situacao"]["nome"], e.get("ip"),
                                              e.get("dados") or {}, None)
    return _construir(blocos, f"Relatório geral {nome}", agora)


# ─── Relatório de período (histórico; Clientes e máquinas escolhidos na aba Clientes/Setores) ─────

CATEGORIAS_HISTORICO = {
    "AGENTE": "Agente offline", "SISTEMA": "Sistema Trilan fora do ar", "DISCO": "Disco do servidor",
    "CAMERA": "Câmera offline", "GRAVACAO": "Câmera sem gravação", "HD": "HD do gravador",
    "EVENTO_DISCO": "Erro de disco (Windows)", "ENERGIA": "Desligamento inesperado", "ONU": "ONU fora do ar",
    "SINAL": "Sinal óptico crítico", "ANTENA": "Antena fora do ar", "CENTRAL": "Central de alarme desconectada",
    "PARTICAO": "Partição desarmada", "DISPARO": "Alarme disparado", "RAMAL": "Ramal offline",
    "TRONCO": "Tronco fora", "PABX": "Telefonia parada", "LEITURA": "Falha de leitura",
}
_ESTADOS_HISTORICO = {
    "OFFLINE": "Offline", "SEM_ENERGIA": "Sem energia", "FALHA": "Fibra desconectada", "RUIM": "Sinal crítico",
    "SEM_GRAVACAO": "Sem gravação", "DESCONECTADA": "Desconectada", "DESARMADA": "Desarmada",
    "DISPARADA": "Disparada", "ATENCAO": "Atenção", "CRITICO": "Crítico", "ERRO": "Erro",
    "SEM_LEITURA": "Sem leitura", "PARADO": "Parada", "FORA_DO_AR": "Fora do ar",
    "SEM_REGISTRO": "Não encontrada", "SUMIU": "Disco sumiu", "SAUDE_BAIXA": "Saúde baixa",
    "SOMENTE_LEITURA": "Somente leitura", "NAO_FORMATADO": "Não formatado", "NAO_INICIALIZADO": "Não inicializado",
}


def _duracao(segundos: Any) -> str:
    """3725 -> '1 h 2 min'; 200000 -> '2 dias 7 h'; 0 -> '0 min'."""
    s = int(segundos or 0)
    dias, resto = divmod(s, 86400)
    horas, resto = divmod(resto, 3600)
    minutos = resto // 60
    if dias:
        return f"{dias} dia{'s' if dias > 1 else ''}" + (f" {horas} h" if horas else "")
    if horas:
        return f"{horas} h" + (f" {minutos} min" if minutos else "")
    return f"{minutos} min" if minutos or not s else "< 1 min"


def _cor_percentual(valor: Optional[float]) -> str:
    if valor is None:
        return "grey"
    return VERDE if valor >= 99 else (AMBAR if valor >= 95 else VERMELHO)


def _percentual(valor: Optional[float]) -> str:
    return "sem dados" if valor is None else _status(f"{valor:.2f}%".replace(".", ","), _cor_percentual(valor))


def _data_curta(dt: Optional[datetime]) -> str:
    return (dt - FUSO_BRASILIA).strftime("%d/%m/%Y %H:%M") if dt else "—"


def _linha_disponibilidade(m: Dict[str, Any]) -> List[str]:
    d = m["disponibilidade"]
    maior = max(d["quedas"], key=lambda q: q["duracao_s"]) if d["quedas"] else None
    return [_t(m["nome"]), _percentual(d["percentual"]), _duracao(d["offline_s"]), str(len(d["quedas"])),
            f"{_duracao(maior['duracao_s'])} em {hora_brasilia(maior['inicio'])}" if maior else "—"]


def _ordem_disponibilidade(m: Dict[str, Any]):
    p = m["disponibilidade"]["percentual"]
    return (p is None, p or 0, m["nome"].lower())


def gerar_pdf_periodo(rotulos: Dict[str, str], dados: Dict[str, Any], agora: Optional[datetime] = None) -> bytes:
    """Relatório de período. Começa pela situação atual de todos os Clientes/Setores (o que está com problema e há
    quanto tempo) e deixa o histórico para o final: totais e disponibilidade das máquinas e, por máquina, o resumo dos
    equipamentos (o que mais ficou com problema), a saúde do servidor e a lista de ocorrências. `rotulos`: rotulos_da_conta (grupo_singular/grupo_plural). `dados`: saída de
    services.relatorio_periodo.montar."""
    grupos = dados.get("grupos") or []
    maquinas = [m for g in grupos for m in g["maquinas"]]
    periodo = dados["rotulo_periodo"]
    singular, plural = rotulos["grupo_singular"], rotulos["grupo_plural"]
    titulo = f"Relatório: {grupos[0]['nome']}" if len(grupos) == 1 else "Relatório do período"
    blocos = _cabecalho_pagina(titulo, [periodo, f"{len(grupos)} {singular if len(grupos) == 1 else plural}".lower(),
                                        f"{len(maquinas)} máquina(s)"])
    situacoes = [{"nome": g["nome"], "maquinas": [m["situacao"] for m in g["maquinas"]]} for g in grupos]
    if maquinas:
        blocos.append(_tiles_totais([m["situacao"] for m in maquinas]))
    blocos += _parte_situacao(situacoes, MAX_ITENS_SITUACAO)

    blocos.append(PageBreak())
    blocos += _cabecalho_pagina("Histórico do período", [periodo])
    percentuais = [m["disponibilidade"]["percentual"] for m in maquinas if m["disponibilidade"]["percentual"] is not None]
    media = round(sum(percentuais) / len(percentuais), 2) if percentuais else None
    total_ocorrencias = sum(m["ocorrencias"]["total"] for m in maquinas)
    com_queda = sum(1 for m in maquinas if m["disponibilidade"]["quedas"])
    eq_problema = sum(1 for m in maquinas for e in m["equipamentos"] if e["ocorrencias"])
    blocos.append(_resumo([
        ("Disponibilidade média", "—" if media is None else f"{media:.2f}%".replace(".", ","), _cor_percentual(media)),
        ("Ocorrências no período", total_ocorrencias, VERMELHO if total_ocorrencias else VERDE),
        ("Máquinas com queda", f"{com_queda}/{len(maquinas)}", VERMELHO if com_queda else VERDE),
        ("Equipamentos com problema", eq_problema, AMBAR if eq_problema else VERDE),
    ]))
    desde = dados.get("gravando_desde")
    if desde and desde > dados["inicio"]:
        blocos.append(Spacer(1, 2 * mm))
        blocos.append(Paragraph(f"<font color='{AMBAR}'>O histórico começou a ser gravado em {_data_curta(desde)}: "
                                "antes disso não há dados neste período.</font>", _CELULA))

    blocos.append(Paragraph("Disponibilidade das máquinas (agente online)", _SECAO))
    if maquinas:
        for g in grupos:
            if len(grupos) > 1:
                blocos.append(Paragraph(f"<b>{_t(g['nome'])}</b>", _CELULA))
                blocos.append(Spacer(1, 1 * mm))
            if g["maquinas"]:
                linhas = [_linha_disponibilidade(m) for m in sorted(g["maquinas"], key=_ordem_disponibilidade)]
                blocos.append(_tabela(["Máquina", "Disponibilidade", "Tempo offline", "Quedas", "Maior queda"], linhas,
                                      [.3, .15, .15, .1, .3]))
            else:
                blocos.append(_vazio(f"Nenhuma máquina neste {singular.lower()}."))
            blocos.append(Spacer(1, 3 * mm))
        blocos.append(Paragraph("<font color='grey'>Fica fora da conta o tempo em que o próprio sistema Trilan esteve "
                                "fora do ar.</font>", _CELULA))
    else:
        blocos.append(_vazio("Nenhuma máquina escolhida."))

    for g in grupos:
        for m in g["maquinas"]:
            blocos.append(PageBreak())
            d = m["disponibilidade"]
            blocos += _cabecalho_pagina(m["nome"], [f"{singular}: {g['nome']}", periodo, "Disponibilidade " + (
                "sem dados" if d["percentual"] is None else f"{d['percentual']:.2f}%".replace(".", ","))])

            blocos.append(Paragraph("Equipamentos", _SECAO))
            if m["equipamentos"]:
                linhas = []
                for e in m["equipamentos"]:
                    piores = "<br/>".join(
                        f"{_t(p['nome'] or p['item'])} ({escape(CATEGORIAS_HISTORICO.get(p['categoria'], p['categoria']))}): "
                        f"{_duracao(p['tempo_s'])}, {p['vezes']}x" for p in e["piores"][:3]) or _status("Sem problemas", VERDE)
                    linhas.append([_t(e["nome"]) + (" <font color='grey'>(removido)</font>" if e.get("removido") else ""),
                                   _t(e.get("tipo")), str(e["ocorrencias"]),
                                   _duracao(e["tempo_problema_s"]) if e["ocorrencias"] else "—", piores])
                blocos.append(_tabela(["Equipamento", "Tipo", "Ocorrências", "Tempo com problema",
                                       "O que mais ficou com problema"], linhas, [.22, .08, .13, .14, .43]))
            else:
                blocos.append(_vazio("Nenhum equipamento com histórico neste período."))

            sv = m.get("servidor") or {}
            if sv.get("cpu") or sv.get("ram") or sv.get("discos"):
                blocos.append(Paragraph("Servidor (computador do agente)", _SECAO))
                partes = []
                for chave, rotulo in (("cpu", "CPU"), ("ram", "Memória")):
                    if sv.get(chave):
                        partes.append(f"{rotulo}: média {sv[chave]['media']:.0f}%, pico {sv[chave]['pico']:.0f}%")
                for disco in sv.get("discos") or []:
                    cor = VERMELHO if disco["pico"] >= 90 else (AMBAR if disco["pico"] >= 80 else VERDE)
                    pico = f"{disco['pico']:.0f}%"
                    partes.append(f"Disco {escape(disco['nome'].rstrip(':'))}: {_status(pico, cor)} no ponto mais cheio")
                blocos.append(Paragraph(" &nbsp;|&nbsp; ".join(partes), _CELULA))

            oc = m["ocorrencias"]
            blocos.append(Paragraph(f"Ocorrências no período ({oc['total']})", _SECAO))
            if oc["itens"]:
                linhas = [[hora_brasilia(i["inicio"]),
                           _status("em aberto", VERMELHO) if i["em_aberto"] else _duracao(i["duracao_s"]),
                           escape(CATEGORIAS_HISTORICO.get(i["categoria"], i["categoria"])), _t(i.get("equipamento")),
                           _t(i.get("nome") or i.get("item")),
                           escape(_ESTADOS_HISTORICO.get(i.get("estado") or "", i.get("estado") or ""))]
                          for i in oc["itens"]]
                blocos.append(_tabela(["Início", "Duração", "Tipo", "Equipamento", "Item", "Estado"], linhas,
                                      [.15, .12, .2, .19, .22, .12]))
                if oc["total"] > len(oc["itens"]):
                    blocos.append(Paragraph(f"<font color='grey'>Mostrando as {len(oc['itens'])} mais recentes de "
                                            f"{oc['total']}. A lista completa está no Histórico da máquina.</font>", _CELULA))
            else:
                blocos.append(_vazio("Nenhuma ocorrência neste período."))
    return _construir(blocos, f"{titulo} {periodo}", agora)


def nome_do_arquivo(tipo: str, equipamento: str, agora: Optional[datetime] = None) -> str:
    base = "".join(c if c.isalnum() else "_" for c in f"{tipo}_{equipamento}").strip("_") or "equipamento"
    return f"{base}_{((agora or datetime.utcnow()) - FUSO_BRASILIA).strftime('%Y-%m-%d')}.pdf"
