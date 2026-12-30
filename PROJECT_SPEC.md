# PROJECT_SPEC.md
# Trilan Integrations — Especificação Técnica e Fonte de Verdade

> **Este documento é a fonte de verdade do projeto.**
> Qualquer alteração de arquitetura, banco de dados, API, contrato de dados ou decisão técnica
> DEVE ser registrada aqui ANTES ou SIMULTANEAMENTE à implementação.
> Merges não auditados contra este documento são considerados **INSEGUROS**.

---

## Índice

1. [Visão Geral](#1-visão-geral)
2. [Stack Tecnológico](#2-stack-tecnológico)
3. [Estrutura de Diretórios](#3-estrutura-de-diretórios)
4. [Arquitetura do Sistema](#4-arquitetura-do-sistema)
5. [Banco de Dados](#5-banco-de-dados)
6. [Regras Protegidas — Contratos Imutáveis](#6-regras-protegidas--contratos-imutáveis)
7. [Autenticação e Segurança](#7-autenticação-e-segurança)
8. [Contratos de API](#8-contratos-de-api)
9. [Agente Windows](#9-agente-windows)
10. [Sistema OTA](#10-sistema-ota-over-the-air-update)
11. [Infraestrutura e Deploy](#11-infraestrutura-e-deploy)
12. [Variáveis de Ambiente](#12-variáveis-de-ambiente)
13. [Tipos de Equipamento Suportados](#13-tipos-de-equipamento-suportados)
14. [Decisões Arquiteturais (ADRs)](#14-decisões-arquiteturais-adrs)
15. [Incompatibilidades Conhecidas](#15-incompatibilidades-conhecidas)
16. [Architecture Changelog](#16-architecture-changelog)
17. [Fluxo de Atualização de Versão (Release)](#17-fluxo-de-atualização-de-versão-release)

---

## 1. Visão Geral

**Nome:** Trilan NVR Backup Automation
**Propósito:** Sistema de backup automatizado de configurações de equipamentos de rede instalados em clientes (NVRs, DVRs, OLTs, PABXs, Mikrotiks, etc.).
**Modelo:** SaaS multi-tenant — um servidor central recebe dados de múltiplos agentes Windows instalados nos clientes. Desde 27/10/2026 com **multi-contas** (ADR-009): Integradores (Clientes → Máquinas) e Clientes finais (Setores → Máquinas), cada conta com plano e validade, isoladas entre si (REGRA-010).

### Componentes Principais

| Componente | Tecnologia | Responsabilidade |
|---|---|---|
| Servidor API | FastAPI (Python 3.11+) | Recebe dados dos agentes, expõe painel |
| Dashboard | React + TypeScript (Vite) | Interface web de administração |
| Banco de Dados | PostgreSQL 15 | Persistência de todos os dados |
| Agente Windows (Service) | Python compilado via PyInstaller | Coleta backups e faz upload ao servidor |
| Agente Windows (Tray) | Python compilado via PyInstaller | Interface visual no ícone da bandeja do Windows |
| Proxy/Gateway | Nginx 1.25-alpine | Reverse proxy entre dashboard, API e internet |

---

## 2. Stack Tecnológico

### Servidor (Backend)

| Dependência | Versão Fixada | Uso |
|---|---|---|
| Python | 3.11+ | Runtime |
| FastAPI | 0.111.0 | Framework API |
| Uvicorn | 0.29.0 | ASGI server |
| SQLAlchemy | 2.0.30 | ORM |
| psycopg2-binary | 2.9.9 | Driver PostgreSQL |
| Pydantic | 2.7.1 | Validação de dados / schemas |
| pydantic-settings | 2.2.1 | Configuração via env vars |
| python-jose | 3.3.0 | JWT (autenticação admin) |
| passlib[bcrypt] | 1.7.4 | Hash de senhas |
| cryptography | 42.0.7 | Fernet (criptografia de senhas) |
| python-multipart | 0.0.9 | Upload de arquivos |
| aiofiles | 23.2.1 | I/O assíncrono de arquivos |
| requests | 2.31.0 | HTTP client |
| python-dotenv | 1.0.1 | Leitura do `.env` |
| pyzipper | 0.3.6 | ZIP com senha (ZIP unificado do Cliente) |

### Dashboard (Frontend)

| Dependência | Versão | Uso |
|---|---|---|
| React | 18.x | UI framework |
| TypeScript | 5.x | Tipagem |
| Vite | 5.x | Build tool |

### Agente Windows

| Dependência | Versão | Uso |
|---|---|---|
| Python | 3.14 (`py -3.14` no `build.ps1`; build atual com 3.14.8) via PyInstaller 6.22.3 | Runtime compilado |
| requests | ==2.34.2 | HTTP para API |
| pyzipper | ==0.4.0 | ZIP com senha AES-256 |
| pycryptodome | ==3.24.0 | Criptografia local |
| pywin32 | ==312 | Win32 API (serviço Windows); substitui o `pypiwin32`, que era só um invólucro antigo |
| pystray | ==0.19.5 | Ícone na bandeja do Windows |
| Pillow | ==12.3.0 | Renderização de ícone |
| paramiko | ==3.5.1 | SSH (para OLTs/Mikrotiks) |
| pyftpdlib | ==2.2.0 | FTP (para equipamentos que usam FTP) |
| imageio-ffmpeg | ==0.6.0 | ffmpeg embarcado (captura RTSP / imagem noturna) |
| psutil | ==7.2.2 | Telemetria (CPU, RAM, disco, rede) |
| GPUtil | ==1.4.0 | Telemetria de GPU (opcional, falha silenciosa) |
| pysnmp | ==7.1.30 | SNMPv2c: telemetria de NVR Intelbras (a faixa `<7` não tem `get_cmd`/`walk_cmd`) |
| openpyxl | ==3.1.5 | Planilhas da configuração dos NVR |

Desde a 1.1.34 todas as versões do `agent/requirements.txt` são fixas (`==`); atualizar uma dependência é trocar o número aqui e no arquivo.

---

## 3. Estrutura de Diretórios

```
trilan-nvr-backup-automation/
├── PROJECT_SPEC.md              <- ESTE ARQUIVO (fonte de verdade)
├── README.md                    <- Visão geral, ambiente local, testes, ramos e deploy
├── CLAUDE.md                    <- Regras de trabalho das IAs (merge, versão, deploy)
├── docs/
│   ├── CHANGELOG.md             <- Histórico de mudanças (antes seção 16 deste arquivo)
│   └── CONVENCOES.md            <- Glossário (conceito x código x tabela) e convenções de nomes e pastas
├── .github/workflows/ci.yml     <- CI: testes, tipos, build do painel e regras da auditoria de merge
├── .credenciais/                <- Credenciais locais das IAs (NÃO versionar; ignorada pelo .gitignore)
├── agent/                       <- Agente Windows (PyInstaller) e Linux (MikroTik container)
│   ├── service.py               <- Entry point do serviço Windows (ping em thread + loop principal)
│   ├── service_linux.py         <- Entry point do container no MikroTik
│   ├── tray.py                  <- Entry point do app de bandeja
│   ├── agent.py                 <- Orquestrador de backup (reexporta run_backup)
│   ├── agent.conf               <- Configuração local do agente (NAO versionar)
│   ├── agent.conf.example
│   ├── build.ps1                <- Gera os EXEs em dist/ (confere versão, roda testes; hidden-imports aqui)
│   ├── launcher_linux.py / pacote_linux.py / verificar_imagem.py <- container do MikroTik (OTA Linux, pacote, checagem da imagem)
│   ├── reiniciar_agentes.ps1    <- Pede o reinício de todos os agentes online (após cadastrar versão)
│   ├── ferramentas/             <- Ferramentas avulsas (fotos da facial Intelbras, teste de OLTs); fora do produto
│   ├── publish_version.ps1
│   ├── installer.iss            <- Instalador Inno Setup (versão do agente)
│   ├── requirements.txt
│   ├── requirements-linux.txt
│   ├── Dockerfile.mikrotik      <- Imagem ARMv7 do agente no MikroTik
│   ├── mikrotik/                <- Imagem do container (anexo de release) e scripts RouterOS (setup.rsc)
│   ├── dist/                    <- EXEs compilados (NAO versionados; vão na release do GitHub e são cadastrados no painel)
│   └── src/
│       ├── application/
│       │   ├── api_client.py    <- HTTP client para o servidor (ping, upload, telemetria)
│       │   ├── backup_job.py    <- Orquestra o backup por equipamento + captura da imagem da noite
│       │   ├── reverificacao_gravacao.py <- Depois do backup, checa de novo só as câmeras de NVR não verificadas
│       │   ├── updater.py       <- Auto-atualização OTA (CURRENT_VERSION)
│       │   ├── estado.py        <- Flag `backup_em_andamento`, compartilhada entre as threads do backup e do ping
│       │   ├── webhook_defense.py / webhook_digifort.py
│       ├── backup/              <- archiver, crypto, downloader, file_manager/
│       ├── camera/rtsp_client.py<- Teste RTSP, referência ideal e imagem da noite (ffmpeg)
│       ├── core/config.py       <- Lê agent.conf (ConfigError, parse_config_extra)
│       ├── nvr/
│       │   ├── factory.py       <- Detecta tipo de NVR e orquestra busca/gravação
│       │   ├── planilha_comum.py<- Estilo, abas e aba 'Câmeras (completo)' das planilhas de configuração dos NVR
│       │   ├── hikvision/       <- NVR/DVR Hikvision (ISAPI; telemetria CPU/RAM/discos; planilha .xlsx)
│       │   ├── intelbras/       <- NVR Intelbras: telemetria por SNMP; planilha .xlsx pelo CGI Dahua (câmeras e gravações usam o ISAPI de hikvision/)
│       │   └── motorola/        <- NVR Motorola/NVMS-9000 (cameras, recordings, queryChlRecLog, telemetry, planilha .xlsx)
│       ├── olt/                 <- huawei_active, unm2000, vsol
│       ├── pabx/                <- issabel (backup) e issabel_status (leitura de ramais, troncos, filas e saúde)
│       ├── mikrotik/routeros.py
│       ├── vms/defense.py       <- Intelbras Defense
│       └── utils/               <- http.py, xml_parser.py
├── server/
│   ├── .env                     <- Configuração de produção (NAO versionar)
│   ├── .env.example / .env.local.example
│   ├── docker-compose.yml       <- Referência dos serviços (NÃO é lido pelo Dokploy; ver seção 11)
│   ├── docker-compose.local.yml <- Desenvolvimento local
│   ├── nginx/nginx.conf
│   ├── deploy_producao.ps1      <- Leva a isaque para a produção (ramo producao + deploy no Dokploy)
│   ├── api/                     <- Backend FastAPI
│   │   ├── main.py              <- App + migrações inline (sem Alembic)
│   │   ├── models.py            <- Machine (tabela clients), Customer (tabela client_groups), NVR, Backup...
│   │   ├── schemas.py / auth.py / database.py / config.py
│   │   ├── routers/
│   │   │   ├── agent.py         <- /api/v1/agent/*
│   │   │   ├── agent_update.py  <- OTA: /agent/update-check e /admin/agent-version/*
│   │   │   ├── machines.py      <- /api/v1/machines/*  (Máquinas = computadores com o agente)
│   │   │   ├── customers.py     <- /api/v1/clients/*   (Clientes = empresas; fila de backup)
│   │   │   ├── equipamentos.py  <- /api/v1/machines/{id}/equipamentos/*
│   │   │   ├── nvrs.py          <- legado: ativo (JWT) mas oculto do OpenAPI (`include_in_schema=False`), sem chamador no painel nem no agente (candidato a remoção)
│   │   │   ├── backups.py       <- /api/v1/backups/*
│   │   │   ├── dashboards.py    <- /api/v1/clients/{id}/dashboard/* e /api/v1/dashboards/widgets (admin, JWT)
│   │   │   ├── visao_geral.py   <- /api/v1/visao-geral/* (Visão Geral de cada usuário)
│   │   │   ├── public_dashboard.py <- /api/v1/public/dashboard/* (só X-Dashboard-Token)
│   │   │   ├── settings_router.py / auth_router.py
│   │   ├── services/            <- crypto_service, email_service, storage_service, galeria_vms, backup_runs (rodadas de backup do Cliente: abertura, fechamento, e-mail e ZIP unificado)
│   │   │   └── dashboards/      <- registro, widgets, layout, dados, compartilhamento (token/limitador), esquemas
│   │   └── tests/
│   └── dashboard/               <- React + Vite + TypeScript
│       ├── Dockerfile / nginx-spa.conf
│       └── src/
│           ├── api/             <- client.ts (axios), dashboards.ts (dashboards, inclusive o cliente HTTP do link público) e types.ts
│           ├── components/ / utils/date.ts
│           └── pages/
│               ├── Customers/       <- CustomersPage (/clientes), CustomerDetail/ (/clientes/:id, fila arrastar-e-soltar)
│               ├── Machines/        <- MachinesPage (/maquinas), MachineDetail/ (/maquinas/:id)
│               ├── Dashboards/      <- editor e visão do cliente: DashboardWorkspace, widgets/ (registro), SharePanel, DashboardAdminPage (/clientes/:id/dashboard), PublicDashboardPage (/d)
│               └── Backups.tsx / Overview/ (Visão Geral personalizável) / Secoes/ (/secoes) / Settings.tsx
├── tools/                       <- Utilitários avulsos e testes e2e (não entram em build nem deploy); verificar_regras.py roda no CI
├── archive/                     <- Material antigo, só consulta: legacy_scripts/, fiberhome-zabbix/, relatorios/, whatsapp/
├── .agents/                     <- Antigravity (agy): rules/, skills/, agents/
└── .claude/skills/              <- Skills do projeto, só para o Claude Code (o agy não lê esta pasta)
```

---

## 4. Arquitetura do Sistema

```
[Cliente Windows]
    TrilanAgentTray.exe  (UI visual)
    TrilanAgentService.exe (servico Windows)
         |
         |  HTTPS  ->  Headers: X-Client-ID + X-API-Key
         v
[Servidor Dokploy]  (produção: Applications separados, ver seção 11)
    Backend  (/server/api, FastAPI)  --->  Postgres do Dokploy (nome interno)
    Frontend (/server/dashboard, React)
```

No ambiente local (`docker-compose.local.yml`) o layout é outro: Nginx na porta 7001 com `/api/*` -> FastAPI (8000) e `/*` -> Dashboard (80), Postgres na 5432 interna.

### Fluxo do Agente

1. Ao iniciar: lê `agent.conf`, chama `GET /api/v1/agent/config` para obter configuração
2. A cada 15 segundos: `POST /api/v1/agent/ping` — heartbeat + recebe flags de controle (long-polling de ate 5s no servidor; `last_seen` e commitado no inicio do ping). **Ping longo (agente >= 1.1.82)**: o agente declara `"ping_longo"` em `recursos`, o servidor segura o ping ate 13 s, responde com `ping_longo: true` e o agente manda o seguinte logo depois (minimo 2 s entre inicios); assim sempre ha um ping aberto e o pedido do painel ou da IA (teste de conexao, leitura de cameras, RTSP, alarme) sai na hora: quem cria o pedido chama `services/aviso_ping.acordar(machine_id)`. Restart/backup sao conferidos no banco a cada 3 s nesse modo. Sem `ping_longo: true` na resposta (servidor antigo, falha), o agente volta a um ping a cada 15 s. Agente considerado online se `last_seen` < 180s. A tarefa RTSP do painel (`rtsp_task`) e disparada na propria thread de ping (agente >= 1.1.34), para responder mesmo durante um backup. O `servico.log` so registra pings com instrucao, a volta do servidor e as falhas (a primeira e depois no maximo uma linha a cada 10 min)
3. Agenda do backup (30/11/2026, agente >= 1.1.75): cada equipamento tem uma agenda **diária** (hora), **semanal** (um dia da semana + hora) ou **mensal** (dia 1 a 28 + hora); herança Cliente -> Máquina -> Equipamento (equipamento sem agenda própria segue a da máquina, e a máquina de um Cliente segue a do Cliente). O `/agent/config` manda, por equipamento, `id` e a `agenda` que vale (própria ou herdada). Em cada horário o agente faz o backup **só dos equipamentos agendados nele** (os do mesmo horário vão juntos: mesmo ZIP, mesmo relatório) e informa `agendado_para` (hora local) no relatório; o servidor abre uma rodada/e-mail do Cliente por horário. O agente relê a config a cada 5 min (mudar a agenda de um equipamento não exige reinício). Com `backup=true` no ping faz todos, ou só os ids de `backup_equipamentos` (botão "Fazer backup só deste" e recuperação de um horário perdido). Agentes < 1.1.75: todos os equipamentos, todo dia em `backup_hour:backup_minute`, como antes
4. Após backup: `POST /api/v1/agent/backup/report` + `POST /api/v1/agent/backup/upload/{id}`
5. A cada hora (dentro do ciclo de ping): `GET /api/v1/agent/update-check` — verifica OTA. O servidor oferece a atualização à mesma máquina no máximo 1 vez por hora (em memória). Depois de baixar, o serviço avisa "parado" ao Windows e sai com `os._exit(0)` (agente >= 1.1.35); o `apply_update.bat` espera até ~45 s o processo antigo sair e, se não sair, encerra `TrilanAgentService.exe` à força (sem `/T`) antes de copiar

---

## 5. Banco de Dados

**SGBD:** PostgreSQL 15
**Driver:** psycopg2-binary
**ORM:** SQLAlchemy 2.0 (DeclarativeBase)
**Nome do banco:** `trilan_nvr`

### Tabelas

#### `clients`

| Coluna | Tipo SQL | Tipo Python | Nullable | Padrao |
|---|---|---|---|---|
| id | UUID | uuid.UUID | NOT NULL | gen_random_uuid() |
| name | VARCHAR(255) | str | NOT NULL | — |
| api_key_hash | VARCHAR(255) | str | NOT NULL UNIQUE | — |
| api_key_prefix | VARCHAR(20) | str | NOT NULL | — |
| backup_hour | INTEGER | int | NOT NULL | 2 |
| backup_minute | INTEGER | int | NOT NULL | 0 |
| agenda_frequencia | VARCHAR(10) | str | NOT NULL | 'DIARIA' (DIARIA / SEMANAL / MENSAL; com Cliente, cópia da do Cliente) |
| agenda_dia_semana | INTEGER | int | NULL | — (SEMANAL: 0 = segunda ... 6 = domingo) |
| agenda_dia_mes | INTEGER | int | NULL | — (MENSAL: 1 a 28) |
| zip_password | TEXT | str | NULL | — |
| email_to | ARRAY(VARCHAR) | List[str] | NOT NULL | [] |
| email_incluir_saude | BOOLEAN | bool | NOT NULL | FALSE (inclui dados de saúde da máquina/equipamentos no e-mail quando sem Cliente) |
| active | BOOLEAN | bool | NOT NULL | TRUE |
| last_seen | TIMESTAMP WITHOUT TIME ZONE | datetime naive | NULL | — |
| last_backup_at | TIMESTAMP WITHOUT TIME ZONE | datetime naive | NULL | — |
| last_backup_status | VARCHAR(20) | str | NULL | — |
| created_at | TIMESTAMP WITHOUT TIME ZONE | datetime naive | NOT NULL | utcnow() |
| restart_requested | BOOLEAN | bool | NOT NULL | FALSE |
| backup_requested | BOOLEAN | bool | NOT NULL | FALSE |
| backup_equipamentos | JSON | list | NULL | — (ids dos equipamentos do backup pedido; NULL = todos; vai no ping como `backup_equipamentos`) |
| telemetry | JSON | dict | NULL | — (CPU/RAM/disco/rede/GPU enviados no ping; agente >= 1.1.76 no Windows: `discos_fisicos` = SMART dos discos físicos; agente >= 1.1.81: `hardware` = inventário da máquina, `gpu_temperature` e `gpus`; ver `/agent/ping`) |
| group_id | UUID | uuid.UUID (ORM: `customer_id`) | NULL | — (FK `client_groups.id` ON DELETE SET NULL; Cliente da máquina) |
| queue_order | INTEGER | int | NOT NULL | 0 (posição na fila de backup do Cliente) |
| conta_id | UUID | uuid.UUID | NULL | — (FK `contas.id` ON DELETE RESTRICT; conta dona; preenchida no startup) |

#### `client_groups` (Clientes — empresas atendidas; model `Customer`, ADR-007)

| Coluna | Tipo SQL | Tipo Python | Nullable | Padrao |
|---|---|---|---|---|
| id | UUID | uuid.UUID | NOT NULL | uuid4 |
| name | VARCHAR(255) | str | NOT NULL | — |
| description | TEXT | str | NULL | — |
| active | BOOLEAN | bool | NOT NULL | TRUE |
| backup_hour / backup_minute | INTEGER | int | NULL | 2 / 0 (horário herdado pelas máquinas vinculadas) |
| agenda_frequencia / agenda_dia_semana / agenda_dia_mes | VARCHAR(10) / INTEGER / INTEGER | str / int / int | NOT NULL / NULL / NULL | 'DIARIA' (agenda herdada pelas máquinas e pelos equipamentos sem agenda própria) |
| queue_active | BOOLEAN | bool | NOT NULL | FALSE (fila sequencial de backup em andamento) |
| queue_current_index | INTEGER | int | NULL | — (posição atual na fila) |
| email_to | ARRAY(VARCHAR) | List[str] | NOT NULL | [] (destinatários do e-mail único por rodada) |
| email_incluir_saude | BOOLEAN | bool | NOT NULL | FALSE (inclui dados de saúde das máquinas/equipamentos no e-mail da rodada) |
| backup_sob_demanda | BOOLEAN | bool | NOT NULL | FALSE ("Backup completo só quando pedido" aplicado a todos os equipamentos das máquinas do Cliente) |
| zip_password | TEXT | str | NULL | — (Fernet; NULL = ZIP do Cliente sem senha) |
| glpi_entidade_id / glpi_entidade_nome | INTEGER / VARCHAR(500) | int / str | NULL | — (entidade do GLPI ligada ao Cliente e o nome completo dela; NULL = sem vínculo) |
| glpi_auto_ativo / glpi_auto_tipos / glpi_auto_desde | BOOLEAN / JSON / TIMESTAMP | bool / dict / datetime naive | NOT NULL FALSE / NULL / NULL | Chamado automático de câmera offline no GLPI (`services/glpi_automatico.py`): chave, modo (`{"CAMERA": "HISTORICO"\|"SEMPRE"\|"NUNCA"}`, ausente = HISTORICO) e quando foi ligada (só alertas criados depois viram chamado). A tabela `notificacoes` ganhou `glpi_chamado_id` (INTEGER) e `glpi_situacao` (CHAMADO, ACOMPANHAMENTO ou NORMALIZADO) |
| glpi_backup_ativo / glpi_backup_desde / glpi_backup_chamado_em / glpi_backup_chamado_id | BOOLEAN / TIMESTAMP / TIMESTAMP / INTEGER | bool / datetime naive / datetime naive / int | NOT NULL FALSE / NULL / NULL / NULL | Registro semanal do backup no GLPI: chave, quando foi ligada, quando e qual foi o último chamado (no máximo um a cada 7 dias, só com rodada OK fechada depois de ligar). `glpi_auto_chamados` (JSON): ids dos chamados abertos pela automação (últimos 300), fora da contagem do histórico |
| created_at | TIMESTAMP WITHOUT TIME ZONE | datetime naive | NOT NULL | utcnow() |
| conta_id | UUID | uuid.UUID | NULL | — (FK `contas.id` ON DELETE RESTRICT; conta dona do Cliente/Setor) |

#### `nvrs` (tabela de equipamentos — nome mantido por compatibilidade)

| Coluna | Tipo SQL | Tipo Python | Nullable | Padrao |
|---|---|---|---|---|
| id | UUID | uuid.UUID | NOT NULL | gen_random_uuid() |
| client_id | UUID | uuid.UUID | NOT NULL | — |
| tipo | VARCHAR(20) | str | NOT NULL | 'NVR' |
| name | VARCHAR(255) | str | NOT NULL | — |
| ip | VARCHAR(50) | str | NOT NULL | — |
| username | VARCHAR(100) | str | NOT NULL | — |
| password | TEXT | str | NOT NULL | — |
| config_extra | JSON | dict | NULL | — |
| last_recording_status | JSON | list | NULL | — |
| last_telemetry_status | JSON | dict | NULL | CPU/RAM/rede/HDs do gravador (vem no backup). Em `disks[].status`, o `NOTEXIST` do agente vira `SEM_DISCO` (posição que nunca teve HD: não é problema) ou `SUMIU` (já teve: problema), com a memória em `posicoes_com_disco` (`services/discos_gravador.py`). Gravador com disco cheio não é problema |
| olt_status | JSON | dict | NULL | OLT UNM2000: `{"atualizado_em", "olts": [...]}` enviado pelo agente de 30 s em 30 s (agente >= 1.1.82; antes, 5 min); cada OLT traz `duracao_s` (tempo da leitura) |
| olt_notificar | JSON | dict | NULL | OLT: avisos ligados `{"onu_offline": bool, "sinal_critico": bool}` (opt-in; vazio = desligados) |
| olt_alertas | JSON | dict | NULL | OLT: estado dos alertas `{"onu": {chave: desde}, "sinal": {chave: desde}, "avisadas": {categoria: {olt: [chaves]}}}` (chave = `<OLT>|<índice ou slot/pon/onu>`, datas naive em UTC) |
| antena_status | JSON | dict | NULL | ANTENA: `{"atualizado_em", "erro", "mikrotik": {identidade, ip, dispositivos}, "antenas": [...], "descobertas": [...]}` enviado pelo agente a cada 3 min (SSH no MikroTik + ping) |
| hikcentral_status | JSON | dict | NULL | HIKCENTRAL com `config_extra.ler_api`: leitura do web client enviada pelo agente (>= 1.1.84) a cada 5 min `{"atualizado_em", "versao", "erro", "servidor", "cameras", "gravadores", "backup", "licenca", "entradas_alarme", "disponibilidade", "alarmes", "avisos"}`; apagada quando a leitura é desligada. `config_extra`: `ler_api`, `api_url` (padrão no agente `https://127.0.0.1`), `api_usuario`, `api_senha` (guardada cifrada em `api_senha_enc`) |
| pabx_status | JSON | dict | NULL | PABX (Issabel): `{"atualizado_em", "erro", "erro_desde", "asterisk", "ramais", "troncos", "registros", "filas", "saude", "avisos"}` enviado pelo agente (1.1.85: a cada 3 min; >= 1.1.86: de 30 em 30 s, ou mais em PABX lento); cada item offline guarda `offline_desde` (naive em UTC); `saude.relogio_hora` e `ultimo_backup_no_pabx` são o horário local do PABX. `config_extra`: `monitorar` (padrão ligado) e `sem_aviso` (`"ramal:<número>"`, `"tronco:<peer>"`) |
| conexao_status | JSON | dict | NULL | Último "Testar conexão": `{"ok", "mensagem", "etapas": [{"id", "rotulo", "estado", "detalhe"}], "segundos", "testado_em"}` (`testado_em` naive em UTC) |
| agenda | JSON | dict | NULL | Agenda própria `{"frequencia", "hora", "minuto", "dia_semana", "dia_mes"}`; NULL = segue a da Máquina/Cliente |
| ultimo_backup_em | TIMESTAMP WITHOUT TIME ZONE | datetime naive | NULL | Último relatório que trouxe o equipamento (UTC); base do "backup perdido" por equipamento (sem ele, vale `clients.last_backup_at`) |
| gravacao_lida_em | TIMESTAMP WITHOUT TIME ZONE | datetime naive | NULL | Quando a gravação em `last_recording_status` foi verificada (backup ou leitura pedida pelo painel, UTC); é a data do mapa de 15 dias |
| analise_imagem_ativa | BOOLEAN | bool | NOT NULL | FALSE. Verificação diária das imagens das câmeras (NVR, DIGIFORT, DEFENSE; desde 17/12/2026, agente >= 1.2.3): ligada na Galeria |
| active | BOOLEAN | bool | NOT NULL | TRUE |
| updated_at | TIMESTAMP WITHOUT TIME ZONE | datetime naive | NULL | NOW() |

#### `nvr_cameras` (galeria de câmeras de um equipamento; model `NVRCamera`)

| Coluna | Tipo SQL | Tipo Python | Nullable | Notas |
|---|---|---|---|---|
| id | UUID | uuid.UUID | NOT NULL | PK |
| nvr_id | UUID | uuid.UUID | NOT NULL | FK `nvrs.id` ON DELETE CASCADE |
| canal | INTEGER | int | NOT NULL | Canal do NVR (em DIGIFORT/DEFENSE, número na galeria) |
| nome | VARCHAR(255) | str | NOT NULL | — |
| ip / username | VARCHAR(50) / VARCHAR(100) | str | NULL | Conexão RTSP individual (DIGIFORT e DEFENSE; NULL em NVR comum) |
| password | TEXT | str | NULL | Fernet quando preenchida (REGRA-004) |
| modelo | VARCHAR(50) | str | NULL | Hikvision, Intelbras, Grandstream, ONVIF, Motorola, Tecvoz (ou o modelo Tecvoz, ex.: THK-ICB13: o prefixo decide o caminho RTSP) |
| canal_rtsp | INTEGER | int | NULL | Canal da câmera dentro do equipamento do IP; obrigatório na prática quando o mesmo IP é usado por 2 ou mais câmeras da Galeria (gravador/encoder com vários canais); no Defense, quando vazio, é completado pelo relatório do agente (`galeria_vms.aprender_canais_rtsp`: importação da planilha, backup e leitura das câmeras) |
| pasta_gravacao | VARCHAR(255) | str | NULL | DIGIFORT: pasta de gravação da câmera (chave do vínculo; aprendida pelo nome igual no relatório; a câmera pode ser renomeada depois) |
| perfect_image_base64 | TEXT | str | NULL | Imagem de referência |
| night_image_base64 / night_image_date | TEXT / TIMESTAMP WITHOUT TIME ZONE | str / datetime naive | NULL | Imagem da noite e data |
| perfect_image_hora | VARCHAR(5) | str | NULL | HH:MM em que a referência ideal foi tirada (ao vivo: agora em Brasília; da gravação: o horário dela; arquivo: NULL = 12:00). A imagem do dia da verificação é capturada nesse horário |
| referencia_noite_base64 / referencia_noite_date | TEXT (deferred) / TIMESTAMP WITHOUT TIME ZONE | str / datetime naive | NULL | Referência noturna: cópia de uma imagem da noite escolhida na Galeria |
| day_image_base64 / day_image_date | TEXT (deferred) / TIMESTAMP WITHOUT TIME ZONE | str / datetime naive | NULL | Imagem do dia capturada pela verificação diária (data no relógio do gravador) |
| analise_imagem | JSON | dict | NULL | Resultado por período `{"dia"|"noite": {status OK/ATENCAO/PROBLEMA/SEM_REFERENCIA, motivos, semelhanca, seguidos, data_imagem, analisado_em, metricas, historico}}` (`services/analise_imagem.py`) |
| updated_at | TIMESTAMP WITHOUT TIME ZONE | datetime naive | NULL | utcnow() |

A tabela nasce por `Base.metadata.create_all` (`main.py`); as colunas `ip`, `username`, `password`, `modelo`, `canal_rtsp` e `pasta_gravacao` vêm da migração inline.

#### `nvr_planilhas` (última planilha importada na Galeria de um equipamento DIGIFORT/DEFENSE; model `NVRPlanilha`)

| Coluna | Tipo SQL | Tipo Python | Nullable | Notas |
|---|---|---|---|---|
| id | UUID | uuid.UUID | NOT NULL | PK |
| nvr_id | UUID | uuid.UUID | NOT NULL | FK `nvrs.id` ON DELETE CASCADE, UNIQUE (1 planilha por equipamento) |
| nome_arquivo | VARCHAR(255) | str | NOT NULL | Nome original do arquivo (CSV/XLSX) |
| linha_cabecalho | INTEGER | int | NOT NULL | Índice da linha do cabeçalho (0-based) |
| total_linhas | INTEGER | int | NOT NULL | Quantidade de linhas na planilha |
| dados | TEXT | str | NOT NULL | Matriz de células em JSON criptografada com Fernet (REGRA-004) |
| importado_em | TIMESTAMP WITHOUT TIME ZONE | datetime naive | NOT NULL | Data/hora de importação (utcnow) |

A tabela nasce por `Base.metadata.create_all` (`main.py`), sem migração inline.

#### `backups`

| Coluna | Tipo SQL | Tipo Python | Nullable | Notas |
|---|---|---|---|---|
| id | UUID | uuid.UUID | NOT NULL | PK |
| client_id | UUID | uuid.UUID | NOT NULL | FK clients.id |
| started_at | TIMESTAMP WITHOUT TIME ZONE | datetime naive | NULL | Calculado pelo servidor |
| finished_at | TIMESTAMP WITHOUT TIME ZONE | datetime naive | NULL | Calculado pelo servidor |
| status | VARCHAR(20) | str | NOT NULL | OK / PARTIAL / ERROR |
| nvr_results | JSON | list | NULL | — |
| zip_filename | VARCHAR(255) | str | NULL | — |
| zip_size | BIGINT | int | NULL | Bytes totais |
| email_sent | BOOLEAN | bool | NOT NULL | FALSE |
| trigger | VARCHAR(50) | str | NOT NULL | scheduled / manual / manual_dashboard |
| created_at | TIMESTAMP WITHOUT TIME ZONE | datetime naive | NOT NULL | utcnow() |
| run_id | UUID | uuid.UUID | NULL | FK `customer_backup_runs.id` ON DELETE SET NULL; rodada do Cliente (só máquinas com Cliente) |

#### `customer_backup_runs` (rodadas de backup do Cliente: 1 e-mail por rodada)

| Coluna | Tipo SQL | Tipo Python | Nullable | Notas |
|---|---|---|---|---|
| id | UUID | uuid.UUID | NOT NULL | PK |
| customer_id | UUID | uuid.UUID | NOT NULL | FK `client_groups.id` ON DELETE CASCADE |
| trigger | VARCHAR(30) | str | NOT NULL | scheduled / queue / manual_machine |
| started_at / deadline_at | TIMESTAMP WITHOUT TIME ZONE | datetime naive | NOT NULL | Início e prazo (`RUN_DEADLINE_HOURS`) |
| closed_at | TIMESTAMP WITHOUT TIME ZONE | datetime naive | NULL | Preenchido ao fechar a rodada (fechamento por UPDATE condicional) |
| status | VARCHAR(20) | str | NOT NULL | EM_ANDAMENTO / OK / PARCIAL / ERRO |
| expected_machine_ids | JSON | list | NOT NULL | Ids (UUID em texto) das máquinas esperadas (rodada agendada: só as que têm equipamento agendado no horário) |
| agendado_para | TIMESTAMP WITHOUT TIME ZONE | datetime naive | NULL | Rodada `scheduled`: horário da agenda que ela atende (UTC); uma rodada por horário |
| email_sent | BOOLEAN | bool | NOT NULL | FALSE |
| created_at | TIMESTAMP WITHOUT TIME ZONE | datetime naive | NOT NULL | utcnow() |

#### `agent_logs`

| Coluna | Tipo SQL | Tipo Python | Nullable | Notas |
|---|---|---|---|---|
| id | UUID | uuid.UUID | NOT NULL | PK |
| client_id | UUID | uuid.UUID | NOT NULL | FK clients.id CASCADE DELETE |
| event_type | VARCHAR(50) | str | NOT NULL | ping, backup_trigger, ping_recovery, agent_log... |
| message | TEXT | str | NOT NULL | — |
| nivel | VARCHAR(10) | str | NOT NULL | `INFO` (padrão), `WARNING` ou `ERROR` |
| equipamento | VARCHAR(255) | str | NULL | Nome do equipamento a que o log se refere (null = log geral da máquina) |
| created_at | TIMESTAMP WITHOUT TIME ZONE | datetime naive | NOT NULL | Retenção: ver REGRA-006. Índice `(client_id, created_at)` |

#### `settings`

| Coluna | Tipo SQL | Nullable |
|---|---|---|
| key | VARCHAR(100) | NOT NULL (PK) |
| value | TEXT | NULL |

**Chaves:** `smtp_server`, `smtp_port`, `smtp_email`, `smtp_password`, `retention_days`, `admin_password_hash`

`retention_days` (desde 14/12/2026 de fato aplicado): `services/retencao_backups.py`, tarefa de fundo a cada 6 h (a primeira na partida), apaga da pasta de cada máquina os ZIPs mais velhos que o prazo. Sempre ficam os 7 mais novos de cada máquina, `GUARDADO/`, imagens e arquivos `.parcial`; vazio ou 0 desliga e abaixo de 7 vale 7. A data vem do nome (DD-MM-AAAA ou DD_MM_AAAA) ou, sem ela, da modificação. O registro em `backups` fica; a cópia no OneDrive não é apagada (robocopy /XO).

**Cópia do banco (desde 14/12/2026):** fora da API, na VM do Dokploy: `/usr/local/sbin/trilan-backup-banco.sh` (cron `/etc/cron.d/trilan-backup-banco`, 03:10) faz `pg_dump -Fc` do Postgres do sistema, confere o índice e grava em `/opt/trilan/backups/_banco_de_dados/` (`banco-<dia da semana>.dump` e `banco-mensal-AAAA-MM.dump`, 12 meses), que vai para o OneDrive com os backups. Log em `/var/log/trilan-backup-banco.log`. Restaurar: `pg_restore -U postgres -d <banco vazio> --no-owner <arquivo>`; num servidor novo é preciso também a `FERNET_KEY`.

#### `agent_versions`

| Coluna | Tipo SQL | Tipo Python | Nullable | Notas |
|---|---|---|---|---|
| id | UUID | uuid.UUID | NOT NULL | PK |
| version | VARCHAR(20) | str | NOT NULL UNIQUE | Formato X.Y.Z |
| notes | TEXT | str | NULL | — |
| url_service | TEXT | str | NOT NULL | URL do TrilanAgentService.exe |
| url_tray | TEXT | str | NULL | URL do TrilanAgentTray.exe |
| sha256_service | VARCHAR(64) | str | NOT NULL | Hash lowercase |
| sha256_tray | VARCHAR(64) | str | NULL | Hash lowercase |
| active | BOOLEAN | bool | NOT NULL | FALSE = rollback emergência |
| created_at | TIMESTAMP WITHOUT TIME ZONE | datetime naive | NOT NULL | utcnow() |

#### `historico_leituras` (medições ao longo do tempo; `services/historico.py`, desde 02/12/2026)

`id`, `machine_id` (FK `clients` cascade), `categoria` (`SERVIDOR`, `CAMERAS`, `GRAVADOR`, `OLT`, `ONU`, `ANTENA`, `ALARME`), `alvo` (`""` = máquina; id do equipamento; `equip|OLT`; `equip|OLT|ONU`), `equipamento_id` (sem FK), `rotulo`, `resolucao` (`5MIN`, `HORA`, `DIA`; o dia é o de Brasília), `em` (início do intervalo, UTC naive), `metricas` JSON `{chave: [soma, quantidade, mínimo, máximo]}`. Único em `(machine_id, categoria, alvo, resolucao, em)`. Cada leitura recebida soma nas três resoluções (sinal de cada ONU só no `DIA`). Retenção: `5MIN` 90 dias, `HORA` 2 anos, `DIA` para sempre.

#### `historico_eventos` (períodos fora do normal; guardados para sempre)

`id`, `machine_id` (FK `clients` cascade; NULL = categoria `SISTEMA`), `equipamento_id` (sem FK), `equipamento_nome`, `categoria` (`AGENTE`, `SISTEMA`, `DISCO`, `EVENTO_DISCO`, `ENERGIA`, `CAMERA`, `GRAVACAO`, `HD`, `ONU`, `SINAL`, `ANTENA`, `CENTRAL`, `PARTICAO`, `DISPARO`, `LEITURA`), `item`, `item_nome`, `estado`, `detalhe`, `inicio`, `fim` (NULL = em andamento). `AGENTE` é gravado quando o ping volta depois de mais de 180 s; a queda em andamento é calculada na consulta. `SISTEMA` é gravado quando a própria API ficou mais de 5 min sem sinal (`settings.historico_sinal_servidor`) e esse tempo não conta contra a disponibilidade dos agentes. `settings.historico_inicio` = começo da gravação. `EVENTO_DISCO` (estado `GRAVE` ou `AVISO`) e `ENERGIA` (`INESPERADO`) são grupos por hora do log do Windows (`services/eventos_sistema.py`): `item` = chave do grupo (atualizado, nunca duplicado), `detalhe` = `<n>x · mensagem`, `fim` sempre preenchido; ficam fora do dashboard público.

#### `notificacoes_email_fila` (fila do e-mail diário das notificações, desde 16/12/2026)

`id`, `conta_id` (FK `contas` cascade), `tipo` (o da notificação, para filtrar quem recebe), `machine_id` (sem FK), `assunto`, `texto`, `corpo_html`, `criado_em`, `enviado_em` (NULL = ainda não foi). Cada aviso que antes saía num e-mail próprio vira uma linha; às 7h de Brasília `enviar_resumo_diario` junta as linhas criadas antes desse horário e manda um e-mail por destinatário (quem recebe os mesmos avisos vai no mesmo e-mail), marcando `enviado_em` antes do envio. Linhas enviadas há mais de 30 dias são apagadas. Criada pelo `create_all`.

`notificacoes_email_reenvio` (desde 16/12/2026): e-mail diário que o SMTP recusou, já montado (`para`, `assunto`, `texto`, `corpo_html`), com `tentativas_feitas` e `proxima_tentativa_em` (1 h depois da anterior). Sai da tabela ao ser enviado ou na 3ª falha (fica no log). Criada pelo `create_all`. Desde 17/12/2026 guarda também o relatório de 24 h anexado (`anexo` BYTEA, `anexo_nome`; migração inline no `main.py`), para a nova tentativa sair com ele.

#### `visao_geral_dashboards` (Visão Geral de cada usuário, desde 02/12/2026)

`id`, `chave` (único, `<usuario ou legado>:<conta>`, ou `conta:<conta>` para o padrão da conta), `usuario_id` e `conta_id` (FK com cascade, anuláveis), `layout` (JSON, mesmo schema do dashboard do Cliente, com `clientes` por widget, os blocos `visao_*`, um `visao_maquina` por máquina, `maquinas_ocultas` e `arranjo` (`ordem`: manual, gravidade, nome, cliente ou ultimo_backup; `so_problemas`; `agrupar`: nenhum ou abas_cliente), aplicado só na tela, fora da edição, trocando as máquinas de lugar entre os boxes; cada `visao_maquina` tem `config.estilo` (normal, compacto ou linha) e a máquina nova herda tamanho e estilo do último box; bloco `visao_notificacoes` (notificações abertas, desenhado pela tela); a API completa os boxes que faltam ao ler), `version`, `created_at`, `updated_at`. Sem linha = padrão da conta (`conta:<conta>`, montado pelo super admin quando está numa conta de cliente; desde 22/12/2026) ou, sem ele, o layout padrão; o "Restaurar padrão" do usuário volta ao padrão da conta; quem já tem a sua só passa a ver o padrão quando o super admin o aplica a ele ("Aplicar aos usuários", que apaga a linha do usuário). O somente leitura grava a própria.

#### `secoes` (seções de cada Cliente/Setor, desde 28/12/2026)

`id`, `conta_id` (FK `contas.id` ON DELETE CASCADE), `customer_id` (FK `client_groups.id` ON DELETE SET NULL; NULL =
seção das máquinas da conta que estão sem Cliente), `nome` (até 80, livre: "Bloco A", "Portaria"...), `objetos` (JSON:
lista de `<id do equipamento>/<chave>`, até 5000), `ordem`, `created_at`, `updated_at`. Uma seção junta objetos de
equipamentos e máquinas diferentes do mesmo Cliente. Só organiza a exibição: não muda backup nem coleta.
Chaves (`services/secoes.py`): `camera:<canal>` (NVR) ou `camera:n:<nome normalizado>` (Digifort/Defense ou sem
canal), `onu:<OLT>|<slot>/<pon>/<onu>`, `antena:<MAC>`, `ramal:<número>`, `tronco:<peer>` e `central:<id>` (centrais
de alarme do Defense, sem expor se está armada). Tipos com seções: NVR, DIGIFORT, DEFENSE, MIXED, OLT, ANTENA e PABX.
Chave que sumiu da última leitura aparece como "Sem dados"; objeto de equipamento desativado, excluído ou de máquina que
saiu do Cliente não aparece. Máquina que troca de Cliente leva as seções que só têm objetos dela
(`mover_secoes_da_maquina`); Cliente que muda de conta leva as dele. Editada na tela Seções (`/secoes`) e mostrada no
Dashboard por Cliente e na Visão Geral pelo widget `secao` ("Seções").

`secoes_equipamento` (22 a 28/12/2026, uma seção por equipamento) é legada: copiada uma vez para `secoes`, com os mesmos
ids, no startup (`main._migrar_secoes_para_clientes`, Setting `secoes_por_cliente`). Nada lê nem grava nela.

#### `customer_dashboards` (um dashboard por Cliente, `client_groups`)

| Coluna | Tipo SQL | Tipo Python | Nullable | Notas |
|---|---|---|---|---|
| id | UUID | uuid.UUID | NOT NULL | PK |
| customer_id | UUID | uuid.UUID | NOT NULL UNIQUE | FK `client_groups.id` ON DELETE CASCADE |
| layout | JSON | dict | NOT NULL | `{schema_version: 3, filtros:{periodo}, widgets:[{id, tipo, titulo, x, y, largura, altura, config}]}` (grade de 24 colunas × linhas de 31 px; o schema 2 é migrado ao ler) validado por `services/dashboards/layout.py` |
| version | INTEGER | int | NOT NULL | +1 a cada gravação do layout (409 em edição concorrente) |
| share_token_hash | VARCHAR(64) | str | NULL UNIQUE | SHA-256 do token do link; o token em texto puro nunca é gravado |
| share_enabled | BOOLEAN | bool | NOT NULL | Link ativo |
| share_expires_at | TIMESTAMP WITHOUT TIME ZONE | datetime naive | NULL | Validade (UTC) |
| share_allow_edit | BOOLEAN | bool | NOT NULL | O visitante do link pode salvar o layout |
| share_created_at / last_viewed_at | TIMESTAMP WITHOUT TIME ZONE | datetime naive | NULL | — |
| created_at / updated_at | TIMESTAMP WITHOUT TIME ZONE | datetime naive | NOT NULL | utcnow() |

#### `planos`

| Coluna | Tipo SQL | Tipo Python | Nullable | Padrao |
|---|---|---|---|---|
| id | UUID | uuid.UUID | NOT NULL | gen_random_uuid() |
| nome | VARCHAR(60) | str | NOT NULL UNIQUE | — |
| duracao_dias | INTEGER | int | NOT NULL | — (CheckConstraint: `duracao_dias > 0`) |
| ativo | BOOLEAN | bool | NOT NULL | TRUE |
| criado_em | TIMESTAMP WITHOUT TIME ZONE | datetime naive | NOT NULL | utcnow() |

#### `contas` (inquilinos — model `Conta`)

| Coluna | Tipo SQL | Tipo Python | Nullable | Padrao |
|---|---|---|---|---|
| id | UUID | uuid.UUID | NOT NULL | gen_random_uuid() |
| nome | VARCHAR(255) | str | NOT NULL | — |
| tipo | VARCHAR(20) | str | NOT NULL | — (CheckConstraint: `tipo IN ('INTEGRADOR', 'CLIENTE_FINAL')`) |
| documento | VARCHAR(20) | str | NULL | — (CNPJ/CPF, só dígitos) |
| email_contato | VARCHAR(255) | str | NULL | — |
| telefone | VARCHAR(30) | str | NULL | — |
| plano_id | UUID | uuid.UUID | NULL | — (FK `planos.id` ON DELETE SET NULL) |
| expira_em | TIMESTAMP WITHOUT TIME ZONE | datetime naive | NULL | — (UTC; NULL = sem validade) |
| ativo | BOOLEAN | bool | NOT NULL | TRUE (False = suspensa pela Trilan) |
| avisos_enviados | JSON | list | NOT NULL | [] (marcos de e-mail já enviados; zera ao renovar) |
| observacoes | TEXT | str | NULL | — |
| operacoes_bloqueadas | JSON | list | NOT NULL | [] (grupos de operação que os usuários da conta NÃO podem fazer, escolhidos pelo super admin; ver "Operações por conta"; desde 16/12/2026) |
| criado_em | TIMESTAMP WITHOUT TIME ZONE | datetime naive | NOT NULL | utcnow() |

#### `conta_renovacoes`

| Coluna | Tipo SQL | Tipo Python | Nullable | Padrao |
|---|---|---|---|---|
| id | UUID | uuid.UUID | NOT NULL | gen_random_uuid() |
| conta_id | UUID | uuid.UUID | NOT NULL | — (FK `contas.id` ON DELETE CASCADE) |
| plano_id | UUID | uuid.UUID | NULL | — (FK `planos.id` ON DELETE SET NULL) |
| plano_nome | VARCHAR(60) | str | NOT NULL | — (cópia imutável do nome do plano) |
| dias | INTEGER | int | NOT NULL | — (dias adicionados/redefinidos) |
| expira_em_anterior | TIMESTAMP WITHOUT TIME ZONE | datetime naive | NULL | — |
| expira_em_nova | TIMESTAMP WITHOUT TIME ZONE | datetime naive | NOT NULL | — |
| feito_por | VARCHAR(255) | str | NULL | — (e-mail do usuário ou "admin") |
| criado_em | TIMESTAMP WITHOUT TIME ZONE | datetime naive | NOT NULL | utcnow() |

#### `usuarios` (usuários do painel)

| Coluna | Tipo SQL | Tipo Python | Nullable | Padrao |
|---|---|---|---|---|
| id | UUID | uuid.UUID | NOT NULL | gen_random_uuid() |
| conta_id | UUID | uuid.UUID | NULL | — (FK `contas.id` ON DELETE CASCADE; NULL ⇔ SUPER_ADMIN) |
| nome | VARCHAR(255) | str | NOT NULL | — |
| email | VARCHAR(255) | str | NOT NULL UNIQUE | — (sempre minúsculo) |
| senha_hash | VARCHAR(255) | str | NOT NULL | — (bcrypt) |
| papel | VARCHAR(20) | str | NOT NULL | — (CheckConstraint: `papel IN ('SUPER_ADMIN', 'ADMIN', 'VISUALIZADOR', 'LEITURA')`) |
| ativo | BOOLEAN | bool | NOT NULL | TRUE |
| token_versao | INTEGER | int | NOT NULL | 1 (incrementa ao trocar senha/e-mail/papel/ativo) |
| senha_provisoria | BOOLEAN | bool | NOT NULL | FALSE (TRUE = senha gerada pelo sistema; a pessoa troca no primeiro login. Desde 17/12/2026) |
| so_visao_geral | BOOLEAN | bool | NOT NULL | FALSE (VISUALIZADOR/LEITURA: o painel mostra só Visão Geral e Minha conta; ADMIN sempre FALSE. Desde 22/12/2026) |
| pode_personalizar | BOOLEAN | bool | NOT NULL | TRUE (VISUALIZADOR/LEITURA: pode montar a própria Visão Geral; FALSE = PUT e restore da Visão Geral dão 403; ADMIN sempre TRUE. Desde 22/12/2026) |
| pode_editar_secoes | BOOLEAN | bool | NOT NULL | FALSE (só VISUALIZADOR: pode criar, alterar e apagar as seções dos Clientes que vê, abaixo do bloqueio do grupo `secoes` da conta; nos outros papéis sempre FALSE. Desde 28/12/2026) |
| ultimo_login | TIMESTAMP WITHOUT TIME ZONE | datetime naive | NULL | — |
| criado_em | TIMESTAMP WITHOUT TIME ZONE | datetime naive | NOT NULL | utcnow() |

### Estratégia de Migração

> **O projeto NAO usa Alembic.**
> Migracoes sao feitas via `ALTER TABLE` inline no `main.py` na inicializacao,
> protegidas por verificacao de existencia de coluna.

Padrao obrigatorio:
```python
colunas = [col['name'] for col in insp.get_columns('tabela')]
if 'nova_coluna' not in colunas:
    conn.execute(text("ALTER TABLE tabela ADD COLUMN nova_coluna TIPO;"))
```

---

## 6. Regras Protegidas — Contratos Imutáveis

> Estas regras NAO podem ser alteradas sem analise explicita de impacto
> em toda a cadeia: Codigo -> ORM -> Banco -> API -> Frontend -> Agente

---

### REGRA-001 — Datetime Naive (sem timezone) no Banco

**Decisao:** Todas as colunas de data/hora no banco usam `TIMESTAMP WITHOUT TIME ZONE`.

**Tipo ORM:** `Column(DateTime)` — SEM `timezone=True`.

**Tipo Python:** `datetime` naive (sem `tzinfo`).

**Como popular:** Sempre usar `datetime.utcnow()`.

**PROIBIDO:**
```python
datetime.now(timezone.utc)   # retorna datetime AWARE — quebra o banco
datetime.now()               # retorna hora LOCAL — nao UTC
```

**CORRETO:**
```python
datetime.utcnow()            # naive em UTC — compativel com o banco
```

**Excecoes documentadas e permitidas:**
- `auth.py`: JWT usa `datetime.now(timezone.utc)` — nao e persistido no banco; exigido pelo `python-jose`
- (Removida em 29/10/2026, agente 1.1.34) `routers/agent.py` (ping_agent) usava `timezone(timedelta(hours=-3))` na recuperacao de backup perdido; agora e tudo naive: `datetime.utcnow()` + `utc_offset_min` da maquina

**Impacto se violado:** Erro de tipo Python↔PostgreSQL ao persistir `datetime` aware em coluna `TIMESTAMP WITHOUT TIME ZONE`.

---

### REGRA-002 — Nome da Tabela de Equipamentos e `nvrs`

**Decisao:** A tabela chama-se `nvrs` no banco, mesmo suportando outros tipos.

**Motivo:** Compatibilidade com instalacoes existentes. Renomear seria migracao destrutiva.

**NAO FAZER:** Renomear para `equipamentos` ou qualquer outro nome no banco.

---

### REGRA-003 — Autenticacao Dupla (Admin vs Agente)

**Admin Dashboard:** JWT Bearer Token
- Header: `Authorization: Bearer <token>`
- Gerado via `POST /api/v1/auth/login`: com `{email, password}` para usuário (`usuarios`, senha bcrypt) → JWT `{sub: <uuid do usuário>, tv: <token_versao>}`; com só `{password}` (`ADMIN_PASSWORD` ou `settings.admin_password_hash`) → administrador da plataforma legado, JWT `{sub: "admin"}` (usado pelo `agent/publish_version.ps1`; não remover)
- Expira em `ACCESS_TOKEN_EXPIRE_HOURS` (padrao 8h), algoritmo `HS256`
- Cada requisição recarrega o usuário (`get_contexto`, `auth.py`): inativo ou `tv` diferente de `token_versao` → 401 (trocar senha, papel ou desativar derruba os tokens já emitidos)
- **Senha provisória (desde 17/12/2026)**: ninguém digita a senha de outra pessoa. Criar usuário (Minha Conta, super admin, primeiro admin de conta nova) gera uma senha aleatória (`senhas.gerar_senha_provisoria`, 3 blocos de 4 letras/números sem 0/O/1/l/I), mostrada uma vez na tela de quem cadastrou e enviada por e-mail à pessoa (`services/senha_provisoria.py`, pelo Resend/SMTP; a senha nunca vai a log). Vale também ao redefinir a senha (`redefinir_senha: true`) e ao trocar o e-mail de alguém (o antigo `senha12345` acabou). Com `usuarios.senha_provisoria = TRUE`, o login devolve `trocar_senha: true`, o painel abre a tela de troca obrigatória e o servidor responde 403 "Troque a senha provisória antes de continuar." em toda rota do painel, menos `/auth/me`, `/auth/renovar` e `/auth/trocar-senha` (`_exigir_senha_definitiva` em `auth.py`). A nova senha precisa ser diferente da atual
- Papéis: `SUPER_ADMIN` (plataforma, sem conta própria; escolhe a conta pelo header `X-Conta-ID`, sem ele fica na conta da plataforma — não existe visão "todas as contas" desde 29/10/2026), `ADMIN`, `VISUALIZADOR` (vê e roda testes; só renomeia máquinas e escolhe os próprios e-mails de notificação) e `LEITURA` (de uma conta; `X-Conta-ID` é ignorado). Isolamento por conta: REGRA-010

**Agente Windows:** API Key + Client ID
- Headers: `X-Client-ID: <uuid>` + `X-API-Key: sk_trilan_<token>`
- Hash SHA-256 armazenado — chave raw nunca salva no banco
- Chave retornada UMA unica vez por geracao: na criacao da maquina e em cada `POST /api/v1/machines/{id}/rotate-key` (a nova chave invalida a anterior)

**NAO MISTURAR:** Nunca usar JWT para agentes, nem API Key para o dashboard.

**Dois esquemas restritos a rotas especificas** (o contrato dos dois acima nao muda):
- `X-Publish-Token` (`auth.py`, `verify_publish_or_admin`): so em `POST /api/v1/admin/agent-version`. E aceito no lugar do JWT quando `PUBLISH_TOKEN` esta definido no servidor (vazio = desativado; comparacao em tempo constante); sem o header, vale o JWT do admin. Nao da acesso ao painel nem as demais rotas admin.
- `X-Dashboard-Token` (`dsh_<token>`): so em `/api/v1/public/dashboard/*` (secao 7). Nao abre nenhuma rota administrativa.

---

### REGRA-004 — Criptografia de Senhas com Fernet

Senhas de equipamentos (`nvrs.password`) e senhas de ZIP (`clients.zip_password`)
sao criptografadas com Fernet antes de salvar no banco.

**Chave:** Variavel de ambiente `FERNET_KEY` (Base64-encoded, 32 bytes).

**Cobertura (14/12/2026):** alem de `nvrs.password` e `clients.zip_password`/`client_groups.zip_password`, ficam cifrados
`nvr_cameras.password`, as senhas `*_enc` dentro de `nvrs.config_extra`, `nvr_planilhas.dados` e a senha do SMTP
(`settings.smtp_password`, antes em texto puro; `services/smtp_segredo.py`: a rota `PUT /settings` grava cifrada, o envio
le por `obter_senha_smtp(db)` aceitando legado em texto puro e a partida da API cifra o legado). Senha em branco no
`PUT /settings` mantem a atual.

**Rotacao da chave:** `services/crypto_service.py` usa `MultiFernet([FERNET_KEY, *FERNET_KEYS_ANTIGAS])`: cifra sempre com a
atual e decifra com qualquer uma. Procedimento: pôr a chave nova em `FERNET_KEY` e a anterior em `FERNET_KEYS_ANTIGAS`
(Dokploy, aba Environment do Backend) e redeploy; rodar `python tools/recifrar_segredos.py --dry-run` e depois sem a
opcao (em `server/api`, com as variaveis do Backend; faca backup do banco antes) para recifrar todas as colunas acima;
conferir com novo `--dry-run` (`recifrados` = 0) e so entao tirar a chave antiga. O script e idempotente e nunca altera o
que nao abre com nenhuma chave. Detalhes no topo do proprio script.

---

### REGRA-005 — Hora do Backup e Calculada pelo Servidor

`backups.started_at` e `backups.finished_at` sao calculados pelo **servidor** no momento
do recebimento do relatorio, nao pelo cliente.

```python
server_finished_at = datetime.utcnow()
duration = body.finished_at - body.started_at  # duracao relatada pelo cliente
server_started_at = server_finished_at - duration
```

**Motivo:** O relogio do cliente Windows pode estar errado.

---

### REGRA-006 — Retenção dos Logs do Agente (alterada em 29/10/2026)

A tabela `agent_logs` e podada por maquina (`services/agent_logs.py`, `podar_logs`), no ping e ao receber logs do agente:
- **Pings:** no maximo os 50 mais recentes (o ping nao conta no limite dos demais eventos).
- **Demais eventos** (`agent_log`, `ping_recovery`, filas, e-mails...): 30 dias, e no maximo 5000 por maquina.

Antes, o limite era de 50 logs por maquina incluindo ping, e um erro sumia em ~12 minutos (ping a cada 15 s).

O **histórico** para relatórios e gráficos não usa os logs: fica em `historico_leituras` e `historico_eventos` (§5), alimentados pelo ping e pelos relatórios do agente. Toda gravação de histórico passa por `historico.com_seguranca` (SAVEPOINT): falha ali nunca derruba o ping ou o relatório. Equipamento ou coletor novo deve registrar o seu histórico em `services/historico.py`.

---

### REGRA-007 — Migracoes Inline (sem Alembic)

Toda nova coluna ou tabela: `ALTER TABLE` / `CREATE TABLE IF NOT EXISTS` no `main.py`,
dentro do bloco protegido por `try/except` e verificacao de existencia previa.

**NAO FAZER:** Introduzir Alembic, migrations automaticas destrutivas, ou `drop_all`.

---

### REGRA-008 — SHA-256 dos EXEs sempre em lowercase

Hash SHA-256 na tabela `agent_versions` e sempre armazenado em **lowercase**.
O agente tambem compara em lowercase. Inconsistencia de case = falha na validacao.

---

### REGRA-009 — Versao do Agente usa formato X.Y.Z

Comparacao de versoes usa `tuple(int(x) for x in v.split("."))`.

**NAO FAZER:** Sufixos (`1.0.6-beta`, `1.0.6.1`), letras, ou qualquer formato diferente de `X.Y.Z`.

---

### REGRA-010 — Isolamento por Conta (multi-contas)

**Decisao:** toda rota do painel enxerga só a conta de quem chama (ADR-009).

**Como fazer (rota nova ou alterada):**
- Receber `ctx: Contexto = Depends(get_contexto)` (`auth.py`). Rota só da plataforma: `Depends(exigir_super_admin)`; gestão de usuários da conta: `Depends(exigir_admin_conta)`.
- Buscar Cliente/Setor e Máquina por `obter_cliente(db, ctx, id)` e `obter_maquina(db, ctx, id)`; listas com `filtrar_por_conta(consulta, Model.conta_id, ctx)` (`services/escopo.py`). Equipamento, backup, rodada e dashboard chegam pela máquina ou pelo Cliente já validados.
- Recurso de outra conta = **404** com a mesma mensagem de "não encontrado" (nunca 403, para não revelar que existe).
- Todo `Customer(...)` e `Machine(...)` novo recebe `conta_id` (`conta_para_criacao(db, ctx)`, ou a conta do Cliente da máquina). Máquina e Cliente vinculados são sempre da mesma conta (409 se não forem).
- O bloqueio de escrita (conta vencida/suspensa ou usuário LEITURA/VISUALIZADOR → 403 em POST/PUT/PATCH/DELETE) já acontece dentro do `get_contexto`: não repetir nas rotas. Rota de **teste** que o VISUALIZADOR pode usar (não altera cadastro) usa `get_contexto_teste` no lugar. As únicas alterações liberadas ao VISUALIZADOR (renomear a máquina, as próprias notificações por e-mail, desde 16/12/2026) usam `get_contexto_visualizador` e só mexem nesse campo. Exceção à parte (28/12/2026): as rotas de escrita de `/secoes` usam `get_contexto_secoes`, que deixa passar o VISUALIZADOR com `pode_editar_secoes`; nunca usar em outra rota.
- **Operações por conta (desde 16/12/2026)**: o super admin bloqueia, por grupo, o que os usuários de uma conta podem fazer (`contas.operacoes_bloqueadas`; grupos em `services/permissoes.GRUPOS_OPERACAO`: clientes, maquinas, equipamentos, backups, agentes, usuarios, notificacoes, dashboards, glpi, alarmes, onus, mcp, relatorios, secoes). O grupo `relatorios` (desde 23/12/2026, nasce liberado) só cobre o relatório de período (`GET /clients/relatorio-periodo`, 403 bloqueado; o PDF do Cliente/Setor e o do equipamento seguem liberados). O grupo `mcp` (desde 22/12/2026) não tem rota de escrita: bloqueado, `mcp_server/tokens.usuario_pode_usar_mcp` recusa o usuário da conta em toda chamada ao `/mcp`, no login OAuth e na renovação (sem revogar a conexão, que volta a valer se o super admin liberar), e `POST /api/v1/mcp/tokens` dá 403; nasce liberado. Os grupos de `GRUPOS_BLOQUEADOS_DE_INICIO` (hoje só `secoes`, desde 22/12/2026) nascem bloqueados: a conta nova já é criada com eles na lista e as contas que existiam receberam o bloqueio uma vez no startup (`main._bloquear_grupos_de_inicio`, marcado no Setting `operacoes_bloqueadas_de_inicio`, para a liberação feita depois não ser desfeita); a conta da plataforma não recebe. O bloqueio é o teto da conta inteira (ADMIN, VISUALIZADOR e LEITURA) e nunca vale para o super admin, que pode tudo ao entrar na conta. Toda rota de escrita do painel leva `dependencies=[operacao("<grupo>")]` (`operacao(grupo, base)` quando a rota usa outra dependência de contexto); o `tests/test_operacoes_conta.py` falha se uma rota de escrita nova ficar sem grupo (exceções: testes, `/notificacoes/minhas`, Visão Geral, prévia do dashboard). `/auth/me` traz `operacoes_bloqueadas` e o painel esconde os botões (`useSomenteLeitura("<grupo>")`).
- Rotas do agente continuam com `get_current_machine` (REGRA-003); a conta bloqueada é tratada por `maquina_bloqueada(machine)` (`services/contas.py`).

**NAO FAZER:** `db.query(Customer|Machine|Backup|NVR)` sem filtro de conta em rota do painel; usar `verify_admin_token` em rota nova de dados de conta (ele aceita só o super admin e existe por compatibilidade).

**Verificacao:** `server/api/tests/test_isolamento_contas.py` (Postgres local, `TRILAN_TESTE_ISOLAMENTO=1`). Acrescentar um caso a ele ao criar rota que exponha dados de conta.

---

## 7. Autenticação e Segurança

### Fluxo JWT (Admin)

```
POST /api/v1/auth/login { "email": "...", "password": "..." }   # usuário de conta ou super admin nomeado
POST /api/v1/auth/login { "password": "..." }                   # administrador da plataforma (senha única)
    -> 200 { "access_token": "...", "token_type": "bearer", "trocar_senha": false }
    -> 401 "E-mail ou senha incorretos" | 429 depois de 10 erros por IP em 5 min

Requisicoes protegidas:
    Authorization: Bearer <access_token>
    X-Conta-ID: <uuid>      # opcional, só o super admin: conta em uso
GET /api/v1/auth/me -> { usuario, conta (status, validade, dias_restantes), somente_leitura, rotulos, trocar_senha, so_visao_geral, pode_personalizar, pode_editar_secoes }
```

Senhas de usuários: bcrypt (`services/senhas.py`, `bcrypt==4.2.1` direto, sem `passlib`), de 10 a 72 bytes. Conta vencida pode entrar (fica somente leitura). Validade da conta e avisos: ADR-009.

### Fluxo API Key (Agente)

```
X-Client-ID: <uuid-do-cliente>
X-API-Key: sk_trilan_<token>
```

API Key gerada com `secrets.token_urlsafe(32)` prefixada com `sk_trilan_`.

### Fluxo do link público do Dashboard (token de compartilhamento)

```
X-Dashboard-Token: dsh_<token>      (somente nas rotas /api/v1/public/dashboard/*)
```

- Token com `secrets.token_urlsafe(32)` (256 bits) e prefixo `dsh_`; só o hash SHA-256 fica no banco e o token aparece **uma única vez**, ao gerar. Gerar de novo invalida o anterior; revogar apaga.
- O link é `/d#<token>`: o token vai no **fragmento da URL**, que o navegador não envia ao servidor (fora de logs do nginx/proxy). A página `/d` usa um cliente HTTP próprio, sem o JWT do painel, e o nginx do dashboard responde `/d` com `Referrer-Policy: no-referrer`, `X-Robots-Tag: noindex` e `Cache-Control: no-store`.
- Token inexistente, desativado, expirado ou de cliente inativo → o mesmo `404` genérico. Limites em memória por IP (válidos para 1 worker uvicorn): 240 requisições/min e 10 tentativas inválidas/5 min (depois `429`).
- Isolamento: o token resolve para um único `customer_id` e todas as consultas são filtradas por ele; ids de máquina/equipamento guardados no layout são validados contra o cliente ao salvar (422) e ignorados na leitura. A resposta pública usa listas brancas de campos: sem IPs, usuários, senhas, `config_extra` ou chaves de API.
- O token **não** abre nenhuma rota administrativa (`verify_admin_token` continua exigindo o JWT). Editar o layout pelo link exige `share_allow_edit` e só altera `layout`/`version`, nunca o compartilhamento.

---

## 8. Contratos de API

**Prefixo base:** `/api/v1`
**Documentacao interativa:** `/api/docs` (Swagger UI)

### Endpoints do Agente (X-Client-ID + X-API-Key)

| Metodo | Path | Descricao |
|---|---|---|
| GET | `/api/v1/agent/config` | Retorna configuracao completa do cliente (`client_name` = nome da máquina; `customer_name` = nome do Cliente da máquina, opcional) |
| POST | `/api/v1/agent/ping` | Heartbeat; body opcional `{"telemetry": {...}}`; retorna flags `restart` e `backup` (com `backup=true`, `backup_equipamentos` = ids dos equipamentos a fazer, ou null = todos; agente >= 1.1.75. A recuperação de backup perdido é por equipamento, pela agenda de cada um, e não dispara com backup em andamento). A telemetria do agente >= 1.1.34 traz `utc_offset_min` (fuso local em minutos, ex.: -180), usado na recuperação de backup perdido (inteiro de -720 a 840; ausente ou inválido = -180). O agente >= 1.1.49 manda `versao` (ex.: `"1.1.49"`), gravada em `clients.agent_version` (cortada em 20 caracteres; ausente = mantém a anterior) e devolvida como `agent_version` nas respostas de máquina. O agente >= 1.1.76 no Windows manda `telemetry.discos_fisicos` = `{disponivel, motivo, maquina_virtual, lido_ha_min, discos: [{id, modelo, serial, midia, barramento, tamanho, saude, temperatura, horas_ligado, desgaste, vida_restante, setores_realocados, setores_pendentes, setores_incorrigiveis, unidades, erros_leitura, erros_escrita, falha_prevista, nivel, motivos, tipo, raid, virtual}]}` (lido do Windows a cada 30 min por `Get-PhysicalDisk`, `Get-StorageReliabilityCounter`, `MSStorageDriver_FailurePredictStatus`, `MSStorageDriver_FailurePredictData` (atributos SMART crus) e `Get-Partition`; a partir do agente 1.1.77, `unidades` = letras das partições no disco (o painel agrupa as partições por disco físico), `vida_restante` = % de vida do SSD (atributo do fabricante 231/202/169/233/177/173, ou 100 - Wear no NVMe; o `Wear` do Windows nos SATA vem 0 e é descartado) e os contadores de setores 5/197/198; a partir do 1.1.80, `erros_crc` (199), `comandos_expirados` (188), `erros_nao_corrigidos_smart` (187) e `desligamentos_bruscos` (174 no SSD, senão 192), só informativos: não entram em `nivel`; `nivel` ok/warn/err/indisponivel é classificado pelo agente em `agent/src/application/discos_fisicos.py`); máquina virtual ou RAID sem SMART = `disponivel=false` com `motivo`. A partir do agente 1.1.89, com controladora Dell PERC / LSI MegaRAID e o utilitário (`perccli64.exe`/`storcli64.exe` ou `MegaCli64.exe`) na pasta `ferramentas` da instalação do agente ou nas pastas da Dell/Broadcom em Arquivos de Programas (`agent/src/application/controladora_raid.py`, só leitura, a cada 30 min): o disco virtual do Windows (`barramento` RAID) ganha `vd`, `raid_nivel`, `raid_estado`, `raid_membros` e vira ok/warn/err pelo estado do RAID (degradado/offline = err; bateria do cache ruim = warn), os discos de verdade entram na lista com `na_controladora=true`, `slot`, `estado`, `vd_membro`, `erros_midia`, `outros_erros` (falha, offline ou falha prevista = err; reconstruindo = warn) e o bloco ganha `controladoras: [{modelo, ferramenta, bateria: {estado, ok}}]`; sem o utilitário, `sem_utilitario_raid=true` (o painel explica onde copiar). O volume "Dell VIRTUAL DISK" da PERC deixou de ser tomado por máquina virtual. A partir do 1.1.90, esse volume (e "LSI Logical Volume") é reconhecido pelo nome mesmo com `barramento` SAS e, em controladora que o perccli/MegaCli não atende (SAS 6/iR), os discos de verdade são lidos pelo `smartctl` instalado (smartmontools) via `/dev/csmi` (`agent/src/application/smartctl_discos.py`): entram com `na_controladora`, `slot` e `vd_membro`, o volume ganha `vd`, `raid_membros` e `raid_nivel` deduzido pelo tamanho (sem `raid_estado`; `err` só quando sobra um disco num espelho) e o bloco ganha `smartctl=true`. O dashboard público recebe só modelo, tipo, nível, motivos, temperatura, horas, desgaste e tamanho (sem nº de série). O agente >= 1.1.81 manda `telemetry.hardware`: no Windows, dados crus do CIM (sistema, fabricante e modelo, placa-mãe, BIOS, processadores, pentes e arranjos de memória, placas de vídeo), lidos em segundo plano uma vez por dia (`agent/src/application/hardware.py`); no Linux/Mikrotik, só processador e memória de `/proc`. **A interpretação é do servidor** (`services/hardware.py`: geração do processador, DDR pelo código SMBIOS, slots, máquina virtual), grava o formato `v=1` e mantém o último inventário quando um ping chega sem ele. Também: `gpu_temperature` e `gpus` (demais placas; NVIDIA pelo `nvidia-smi`, Intel e AMD pelo contador "GPU Engine" do Windows, `gpu_uso.py`). O inventário não vai para o dashboard público (só a temperatura da placa) |
| POST | `/api/v1/agent/eventos-sistema` | Agente Windows (>= 1.1.80) envia os eventos do log "Sistema" agrupados por hora: `{"eventos": [{"chave", "categoria": "disco"\|"energia", "titulo", "grave", "primeiro", "ultimo", "quantidade", "mensagem"}]}` (até 1000; datas UTC). Disco: `disk` 7/11/51 (grave) e 153/157, `Ntfs` 55 (grave) e 140, controladoras 129; energia: `Kernel-Power` 41 e `EventLog` 6008. O agente lê 90 dias quando o serviço sobe e depois as últimas 48 h a cada 15 min (`agent/src/application/eventos_windows.py`) |
| POST | `/api/v1/agent/logs` | Agente envia lote (até 100) do seu log: `{"logs": [{"nivel": "INFO\|WARNING\|ERROR", "mensagem", "equipamento", "segundos_atras", "detalhe"}]}`; avisos, erros e marcos viram `agent_log`; linhas INFO comuns (`detalhe: true`) viram `agent_log_detalhe` (7 dias, até 20.000 por máquina); o servidor calcula `created_at` (REGRA-005); aceita também conta bloqueada |
| POST | `/api/v1/agent/backup/report` | Agente reporta resultado do backup. Equipamento com `status` ERRO e `cameras` nulo ou vazio (agente >= 1.1.34 manda `null` quando o equipamento não informou câmeras; os antigos mandam `[]`) não apaga `last_recording_status`: as câmeras conhecidas ficam com `status_comunicacao`/`status_gravacao` = `NAO_VERIFICADO` e `online` nulo |
| POST | `/api/v1/agent/backup/upload/{backup_id}` | Agente faz upload do ZIP (limite `MAX_UPLOAD_MB`, 413 acima) |
| PUT | `/api/v1/agent/backup/upload-stream/{backup_id}` | Agente do Mikrotik envia o ZIP em pedaços (túnel, sem arquivo no agente); mesmas regras do upload; conexão caída não grava nada |
| POST | `/api/v1/agent/backup-guardado/{equipamento_id}/envio` | Equipamento com "backup só quando pedido" (1.1.96): começa (ou retoma, mesmo nome/tamanho/SHA-256) o envio em partes do backup completo; devolve `{envio_id, recebido}`. 507 sem espaço (folga de 2 GB), 413 acima de 64 GB |
| PUT | `/api/v1/agent/backup-guardado/{equipamento_id}/envio/{envio_id}?inicio=N` | Uma parte (corpo bruto, até 128 MB; o agente manda 32 MB), gravada em fluxo no arquivo parcial; `inicio` diferente do já recebido = 409 com `recebido`; conexão caída descarta só a parte |
| POST | `/api/v1/agent/backup-guardado/{equipamento_id}/envio/{envio_id}/concluir` | Confere tamanho (409) e SHA-256 (422, apaga o parcial) e troca o guardado (só o último fica, em `/data/backups/<conta>/<cliente>/<máquina>/GUARDADO/<equipamento>_<id>/`); grava `nvrs.backup_guardado` |
| PUT | `/api/v1/agent/backup-guardado/{equipamento_id}/fluxo?nome=...` | Envio em fluxo único (túnel do Mikrotik, sem arquivo em disco no roteador) do backup completo para guardar no servidor; grava `nvrs.backup_guardado` ao concluir (507 sem folga de 2 GB, 413 acima de 64 GB, erro/queda descarta parcial) |
| POST | `/api/v1/agent/backup/{backup_id}/resultado` | Agente do Mikrotik corrige o status de um equipamento do relatório (o envio em túnel sai depois dele) |
| GET | `/api/v1/agent/update-check` | Verifica se ha nova versao OTA (maior versao ativa). A mesma máquina recebe `has_update: true` no máximo 1 vez por hora (`INTERVALO_OFERTA_ATUALIZACAO`, em memória; reiniciar a API zera). Com `OTA_PILOTO_MAQUINAS` preenchido, só essas máquinas recebem. Para `current_version` < 1.1.35, `version` leva também os comandos que encerram o processo antigo (ver changelog de 30/10/2026). `plataforma=linux` (agente do Mikrotik, >= 1.1.52): só versões com `url_linux`/`sha256_linux`, e a resposta traz só esses campos. `plataforma=windows7` (>= 1.1.95, Windows 7 / Server 2008 R2): só versões com `url_service_win7`/`sha256_service_win7`, e `url_service`/`url_tray` saem com o build do Windows 7. Toda oferta Windows traz `url_service_espelho`/`url_tray_espelho` (cópia servida pela API, endereço assinado); a partir da 2ª oferta da mesma versão à mesma máquina (a 1ª não pegou), `url_service`/`url_tray` já saem com a cópia, para agentes < 1.1.95 |
| GET | `/api/v1/agent/ota/{versao}/{arquivo}?m=&t=` | Cópia do executável de uma versão ativa (`TrilanAgentService.exe`, `TrilanAgentTray.exe` e as `-win7`), para máquina sem acesso ao GitHub (1.1.95). Sem cabeçalhos do agente: a autorização é a assinatura `t` (HMAC do `SECRET_KEY` sobre máquina, versão e arquivo) gerada no update-check; assinatura errada ou arquivo fora da lista = 404. Na primeira vez a API baixa da URL cadastrada, confere o SHA-256 (diferente = 502) e guarda na pasta temporária do container (só a versão em uso) |
| POST | `/api/v1/agent/rtsp-result` | Agente devolve o resultado da tarefa RTSP do dashboard |
| POST | `/api/v1/agent/conexao-progresso` | Agente (>= 1.1.44) envia o estado inteiro do "Testar conexão" a cada etapa: `{"task_id", "etapas": [...], "concluido", "ok", "mensagem"}`; ao concluir grava `nvrs.conexao_status` (só equipamento DA máquina). O pedido chega no ping como `conexao_task` (o equipamento como em `/agent/config` + `task_id`) e só para o agente que manda `"recursos": ["teste_conexao"]` no corpo do ping |
| POST | `/api/v1/agent/cameras/leitura` | Agente (>= 1.1.78) envia as câmeras lidas a pedido do painel: `{"task_id", "etapa": "lista"\|"final"\|"status", "cameras", "concluido", "ok", "mensagem"}`. `status` (>= 1.1.79) responde aos pedidos "só online/offline" das consultas das IAs, que chegam juntos no ping em `status_cameras_tasks` para quem manda `"status_cameras"` em `recursos`. `lista` atualiza nomes e online/offline sem apagar a gravação conhecida; `final` substitui `last_recording_status` e grava `gravacao_lida_em` (não conta como backup). O pedido chega no ping como `cameras_task` (equipamento como em `/agent/config` + `task_id`), só para quem manda `"leitura_cameras"` em `recursos` |
| POST | `/api/v1/agent/cameras/gravacao` | Agente (>= 1.2.15) envia a nova checagem da gravação feita depois do backup, só das câmeras de NVR com dias não verificados: `{"equipamento_id", "cameras": [{"canal", "dias_com_gravacao", "dias_sem_gravacao", "dias_gravados"}]}` (datas `AAAA-MM-DD`). Preenche em `last_recording_status` só os dias `?` (`gravacao_camera.completar_gravacao`; dia já verificado nunca é reescrito, repetir não muda nada). Não conta como backup, não manda e-mail e não muda `gravacao_lida_em` nem o registro do backup |
| POST | `/api/v1/agent/nvr-cameras/night-image` | Agente envia a imagem da noite de um canal; com `periodo: "dia"` (agente >= 1.2.3), a imagem do dia da verificação diária (canal sem câmera na Galeria = ignorada). Com a verificação ligada, o servidor compara com a referência do período |
| POST | `/api/v1/agent/defense/alarmes/comando-resultado` | Agente (>= 1.1.44) devolve o resultado do `alarme_task` recebido no ping: `{"sucesso", "mensagem"}` |
| POST | `/api/v1/agent/olt/onu/provisionamento-resultado` | Agente (>= 1.2.2) devolve o resultado do `onu_task` recebido no ping: `{"sucesso", "mensagem", "familia", "saida": [{"comando", "resposta", "ok"}]}` (senha PPPoE já mascarada); grava o resultado nos logs da máquina com quem pediu (Auditoria) |
| POST | `/api/v1/agent/defense/alarmes/status` | Agente envia o status das centrais de alarme dos DEFENSE da máquina: `{"equipamentos": [{"nome", "ip", "erro", "alarmes": [...]}]}`; grava `nvrs.last_alarm_status` e já verifica as notificações ALARME; 403 com conta bloqueada |
| POST | `/api/v1/agent/olt/status` | Agente (>= 1.1.38) envia o status das OLTs das UNM2000 da máquina: `{"equipamentos": [{"nome", "olts": [...]}]}` (até 50 equipamentos e 100 OLTs); grava `nvrs.olt_status` só em equipamento OLT ativo DA máquina; 403 com conta bloqueada |
| POST | `/api/v1/agent/pabx/status` | Agente (>= 1.1.85) envia o estado dos PABX Issabel: `{"equipamentos": [{"nome", "erro", "asterisk", "ramais", "troncos", "registros", "filas", "saude", "avisos"}]}` (até 50); grava `nvrs.pabx_status` só em equipamento PABX ativo DA máquina, registra o histórico e verifica as notificações PABX e PABX_RAMAL; 403 com conta bloqueada |
| POST | `/api/v1/agent/hikcentral/status` | Agente (>= 1.1.84) envia a leitura dos HIKCENTRAL com a opção ligada: `{"equipamentos": [{"nome", "erro", ...}]}` (até 20); grava `nvrs.hikcentral_status` só em equipamento HIKCENTRAL ativo DA máquina com `ler_api`; 403 com conta bloqueada |

### Endpoints de Admin (Bearer Token)

Todas as rotas de dados abaixo (máquinas, equipamentos, Clientes/Setores, dashboards, backups, `/stats`) são isoladas pela conta do usuário (REGRA-010); as marcadas **(plataforma)** aceitam só o super admin.

| Metodo | Path | Descricao |
|---|---|---|
| POST | `/api/v1/auth/login` | Login — retorna JWT (`{email, password}` ou só `{password}` para o administrador da plataforma) |
| GET | `/api/v1/auth/me` | Usuário, conta (status, validade), `somente_leitura` e rótulos ("Cliente" ou "Setor"); desde 22/12/2026 também `so_visao_geral` e `pode_personalizar` (do cadastro do VISUALIZADOR/LEITURA; ADMIN e super admin: `false`/`true`); desde 28/12/2026 `pode_editar_secoes` (já considera papel, cadastro, validade e o bloqueio do grupo na conta) |
| POST | `/api/v1/auth/trocar-senha` | Troca a própria senha (devolve token novo; vale com a conta bloqueada e com a senha provisória; 400 se a nova for igual à atual; desliga `senha_provisoria`) |
| GET | `/api/v1/conta` | Minha conta: plano, validade e histórico de renovações |
| GET/POST/PUT | `/api/v1/conta/usuarios` · `/{id}` | Usuários da conta (só ADMIN da conta ou super admin com `X-Conta-ID`; 409 ao tirar o último ADMIN ativo ou e-mail duplicado). O POST não recebe senha: gera uma provisória e devolve `senha_gerada` e `email_enviado`; o PUT aceita `redefinir_senha: true`, e trocar o e-mail também gera senha provisória (devolve os mesmos campos). Desde 22/12/2026, `so_visao_geral` e `pode_personalizar` (só valem para VISUALIZADOR/LEITURA; no PUT, ausente = não mexe); desde 28/12/2026, `pode_editar_secoes` (só VISUALIZADOR) |
| GET/POST/PUT | `/api/v1/admin/planos` · `/{id}` | **(plataforma)** Planos (nome + dias); sem DELETE, desativar com `ativo=false` |
| GET/POST | `/api/v1/admin/contas` | **(plataforma)** Listar contas (com status e totais) / criar conta com o primeiro ADMIN (validade = hoje + dias do plano) |
| GET/PUT | `/api/v1/admin/contas/{id}` | **(plataforma)** Detalhe com histórico / editar dados e ajustar `expira_em` à mão; `operacoes_bloqueadas` (lista de grupos, `[]` = tudo liberado) define o que o ADMIN e os demais usuários da conta podem fazer (409 se bloquear algo na conta da plataforma) |
| GET | `/api/v1/admin/operacoes` | **(plataforma)** Grupos de operação liberáveis por conta (`chave`, `rotulo`, `descricao`) |
| POST | `/api/v1/admin/contas/{id}/renovar` · `/suspender` · `/reativar` | **(plataforma)** Renovar (maior entre agora e a validade atual + dias do plano) / suspender / reativar; 409 na conta da plataforma |
| DELETE | `/api/v1/admin/contas/{id}?mover_para=` | **(plataforma)** Exclui a conta e os usuários dela (409 na conta da plataforma). Com Clientes ou máquinas, `mover_para` (outra conta) é obrigatório: eles vão para lá com equipamentos, backups e alertas em aberto antes da exclusão (sem ele, 409 com as contagens; 409 com fila ativa) |
| DELETE | `/api/v1/admin/usuarios/{id}` | **(plataforma)** Exclui um usuário de qualquer conta ou um super admin; 409 para o próprio usuário, o último super admin ativo e o último ADMIN ativo da conta |
| POST | `/api/v1/admin/clientes/{id}/mover-conta` | **(plataforma)** Move o Cliente/Setor e as máquinas dele para outra conta (409 com fila ativa) |
| GET/POST/PUT | `/api/v1/admin/super-admins` · `/{id}` | **(plataforma)** Administradores da plataforma com e-mail e senha (mesmas regras de senha provisória de `/conta/usuarios`) |
| GET/POST | `/api/v1/machines` | Listar (filtros `customer_id`, `unassigned`) / criar máquina (`customer_id` opcional) |
| GET/PUT/DELETE | `/api/v1/machines/{id}` | Detalhar/atualizar/deletar máquina |
| PUT | `/api/v1/machines/{id}/nome` | Só renomeia a máquina (`{"name"}`); ADMIN e VISUALIZADOR (`get_contexto_visualizador`), LEITURA não; vai para a Auditoria |
| POST | `/api/v1/machines/{id}/rotate-key` | Rotacionar API key |
| POST | `/api/v1/machines/{id}/trigger-backup` | Solicitar backup manual (todos os equipamentos, qualquer que seja a agenda) |
| POST | `/api/v1/machines/{id}/restart-agent` | Solicitar reinicio do agente |
| POST | `/api/v1/machines/trigger-backup-all` · `/restart-agent-all` | Ação em massa nas máquinas online (`{queued, skipped_offline}`) |
| GET | `/api/v1/machines/{id}/logs` | Listar logs do agente (`incluir_pings=false` oculta os eventos `ping`; `nivel` = lista de `INFO,WARNING,ERROR`; `q` = busca no texto; `equipamento` = nome exato; `limit` 1 a 500, padrão 50) |
| GET/POST | `/api/v1/machines/{id}/equipamentos` | Listar/criar equipamentos da máquina |
| GET/PUT/DELETE | `/api/v1/machines/{id}/equipamentos/{eq_id}` | Gerenciar equipamento (`agenda`: objeto = agenda própria; `null` explícito = volta a seguir a da máquina; ausente = mantém) |
| GET | `/api/v1/machines/{id}/equipamentos/{eq_id}/backup-guardado/link` | Link assinado (15 min) para baixar o backup completo guardado (404 sem guardado ou máquina de outra conta) |
| GET | `/api/v1/backup-guardado/{eq_id}?e=&t=` | O arquivo guardado; sem login, vale a assinatura (HMAC do `SECRET_KEY`, expira em `e`); inválida/expirada = 403 |
| GET | `/api/v1/machines/{id}/equipamentos/{eq_id}/backup/link` | Link assinado (15 min) para download individual de qualquer equipamento com backup (usa o guardado se existir ou extrai do último ZIP da máquina; 404 sem backup ou máquina de outra conta) |
| GET | `/api/v1/backup-individual/{eq_id}?e=&t=` | ZIP individual extraído do último backup da máquina; sem login, vale a assinatura HMAC separada (expira em `e`; inválida/expirada = 403) |
| POST | `/api/v1/machines/{id}/equipamentos/{eq_id}/trigger-backup` | Backup só deste equipamento, fora da agenda (400 para câmera/antena/inativo; agente < 1.1.75 faz a máquina inteira) |
| POST | `/api/v1/machines/{id}/equipamentos/{eq_id}/test-rtsp` | Tarefa RTSP via agente (409 se já houver uma pendente). `modo=noite` em equipamento DIGIFORT: só super admin (403 para os demais; desde 16/12/2026) |
| POST | `/api/v1/machines/{id}/equipamentos/{eq_id}/testar-conexao` | "Testar conexão": volta na hora com `{task_id, etapas, concluido, ok, mensagem, segundos}`; máquina offline = `concluido` com erro e `task_id` nulo; teste em andamento do mesmo equipamento é reaproveitado |
| GET | `/api/v1/machines/{id}/equipamentos/{eq_id}/testar-conexao/{task_id}` | Andamento do teste (o painel consulta a cada 1 s); 404 se expirou (10 min) ou a API reiniciou. Prazos: 45 s para o agente buscar o pedido, 25 s para a primeira resposta, 5 min no total |
| POST | `/api/v1/machines/{id}/equipamentos/{eq_id}/ler-cameras` | Lê agora câmeras e gravações de NVR/DIGIFORT/DEFENSE, sem backup (admin e visualizador): `{task_id, fase, lista_recebida, concluido, ok, mensagem, segundos}`; leitura em andamento é reaproveitada. Um teste de conexão aprovado nesses tipos já cria a leitura |
| GET | `/api/v1/machines/{id}/equipamentos/{eq_id}/ler-cameras` | Leitura em andamento ou terminada há até 10 min; `null` se não há. Prazos: 45 s para o agente buscar, 5 min para a lista, 60 min no total (estado em memória: 1 worker) |
| POST | `/api/v1/machines/{id}/equipamentos/{eq_id}/discos/vazio` | Marca como vazia uma posição de HD do gravador que está como `SUMIU` (`{"device": "HD 13"}`): fecha a ocorrência e registra na auditoria (não vale para somente leitura) |
| GET | `/api/v1/machines/{id}/equipamentos/{nvr_id}/cameras` | Galeria e Gravações do equipamento (une `nvr_cameras` + `last_recording_status`). Cada câmera traz `gravacao` (`canal` no relatório do agente, `mapa`, `total_dias`, `dias_gravados`, `dias_nao_verificados` e, no Digifort com pasta, `pasta_gravacao`), ou `null` se o agente ainda não a informou `sem_gravacao_prolongada` = true quando não gravou em nenhum dos últimos 5 dias (selo vermelho; só `SEM_GRAVACAO` = não gravou hoje, amarelo). Cada câmera traz também `tem_imagem_referencia`/`tem_imagem_noite`. `incluir_imagens=false` não carrega as fotos (no lugar vem um aviso em texto, para o MCP); com `aviso_foto=false` também, elas vêm nulas: é assim que a Galeria do painel lista (desde 18/12/2026) e busca a foto da câmera selecionada em `.../cameras/{canal}/imagem` |
| POST | `/api/v1/machines/{id}/equipamentos/{nvr_id}/alarmes/comando` | Arma/desarma uma central de alarme do DEFENSE pelo agente (`{"central_id", "acao": "ARMAR"|"DESARMAR"}` → `{"sucesso", "mensagem"}`; espera até 75 s; 409 com agente offline ou outro comando em andamento; ADMIN/super admin; registrado nos logs da máquina) |
| POST | `/api/v1/machines/{id}/equipamentos/{nvr_id}/onus/provisionar` | Autoriza e configura uma ONU numa OLT FiberHome pelo agente, por Telnet (ferramenta MCP `provisionar_onu`; grupo `onus`; desde 17/12/2026). Corpo: `olt_ip` (se o equipamento tem mais de uma OLT), `slot`, `pon`, `onu` (vazio = menor livre na última leitura), `serial` (GPON ou MAC), `tipo_onu`, `modo` SO_AUTORIZAR/PPPOE/DHCP/BRIDGE, `vlan`, `cos`, `pppoe_usuario`/`pppoe_senha`, `portas_wan`, `porta_lan`, `salvar`. Recusa (409) serial já autorizado ou número ocupado na última leitura, máquina offline ou outro provisionamento em andamento; agente < 1.2.2 recebe recusa. Executa direto (sem simulação), espera até 105 s e devolve cada comando com a resposta da OLT, parando no primeiro erro. Comandos montados no servidor para as duas CLIs (`services/provisionamento_onu.py`): clássica AN5516/AN5116 (sintaxe da skill `olt-fiberhome-config`, não conferida em OLT real) e `config` AN6000 (guia CLI AN6000 versão B) |
| POST | `/api/v1/machines/{id}/equipamentos/{nvr_id}/unm2000/reiniciar` | **Só o super admin** (ferramenta MCP `reiniciar_unm2000`, desde 21/12/2026): reinicia os serviços do Windows da UNM2000 no servidor dela, para quando ela para de exportar o backup automático. Vai pelo mesmo `onu_task` (`acao` = `REINICIAR_UNM2000`, sem credenciais) só a quem declara o recurso `reiniciar_unm2000` (agente >= 1.2.9); OLT com outro fabricante → 400; máquina offline ou outra tarefa de ONU em andamento → 409. O agente dispara o reinício em segundo plano (para cada serviço esperando parar, sobe na ordem inversa esperando subir, `unm_servico`; desde a 1.2.10 sobe também os serviços da UNM2000 que já estavam parados e não desativados, com o registro `UnmBus` primeiro) e responde logo se disparou e quais serviços; o andamento vai ao histórico de eventos da máquina. No painel: "Reiniciar serviços da UNM2000" no menu do cartão da OLT |
| GET | `/api/v1/machines/{id}/equipamentos/{nvr_id}/alarmes` | Último status das centrais de alarme de um DEFENSE (`last_alarm_status`; vazio `{"atualizado_em": null, "alarmes": []}` se ainda não chegou) |
| GET | `/api/v1/secoes/clientes` | Clientes/Setores que podem ter seções (têm equipamento com objetos ou já têm seção), com a quantidade de cada um; `cliente_id` null = máquinas sem Cliente (desde 28/12/2026) |
| GET | `/api/v1/secoes?cliente_id=` | Seções do Cliente/Setor (sem `cliente_id`: das máquinas sem Cliente), os `equipamentos` e todos os `objetos` que podem entrar nelas (`chave` = `<id do equipamento>/<chave>`, sem link). Quem vê só algumas máquinas recebe só o que é delas |
| POST · PUT · DELETE | `/api/v1/secoes` · `/{secao_id}` | Cria (`{cliente_id, nome, objetos}`), salva (`{nome, objetos}`) e apaga uma seção; 422 com objeto de equipamento de outro Cliente; grupo `secoes` (nasce bloqueado: só altera depois que o super admin libera a conta). Alteram o super admin, o ADMIN e o VISUALIZADOR com `pode_editar_secoes` (`get_contexto_secoes`); LEITURA nunca. Quem vê só algumas máquinas não perde nem apaga o que não vê: `ocultos` na resposta = objetos de máquinas que ele não vê, que continuam na seção ao salvar e fazem o DELETE dar 403. Registrado no histórico de alterações. Até 28/12/2026 ficava em `/machines/{id}/equipamentos/{nvr_id}/secoes` (removida) |
| GET | `/api/v1/machines/{id}/equipamentos/{nvr_id}/olt-status` | Último status das OLTs/ONUs de uma UNM2000 (`olt_status`; vazio `{"atualizado_em": null, "olts": []}` se ainda não chegou) |
| GET | `/api/v1/machines/{id}/equipamentos/{nvr_id}/hikcentral` | Última leitura do HikCentral com os problemas classificados: `{"ler_api", "atualizado_em", "status"}` (`status` null se ainda não chegou) |
| GET | `/api/v1/machines/{id}/equipamentos/{nvr_id}/pabx-status` | Último estado de um PABX mais `monitorar` e `sem_aviso` (listas vazias se ainda não chegou); 400 se não for PABX |
| GET | `/api/v1/machines/{id}/equipamentos/{nvr_id}/relatorio-pdf` | PDF (`application/pdf`) com a última leitura guardada, sem pedir leitura ao agente. Desde 29/12/2026 começa pela situação atual (`services/situacao_atual.py`: quantos itens em cada situação e, item a item, há quanto tempo, do mais antigo para o mais recente) e depois traz a lista completa: ONUs (OLT), câmeras, HDs e centrais de alarme (NVR, DIGIFORT, DEFENSE), ramais e troncos (PABX) ou antenas (ANTENA); 400 para outros tipos; botão "PDF" do card do equipamento |
| PUT | `/api/v1/machines/{id}/equipamentos/{nvr_id}/pabx-avisos` | Define a lista completa de ramais e troncos que não notificam: `{"sem_aviso": ["ramal:1009", "tronco:LINHA"]}` |
| POST | `/api/v1/machines/{id}/equipamentos/{nvr_id}/cameras/perfect-image` | Salvar imagem de referência. Opcional `origem` (`ao_vivo`/`gravacao`/`arquivo`) e `horario` (da gravação) definem `perfect_image_hora`; apaga a imagem do dia e a análise do dia (comparavam com a referência anterior) |
| POST | `/api/v1/machines/{id}/equipamentos/{nvr_id}/cameras/referencia-noite` | `{canal, remover}`: usa a imagem da noite atual como referência noturna (409 sem imagem da noite) ou remove; zera a análise da noite |
| PUT | `/api/v1/machines/{id}/equipamentos/{nvr_id}/analise-imagem` | `{ativa}`: liga/desliga a verificação diária das imagens (só NVR, DIGIFORT, DEFENSE; grupo `equipamentos`) |
| GET | `/api/v1/machines/{id}/equipamentos/{nvr_id}/cameras/{canal}/imagem` | Imagem salva de um canal: `tipo` = `noite`, `referencia`, `as_duas`, `referencia_noite`, `dia` ou `verificacao` (referência noturna + imagem do dia + resultado) |
| POST | `/api/v1/machines/{id}/equipamentos/{nvr_id}/cameras/import` | Importar câmeras para a galeria (lista `cameras` lida do CSV/XLSX pelo painel) ou, com `sync_from_machine=true`, copiar as câmeras avulsas (tipo `CAMERA`) da máquina |
| PUT/DELETE | `/api/v1/machines/{id}/equipamentos/{nvr_id}/cameras/{canal}` | Editar / remover uma câmera da galeria (DIGIFORT e DEFENSE) |
| PUT/GET/DELETE | `/api/v1/machines/{id}/equipamentos/{nvr_id}/planilha` | Salvar / obter / remover a planilha importada na galeria (admin, só DIGIFORT e DEFENSE; GET mascara colunas de senha por padrão, salvo `mostrar_senhas=true`) |
| GET/POST | `/api/v1/clients` | Listar/criar Clientes (customers.py) |
| GET/PUT/DELETE | `/api/v1/clients/{id}` | Gerenciar Cliente |
| POST | `/api/v1/clients/{id}/trigger-backup` · `/cancel-queue` | Fila sequencial de backup do Cliente |
| POST/DELETE | `/api/v1/clients/{id}/machines/{machine_id}` | Vincular (herda a agenda) / remover máquina do Cliente (409 com fila ativa) |
| PUT | `/api/v1/clients/{id}/queue-order` | Ordem da fila `{machine_ids:[...]}` (arrastar e soltar; 409 com fila ativa) |
| GET | `/api/v1/clients/{id}/runs` | Rodadas de backup do Cliente (1 e-mail por rodada) |
| GET | `/api/v1/clients/{id}/runs/{run_id}/download` | ZIP unificado da rodada (uma pasta por máquina) |
| POST | `/api/v1/clients/{id}/runs/{run_id}/resend-email` | Reenviar e-mail da rodada (409 se aberta) |
| GET | `/api/v1/clients/{id}/download-latest` | ZIP unificado do último backup do Cliente |
| GET | `/api/v1/clients/{id}/relatorio-pdf` | Relatório geral do Cliente/Setor em PDF, para qualquer papel: resumo (máquinas online, câmeras, ONUs e ramais online, problemas de cada equipamento), a situação atual com o tempo de cada item (desde 29/12/2026) e depois a lista completa de cada NVR/DIGIFORT/DEFENSE, OLT, PABX e ANTENA ativo, como o PDF do equipamento. Gerado só quando pedido, com a última leitura guardada (não pede nada ao agente); no máximo 2 ao mesmo tempo (429 além disso). Usuário restrito a algumas máquinas recebe só as dele |
| GET | `/api/v1/clients/relatorio-periodo?clientes=..&maquinas=..&periodo=7d` (ou `de`/`ate`) | Relatório de período em PDF, para qualquer papel, montado do histórico (`services/relatorio_periodo.py`; desde 17/12/2026, no lugar do relatório mensal da tela do Cliente). `clientes` (Cliente/Setor inteiro: todas as máquinas que o usuário vê nele) e `maquinas` (avulsas) se repetem na URL; um PDF só. Desde 29/12/2026 começa pela situação atual de todos os equipamentos (`services/situacao_atual.py`: ONUs offline, sem energia, com fibra desconectada, sinal crítico e em atenção; câmeras, HDs, ramais, troncos, antenas e centrais; cada item com há quanto tempo, até 300 por situação) e deixa o histórico para o final: disponibilidade de cada máquina, ocorrências do período e equipamentos com problema (piores itens), mais CPU/RAM/disco do servidor. O mesmo PDF vai anexado no e-mail diário das 7h. Período como no Histórico da máquina (`24h`, `7d`, `30d`, `90d`, `1a` ou datas de Brasília). Nada escolhido, mais de 500 itens ou datas invertidas = 400; Cliente/máquina fora do escopo = 404. Divide com o relatório geral o limite de 2 ao mesmo tempo (429). Grupo de operação `relatorios` bloqueado para a conta = 403 (conferido dentro da função, vale também pelo MCP; desde 23/12/2026). Botão "Relatório" na Visão Geral (desde 23/12/2026; antes na aba Clientes/Setores), que some com o grupo bloqueado. Declarada antes de `/{id}` no router |
| GET | `/api/v1/glpi/status` | Integração com o GLPI configurada? `{configurado, url}` (glpi.py; esta e as três abaixo são só da equipe da plataforma: super admin ou usuário da conta da plataforma, senão 403) |
| GET | `/api/v1/glpi/entidades?busca=` | Entidades do GLPI `[{id, nome, nome_completo}]` para vincular a um Cliente (503 sem configuração, 502 se o GLPI falhar) |
| PUT | `/api/v1/clients/{id}/glpi-entidade` | Liga o Cliente a uma entidade do GLPI `{entidade_id}` (null desfaz); grava o id e o nome completo |
| GET | `/api/v1/glpi/categorias` | Categorias de chamado `[{id, nome}]` (sem permissão no GLPI para a lista, usa as dos últimos chamados) |
| GET | `/api/v1/clients/{id}/chamados/sugestao?machine_id=` | Chamado manual no padrão do automático: título `<Cliente> POP`, `urgencia` 3, `categoria_id` (Manutenção, se achada no GLPI), `atribuir_a` (controller) e `cameras_offline` `[{camera_id, maquina, equipamento, camera, offline_ha, tem_referencia}]`. Com câmera offline, a `descricao` segue o texto do automático (lista das offline e a seção de câmeras do e-mail, sem traços); sem, lista os problemas atuais do Cliente (ou só da máquina dele). Mais a entidade ligada |
| GET | `/api/v1/clients/{id}/chamados/referencias?machine_id=` | Câmeras do Cliente (máquinas que o usuário vê) com imagem de referência, para anexar ao chamado (sem as imagens) |
| GET | `/api/v1/clients/{id}/chamados/referencias/{camera_id}/miniatura` | Prévia JPEG (até 480 px) da imagem de referência; 404 se a câmera não for do Cliente ou não tiver referência |
| POST | `/api/v1/clients/{id}/chamados` | Abre chamado no GLPI na entidade ligada (cabeçalho `GLPI-Entity`): `{titulo, descricao, tipo: INCIDENTE\|REQUISICAO, urgencia 1-5, categoria_id?, machine_id?, referencias: [camera_id], imagens: [{nome, image_base64}], atribuir_controller}` → 201 `{id, link}`; 409 sem entidade, 400 se a máquina não é do Cliente, 404 se uma referência não é do Cliente, 422 com imagem inválida ou mais de 12 imagens. As imagens vão no corpo do chamado (a API v2 do GLPI não recebe arquivo); acima de 1,5 MB são reduzidas para JPEG. Urgência 3 leva impacto e prioridade 3; `atribuir_controller` atribui como o automático; com `machine_id`, registra na Auditoria da máquina |
| GET | `/api/v1/clients/{id}/chamados/{chamado_id}` | Conteúdo do chamado: dados, `descricao` e `linha_do_tempo` (ACOMPANHAMENTO, TAREFA, SOLUCAO, VALIDACAO, ANEXO; autor, data, `privado`, texto) do mais antigo ao mais novo. O HTML do GLPI chega como texto simples. 404 se o chamado não for da entidade ligada ao Cliente |
| GET | `/api/v1/clients/{id}/chamados/{chamado_id}/anexos/{documento_id}` | Baixa um anexo do chamado (sempre `application/octet-stream` + `attachment`; até 50 MB); 404 se o anexo não for daquele chamado |
| GET | `/api/v1/glpi/tecnicos` | Técnicos da Trilan no GLPI (usuários ativos da categoria "Interno" com e-mail; cache de 10 min): `{tecnicos: [{id, nome, login}], meu_id}`; `meu_id` = técnico com o e-mail de quem está logado (ou a mesma parte antes do @) |
| POST | `/api/v1/clients/{id}/chamados/{chamado_id}/horas` | Registra horas no chamado: cria uma tarefa feita (`state` 2) com `duration` = `minutos`×60, `user_tech` = `tecnico_id` e o texto + "Registrado pelo painel ... por <usuário>". Corpo `{descricao, minutos (1–1440), tecnico_id, data?, privado?}`; `data` = hora de Brasília sem fuso (vai ao GLPI com -03:00; vazio = agora). 404 se o chamado não for do Cliente, 409 se fechado, 400 se o técnico não estiver na lista. A `linha_do_tempo` passa a trazer `duracao_s` e `tecnico` nas tarefas |
| GET | `/api/v1/clients/{id}/chamados?limite=50&so_abertos=false` | Chamados do GLPI da entidade ligada, do mais novo ao mais antigo (datas em UTC sem fuso; `link` abre o chamado no GLPI); sem vínculo, lista vazia |
| GET | `/api/v1/clients/{id}/glpi-automatico?atualizar=false` | Chamados automáticos do Cliente: `{ativo, desde, janela_dias, minimo_chamados, tipos: [{tipo: CAMERA, rotulo, modo, quantidade, abre, ultimo}], historico_erro, recentes, backup_ativo, backup_desde, backup_ultimo_em, backup_ultimo_id, backup_ultimo_link}`. `quantidade` = chamados de câmera feitos pela equipe na entidade nos últimos 180 dias (título/categoria com palavras do tipo; os ids em `glpi_auto_chamados` não contam); `abre` = um alerta novo viraria chamado; `ultimo` = chamado de câmera mais recente feito pela equipe. Histórico em cache de 30 min (`atualizar=true` relê). GLPI fora do ar = `historico_erro`, o resto vem |
| PUT | `/api/v1/clients/{id}/glpi-automatico` | `{ativo, tipos: {CAMERA: HISTORICO\|SEMPRE\|NUNCA}, backup_ativo?}`; 409 se ligar sem entidade; ligar grava o `..._desde` = agora. A tarefa de notificações (10 min) faz o resto. Todo chamado: título `<Cliente> POP`, urgência/impacto/prioridade 3 (média), atribuído a `controller` (grupo, senão usuário com esse login), categoria `Manutenção` (pelo nome). Câmera offline: máx. 10 por rodada; imagem de referência da câmera no texto (data URI: a API v2 não tem upload); mesmo equipamento com chamado aberto (da automação, ou manual com o nome do equipamento no título) vira acompanhamento; câmera que volta escreve "Problema normalizado" (não soluciona). Backup: primeira rodada OK depois de 7 dias do último registro abre uma requisição com o resumo e as câmeras offline (imagens de até 6); sem câmera offline já sai solucionado. Cada ação fica nos Eventos da máquina como "GLPI automático" |
| GET/PUT | `/api/v1/visao-geral/dashboard` | Visão Geral do usuário conectado (layout e versão; 409 em conflito); o super admin numa conta de cliente lê e grava o padrão da conta (`padrao_da_conta`, `editando_padrao_da_conta` na resposta). PUT: 403 para usuário com `pode_personalizar` desligado (desde 22/12/2026) |
| POST | `/api/v1/visao-geral/dashboard/restore-default` | Volta a Visão Geral ao padrão da conta (ou ao geral; o super admin, no padrão da conta, ao geral). 403 com `pode_personalizar` desligado |
| GET/POST | `/api/v1/visao-geral/dashboard/data`, `/preview` | Dados dos widgets (salvos ou em rascunho), no escopo do usuário |
| GET | `/api/v1/visao-geral/dashboard/opcoes` | Clientes, máquinas e equipamentos para configurar widgets |
| GET | `/api/v1/visao-geral/dashboard/usuarios-da-conta` | **Só o super admin, numa conta de cliente** (desde 22/12/2026): usuários da conta com `personalizada` (tem Visão Geral própria, então não vê o padrão da conta); 400 fora de uma conta de cliente |
| POST | `/api/v1/visao-geral/dashboard/aplicar-padrao` | **Só o super admin, numa conta de cliente**: `{"usuarios": [ids]}` apaga a Visão Geral própria desses usuários (os de outra conta são ignorados), que passam a ver o padrão da conta; devolve `aplicados`; 409 se a conta ainda não tem padrão salvo. Botão "Aplicar aos usuários" na Visão Geral |
| GET | `/api/v1/visao-geral/pontos-atencao` | Pontos de atenção de cada equipamento ativo, por máquina do escopo (dados guardados, sem leitura na hora; sem IP nem senha): `destaque` (ex.: "14/16 câmeras online"), último backup, teste de conexão e `problemas` (os mesmos textos de `/consultas/visao-geral`). Usado pelo box "uma por linha" ao expandir |
| GET | `/api/v1/dashboards/widgets` | Catálogo dos tipos de widget (rótulo, tamanho padrão, schema da config). O tipo `secao` (desde 22/12/2026; `config.secoes` = ids, vazio = todas as do escopo, desde 28/12/2026, e o antigo `config.secao` ainda é aceito; `config.mostrar` = `problemas`, o padrão, ou `todos`) mostra as seções dos Clientes/Setores, cada uma com: no topo quantos de cada estado (`por_estado`; nas seções só de ONUs também `fora_do_ar`, tudo o que não está online) e a lista dos objetos com estado, problemas primeiro (no padrão, só os em atenção ou com problema; `ocultos` = quantos ficaram de fora). ONU online com sinal ruim tem estado "Sinal crítico" e `destaque` = `sinal` (roxo, `--sinal`), vem depois das fora do ar e não entra no `fora_do_ar`; com sinal em atenção, estado "Sinal em atenção"; o sinal da ONU, aqui e no tipo `status_olt`, é o medido na ONU (`sinal_onu_dbm`, desde 30/12/2026; se ela não o informou, o da OLT, marcado "na OLT"/`sinal_na_olt`), enquanto avisos, e-mail de saúde e consultas usam a classificação do agente (na FiberHome, o sinal na OLT); cada nome leva à janela do objeto na tela da máquina (`?equipamento=&abrir=&busca=&olt=` ou `?galeria=&canal=&camera=`; sem link no link público). As opções (`/opcoes`) trazem `secoes` |
| GET/PUT | `/api/v1/clients/{id}/dashboard` | Ler (cria o padrão) / salvar o layout `{layout, version}` (409 = versão antiga; 422 = layout ou referência inválida) |
| POST | `/api/v1/clients/{id}/dashboard/restore-default` · `/preview` | Restaurar o layout padrão / dados de um rascunho sem gravar |
| GET | `/api/v1/clients/{id}/dashboard/data` · `/opcoes` | Dados dos widgets do layout salvo / máquinas e equipamentos do cliente para configurar |
| POST/PUT/DELETE | `/api/v1/clients/{id}/dashboard/share` | Gerar/regenerar o link (token devolvido uma vez) / ativar, validade, permissão de edição / revogar |
| GET | `/api/v1/public/dashboard` · `/data` | Dashboard e dados pelo link (`X-Dashboard-Token`; 404 genérico, 429 por limite) |
| GET/POST/PUT | `/api/v1/public/dashboard/opcoes` · `/preview` · `/layout` | Só com permissão de edição do link (403 sem ela) |
| GET | `/api/v1/backups` | Listar backups (paginado; filtros `machine_id`, `customer_id`) |
| GET | `/api/v1/backups/{id}` | Detalhar um backup |
| GET | `/api/v1/backups/{id}/download` | Download de ZIP (admin) |
| GET | `/api/v1/backups/public-download/{id}` | Download público por link de e-mail (sem auth; ver riscos abertos) |
| GET | `/api/v1/backups/public-run-download/{run_id}` | ZIP unificado da rodada pelo link do e-mail do Cliente (mesmo modelo do public-download) |
| POST | `/api/v1/backups/{id}/resend-email` | Reenviar e-mail do backup |
| GET/PUT | `/api/v1/settings` | **(plataforma)** Configuracoes do sistema. Desde 21/12/2026 também o login padrão da API da UNM2000: `unm2000_api_usuario` (padrão `Admin`) e `unm2000_api_senha` (Setting cifrada; o GET só devolve `unm2000_api_senha_definida`; em branco mantém) |
| POST | `/api/v1/admin/storage/reorganizar` | **(plataforma)** Move as pastas de backup para a estrutura Cliente > Maquina (admin; `aplicar=false` so simula, `true` executa; caminhos relativos ao armazenamento) |
| POST | `/api/v1/admin/agent-version` | Registrar nova versao OTA (JWT do admin ou `X-Publish-Token`; ver REGRA-003) |
| GET | `/api/v1/admin/agent-version` | Listar versoes OTA |
| PUT | `/api/v1/admin/agent-version/{id}/toggle` | Ativar/desativar versao |
| PUT | `/api/v1/admin/agent-version/{id}` | Editar versao |
| DELETE | `/api/v1/admin/agent-version/{id}` | Deletar versao |
| GET | `/api/v1/stats` | Estatisticas da Visão Geral: dia de Brasília (OK, parciais, erros), máquinas online e `sem_backup` (sem backup desde o último horário agendado, 2 h de folga; `services/agenda.py`) |
| GET | `/api/v1/consultas/pabx` | PABX monitorados do escopo (`cliente`, `machine_id`, `equipamento_id`, `situacao` PROBLEMAS/TODOS/OFFLINE/ONLINE para ramais e troncos, `busca`, `limite`). Com `atualizar=true` (padrão) pede ao agente a leitura na hora (pedido do "Testar conexão" com `leitura_status`, sem novo login) e espera até 45 s; leitura com menos de 20 s vale como de agora. Devolve `lido_agora`, `dados_de`, `aviso`, Asterisk, resumo, problemas, ramais/troncos (com `offline_ha_min` e `avisa`), registros, filas e saúde (`services/consultas_pabx.py`). Feita para o MCP (`consultar_pabx`) |
| GET | `/api/v1/consultas/onus` | ONUs das OLTs do escopo (`cliente`, `machine_id`, `equipamento_id`, `situacao` TODAS/PROBLEMAS/ONLINE/OFFLINE/SEM_ENERGIA/FALHA/SINAL_RUIM, `busca`, `limite`). Lista recebida há menos de 45 s, sem erro, vale como leitura de agora (`lido_agora=true`, `lido_ha_s`), sem novo pedido ao agente. Com `atualizar=true` (padrão) cria o pedido do "Testar conexão" para cada OLT de máquina online e espera até 45 s a leitura nova (`services/consultas_onus.py`); sem leitura a tempo (offline, perfil LEITURA, OLT sem resposta) devolve a lista guardada com `aviso` e `dados_de`. Feita para o MCP (`consultar_onus`) |
| GET | `/api/v1/notificacoes` | Notificações da conta (licença UNM2000 vencendo, backup com falha, agente offline, disco do servidor `DISCO_SERVIDOR`: um alerta por disco físico com SMART em atenção/crítico, `referencia` = nº de série, e-mail ao abrir e um por dia, não muda com máquina sem ping ou leitura com mais de 90 min; e um alerta com `referencia` = `eventos-windows` quando o Windows registrou erro grave de disco/NTFS nas últimas 24 h; PABX: `PABX` com `referencia` `FALHA`, `ASTERISK`, `DISCO`, `RELOGIO`, `TRONCO:<peer>` ou `REGISTRO:<servidor>`, e `PABX_RAMAL` com `referencia` = ramal, offline há mais de 10 min e já visto online desde o início do monitoramento (`ultimo_online`), vários num e-mail só; leitura com mais de 20 min não abre nem fecha); `apenas_abertas=false` traz também as resolvidas; isolada por conta (REGRA-010). **Desde 16/12/2026** as notificações são recalculadas a cada 15 min (e na hora, quando o agente manda o status de OLT, PABX, antenas ou alarmes) e os e-mails não saem mais um a um: cada aviso que "envia e-mail" vai para a fila `notificacoes_email_fila` e, uma vez por dia às 7h de Brasília (10h UTC), cada destinatário recebe **um e-mail só** com os avisos dele (filtro de tipo e máquina de `destinatarios_notificacao`); o que entra depois das 7h vai no dia seguinte (`services/notificacoes.enviar_resumo_diario`). Se o SMTP recusar, o e-mail é tentado de novo 1 hora depois, até 3 tentativas no total (`notificacoes_email_reenvio`). **Desde 17/12/2026** o e-mail diário leva em anexo o relatório das últimas 24 h em PDF (o mesmo do botão Relatório da aba Clientes/Setores; `services/relatorio_periodo.py`), com as máquinas ativas que cada pessoa vê (contato da conta, ADMIN e usuário sem máquinas marcadas: todas; os demais, só as liberadas), e sai **todo dia**, mesmo sem avisos, para quem recebe as notificações por e-mail (o contato da conta e os usuários com `notif_email`). Quem recebe os mesmos avisos e as mesmas máquinas vai no mesmo e-mail. Conta vencida ou suspensa não recebe o relatório (os avisos continuam). A Setting `notificacoes_relatorio_diario` guarda o último horário das 7h atendido; sem ela (primeira rodada depois da publicação), só marca o horário e o primeiro relatório sai no dia seguinte. **Desde 21/12/2026** cada notificação de equipamento vem com `machine_id` (a máquina do equipamento, que esses alertas guardam só como `nvr_id`) e `camera_canal` (canal da câmera na Galeria, em `CAMERA_OFFLINE`), para o clique no painel levar ao equipamento |
| GET/PUT | `/api/v1/notificacoes/minhas` | O que o PRÓPRIO usuário recebe por e-mail (`notif_email`, `notif_tipos`; null = todos). PUT: ADMIN e VISUALIZADOR (`get_contexto_visualizador`); lista vazia de tipos = 422; admin da plataforma (sem conta) = 400 |
| GET | `/api/v1/notificacoes/tipos-disponiveis` | `{todos, tipos}`: tipos de notificação que a conta pode usar, pelas máquinas e equipamentos ativos cadastrados (`services/notificacoes.tipos_disponiveis`): máquina -> `BACKUP_FALHOU` e `AGENTE_OFFLINE`; máquina Windows -> `DISCO_SERVIDOR`; NVR/DIGIFORT/DEFENSE -> `CAMERA_OFFLINE`; OLT -> `ONU_OFFLINE` e `SINAL_OPTICO` (e `LICENCA_UNM2000` se o fabricante for UNM2000 ou não estiver informado); DEFENSE -> `ALARME`; ANTENA -> `ANTENA_OFFLINE`; PABX -> `PABX` e `PABX_RAMAL`; `PERSONALIZADA` sempre. A aba Notificações e "O que eu recebo por e-mail" só mostram estes (desde 17/12/2026). Super admin: todos (`todos: true`) |
| GET | `/api/v1/notificacoes/config` | Preferência (ativo/inativo) da conta para cada tipo (ausente = ativo) |
| PUT | `/api/v1/notificacoes/config/{tipo}` | Liga/desliga um tipo para a conta (ADMIN da conta ou super admin) |
| GET | `/api/v1/notificacoes/personalizadas` | Definições de notificação personalizada da conta (qualquer papel vê) |
| POST | `/api/v1/notificacoes/personalizadas` | Cria uma notificação personalizada (ADMIN da conta ou super admin): título/mensagem, canais (`enviar_email`, `mostrar_popup`) e frequência — `modo=RECORRENTE` (`intervalo_dias`) ou `modo=DATA` (`data_alvo` + `dias_antes`) |
| PUT/DELETE | `/api/v1/notificacoes/personalizadas/{id}` | Editar / apagar (ADMIN da conta ou super admin); apagar fecha o alerta aberto vinculado |
| GET | `/api/v1/notificacoes/cameras` | Equipamentos ativos com câmeras (NVR, DIGIFORT, DEFENSE), estado atual e `notificar_offline` (isolada por conta) |
| PUT | `/api/v1/notificacoes/cameras/{camera_id}` | Liga/desliga a notificação de offline de uma câmera (ADMIN da conta ou super admin) |
| GET | `/api/v1/notificacoes/alarmes` | DEFENSE ativos com as centrais de alarme do último status (conectada, disparo, partições desarmadas) e `notificar` (isolada por conta) |
| PUT | `/api/v1/notificacoes/alarmes/{nvr_id}/{central_id}` | Liga/desliga a notificação ALARME de uma central (`{"notificar": bool}`; ADMIN da conta ou super admin); já reavalia os alertas do equipamento |
| GET/POST/PUT/DELETE | `/api/v1/clients/{machine_id}/nvrs` · `/{nvr_id}` | **Legado** (`routers/nvrs.py`): ativo e com JWT **(plataforma)**, oculto do OpenAPI/Swagger (`include_in_schema=False`) e sem chamador no painel nem no agente. Aqui `{machine_id}` é o id da **Máquina**, embora o prefixo seja `/clients` (ADR-007); não colide com nenhuma rota do Cliente |
| GET | `/api/v1/consultas/visao-geral?cliente=` | Visão geral de um Cliente (id ou nome; nome ambíguo = 409 com as opções): percorre TODAS as máquinas e devolve totais (máquinas online, equipamentos por tipo, câmeras total/online/offline/gravando/sem gravação), a lista de problemas e o resumo de cada máquina e equipamento (`services/consultas.py`; feita para as IAs via MCP) Com `atualizar=true` (padrão) lê antes o online/offline das câmeras na hora (até 45 s; `leitura_na_hora`) |
| GET | `/api/v1/consultas/cameras` | Câmeras de todos os gravadores/VMS do escopo numa lista enxuta (sem histórico nem fotos); filtros `cliente`, `machine_id`, `equipamento_id`, `situacao` (`PROBLEMAS` padrão, `OFFLINE`, `SEM_GRAVACAO`, `ONLINE`, `TODAS`), `busca`, `limite` (1 a 5000, padrão 500); os totais contam todas as câmeras do escopo. Com `atualizar=true` (padrão) pede aos agentes (>= 1.1.79) o online/offline na hora, sem gravação, e espera até 45 s (`services/consultas_cameras_agora.py`; `leitura_na_hora`, `lido_agora`) |
| GET | `/api/v1/consultas/hardware` | Inventário de hardware das máquinas do escopo (`cliente`, `machine_id`, `busca`, `tipo_memoria` ex. DDR3, `memoria_ate_gb`): processador e geração, memória e pentes, placas de vídeo, placa-mãe, BIOS, sistema e discos físicos, com totais por tipo de memória, sistema e geração; máquina sem inventário vem com `sem_dados` (motivo). Usada pelo MCP (`consultar_hardware`) e pelo botão "Exportar inventário" da tela Máquinas (planilha .xlsx) |
| GET | `/api/v1/consultas/panorama` | Um resumo por Cliente da conta (máquinas, equipamentos por tipo, câmeras e problemas); `somente_com_problemas` |
| GET | `/api/v1/consultas/buscar?termo=` | Busca por nome/IP em Clientes, máquinas, equipamentos e câmeras (mín. 2 caracteres) |
| GET | `/api/v1/consultas/tipos-equipamento` | Glossário dos tipos de equipamento e regras de leitura dos dados (quais têm câmeras, OFFLINE × SEM_GRAVACAO: não gravou hoje; com `sem_gravacao_prolongada`, nada nos últimos 5 dias) |
| GET | `/api/v1/machines/{id}/historico` | Histórico da máquina: disponibilidade e quedas do agente, saúde do servidor, backups e equipamentos. `periodo` = `24h`, `7d` (padrão), `30d`, `90d`, `1a`, ou `de`/`ate` (dias de Brasília); isolada por conta e máquina liberada |
| GET | `/api/v1/machines/{id}/historico/ocorrencias` | Períodos fora do normal (`categoria`, `limite`) |
| GET | `/api/v1/machines/{id}/historico/equipamentos/{equipamento_id}` | Séries, ocorrências, itens com mais tempo de problema e ONUs do equipamento |
| GET | `/api/v1/machines/{id}/historico/equipamentos/{equipamento_id}/onu?chave=` | Sinal por dia e quedas de uma ONU |
| GET | `/api/health` | Health check |

### Contrato do Response `GET /api/v1/agent/update-check`

**Com update:**
```json
{
  "has_update": true,
  "version": "1.1.4",
  "url_service": "https://github.com/.../TrilanAgentService.exe",
  "url_tray": "https://github.com/.../TrilanAgentTray.exe",
  "sha256_service": "<64 chars hex lowercase>",
  "sha256_tray": "<64 chars hex lowercase>",
  "notes": "..."
}
```

**Sem update:** `{ "has_update": false }`

`url_tray` e `sha256_tray` sao **opcionais** — o agente deve tolerar `null`.

Desde 1.1.95 a resposta traz também `url_service_espelho` e `url_tray_espelho` (cópia na própria API, mesmo SHA-256;
`null` quando o endereço da API não é https). O agente >= 1.1.95 tenta a URL principal e, se o download falhar, a cópia.
`POST/PUT /api/v1/admin/agent-version` aceitam `url_service_win7`, `sha256_service_win7`, `url_tray_win7` e
`sha256_tray_win7` (build do Windows 7, `build.ps1 -Win7`; `publish_version.ps1 -UrlServiceWin7 -UrlTrayWin7`).

---

## 9. Agente Windows

### Arquivos Compilados

| Arquivo | Fonte | Responsabilidade |
|---|---|---|
| `TrilanAgentService.exe` | `service.py` | Windows Service — executa backups |
| `TrilanAgentTray.exe` | `tray.py` | Icone na bandeja — controle visual |

### Servico Windows

- **Nome:** `TrilanAgentNVR`
- **Display name:** `Trilan — Agente Backup`
- **Diretorio de instalacao:** `C:\Program Files (x86)\Trilan NVR Backup Agent\`
- **Diretorio de logs:** `C:\ProgramData\Trilan NVR Backup Agent\logs\servico.log` (cp1252, lido pela bandeja com `Get-Content`). Na inicializacao, acima de 10 MB vira `servico.1.log` (substitui o anterior); sem `RotatingFileHandler`, porque a bandeja mantem o arquivo aberto. No Log de Eventos do Windows so vao os erros e as marcas de inicio/parada do servico (agente >= 1.1.34)
- **Config file:** `agent.conf` (mesmo diretorio do exe)
- **Threads:** ping (15 s), presenca das cameras (5 min) e envio de logs (20 s) sao iniciadas uma unica vez por processo; o laco de resiliencia do `SvcDoRun` so reinicia o laco principal. O horario de backup recebido do servidor e validado (hora 0-23, minuto 0-59; invalido = erro no log e 02:00)
- **Presenca das cameras** (`src/application/presenca_cameras.py`, a cada 5 min, pulada com backup em andamento): NVR por `buscar_cameras` (so cameras com online True/False); DIGIFORT pelo ping ICMP em memoria; DEFENSE pela API do Defense IA (so handshake, login e arvore de dispositivos, com os mesmos nomes do backup; nao le mais o CSV). Equipamento NVR/DEFENSE sem resposta entra em espera crescente por (nome, ip): pula 5, 10, 20, 40 e depois 60 min a cada falha seguida (evita manter a conta ou o IP bloqueado no NVR com senha errada) e zera na primeira leitura com sucesso
- **Provisionamento de ONU** (`src/olt/provisionar_onu.py`, >= 1.2.2, recurso `provisionar_onu` no ping): recebe o `onu_task` (OLT, credenciais Telnet, comandos das duas familias de CLI montados pelo servidor e a lista `mascarar` com a senha PPPoE), faz o login como na leitura (`unm_telnet.abrir_sessao`), roda a lista da familia detectada um comando por vez e para no primeiro que a OLT recusar (`unknown command`, `error`, `fail`, `invalid`, `already exist`, `^`) ou que nao voltar ao prompt; devolve em `/agent/olt/onu/provisionamento-resultado`. A senha PPPoE nunca vai ao log (o resumo do ping so mostra equipamento, OLT, indice e modo). Windows e Linux (Mikrotik)
- **Reinício avulso da UNM2000** (`provisionar_onu.executar_reinicio`, >= 1.2.9, recurso `reiniciar_unm2000` no ping): `onu_task` com `acao` = `REINICIAR_UNM2000` só chama `unm_servico.reiniciar_unm2000` (sem Telnet nem nome) e responde se disparou; desde a 1.2.10 também sobe os serviços da UNM2000 que já estavam parados (não desativados); desde a 1.2.12, se o registro (UnmBus) não sobe, compara os IPs `-h` dos `Endpoints` do `--Ice.Config` dele com os IPs da máquina e, faltando algum, registra a provável causa (IP sumiu, placas sem link). Só Windows

### Formato de `agent.conf`

```ini
[server]
url = https://servidor.exemplo.com

[auth]
client_id = <uuid>
api_key = sk_trilan_<token>
```

### Comunicacao Inter-processo (Service <-> Tray)

O Tray dispara backup manual via Win32 Named Event:
- **Nome do evento:** `Global\TrilanAgentNVR_RunNow`
- O Service escuta com `win32event.WaitForMultipleObjects`

### NVR Factory — Ordem de Detecao de Tipo

Quando `config_extra.marca` está definida, ela decide primeiro: `Motorola` vai direto ao passo 6; `Hikvision` usa só a sonda Hikvision (passos 1 a 5); `Intelbras` usa o CGI Dahua (`src/nvr/intelbras/cameras.py`) e, se ele não achar câmeras, a sonda Hikvision (modelos antigos com ISAPI). Sem `marca`, vale a ordem abaixo. A telemetria de NVR `Intelbras` é lida por SNMP (`src/nvr/intelbras/`); a dos demais, por ISAPI.

**NVR fora do ar ou senha errada nunca sai como OK (agente >= 1.1.34):** Motorola com login falho → `DESCONHECIDO` (logou e não achou câmeras → `MOTOROLA` sem câmeras); Intelbras sem resposta HTTP 200 em nenhuma das consultas CGI (ChannelTitle e RemoteDevice) e sem câmeras pelo ISAPI → `DESCONHECIDO` (respondeu sem câmeras → `INTELBRAS` sem câmeras). `DESCONHECIDO` sem câmeras faz o `processar_nvr` devolver ERRO ("NVR INACESSIVEL ou falha no login") sem tentar telemetria nem planilha, e o relatório vai sem câmeras. **Relatório sem câmeras** (`[]` ou `null`) com status diferente de `OK` (ERRO, ou PARCIAL quando o NVR entrega a configuração e trava antes de listar as câmeras) = câmeras não lidas: o servidor mantém a lista anterior como `NAO_VERIFICADO` e não muda `gravacao_lida_em`. Só o relatório `OK` sem câmeras esvazia a lista.

**Gravação não verificada, o NVR parou de responder (agente >= 1.2.15):** no backup as buscas que falham são refeitas uma vez (`NOVAS_VERIFICACOES_BACKUP`; no "Atualizar" do painel, duas). O que sobrar é checado de novo 15 min, 1 h e 3 h depois do fim do backup, com o e-mail já enviado, uma busca por vez e só dos dias que faltaram (`src/application/reverificacao_gravacao.py`, Windows e Mikrotik; resultado em `/agent/cameras/gravacao`). NVR com ERRO no backup não entra.

**Estado online das câmeras Intelbras:** `GET /cgi-bin/LogicDeviceManager.cgi?action=getCameraState&uniqueChannels[0]=-1` (Digest), linhas `states[N].channel` (base 0) e `states[N].connectionState`: `Connected` = online, `Disconnected` = offline, outro valor, canal ausente ou erro = desconhecido (`None`; o `factory.py` usa as gravações e a presença não envia). Canal analógico (fallback ChannelTitle) = desconhecido. **Não validado em equipamento Intelbras real.**

```
1. buscar_cameras_nvr (Hikvision IP)
2. buscar_cameras_dvr (Hikvision Analogico)
3. Se ambos -> NVR Hibrido (mescla os dois dicionarios) -> tipo "NVR"
4. Se so NVR -> tipo "NVR"
5. Se so DVR -> tipo "DVR"
6. buscar_cameras_motorola -> tipo "MOTOROLA"
7. Nenhum -> tipo "DESCONHECIDO"
```

---

## 10. Sistema OTA (Over The Air Update)

### Fluxo Completo

1. Admin faz build dos novos `.exe` localmente via PyInstaller
2. Admin sobe os `.exe` para GitHub Releases
3. Admin copia SHA-256 e URLs e cadastra no Dashboard (Settings -> Gerenciador OTA)
4. Agentes detectam nova versao na proxima verificacao (a cada hora)
5. Agente baixa `TrilanAgentService.exe` (obrigatorio) e `TrilanAgentTray.exe` (opcional)
6. Agente valida SHA-256
7. Agente executa `.bat` detached que para o servico, mata o Tray (se houver update de Tray), substitui os `.exe` e reinicia

### Campos OTA

| Campo | Obrigatorio | Notas |
|---|---|---|
| `url_service` | Sim | URL do TrilanAgentService.exe |
| `sha256_service` | Sim | Hash SHA-256 em lowercase |
| `url_tray` | Nao | Se null, o Tray nao e atualizado |
| `sha256_tray` | Nao | Obrigatorio se url_tray for preenchido |
| `url_linux` | Nao | `TrilanAgentLinux.tar.gz` (código do agente Linux/Mikrotik, >= 1.1.52). Sem ele o agente Linux não recebe a versão |
| `sha256_linux` | Nao | Obrigatorio se url_linux for preenchido |

### OTA do agente Linux (Mikrotik, >= 1.1.52)

O container roda `launcher_linux.py` (só na imagem), que sobe o `service_linux.py` da pasta da OTA
(`/app/data/code/atual`) quando ela é mais nova que a imagem, ou o da imagem. O agente consulta
`update-check?plataforma=linux` 2 min após subir e depois a cada hora, baixa o pacote, confere SHA-256, recusa
caminho absoluto/`..`/links, confere que a versão do pacote é a oferecida, que o `requirements-linux.txt` é igual ao da
imagem (biblioteca nova exige imagem nova) e a sintaxe; troca `atual` -> `anterior`, `novo` -> `atual`, grava
`pendente` e encerra. O launcher sobe o código novo; o 1º ping bem-sucedido apaga `pendente`. Versão que cai 3 vezes
(ou não pinga em 10 min) é desfeita para a anterior (ou a imagem) e fica bloqueada 24 h (`falhou`). O "Reiniciar
agente" do painel passa a funcionar (o launcher religa o processo). Detalhes em `agent/README_MIKROTIK.md`.

### Compatibilidade de Versoes

- Agentes `<=1.0.5`: so atualizam o Service (sem suporte a Tray OTA)
- Agentes `>=1.0.6`: suportam atualizacao de ambos via OTA

---

## 11. Infraestrutura e Deploy

### Producao (Dokploy) — verificado no painel em 09/11/2026

A produção **não** usa `server/docker-compose.yml`. No Dokploy, o projeto "Sistema de Backup" (ambiente `production`) tem:

| Serviço | Tipo no Dokploy | Origem | Build | Observações |
|---|---|---|---|---|
| Backend | Application | Git `https://github.com/isaqueschaffer/backup-automation.git`, ramo `producao`, caminho `/server/api` (desde 25/11/2026; antes GitHub App em `projetoswmfa/trilan-backup-automation`, ramo `isaque`) | Dockerfile (desde 18/12/2026; antes Railpack) | Deploy automático pelo GitHub Actions (job "Deploy no Dokploy" do `.github/workflows/ci.yml`) depois do CI verde num push em `producao` (desde 09/12/2026). Variáveis na aba Environment do Application (`DATABASE_URL`, `SECRET_KEY`, `FERNET_KEY`, `ADMIN_PASSWORD`...). Bind mount `/opt/trilan/backups` -> `/data/backups`. Sem healthcheck (tentativa de 18/12/2026 desfeita; ver changelog) |
| Frontend | Application | mesma origem e ramo, caminho `/server/dashboard` | Dockerfile (nginx; desde 18/12/2026) | Deploy automático pelo CI quando `server/dashboard` muda. `VITE_API_URL` em Environment e em Build-time Arguments. |
| Banco | Postgres do Dokploy | — | — | O `DATABASE_URL` do Backend aponta para ele pelo nome interno (`appName` do serviço) |

- **Deploy (desde 09/12/2026):** todo push em `producao` roda o CI e, verde, o job "Deploy no Dokploy" faz pela API do Dokploy o deploy do Backend e depois o do Frontend (segredo `DOKPLOY_API_KEY` no ambiente `producao` do GitHub, variáveis `DOKPLOY_BACKEND_ID`/`DOKPLOY_FRONTEND_ID`). O dono usa `./server/deploy_producao.ps1` (push `isaque` -> `producao` e espera o deploy; `-DeployDireto` dispara pela API). O ruleset `producao-pr-com-ci` exige, de quem não é admin, PR com os 4 checks do CI verdes e ramo em dia; a Helena publica assim (`docs/PUBLICAR_NA_PRODUCAO.md`).
- **Serviço novo:** precisa ser criado no Dokploy como Application (variáveis, volume e endereço interno configurados lá); alterar o compose não tem efeito em produção. O nome interno de um serviço, usado por outro, é o `appName` dele.
- **WhatsApp:** retirado em 10/11/2026 (solução arquivada em `archive/whatsapp/README.md`). O Application "WhatsApp" do Dokploy e as variáveis `WHATSAPP_*` do Backend foram removidos (ver o changelog de 10/11/2026).

### Branches Git

| Branch | Repositorio | Proposito |
|---|---|---|
| `isaque` | `projetoswmfa/trilan-backup-automation` (privado) | Ramo de trabalho do dono e portao de merge; so o dono faz merge aqui (nao dispara deploy desde 25/11/2026) |
| `producao` | `isaqueschaffer/backup-automation` (publico) | **Producao**: o que o Dokploy poe no ar (deploy automatico apos o CI); o dono atualiza pelo `server/deploy_producao.ps1`, a Helena por PR com CI verde |
| `integracao-equipamentos` | `isaqueschaffer/backup-automation` (publico) | Colaboradores e testadores; sem acesso direto a `isaque`; recebe o espelho do push duplo |
| `helena` | `isaqueschaffer/backup-automation` (publico) | Colaboradora; sem acesso a `isaque`; publica na producao por PR `helena` -> `producao` com CI verde (desde 09/12/2026) |

### Regra de Push Duplo

Todo commit deve ser propagado para AMBOS os repositorios:
```bash
git push origin isaque
git push https://github.com/isaqueschaffer/backup-automation.git isaque:integracao-equipamentos
```

**Excecao:** Branches de features externas (ex: `helena`) NAO devem ir para `integracao-equipamentos` sem auditoria de merge.

Para ir ao ar, depois do push duplo: `./server/deploy_producao.ps1` (faz o terceiro push, `isaque:producao`, e espera o deploy automatico; recusa se a `producao` tiver commits da Helena fora do `isaque`: `git merge isaque_repo/producao` antes).

### Auditoria de merge de ramos de colaboradores

O merge de `helena` ou `integracao-equipamentos` em `isaque` (e o de `producao` de volta em `isaque`, quando a Helena publicou) passa por esta auditoria; o PR da Helena em `producao` passa pela auditoria automatica do CI. Antes de concluir:
1. Ver o que entra (`git log isaque..<ramo>`, `git diff --stat isaque...<ramo>`).
2. Revisar os arquivos sensiveis: `server/docker-compose*.yml` (nao regem a producao, mas manter coerentes; local em `7001:7001`), `server/nginx/nginx.conf`, `server/api/models.py`, migracoes do `server/api/main.py`, `requirements*.txt`, `agent/build.ps1`, `agent/installer.iss`, `.env*`, arquivos novos na raiz e binarios.
3. Procurar data com fuso nas linhas adicionadas (REGRA-001): `git diff isaque...<ramo> | grep -nE '^\+.*(datetime\.now|timezone)'`.
4. Procurar segredos nas linhas adicionadas.
5. Registrar na secao 16 o que foi incorporado e o que foi bloqueado.

Historico: o merge de 06/10 (`538600f`) levou datas com fuso (ADR-006), compose `7005`/`pg_data_local` e arquivos soltos; o compose voltou em 13/10 (`7ec3cc4`) sem auditoria registrada (IC-015). Obs. (09/11/2026): a producao nao le esse compose, entao a troca de volume nunca afetou o banco de producao.

---

## 12. Variáveis de Ambiente

### Obrigatórias

| Variavel | Descricao |
|---|---|
| `DATABASE_URL` | URL de conexao PostgreSQL |
| `SECRET_KEY` | Assinatura JWT (32 bytes hex) |
| `FERNET_KEY` | Criptografia Fernet atual (base64 32 bytes); ver a rotacao em REGRA-004 |
| `ADMIN_PASSWORD` | Senha do painel admin |
| `POSTGRES_DB` | Nome do banco |
| `POSTGRES_USER` | Usuario do banco |
| `POSTGRES_PASSWORD` | Senha do banco |

### Opcionais

| Variavel | Padrao | Descricao |
|---|---|---|
| `ACCESS_TOKEN_EXPIRE_HOURS` | `8` | Expiracao do JWT |
| `CORS_ORIGINS` | `""` | Origens permitidas (separadas por virgula) |
| `BACKUP_STORAGE_PATH` | `/data/backups` | Raiz do armazenamento de ZIPs: `<CLIENTE>_<uuid>/<MAQUINA>_<uuid>/` (maquina sem Cliente em `_sem_cliente/`; `lixeira/` para maquinas excluidas). Ver o changelog de 23/10/2026 |
| `FERNET_KEYS_ANTIGAS` | `""` | Chaves Fernet aposentadas, separadas por virgula: so decifram o que foi gravado com elas (rotacao da `FERNET_KEY`, REGRA-004) |
| `PUBLIC_URL` | None | URL publica do servidor |
| `SMTP_SERVER` | None | Servidor SMTP |
| `SMTP_PORT` | `587` | Porta SMTP |
| `SMTP_EMAIL` | None | E-mail remetente |
| `SMTP_PASSWORD` | None | Senha do e-mail |
| `RESEND_API_KEY` | None (desligado) | Chave da API do Resend. Definida, todo e-mail (relatórios, alertas, avisos de conta) sai pelo Resend (`POST https://api.resend.com/emails`) e o SMTP vira reserva, usado só se o Resend falhar. A tela de Configurações mostra quando está ativo; a chave nunca é devolvida pela API |
| `RESEND_FROM` | None | Remetente do Resend, ex. `Trilan Backups <backups@dominio.com.br>` (domínio verificado no Resend). Vazio = usa o e-mail remetente do SMTP |
| `PAINEL_URL` | `https://backups.suportetrilan.com.br` | Endereço do painel citado no e-mail da senha provisória |
| `PUBLISH_TOKEN` | `""` (desativado) | Token só para registrar versões do agente (`POST /api/v1/admin/agent-version`), enviado em `X-Publish-Token`; não dá acesso ao painel (REGRA-003) |
| `GLPI_URL`, `GLPI_CLIENT_ID`, `GLPI_CLIENT_SECRET`, `GLPI_USUARIO`, `GLPI_SENHA` | `""` (desligada) | Integração com o GLPI (API v2, OAuth2 grant `password`): raiz do GLPI, cliente OAuth e o usuário GLPI com que o sistema consulta. Faltando qualquer uma, as rotas do GLPI respondem 503 |
| `MAX_UPLOAD_MB` | `1024` | Tamanho máximo do ZIP enviado pelo agente (413 acima) |
| `RUN_DEADLINE_HOURS` | `2` | Prazo da rodada de backup do Cliente, a partir do início (horas) |
| `RUN_MAX_HOURS` | `6` | Limite absoluto: passado o prazo, a rodada espera até este total as máquinas que ainda estão em backup (agente >= 1.1.8 informa `backup_em_andamento` no ping) |
| `RUN_UPLOAD_GRACE_SECONDS` | `90` | Espera após o último relatório antes de fechar a rodada (tempo para o ZIP chegar) |

`MAX_UPLOAD_MB` e `RUN_*` não estão no `.env.example` (usam o padrão acima).

---

## 13. Tipos de Equipamento Suportados

| Tipo | Valor em nvrs.tipo | Integracao | Protocolo |
|---|---|---|---|
| NVR IP (Hikvision) | NVR | src/nvr/hikvision/ | HTTP ISAPI |
| DVR Analogico (Hikvision) | NVR (o agente o detecta como `DVR`) | src/nvr/hikvision/ | HTTP ISAPI |
| NVR Hibrido (Hikvision) | NVR | src/nvr/factory.py | HTTP ISAPI |
| NVR Intelbras | NVR com `config_extra.marca = "Intelbras"` | src/nvr/intelbras/ (câmeras e estado online pelo CGI Dahua, gravações, planilha, telemetria) + src/nvr/hikvision/ (fallback ISAPI) | HTTP CGI Dahua, SNMPv2c (porta 161) e HTTP ISAPI |
| Motorola (NVMS-9000) | NVR com `config_extra.marca = "Motorola"` (o agente o detecta como `MOTOROLA`) | src/nvr/motorola/ + camera/rtsp_client.py | HTTP + RTSP (`chID=N`); imagem da noite via `queryChlRecLog` |
| OLT (Huawei, UNM2000, V-SOL) | OLT | src/olt/ (huawei_active, unm2000, vsol) | SSH Paramiko; UNM2000: cópia da pasta de exportação e, no backup manual (`manual` da bandeja ou `manual_dashboard` do painel/fila do Cliente), uma exportação nova pela API local antes de copiar (só com a opção antiga `exportar_no_manual`). Desde a 1.2.11, em qualquer backup, se o zip mais recente da pasta estiver antigo (`BACKUP_ANTIGO`), pede uma exportação pela API da UNM2000 (`config_extra.api_usuario`/`api_senha`; o servidor completa com o padrão das Configurações) e confere a pasta de novo; sem login ou com falha fica `BACKUP_ANTIGO`. Telnet das OLTs da UNM2000 sem usuário/senha/enable próprios: `GEPON` (`services/padroes_unm2000.py`) |
| ONU | ONU | — | — |
| PABX (Issabel) | PABX | src/pabx/ (issabel: backup; issabel_status: leitura) + src/application/status_pabx.py (server: services/pabx.py) | Interface web HTTPS: backup completo (apaga do PABX só o `.tar` que criou, depois de conferido) e, de 30 em 30 s (>= 1.1.86), consultas no menu "Asterisk CLI", painel do sistema, data/hora e backups |
| Mikrotik | MIKROTIK | src/mikrotik/routeros.py | SSH/SFTP |
| Antenas (Wi-Fi) | ANTENA | src/mikrotik/antenas.py + src/application/status_antena.py (server: services/antenas.py) | SSH no MikroTik (só leitura: vizinhos, ARP, DHCP, bridge) + ping ICMP do agente |
| Digifort | DIGIFORT | src/application/webhook_digifort.py (ping ICMP) + src/vms/digifort_gravacoes.py (tempo gravado pelos índices `.dix`) | Ping + leitura dos arquivos de gravação |
| Intelbras Defense | DEFENSE | src/vms/defense.py (+ src/application/webhook_defense.py, plano B) | API REST do Defense IA (HTTPS, porta `config_extra.porta_api`, padrão 4433): estado das câmeras e gravações no backup; só o estado (sem gravações e sem RTSP) na presença a cada 5 min. Gravação `COM_GRAVACAO` só se gravou hoje (como no NVR); sem dado da API = `NAO_VERIFICADO`. API sem resposta: estado pelo CSV do webhook (`config_extra.caminho_log_csv` ou o padrão), câmera sem informação = `ERRO_COMUNICACAO`. O webhook escuta só em `127.0.0.1:8181`. Arquivo de backup (`config_extra.pasta_origem`, padrão `bak\db_backup`): usa o mais recente de até 26 h; sem ele, roda o script do próprio Defense (`bin\db_backup_basic_data_job.bat`, banco `banco_backup`, padrão `oseadb`, até 30 min) e copia o arquivo novo (da pasta ou de `bak\db_backup_tmp`); se não gerar, ERRO com `motivo`. `disparar_backup=true` gera sempre um novo |
| HikCentral (VSM) | HIKCENTRAL | `HikCentralParser` (`src/backup/file_manager/parsers.py`) + `processar_hikcentral` (`backup_job.py`) | Backup pela pasta, como o UNM2000: `config_extra.pasta_origem` (local, SMB ou SFTP) com subpastas `VSM_V<versão>_BACKUP_<AAAAMMDDHHMMSS>_<n>`; copia a mais recente (pasta inteira, nome original), válida se for do dia ou das últimas 24 h. Sem câmeras no backup. Com `config_extra.ler_api` (>= 1.1.84), `src/vms/hikcentral_api.py` + `src/application/status_hikcentral.py` leem a cada 5 min alarmes, saúde, gravadores, câmeras offline, disponibilidade, licença e o backup próprio pela API interna do web client (só consultas) |
| Misto / Custom | MIXED | — | — |
| Câmera IP (Teste RTSP)| CAMERA | server/api/routers/equipamentos.py + agent.py (`/rtsp-result`), agent/src/camera/rtsp_client.py | RTSP (TCP) |

Os valores válidos de `nvrs.tipo` são os de `TIPOS_EQUIPAMENTO` (`server/api/schemas.py`): NVR, OLT, ONU, PABX, MIKROTIK, DIGIFORT, MIXED, DEFENSE, CAMERA, ANTENA e HIKCENTRAL (outro valor: 400). `DVR` e `MOTOROLA` são tipos detectados pelo agente em tempo de execução, nunca gravados em `nvrs.tipo`; a marca do NVR fica em `config_extra.marca` (Hikvision / Intelbras / Motorola).

---

## 14. Decisões Arquiteturais (ADRs)

### ADR-001 — Datetime Naive para Banco de Dados

**Data:** 2025 | **Status:** ATIVO E PROTEGIDO

**Decisao:** Usar `datetime.utcnow()` (naive) para todas as datas persistidas no banco.

**Motivo:** PostgreSQL `TIMESTAMP WITHOUT TIME ZONE` e incompativel com `datetime` aware.
A migracao para `TIMESTAMP WITH TIME ZONE` foi tentada, causou erros 500 em producao
(incompatibilidade com dados existentes e lock de banco no Dokploy), e foi revertida.

**Regra:** `datetime.utcnow()` e obrigatorio para insercoes. `datetime.now(timezone.utc)` so
permitido em contextos que nao persistem no banco (JWT em auth.py, comparacoes em memoria).

---

### ADR-002 — Tabela `nvrs` mantem o nome original

**Data:** 2025 | **Status:** ATIVO E PROTEGIDO

**Decisao:** Nao renomear `nvrs` para `equipamentos` no banco.

**Motivo:** Clientes em producao possuem dados na tabela. Migracao destrutiva = risco de perda de dados.

---

### ADR-003 — Migracoes Inline sem Alembic

**Data:** 2025 | **Status:** ATIVO E PROTEGIDO

**Decisao:** `ALTER TABLE` condicional no `main.py` ao inves de Alembic.

**Motivo:** Simplicidade operacional. Sem pipeline CI/CD que execute `alembic upgrade head` antes do deploy.

---

### ADR-004 — OTA via Batch Script Detached

**Data:** Outubro 2026 | **Status:** ATIVO

**Decisao:** Atualizacao OTA usa `.bat` rodando com `DETACHED_PROCESS` para substituir os proprios `.exe`.

**Motivo:** No Windows, um processo nao pode substituir seu proprio executavel enquanto esta rodando.

---

### ADR-005 — Versao 1.0.6 introduz OTA para o Tray

**Data:** 07/10/2026 | **Status:** ATIVO

**Decisao:** A partir da versao 1.0.6, o OTA suporta atualizacao opcional do `TrilanAgentTray.exe`.

**Campos novos:** `url_tray` e `sha256_tray` (ambos opcionais na API).

**Retrocompatibilidade:** Agentes `<=1.0.5` ignoram os novos campos silenciosamente.

---

### ADR-006 — Rollback do Merge com Branch `helena`

**Data:** 07/10/2026 | **Status:** HISTORICO

**Decisao:** Merge da branch `helena` revertido via `git reset --hard da6dc80`.

**Motivo:** A branch introduziu `datetime.now(timezone.utc)` causando erros 500 em producao
por incompatibilidade de tipo com o banco de dados existente.

**Licao:** Qualquer alteracao de tipo de coluna datetime e CRITICA e exige analise
de dados existentes, rollout gradual e plano de rollback.

### ADR-007 — Nomenclatura: Cliente (empresa) e Máquina (computador com agente)

**Data:** 13-14/10/2026 | **Status:** VIGENTE

**Decisao:** Cliente = empresa atendida (`Customer`, tabela `client_groups`, API `/api/v1/clients`, painel `/clientes`).
Máquina = computador com o agente (`Machine`, tabela `clients`, API `/api/v1/machines`, painel `/maquinas`).
Equipamento = NVR/OLT/etc. da máquina. Hierarquia Cliente → Máquinas → Equipamentos; máquina tem no máximo um cliente.
Tabelas e colunas do banco NÃO foram renomeadas (sem migração): o ORM mapeia `customer_id` → coluna `group_id` e
`machine_id` → coluna `client_id`. As rotas `/api/v1/agent/*`, os headers `X-Client-ID`/`X-API-Key` e o JSON trocado com
o agente não mudaram. Termos "Unidade" e "grupo" foram eliminados da interface.

**Regras:** máquina vinculada usa o horário do cliente (copiado ao vincular e quando o cliente muda o horário; PUT da
máquina com outro horário = 400). Vínculo e ordem da fila só pelas rotas do cliente. O painel antigo (`/units`,
`/clients`, `/clients/:id`) redireciona para as rotas novas.

**Licao:** Ao renomear rota, grep por todos os caminhos no dashboard, não só em `api/client.ts`.

---

### ADR-008 — Binários e artefatos não são versionados

**Data:** 13/10/2026 | **Status:** VIGENTE

**Decisao:** `agent/dist/` (EXEs), `__pycache__/`, dumps `*.sql`, `scratch_test/` e `.claude/` (exceto `.claude/skills/`, que é versionada) ficam fora do git. Os EXEs vão por upload
no OTA Manager (GitHub Release). Utilitários avulsos ficam em `tools/`; código legado em `archive/`.

**Motivo:** Os EXEs (~50 MB cada, várias versões) inflaram o histórico para ~150 MB e o clone do Dokploy levava minutos.
O histórico antigo ainda contém esses blobs e alguns segredos; reescrevê-lo (`git filter-repo` + force-push nos dois remotes)
é decisão pendente do dono.

---

### ADR-009 — Multi-contas: Integrador e Cliente final, com plano e validade

**Data:** 27/10/2026 | **Status:** VIGENTE

**Decisao:** o sistema atende várias **Contas** (tabela `contas`, inquilinos) de dois tipos: **Integrador** (tem Clientes, e cada Cliente tem Máquinas) e **Cliente final** (organiza as Máquinas em **Setores**). Setor e Cliente são a mesma tabela `client_groups` (fila, rodadas, e-mail único, dashboard e armazenamento iguais); só o rótulo muda no painel (`/auth/me` → `rotulos`). Hierarquia: Conta → Cliente/Setor → Máquina → Equipamento; `client_groups.conta_id` e `clients.conta_id` são NOT NULL (RESTRICT).

**Validade:** toda conta tem um plano (`planos`: nome + dias) e `expira_em` (UTC naive). A renovação é manual pela Trilan (super admin): nova validade = maior entre agora e a validade atual + dias do plano; cada renovação ou ajuste manual fica em `conta_renovacoes`. Status (`services/contas.py`): OK, AVISO (≤ 15 dias, faixa amarela no painel), CRITICO (≤ 3 dias, vermelha), VENCIDA, SUSPENSA (desativada pela Trilan) e VITALICIA (`expira_em` nulo, só a conta da plataforma). E-mail ao contato e aos ADMIN da conta a 7, 3 e 1 dia e no vencimento (`services/avisos_conta.py`, de hora em hora).

**Conta vencida ou suspensa (bloqueio imediato, decisão do dono):** painel somente leitura (403 em escrita), `/agent/config` sem equipamentos (o agente encerra o backup sem erro de rede), ping sem backup nem recuperação, `report`/upload 403 e link público do dashboard 404. Nada é apagado; ao renovar volta tudo na hora. O agente instalado não precisa de versão nova.

**Conta da plataforma:** "Trilan" (INTEGRADOR, sem validade; id em `settings.conta_plataforma_id`) recebeu todos os dados anteriores. O super admin sem conta escolhida fica nela (vê e cria só os itens dela; para ver outra conta escolhe no seletor); não pode ser suspensa nem ganhar validade.

**Fora do escopo (27/10/2026):** cobrança automática, limite de máquinas por plano, login para os clientes do integrador, exclusão de conta (só suspender) e RLS no Postgres (o isolamento é na aplicação, REGRA-010).

**Motivo:** vender o sistema a integradores e a clientes finais com prazo de uso, sem mexer no agente instalado e reaproveitando toda a lógica de Cliente.

---

## 15. Incompatibilidades Conhecidas

| ID | Componente | Incompatibilidade | Status |
|---|---|---|---|
| IC-001 | PostgreSQL + SQLAlchemy | datetime aware em coluna TIMESTAMP WITHOUT TIME ZONE | Contornado via REGRA-001 |
| IC-002 | PyInstaller + pystray | SyntaxWarning: return in a finally block | Inofensivo, warning apenas |
| IC-003 | PyInstaller + pycparser | pycparser.lextab e yacctab nao encontrados | Inofensivo, warning apenas |
| IC-004 | OTA Tray em agentes <=1.0.5 | Agentes antigos nao tem logica de download/substituicao do Tray | Conhecido e aceito |
| IC-005 | agent_update.py edit_version | PUT /api/v1/admin/agent-version/{id} nao aceitava url_tray e sha256_tray | Resolvido (schema `AgentVersionUpdate` inclui os campos; `Settings.tsx` usa `editAgentVersion` do `client.ts`) |
| IC-006 | Dashboard `/auth` + JWT | Token em `localStorage` (risco de XSS) | Aceito; mitigação futura: cookie httpOnly |
| IC-007 | `backups/public-download/{id}` | Link público sem expiração enviado por e-mail; o UUID é o único segredo | ABERTO — decisão do dono (token assinado com expiração) |
| IC-008 | OTA (`updater.py`) | Só integridade (SHA-256), sem assinatura do EXE; `https://` é exigido | ABERTO — decisão do dono (Authenticode ou allowlist de host) |
| IC-009 | `api_client.py` | `verify=False` em todas as chamadas ao servidor, inclusive o ping com a API key | ABERTO — decisão do dono |
| IC-010 | `pending_rtsp_tasks` | Estado em memória do processo: exige 1 worker uvicorn | Documentado; multi-worker pede Redis/tabela |
| IC-011 | Rotas `/clients` e `datetime.now(timezone.utc)` | `check_client_online`/`current_server_time` usam datetime aware, sem gravar no banco | Exceção documentada à REGRA-001 (nunca gravar) |
| IC-012 | Credencial padrão `navarro@123` | Ainda usada como fallback em `rtsp_client.py`, `equipamentos.py`, `schemas.py` e no dashboard | ABERTO — decisão do dono (muda o comportamento do teste RTSP) |
| IC-013 | Repositório `isaqueschaffer/backup-automation` (antes `trilan-nvr-backup-automation`; é o mesmo repositório) | É **público**, recebe pelo push duplo todo o código de produção e guarda todo o histórico, que a ADR-008 admite conter segredos. Reescrever o histórico (`git filter-repo` + force-push) não basta: quem já clonou ou baixou continua com os valores, então **os segredos expostos precisam ser trocados**. Inventário do histórico pendente | ABERTO — **CRÍTICA** — decisão do dono |
| IC-014 | `routers/dashboards.py` (geração do link, linha 226) | O link é `PUBLIC_URL` + `/d#<token>`, e `PUBLIC_URL` é a URL pública do servidor (usada nos links de e-mail). A API e o painel ficam em hosts diferentes (`server.` e `backups.suportetrilan.com.br`), então o link pode apontar para um host que não serve a página `/d` (não confirmado). A resposta também traz `caminho` (`/d#<token>`) | ABERTO — código não alterado |
| IC-015 | `server/docker-compose.yml` | O arquivo versionado traz `7005:7001` e o volume `pg_data_local`, valores da máquina de uma colaboradora que entraram no ramo `isaque` pelo merge `7ec3cc4` (13/10/2026) sem auditoria do compose, depois de rejeitados em 09/10 (ver changelog). A produção usa a porta 7001; o volume em uso no Dokploy precisa ser conferido. Risco: um deploy que siga o arquivo aponta o PostgreSQL para outro volume (banco vazio) | ABERTO — arquivo não alterado; confirmar no Dokploy antes de reverter |
| IC-016 | `server/nginx/nginx.conf` | Traz `error_log ... debug`, o `/health` e o `proxy_pass` direto (sem `upstream`) vindos do commit `f73fc38` de uma colaboradora (30/09/2026), que nenhuma auditoria reverteu. O binário padrão da imagem `nginx` não tem suporte a debug, então provavelmente é inócuo (não confirmado), mas é configuração de depuração em produção | ABERTO — baixa; arquivo não alterado |

---

## 16. Architecture Changelog

O histórico de mudanças fica em **[`docs/CHANGELOG.md`](docs/CHANGELOG.md)** (desde 26/11/2026; antes ficava aqui e era 60% deste arquivo). Toda mudança de arquitetura, banco, API, agente ou deploy ganha uma entrada nova no topo de lá.

## 17. Fluxo de Atualização de Versão (Release)

O passo a passo (versão nos três lugares, build, release, hashes, cadastro e reinício dos agentes) está no `CLAUDE.md`, seções "Publicação de versões do agente" e "Checklist de uma nova versão do agente". O `agent/build.ps1` confere sozinho se a versão bate nos três lugares.
