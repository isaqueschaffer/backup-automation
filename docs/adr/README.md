# Registros de decisão (ADR)

Cada arquivo desta pasta registra uma decisão de arquitetura, de modelo de produto ou de processo: o que se
decidiu, o que foi descartado e quanto custa ter decidido assim. Servem para que ninguém precise adivinhar o motivo
de uma escolha, nem refazer uma discussão já encerrada.

## Formato

Um arquivo por decisão, nomeado `NNNN-assunto-em-minusculas.md`, com número de quatro dígitos em sequência. Toda
decisão tem estas partes, nesta ordem:

1. **Cabeçalho**: título, data, status (`Proposto`, `Aceito`, `Substituído por NNNN` ou `Cancelado`) e quem decidiu.
2. **Contexto**: o que obrigou a decidir.
3. **Decisão**: o que ficou valendo, em frases diretas.
4. **Alternativas descartadas**: o que foi considerado e por que não.
5. **Custo**: o que se paga por ter decidido assim. Sem esta parte a decisão não está registrada.
6. **Consequências**: o que muda no dia a dia e quando a decisão deve ser revista.

## Como uma decisão vira ADR

O passo a passo está em `GOVERNANCE.md`. Em resumo: o dono decide, e quem escreve o texto abre um pull request com o
arquivo novo e a linha no índice abaixo. O número é o próximo da sequência. Uma decisão que muda outra não apaga a
antiga: a antiga recebe o status `Substituído por NNNN`, e a nova explica o que mudou.

## Relação com os ADR do `PROJECT_SPEC.md`

O `PROJECT_SPEC.md` (seção 14) tem os ADR-001 a ADR-009 (data e hora sem fuso, nome da tabela `nvrs`, migrações
inline, OTA, nomenclatura Cliente e Máquina, binários fora do git, multi-contas). Eles continuam valendo onde estão
e não foram copiados para cá. Os ADR desta pasta usam quatro dígitos (0001, 0002...) para não se confundirem com
aqueles. O ADR-003 do `PROJECT_SPEC.md` (migrações inline) é o ponto de partida do 0004.

## Índice

| Nº | Decisão | Status | Data |
|---|---|---|---|
| [0001](0001-produto-hospedado.md) | O produto é hospedado pela Trilan, não instalável por terceiros | Aceito | 14/12/2026 |
| [0002](0002-licenca-proprietaria.md) | Licença proprietária: código visível, todos os direitos reservados | Aceito | 14/12/2026 |
| [0003](0003-publicacao-sem-revisao-humana-obrigatoria.md) | Publicação na produção sem revisão humana obrigatória, com o CI como portão | Aceito | 14/12/2026 |
| [0004](0004-schema-sem-migrations.md) | Schema do banco sem migrations por enquanto, com plano de migrar para Alembic | Aceito (dívida registrada) | 14/12/2026 |
| [0005](0005-agente-por-consulta-periodica.md) | O agente consulta o servidor a cada poucos segundos | Aceito | 14/12/2026 |
| [0006](0006-stack.md) | Pilha tecnológica e a peça de maior risco | Aceito | 14/12/2026 |
| [0007](0007-fontes-locais-e-contatos-externos.md) | Fontes servidas pelo próprio painel e lista de contatos com serviços de fora | Aceito | 14/12/2026 |

## Nota sobre os nomes dos arquivos

O `docs/CONVENCOES.md` pede nomes em minúsculas com hífen, e `MAIUSCULAS.md` só para os documentos de entrada. Os
arquivos da raiz `VISION.md`, `SECURITY.md`, `GOVERNANCE.md`, `CONTRIBUTING.md` e `LICENSE` seguem o nome que o
GitHub e a Fábrica reconhecem, e por isso são exceção.
