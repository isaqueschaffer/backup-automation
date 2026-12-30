"""Esquemas Pydantic da API (contrato com o painel e com o agente: não renomear classes nem campos)."""
from __future__ import annotations

import base64
import binascii
import re
from datetime import date, datetime, timezone
from typing import Any, Dict, List, Literal, Optional, Union
from uuid import UUID

from pydantic import BaseModel, Field, field_validator, model_validator

from services.agenda import TIPOS_SEM_BACKUP
from services.contas import TIPOS_CONTA
from services.galeria_vms import com_nomes_da_galeria
from services.segredos_config import mascarar_segredos, tem_segredos
from services.senhas import validar_senha_nova


# ─────────────────────────────────────────────
# Equipamento (antes chamado NVR)
# ─────────────────────────────────────────────
TIPOS_EQUIPAMENTO = ["NVR", "OLT", "ONU", "PABX", "MIKROTIK", "DIGIFORT", "MIXED", "DEFENSE", "CAMERA", "ANTENA", "HIKCENTRAL"]

# ─── Agenda do backup (services/agenda.py) ───
FrequenciaBackup = Literal["DIARIA", "SEMANAL", "MENSAL"]


class AgendaEquipamento(BaseModel):
    """Agenda própria de um equipamento. SEMANAL usa `dia_semana` (0=segunda .. 6=domingo); MENSAL usa `dia_mes`
    (1 a 28, existe em todo mês)."""
    frequencia: FrequenciaBackup = "DIARIA"
    hora: int = Field(..., ge=0, le=23)
    minuto: int = Field(0, ge=0, le=59)
    dia_semana: Optional[int] = Field(None, ge=0, le=6)
    dia_mes: Optional[int] = Field(None, ge=1, le=28)


class NVRBase(BaseModel):
    tipo: str = "NVR"  # um de TIPOS_EQUIPAMENTO
    name: str
    ip: str
    username: str
    config_extra: Optional[Dict[str, Any]] = None
    active: bool = True
    # Agenda própria do backup; null = segue a da Máquina/Cliente
    agenda: Optional[AgendaEquipamento] = None
    # Backup completo só quando pedido: no agendado só verifica; o arquivo fica guardado até um pedido manual
    backup_sob_demanda: bool = False


class NVRCreate(NVRBase):
    password: str


class NVRUpdate(BaseModel):
    tipo: Optional[str] = None
    name: Optional[str] = None
    ip: Optional[str] = None
    username: Optional[str] = None
    password: Optional[str] = None
    config_extra: Optional[Dict[str, Any]] = None
    active: Optional[bool] = None
    # Ausente = mantém; null explícito = volta a seguir a agenda da Máquina/Cliente
    agenda: Optional[AgendaEquipamento] = None
    backup_sob_demanda: Optional[bool] = None


class BackupGuardadoInfo(BaseModel):
    """Backup completo guardado no servidor (equipamento com backup só quando pedido)."""
    arquivo: str
    tamanho: int
    sha256: str
    recebido_em: datetime  # UTC naive


class NVRResponse(NVRBase):
    id: UUID
    machine_id: UUID
    # Último relatório de backup que trouxe o equipamento (UTC)
    ultimo_backup_em: Optional[datetime] = None
    # Data do mapa de gravação das câmeras (backup ou leitura pedida pelo painel; UTC)
    gravacao_lida_em: Optional[datetime] = None
    last_recording_status: Optional[Any] = None
    last_telemetry_status: Optional[Any] = None
    conexao_status: Optional[Any] = None
    updated_at: Optional[datetime] = None
    # Backup completo só quando pedido: herdado do Cliente (quando o tipo faz backup)
    backup_sob_demanda_herdado: bool = False
    backup_guardado: Optional[BackupGuardadoInfo] = None
    # Envio em partes em andamento: {nome, tamanho, recebido}
    backup_guardado_envio: Optional[Dict[str, Any]] = None
    # Verificação diária das imagens das câmeras ligada neste equipamento
    analise_imagem_ativa: bool = False

    model_config = {"from_attributes": True}

    @field_validator("analise_imagem_ativa", mode="before")
    @classmethod
    def _analise_nula(cls, v):
        return bool(v)

    @field_validator("backup_sob_demanda", mode="before")
    @classmethod
    def _sob_demanda_nula(cls, v):
        # Equipamento ainda não gravado (ou linha anterior à migração) chega com None
        return bool(v)

    @model_validator(mode="before")
    @classmethod
    def _ajustes_de_exibicao(cls, data):
        """Só exibição. Digifort: o painel mostra o nome que a câmera tem na Galeria (também no lugar do nome da pasta
        de gravação), mesmo antes do próximo backup. Qualquer tipo: as senhas do config_extra nunca saem do servidor."""
        if isinstance(data, dict):
            return data
        tipo = (getattr(data, "tipo", None) or "").upper()
        digifort = tipo == "DIGIFORT"
        config = getattr(data, "config_extra", None)
        maquina = getattr(data, "machine", None)
        cliente = getattr(maquina, "customer", None) if maquina is not None else None
        herdado = bool(
            cliente is not None
            and getattr(cliente, "backup_sob_demanda", False)
            and tipo not in TIPOS_SEM_BACKUP
        )
        if not digifort and not tem_segredos(config) and not herdado:
            return data
        campos = {
            nome: getattr(data, nome, None)
            for nome in cls.model_fields
            if nome != "backup_sob_demanda_herdado"
        }
        campos["backup_sob_demanda_herdado"] = herdado
        campos["config_extra"] = mascarar_segredos(config)
        if digifort:
            campos["last_recording_status"] = com_nomes_da_galeria(
                campos["last_recording_status"], list(getattr(data, "cameras_status", None) or []))
        return campos


# ─────────────────────────────────────────────
# Câmeras atreladas a um NVR
# ─────────────────────────────────────────────
class NVRCameraResponse(BaseModel):
    id: Optional[UUID] = None
    nvr_id: UUID
    canal: int
    nome: str
    ip: Optional[str] = None
    username: Optional[str] = None
    modelo: Optional[str] = None
    canal_rtsp: Optional[int] = None
    # Digifort: pasta de gravação da câmera (caminho completo vindo da planilha, ou só o nome da subpasta)
    pasta_gravacao: Optional[str] = None
    ip_compartilhado: bool = False
    has_password: bool = False
    perfect_image_base64: Optional[str] = None
    night_image_base64: Optional[str] = None
    # A Galeria lista sem as fotos (incluir_imagens=false) e busca a de cada câmera ao selecioná-la
    tem_imagem_referencia: bool = False
    tem_imagem_noite: bool = False
    night_image_date: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    status_comunicacao: Optional[str] = None
    status_gravacao: Optional[str] = None
    # SEM_GRAVACAO = não gravou hoje; True aqui = não gravou em nenhum dos últimos 5 dias (selo vermelho)
    sem_gravacao_prolongada: bool = False
    captura_status: Optional[str] = None
    captura_motivo: Optional[str] = None
    captura_horario: Optional[datetime] = None
    offline_segundos: Optional[int] = None
    offline_aprox: bool = False
    # Verificação diária das imagens (as imagens em si saem em GET .../cameras/{canal}/imagem)
    perfect_image_hora: Optional[str] = None
    tem_referencia_noite: bool = False
    referencia_noite_date: Optional[datetime] = None
    tem_imagem_dia: bool = False
    day_image_date: Optional[datetime] = None
    analise_imagem: Optional[Dict[str, Any]] = None
    # Gravação da câmera no relatório do agente (Galeria e Gravações): canal no relatório, mapa de 15 dias, dias
    # gravados e, no Digifort, a pasta de gravação usada. None = o agente ainda não informou esta câmera
    gravacao: Optional[Dict[str, Any]] = None

    model_config = {"from_attributes": True}


# ─── Câmeras RTSP individuais na Galeria (DIGIFORT / DEFENSE) ──────────────
class NVRCameraConfigItem(BaseModel):
    canal: Optional[int] = None
    nome: str
    ip: str
    username: str = "admin"
    password: Optional[str] = None
    modelo: str = "Hikvision"
    canal_rtsp: Optional[int] = Field(None, ge=1, le=512)
    # Pasta de gravação da câmera (coluna "Diretório de gravação" do export do Digifort). Caminho completo
    # ("D:\17"): o agente lê essa pasta direto. Só o nome ("17", planilhas antigas): subpasta do "Local de gravação".
    pasta_gravacao: Optional[str] = Field(None, max_length=255)


class NVRCameraBulkImport(BaseModel):
    cameras: List[NVRCameraConfigItem] = []
    sync_from_machine: bool = False
    replace_existing: bool = False


class NVRPlanilhaEntrada(BaseModel):
    nome_arquivo: str = Field(..., min_length=1, max_length=255)
    linha_cabecalho: int = Field(0, ge=0, le=20)
    linhas: List[List[str]]

    @field_validator("linhas")
    @classmethod
    def _validar_linhas(cls, v: List[List[str]]) -> List[List[str]]:
        if not v:
            raise ValueError("A planilha não pode estar vazia.")
        if len(v) > 5000:
            raise ValueError("A planilha não pode ter mais de 5000 linhas.")
        resultado: List[List[str]] = []
        for linha in v:
            if len(linha) > 100:
                raise ValueError("Cada linha pode ter no máximo 100 colunas.")
            resultado.append([
                (c[:500] if isinstance(c, str) else ("" if c is None else str(c)[:500]))
                for c in linha
            ])
        return resultado


class NVRPlanilhaResposta(BaseModel):
    nome_arquivo: str
    linha_cabecalho: int
    total_linhas: int
    importado_em: datetime
    colunas_senha: List[int]
    senhas_ocultas: bool
    linhas: List[List[str]]


class NVRCameraSetPerfect(BaseModel):
    canal: int
    nome: str
    image_base64: str
    # Como a imagem foi obtida: "ao_vivo" (horário = agora), "gravacao" (horário em `horario`, relógio do gravador)
    # ou "arquivo" (horário desconhecido). Define o horário em que a imagem do dia é capturada para comparar.
    origem: Optional[Literal["ao_vivo", "gravacao", "arquivo"]] = None
    horario: Optional[str] = None

    @field_validator("image_base64")
    @classmethod
    def _jpeg_valido(cls, v: str) -> str:
        """Captura RTSP ou upload do painel (já convertido para JPEG no navegador)."""
        v = v.split(",", 1)[1] if v.startswith("data:") else v
        try:
            dados = base64.b64decode(v, validate=True)
        except (binascii.Error, ValueError):
            raise ValueError("Imagem inválida (base64)")
        if not dados.startswith(b"\xff\xd8"):
            raise ValueError("A imagem de referência precisa ser JPEG")
        if len(dados) > 10 * 1024 * 1024:
            raise ValueError("Imagem de referência maior que 10 MB")
        return v


class NVRCameraNightImage(BaseModel):
    nvr_name: str
    canal: int
    nome: str
    image_base64: str
    night_image_date: datetime
    ip: Optional[str] = None
    modelo: Optional[str] = None
    canal_rtsp: Optional[int] = None
    # Agente >= 1.2.3: "dia" = imagem do dia da verificação diária (a data vem em night_image_date)
    periodo: Literal["noite", "dia"] = "noite"


class NVRCameraReferenciaNoite(BaseModel):
    """Usa a imagem da noite atual do canal como referência noturna (ou remove a referência)."""
    canal: int
    remover: bool = False


class AnaliseImagemConfig(BaseModel):
    ativa: bool


# ─────────────────────────────────────────────
# Máquina (computador com o agente instalado)
# ─────────────────────────────────────────────
class MachineBase(BaseModel):
    name: str
    backup_hour: int = Field(2, ge=0, le=23)
    backup_minute: int = Field(0, ge=0, le=59)
    # Agenda: DIARIA | SEMANAL (agenda_dia_semana 0=segunda..6=domingo) | MENSAL (agenda_dia_mes 1-28), no horário acima
    agenda_frequencia: FrequenciaBackup = "DIARIA"
    agenda_dia_semana: Optional[int] = Field(None, ge=0, le=6)
    agenda_dia_mes: Optional[int] = Field(None, ge=1, le=28)
    email_to: List[str] = []
    email_incluir_saude: bool = False
    active: bool = True
    # Onde o agente roda: na própria máquina (WINDOWS) ou no MikroTik (acessa cada equipamento pelo IP)
    agente_tipo: Literal["WINDOWS", "MIKROTIK"] = "WINDOWS"


class MachineCreate(MachineBase):
    zip_password: Optional[str] = None
    # Opcional: vincula ao Cliente (fim da fila) e herda o horário dele
    customer_id: Optional[UUID] = None


class MachineUpdate(BaseModel):
    # Vínculo com Cliente e ordem na fila só pelas rotas /api/v1/clients/{id}/...
    name: Optional[str] = None
    backup_hour: Optional[int] = Field(None, ge=0, le=23)
    backup_minute: Optional[int] = Field(None, ge=0, le=59)
    agenda_frequencia: Optional[FrequenciaBackup] = None
    agenda_dia_semana: Optional[int] = Field(None, ge=0, le=6)
    agenda_dia_mes: Optional[int] = Field(None, ge=1, le=28)
    email_to: Optional[List[str]] = None
    email_incluir_saude: Optional[bool] = None
    active: Optional[bool] = None
    zip_password: Optional[str] = None
    agente_tipo: Optional[Literal["WINDOWS", "MIKROTIK"]] = None


class MachineRenomear(BaseModel):
    """Só o nome da máquina: a rota que o VISUALIZADOR também pode usar (PUT /machines/{id}/nome)."""
    name: str = Field(..., min_length=1, max_length=255)

    @field_validator("name")
    @classmethod
    def _sem_vazio(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("Informe o nome da máquina.")
        return v


class MachineResponse(MachineBase):
    # Sem limites na saída: registros antigos fora da faixa não podem derrubar a listagem (500)
    backup_hour: int
    backup_minute: int
    agenda_frequencia: str = "DIARIA"
    agenda_dia_semana: Optional[int] = None
    agenda_dia_mes: Optional[int] = None
    id: UUID
    api_key_prefix: str
    last_seen: Optional[datetime] = None
    last_backup_at: Optional[datetime] = None
    last_backup_status: Optional[str] = None
    created_at: datetime
    nvr_count: int = 0
    restart_requested: bool = False
    backup_requested: bool = False
    telemetry: Optional[Dict[str, Any]] = None
    # Versão do agente informada no último ping (None = agente < 1.1.49 ou nunca pingou)
    agent_version: Optional[str] = None
    # Calculado no servidor — nunca depende do relógio do navegador
    is_online: bool = False
    current_server_time: Optional[datetime] = None
    customer_id: Optional[UUID] = None
    customer_name: Optional[str] = None
    # True quando o horário vem do Cliente (máquina vinculada)
    schedule_from_customer: bool = False
    # True quando os e-mails do relatório são os do Cliente (máquina vinculada)
    email_from_customer: bool = False
    queue_order: int = 0

    model_config = {"from_attributes": True}

    @field_validator("email_incluir_saude", mode="before")
    @classmethod
    def _email_incluir_saude_nulo(cls, v):
        return bool(v)


class MachineWithKey(MachineResponse):
    """Returned only on creation — contains the raw API key."""
    api_key: str


# ─────────────────────────────────────────────
# Backup
# ─────────────────────────────────────────────
class NVRResult(BaseModel):
    nome: str
    tipo: str = "NVR"  # um de TIPOS_EQUIPAMENTO
    status: str  # OK, PARCIAL, ERRO
    cameras: Optional[List[Dict[str, Any]]] = None
    telemetria: Optional[Dict[str, Any]] = None  # CPU/RAM/discos (NVR Hikvision)
    # Por que o equipamento não ficou OK (agente >= 1.1.69): ex. "configuração do NVR (.bin) não baixada: HTTP 503;
    # 4 câmera(s) com a gravação não verificada". Vai junto no nvr_results gravado no backup.
    motivo: Optional[str] = Field(None, max_length=500)


class BackupReportCreate(BaseModel):
    started_at: datetime
    finished_at: datetime
    status: str  # OK, PARTIAL, ERROR
    nvr_results: List[NVRResult]
    trigger: str = "scheduled"
    # Backup agendado (agente >= 1.1.75): o horário da agenda que ele atende, na hora local da máquina. O servidor
    # separa as rodadas do Cliente por horário (os semanais/mensais em outro horário têm e-mail próprio).
    agendado_para: Optional[datetime] = None


class BackupReportResponse(BaseModel):
    backup_id: UUID


class BackupResponse(BaseModel):
    id: UUID
    machine_id: UUID
    machine_name: Optional[str] = None
    # Cliente da máquina hoje (não histórico)
    customer_id: Optional[UUID] = None
    customer_name: Optional[str] = None
    started_at: Optional[datetime]
    finished_at: Optional[datetime]
    status: str
    nvr_results: Optional[Any]
    zip_filename: Optional[str]
    zip_size: Optional[int]
    email_sent: bool
    trigger: str
    created_at: Optional[datetime]
    # Rodada do Cliente (null para máquinas sem Cliente ou backups antigos)
    run_id: Optional[UUID] = None

    model_config = {"from_attributes": True}


class PaginatedBackups(BaseModel):
    items: List[BackupResponse]
    total: int
    page: int
    pages: int


# ─────────────────────────────────────────────
# Agente (configuração enviada ao agente Windows/Mikrotik)
# ─────────────────────────────────────────────
class AgentEquipamento(BaseModel):
    """Qualquer equipamento enviado ao agente."""
    tipo: str  # um de TIPOS_EQUIPAMENTO
    name: str
    ip: str
    username: str
    password: str  # decrypted — sent over HTTPS only
    config_extra: Optional[Dict[str, Any]] = None
    # Câmeras RTSP da Galeria (DIGIFORT/DEFENSE), decriptadas — usadas na captura da imagem da noite
    cameras_config: Optional[List[Dict[str, Any]]] = None
    # Agente >= 1.1.75: id do equipamento (backup só de alguns) e a agenda que vale para ele (própria ou herdada)
    id: Optional[str] = None
    agenda: Optional[Dict[str, Any]] = None
    # Agente >= 1.1.96: backup completo só quando pedido, e quando o servidor recebeu o último (UTC; null = nenhum)
    backup_sob_demanda: bool = False
    backup_guardado_em: Optional[datetime] = None
    # Agente >= 1.2.3: câmeras da verificação diária das imagens ({canal, nome, noite, noite_data, dia_hora,
    # dia_data}); None = verificação desligada no equipamento
    analise_imagem: Optional[List[Dict[str, Any]]] = None


class AgentConfigResponse(BaseModel):
    client_name: str
    customer_name: Optional[str] = None  # nome do Cliente da máquina (vai no nome da planilha do NVR Motorola)
    backup_hour: int
    backup_minute: int
    zip_password: Optional[str]
    equipamentos: List[AgentEquipamento]
    nvrs: List[AgentEquipamento] = []  # alias de compatibilidade — igual a equipamentos


class PingResponse(BaseModel):
    status: str
    restart: bool = False
    backup: bool = False
    # Com backup=True: só estes equipamentos (ids). None = todos. Agentes < 1.1.75 ignoram e fazem todos.
    backup_equipamentos: Optional[List[str]] = None
    rtsp_task: Optional[dict] = None
    # "Testar conexão" do painel (agente >= 1.1.44; os antigos ignoram o campo)
    conexao_task: Optional[dict] = None
    # Armar/desarmar central do DEFENSE (agente >= 1.1.50; os antigos não recebem)
    alarme_task: Optional[dict] = None
    # Autorizar/configurar ONU numa OLT FiberHome (agente >= 1.2.2, recurso "provisionar_onu"; os antigos não recebem)
    onu_task: Optional[dict] = None
    # Ler câmeras e gravações sem backup (agente >= 1.1.78; os antigos não recebem)
    cameras_task: Optional[dict] = None
    # Só online/offline das câmeras, na hora, para as consultas das IAs (agente >= 1.1.79): todos de uma vez
    status_cameras_tasks: Optional[List[dict]] = None
    # Agente >= 1.1.82 ("ping_longo" nos recursos): o servidor segurou o ping até 13 s; pode mandar o próximo já
    ping_longo: Optional[bool] = None


class LeituraCamerasResponse(BaseModel):
    task_id: Optional[str] = None
    equipamento_id: str
    fase: str  # aguardando | lendo_cameras | verificando_gravacao | concluido
    lista_recebida: bool = False
    concluido: bool = False
    ok: Optional[bool] = None
    mensagem: Optional[str] = None
    segundos: int = 0


class LeituraCamerasEnvio(BaseModel):
    """Andamento da leitura enviado pelo agente."""
    task_id: str = Field(..., max_length=64)
    # "lista": só nomes e online/offline (rápido); "final": com a verificação de gravação; "status": resposta do
    # pedido "só status" (online/offline, sem gravação)
    etapa: str = Field("final", pattern="^(lista|final|status)$")
    cameras: Optional[List[Dict[str, Any]]] = Field(None, max_length=2000)
    concluido: bool = False
    ok: Optional[bool] = None
    mensagem: Optional[str] = Field(None, max_length=1000)


class CameraGravacaoReverificada(BaseModel):
    """Só os dias que estavam "não verificados" e que o gravador respondeu agora."""
    canal: Union[int, str]
    dias_com_gravacao: List[date] = Field(default_factory=list, max_length=60)
    dias_sem_gravacao: List[date] = Field(default_factory=list, max_length=60)
    dias_gravados: Optional[int] = Field(None, ge=0)


class GravacaoReverificada(BaseModel):
    """Nova checagem da gravação feita pelo agente depois do backup, só das câmeras que ficaram sem verificar."""
    equipamento_id: UUID
    cameras: List[CameraGravacaoReverificada] = Field(..., max_length=2000)


class EtapaConexao(BaseModel):
    id: str
    rotulo: str
    estado: str = "pendente"  # pendente | andamento | ok | erro | pulado
    detalhe: Optional[str] = None


class ConexaoProgresso(BaseModel):
    """Estado de um "Testar conexão": o agente envia o estado inteiro a cada etapa (idempotente)."""
    task_id: str
    etapas: List[EtapaConexao] = []
    concluido: bool = False
    ok: Optional[bool] = None
    mensagem: Optional[str] = None


class ConexaoTesteResponse(BaseModel):
    task_id: Optional[str] = None
    equipamento_id: str
    etapas: List[EtapaConexao] = []
    concluido: bool = False
    ok: Optional[bool] = None
    mensagem: Optional[str] = None
    segundos: int = 0


class EventoSistema(BaseModel):
    """Grupo de eventos iguais do log do Windows dentro de uma hora (datas em UTC)."""
    chave: str = Field(min_length=1, max_length=200)
    categoria: str = Field(max_length=20)  # "disco" | "energia"
    titulo: str = Field(max_length=255)
    grave: bool = False
    primeiro: datetime
    ultimo: datetime
    quantidade: int = Field(ge=1, le=1_000_000)
    mensagem: str = Field("", max_length=1000)


class EventosSistemaReport(BaseModel):
    eventos: List[EventoSistema] = Field(default_factory=list, max_length=1000)


class PosicaoDisco(BaseModel):
    """Posição (baia) de HD de um gravador, como vem na telemetria ("HD 13")."""
    device: str = Field(min_length=1, max_length=60)


class PingRequest(BaseModel):
    telemetry: Optional[Dict[str, Any]] = None
    # O que o agente sabe executar (>= 1.1.44: "teste_conexao"). Agentes antigos não mandam: o servidor não lhes
    # entrega o `conexao_task` (eles registrariam a senha no log do ping).
    recursos: Optional[List[str]] = None
    # Versão do agente (>= 1.1.49). Agentes antigos não mandam: o servidor mantém o que já tinha gravado.
    # Sem max_length: um valor estranho não pode derrubar o ping (422); o router corta em 20 caracteres.
    versao: Optional[str] = None


class CameraPresenca(BaseModel):
    canal: Optional[Union[int, str]] = None
    nome: Optional[str] = Field(None, max_length=255)
    online: bool


class EquipamentoPresenca(BaseModel):
    nome: str = Field(max_length=255)
    cameras: List[CameraPresenca] = Field(default_factory=list, max_length=1000)


class PresencaCamerasReport(BaseModel):
    equipamentos: List[EquipamentoPresenca] = Field(default_factory=list, max_length=200)


class EquipamentoStatusOlt(BaseModel):
    nome: str
    olts: List[Dict[str, Any]] = Field(default_factory=list, max_length=100)


class StatusOltReport(BaseModel):
    equipamentos: List[EquipamentoStatusOlt] = Field(default_factory=list, max_length=50)


class EquipamentoStatusAntena(BaseModel):
    nome: str
    erro: Optional[str] = Field(default=None, max_length=1000)
    mikrotik: Dict[str, Any] = Field(default_factory=dict)
    antenas: List[Dict[str, Any]] = Field(default_factory=list, max_length=200)
    descobertas: List[Dict[str, Any]] = Field(default_factory=list, max_length=200)


class StatusAntenaReport(BaseModel):
    equipamentos: List[EquipamentoStatusAntena] = Field(default_factory=list, max_length=50)


class EquipamentoStatusPabx(BaseModel):
    nome: str
    erro: Optional[str] = Field(default=None, max_length=1000)
    asterisk: Dict[str, Any] = Field(default_factory=dict)
    ramais: List[Dict[str, Any]] = Field(default_factory=list, max_length=1000)
    troncos: List[Dict[str, Any]] = Field(default_factory=list, max_length=200)
    registros: List[Dict[str, Any]] = Field(default_factory=list, max_length=100)
    filas: List[Dict[str, Any]] = Field(default_factory=list, max_length=100)
    saude: Dict[str, Any] = Field(default_factory=dict)
    avisos: List[str] = Field(default_factory=list, max_length=20)


class StatusPabxReport(BaseModel):
    equipamentos: List[EquipamentoStatusPabx] = Field(default_factory=list, max_length=50)


class PabxAvisos(BaseModel):
    """Ramais e troncos que não geram notificação ("ramal:1009", "tronco:LINHA")."""
    sem_aviso: List[str] = Field(default_factory=list, max_length=1000)


class EquipamentoStatusAlarme(BaseModel):
    nome: str
    ip: Optional[str] = None
    erro: Optional[str] = None
    alarmes: List[Dict[str, Any]] = Field(default_factory=list, max_length=50)
    incendio: List[Dict[str, Any]] = Field(default_factory=list, max_length=50)  # agente >= 1.1.44


class StatusAlarmeReport(BaseModel):
    equipamentos: List[EquipamentoStatusAlarme] = Field(default_factory=list, max_length=50)


class EquipamentoStatusHikCentral(BaseModel):
    """Leitura do HikCentral (agente >= 1.1.84). Cada bloco pode faltar (usuário sem permissão de ver aquilo)."""
    nome: str
    erro: Optional[str] = Field(default=None, max_length=1000)
    versao: Optional[str] = Field(default=None, max_length=60)
    servidor: Optional[Dict[str, Any]] = None
    backup: Optional[Dict[str, Any]] = None
    licenca: Optional[Dict[str, Any]] = None
    cameras: Optional[Dict[str, Any]] = None
    gravadores: Optional[List[Dict[str, Any]]] = Field(default=None, max_length=100)
    entradas_alarme: Optional[Dict[str, Any]] = None
    disponibilidade: Optional[Dict[str, Any]] = None
    alarmes: Optional[Dict[str, Any]] = None
    avisos: List[str] = Field(default_factory=list, max_length=30)


class StatusHikCentralReport(BaseModel):
    equipamentos: List[EquipamentoStatusHikCentral] = Field(default_factory=list, max_length=20)


class ComandoAlarmeRequest(BaseModel):
    central_id: str = Field(min_length=1, max_length=64)
    acao: Literal["ARMAR", "DESARMAR"]


class ComandoAlarmeResultado(BaseModel):
    """Resultado do comando: enviado pelo agente e devolvido ao painel."""
    sucesso: bool
    mensagem: Optional[str] = Field(default=None, max_length=500)


MODOS_ONU = ("SO_AUTORIZAR", "PPPOE", "DHCP", "BRIDGE")
PORTAS_WAN_ONU = ("fe1", "fe2", "fe3", "fe4", "ssid1", "ssid2", "ssid3", "ssid4")


class ProvisionarOnuRequest(BaseModel):
    """Autorizar e configurar uma ONU numa OLT FiberHome (services/provisionamento_onu.py valida e monta os comandos)."""
    olt_ip: Optional[str] = Field(default=None, max_length=64, description=(
        "IP da OLT, como aparece em consultar_onus. Obrigatório só quando o equipamento tem mais de uma OLT."))
    slot: int = Field(ge=1, le=20, description="Slot da placa PON.")
    pon: int = Field(ge=1, le=16, description="Porta PON da placa.")
    onu: Optional[int] = Field(default=None, ge=1, le=128, description=(
        "Número da ONU na PON. Vazio = o menor número livre na última leitura da OLT."))
    serial: str = Field(min_length=12, max_length=17, description=(
        "Serial GPON da ONU (ex.: FHTT1234ABCD) ou MAC de 12 dígitos (EPON)."))
    tipo_onu: str = Field(min_length=1, max_length=32, description=(
        "Modelo da ONU como a OLT reconhece (ex.: HG6145F, AN5506-04-FA, 5006-04)."))
    modo: Literal["SO_AUTORIZAR", "PPPOE", "DHCP", "BRIDGE"] = Field(description=(
        "SO_AUTORIZAR = só a autorização (whitelist); PPPOE/DHCP = WAN roteada na ONU; BRIDGE = VLAN numa porta LAN."))
    vlan: Optional[int] = Field(default=None, ge=1, le=4085, description="VLAN de serviço (obrigatória fora de SO_AUTORIZAR).")
    cos: int = Field(default=0, ge=0, le=7, description="Prioridade 802.1p (0 a 7).")
    pppoe_usuario: Optional[str] = Field(default=None, max_length=64, description="Usuário PPPoE (só no modo PPPOE).")
    pppoe_senha: Optional[str] = Field(default=None, max_length=64, description="Senha PPPoE (só no modo PPPOE).")
    portas_wan: Optional[List[Literal["fe1", "fe2", "fe3", "fe4", "ssid1", "ssid2", "ssid3", "ssid4"]]] = Field(
        default=None, max_length=8, description="Portas ligadas à WAN (PPPOE/DHCP). Vazio = fe1 a fe4 e ssid1.")
    porta_lan: int = Field(default=1, ge=1, le=4, description="Porta LAN da ONU que recebe a VLAN (só no modo BRIDGE).")
    salvar: bool = Field(default=True, description="Salvar a configuração na flash da OLT no fim.")
    nome: Optional[str] = Field(default=None, max_length=64, description=(
        "Nome da ONU (ex.: 'BLOCO 07 - AP 7201'), gravado na UNM2000 depois da autorização; é o nome que aparece no "
        "painel e na UNM2000. Agente >= 1.2.4 no servidor da UNM2000."))


class RenomearOnuRequest(BaseModel):
    """Trocar o nome de uma ONU já autorizada (gravado no banco da UNM2000 pelo agente do servidor dela)."""
    olt_ip: Optional[str] = Field(default=None, max_length=64, description=(
        "IP da OLT, como aparece em consultar_onus. Obrigatório só quando o equipamento tem mais de uma OLT."))
    serial: str = Field(min_length=12, max_length=17, description="Serial GPON da ONU (ex.: FHTT1234ABCD) ou MAC.")
    nome: str = Field(min_length=1, max_length=64, description="Nome novo (ex.: 'BLOCO 07 - AP 7201').")


class ProvisionarOnuResultado(BaseModel):
    """Resultado do provisionamento: enviado pelo agente (sem os campos do servidor) e devolvido ao painel/IA."""
    sucesso: bool
    mensagem: Optional[str] = Field(default=None, max_length=500)
    familia: Optional[str] = Field(default=None, max_length=20)  # CLI detectado: classico (AN5516) ou config (AN6000)
    saida: List[dict] = Field(default_factory=list, max_length=40)  # [{"comando", "resposta", "ok"}], senha mascarada
    indice: Optional[str] = None  # slot/pon/onu
    modo: Optional[str] = None
    nome_aplicado: Optional[bool] = None  # agente >= 1.2.4: o nome foi gravado na UNM2000 (None = sem nome no pedido)


# ─────────────────────────────────────────────
# Notificações
# ─────────────────────────────────────────────
TipoNotificacao = Literal["LICENCA_UNM2000", "BACKUP_FALHOU", "AGENTE_OFFLINE", "PERSONALIZADA", "CAMERA_OFFLINE", "ALARME", "ANTENA_OFFLINE", "ONU_OFFLINE", "SINAL_OPTICO", "DISCO_SERVIDOR", "PABX", "PABX_RAMAL"]
ModoNotificacaoPersonalizada = Literal["RECORRENTE", "DATA"]


class NotificacaoResponse(BaseModel):
    id: UUID
    tipo: TipoNotificacao
    titulo: str
    mensagem: str
    machine_id: Optional[UUID] = None
    nvr_id: Optional[UUID] = None
    camera_id: Optional[UUID] = None
    # Canal da câmera na Galeria (CAMERA_OFFLINE): o clique abre a Galeria e Gravações nela
    camera_canal: Optional[int] = None
    definicao_id: Optional[UUID] = None
    criado_em: datetime
    atualizado_em: datetime
    model_config = {"from_attributes": True}


class ConfiguracaoNotificacaoResponse(BaseModel):
    tipo: TipoNotificacao
    ativo: bool


class ConfiguracaoNotificacaoUpdate(BaseModel):
    ativo: bool


# Notificação de câmera offline (CAMERA_OFFLINE): opt-in por câmera, só para equipamentos DEFENSE por ora
class CameraNotificacaoResponse(BaseModel):
    id: UUID
    nome: str
    notificar_offline: bool
    status_comunicacao: Optional[str] = None
    offline_segundos: Optional[int] = None
    offline_aprox: bool = False


class EquipamentoCamerasNotificacaoResponse(BaseModel):
    nvr_id: UUID
    nvr_nome: str
    nvr_tipo: str
    machine_id: UUID
    machine_nome: str
    cameras: List[CameraNotificacaoResponse]


class CameraNotificarUpdate(BaseModel):
    notificar_offline: bool


class CentralAlarmeNotificacaoResponse(BaseModel):
    central_id: str
    nome: str
    conectada: bool
    disparada: bool
    particoes_total: int
    particoes_desarmadas: int
    notificar: bool


class EquipamentoAlarmesNotificacaoResponse(BaseModel):
    nvr_id: UUID
    nvr_nome: str
    machine_id: UUID
    machine_nome: str
    atualizado_em: Optional[str] = None
    erro: Optional[str] = None
    centrais: List[CentralAlarmeNotificacaoResponse]


class CentralAlarmeNotificarUpdate(BaseModel):
    notificar: bool


# Notificação de ONUs (ONU_OFFLINE) e sinal óptico (SINAL_OPTICO): opt-in por equipamento OLT
class EquipamentoOltNotificacaoResponse(BaseModel):
    nvr_id: UUID
    nvr_nome: str
    machine_id: UUID
    machine_nome: str
    fabricante: Optional[str] = None
    atualizado_em: Optional[str] = None
    erro: Optional[str] = None
    total_onus: int = 0
    onus_offline: int = 0
    onus_sem_energia: int = 0
    onus_fibra: int = 0
    onus_sinal_critico: int = 0
    onu_offline: bool = False
    sinal_critico: bool = False


class OltNotificarUpdate(BaseModel):
    onu_offline: Optional[bool] = None
    sinal_critico: Optional[bool] = None


class NotificacaoPersonalizadaBase(BaseModel):
    titulo: str = Field(min_length=1, max_length=255)
    mensagem: str = Field(min_length=1, max_length=2000)
    enviar_email: bool = False
    mostrar_popup: bool = True
    ativo: bool = True
    modo: ModoNotificacaoPersonalizada
    intervalo_dias: Optional[int] = Field(default=None, ge=1, le=365)
    data_alvo: Optional[date] = None
    dias_antes: Optional[int] = Field(default=None, ge=0, le=365)

    @model_validator(mode="after")
    def _checar_modo(self):
        if self.modo == "RECORRENTE" and not self.intervalo_dias:
            raise ValueError("Informe a cada quantos dias repetir (intervalo_dias).")
        if self.modo == "DATA" and (not self.data_alvo or self.dias_antes is None):
            raise ValueError("Informe a data e quantos dias antes avisar (data_alvo e dias_antes).")
        return self


class NotificacaoPersonalizadaCreate(NotificacaoPersonalizadaBase):
    pass


class NotificacaoPersonalizadaUpdate(NotificacaoPersonalizadaBase):
    pass


class NotificacaoPersonalizadaResponse(NotificacaoPersonalizadaBase):
    id: UUID
    ultimo_disparo_em: Optional[datetime] = None
    criado_em: datetime
    atualizado_em: datetime
    model_config = {"from_attributes": True}


# ─────────────────────────────────────────────
# Auth
# ─────────────────────────────────────────────
class LoginRequest(BaseModel):
    email: Optional[str] = None
    password: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    trocar_senha: bool = False  # senha provisória: o painel abre a troca obrigatória antes de qualquer outra tela


# ─────────────────────────────────────────────
# Settings
# ─────────────────────────────────────────────
class SettingsResponse(BaseModel):
    smtp_server: Optional[str]
    smtp_port: Optional[str]
    smtp_email: Optional[str]
    retention_days: Optional[str]
    # Envio pelo Resend (variáveis RESEND_API_KEY/RESEND_FROM do servidor; a chave nunca sai daqui)
    resend_ativo: bool = False
    resend_remetente: Optional[str] = None
    # Login padrão da API da UNM2000 (a senha nunca sai: só se está definida)
    unm2000_api_usuario: Optional[str] = None
    unm2000_api_senha_definida: bool = False


# ─────────────────────────────────────────────
# Stats (overview dashboard)
# ─────────────────────────────────────────────
class MaquinaSemBackup(BaseModel):
    """Máquina que não fez backup desde o último horário agendado (Visão Geral, "esperado × realizado")."""
    machine_id: UUID
    machine_name: str
    customer_id: Optional[UUID] = None
    customer_name: Optional[str] = None
    agendado_em: datetime  # UTC naive
    minutos_de_atraso: int
    last_backup_at: Optional[datetime] = None
    last_backup_status: Optional[str] = None
    online: bool = False
    last_seen: Optional[datetime] = None
    # Equipamentos atrasados (cada um com a sua agenda)
    equipamentos: List[str] = []


class StatsResponse(BaseModel):
    """Contagens da Visão Geral. "Hoje" é o dia de Brasília (antes era o dia UTC: depois das 21:00 contava o dia
    seguinte)."""
    machines_total: int
    machines_active: int
    machines_online: int = 0
    customers_total: int
    backups_today: int
    backups_ok: int
    backups_partial: int = 0
    backups_error: int
    dia_inicio: Optional[datetime] = None  # meia-noite de Brasília em UTC (para o link à lista filtrada)
    sem_backup: List[MaquinaSemBackup] = []


# ─────────────────────────────────────────────
# Agent Logs
# ─────────────────────────────────────────────
class LogAgenteItem(BaseModel):
    nivel: Literal["INFO", "WARNING", "ERROR"]
    mensagem: str
    equipamento: Optional[str] = None
    segundos_atras: int = Field(0, ge=0, le=86400)
    # Linha comum do log (INFO que não é marco): guardada como "agent_log_detalhe", com limite e prazo próprios.
    # Agentes antigos não mandam o campo e continuam gravando como "agent_log".
    detalhe: bool = False

    @field_validator("mensagem", mode="before")
    @classmethod
    def _truncar_mensagem(cls, v: Any) -> Any:
        if isinstance(v, str):
            return v[:4000]
        return v

    @field_validator("equipamento", mode="before")
    @classmethod
    def _limpar_equipamento(cls, v: Any) -> Optional[str]:
        if v is None:
            return None
        if isinstance(v, str):
            v_limpo = v.strip()
            if not v_limpo:
                return None
            return v_limpo[:255]
        return v


class LogsAgenteReport(BaseModel):
    logs: List[LogAgenteItem] = Field(default_factory=list, max_length=100)


class AuditoriaItem(BaseModel):
    id: UUID
    created_at: datetime
    usuario: str
    usuario_nome: Optional[str] = None
    message: str
    equipamento: Optional[str] = None
    machine_id: UUID
    machine_name: Optional[str] = None
    customer_id: Optional[UUID] = None
    customer_name: Optional[str] = None


class UsuarioAuditoriaOpcao(BaseModel):
    usuario: str
    nome: str


class PaginatedAuditoria(BaseModel):
    items: List[AuditoriaItem]
    total: int
    page: int
    pages: int
    dias_retencao: int


class AgentLogResponse(BaseModel):
    id: UUID
    machine_id: UUID
    event_type: str
    message: str
    nivel: str = "INFO"
    equipamento: Optional[str] = None
    created_at: datetime

    model_config = {"from_attributes": True}


# ─────────────────────────────────────────────
# Agent OTA (Over The Air Updates)
# ─────────────────────────────────────────────
_VERSION_RE = re.compile(r"^\d+\.\d+\.\d+$")
_SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")


def _validate_version(v: Optional[str]) -> Optional[str]:
    """Versão do agente precisa seguir o formato X.Y.Z (REGRA-009)."""
    if v is None:
        return None
    v = v.strip()
    if not _VERSION_RE.match(v):
        raise ValueError("Versão inválida: use o formato X.Y.Z (ex: 2.1.0)")
    return v


def _validate_sha256(v: Optional[str], obrigatorio: bool = False) -> Optional[str]:
    """SHA-256 precisa ter 64 caracteres hexadecimais, quando informado.

    Campo vazio ("") vindo do formulário conta como não informado (o Tray é opcional).
    """
    v = _blank_to_none(v)
    if v is None:
        if obrigatorio:
            raise ValueError("Informe o SHA-256 do TrilanAgentService.exe")
        return None
    if not _SHA256_RE.match(v):
        raise ValueError("SHA-256 inválido: deve ter 64 caracteres hexadecimais")
    return v


def _blank_to_none(v: Optional[str]) -> Optional[str]:
    """URL opcional vazia ("") vinda do formulário vira None."""
    if v is None or not v.strip():
        return None
    return v.strip()


class AgentVersionCreate(BaseModel):
    version: str                             # ex: "2.1.0"
    notes: Optional[str] = None
    url_service: str                         # URL pública do exe (ex: GitHub Release asset)
    url_tray: Optional[str] = None
    sha256_service: str                      # SHA256 do service.exe (64 chars hex)
    sha256_tray: Optional[str] = None
    url_linux: Optional[str] = None          # pacote do agente Linux/Mikrotik (>= 1.1.52)
    sha256_linux: Optional[str] = None
    # Build para Windows 7 / Server 2008 R2 (>= 1.1.95); sem ele as máquinas com Windows 7 não recebem a versão
    url_service_win7: Optional[str] = None
    sha256_service_win7: Optional[str] = None
    url_tray_win7: Optional[str] = None
    sha256_tray_win7: Optional[str] = None

    @field_validator("version")
    @classmethod
    def _check_version(cls, v):
        return _validate_version(v)

    @field_validator("sha256_service")
    @classmethod
    def _check_sha256_service(cls, v):
        return _validate_sha256(v, obrigatorio=True)

    @field_validator("sha256_tray", "sha256_linux", "sha256_service_win7", "sha256_tray_win7")
    @classmethod
    def _check_sha256_tray(cls, v):
        return _validate_sha256(v)

    @field_validator("url_tray", "url_linux", "url_service_win7", "url_tray_win7")
    @classmethod
    def _check_url_tray(cls, v):
        return _blank_to_none(v)


class AgentVersionUpdate(BaseModel):
    version: Optional[str] = None
    url_service: Optional[str] = None
    sha256_service: Optional[str] = None
    url_tray: Optional[str] = None
    sha256_tray: Optional[str] = None
    url_linux: Optional[str] = None
    sha256_linux: Optional[str] = None
    url_service_win7: Optional[str] = None
    sha256_service_win7: Optional[str] = None
    url_tray_win7: Optional[str] = None
    sha256_tray_win7: Optional[str] = None

    @field_validator("version")
    @classmethod
    def _check_version(cls, v):
        return _validate_version(v)

    @field_validator("sha256_service", "sha256_tray", "sha256_linux", "sha256_service_win7", "sha256_tray_win7")
    @classmethod
    def _check_sha256(cls, v):
        return _validate_sha256(v)

    @field_validator("url_tray", "url_linux", "url_service_win7", "url_tray_win7")
    @classmethod
    def _check_url_tray(cls, v):
        return _blank_to_none(v)


class AgentVersionResponse(BaseModel):
    id: UUID
    version: str
    notes: Optional[str]
    url_service: str
    url_tray: Optional[str]
    sha256_service: str
    sha256_tray: Optional[str]
    url_linux: Optional[str] = None
    sha256_linux: Optional[str] = None
    url_service_win7: Optional[str] = None
    sha256_service_win7: Optional[str] = None
    url_tray_win7: Optional[str] = None
    sha256_tray_win7: Optional[str] = None
    active: bool
    created_at: datetime

    model_config = {"from_attributes": True}


class UpdateCheckResponse(BaseModel):
    """Resposta ao agente ao verificar se há nova versão disponível."""
    has_update: bool
    version: Optional[str] = None
    url_service: Optional[str] = None
    url_tray: Optional[str] = None
    sha256_service: Optional[str] = None
    sha256_tray: Optional[str] = None
    url_linux: Optional[str] = None      # só para o agente Linux (plataforma=linux)
    sha256_linux: Optional[str] = None
    notes: Optional[str] = None
    # Cópia dos executáveis servida pela própria API (>= 1.1.95), para máquinas que não alcançam o GitHub.
    # O agente tenta a URL principal e, se o download falhar, esta; o SHA-256 é o mesmo.
    url_service_espelho: Optional[str] = None
    url_tray_espelho: Optional[str] = None


# ─────────────────────────────────────────────
# Cliente (empresa atendida; agrupa Máquinas)
# ─────────────────────────────────────────────
class CustomerBase(BaseModel):
    name: str
    description: Optional[str] = None
    active: bool = True
    backup_hour: int = Field(2, ge=0, le=23)
    backup_minute: int = Field(0, ge=0, le=59)
    # Agenda herdada pelas máquinas vinculadas (e pelos equipamentos delas sem agenda própria)
    agenda_frequencia: FrequenciaBackup = "DIARIA"
    agenda_dia_semana: Optional[int] = Field(None, ge=0, le=6)
    agenda_dia_mes: Optional[int] = Field(None, ge=1, le=28)
    email_incluir_saude: bool = False
    backup_sob_demanda: bool = False


_EMAIL_RE = re.compile(r"^[^@\s,;]+@[^@\s,;]+\.[^@\s,;]+$")


def _clean_email_list(v: Optional[List[str]]) -> Optional[List[str]]:
    """Remove strings vazias e repetidas (ordem mantida) e valida o formato básico do e-mail."""
    if v is None:
        return None
    result: List[str] = []
    for item in v:
        email = (item or "").strip()
        if not email:
            continue
        if not _EMAIL_RE.match(email):
            raise ValueError(f"E-mail inválido: {email}")
        if email not in result:
            result.append(email)
    return result


class CustomerCreate(CustomerBase):
    # Destinatários do e-mail único por rodada de backup
    email_to: List[str] = []
    # Senha do ZIP do cliente (plaintext; armazenada criptografada)
    zip_password: Optional[str] = None

    @field_validator("email_to")
    @classmethod
    def _check_email_to(cls, v):
        return _clean_email_list(v) or []


class CustomerUpdate(BaseModel):
    name: Optional[str] = None
    # Enviar "" ou null limpa a descrição (detectado via model_fields_set)
    description: Optional[str] = None
    active: Optional[bool] = None
    backup_hour: Optional[int] = Field(None, ge=0, le=23)
    backup_minute: Optional[int] = Field(None, ge=0, le=59)
    agenda_frequencia: Optional[FrequenciaBackup] = None
    agenda_dia_semana: Optional[int] = Field(None, ge=0, le=6)
    agenda_dia_mes: Optional[int] = Field(None, ge=1, le=28)
    email_to: Optional[List[str]] = None
    email_incluir_saude: Optional[bool] = None
    backup_sob_demanda: Optional[bool] = None
    # Senha do ZIP do cliente (plaintext); "" ou null remove a senha
    zip_password: Optional[str] = None

    @field_validator("email_to")
    @classmethod
    def _check_email_to(cls, v):
        return _clean_email_list(v)


class CustomerResponse(CustomerBase):
    # Sem limites na saída: registros antigos fora da faixa não podem derrubar a listagem (500)
    backup_hour: int
    backup_minute: int
    agenda_frequencia: str = "DIARIA"
    agenda_dia_semana: Optional[int] = None
    agenda_dia_mes: Optional[int] = None
    id: UUID
    created_at: datetime
    email_to: List[str] = []
    machines_total: int = 0
    machines_online: int = 0
    health: str = "NO_DATA"  # ALL_OK | PARTIAL | ALL_ERROR | NO_DATA
    last_backup_at: Optional[datetime] = None
    queue_active: bool = False
    queue_current_index: Optional[int] = None
    # Informa ao frontend se o cliente tem senha no ZIP (sem expor a senha)
    has_zip_password: bool = False
    # Entidade do GLPI ligada ao Cliente (None = sem vínculo)
    glpi_entidade_id: Optional[int] = None
    glpi_entidade_nome: Optional[str] = None
    glpi_auto_ativo: bool = False  # chamado automático de câmera offline ligado
    glpi_backup_ativo: bool = False  # registro semanal do backup no GLPI ligado
    machines: List[MachineResponse] = []  # ordenadas por queue_order

    model_config = {"from_attributes": True}

    @field_validator("email_incluir_saude", mode="before")
    @classmethod
    def _email_incluir_saude_nulo(cls, v):
        return bool(v)

    @field_validator("backup_sob_demanda", mode="before")
    @classmethod
    def _backup_sob_demanda_nulo(cls, v):
        return bool(v)


class CustomerQueueOrder(BaseModel):
    """Nova ordem da fila: precisa conter exatamente as máquinas do Cliente."""
    machine_ids: List[UUID]


class CustomerRunMachine(BaseModel):
    machine_id: UUID
    machine_name: str
    backup_id: Optional[UUID] = None
    # Status do backup; "NAO_EXECUTOU" se a rodada fechou sem relatório; null se ainda aberta
    status: Optional[str] = None
    zip: bool = False


class CustomerRunResponse(BaseModel):
    """Rodada de backup do Cliente (1 e-mail por rodada)."""
    id: UUID
    trigger: str  # scheduled | queue | manual_machine
    started_at: datetime
    deadline_at: datetime
    closed_at: Optional[datetime] = None
    status: str  # EM_ANDAMENTO | OK | PARCIAL | ERRO
    email_sent: bool = False
    machines_expected: int = 0
    machines_reported: int = 0
    machines_ok: int = 0
    has_zip: bool = False
    machines: List[CustomerRunMachine] = []


# ─────────────────────────────────────────────
# Teste RTSP Automático
# ─────────────────────────────────────────────
class RTSPTestResponse(BaseModel):
    success: bool
    error_message: Optional[str] = None
    image_base64: Optional[str] = None
    # Agente >= 1.1.6: horário exibido no NVR do frame da gravação e origem ("ao_vivo" | "gravacao")
    horario: Optional[str] = None
    origem: Optional[str] = None


# ─────────────────────────────────────────────
# Multi-contas
# ─────────────────────────────────────────────
_EMAIL_USUARIO_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _validar_email_usuario(v: Optional[str], obrigatorio: bool = True) -> Optional[str]:
    if v is None:
        if obrigatorio:
            raise ValueError("E-mail inválido.")
        return None
    s = v.strip().lower()
    if not s:
        if obrigatorio:
            raise ValueError("E-mail inválido.")
        return None
    if len(s) > 255 or not _EMAIL_USUARIO_RE.match(s):
        raise ValueError("E-mail inválido.")
    return s


def _validar_senha_schema(v: Optional[str], obrigatorio: bool = True) -> Optional[str]:
    if v is None:
        if obrigatorio:
            raise ValueError("A senha é obrigatória.")
        return None
    validar_senha_nova(v)
    return v


def _validar_documento(v: Optional[str]) -> Optional[str]:
    if v is None:
        return None
    digitos = "".join(c for c in str(v) if c.isdigit())
    if not digitos:
        return None
    if len(digitos) not in (11, 14):
        raise ValueError("CPF/CNPJ inválido.")
    return digitos


def _validar_nome(v: Optional[str], obrigatorio: bool = True, max_len: int = 255) -> Optional[str]:
    if v is None:
        if obrigatorio:
            raise ValueError("Nome é obrigatório.")
        return None
    s = v.strip()
    if not s:
        if obrigatorio:
            raise ValueError("Nome não pode ser vazio.")
        return None
    if len(s) > max_len:
        raise ValueError(f"Nome pode ter no máximo {max_len} caracteres.")
    return s


def _validar_tipo_conta(v: Optional[str], obrigatorio: bool = True) -> Optional[str]:
    if v is None:
        if obrigatorio:
            raise ValueError("Tipo de conta é obrigatório.")
        return None
    s = v.strip().upper()
    if s not in TIPOS_CONTA:
        raise ValueError(f"Tipo de conta inválido. Opções: {', '.join(TIPOS_CONTA)}.")
    return s


def _validar_papel_usuario(v: Optional[str], obrigatorio: bool = True) -> Optional[str]:
    if v is None:
        if obrigatorio:
            raise ValueError("Papel é obrigatório.")
        return None
    s = v.strip().upper()
    if s not in ("ADMIN", "VISUALIZADOR", "LEITURA"):
        raise ValueError("Papel inválido. Deve ser ADMIN, VISUALIZADOR ou LEITURA.")
    return s


class TrocarSenhaRequest(BaseModel):
    senha_atual: str
    senha_nova: str

    @field_validator("senha_nova")
    @classmethod
    def _check_senha_nova(cls, v: str) -> str:
        return _validar_senha_schema(v, obrigatorio=True)


class UsuarioMe(BaseModel):
    id: Optional[UUID] = None
    nome: str
    email: Optional[str] = None
    papel: str

    model_config = {"from_attributes": True}


class ContaResumo(BaseModel):
    id: UUID
    nome: str
    tipo: str
    plano_nome: Optional[str] = None
    expira_em: Optional[datetime] = None
    dias_restantes: Optional[int] = None
    status: str
    bloqueada: bool
    plataforma: bool

    model_config = {"from_attributes": True}


class Rotulos(BaseModel):
    grupo_singular: str
    grupo_plural: str


class MeResponse(BaseModel):
    usuario: UsuarioMe
    conta: Optional[ContaResumo] = None
    somente_leitura: bool
    pode_testar: bool = False  # captura ao vivo e "Testar conexão" (ADMIN e VISUALIZADOR)
    rotulos: Rotulos
    # Grupos de operação que a conta não pode fazer (o painel esconde os botões); vazio para o super admin
    operacoes_bloqueadas: List[str] = []
    # Senha provisória ainda não trocada: o painel só mostra a troca obrigatória (e o servidor recusa o resto)
    trocar_senha: bool = False
    # O painel mostra só a Visão Geral e a Minha conta (VISUALIZADOR/LEITURA marcado no cadastro do usuário)
    so_visao_geral: bool = False
    # Pode montar a própria Visão Geral ("Personalizar"); desmarcado no cadastro, o botão some
    pode_personalizar: bool = True
    # Pode criar, alterar e apagar seções: ADMIN com o grupo "secoes" liberado ou VISUALIZADOR marcado no cadastro
    pode_editar_secoes: bool = False


class PlanoCreate(BaseModel):
    nome: str
    duracao_dias: int = Field(..., ge=1, le=3650)

    @field_validator("nome")
    @classmethod
    def _check_nome(cls, v: str) -> str:
        return _validar_nome(v, obrigatorio=True, max_len=60)


class PlanoUpdate(BaseModel):
    nome: Optional[str] = None
    duracao_dias: Optional[int] = Field(None, ge=1, le=3650)
    ativo: Optional[bool] = None

    @field_validator("nome")
    @classmethod
    def _check_nome(cls, v: Optional[str]) -> Optional[str]:
        return _validar_nome(v, obrigatorio=False, max_len=60)


class PlanoResponse(BaseModel):
    id: UUID
    nome: str
    duracao_dias: int
    ativo: bool
    criado_em: datetime

    model_config = {"from_attributes": True}


# Tipos de notificação que saem por e-mail (o usuário escolhe quais recebe)
TIPOS_EMAIL_NOTIFICACAO = (
    "LICENCA_UNM2000", "CAMERA_OFFLINE", "ALARME", "ANTENA_OFFLINE", "ONU_OFFLINE", "SINAL_OPTICO", "PERSONALIZADA",
    "DISCO_SERVIDOR", "PABX", "PABX_RAMAL",
)


def _validar_tipos_notificacao(v):
    if v is None:
        return None
    invalidos = [t for t in v if t not in TIPOS_EMAIL_NOTIFICACAO]
    if invalidos:
        raise ValueError(f"Tipo de notificação inválido: {invalidos[0]}")
    return list(dict.fromkeys(v))


class MinhasNotificacoes(BaseModel):
    """O que o PRÓPRIO usuário recebe por e-mail (GET/PUT /notificacoes/minhas): ADMIN e VISUALIZADOR escolhem."""
    notif_email: bool
    notif_tipos: Optional[List[str]] = None  # None = todos os tipos

    @field_validator("notif_tipos")
    @classmethod
    def _check_notif_tipos(cls, v):
        v = _validar_tipos_notificacao(v)
        if v is not None and not v:
            raise ValueError("Marque pelo menos um tipo de notificação, ou escolha todos os tipos.")
        return v


class UsuarioCreate(BaseModel):
    """A senha não vem mais no cadastro (17/12/2026): o servidor gera uma provisória e o usuário troca no 1º login."""
    nome: str
    email: str
    papel: str
    # None = padrão do papel (admin recebe, os demais não)
    notif_email: Optional[bool] = None
    notif_tipos: Optional[List[str]] = None  # None = todos os tipos
    # VISUALIZADOR/LEITURA: máquinas que o usuário vê (vazio ou ausente = todas); ignorado para ADMIN
    maquinas: Optional[List[UUID]] = Field(default=None, max_length=2000)
    # VISUALIZADOR/LEITURA: o painel mostra só a Visão Geral e a Minha conta; ignorado para ADMIN
    so_visao_geral: bool = False
    # VISUALIZADOR/LEITURA: pode montar a própria Visão Geral ("Personalizar"); o ADMIN sempre pode
    pode_personalizar: bool = True
    # Só VISUALIZADOR (ignorado nos demais): pode criar, alterar e apagar as seções dos Clientes/Setores que vê
    pode_editar_secoes: bool = False

    @field_validator("notif_tipos")
    @classmethod
    def _check_notif_tipos(cls, v):
        return _validar_tipos_notificacao(v)

    @field_validator("nome")
    @classmethod
    def _check_nome(cls, v: str) -> str:
        return _validar_nome(v, obrigatorio=True, max_len=255)

    @field_validator("email")
    @classmethod
    def _check_email(cls, v: str) -> str:
        return _validar_email_usuario(v, obrigatorio=True)

    @field_validator("papel")
    @classmethod
    def _check_papel(cls, v: str) -> str:
        return _validar_papel_usuario(v, obrigatorio=True)


class UsuarioUpdate(BaseModel):
    nome: Optional[str] = None
    email: Optional[str] = None
    papel: Optional[str] = None
    ativo: Optional[bool] = None
    # True = gera uma senha provisória nova (mostrada uma vez e enviada por e-mail); trocar o e-mail também gera
    redefinir_senha: bool = False
    notif_email: Optional[bool] = None
    notif_tipos: Optional[List[str]] = None  # enviado como null = todos os tipos; ausente = não mexe
    # None = não mexe; [] = volta a ver todas as máquinas
    maquinas: Optional[List[UUID]] = Field(default=None, max_length=2000)
    # None = não mexe; o ADMIN sempre fica com False
    so_visao_geral: Optional[bool] = None
    # None = não mexe; o ADMIN sempre fica com True
    pode_personalizar: Optional[bool] = None
    # None = não mexe; quem não é VISUALIZADOR sempre fica com False
    pode_editar_secoes: Optional[bool] = None

    @field_validator("notif_tipos")
    @classmethod
    def _check_notif_tipos(cls, v):
        return _validar_tipos_notificacao(v)

    @field_validator("nome")
    @classmethod
    def _check_nome(cls, v: Optional[str]) -> Optional[str]:
        return _validar_nome(v, obrigatorio=False, max_len=255)

    @field_validator("email")
    @classmethod
    def _check_email(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        return _validar_email_usuario(v, obrigatorio=True)

    @field_validator("papel")
    @classmethod
    def _check_papel(cls, v: Optional[str]) -> Optional[str]:
        return _validar_papel_usuario(v, obrigatorio=False)



class UsuarioResponse(BaseModel):
    id: UUID
    nome: str
    email: str
    papel: str
    ativo: bool
    maquinas: List[UUID] = []  # vazio = vê todas as máquinas da conta
    notif_email: bool = False
    notif_tipos: Optional[List[str]] = None
    so_visao_geral: bool = False  # o painel mostra só a Visão Geral e a Minha conta
    pode_personalizar: bool = True  # pode montar a própria Visão Geral ("Personalizar")
    pode_editar_secoes: bool = False  # VISUALIZADOR que pode criar, alterar e apagar seções
    ultimo_login: Optional[datetime] = None
    criado_em: datetime
    senha_provisoria: bool = False  # ainda não trocou a senha gerada pelo sistema

    model_config = {"from_attributes": True}


class UsuarioCriadoResponse(UsuarioResponse):
    """Cadastro ou alteração de usuário. `senha_gerada` vem só quando o servidor gerou uma senha provisória (cadastro,
    "Redefinir senha" ou troca de e-mail): a tela mostra uma vez; `email_enviado` diz se ela saiu por e-mail."""
    senha_gerada: Optional[str] = None
    email_enviado: Optional[bool] = None


class SuperAdminCreate(BaseModel):
    nome: str
    email: str

    @field_validator("nome")
    @classmethod
    def _check_nome(cls, v: str) -> str:
        return _validar_nome(v, obrigatorio=True, max_len=255)

    @field_validator("email")
    @classmethod
    def _check_email(cls, v: str) -> str:
        return _validar_email_usuario(v, obrigatorio=True)


class SuperAdminUpdate(BaseModel):
    nome: Optional[str] = None
    email: Optional[str] = None
    ativo: Optional[bool] = None
    redefinir_senha: bool = False

    @field_validator("nome")
    @classmethod
    def _check_nome(cls, v: Optional[str]) -> Optional[str]:
        return _validar_nome(v, obrigatorio=False, max_len=255)

    @field_validator("email")
    @classmethod
    def _check_email(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        return _validar_email_usuario(v, obrigatorio=True)



# Primeiro ADMIN da conta, criado junto com ela: mesmos campos e validações do super admin
class AdminInicial(SuperAdminCreate):
    pass


class ContaCreate(BaseModel):
    nome: str
    tipo: str
    documento: Optional[str] = None
    email_contato: Optional[str] = None
    telefone: Optional[str] = None
    observacoes: Optional[str] = None
    plano_id: UUID
    admin: AdminInicial

    @field_validator("nome")
    @classmethod
    def _check_nome(cls, v: str) -> str:
        return _validar_nome(v, obrigatorio=True, max_len=255)

    @field_validator("tipo")
    @classmethod
    def _check_tipo(cls, v: str) -> str:
        return _validar_tipo_conta(v, obrigatorio=True)

    @field_validator("documento")
    @classmethod
    def _check_documento(cls, v: Optional[str]) -> Optional[str]:
        return _validar_documento(v)

    @field_validator("email_contato")
    @classmethod
    def _check_email_contato(cls, v: Optional[str]) -> Optional[str]:
        return _validar_email_usuario(v, obrigatorio=False)


class ContaUpdate(BaseModel):
    nome: Optional[str] = None
    tipo: Optional[str] = None
    documento: Optional[str] = None
    email_contato: Optional[str] = None
    telefone: Optional[str] = None
    observacoes: Optional[str] = None
    expira_em: Optional[datetime] = None
    # Grupos de operação BLOQUEADOS para os usuários da conta (services/permissoes.GRUPOS_OPERACAO); [] = tudo liberado
    operacoes_bloqueadas: Optional[List[str]] = None

    @field_validator("operacoes_bloqueadas")
    @classmethod
    def _check_operacoes(cls, v: Optional[List[str]]) -> Optional[List[str]]:
        from services.permissoes import validar_grupos
        return None if v is None else validar_grupos(v)

    @field_validator("nome")
    @classmethod
    def _check_nome(cls, v: Optional[str]) -> Optional[str]:
        return _validar_nome(v, obrigatorio=False, max_len=255)

    @field_validator("tipo")
    @classmethod
    def _check_tipo(cls, v: Optional[str]) -> Optional[str]:
        return _validar_tipo_conta(v, obrigatorio=False)

    @field_validator("documento")
    @classmethod
    def _check_documento(cls, v: Optional[str]) -> Optional[str]:
        return _validar_documento(v)

    @field_validator("email_contato")
    @classmethod
    def _check_email_contato(cls, v: Optional[str]) -> Optional[str]:
        return _validar_email_usuario(v, obrigatorio=False)

    @field_validator("expira_em")
    @classmethod
    def _check_expira_em(cls, v: Optional[datetime]) -> Optional[datetime]:
        if v is not None and v.tzinfo is not None:
            return v.astimezone(timezone.utc).replace(tzinfo=None)
        return v


class RenovarRequest(BaseModel):
    plano_id: UUID


class MoverContaRequest(BaseModel):
    conta_id: UUID


class RenovacaoResponse(BaseModel):
    id: UUID
    plano_nome: str
    dias: int
    expira_em_anterior: Optional[datetime] = None
    expira_em_nova: datetime
    feito_por: Optional[str] = None
    criado_em: datetime

    model_config = {"from_attributes": True}


class ContaResponse(ContaResumo):
    documento: Optional[str] = None
    email_contato: Optional[str] = None
    telefone: Optional[str] = None
    observacoes: Optional[str] = None
    plano_id: Optional[UUID] = None
    ativo: bool = True
    criado_em: datetime
    total_clientes: int = 0
    total_maquinas: int = 0
    total_usuarios: int = 0

    model_config = {"from_attributes": True}


class ContaDetalheResponse(ContaResponse):
    renovacoes: List[RenovacaoResponse] = []
    operacoes_bloqueadas: List[str] = []


class ContaCriadaResponse(ContaDetalheResponse):
    """Conta nova: a senha provisória do primeiro administrador (mostrada uma vez) e se ela saiu por e-mail."""
    admin_senha_gerada: Optional[str] = None
    admin_email_enviado: Optional[bool] = None


class GrupoOperacaoResponse(BaseModel):
    """Um grupo de operação que o super admin libera ou bloqueia para a conta (tela da conta)."""
    chave: str
    rotulo: str
    descricao: str

    model_config = {"from_attributes": True}
