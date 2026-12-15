# Contatos com serviços de fora

Lista de todo serviço externo que o Trilan Integrations contata, para quê, quando, e se é opcional. Levantada em
14/12/2026 por leitura do código (busca por `http`, `requests`, `smtplib`, GLPI e URLs em `server/api`, `agent` e
`server/dashboard`). Resolve o item 2.7 do relatório de conformidade e a regra de `docs/adr/0007-fontes-locais-e-contatos-externos.md`.

Fica fora desta lista, de propósito: os equipamentos dos clientes (NVR, OLT, PABX, roteadores, antenas), que são
alcançados pelo agente dentro da rede de cada cliente, e os endereços internos da Trilan. A busca de 14/12/2026 não
achou no código outro serviço de fora além dos listados. **Quem acrescentar um contato novo no código acrescenta a linha aqui
no mesmo pull request.**

Legenda de "obrigatório": **sim** quer dizer que sem ele o produto não funciona no uso normal; **opcional** quer dizer
que fica desligado até alguém configurar, ou que o produto continua sem ele.

## Do servidor (API)

| Serviço de fora | Para quê | Quando acontece | Obrigatório? |
|---|---|---|---|
| **Servidor SMTP** escolhido pela Trilan (configurado em Configurações pelo administrador da plataforma, ou pelas variáveis `SMTP_*`) | Enviar e-mails: relatório de cada rodada de backup, avisos de vencimento da conta (7, 3 e 1 dia e no vencimento), notificações de problemas | Ao fechar uma rodada de backup, no ciclo de avisos de conta (de hora em hora) e quando uma notificação dispara | Opcional. Sem SMTP, o painel funciona e nenhum e-mail sai |
| **GLPI da Trilan** (endereço em `GLPI_URL`, autenticação OAuth2 com usuário de serviço) | Ligar um Cliente a uma entidade, listar chamados, ver descrição, mensagens e anexos e abrir chamado | Só quando alguém da equipe da plataforma usa a seção "Chamados do GLPI" ou o botão "Abrir chamado". O token fica em memória | Opcional. Com qualquer variável `GLPI_*` faltando, a integração fica desligada e as rotas respondem 503. Há um serviço de proxy de terceiros na frente do GLPI (changelog de 14/12/2026), o que não passa pelo nosso código |
| **GitHub** (releases do repositório público) | Baixar o executável de uma versão do agente para guardar uma cópia no servidor | Na primeira vez que uma máquina que não alcança o GitHub pede a cópia. O servidor confere o SHA-256 cadastrado antes de guardar | Opcional. Só serve às máquinas que não alcançam o GitHub (`routers/agent_update.py`). O endereço vem do cadastro da versão |
| **Endereço de metadados de um aplicativo de IA** (documento do cliente OAuth, "CIMD") | Quando um assistente de IA se conecta ao servidor MCP com `client_id` em forma de URL, o servidor busca o documento dele | No cadastro do aplicativo de IA no OAuth. Só HTTPS, só endereço público, até 64 KB, 5 segundos, sem seguir redirecionamento | Opcional. Só quem usa o MCP aciona |
| **CDN pública do FastAPI** (documentação interativa `/api/docs` e `/api/redoc`) | O FastAPI carrega o Swagger UI e o ReDoc de uma CDN pública por padrão | Quando alguém abre a documentação da API no navegador | Opcional. É comportamento padrão do FastAPI 0.111; não conferi em execução. Fica a decidir: servir localmente ou desligar em produção (`docs/fundacao/pendencias.md`) |

Também chegam ao servidor, de fora, sem que ele escolha:

- **Assistentes de IA (MCP e OAuth)**: o servidor expõe `/mcp` para quem o usuário autorizar. É entrada, não saída, e
  o acesso tem as mesmas permissões do usuário. Opcional.
- **Navegadores dos usuários e dos links públicos do dashboard**: quem tem o link vê só o dashboard daquele Cliente.
- **Agentes dos clientes**: ver abaixo.

## Do agente (nas máquinas dos clientes)

| Serviço de fora | Para quê | Quando acontece | Obrigatório? |
|---|---|---|---|
| **Servidor Trilan Integrations** (URL em `agent.conf`) | Configuração, ping, envio de relatórios, logs, telemetria, ZIP do backup, verificação de atualização | A cada ~15 segundos (ping) e nos backups agendados | Sim. É a razão de existir do agente |
| **GitHub (releases)** | Baixar o executável novo na atualização OTA (link vindo do cadastro da versão) | No máximo uma vez por hora, quando há versão nova cadastrada | Não, se o agente alcançar a cópia do servidor: as máquinas sem acesso ao GitHub baixam pela API (a partir da 2ª oferta, em até 2 horas) |
| **PyPI** (só no agente Linux do Mikrotik) | A atualização OTA instala por `pip --user` uma biblioteca nova pura Python que faltar na imagem (`updater_linux.py`) | Só quando uma versão nova do agente Linux traz uma biblioteca que a imagem não tem | Opcional. Sem acesso, a OTA do Linux recusa a versão e é preciso trocar a imagem do container |
| **Equipamentos dos clientes e o próprio sistema do cliente** | Backup e leitura | Sempre | Sim, mas é rede interna do cliente: fora desta lista |

A busca em `agent/src` e nos arquivos de entrada do agente não achou chamada a serviço de análise, rastreamento ou
servidor de horário.

## Do painel (navegador do usuário)

| Serviço de fora | Para quê | Quando | Obrigatório? |
|---|---|---|---|
| **API do Trilan Integrations** (endereço em `VITE_API_URL`) | Tudo o que o painel mostra | Em cada tela | Sim |

Desde 14/12/2026 o painel serve as próprias fontes (`server/dashboard/public/fonts/`). Ele **não** chama mais o Google
Fonts (`docs/adr/0007-fontes-locais-e-contatos-externos.md`). A busca no código do painel (`server/dashboard/src` e o
`index.html`) não achou nenhum outro serviço de fora.

## De desenvolvimento, CI e entrega (não são do produto em execução)

| Serviço de fora | Para quê | Quando |
|---|---|---|
| **GitHub** (repositório, Actions, releases) | Código, CI, deploy e binários do agente | Em todo push e PR |
| **API do Dokploy** (a partir do CI) | Disparar e acompanhar o deploy do Backend e do Frontend | No último job do CI, num push em `producao` |
| **PyPI, npm e imagens de Docker** | Instalar dependências no CI e no build do Dokploy | Em cada build |
| **Repositório de pacotes do Python do Windows 7** | O `build.ps1 -Win7` baixa o Python do Windows 7 (`agent/build.ps1`) | Na primeira vez que se gera o build do Windows 7 |
| **Inno Setup, PyInstaller** | Gerar o instalador e os executáveis | No build do agente |

## Fora do código

- **OneDrive da Trilan**: uma tarefa agendada num servidor Windows copia de hora em hora a pasta de backups para o
  OneDrive (changelog de 27/10/2026). É um processo operacional, não do repositório. Os backups dos clientes ficam
  numa segunda cópia sob a conta Microsoft da Trilan. A confirmar pelo dono se a tarefa continua ativa e quem tem
  acesso a essa pasta.
- **Proxy ou túnel de terceiros** na frente do painel e da API: a confirmar pelo dono.

## Como manter esta lista

- Contato novo no código: linha nova aqui, no mesmo pull request. Se for obrigatório para o produto funcionar, ADR.
- Hoje não há verificação automática. Para achar contatos novos: `grep -rnE "requests\.|smtplib|https?://"` em
  `server/api`, `agent/src` e `server/dashboard/src`, ignorando testes e endereços locais.
