# Conformidade com a Fábrica: o banco de dados (14/12/2026)

Medido no commit `d0b8632a` (ramo `producao`). Régua: `~/.desklabs/fabrica`, commit `827e53c`.
Recorte: só os itens que tratam do banco (schema, isolamento entre contas, segredos, cópia de segurança, papéis).
O relatório geral do mesmo dia é `conformidade-2026-12-14.md`.

| Resultado | Itens |
|---|---|
| Conforme | 3 |
| Não conforme | 9 |
| Não se aplica | 2 |
| Decidido diferente | 0 |
| Não medido | 3 |
| **Total** | **17** |

## Como foi medido

- **Banco de produção: não medido.** A API do Dokploy respondeu `530` nas duas tentativas. Além disso, o Dokploy configurado nesta máquina (`dokploy.wellmfa.com.br`, em `~/.cerebro/dokploy.env`) não parece ser o que hospeda o Trilan Backups. O acesso ao da Trilan fica no `CLAUDE.local.md` de outra máquina. Não houve nenhuma conexão com o banco de produção.
- **Banco igual ao de produção, local.** Subi um PostgreSQL 16.2 portátil (`pgserver`, num ambiente de rascunho fora do repositório) e deixei a própria API criar o schema do zero (`create_all` mais as migrações de `main.py`). Não houve nenhum erro de migração. Saíram 25 tabelas, todas com chave primária.
- **Teste de isolamento rodado de verdade.** `tests/test_isolamento_contas.py`, com a variável `TRILAN_TESTE_ISOLAMENTO` ligada e esse Postgres, deu `1 passed in 9.91s`. Ele cria três contas (A, B e uma vencida) e tenta ler e escrever através delas pelas rotas.

## Resultado por item

| Nº | Nível | Resultado | Evidência |
|---|---|---|---|
| 5.5 | F | Não conforme | Não há migrations: `main.py` roda `Base.metadata.create_all` e uma lista de `ALTER TABLE` no próprio arquivo (linha 195 em diante). No Postgres novo funcionou sem erro, mas não há histórico nem volta |
| 5.14 | F | Não conforme | O CI cria o banco em SQLite em memória (`tests/conftest.py:18`), e o produto roda em PostgreSQL. As migrações de `main.py` são SQL de Postgres: no SQLite elas falham e o erro é só registrado (`Falha na migração (nvrs.ip VARCHAR(255))`, visto nesta medição) |
| 3.3 | F | Não conforme | O compose local usa `postgres:15-alpine`, uma etiqueta móvel. Não sei qual Postgres roda em produção (não medido) |
| 6.8 | F | Não conforme | As senhas de equipamento (`nvrs.password`), de câmera (`nvr_cameras.password`) e dos ZIPs (`clients.zip_password`, `client_groups.zip_password`) são gravadas cifradas com Fernet (`services/crypto_service.py`), em todos os caminhos de gravação achados por busca. Mas a **senha do SMTP fica em texto puro** na tabela `settings`: `routers/settings_router.py` grava o valor como veio. A rota não devolve a senha, mas quem lê o banco ou uma cópia dele a vê |
| 6.12 | F | Conforme | `auth.py:_montar_contexto` relê o usuário no banco a cada requisição e recusa conta inativa ou `token_versao` diferente |
| 7.1 | F | Não conforme | 9 das 25 tabelas têm `conta_id`. As outras chegam à conta pela máquina (`clients.conta_id`), e não há cerca |
| 7.2 | F | Não conforme | Não há porta única: cada rota faz `db.query` e aplica o filtro da conta |
| 7.4 | F | Não conforme | O teste **passa** contra o Postgres, mas tem duas falhas de forma: monta um cenário fixo em vez de ler o catálogo, e **no CI ele é pulado**, porque o job `API (pytest)` não define a variável `TRILAN_TESTE_ISOLAMENTO` ligada nem tem Postgres. Ao rodar junto com `test_isolamento_maquina.py`, ele caiu no SQLite e falhou (`no such table: usuarios`): um arquivo de teste antigo troca o banco do processo |
| 7.5 | F | Não se aplica | O banco não tem papéis separados para a aplicação |
| 7.6 | F | Não conforme | As chaves estrangeiras não levam a conta: por exemplo `nvrs.client_id → clients` e `backups.client_id → clients`. Nada no banco impede um equipamento de uma conta apontar para a máquina de outra; quem impede é o código |
| 7.10 | F | Não se aplica | Idem 7.5 |
| 7.11 | C | Não conforme | Há auditoria (`routers/auditoria.py`), e nada no banco impede alterar ou apagar o registro |
| 9.8 | F | Não conforme | Há `retention_days` nas configurações, mas não está escrito quem responde pelos dados pessoais (nomes, e-mails, imagens e senhas de câmera de clientes) nem como a retenção é executada |
| 11.8 | F | Não medido | Não sei como o banco de produção é copiado, nem se uma restauração já foi conferida |
| 11.18 | F | Não medido | Não sei com que usuário a API se conecta ao Postgres de produção (dono do banco ou papel restrito) |
| 12.19 | F | Não medido | Fora do recorte: não há atualizador que troque configuração montada |
| 6.15 | F | Conforme | As consultas que escolhem destinatário (`services/notificacoes.py:123`, `services/avisos_conta.py:36`) e o login conferem `Usuario.ativo` |
| 2.7 | F | Conforme | No recorte do banco: o banco não fala com fora. O que fala com fora (SMTP, GLPI, fontes) está no relatório geral |

## Achados de correção (fora da régua)

- **Chaves estrangeiras sem índice.** `nvrs.client_id`, `backups.client_id`, `nvr_cameras.nvr_id` e `historico_leituras.machine_id` não têm índice próprio (`pg_indexes`). Toda consulta por máquina e toda remoção em cascata varrem essas tabelas inteiras. Elas crescem com o tempo, sobretudo `backups` e os históricos.
- **`backups.client_id` com `NO ACTION`.** Remover uma máquina com backups falharia no banco. `routers/machines.py:263` apaga os backups antes, então funciona hoje, mas a regra está no código e não no banco.
- **Uma chave Fernet só, sem rotação.** Trocar a `FERNET_KEY` torna ilegíveis todas as senhas gravadas, e não há rotina para cifrar de novo.

## O que fazer primeiro

1. **Cifrar a senha do SMTP** como as outras (`services/segredos_config.py` já faz isso para outros campos).
2. **Rodar o teste de isolamento no CI com Postgres:** um serviço `postgres` no job da API, a variável `TRILAN_TESTE_ISOLAMENTO` ligada, e o teste falhar se for pulado.
3. **Conferir na produção** (precisa do acesso ao Dokploy da Trilan): se a porta do Postgres está fechada para fora, com que usuário a API conecta, e se existe cópia diária com uma restauração já testada.
4. **Índices** nas quatro chaves estrangeiras acima.
5. **Migrations de verdade** (Alembic, por carimbo de tempo), com o CI criando o banco por elas.

## Para a Fábrica

- **Um teste que existe e é pulado no CI** passa por todos os itens sem ser notado. Sugestão para o 7.4: "o teste roda no CI, e o CI reprova se ele for pulado".
- **A régua não pergunta pelo índice das chaves de isolamento.** A chave da organização sem índice não é falha de segurança, mas é o que faz o isolamento ficar caro e tentar alguém a contorná-lo.

Não abri contribuição no repositório da Fábrica: depende do dono.

## Depois da rodada de correção (14/12/2026, à tarde)

O texto acima é a medição; esta seção diz o que mudou no mesmo dia. Feito com subagentes (Haiku, Sonnet e Opus como
gerente) e conferido contra um PostgreSQL de teste e contra a produção (só leitura, menos a cópia do banco).

| Nº | Antes | Agora | O que mudou |
|---|---|---|---|
| 6.8 | Não conforme | Conforme | Senha do SMTP cifrada com Fernet, como as outras; o valor legado é cifrado na partida da API |
| 7.4 | Não conforme | Conforme | O CI já sobe um PostgreSQL e falha se o teste de isolamento for pulado (rodada da manhã); o teste agora cobre também a auditoria imutável |
| 7.11 | Não conforme | Conforme | Gatilho no banco barra alterar e apagar a auditoria (fora a poda de 365 dias e a exclusão da máquina) e o TRUNCATE de `agent_logs` |
| 9.8 | Não conforme | Parcial | `retention_days` agora é aplicado de verdade (antes não apagava nada). `docs/fundacao/dados-pessoais.md` inventaria os dados pessoais; os responsáveis seguem "a confirmar pelo dono" |
| 11.8 | Não medido | Conforme | Não havia cópia nenhuma do banco. Agora há `pg_dump` diário na VM (03:10), conferido, com rodízio semanal e mensal, indo ao OneDrive. Restauração testada num Postgres separado: 25 tabelas e contagens iguais às da produção |
| 11.18 | Não medido | Não conforme | A API conecta como `postgres`, superusuário e dono de tudo |
| 3.3 | Não conforme | Não conforme | Na produção, o banco usa a etiqueta móvel `postgres:18` (hoje 18.7). O compose local usa `postgres:15-alpine` |

Achados de correção:
- **Chaves estrangeiras sem índice:** corrigido, com 9 índices. `historico_leituras.machine_id` já era a primeira coluna de um índice único.
- **Uma chave Fernet só:** corrigido. `FERNET_KEYS_ANTIGAS` mais `server/api/tools/recifrar_segredos.py` permitem trocar a chave sem perder senhas.
- **Porta do Postgres na produção:** não está publicada na VM.

Ainda abertos (precisam de decisão ou de mexer no Dokploy):
1. **Papel restrito para a API (11.18, 7.5, 7.10).**
   - Criar um usuário sem superusuário, dono só do schema, e trocar o `DATABASE_URL` do Backend.
   - Sem isso, o gatilho da auditoria barra bug, mas não barra quem tem a senha do banco.
2. **Fixar a imagem do banco (3.3).** Trocar `postgres:18` por `postgres:18.7` no serviço do Dokploy e alinhar o compose local, que hoje está na 15 e exige migrar o volume.
3. **Cópia fora do prédio.** A VM, o servidor Windows e a pasta do OneDrive ficam no mesmo lugar. A cópia só sai quando o OneDrive envia, e ele só envia com a sessão do Administrator aberta. Para restaurar em outro servidor, a `FERNET_KEY` tem de estar guardada fora da VM.
4. **Isolamento no banco (7.1, 7.2, 7.6).** Seguem como antes: o isolamento está no código, não em chave composta nem em RLS.
5. **Migrations (5.5, 5.14).** Seguem como dívida, conforme o ADR 0004.
