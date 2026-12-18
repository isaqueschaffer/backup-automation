# 0004 — Schema do banco sem migrations por enquanto, com plano de migrar para Alembic

- **Data:** 14/12/2026
- **Status:** Aceito, com dívida registrada
- **Quem decidiu:** o dono do projeto
- **Itens da Fábrica:** 5.5 e 5.14 (também toca 5.6 e 5.20)
- **Relacionado:** REGRA-007 e ADR-003 no `PROJECT_SPEC.md`

## Contexto

O banco é PostgreSQL 15. Quem cria e altera as tabelas é o `server/api/main.py`, na partida da API:

1. `Base.metadata.create_all` cria as tabelas que ainda não existem.
2. Uma lista de `ALTER TABLE ... ADD COLUMN` (e `CREATE TABLE IF NOT EXISTS`) roda em seguida. Cada item confere
   antes se a coluna existe (padrão obrigatório da REGRA-007).

A decisão original (ADR-003, 2025) foi não usar Alembic porque não havia um pipeline que rodasse
`alembic upgrade head` antes do deploy. Desde 09/12/2026 há CI e deploy automático, mas o deploy continua sendo um
redeploy do Application no Dokploy, sem passo separado de migração.

O CI testa a API em SQLite em memória (`tests/conftest.py`), criado por `create_all`. Esse caminho não é o da
produção: o SQLite não executa a lista de `ALTER TABLE`, e nenhum teste parte de um banco antigo e o atualiza. Nesta
rodada o CI passa a rodar também o teste de isolamento entre contas contra PostgreSQL (versão 16.4 no CI), o que
cobre só uma parte.

## Decisão

Manter `create_all` mais a lista de `ALTER TABLE` por enquanto. Registrar isto como **dívida técnica** e migrar para
Alembic conforme o plano abaixo. Até lá valem a REGRA-007 e a ADR-003 do `PROJECT_SPEC.md`: nada de migração
destrutiva, nada de `drop_all`, e toda coluna nova entra na lista com a verificação de existência.

## Alternativas descartadas

| Alternativa | Por que não agora |
|---|---|
| Alembic já nesta rodada | O banco de produção tem dados de clientes e nenhum teste de restauração (item 11.8). Um erro no ponto de partida do Alembic é difícil de desfazer. Primeiro vêm a cópia testada e o CI com PostgreSQL |
| Outra ferramenta de migração (por exemplo scripts SQL numerados à mão) | Mesmo trabalho do Alembic sem a geração de diferenças nem a checagem automática |
| Manter para sempre | A lista cresce, o CI não a exercita, e um erro nela só aparece na partida da produção |

## Custo

- Um erro de digitação num `ALTER TABLE` só aparece quando o Backend sobe na produção (o CI não o executa).
- Não há como voltar uma mudança de schema; só se escreve outra para a frente.
- Tabela existente que mude de tipo ou de restrição não é tratada pela lista (o `create_all` não altera tabelas
  existentes).
- Cada mudança de modelo exige disciplina manual: a lista em `main.py`, o `models.py` e o `PROJECT_SPEC.md` têm de
  andar juntos.

## Plano de migração para Alembic

Não executar fora desta ordem. Cada passo termina com o sistema funcionando.

1. **Pré-requisito: cópia testada.** O dono (ou quem tem acesso ao banco) faz uma cópia do banco de produção e a
   restaura num PostgreSQL de teste, confirmando que sobe com a API. Quem faz e onde: a confirmar pelo dono.
2. **Comparar o schema real com os modelos.** Gerar o schema da cópia (`pg_dump --schema-only`) e comparar com o
   `models.py`. Anotar diferenças de tipo, de nulo e de restrição. É o passo em que se descobre se o ponto de partida
   do Alembic vai bater.
3. **Introduzir a dependência sem usá-la.** Fixar `alembic` com versão compatível com SQLAlchemy 2.0.30 em
   `server/api/requirements.txt` (e conferir `requirements-dev.txt`). Criar a pasta `server/api/alembic/` com o
   `env.py` apontando para o `Base` de `database.py`.
4. **Revisão base.** Gerar a revisão `0001_base` com o schema atual. Em banco novo (local e CI) ela cria tudo. Na
   produção ela **não** é executada: roda-se `alembic stamp 0001_base`, que só grava o número da versão.
5. **Congelar a lista de `ALTER TABLE`.** Passa a não receber itens novos. Mudanças novas viram revisões do Alembic.
   A lista antiga só sai de `main.py` depois de um ciclo estável em produção.
6. **CI.** Um job cria o banco PostgreSQL do zero com `alembic upgrade head`, roda `alembic check` (modelos e
   revisões iguais) e roda os testes contra ele. O teste de isolamento em PostgreSQL já entra nesta rodada.
7. **Deploy.** Decidir se o `alembic upgrade head` roda na partida da API ou como etapa antes do redeploy no Dokploy.
   A confirmar pelo dono. A API usa um worker só (IC-010), o que evita duas migrações ao mesmo tempo.
8. **Desligar o `create_all`** em produção quando o Alembic for a única fonte do schema.

**Riscos:**

- `stamp` na revisão errada ou schema diferente do modelo: o Alembic passa a achar que está em dia quando não está
  (a comparação do passo 2 existe para isto).
- Duas fontes de verdade durante a transição (`create_all` e Alembic): por isso o passo 8 não pode ficar para depois
  sem data.
- Migração de dados em tabela grande (por exemplo `historico_leituras`) pode travar a partida. Revisões de dados
  devem ser separadas das de estrutura e testadas na cópia.
- O banco compartilha dados de várias contas. Toda revisão precisa preservar `conta_id` (REGRA-010).

**Quando:** depois de (a) a cópia do banco restaurada e conferida, (b) o job de PostgreSQL no CI estável e (c) uma
janela em que ninguém mais publique. Data: a confirmar pelo dono. Enquanto isso, esta dívida fica listada em
`docs/fundacao/pendencias.md` (itens 5.5, 5.14, 5.20).

## Consequências

- O `PROJECT_SPEC.md` (REGRA-007 e ADR-003) continua valendo até o passo 5. Quando o plano começar, deve ser
  atualizado junto com este registro.
- Quem publica mudança de `models.py` ou da lista em `main.py` revisa o diff à mão, como já manda
  `docs/PUBLICAR_NA_PRODUCAO.md`.
