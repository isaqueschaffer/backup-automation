# Fundação do projeto

Mapa dos documentos que dizem **o que o Trilan Integrations é, como é decidido e até onde chega**. Nasceu da medição de
conformidade de 14/12/2026 (`conformidade-2026-12-14.md`, nesta pasta). Não substitui o `README.md` (como rodar), o
`PROJECT_SPEC.md` (estado atual: regras, banco, rotas) nem o `docs/CHANGELOG.md` (histórico).

## Por onde começar

| Quero saber... | Leia |
|---|---|
| O que o produto é, para quem, o que não é e até onde cada capacidade foi provada | [`VISION.md`](../../VISION.md) |
| Por que o sistema é assim (modelo hospedado, licença, publicação, banco, agente, pilha, fontes) | [`docs/adr/`](../adr/README.md) |
| Quem decide, como a decisão vira registro, quem responde por dados pessoais e por quanto tempo eles ficam | [`GOVERNANCE.md`](../../GOVERNANCE.md) |
| Como enviar código, o que o CI confere e quais regras barram o merge | [`CONTRIBUTING.md`](../../CONTRIBUTING.md) |
| O que o sistema protege, como relatar uma falha e o que cabe a cada um | [`SECURITY.md`](../../SECURITY.md) |
| A licença | [`LICENSE`](../../LICENSE) |
| Com que serviços de fora o sistema conversa | [`contatos-externos.md`](contatos-externos.md) |
| Como o painel deve ficar (cores, fontes, proibições) | [`design-system.md`](design-system.md) |
| O que custa operar | [`custos.md`](custos.md) |
| O que ainda falta fazer da fundação | [`pendencias.md`](pendencias.md) |

## Como os documentos se ligam ao relatório de conformidade

| Seção do relatório | Onde está |
|---|---|
| 1 Visão | `VISION.md` |
| 2 Modelo de negócio | `GOVERNANCE.md`, `custos.md`, `contatos-externos.md`; parceiro e instalação em `docs/adr/0001-produto-hospedado.md` |
| 3 Pilha | `docs/adr/0006-stack.md` |
| 4 Design system | `design-system.md`, `docs/adr/0007-fontes-locais-e-contatos-externos.md` |
| 5 Engenharia | `docs/adr/0004-schema-sem-migrations.md`, `docs/adr/0005-agente-por-consulta-periodica.md`, `CONTRIBUTING.md` |
| 6 e 7 Autenticação e várias contas | `SECURITY.md` |
| 9 Doutrinas (dados pessoais) | `GOVERNANCE.md` |
| 10 Contribuição | `LICENSE`, `CONTRIBUTING.md`, `docs/adr/0002-licenca-proprietaria.md`, `docs/adr/0003-publicacao-sem-revisao-humana-obrigatoria.md` |
| 11, 12, 14, 15 Instalação, distribuição, site, equipe | `docs/adr/0001-produto-hospedado.md` (o que cobre) e `pendencias.md` (o que não cobre) |
| 13 Método | este mapa e `pendencias.md` |

## Regras para manter estes documentos

- Mudou a decisão: ADR novo que substitui o antigo (ver `GOVERNANCE.md`). Nunca apague um ADR.
- Contato novo com serviço de fora: linha em `contatos-externos.md` no mesmo pull request.
- Serviço novo que gera custo: linha em `custos.md`.
- Resolveu um item de `pendencias.md`: tire a linha e registre no `docs/CHANGELOG.md`.
- Onde o texto diz "a confirmar pelo dono", o dono responde e quem editar o arquivo troca a marca pela resposta.
- Nada de senha, token, endereço interno ou credencial nesses arquivos: o repositório é público.
