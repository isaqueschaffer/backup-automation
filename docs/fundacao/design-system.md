# Design system do painel

Resolve os itens 4.1, 4.2 e 4.7 do relatório de conformidade. Vale para o painel em `server/dashboard`. Revisado em
14/12/2026.

## Direção visual

Painel claro e sóbrio, em verde-floresta, com cartões brancos de cantos arredondados e sombras suaves. Há um tema
escuro com a mesma estrutura, escolhido por um botão sol/lua na barra superior.

- **Tema claro** é o padrão. Fundo cinza-esverdeado claro, cartões brancos, texto quase preto esverdeado.
- **Tema escuro** em tons de verde muito escuro, com o verde da marca mais claro para manter contraste.
- A escolha do usuário fica no navegador (`localStorage`, chave `trilan.tema`). Sem escolha, o painel segue o tema do
  sistema operacional. Um script no `index.html` aplica o tema antes de desenhar a página, para não piscar
  (`server/dashboard/src/utils/tema.ts`).
- Cor serve para dizer estado: verde é normal ou bom (`--ok`), âmbar pede atenção (`--warn`), vermelho é problema
  (`--err`), cinza é sem informação (`--muted`). Estados nunca dependem só da cor: o texto ou o ícone repetem o
  significado.
- Ícones vêm de `lucide-react`.
- Animações são curtas (`--transition: 0.2s ease`) e só nas propriedades que mudam no hover e no foco
  (`--transicao-padrao`).

## Tokens

Os tokens moram só em `server/dashboard/src/index.css`: o tema claro no `:root` e o escuro em
`:root[data-tema="escuro"]`. Nenhum outro arquivo define valor de cor de marca.

| Grupo | Tokens | Uso |
|---|---|---|
| Fundos | `--bg-base`, `--bg-frame`, `--bg-surface`, `--bg-elevated`, `--bg-hover` | Página, moldura, cartão, cartão elevado, hover |
| Marca | `--accent`, `--accent-light`, `--accent-dark`, `--accent-soft`, `--accent-mint`, `--accent-glow`, `--accent-grad`, `--cyan`, `--cyan-glow` | Botões, links, seleção, destaque |
| Estado | `--ok`, `--ok-bg`, `--warn`, `--warn-bg`, `--err`, `--err-bg`, `--muted` | Selos, indicadores, mensagens |
| Texto | `--text-primary`, `--text-secondary`, `--text-muted` | Hierarquia de texto |
| Linhas e vidro | `--border`, `--border-accent`, `--tinta`, `--topbar-vidro`, `--sombra-modal` | Divisórias, camadas translúcidas (`rgb(var(--tinta) / 0.06)`) |
| Forma | `--radius-sm` (10 px), `--radius-md` (14 px), `--radius-lg` (20 px), `--radius-xl` (28 px), `--radius-pill` | Cantos |
| Sombra | `--shadow-sm`, `--shadow-md`, `--shadow-lg`, `--shadow-glow` | Elevação |
| Medidas | `--sidebar-w`, `--header-h`, `--frame-gap` | Estrutura da página |
| Apelidos | `--primary`, `--surface`, `--text`, `--danger` e outros | Nomes antigos usados em estilos já existentes. Em código novo, use os nomes de cima |

Para mudar a cor de marca ou de estado, mude o token nos **dois** temas.

## Fontes

- **Plus Jakarta Sans** (corpo e títulos) e **Inter** (reserva), servidas pelo próprio painel em
  `server/dashboard/public/fonts/` (`woff2` nos subconjuntos latin e latin-ext, mais `fonts.css`). O `index.html`
  carrega `/fonts/fonts.css`.
- Licença: SIL Open Font License 1.1. Os textos `OFL-Inter.txt` e `OFL-PlusJakartaSans.txt` ficam na mesma pasta e
  não podem ser apagados.
- Texto técnico (IDs, comandos) usa `.font-mono`, que cai nas fontes monoespaçadas do sistema.
- Registro da decisão: `docs/adr/0007-fontes-locais-e-contatos-externos.md`.

## Proibições

1. **Cor solta fora dos tokens.** Nada de `#rrggbb`, `rgb()` ou `rgba()` escritos num componente ou num estilo
   inline. Use `var(--ok)`, `var(--accent)` e os demais tokens, ou um valor derivado como `rgb(var(--tinta) / 0.06)`.
   (Estado atual: ver "Dívida" abaixo.)
2. **Fonte de fora.** Nada de Google Fonts, Adobe Fonts, CDN de fontes ou `@import` de outro domínio. Fonte nova
   entra como arquivo em `public/fonts/`, com a licença ao lado, e com um ADR se houver mudança visual grande.
3. **Biblioteca de UI nova sem decisão.** O painel usa React, CSS próprio e `lucide-react` para ícones. Não adicionar
   biblioteca de componentes (Material, Ant, Chakra, Bootstrap, Tailwind e similares) nem de animação sem decisão do
   dono registrada em ADR.
4. **Recurso carregado de fora** (imagem, script, estilo de CDN). Entra só com linha em
   `docs/fundacao/contatos-externos.md`.
5. **Estado só pela cor.** Todo indicador de estado tem também texto ou ícone.
6. **Tema escuro ignorado.** Tela nova se confere nos dois temas.

## Aprovação do dono

O dono aprovou o visual atual (tema verde-floresta, claro e escuro, animações e botão sol/lua) em **14/12/2026**,
na entrega do PR #10. A aprovação foi dada em conversa e fica registrada aqui. Uma
mudança de direção visual precisa de nova aprovação, anotada no mesmo lugar.

## Dívida

- **Cores soltas** em `server/dashboard/src/**/*.tsx`: o relatório de 14/12/2026 achou 24 arquivos com `#rrggbb` ou
  `rgba()` literal (os mais repetidos: `#f59e0b`, `#10b981`, `#ef4444`, que correspondem a `--warn`, `--ok` e `--err`).
  Plano: trocar pelos tokens, tela a tela, e depois colocar uma verificação no CI. Item 4.3 em
  `docs/fundacao/pendencias.md`.
- **Textos de tela** estão nos componentes, sem dicionário (item 4.6).
- O comentário do alto do `index.css` ainda descreve o tema antigo ("Dark glassmorphism ... purple/cyan"). Deve ser
  atualizado na próxima vez que o arquivo for mexido.
- Não há pasta de marca nem imagem de capa do repositório (itens 4.8 e 4.9).
