# 0003 — Publicação na produção sem revisão humana obrigatória, com o CI como portão

- **Data:** 14/12/2026
- **Status:** Aceito
- **Quem decidiu:** o dono do projeto
- **Itens da Fábrica:** 10.5 e 15.6

## Contexto

Até 08/12/2026 só o dono punha código no ar. Em 09/12/2026 a colaboradora passou a publicar sozinha, para o dono
não ser o caminho obrigatório de toda mudança (`docs/PUBLICAR_NA_PRODUCAO.md`).

Hoje o ramo `producao` do repositório público tem o ruleset `producao-pr-com-ci`:

- quem não é administrador só altera o ramo por pull request;
- o PR precisa dos 4 checks do CI verdes (`Regras da auditoria de merge`, `API (pytest)`,
  `Agente (unittest, Windows)`, `Painel (tipos + build)`) e estar em dia com a `producao`;
- ninguém apaga nem reescreve o ramo;
- o número de aprovações exigidas é **zero** (`required_approving_review_count: 0`);
- o dono é administrador e passa direto (bypass).

O script `tools/publicar_producao.ps1` abre o PR e liga o auto-merge. O merge sai sozinho com o CI verde, e o último
job do CI faz o deploy do Backend e do Frontend. O PR #10 (visual novo do painel) entrou assim, só com o CI.

O relatório de conformidade (itens 10.5 e 15.6) pede revisão por outra pessoa ou agente antes de a mudança chegar
aos clientes.

## Decisão

O ramo `producao` aceita merge com o CI verde, sem aprovação humana. O dono mantém o bypass. O que o CI não cobre
fica na lista de revisão manual de quem publica (`docs/PUBLICAR_NA_PRODUCAO.md`: modelos, migrações, compose, nginx,
`requirements`, `.env` e arquivos soltos).

## Alternativas descartadas

| Alternativa | Por que não |
|---|---|
| Exigir 1 aprovação humana | Hoje só duas pessoas mexem no código. Para a colaboradora publicar, o dono teria de aprovar sempre, e o objetivo (ela não depender dele) acaba |
| Fila de merge (merge queue) | Resolve disputas entre vários PRs ao mesmo tempo. Com duas pessoas não há esse problema, e o CI já exige o ramo em dia |
| Revisão obrigatória por um agente de IA | Ainda não existe fluxo montado, e o agente erra. Pode ser um complemento futuro (por exemplo a revisão do PR por uma skill de revisão). Não decidido |
| Voltar a só o dono publicar | Era o estado anterior a 09/12/2026 |

## Custo

- **Não há uma segunda pessoa revendo antes de a mudança ir ao ar.** Um erro que o CI não pegue chega a todas as
  contas no deploy automático.
- O dono pode empurrar para a `producao` sem PR (bypass). Quem tem essa passagem decide sozinho o que vai ao ar.
- O CI cobre regras específicas do projeto, e não todo risco: ele não revisa lógica de negócio, nem desempenho, nem o
  banco de produção.
- Rollback: a confirmar pelo dono. Hoje não há um procedimento escrito; na prática se publica um commit que desfaz a
  mudança, com o mesmo tempo de deploy (10 a 15 minutos, `docs/PUBLICAR_NA_PRODUCAO.md`).

## Mitigação

- O CI roda sempre antes do deploy. Se estiver vermelho, nada vai ao ar.
- O job `Regras da auditoria de merge` (`tools/verificar_regras.py`) olha só as linhas acrescentadas e barra
  segredo, arquivo de credencial e binário grande. Avisa de data com fuso (REGRA-001), rota sem filtro de conta
  (REGRA-010), `verify=False` novo no agente e senha padrão de câmera.
- Nesta rodada (14/12/2026) entram mais dois controles, como passos dos jobs existentes: varredura de segredos com
  `gitleaks` (job `Regras da auditoria de merge`) e execução do teste de isolamento entre contas contra PostgreSQL
  (job `API (pytest)`), com falha se o teste for pulado. Antes ele era pulado no CI. O estado de cada um está em
  `docs/fundacao/pendencias.md` (itens 5.17 e 7.4).
- O que a colaboradora publica volta ao ramo `isaque` e passa pela auditoria de merge do `CLAUDE.md`, mesmo depois
  de já estar no ar.
- A lista de revisão manual de `docs/PUBLICAR_NA_PRODUCAO.md` cobre o que o CI não vê.

## Consequências

- A regra de 0 aprovações é uma escolha, não uma falha. Quem muda a regra (por exemplo, para exigir 1 aprovação)
  altera o ruleset no GitHub e atualiza este registro.
- **Quando rever:** quando houver uma terceira pessoa com acesso de escrita; depois de qualquer incidente na
  produção causado por uma publicação sem revisão; ou quando existir uma revisão automática por agente em que se
  confie.
