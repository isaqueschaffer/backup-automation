# Governança

Quem decide o quê no Trilan Integrations, como uma decisão fica registrada e quem responde pelos dados. Revisado em
14/12/2026. Onde o repositório não diz, o texto marca "a confirmar pelo dono".

## Quem decide

O **dono do projeto** decide. É dele a última palavra sobre o produto, a arquitetura, o que vai ao ar, as contas dos
clientes, a licença e os custos. As decisões que mudam o rumo do produto ficam em `docs/adr/`.

O produto é hospedado pela Trilan (`docs/adr/0001-produto-hospedado.md`). Não há conselho, comitê nem votação.

## Papéis

| Papel | Quem | O que faz | O que não faz |
|---|---|---|---|
| **Dono** | O dono do projeto (Isaque) | Decide; trabalha no ramo `isaque` (privado); atualiza a `producao` pelo `server/deploy_producao.ps1`; cadastra versões do agente; administra Dokploy, GitHub e as contas; faz o merge auditado dos ramos de colaboradores | Nada fica fora do alcance dele. Tem bypass no ruleset da `producao` |
| **Colaboradora** | Helena | Trabalha no ramo `helena` do repositório público; publica na `producao` por pull request com o CI verde (`tools/publicar_producao.ps1`); tem acesso ao Dokploy (logs e variáveis); é ADMIN da conta Trilan no painel; cadastra versão do agente com o token de publicação | Não tem acesso ao ramo `isaque` nem ao repositório privado. Não troca a origem do código nem apaga o ramo `producao` |
| **Testadores e outros colaboradores** | Pessoas do ramo `integracao-equipamentos` e de outros ramos | Testam equipamentos e enviam código no ramo de integração | O código chega à produção só por merge auditado do dono em `isaque`. Não publicam direto |
| **Quem cuida do roteador** | Um colega do dono | Troca a imagem do container do agente no Mikrotik (`docs/PUBLICAR_NA_PRODUCAO.md`) | A imagem não é trocada por mais ninguém, nem pelas IAs, sem pedido do dono |
| **IAs de apoio** | Claude Code e o Gemini (Antigravity), usados pelo dono e pela colaboradora | Executam tarefas, escrevem código, documentos e testes seguindo `CLAUDE.md`, `.claude/skills/` e `.agents/` | Não decidem. Não fazem merge de ramo de colaborador direto na `producao`. Não recebem as credenciais do dono (o Gemini nunca recebe) |
| **CI** | GitHub Actions | Roda as 4 verificações em todo push e PR, e faz o deploy se a `producao` ficar verde | Não revisa lógica de negócio (`docs/adr/0003-publicacao-sem-revisao-humana-obrigatoria.md`) |

Outros papéis (por exemplo suporte aos clientes, responsável por dados pessoais, substituto do dono em ausência): a
confirmar pelo dono.

## Como uma decisão vira ADR

Precisam de ADR as decisões que são difíceis de desfazer ou que mudam a forma de trabalhar:

- mudança de pilha tecnológica, de modelo de entrega ou de licença;
- contato novo com serviço de fora (`docs/fundacao/contatos-externos.md`);
- mudança em qualquer REGRA-xxx do `PROJECT_SPEC.md` (que já exige análise de impacto) ou na forma de publicar;
- decisão de aceitar um risco conhecido (como a falta de revisão humana na `producao`);
- migração de banco que não seja só acrescentar coluna.

Passo a passo:

1. O dono toma a decisão. Pode ser numa conversa ou num pedido dele a quem for escrever.
2. Quem escreve abre o texto em `docs/adr/NNNN-assunto.md` com o formato de `docs/adr/README.md` (contexto, decisão,
   alternativas descartadas, custo, consequências, data). O custo é obrigatório.
3. O arquivo entra pelo mesmo fluxo de qualquer mudança (pull request com CI verde, ou o ramo `isaque` no caso do
   dono). A linha no índice de `docs/adr/README.md` vai no mesmo commit.
4. O que a decisão muda no dia a dia também é atualizado: `PROJECT_SPEC.md` (regras, rotas, banco, variáveis),
   `docs/CHANGELOG.md` e os documentos de fundação afetados.
5. A decisão que substitui outra marca a antiga como `Substituído por NNNN`. Nunca se apaga uma ADR.

Decisões sobre o que o produto faz ou não faz estão em `VISION.md`.

## Como o código entra

O fluxo de ramos, o CI e as revisões estão em `CONTRIBUTING.md` e em `docs/PUBLICAR_NA_PRODUCAO.md`. O que o dono
exige para qualquer merge de colaborador (auditoria dos arquivos sensíveis, data com fuso, segredos, isolamento por
conta) está no `CLAUDE.md`.

## Dados pessoais

Este é o levantamento do que o sistema guarda, a partir do banco descrito no `PROJECT_SPEC.md` (seção 5). Quem
responde por esses dados perante o titular e a autoridade: **a confirmar pelo dono** (incluindo se a Trilan atua como
controladora ou operadora na LGPD para cada tipo de conta, e quem é o encarregado). Enquanto isso, o contato para
qualquer pedido sobre dados é o dono.

| Dado | Onde | Quem aparece |
|---|---|---|
| Nome e e-mail do usuário, senha (só o hash bcrypt), último login | Tabela `usuarios` | Funcionários da Trilan, dos integradores e dos clientes |
| Nome, CNPJ ou CPF, e-mail e telefone de contato da conta | Tabela `contas` | Empresas e, no caso de CPF, pessoas físicas |
| E-mails de destino dos relatórios de backup | `clients.email_to`, `client_groups.email_to` | Contatos indicados pelo cliente |
| Imagens de referência e da noite das câmeras | `nvr_cameras` (campos `perfect_image_base64`, `night_image_base64`) e arquivos no armazenamento | Pessoas que apareçam no enquadramento da câmera, em geral funcionários e visitantes dos clientes |
| Configuração dos equipamentos nos ZIPs de backup, nomes de câmeras, IPs | Pasta de backups e tabela `nvrs` | Podem trazer usuários e nomes de pessoas configurados nos equipamentos |
| Registro das ações no painel (e-mail de quem agiu, inclusive pelas IAs) | `routers/auditoria.py` | Usuários do painel |
| Endereço IP de origem de pedidos | Logs da aplicação e limitadores em memória | Quem acessa o painel |
| Chamados do GLPI (nome de requerente e técnicos) | Lidos do GLPI sob demanda; o nome do autor fica em cache na memória | Pessoas ligadas aos chamados |

O sistema **não guarda vídeo gravado**. As imagens acima são fotos de conferência.

### Retenção

O que está definido no código e nos documentos hoje:

| Dado | Retenção |
|---|---|
| Logs do agente (`agent_logs`) | Pings: os 50 mais recentes por máquina. Demais eventos: 30 dias, no máximo 5000 por máquina (REGRA-006) |
| Medições em `historico_leituras` | 5 minutos: 90 dias; por hora: 2 anos; por dia: sem fim |
| Eventos em `historico_eventos` | Sem fim |
| Sessão do painel | 8 horas |
| Conta vencida ou suspensa | Nada é apagado. Ao renovar, volta tudo (ADR-009). Exclusão de conta está fora do escopo (só suspender) |
| ZIPs de backup | Existe o campo "retenção em dias" em Configurações, mas não encontrei no código quem o aplique. A confirmar pelo dono |
| Máquina excluída | Os arquivos vão para a pasta `lixeira/` do armazenamento. Não vi prazo para esvaziá-la. A confirmar pelo dono |
| Cópia no OneDrive da Trilan | Uma tarefa agendada copia os backups por hora (changelog de 27/10/2026). A cópia não apaga na nuvem o que foi renomeado aqui (changelog de 29/10/2026). A confirmar pelo dono se o mesmo vale para o que é apagado |
| Imagens de referência e da noite | Substituídas por novas capturas. Prazo de apagar ao excluir a câmera ou a conta: a confirmar pelo dono |
| Registros de auditoria | Sem prazo definido. A confirmar pelo dono |

### Pedidos de titulares

Pedido de acesso, correção ou exclusão de dados: não há fluxo automático nem prazo definido. A confirmar pelo dono:
canal, prazo e quem executa. Não há exclusão de conta pelo painel.

## Mudanças neste documento

Mudanças nos papéis ou nas regras de decisão passam pelo dono e, se mudarem uma decisão já registrada, viram uma ADR
nova.
