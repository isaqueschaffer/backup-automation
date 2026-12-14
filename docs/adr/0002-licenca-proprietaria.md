# 0002 — Licença proprietária: código visível, todos os direitos reservados

- **Data:** 14/12/2026
- **Status:** Aceito
- **Quem decidiu:** o dono do projeto

## Contexto

O repositório `isaqueschaffer/backup-automation` é público e não tinha arquivo de licença (item 10.2 do relatório de
conformidade). Sem licença, a lei presume todos os direitos reservados, mas o texto não deixa isso claro para quem
lê.

O repositório é público por motivo prático. O Backend e o Frontend na produção são lidos pelo Dokploy como fonte Git
sem credencial (ramo `producao`), depois que o GitHub App antigo parou de funcionar ("Bad credentials", 25/11/2026).
As máquinas dos clientes também baixam as versões do agente das releases do mesmo repositório.

## Decisão

Licença proprietária, com todos os direitos reservados à Trilan. O código fica visível para consulta, mas ninguém
pode usar, copiar, modificar, distribuir nem oferecer como serviço sem autorização escrita. O texto está no arquivo
`LICENSE`, na raiz.

Dependências e fontes de terceiros seguem as próprias licenças. As fontes Inter e Plus Jakarta Sans, que o painel
serve (`server/dashboard/public/fonts/`), seguem a SIL Open Font License 1.1, e os textos dela ficam ao lado dos
arquivos.

## Alternativas descartadas

| Alternativa | Por que não |
|---|---|
| Licença livre permissiva (MIT, Apache 2.0) | Qualquer um poderia oferecer o mesmo serviço. Contraria o modelo do `0001-produto-hospedado.md` |
| Licença livre com cláusula de rede (AGPL) | Exige abrir também o que terceiros construírem sobre o código. Não há interesse em atrair operadores externos, e a dúvida jurídica sobre o agente nas máquinas dos clientes continuaria |
| Licença com fonte disponível mas uso restrito (como BSL) | Mais elaborada do que o necessário. O dono não pediu data de conversão para licença livre |
| Repositório privado | O Dokploy leria o código só com credencial, e o GitHub App que dava essa credencial parou de funcionar. A colaboradora e as máquinas dos clientes também usam o repositório público |
| Deixar sem licença | Foi o estado até hoje. Não diz a ninguém o que é permitido |

## Custo

- Ninguém de fora pode contribuir sem autorização do dono. O guia `CONTRIBUTING.md` descreve o fluxo de quem já tem
  acesso. Como se dá a autorização para contribuição de fora: a confirmar pelo dono.
- O que o dono deve esclarecer: se colaboradores precisam assinar algum termo de cessão ou contrato sobre o código
  que escrevem para a Trilan. A confirmar pelo dono.
- "Visível" não quer dizer "seguro de expor". O repositório é espelhado em um público, e o histórico antigo pode conter
  segredos (IC-013 no `PROJECT_SPEC.md`). A troca desses segredos é decisão em aberto do dono.
- Alguns itens de contribuição da Fábrica (por exemplo filas de revisão para estranhos) perdem o sentido com uma
  licença fechada. Estão em `docs/fundacao/pendencias.md`.

## Consequências

- Os executáveis do agente publicados nas releases são para as máquinas dos clientes da Trilan, dentro do serviço
  (texto do `LICENSE`).
- Quem copiar o código sem autorização viola a licença. O texto do `LICENSE` é a prova. A Trilan decide caso a caso
  como agir.
- **Quando rever:** se a Trilan quiser abrir parte do código (por exemplo, o agente, para auditoria dos clientes) ou
  aceitar contribuição de fora.
