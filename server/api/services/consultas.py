"""Consultas consolidadas e enxutas, feitas para as IAs (MCP) e para respostas rápidas.

As rotas comuns do painel devolvem tudo de um nível só (o Cliente sem as câmeras, o equipamento com o histórico de
gravação de cada câmera) e respostas de dezenas de MB: a IA precisava juntar várias chamadas, a resposta era cortada
e ela respondia com o que tinha (ex.: "0 câmeras offline" sem ter olhado todas as máquinas). Aqui cada consulta
percorre TODAS as máquinas do escopo e devolve contagens prontas e só os itens com problema, sem fotos nem
histórico. Somente leitura; o escopo segue a conta e as máquinas liberadas ao usuário (REGRA-010).
"""
from datetime import datetime
from typing import Any, Dict, Iterable, List, Optional, Tuple
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session, joinedload, selectinload

from auth import Contexto
from models import NVR, Customer, Machine
from routers.machines import check_machine_online
from services import hardware
from services import pabx as servico_pabx
from services.camera_offline import formatar_offline_ha, segundos_offline
from services.dashboards.widgets import (
    alarme_publico,
    hikcentral_publico,
    antena_publico,
    equipamento_tem_problema,
    olt_publico,
    telemetria_equipamento_publica,
)
from services.datas import iso_utc_z as _iso
from services.escopo import filtrar_maquinas, filtrar_por_conta, obter_cliente, obter_maquina
from services.gravacao_camera import (
    ROTULO_SEM_GRAVACAO_HOJE,
    ROTULO_SEM_GRAVACAO_PROLONGADA,
    rotulo_sem_gravacao,
    sem_gravacao_prolongada,
    texto_contagem_sem_gravacao,
)

# O que cada tipo é, para a IA não confundir (ex.: contar equipamentos como "gravadores").
TIPOS_INFO: Dict[str, str] = {
    "NVR": "Gravador de câmeras (NVR/DVR). Sempre tem câmeras.",
    "DIGIFORT": "Software de monitoramento e gravação de câmeras (VMS Digifort). Sempre tem câmeras.",
    "DEFENSE": "Intelbras Defense IA: VMS de câmeras e/ou centrais de alarme. Pode ter câmeras ou não.",
    "HIKCENTRAL": "Hikvision HikCentral: VMS de câmeras (backup da configuração do servidor e, com a leitura ligada, "
                  "alarmes, saúde, gravadores e licença em 'hikcentral'). Pode ter câmeras.",
    "MIXED": "Equipamento misto (legado). Pode ter câmeras.",
    "CAMERA": "Câmera avulsa. O status dela vem do gravador/VMS da mesma máquina, que já a conta.",
    "OLT": "OLT de fibra óptica (rede GPON): status das ONUs dos clientes.",
    "ONU": "ONU de fibra óptica.",
    "PABX": "Central telefônica (PABX Issabel): backup e, com o monitoramento do agente, ramais, troncos, filas e "
            "saúde em 'pabx' (leitura guardada; para ramais e troncos lidos na hora, use consultar_pabx).",
    "MIKROTIK": "Roteador Mikrotik.",
    "ANTENA": "Monitor de antenas Wi-Fi/rádio (online/offline e latência).",
}
TIPOS_SEMPRE_CAMERAS = ("NVR", "DIGIFORT")
TIPOS_TALVEZ_CAMERAS = ("DEFENSE", "HIKCENTRAL", "MIXED")
TIPOS_COM_CAMERAS = TIPOS_SEMPRE_CAMERAS + TIPOS_TALVEZ_CAMERAS
SITUACOES_CAMERA = ("PROBLEMAS", "OFFLINE", "SEM_GRAVACAO", "ONLINE", "TODAS")
LIMITE_PADRAO_CAMERAS = 500


def _tipo(e: NVR) -> str:
    return (e.tipo or "NVR").upper()


def _maquinas(db: Session, ctx: Contexto, customer_id: Optional[UUID] = None,
              machine_id: Optional[UUID] = None) -> List[Machine]:
    """Máquinas do escopo (conta + máquinas liberadas), com equipamentos e Cliente carregados de uma vez."""
    q = db.query(Machine).options(selectinload(Machine.equipamentos), joinedload(Machine.customer))
    if customer_id is not None:
        q = q.filter(Machine.customer_id == customer_id)
    if machine_id is not None:
        q = q.filter(Machine.id == machine_id)
    q = filtrar_maquinas(filtrar_por_conta(q, Machine.conta_id, ctx), Machine.id, ctx)
    return q.order_by(Machine.queue_order, Machine.name).all()


def resolver_cliente(db: Session, ctx: Contexto, cliente: str) -> Customer:
    """Aceita o id do Cliente ou o nome (inteiro ou parte, sem diferenciar maiúsculas). Ambíguo = 409 com as opções."""
    texto = (cliente or "").strip()
    if not texto:
        raise HTTPException(status_code=422, detail="Informe o id ou o nome do Cliente.")
    try:
        return obter_cliente(db, ctx, UUID(texto))
    except ValueError:
        pass
    base = filtrar_por_conta(db.query(Customer), Customer.conta_id, ctx)
    exatos = base.filter(func.lower(Customer.name) == texto.lower()).all()
    achados = exatos or base.filter(Customer.name.ilike(f"%{texto}%")).order_by(Customer.name).all()
    achados = [c for c in achados if ctx.maquinas_permitidas is None
               or any(m.id in ctx.maquinas_permitidas for m in c.machines)]
    if not achados:
        raise HTTPException(status_code=404, detail=(
            f"Nenhum Cliente com o nome '{texto}'. Use a ferramenta buscar_no_sistema ou list_customers para ver "
            "os nomes."))
    if len(achados) > 1:
        nomes = "; ".join(f"{c.name} (id {c.id})" for c in achados[:20])
        raise HTTPException(status_code=409, detail=(
            f"Mais de um Cliente combina com '{texto}': {nomes}. Repita a consulta com o id do Cliente certo."))
    return achados[0]


# ─── Câmeras ────────────────────────────────────────────────────────────
def _comunicacao(cam: dict) -> str:
    com = cam.get("status_comunicacao")
    if com:
        return str(com).upper()
    if cam.get("online") is True:
        return "ONLINE"
    if cam.get("online") is False:
        return "OFFLINE"
    return "DESCONHECIDO"


def _situacao(cam: dict) -> str:
    """OFFLINE (sem comunicação), SEM_GRAVACAO (online, mas sem gravar), GRAVANDO ou NAO_VERIFICADO."""
    if _comunicacao(cam) != "ONLINE":
        return "OFFLINE"
    gravacao = cam.get("status_gravacao")
    if gravacao == "SEM_GRAVACAO":
        return "SEM_GRAVACAO"
    if gravacao == "COM_GRAVACAO":
        return "GRAVANDO"
    return "NAO_VERIFICADO"


def cameras_do_equipamento(e: NVR) -> Optional[List[dict]]:
    """Câmeras reportadas pelo agente (None = o equipamento ainda não mandou a lista)."""
    raw = e.last_recording_status
    if not isinstance(raw, list):
        return None
    return [c for c in raw if isinstance(c, dict)]


def contar_cameras(cams: Iterable[dict]) -> Dict[str, int]:
    """Totais por situação; `sem_gravacao_prolongada` (5+ dias) já está dentro de `sem_gravacao`."""
    cnt = {"total": 0, "online": 0, "offline": 0, "gravando": 0, "sem_gravacao": 0, "sem_gravacao_prolongada": 0,
           "nao_verificado": 0}
    for cam in cams:
        cnt["total"] += 1
        s = _situacao(cam)
        if s == "OFFLINE":
            cnt["offline"] += 1
            continue
        cnt["online"] += 1
        cnt[s.lower()] += 1
        if s == "SEM_GRAVACAO" and sem_gravacao_prolongada(cam):
            cnt["sem_gravacao_prolongada"] += 1
    return cnt


def _camera_publica(cam: dict, m: Machine, e: NVR, agora: datetime) -> Dict[str, Any]:
    seg, aprox = segundos_offline(cam, agora)
    item = {
        "cliente": m.customer.name if m.customer else None,
        "maquina": m.name,
        "machine_id": str(m.id),
        "equipamento": e.name,
        "equipamento_id": str(e.id),
        "equipamento_tipo": _tipo(e),
        "canal": cam.get("canal"),
        "nome": cam.get("nome") or "Câmera",
        "ip": cam.get("ip"),
        "situacao": _situacao(cam),
        "comunicacao": _comunicacao(cam),
        "gravacao": cam.get("status_gravacao"),
        "dias_com_gravacao": cam.get("total_dias"),
    }
    if item["situacao"] == "SEM_GRAVACAO":
        item["sem_gravacao_prolongada"] = sem_gravacao_prolongada(cam)
        item["sem_gravacao_texto"] = rotulo_sem_gravacao(cam)
    if seg is not None:
        item["offline_desde"] = cam.get("offline_desde")
        item["offline_ha"] = formatar_offline_ha(seg, aprox)
    noite = cam.get("imagem_noite")
    if isinstance(noite, dict) and noite.get("status") and noite.get("status") != "OK":
        item["foto_noite"] = noite.get("status")
    return item


def _casa_situacao(situacao_cam: str, filtro: str) -> bool:
    if filtro == "TODAS":
        return True
    if filtro == "PROBLEMAS":
        return situacao_cam in ("OFFLINE", "SEM_GRAVACAO")
    if filtro == "ONLINE":
        return situacao_cam != "OFFLINE"
    return situacao_cam == filtro


def validar_situacao(situacao: Optional[str]) -> str:
    situacao = (situacao or "PROBLEMAS").upper()
    if situacao not in SITUACOES_CAMERA:
        raise HTTPException(status_code=422, detail=f"situacao deve ser uma de: {', '.join(SITUACOES_CAMERA)}.")
    return situacao


def consultar_cameras(db: Session, ctx: Contexto, cliente: Optional[str] = None, machine_id: Optional[UUID] = None,
                      equipamento_id: Optional[UUID] = None, situacao: str = "PROBLEMAS", busca: Optional[str] = None,
                      limite: int = LIMITE_PADRAO_CAMERAS) -> Dict[str, Any]:
    situacao = validar_situacao(situacao)
    customer = resolver_cliente(db, ctx, cliente) if cliente else None
    if machine_id is not None:
        obter_maquina(db, ctx, machine_id)
    maquinas = _maquinas(db, ctx, customer.id if customer else None, machine_id)
    agora = datetime.utcnow()
    termo = (busca or "").strip().lower()

    totais = contar_cameras([])
    por_maquina: List[Dict[str, Any]] = []
    sem_dados: List[Dict[str, Any]] = []
    lista: List[Dict[str, Any]] = []
    encontradas = 0
    equipamentos_lidos = 0

    for m in maquinas:
        cnt_maquina = contar_cameras([])
        equipamentos = []
        for e in m.equipamentos:
            if equipamento_id is not None and e.id != equipamento_id:
                continue
            tipo = _tipo(e)
            if not e.active or tipo == "CAMERA":
                continue
            cams = cameras_do_equipamento(e)
            if cams is None:
                if tipo in TIPOS_SEMPRE_CAMERAS:
                    sem_dados.append({"maquina": m.name, "equipamento": e.name, "equipamento_id": str(e.id),
                                      "tipo": tipo, "motivo": "O agente ainda não enviou a lista de câmeras."})
                continue
            equipamentos_lidos += 1
            cnt = contar_cameras(cams)
            for k in cnt:
                cnt_maquina[k] += cnt[k]
            equipamentos.append({"equipamento": e.name, "equipamento_id": str(e.id), "tipo": tipo,
                                 "atualizado_em": _iso(e.updated_at), **cnt})
            for cam in cams:
                if termo and termo not in str(cam.get("nome") or "").lower() and termo not in str(cam.get("ip") or ""):
                    continue
                if not _casa_situacao(_situacao(cam), situacao):
                    continue
                encontradas += 1
                if len(lista) < limite:
                    lista.append(_camera_publica(cam, m, e, agora))
        for k in cnt_maquina:
            totais[k] += cnt_maquina[k]
        por_maquina.append({
            "maquina": m.name, "machine_id": str(m.id), "cliente": m.customer.name if m.customer else None,
            "maquina_online": check_machine_online(m), "maquina_ativa": bool(m.active),
            **cnt_maquina, "equipamentos": equipamentos,
        })

    lista.sort(key=lambda c: (c["situacao"] != "OFFLINE", c["maquina"], c["equipamento"], str(c["canal"])))
    avisos = []
    if encontradas > len(lista):
        avisos.append(f"Lista limitada a {len(lista)} de {encontradas} câmeras; os totais contam todas.")
    if sem_dados:
        avisos.append(f"{len(sem_dados)} equipamento(s) de câmera sem lista de câmeras: não entram nos totais.")
    offline_maquinas = [p["maquina"] for p in por_maquina if not p["maquina_online"]]
    if offline_maquinas:
        avisos.append("Máquina(s) offline (os dados delas podem estar desatualizados): " + ", ".join(offline_maquinas))
    return {
        "escopo": {
            "cliente": customer.name if customer else None,
            "customer_id": str(customer.id) if customer else None,
            "machine_id": str(machine_id) if machine_id else None,
            "equipamento_id": str(equipamento_id) if equipamento_id else None,
            "maquinas_consultadas": len(maquinas),
            "equipamentos_com_cameras_consultados": equipamentos_lidos,
            "filtro_situacao": situacao,
            "busca": busca or None,
        },
        "totais": totais,
        "cameras_encontradas": encontradas,
        "cameras": lista,
        "por_maquina": por_maquina,
        "equipamentos_sem_dados": sem_dados,
        "avisos": avisos,
        "consultado_em": _iso(agora),
    }


# ─── Resumo por equipamento ─────────────────────────────────────────────
def _conexao(e: NVR) -> Optional[Dict[str, Any]]:
    c = e.conexao_status
    if not isinstance(c, dict):
        return None
    return {"ok": c.get("ok"), "mensagem": c.get("mensagem"), "testado_em": c.get("testado_em")}


def resumo_equipamento(e: NVR, agora: datetime) -> Tuple[Dict[str, Any], List[str]]:
    """(resumo enxuto do equipamento, problemas em texto)."""
    tipo = _tipo(e)
    item: Dict[str, Any] = {
        "equipamento": e.name, "equipamento_id": str(e.id), "tipo": tipo, "o_que_e": TIPOS_INFO.get(tipo, tipo),
        "ativo": bool(e.active), "ip": e.ip, "ultimo_backup_em": _iso(e.ultimo_backup_em),
        "dados_atualizados_em": _iso(e.updated_at),
    }
    problemas: List[str] = []
    conexao = _conexao(e)
    if conexao:
        item["ultimo_teste_conexao"] = conexao
        if conexao.get("ok") is False:
            problemas.append(f"teste de conexão falhou: {conexao.get('mensagem')}")

    cams = cameras_do_equipamento(e)
    if tipo in TIPOS_COM_CAMERAS:
        if cams is None:
            item["cameras"] = None
            if tipo in TIPOS_SEMPRE_CAMERAS:
                problemas.append("sem lista de câmeras enviada pelo agente")
        else:
            cnt = contar_cameras(cams)
            item["cameras"] = cnt
            offline = [c for c in cams if _situacao(c) == "OFFLINE"]
            sem_grav = [c for c in cams if _situacao(c) == "SEM_GRAVACAO"]
            if offline:
                nomes = ", ".join(str(c.get("nome") or c.get("canal")) for c in offline[:10])
                problemas.append(f"{len(offline)} câmera(s) offline: {nomes}" + (" ..." if len(offline) > 10 else ""))
            for rotulo in (ROTULO_SEM_GRAVACAO_PROLONGADA, ROTULO_SEM_GRAVACAO_HOJE):
                grupo = [c for c in sem_grav if rotulo_sem_gravacao(c) == rotulo]
                if grupo:
                    nomes = ", ".join(str(c.get("nome") or c.get("canal")) for c in grupo[:10])
                    problemas.append(f"{len(grupo)} câmera(s) {rotulo.lower()}: {nomes}" + (" ..." if len(grupo) > 10 else ""))

    if tipo == "OLT":
        olts = olt_publico(e.olt_status, e.name)
        if olts:
            soma: Dict[str, int] = {}
            for o in olts:
                for k, v in o["totais"].items():
                    soma[k] = soma.get(k, 0) + v
            item["onus"] = soma
            fora = soma.get("offline", 0) + soma.get("falha", 0) + soma.get("sem_energia", 0)
            if fora:
                problemas.append(f"{fora} ONU(s) fora do ar (offline/falha/sem energia)")
            if soma.get("sinal_ruim"):
                problemas.append(f"{soma['sinal_ruim']} ONU(s) com sinal ruim")
            if any(o["falha_leitura"] for o in olts):
                problemas.append("falha ao ler a OLT")
        else:
            item["onus"] = None

    if tipo == "ANTENA":
        dados = antena_publico(e.antena_status, agora)
        if dados:
            item["antenas"] = {k: dados[k] for k in ("total", "online", "offline", "sem_registro", "erro")}
            fora = [a["nome"] for a in dados["antenas"] if a["status"] != "ONLINE"]
            if fora:
                problemas.append(f"{len(fora)} antena(s) fora: {', '.join(fora[:10])}")
        else:
            item["antenas"] = None

    if tipo == "PABX" and servico_pabx.monitorado(e.config_extra):
        item["pabx"] = servico_pabx.resumo(e.pabx_status)
        if item["pabx"]:
            problemas.extend(servico_pabx.problemas(e.pabx_status, e.config_extra))

    if tipo == "DEFENSE" and isinstance(e.last_alarm_status, dict):
        dados = alarme_publico(e.last_alarm_status, publico=False)
        if dados:
            item["centrais_alarme"] = dados["totais"]
            if dados["totais"]["disparos"]:
                problemas.append(f"{dados['totais']['disparos']} partição(ões) de alarme disparada(s)")
            if dados["totais"]["desconectadas"]:
                problemas.append(f"{dados['totais']['desconectadas']} central(is) de alarme desconectada(s)")

    if tipo == "HIKCENTRAL":
        dados = hikcentral_publico(e.hikcentral_status, publico=False, agora=agora)
        if dados:
            alarmes = dados.get("alarmes") or {}
            item["hikcentral"] = {
                "cameras": {k: v for k, v in (dados.get("cameras") or {}).items() if k != "lista_offline"} or None,
                "alarmes": {k: alarmes.get(k) for k in ("dias", "total", "sem_confirmar", "por_nome")} or None,
                "backup_do_hikcentral": dados.get("backup"), "licenca": dados.get("licenca"),
                "gravadores": dados.get("gravadores"),
            }
            problemas.extend(p["texto"] for p in dados["problemas"])

    tele = telemetria_equipamento_publica(e.last_telemetry_status)
    if tele and equipamento_tem_problema(tele):
        problemas.append("telemetria com alerta (CPU/RAM alta ou HD com defeito/sumido)")

    if problemas:
        item["problemas"] = problemas
    return item, problemas


def _resumo_maquina(m: Machine, agora: datetime) -> Tuple[Dict[str, Any], List[Dict[str, Any]], Dict[str, int]]:
    online = check_machine_online(m)
    equipamentos = []
    problemas: List[Dict[str, Any]] = []
    cams = contar_cameras([])
    avulsas = 0
    por_tipo: Dict[str, int] = {}
    if not m.active:
        problemas.append({"maquina": m.name, "problema": "máquina desativada no painel"})
    elif not online:
        problemas.append({"maquina": m.name, "problema": f"agente offline (último contato {_iso(m.last_seen)})"})
    if m.last_backup_status and m.last_backup_status != "OK":
        problemas.append({"maquina": m.name, "problema": f"último backup {m.last_backup_status} em {_iso(m.last_backup_at)}"})
    for e in m.equipamentos:
        tipo = _tipo(e)
        por_tipo[tipo] = por_tipo.get(tipo, 0) + 1
        if tipo == "CAMERA":
            avulsas += 1  # o status vem do gravador da máquina, que já está contado
            continue
        item, probs = resumo_equipamento(e, agora)
        equipamentos.append(item)
        if isinstance(item.get("cameras"), dict) and e.active:
            for k, v in item["cameras"].items():
                cams[k] += v
        for p in probs:
            if e.active:
                problemas.append({"maquina": m.name, "equipamento": e.name, "tipo": tipo, "problema": p})
    resumo = {
        "maquina": m.name, "machine_id": str(m.id), "ativa": bool(m.active), "online": online,
        "ultimo_contato": _iso(m.last_seen), "agente": m.agente_tipo, "versao_agente": m.agent_version,
        "ultimo_backup_em": _iso(m.last_backup_at), "ultimo_backup_status": m.last_backup_status,
        "equipamentos_por_tipo": por_tipo, "cameras": cams,
        "equipamentos": equipamentos,
    }
    if avulsas:
        resumo["cameras_avulsas_cadastradas"] = avulsas
    return resumo, problemas, por_tipo


def problemas_das_maquinas(db: Session, ctx: Contexto, customer_id: UUID,
                           machine_id: Optional[UUID] = None) -> Tuple[List[Machine], List[Dict[str, Any]]]:
    """(máquinas do Cliente no escopo, problemas de cada uma), só da máquina dada se `machine_id` vier.
    Mesmos problemas da visao_geral_cliente (usado no texto sugerido do chamado do GLPI)."""
    maquinas = _maquinas(db, ctx, customer_id, machine_id)
    agora = datetime.utcnow()
    problemas: List[Dict[str, Any]] = []
    for m in maquinas:
        problemas += _resumo_maquina(m, agora)[1]
    return maquinas, problemas


def visao_geral_cliente(db: Session, ctx: Contexto, cliente: str) -> Dict[str, Any]:
    customer = resolver_cliente(db, ctx, cliente)
    maquinas = _maquinas(db, ctx, customer.id)
    agora = datetime.utcnow()
    resumos, problemas = [], []
    por_tipo: Dict[str, int] = {}
    cams = contar_cameras([])
    for m in maquinas:
        r, p, t = _resumo_maquina(m, agora)
        resumos.append(r)
        problemas += p
        for k, v in t.items():
            por_tipo[k] = por_tipo.get(k, 0) + v
        if m.active:
            for k, v in r["cameras"].items():
                cams[k] += v
    return {
        "cliente": customer.name,
        "customer_id": str(customer.id),
        "totais": {
            "maquinas": len(maquinas),
            "maquinas_online": sum(1 for r in resumos if r["online"]),
            "equipamentos": sum(por_tipo.values()),
            "equipamentos_por_tipo": por_tipo,
            "cameras": cams,
        },
        "problemas": problemas,
        "maquinas": resumos,
        "observacao": ("Totais somam TODAS as máquinas do Cliente. 'equipamentos' conta qualquer tipo (OLT, "
                       "Mikrotik, câmera avulsa...), não só gravadores; câmeras avulsas (tipo CAMERA) não somam em "
                       "'cameras' porque o gravador da máquina já as conta."),
        "consultado_em": _iso(agora),
    }


def _destaque(item: Dict[str, Any]) -> Optional[str]:
    """Linha curta com o estado do equipamento (ex.: "14/16 câmeras online"), para a Visão Geral."""
    cams = item.get("cameras")
    if isinstance(cams, dict) and cams.get("total"):
        texto = f"{cams['online']}/{cams['total']} câmeras online"
        sem = texto_contagem_sem_gravacao(cams.get("sem_gravacao", 0), cams.get("sem_gravacao_prolongada", 0))
        return texto + (f" · {sem}" if sem else "")
    onus = item.get("onus")
    if isinstance(onus, dict) and onus.get("total"):
        fora = onus.get("offline", 0) + onus.get("falha", 0) + onus.get("sem_energia", 0)
        return f"{onus['total'] - fora}/{onus['total']} ONUs no ar"
    antenas = item.get("antenas")
    if isinstance(antenas, dict) and antenas.get("total"):
        return f"{antenas['online']}/{antenas['total']} antenas online"
    pabx = item.get("pabx")
    if isinstance(pabx, dict) and pabx.get("ramais"):
        return f"{pabx['ramais'] - pabx['ramais_offline']}/{pabx['ramais']} ramais online"
    alarmes = item.get("centrais_alarme")
    if isinstance(alarmes, dict) and alarmes.get("centrais"):
        return f"{alarmes['centrais']} central(is) de alarme · {alarmes['armadas']}/{alarmes['particoes']} partições armadas"
    hik = (item.get("hikcentral") or {}).get("cameras")
    if isinstance(hik, dict) and hik.get("total"):
        return f"{hik['total'] - (hik.get('offline') or 0)}/{hik['total']} câmeras online"
    return None


def pontos_de_atencao(db: Session, ctx: Contexto) -> Dict[str, Any]:
    """Pontos de atenção de cada equipamento ativo, por máquina, para o box "uma por linha" da Visão Geral. Dados
    guardados (sem pedir leitura na hora aos agentes); sem IP nem senha. Câmeras avulsas (tipo CAMERA) só entram na
    contagem: o status delas vem do gravador da máquina."""
    agora = datetime.utcnow()
    maquinas: Dict[str, Any] = {}
    for m in _maquinas(db, ctx):
        equipamentos, avulsas = [], 0
        for e in m.equipamentos:
            if not e.active:
                continue
            if _tipo(e) == "CAMERA":
                avulsas += 1
                continue
            item, problemas = resumo_equipamento(e, agora)
            conexao = item.get("ultimo_teste_conexao") or {}
            equipamentos.append({
                "id": item["equipamento_id"], "nome": item["equipamento"], "tipo": item["tipo"],
                "destaque": _destaque(item), "ultimo_backup_em": item["ultimo_backup_em"],
                "conexao_ok": conexao.get("ok"), "problemas": problemas,
            })
        # Os com problema primeiro, depois por nome
        equipamentos.sort(key=lambda x: (not x["problemas"], x["nome"].lower()))
        maquinas[str(m.id)] = {"equipamentos": equipamentos, "cameras_avulsas": avulsas}
    return {"maquinas": maquinas, "consultado_em": _iso(agora)}


def panorama(db: Session, ctx: Contexto, somente_com_problemas: bool = False) -> Dict[str, Any]:
    """Um resumo por Cliente (e um grupo 'Sem Cliente'), com contagens e problemas."""
    maquinas = _maquinas(db, ctx)
    agora = datetime.utcnow()
    grupos: Dict[Any, Dict[str, Any]] = {}
    for m in maquinas:
        chave = m.customer_id
        g = grupos.get(chave)
        if g is None:
            g = grupos[chave] = {
                "cliente": m.customer.name if m.customer else "(sem Cliente)",
                "customer_id": str(m.customer_id) if m.customer_id else None,
                "maquinas": 0, "maquinas_online": 0, "equipamentos_por_tipo": {},
                "cameras": contar_cameras([]), "problemas": [],
            }
        r, p, t = _resumo_maquina(m, agora)
        g["maquinas"] += 1
        g["maquinas_online"] += int(r["online"])
        for k, v in t.items():
            g["equipamentos_por_tipo"][k] = g["equipamentos_por_tipo"].get(k, 0) + v
        if m.active:
            for k, v in r["cameras"].items():
                g["cameras"][k] += v
        g["problemas"] += p
    clientes = sorted(grupos.values(), key=lambda g: (not g["problemas"], g["cliente"].lower()))
    if somente_com_problemas:
        clientes = [g for g in clientes if g["problemas"]]
    for g in clientes:
        g["total_problemas"] = len(g["problemas"])
        if len(g["problemas"]) > 30:
            g["problemas"] = g["problemas"][:30] + [{"problema": f"... e mais {len(g['problemas']) - 30}"}]
    return {"clientes": clientes, "total_clientes": len(grupos), "consultado_em": _iso(agora)}


def buscar(db: Session, ctx: Contexto, termo: str, limite: int = 50) -> Dict[str, Any]:
    """Procura o termo no nome de Clientes, Máquinas, Equipamentos (e IP) e câmeras (nome e IP)."""
    t = (termo or "").strip()
    if len(t) < 2:
        raise HTTPException(status_code=422, detail="Digite ao menos 2 caracteres para buscar.")
    tl = t.lower()
    clientes = [c for c in filtrar_por_conta(db.query(Customer), Customer.conta_id, ctx)
                .filter(Customer.name.ilike(f"%{t}%")).order_by(Customer.name).limit(limite).all()
                if ctx.maquinas_permitidas is None or any(m.id in ctx.maquinas_permitidas for m in c.machines)]
    maquinas = _maquinas(db, ctx)
    achou_maq, achou_eq, achou_cam = [], [], []
    for m in maquinas:
        cli = m.customer.name if m.customer else None
        if tl in (m.name or "").lower():
            achou_maq.append({"maquina": m.name, "machine_id": str(m.id), "cliente": cli,
                              "customer_id": str(m.customer_id) if m.customer_id else None,
                              "online": check_machine_online(m)})
        for e in m.equipamentos:
            if tl in (e.name or "").lower() or tl in (e.ip or "").lower():
                achou_eq.append({"equipamento": e.name, "equipamento_id": str(e.id), "tipo": _tipo(e),
                                 "ip": e.ip, "maquina": m.name, "machine_id": str(m.id), "cliente": cli})
            for cam in cameras_do_equipamento(e) or []:
                if tl in str(cam.get("nome") or "").lower() or tl == str(cam.get("ip") or "").lower():
                    achou_cam.append({"camera": cam.get("nome"), "canal": cam.get("canal"), "ip": cam.get("ip"),
                                      "situacao": _situacao(cam), "equipamento": e.name,
                                      "equipamento_id": str(e.id), "maquina": m.name, "machine_id": str(m.id),
                                      "cliente": cli})
    return {
        "termo": t,
        "clientes": [{"cliente": c.name, "customer_id": str(c.id)} for c in clientes],
        "maquinas": achou_maq[:limite],
        "equipamentos": achou_eq[:limite],
        "cameras": achou_cam[:limite],
        "totais": {"clientes": len(clientes), "maquinas": len(achou_maq), "equipamentos": len(achou_eq),
                   "cameras": len(achou_cam)},
    }


# ─── Inventário de hardware ─────────────────────────────────────────────
AGENTE_COM_HARDWARE = (1, 1, 81)


def _sem_hardware(m: Machine) -> str:
    """Por que a máquina ainda não tem inventário."""
    if m.last_seen is None:
        return "o agente nunca se comunicou"
    try:
        versao = tuple(int(p) for p in str(m.agent_version or "0").split("."))
    except ValueError:
        versao = (0,)
    if versao < AGENTE_COM_HARDWARE:
        return f"agente {m.agent_version or 'antigo'}: o inventário começa na 1.1.81"
    return "ainda não enviado pelo agente"


def _ficha_hardware(m: Machine) -> Dict[str, Any]:
    inv = hardware.da_maquina(m.telemetry)
    ficha: Dict[str, Any] = {
        "cliente": m.customer.name if m.customer else None, "maquina": m.name, "machine_id": str(m.id),
        "maquina_online": check_machine_online(m), "maquina_ativa": bool(m.active),
        "tipo_agente": m.agente_tipo, "versao_agente": m.agent_version, "visto_em": _iso(m.last_seen),
        "sem_dados": None if inv else _sem_hardware(m),
    }
    if inv:
        ficha.update({k: inv.get(k) for k in ("virtual", "sistema", "equipamento", "placa_mae", "bios",
                                              "processador", "memoria", "videos")})
        ficha["discos"] = hardware.discos_da_maquina(m.telemetry)
    return ficha


def _texto_hardware(f: Dict[str, Any]) -> str:
    """Tudo o que a busca livre olha numa ficha."""
    cpu, mem, so, eq = (f.get(k) or {} for k in ("processador", "memoria", "sistema", "equipamento"))
    partes = [f.get("cliente"), f.get("maquina"), cpu.get("nome"), cpu.get("geracao"), mem.get("tipo"),
              mem.get("formato"), so.get("nome"), eq.get("fabricante"), eq.get("modelo"),
              (f.get("placa_mae") or {}).get("modelo")]
    partes += [v.get("nome") for v in f.get("videos") or []]
    partes += [d.get("modelo") for d in f.get("discos") or []]
    return " ".join(str(p) for p in partes if p).lower()


def consultar_hardware(db: Session, ctx: Contexto, cliente: Optional[str] = None, machine_id: Optional[UUID] = None,
                       busca: Optional[str] = None, tipo_memoria: Optional[str] = None,
                       memoria_ate_gb: Optional[float] = None) -> Dict[str, Any]:
    customer = resolver_cliente(db, ctx, cliente) if cliente else None
    if machine_id is not None:
        obter_maquina(db, ctx, machine_id)
    fichas = [_ficha_hardware(m) for m in _maquinas(db, ctx, customer.id if customer else None, machine_id)]
    com = [f for f in fichas if not f["sem_dados"]]

    def contar(valores):
        saida: Dict[str, int] = {}
        for v in valores:
            saida[v or "não informado"] = saida.get(v or "não informado", 0) + 1
        return dict(sorted(saida.items(), key=lambda t: -t[1]))

    totais = {
        "maquinas": len(fichas), "com_inventario": len(com), "sem_inventario": len(fichas) - len(com),
        "maquinas_virtuais": sum(1 for f in com if f["virtual"]),
        "por_tipo_de_memoria": contar((f["memoria"] or {}).get("tipo") for f in com if not f["virtual"]),
        "por_sistema": contar((f["sistema"] or {}).get("nome") for f in com),
        "por_geracao_de_processador": contar((f["processador"] or {}).get("geracao") for f in com),
    }

    achadas = fichas
    termo = (busca or "").strip().lower()
    if termo:
        achadas = [f for f in achadas if termo in _texto_hardware(f)]
    if tipo_memoria:
        alvo = tipo_memoria.strip().upper()
        achadas = [f for f in achadas if alvo in str((f.get("memoria") or {}).get("tipo") or "").upper().split(" + ")]
    if memoria_ate_gb is not None:
        # O Windows desconta a memória reservada (vídeo integrado): "8 GB" aparece como 7,8
        achadas = [f for f in achadas
                   if (total := (f.get("memoria") or {}).get("total_gb")) is not None and total <= memoria_ate_gb + 0.3]
    return {
        "escopo": {"cliente": customer.name if customer else None, "machine_id": str(machine_id) if machine_id else None,
                   "busca": busca or None, "tipo_memoria": tipo_memoria or None, "memoria_ate_gb": memoria_ate_gb},
        "totais": totais, "maquinas_encontradas": len(achadas), "maquinas": achadas,
    }


def tipos_de_equipamento() -> Dict[str, Any]:
    return {
        "tipos": [{"tipo": k, "o_que_e": v} for k, v in TIPOS_INFO.items()],
        "regras": [
            "NVR e DIGIFORT são exclusivamente de câmeras; DEFENSE pode ter câmeras ou só centrais de alarme.",
            "Para qualquer pergunta sobre um Cliente, considere TODAS as máquinas dele (use visao_geral_cliente).",
            "'nvr_count' das máquinas conta equipamentos de qualquer tipo, não gravadores.",
            "Câmera OFFLINE = sem comunicação; SEM_GRAVACAO = online, mas não gravou hoje. Com sem_gravacao_prolongada = "
            "true, não gravou em nenhum dos últimos 5 dias (contando hoje): é o caso grave.",
        ],
    }
