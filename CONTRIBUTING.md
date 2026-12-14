# Como contribuir

Este guia vale para quem já tem acesso ao projeto: o dono, a colaboradora e os testadores. O código é visível, mas
a licença é proprietária (`LICENSE`, `docs/adr/0002-licenca-proprietaria.md`): contribuir de fora exige autorização
do dono, e o jeito de pedi-la é **a confirmar pelo dono**.

Idioma: português do Brasil, em código novo, mensagens para o usuário, commits e documentos. Termos técnicos
consagrados ficam em inglês (`token`, `webhook`, `upload`, `backup`). Detalhes em `docs/CONVENCOES.md`.

## Antes de começar

Leia, nesta ordem:

1. `README.md`: visão geral, pastas e como rodar localmente.
2. `docs/CONVENCOES.md`: glossário (Cliente é `client_groups`, Máquina é `clients`, Equipamento é `nvrs`) e onde
   cada arquivo fica. Leia antes de criar módulo, rota ou pasta.
3. `PROJECT_SPEC.md`: regras (REGRA-xxx), decisões, banco, rotas e variáveis. Mudou arquitetura, banco, API ou
   contrato com o agente: atualize o documento no mesmo pull request.
4. `docs/adr/`: decisões já tomadas. Se a sua mudança contraria uma delas, fale com o dono antes.

## Ramos e fluxo

| Ramo | Quem usa | Como o código chega à produção |
|---|---|---|
| `isaque` (repositório privado) | O dono | Merge auditado de colaboradores, depois `./server/deploy_producao.ps1` |
| `helena` | A colaboradora | Pull request `helena` para `producao`, com CI verde e auto-merge (`tools/publicar_producao.ps1`) |
| `integracao-equipamentos` | Testadores | O dono faz o merge auditado em `isaque`. Não vai direto à produção |
| `producao` | Ninguém empurra direto | É o que o Dokploy põe no ar. O GitHub recusa push direto de quem não é administrador |

O passo a passo de quem publica pelo ramo `helena` está em `docs/PUBLICAR_NA_PRODUCAO.md`. Resumo:

1. Trabalhe no seu ramo e faça o commit com a entrada nova no **topo** do `docs/CHANGELOG.md` (data, problema,
   correção, arquivos). Não reescreva entradas antigas.
2. Rode `./tools/publicar_producao.ps1`. Ele traz a `producao`, envia o seu ramo, abre o pull request e liga o
   auto-merge.
3. O CI roda. Com tudo verde, o GitHub faz o merge e o último job faz o deploy do Backend e depois do Frontend
   (10 a 15 minutos). Com algum job vermelho, nada vai ao ar. Corrija e rode de novo; o mesmo PR é aproveitado.

Não há aprovação humana obrigatória: o CI é o portão (`docs/adr/0003-publicacao-sem-revisao-humana-obrigatoria.md`).
Por isso a revisão do que o CI não vê é de quem publica: `models.py` e a lista de migrações em `main.py` (nada de
migração destrutiva), os arquivos `server/docker-compose*.yml`, `server/nginx/nginx.conf`, os `requirements*.txt`,
os `.env*`, arquivos soltos na raiz e binários.

Versão nova do agente: suba a versão nos três lugares (`agent/src/application/updater.py`, `agent/installer.iss` e
`server/dashboard/package.json`) e siga a seção "Versão nova do agente" de `docs/PUBLICAR_NA_PRODUCAO.md`.

## O que o CI confere

O arquivo é `.github/workflows/ci.yml`. Os nomes dos jobs são os checks exigidos pelo ruleset da `producao`: não os
renomeie sem atualizar o ruleset.

| Job | O que faz |
|---|---|
| **Regras da auditoria de merge** | Roda `tools/verificar_regras.py` nas linhas acrescentadas entre a base e o commit. **Reprova** segredo (chave `sk_trilan_`, chave privada, token do GitHub, chave AWS), arquivo de credencial e binário grande. **Avisa** de data com fuso (REGRA-001), rota sem filtro de conta (REGRA-010), `verify=False` novo no agente e a senha padrão de câmera. Depois roda a varredura de segredos com `gitleaks` (versão fixa e SHA-256 conferido, regras em `.gitleaks.toml`) sobre o intervalo de commits |
| **API (pytest)** | `pip install -r requirements-dev.txt` e `python -m pytest tests` em `server/api`, com Python 3.11 e SQLite em memória. Num passo à parte roda o teste de isolamento entre contas contra um PostgreSQL do próprio job e **falha se o teste for pulado** |
| **Agente (unittest, Windows)** | `python -m unittest discover -s tests` em `agent`, com Python 3.14 num executor Windows |
| **Painel (tipos + build)** | `npm ci` e `npm run build` (`tsc --noEmit` e `vite build`) em `server/dashboard`, com Node 20 |
| **Deploy no Dokploy** | Só num push em `producao` (não em PR), depois dos quatro verdes. Faz o deploy do Backend e do Frontend, um de cada vez |

A varredura de segredos e o teste de isolamento em PostgreSQL entraram em 14/12/2026 (itens 5.17 e 7.4 do relatório de
conformidade). Não são jobs novos: cada um é um passo dentro de um dos jobs acima, para não mudar os nomes dos checks
exigidos pelo ruleset.

## Regras que barram o merge

O CI só avisa de algumas, mas o merge não passa com elas violadas. Quem revisa (o dono, ou quem publica) corrige
antes.

- **REGRA-001, datas**: no servidor, toda data gravada no banco é `datetime.utcnow()` (naive, em UTC). Nada de
  `datetime.now()` nem `timezone`, exceto os casos documentados. Para comparar, use `services/datas.para_utc_naive`.
- **REGRA-010, isolamento por conta**: toda rota nova ou alterada em `server/api/routers` recebe `ctx`
  (`get_contexto`) e busca Cliente e Máquina por `obter_cliente`, `obter_maquina` ou `filtrar_por_conta`. Nada de
  `db.query(Customer|Machine|NVR|Backup)` sem filtro de conta, nem `verify_admin_token` em rota nova de dados de
  conta. Recurso de outra conta responde 404. Rota nova que exponha dados de conta ganha um caso em
  `server/api/tests/test_isolamento_contas.py`.
- **REGRA-002**: a tabela de equipamentos continua se chamando `nvrs`.
- **REGRA-004**: senhas de equipamento e de ZIP são cifradas com Fernet antes de ir ao banco.
- **REGRA-007**: coluna ou tabela nova entra por `ALTER TABLE` ou `CREATE TABLE IF NOT EXISTS` no `main.py`, com
  verificação de existência. Sem `drop_all`, sem migração destrutiva (plano de mudança em
  `docs/adr/0004-schema-sem-migrations.md`).
- **REGRA-008 e 009**: SHA-256 de executável em minúsculas; versão do agente no formato `X.Y.Z`.
- **Segredos**: nenhuma senha, chave, token nem credencial de equipamento no repositório, que é público.

## Como rodar os testes

```bash
# API (dependências em server/api/requirements-dev.txt)
cd server/api
python -m pytest tests -q

# Agente (no Windows; o venv é criado por agent/build.ps1)
cd agent
venv\Scripts\python.exe -m unittest discover -s tests

# Painel
cd server/dashboard
npm install
npm run typecheck
npm run build
```

O teste de isolamento entre contas (`test_isolamento_contas.py`) usa o PostgreSQL, não o SQLite. Ele só roda com
`TRILAN_TESTE_ISOLAMENTO=1` e um `DATABASE_URL` de PostgreSQL de teste. **Nunca rode contra o banco de produção**:
ele cria e apaga registros. O jeito local é o container do ambiente local
(`docker compose -f server/docker-compose.local.yml`, ver `README.md`). Nunca use `docker compose down -v`: apaga o
banco local.

Em testes novos, evite `datetime.now()` e datas ou portas soltas no meio do teste: defina o relógio e os valores
num lugar só (constante ou fixture). O `conftest.py` já define as variáveis de ambiente mínimas.

## Convenções de código

- Python e API: `docs/CONVENCOES.md` (nomes em português sem acento, `detail` de erro em português com acento,
  docstring de uma linha em toda rota, que vira a descrição da ferramenta no MCP).
- FastAPI 0.111 e SQLAlchemy 2.0 síncrono. Não migrar para SQLModel nem HTTPX (`docs/adr/0006-stack.md`).
- Painel: React 18, Vite e TypeScript. Funções de API em `src/api/`, cores pelos tokens do CSS
  (`docs/fundacao/design-system.md`), sem biblioteca de UI nova sem decisão.
- Skills do projeto, com o passo a passo de rota, agente e widget: `.claude/skills/` (Claude Code) e `.agents/skills/`
  (Gemini). Ao mudar uma skill de conteúdo comum, atualize as duas cópias.

## Quando perguntar ao dono antes

Mudança de pilha, de licença ou de forma de publicar; contato novo com serviço de fora
(`docs/fundacao/contatos-externos.md`); mudança numa REGRA-xxx; migração de banco que não seja acrescentar coluna;
qualquer coisa que possa apagar dados de clientes. Essas viram uma ADR (ver `GOVERNANCE.md`).

## Resposta e prazos

Canal para dúvidas e para relatar problemas de contribuição, quem responde e em quanto tempo: **a confirmar pelo
dono**. Falhas de segurança seguem `SECURITY.md`, não este guia.
