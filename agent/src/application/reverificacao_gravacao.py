"""Nova checagem da gravação depois do backup, só das câmeras de NVR que ficaram com dia "não verificado".

NVR mais fraco para de responder no meio da verificação do backup (NVR 03 da Horizontes, 12/2026) e as pausas de dentro
do backup não bastam para ele voltar. Com o backup enviado (e o e-mail já fora), o agente espera e tenta de novo em
ESPERAS_S, pedindo ao NVR o mínimo:
  - só os dias que faltaram, só das câmeras que faltaram;
  - uma busca por vez, com pausa entre elas, primeiro o dia de hoje de todas as câmeras e depois os mais antigos;
  - para na hora se o NVR deixar de responder (tenta de novo na próxima vez) e não roda junto com um backup.

O que foi descoberto vai para `/agent/cameras/gravacao`, que completa o painel sem contar como backup e sem e-mail.
As pendências ficam só em memória: reiniciar o agente as descarta (o próximo backup verifica tudo de novo).
A senha do NVR não é guardada: cada tentativa relê a configuração do servidor.
"""
import logging
import threading
import time
from datetime import datetime, timedelta

from src.application import estado, log_remoto
from src.application.api_client import fetch_server_config, send_gravacao_reverificada
from src.core.config import equipamentos_do_config, parse_config_extra

ESPERAS_S = (15 * 60, 60 * 60, 3 * 60 * 60)  # contadas do fim do backup
PAUSA_ENTRE_BUSCAS_S = 1
BUSCAS_SEGUIDAS_SEM_RESPOSTA = 3  # o NVR parou de responder: encerra a tentativa
PASSO_S = 15  # de quanto em quanto tempo o laço olha se chegou a hora (ou se o backup em andamento terminou)

_trava = threading.Lock()
_pendencias: dict = {}  # id do equipamento -> _Pendencia
_laco_ativo = False


class _Camera:
    """Câmera com dias por verificar. `com`/`sem`/`dias_gravados`: descobertos e ainda não aceitos pelo servidor."""

    def __init__(self, st: dict):
        self.canal = st.get("canal")
        self.canal_guid = st.get("canal_guid")  # só Motorola
        self.nome = st.get("nome") or f"canal {self.canal}"
        self.dias = {datetime.strptime(d, "%Y-%m-%d") for d in st["dias_nao_verificados"]}
        self.falta_total = st.get("dias_gravados") is None
        self.com, self.sem, self.dias_gravados = set(), set(), None

    def registrar(self, dia: datetime, gravou: bool) -> None:
        self.dias.discard(dia)
        (self.com if gravou else self.sem).add(dia)

    def registrar_total(self, dias_gravados: int) -> None:
        self.dias_gravados, self.falta_total = dias_gravados, False

    def tem_novidade(self) -> bool:
        return bool(self.com or self.sem or self.dias_gravados is not None)

    def para_envio(self) -> dict:
        return {"canal": self.canal, "dias_com_gravacao": sorted(d.strftime("%Y-%m-%d") for d in self.com),
                "dias_sem_gravacao": sorted(d.strftime("%Y-%m-%d") for d in self.sem),
                "dias_gravados": self.dias_gravados}

    def enviada(self) -> None:
        self.com, self.sem, self.dias_gravados = set(), set(), None


class _Pendencia:
    def __init__(self, equipamento_id: str, nome: str, tipo_nvr: str, cameras: list):
        self.equipamento_id, self.nome, self.tipo_nvr, self.cameras = equipamento_id, nome, tipo_nvr, cameras
        self.fim_backup = time.monotonic()
        self.tentativa = 0  # tentativas já feitas

    @property
    def proxima(self) -> float:
        return self.fim_backup + ESPERAS_S[self.tentativa]

    def faltam(self) -> list:
        return [c for c in self.cameras if c.dias]


def agendar(conf: dict, equipamentos: list, resultados: list) -> None:
    """Chamada no fim do backup: guarda o que ficou sem verificar. O backup que leu as câmeras de um NVR substitui a
    pendência antiga dele; a de outro NVR (agenda por equipamento) ou a de um NVR que agora não respondeu continua
    valendo. Nunca levanta: o backup já terminou."""
    try:
        ids = {eq.get("name"): str(eq["id"]) for eq in equipamentos if eq.get("id")}
        lidos, novas = set(), {}
        for r in resultados:
            eq_id = ids.get(r.get("nome"))
            if eq_id is None or (r.get("tipo") or "NVR").upper() != "NVR" or not r.get("_tipo_nvr"):
                continue
            if r.get("cameras"):
                lidos.add(eq_id)
            cameras = [_Camera(c) for c in r.get("cameras") or [] if c.get("dias_nao_verificados")]
            if cameras:
                novas[eq_id] = _Pendencia(eq_id, r["nome"], r["_tipo_nvr"], cameras)
        for p in novas.values():
            logging.info(f"  {p.nome}: {len(p.cameras)} câmera(s) com dia(s) sem a gravação verificada; o agente volta "
                         f"a checar só elas em {_texto_espera(ESPERAS_S[0])}, com o backup já enviado.",
                         extra={"enviar_servidor": True, "equipamento": p.nome})
        global _laco_ativo
        with _trava:
            for eq_id in lidos:
                _pendencias.pop(eq_id, None)
            _pendencias.update(novas)
            iniciar = bool(_pendencias) and not _laco_ativo
            _laco_ativo = _laco_ativo or iniciar
        if iniciar:
            threading.Thread(target=_laco, args=(conf,), daemon=True, name="reverificacao_gravacao").start()
    except Exception:
        logging.warning("  Não foi possível agendar a nova checagem da gravação.", exc_info=True)


def _texto_espera(segundos: float) -> str:
    return f"{segundos / 3600:g} h" if segundos >= 3600 else f"{segundos / 60:g} min"


def _laco(conf: dict) -> None:
    """Roda enquanto houver pendência; a thread termina quando a última sai."""
    global _laco_ativo
    while True:
        with _trava:
            if not _pendencias:
                _laco_ativo = False
                return
            p = min(_pendencias.values(), key=lambda x: x.proxima)
        falta = p.proxima - time.monotonic()
        if falta > 0 or estado.backup_em_andamento:
            time.sleep(min(falta, PASSO_S) if falta > 0 else PASSO_S)
            continue
        try:
            with log_remoto.equipamento_atual(p.nome):
                continua = _tentar(conf, p)
        except Exception as e:
            # Sem exc_info: o texto do erro de um pedido ao NVR pode levar a URL inteira
            logging.warning(f"  {p.nome}: erro na nova checagem da gravação ({type(e).__name__}).")
            p.tentativa += 1
            continua = p.tentativa < len(ESPERAS_S)
        if not continua:
            with _trava:
                if _pendencias.get(p.equipamento_id) is p:
                    del _pendencias[p.equipamento_id]


def _tentar(conf: dict, p: _Pendencia) -> bool:
    """Uma tentativa. True se a pendência continua (há o que checar ou enviar e ainda há tentativa)."""
    def parar() -> bool:
        return estado.backup_em_andamento or _pendencias.get(p.equipamento_id) is not p

    if p.faltam():
        try:
            equipamentos = equipamentos_do_config(fetch_server_config(conf))
        except Exception as e:
            logging.warning(f"  {p.nome}: nova checagem da gravação adiada, servidor sem resposta ({type(e).__name__}).")
            p.tentativa += 1
            return p.tentativa < len(ESPERAS_S)
        eq = next((e for e in equipamentos if str(e.get("id")) == p.equipamento_id), None)
        if eq is None:
            logging.info(f"  {p.nome} saiu do cadastro; nova checagem da gravação cancelada.")
            return False
        logging.info(f"  {p.nome}: checando de novo a gravação de {len(p.faltam())} câmera(s), uma busca por vez "
                     f"(tentativa {p.tentativa + 1} de {len(ESPERAS_S)}).")
        (_checar_motorola if p.tipo_nvr == "MOTOROLA" else _checar_por_dia)(eq, p, parar)

    novidades = [c for c in p.cameras if c.tem_novidade()]
    enviado = not novidades or send_gravacao_reverificada(conf, p.equipamento_id, [c.para_envio() for c in novidades])
    if enviado:
        for c in novidades:
            c.enviada()
    faltam = p.faltam()
    resumo = (f"  {p.nome}: nova checagem da gravação: {len(p.cameras) - len(faltam)} de {len(p.cameras)} câmera(s) "
              f"verificada(s)")
    if not faltam and enviado:
        logging.info(f"{resumo}.", extra={"enviar_servidor": True})
        return False
    if parar():
        # Interrompida por um backup: não gasta a tentativa. Se ele for deste NVR, a pendência é substituída
        return _pendencias.get(p.equipamento_id) is p

    p.tentativa += 1
    acabou = p.tentativa >= len(ESPERAS_S)
    if faltam:
        nomes = ", ".join(c.nome for c in faltam[:5]) + ("..." if len(faltam) > 5 else "")
        resumo += f"; sem resposta do NVR para {len(faltam)} ({nomes})"
    if not enviado:
        resumo += "; o servidor não recebeu o resultado"
    resumo += ("; o próximo backup verifica de novo." if acabou else
               f"; nova tentativa {_texto_espera(ESPERAS_S[p.tentativa])} depois do fim do backup.")
    logging.log(logging.WARNING if acabou else logging.INFO, resumo, extra={"enviar_servidor": True})
    return not acabou


def _checar_por_dia(eq: dict, p: _Pendencia, parar) -> None:
    """Hikvision e Intelbras: uma busca por dia e por câmera. Depois dos dias, o total de dias gravados das câmeras
    completas em que ele também tinha falhado."""
    from src.application.leitura_cameras import _TRAVA_GRAVACAO
    from src.nvr import factory

    no_dia, entre = factory.funcoes_de_busca(p.tipo_nvr)
    acesso = (eq["ip"], eq["username"], eq["password"])
    seguidas = 0

    def buscar(fn, *args):
        """True/False, ou None se o NVR não respondeu ou se é para parar. A trava é por busca: o "Atualizar" do painel
        passa na frente entre uma e outra."""
        nonlocal seguidas
        with _TRAVA_GRAVACAO:
            if parar() or seguidas >= BUSCAS_SEGUIDAS_SEM_RESPOSTA:
                return None
            try:
                r = fn(*acesso, *args)
            except Exception:
                r = None
        seguidas = seguidas + 1 if r is None else 0
        time.sleep(PAUSA_ENTRE_BUSCAS_S)
        return r

    for dia in sorted({d for c in p.cameras for d in c.dias}, reverse=True):
        for c in p.cameras:
            if dia not in c.dias:
                continue
            gravou = buscar(no_dia, c.canal, dia)
            if gravou is not None:
                c.registrar(dia, gravou)
            elif parar() or seguidas >= BUSCAS_SEGUIDAS_SEM_RESPOSTA:
                return

    hoje = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    inicio = hoje - timedelta(days=factory.DIAS_MAX_RETENCAO - 1)
    for c in p.cameras:
        if c.falta_total and not c.dias:
            total = factory.descobrir_dias_gravados(
                lambda dia, canal=c.canal: buscar(entre, canal, inicio, dia.replace(hour=23, minute=59, second=59)), hoje)
            if total is not None:
                c.registrar_total(total)


def _checar_motorola(eq: dict, p: _Pendencia, parar) -> None:
    """Motorola: uma consulta por câmera já traz todas as datas gravadas."""
    from src.application.leitura_cameras import _TRAVA_GRAVACAO
    from src.nvr import factory

    with _TRAVA_GRAVACAO:
        cameras, tipo, sessao = factory.buscar_cameras(eq["ip"], eq["username"], eq["password"],
                                                       parse_config_extra(eq).get("marca"))
    if not cameras or tipo != "MOTOROLA":
        return
    hoje = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    for c in p.faltam():
        with _TRAVA_GRAVACAO:
            if parar():
                return
            datas, ok = factory.buscar_datas_gravacao_motorola(eq["ip"], sessao, c.canal_guid)
        if not ok:
            return  # a própria consulta já tenta 3 vezes: o NVR parou de responder
        for dia in list(c.dias):
            c.registrar(dia, dia in datas)
        if c.falta_total:
            c.registrar_total(max((hoje - min(datas)).days + 1, 0) if datas else 0)
        time.sleep(PAUSA_ENTRE_BUSCAS_S)
