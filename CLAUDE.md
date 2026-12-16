# Instruções do projeto

Documentos de referência: `README.md` (visão geral), `PROJECT_SPEC.md` (estado atual: regras, ADRs, banco, rotas,
variáveis), `docs/CHANGELOG.md` (histórico, entrada nova no topo) e `docs/CONVENCOES.md` (glossário conceito ×
código × tabela, nomes e onde cada arquivo fica; ler antes de criar módulo, rota ou pasta). Credenciais locais das
IAs ficam em `.credenciais/` (fora do git; ver `CLAUDE.local.md`).

## Skills e subagentes (Claude e Antigravity)

Cada ferramenta tem a sua pasta, com cópias separadas (não há link entre elas; ao mudar uma skill de conteúdo comum, atualizar as duas):
- **Claude Code**: skills em `.claude/skills/<nome>/SKILL.md`.
- **Antigravity (`agy`, o Gemini que executa os planos)**: skills em `.agents/skills/<nome>/SKILL.md`, subagentes em `.agents/agents/<nome>/agent.md` e regras em `.agents/rules/`. Desde 23/10/2026 o Gemini enxerga e usa skills e delega a subagentes especializados (`backend-fastapi`, `frontend-dashboard`, `agente-windows`, `revisor`, `depurador`); a regra `.agents/rules/subagentes.md` explica quando usar cada um.
- As skills do Gemini ficam em português e já trazem as regras do projeto; skills externas só entram depois de lidas por inteiro (viram instrução) e com origem e commit anotados no frontmatter.

Skills do Claude (mantidas aqui; atualizar quando a estrutura mudar): `criar-endpoint-fastapi`, `criar-novo-agente`, `gerenciar-containers`, `criar-widget-dashboard`, `tirar-duvidas` (só do Claude: antes de executar um pedido não trivial, tira as dúvidas com o usuário via `AskUserQuestion`; não existe cópia para o Gemini), `conciliar-backups-onedrive` (só do Claude: concilia API × VM Linux × OneDrive do servidor Windows por SSH e diagnostica backup faltando; não existe cópia para o Gemini), `especialista-dashboard` (só do Claude: quando um equipamento ganha suporte novo, descobre que dados ele manda, pergunta ao usuário o que mostrar no Dashboard por Cliente e monta o widget com a `criar-widget-dashboard`; mantém a tabela de cobertura por tipo; não existe cópia para o Gemini).
Skills do Gemini: as mesmas quatro, mais `fastapi`, `docker-compose-patterns`, `react-vite-boas-praticas` (versão enxuta da `vercel-react-best-practices`), `seguranca-e-endurecimento`, `revisao-de-codigo` e `depuracao-sistematica` (as três últimas adaptadas de `addyosmani/agent-skills`, MIT, commit `aeac41d`).

Skills externas e como aplicá-las aqui (as regras do projeto sempre prevalecem):
- `fastapi` (oficial do FastAPI): o projeto usa FastAPI 0.111, SQLAlchemy 2.0 síncrono e `requests`. Não migrar para SQLModel, HTTPX, uv, Ruff ou ty, e não usar recursos de versões novas (`app.frontend()`, `fastapi.sse`, OpenTelemetry nativo). `Annotated` pode.
- `vercel-react-best-practices` (Vercel): o dashboard é SPA Vite, sem Next.js. Ignorar as regras `server-*` e de hidratação/RSC; no lugar de `next/dynamic`, usar `React.lazy`/`import()`. Não adicionar SWR nem outras dependências sem pedido.
- `docker-compose-patterns` (Docker): manter os nomes `docker-compose.yml` e `docker-compose.local.yml` (o primeiro **não** é lido pelo Dokploy: ver "Produção no Dokploy" abaixo) e nunca rodar `down -v` sem confirmação.
- `find-skills`: para procurar skills novas. Instalar sem `npx skills` (ele grava só em `.agents/skills/` e deixa a decisão fora do nosso controle). Baixar os arquivos do GitHub num commit fixo, ler tudo antes (vira instrução) e salvar em `.claude/skills/<nome>/` (Claude) e/ou `.agents/skills/<nome>/` (Gemini), adaptando para o projeto. Atualizar é repetir o processo.

## Produção no Dokploy (verificado em 09/11/2026; corrige o que se dizia antes)

**A produção NÃO usa `server/docker-compose.yml`.** No Dokploy, o projeto "Sistema de Backup" (ambiente `production`) tem:
- **Origem do código (desde 25/11/2026):** Backend e Frontend usam a fonte **Git** (`customGitUrl`) `https://github.com/isaqueschaffer/backup-automation.git`, ramo **`producao`**, sem credencial (repositório público). O GitHub App antigo (`dokploy-2026-08-12-thuirh`, ligado a `projetoswmfa/trilan-backup-automation`, ramo `isaque`) parou de funcionar ("Bad credentials") e só o dono da conta `projetoswmfa` poderia recriá-lo. O ramo `producao` tem o ruleset `producao-pr-com-ci` (id 28082248, desde 09/12/2026; antes `producao-somente-admin`): quem não é administrador só atualiza o ramo por **pull request** com os 4 checks do CI verdes (`Regras da auditoria de merge`, `API (pytest)`, `Agente (unittest, Windows)`, `Painel (tipos + build)`) e em dia com a `producao`; ninguém apaga nem reescreve o ramo. O dono (admin) passa direto (bypass). Na prática a Helena (e `projetoswmfa`, que também tem escrita) publica pelo PR `helena` -> `producao` sem aprovação de ninguém: `tools/publicar_producao.ps1` (desde 10/12/2026) traz a `producao`, envia o `helena`, abre o PR e liga o auto-merge (opção `allow_auto_merge` do repositório), e o GitHub faz o merge sozinho com o CI verde. Ela tem acesso ao Dokploy (logs, variáveis) e é ADMIN da conta Trilan no painel. O objetivo do usuário é ela não depender dele: não criar etapas que exijam o dono no caminho dela. Passo a passo em `docs/PUBLICAR_NA_PRODUCAO.md`.
- **Deploy automático (desde 09/12/2026):** todo push em `producao` (do dono pelo script ou da Helena pelo merge do PR) roda o CI (`.github/workflows/ci.yml`) e, com os 4 checks verdes, o último job do CI ("Deploy no Dokploy") faz pela API do Dokploy o deploy do Backend e depois o do Frontend, um de cada vez, e espera cada um. **Desde 16/12/2026 só do que mudou** desde o último CI verde da `producao`: `server/api` -> Backend, `server/dashboard` -> Frontend, nenhum dos dois (agente, docs, CI) -> nenhum deploy (cada build leva 8 a 17 min na VM: o Dokploy recria o BuildKit do Railpack a cada deploy, sem cache). Execução manual (`gh workflow run`) faz os dois. CI vermelho = nada vai ao ar. Ele usa o segredo `DOKPLOY_API_KEY` do ambiente `producao` do repositório público (só o ramo `producao` o enxerga) e as variáveis `DOKPLOY_BACKEND_ID`/`DOKPLOY_FRONTEND_ID`; repetir um deploy: `gh workflow run CI --ref producao -R isaqueschaffer/backup-automation`. O deploy fica no CI, e não num workflow próprio, porque o ramo padrão do repositório público é `helena` e um `workflow_run` usaria o arquivo de lá. O `./server/deploy_producao.ps1` (na raiz, ramo `isaque` já enviado a `origin`) empurra `isaque` -> `producao` e **espera** esse deploy terminar; antes, recusa se a `producao` tiver commits que não estão no `isaque` (merge da Helena): aí `git merge isaque_repo/producao`, conferir, push duplo e rodar de novo. `-DeployDireto` dispara pela API daqui (Actions fora do ar ou CI travado; usar só com o CI conferido). Se der erro, o log do deploy fica na VM em `/etc/dokploy/logs/<appName>/` (acesso em `CLAUDE.local.md`).
- **Fluxo de push:** todo commit vai para `origin isaque` e `isaque_repo isaque:integracao-equipamentos` (push duplo, como sempre). O que deve ir ao ar (servidor ou painel) segue com o `deploy_producao.ps1`, que faz o terceiro push (`producao`) e espera o deploy automático: faz parte do push normal e não precisa de pedido à parte. Como qualquer push em `producao` vai ao ar, mudança só no agente ou em documentação também passa pelo script (desde 16/12/2026 o CI roda os testes e não faz deploy no Dokploy; o script sai logo depois do push). Antes de começar uma rodada, trazer o que a Helena publicou: `git fetch isaque_repo` e, se `isaque_repo/producao` tiver commits fora do `isaque`, `git merge isaque_repo/producao` (auditar como um merge de colaborador, abaixo).
- **Relógio da VM:** se o build falhar com `OpenPGP signature verification failed` no `apt`, é o relógio da VM atrasado (aconteceu em 25/11/2026, 48 min, depois de a VM ficar pausada): `chronyc makestep` na VM corrige (só com autorização do usuário).
- **Backend** (Application): caminho `/server/api`, build **Railpack**. Variáveis de ambiente (`DATABASE_URL`, `SECRET_KEY`, `FERNET_KEY`, `ADMIN_PASSWORD`...) ficam na aba Environment do Application, não em `.env` do repositório. Bind mount `/opt/trilan/backups` -> `/data/backups`.
- **Frontend** (Application): mesma origem e ramo, caminho `/server/dashboard`, Railpack, variável `VITE_API_URL`.
- Um **Postgres do próprio Dokploy** (serviço `sistema-de-backup-database-…`); o `DATABASE_URL` do Backend aponta para ele pelo nome interno. O nome interno de qualquer serviço do Dokploy é o `appName` dele.
- O deploy de Backend e Frontend vem do ramo `producao` (ver acima). **Alterar `docker-compose.yml` não muda a produção**; um serviço novo precisa ser criado no Dokploy como Application novo, com as variáveis, o volume e o endereço interno ajustados lá. Os compose servem ao ambiente local (`docker-compose.local.yml`) e como referência dos serviços.
- **Acesso (só para o Claude; nunca passar ao Gemini):** o endereço do painel, o modo de login e onde estão as credenciais ficam em `CLAUDE.local.md` (só nesta máquina, fora do git). Consultar (GET) é livre; o deploy pelo `server/deploy_producao.ps1` faz parte do fluxo de push (acima); criar/editar Application ou variáveis, trocar a origem do código ou reiniciar serviços só a pedido do usuário. Nunca imprimir valores de variáveis nem senhas, e nunca copiar credenciais para arquivos versionados (este repositório é espelhado em um público).

## Publicação de versões do agente (regra fixa)

Sempre que gerar os executáveis do agente (`agent/build.ps1` + Inno Setup), publicar também uma release no
repositório **público** `isaqueschaffer/backup-automation` (as máquinas dos clientes baixam daqui):

- Tag: a versão sem prefixo (ex.: `1.1.13`). Título: `v<versão>` (ex.: `v1.1.13`).
- Anexar os três executáveis de `agent/dist/`: `TrilanAgentService.exe`, `TrilanAgentTray.exe` e `TrilanAgentSetup.exe` (o instalador, para máquinas novas; desde 05/11/2026), mais o `TrilanAgentLinux.tar.gz` (código do agente do Mikrotik, gerado pelo `build.ps1`; desde 12/11/2026, 1.1.52). Service, Tray e Linux são cadastrados no painel (OTA; o Linux com `-UrlLinux` no `publish_version.ps1`); o Setup não.
- Alvo: o commit atual (`--target $(git rev-parse HEAD)`), já enviado aos repositórios.
- Comando: `gh release create <versão> agent/dist/TrilanAgentService.exe agent/dist/TrilanAgentTray.exe agent/dist/TrilanAgentSetup.exe agent/dist/TrilanAgentLinux.tar.gz -R isaqueschaffer/backup-automation --title "v<versão>" --target "$(git rev-parse HEAD)" --notes "<resumo>"`
- Não usar o nome antigo `isaqueschaffer/trilan-nvr-backup-automation` nas releases: é o mesmo repositório (foi renomeado); o nome correto é `backup-automation`.
- Ramos: `isaque` em `projetoswmfa/trilan-backup-automation` (privado) é o ramo de trabalho do dono e o portão de merge. `producao` no repositório público `isaqueschaffer/backup-automation` é o que o Dokploy põe no ar (o dono atualiza pelo `server/deploy_producao.ps1`; a Helena, por PR com CI verde). `helena` e `integracao-equipamentos` (mesmo repositório público) são de colaboradores e testadores, sem acesso à `isaque`.
- No fim, informar os links de download e os hashes SHA-256 de Service e Tray (para o cadastro no painel) e também o link e o hash do Setup.

A versão fica em três lugares: `agent/src/application/updater.py` (`CURRENT_VERSION`), `agent/installer.iss` (`AppVersion`) e `server/dashboard/package.json`.

## Cadastro da versão no painel (autorizado sem perguntar desde 04/12/2026)

O cadastro libera a versão para todos os agentes de uma vez. Em 04/12/2026 o usuário autorizou o Claude a usar a
senha guardada em `CLAUDE.local.md` e publicar sem perguntar: depois da release e da conferência dos hashes, cadastrar,
reiniciar os agentes (passo 8 do checklist) e informar o resultado. **Parar antes de cadastrar** se algum teste falhar,
o build ou os hashes não conferirem ou a revisão achar algo arriscado. Se `CLAUDE.local.md` não existir (outra máquina),
pedir a senha na hora.

- Rodar, em `agent/`: `./publish_version.ps1 -Version <versão> -ServerUrl https://server.suportetrilan.com.br -AdminPassword <senha> -Notes "<resumo>" -UrlService <url do Service> -UrlTray <url do Tray> -UrlLinux <url do TrilanAgentLinux.tar.gz>` (sem `-UrlLinux` o agente do Mikrotik não recebe a versão)
- Antes, conferir que os links e os hashes SHA-256 batem com os assets da release.
- Nunca gravar a senha em arquivo, memória, commit ou log; usá-la só nesse comando e informar o resultado.
- O servidor também aceita um token só de publicação (`PUBLISH_TOKEN` na aba Environment do Backend no Dokploy, `TRILAN_PUBLISH_TOKEN` na máquina; só cadastra versão, não abre o painel). Ativado em 09/12/2026 para a Helena publicar versões do agente sozinha (`docs/PUBLICAR_NA_PRODUCAO.md`); o valor fica em `.credenciais/publish-token-helena.md` (fora do git). O Claude continua usando a senha do painel. Trocar o token = editar a variável no Dokploy e redeploy do Backend.

## Checklist de uma nova versão do agente (fazer sempre, nesta ordem)

1. Subir a versão nos três lugares (updater.py, installer.iss, package.json) e registrar no changelog (`docs/CHANGELOG.md`).
2. Commit e push duplo (`origin isaque` e `isaque_repo isaque:integracao-equipamentos`). Se a rodada também mexeu em servidor ou painel (a versão do `package.json` conta: ela aparece no painel), rodar `./server/deploy_producao.ps1` (todo push em `producao` faz deploy automático, então mesmo rodada só de agente passa pelo script, que confere a `producao` e espera o deploy).
3. Gerar os executáveis: `agent/build.ps1` e depois `ISCC.exe installer.iss` (Inno Setup 7). Encerrar antes processos `TrilanAgent*` abertos. Desde 1.1.95, também o build do Windows 7: `agent/build.ps1 -Win7` e `ISCC.exe /DWin7 installer.iss` (gera os três `-win7.exe`; ver `agent/README_WIN7.md`), que entram na release e no cadastro (`-UrlServiceWin7`/`-UrlTrayWin7`).
4. Calcular os SHA-256 de `TrilanAgentService.exe`, `TrilanAgentTray.exe`, `TrilanAgentSetup.exe` e `TrilanAgentLinux.tar.gz`.
5. Criar a release em `isaqueschaffer/backup-automation` (tag = versão, título `v<versão>`) com os quatro arquivos (Service, Tray, Setup e Linux) e conferir que os `digest` dos assets batem com os hashes. Se o `requirements-linux.txt` mudou, gerar também a imagem nova do Mikrotik (`agent/README_MIKROTIK.md`), porque a OTA do Linux recusa essa versão.
6. Com os `digest` conferidos e os testes passando, seguir direto para o cadastro (autorização permanente de 04/12/2026; ver "Cadastro da versão no painel"). Informar no fim os links e os hashes.
7. Cadastrar com `agent/publish_version.ps1` (API em `https://server.suportetrilan.com.br`; o painel `backups.suportetrilan.com.br` é só a tela e não atende `/api`). Depois conferir via `GET /api/v1/admin/agent-version` que links e hashes ficaram corretos.
8. **Reiniciar todos os agentes logo depois do cadastro** (etapa fixa desde 12/11/2026, a pedido do usuário): rodar, em `agent/`, `./reiniciar_agentes.ps1 -AdminPassword <senha>`. Ele percorre cada conta (`GET /api/v1/admin/contas`) e chama `POST /api/v1/machines/restart-agent-all` com `X-Conta-ID` (o endpoint age só na conta do contexto). Reinicia só máquinas online (offline pegam a versão pela OTA ao voltar); o reinício vale no próximo ping (~15 s) e, com backup em andamento, espera ele terminar. Informar quantas máquinas receberam o pedido. Vale também no fluxo "merge com a Helena" (passo 3) quando houver cadastro de versão; sem cadastro (só servidor/painel), não reiniciar.
9. Lembrar o usuário: o cadastro libera a versão a todos os agentes (atualizam em até 1 h, ou logo após o reinício do passo 8); a senha do painel deve ser forte.

## Merge de ramos de colaboradores (`helena`, `integracao-equipamentos`) em `isaque`

Desde 09/12/2026 há dois portões para a produção: o merge em `isaque` (feito pelo dono/Claude, com a auditoria abaixo) e o PR `helena` -> `producao` (feito pela Helena, com a auditoria automática do CI, que cobre os itens 3 a 5 abaixo e os testes; os itens 2 e 6 ficam com ela, ver `docs/PUBLICAR_NA_PRODUCAO.md`). O que a Helena publica volta ao `isaque` pelo `git merge isaque_repo/producao` (auditar do mesmo jeito). O Claude nunca faz merge de ramo de colaborador direto em `producao`. Antes de concluir um merge em `isaque`, fazer sempre:

1. `git fetch` e ver o que entra: `git log isaque..<ramo> --oneline` e `git diff --stat isaque...<ramo>`.
2. Olhar com atenção os arquivos sensíveis: `server/docker-compose*.yml` (não regem a produção, mas manter coerentes: local em `7001:7001`), `server/nginx/nginx.conf`, `server/api/models.py`, a parte de migrações do `server/api/main.py`, `requirements*.txt`, `agent/build.ps1`, `agent/installer.iss`, `.env*`, além de arquivos novos na raiz e binários.
3. Procurar data com fuso nas linhas adicionadas (REGRA-001): `git diff isaque...<ramo> | grep -nE '^\+.*(datetime\.now|timezone)'`.
4. Procurar segredos nas linhas adicionadas (chaves `sk_trilan_`, senhas, tokens, credenciais de equipamentos).
5. Isolamento por conta (REGRA-010): toda rota nova ou alterada em `server/api/routers` recebe `ctx` (`get_contexto`) e busca Cliente/Máquina por `obter_cliente`/`obter_maquina`/`filtrar_por_conta`; procurar `verify_admin_token` e `db.query(Customer|Machine|NVR|Backup)` sem filtro de conta nas linhas adicionadas: `git diff isaque...<ramo> -- server/api/routers | grep -nE '^\+.*(verify_admin_token|db\.query\((Customer|Machine|NVR|Backup)\))'`.
6. Se algo violar uma REGRA ou o compose, resolver no merge (manter a versão de `isaque`) e registrar no changelog (`docs/CHANGELOG.md`) o que foi incorporado e o que foi bloqueado.

### Pedido "faça um merge com a Helena" = merge + versão + build + release + cadastro (regra permanente, desde 29/10/2026)

O usuário não quer pedir cada etapa de novo. Quando ele pedir o merge com a Helena (ou com outro colaborador) e o ramo trouxer mudança no agente, fazer a sequência inteira, sem perguntar entre as etapas:

1. Auditar e fazer o merge (`git merge --no-ff isaque_repo/helena`, depois da auditoria acima), resolver conflitos mantendo os dois lados quando forem só texto/campos, e registrar o merge no changelog (`docs/CHANGELOG.md`).
2. Se o ramo mexeu em `agent/`, subir a versão (três lugares) e seguir o "Checklist de uma nova versão do agente": commit e push duplo, `agent/build.ps1` + `ISCC.exe installer.iss`, SHA-256, release em `isaqueschaffer/backup-automation` com Service, Tray, Setup e Linux, conferência dos `digest`.
   - **Deploy:** se o merge trouxe mudança em `server/` (ou subiu a versão do `package.json`), rodar `./server/deploy_producao.ps1` depois do push duplo (em qualquer caso: todo push em `producao` faz deploy) e confirmar que Backend e Frontend terminaram como `done`. Neste fluxo o pedido de merge já autoriza o deploy.
3. **Cadastrar a versão no painel na mesma rodada** (`agent/publish_version.ps1`), sem esperar o "publique": neste fluxo o pedido de merge com a Helena já é a autorização. Depois conferir via `GET /api/v1/admin/agent-version` (login em `/api/v1/auth/login` com `{"password": ...}`) que links e hashes batem, e rodar o passo 8 do checklist (`agent/reiniciar_agentes.ps1`, reinício de todos os agentes).
4. Se o ramo só mexeu em servidor/painel (sem `agent/`), não gerar executável nem cadastrar versão: só merge, changelog, push duplo e `./server/deploy_producao.ps1`.
5. A senha do painel NÃO fica neste arquivo nem em nada versionado (o repositório é espelhado em um público). Ela está em `CLAUDE.local.md`, só nesta máquina, e o usuário autorizou usá-la neste fluxo sem perguntar. Se esse arquivo não existir (outra máquina), pedir a senha só no momento do passo 3. Nunca passá-la ao Gemini.
6. No fim, informar o resumo: o que entrou, o que foi bloqueado, links e hashes, e lembrar que o cadastro libera a versão a todos os agentes (atualizam em até 1 h) e que a senha do painel deve ser forte.


Lição: o merge de 06/10 (`538600f`) levou `datetime.now(timezone.utc)`, compose `7005`/`pg_data_local` e arquivos soltos; o compose voltou em 13/10 (`7ec3cc4`) sem auditoria. (Obs. de 09/11/2026: a produção não lê esse arquivo, então o risco de "banco vazio" descrito na época não se aplicava; o cuidado com datas e arquivos soltos continua valendo.)
