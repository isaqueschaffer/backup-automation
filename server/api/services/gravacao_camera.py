"""Há quanto tempo a câmera está sem gravar, pelo mapa de 15 dias do agente (NVR, Digifort e Defense).

O agente manda `status_gravacao` = SEM_GRAVACAO quando a câmera não gravou HOJE. Este módulo separa dois casos:
- não gravou hoje, mas gravou há pouco: atenção (amarelo, "Sem gravação hoje");
- nenhum registro nos últimos DIAS_SEM_GRAVACAO_PROLONGADA dias, contando hoje: crítico (vermelho).
O código SEM_GRAVACAO continua valendo para os dois; `sem_gravacao` nas contagens é a soma e
`sem_gravacao_prolongada`, a parte crítica dela.
"""
from typing import Any, Dict

DIAS_SEM_GRAVACAO_PROLONGADA = 5
MAPA_NAO_GRAVOU = "░"  # os outros: █ gravou, ▒ parcial, · sem histórico ou não lido, ? não verificado

ROTULO_SEM_GRAVACAO_HOJE = "Sem gravação hoje"
ROTULO_SEM_GRAVACAO_PROLONGADA = f"Sem gravação há {DIAS_SEM_GRAVACAO_PROLONGADA}+ dias"


def sem_gravacao_prolongada(cam: Dict[str, Any]) -> bool:
    """True se a câmera está SEM_GRAVACAO e os últimos 5 dias do mapa (o último é hoje) são todos "não gravou".
    Dia não verificado, sem histórico ou mapa ausente/curto: False (na dúvida, fica só "sem gravação hoje")."""
    if cam.get("status_gravacao") != "SEM_GRAVACAO":
        return False
    mapa = cam.get("mapa")
    return isinstance(mapa, str) and mapa.endswith(MAPA_NAO_GRAVOU * DIAS_SEM_GRAVACAO_PROLONGADA)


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
