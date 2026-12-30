"""Há quanto tempo a câmera está sem gravar, pelo mapa de 15 dias do agente (NVR, Digifort e Defense).

O agente manda `status_gravacao` = SEM_GRAVACAO quando a câmera não gravou HOJE. Este módulo separa dois casos:
- não gravou hoje, mas gravou há pouco: atenção (amarelo, "Sem gravação hoje");
- nenhum registro nos últimos DIAS_SEM_GRAVACAO_PROLONGADA dias, contando hoje: crítico (vermelho).
O código SEM_GRAVACAO continua valendo para os dois; `sem_gravacao` nas contagens é a soma e
`sem_gravacao_prolongada`, a parte crítica dela.
"""
from typing import Any, Dict, Optional

DIAS_SEM_GRAVACAO_PROLONGADA = 5
MAPA_GRAVOU = "█"
MAPA_NAO_GRAVOU = "░"
MAPA_NAO_VERIFICADO = "?"  # os outros: ▒ parcial, · sem histórico ou não lido

ROTULO_SEM_GRAVACAO_HOJE = "Sem gravação hoje"
ROTULO_SEM_GRAVACAO_PROLONGADA = f"Sem gravação há {DIAS_SEM_GRAVACAO_PROLONGADA}+ dias"


def sem_gravacao_prolongada(cam: Dict[str, Any]) -> bool:
    """True se a câmera está SEM_GRAVACAO e os últimos 5 dias do mapa (o último é hoje) são todos "não gravou".
    Dia não verificado, sem histórico ou mapa ausente/curto: False (na dúvida, fica só "sem gravação hoje")."""
    if cam.get("status_gravacao") != "SEM_GRAVACAO":
        return False
    mapa = cam.get("mapa")
    return isinstance(mapa, str) and mapa.endswith(MAPA_NAO_GRAVOU * DIAS_SEM_GRAVACAO_PROLONGADA)


def completar_gravacao(cam: Dict[str, Any], dias_com: set, dias_sem: set,
                       dias_gravados: Optional[int] = None) -> Optional[Dict[str, Any]]:
    """Câmera com os dias "não verificados" (`?`) preenchidos pela nova checagem do agente depois do backup; None se
    nada mudou. Dias em "AAAA-MM-DD". Só mexe no que faltava: dia já verificado nunca é reescrito, então um resultado
    atrasado não estraga uma leitura mais nova. O último dia do mapa define `status_gravacao`."""
    mapa = cam.get("mapa")
    faltam = sorted(set(cam.get("dias_nao_verificados") or []))
    # Os `?` do mapa e `dias_nao_verificados` são a mesma lista, na mesma ordem (do mais antigo para o mais novo)
    if not isinstance(mapa, str) or mapa.count(MAPA_NAO_VERIFICADO) != len(faltam):
        return None
    achados = {d: MAPA_GRAVOU if d in dias_com else MAPA_NAO_GRAVOU
               for d in faltam if d in dias_com or d in dias_sem}
    completa_total = dias_gravados is not None and cam.get("dias_gravados") is None
    if not achados and not completa_total:
        return None

    nova = dict(cam)
    if completa_total:
        nova["dias_gravados"] = dias_gravados
    if achados:
        simbolos = iter([achados.get(d, MAPA_NAO_VERIFICADO) for d in faltam])
        novo_mapa = "".join(next(simbolos) if c == MAPA_NAO_VERIFICADO else c for c in mapa)
        com = set(cam.get("dias_com_gravacao") or []) | {d for d, s in achados.items() if s == MAPA_GRAVOU}
        nova.update(mapa=novo_mapa, total_dias=len(com), dias_com_gravacao=sorted(com, reverse=True),
                    dias_nao_verificados=[d for d in reversed(faltam) if d not in achados])
        if mapa[-1] == MAPA_NAO_VERIFICADO and novo_mapa[-1] != MAPA_NAO_VERIFICADO:
            nova["status_gravacao"] = "COM_GRAVACAO" if novo_mapa[-1] == MAPA_GRAVOU else "SEM_GRAVACAO"
    return nova


def rotulo_sem_gravacao(cam: Dict[str, Any]) -> str:
    """Texto do selo de uma câmera SEM_GRAVACAO."""
    return ROTULO_SEM_GRAVACAO_PROLONGADA if sem_gravacao_prolongada(cam) else ROTULO_SEM_GRAVACAO_HOJE


def texto_contagem_sem_gravacao(sem_gravacao: int, prolongada: int) -> str:
    """"2 sem gravação hoje · 1 sem gravação há 5+ dias" (só as partes que não são zero)."""
    partes = []
    if sem_gravacao - prolongada > 0:
        partes.append(f"{sem_gravacao - prolongada} {ROTULO_SEM_GRAVACAO_HOJE.lower()}")
    if prolongada > 0:
        partes.append(f"{prolongada} {ROTULO_SEM_GRAVACAO_PROLONGADA.lower()}")
    return " · ".join(partes)
