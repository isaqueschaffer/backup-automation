# Visão do Trilan Integrations

Última revisão: 14/12/2026. Este texto foi escrito a partir do que o `README.md`, o `PROJECT_SPEC.md` e o
`docs/CHANGELOG.md` já dizem sobre o produto. O que ainda não tem confirmação do dono está marcado como
"a confirmar pelo dono".

## Tese

Quem cuida das câmeras, da rede e da telefonia de vários clientes só descobre que faltava backup quando o
equipamento falha. Nesse dia, a configuração que ninguém guardou já não existe.

O Trilan Integrations guarda a configuração de cada equipamento todos os dias, num lugar só, e avisa quando um backup
não chegou ou quando o equipamento deixou de responder. Um agente instalado na rede do cliente conversa com os
equipamentos. O servidor, hospedado pela Trilan, recebe o resultado e mostra tudo num painel.

## Em que acreditamos

- **Backup que ninguém conferiu não conta.** O sistema mostra o que chegou, o que faltou e há quanto tempo.
- **O cliente não deve precisar abrir porta.** O agente fica na rede do cliente e é ele quem fala com o servidor
  (decisão registrada em `docs/adr/0005-agente-por-consulta-periodica.md`).
- **Uma conta nunca vê os dados de outra.** O isolamento por conta vale mais do que qualquer funcionalidade
  (REGRA-010 no `PROJECT_SPEC.md`).
- **Senha de equipamento nunca fica em texto aberto no banco** (REGRA-004).
- **O que está no ar tem de poder ser mantido por mais de uma pessoa.** Por isso a colaboradora publica sem
  depender do dono (`docs/adr/0003-publicacao-sem-revisao-humana-obrigatoria.md`).
- **Escrever a decisão vale mais do que lembrar dela.** Escolha de arquitetura vira ADR em `docs/adr/`.

## Para quem é

| Público | O que precisa | Como o produto atende |
|---|---|---|
| **Integradores e provedores** (conta do tipo Integrador) | Cuidar dos equipamentos de muitos clientes sem visitar cada um | Conta com vários Clientes, cada um com várias Máquinas; backups agendados; avisos; dashboard por Cliente |
| **Clientes finais** (conta do tipo Cliente final) | Saber se os próprios equipamentos estão guardados e funcionando | Conta com Setores no lugar de Clientes; os mesmos backups e dashboards |
| **Técnicos de campo** | Instalar o agente, cadastrar o equipamento e conferir se funcionou | Instalador do agente, teste de conexão do equipamento, log da máquina no painel |

## Palavra central

**Conferido.** (Proposta a partir do texto acima; o dono confirma ou troca.)

Cada tela e cada aviso devem responder a uma pergunta: "isto foi conferido, e quando?". É por isso que o painel
mostra a hora da última leitura de cada equipamento e diz quando um dado é de agora ou guardado.

## O que o produto não é (antiobjetivos)

- Não é sistema de vídeo (VMS). Ele não grava nem exibe câmeras ao vivo. A galeria guarda imagens de referência e a
  captura da noite só para conferir se a câmera continua enquadrada.
- Não é restauração automática. O backup guarda a configuração do equipamento. A planilha `.xlsx` que acompanha o
  backup dos gravadores é um inventário para reconfigurar na mão, não um arquivo restaurável.
- Não é software para o cliente instalar no próprio servidor. O produto é hospedado pela Trilan
  (`docs/adr/0001-produto-hospedado.md`).
- Não é sistema de chamados nem de cobrança. O GLPI da Trilan cuida dos chamados (o painel só liga o Cliente à
  entidade e abre o chamado), e a renovação de conta é manual (ADR-009 no `PROJECT_SPEC.md`).
- Não é produto de monitoramento geral de rede. Só monitora o que o backup já alcança: câmeras, gravadores, OLTs e
  ONUs, PABX, antenas, centrais de alarme, saúde da máquina do agente.

## Os três tipos de "não"

**Não agora.** Cabe no produto, mas não neste momento. Cada item tem o motivo escrito.

| Item | Onde está registrado |
|---|---|
| Cobrança automática, limite de máquinas por plano, login para os clientes do integrador, exclusão de conta | ADR-009 (`PROJECT_SPEC.md`), "Fora do escopo" |
| Migrações de banco com Alembic | `docs/adr/0004-schema-sem-migrations.md` |
| Isolamento por conta também no banco (RLS no PostgreSQL) | ADR-009 e `docs/fundacao/pendencias.md` (7.1, 7.2) |
| Token de sessão do painel em cookie `httpOnly` em vez de `localStorage` | IC-006 no `PROJECT_SPEC.md` |
| Assinatura dos executáveis do agente | IC-008 no `PROJECT_SPEC.md` |

**Não aqui.** É útil, mas pertence a outra ferramenta.

| Item | Quem cuida |
|---|---|
| Ver câmeras ao vivo e gravar vídeo | O VMS do cliente (Digifort, Defense, HikCentral, o próprio gravador) |
| Abrir e acompanhar chamados | O GLPI da Trilan |
| Aviso por WhatsApp | Retirado em 10/11/2026; a solução ficou guardada em `archive/whatsapp/` |

**Nunca.** Linhas que não se cruzam, mesmo com pedido de cliente.

- Mostrar dado de uma conta a outra, nem por engano de rota (REGRA-010).
- Guardar senha de equipamento sem cifrar (REGRA-004).
- Colocar senha, chave, token ou credencial de equipamento no repositório, que é público.
- Apagar dado de cliente numa migração (REGRA-002 e `docs/PUBLICAR_NA_PRODUCAO.md`: "nada de migração destrutiva").
- Guardar data com fuso no banco (REGRA-001).

## Até onde cada capacidade foi provada

Três estados:

- **Em produção com clientes**: roda hoje em máquinas de clientes, e há registro no changelog de que foi visto
  funcionando.
- **Testado em laboratório**: conferido em equipamento real, mas de teste, ou só numa parte do caminho.
- **Só em código**: existe e tem teste automatizado, mas o changelog diz que ainda não foi visto com equipamento ou
  serviço real.

A tabela vem do que está escrito nos documentos. Onde o texto não decide, a linha diz "a confirmar pelo dono".
Esta tabela deve ser revista a cada versão do agente.

| Capacidade | Estado | O que o repositório diz |
|---|---|---|
| Agente Windows: ping, backup agendado, envio do ZIP | Em produção com clientes | Dezenas de versões 1.1.x cadastradas e pedidos de reinício a máquinas online (changelog de 07 a 10/12/2026) |
| Atualização automática do agente (OTA) | Em produção com clientes | Cadastro de versão e reinício de todos os agentes fazem parte do fluxo fixo do `CLAUDE.md` |
| Contas, planos, validade e bloqueio por vencimento | Em produção com clientes | ADR-009 (27/10/2026); a conta da plataforma recebeu os dados anteriores. Quantas contas de terceiros existem: a confirmar pelo dono |
| Isolamento entre contas | Testado em laboratório | O teste `test_isolamento_contas.py` roda em PostgreSQL local. Nesta rodada o CI passa a rodá-lo também (`docs/fundacao/pendencias.md`, 7.4) |
| E-mail único por rodada de backup do Cliente | Em produção com clientes | Rodadas e fechamento em `services/backup_runs.py`; a confirmar pelo dono o volume de e-mails reais |
| Backup e telemetria de NVR/DVR Hikvision | Em produção com clientes | Changelog do agente 1.1.76 registra a leitura de discos em máquina de cliente |
| Disco físico (SMART) e eventos de disco do Windows | Em produção com clientes | Changelog de 02 e 03/12/2026 (1.1.76 a 1.1.80), conferido em máquinas reais |
| Controladora RAID Dell PERC / MegaRAID | Só em código | Changelog diz "não testado em controladora real"; leitores testados com saídas de exemplo |
| NVR Intelbras (estado das câmeras, SNMP, planilha) | Testado em laboratório | Há "item 10: precisa de teste em equipamento real" no changelog de 29/10/2026; a confirmar pelo dono se já rodou em cliente |
| NVR Motorola (NVMS-9000): backup restaurável | Testado em laboratório | Validado em 24/11/2026 em NVRs de teste; "não testado: restaurar um desses arquivos" |
| Digifort (ping, gravação pelos índices) | Em produção com clientes | Leitura de arquivos reais de um cliente (changelog de 2026-11) |
| OLT: UNM2000 (cópia da exportação), Huawei, V-SOL; leitura de ONUs | Em produção com clientes | Correções de falhas vistas em uso real em 26/11/2026 (1.1.70) e 07/12/2026 (1.1.91). A confirmar pelo dono em quais clientes |
| Aviso de ONU offline e de sinal crítico | A confirmar pelo dono | Existe em `services/notificacoes.py` e é opcional por OLT (`olt_notificar`); o changelog não diz quais contas o ligaram |
| PABX Issabel: backup e leitura de ramais, troncos e filas | Testado em laboratório | Leitura conferida num Issabel real; o apagar do `.tar` foi testado só com respostas simuladas (changelog de 04/12/2026) |
| Mikrotik: backup por SSH e agente no container | Testado em laboratório | Roteador de teste (RouterOS 7). A imagem do container é trocada por um colega do dono; a confirmar pelo dono se há cliente em produção |
| Intelbras Defense IA (API, backup nativo) | Testado em laboratório | Changelog de 07 a 10/12/2026; parte testada num servidor de teste; a confirmar pelo dono se há cliente em produção |
| HikCentral: backup pela pasta e leitura pela API interna | Em produção com clientes | "Leitura real conferida no HikCentral V2.6 do cliente" (changelog de 04/12/2026) |
| Antenas (rádios Wi-Fi) e centrais de alarme | A confirmar pelo dono | Existem no código e no `PROJECT_SPEC.md`; o changelog não diz em que clientes rodam |
| Dashboard por Cliente e link público | Em produção com clientes | Widgets, compartilhamento por token e teste e2e (`tools/teste_dashboards_e2e.py`) |
| Conexão com IAs (MCP) | Em produção com clientes | Consultas lidas na hora e fotos de câmera (changelog de 01 e 02/12/2026); a confirmar pelo dono quem usa |
| GLPI: ligar Cliente, listar chamados, ver conteúdo | Testado em laboratório | Changelog de 14/12/2026 |
| GLPI: abrir chamado pelo painel | Só em código | "Não testado contra o GLPI real: a criação do chamado" (changelog de 14/12/2026) |
| Agente no Windows 7 (build separado) | Só em código | Changelog de 11/12/2026 (1.1.95); a confirmar pelo dono se alguma máquina Windows 7 já recebeu |
| Vigia que religa o serviço depois de queda de energia | Só em código | Changelog de 07/12/2026: "não foi vista funcionando numa máquina instalada" |
| Restauração do banco da produção a partir de cópia | A confirmar pelo dono | Não há registro de teste de restauração nos documentos (`docs/fundacao/pendencias.md`, 11.8) |

## Documentos que sustentam esta visão

- `docs/adr/`: decisões de arquitetura e de modelo.
- `GOVERNANCE.md`: quem decide.
- `SECURITY.md`: o que o sistema protege e como relatar falha.
- `docs/fundacao/README.md`: mapa dos documentos de fundação.
