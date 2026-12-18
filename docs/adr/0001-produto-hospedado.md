# 0001 — O produto é hospedado pela Trilan, não instalável por terceiros

- **Data:** 14/12/2026
- **Status:** Aceito
- **Quem decidiu:** o dono do projeto

## Contexto

A Fábrica (a lista de referência usada na medição de conformidade de 14/12/2026, `docs/fundacao/conformidade-2026-12-14.md`)
supõe um produto aberto que cada pessoa instala no próprio servidor. Por isso tem seções sobre parceiro de
distribuição (2), instalação (11), distribuição de imagens e versões (12), site do produto (14) e equipe autônoma
(15).

O Trilan Integrations é outra coisa. A Trilan roda o servidor (no Dokploy), e os clientes recebem uma conta. Há um
agente instalado nas redes dos clientes, que se atualiza sozinho a partir do servidor. Várias contas dividem o mesmo
banco, e cada uma tem plano e validade controlados pela Trilan (ADR-009 no `PROJECT_SPEC.md`). O código é visível
no GitHub, mas isso serve à publicação (o Dokploy lê o repositório sem credencial) e à consulta, não à instalação
por terceiros (ver `0002-licenca-proprietaria.md`).

## Decisão

O Trilan Integrations é um serviço hospedado e operado pela Trilan. Não há versão instalável por terceiros, instalador de
servidor, imagem publicada, parceiro de distribuição, site do produto nem equipe autônoma de manutenção.

Quem usa o produto recebe uma conta (Integrador ou Cliente final) e instala só o agente nas próprias máquinas.

## Alternativas descartadas

| Alternativa (a da Fábrica) | Por que não |
|---|---|
| Produto aberto, instalável por qualquer pessoa, com instalador, imagens versionadas e atualizador | O valor do produto está no serviço central: contas, planos, validade, avisos por e-mail, atualização do agente e backups guardados num só lugar. Quem instalasse por conta própria perderia isso, e a Trilan teria de dar suporte a ambientes que não controla |
| Parceiros que implantam e revendem | Não há demanda registrada nos documentos nem estrutura para dar suporte a parceiros. Os integradores que usam o produto são clientes da Trilan, não revendedores com marca própria |
| Site público do produto com guia de instalação | Sem instalação por terceiros, não há o que ensinar. Fica a lista de possíveis ajustes em `docs/fundacao/pendencias.md` |
| Equipe autônoma de manutenção (papéis separados, filas, revisão cruzada) | A equipe real é pequena: o dono, uma colaboradora e as IAs que executam planos. Os papéis estão em `GOVERNANCE.md` |

## Custo de divergir

- A Fábrica não tem um modo para "serviço hospedado com código visível". Dezenas de itens dela ficam fora do
  modelo, e a pontuação de conformidade fica menor do que o trabalho feito justifica. A sugestão de um campo
  "modelo de entrega" está no relatório de conformidade, em "Para a Fábrica".
- A Trilan é o único ponto de operação: servidor, banco, backups guardados, atualização do agente e suporte.
  Custos e limites estão em `docs/fundacao/custos.md`.
- Ninguém de fora pode instalar, adaptar ou revender o produto. É consequência também da licença.
- Sem número de versão do servidor: a produção acompanha o topo do ramo `producao`. Só o agente tem versão
  (`X.Y.Z`, REGRA-009).
- O que falta para um cliente sair do serviço (exportar os próprios dados) não está definido. Registrado em
  `docs/fundacao/pendencias.md`.

## Itens da Fábrica que passam a "decidido diferente"

São 75 itens, cobertos por este registro:

| Seção da Fábrica | Itens | Assunto |
|---|---|---|
| 2 (modelo de negócio) | 2.1 a 2.5, 2.9, 2.11, 2.12, 2.14, 2.15, 2.17 a 2.19 | Parceiro, implementador, revenda e instalação de quem é de fora. Os itens 2.9 e 2.12 (guia do implementador) são lidos assim; a confirmar pelo dono se um guia para os integradores que usam o painel deve existir (pendência) |
| 11 (instalação) | 11.1 a 11.7, 11.9, 11.11, 11.13 a 11.25 | Instalador de servidor, assistente, atualização e desinstalação para terceiros |
| 12 (distribuição) | 12.1, 12.2, 12.3, 12.5, 12.12 a 12.16, 12.18, 12.20, 12.21 | Imagens publicadas, arquiteturas, versões do servidor e instalador. O Dokploy constrói da fonte (Railpack) |
| 14 (site) | 14.1 a 14.11, 14.13, 14.14 | Site do produto |
| 15 (equipe) | 15.1 a 15.5, 15.7 a 15.16 | Equipe autônoma de manutenção. O item 15.6 (revisão) tem registro próprio: `0003-publicacao-sem-revisao-humana-obrigatoria.md` |

Itens dessas seções que **não** estão cobertos (por exemplo 2.6, 2.7, 2.8, 2.13, 11.8, 11.10, 11.12, 12.4 e 12.6 a
12.11) continuam a ser tratados à parte, em `docs/fundacao/pendencias.md` ou nos documentos de fundação.

## Consequências

- Documentos de operação do serviço (custos, contatos externos, segurança, governança) ficam em
  `docs/fundacao/` e na raiz, e não em guias de instalação.
- Mudanças no servidor chegam a todos os clientes de uma vez, pelo deploy automático (`docs/PUBLICAR_NA_PRODUCAO.md`).
  Por isso o CI é o portão e o cuidado com migração de banco é maior (ver `0003` e `0004`).
- **Quando rever:** se algum terceiro pedir para operar o próprio servidor, se a licença mudar, ou se a Trilan
  quiser revender com marca própria.
