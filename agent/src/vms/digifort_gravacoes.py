"""Tempo de gravacao das cameras do Digifort, calculado a partir dos arquivos de indice (.dix).

Estrutura em disco (observada nos arquivos de exemplo):
    <raiz>/<nome da camera>/Dados/AAAAMMDD_NN.dar     video
    <raiz>/<nome da camera>/Indices/AAAAMMDD_NN.dix   indice
NN e a meia hora do dia, de 1 a 48 (1 = 00:00-00:30). Uma pasta com Dados e Indices direto tambem e aceita
(camera unica; o nome da camera e o nome da pasta).

O .dix tem um cabecalho de 26 bytes ("DGFDB2...") e registros de 69 bytes, um por quadro gravado:
marcador '-REG-' (5), data (double, TDateTime do Delphi) (8), hora (double, fracao do dia) (8),
hash (32) e 16 bytes com tamanho/posicao no .dar. Os horarios sao locais (os mesmos do nome do arquivo).
O tempo gravado e a soma dos trechos em que um quadro segue o outro em ate TOLERANCIA_S segundos;
um salto maior e uma interrupcao da gravacao.
"""
import hashlib
import json
import logging
import mmap
import os
import re
import struct
import threading
import time
import unicodedata
from datetime import date, datetime, timedelta
from pathlib import Path

from src.application.webhook_digifort import normalizar_texto

TAM_CABECALHO = 26
TAM_REGISTRO = 69
ASSINATURA = b"DGFDB2"
MARCADOR = b"-REG-"
TOLERANCIA_S = 30       # salto maior que isso entre dois quadros = interrupcao
PASSO_AMOSTRA = 600     # 1 registro a cada 600 (~20 s a 30 fps): so le tudo onde ha salto
DIAS_PADRAO = 15
# Faixas de cobertura do dia (ou do tempo ja decorrido, no dia de hoje). A maioria das cameras grava por
# movimento, entao qualquer gravacao no dia ja conta:
#   acima de 10% = gravou (verde) | acima de 0% ate 10% = parcial (amarelo) | 0% = nao gravou (vermelho)
# Vermelho so quando o dia nao tem NENHUM registro no indice: qualquer registro (ate um quadro isolado) = parcial.
LIMIAR_GRAVOU = 0.10    # cobertura ACIMA disto = gravou
LIMIAR_PARCIAL = 0.0    # cobertura ACIMA disto = parcial; 0 (nenhum registro no dia) = sem gravacao
MINIMO_TRECHO_S = 1.0   # trecho de um registro so (inicio == fim) conta 1 s, senao somaria 0 e o dia viraria vermelho
LIMITE_TOTAL_S = 900    # tempo maximo de leitura por execucao; o que sobrar fica no cache para a proxima
VERSAO_CACHE = 1
# Ate este tamanho o .dix e lido de uma vez (uma leitura sequencial, sem dezenas de seeks no disco que esta gravando
# as cameras); acima, o arquivo e mapeado na memoria e o sistema le so as paginas das amostras
LIMITE_LEITURA_INTEIRA = 64 * 1024 * 1024

# Uma verificacao de cada vez nesta maquina (backup e leitura pedida pelo painel disputavam o mesmo disco e
# gravavam o mesmo cache; o ultimo apagava o progresso do outro). Quem chega depois espera e aproveita o cache.
TRAVA_CALCULO = threading.Lock()

MAPA_GRAVOU = "█"
MAPA_PARCIAL = "▒"
MAPA_SEM_GRAVACAO = "░"
MAPA_SEM_HISTORICO = "·"   # dia anterior a primeira gravacao encontrada (retencao ou camera nova)

_REGISTRO = struct.Struct("<5x2d48x")   # 69 bytes: pula o marcador, le data e hora, pula o resto
_DATA_HORA = struct.Struct("<dd")
_NOME_INDICE = re.compile(r"^(\d{8})_(\d{1,2})\.dix$", re.IGNORECASE)
_EPOCA_DELPHI = date(1899, 12, 30)


class IndiceInvalido(Exception):
    """Arquivo .dix de formato desconhecido ou corrompido."""


class DiasLidos(dict):
    """Segundos por dia de uma camera cuja leitura parou no limite de tempo: `pendentes` sao os dias que ficaram
    sem ler (hoje sempre lido; sem ele a camera volta como None)."""

    def __init__(self, por_dia, pendentes):
        super().__init__(por_dia)
        self.pendentes = set(pendentes)


def _tempo(buf, i):
    """Horario do registro `i`, em dias desde 30/12/1899 (TDateTime)."""
    pos = TAM_CABECALHO + i * TAM_REGISTRO + len(MARCADOR)
    if pos + _DATA_HORA.size > len(buf):
        raise IndiceInvalido("registro truncado")
    dia, fracao = _DATA_HORA.unpack_from(buf, pos)
    if not 36500 < dia < 80000:  # entre 1999 e 2118: fora disso nao e uma data de gravacao
        raise IndiceInvalido(f"data fora do esperado ({dia})")
    return dia + fracao


def intervalos_do_indice(caminho, tolerancia_s=TOLERANCIA_S, passo=PASSO_AMOSTRA):
    """Trechos gravados de um .dix: [(inicio, fim)] em dias TDateTime.
    O arquivo e lido de uma vez (ou mapeado, se for muito grande). Usa 1 registro a cada `passo` e so varre tudo
    entre duas amostras quando o salto passa da tolerancia (os horarios sao crescentes, entao uma interrupcao
    sempre aparece como salto entre amostras)."""
    with open(caminho, "rb") as f:
        tamanho = os.fstat(f.fileno()).st_size
        if tamanho <= LIMITE_LEITURA_INTEIRA:
            return _intervalos(f.read(), tolerancia_s, passo)
        with mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as mapa:
            return _intervalos(mapa, tolerancia_s, passo)


def _intervalos(buf, tolerancia_s, passo):
    tol = tolerancia_s / 86400
    if buf[:len(ASSINATURA)] != ASSINATURA:
        raise IndiceInvalido("cabecalho desconhecido")
    n = (len(buf) - TAM_CABECALHO) // TAM_REGISTRO
    if n <= 0:  # arquivo recem-criado, so com o cabecalho
        return []
    if buf[TAM_CABECALHO:TAM_CABECALHO + len(MARCADOR)] != MARCADOR:
        raise IndiceInvalido("registros em formato desconhecido")
    inicio = anterior_t = _tempo(buf, 0)
    anterior_i = 0
    amostras = list(range(passo, n, passo))
    if n > 1 and (not amostras or amostras[-1] != n - 1):
        amostras.append(n - 1)
    intervalos = []
    for i in amostras:
        t = _tempo(buf, i)
        if t - anterior_t <= tol:
            anterior_t, anterior_i = max(anterior_t, t), i
            continue
        de = TAM_CABECALHO + anterior_i * TAM_REGISTRO
        bloco = buf[de:de + (i - anterior_i + 1) * TAM_REGISTRO]
        bloco = bloco[:len(bloco) - len(bloco) % TAM_REGISTRO]
        for dia, fracao in _REGISTRO.iter_unpack(bloco):
            t_reg = dia + fracao
            if t_reg - anterior_t > tol:
                intervalos.append((inicio, anterior_t))
                inicio = t_reg
            anterior_t = max(anterior_t, t_reg)
        anterior_i = i
    intervalos.append((inicio, anterior_t))
    return intervalos


def segundos_por_dia(intervalos, destino=None):
    """Soma os trechos por dia (um trecho que atravessa a meia-noite e dividido).
    Um trecho de um registro so (quadro isolado, clipe curto de movimento) conta MINIMO_TRECHO_S no seu dia:
    o dia que tem registro no indice nunca fica com 0 s (vermelho)."""
    destino = {} if destino is None else destino
    for inicio, fim in intervalos:
        if (fim - inicio) * 86400 < MINIMO_TRECHO_S:
            chave = _EPOCA_DELPHI + timedelta(days=int(inicio))
            destino[chave] = destino.get(chave, 0.0) + MINIMO_TRECHO_S
            continue
        dia = int(inicio)
        while dia <= int(fim):
            sobreposto = (min(fim, dia + 1) - max(inicio, dia)) * 86400
            if sobreposto > 0:
                chave = _EPOCA_DELPHI + timedelta(days=dia)
                destino[chave] = destino.get(chave, 0.0) + sobreposto
            dia += 1
    return destino


def normalizar_raiz(raiz) -> str:
    """'D:' vira 'D:\\': no Windows a unidade sozinha e a pasta atual daquele disco, nao a raiz dele
    (o Digifort que grava direto em D:\\17\\, D:\\18\\... tem como raiz comum so 'D:')."""
    texto = str(raiz).strip()
    return texto + "\\" if re.fullmatch(r"[A-Za-z]:", texto) else texto


def listar_pastas_cameras(raiz):
    """{nome da pasta: Path} das cameras em `raiz`. Aceita <raiz>/<camera>/{Dados,Indices} ou a pasta
    de uma camera so (com Dados e Indices direto, o nome e o da propria pasta)."""
    raiz = Path(normalizar_raiz(raiz))
    if not raiz.is_dir():
        return {}
    if (raiz / "Indices").is_dir():
        return {raiz.name: raiz}
    pastas = {}
    try:
        for filho in sorted(raiz.iterdir()):
            if filho.is_dir() and (filho / "Indices").is_dir():
                pastas[filho.name] = filho
    except OSError as e:
        logging.warning(f"  [DIGIFORT] Nao foi possivel listar {raiz}: {e}")
    return pastas


def _carregar_cache(caminho):
    if not caminho:
        return {}
    try:
        dados = json.loads(Path(caminho).read_text(encoding="utf-8"))
        if dados.get("versao") == VERSAO_CACHE and dados.get("tolerancia_s") == TOLERANCIA_S:
            return dados.get("arquivos", {})
    except (OSError, ValueError):
        pass
    return {}


def _salvar_cache(caminho, arquivos):
    if not caminho:
        return
    try:
        # Nome proprio por execucao: duas gravacoes ao mesmo tempo nao escrevem no mesmo temporario
        tmp = Path(f"{caminho}.{os.getpid()}.{threading.get_ident()}.tmp")
        tmp.write_text(json.dumps({"versao": VERSAO_CACHE, "tolerancia_s": TOLERANCIA_S, "arquivos": arquivos}),
                       encoding="utf-8")
        tmp.replace(caminho)
    except OSError as e:
        logging.warning(f"  [DIGIFORT] Nao foi possivel gravar o cache de gravacoes: {e}")


def caminho_cache(raiz, pasta_agente):
    """Arquivo de cache desta pasta de gravacoes (um por raiz, para equipamentos nao se misturarem)."""
    chave = hashlib.md5(str(raiz).lower().encode("utf-8")).hexdigest()[:8]
    return Path(pasta_agente) / f"cache_gravacoes_digifort_{chave}.json"


_RE_CAMINHO_ABSOLUTO = re.compile(r"^([A-Za-z]:[\\/]|\\\\)")


def caminho_absoluto(texto) -> bool:
    r"""True para caminho completo do Windows ('D:\17', '\\servidor\share\17'); False para so o nome ('17')."""
    return bool(_RE_CAMINHO_ABSOLUTO.match(str(texto or "").strip()))


def pastas_das_cameras(cameras_servidor):
    """{pasta_gravacao como esta na Galeria: Path} das cameras cuja pasta e um caminho completo (lido da coluna
    "Diretorio de gravacao" da planilha). A chave e o texto da Galeria, para o vinculo achar a camera de volta."""
    pastas = {}
    for cam in cameras_servidor or []:
        texto = (cam.get("pasta_gravacao") or "").strip()
        if caminho_absoluto(texto):
            pastas[texto] = Path(normalizar_raiz(texto))
    return pastas


def calcular_gravacoes(raiz, hoje=None, dias=DIAS_PADRAO, cache=None, limite_s=LIMITE_TOTAL_S):
    """Segundos gravados por dia de cada camera de `raiz`, nos ultimos `dias` dias (ate `hoje`).
    Retorna {nome da pasta: {dia: segundos}}. Tempo esgotado: o que ja foi lido fica no cache e a proxima execucao
    continua; a camera com hoje lido volta como `DiasLidos` (com os dias pendentes) e a sem hoje lido, como None."""
    return calcular_gravacoes_pastas(listar_pastas_cameras(raiz), hoje, dias, cache, limite_s)


def calcular_gravacoes_pastas(pastas, hoje=None, dias=DIAS_PADRAO, cache=None, limite_s=LIMITE_TOTAL_S):
    """Igual a `calcular_gravacoes`, mas para as pastas dadas ({chave: Path da pasta da camera, com Indices}).
    Pasta inexistente ou ilegivel: None na chave dela (a camera fica NAO_VERIFICADO).
    Le hoje de todas as cameras, depois ontem de todas, e assim por diante: se o tempo acabar, o que falta sao os
    dias mais antigos, e a situacao de hoje (a que importa) ja sai na primeira execucao."""
    with TRAVA_CALCULO:
        return _calcular(pastas, hoje or date.today(), dias, cache, limite_s)


def _calcular(pastas, hoje, dias, cache, limite_s):
    primeiro = hoje - timedelta(days=dias - 1)
    arquivos_cache = _carregar_cache(cache)
    novos = {}
    limite = time.monotonic() + limite_s
    resultado, por_dia, pendentes, fila = {}, {}, {}, []
    for nome, pasta in pastas.items():
        da_camera = []
        try:
            for arq in (pasta / "Indices").iterdir():
                m = _NOME_INDICE.match(arq.name)
                if not m:
                    continue
                try:
                    data_arq = datetime.strptime(m.group(1), "%Y%m%d").date()
                except ValueError:
                    continue
                if primeiro <= data_arq <= hoje:
                    da_camera.append((data_arq, nome, arq))
        except OSError as e:
            logging.warning(f"  [DIGIFORT] Nao foi possivel listar {pasta / 'Indices'}: {e}")
            resultado[nome] = None
            continue
        fila.extend(da_camera)
        por_dia[nome], pendentes[nome] = {}, set()

    # Dia mais recente primeiro; dentro do dia, camera por camera, na ordem dos arquivos
    fila.sort(key=lambda item: (-item[0].toordinal(), item[1], item[2].name))
    for data_arq, nome, arq in fila:
        try:
            estado = arq.stat()
        except OSError:
            continue
        chave = str(arq)
        em_cache = arquivos_cache.get(chave)
        if em_cache and em_cache.get("tamanho") == estado.st_size and em_cache.get("mtime") == estado.st_mtime_ns:
            intervalos = [tuple(i) for i in em_cache["intervalos"]]
        elif time.monotonic() > limite:
            pendentes[nome].add(data_arq)
            continue
        else:
            try:
                intervalos = intervalos_do_indice(arq)
            except (IndiceInvalido, OSError) as e:
                logging.warning(f"  [DIGIFORT] Indice ignorado ({arq.name}): {e}")
                continue
        novos[chave] = {"tamanho": estado.st_size, "mtime": estado.st_mtime_ns, "intervalos": intervalos}
        segundos_por_dia(intervalos, por_dia[nome])

    for nome, dias_cam in por_dia.items():
        falta = pendentes[nome]
        if not falta:
            resultado[nome] = dias_cam
        elif hoje in falta:
            resultado[nome] = None
        else:
            resultado[nome] = DiasLidos(dias_cam, falta)
    incompletas = sum(1 for nome in por_dia if pendentes[nome])
    if incompletas:
        logging.info(f"  [DIGIFORT] Tempo de leitura esgotado: {incompletas} camera(s) com dias ainda sem ler; "
                     f"a proxima verificacao continua de onde parou.")
    _salvar_cache(cache, novos)
    return resultado


def resumir_camera(por_dia, hoje, agora=None, dias=DIAS_PADRAO, limiar_gravou=LIMIAR_GRAVOU, limiar_parcial=LIMIAR_PARCIAL):
    """Resume os segundos por dia de uma camera nos campos do relatorio:
    mapa de `dias` caracteres (o ultimo e hoje), dias_com_gravacao, total_dias e status_gravacao.
    Cobertura do dia (hoje: do tempo ja decorrido): acima de `limiar_gravou` = gravou; acima de `limiar_parcial`
    ate `limiar_gravou` = parcial; ate `limiar_parcial` = nao gravou (nao entra em dias_com_gravacao)."""
    agora = agora or datetime.now()
    # Dias ainda nao lidos (leitura interrompida pelo limite de tempo): ficam como "sem historico", nunca como
    # "nao gravou", e nao entram na contagem
    pendentes = getattr(por_dia, "pendentes", set())
    inicio_hoje = datetime.combine(hoje, datetime.min.time())
    decorrido_hoje = max((agora - inicio_hoje).total_seconds(), 1.0)
    lista = [hoje - timedelta(days=dias - 1 - i) for i in range(dias)]

    def cobertura(d):
        return por_dia.get(d, 0.0) / (decorrido_hoje if d == hoje else 86400.0)

    com_gravacao = [d for d in lista if d not in pendentes and cobertura(d) > limiar_parcial]
    primeiro_dia = min(com_gravacao) if com_gravacao else None

    mapa = []
    for d in lista:
        c = cobertura(d)
        if d in pendentes:
            mapa.append(MAPA_SEM_HISTORICO)
        elif c <= limiar_parcial:
            mapa.append(MAPA_SEM_HISTORICO if primeiro_dia and d < primeiro_dia else MAPA_SEM_GRAVACAO)
        elif c > limiar_gravou:
            mapa.append(MAPA_GRAVOU)
        else:
            mapa.append(MAPA_PARCIAL)
    return {
        "mapa": "".join(mapa),
        "dias_com_gravacao": [d.strftime("%Y-%m-%d") for d in com_gravacao],
        "total_dias": len(com_gravacao),
        "status_gravacao": "COM_GRAVACAO" if hoje in com_gravacao else "SEM_GRAVACAO",
        "segundos_hoje": round(por_dia.get(hoje, 0.0)),
        "percentual_hoje": round(min(cobertura(hoje), 1.0) * 100),
        "dias_pendentes": len([d for d in lista if d in pendentes]),
    }


def _normalizar(texto):
    """Sem acento, pontuacao, espacos extras e diferenca de maiusculas ('Câmera 01' == 'camera_01')."""
    sem_acento = "".join(c for c in unicodedata.normalize("NFKD", str(texto or "")) if not unicodedata.combining(c))
    return normalizar_texto(sem_acento)


def vincular_cameras_as_pastas(cameras_servidor, pastas):
    """{nome da pasta: camera da Galeria}. O vinculo explicito (`pasta_gravacao`) vale mesmo com a camera renomeada;
    sem ele, a camera cujo nome casa com a pasta. Uma camera por pasta e uma pasta por camera."""
    por_pasta, usadas = {}, set()
    for campo in ("pasta_gravacao", "nome"):
        for cam in cameras_servidor or []:
            if id(cam) in usadas or not (cam.get(campo) or "").strip():
                continue
            pasta = casar_pasta(cam[campo], pastas)
            if pasta and pasta not in por_pasta:
                por_pasta[pasta] = cam
                usadas.add(id(cam))
    return por_pasta


def casar_pasta(nome_camera, pastas):
    """Nome da pasta que corresponde a camera, ou None. Primeiro pelo nome normalizado; se nao houver,
    ignorando tambem os espacos ('One Drive - Trilan' = 'OneDrive - Trilan'), desde que so uma pasta combine."""
    alvo = _normalizar(nome_camera)
    if not alvo:
        return None
    for nome_pasta in pastas:
        if _normalizar(nome_pasta) == alvo:
            return nome_pasta
    compacto = alvo.replace(" ", "")
    parecidas = [p for p in pastas if _normalizar(p).replace(" ", "") == compacto]
    return parecidas[0] if len(parecidas) == 1 else None
