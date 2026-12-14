# Pendências da fundação

O que o relatório de conformidade de 14/12/2026 (`docs/fundacao/conformidade-2026-12-14.md`) apontou como "Não conforme" ou "Não
medido" e **que a rodada de 14/12/2026 não resolveu**, cada um com o próximo passo. Também resolve o item 13.9
("o que está configurado e não foi exercitado", seção 3 deste arquivo). Níveis: **F** (fundamental), **C**
(condicional), **L** (de lançamento), como no relatório.

Revisar esta lista a cada rodada. Um item sai da tabela quando o próximo passo vira realidade e o relatório seguinte o
mede como conforme.

## 1. O que a rodada de 14/12/2026 resolveu ou encaminhou

| Itens | O que foi feito | O que ainda falta |
|---|---|---|
| 1.1 a 1.5, 1.7 | `VISION.md` com tese, crenças, públicos, palavra central, antiobjetivos, três tipos de "não" e a tabela de provas | O dono confirmar a palavra central e as linhas marcadas "a confirmar pelo dono" |
| 2.6, 9.8 | `GOVERNANCE.md` (papéis, ADR, dados pessoais, retenção) | O dono preencher o responsável por dados pessoais, o prazo de pedidos de titulares e a retenção dos ZIPs |
| 2.7 | `docs/fundacao/contatos-externos.md` | Verificação automática de contato novo; decidir a CDN da documentação da API |
| 2.8, 2.13 | `docs/fundacao/custos.md` | O dono preencher os valores ("a preencher") |
| 3.1, 3.5 | `docs/adr/` com 7 registros; a peça de maior risco no 0006 | O dono confirmar que a peça escolhida (atualização automática do agente) é essa |
| 4.1, 4.2, 4.7 | `docs/fundacao/design-system.md`, com proibições e a aprovação de 14/12/2026 | A "cerca" de verdade no CI (item 4.3 abaixo) |
| 4.5 | Fontes servidas pelo painel (`docs/adr/0007-fontes-locais-e-contatos-externos.md`) | Conferir no `index.html` que não resta chamada a Google Fonts |
| 5.7 | `docs/adr/0005-agente-por-consulta-periodica.md` | — |
| 5.17 | Varredura de segredos com `gitleaks` no CI, como passo do job `Regras da auditoria de merge` (nesta rodada; regras em `.gitleaks.toml`, só o intervalo de commits do push ou PR) | Rodar uma vez sobre o histórico inteiro, para achar segredo antigo (IC-013); o passo atual não o faz |
| 6.7 | Limite de login por /64 no IPv6 e varredura das chaves vencidas (nesta rodada) | Ver teste `test_limite_login.py` no CI |
| 6.9 | `SECURITY.md` | Canal de relato e prazo, "a confirmar pelo dono" |
| 7.4 | Teste de isolamento rodando contra PostgreSQL no CI, como passo do job `API (pytest)`; o passo falha se o teste for pulado (nesta rodada) | Fazer o teste ler o catálogo de rotas, em vez de um cenário fixo (parte do item 7.4) |
| 10.2 | `LICENSE`, `CONTRIBUTING.md`, `SECURITY.md`, `GOVERNANCE.md`, `VISION.md` | O relatório fala em "cinco arquivos" sem nomear. Se o quinto for um código de conduta (`CODE_OF_CONDUCT.md`), ainda falta. A confirmar pelo dono |
| 10.5, 15.6 | `docs/adr/0003-publicacao-sem-revisao-humana-obrigatoria.md` | Rever a decisão quando houver terceira pessoa com escrita |
| 10.12 | `CONTRIBUTING.md` | Canal, quem responde e prazo: "a confirmar pelo dono" |
| 12.10 | Idioma declarado em `CONTRIBUTING.md` (português do Brasil) | — |
| 13.1, 13.2 | `docs/fundacao/README.md` (mapa) e este arquivo | O desenho da fundação completo, se a Fábrica pedir mais |
| 13.9 | Seção 3 deste arquivo | — |

## 2. Itens que continuam abertos

### 2 e 3: negócio e pilha

| Item | Nível | Situação | Próximo passo |
|---|---|---|---|
| 2.9, 2.12 | F | Guia do implementador. O ADR 0001 os cobre, lendo "implementador" como parceiro de instalação | O dono decidir se os integradores que usam o painel precisam de um guia próprio (como cadastrar Máquina, instalar o agente, ler os avisos). Se sim, é um documento novo |
| 2.10 | F | Não medido: se a tela mostra o espaço de backup por conta e há teto | Conferir a tela e, se faltar, criar o item de produto (medir uso por conta) |
| 2.16 | F | Não medido: se algum caminho gasta com provedor por uso | Conferência caminho a caminho (a busca atual só achou SMTP, GLPI e GitHub) |
| 3.3 | F | Imagens-base com etiqueta móvel (`python:3.12-slim`, `node:20-alpine`, `nginx:1.25-alpine`, `python:3.14-slim-trixie`). Na produção o Railpack escolhe a base | Fixar as etiquetas dos Dockerfiles por versão exata (ou resumo `sha256`) e anotar a base que o Railpack usa em produção |
| 3.4 | F | Não medido: memória e disco da VPS | Medir e registrar em `docs/fundacao/custos.md`. A VM tem 5 GB e esgotou memória num build em 10/12/2026 |

### 4: design system

| Item | Nível | Situação | Próximo passo |
|---|---|---|---|
| 4.3 | F | 24 arquivos `.tsx` com `#rrggbb` ou `rgba(` soltos | Trocar pelos tokens tela a tela; depois um verificador no CI que reprove cor nova fora de `index.css` |
| 4.6 | F | Sem dicionário de textos; texto de tela direto nos componentes | Decidir o formato (arquivo de textos por área) e migrar aos poucos; ou registrar que não se faz (ADR) |
| 4.8, 4.9 | L | Sem pasta de marca nem imagem de capa | Criar `docs/marca/` com logotipo e cores; imagem de capa para o repositório |

### 5: engenharia

| Item | Nível | Situação | Próximo passo |
|---|---|---|---|
| 5.1 | F | Autoridade em `CLAUDE.md`, sem `AGENTS.md`; skills em duas pastas, copiadas à mão | Decidir o documento único de regras para as IAs (um `AGENTS.md` que os dois leiam), ou registrar a divisão atual em ADR |
| 5.2, 5.3, 5.4, 5.10 | F | Não medido: convenções do `CLAUDE.md` e do `CONVENCOES.md` contra `tools/verificar_regras.py`; definição de pronto; texto das regras contra o verificador | Ler cada convenção e marcar qual tem verificação automática e qual não tem; escrever a definição de pronto em duas listas |
| 5.5, 5.14, 5.20 | F, F, L | Schema por `create_all` e lista de `ALTER TABLE`; testes em SQLite; sem atualização testada a partir da versão anterior com dados | Plano em `docs/adr/0004-schema-sem-migrations.md` (Alembic). Pré-requisito: cópia do banco restaurada e testada (item 11.8). O CI usa PostgreSQL 16.4 no teste de isolamento e o `PROJECT_SPEC.md` diz PostgreSQL 15 na produção: alinhar as versões (a confirmar pelo dono qual é a real) |
| 5.6 | F | Lista de migrações central em `main.py`; rotas registradas à mão no mesmo arquivo | Parte sai com o Alembic (0004). Mover o registro de rotas para uma lista própria, em `routers/__init__.py` |
| 5.8, 5.9 | F | `DATABASE_URL` e `SECRET_KEY` sem padrão (bom), mas sem cerca; sem cerca das cercas | Teste que falhe se alguma variável obrigatória ganhar valor padrão; teste do `verificar_regras.py` |
| 5.11, 5.13 | F | Quatro checks separados, sem um que agregue; nenhum job diz se a causa da falha está na contribuição ou fora | Job final "CI verde" que dependa dos demais e seja o único exigido; mensagens que separem falha de contribuição de falha de infraestrutura |
| 5.15 | F | Não medido: caminho central de ponta a ponta (agente, backup, painel) | Existe `tools/teste_telemetria_nvr_e2e.py` (local). Colocar um e2e mínimo no CI |
| 5.16 | F | O CI não constrói imagem; quem constrói é o Dokploy (Railpack) | Rodar no CI um build de imagem de teste (ou o próprio Railpack) para pegar falha antes do deploy |
| 5.18 | F | Não medido: afirmações dos documentos | Conferir afirmação por afirmação; este conjunto novo de documentos entra na conferência |
| 5.19 | F | 29 usos de `datetime.now()` e `utcnow()` e 55 arquivos de teste com data ou porta literal | Relógio injetado nos testes (fixture) e datas definidas num lugar só |
| 5.21 | F | Sem teste de navegador no painel (o CI só roda o build) | Teste de navegador mínimo (Playwright): abrir, entrar, ver Máquinas. Há `tools/dashboards_ui/` como ponto de partida, só local |
| 5.22 | L | Não medido: substitutos de teste contra as peças reais | Comparar os falsos usados nos testes (NVR falso, SMTP, GLPI) com as respostas reais |

### 6: autenticação

| Item | Nível | Situação | Próximo passo |
|---|---|---|---|
| 6.1 | F | Sem tabela de decisões de autenticação | Escrever a tabela (login com e-mail, login legado só com senha, chave de agente, token de publicação, token MCP, link público) no `SECURITY.md` ou em ADR |
| 6.2 | F | 11 comparações de papel à mão (`papel ==`, `!=`, `in (`) em rotas e serviços | Trocar por `exigir_admin_conta` e `exigir_super_admin` (ou uma função de capacidade) e pôr o verificador no CI |
| 6.3, 6.5 | F | Não medido: instalação nova e execução | Rodar o primeiro acesso numa instalação limpa (ambiente local) e registrar |
| 6.4 | F | O primeiro acesso é o login legado com `ADMIN_PASSWORD` de variável de ambiente | Decidir o fluxo do primeiro administrador e, se mantido, registrar em ADR |
| 6.6 | F | Não medido: resposta igual para e-mail inexistente (por leitura está igual) | Teste automatizado que compara as três respostas, incluindo o tempo |
| 6.8 | F | Não medido: onde as senhas são gravadas. Verificado agora: senhas de equipamento, de ZIP e de `config_extra` passam por `encrypt`. **A senha do SMTP gravada em Configurações (tabela `settings`) é gravada como chega** (`routers/settings_router.py`) | Cifrar a senha do SMTP (e conferir os outros valores de `settings`) |
| 6.11 | C | Não medido: chaves de agente e tokens MCP, do início ao fim | Conferir "aparece uma vez" e "nunca em endereço" para cada tipo de token |
| 6.13, 6.14 | F | Não medido: testes de efeito de cada controle; não li | Mapear cada controle de segurança a um teste |

### 7: várias contas

| Item | Nível | Situação | Próximo passo |
|---|---|---|---|
| 7.1, 7.2 | F | 9 das 25 tabelas têm `conta_id`; as rotas filtram por conta uma a uma, sem porta única | Uma única porta de acesso a dados por conta (por exemplo uma função de consulta que sempre aplique o filtro) e lista de tabelas sem `conta_id`, com a razão de cada uma. RLS no PostgreSQL é uma opção (ADR-009 a deixou de fora) |
| 7.3 | F | Sem lista dos arquivos com acesso de sistema (sem filtro de conta) | Listar os pontos (tarefas de fundo, agente, rotas da plataforma) em `docs/fundacao/` e checar no CI |
| 7.6 | F | Chaves estrangeiras sem a conta na chave (como `clients.group_id` para `client_groups`) | Incluir a checagem de mesma conta no banco (restrição composta) ou no teste |
| 7.7, 7.8 | F | Não medido: posse de recursos compartilhados (versões do agente, configurações globais); rota pública `public_dashboard.py` | Ler rota por rota e registrar a regra de cada recurso compartilhado |
| 7.11 | C | A auditoria existe, mas nada no banco impede alterar ou apagar o registro | Tabela só de inclusão (sem `UPDATE` nem `DELETE` para o usuário da aplicação) ou cópia externa do registro |

### 8: administração

| Item | Nível | Situação | Próximo passo |
|---|---|---|---|
| 8.1, 8.11 | F | Sem `docs/fundacao/configuracao.md` e sem desenho do nível de cada configuração | Escrever: configuração da plataforma, da conta, do Cliente, da Máquina e do Equipamento, e quem edita cada uma |
| 8.2, 8.5, 8.6, 8.8, 8.9, 8.12 | F | Não medido: criar, editar, remover cada entidade; fluxos de usuários; rota por rota | Roteiro de conferência manual por entidade, e depois teste automatizado |
| 8.3 | F | Sem teste que amarre as telas ao menu | Teste de navegador (5.21) que percorra o menu |
| 8.4 | F | Não medido: tela de saúde do próprio sistema (a que existe é a da Máquina) | Procurar a tela. Se faltar, criar uma de saúde da API, do banco e do armazenamento |
| 8.7 | C | Não medido: escopo de leitura e escrita do super admin | Conferir |
| 8.10 | F | Existe teste de conexão de equipamento; guias do lado do terceiro não conferidos | Verificar o guia por tipo de equipamento |

### 9: doutrinas

| Item | Nível | Situação | Próximo passo |
|---|---|---|---|
| 9.1 a 9.4, 9.9, 9.11 | F | Doutrinas não escritas | O dono escolher quais doutrinas valem (por exemplo "backup só conta se conferido", presente na `VISION.md`) e escrever cada uma com um teste ou verificação |
| 9.5, 9.6 | F | Não medido | Executar quando houver doutrina escrita |
| 9.10 | F | Sem skill de doutrina | Criar a skill em `.claude/skills/` e `.agents/skills/` depois das doutrinas |

### 10: contribuição

| Item | Nível | Situação | Próximo passo |
|---|---|---|---|
| 10.1 | F | O repositório é de uma conta de pessoa (`owner.type = User`) | Decidir se vai para uma organização do GitHub |
| 10.3 | F | Sem regras de produto escritas | Escolher entre as REGRA-xxx do `PROJECT_SPEC.md` as que são regra de produto e publicá-las em lista própria |
| 10.4, 10.9 | F | Sem formato de pedido de decisão nem modelo de contribuição | Modelos de issue e de pull request em `.github/` |
| 10.6, 10.7 | F | Sem skill de contribuição nem ferramentas do contribuidor | Skill de contribuição e um script que rode as checagens do CI localmente |
| 10.8 | F | Sem workflow de acolhida | Workflow que responda ao primeiro PR com o guia (`CONTRIBUTING.md`) |
| 10.10 | F | Skills copiadas à mão em duas pastas, sem fonte neutra nem cerca | Fonte única e um verificador que compare as cópias |

### 11 e 12: instalação, backup do banco e versões

| Item | Nível | Situação | Próximo passo |
|---|---|---|---|
| 11.8 | F | Não medido: como o banco de produção é copiado; sem restauração conferida | **Prioridade.** Definir a cópia do banco (quem, quando, onde) e fazer uma restauração de teste. É pré-requisito do plano do Alembic |
| 11.10 | F | Não medido: sem comando de diagnóstico do servidor | Rota ou script de diagnóstico (versão, banco, armazenamento, agentes online) |
| 11.12 | F | Não medido: rota de versão da API | Conferir se existe; se não, criar `GET /api/v1/versao` |
| 12.4 | F | Versão do agente mora em três lugares (`updater.py`, `installer.iss`, `package.json`); sem versão do servidor | O `build.ps1` já confere os três. Decidir se o servidor passa a ter versão |
| 12.6, 12.17 | F, L | Tags e releases criadas à mão com `gh release create` | Script de release do agente que crie a tag e confira os hashes (parte do passo a passo do `CLAUDE.md`) |
| 12.7, 12.8 | F | `docs/CHANGELOG.md` editado à mão, sem fragmentos nem cerca | Aceitar o formato atual e registrar em ADR, ou criar fragmentos por pull request |
| 12.9 | L | Idem 12.6 | Idem 12.6 |
| 12.11 | F | Não medido: roteiro de corte de versão | Conferir o roteiro do `CLAUDE.md` contra o que se faz |

### 13: método

| Item | Nível | Situação | Próximo passo |
|---|---|---|---|
| 13.3, 13.4 | F | Sem parecer de revisão fria guardado | Pedir uma revisão de fora da fundação e guardar o parecer em `docs/fundacao/` |
| 13.5, 13.7, 13.8 | F | Produção sem registro de instalação real, de ponta a ponta e do uso do dono | Registrar um roteiro de ponta a ponta numa conta nova (criar conta, Máquina, Equipamento, backup, e-mail, painel), com data e evidência |
| 13.6 | L | Nenhuma lição devolvida à Fábrica | O dono abrir a contribuição com as sugestões do relatório ("Para a Fábrica") |

### Seções cobertas pelo ADR 0001 (produto hospedado)

Uma linha por seção. Os itens exatos estão em `docs/adr/0001-produto-hospedado.md`.

| Seção | Cobertura |
|---|---|
| 2 (parceiro) | Itens 2.1 a 2.5, 2.9, 2.11, 2.12, 2.14, 2.15, 2.17 a 2.19: decidido diferente |
| 11 (instalação) | Itens 11.1 a 11.7, 11.9, 11.11, 11.13 a 11.25: decidido diferente. 11.8, 11.10 e 11.12 estão acima |
| 12 (distribuição) | Itens 12.1, 12.2, 12.3, 12.5, 12.12 a 12.16, 12.18, 12.20, 12.21: decidido diferente. 12.4, 12.6 a 12.11 e 12.17 estão acima |
| 14 (site) | Itens 14.1 a 14.11, 14.13, 14.14: decidido diferente. Se o dono quiser um site, sai do ADR e entra aqui |
| 15 (equipe) | Itens 15.1 a 15.5 e 15.7 a 15.16: decidido diferente. O 15.6 está no ADR 0003 |

## 3. Configurado e não exercitado (item 13.9)

Coisas que existem no código ou na configuração, mas que os documentos dizem não terem sido vistas funcionando com
equipamento ou serviço real. A tabela completa de "até onde foi provado" está em `VISION.md`.

| O que | Por que está aqui | Como exercitar |
|---|---|---|
| Leitura da controladora RAID (Dell PERC e MegaRAID) | Testada só com saídas de exemplo (changelog de dezembro/2026) | Rodar numa máquina com a controladora e o utilitário |
| Criar chamado no GLPI pelo painel | "Não testado contra o GLPI real" (changelog de 14/12/2026) | Abrir um chamado de teste numa entidade de teste |
| Agente no Windows 7 | Build separado novo (1.1.95) | Instalar numa máquina Windows 7 e ver o ping e uma atualização |
| Vigia que religa o serviço depois de queda de energia | "Não foi vista funcionando numa máquina instalada" (1.1.88) | Conferir a tarefa `TrilanAgentVigia` e o log numa máquina real |
| Apagar o `.tar` do PABX depois do backup | Testado com respostas simuladas (1.1.85) | Conferir no primeiro backup real |
| Restaurar um arquivo de backup de NVR Motorola | "Não testado: restaurar" (changelog de 24/11/2026) | Restaurar num NVR de teste |
| Restauração do banco da produção | Sem registro de teste (item 11.8) | Ver 11.8 |
| Antenas e centrais de alarme em clientes | Existem no código; o changelog não diz quem usa | O dono dizer onde rodam |
| Aviso de ONU offline e de sinal | Opcional por OLT; não diz quais contas ligaram | O dono dizer onde está ligado |
| Troca da imagem do container do Mikrotik pela OTA | A imagem é trocada por outra pessoa; a OTA do Linux recusa versões com biblioteca nova sem wheel | Ver `agent/README_MIKROTIK.md` |
| Limite de login por /64 em produção | Entra nesta rodada | Conferir nos testes e depois no ar |

## 4. Outras pendências achadas ao escrever os documentos

| O que | Onde | Próximo passo |
|---|---|---|
| Campo "retenção em dias" nas Configurações sem aplicação encontrada no código | `routers/settings_router.py`, `Settings.tsx` | Descobrir se algo aplica; se não, ou implementar a limpeza, ou tirar o campo |
| Pasta `lixeira/` sem prazo de esvaziar | `services/storage_service.py` | Definir prazo e rotina |
| Documentação da API (`/api/docs`) com scripts de CDN pública | Padrão do FastAPI | Servir localmente ou desligar em produção, e registrar |
| Lista de contatos externos sem verificação automática | `docs/fundacao/contatos-externos.md` | Verificador no CI que procure `requests`, `smtplib` e URLs novas |
| Segredos do histórico do git (IC-013) | `PROJECT_SPEC.md` | O dono decidir a troca dos segredos expostos |
| Atualização sem assinatura e `verify=False` no agente (IC-008, IC-009) | `PROJECT_SPEC.md` | O dono decidir (assinatura do executável, verificação do certificado) |
| Procedimento de rollback da produção | `docs/adr/0003-publicacao-sem-revisao-humana-obrigatoria.md` | Escrever o passo a passo |
| Procedimento de troca de `SECRET_KEY` e `FERNET_KEY` | `SECURITY.md` | Escrever e testar numa cópia |
| Como o dono autoriza contribuição de fora, e se colaboradores assinam algum termo | `CONTRIBUTING.md`, `docs/adr/0002-licenca-proprietaria.md` | O dono decidir |
