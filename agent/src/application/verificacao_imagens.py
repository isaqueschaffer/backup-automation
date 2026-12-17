"""
Verificação diária das imagens das câmeras (agente >= 1.2.3).

Com a verificação ligada no equipamento, o servidor manda em `analise_imagem` as câmeras a capturar:
- noite (câmeras com referência noturna): a imagem da madrugada (00h-06h) do dia, da gravação do NVR;
- dia (câmeras com referência ideal): um quadro da gravação no mesmo horário em que a referência foi tirada
  (`dia_hora`, HH:MM), para a luz ser parecida.
Cada imagem vai ao servidor (POST /agent/nvr-cameras/night-image, com `periodo`), que compara com a referência.

O servidor também manda a data da última imagem que já tem (`noite_data`/`dia_data`): reiniciar o agente não faz
capturar de novo. DIGIFORT/DEFENSE não têm gravação por aqui: o dia é capturado ao vivo na hora da referência
(até 1 h depois) e a noite já sai da rotina da noite (captura_noite_vms).
"""
from __future__ import annotations

import logging
import time
from contextlib import nullcontext
from datetime import date, datetime, timedelta
from typing import Dict, Optional

TIPOS_VMS = ("DIGIFORT", "DEFENSE")
INTERVALO_CICLO_S = 600
MAX_CAPTURAS_POR_CICLO = 20
MAX_TENTATIVAS = 3
REPETIR_FALHA_S = 3600
MARGEM_DIA_MIN = 15          # espera a gravação do horário estar pronta no NVR
JANELA_AO_VIVO_MIN = 60      # VMS: captura ao vivo entre a hora da referência e 1 h depois
HORA_NOITE_PRONTA = 7        # a madrugada (00h-06h) já está toda gravada
PRAZO_CAPTURA_S = 90

# (equipamento, canal, período, data-alvo) -> (tentativas, instante da última)
_tentativas: Dict[tuple, tuple] = {}


def _hora(texto: Optional[str]) -> Optional[tuple]:
    try:
        h, m = (int(x) for x in (texto or "").split(":")[:2])
        return (h, m) if 0 <= h < 24 and 0 <= m < 60 else None
    except ValueError:
        return None


def alvo_noite(agora: datetime) -> date:
    """Madrugada a capturar: a de hoje depois das 7h; antes disso, a de ontem."""
    return agora.date() if agora.hour >= HORA_NOITE_PRONTA else agora.date() - timedelta(days=1)


def alvo_dia(hora_txt: Optional[str], agora: datetime) -> Optional[datetime]:
    """Horário a capturar: hoje na hora da referência (passada a margem); antes disso, o de ontem."""
    hm = _hora(hora_txt)
    if hm is None:
        return None
    hoje = agora.replace(hour=hm[0], minute=hm[1], second=0, microsecond=0)
    return hoje if agora >= hoje + timedelta(minutes=MARGEM_DIA_MIN) else hoje - timedelta(days=1)


def _pode_tentar(chave: tuple) -> bool:
    n, ultima = _tentativas.get(chave, (0, 0.0))
    return n < MAX_TENTATIVAS and (n == 0 or time.monotonic() - ultima >= REPETIR_FALHA_S)


def pendentes(equipamentos: list, agora: datetime) -> list:
    """[(equipamento, câmera de `analise_imagem`, período, alvo)] que ainda faltam hoje."""
    out = []
    for eq in equipamentos or []:
        lista = eq.get("analise_imagem")
        if not lista or not eq.get("active", True):
            continue
        vms = (eq.get("tipo") or "").upper() in TIPOS_VMS
        nome = eq.get("name", "")
        for cam in lista:
            canal = cam.get("canal")
            if cam.get("noite") and not vms:
                alvo = alvo_noite(agora)
                if (cam.get("noite_data") or "") < alvo.isoformat() and _pode_tentar((nome, canal, "noite", alvo)):
                    out.append((eq, cam, "noite", alvo))
            if cam.get("dia_hora"):
                alvo = alvo_dia(cam.get("dia_hora"), agora)
                if alvo is None or (cam.get("dia_data") or "") >= alvo.date().isoformat():
                    continue
                if vms:
                    # Ao vivo: só faz sentido perto do horário da referência, de hoje
                    inicio = agora.replace(hour=alvo.hour, minute=alvo.minute, second=0, microsecond=0)
                    if not (inicio <= agora <= inicio + timedelta(minutes=JANELA_AO_VIVO_MIN)):
                        continue
                    alvo = inicio
                if _pode_tentar((nome, canal, "dia", alvo.date())):
                    out.append((eq, cam, "dia", alvo))
    return out


def _tarefa_nvr(eq: dict, canal: int) -> dict:
    extra = eq.get("config_extra") or {}
    return {
        "ip": (eq.get("ip") or "").strip(),
        "username": eq.get("username") or "admin",
        "password": eq.get("password") or "",
        "marca": extra.get("marca") or "",
        "modelo": extra.get("modelo") or "",
        "canal": canal,
    }


def capturar(eq: dict, cam: dict, periodo: str, alvo, conf: dict) -> bool:
    """Captura e envia uma imagem. True se o servidor recebeu."""
    from src.application.api_client import upload_night_image
    from src.camera import rtsp_client

    canal = cam.get("canal")
    payload = {"nvr_name": eq.get("name", ""), "canal": canal, "nome": cam.get("nome") or f"Canal {canal}",
               "periodo": periodo}
    if (eq.get("tipo") or "").upper() in TIPOS_VMS:
        conf_cam = next((c for c in eq.get("cameras_config") or [] if c.get("canal") == canal), None)
        if not conf_cam or not (conf_cam.get("ip") or "").strip():
            return False
        res = rtsp_client.capturar_ao_vivo_vms(conf_cam)
        if not (res.get("success") and res.get("image_base64")):
            logging.info(f"  [VERIFICAÇÃO] {eq.get('name')} / {payload['nome']} (dia): {res.get('error_message')}")
            return False
        payload.update(image_base64=res["image_base64"], night_image_date=datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%S"),
                       ip=conf_cam.get("ip"), modelo=conf_cam.get("modelo"), canal_rtsp=conf_cam.get("canal_rtsp"))
        return upload_night_image(conf, payload)

    tarefa = _tarefa_nvr(eq, canal)
    prazo = time.monotonic() + PRAZO_CAPTURA_S
    if periodo == "noite":
        r = rtsp_client.capturar_noite_da_data(tarefa, alvo.isoformat(), prazo=prazo)
    else:
        r = rtsp_client.capturar_no_horario(tarefa, alvo, prazo=prazo)
    if r.get("status") != "OK" or not r.get("image"):
        logging.info(f"  [VERIFICAÇÃO] {eq.get('name')} / {payload['nome']} ({periodo}): {r.get('motivo')}")
        return False
    payload.update(image_base64=r["image"], night_image_date=r["horario"])
    return upload_night_image(conf, payload)


def executar_ciclo(equipamentos: list, conf: dict, agora: Optional[datetime] = None, trava=None,
                   parar=lambda: False) -> int:
    """Captura até MAX_CAPTURAS_POR_CICLO imagens pendentes, uma por vez (com `trava`, se houver). Retorna quantas
    o servidor recebeu. Falha (sem gravação, NVR fora) tenta de novo em 1 h, até MAX_TENTATIVAS no dia."""
    agora = agora or datetime.now()
    for chave in [k for k in _tentativas if k[3] < (agora.date() - timedelta(days=2))]:
        _tentativas.pop(chave, None)
    ok = 0
    for eq, cam, periodo, alvo in pendentes(equipamentos, agora)[:MAX_CAPTURAS_POR_CICLO]:
        if parar():
            break
        dia_alvo = alvo if periodo == "noite" else alvo.date()
        chave = (eq.get("name", ""), cam.get("canal"), periodo, dia_alvo)
        try:
            with (trava or nullcontext()):
                enviado = capturar(eq, cam, periodo, alvo, conf)
        except Exception:
            logging.exception(f"  [VERIFICAÇÃO] Falha ao capturar {eq.get('name')} / canal {cam.get('canal')}")
            enviado = False
        if enviado:
            ok += 1
            _tentativas[chave] = (MAX_TENTATIVAS, time.monotonic())  # feito: o servidor manda a data nova no config
        else:
            n, _ = _tentativas.get(chave, (0, 0.0))
            _tentativas[chave] = (n + 1, time.monotonic())
    return ok
