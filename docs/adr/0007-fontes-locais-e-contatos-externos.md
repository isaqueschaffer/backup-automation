# 0007 — Fontes servidas pelo painel e lista de contatos com serviços de fora

- **Data:** 14/12/2026
- **Status:** Aceito
- **Quem decidiu:** o dono do projeto
- **Itens da Fábrica:** 2.7, 4.5

## Contexto

O visual novo do painel (PR #10, 14/12/2026) trouxe as fontes Plus Jakarta Sans e Inter. O `index.html` as carregava de
`fonts.googleapis.com` a cada acesso. Isso criava um contato com um serviço de fora que ninguém tinha declarado, e o
painel perdia a fonte se esse serviço não respondesse, por exemplo numa rede de cliente com saída restrita.

O link público do dashboard (`/d`) responde com `Referrer-Policy: no-referrer` justamente para não vazar o token. Chamar
uma fonte de fora na mesma página vai contra a intenção desse cuidado.

O relatório de conformidade (item 2.7) pede que o produto declare todo contato com serviço de fora.

## Decisão

1. **Fontes locais.** O painel serve as próprias fontes, de `server/dashboard/public/fonts/` (arquivos `woff2` de
   Inter e Plus Jakarta Sans nos subconjuntos latin e latin-ext, com `fonts.css` e os textos da licença OFL ao lado).
   O `index.html` não chama mais Google Fonts.
2. **Lista de contatos externos.** Todo serviço de fora que o sistema contata fica em
   `docs/fundacao/contatos-externos.md`, com para quê, quando e se é opcional.
3. **Regra para novos contatos.** Um contato novo com serviço de fora só entra com a linha nessa lista, no mesmo pull
   request. Se for obrigatório para o painel abrir ou para o backup funcionar, exige um ADR.

## Alternativas descartadas

| Alternativa | Por que não |
|---|---|
| Continuar com Google Fonts | Cada visita envia o IP e a página de origem ao Google. O painel quebra visualmente se a rede bloquear o domínio. Contradiz o `no-referrer` do link público |
| Usar só fontes do sistema | Mudaria o visual aprovado pelo dono em 14/12/2026 e ficaria diferente entre Windows e Mac |
| Uma CDN própria | Mais uma peça a operar. O nginx do painel já serve arquivos estáticos |

## Custo

- Cerca de 180 KB de `woff2` entram no repositório e no build.
- Atualizar uma fonte é uma tarefa manual (baixar, trocar o arquivo e conferir a licença).
- A licença OFL pede manter o texto dela junto com as fontes. Os arquivos `OFL-*.txt` ficam ao lado.
- A lista de contatos externos pode ficar desatualizada se alguém esquecer de editá-la. Hoje não há verificação
  automática. Item em `docs/fundacao/pendencias.md`.

## Consequências

- O painel não depende de serviço de fora para desenhar a tela.
- A documentação interativa da API (`/api/docs`) é gerada pelo FastAPI, que por padrão carrega seus scripts de uma CDN
  pública. Isso está listado em `docs/fundacao/contatos-externos.md` como contato a tratar (servir localmente ou
  desligar em produção). A decisão fica a confirmar pelo dono.
- **Quando rever:** se o painel precisar de uma fonte nova ou de qualquer outro recurso hospedado fora.
