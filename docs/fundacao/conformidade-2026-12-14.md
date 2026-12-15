# Conformidade com a Fábrica — 14/12/2026

Medido no commit `d0b8632a` (ramo `producao`, merge do PR #10), contra a cópia da Fábrica em `~/.desklabs/fabrica`, commit `827e53c`. A Fábrica não foi atualizada antes da medição.

| Resultado | Itens |
|---|---|
| Conforme | 6 |
| Não conforme | 149 |
| Não se aplica | 22 |
| Decidido diferente | 0 |
| Não medido | 34 |
| **Total** | **211** |

Itens de nível F não conformes: 104. Pela régua, eles impedem a publicação até serem corrigidos, terem a decisão registrada ou o dono aceitar por escrito seguir com eles abertos.

## Leitura geral

O produto não foi fundado pela Fábrica, e a maior parte das não conformidades vem de uma diferença de modelo, e não de defeito.
A Fábrica mede um produto open source que cada pessoa instala no próprio servidor. Este é um serviço hospedado pelo dono (Dokploy), com código público, um agente instalado nos clientes e várias contas no mesmo banco.
As seções 2 (parceiro), 11 (instalação), 12 (distribuição), 14 (site) e 15 (equipe) quase inteiras dependem de uma decisão: seguir o modelo da Fábrica ou registrar que o produto é hospedado.

O que pesa de verdade, na ordem de trabalho da Fábrica (dano primeiro):

1. **Repositório público sem `LICENSE`** (10.2). Sem licença, ninguém tem direito de usar o código, e o dono não deixa claro o que permite.
2. **Sem varredura de segredo num repositório público** (5.17). O `CLAUDE.md` já registra cuidado manual com credenciais; falta a cerca.
3. **Teste de isolamento entre contas pulado no CI** (7.4). O teste existe, mas exige `TRILAN_TESTE_ISOLAMENTO=1`, e o job não define essa variável: o CI fica verde sem provar o isolamento.
4. **Limite de login** (6.7): conta IPv6 pelo endereço inteiro (cada endereço de um /64 vale como pessoa nova) e nunca apaga as chaves vencidas da memória.
5. **Fontes baixadas do Google a cada acesso** (4.5, 2.7). Entrou hoje, com o visual novo: é um contato com fora que não está declarado, e o painel perde a fonte se o serviço não responder. Correção simples: versionar as fontes no repositório.
6. **Revisão sem outra pessoa ou agente, e passagem de administrador** (10.5, 15.6). O PR #10 entrou só com o CI.
7. **Schema sem migrations** (5.5, 5.14): `create_all` mais uma lista de `ALTER TABLE` em `main.py`, e o CI testa em SQLite.

## 1. Visão — capítulo 01

| Nº | Nível | Resultado | Evidência |
|---|---|---|---|
| 1.1 | F | Não conforme | Não há `VISION.md` na raiz. O que existe é `PROJECT_SPEC.md`, que não tem tese, crenças, públicos nem antiobjetivos |
| 1.2 | F | Não conforme | Não há tese escrita para julgar |
| 1.3 | F | Não conforme | Não há palavra central escrita |
| 1.4 | F | Não conforme | Não há antiobjetivos escritos |
| 1.5 | F | Não conforme | Não há os três tipos de "não" escritos |
| 1.6 | F | Não se aplica | Não há produto irmão declarado |
| 1.7 | F | Não conforme | O `README.md` (110 linhas) tem as seções "Onde está cada coisa", "Rodar localmente", "Testes", "Instalar o agente", "Ramos e deploy" e "Segredos". Nenhuma diz até onde cada capacidade foi provada |

## 2. Modelo de negócio — capítulo 02

| Nº | Nível | Resultado | Evidência |
|---|---|---|---|
| 2.1 | F | Não se aplica | Não há parceiro de distribuição: quem roda o servidor é o próprio dono |
| 2.2 | F | Não se aplica | Idem 2.1 |
| 2.3 | F | Não se aplica | Idem 2.1 |
| 2.4 | F | Não se aplica | Idem 2.1 |
| 2.5 | F | Não se aplica | Idem 2.1; também não há instalador de servidor |
| 2.6 | F | Não conforme | Não há documento de governança |
| 2.7 | F | Não conforme | O README não lista contatos com fora. Existem pelo menos: Google Fonts (o `index.html` do painel carrega `fonts.googleapis.com`), GLPI e SMTP |
| 2.8 | F | Não conforme | Não há guia de custos em `docs/`, que só tem `CHANGELOG.md`, `CONVENCOES.md` e `PUBLICAR_NA_PRODUCAO.md` |
| 2.9 | F | Não conforme | Não há guia do implementador |
| 2.10 | F | Não medido | Não executei. O custo que o produto origina é armazenamento de backup por conta, e não conferi se ele aparece na tela com teto |
| 2.16 | F | Não medido | Não conferi se algum caminho gasta com provedor por uso |
| 2.17 | F | Não se aplica | Não há roteiro de instalação de servidor para assistente (o produto é hospedado) |
| 2.18 | F | Não se aplica | Idem 2.1 |
| 2.19 | F | Não se aplica | Idem 2.1 |
| 2.11 | C | Não se aplica | Não há revenda com marca própria |
| 2.12 | F | Não conforme | Não há guia do implementador |
| 2.13 | F | Não conforme | Não há guia de custos |
| 2.15 | C | Não se aplica | Não há instalação de alguém de fora do projeto |
| 2.14 | C | Não se aplica | Idem 2.15 |

## 3. Stack — capítulo 03

| Nº | Nível | Resultado | Evidência |
|---|---|---|---|
| 3.1 | F | Não conforme | Não há pasta de registros de decisão. O `CLAUDE.md` explica algumas escolhas em prosa, sem alternativas descartadas nem custos |
| 3.2 | F | Conforme | Executado nesta sessão: a API subiu localmente com SQLite e o painel com Vite, sem conta em serviço de terceiros |
| 3.3 | F | Não conforme | Os `requirements*.txt` estão todos com `==`. As bases das imagens usam etiquetas móveis: `python:3.12-slim` (`server/api/Dockerfile`), `node:20-alpine` e `nginx:1.25-alpine` (`server/dashboard/Dockerfile`), `python:3.14-slim-trixie` (`agent/Dockerfile.mikrotik`). Na produção, o Dokploy constrói com Railpack, que escolhe a própria base |
| 3.4 | F | Não medido | Não há registro de memória e disco medidos na VPS |
| 3.5 | F | Não conforme | Não há registro de decisão sobre a peça de maior risco |

## 4. Design system — capítulo 04

| Nº | Nível | Resultado | Evidência |
|---|---|---|---|
| 4.1 | F | Não conforme | Não há documento de design system com direção e proibições |
| 4.2 | F | Não conforme | Não há cerca para cor, fonte ou biblioteca |
| 4.3 | F | Não conforme | Busca por `#rrggbb` e `rgba(` em `server/dashboard/src/**/*.tsx`: 24 arquivos com valor solto (mais repetidos: `#f59e0b`, `#10b981`, `#ef4444`) |
| 4.4 | F | Conforme | Os tokens moram só no `:root` de `server/dashboard/src/index.css` (claro e escuro) |
| 4.5 | F | Não conforme | `server/dashboard/index.html` baixa Plus Jakarta Sans e Inter de `fonts.googleapis.com`, a cada acesso. Entrou com o visual novo (PR #10) |
| 4.6 | F | Não conforme | Não há dicionário: o texto de tela está direto nos componentes |
| 4.7 | F | Não conforme | O dono aprovou o visual por conversa, sem registro escrito |
| 4.8 | L | Não conforme | Não há pasta de marca |
| 4.9 | L | Não conforme | Idem 4.8; o repositório não tem imagem de capa |

## 5. Engenharia — capítulo 05

| Nº | Nível | Resultado | Evidência |
|---|---|---|---|
| 5.1 | F | Não conforme | O documento de autoridade é o `CLAUDE.md`, e não há `AGENTS.md`. As skills do Gemini ficam em `.agents/skills/` com regras próprias |
| 5.2 | F | Não medido | Não li convenção por convenção do `CLAUDE.md` e do `docs/CONVENCOES.md` contra `tools/verificar_regras.py` |
| 5.3 | F | Não medido | Idem 5.2 |
| 5.4 | F | Não medido | Não achei a definição de pronto em duas listas, mas não li o `CLAUDE.md` inteiro |
| 5.5 | F | Não conforme | `server/api/main.py` roda `Base.metadata.create_all` e depois uma lista de `ALTER TABLE` no próprio arquivo (linha 195 em diante). Não há migrations por carimbo de tempo |
| 5.6 | F | Não conforme | A lista de migrações é central em `main.py`, e as rotas são registradas à mão no mesmo arquivo |
| 5.7 | F | Não conforme | O agente consulta o servidor por intervalo (~15 s, segundo o `CLAUDE.md`). Pode ser decisão legítima (agente atrás de NAT), mas não está registrada |
| 5.8 | F | Não conforme | `server/api/config.py`: `DATABASE_URL` e `SECRET_KEY` não têm padrão, e não há cerca |
| 5.9 | F | Não conforme | Não há cerca das cercas |
| 5.10 | F | Não medido | Não comparei `tools/verificar_regras.py` com o texto das regras |
| 5.11 | F | Não conforme | O ruleset `producao-pr-com-ci` exige 4 checks separados, sem um que agregue os outros |
| 5.12 | F | Conforme | O job `Regras da auditoria de merge` mede só as linhas acrescentadas entre a base e o HEAD (`.github/workflows/ci.yml`, linhas 34–46) |
| 5.13 | F | Não conforme | Nenhum job diz se a causa da falha está na contribuição ou fora |
| 5.14 | F | Não conforme | O job `API (pytest)` usa SQLite em memória (`tests/conftest.py`: `sqlite:///:memory:`) com `create_all`, e não o caminho de produção |
| 5.20 | L | Não conforme | Não há passo que atualize a partir da versão anterior com dados |
| 5.21 | F | Não conforme | Não há teste de navegador no painel: o CI só roda `npm run build` |
| 5.15 | F | Não medido | Os testes da API exercitam rotas sem credencial externa, mas não conferi se cobrem o caminho central de ponta a ponta (agente → backup → painel) |
| 5.16 | F | Não conforme | O CI não constrói nem sobe imagem; quem constrói é o Dokploy (Railpack), na hora do deploy |
| 5.17 | F | Não conforme | Não há varredura de segredo no CI nem hook de pré-commit. O repositório é público |
| 5.18 | F | Não medido | Não conferi afirmação por afirmação |
| 5.19 | F | Não conforme | 29 usos de `datetime.now()`/`utcnow()` em `server/api/tests`, e 55 arquivos de teste com data ou porta literal (busca por `datetime(20..`, `"20..-..-.."`, `localhost:NNNN`) |
| 5.22 | L | Não medido | Não li os substitutos de teste contra as peças reais |

## 6. Autenticação — capítulo 06

| Nº | Nível | Resultado | Evidência |
|---|---|---|---|
| 6.1 | F | Não conforme | Não há tabela de decisões de autenticação |
| 6.2 | F | Não conforme | Busca por `papel ==`, `papel !=` e `papel in (` em `routers` e `services`: 11 comparações à mão, como em `routers/auditoria.py:25` e `routers/conta.py:143`. Existem `exigir_admin_conta` e `exigir_super_admin`, mas não são a única porta |
| 6.3 | F | Não medido | Não fiz instalação nova |
| 6.4 | F | Não conforme | O primeiro acesso é o login legado com `ADMIN_PASSWORD` vindo de variável de ambiente; não há instalador |
| 6.5 | F | Não medido | Não executei |
| 6.6 | F | Não medido | Por leitura, `routers/auth_router.py:98-104` responde o mesmo 401 ("E-mail ou senha incorretos") para e-mail inexistente, senha errada e conta inativa. O item pede execução, e não executei |
| 6.7 | F | Não conforme | O limite é por IP (`limite_login = LimitadorJanela(10, 300)`), o que não deixa trancar outra pessoa pelo e-mail. Mas a chave é o endereço inteiro, sem /64 para IPv6, e `LimitadorJanela` (`services/dashboards/compartilhamento.py`) nunca apaga a chave vencida: só esvazia a fila |
| 6.8 | F | Não medido | Existe `FERNET_KEY` nas configurações; não abri onde as senhas de equipamento são gravadas |
| 6.9 | F | Não conforme | Não há documento de segurança |
| 6.10 | C | Não se aplica | Não há segundo fator |
| 6.11 | C | Não medido | Há chaves de agente (`hash_api_key` em `auth.py`) e tokens MCP. Não conferi o caminho inteiro (mostrar uma vez, nunca em endereço) |
| 6.12 | F | Conforme | `auth.py:_montar_contexto` recarrega o usuário a cada requisição e recusa inativo ou `token_versao` diferente |
| 6.13 | F | Não medido | Não procurei os testes de efeito de cada controle |
| 6.14 | F | Não medido | Não li |
| 6.15 | F | Conforme | Busca por `query(Usuario)`: o login (`auth_router.py:99`), os destinatários de notificação (`services/notificacoes.py:123`) e os de aviso de conta (`services/avisos_conta.py:36`) conferem `ativo`. As outras consultas listam usuários na tela de gestão, sem escolher destinatário |

## 7. Multiempresa — capítulo 07

| Nº | Nível | Resultado | Evidência |
|---|---|---|---|
| 7.1 | F | Não conforme | Das 25 tabelas em `models.py`, 9 têm `conta_id`. As outras (como `nvrs`, `backups` e `agent_logs`) chegam à conta através da máquina. Não há cerca |
| 7.2 | F | Não conforme | As rotas fazem `db.query` direto, com o filtro de conta aplicado em cada uma; não há porta única |
| 7.3 | F | Não conforme | Não há lista de arquivos com acesso de sistema |
| 7.4 | F | Não conforme | `tests/test_isolamento_contas.py` monta um cenário fixo (não lê o catálogo), e no CI é pulado: exige `TRILAN_TESTE_ISOLAMENTO=1`, que o job não define |
| 7.5 | F | Não se aplica | O banco não tem papéis separados: a aplicação usa um usuário só |
| 7.6 | F | Não conforme | Há chaves estrangeiras (como `clients.group_id → client_groups`) sem a conta na chave |
| 7.7 | F | Não medido | Não li a regra de posse de cada recurso compartilhado (versões do agente, configurações globais) |
| 7.8 | F | Não medido | Não li rota por rota; há rota pública (`public_dashboard.py`) a conferir |
| 7.9 | F | Conforme | `auth.py`: quem não é super admin fica na conta da sessão; o super admin escolhe a conta por cabeçalho, que só vale para o papel dele |
| 7.10 | F | Não se aplica | Idem 7.5 |
| 7.11 | C | Não conforme | Há auditoria (`routers/auditoria.py`), e nada no banco impede alterar ou apagar o registro |

## 8. Administração — capítulo 08

| Nº | Nível | Resultado | Evidência |
|---|---|---|---|
| 8.1 | F | Não conforme | Não há `docs/fundacao/configuracao.md` |
| 8.2 | F | Não medido | Não executei criar, editar e remover cada entidade |
| 8.3 | F | Não conforme | Não há teste que amarre as telas ao menu |
| 8.4 | F | Não medido | Não procurei uma tela de saúde do próprio sistema; a que existe é a saúde de cada máquina |
| 8.5 | F | Não medido | Não executei |
| 8.6 | F | Não medido | Vi a tela "Minha conta → Usuários" com "Novo usuário", mas não executei criar nem trocar papel |
| 8.7 | C | Não medido | A condição existe (várias contas, painel de plataforma para o super admin). Não conferi o escopo de leitura e escrita |
| 8.8 | F | Não medido | Não executei |
| 8.9 | F | Não medido | Não executei |
| 8.10 | F | Não medido | Há teste de conexão de equipamento (`ConexaoTesteModal`); não executei nem procurei os guias do lado do terceiro |
| 8.11 | F | Não conforme | Não há desenho escrito com o nível de cada configuração |
| 8.12 | F | Não medido | Não li rota por rota |

## 9. Doutrinas — capítulo 09

| Nº | Nível | Resultado | Evidência |
|---|---|---|---|
| 9.1 | F | Não conforme | Não há doutrinas escritas |
| 9.2 | F | Não conforme | Idem 9.1 |
| 9.3 | F | Não conforme | Idem 9.1 |
| 9.4 | F | Não conforme | Idem 9.1 |
| 9.5 | F | Não medido | Não executei |
| 9.6 | F | Não medido | Não executei |
| 9.7 | F | Não se aplica | Não há aprovação humana no fluxo do produto |
| 9.8 | F | Não conforme | Não está escrito quem responde pelos dados pessoais (nomes, e-mails, imagens de câmera), nem a retenção |
| 9.9 | F | Não conforme | Idem 9.1 |
| 9.11 | F | Não conforme | Idem 9.1 |
| 9.10 | F | Não conforme | Não há skill de doutrina |

## 10. Contribuição — capítulo 10

| Nº | Nível | Resultado | Evidência |
|---|---|---|---|
| 10.1 | F | Não conforme | `gh api repos/isaqueschaffer/backup-automation`: `owner.type = User` |
| 10.2 | F | Não conforme | Nenhum dos cinco arquivos existe. Também não há `LICENSE`, num repositório público |
| 10.3 | F | Não conforme | Não há regras de produto escritas |
| 10.4 | F | Não conforme | Não há formato de pedido de decisão |
| 10.5 | F | Não conforme | O ruleset `producao-pr-com-ci` pede `required_approving_review_count: 0` e não tem fila de merge, e o dono passa direto (bypass, segundo o `CLAUDE.md`). O PR #10 entrou sem revisão de outra pessoa ou agente |
| 10.6 | F | Não conforme | Não há skill de contribuição |
| 10.7 | F | Não conforme | Não há ferramentas do contribuidor |
| 10.8 | F | Não conforme | Não há workflow de acolhida (`.github/workflows` só tem `ci.yml`) |
| 10.9 | F | Não conforme | Não há modelo de contribuição |
| 10.10 | F | Não conforme | As skills estão copiadas à mão em `.claude/skills/` e `.agents/skills/`, sem fonte neutra nem cerca |
| 10.11 | C | Não se aplica | A fila não passa do que o mantenedor lê |
| 10.12 | F | Não conforme | Não está publicado quem responde, em quanto tempo e por onde |
| 10.13 | F | Não se aplica | Não há robô de dependências (sem `.github/dependabot.yml`) |

## 11. Instalação — capítulo 11

| Nº | Nível | Resultado | Evidência |
|---|---|---|---|
| 11.1 | F | Não conforme | Sem instalador de servidor para terceiros: o produto roda hospedado (Dokploy). Vira "decidido diferente" se o dono registrar a decisão (pedido no fim) |
| 11.2 | F | Não conforme | Sem instalador de servidor para terceiros: o produto roda hospedado (Dokploy). Vira "decidido diferente" se o dono registrar a decisão (pedido no fim) |
| 11.3 | F | Não conforme | Sem instalador de servidor para terceiros: o produto roda hospedado (Dokploy). Vira "decidido diferente" se o dono registrar a decisão (pedido no fim) |
| 11.4 | F | Não conforme | Sem instalador de servidor para terceiros: o produto roda hospedado (Dokploy). Vira "decidido diferente" se o dono registrar a decisão (pedido no fim) |
| 11.5 | F | Não conforme | Sem instalador de servidor para terceiros: o produto roda hospedado (Dokploy). Vira "decidido diferente" se o dono registrar a decisão (pedido no fim) |
| 11.6 | F | Não conforme | Sem instalador de servidor para terceiros: o produto roda hospedado (Dokploy). Vira "decidido diferente" se o dono registrar a decisão (pedido no fim) |
| 11.7 | F | Não conforme | Sem instalador de servidor para terceiros: o produto roda hospedado (Dokploy). Vira "decidido diferente" se o dono registrar a decisão (pedido no fim) |
| 11.8 | F | Não medido | Não sei como o banco de produção é copiado; não há restauração conferida no repositório |
| 11.9 | L | Não conforme | Sem instalador de servidor para terceiros: o produto roda hospedado (Dokploy). Vira "decidido diferente" se o dono registrar a decisão (pedido no fim) |
| 11.10 | F | Não medido | Não há comando de diagnóstico do servidor para medir |
| 11.11 | F | Não conforme | Sem instalador de servidor para terceiros: o produto roda hospedado (Dokploy). Vira "decidido diferente" se o dono registrar a decisão (pedido no fim) |
| 11.12 | F | Não medido | O painel mostra a versão do `package.json`, que é gravada na construção. Não conferi uma rota de versão da API |
| 11.13 | F | Não conforme | Sem instalador de servidor para terceiros: o produto roda hospedado (Dokploy). Vira "decidido diferente" se o dono registrar a decisão (pedido no fim) |
| 11.14 | F | Não conforme | Sem instalador de servidor para terceiros: o produto roda hospedado (Dokploy). Vira "decidido diferente" se o dono registrar a decisão (pedido no fim) |
| 11.15 | F | Não conforme | Sem instalador de servidor para terceiros: o produto roda hospedado (Dokploy). Vira "decidido diferente" se o dono registrar a decisão (pedido no fim) |
| 11.16 | F | Não conforme | Sem instalador de servidor para terceiros: o produto roda hospedado (Dokploy). Vira "decidido diferente" se o dono registrar a decisão (pedido no fim) |
| 11.17 | F | Não conforme | Sem instalador de servidor para terceiros: o produto roda hospedado (Dokploy). Vira "decidido diferente" se o dono registrar a decisão (pedido no fim) |
| 11.18 | F | Não conforme | Sem instalador de servidor para terceiros: o produto roda hospedado (Dokploy). Vira "decidido diferente" se o dono registrar a decisão (pedido no fim) |
| 11.19 | F | Não conforme | Sem instalador de servidor para terceiros: o produto roda hospedado (Dokploy). Vira "decidido diferente" se o dono registrar a decisão (pedido no fim) |
| 11.20 | F | Não conforme | Sem instalador de servidor para terceiros: o produto roda hospedado (Dokploy). Vira "decidido diferente" se o dono registrar a decisão (pedido no fim) |
| 11.21 | F | Não conforme | Sem instalador de servidor para terceiros: o produto roda hospedado (Dokploy). Vira "decidido diferente" se o dono registrar a decisão (pedido no fim) |
| 11.22 | F | Não conforme | Sem instalador de servidor para terceiros: o produto roda hospedado (Dokploy). Vira "decidido diferente" se o dono registrar a decisão (pedido no fim) |
| 11.23 | F | Não conforme | Sem instalador de servidor para terceiros: o produto roda hospedado (Dokploy). Vira "decidido diferente" se o dono registrar a decisão (pedido no fim) |
| 11.24 | F | Não conforme | Sem instalador de servidor para terceiros: o produto roda hospedado (Dokploy). Vira "decidido diferente" se o dono registrar a decisão (pedido no fim) |
| 11.25 | F | Não conforme | Sem instalador de servidor para terceiros: o produto roda hospedado (Dokploy). Vira "decidido diferente" se o dono registrar a decisão (pedido no fim) |

## 12. Distribuição — capítulo 12

| Nº | Nível | Resultado | Evidência |
|---|---|---|---|
| 12.1 | F | Não conforme | Nenhum serviço tem imagem publicada: o Dokploy constrói da fonte (Railpack) |
| 12.2 | F | Não conforme | Sem instalador de servidor para terceiros: o produto roda hospedado (Dokploy). Vira "decidido diferente" se o dono registrar a decisão (pedido no fim) |
| 12.3 | F | Não conforme | A produção acompanha o topo do ramo `producao`, sem número de versão do servidor |
| 12.4 | F | Não conforme | Não há imagem publicada; a versão do agente mora em três lugares (`updater.py`, `installer.iss`, `package.json`) |
| 12.5 | F | Não conforme | Não há imagens nem arquiteturas declaradas |
| 12.6 | F | Não conforme | As etiquetas são criadas à mão com `gh release create` (fluxo do agente no `CLAUDE.md`) |
| 12.7 | F | Não conforme | O `docs/CHANGELOG.md` é editado à mão, sem fragmentos nem cerca |
| 12.8 | F | Não conforme | Idem 12.7 |
| 12.9 | L | Não conforme | Idem 12.6 |
| 12.10 | F | Não conforme | Na prática é tudo em português, mas o idioma não está declarado |
| 12.11 | F | Não medido | Não conferi o roteiro de corte |
| 12.12 | L | Não conforme | Sem instalador de servidor para terceiros: o produto roda hospedado (Dokploy). Vira "decidido diferente" se o dono registrar a decisão (pedido no fim) |
| 12.13 | L | Não conforme | Sem instalador de servidor para terceiros: o produto roda hospedado (Dokploy). Vira "decidido diferente" se o dono registrar a decisão (pedido no fim) |
| 12.14 | L | Não conforme | Sem instalador de servidor para terceiros: o produto roda hospedado (Dokploy). Vira "decidido diferente" se o dono registrar a decisão (pedido no fim) |
| 12.15 | L | Não conforme | Sem instalador de servidor para terceiros: o produto roda hospedado (Dokploy). Vira "decidido diferente" se o dono registrar a decisão (pedido no fim) |
| 12.16 | L | Não conforme | Não há imagens publicadas |
| 12.17 | L | Não conforme | Idem 12.6 |
| 12.18 | L | Não conforme | Idem 12.16 |
| 12.19 | F | Não se aplica | Não há atualizador que troque configuração montada |
| 12.20 | L | Não conforme | Não há corte de versão do servidor |
| 12.21 | L | Não conforme | Sem instalador de servidor para terceiros: o produto roda hospedado (Dokploy). Vira "decidido diferente" se o dono registrar a decisão (pedido no fim) |

## 13. Método — capítulo 00

| Nº | Nível | Resultado | Evidência |
|---|---|---|---|
| 13.1 | F | Não conforme | Não há `docs/fundacao/` nem desenho da fundação |
| 13.2 | F | Não conforme | Idem 13.1 |
| 13.3 | F | Não conforme | Não há parecer de revisão fria guardado |
| 13.4 | F | Não conforme | Idem 13.3 |
| 13.5 | F | Não conforme | O produto está em produção sem registro de instalação real com evidência |
| 13.6 | L | Não conforme | Nenhuma lição devolvida |
| 13.7 | F | Não conforme | Não há registro de ponta a ponta |
| 13.8 | F | Não conforme | Não há registro do uso pelo dono |
| 13.9 | F | Não conforme | Não há lista do que está configurado e não exercitado |

## 14. Site — capítulo 13

| Nº | Nível | Resultado | Evidência |
|---|---|---|---|
| 14.1 | L | Não conforme | Não há site do produto |
| 14.2 | L | Não conforme | Não há site do produto |
| 14.3 | L | Não conforme | Não há site do produto |
| 14.4 | L | Não conforme | Não há site do produto |
| 14.5 | L | Não conforme | Não há site do produto |
| 14.6 | L | Não conforme | Não há site do produto |
| 14.7 | L | Não conforme | Não há site do produto |
| 14.8 | L | Não conforme | Não há site do produto |
| 14.9 | L | Não conforme | Não há site do produto |
| 14.10 | L | Não conforme | Não há site do produto |
| 14.11 | L | Não conforme | Não há site do produto |
| 14.12 | L | Não se aplica | Um idioma só |
| 14.13 | L | Não conforme | Não há site do produto |
| 14.14 | L | Não conforme | Não há site do produto |

## 15. Equipe autônoma — capítulo 14

| Nº | Nível | Resultado | Evidência |
|---|---|---|---|
| 15.1 | L | Não conforme | Não há equipe e não há decisão escrita de não ter, com quem faz cada papel |
| 15.2 | L | Não conforme | Não há equipe e não há decisão escrita de não ter, com quem faz cada papel |
| 15.3 | L | Não conforme | Não há equipe e não há decisão escrita de não ter, com quem faz cada papel |
| 15.4 | L | Não conforme | Não há equipe e não há decisão escrita de não ter, com quem faz cada papel |
| 15.5 | L | Não conforme | Não há equipe e não há decisão escrita de não ter, com quem faz cada papel |
| 15.6 | L | Não conforme | O dono passa direto pela regra da `producao` (`CLAUDE.md`), e o PR #10 entrou sem revisão de outra pessoa ou agente |
| 15.7 | L | Não conforme | Não há equipe e não há decisão escrita de não ter, com quem faz cada papel |
| 15.8 | L | Não conforme | Não há equipe e não há decisão escrita de não ter, com quem faz cada papel |
| 15.9 | L | Não conforme | Não há equipe e não há decisão escrita de não ter, com quem faz cada papel |
| 15.10 | L | Não conforme | Não há equipe e não há decisão escrita de não ter, com quem faz cada papel |
| 15.11 | L | Não conforme | Não há equipe e não há decisão escrita de não ter, com quem faz cada papel |
| 15.12 | L | Não conforme | Não há equipe e não há decisão escrita de não ter, com quem faz cada papel |
| 15.13 | L | Não conforme | Não há equipe e não há decisão escrita de não ter, com quem faz cada papel |
| 15.14 | L | Não conforme | Não há equipe e não há decisão escrita de não ter, com quem faz cada papel |
| 15.15 | L | Não conforme | Não há equipe e não há decisão escrita de não ter, com quem faz cada papel |
| 15.16 | L | Não conforme | Não há equipe e não há decisão escrita de não ter, com quem faz cada papel |
| 15.17 | C | Não se aplica | O roteiro não depende do mercado |
| 15.18 | C | Não se aplica | Não há equipe de manutenção |

## Pedido de decisão ao dono

**Produto hospedado ou instalável por terceiros?** As seções 2, 11, 12, 14 e 15 supõem que cada pessoa instala o servidor. Se o Trilan Backups continua hospedado pelo dono, um registro de decisão (alternativa da Fábrica, por que não, custo de divergir) transforma esses itens em "decidido diferente".
Padrão se não houver resposta: tratar como hospedado e escrever esse registro, porque é o que acontece hoje.

## Para a Fábrica

- **Falta um perfil para produto hospedado com código público.** A lista supõe instalação por terceiros. Num serviço hospedado, dezenas de itens F viram "não conforme" sem dizer nada de útil. Sugestão: um campo "modelo de entrega" no desenho, com a lista de itens que cada modelo dispensa.
- **Os itens do parceiro (2.1–2.5, 2.17–2.19) não dizem a condição.** Eles são F sem condição, mas só fazem sentido quando há parceiro de distribuição. Medi como "não se aplica", o que a régua não prevê para item F.
- **A numeração está fora de ordem** (2.16 antes de 2.11, 5.20 e 5.21 antes de 5.15, 9.11 antes de 9.10). Isso confunde quem mede pela ordem.
- **Defeito que a lista não pegaria:** um teste de isolamento que existe mas é pulado no CI por falta de variável. O item 7.4 pede que o teste "tente atravessar", mas não que ele rode no CI e falhe se for pulado.

Essas lições não foram enviadas ao repositório da Fábrica: abrir a contribuição depende do dono.
