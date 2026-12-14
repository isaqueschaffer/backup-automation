# Custos de operar o Trilan Integrations

Resolve os itens 2.8 e 2.13 do relatório de conformidade. Este documento lista **o que custa** operar o serviço. Os
valores estão em branco de propósito: nada foi inventado. Onde o texto diz "a preencher", o dono (ou quem paga a
conta) informa o número. Revisado em 14/12/2026.

Como o produto é hospedado pela Trilan (`docs/adr/0001-produto-hospedado.md`), todo esse custo é da Trilan, e não do
cliente que usa a conta. A cobrança do cliente está fora do sistema (ADR-009: sem cobrança automática).

## Resumo

| Item | Tipo | Quanto | Quem paga | Observação |
|---|---|---|---|---|
| Servidor do Dokploy (VM ou VPS) | Mensal ou fixo | a preencher | Trilan | Roda Backend, Frontend e PostgreSQL. Hoje é uma VM de 5 GB de memória (changelog de 10/12/2026). A confirmar pelo dono onde ela hospeda |
| Armazenamento dos backups | Cresce com o uso | a preencher | Trilan | Pasta `/opt/trilan/backups` da VM; ver "Armazenamento" |
| Cópia no OneDrive | Licença Microsoft | a preencher | Trilan | Segunda cópia dos backups, fora do repositório (`docs/fundacao/contatos-externos.md`) |
| Domínio e DNS | Anual | a preencher | Trilan | Endereços do painel e da API |
| E-mail (servidor SMTP) | Mensal ou por volume | a preencher | Trilan | Relatórios de backup, avisos de conta, notificações |
| GitHub | Conta, Actions, releases | a preencher | Trilan | Repositório público: minutos de Actions dependem do plano. A confirmar pelo dono |
| GLPI | Fora do escopo deste sistema | — | Trilan | O sistema só se liga a ele |
| Certificados TLS | — | a confirmar | Trilan | Quem emite (proxy, Dokploy ou serviço externo): a confirmar pelo dono |
| Proxy ou túnel na frente do painel e da API | a preencher | a preencher | Trilan | A confirmar pelo dono se existe |
| Ferramentas de IA de apoio (Claude Code, Gemini) | Assinatura ou por uso | a preencher | Trilan | Não são parte do produto em execução. Servem para desenvolver |
| Tempo das pessoas (dono, colaboradora, colega do roteador) | — | a preencher | Trilan | Suporte aos clientes e manutenção |

## Servidor do Dokploy

- O Dokploy roda numa VM Linux. Nela estão o PostgreSQL, o Backend, o Frontend e o próprio Dokploy.
- Memória: 5 GB. O build do Frontend (cerca de 2 GB) chegou a esgotá-la em 10/12/2026 e derrubou os serviços por cerca
  de 20 minutos (changelog). Hoje os deploys rodam um de cada vez. Quanto custaria uma VM maior: a preencher.
- A carga cresce com o número de máquinas: cada agente chama o servidor a cada ~15 segundos
  (`docs/adr/0005-agente-por-consulta-periodica.md`). O limite de máquinas que a VM aguenta não foi medido
  (item 3.4 do relatório).
- Quem cuida da VM, atualizações do sistema e do relógio: a confirmar pelo dono.

## Armazenamento dos backups

O custo que o produto origina é o espaço dos backups de cada conta. O que se sabe, pelos documentos:

- Cada rodada guarda um ZIP por máquina em `<CLIENTE>_<id>/<MAQUINA>_<id>/`, no disco da VM (bind mount
  `/opt/trilan/backups` para `/data/backups`).
- Tamanho máximo de upload de um ZIP: 1024 MB (`MAX_UPLOAD_MB`).
- A carga inicial da cópia no OneDrive, em 27/10/2026, foi de 447 arquivos e 4,8 GB.
- Existe um campo de retenção em dias nas Configurações, mas não encontrei no código quem o aplique (ver
  `GOVERNANCE.md`, "Retenção"). Sem limpeza, o espaço só cresce.
- Imagens de referência e da noite das câmeras também ocupam espaço (arquivo e banco).
- A tela mostra o espaço usado por conta e há teto por conta? **Não medido** (item 2.10 do relatório).

Custo por GB, espaço usado hoje, crescimento mensal: a preencher.

## Domínio e e-mail

- Domínio: a preencher (registro, renovação e DNS). Os endereços ficam em variáveis do Dokploy e no cadastro do
  agente, não neste repositório.
- SMTP: quem fornece o servidor de e-mail e qual o limite de envio por dia: a confirmar pelo dono. O volume de e-mails
  cresce com as rodadas de backup por Cliente (um e-mail por rodada) e com os avisos.

## Custos por uso de provedor

O relatório de conformidade marcou este ponto como não medido (item 2.16). A busca de código feita para
`docs/fundacao/contatos-externos.md` só achou SMTP, GLPI e GitHub como serviços de fora, e não achou chamada a modelo
de IA, SMS ou WhatsApp (retirado em 10/11/2026). Uma conferência caminho a caminho ainda não foi feita. O custo de IA
conhecido é o das ferramentas de desenvolvimento.

## Como atualizar

O dono preenche os valores quando tiver as faturas. Quando um serviço novo entrar (por exemplo outro contato em
`docs/fundacao/contatos-externos.md`), a linha dele entra aqui no mesmo pull request.
