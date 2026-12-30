# Histórico de mudanças (changelog)

Registro do que mudou no sistema, mais recente primeiro: data, problema, correção, arquivos e versão.
Até 26/11/2026 ficava na seção 16 do `PROJECT_SPEC.md`; foi movido para cá sem alterar o texto das entradas.

Regras: **só acrescentar** (nova entrada no topo, logo abaixo desta linha); não reescrever nem apagar entradas
antigas (o git guarda o texto, mas só este arquivo guarda os porquês). Corrigir algo dito numa entrada antiga =
nova entrada que cite a antiga.

---

### [2026-12-30] — Dashboard de ONUs mostra o sinal medido na ONU, não o da OLT

**Pedido do usuário:** o dashboard de ONUs (e o link compartilhado) deve mostrar o sinal na ONU e não na OLT.

**Antes:** nas FiberHome o componente "OLTs e ONUs" mostrava `sinal_olt_dbm` (o que a OLT recebe da ONU), sem dizer isso na
tela. VSOL e Huawei já mostravam o da ONU, a única medida que mandam.

**Mudança** (`_onus_publicas` e `olt_publico`, `server/api/services/dashboards/status_equipamentos.py`): sinal, cor, gráfico de
qualidade e contagem de "sinal ruim" (total e por PON) usam `sinal_onu_dbm`. Vale para "OLTs e ONUs" e para as ONUs do
componente "Seção". A coluna passou a "Sinal na ONU". ONU que não informou o próprio sinal mostra o da OLT, com "(na OLT)" ao
lado e um aviso com a quantidade. `0,0` e `-40,0` dBm não contam como sinal (vistos em ONUs online sem medida).

**Não mudou:** avisos de sinal crítico, e-mail de saúde, histórico e consultas das IAs seguem a classificação do agente, que nas
FiberHome usa o sinal na OLT. Uma ONU pode ter aviso de sinal crítico e aparecer boa no dashboard.

**Limite (não corrigido):** a OLT da Chiquinho (firmware `V105R004`, controladora HSCA `RP1800-IB`) não manda o sinal de nenhuma
ONU: a resposta de `show onu optical-info N` não é reconhecida pelo agente. As de Hot Beach Celebration e Hot Beach Resort têm o
mesmo sintoma (firmware não conferido). Nelas o dashboard mostra o da OLT, marcado. Corrigir depende de ver a resposta real desse
comando e de uma versão nova do agente.

**Testes:** `test_dashboard_status_equipamentos.py` (5 novos, 1 ajustado) e `test_secoes.py` (1 novo). **Breaking change:** nenhum
(campos novos `sinal_na_olt` e `onus_sinal_na_olt`). Só servidor e painel, sem versão nova do agente. **Ramo:** `helena`.

---

### [2026-12-30] — Backup PARCIAL sem câmeras não apaga mais a lista de câmeras do equipamento

**Problema:** quando o NVR entrega a configuração e trava antes de listar as câmeras, o backup sai PARCIAL e o agente manda
`cameras: []`. O servidor só preservava a lista conhecida no ERRO; no PARCIAL gravava a lista vazia, e as câmeras do NVR
sumiam do painel até o próximo backup bom. Achado na leitura do código, ao tratar o NVR 03 da Horizontes; reproduzido em teste.

**Mudança** (`receive_backup_report`, `server/api/routers/agent.py`): relatório sem câmeras e com status diferente de OK mantém
a lista, com comunicação e gravação "não verificado", como já era no ERRO; mapa, imagem da noite, `offline_desde` e
`gravacao_lida_em` não mudam. Vale também para Defense e Digifort (ex.: SEM_ARQUIVOS). Relatório OK sem câmeras continua
esvaziando a lista. É só no servidor: serve para os agentes já instalados, sem versão nova.

**Limites:** lista que já foi apagada volta no próximo backup que ler as câmeras, ou no "Atualizar" do painel. A nova checagem
depois do backup (entrada abaixo) não cobre este caso: ela só refaz os dias que faltaram de câmeras que foram listadas.

**Testes:** `server/api/tests/test_relatorio_sem_cameras.py` (6; 3 falhavam antes da correção). **Breaking change:** nenhum.
**Ramo:** `helena`.

---

### [2026-12-30] — Depois do backup, o agente checa de novo só as câmeras com a gravação não verificada (agente 1.2.15)

**Problema:** no NVR 03 da Horizontes (DS-7616NI-K2, 98% de RAM) o serviço web para de responder no meio da verificação de
gravação do backup, e os canais do fim da fila ficam "não verificados" até o dia seguinte (5 câmeras em 28/12, 6 em 29/12,
entre elas MURO EXTERNO 01). As duas repetições dentro do backup (60 s e 120 s) não bastavam para o NVR voltar e somaram 33
min ao backup de 29/12.

**Mudança (decidida com a usuária):**
- **Agente** (`agent/src/application/reverificacao_gravacao.py`, Windows e Mikrotik): com o relatório e o ZIP já enviados (e-mail
  incluso), as câmeras de NVR com dia não verificado são checadas de novo 15 min, 1 h e 3 h depois, até não faltar nenhuma.
  Só os dias que faltaram, uma busca por vez com 1 s de pausa, primeiro hoje de todas as câmeras. Três buscas seguidas sem
  resposta encerram a tentativa. Backup em andamento tem prioridade e não gasta a tentativa. A senha do NVR não fica guardada.
- **Dentro do backup** fica 1 repetição em vez de 2 (`NOVAS_VERIFICACOES_BACKUP`). O "Atualizar" do painel continua com 2.
- **Motorola:** consulta de gravação sem resposta passa a marcar os 15 dias como `?`; antes o mapa saía "não gravou".
- **API** (`POST /agent/cameras/gravacao`): completa só os dias `?` das câmeras (`gravacao_camera.completar_gravacao`). Não
  conta como backup, não reenvia e-mail e não muda `gravacao_lida_em`.

**Limites:** o e-mail e o registro do backup em Backups continuam com a situação da hora do envio. As pendências ficam em
memória (reiniciar o agente as descarta). NVR com ERRO no backup não entra.

**Testes:** `agent/tests/test_reverificacao_gravacao.py` (20) e `server/api/tests/test_gravacao_reverificada.py` (5); teste de
ponta a ponta com um NVR falso que trava no backup e na 1ª checagem (a 2ª completou as 14 câmeras). Não testado em NVR real.

**Publicação:** a API vai ao ar **antes** da versão do agente (num servidor sem a rota o envio dá 404 e nada muda no painel).
Versão 1.2.15 (updater.py, installer.iss e package.json). **Breaking change:** nenhum. **Ramo:** `helena`.

---

### [2026-12-30] — Configuração do agente não carrega mais as fotos das câmeras (memória da API)

**Problema:** o Dokploy, os bancos, a API e o painel reiniciavam todos juntos (28/12 às 09:18; 29/12 às 11:48 e 13:37;
30/12 às 08:46). A VM usa memória dinâmica do Hyper-V: quando o servidor Windows precisa, tira memória dela (chegou a
4,6 GB), o swap enche, o Docker para de responder e o swarm recria todos os serviços. A API era quem mais ocupava memória
(1,1 a 1,8 GB, pico de 2,2 GB): cada `GET /agent/config` (cerca de 43 por minuto) lia do banco as fotos de referência e da
noite de todas as câmeras das máquinas com Digifort, Defense ou verificação de imagens (98 MB na maior), só para
descartá-las: a resposta não leva foto.

**Mudança:**
- `cameras_sem_fotos` (`services/camera_offline.py`) traz as câmeras do equipamento sem as fotos, e
  `ids_com_foto_de_referencia` pergunta ao banco quais têm a de referência. Usadas na configuração do agente e nas rotas
  dele que pareiam câmeras por nome/IP (leitura das câmeras, imagem da noite, relatório do backup).
- A captura pelo painel em Digifort/Defense também não carrega mais as fotos das outras câmeras do equipamento.
- Nada muda para o agente nem no painel. Comparação do código antigo com o novo em 61 máquinas simuladas: respostas
  idênticas; numa com 201 câmeras, o pico de memória por pedido caiu de 77,9 MB para 0,7 MB.

**Continua pendente (infraestrutura):** a memória dinâmica da VM. Fixar 6 GB não funcionou (o servidor, com 16 GB
divididos com a UNM2000, não tinha memória para ligar a VM); a solução definitiva é aumentar a memória do servidor.

**Arquivos:** `server/api/services/camera_offline.py`, `server/api/routers/{agent,equipamentos}.py`,
`server/api/tests/test_config_agente_sem_fotos.py` (novo). **Breaking change:** nenhum. **Ramo:** `helena`.

---

### [2026-12-29] — Relatórios começam pela situação atual (com há quanto tempo) e filtros por situação nas telas

**Pedido:** na tela das ONUs, filtrar também por sinal crítico e em atenção; nos relatórios, começar com quantas ONUs estão
offline, sem energia, desconectadas, com sinal crítico etc. e há quantos dias, deixando o histórico para o final. O mesmo
para os outros equipamentos.

**Mudança:**
- **Três PDFs** (período, Cliente/Setor e equipamento) começam pela situação atual: totais por situação e a lista dos itens
  com "há quanto tempo" e "desde", do mais antigo para o mais recente. Vale para ONUs, câmeras, HDs do gravador, ramais e
  troncos, antenas e centrais de alarme. O relatório de período (também o anexo do e-mail das 7h) traz o histórico só no
  final, em página nova, e lista até 300 itens por situação. Os outros dois não têm histórico.
- **De onde vem o tempo** (`services/situacao_atual.py`): `offline_desde` de câmera, antena, ramal e tronco; ocorrência em
  aberto no histórico para ONU, HD, central e partição (trocar de "sem energia" para "offline" não zera a contagem); dias
  seguidos com média ruim para o sinal da ONU (até 90 dias); mapa de 15 dias para câmera sem gravação. "mais de N dias" =
  já estava assim na primeira leitura guardada; "—" = sem registro de quando começou.
- **Filtros nas telas**, com a contagem em cada opção: ONUs por sinal ("Crítico e em atenção", "Sinal crítico", "Sinal em
  atenção"), junto com o de estado e a pesquisa; PABX, antenas e alarmes por situação; câmeras por "Offline", "Sem gravação
  hoje" e "Sem gravação há 5+ dias". "Sinal ruim" passou a se chamar "Sinal crítico".
- O card das antenas ganhou o botão de PDF.
- **Corrigido:** o PDF do equipamento e o do Cliente/Setor sempre contavam zero câmeras "Sem gravação há 5+ dias" (o mapa
  vem dentro de `gravacao` na lista da Galeria). O botão do filtro ativo na Galeria estava ilegível (verde sobre verde).
- Fica de fora o HikCentral, que não guarda desde quando cada item está com problema.

**Arquivos:** `server/api/services/{situacao_atual (novo),historico,relatorio_pdf,relatorio_periodo}.py`,
`routers/{customers,equipamentos}.py`, `tests/{test_situacao_atual (novo),test_relatorio_pdf,test_relatorio_periodo,test_gravacao_camera}.py`;
`server/dashboard/src/components/FiltroSituacao.tsx` (novo), `pages/Machines/MachineDetail/components/{OltStatusModal,PabxModal,AntenasModal,AlarmesModal,NVRCamerasGalleryModal,EqCard}.tsx`,
`pages/Machines/MachineDetail/historico/formatos.ts`, `pages/Customers/components/RelatorioPeriodoModal.tsx`,
`pages/Overview/BotaoRelatorio.tsx`; `PROJECT_SPEC.md`. **Breaking change:** nenhum. **Ramo:** `helena`.

---

### [2026-12-28] — Permissão por usuário para editar as seções

**Pedido:** deixar um usuário (inclusive com "Só a Visão Geral") mexer nas seções sem poder mexer nas máquinas.

**Mudança:**
- Cadastro do usuário: o Visualizador ganhou a caixa **"Pode editar as seções"** (`usuarios.pode_editar_secoes`,
  desligada para todos). Com ela, o menu mostra a tela Seções, mesmo com "Só a Visão Geral", e ele cria, altera e apaga
  seções. O resto continua somente leitura. O "Somente leitura" nunca edita; o administrador não precisa da caixa.
- O bloqueio do grupo "Seções" da conta vale acima dela: com a conta bloqueada, vencida ou suspensa, ninguém edita. A tela
  do usuário avisa quando a conta não tem o grupo liberado.
- Visualizador que vê só algumas máquinas: só escolhe objetos delas. Numa seção mista, os objetos das outras máquinas
  continuam nela quando ele salva (a tela diz quantos são) e ele não pode apagá-la (403). A seção que só tem objetos de
  outras máquinas dá 404.
- Servidor: dependência nova `auth.get_contexto_secoes`, usada só nas três rotas de escrita de `/secoes` (há teste que
  impede outra rota de usá-la); `/auth/me` devolve `pode_editar_secoes` já calculado. Tudo vai para a Auditoria.

**Arquivos:** `server/api/{auth,models,main,schemas}.py`, `routers/{secoes,conta,auth_router}.py`, `services/permissoes.py`,
`mcp_server/ferramentas.py`, `tests/{test_secoes,test_visualizador,test_usuario_troca_email,test_isolamento_contas}.py`;
`server/dashboard/src/{App.tsx,contexts/AuthContext.tsx,components/Sidebar.tsx}`, `api/{types,contas,secoes}.ts`,
`pages/Contas/{TelasUsuarioCampo,UsuariosSection,ContaDetalhePage}.tsx`, `pages/MinhaConta.tsx`, `pages/Secoes/SecoesPage.tsx`;
`PROJECT_SPEC.md`. **Breaking change:** nenhum. **Ramo:** `helena`.

---

### [2026-12-28] — Seções por Cliente/Setor (e não mais por equipamento) e "todas as seções" no componente

**Pedido:** mexer nas seções por Cliente ou Setor, e não por máquina, e poder mostrar todas as seções na Visão Geral
quando nenhuma estiver marcada.

**Mudança:**
- A seção passa a ser do Cliente/Setor e pode juntar objetos de vários equipamentos e máquinas dele (ex.: "Bloco A" com
  ONUs da OLT e câmeras do NVR). Tabela nova `secoes`; cada objeto é guardado como `<id do equipamento>/<chave>`.
- Tela nova **Seções** (`/secoes`), no menu para quem pode editar: escolhe o Cliente/Setor, cria a seção e marca os
  objetos, com busca e filtro por tipo e por equipamento. O botão "Seções" do equipamento abre essa tela já filtrada
  nele; o Cliente/Setor também ganhou o botão. Quem não edita vê as seções por esses botões. Máquinas sem Cliente têm as
  próprias seções.
- Componente "Seções" (antes "Seção de equipamento"), na Visão Geral e no Dashboard por Cliente: marca uma ou mais
  seções; **nenhuma marcada = todas**, inclusive as criadas depois. Com várias, cada uma aparece com nome, origem e
  contagem. "Fora do ar" aparece só na seção que é toda de ONUs (numa mista ficava menor que "Offline").
- As seções existentes são copiadas uma vez no startup para o Cliente da máquina, com o mesmo id, e o componente já
  colocado (`config.secao`) é convertido ao ler: nada some dos dashboards. A tabela antiga (`secoes_equipamento`) fica
  sem uso, como cópia.
- Máquina que troca de Cliente leva as seções que só têm objetos dela; a mista fica e deixa de mostrar os dela. Mover o
  Cliente de conta (ou excluir a conta com destino) leva as seções.
- A permissão não mudou: super admin e, com o grupo `secoes` liberado, o admin da conta. Liberar por usuário
  (Visualizador, inclusive "Só a Visão Geral") fica para a próxima etapa.

**Arquivos:** `server/api/{models,main}.py`, `services/{secoes,permissoes}.py`, `routers/{secoes,customers,contas_admin}.py`,
`services/dashboards/{widgets,dados,esquemas}.py`, `tests/{test_secoes,test_excluir_conta_usuario,test_email_saude,test_isolamento_contas}.py`;
`server/dashboard/src/api/secoes.ts`, `pages/Secoes/`, `App.tsx`, `components/Sidebar.tsx`,
`pages/Customers/CustomerDetail/{index,components/CustomerHeader}.tsx`, `pages/Machines/MachineDetail/{index,components/EqCard}.tsx`
(`SecoesModal.tsx` removido), `pages/Dashboards/{types.ts,AddWidgetModal,WidgetConfigModal}.tsx`,
`widgets/{SecaoWidget,registry}.tsx`; `PROJECT_SPEC.md`, `docs/CONVENCOES.md`. **Breaking change:** as rotas
`/machines/{id}/equipamentos/{eq}/secoes` saíram (usadas só pelo painel e pelas ferramentas de seção do MCP, que passam
a pedir `cliente_id`). **Ramo:** `helena`.

---

### [2026-12-28] — "Sem gravação" em duas cores: só hoje (amarelo) ou há 5+ dias (vermelho)

**Pedido:** o selo "Sem gravação" confundia: não dava para saber se a câmera só não gravou hoje ou se está parada há dias.

**Mudança:** o selo passa a ser "Sem gravação hoje" (amarelo) ou "Sem gravação há 5+ dias" (vermelho: hoje e os 4 dias
anteriores sem nenhuma gravação). Vale para NVR, Digifort e Defense, calculado no servidor pelo mapa de 15 dias que o agente
já manda (`services/gravacao_camera.py`); não precisa de versão nova do agente. Dia não verificado, não lido ou sem histórico
não conta como "não gravou": na dúvida, fica amarelo. Câmera offline continua "Offline". Na Galeria, o Digifort sem pasta de
gravação nunca fica vermelho, porque o mapa dele é deduzido de um ping.
- Painel: Galeria e Gravações, widgets Câmeras, Resumo e Status dos NVRs (contadores e fatias separados) e seções da Visão
  Geral (5+ dias entra como crítico).
- PDF dos equipamentos e do setor, e-mail do backup (duas contagens e o caso na linha da câmera) e consultas da IA (MCP).
- API: o código `SEM_GRAVACAO` e a contagem `sem_gravacao` não mudaram (somam os dois casos). Campos novos:
  `sem_gravacao_prolongada` (câmera e contagens; já está dentro de `sem_gravacao`), `cameras_sem_gravacao_prolongada`
  (Resumo) e `sem_gravacao_texto` (consulta de câmeras).
- Histórico de ocorrências e gráfico continuam com um caso só ("Sem gravação").

**Arquivos:** `server/api/services/{gravacao_camera,consultas,secoes,email_service,relatorio_pdf}.py`,
`services/dashboards/widgets.py`, `routers/{equipamentos,consultas}.py`, `schemas.py`, `mcp_server/servidor.py`,
`tests/{test_gravacao_camera,test_consultas,test_relatorio_pdf}.py`; `server/dashboard/src/components/StatusBadge.tsx`,
`api/types.ts`, `pages/Dashboards/types.ts`, `pages/Dashboards/widgets/{CamerasWidget,ResumoWidget,StatusNvrWidget,registry}.tsx`,
`pages/Machines/MachineDetail/components/GravacaoCamera.tsx`; `PROJECT_SPEC.md`. **Breaking change:** nenhum. **Ramo:** `helena`.

---

### [2026-12-23] — Botão "Relatório" na Visão Geral e grupo "Relatórios" por conta

**Pedido:** levar o botão de relatórios para a Visão Geral, tirá-lo da aba Setores e deixar os relatórios opcionais por
conta.

**Mudança:** o botão "Relatório" (relatório de período em PDF, a mesma janela de antes) saiu do topo da lista de
Clientes/Setores e foi para o topo da Visão Geral (`pages/Overview/BotaoRelatorio.tsx`; a janela carrega sob demanda).
Novo grupo de operação `relatorios` ("Relatórios") em "O que o administrador da conta pode fazer", que nasce liberado:
bloqueado, o botão some e `GET /clients/relatorio-periodo` responde 403 (conferido dentro da função, então vale também
pelo MCP); o super admin nunca é barrado. O PDF da tela de cada Cliente/Setor e o de cada equipamento continuam como
estavam, e o anexo do e-mail diário também (escolhas do usuário).

**Arquivos:** `server/api/services/permissoes.py`, `routers/customers.py`, `tests/test_operacoes_conta.py`;
`server/dashboard/src/api/types.ts`, `pages/Overview/{index,BotaoRelatorio}.tsx`, `pages/Customers/CustomersPage.tsx`,
`pages/Customers/components/RelatorioPeriodoModal.tsx`; `PROJECT_SPEC.md`. **Breaking change:** nenhum. **Ramo:** `helena`.

---

### [2026-12-22] — Visualizador "Só a Visão Geral", "Personalizar" opcional e catálogo só com o que a conta tem

**Pedido:** no cadastro do visualizador, uma opção para a barra lateral ficar só com Visão Geral, Minha conta e Sair;
nesse modo, clicar num equipamento da Visão Geral abre a janela do equipamento sem ir à página da máquina. Também:
"Personalizar" opcional para o visualizador, o "Adicionar componente" mostrar só o que existe na conta e tirar a faixa
"Seu acesso é de visualizador...".

**Mudança:**
- Duas colunas em `usuarios` (migração inline): `so_visao_geral` (FALSE) e `pode_personalizar` (TRUE, que era o
  comportamento de todos). Valem só para VISUALIZADOR/LEITURA; ADMIN fica sempre com FALSE/TRUE. Entram no
  `/conta/usuarios` (POST/PUT/GET) e no `/auth/me`. Com `pode_personalizar` desligado, o PUT e o restore da Visão
  Geral dão 403 (a prévia e a leitura seguem). Cadastro do usuário (Contas > Usuários): caixas "Só a Visão Geral" e
  "Pode personalizar a Visão Geral".
- "Só a Visão Geral" é só de interface (a API segue as permissões do papel): menu com Visão Geral, Minha conta e Sair;
  sem a busca e o sino no topo; outro endereço volta para a Visão Geral; os botões Clientes/Máquinas, os números de
  hoje, o "Ver todas" das notificações e os cliques nas máquinas deixam de levar a outras telas. Câmera do widget de
  câmeras, objeto do componente "Seção" e notificação de equipamento (bloco e pop-up de alertas) abrem a janela do
  equipamento (Galeria, ONUs, alarmes, antenas ou PABX) por cima da Visão Geral (`components/JanelaEquipamento.tsx`,
  que lê os mesmos links da página da máquina; janelas carregadas sob demanda).
- "Adicionar componente" (Visão Geral e Dashboard por Cliente): componente que depende de um tipo de equipamento
  (campo de equipamentos com `tipos`) só aparece se houver equipamento desse tipo; "Seção" só com alguma seção.
- A faixa do VISUALIZADOR saiu; a do somente leitura ("Seu acesso é somente leitura.") continua.

**Arquivos:** `server/api/{models,main,schemas}.py`, `routers/{conta,auth_router,visao_geral}.py`,
`tests/test_usuario_troca_email.py`; `server/dashboard/src/{App.tsx,api/types.ts,api/contas.ts}`,
`components/{JanelaEquipamento,Layout,Sidebar,Topbar,AvisoConta,NotificacoesPopup}.tsx`,
`pages/Contas/{UsuariosSection,TelasUsuarioCampo}.tsx`, `pages/Overview/{index.tsx,blocos/*}`,
`pages/Dashboards/{AddWidgetModal,DashboardWorkspace}.tsx`, `widgets/{CamerasWidget,SecaoWidget}.tsx`; `PROJECT_SPEC.md`.
**Breaking change:** nenhum. **Ramo:** `helena`.

---

### [2026-12-22] — "Conectar IA (MCP)" em "O que o administrador da conta pode fazer"

**Pedido:** o super admin poder habilitar ou não o MCP de cada conta.

**Mudança:** grupo de operação `mcp` ("Conectar IA (MCP)"), que aparece na lista da tela da conta. Desmarcado, os usuários
da conta não usam o MCP: `usuario_pode_usar_mcp` recusa em toda chamada ao `/mcp` (as IAs já conectadas param na hora),
o login OAuth mostra "A conexão com IA não está liberada para esta conta" e gerar token pessoal dá 403. A renovação do
OAuth recusa sem revogar a conexão, para ela voltar sozinha se o super admin liberar de novo. O super admin nunca é
barrado. Nasce liberado (as contas que já usam o MCP, como a Teste Final, seguem funcionando). Em "Minha conta", o
cartão "Conectar IA" mostra o aviso no lugar do passo a passo. Arquivos: `server/api/services/permissoes.py`,
`mcp_server/{tokens,oauth,servidor}.py`, `tests/test_mcp.py`, `server/dashboard/src/api/types.ts`,
`pages/ConexaoIA.tsx`, `PROJECT_SPEC.md`.

---

### [2026-12-22] — Super admin exclui contas e usuários

**Pedido:** o super admin precisava excluir usuários e contas ("licenças"); antes só dava para desativar o usuário e
suspender a conta. Conta com Clientes e máquinas deve oferecer movê-los para outra conta antes de excluir.

**Mudança:** `DELETE /api/v1/admin/contas/{id}?mover_para=<conta>` exclui a conta, os usuários e o histórico de validade
(nunca a conta da plataforma). Se ela tiver Clientes ou máquinas, `mover_para` é obrigatório: Clientes e máquinas (inclusive
sem Cliente) passam para a outra conta, levando os alertas em aberto das máquinas (sem isso o CASCADE da conta os apagaria);
recusa com fila de backup ativa. `DELETE /api/v1/admin/usuarios/{id}` exclui usuário de qualquer conta ou super admin,
menos o próprio, o último super admin ativo e o último ADMIN ativo da conta. No painel: botão "Excluir" no detalhe da
conta (janela que pede a conta de destino quando há dados e o nome da conta para confirmar) e lixeira na lista de usuários
da conta e na de administradores da plataforma, só para o super admin. Arquivos: `server/api/routers/contas_admin.py`,
`tests/test_excluir_conta_usuario.py`, `server/dashboard/src/api/contas.ts`,
`pages/Contas/{ContaDetalhePage,ContasPage,UsuariosSection,ExcluirContaModal}.tsx`, `PROJECT_SPEC.md`.

---

### [2026-12-22] — Seção: ONUs fora do ar primeiro e sinal crítico em roxo

**Pedido:** no componente de seção, as ONUs fora do ar devem vir primeiro, e as online com sinal crítico precisam de
outra cor (eram vermelhas e se misturavam às fora do ar, em ordem alfabética, com o estado "Online").

**Mudança:** ONU online com sinal ruim passa a ter o estado "Sinal crítico" e `destaque` = `sinal`, em roxo (variável
`--sinal` nos dois temas); continua sendo problema, mas vem depois das fora do ar e não conta no "fora do ar". Online com
sinal em atenção vira "Sinal em atenção" (amarelo). Contagem do topo na mesma ordem. Arquivos:
`server/api/services/secoes.py`, `tests/test_secoes.py`, `server/dashboard/src/index.css`,
`pages/Dashboards/{types.ts,widgets/SecaoWidget.tsx,widgets/statusComum.tsx}`.

---

### [2026-12-22] — "Aplicar aos usuários": a Visão Geral padrão da conta vale para quem já tinha a sua

**Problema:** o super admin montou a Visão Geral padrão da conta Teste Final, mas os usuários dela continuavam vendo a
deles: quem já tinha salvo uma Visão Geral própria só via o padrão clicando em "Restaurar padrão".

**Mudança:** botão "Aplicar aos usuários" na Visão Geral (só para o super admin numa conta de cliente). A janela lista
os usuários da conta (todos marcados), mostra quem tem Visão Geral própria e, com confirmação, apaga a desses usuários,
que passam a ver o padrão na hora (podem montar a sua de novo depois). Rotas `GET
/visao-geral/dashboard/usuarios-da-conta` e `POST /visao-geral/dashboard/aplicar-padrao` (`exigir_super_admin`; 409
sem padrão salvo; usuário de outra conta é ignorado). Arquivos: `server/api/routers/visao_geral.py`,
`tests/test_visao_geral.py`, `server/dashboard/src/api/dashboards.ts`, `pages/Overview/{index,AplicarPadraoModal}.tsx`.

---

### [2026-12-22] — Seção na Visão Geral só com os problemas, total "fora do ar" das ONUs e agente 1.2.14

**Pedido:** no componente de seção, mostrar só os objetos com problema ou em atenção, mantendo no topo quantos há de
cada estado; e um total "fora do ar" das ONUs (a Hot Beach You via 50 offline, mas a UNM2000 conta tudo o que não
está ativo).

**Mudança:** o componente "Seção de equipamento" ganhou a opção "Lista" (`config.mostrar`): `problemas` (padrão, vale
também para as seções já colocadas) ou `todos`. O topo passou a contar por estado ("Online", "Offline", "Sem
energia"...), e as seções de ONUs mostram também "fora do ar". A janela da OLT ganhou o quadro "Fora do ar" (total
menos online) e o componente de OLT soma "N fora do ar" quando há mais de um motivo. No objeto de ONU da seção, o estado
FALHA aparece como "Fibra desconectada", como no resto do painel. Agente 1.2.14 com a correção do "link loss" abaixo.

**Arquivos:** `server/api/services/secoes.py`, `services/dashboards/widgets.py`, `tests/test_secoes.py`; no painel
`Dashboards/types.ts`, `widgets/{SecaoWidget,StatusOltWidget,registry}.tsx`, `MachineDetail/components/OltStatusModal.tsx`;
versão em `updater.py`, `installer.iss` e `package.json`.

---

### [2026-12-22] — ONU em "link loss" (AN5516) aparecia como "Desconhecido"

**Problema:** na OLT da Hot Beach You (AN5516, V104R002, família clássica), algumas ONUs apareciam como "Desconhecido" e
ficavam fora dos contadores. Lido direto na OLT (`show onu_state`): 292 active, 50 inactive, 4 power down e 2 link
loss. O agente só traduzia os três primeiros na família clássica; na família `config` (AN6000) o link loss já era Falha.

**Correção:** `agent/src/olt/unm_telnet.py` traduz `link loss` como `FALHA` (Falha/fibra no painel, ONU fora do ar
nas notificações e no histórico, como já acontecia na família `config`). Teste em `agent/tests/test_unm_telnet.py`.

### [2026-12-22] — Seções dos objetos de cada equipamento, para o dashboard

**Pedido:** separar os objetos de um equipamento em grupos com o nome que o usuário escolher (ex.: numa OLT, um bloco
só com as ONUs daquele bloco), para qualquer equipamento, e mostrar no dashboard; ao clicar num objeto, abrir os
detalhes dele. Sem mudar backup nem coleta.

**Mudança:** tabela `secoes_equipamento` e rotas `/machines/{id}/equipamentos/{eq}/secoes` (listar, criar, salvar,
apagar; REGRA-010 por `obter_maquina`). Objetos: ONUs (OLT), câmeras (NVR, Digifort, Defense, Mixed), antenas, ramais
e troncos (PABX) e centrais de alarme (Defense). Botão "Seções" no cartão do equipamento abre a janela que cria e edita
(nome + marcar objetos, com busca e "marcar todos" por grupo). Edita o super admin e, só com permissão, o admin da
conta: grupo de operação novo `secoes` ("Seções dos equipamentos"), que nasce bloqueado (contas novas já criadas com
ele; as existentes recebem o bloqueio uma vez no startup, sem desfazer liberações depois; a conta da plataforma fica
livre). O super admin libera na tela da conta. Sem permissão e no somente leitura, a janela só mostra. Widget novo `secao` ("Seção de equipamento") no Dashboard por Cliente e na Visão Geral: contadores e a
lista com estado, problemas primeiro; o nome leva à tela da máquina com a janela do objeto aberta e já pesquisando por
ele (ONU abre na aba da OLT dela; câmera abre a Galeria nela). As janelas de ONUs, antenas, PABX e alarmes aceitam a
busca inicial (`busca`/`olt` na URL, tirados depois do uso).

**Arquivos:** `server/api/models.py`, `services/secoes.py`, `routers/secoes.py`, `main.py`,
`services/dashboards/{widgets,dados,esquemas}.py`, `services/permissoes.py`, `routers/contas_admin.py`, `tests/test_secoes.py`; no painel `api/secoes.ts`,
`MachineDetail/components/SecoesModal.tsx`, `EqCard.tsx`, as janelas de ONUs/antenas/PABX/alarmes, `MachineDetail/index.tsx`,
`Dashboards/widgets/SecaoWidget.tsx`, `registry.tsx`, `statusComum.tsx`, `WidgetConfigModal.tsx`, `types.ts`.

---

### [2026-12-22] — Visão Geral padrão da conta, montada pelo super admin

**Pedido:** o super admin queria deixar a Visão Geral pronta antes de entregar a conta ao cliente. Ela era só por
usuário: o que o super admin salvava numa conta ficava para ele mesmo, e o usuário novo abria o layout padrão.

**Mudança:** numa conta de cliente (não a da plataforma), a Visão Geral que o super admin vê e salva é o padrão da conta
(linha `conta:<conta>` em `visao_geral_dashboards`). Quem ainda não salvou a sua abre esse padrão (`padrao_da_conta` na
resposta; a versão continua a da linha do usuário, então ele salva a dele a partir da 1 sem mexer no padrão) e o
"Restaurar padrão" volta a ele. O super admin restaurando no padrão da conta volta ao padrão geral. A tela avisa o
super admin que está editando o padrão da conta. Quem já tinha a sua continua com ela.

**Arquivos:** `server/api/routers/visao_geral.py`, `server/api/services/dashboards/esquemas.py`,
`server/api/tests/test_visao_geral.py`, `server/dashboard/src/api/dashboards.ts`,
`server/dashboard/src/pages/Overview/index.tsx`, `PROJECT_SPEC.md`.

---

### [2026-12-22] — Galeria do Defense: canais de DVR/NVR voltam a capturar (canal do gravador aprendido do relatório; agente 1.2.13)

**Problema:** no Defense Trilan as câmeras 12 a 19 (DVR-CATANDUVA 10.0.40.47 e ESTOQUE CATANDUVA 10.0.40.41) não
capturavam: "O IP ... é usado por mais de uma câmera". Em 21/12 a planilha as trouxe para a Galeria sem o canal do
gravador (`canal_rtsp`, que a planilha não tem) e, a partir daí, o agente parou de mandá-lo: o relatório do Defense só
levava `canal_rtsp` das câmeras fora da Galeria. A câmera 19, sozinha no IP antes disso, capturava o canal 1 do DVR
(tela preta "Canal1") como imagem da noite.

**Correção imediata (dados):** canais gravados pelo painel a partir dos backups de 19 e 20/12 (12-16 = canais 1-5 do
DVR-CATANDUVA, 17-18 = canais 6-7 do ESTOQUE CATANDUVA) e o 19 no canal 8, conferido pela legenda do DVR na imagem;
os oito capturaram ao vivo.

**Correção (código):** `galeria_vms.aprender_canais_rtsp` grava o canal nas câmeras da Galeria sem ele, pelo relatório
(mesmo nome sem pontuação e, se os dois têm, mesmo IP; nunca troca canal informado à mão). Roda na importação da
planilha do Defense (o relatório ainda tem o canal das câmeras que vêm de fora da Galeria), no backup e na leitura das
câmeras (a etapa lista/status passa a guardar `canal_rtsp`). No agente, o relatório do Defense manda `canal_rtsp` e
`dispositivo` também das câmeras que já estão na Galeria, casadas com a árvore do Defense pelo nome.

**Arquivos:** `server/api/services/galeria_vms.py`, `server/api/routers/agent.py`, `server/api/routers/equipamentos.py`,
`server/api/tests/test_galeria_canal_rtsp.py`, `agent/src/vms/defense.py`,
`agent/tests/test_defense_cameras_fora_da_galeria.py`. Versão 1.2.13.

---

### [2026-12-21] — Reinício da UNM2000 aponta a placa sem link quando o UnmBus não sobe (agente 1.2.12)

**Problema:** na TRILAN SERVER OLT a UNM2000 estava toda parada e o reinício (1.2.10) não resolveu: o UnmBus
(`icegridregistry.UnmBusIceGrid`) saía com "service specific error 1" e os outros caíam junto (UNMCMService 1067,
UnmServiceMonitor 1068). Rodando o registro no prompt apareceu `WSAEADDRNOTAVAIL`: ele escuta só em `192.168.91.6`
(`tcp -h 192.168.91.6 -p 52001-52003` em `registry.UnmBusIceGrid`) e a placa "PLACA UNM2000", que tem esse IP, estava
com "Media disconnected" (o Windows tira o IP de placa sem link). O PYTHONHOME estava certo.

**Correção:** quando o registro não sobe, `unm_servico.diagnosticar_registro` lê o arquivo do `--Ice.Config` do
serviço, pega os IPs `-h` das linhas `Endpoints` e compara com os IPs da máquina (`psutil`); faltando algum, o
histórico mostra "Provavel causa: o UnmBus escuta no IP ..., que nao esta em nenhuma placa" e as placas sem link
(ignora adaptadores virtuais, túneis e Bluetooth). A correção continua sendo física (cabo, switch ou placa).

**Arquivos:** `agent/src/olt/unm_servico.py`, `agent/tests/test_unm_servico.py`, `PROJECT_SPEC.md`. Versão 1.2.12.

---

### [2026-12-21] — Galeria e Gravações: janela maior e capturas recolhidas

**Pedido:** a parte de referência ideal, imagem da noite, verificação e importação ocupava o topo da janela; a câmera e
a gravação devem ser o foco e a janela pode ocupar mais da tela.

**O que mudou:** a janela passa a ocupar quase a tela toda (até 97% da largura e 96% da altura; `Modal` ganhou a opção
`cheia`, classe `.modal-cheia`). As três faixas de cima viraram uma linha só: o resumo (Referência 24/24, Noite,
Verificação ligada/desligada e alertas), o botão "Capturas e importação" (ou "e verificação"), que abre os quadros de
antes (fechado por padrão; fica aberto enquanto um lote de capturas roda), e o "Atualizar câmeras". O resto da altura
fica com a lista de câmeras e a câmera escolhida com a gravação.

**Arquivos:** `server/dashboard/src/components/Modal.tsx`, `server/dashboard/src/index.css`,
`server/dashboard/src/pages/Machines/MachineDetail/components/NVRCamerasGalleryModal.tsx`.

---

### [2026-12-21] — UNM2000: cópia antiga pede um backup novo; Telnet GEPON e login da API como padrão (agente 1.2.11)

**Pedido:** na TRILAN SERVER OLT o backup (agendado e manual) só marcava `BACKUP_ANTIGO` quando a UNM2000 parava de
exportar. O agente deve pedir o backup à UNM2000 quando a cópia estiver antiga, e o Telnet da UNM2000 deve vir com
usuário, senha e enable GEPON, podendo o admin trocar.

**O que mudou:**
- Agente 1.2.11 (`olt/unm2000.py`, `olt/unm2000_api.py`): em qualquer backup (agendado ou manual), se o zip mais
  recente da pasta estiver antigo, pede uma exportação pela API local da UNM2000 (a mesma de 23/10/2026: `Logon`,
  `ExportEMSCfg`, espera o zip novo) e processa a pasta de novo. Sem login ou com falha, fica `BACKUP_ANTIGO` (com o
  motivo sugerindo reiniciar os serviços). O login vem de `config_extra.api_usuario`/`api_senha`; a opção antiga
  `exportar_no_manual` (usuário/senha do equipamento, exportação antes de todo backup manual) continua valendo. Não
  roda no agente do Mikrotik (a API é local ao servidor da UNM2000).
- Servidor (`services/padroes_unm2000.py`): a config que vai ao agente (e as tarefas de ONU) completa os campos vazios
  das OLTs da UNM2000 com Telnet `GEPON`/`GEPON`/enable `GEPON` e o login padrão da API: usuário `Admin` e a senha das
  Configurações (Setting `unm2000_api_senha`, cifrada). A senha padrão **não** fica no código (repositório espelhado em
  um público): o super admin a grava uma vez em Configurações. Nada é gravado no equipamento: em branco vale o padrão.
- Painel: Configurações ganhou "UNM2000: login padrão da API"; o formulário da UNM2000 ganhou "Login da API da
  UNM2000" (opcional) e mostra "GEPON (padrão)" no Telnet, que deixou de ser obrigatório para monitorar as OLTs.

**Arquivos:** `agent/src/olt/unm2000.py`, `agent/src/olt/unm2000_api.py`, `agent/tests/test_unm2000_exportar.py`,
`server/api/services/padroes_unm2000.py`, `server/api/routers/agent.py`, `server/api/routers/settings_router.py`,
`server/api/schemas.py`, `server/api/services/provisionamento_onu.py`, `server/api/tests/test_padroes_unm2000.py`,
`server/dashboard/src/pages/Settings.tsx`, `server/dashboard/src/api/types.ts`,
`server/dashboard/src/pages/Machines/MachineDetail/utils.ts`,
`server/dashboard/src/pages/Machines/MachineDetail/components/EquipamentoFormModal.tsx`, `PROJECT_SPEC.md`.
Versão 1.2.11.

---

### [2026-12-21] — Reinício da UNM2000 sobe também os serviços parados (agente 1.2.10)

**Problema:** no primeiro teste do botão "Reiniciar serviços da UNM2000" (SMURFS SERVER OLT, agente 1.2.9), o agente
reiniciou os 4 serviços que estavam rodando (UnmPasNode, UnmNode, UNMCMService, UnmServiceMonitor) em 166 s, mas o
**UNMCMAgent** e o **UnmBus** continuaram parados: a lista do reinício só tinha os serviços em execução no momento do
pedido, e esses dois já estavam parados.

**Correção:** `unm_servico.reiniciar_unm2000` passa a subir também os serviços da UNM2000 que estavam parados (menos os
desativados), com o registro (`UnmBus`/`icegridregistry`) primeiro; a lista de serviços traz o tipo de partida
(`start_type`). O histórico mostra quando um serviço "já está em execução" (subiu junto com o que depende dele) e o
pedido aparece como "Reinicio dos servicos da UNM2000" em vez de "Provisionamento de ONU".

**Arquivos:** `agent/src/olt/unm_servico.py`, `agent/service.py`, `agent/tests/test_unm_servico.py`, `PROJECT_SPEC.md`.
Versão 1.2.10.

---

### [2026-12-21] — Botão "Reiniciar serviços da UNM2000" para o super admin (agente 1.2.9)

**Pedido:** quando a UNM2000 para de exportar o backup automático, o normal é reiniciar os serviços dela; o super
admin deve poder fazer isso pelo painel, sem acesso ao servidor. Caso de teste: SMURFS SERVER OLT, sem backup novo
desde 15/12/2026 (`BACKUP_ANTIGO`).

**O que mudou:**
- Agente 1.2.9: `onu_task` com `acao` = `REINICIAR_UNM2000` só reinicia os serviços da UNM2000, com o mesmo
  `unm_servico.reiniciar_unm2000` da 1.2.7 (para cada serviço esperando parar, sobe na ordem inversa esperando subir,
  até 3 tentativas; o `icegridregistry` para por último e sobe primeiro; com mais de 6 serviços com "unm" não
  reinicia e só lista). O reinício roda em segundo plano: a resposta diz se disparou e quais serviços, e cada passo vai
  ao histórico de eventos da máquina. Declara o recurso `reiniciar_unm2000` no ping (só no Windows). A mensagem de
  "disparado" deixou de falar do nome da ONU (vale para os dois casos).
- API: `POST /machines/{id}/equipamentos/{id}/unm2000/reiniciar`, só para o super admin (`exigir_super_admin`; vira a
  ferramenta `reiniciar_unm2000` do MCP, também só do super admin). Recusa OLT de outro fabricante, máquina offline e
  outra tarefa de ONU em andamento. O ping só entrega a tarefa a quem declara `reiniciar_unm2000`: um agente anterior
  a trataria como provisionamento e recebe recusa ("anterior à 1.2.9"). O pedido vai para a Auditoria.
- Painel: "Reiniciar serviços da UNM2000" no menu "Mais ações" do cartão da OLT UNM2000, só para o super admin, com
  confirmação.
- Testes: `agent/tests/test_unm_servico.py` (reinício sem Telnet nem nome) e `server/api/tests/test_provisionamento_onu.py`
  (tarefa só para UNM2000, entrega só ao 1.2.9, rota, catálogo do MCP só do super admin).
- **Atenção:** o reinício com a espera da 1.2.7 ainda não tinha sido conferido numa máquina. Se algum serviço não
  subir, o log diz qual, e ele precisa ser iniciado no services.msc. Quando a parada do backup é o `PYTHONHOME` sumido
  dos serviços `UNMCMService`/`UNMCMAgent` (18/11 e 17/12/2026), reiniciar não resolve.
- **Versão:** 1.2.9.

---

### [2026-12-21] — Clique na notificação leva ao equipamento

**Pedido:** no pop-up de alertas e na aba Notificações, clicar numa notificação deve levar direto ao equipamento.

**O que mudou:**
- Painel: os alertas do pop-up do login, da aba Notificações e do bloco "Notificações abertas" da Visão Geral viram
  botões (`linkNotificacao`, em `utils/notificacoes.ts`). Alerta de máquina (backup com falha, agente offline, disco do
  servidor) abre a máquina. Alerta de equipamento abre a máquina com `?equipamento=<id>&abrir=<janela>`: a página rola
  até o cartão do equipamento, abre o grupo dele, destaca o cartão por alguns segundos e abre a janela do alerta
  (câmera offline: Galeria e Gravações já na câmera; ONU/sinal óptico: ONUs; alarme: alarmes; antena: antenas;
  PABX/ramal: PABX; licença da UNM2000: só o cartão). Personalizada (sem máquina) continua sem clique. O pop-up fecha ao
  clicar.
- API: `GET /api/v1/notificacoes` completa na resposta o `machine_id` dos alertas de equipamento (no banco eles só
  guardam `nvr_id`) e traz `camera_canal`; a notificação guardada não muda. Teste `test_notificacao_destino.py`.
- Sem mudança no agente nem no banco.

---

### [2026-12-18] — Galeria de câmeras abre na hora: lista sem as fotos, foto da câmera selecionada sob demanda

- **Problema:** a Galeria demorava para abrir porque `GET .../equipamentos/{id}/cameras` devolvia a referência e a imagem da noite de TODAS as câmeras em base64 (dezenas de MB num equipamento grande), embora a tela mostre a foto de uma câmera por vez.
- **Correção:** a rota ganhou `aviso_foto` (padrão `true`, o MCP continua igual) e os campos `tem_imagem_referencia`/`tem_imagem_noite`. A Galeria lista com `incluir_imagens=false&aviso_foto=false` (só os dados, poucos KB) e, ao selecionar uma câmera, busca só as fotos que faltam em `.../cameras/{canal}/imagem` ("Carregando imagem..." no painel). As fotos baixadas ficam guardadas enquanto o modal está aberto (voltar a uma câmera é instantâneo) e sobrevivem ao recarregar a lista se forem da mesma captura; uma captura feita durante o download vale mais que a foto baixada. Com o servidor antigo (aviso em texto no lugar da foto), o painel trata o aviso como "tem foto". O `PlanilhaCamerasCampo` (cadastro do equipamento) também passou a pedir a lista sem fotos (só usa contagem e pastas). O status "OK" da captura da noite passou a olhar `tem_imagem_noite`, para não sumir quando a foto não vem na lista.
- **Arquivos:** `server/api/routers/equipamentos.py`, `server/api/schemas.py`, `server/dashboard/src/api/types.ts`, `pages/Machines/MachineDetail/components/NVRCamerasGalleryModal.tsx` e `PlanilhaCamerasCampo.tsx`, teste novo `server/api/tests/test_galeria_lista_sem_fotos.py`, `PROJECT_SPEC.md`.

### [2026-12-18] — Merge da producao no isaque (PRs #32 a #35: Galeria e Gravações, Dockerfiles, agente 1.2.8)

- **Merge:** `isaque_repo/producao` (17 commits) no `isaque`, antes de publicar a Galeria sem fotos na lista. Auditoria sem achados (datas com fuso, segredos, isolamento por conta); `main.py` só move a gravação das imagens para segundo plano.
- **Conflitos:** `NVRCamerasGalleryModal.tsx` (a abertura direto na câmera do link, da Helena, junto com a lista sem fotos), `PROJECT_SPEC.md` (rota `/cameras` com `gravacao` e com as fotos sob demanda) e este changelog. O campo `gravacao` da lista não depende das fotos.

---

### [2026-12-18] — Galeria e Gravações numa janela só; câmera do dashboard abre direto

**Pedido:** juntar os botões "Galeria" e "Gravações" do equipamento num só, com as fotos da câmera e, ao lado, a
gravação dela; e, no widget de câmeras do dashboard, o clique numa câmera abrir essa janela já na câmera escolhida.

**O que mudou:**
- Painel: o cartão do NVR/Digifort/Defense tem só o botão **Galeria e Gravações**. A janela é a antiga Galeria (lista
  de câmeras à esquerda) e, no detalhe da câmera, ao lado das fotos, o bloco **Gravação** (rede, gravação, dias
  gravados, pasta do Digifort e mapa de 15 dias; abaixo das fotos em tela estreita). A pesquisa da lista também acha
  "sem gravacao"/"com gravacao". A janela separada de Gravações (`RecordingModal.tsx`) foi apagada
  (`components/GravacaoCamera.tsx` faz o bloco, com a mesma regra de situação).
- API: `GET .../equipamentos/{id}/cameras` traz `gravacao` em cada câmera, já pareada pelo servidor (no Digifort/Defense
  o canal da Galeria não é o do relatório do agente, ver `parear_cameras`).
- Dashboard: no widget de câmeras, o nome do equipamento e cada câmera listada viram link para
  `/maquinas/<máquina>?galeria=<equipamento>&canal=<canal>&camera=<nome>`; a máquina abre a janela na câmera (pelo canal
  do relatório, pelo canal da Galeria no NVR e, por fim, pelo nome), rola a lista até ela e limpa a URL. Câmera avulsa
  (tipo CAMERA) abre o gravador que a reporta. No **link público** nada é clicável: o servidor só manda `maquina_id`/
  `galeria_id` fora do link público (`ctx.publico`).
- Testes: `test_dashboard_status_equipamentos.py` (ids e canal só no painel logado; câmera avulsa aponta para o
  gravador) e `test_galeria_pasta_gravacao.py` (`_campos_gravacao`). Sem mudança no agente nem no banco.

---

### [2026-12-18] — E-mail do relatório sem formatação no Outlook

**Problema:** o relatório de verificação de câmeras e backup chegava com tudo num parágrafo só no Outlook desktop e
certo no Gmail. O HTML do corpo era o texto cru dentro de um `<div>` que dependia de `white-space:pre-wrap` para
manter quebras de linha e recuos; o Outlook desktop (motor do Word) ignora esse estilo.

**Correção:** `_set_body` (`server/api/services/email_service.py`) passa a gerar as quebras como `<br>` e os recuos e
espaços repetidos como `&nbsp;`, com a fonte monoespaçada também em `<font>`, sem `white-space`. O texto puro não
mudou. Teste novo em `server/api/tests/test_email_resend.py`. Não mexe em agente nem em banco; só o servidor.

---

### [2026-12-18] — ONUs não autorizadas no `consultar_onus` (agente 1.2.8)

- **Pedido:** o MCP não mostrava as ONUs ligadas na PON esperando autorização; para provisionar era preciso saber o
  serial e a posição.
- **Agente 1.2.8:** a leitura Telnet da família clássica (AN5516/AN5116) roda também `show discovery slot all pon all`
  (só leitura; formato conferido na Surfland) e manda `nao_autorizadas` por OLT: slot, pon, tipo e serial (as senhas
  da tabela não são guardadas). `null` quando a OLT não tem o comando (família `config`, AN6000: ainda não lida).
- **Servidor:** `consultar_onus` devolve `nao_autorizadas` em cada OLT e o total em `totais.nao_autorizadas`; as
  instruções do MCP citam a lista antes do `provisionar_onu`.
- **Arquivos:** `agent/src/olt/unm_telnet.py`, `agent/tests/test_unm_telnet.py`, `server/api/services/consultas_onus.py`,
  `server/api/mcp_server/servidor.py`, `server/api/tests/test_consultas_onus.py`.
- **Versão:** 1.2.8.

### [2026-12-18] — Dokploy da Trilan: build por Dockerfile; deploy sem queda tentado e desfeito

- **Feito no Dokploy** (`dokploy.suportetrilan.com.br`, não pelo repositório): Backend e Frontend passaram de
  Railpack para **Dockerfile** (`Dockerfile` no caminho de cada app). O Frontend recebeu `VITE_API_URL` em
  Build-time Arguments. Primeiro deploy: Backend em 7 min (sem cache) e Frontend em 27 s; o seguinte (PR #31), Backend
  em 57 s. Para voltar: Build Type = Railpack 0.15.4.
- **Deploy sem queda — tentado e DESFEITO (incidente das 13:23 às 13:51 UTC):** foi configurado healthcheck do Swarm
  (Backend: `python -c` chamando `/api/v1/agent/config` em `127.0.0.1:8000`, timeout 5 s, `StartPeriod` 300 s) com troca
  `start-first`. No deploy de teste, o container novo passou a demorar mais de 5 s para responder ao healthcheck nos
  primeiros minutos; o Swarm o marcava `unhealthy`, matava e recriava, e a API alternou 401/502/timeout por quase
  30 min (o deploy do PR #32 entrou no meio). O teste de renomeação na Surfland ficou inconclusivo por isso. Correção:
  `healthCheckSwarm` e `updateConfigSwarm` apagados nos dois apps e novo deploy do Backend às 13:49 (1 min de 502;
  estável desde 13:51). **Antes de tentar de novo:** descobrir por que o container novo fica lento logo depois de subir
  (suspeita: a regravação das imagens das câmeras, agora em segundo plano, disputando com os pedidos) e usar um
  healthcheck com timeout folgado e que só fique saudável depois dessa etapa.
- Documentação atualizada: `CLAUDE.md` (Produção no Dokploy), `PROJECT_SPEC.md` (tabela de serviços) e comentários do
  `.github/workflows/ci.yml`.

### [2026-12-18] — API atende logo depois do deploy (imagens das câmeras gravadas em segundo plano)

- **Problema:** no primeiro deploy com Dockerfile (12:59 UTC) a API ficou uns 6 min respondendo 502: a partida
  (`_iniciar_tarefas_de_fundo`) esperava `sincronizar_imagens_existentes` regravar em pasta as imagens de referência de
  todas as câmeras antes de aceitar pedidos. Os agentes que pingaram nesse tempo receberam erro (o reinício da 1.2.7
  não chegou à Surfland por isso). Com o Railpack era igual, escondido na demora do build.
- **Correção** (`server/api/main.py`): a gravação vira a tarefa `_imagens_depois_historico`; a API atende na hora, e o
  histórico e a retenção continuam começando só depois das imagens. Teste: `tests/test_partida_rapida.py`.

### [2026-12-18] — Deploy mais rápido: Dockerfiles prontos para o Dokploy e CI sem falha falsa

- **Problema:** em 17/12/2026 os deploys na `producao` levaram de 12 a 35 min, e 5 de 11 falharam. O Railpack monta tudo
  do zero na VM a cada deploy (Python, `pip install`, `npm install`), e o CI marcava falha ("terminou como ''") quando a
  consulta ao Dokploy voltava vazia (530 do Cloudflare) ou passava de 30 min com o deploy ainda rodando.
- **Dockerfiles** (`server/api/Dockerfile`, `server/api/.dockerignore`, `server/dashboard/Dockerfile`): ordem pensada
  para o cache do Docker da VM (dependências numa camada própria, que só muda com o `requirements.txt` ou o
  `package-lock.json`). Backend em Python 3.11 (o mesmo do Railpack e do CI), sem `gcc`/`libpq-dev` (as dependências
  vêm como wheels), `uvicorn main:app` na porta `${PORT:-8000}`, um processo. Frontend com `npm ci` e nginx
  (`nginx-spa.conf`); `VITE_API_URL` vira argumento de build.
- **Troca no Dokploy (feita à parte, com autorização):** tipo de build de Railpack para Dockerfile nos dois
  Applications (Backend: `Dockerfile` em `/server/api`; Frontend: em `/server/dashboard`, com `VITE_API_URL` em
  Build-time Arguments) e conferência da porta do domínio. Até a troca, a produção continua no Railpack.
- **CI** (`.github/workflows/ci.yml`): job novo "Imagens Docker (build)" monta as duas imagens (o deploy depende dele;
  não é check obrigatório do ruleset). A espera do deploy só termina com `done` ou `error`; resposta vazia ou outro
  estado continua esperando até o limite.

### [2026-12-17] — Chamados do GLPI que não abriam (imagens embutidas) e merge da producao (PRs #25 a #27)

- **Problema:** os chamados #1069, #1070 e #1071 (Recanto Real) foram abertos com 12 imagens de referência dentro do
  texto (data URI, 5,8 MB) e o GLPI passou a mostrar "Ocorreu um erro inesperado" ao abri-los: o Controller não
  conseguia ver nem fechar. A entrada "Chamado manual no padrão do automático" (abaixo) dizia que o GLPI aceita imagem
  em data URI; ele grava, mas não abre o chamado com esse tamanho, e nenhum chamado com imagem embutida tinha aberto
  antes (os antigos com imagem eram links de 1 a 4 KB).
- **Reparo no GLPI:** os três chamados tiveram as imagens trocadas por um aviso (`PATCH /Assistance/Ticket/{id}`,
  texto de 5,8 MB para 5 KB). Cópia do texto original na VM em `~/glpi_backup_chamados_1069_1071.json`.
- **Correção:** `glpi.limitar_imagens` (em `criar_chamado` e `adicionar_acompanhamento`): toda imagem vira miniatura
  JPEG (até 640 px, até 90 KB) e o total de imagens de um texto tem teto `LIMITE_HTML_IMAGENS`, hoje **0**: nenhuma
  imagem vai ao GLPI até um teste confirmar um tamanho que abre; o chamado avisa quantas ficaram de fora. Vale para o
  chamado manual e para os automáticos (câmera offline e registro semanal).
- **Também:** a tentativa de abrir chamado às 16:3x falhou com `ConnectionError` ao falar com o GLPI enquanto a VM
  estava sobrecarregada pelos deploys seguidos (carga 47, swap cheio).
- **Merge:** `isaque_repo/producao` com os PRs #25 a #27 (nome da ONU na UNM2000, `nome_aplicado`, reinício da
  UNM2000, agente 1.2.5). Auditoria sem achados (datas, segredos, isolamento por conta); CI verde.
- **Arquivos:** `server/api/services/glpi.py`, `server/api/tests/test_glpi_automatico.py`.

### [2026-12-18] — Reinício da UNM2000 desligado no servidor; agente espera cada serviço parar e subir (1.2.7)

- **Incidente:** na Surfland a 1.2.6 reiniciou a UNM2000 depois de uma renomeação. O `net stop` desistiu antes de o
  UnmNode e o UnmPasNode pararem ("could not be stopped"), a partida veio cedo ("starting or stopping") e ficaram
  parados UnmNode, UnmPasNode, UNMCMAgent e UnmServiceMonitor (iniciados à mão). A OLT não foi afetada.
- **Servidor:** `REINICIAR_UNM2000 = False` em `services/provisionamento_onu.py`: nenhuma tarefa pede o reinício até o
  1.2.7 ser conferido numa máquina.
- **Agente 1.2.7:** depois de cada `net stop`, espera o estado STOPPED (até 180 s); na volta, espera o serviço estar
  parado, dá a partida, espera RUNNING e tenta até 3 vezes; o que não subir vai ao log em ERROR.
- **Arquivos:** `server/api/services/provisionamento_onu.py`, `server/api/tests/test_provisionamento_onu.py`,
  `agent/src/olt/unm_servico.py`, `agent/tests/test_unm_servico.py`.
- **Versão:** 1.2.7.

### [2026-12-17] — Reinício da UNM2000: só os serviços do servidor dela (agente 1.2.6)

- **Problema:** na Surfland a 1.2.5 achou 8 serviços com "unm" (mais que o limite de 6) e, pela trava, não reiniciou
  nada: além dos 6 do servidor da UNM2000 (`icegridregistry.UnmBusIceGrid`, `icegridnode.UnmBusIceGrid.UnmRpcNode1` e
  `.PasRpcNode1`, `UNMCMService`, `UNMCMAgent`, `UnmServiceMonitor`) vieram `FileZilla Server` (FTP dos backups das
  OLTs) e `Tomcat9` (web), que moram na pasta da UNM2000.
- **Correção:** FileZilla e Tomcat ficam de fora da busca; o `icegridregistry` para por último e sobe primeiro (os nós
  dependem dele); a tarefa pode trazer a lista exata `servicos_unm2000`, que vale no lugar da busca (ajuste futuro sem
  agente novo).
- **Arquivos:** `agent/src/olt/unm_servico.py`, `agent/src/olt/provisionar_onu.py`, `agent/tests/test_unm_servico.py`.
- **Versão:** 1.2.6.

### [2026-12-17] — Reinício da UNM2000 depois de gravar o nome da ONU (agente 1.2.5)

- **Problema:** o nome gravado no banco (1/5/21 da Surfland, "BLOCO 07 - AP 7201") aparece no painel, mas não na tela
  da UNM2000: o servidor dela carrega os objetos na memória ao subir.
- **Decisão do usuário:** reiniciar o serviço da UNM2000 sempre depois de gravar um nome (a gerência das ONUs fica
  fora alguns minutos a cada nome).
- **Correção:** toda tarefa com nome (`provisionar_onu` com `nome` e `renomear_onu`) leva `reiniciar_unm2000`; o agente
  1.2.5, depois de gravar o nome, acha os serviços do Windows com "unm" no nome, na exibição ou no caminho do executável
  (sem MySQL/MariaDB nem o próprio agente), e em segundo plano faz `net stop /y` em cada um em execução e `net start` na
  ordem inversa (`agent/src/olt/unm_servico.py`). Com mais de 6 candidatos não reinicia nada e só lista (o nome dos
  serviços da UNM2000 não era conhecido). A mensagem do resultado diz quais serviços foram reiniciados.
- **Arquivos:** `agent/src/olt/unm_servico.py` (novo), `agent/src/olt/provisionar_onu.py`,
  `server/api/services/provisionamento_onu.py`, `server/api/routers/equipamentos.py`, testes.
- **Versão:** 1.2.5.

### [2026-12-17] — `nome_aplicado` do nome da ONU (correção da entrada anterior)

- **Problema:** o agente 1.2.4 grava o nome da ONU, mas o envio do resultado (`send_resultado_provisionamento_onu`)
  não levava `nome_aplicado`. Com isso o `renomear_onu` devolvia `nome_aplicado: null` (visto na ONU 1/5/21 da
  Surfland, renomeada com sucesso para "BLOCO 07 - AP 7201"), e o `provisionar_onu` com `nome` acrescentaria o aviso
  de "agente anterior à 1.2.4" mesmo com o nome gravado.
- **Correção:** o agente passa a mandar `nome_aplicado` (entra na próxima versão do agente). O servidor, para os
  agentes 1.2.4 já instalados: no RENOMEAR, `nome_aplicado` = `sucesso`; no provisionamento com nome, se o agente
  declara `renomear_onu`, vale a mensagem dele ("O nome NAO foi gravado" = falso) e o aviso de agente antigo só sai
  para quem não declara o recurso.
- **Arquivos:** `agent/src/application/api_client.py`, `server/api/routers/equipamentos.py`, testes.

### [2026-12-17] — Nome da ONU na UNM2000: `nome` no provisionar_onu e ferramenta `renomear_onu` (agente 1.2.4)

- **Problema:** a ONU provisionada pelo MCP (Surfland, 1/5/21, FHTT969ebfe8) aparecia sem nome no painel. A OLT não
  guarda nome: o painel mostra o `t_ontdevice.cobjectname` do MySQL da UNM2000, que o agente só lia (usuário
  `zabbix_reader`, só SELECT). A ONU recém-autorizada fica com o nome automático `PON[5]-AN5506-04-FA[21]`, criado
  ~1 s depois da autorização. O root desse MySQL só aceita conexão por 127.0.0.1.
- **Correção:** o agente (no próprio servidor da UNM2000) grava o nome pelo root local, só na linha do serial pedido
  (`unm_nomes.gravar_nome`, espera até 40 s a linha aparecer e limpa o cache de nomes da leitura).
  `provisionar_onu` ganhou o campo opcional `nome` (gravado depois de a OLT aceitar todos os comandos; resultado em
  `nome_aplicado`) e há a rota nova `POST /machines/{id}/equipamentos/{id}/onus/renomear` (ferramenta do MCP
  `renomear_onu`, grupo de operação "onus"), que troca o nome de uma ONU da última leitura sem mexer na OLT. Ambas vão
  ao agente pelo mesmo `onu_task`; o RENOMEAR só a quem declara o recurso `renomear_onu` (>= 1.2.4), e o
  provisionamento com nome num agente antigo avisa que o nome não foi gravado. Na mesma rodada, a mensagem de erro do
  provisionamento diz "Nada foi aplicado" quando o primeiro comando falha (antes dizia que os anteriores já estavam
  aplicados).
- **Atenção:** a gravação é direta no banco da UNM2000; a tela da UNM2000 aberta pode precisar ser atualizada para
  mostrar o nome novo.
- **Arquivos:** `agent/src/olt/unm_nomes.py`, `agent/src/olt/provisionar_onu.py`, `agent/src/application/status_olt.py`,
  `agent/service.py`, `agent/service_linux.py`, `server/api/schemas.py`, `server/api/services/provisionamento_onu.py`,
  `server/api/routers/equipamentos.py`, `server/api/routers/agent.py`, `server/api/mcp_server/servidor.py`, testes.
- **Versão:** 1.2.4.

### [2026-12-17] — Merge da producao no isaque (PR #24 da Helena)

- **Entrou:** relatório de período na aba Clientes/Setores (no lugar do relatório mensal), notificações só dos
  equipamentos da conta e relatório de 24 h anexado ao e-mail diário (migração `notificacoes_email_reenvio.anexo`/
  `anexo_nome`), provisionamento de ONU na AN5516 (pon no whitelist, serial em hexadecimal minúsculo) e limpeza de
  funções e scripts sem uso. Auditoria sem achados (datas, segredos, isolamento por conta).
- **Bloqueado:** `server/dashboard/vite.config.js`, `vite.config.d.ts` e `tsconfig*.tsbuildinfo` (commit `04f0282`),
  gerados por `tsc -b`. O Vite lê `vite.config.js` antes do `.ts`, então a cópia compilada passaria a valer no lugar
  do `vite.config.ts` e esconderia as próximas mudanças nele. Removidos e postos no `server/dashboard/.gitignore`.

### [2026-12-17] — Erro 500 ao abrir chamado com atribuição ao controller

- **Problema:** ao abrir o chamado pelo painel (entrada abaixo) aparecia erro, embora o chamado fosse criado no GLPI
  e atribuído ao grupo Controller (ex.: #1071, Recanto Real). O GLPI responde a `POST .../TeamMember` com 201 e corpo
  vazio; o `_pedir` fazia `r.json()` e o `JSONDecodeError` subia até a rota (`_atribuir_ao_controller` só tratava
  `GlpiErro`). O chamado automático passava pela mesma função.
- **Correção:** `_pedir` devolve `None` em 204 ou em 200/201 sem JSON; `_atribuir_ao_controller` também registra no
  log qualquer outro erro, sem derrubar a abertura (o chamado já existe). Teste `test_atribuir_aceita_201_sem_corpo`.
- **Arquivos:** `server/api/services/glpi.py`, `server/api/services/glpi_automatico.py`, `server/api/tests/test_glpi.py`.

---

### [2026-12-17] — Limpeza: funções sem uso e scripts antigos de `tools/`

**Problema:** sobraram funções que nada chama mais (substituídas por versões novas) e scripts avulsos de antes do
agente atual, o que confundia quem procura onde algo é feito.

**Correção:** apagados, depois de conferir que nenhum código (nem o dashboard, nem testes de produção) os usa:
- Agente: `coletar_presenca_defense` (`vms/defense.py`), `descrever` (`application/agenda.py`) e `nomes_das_onus`
  (`olt/unm_nomes.py`; os testes passam a usar `consultar_nomes`, que é o que a coleta chama).
- API: `encontrar_backup_individual` (`services/backup_guardado.py`), `proxima_ocorrencia` (`services/agenda.py`),
  `save_zip` e `delete_old_backups` (`services/storage_service.py`; a gravação real é `save_zip_stream`, e os testes
  de armazenamento passam a gravar por ela).
- Painel: `linkBackupGuardado` (substituída por `linkBackupIndividual`), `fetchWidgetCatalog`, `fmtSchedule`,
  `isStatusOk`, `safeFileName` e `backupZipFilename`.
- `tools/`: `agente_digifort.py`, `agente_webhook_digifort.py`, `simulador_digifort.py`, `test_webhook.py`,
  `snmp_sniffer.py` e `teste_print_hikvision.py` (o agente já cobre Digifort e Hikvision); `tools/README.md` atualizado.

**Mantidos de propósito:** o webhook do Digifort no servidor e o tipo CAMERA (o CFTV 04 da Navarro ainda depende do
webhook, sem `pasta_gravacoes`, e há 286 câmeras avulsas cadastradas), `webhook_defense.py`,
`tools/verificar_regras.py`, os testes ponta a ponta e `archive/`.

**Testes:** API igual a antes (só as 8 falhas conhecidas de caminho longo no Windows em `test_backup_guardado.py`);
`test_unm_telnet` com as mesmas 2 falhas que já tinha sem esta mudança; build do painel ok.

---

### [2026-12-17] — Notificações só dos equipamentos cadastrados e relatório de 24 h no e-mail diário

- **Pedido**: a aba Notificações deve mostrar só as notificações dos equipamentos cadastrados (o super admin continua vendo todas), e o e-mail diário com o resumo das notificações deve levar o relatório de 24 h.
- **Aba Notificações**: nova rota `GET /notificacoes/tipos-disponiveis` diz quais tipos a conta pode usar, pelas máquinas e equipamentos ativos dela (ex.: sem PABX, somem "PABX" e "Ramal do PABX"; OLT VSOL ou Huawei não mostra a licença da UNM2000; só Mikrotik não mostra o disco do servidor). As preferências gerais, os cards Câmeras offline, OLTs e Alarmes e a lista "O que eu recebo por e-mail" seguem essa lista. Super admin: todos. A tela de usuários da conta (Minha Conta) não mudou. Tipos já escolhidos antes continuam salvos, só não aparecem.
- **E-mail diário (7h)**: leva em anexo o PDF das últimas 24 h (o mesmo do botão Relatório da aba Clientes/Setores), com as máquinas que cada pessoa vê, e passa a sair **todo dia**, mesmo sem avisos ("nenhum aviso" no assunto). Quem recebe os mesmos avisos e as mesmas máquinas vai no mesmo e-mail. Conta vencida ou suspensa não recebe o relatório (os avisos continuam). Se o PDF falhar, o e-mail sai sem ele (no log). A nova tentativa depois de falha do SMTP sai com o anexo (colunas `anexo`/`anexo_nome` em `notificacoes_email_reenvio`). Na primeira rodada depois da publicação, o sistema só marca o horário (Setting `notificacoes_relatorio_diario`), para não disparar e-mails no meio do dia; o primeiro relatório sai às 7h seguintes.
- **Arquivos**: `services/notificacoes.py` (`TODOS_OS_TIPOS`, `tipos_disponiveis`, `enviar_resumo_diario`, `_relatorio_24h`), `services/relatorio_periodo.py` (`agrupar_por_cliente`, agora usado pela rota do relatório e pelo e-mail), `routers/notificacoes.py`, `routers/customers.py`, `models.py` e `main.py` (colunas do reenvio); testes `test_tipos_notificacao.py` (novo), `test_resumo_diario_notificacoes.py`, `test_relatorio_periodo.py`; painel: `NotificacoesPage.tsx`, `MinhasNotificacoesCard.tsx`, `Contas/NotificacoesUsuarioCampo.tsx`, `api/client.ts`.

---

### [2026-12-17] — Relatório de período na aba Clientes/Setores (no lugar do relatório mensal)

- **Pedido**: o relatório feito com o histórico deixa de ser por Cliente e passa para a aba Clientes/Setores, com escolha de quais Clientes ou máquinas entram e do período (24 h, semanal, mensal, 90 dias, 1 ano ou datas), como no Histórico da máquina.
- **Como ficou**: o botão "Relatório mensal" saiu da tela do Cliente (o "Relatório PDF" do estado atual continua lá). Na aba Clientes/Setores, o botão "Relatório" abre a lista de Clientes com caixinha (marcar o Cliente marca todas as máquinas dele; dá para abrir e desmarcar uma a uma), com busca, "Marcar todos" e o seletor de período. Sai um PDF só: a 1ª página traz os totais e a disponibilidade das máquinas, separada por Cliente/Setor; depois, uma página por máquina (equipamentos com problema, saúde do servidor e ocorrências), com o mesmo conteúdo do mensal. Em 24 h, a saúde do servidor usa as leituras de 5 min; até 31 dias, as de hora em hora; acima disso, as diárias.
- **Mudança de API**: saíram `GET /clients/{id}/relatorio-mensal/meses` e `GET /clients/{id}/relatorio-mensal` (entrada "Relatório mensal por Cliente/Setor" abaixo). Entrou `GET /clients/relatorio-periodo?clientes=..&maquinas=..&periodo=..` (ou `de`/`ate`). O painel manda o Cliente inteiro quando todas as máquinas dele estão marcadas, para a URL ficar curta. As ferramentas do MCP acompanham sozinhas (`listar_meses_relatorio_mensal` e `baixar_relatorio_mensal` dão lugar a `baixar_relatorio_periodo`).
- **Arquivos**: `services/relatorio_mensal.py` -> `services/relatorio_periodo.py`, `services/relatorio_pdf.py` (`gerar_pdf_mensal` -> `gerar_pdf_periodo`), `routers/customers.py`, `tests/test_relatorio_mensal.py` -> `tests/test_relatorio_periodo.py` (inclui a rota: Clientes + máquinas avulsas, conta e máquinas do usuário, período inválido); painel: `pages/Customers/components/RelatorioPeriodoModal.tsx` (novo), `CustomersPage.tsx`, `CustomerDetail/index.tsx`, `CustomerHeader.tsx`, `api/client.ts`; `RelatorioMensalModal.tsx` removido.

---

### [2026-12-17] — UNM2000 sem exportar backup ("backup task error"): PYTHONHOME dos serviços (correção no servidor, sem código)

- **Problema**: o backup da OLT UNM2000 falhava com "backup task error". O UNM parou de gerar o `*_allback.zip`, e o agente não tinha o que copiar. A mesma falha já tinha acontecido em 18/11/2026 no UNM2000 da Trilan OLT (192.168.75.27). Lá o log do UNM mostrava `Init directory for database ... error` e `Get table list from <db> error`.
- **Causa**: o exportador do UNM (serviços `UNMCMService` e `UNMCMAgent`) usa um Python 2.7 embutido (`<UNM>\platform\thirdparty\win32_vc9_x86\...\python27.dll`). Esse Python só acha a biblioteca padrão pela variável `PYTHONHOME`. A variável sumiu do sistema, provavelmente quando instalaram um Python 3 na máquina. Sem ela, o Python do UNM quebra com "No module named site" e a exportação falha.
- **Correção**: criar `PYTHONHOME=<UNM>\platform\thirdparty\win32_vc9_x86\Python27` só nos dois serviços do UNM, no valor `Environment` (REG_MULTI_SZ) de `HKLM\SYSTEM\CurrentControlSet\Services\UNMCMService` e `...\UNMCMAgent`. Não criar no sistema inteiro, para não quebrar o Python 3. Depois, reiniciar os dois serviços (a gerência do UNM fica fora por alguns instantes; combinar o horário com o cliente). Com isso a exportação voltou e o backup deu OK, também em 17/12/2026.
- **Como diagnosticar**: ver a data do último `*_allback.zip` no `emsback`; procurar "No module named site" nos `.log` do UNM; ler o `Environment` dos dois serviços; ver se há Python 3 instalado (`where.exe python` e a lista de programas instalados, com a data). Se o `PYTHONHOME` estiver certo, a causa é outra: verificar o espaço em disco e os serviços do UNM e do banco.
- **Arquivos**: nenhum (correção feita no servidor do cliente).

---

### [2026-12-17] — Provisionamento de ONU: serial com hexadecimal em minúsculas na AN5516

- **Problema:** com o `pon` já no ar, a AN5516 da Surfland aceitou a sintaxe e recusou o serial: `[Error -598]: Invalid Physical ID.` para `FHTT969EBFE8`.
- **Causa:** o servidor manda o serial normalizado em maiúsculas; a OLT só aceita o hexadecimal em minúsculas (`FHTT969ebfe8`), como ela mesma lista em `show discovery`/`show authorization`.
- **Correção:** `serial_cli_classico` em `services/provisionamento_onu.py` (só no `set whitelist` da família clássica; MAC de EPON e a família `config` da AN6000 seguem sem mudança, a conferência continua em maiúsculas) e testes em `tests/test_provisionamento_onu.py`.

### [2026-12-17] — Provisionamento de ONU: `pon` no lugar de `link` na AN5516

- **Problema:** no primeiro teste numa OLT real (Surfland, AN5516, 17/12/2026) o `set whitelist` da família clássica parou com `% Unknown command.`.
- **Causa:** conferido com `?` na própria OLT, o parâmetro depois de `slot` é `pon`, não `link` (sintaxe da skill, que nunca tinha rodado). Sintaxe certa: `set whitelist phy_addr address <SN> password null action add slot <s> pon <p> onu <n> type <modelo>`, no diretório `onu`.
- **Correção:** `services/provisionamento_onu.py` (`_comandos_classico`) e `tests/test_provisionamento_onu.py`. Sem agente novo (os comandos vêm do servidor). Os comandos de WAN e bridge da AN5516 continuam sem conferência numa OLT real.

### [2026-12-17] — Chamado manual no padrão do automático, com as câmeras offline e as imagens

**Pedido:** a abertura manual de chamado deve sair igual à automática, já com as câmeras offline na descrição e as
imagens de referência delas anexadas; o usuário escolhe outras referências, envia fotos do computador ou do celular,
vê a prévia e só revisa e envia.

**Mudança:**
- `GET .../chamados/sugestao`: título `<Cliente> POP`, urgência média, categoria Manutenção (id procurado no GLPI) e
  atribuição ao controller; com câmera offline, a descrição usa `glpi_automatico.texto_cameras_offline` (lista das
  offline e a seção de câmeras do e-mail de cada gravador, sem traços) e devolve `cameras_offline` com
  `tem_referencia`. `cameras_offline_do_cliente` passou a aceitar `machine_id` e `maquinas_permitidas`.
- Rotas novas `GET .../chamados/referencias` (câmeras do Cliente com referência) e
  `.../referencias/{camera_id}/miniatura` (JPEG 480 px), filtradas pelo Cliente e pelas máquinas do usuário.
- `POST .../chamados`: `referencias`, `imagens` (até 12 ao todo) e `atribuir_controller`; as imagens entram no corpo
  do chamado como no automático; urgência 3 leva impacto e prioridade 3.
- `glpi.imagem_html`: imagem acima de 1,5 MB agora é reduzida para JPEG (1600 px, depois 1024 px) em vez de ficar de
  fora (referências em 4K e fotos de celular).
- Painel (`AbrirChamadoModal`): tudo pré-preenchido, caixa "Atribuir a controller", grade de imagens com prévia,
  zoom e remover, escolha de outras referências com busca e envio de fotos (reduzidas no navegador para JPEG 1600 px).

**Arquivos:** `server/api/routers/glpi.py`, `server/api/services/glpi.py`, `server/api/services/glpi_automatico.py`,
`server/api/tests/test_glpi_automatico.py`, `server/dashboard/src/api/glpi.ts`,
`server/dashboard/src/components/glpi/AbrirChamadoModal.tsx`, `PROJECT_SPEC.md`. Sem mudança no agente.

---

### [2026-12-17] — Verificação diária das imagens das câmeras (agente 1.2.3)

- **Pedido:** detectar câmera com imagem suja, embaçada, com teia, coberta por mato, virada ou corrompida. Decisões do usuário: a imagem da noite (infravermelho mostra sujeira e teia) é comparada com uma **referência noturna** definida por ele, toda noite; a imagem do dia é comparada com a **referência ideal**, todo dia.
- **Como funciona:** liga por equipamento na Galeria ("Verificação diária das imagens"; NVR, DIGIFORT, DEFENSE). O `/agent/config` passa a mandar `analise_imagem` (câmeras com referência ideal e/ou noturna, o horário da referência ideal e as datas das imagens que o servidor já tem). A rotina nova do agente (`src/application/verificacao_imagens.py`, ciclo de 10 min fora do backup, até 20 capturas por ciclo, 3 tentativas por dia com 1 h entre elas) busca na gravação do NVR a madrugada do dia (a partir das 7h) e um quadro no horário da referência ideal (15 min depois dele), e envia pelo `night-image` com `periodo`. DIGIFORT/DEFENSE: dia ao vivo até 1 h depois do horário; a noite continua vindo da rotina da noite.
- **Horário da referência:** `nvr_cameras.perfect_image_hora` = hora da captura ao vivo (Brasília), da gravação usada ou 12:00 para imagem enviada do computador e referências antigas. Trocar a referência apaga a imagem do dia e o histórico do dia.
- **Comparação (servidor, `services/analise_imagem.py`, Pillow que já vinha com o reportlab):** as duas imagens reduzidas a 320x180 em cinza; nitidez (variância do Laplaciano), imagem lisa, blocos sem detalhe, cena diferente por blocos (correlação, insensível a brilho), véu claro e pontos estourados à noite (infravermelho), aumento de verde de dia (mato). Resultado OK / ATENÇÃO / PROBLEMA com os motivos, semelhança e dias seguidos com problema; histórico de 14 dias por período.
- **Fase de observação:** por enquanto só aparece na Galeria (filtro "Alerta na verificação", selo "VERIFICAR IMAGEM" e a seção "Verificação diária" com as quatro imagens). Aviso e chamado no GLPI (etapa 4) entram depois de ajustar os limites com câmeras reais.
- **Arquivos:** `server/api/services/analise_imagem.py` (novo), `models.py`, `main.py` (migrações), `schemas.py`, `routers/agent.py`, `routers/equipamentos.py`, `tests/test_analise_imagem.py`; painel `NVRCamerasGalleryModal.tsx`, `MachineDetail/index.tsx`, `api/types.ts`; agente `src/application/verificacao_imagens.py` (novo), `src/camera/rtsp_client.py` (`capturar_no_horario`, `capturar_noite_da_data`, `capturar_ao_vivo_vms`), `service.py`, `service_linux.py`, `tests/test_verificacao_imagens.py`. Versão 1.2.3.

### [2026-12-17] — Merge da `producao` no `isaque` (PR #21, Wellington)

- **Entrou:** provisionamento de ONU nova pela IA (MCP) nas OLTs FiberHome e agente 1.2.2 (já publicado por eles).
- **Auditoria:** sem data com fuso nem segredo (só senhas fictícias nos testes); a rota nova do painel recebe `ctx` e acha a OLT por `_obter_equipamento` (REGRA-010) e exige a operação `onus`; a do agente usa `get_current_machine`. Compose e requirements sem mudança. Só o changelog conflitou (mantidos os dois lados).

### [2026-12-17] — Chamados automáticos do GLPI no formato do e-mail do backup

- **Pedido:** o texto dos chamados automáticos igual ao e-mail do backup (câmeras e backup dos equipamentos), sem as linhas de traço.
- **Câmera offline:** cabeçalho "<Cliente> - Câmera offline", data e hora, o alerta, máquina, equipamento e câmera, e a seção "Verificação de Câmeras dos CFTVs" do e-mail para aquele equipamento (totais e câmeras com problema, pelo último status do agente).
- **Registro semanal do backup:** cabeçalho e "Serviço executado" do e-mail da rodada e, por máquina, as seções de câmeras e de "Backup de Equipamentos" com o resultado por equipamento; no fim, as câmeras offline no momento (as das imagens).
- **Sem traços:** as linhas só de `─`, `═`, `-`, `_` ou `=` saem (`glpi_automatico.sem_tracos`); os títulos do e-mail viram negrito no GLPI (`glpi._html` troca as marcas de `email_service._b` por `<strong>`).
- **Arquivos:** `services/glpi_automatico.py`, `services/glpi.py`, `tests/test_glpi_automatico.py`.
### [2026-12-17] — Provisionar ONU nova pela IA (MCP) nas OLTs FiberHome (agente 1.2.2)

- **Pedido**: o servidor MCP deve conseguir autorizar e configurar uma ONU nova numa OLT, para a IA conectada fazer o provisionamento.
- **Decisões do usuário (17/12)**: OLTs FiberHome da CLI clássica (AN5516/AN5116) e da AN6000; modos só autorizar, PPPoE, DHCP e bridge; a IA **executa direto** (sem etapa de simulação; o app da IA ainda pede a confirmação de ação de escrita); grupo de operação novo `onus` ("Provisionar ONUs"), para ADMIN da conta e super admin.
- **Como funciona**: rota `POST /api/v1/machines/{id}/equipamentos/{eq}/onus/provisionar` (ferramenta MCP `provisionar_onu`, gerada da rota como as demais). O servidor valida (serial GPON ou MAC, modelo, VLAN, usuário/senha PPPoE sem espaço, aspas nem `?`, que abriria a ajuda da CLI), confere na última leitura da OLT se o serial já está autorizado ou o número está ocupado (409) e, sem `onu`, escolhe o menor número livre. Monta os comandos das duas famílias de CLI e entrega no ping (`onu_task`, só a agente que declara `provisionar_onu`; os antigos recebem recusa na hora). O agente faz o login Telnet de sempre, roda a lista da família detectada e para no primeiro comando recusado; a rota espera até 105 s e devolve cada comando com a resposta da OLT. Comandos ficam no servidor: corrigir a sintaxe não exige versão nova do agente.
- **Comandos**: AN6000 conforme o "AN6000 Series CLI Configuration Guide" (versão B): `whitelist add phy-id <sn> type <modelo> slot <s> pon <p> onuid <n>`, `interface pon 1/<s>/<p>` + `onu wan-cfg ...` (PPPoE/DHCP) ou `onu port vlan ...` (bridge), `exit`, `save`. Clássica conforme a skill `olt-fiberhome-config` (`set whitelist`, `set wancfg`/`set wanbind`/`apply`, `cd lan` + `set epon ... vlan_mode tag`, `save` na raiz), **ainda não conferida numa OLT real**: o primeiro uso deve ser acompanhado.
- **Segurança e registro**: isolamento por conta pelo `_obter_equipamento` (REGRA-010); pedido e resultado nos logs da máquina (`onu_provisionamento`, rótulo "ONU") com quem pediu, o que põe os dois na Auditoria como `<e-mail> (IA via MCP)`; a senha PPPoE é mascarada (`****`) no resultado, nos logs e no log do agente.
- **Limitações**: um provisionamento por máquina por vez; o que foi aplicado antes do comando que falhou fica na OLT; sem resposta do agente em 105 s o resultado é desconhecido (conferir com `consultar_onus`). Só FiberHome por Telnet (cadastro UNM2000 com a lista de OLTs); Huawei e VSOL não.
- **Arquivos**: servidor `schemas.py` (`ProvisionarOnuRequest`/`Resultado`, `PingResponse.onu_task`), `services/provisionamento_onu.py` (novo), `services/permissoes.py` (grupo `onus`), `routers/equipamentos.py` (`provisionar_onu`), `routers/agent.py` (fila `pending_onu_tasks`, `/agent/olt/onu/provisionamento-resultado`); painel `types.ts` (grupo), `AgentLogs.tsx` (rótulo); agente `src/olt/provisionar_onu.py` (novo), `unm_telnet.py` (`abrir_sessao` pública e `chegou_prompt`), `api_client.py`, `service.py`, `service_linux.py`; testes `server/api/tests/test_provisionamento_onu.py` (novo), `test_operacoes_conta.py`, `agent/tests/test_provisionar_onu.py` (novo). Versão 1.2.2 (updater.py, installer.iss, package.json).

---

### [2026-12-17] — Merge da `producao` no `isaque` (publicações da Helena e do Wellington)

- **Entrou:** 27 commits da `producao` (PRs #11 a #20): agente 1.2.1 (UNM2000), relatório mensal e PDFs, senha provisória com troca obrigatória, operações bloqueáveis por conta, e-mail pelo Resend, e-mail diário das notificações, deploy só do que mudou.
- **Auditoria:** sem data com fuso, sem segredo e sem rota sem filtro de conta nas linhas novas; compose sem mudança; `requirements.txt` ganhou `reportlab==5.1.3`.
- **Conflitos resolvidos mantendo os dois lados:** migrações do `main.py` (`contas.operacoes_bloqueadas` + colunas do GLPI automático), etapas de `verificar_notificacoes` (resumo diário e, por último, os chamados do GLPI), `test_pool_e_datas.py` (13 etapas) e este changelog.
- **Ajuste:** `PUT /api/v1/clients/{id}/glpi-automatico` passa a exigir a operação `glpi` (bloqueável por conta, como as outras rotas de escrita do GLPI); a janela "Automático" fica só leitura quando a operação está bloqueada.

### [2026-12-16] — Chamados automáticos no GLPI: câmera offline (com imagem) e registro semanal do backup

- **Pedido:** abrir chamado sozinho no GLPI, com base no histórico de chamados; por enquanto só para câmera offline (com a imagem de referência) e para registrar o backup das configurações uma vez por semana.
- **Novo:** botão **Automático** na seção "Chamados do GLPI" do Cliente (só com entidade vinculada), com duas chaves por Cliente.
- **Câmera offline:** o alerta CAMERA_OFFLINE (câmeras marcadas para notificar) vira chamado com a imagem de referência da câmera no texto. Modo "Seguir o histórico" (padrão), "Sempre" ou "Nunca". "Seguir o histórico" só abre se a equipe já abriu pelo menos 2 chamados de câmera para o cliente nos últimos 180 dias (palavras no título ou na categoria, sem acento; os abertos pela automação não contam). Se já há chamado aberto do mesmo equipamento (aberto pela automação, ou manual com o nome do equipamento no título), o alerta entra nele como acompanhamento (com a imagem). Quando a câmera volta, o chamado recebe "Problema normalizado em ..."; quem soluciona é o técnico. Só alertas criados depois de ligar; no máximo 10 por rodada.
- **Registro semanal do backup:** na primeira rodada de backup do Cliente com status OK (todas as máquinas) depois de 7 dias do último registro, abre um chamado (requisição) com o resumo da rodada (máquinas, equipamentos, hora e tamanho) e as câmeras offline naquele momento, com as imagens de referência de até 6. Sem câmera offline o chamado já sai solucionado; com câmera offline fica aberto. Só rodadas fechadas depois de ligar.
- **Imagens:** a API v2 do GLPI não tem upload de arquivo, então a imagem vai dentro do texto do chamado como `<img>` com data URI (PNG/JPEG/WEBP conferido pelos bytes, até 1,5 MB). Anexo de verdade exigiria a API v1 com App-Token.
- **Preenchimento (vale para os dois):** título `<Cliente> POP`, categoria `Manutenção` (achada pelo nome no GLPI, sem diferenciar acento e maiúsculas; sem ela, o chamado sai sem categoria e o log avisa), urgência, impacto e prioridade médias (3) e atribuição a `controller` (grupo do GLPI com esse nome; se não houver, usuário com esse login; sem nenhum, o chamado fica sem atribuição e o log avisa). O histórico só decide se abre (modo "Seguir o histórico"). Como o título não marca mais os chamados automáticos, os ids deles ficam em `client_groups.glpi_auto_chamados` (últimos 300) e não contam como histórico da equipe.
- **Banco:** `client_groups.glpi_auto_ativo/glpi_auto_tipos/glpi_auto_desde/glpi_backup_ativo/glpi_backup_desde/glpi_backup_chamado_em/glpi_backup_chamado_id/glpi_auto_chamados`, `notificacoes.glpi_chamado_id/glpi_situacao` (migração inline).
- **Rotas:** `GET/PUT /api/v1/clients/{id}/glpi-automatico` (só a equipe da plataforma). Cliente GLPI: acompanhamento (`Timeline/Followup`), solução (`Timeline/Solution`), atribuição (`TeamMember`), imagem no texto e leitura do histórico com ids de categoria e equipe.
- **Arquivos:** `services/glpi_automatico.py` (novo), `services/glpi.py`, `services/notificacoes.py` (etapa final da tarefa), `routers/glpi.py`, `routers/customers.py`, `models.py`, `schemas.py`, `main.py`, `tests/test_glpi_automatico.py` (novo), `tests/test_pool_e_datas.py`, `dashboard/src/api/glpi.ts`, `api/types.ts`, `components/glpi/GlpiAutomaticoModal.tsx` (novo), `ChamadosGlpi.tsx`, `CustomerDetail/index.tsx`.

---

### [2026-12-17] — Relatório mensal por Cliente/Setor e senha provisória gerada pelo sistema

- **Pedido**: aproveitar o histórico para um relatório mensal de cada Cliente/Setor, baixado por botão; e, ao cadastrar um usuário, gerar uma senha aleatória e obrigar a troca no primeiro login.
- **Relatório mensal**: botão "Relatório mensal" na tela do Cliente abre a escolha do mês (padrão: último mês fechado; o mês atual aparece "até hoje") e baixa um PDF com disponibilidade de cada máquina, ocorrências do mês e equipamentos com problema (sem backups), mais CPU/RAM/disco do servidor. Gerado só quando pedido, para qualquer papel, e divide o limite de 2 relatórios simultâneos com o relatório geral. Rotas `GET /clients/{id}/relatorio-mensal/meses` e `GET /clients/{id}/relatorio-mensal?mes=AAAA-MM`.
- **Senha provisória**: o cadastro de usuário (Minha Conta, super admins e primeiro admin de conta nova) não pede mais senha; o sistema gera uma (ex.: `Kp7m-Qx3t-Hn9w`), mostra uma vez com botão de copiar e manda por e-mail à pessoa. O mesmo vale ao marcar "Redefinir a senha" e ao trocar o e-mail de alguém. No primeiro login a pessoa só passa da tela de troca obrigatória; até trocar, o servidor recusa (403) todas as rotas do painel menos `/auth/me`, `/auth/renovar` e `/auth/trocar-senha`. A nova senha precisa ser diferente da atual. Usuários existentes não mudam.
- **Mudança de API**: `POST /conta/usuarios`, `POST /admin/super-admins` e o `admin` de `POST /admin/contas` ignoram `senha`; nos PUT, `senha` deu lugar a `redefinir_senha`. A senha padrão `senha12345` na troca de e-mail (antes de 17/12) acabou.
- **Arquivos**: `models.py`/`main.py` (`usuarios.senha_provisoria`), `auth.py`, `routers/auth_router.py`, `routers/conta.py`, `routers/contas_admin.py`, `routers/customers.py`, `schemas.py`, `config.py` (`PAINEL_URL`), `services/senhas.py`, `services/contas.py`, `services/senha_provisoria.py` (novo), `services/relatorio_mensal.py` (novo), `services/relatorio_pdf.py` (`gerar_pdf_mensal`); painel: `TrocaSenhaObrigatoria.tsx`, `SenhaGeradaModal.tsx`, `RelatorioMensalModal.tsx` (novos), `UsuariosSection.tsx`, `ContasPage.tsx`, `ContaFormModal.tsx`, `AuthContext.tsx`, `App.tsx`; testes `test_relatorio_mensal.py` (novo), `test_usuario_troca_email.py`.

---

### [2026-12-17] — Senha enable da OLT Hot Beach You recusada (agente 1.2.1)

- **Problema**: a OLT FiberHome da Hot Beach You (prompt `fiberhome#`, 192.168.90.3) respondia "Bad Password" ao enable do agente, mas aceitava a mesma senha digitada no terminal. Usuário, senha do login, campo "Senha enable" (redigitado em 17/12) e o caminho painel → servidor → agente foram conferidos e estavam certos; o prompt `fiberhome#` já era reconhecido desde a 1.1.100.
- **Causa provável**: a forma de envio. O agente mandava a senha enable inteira de uma vez com CR LF; uma pessoa digita letra a letra. Não deu para confirmar sem testar na OLT.
- **Correção**: quando a OLT recusa a senha enable e pede de novo na mesma sessão, o agente tenta mais uma vez letra a letra (50 ms entre letras) e só com CR no fim; se der certo, lembra a OLT e passa a começar assim. No máximo 2 tentativas por sessão (a OLT bloqueia com 5). A espera depois da senha enable termina também no novo pedido de senha, sem esperar o tempo-limite. As outras OLTs não mudam.
- **Arquivos**: `agent/src/olt/unm_telnet.py` (`SessaoOlt._enviar_enable`, `entrar`), `agent/tests/test_unm_telnet.py` (3 testes). Versão 1.2.1 (updater.py, installer.iss, package.json).

---

### [2026-12-16] — Imagem da noite do Digifort só pelo super admin

- **Pedido**: o Digifort não deve permitir a captura da imagem da noite a quem não for super admin.
- **Por quê**: no Digifort a "noite" é uma captura ao vivo gravada como imagem da noite; feita fora de hora vira uma imagem diurna que passa a valer como referência noturna.
- **Correção**: `POST .../test-rtsp?modo=noite` em equipamento DIGIFORT responde 403 para quem não é super admin (inclusive pela IA via MCP); na Galeria de câmeras, o bloco "Imagem da noite" e o botão da noite de cada câmera somem para esses usuários. A referência e o teste ao vivo continuam como antes; DEFENSE e NVR não mudam.
- **Arquivos**: `server/api/routers/equipamentos.py` (`_preparar_teste_rtsp`), `NVRCamerasGalleryModal.tsx`, `tests/test_visualizador.py` (`test_noite_do_digifort_so_super_admin`).

---

### [2026-12-16] — "Reenviar e-mail" de máquina de Cliente usava os e-mails da máquina (vazios)

- **Problema**: o botão "Reenviar e-mail" do histórico de backups respondia 500 ("Verifique os logs e configurações SMTP") nas máquinas "FOZ SERVER OLT" e "Hot Beach You OLT". O log mostrava `No valid recipients configured ... (received: [])`: a rota usava `machine.email_to`, mas máquina vinculada a Cliente não tem e-mails próprios (eles são do Cliente, e a edição da máquina recusa mudá-los). O envio automático, por rodada, já usava os do Cliente. Não tinha relação com o Resend.
- **Correção**: `POST /api/v1/backups/{id}/resend-email` usa os e-mails do Cliente quando a máquina tem Cliente (avulsa continua com os da máquina). Sem nenhum destinatário, responde 400 com o motivo ("Nenhum e-mail de destino cadastrado no cliente X"), em vez de 500 falando de SMTP.
- **Arquivos**: `server/api/routers/backups.py`, `server/api/tests/test_email_saude.py`.

---

### [2026-12-16] — Deploy da produção só do que mudou

- **Problema**: cada deploy levava de 15 a 30 min, porque o CI sempre refazia Backend e Frontend, um depois do outro, e cada build leva de 8 a 17 min na VM. Medido pelos logs do Dokploy: o Dokploy cria um BuildKit novo a cada deploy e o apaga no fim, então todo build baixa de novo a imagem `railpack-builder` (~310 MB, 3 a 4 min), reinstala Python/Node e todos os pacotes (`pip install` de 2 a 5 min, com a rede da VM entre 30 kB/s e 2 MB/s) e exporta a imagem (~1,5 min).
- **Correção**: o job "Deploy no Dokploy" compara o commit com o último CI verde da `producao` (e não só com o push anterior, para levar junto o que um deploy que falhou deixou para trás) e faz o deploy só de quem mudou: `server/api` -> Backend, `server/dashboard` -> Frontend. Mudança só no agente, em documentação ou no CI não vai ao Dokploy. Execução manual (`gh workflow run CI --ref producao`) ou base desconhecida continua fazendo os dois. O `server/deploy_producao.ps1` espera só os deploys que o push dispara e sai logo se nenhum.
- **Próximo passo possível**: trocar o build de Railpack para os Dockerfiles do repositório, para usar o cache do Docker da VM (build de 1 a 2 min quando os pacotes não mudam).
- **Arquivos**: `.github/workflows/ci.yml`, `server/deploy_producao.ps1`, `tools/publicar_producao.ps1`, `CLAUDE.md`, `docs/PUBLICAR_NA_PRODUCAO.md`, `.agents/rules/git-deploy.md`.

---

### [2026-12-16] — Envio de e-mail pelo Resend (SMTP vira reserva)

- **Pedido**: incluir o Resend no envio de e-mails.
- **Como funciona**: com `RESEND_API_KEY` no ambiente do Backend, todos os e-mails (relatório de backup por máquina e por Cliente, respostas encadeadas com as imagens das câmeras offline, notificações e avisos de vencimento da conta) saem pela API HTTP do Resend, com o mesmo texto, HTML, anexos e cabeçalhos `Message-ID`/`In-Reply-To`/`References`. Repete em erro de rede, 429 e 5xx (3 tentativas); erro de dados (4xx) não repete. Usa `Idempotency-Key` = Message-ID, para não duplicar o e-mail se a resposta se perder. Se o Resend falhar e houver SMTP configurado, o envio cai no SMTP (com o remetente do SMTP). Sem a chave, nada muda: só SMTP.
- **Remetente**: `RESEND_FROM` (ex. `Trilan Backups <backups@dominio.com.br>`); vazio = o e-mail do SMTP. O domínio precisa estar verificado no Resend.
- **Painel**: a tela de Configurações avisa quando o envio está pelo Resend e mostra o remetente (`GET /api/v1/settings` ganhou `resend_ativo` e `resend_remetente`; a chave nunca sai do servidor).
- **Para ligar na produção**: criar `RESEND_API_KEY` (e `RESEND_FROM`) na aba Environment do Backend no Dokploy e fazer o redeploy do Backend.
- **Arquivos**: `server/api/{config.py, schemas.py, routers/settings_router.py, services/email_service.py}`, `server/api/tests/test_email_resend.py`, `server/dashboard/src/{api/types.ts, pages/Settings.tsx}`, `PROJECT_SPEC.md`.

---

### [2026-12-16] — Super admin escolhe o que o administrador de cada conta pode fazer

- **Pedido**: depois de criada a conta, o super admin seleciona quais operações o ADMIN da conta pode fazer; o super admin, ao entrar em qualquer conta, tem acesso a tudo.
- **Decisões (perguntadas)**: controle por grupo (10 grupos); contas existentes e novas começam com tudo liberado; o botão da operação bloqueada some do painel (e o servidor responde 403, inclusive pela IA via MCP); o bloqueio é o teto da conta inteira (sem "Máquinas", o visualizador também perde o "Renomear"). Ver, consultar, testar conexão e escolher os próprios e-mails continuam sempre liberados.
- **Servidor**: coluna `contas.operacoes_bloqueadas` (JSON, guarda o que está bloqueado, então grupo novo nasce liberado), `services/permissoes.py` (grupos), `Contexto.operacoes_bloqueadas`/`pode_operacao` e a dependência `operacao(grupo)` em todas as rotas de escrita do painel (55 rotas). `PUT /admin/contas/{id}` aceita `operacoes_bloqueadas`; `GET /admin/operacoes` lista os grupos; `/auth/me` traz os bloqueios.
- **Painel**: seção "O que o administrador da conta pode fazer" na página da conta (super admin); `useSomenteLeitura("<grupo>")` esconde os botões em Clientes, Máquinas, equipamentos (cards, galeria, antenas, PABX), backups (inclusive reenviar e-mail), reinício de agentes, usuários, notificações, dashboards, GLPI e comandos de alarme.
- **Testes**: `test_operacoes_conta.py` (novo; falha se uma rota de escrita nova ficar sem grupo) e o item 8b do `test_isolamento_contas.py` (bloqueio, super admin dentro da conta, desbloqueio), rodado também localmente num PostgreSQL.
- **Breaking change**: nenhum (tudo liberado por padrão).

---

### [2026-12-16] — Visualizador renomeia máquina e escolhe os próprios e-mails; relatório geral do Cliente/Setor em PDF; notificações num e-mail por dia

- **Pedido**: o visualizador poder mudar o nome da máquina e escolher quais notificações recebe; qualquer usuário gerar o relatório geral do setor na hora em que pedir (sem sobrecarregar o servidor); e-mails de notificação num só e não separados, uma vez por dia, com as notificações do painel atualizadas a cada 15 min.
- **Visualizador**: nova dependência `get_contexto_visualizador` (ADMIN e VISUALIZADOR passam; LEITURA e conta vencida não), usada só em `PUT /machines/{id}/nome` (só o nome; reaproveita o `update_machine`, então entra na Auditoria e move a pasta de imagens) e `PUT /notificacoes/minhas` (só o `notif_email`/`notif_tipos` do próprio usuário). Painel: botão "Renomear" no cabeçalho da máquina e o quadro "O que eu recebo por e-mail" na página Notificações. O "Editar máquina" e o resto do cadastro continuam fechados ao visualizador.
- **Relatório geral**: `GET /clients/{id}/relatorio-pdf`, para qualquer papel, botão "Relatório PDF" na página do Cliente/Setor. Página de resumo (máquinas online, câmeras/ONUs/ramais online, situação de cada equipamento) e depois o detalhe de cada gravador, OLT e PABX, com os mesmos blocos do PDF do equipamento. Gerado só quando pedido, com a última leitura guardada (nada é pedido aos agentes) e no máximo 2 ao mesmo tempo (429 além disso).
- **E-mail diário**: `_enviar_email` (services/notificacoes.py) não envia mais: põe o aviso na fila `notificacoes_email_fila`. A última etapa da verificação, `enviar_resumo_diario`, às 7h de Brasília manda um e-mail por destinatário com os avisos dele (mesmo filtro de tipo e máquina de antes). As regras de quando um aviso "envia e-mail" (ao abrir, um por dia enquanto continuar, ONUs novas...) não mudaram; só passaram a sair juntas. O horário foi escolha nossa (a pedido de "uma vez por dia"): `HORA_RESUMO_UTC`.
- **Verificação**: `NOTIFICACOES_INTERVAL_SECONDS` 600 -> 900 (15 min). OLT, PABX, antenas e alarmes continuam atualizando na hora em que o agente manda o status.
- **Arquivos**: `server/api/auth.py`, `mcp_server/ferramentas.py`, `models.py` (`NotificacaoEmailFila`), `schemas.py` (`MachineRenomear`, `MinhasNotificacoes`), `routers/machines.py`, `routers/notificacoes.py`, `routers/customers.py`, `services/notificacoes.py`, `services/relatorio_pdf.py` (`gerar_pdf_setor`), `main.py`; painel: `api/client.ts`, `MachineHeader.tsx`, `RenomearMaquinaModal.tsx`, `CustomerHeader.tsx`, `CustomerDetail/index.tsx`, `NotificacoesPage.tsx`, `MinhasNotificacoesCard.tsx`, `NotificacoesUsuarioCampo.tsx`, `AvisoConta.tsx`. Testes: `test_resumo_diario_notificacoes.py` (novo), `test_visualizador.py`, `test_relatorio_pdf.py`, `test_pool_e_datas.py`, `test_isolamento_contas.py`.
- **Nova tentativa**: se o SMTP recusar o e-mail diário, ele é tentado de novo 1 hora depois, mais 2 vezes (tabela `notificacoes_email_reenvio`, `reenviar_resumos_pendentes`); na 3ª falha fica só no log.
- **Breaking change**: os alertas por e-mail deixam de chegar na hora; chegam todos às 7h do dia seguinte.

---

### [2026-12-15] — OLT UNM2000: aceita OLT com prompt diferente de "Admin" (Hot Beach You)

- **Problema**: o "Testar conexão" de uma OLT FiberHome dava "senha enable recusada pela OLT" mesmo com a senha certa (conferida à mão no PuTTY). O agente só reconhecia o prompt `Admin#`; essa OLT mostra `fiberhome#` depois do `enable`, então esperava 20 s e acusava senha errada. A mensagem também escondia o que a OLT respondeu.
- **Correção**: o prompt do modo privilegiado passa a aceitar qualquer nome de equipamento (`Admin#`, `Admin(config)#`, `fiberhome#`...), só na última linha do que chegou e sem espaço no nome. Quando o enable é de fato recusado, a mensagem agora traz o trecho da resposta da OLT.
- **Arquivos**: `agent/src/olt/unm_telnet.py` (`_RE_PROMPT`, `entrar`), `agent/tests/test_unm_telnet.py` (3 testes novos).
- **Versão**: agente 1.2.0 (a versão do `package.json` sobe junto e aparece no painel). Nada mais muda no servidor.
- **Breaking change**: nenhum.

---

### [2026-12-15] — Botão "PDF" por equipamento (OLT, NVR, Digifort, Defense e PABX)

- **Pedido**: gerar um PDF com as informações de cada equipamento.
- **Conteúdo**: OLT = ONUs offline (inclui sem energia e falha) e online, com nome, MAC/serial, porta e sinal; NVR, Digifort e Defense = câmeras com canal, nome, IP, online/offline e gravação; PABX = ramais e troncos com status. Cabeçalho com cliente, máquina e a hora da leitura em horário de Brasília; os problemas vêm primeiro.
- **Dados**: sempre a última leitura guardada, sem pedir leitura nova ao agente. Nas câmeras, o online/offline é o guardado e a hora no cabeçalho é a da última verificação da gravação (`gravacao_lida_em`), porque o online/offline não guarda hora própria.
- **API**: `GET /api/v1/machines/{id}/equipamentos/{nvr_id}/relatorio-pdf` (rota com `ctx`, isolamento por conta; caso novo em `test_isolamento_contas.py`). Dependência nova: `reportlab==5.1.3` (`requirements.txt`). Sem migração de banco nem mudança no agente.
- **Arquivos**: `server/api/services/relatorio_pdf.py` (novo), `server/api/routers/equipamentos.py`, `server/api/requirements.txt`, `server/api/tests/{test_relatorio_pdf.py (novo), test_isolamento_contas.py}`, `server/dashboard/src/api/client.ts`, `server/dashboard/src/pages/Machines/MachineDetail/components/EqCard.tsx`, `PROJECT_SPEC.md`.
- **Breaking change**: nenhum. Fora do botão: HikCentral, Mikrotik, antenas e câmera avulsa não têm PDF.

---

### [2026-12-14] — Registrar horas nos chamados do GLPI

- **Problema:** o painel abria e mostrava os chamados do GLPI, mas as horas trabalhadas só podiam ser lançadas no próprio GLPI.
- **Novo:** botão **Registrar horas** no detalhe do chamado (some em chamado fechado). O formulário pede técnico, horas e minutos, quando foi feito, o que foi feito e se é privado; no GLPI vira uma tarefa já feita com a duração (o "tempo gasto") e o técnico responsável, com a linha "Registrado pelo painel Trilan Integrations por <usuário>". O técnico vem marcado pelo e-mail de quem está logado (ou a parte antes do @, porque o GLPI usa `@ms.trilan.com.br`); sem ele, pelo primeiro técnico atribuído ao chamado. Na linha do tempo, as tarefas mostram a duração e o técnico.
- **Rotas:** `GET /api/v1/glpi/tecnicos` e `POST /api/v1/clients/{id}/chamados/{chamado_id}/horas` (só a equipe da plataforma, como o resto do GLPI). Erro 400 do GLPI agora traz o motivo dele.
- **Arquivos:** `services/glpi.py`, `routers/glpi.py`, `tests/test_glpi.py`, `dashboard/src/api/glpi.ts`, `components/glpi/ChamadoDetalheModal.tsx` e `RegistrarHorasForm.tsx` (novo).

### [2026-12-14] — Conformidade do banco, retenção dos backups ligada, cópia diária do banco e nome Trilan Integrations

- **Origem**: relatório `docs/fundacao/conformidade-2026-12-14-banco.md` (recorte do banco), feito com subagentes (Haiku, Sonnet e Opus como gerente).
- **Senha do SMTP cifrada (6.8)**: `PUT /settings` grava `smtp_password` com Fernet; o envio lê por `services/smtp_segredo.obter_senha_smtp` (aceita o legado em texto puro); a partida cifra o valor legado (idempotente). Senha em branco ao salvar = mantém a atual.
- **Rotação da chave Fernet**: `FERNET_KEYS_ANTIGAS` (opcional) + `MultiFernet` em `services/crypto_service.py`; `server/api/tools/recifrar_segredos.py` (`--dry-run`) recifra todas as colunas cifradas. Procedimento no topo do script e na REGRA-004.
- **Auditoria imutável (7.11)**: gatilho no PostgreSQL (`services/auditoria_imutavel.py`) barra UPDATE e DELETE das linhas de auditoria de `agent_logs` (`usuario` preenchido) e TRUNCATE da tabela. Exceções: a poda depois de 365 dias e a exclusão da máquina (cascade do banco; `Machine.logs` com `passive_deletes=True`). Testado dentro de `test_isolamento_contas.py` (CI com Postgres).
- **Índices**: `ix_nvrs_client_id`, `ix_backups_client_id`, `ix_nvr_cameras_nvr_id`, `ix_clients_group_id`, `ix_backups_run_id`, `ix_customer_backup_runs_customer_id` e `ix_notificacoes_{machine,nvr,camera}_id` (models + `_INDICES` do main.py).
- **Retenção dos backups ligada**: `retention_days` não apagava nada (a `delete_old_backups` nunca era chamada e só reconhecia um dos três formatos de nome do disco). Agora `services/retencao_backups.py` roda a cada 6 h e apaga os ZIPs vencidos de cada máquina, guardando sempre os 7 mais novos, `GUARDADO/` e imagens; mínimo 7 dias, 0 desliga. A cópia no OneDrive fica. Produção com 30 dias: a primeira rodada deve tirar ~600 ZIPs (~7 GB) da VM. Texto da tela de Configurações ajustado. Testes em `tests/test_retencao_backups.py`.
- **Cópia diária do banco (11.8)**: script e cron na VM (fora do repositório), 03:10, em `/opt/trilan/backups/_banco_de_dados/` (rodízio semanal + mensal), indo ao OneDrive com os backups. Restauração conferida num Postgres temporário (25 tabelas, contagens iguais às da produção).
- **Medido na produção**: Postgres 18.7 pela etiqueta móvel `postgres:18` (3.3), API conectando como `postgres`, superusuário (11.18), porta 5432 não publicada.
- **Documento**: `docs/fundacao/dados-pessoais.md` (9.8: inventário, retenção real, responsáveis a confirmar).
- **Nome**: o produto passa a se chamar **Trilan Integrations** (painel, login, MCP, GLPI, documentos, título da API). Ficam o id técnico `trilan-backups` do servidor MCP, o usuário SSH `trilan_backup` e os nomes de repositório e banco.
- **Nome no menu lateral** (correção do mesmo dia): o logo do menu ainda dizia "Trilan / Backups"; agora "Trilan / Integrations" (`components/Sidebar.tsx`).

---

### [2026-12-14] — Conformidade com a Fábrica: segurança, CI, fontes locais, logo e documentos de fundação

- **Origem**: relatório `docs/fundacao/conformidade-2026-12-14.md` (149 itens não conformes). Decisões do dono: produto **hospedado** (seções 2, 11, 12, 14 e 15 viram "decidido diferente", ADR 0001), licença **proprietária** (`LICENSE`), publicação sem revisão humana obrigatória mantida (ADR 0003), schema sem migrations mantido como dívida com plano Alembic (ADR 0004).
- **Limite de login (6.7)**: `chave_limite_ip` conta IPv6 pelo prefixo /64 e IPv4 mapeado como IPv4 (login, OAuth do MCP e link público do dashboard; log e auditoria continuam com o IP inteiro). `LimitadorJanela` não cria chave em `disponivel`, apaga a chave quando a fila esvazia e varre as ociosas a cada 60 s. Testes em `tests/test_limite_login.py`.
- **CI (7.4, 5.17)**: o job `API (pytest)` sobe um PostgreSQL 16.4 e roda `test_isolamento_contas.py` com `TRILAN_TESTE_ISOLAMENTO=1`; o passo falha se o teste for pulado. O job `Regras da auditoria de merge` roda o gitleaks 8.30.1 (binário com SHA-256 conferido) no intervalo do push/PR, com `.gitleaks.toml` (regras padrão + `sk_trilan_` e `dsh_`). Hook opcional `tools/hooks/pre-commit`. Nomes dos jobs inalterados (ruleset).
- **Painel (4.5, 2.7)**: fontes Inter e Plus Jakarta Sans servidas de `public/fonts/` (OFL junto), sem Google Fonts. Logo da Trilan (`src/assets/logo-trilan.svg`) na barra lateral, no login, no topo do celular e no favicon, sobre um cartão claro (`--marca-fundo`) para ler bem no tema escuro.
- **Documentos**: `VISION.md`, `SECURITY.md`, `GOVERNANCE.md`, `CONTRIBUTING.md`, `docs/adr/0001`–`0007` e `docs/fundacao/` (contatos externos, design system, custos e `pendencias.md` com o que esta rodada não resolve e o que falta o dono confirmar).
- **Achados registrados, não corrigidos**: senha do SMTP gravada sem cifra em `settings`; no histórico antigo (agosto/setembro de 2026, arquivos já removidos) há uma chave `sk_trilan_` que parece real e uma `AES_KEY_HEX`: trocar a chave da máquina se ainda ativa.

---

### [2026-12-14] — Merge da producao no isaque (PR #9 da Helena e PR #10 do Wellington)

- **Incorporado**: PR #9 (`helena`: tela da máquina sem "Câmeras da máquina (teste de imagem)", entrada abaixo) e PR #10 (`integração-wellington`: visual novo do painel em verde-floresta, animações, `Topbar`/`Contador` novos e tema escuro com botão sol/lua; a escolha fica em `localStorage` `trilan.tema` e um script no `index.html` aplica o tema antes de desenhar, sem piscar; fonte Plus Jakarta Sans).
- **Auditoria**: só `server/dashboard` e changelog; sem data com fuso, sem segredos, sem rota nova (REGRA-010 não se aplica), sem compose, modelos, migrações ou requirements. Nada bloqueado.
- **Arquivos (PR #10)**: `server/dashboard/index.html`, `src/index.css`, `src/utils/tema.ts`, `src/components/{Topbar,Contador,Sidebar,Layout}.tsx` e ajustes de cor em várias telas.

---

### [2026-12-14] — Tela da máquina sem "Câmeras da máquina (teste de imagem)"

- **Alteração**: a seção saiu da tela da máquina em todas as contas; o teste de imagem é feito na Galeria do equipamento.
- **Dados**: nenhuma câmera avulsa (tipo `CAMERA`) foi apagada. Elas continuam no banco, no "Sincronizar da Máquina" e no apoio do Digifort sem galeria, mas não aparecem mais na tela.
- **Arquivos**: `server/dashboard/src/pages/Machines/MachineDetail/{index.tsx, hooks/useCameraImport.ts, components/NVRCamerasGalleryModal.tsx}`; removidos `components/CamerasSection.tsx`, `components/ImportCamerasModal.tsx` e `hooks/useRtspTest.ts`.

---

### [2026-12-14] — Integração com o GLPI: conteúdo do chamado (descrição, mensagens e anexos)

- **Pedido**: ver no painel o conteúdo dos chamados e as mensagens.
- **Painel**: clicar num chamado da seção "Chamados do GLPI" abre um modal com:
  - status, tipo, urgência, categoria, datas, requerente, técnicos e observadores;
  - a descrição;
  - o andamento do mais antigo ao mais novo: acompanhamentos, tarefas, solução (com o estado da aprovação), validações e anexos, cada item com autor, data e a marca "privado";
  - anexos com botão de download.
  O número do chamado continua abrindo direto no GLPI.
- **Servidor**: `GET /api/v1/clients/{id}/chamados/{chamado_id}` e `.../anexos/{documento_id}`.
  - Só abre chamado da entidade ligada ao Cliente (outro = 404), e o anexo precisa estar na linha do tempo daquele chamado.
  - O HTML do GLPI vira texto simples no servidor (`html_para_texto`, sem `<script>`/`<style>`): o painel nunca renderiza HTML de fora.
  - Anexo sai sempre como download (`octet-stream` + `nosniff`), até 50 MB.
  - Nome do autor: pela equipe do chamado ou pelo cadastro do usuário no GLPI (guardado em memória).
- **Arquivos**: `server/api/services/glpi.py`, `routers/glpi.py`, `tests/test_glpi.py`; painel `src/api/glpi.ts`, `src/components/glpi/ChamadoDetalheModal.tsx`, `pages/Customers/CustomerDetail/components/ChamadosGlpi.tsx`; `PROJECT_SPEC.md`.

---

### [2026-12-14] — Integração com o GLPI, etapa 2: tela de chamados e abertura de chamado

- **Painel**: seção **Chamados do GLPI** na tela do Cliente, aberta por padrão. Ela mostra:
  - a entidade ligada, com os botões "Vincular entidade"/"Trocar" (lista do GLPI com busca) e "Abrir chamado";
  - o histórico em tabela: número com link para o GLPI, título, status em selo, data, técnicos e categoria;
  - o filtro "Só os não solucionados" e o botão de atualizar.
  Na tela da Máquina, "Mais ações" ganhou **Abrir chamado no GLPI** (só se a máquina tem Cliente). O modal vem preenchido com os problemas que o painel vê agora (os mesmos da consulta `visao_geral_cliente`) e tem tipo, urgência e categoria. Tudo some para quem não é da equipe da plataforma ou com a integração desligada (`GET /glpi/status`).
- **Servidor**: `GET /api/v1/glpi/categorias`, `GET /api/v1/clients/{id}/chamados/sugestao` e `POST /api/v1/clients/{id}/chamados`. O chamado vai para a entidade pelo cabeçalho `GLPI-Entity` (o campo `entity` do GLPI é só leitura; conferido que o cabeçalho restringe à entidade) e leva no fim "Aberto pelo painel Trilan Backups por <e-mail>". Aberto de uma máquina, fica na Auditoria dela. Status "Aprovação" (10) passou a contar como aberto. O perfil Técnico II não lê a lista de categorias do GLPI (403): o servidor usa então as categorias dos últimos chamados.
- **Não testado contra o GLPI real**: a criação do chamado (evitei abrir chamado de teste num cliente). Os testes cobrem o pedido enviado.
- **Arquivos**: `server/api/services/glpi.py`, `services/consultas.py` (`problemas_das_maquinas`), `routers/glpi.py`, `tests/test_glpi.py`, `tests/test_isolamento_contas.py`; painel `src/api/glpi.ts`, `src/api/types.ts`, `src/components/glpi/` (`useGlpiAtivo`, `VincularEntidadeModal`, `AbrirChamadoModal`), `pages/Customers/CustomerDetail/components/ChamadosGlpi.tsx` e `index.tsx`, `pages/Machines/MachineDetail/index.tsx` e `components/MachineHeader.tsx`; `PROJECT_SPEC.md`.

---

### [2026-12-14] — Merge da `producao` no `isaque` (publicações da Helena até 1.1.99)

- **O que entrou**: os 16 commits que a Helena publicou pela `producao` (agente 1.1.94 a 1.1.99: backup completo sob demanda e guardado no servidor, saúde dos equipamentos no e-mail, build do Windows 7, troca de e-mail do usuário, câmeras Tecvoz e ajustes do painel).
- **Auditoria**: compose e nginx sem mudança; nenhuma data com fuso gravada no banco (os `datetime.now()` novos estão só em teste do agente, para nome de arquivo); nenhum segredo nas linhas novas (só senhas fictícias de teste); rotas novas com `obter_maquina`/`get_contexto`. O download do backup guardado busca o equipamento só pelo id, mas exige o link assinado de 15 min gerado numa rota com escopo de conta. Nada bloqueado.
- **Conflitos**: só de texto, mantidos os dois lados (`main.py` imports e migrações, `models.py` colunas do `Customer`, este changelog).

---

### [2026-12-14] — Integração com o GLPI, etapa 1: vínculo Cliente x entidade e histórico de chamados

- **Pedido**: integrar com o GLPI da Trilan (`glpi.orquestre.com`) para mapear os nossos Clientes às entidades de lá, ver o histórico de chamados do Cliente e abrir chamados. Decisões do usuário: vínculo pelo id da entidade (lista buscada do GLPI), abertura de chamado por botão manual, histórico numa aba do Cliente e a integração com o usuário GLPI dele.
- **Feito (só servidor)**:
  - `services/glpi.py`: cliente da API v2 (OAuth2 grant `password`; token em memória, renovado sozinho e após 401). Datas convertidas para UTC sem fuso (REGRA-001). Manda `User-Agent` próprio porque o Cloudflare na frente do GLPI barra o `python-requests` com 403.
  - `routers/glpi.py`: `GET /api/v1/glpi/status`, `GET /api/v1/glpi/entidades`, `PUT /api/v1/clients/{id}/glpi-entidade` e `GET /api/v1/clients/{id}/chamados`. Só a equipe da plataforma (super admin ou usuário da conta da plataforma) usa: os chamados são da Trilan, então integradores e clientes finais recebem 403. A rota dos chamados fecha a sessão do banco antes de esperar o GLPI.
  - `client_groups.glpi_entidade_id` / `glpi_entidade_nome` (migração inline) e os dois campos no `CustomerResponse`.
  - Variáveis `GLPI_URL`, `GLPI_CLIENT_ID`, `GLPI_CLIENT_SECRET`, `GLPI_USUARIO`, `GLPI_SENHA` (vazias = desligada, rotas em 503).
  - Testes: `tests/test_glpi.py` e dois casos em `test_isolamento_contas.py`.
- **Falta**: tela (aba Chamados no Cliente e escolha da entidade) e o botão de abrir chamado (etapa 2); as variáveis GLPI_* no Backend do Dokploy.
- **Arquivos**: `server/api/config.py`, `models.py`, `main.py`, `schemas.py`, `routers/customers.py`, `routers/glpi.py`, `services/glpi.py`, `tests/test_glpi.py`, `tests/test_isolamento_contas.py`, `PROJECT_SPEC.md`. Sem breaking change. Ramo `isaque`.

---

### [2026-12-14] — Agente 1.1.99: câmeras Tecvoz, opção no painel e caminho RTSP pelo modelo

- **Painel**: opção **Tecvoz** em "Modelo" (edição da câmera na galeria e câmera avulsa). A importação de planilha mantém o modelo Tecvoz como veio (ex.: `THK-ICB13`).
- **Agente** (`rtsp_client.py`): `HLC-` usa `/`, `THK-ICB` usa `/Streaming/Channels/1`, `THK-IDM` usa `/cam1/onvif-h264`; só "Tecvoz" tenta os três nessa ordem. Câmera com canal de gravador segue as URLs com canal.
- **Origem dos caminhos**: camlytics/iSpyConnect (não oficiais) e, para os sem caminho publicado, informação do usuário. Não testado em câmera real.
- **Painel (junto)**: o botão "Editar RTSP" da galeria passou a se chamar "Editar Câmera".
- **Versão**: agente e painel 1.1.99.

### [2026-12-14] — Troca de e-mail de acesso (apenas ADMIN/SUPER_ADMIN) com senha padrão `senha12345`

- **Alteração**: permitida a alteração de `email` de usuários da conta em `PUT /api/v1/conta/usuarios/{id}` (`exigir_admin_conta` — apenas `ADMIN` ou `SUPER_ADMIN`) e de administradores da plataforma em `PUT /api/v1/admin/super-admins/{id}` (`exigir_super_admin` — apenas `SUPER_ADMIN`), mantendo `VISUALIZADOR` e `LEITURA` sem permissão de alterar o próprio e-mail.
- **Senha padrão e sessão**: helper compartilhado `atualizar_credenciais_usuario` (`services/contas.py`) + `SENHA_PADRAO_TROCA_EMAIL = "senha12345"` (`services/senhas.py`). Ao trocar para um e-mail diferente, valida unicidade (`409` se em uso), aplica `senha12345` automaticamente quando nenhuma senha nova é informada e incrementa `token_versao` para invalidar sessões antigas; o usuário continua podendo trocar sua senha livremente em **Minha conta**.
- **Painel**: campo **E-mail** adicionado no modal de edição em `UsuariosSection.tsx`, modal de edição adicionado para administradores da plataforma em `ContasPage.tsx` (ambos com aviso de redefinição para `senha12345` e logout automático ao editar o próprio acesso) e exibição informativa do e-mail em modo leitura em `MinhaConta.tsx`.
- **Arquivos**: `server/api/{services/senhas.py, services/contas.py, schemas.py, routers/conta.py, routers/contas_admin.py, tests/test_usuario_troca_email.py}`; `server/dashboard/src/{api/contas.ts, pages/Contas/UsuariosSection.tsx, pages/Contas/ContasPage.tsx, pages/MinhaConta.tsx}`; `PROJECT_SPEC.md`.
- **Sem breaking change**: sem migração de banco; agente inalterado. Ramo: `helena`.

### [2026-12-11] — Agente 1.1.98: SMART dos HDs de gravador Hikvision/Motorola no widget, histórico e e-mail

- **Complemento do corte mínimo anterior** (coleta SMART no agente + whitelist + modal do NVR, já no código da 1.1.97 sem release própria): o agente ganha versão própria para levar a coleta aos gravadores.
- **Agente**: `smart_comum.py` extrai de `SMARTTest/status` (Hikvision, com/sem namespace `hik:`) e de `queryDiskSmartInfo` (Motorola) os contadores `setores_realocados` (5), `setores_pendentes` (197), `setores_incorrigiveis` (198), `erros_crc` (199) e `desligamentos_bruscos` (174/192), ignorando ID 0/`illegal`, preservando 0 e descartando >= 1_000_000.
- **Widget "Telemetria dos gravadores"**: nova métrica `disco_smart` (`widgets.py`, `Dashboards/types.ts`, `TelemetriaConfigEditor.tsx`, `TelemetriaEquipamentosWidget.tsx`) que projeta os 5 campos e mostra a linha SMART formatada por `smartContadoresFatos` (mesma do servidor); quem não tem SMART (Intelbras/agente antigo) não ganha coluna.
- **Histórico**: `registrar_gravador` grava `setores:<HD>` (soma dos três contadores de setor, só quando o firmware informa algum) e `crc:<HD>`; gráficos "setores ruins" e "erros de CRC" em `SecaoEquipamentos.tsx` (GRAVADOR).
- **E-mail de saúde**: `_linhas_nvr` inclui `N setor(es) ruim(ns) (SMART)` quando > 0 e `erros de cabo (CRC)` quando > 0.
- **Alerta**: `disco_com_problema` passa a marcar problema quando a soma de setores ruins > 0 (selo Atenção, filtro "apenas problemas" e resumo contam); CRC/desligamentos seguem só informativos, como no disco do servidor.
- **Arquivos**: `server/api/services/{dashboards/telemetria.py, dashboards/widgets.py, historico.py, saude_email.py}`, `server/api/tests/{test_discos_gravador.py, test_email_saude.py}`, `server/dashboard/src/pages/Dashboards/{types.ts, TelemetriaConfigEditor.tsx, widgets/TelemetriaEquipamentosWidget.tsx}`, `server/dashboard/src/pages/Machines/MachineDetail/historico/SecaoEquipamentos.tsx`, `agent/{src/application/updater.py, installer.iss}`, `server/dashboard/package.json`.
- **Falta validar em campo**: o formato real de `<rawValue>` num Hikvision e num Motorola (os testes usam XML mockado).

### [2026-12-11] — Agente 1.1.97: "Backup completo só quando pedido" para todos os equipamentos, por Cliente e download individual

- **Alteração**: estendida a opção `backup_sob_demanda` para **todos os tipos de equipamento com backup** (`NVR`, `OLT`, `PABX`, `MIKROTIK`, `DIGIFORT`, `DEFENSE` e `HIKCENTRAL`), adicionada a mesma opção no cadastro de **Cliente** (`client_groups.backup_sob_demanda`, herdada por todos os equipamentos das máquinas vinculadas) e adicionado o botão individual **Baixar** para qualquer equipamento no painel.
- **Herança por Cliente e trava**: quando `Customer.backup_sob_demanda=True`, `GET /api/v1/agent/config` envia `backup_sob_demanda=True` para todos os equipamentos que fazem backup do cliente; `NVRResponse` informa `backup_sob_demanda_herdado` e `PUT /api/v1/machines/{id}/equipamentos/{eq_id}` bloqueia alteração direta de `backup_sob_demanda` com HTTP `400`.
- **Download individual unificado**: novas rotas `GET /api/v1/machines/{id}/equipamentos/{eq_id}/backup/link` e `GET /api/v1/backup-individual/{eq_id}?e=&t=` (`routers/backup_guardado.py`, `services/backup_guardado.py`) — entrega o arquivo guardado quando existe ou extrai apenas a pasta daquele equipamento do último ZIP da máquina (abrindo ZIPs encriptados com a senha da máquina e `backup.zip` aninhados), mantendo as rotas `/backup-guardado/*` compatíveis.
- **Agente 1.1.97** (`backup_job.py`, `vsol.py`, `huawei_active.py`, `huawei_texto.py`, `issabel.py`, `routeros.py`, `defense.py`, `manager.py`, `tunel.py`, `tunel_preparo.py`): no agendado já com backup guardado (`_somente_verificar=True`), nenhum equipamento baixa/exporta arquivos de backup — apenas verifica conectividade/pasta e coleta câmeras, gravações e telemetria normalmente; no modo `"completo"`, aceita `OK`/`PARCIAL` com arquivos e inclui planilha do NVR no ZIP guardado.
- **Painel**: checkbox `"Backup completo só quando pedido"` em `CustomerFormModal` e resumo em `CustomerHeader`; checkbox liberado em `EquipamentoFormModal` para todo equipamento que faz backup (travado com aviso quando herdado do cliente); botão individual **Baixar** em `.eq-acoes` no `EqCard` para todo equipamento que faz backup.
- **Banco**: migração inline em `server/api/main.py` (`client_groups.backup_sob_demanda BOOLEAN NOT NULL DEFAULT FALSE`).
- **Arquivos**: `server/api/{models.py, main.py, schemas.py, routers/customers.py, routers/equipamentos.py, routers/agent.py, routers/backup_guardado.py, services/backup_guardado.py, tests/test_backup_guardado.py, tests/test_isolamento_contas.py}`; `agent/{src/application/backup_job.py, src/application/updater.py, installer.iss, src/backup/file_manager/manager.py, src/backup/tunel.py, src/backup/tunel_preparo.py, src/olt/unm2000.py, src/olt/vsol.py, src/olt/huawei_active.py, src/olt/huawei_texto.py, src/pabx/issabel.py, src/mikrotik/routeros.py, src/vms/defense.py, tests/test_backup_guardado.py}`; `server/dashboard/src/{api/types.ts, api/client.ts, pages/Customers/..., pages/Machines/...}`; `PROJECT_SPEC.md`.
- **Sem breaking change**: padrão `False` preserva o comportamento anterior; agentes antigos ignoram `_somente_verificar` se não atualizado. Versão `1.1.97`. Ramo: `helena`.

### [2026-12-11] — Dados de saúde dos equipamentos no e-mail de relatório (por Máquina ou Cliente)

- **Alteração**: adicionada a opção `email_incluir_saude` (booleano, padrão `FALSE`) no cadastro de **Cliente** (`client_groups.email_incluir_saude`) e de **Máquina** (`clients.email_incluir_saude`), seguindo a mesma regra de herança de `email_to` e agenda: máquina avulsa usa a própria opção; máquina vinculada a um Cliente herda a do Cliente (e o `PUT /api/v1/machines/{id}` bloqueia alteração direta com HTTP `400`).
- **E-mail**: quando `email_incluir_saude=True`, `send_backup_report` e `send_customer_report` (`services/email_service.py`, via `services/saude_email.py`) incluem a seção **Saúde dos Equipamentos** com dados do servidor (`Machine.telemetry` + alertas SMART) e de cada equipamento compatível (NVR/DVR via `last_telemetry_status`/`telemetria`, HikCentral, PABX, OLT, Antena e Defense), mantendo o corpo inalterado quando `False`.
- **Painel**: checkbox **"Incluir dados de saúde dos equipamentos no e-mail"** em `CustomerFormModal`, `NewMachineModal` e `EditMachineModal` (travado com indicação do Cliente quando vinculada) e exibição no card de configuração em `MachineInfoCards.tsx`.
- **Banco**: migrações inline em `server/api/main.py` (`client_groups.email_incluir_saude`, `clients.email_incluir_saude`).
- **Arquivos**: `server/api/{models.py, main.py, schemas.py, routers/customers.py, routers/machines.py, routers/agent.py, routers/backups.py, services/backup_runs.py, services/email_service.py, services/saude_email.py, tests/test_email_saude.py}`; `server/dashboard/src/{api/types.ts, api/client.ts, pages/Customers/..., pages/Machines/...}`; `PROJECT_SPEC.md`.
- **Sem breaking change**: padrão `False` preserva o comportamento anterior; agente inalterado. Ramo: `helena`.

### [2026-12-11] — Agente 1.1.96: "Backup completo só quando pedido", guardado no servidor e enviado em partes

- **Problema** (Quinta do Golfe, conta Cliente Teste, 10/12/2026): o Digifort copia a pasta datada inteira (2,2 a 8,3 GB). O ZIP da máquina ia num POST único: o CFTV 2 levou 413 (`MAX_UPLOAD_MB` = 1024) e o CFTV 1 e o CFTV 4 tiveram a conexão abortada (10053). Repetir esse envio todo dia não faz sentido.
- **Opção por equipamento** `nvrs.backup_sob_demanda` (Digifort, OLT e HikCentral; caixa "Backup completo só quando pedido" no formulário, junto da agenda):
  - O primeiro backup (ou qualquer pedido manual: "Fazer backup só deste" ou o backup da máquina pelo painel) copia a pasta, cria um ZIP só do equipamento (com a senha da máquina, fora do ZIP da máquina) e o envia em partes de 32 MB.
  - O agendado, com um backup já guardado, **só verifica**: confere que a origem tem backup de hoje (senão BACKUP_ANTIGO, como antes) e lê as câmeras e gravações do Digifort; não copia nem envia. Fica OK, com o motivo "Só verificação" no relatório.
  - Só o último fica guardado: um envio concluído substitui o anterior.
- **Envio em partes que retoma** (`routers/backup_guardado.py`, `services/backup_guardado.py`, agente `api_client.enviar_backup_guardado`): o servidor grava cada parte em fluxo num arquivo parcial e responde quanto já recebeu; parte fora de ordem = 409 com `recebido`, e o agente continua dali. Falha de rede: até 5 novas tentativas por parte (10 s a 5 min). Se desistir, o ZIP fica na pasta do agente, em `backup_guardado\<id do equipamento>\`, e a rodada seguinte retoma de onde parou. No fim o servidor confere o SHA-256 (diferente = descarta e o agente recomeça na próxima).
- **Painel**: o card do equipamento mostra "Guardado em <data> · <tamanho>" e o botão **Baixar** (link assinado de 15 min, o navegador baixa direto do servidor) e avisa quando um novo está chegando.
- **Banco**: `nvrs.backup_sob_demanda` (BOOLEAN, padrão FALSE), `nvrs.backup_guardado` e `nvrs.backup_guardado_envio` (JSON), por migração inline. `GET /agent/config` manda `backup_sob_demanda` e `backup_guardado_em`.
- **Disco**: o servidor recusa o envio sem 2 GB de folga além do tamanho (507); limite de 64 GB por arquivo. Na máquina, o ZIP fica até o servidor confirmar (precisa de espaço para a cópia e o ZIP).
- **Arquivos**: `server/api/{models.py, main.py, schemas.py, routers/backup_guardado.py, services/backup_guardado.py, routers/agent.py, routers/equipamentos.py}`, testes `server/api/tests/test_backup_guardado.py` e `test_isolamento_contas.py`; `agent/src/application/{api_client.py, backup_job.py}`, `agent/src/backup/file_manager/manager.py`, `agent/tests/test_backup_guardado.py`; painel `EqCard.tsx`, `EquipamentoFormModal.tsx`, `utils.ts`, `types.ts`, `client.ts`.
- **Compatibilidade**: agente antigo ignora os campos novos e segue como antes. Versão 1.1.96 (updater, installer, package.json). Ramo `helena`.

### [2026-12-11] — Agente 1.1.95: build separado do Windows 7, download pela API quando o GitHub está bloqueado e volta à versão anterior

- **Problemas** (conta Cliente Teste, 10/12/2026):
  - O CFTV 1 (Windows 7) rodava um build de teste e recebeu a 1.1.94 comum pela atualização automática. O executável comum não abre no Windows 7, e o agente ficou offline sem volta.
  - O CFTV 3 não alcança o GitHub e nunca atualiza.
- **Windows 7 separado**:
  - O agente informa `plataforma=windows7` no Windows 7 / Server 2008 R2 (`updater.plataforma()`).
  - O servidor oferece a essa plataforma só versões cadastradas com o build próprio (`agent_versions.url_service_win7`, `sha256_service_win7`, `url_tray_win7`, `sha256_tray_win7`, migração inline) e manda as URLs dele.
  - Build: `agent/build.ps1 -Win7` usa o mesmo script e a mesma lista de módulos do build comum. Ele baixa o Python 3.14 do PythonVista (versão e SHA-256 fixos), cria o `venv-win7`, fixa `cryptography==42.0.8` e `bcrypt==4.1.2` (as versões em Rust usam funções do Windows 8), roda os testes e confere os binários com `agent/checar_win7.py` (para se algum importar função exclusiva do Windows 8).
  - O instalador ganhou a variante `ISCC.exe /DWin7 installer.iss` (`TrilanAgentSetup-win7.exe`). O `publish_version.ps1` ganhou `-UrlServiceWin7`/`-UrlTrayWin7`.
  - Guia: `agent/README_WIN7.md`, com as atualizações KB2533623/KB3063858 e KB2999226 exigidas.
- **Download pela API** (`GET /api/v1/agent/ota/{versao}/{arquivo}`):
  - Na primeira vez, a API baixa o executável da URL cadastrada e confere o SHA-256. Depois serve a cópia guardada na pasta temporária do container (não em `/data/backups`, que vai para o OneDrive).
  - O endereço é assinado (HMAC do `SECRET_KEY`), gerado no `update-check`, que manda `url_service_espelho`/`url_tray_espelho` em toda oferta Windows. O agente >= 1.1.95 tenta o GitHub e, se falhar, a cópia; o SHA-256 é conferido nas duas.
  - Agentes antigos só conhecem a `url_service`: a partir da 2ª oferta da mesma versão à mesma máquina (a 1ª não pegou), a `url_service` já sai com a cópia. Assim o CFTV 3 atualiza sozinho em até 2 h.
- **Volta à versão anterior**: o `apply_update.bat` guarda os executáveis atuais antes da troca. Se o serviço novo não subir, ou subir e cair nos 15 s seguintes, ele restaura os anteriores e inicia de novo (registrado em `logs\atualizacao.log`).
- **Script de publicação**: o `tools/publicar_producao.ps1` parava ao acompanhar o PR porque o PowerShell 5.1 tira as aspas internas do `--jq`. Agora usa `ConvertFrom-Json`. O `docs/PUBLICAR_NA_PRODUCAO.md` traz os passos do Windows 7 e a conferência dos hashes sem `--jq`.
- **Diagnóstico registrado** (a corrigir à parte): os ZIPs do CFTV 2 (2,2 GB), CFTV 4 (8,3 GB) e CFTV 1 (6,7 GB) não chegam ao servidor. O resultado foi `413 Payload Too Large`, porque o limite é de 1 GB, ou conexão cortada. O agente copia a pasta inteira do dia gerada pelo Digifort, que nesses servidores leva muito mais que a configuração.
- Testes: `server/api/tests/test_ota_windows7_espelho.py` e `agent/tests/test_ota_windows.py`.
- **Atenção na publicação**: o build de teste do Windows 7 que está no CFTV 1 (1.1.94) se apresenta como `windows` e receberia o executável comum. Ele precisa ser trocado à mão pela 1.1.95 do Windows 7 antes do cadastro.
- Sem breaking change: agentes antigos continuam recebendo os mesmos campos. Ramo: `helena`.

---

### [2026-12-10] — Agente 1.1.94: verificação de gravações do Digifort mais rápida e sem leituras repetidas

- **Problema** (conta "Cliente Teste", 3 servidores Digifort com 32 câmeras): toda leitura de câmeras levava os 15 min do limite e devolvia 31 de 32 câmeras como `NAO_VERIFICADO`. A leitura ia câmera por câmera, do dia mais antigo ao de hoje, então o tempo acabava na primeira câmera. Cada clique em "Ler câmeras" entrava numa fila (6 cliques = 6 leituras de 15 min seguidas), a leitura corria ao mesmo tempo que o backup (que também lê os índices) e os dois gravavam o mesmo temporário do cache.
- **Correção** (`agent/src/vms/digifort_gravacoes.py`): lê primeiro o dia de hoje de todas as câmeras e depois os dias anteriores, do mais novo para o mais antigo. Se o tempo acabar, a câmera sai com o que já foi lido; os dias que faltam aparecem como "·" (sem histórico, nunca "não gravou") e entram no campo novo `dias_pendentes`. O cache guarda o que foi lido e a próxima execução continua de onde parou. Câmera sem o dia de hoje lido continua `NAO_VERIFICADO`. O índice (`.dix`) é lido inteiro de uma vez, e não por saltos no arquivo (acima de 64 MB, por mapeamento em memória). Uma verificação de cada vez na máquina (`TRAVA_CALCULO`), com temporário do cache único por processo/thread.
- **Ler câmeras** (`agent/src/application/leitura_cameras.py`): no Digifort, com backup em andamento, responde na hora que a verificação sai junto com o backup. Com outra verificação rodando, responde na hora em vez de entrar na fila. Nos dois casos não manda lista de câmeras (o painel mantém as que já tinha).
- **Log**: o backup do Digifort aparece como `[DIGIFORT]`, e não `[OLT] Tipo=...` (`application/backup_job.py`, `backup/file_manager/manager.py`).
- Testes: `agent/tests/test_digifort_gravacoes.py` (hoje de todas as câmeras antes dos dias antigos, continuação pelo cache, pasta que some, uma verificação de cada vez, leitura por mapeamento igual à leitura inteira) e `agent/tests/test_leitura_cameras.py` (backup em andamento, pedido repetido, trava liberada).
- Sem breaking change (o servidor ignora `dias_pendentes` se não usar). Ramo: `helena`.

---

### [2026-12-10] — Personalização: "Selecionar todos" nas listas e box "uma por linha" com online, backup e pontos de atenção

- **Selecionar todos**: no "Configurar" dos componentes, as listas de Clientes, máquinas, equipamentos (também por máquina) e tipos e a de discos da telemetria ganharam "Selecionar todos" e "Limpar", com a contagem de marcados (`Dashboards/SelecaoTodos.tsx`). Nenhum marcado continua valendo "todos", inclusive os cadastrados depois; todos marcados fixa a lista de agora.
- **Uma por linha** (`Overview/MaquinaLinha.tsx`, saiu de `MaquinaResumida.tsx`): mostra Online/Offline/Desativada, a situação e o último backup, e "N pontos de atenção" (agente offline, sem backup no horário, último backup com erro ou parcial, CPU/RAM/disco acima de 75%, SMART, mais os problemas de cada equipamento; a lista vai na dica). "Expandir" abre embaixo os pontos da máquina e um cartão por equipamento ativo (destaque, último backup, teste de conexão e problemas). A máquina aberta continua aberta quando os boxes trocam de lugar; na edição o box não expande.
- **Grade**: `alturaAutomatica` do registro aceita uma função da config; o `visao_maquina` com estilo `linha` acompanha o conteúdo (cresce ao expandir e empurra os de baixo). Os demais estilos não mudam.
- **API**: `GET /api/v1/visao-geral/pontos-atencao` (`services/consultas.pontos_de_atencao`, reaproveita `resumo_equipamento`), escopo por conta e máquinas liberadas (REGRA-010); o painel só busca enquanto há box "uma por linha" na tela, a cada 30 s. Testes: `tests/test_consultas.py` e caso novo em `tests/test_isolamento_contas.py`.
- Sem breaking change. Ramo: `helena`.

---

### [2026-12-10] — Helena publica na produção em um comando, sem aprovação

- **Pedido**: o usuário quer que a Helena tenha o máximo de autonomia e não precise da aprovação dele para ir à produção; se houver aprovação, que seja automática.
- **Como ficou**: a aprovação é o CI. `tools/publicar_producao.ps1` faz tudo com um comando:
  - traz a `producao` para o `helena` e envia o `helena`;
  - abre o pull request `helena` -> `producao`, ou reaproveita o que já estiver aberto;
  - liga o auto-merge: o GitHub faz o merge sozinho com os 4 checks verdes, sem revisão de ninguém;
  - acompanha até o deploy terminar.
  Ligada a opção `allow_auto_merge` do repositório público. CI vermelho: o PR fica aberto e nada vai ao ar.
- **Não feito**: tirar o pull request da regra do ramo `producao` (push direto) foi bloqueado pelo controle de permissões do Claude. O auto-merge chega ao mesmo resultado sem afrouxar a proteção.
- **Documentos**: `docs/PUBLICAR_NA_PRODUCAO.md`. Ela já tem o Dokploy (logs, variáveis, serviços) e é ADMIN da conta Trilan, então a variável nova e o reinício dos agentes da conta ficam com ela. O reinício das outras contas continua com o dono, por decisão do usuário; elas atualizam sozinhas em até 1 h.

---

### [2026-12-10] — Cadastro da 1.1.93 (Helena) e limpeza dos builders da VM

- **1.1.93**: release feita pela Helena (alvo `66026cc`) e cadastrada pelo Claude a pedido do usuário; ela ainda não tinha o token de publicação. Antes do cadastro:
  - os `digest` dos quatro arquivos batem com os arquivos baixados;
  - o `TrilanAgentLinux.tar.gz` é idêntico ao código de `66026cc` (98 arquivos);
  - os `.exe` usam o mesmo Python 3.14 do nosso build (só a biblioteca `cryptography` está em 51.0.1, contra 50.0.2).
  Pedido de reinício enviado a 20 máquinas online.
- **VM**: removidos os 5 builders do Railpack (`buildx_buildkit_railpack-sistema-de-backup-*`) e os volumes de cache deles, o que liberou 7,6 GB de disco (68% -> 55%). Parados, eles usavam só ~55 MB de RAM: o que esgota a memória é o build em si (~2 GB) somado aos outros serviços da VM (~2,9 GB em uso). O primeiro build depois da limpeza sai sem cache, mais lento. Os builders voltam a se acumular a cada deploy, então a limpeza deve ser repetida de tempos em tempos.

---

### [2026-12-10] — Agente 1.1.93: Defense sem backup recente na pasta gera um novo sozinho

- **Problema**: no "Defense Trilan" (TRILAN SERVER DEFENSE) a pasta `bak\db_backup` amanheceu vazia. O backup automático do Defense das 00:00 foi gravado em `bak\db_backup_tmp`, e às 04:00 a `db_backup` foi esvaziada pelo próprio Defense. O agente só procurava arquivo pronto e deu `SEM_ARQUIVOS`. O disparo do backup (entrada de 09/12) dependia de `disparar_backup` no `config_extra`, que não tem campo no painel e some ao salvar o equipamento por lá.
- **Correção** (`agent/src/vms/defense.py`, modo 1): usa o arquivo de backup mais recente da `pasta_origem` se ele tiver até 26 h. Se não houver, roda o script do Defense (`db_backup_basic_data_job.bat oseadb`), aceita só arquivo criado depois do pedido, procurando na `pasta_origem` e em `bak\db_backup_tmp`, e copia esse arquivo. Se o script falhar, não existir, passar de 30 min ou não gerar arquivo, o backup fica `ERRO` com o `motivo` enviado ao painel. Com `disparar_backup=true`, gera sempre um novo.
- **Não muda**: agente do Mikrotik (túnel), que lê a pasta à distância e não consegue rodar o script no servidor do Defense, e o modo 2 (dump do MySQL, sem `pasta_origem`).
- Testes: `agent/tests/test_defense_backup_nativo.py` (pasta vazia gera, arquivo velho gera um novo, arquivo recente não gera, falha do script e script ausente viram ERRO com motivo, arquivo em `db_backup_tmp` aceito).

---

### [2026-12-09] — Visão Geral: modelos prontos, abas por cliente, boxes compacto e em linha, bloco de notificações

- Em Personalizar, o botão "Modelos" abre miniaturas esquemáticas de quatro modelos: Padrão; Clientes em abas (boxes compactos, críticos primeiro, uma aba por Cliente); Plantão de backup (notificações abertas no topo, sem backup e uma máquina por linha, críticos primeiro); Uma máquina por linha (por cliente). Aplicar troca os componentes e a arrumação no rascunho (mantém máquinas, ocultas e período); Ctrl+Z desfaz e Descartar cancela.
- Os modelos só combinam ajustes que também ficam soltos na barra: "Box" (Normal, Compacto 4 × 6, Uma por linha 24 × 2, que rearruma os boxes onde estavam) e "Abas por cliente". As abas ficam acima da grade, com o total e um ponto vermelho no Cliente com problema (Clientes com problema primeiro); a aba aberta vale só na sessão e combina com a ordem e com "só com problema".
- Bloco novo `visao_notificacoes` (Notificações abertas): as mesmas de `GET /notificacoes?apenas_abertas=true` (respeita conta e máquinas permitidas), 8 mais recentes, atualiza a cada 30 s, clique abre a máquina; com Clientes escolhidos no componente, só as das máquinas deles.
- Backend: `arranjo.agrupar` (`nenhum` | `abas_cliente`), `config.estilo` do `visao_maquina` (`normal` | `compacto` | `linha`) e a máquina nova herda tamanho e estilo do último box (`completar_com_maquinas`). Front: `Overview/modelos.ts`, `ModalModelos.tsx`, `MaquinaResumida.tsx`, `blocos/NotificacoesAbertas.tsx`, abas em `ordenacao.ts` e `index.tsx`.

---

### [2026-12-09] — Visão Geral: ordem automática dos boxes das máquinas e filtro "só com problema"

- Em Personalizar, a Visão Geral ganhou "Máquinas:" com cinco ordens: Como eu arrumei (manual, o comportamento de antes), Críticos primeiro, Por cliente (Clientes com problema primeiro), Nome da máquina e Backup mais antigo primeiro. Ganhou também "Só com problema", que tira da tela as máquinas OK e as desativadas.
- As posições e tamanhos dos boxes continuam sendo os do usuário: fora da edição, as máquinas só trocam de lugar entre eles, em ordem de leitura. Na edição aparecem as posições salvas. A gravidade é a mesma da tabela de máquinas (`Overview/gravidade.ts`: offline, sem backup no horário, erro, parcial, saúde crítica, OK, desativada) e é recalculada a cada atualização (10 s).
- Com "Só com problema", um aviso acima da grade diz quantas máquinas OK saíram e tem "Mostrar todas", que vale só enquanto a tela estiver aberta.
- Backend: campo `arranjo` (`ordem`, `so_problemas`) no layout (`services/dashboards/layout.py`, `ArranjoMaquinas`), preservado por `completar_com_maquinas`. Layout salvo sem o campo = manual. Front: `Overview/ordenacao.ts` (função pura), `DashboardWorkspace` (`exibir`, controles), `useDashboardDraft` (`setArranjo`) e contexto `useMaquinasVisaoGeral` sem o relógio de 1 s, para a grade não redesenhar a cada segundo.

---

### [2026-12-09] — Regras novas: a Helena publica na produção (PR com CI) e o deploy fica automático

- **Pedido**: o usuário quer que a Helena consiga mandar para a produção sozinha, inclusive versões do agente, mantendo uma auditoria automática.
- **Ruleset** do ramo `producao` no repositório público: `producao-somente-admin` virou `producao-pr-com-ci` (mesmo id 28082248). Quem não é admin só atualiza por pull request, com os 4 checks do CI verdes (`Regras da auditoria de merge`, `API (pytest)`, `Agente (unittest, Windows)`, `Painel (tipos + build)`) e o ramo em dia com a `producao`, e só com merge comum. Ninguém apaga nem reescreve o ramo; o dono passa direto. Por limitação do GitHub (repositório de conta pessoal não aceita pessoa como exceção), a regra vale para todo colaborador com escrita, ou seja, também para `projetoswmfa`.
- **Deploy automático**: o job "Deploy no Dokploy", último do `.github/workflows/ci.yml`, roda depois dos 4 checks verdes num push em `producao` e faz pela API do Dokploy o deploy do Backend e depois o do Frontend, um de cada vez. Usa o segredo `DOKPLOY_API_KEY` do ambiente `producao` do GitHub (só o ramo `producao` o enxerga) e as variáveis `DOKPLOY_BACKEND_ID`/`DOKPLOY_FRONTEND_ID`. Escolhemos um job do CI, e não o webhook do Dokploy, porque o webhook dispararia os dois builds juntos (já travaram a VM) e não esperaria o CI. Também não é um workflow separado (`workflow_run`), porque o ramo padrão do repositório público é `helena` e o `workflow_run` usaria o arquivo de lá.
- **`server/deploy_producao.ps1`**: empurra `isaque` -> `producao` e espera o deploy automático. Antes, recusa o push se a `producao` tiver commits que não estão no `isaque` (o que a Helena publicou). `-DeployDireto` mantém o disparo pela API daqui.
- **Versões do agente pela Helena**: `PUBLISH_TOKEN` ativado no Backend. O token dela fica em `.credenciais/publish-token-helena.md`, fora do git, e só cadastra versão. O reinício de todos os agentes continua com o dono (senha do painel).
- **Concluído em 10/12/2026** (a pedido do usuário): criei a chave de API "GitHub Actions deploy" no Dokploy (segredo `DOKPLOY_API_KEY` no ambiente `producao`) e incluí o `PUBLISH_TOKEN` no Backend, mantendo as outras 6 variáveis. Dois tropeços no primeiro deploy pelo CI: os ids gravados nas variáveis tinham `\r` no fim (vieram de um comando no Windows), e a chave de API do Dokploy nasce com limite de uso (umas 5 chamadas por janela; depois, 401). Por isso o `deploy_producao.ps1` das versões antigas usava login, e a chave "Claude" parecia recusada. A chave do workflow foi recriada com `rateLimitEnabled: false` e a anterior, apagada. Nesse meio-tempo, os PRs #2 e #3 da Helena (Visão Geral e agente 1.1.93) entraram na `producao` e foram ao ar por esse deploy.
- **Documentos**: `docs/PUBLICAR_NA_PRODUCAO.md` (passo a passo da Helena), `CLAUDE.md`, `PROJECT_SPEC.md`, `README.md`, `.agents/rules/git-deploy.md`, `.agents/skills/gerenciar-containers/SKILL.md` e o comentário do `ci.yml`.
- **Ocorrência no mesmo dia**: o deploy da 1.1.92 (build do Frontend) esgotou a memória da VM (5 GB). O kernel encerrou o Dokploy, o Postgres e os containers do sistema (exit 137), e a produção ficou fora por cerca de 20 minutos, até os serviços voltarem sozinhos.

---

### [2026-12-09] — Agente 1.1.92: merge do ramo helena (Defense IA e filtros de Máquinas)

- **Incorporado** (auditoria sem data com fuso, sem segredo e sem rota nova no servidor): backup nativo do Defense (`disparar_backup`), porta da API e do painel de alarmes do Defense achadas sozinhas (`defense_porta.py`), senhas das câmeras lidas do próprio Defense só em memória (`defense_senhas.py`) e filtros por status/último backup na tela de Máquinas. Detalhes nas três entradas abaixo.
- **Ajustado no merge**: `disparar_backup` recusa `pasta_origem` em pasta de rede (`\\servidor\...`). O script `.bat` é achado a partir dessa pasta e rodaria como SYSTEM; com caminho de rede, quem edita o cadastro poderia apontar para um `.bat` de outra máquina. Teste em `agent/tests/test_defense_backup_nativo.py`.
- **Bloqueado**: nada.

---

### [2026-12-09] — Agente: Defense IA dispara o backup nativo (`disparar_backup`), sem esperar o horário do Defense

- Antes o modo 1 do Defense só copiava o arquivo mais recente de `pasta_origem` (o Defense gera às 09:30 por agendador interno; não há rota na API nem tarefa do Windows). Agora, com `disparar_backup: true` no `config_extra`, o agente (na mesma máquina do Defense) roda o script oficial `<instalação>\bin\db_backup_basic_data_job.bat <banco>` e copia o `.zip.enc` gerado.
- Campos: `disparar_backup` (liga), `banco_backup` (padrão `oseadb`; só letras, números e `_`), `timeout_backup_s` (padrão 1800). O script é achado a partir da `pasta_origem` (`...\bak\db_backup` -> `...\bin`); não existe comando livre no cadastro, para não executar programas por edição do painel. Sem argumento o script procura o banco `dss` e falha.
- Só vale arquivo modificado depois do pedido; script com erro, timeout ou sem arquivo novo não reaproveita o velho (ERRO / SEM_ARQUIVOS). Não usa o `db_backup_business_job.bat` (faz também "archive" de tabelas). Não vale para o modo por túnel (agente em outra máquina).
- Validado à mão no servidor Defense da rede de testes (exit 0, `.zip.enc` novo). Arquivos: `agent/src/vms/defense.py`, `agent/tests/test_defense_backup_nativo.py`. Sem versão nova ainda (falta build e release).

---

### [2026-12-07] — Painel: filtros por status e por último backup na tela de Máquinas

- Na lista de Máquinas, além do Cliente, filtro por status (Online, Offline, Desativada) e pelo resultado do último backup (OK, Parcial, Erro). Os filtros combinam, ficam no endereço da página e valem para o "Exportar inventário"; o subtítulo mostra quantas máquinas estão no filtro.

---

### [2026-12-07] — Agente: porta da API do Defense encontrada sozinha quando muda

- **Problema** (Agerip): a porta de entrada do Defense mudou de 4433 e o agente ficou sem ler o servidor.
- **Mudança**: `src/vms/defense_porta.py`. Se a porta cadastrada não responder como a API, o agente testa as portas em escuta pelo nginx da própria máquina (só o primeiro passo do login, sem senha) e usa a que responder; vale para leitura de câmeras, backup e "Testar conexão", que também avisa quando a porta aceita conexão mas não é a da API. Servidor em outra máquina não é varrido. O cadastro no painel não é alterado.
- **Painel de alarmes**: a mesma busca vale para a porta do middleware (`porta_alarme`), entre as portas de `node`/Docker da máquina; a porta é reconhecida por um login sem token CSRF (403, nenhuma credencial é avaliada). Comando de armar/desarmar usa a porta já descoberta e nunca é reenviado.
- **Testes**: `agent/tests/test_defense_porta.py`.
- **Pendente**: não testado no servidor da Agerip.

---

### [2026-12-07] — Agente: senhas das câmeras do Defense lidas do próprio Defense

- **Problema** (Trilan): sem planilha importada, os testes de imagem usavam a senha padrão e os gravadores `192.168.75.6` e `10.0.40.41` recusavam (401), com nova tentativa a cada 30 min na captura da noite.
- **Mudança**: o login no Defense passa a enviar a chave pública; com a chave devolvida, `src/vms/defense_senhas.py` decifra usuário e senha de cada dispositivo da árvore e guarda por IP, **só em memória** (nada em disco, log ou servidor). O teste de imagem do painel e a captura da noite das câmeras da Galeria usam essa senha; sem ela, ou se a câmera a recusar (uma tentativa só), vale a da Galeria. IP com acessos diferentes na árvore fica de fora. Dependência nova: nenhuma (`pycryptodome` já existe).
- **Testes**: `agent/tests/test_defense_senhas.py`; suíte do agente 527 OK (2 pulados). Teste real no Defense da Trilan: 17 IPs com senha e imagem capturada nos dois gravadores e na câmera TELHADO.
- **Pendente**: logo após o agente iniciar, vale a senha da Galeria até a primeira leitura do Defense. Versão não subida (fica para o merge).

---

### [2026-12-07] — Agente 1.1.91: "login recusado pela OLT" intermitente (UNM2000 por Telnet)

- **Relato**: na máquina "GTR SERVER OLT" (Gramado Termas Resort, OLT AN6000-7 192.168.99.7, ~556 ONUs) aparecia direto "login recusado pela OLT (usuario ou senha)", com leituras boas entre uma falha e outra (às vezes "timed out").
- **Causa**: a senha não mudava; o erro era demora tratada como recusa. O login esperava 8 s pelo pedido de usuário e de senha e **enviava assim mesmo** quando o pedido não vinha: com a OLT ocupada (leitura a cada 30 s desde a 1.1.82 + rodízio óptico), a senha chegava no lugar do usuário e qualquer resposta sem `Admin#`/`User>` em 8 s virava "login recusado". Além disso a sessão era fechada sem sair do CLI, o que pode deixar a vaga presa na OLT (limite baixo de sessões Telnet).
- **Correção** (`agent/src/olt/unm_telnet.py`): cada passo do login espera até 20 s e só envia usuário/senha depois de ver o pedido; o resultado é separado em senha recusada, OLT sem vaga ("limite de sessões") e OLT que não respondeu, com o trecho do que a OLT disse no log; uma nova tentativa 5 s depois quando o login falha (menos senha enable recusada); ao terminar, `exit`/`quit`/`logout` antes de fechar o socket. Testes em `agent/tests/test_unm_telnet.py`.

### [2026-12-07] — Roteiro e scripts para montar o ambiente num computador novo

- **Pedido**: o usuário vai trocar de computador e quer que o Claude da máquina nova instale e configure tudo sozinho.
- **O que foi feito**: inventário da máquina atual (winget, pip, npm, Claude Code, MCP, SSH, Docker, Inno Setup) em `docs/SETUP_NOVO_COMPUTADOR.md`; `tools/setup/exportar_config_local.ps1` (máquina antiga: memória/`settings.json` do Claude Code, MCP, chaves SSH e listas de referência em `.credenciais/migracao/`, fora do git) e `tools/setup/instalar_ambiente.ps1` (máquina nova: winget, WSL, Claude Code, pip/npm globais, restauro, venv do agente, `npm ci` do painel e conferência). Referência no `CLAUDE.md`.

### [2026-12-07] — Painel: contagem e tamanho dos discos de um RAID

- **Relato**: no GTR (R410, RAID 1 de dois discos de 2 TB) o painel mostra 2 TB no volume e 2 TB em cada disco, e o usuário quis confirmar. Os tamanhos estão certos (cada Seagate tem 2.000.398.934.016 bytes, o volume espelhado tem 2 TB úteis, e C: 975 GB + D: 885 GB = o volume em GB do Windows). Mas dois pontos confundiam: o título "Discos (1 físico)" contava o volume da controladora como o único disco físico, e a consulta de hardware do MCP listava volume e discos lado a lado (somados dariam 6 TB).
- **Correção**: o título conta os discos que formam o RAID (`contarFisicos`, "Discos (2 físicos)"); o tamanho do volume aparece como "2 TB úteis"; no inventário (`services/hardware.discos_da_maquina`) o volume vem com `volume_raid` e os discos dele com `no_raid`, e a descrição de `consultar_hardware` diz para não somar.
- Só servidor e painel; agente continua 1.1.90.

---

### [2026-12-07] — Agente 1.1.90: discos atrás da SAS 6/iR pelo smartmontools

- **Problema**: o R410 do Gramado Termas Resort ("GTR SERVER OLT") tem controladora **SAS 6/iR** (LSI 1068E), que o MegaCli não atende (`Controller Count: 0`). E a correção da 1.1.89 não valeu para ele (corrige a entrada abaixo): o Windows informa o volume "Dell VIRTUAL DISK" com barramento **SAS**, não RAID, e o servidor continuava saindo como "Máquina virtual".
- **Correção**: o volume de controladora LSI passa a ser reconhecido pelo nome. `agent/src/application/smartctl_discos.py` lê, só leitura, os discos de verdade pela interface CSMI (`smartctl --scan` -> `/dev/csmi0,N`), quando o Windows mostra um volume desses e o perccli/MegaCli não achou controladora. Usa o smartmontools instalado em Arquivos de Programas (ou `smartctl.exe` na pasta `ferramentas`); o agente não o traz.
- **O que mostra**: SMART de cada disco (mesmas regras dos discos comuns, com o alerta `DISCO_SERVIDOR`). A controladora **não informa o estado do RAID** por esse caminho: o nível (RAID 1 ou 0) é deduzido pelo tamanho dos discos, o painel avisa "Estado do RAID não lido", e só se alerta perda de redundância quando sobra um disco respondendo num espelho (ainda não visto acontecer de verdade).
- **Conferido no servidor**: dois Seagate ST2000DM001-1ER164 de 2 TB (RAID 1), sem setor ruim, ~8 anos ligados (entram em atenção pela idade).
- **Arquivos**: `agent/src/application/smartctl_discos.py` (novo), `discos_fisicos.py`, `agent/build.ps1`, `server/api/services/dashboards/telemetria.py`, `server/dashboard/src/pages/Machines/MachineDetail/telemetry.ts` e `components/PhysicalDisks.tsx`, `agent/tests/test_controladora_raid.py`.
- **Versão**: 1.1.90.

---

### [2026-12-07] — Agente 1.1.89: estado do RAID das controladoras Dell PERC (perccli/MegaCli)

- **Pedido**: ver os discos e o RAID de servidores com controladora PERC (caso: Dell PowerEdge R410 do Gramado Termas Resort, "GTR SERVER OLT"), em que o Windows só mostra o volume "Dell VIRTUAL DISK" e o painel dizia "Sem SMART (RAID)".
- **Como ficou**: `agent/src/application/controladora_raid.py` roda o utilitário da controladora, só leitura, junto com a leitura do SMART (a cada 30 min): `perccli64.exe`/`storcli64.exe` (saída JSON, PERC H330 em diante) ou `MegaCli64.exe` (PERC 6/i e H700). O agente **não traz** o utilitário (programa da Dell/Broadcom): o técnico copia para `C:\Program Files\Trilan NVR Backup Agent\ferramentas` (pasta criada pelo instalador a partir desta versão; nas máquinas antigas, criar à mão). Só procura em pastas que exigem administrador (a pasta do agente e as da Dell/Broadcom em Arquivos de Programas), nunca no PATH nem na raiz do C:, porque o serviço roda como SYSTEM.
- **O que mostra**: o disco virtual ganha nível e estado do RAID e vira crítico se degradado/offline; os discos de verdade aparecem dentro dele no painel (slot, modelo, estado, temperatura, erros de mídia) e viram crítico com falha, offline ou falha prevista pela controladora/SMART, atenção quando reconstruindo; bateria do cache ruim = atenção. Cada um abre a notificação `DISCO_SERVIDOR` que já existia (um alerta por disco). Rodapé dos discos mostra a controladora e a bateria; sem o utilitário, explica onde copiar.
- **Correção junto**: o volume "Dell VIRTUAL DISK" era tomado por disco de máquina virtual (a palavra VIRTUAL no modelo) e o servidor físico saía como "Máquina virtual".
- **Não testado em controladora real**: os leitores foram escritos a partir do formato conhecido da saída do perccli e do MegaCli e testados com saídas de exemplo (`agent/tests/test_controladora_raid.py`). Conferir no R410 depois de copiar o MegaCli64.
- **Arquivos**: `agent/src/application/controladora_raid.py` (novo), `discos_fisicos.py`, `agent/build.ps1`, `agent/installer.iss`, `server/api/services/dashboards/telemetria.py` (campos novos no filtro público, sem nº de série), `server/dashboard/src/pages/Machines/MachineDetail/telemetry.ts` e `components/PhysicalDisks.tsx`, testes novos no agente e na API.
- **Versão**: 1.1.89.

---

### [2026-12-07] — Merge do ramo `helena` em `isaque` e agente 1.1.88

- **Entrou** (commits `5c0ecb0` e `afe165f`): a tarefa de vigia `TrilanAgentVigia` do agente (religa o serviço quando a partida falha) e o fechamento dos alertas cujo alvo deixou de ser monitorado, com o horário de Brasília na mensagem de agente offline. Detalhes nas duas entradas abaixo.
- **Auditoria**: sem data com fuso (REGRA-001), sem segredos, sem mudança em compose, nginx, `models.py`, migrações ou `requirements*.txt`; as rotas alteradas de `routers/notificacoes.py` continuam filtrando pela conta do contexto (REGRA-010). Nada bloqueado.
- **Testes**: agente 520 OK (1 pulado); API 341 OK (2 pulados).
- **Versão**: 1.1.88 (updater.py, installer.iss, package.json). A vigia ainda não foi vista funcionando numa máquina instalada: conferir em uma depois da atualização (tarefa `TrilanAgentVigia` no Agendador e `C:\ProgramData\Trilan NVR Backup Agent\logs\vigia.log`).

---

### [2026-12-07] — Notificações presas: alerta de alvo que deixou de ser monitorado agora fecha

- **Relato**: câmera desmarcada continuava na lista de notificações (caso real: 'PERIMETRO 21', aberta e sem atualizar desde 16/11).
- **Causa**: as verificações só percorrem o que está ativo e marcado. Equipamento sem nenhuma câmera marcada era pulado antes de fechar o alerta; máquina ou equipamento desativado e notificação personalizada desativada também deixavam o alerta aberto para sempre.
- **Correção**: `services/notificacoes.encerrar_sem_alvo` (primeira etapa do ciclo de 10 min) fecha esses alertas, inclusive os já presos; nas rotas, desligar câmera, tipo, OLT ou personalizada fecha na hora. A mensagem de agente offline mostrava o horário em UTC (3 h à frente); agora é o de Brasília.
- **Testes**: `server/api/tests/test_notificacoes_sem_alvo.py`; suíte da API 341 OK (2 pulados), em ambiente com SQLite.

---

### [2026-12-07] — Agente: tarefa de vigia religa o serviço quando a partida falha (queda de energia)

- **Problema** (CFTV 03 - Navarro): em 06/12 às 07:10 a máquina desligou sem encerrar o Windows; no boot, o serviço não respondeu em 30 s (eventos 7009/7000, às 07:15) e o Windows não tentou de novo — a recuperação do SCM só vale para serviço que caiu depois de iniciado. Ficou 25 h sem agente (backup do dia perdido), até o reinício manual.
- **Correção**: `src/application/vigia.py` cria, a cada início do serviço (chega também por OTA), a tarefa agendada `TrilanAgentVigia` (a cada 5 min, SYSTEM, roda mesmo em bateria/nobreak), que inicia o serviço parado. Não religa: parada a pedido desde o último boot (marca `parado_a_pedido`, gravada no `SvcStop`; o desligamento do Windows não marca), atualização OTA em andamento (marca `atualizando`, expira em 20 min), menos de 8 min desde o boot ou serviço desabilitado. O instalador e o desinstalador removem a tarefa antes de parar o serviço. Script e XML ficam na pasta de instalação (não em ProgramData, que um usuário comum consegue gravar).
- **Testes**: `agent/tests/test_vigia.py` (10 casos; o script roda de verdade no PowerShell com os comandos substituídos); suíte do agente: 520 OK (2 pulados).
- **Pendente**: não testado numa máquina instalada (criação da tarefa pelo serviço e religamento reais) — conferir numa máquina antes de liberar a todas. Versão não subida (fica para o merge). Em aberto, à parte: o Histórico mostrou 100% de disponibilidade nessas 25 h.

---

### [2026-12-04] — Agente 1.1.87: aparelho do ramal no Asterisk 11

- **Problema** (visto no PABX do Navarro, Asterisk 11.25.3): com o `Useragent` vazio em `sip show peer`, o leitor do agente pegava a linha seguinte e o aparelho aparecia como "Reg. Contact : sip:1001@IP:porta". IP e latência estavam certos.
- **Correção**: `issabel_status.ler_aparelho` só aceita espaço e tab em volta do valor (sem aparelho informado, fica "—"); o servidor descarta o texto errado já gravado e não o herda nas próximas leituras (`services/pabx._mesclar_itens`).

---

### [2026-12-04] — Agente 1.1.86: PABX lido de 30 em 30 s e consulta na hora para as IAs

- **Pedido do usuário**: o PABX precisa de retorno rápido para os técnicos, atualizado o tempo todo como a OLT, e a IA tem de consultar os dados na hora.
- **Agente**: a leitura do PABX passou de 3 min para 30 s (`status_pabx.ciclo_periodico`, mesmo molde das OLTs): ramais, troncos, registros e filas a cada ciclo; memória, disco e relógio guardados por 5 min; aparelho e lista de backups por 6 h; PABX lento aumenta o intervalo até 5 min; leitura pedida e periódica nunca rodam juntas no mesmo equipamento. Pedido com `leitura_status` (consulta da IA) lê com a sessão já aberta, sem novo login no Issabel. Windows e Mikrotik.
- **Servidor**: `GET /api/v1/consultas/pabx` (`services/consultas_pabx.py`, ferramenta `consultar_pabx` no MCP): pede ao agente a leitura na hora e espera até 45 s; leitura com menos de 20 s vale como de agora; agente que responde sem mandar leitura nova (anterior à 1.1.85) não conta como "lido agora". As instruções do MCP mandam usá-la para qualquer pergunta de ramal, tronco ou fila. `consultas_onus._pedir_leituras`/`_esperar` passaram a servir aos dois tipos.
- **Painel**: na tela "Telefonia", "Atualizar" pede a leitura ao agente com barra de andamento (antes só relia o salvo) e a tela relê sozinha a cada 15 s.
- **Testes**: API 333 (2 pulados), agente 510 (1 pulado), build do painel OK.

---

### [2026-12-04] — PABX: ramal que nunca esteve online não avisa

- **Motivo**: na primeira leitura de um PABX em produção, uma grande parte dos ramais estava offline desde o início (sem aparelho), o que abriria um alerta para cada um.
- **Mudança (só servidor e painel)**: `PABX_RAMAL` só abre para ramal já visto online desde o início do monitoramento (`ultimo_online`). Quem nunca entrou passa a avisar depois de entrar uma vez e cair. Alertas já abertos desses ramais se fecham sozinhos, sem e-mail de "voltou". Troncos, filas e saúde não mudam.
- **Painel**: a tela "Telefonia" marca "nunca visto online: não avisa" e a descrição em Notificações explica a regra.

---

### [2026-12-04] — Agente 1.1.85: monitoramento do PABX Issabel e correções no backup dele

- **Pedido do usuário**: explorar o PABX Issabel e, sem mexer no equipamento, fazer o sistema abranger o que faltava (até aqui só o backup). Escolhas dele: ler ramais, troncos, filas e saúde; mostrar na tela do equipamento, em alertas, no Dashboard por Cliente e nas consultas das IAs com histórico; qualquer ramal offline avisa, com opção de desmarcar; no link público, resumo e problemas, sem dados do servidor; apagar do PABX só o `.tar` criado pelo próprio backup; gravações sempre incluídas no backup.
- **Agente**: `src/pabx/issabel_status.py` lê pela interface web, só com consultas (comandos `show` do menu "Asterisk CLI", quadros do painel, telas de data/hora e de backup): ramais, troncos, registros no provedor, filas, memória, disco, relógio e o backup mais novo guardado. `src/application/status_pabx.py` envia a cada 3 min (Windows e Mikrotik), reaproveitando a sessão; senha recusada só é tentada de novo depois de 30 min. Telefones não saem do agente (membro externo de fila vira "Número externo"). "Testar conexão" passou a testar o PABX (rede, login, leitura e envio).
- **Backup do PABX, bugs corrigidos**: senha errada não era percebida no login; a falha não informava o motivo; o HTML da resposta ia para o log; o `.tar` gerado ficava acumulando no equipamento. Agora o download é conferido (tamanho e conteúdo) e só então o arquivo daquela execução é apagado (nome no padrão do Issabel, com o sufixo da sessão e ausente da lista antes do disparo); no túnel do Mikrotik, só depois de o servidor confirmar o recebimento.
- **Servidor**: coluna `nvrs.pabx_status`; `config_extra.monitorar` (padrão ligado) e `sem_aviso`; `POST /api/v1/agent/pabx/status`, `GET .../pabx-status` e `PUT .../pabx-avisos`; notificações `PABX` (leitura, telefonia parada, tronco, registro, disco a partir de 90%, relógio com mais de 5 min de diferença) e `PABX_RAMAL` (ramal offline há mais de 10 min; vários num e-mail só), com liga/desliga por conta; histórico; consultas das IAs.
- **Painel**: botão "Telefonia" no card do PABX (saúde, troncos, ramais, filas e o sino de cada item), opção "Monitorar" no cadastro e widget **PABX (telefonia)** no Dashboard por Cliente (sem IP, aparelho, provedor, saúde do servidor nem telefones).
- **O que falta no cliente**: o PABX precisa estar cadastrado como equipamento numa máquina com o agente que o alcance; o usuário do Issabel precisa ter o menu "Asterisk CLI".
- **Ainda não exercitado em equipamento real**: a leitura foi conferida num Issabel real (só consultas); o disparo do backup com a exclusão do `.tar` foi testado só com respostas simuladas. Conferir no primeiro backup real.
- **Testes**: API 326 (2 pulados), isolamento entre contas e migração sobre o banco da 1.1.84 num PostgreSQL temporário OK; agente 506 (1 pulado) OK; build do painel OK; telas e link público conferidos num navegador sem tela com dados fictícios.

### [2026-12-04] — Agente 1.1.84: leitura do HikCentral (alarmes, saúde, licença, backup próprio, gravadores e câmeras)

- **Pedido do usuário**: explorar o que dá para acrescentar no HikCentral (até aqui só havia o backup pela pasta) e implementar. Escolhas dele: as quatro frentes (alarmes e eventos, backup do HikCentral, saúde e licença, gravadores e câmeras), no painel e no Dashboard por Cliente; no link público só alarmes e saúde; agente com um usuário somente leitura.
- **Agente**: `src/vms/hikcentral_api.py` entra no web client (API interna `ISAPI/Bumblebee`, senha cifrada em RSA, só consultas: além de login/logout, toda chamada é `MT=GET`) e `src/application/status_hikcentral.py` envia a leitura a cada 5 min (Windows e Mikrotik). A sessão é reaproveitada; login recusado não é repetido por 6 h, para não bloquear o usuário. Cada bloco é lido à parte: a falha de um vira aviso. A rota que lista os dispositivos com as senhas dos gravadores não é consultada. "Testar conexão" ganhou a etapa do login.
- **Servidor**: opção `config_extra.ler_api` com `api_url`, `api_usuario` e `api_senha` (cifrada); coluna `nvrs.hikcentral_status`; `POST /api/v1/agent/hikcentral/status` e `GET /api/v1/machines/{id}/equipamentos/{nvr_id}/hikcentral`; os problemas são classificados em `hikcentral_publico` (disco anômalo, gravador offline, hora fora de sincronia, alarmes sem confirmar em 24 h, integridade da gravação abaixo de 99%, backup mensal/atrasado/com falha, licença quase cheia ou vencendo). Entra também nas consultas das IAs (MCP).
- **Painel**: seção de leitura no cadastro do equipamento, botão "Situação" no card e widget **HikCentral** no Dashboard por Cliente. No link público não saem IPs (nem os que vêm dentro de nomes), backup, licença, versão nem textos de erro.
- **O que falta no cliente**: criar no HikCentral um usuário somente leitura e ligar a leitura no equipamento. O endereço padrão no servidor é `https://127.0.0.1`; se o portal usar outra porta, informar e conferir com "Testar".
- **Testes**: API 309 (2 pulados) e agente 490 (1 pulado) OK; `npm run build` OK; leitura real conferida no HikCentral V2.6 do cliente; telas e link público conferidos no Edge headless no ambiente local.

### [2026-12-04] — Painel: "Saúde do servidor" e "Câmeras e gravação" crescem e encolhem com a caixa

- **Pedido do usuário**: esses dois componentes do dashboard não aumentavam nem diminuíam ao redimensionar.
- **Causa**: a escala partia só da largura, relativa ao tamanho padrão. Na "Saúde do servidor" o padrão é a largura total, então entre ¼ e ¾ ficava presa no mínimo (0,75) e nunca aumentava; aumentar a altura não mudava nada em nenhum dos dois.
- **Correção**: modo de escala novo (`ajustar`, em `Escala.tsx`): usa a maior escala (0,75 a 2,5) em que o conteúdo cabe na largura e na altura; sem caber nem no mínimo, rola em escala legível. Máquinas e gravadores ficam lado a lado quando há largura (`widgets/gradeCartoes.ts`, cartão mínimo de 340 px, ligado por `larguraCartao` no `registry.tsx`). Os demais componentes não mudaram.
- **Testes**: `tsc --noEmit` OK; conferido no Edge headless com dados de exemplo em caixas de vários tamanhos. Publicado no painel pelo `deploy_producao.ps1`; sem versão nova do agente.

### [2026-12-04] — Agente 1.1.83: revisão e limpeza do código do agente (etapa 2 de 3) e correção de bugs

- **Pedido do usuário**: continuar a revisão (depois da API) no agente, sem mudar comportamento e corrigindo os bugs claros.
- **Limpeza** (protocolo com o servidor, comandos aos equipamentos, intervalos e textos de log iguais): código morto e duplicação removidos em quase todas as pastas. Destaques: os oito envios iguais do `api_client` viraram `_enviar_json`; os laços de presença, antenas e alarmes do serviço do Windows viraram `_ciclo_loop`/`_esperar_parada`; `equipamentos_do_config` em `src/core/config.py` (antes repetido 9 vezes); as buscas do Intelbras, o ffmpeg de playback, os parsers do UNM2000 e as sessões do Issabel passaram a usar um helper cada. Agente: ~300 linhas a menos.
- **Bugs corrigidos** (cada um com teste):
  - "Testar conexão" de Digifort/HikCentral/UNM2000 com pasta SMB sem usuário no cadastro falhava com `NameError: os`.
  - Log remoto: com a fila cheia, itens já enviados voltavam no envio seguinte (duplicados no painel).
  - `smb_storage`: f-string que o Python 3.11 recusa (`SyntaxError`); um container 3.11 que recebesse a OTA perderia SMB e túnel.
  - Cópia de pasta (Digifort/HikCentral) que falhava no meio levantava erro não tratado e deixava a pasta parcial.
  - PABX Issabel sem IP quebrava em vez de devolver ERRO.
  - OLT V-SOL: a sessão HTTP nunca era fechada.
  - Defense (dump MySQL): falha por `mysqldump` ausente ou erro inesperado deixava um `.sql` vazio dentro do backup.
- **Suspeitas não corrigidas** (mudariam comportamento): busca de gravação do NVR Intelbras que falha conta como "sem gravação" em vez de "não verificado"; login do Issabel quase nunca acusa senha errada e `disparar_backup` joga o HTML da resposta no log; `HuaweiParser` não aceita origem SMB/SFTP; FTP efêmero da OLT Huawei aceita qualquer usuário enquanto o backup roda; `"ok" in status` no webhook do Defense; a senha padrão de câmera segue escrita no código (repositório espelhado em público).
- **Testes**: agente 481 OK, 1 pulado (eram 451); sintaxe conferida com Python 3.11; teste de fumaça contra API local (envios, ping dos serviços Linux e Windows, "Testar conexão" ponta a ponta e uma volta de cada laço periódico). Novos: `tests/test_revisao_aplicacao.py`, `test_revisao_backup_olt.py`, `test_revisao_nvr_vms.py`. Branch `isaque`.

### [2026-12-03] — Revisão e limpeza do código da API (etapa 1 de 3) e correção de bugs encontrados

- **Pedido do usuário**: revisar o código e deixá-lo limpo, eficiente e organizado, em etapas (API, agente, painel), sem mudar comportamento; depois pediu para corrigir também os bugs que a revisão achou.
- **Limpeza (sem mudar contratos)**: código morto removido (funções, schemas `AgentNVR`/`SettingUpdate`, imports), duplicação centralizada: `services/datas.py` (`ler_data_status`, `iso_utc_z`, `FORMATO_STATUS`), `routers/_comum.py` (filtro de dia de Brasília, `escapar_like`, `senha_decifrada`, ZIP da rodada, log do e-mail), helpers locais nos routers (`_obter_equipamento`, antes repetido 20 vezes em `equipamentos.py`; `_recusar_se_bloqueada`; `_conta_ou_404`...). `services/dashboards/widgets.py` (1432 linhas) dividido em `contexto.py`, `telemetria.py` e `status_equipamentos.py`, com os nomes ainda importáveis de `widgets`. `main.py`: os quatro laços de fundo viraram um só `_laco_periodico` (mesma ordem, intervalos e logs); SQL das migrações intocado. Alertas leem as preferências uma vez por conta (antes uma por máquina). Rotas, parâmetros, mensagens, textos do MCP e catálogo de ferramentas iguais (conferido gerando OpenAPI e catálogo do MCP antes e depois). API: ~900 linhas a menos.
- **Bugs corrigidos**:
  - E-mail de câmeras offline em DIGIFORT/DEFENSE pegava a foto de referência pelo canal (que não é o da Galeria) e podia anexar a foto de outra câmera: agora pareia como a Galeria e os alertas (`parear_cameras`).
  - E-mail: câmera sem `online` aparecia "DESCONHECIDO" na linha e "OFFLINE" no resultado; agora OFFLINE nos dois.
  - Galeria: relatório com `imagem_noite: null` dava erro 500. Download de backup sem máquina vinculada dava 500.
  - Sincronização de câmeras avulsas com senha antiga sem criptografia dava 500 (agora usa a senha como está, como no resto).
  - Relatórios do agente (câmeras e backup) e e-mail: com dois equipamentos de mesmo nome (um pausado), atualizavam o primeiro que o banco devolvesse; agora o ativo tem prioridade.
  - ZIP do Cliente: se o pyzipper falhasse no meio, o `zipfile` gravava de novo o que já tinha entrado (entradas repetidas).
  - Busca do ZIP no disco caía com uma pasta sem permissão na base dos backups.
  - Alerta de alarmes: `atualizado_em` fora do formato derrubava a verificação daquele DEFENSE (agora conta como "sem dados").
  - Lista de backups por Cliente: a subconsulta das máquinas passa a filtrar a conta também (REGRA-010; antes dependia da ordem dos filtros).
  - OAuth do MCP: o POST do login também exige PKCE S256 (antes só o GET conferia; o `/oauth/token` já recusava).
  - Widget de câmeras usa o mesmo relógio dos outros widgets da resposta.
  - E-mail: tipos de equipamento do relatório numa consulta só (antes uma por máquina, com a linha inteira).
- **Não corrigido (de propósito)**: rotas de salvar/restaurar a Visão Geral não viram ferramenta do MCP (preferência de tela pessoal); limite do link público aceita 239 e não 240 por minuto; `services/dashboards` importa `check_machine_online` de `routers.machines` (camada invertida, sem efeito hoje); `layout_do_banco` descarta layout v1 com altura inválida. Suspeita de câmera trocada no `offline_desde` do relatório de backup conferida e descartada (todas as etapas mantêm ordem e tamanho).
- **Skills**: `criar-widget-dashboard` (Claude e Gemini) e `especialista-dashboard` apontam os módulos novos de `services/dashboards/`.
- **Testes**: 302 OK, 2 pulados (eram 297); novos em `tests/test_correcoes_revisao.py` e `tests/test_email_offline_images.py`. Só servidor. Branch `isaque`.

### [2026-12-03] — Consulta de câmeras pela IA também espera até 45 s (era 90 s)

- **Pedido do usuário**: igualar a consulta de câmeras à de ONUs (entrada abaixo). `ESPERA_MAXIMA_S` em `server/api/services/consultas_cameras_agora.py` caiu para 45 s; vale para `consultar_cameras` e `visao_geral_cliente`. Gravador que passar disso volta com o status guardado e o motivo em `leitura_na_hora`. Textos do MCP, da rota e do `PROJECT_SPEC.md` atualizados. Só servidor. Branch `isaque`.

### [2026-12-03] — Consulta de ONUs pela IA espera até 45 s (era 90 s)

- **Problema**: `consultar_onus` (MCP) esperava até 90 s pela leitura na hora; o cliente MCP desistia antes e a IA ficava sem resposta.
- **Correção**: `ESPERA_MAXIMA_S` em `server/api/services/consultas_onus.py` caiu para 45 s. A OLT que passar disso volta com a lista guardada (com a hora em `dados_de` e o motivo em `aviso`); a leitura continua no agente e atualiza o painel quando terminar. Com o agente 1.1.82 a lista guardada tem no máximo ~30 s a 2 min. Textos do MCP, da rota e do `PROJECT_SPEC.md` atualizados. A consulta de câmeras continua com 90 s.
- **Só servidor** (sem versão nova do agente). Branch `isaque`.

### [2026-12-03] — Agente 1.1.82: ping sempre aberto e OLT de 30 s em 30 s

- **Pedido do usuário**: respostas mais rápidas nas consultas de ONUs e câmeras (pensou em ping a cada 5 s) e leitura das OLTs de 30 em 30 s em vez de 5 min, sem atrapalhar os pedidos manuais e do MCP. Foi recomendado e aceito o ping longo no lugar do ping de 5 s.
- **Ping longo**: o agente declara `ping_longo`; o servidor segura o ping até 13 s e responde no mesmo instante em que alguém cria um pedido para a máquina (`services/aviso_ping.py`, chamado por `teste_conexao.criar`, `leitura_cameras.criar`, RTSP e alarme). O agente emenda o ping seguinte (mínimo 2 s entre inícios), então sempre há um ping esperando: a espera pelo próximo ping (até ~10 s) sumiu, com a mesma quantidade de pings de antes (~1 a cada 14 s). Restart/backup passam a ser conferidos a cada 3 s nesse modo. Servidor sem a confirmação `ping_longo` = cadência antiga de 15 s.
- **OLT de 30 s em 30 s** (`agent/src/application/status_olt.py`, Windows e Mikrotik): intervalo = o dobro do tempo da última leitura, entre 30 s e 5 min (medido em 03/12: as OLTs levam de ~15 s a ~55 s; uma com ~200 ONUs, ~30 s); a leitura pedida (painel ou IA) tem prioridade: a periódica pula o equipamento lido há menos de 30 s ou em leitura, e o pedido que chega durante uma leitura usa o resultado dela, sem logar de novo na OLT. Nomes das ONUs (banco da UNM2000) guardados por 10 min na periódica; o cadastro (`/agent/config`) é relido no máximo a cada 2 min; máquina sem OLT só confere a cada 5 min. Cada OLT manda `duracao_s`.
- **Servidor**: `consultar_onus` responde na hora com lista de menos de 45 s (`lido_ha_s`); status de câmeras "só status" concluído há menos de 30 s é reaproveitado; o sinal diário de cada ONU continua somado no máximo a cada 5 min (`historico._somar_onus_do_dia`), para não multiplicar as gravações. O alerta de ONU continua exigindo 10 min no problema (`LIMIAR_OLT_MIN`).
- **Painel**: a janela de status da OLT recarrega a cada 15 s e calcula a próxima leitura pelo `duracao_s`; textos de "a cada 5 minutos" atualizados.
- **Limites**: o servidor continua precisando de 1 worker (filas e avisos em memória). A lista inteira da OLT é regravada no banco a cada leitura (antes a cada 5 min). Presença das câmeras continua a cada 5 min (o status na hora vem pelo pedido do MCP). Sessão Telnet/SSH com a OLT não fica aberta entre leituras.
- **Testes**: `server/api/tests/test_ping_longo.py`, `agent/tests/test_ping_longo_olt.py`.

### [2026-12-03] — Agente 1.1.81: inventário de hardware e placas de vídeo

- **Pedido do usuário**: saber processador, memória (DDR, geração) e placa de vídeo das máquinas dos clientes.
- **Agente**: no Windows lê, em segundo plano e uma vez por dia, sistema, fabricante e modelo, placa-mãe, BIOS, processadores, pentes de memória e todas as placas de vídeo (`agent/src/application/hardware.py`); no Mikrotik, só o processador e a memória do próprio roteador. Manda a temperatura da placa NVIDIA e passa a medir o uso de placas Intel e AMD pelo contador de GPU do Windows (`gpu_uso.py`); com mais de uma placa, as demais vêm em `gpus`.
- **Servidor**: `services/hardware.py` interpreta os dados crus (geração do processador, tipo DDR, slots livres, máquina virtual), para corrigir sem atualizar agente, e mantém o último inventário. Nova consulta `GET /api/v1/consultas/hardware` (MCP: `consultar_hardware`). Temperatura da placa entra no histórico (`gpu_temp`).
- **Painel**: quadro "Hardware" na tela da máquina com a tabela dos pentes; temperatura e placas adicionais em "Saúde do servidor"; gráfico de temperatura no Histórico; botão "Exportar inventário" na tela Máquinas (abas Máquinas, Memória, Vídeo e Discos).
- **Limites**: o inventário só aparece depois que a máquina atualiza para a 1.1.81. Máquina virtual mostra o hardware virtual (sem pentes nem slots). Temperatura só em NVIDIA. O que o Windows informa depende do fabricante (pente sem nome, por exemplo). Não há alerta sobre memória ou driver. O dashboard público não mostra o inventário.
- **Testes**: `server/api/tests/test_hardware.py`, `agent/tests/test_hardware.py`, caso novo em `test_isolamento_contas.py` (só roda no container; Docker desligado nesta rodada); API 290 OK, 2 pulados; agente 443 OK, 1 pulado; build do painel OK; teste local de ponta a ponta com a telemetria real de um notebook (API com SQLite, painel e planilha).

### [2026-12-03] — Agente 1.1.80: erros de disco do Windows, SMART mais completo e HD de gravador sem falso alarme

- **Origem**: um cliente com falhas repetidas de armazenamento (SSD e HD com setores danificados) pediu uma análise que o sistema só respondia em parte; usuário pediu para melhorar três pontos e decidiu o comportamento de cada um.
- **HD de gravador**: o `NOTEXIST` do gravador aparecia como defeito e disco cheio contava como problema (gravador com sobrescrita vive cheio). Agora posição que nunca teve HD aparece como "Sem disco" (cinza) e não conta; posição que já teve e deixou de aparecer vira "Disco sumiu" (problema), até voltar ou alguém usar "Marcar posição como vazia" (`services/discos_gravador.py`, `POST .../equipamentos/{id}/discos/vazio`). O uso do disco do gravador perdeu a cor de alerta. As posições vazias de antes desta versão entram como vazias (o histórico começou em 02/12). No Intelbras, `notexist` deixou de virar "Desconhecido" (agente).
- **SMART do servidor** (agente): erros de cabo (CRC, 199), comandos expirados (188), erros não corrigíveis (187) e desligamentos bruscos (174/192) aparecem no disco quando maiores que zero, com gráfico de CRC no Histórico. São contadores desde a fábrica: só informativos, não mudam o estado nem mandam e-mail.
- **Eventos do Windows** (agente, só Windows): erros de disco, NTFS e controladora e desligamento sem encerrar o Windows, agrupados por hora, com 90 dias retroativos (`agent/src/application/eventos_windows.py`, `POST /agent/eventos-sistema`, `services/eventos_sistema.py`; categorias `EVENTO_DISCO` e `ENERGIA` no histórico). Erro grave (bloco defeituoso, controladora, paginação, NTFS corrompido) nas últimas 24 h abre a notificação `DISCO_SERVIDOR`, com e-mail ao abrir e um por dia; também vale para máquina virtual sem SMART. Desligamento inesperado e avisos ficam só no painel. O dashboard público continua mostrando só o estado do disco.
- **Limites**: SMART e eventos só no agente do Windows. Disco que desaparece da lista do gravador (em vez de vir como `NOTEXIST`) ainda não gera alerta. NVMe não tem os contadores novos.
- **Testes**: `server/api/tests/test_discos_gravador.py`, `test_eventos_sistema.py`, `agent/tests/test_eventos_windows.py` e `test_discos_fisicos.py`; API (venv local, Python 3.12) 264 OK, 2 pulados; agente 437 OK, 1 pulado; build do painel OK.

### [2026-12-02] — Agente 1.1.79: status das câmeras lido na hora quando a IA pergunta (MCP)

- **Pedido do usuário**: quando o MCP for verificar as câmeras, ler na mesma hora, sem dado antigo; só online/offline, sem gravação.
- **Servidor**: `consultar_cameras` e `visao_geral_cliente` ganham `atualizar` (padrão `true`): `services/consultas_cameras_agora.py` cria um pedido "só status" por NVR/DIGIFORT/DEFENSE de máquina online, solta a conexão do banco, espera até 90 s e responde com `leitura_na_hora` (lidos, e os sem leitura com o motivo) e `lido_agora` por equipamento e câmera. Os pedidos ficam em fila separada da leitura do painel, saem todos num ping só (`status_cameras_tasks`, recurso `status_cameras`) e a resposta usa a etapa `status` de `POST /agent/cameras/leitura`; no Digifort ela só muda online/offline das câmeras conhecidas. A leitura agora só aparece concluída depois de gravada no banco.
- **Agente**: lê só online/offline (NVR e Defense pela API; Digifort por ping), sem verificar gravação, até 4 equipamentos por vez. Windows e Mikrotik.
- **Limites**: agentes anteriores à 1.1.79 respondem com a lista guardada e o motivo. HikCentral não tem leitura na hora. A gravação continua sendo a da última verificação. `panorama_da_conta`, `buscar_no_sistema` e `get_nvr_cameras` seguem com dados guardados.

---

### [2026-12-02] — Agente 1.1.78: galeria e gravações sem esperar o backup, e "Corrigir cadastro" quando o teste falha

- **Pedido do usuário**: ter Galeria e Gravações sem precisar de backup ("a pessoa entrar na galeria e aparece a lista de câmeras"); e, no cadastro de equipamento, poder voltar para corrigir quando o teste dá errado. Decisões dele: ler ao abrir a tela e depois do teste que deu certo; lista de câmeras na hora e dias gravados depois; botão "Corrigir cadastro".
- **Problema**: câmeras e gravação do NVR/Defense/Digifort só chegavam ao painel no relatório do backup; no teste com falha só havia "Testar de novo" e "Fechar" (o formulário já tinha fechado).
- **Agente**: `src/application/leitura_cameras.py` (tarefa `cameras_task` no ping, capacidade `leitura_cameras`), com as mesmas rotinas do backup: no NVR e no Defense manda a lista e depois a gravação; no Digifort, de uma vez. Uma verificação de gravação por vez; com backup em andamento manda só a lista. Windows e Mikrotik.
- **Servidor**: `services/leitura_cameras.py` (estado em memória), `POST`/`GET .../equipamentos/{id}/ler-cameras`, `POST /agent/cameras/leitura`, coluna `nvrs.gravacao_lida_em`. Teste de conexão aprovado em NVR/Defense/Digifort já dispara a leitura. A leitura não conta como backup (`ultimo_backup_em` não muda).
- **Painel**: Galeria e Gravação pedem a leitura quando abrem sem dados, mostram o andamento e têm "Atualizar" (admin e visualizador). Teste com falha ganha "Corrigir cadastro", que reabre o formulário com o que foi digitado. O mapa de 15 dias passa a usar a data da leitura do equipamento, lida como UTC.
- **Limites**: agentes anteriores à 1.1.78 só enviam as câmeras no backup (o painel avisa). A telemetria ("Saúde" do NVR) continua chegando só no backup.
- **Testes**: `server/api/tests/test_leitura_cameras.py` e `agent/tests/test_leitura_cameras.py`; API no container 250 OK, 2 pulados; agente 429 OK, 1 pulado; build do painel OK; fluxo conferido no ambiente local com agente simulado (sem gravador real).

---

### [2026-12-02] — Histórico de cada máquina: disponibilidade, saúde do servidor, backups e equipamentos

- **Pedido do usuário**: "tudo guardado com histórico" (status do agente, saúde do servidor, backups), individual por máquina, para fazer relatórios e gráficos. Decisões dele: incluir câmeras/NVRs, OLTs/ONUs, antenas e centrais de alarme; detalhe de 5 em 5 min por 90 dias, resumo por hora por 2 anos e por dia para sempre; nesta etapa gravar + aba Histórico; relatório em PDF para o cliente na etapa seguinte.
- **Problema**: cada leitura do agente apagava a anterior (`clients.telemetry`, `nvrs.*_status`) e os pings são podados (50 por máquina). Só os backups ficavam.
- **Servidor**: tabelas `historico_leituras` e `historico_eventos`; `services/historico.py` (gravação no ping, no relatório de backup e nos status de câmeras, OLT, antenas e alarmes, sempre em SAVEPOINT), `services/historico_consulta.py` e `routers/historico.py` (4 rotas GET, também ferramentas do MCP). Tarefa de fundo: sinal do próprio servidor a cada minuto (parada do sistema não conta como queda dos agentes) e limpeza do detalhe vencido de hora em hora. O sinal de cada ONU é guardado só no resumo por dia (cerca de 1.800 ONUs).
- **Painel**: na tela da Máquina, abas "Agora" e "Histórico" (`?aba=historico`): períodos 24 h, 7, 30, 90 dias, 1 ano ou datas; disponibilidade com linha do tempo e quedas; gráficos de CPU, RAM, discos, rede, temperatura, vida útil e setores; backups por dia e por equipamento; histórico por equipamento (inclusive ONU por ONU) e linha do tempo de ocorrências. Gráficos próprios em SVG (`components/graficos/`), sem dependência nova.
- **Limites**: nada anterior à publicação foi registrado (backups antigos aparecem); as antenas não informam o sinal do rádio, só online/offline e ping; telemetria dos gravadores só chega no backup. Sem mudança no agente.
- **Testes**: `server/api/tests/test_historico.py`; API no container 247 OK, 2 pulados; `tsc` do painel OK; tela conferida no ambiente local com dados de demonstração (computador e celular).

---

### [2026-12-02] — Visão Geral personalizável como o Dashboard do Cliente e menu lateral ocultável

- **Pedido do usuário**: a Visão Geral funcionar como o dash, com as mesmas informações mas ajustável, e o menu lateral poder ser ocultado. Decisões dele: o conteúdo atual vira componente e dá para somar os do Dashboard do Cliente; o arranjo é salvo por usuário no servidor; o menu some por completo.
- **Visão Geral**: usa a grade do Dashboard por Cliente (mover, redimensionar, adicionar, remover, desfazer, prévia). Blocos próprios "Números de hoje", "Sem backup" (some quando não há pendência) e "Lista de máquinas" (opcional, problemas primeiro), com altura automática. **Cada máquina é um box solto na grade** (`visao_maquina`, ajustado no mesmo dia a pedido do usuário: o primeiro desenho punha todos os cards num bloco só): move, redimensiona e tira da tela (`maquinas_ocultas` no layout; volta por "Adicionar componente"); máquina nova ganha o box sozinha (`completar_com_maquinas`); os boxes não contam no limite de 40 componentes. Os cards deixam de se reordenar sozinhos por gravidade (isso fica na Lista). O arranjo antigo do navegador serve de ponto de partida.
- **Escala do conteúdo (Visão Geral, Dashboard do Cliente e link público)**, a pedido do usuário no mesmo dia: o conteúdo de cada componente cresce e encolhe com a caixa (`pages/Dashboards/Escala.tsx`: escala pela largura, reduz para caber na altura, lista longa rola; gráficos de histórico e pizza agregada pelas duas medidas; entre 75% e 250%) e a altura das linhas da grade acompanha a largura dela (janela maior ou menu oculto = tudo maior na mesma proporção; base 1208 px). Empilhado (tela estreita) não escala. Conferido no ambiente local em 1100, 1500, 1920 px e celular. Os componentes do Cliente somam os Clientes visíveis, com filtro por Cliente em cada um; o nome da máquina ganha o do Cliente na frente.
- **Servidor**: tabela `visao_geral_dashboards` (uma por usuário e conta), rotas `/api/v1/visao-geral/dashboard*` (`routers/visao_geral.py`). O somente leitura salva a própria (`get_contexto_preferencia`); o escopo vem sempre do contexto (conta e máquinas liberadas). O Dashboard do Cliente e o link público recusam os blocos `visao_*`.
- **Menu lateral**: botão no topo do menu oculta; botão ☰ no canto mostra de volta; lembrado no navegador (só computador).
- **Testes**: `server/api/tests/test_visao_geral.py`; API no container 236 OK, 2 pulados; `tsc` do painel OK; telas conferidas no ambiente local (ver, editar, adicionar, salvar, menu oculto, celular).

---

### [2026-12-01] — Pesquisa nas listas de equipamento e ONUs lidas na hora pelo MCP

- **Pedido do usuário**: barra de pesquisa onde há listas grandes (galeria do Digifort, gravações, ONUs das OLTs) com "um leque diversificado" de campos; e, no MCP, o status das ONUs lido na hora pelo agente, não a lista que chega a cada 5 min. Decisões dele: pesquisa em Galeria, Gravações, OLT, Antenas e Alarmes; ONU sem IP por enquanto (o agente não lê o IP das ONUs; fica para outra rodada); no MCP, esperar até 90 s e, sem leitura nova, devolver a guardada com aviso.
- **Painel**: `components/CampoBusca.tsx` (lupa, limpar, Esc, "N de M") e `utils/busca.ts` (`casaBusca`: sem acento/maiúscula, todas as palavras em qualquer campo, MAC/serial também sem separadores). Galeria: nome, canal, IP, modelo, pasta, online/offline, com/sem referência/noite, IP compartilhado. Gravações: nome, canal, pasta, "sem pasta", rede e gravação ("offline", "sem gravação"). OLT: nome, serial, MAC, índice/slot/PON/ONU, modelo, estado ("sem energia", "fibra desconectada"), qualidade ("sinal ruim"), "sem nome". Antenas: nome, hostname, marca, IP, MAC, interface, situação (também nas descobertas). Alarmes: central (mostra todas as partições) ou partição (armada/desarmada/em disparo), centrais de incêndio.
- **Servidor/MCP**: `GET /api/v1/consultas/onus` (`services/consultas_onus.py`), que vira a ferramenta `consultar_onus`: cria o pedido do "Testar conexão" de cada OLT do escopo (máquina online e perfil que pode testar), espera até 90 s, relê o banco e devolve totais e a lista filtrada (`situacao`, `busca`), com `lido_agora`, `dados_de` e `aviso`. Instruções do MCP: para ONUs, sempre `consultar_onus`; `get_olt_status` aponta para ela.
- **Deploy**: `server/deploy_producao.ps1` parava depois do push para `producao` porque o PowerShell 5.1 tratava como erro o aviso do GitHub no stderr ("Bypassed rule violations"); agora vale o código de saída do git.
- **Testes**: `server/api/tests/test_consultas_onus.py` (leitura na hora com agente simulado, máquina offline, prazo esgotado, perfil LEITURA, filtros, busca sem acento/separador); API 231 OK, 2 pulados; `tsc` do painel OK.

---

### [2026-12-01] — Agente 1.1.77: vida útil dos discos e partições agrupadas por disco físico na Saúde do Servidor

- **Pedido do usuário**: (1) ver a vida útil dos discos; (2) a Saúde do Servidor mostrava as partições (C:, D:) e os discos do SMART em listas separadas, sem dizer qual partição fica em qual disco. Decisões dele: agrupar por disco; para HD, idade + setores ruins (HD não tem % de vida); SSD com % de vida restante quando o fabricante informa.
- **Achado em produção (1.1.76)**: o `Wear` do `Get-StorageReliabilityCounter` veio 0 em todos os SSD SATA (o Windows só o preenche em NVMe), então o "Desgaste 0%" era falso; e em algumas máquinas (CFTV 01 do Navarro) o contador do Windows não trouxe horas nem temperatura.
- **Agente** (`agent/src/application/discos_fisicos.py`): lê também a tabela crua do SMART (`MSStorageDriver_FailurePredictData.VendorSpecific`, casada pelo `PNPDeviceID`): setores realocados (5), pendentes (197) e incorrigíveis (198); vida restante do SSD pelo atributo do fabricante (231, 202, 169, 233, 177, 173; NVMe = 100 - Wear); horas (9) e temperatura (194/190) quando o Windows não informa. `Get-Partition` dá as letras de cada disco (`unidades`). Regras novas: setor realocado/pendente > 0 = atenção (>= 100 realocados ou >= 10 pendentes = crítico); incorrigível > 0 = atenção; SSD com <= 20% de vida = atenção, <= 10% = crítico; **HD com mais de 5 anos ligado = atenção** (abre DISCO_SERVIDOR: em 01/12 isso vale para cerca de 8 HDs, ex.: CFTV 03 e 04 do Navarro com ~8 anos).
- **Painel**: com `unidades`, o cartão e o modal da Saúde do Servidor mostram uma seção "Discos" só: cada disco físico (modelo, tipo, tamanho, estado, temperatura, tempo ligado, vida útil restante do SSD, setores ruins e motivos) com as suas partições logo abaixo; partição sem disco casado vai para "Outras unidades"; RAID aparece como "Sem SMART (RAID)". Agente 1.1.76 (sem `unidades`) continua com as duas tabelas, agora com "Vida útil" e "Setores ruins" no lugar do "Desgaste". Dashboard público recebe `unidades`, `vida_restante`, setores, `raid` e `virtual`.
- **Testes**: `agent/tests/test_discos_fisicos.py` (12: tabela crua, vida do SSD por fabricante, Wear só no NVMe, setores, idade do HD, horas/temperatura da tabela, unidades); agente 425 OK; API 225 OK, 2 pulados. Telas conferidas no ambiente local (disco agrupado com atenção, RAID). A leitura da tabela crua exige administrador; o serviço roda como SYSTEM (não deu para testar nesta máquina sem elevação).

---

### [2026-12-01] — Agente 1.1.76: SMART dos discos físicos do servidor na Saúde do Servidor e notificação DISCO_SERVIDOR

- **Pedido do usuário**: a Saúde do Servidor só mostrava o espaço de cada partição (psutil); não dizia nada da integridade física dos HDs/SSDs. Decisões dele: notificação + e-mail; mostrar no detalhe da Máquina, na Visão Geral e no Dashboard por Cliente; sem SMART (máquina virtual/RAID) = aviso discreto só no modal.
- **Agente** (`agent/src/application/discos_fisicos.py`, `api_client.py`, `build.ps1`): no Windows, lê a cada 30 min, numa thread (a leitura leva ~10 s e não segura o ping), `Get-PhysicalDisk` (modelo, mídia, barramento, estado Healthy/Warning/Unhealthy), `Get-StorageReliabilityCounter` (temperatura, horas ligado, desgaste do SSD, erros não corrigidos) e `MSStorageDriver_FailurePredictStatus` (falha prevista pelo SMART, casada com o disco pelo `PNPDeviceID` do `Win32_DiskDrive`). Classifica cada disco: crítico = falha prevista, não íntegro, HDD >= 65 °C / SSD >= 80 °C ou SSD com >= 90% de desgaste; atenção = aviso do Windows, erros não corrigidos, HDD >= 55 °C / SSD >= 70 °C ou SSD >= 80%; sem SMART = disco virtual (Msft Virtual Disk, VMware, QEMU...) ou RAID. Vai no ping como `telemetry.discos_fisicos`. Falha na leitura = nova tentativa em 5 min. Linux (Mikrotik) não manda. Os contadores exigem administrador; o serviço roda como SYSTEM.
- **Servidor**: tipo de notificação `DISCO_SERVIDOR` (check constraint em `models.py` e migração inline em `main.py`, `schemas.py`, `services/notificacoes.py`: `verificar_discos_servidor` na tarefa de 10 min; um alerta por disco, `referencia` = nº de série; e-mail ao abrir e um por dia; resolve quando o disco volta ao normal; não muda nada com máquina sem ping ou leitura com mais de 90 min; liga/desliga por conta em Notificações e por usuário na lista de tipos de e-mail). Dashboard público (`services/dashboards/widgets.py`): `discos_fisicos` sem nº de série.
- **Painel**: `telemetry.ts` lê `discos_fisicos` e conta o pior disco no nível geral da Saúde do Servidor (selo Atenção/Crítico; na Visão Geral, crítico vira "Saúde crítica" na ordenação por problemas). Linha "Discos físicos: ..." no cartão da Máquina, no card da Visão Geral e no widget Saúde do servidor; tabela "Discos físicos — SMART" no modal (modelo, tipo, estado e motivos, temperatura, tempo ligado, desgaste, erros). Sem SMART: só o aviso cinza no modal.
- **Testes**: `agent/tests/test_discos_fisicos.py` (8) e `server/api/tests/test_discos_servidor_notificacao.py` (5); `test_pool_e_datas.py` ajustado para a etapa nova; suíte da API 225 OK, 2 pulados (container local). Telas conferidas no ambiente local com três máquinas simuladas (saudável, disco com falha, máquina virtual): cartão, modal, Visão Geral, Notificações e Dashboard do Cliente.

---

### [2026-12-01] — MCP: consultas consolidadas para as IAs não errarem contagens (câmeras offline por Cliente)

- **Problema**: perguntado "quantas câmeras offline no Navarro?", o ChatGPT respondeu duas vezes "0" ("104 gravadores cadastrados"). Havia câmera offline (canal 44 "4° ANDAR A FUNDO CORREDOR", Digifort do CFTV 03, offline desde 19/11). Causas: (1) ele leu `nvr_count` das máquinas (equipamentos de qualquer tipo) como gravadores; (2) para ver câmeras precisava chamar `list_equipamentos` máquina a máquina, e a resposta (cada câmera com o histórico de gravação dia a dia) passa do limite de 80 mil caracteres do MCP e chegava cortada; (3) as ferramentas principais (`list_customers`, `get_machine`, `list_backups`...) chegavam à IA só com o nome em inglês, sem descrição; (4) as instruções não diziam o que é cada tipo de equipamento nem que um Cliente tem várias máquinas.
- **Correção**:
  - Rotas novas, somente leitura, em `routers/consultas.py` + `services/consultas.py` (`/api/v1/consultas/...`): `visao_geral_cliente` (aceita o nome do Cliente; percorre todas as máquinas e devolve totais, problemas e o resumo de cada equipamento: câmeras, ONUs, antenas, centrais de alarme, teste de conexão, telemetria), `consultar_cameras` (lista enxuta de câmeras de todos os gravadores/VMS, filtro por situação, totais por máquina e equipamento, avisos de equipamento sem dados e de máquina offline), `panorama_da_conta` (um resumo por Cliente), `buscar_no_sistema` (nome/IP em Clientes, máquinas, equipamentos e câmeras) e `tipos_de_equipamento` (glossário). Viram ferramentas do MCP sozinhas e aparecem no topo da lista.
  - `mcp_server/servidor.py`: instruções reescritas (hierarquia; NVR e DIGIFORT são só de câmeras, DEFENSE pode não ter câmeras; `nvr_count` não é gravador; pergunta sobre Cliente = todas as máquinas; preferir as consultas; resposta cortada = dados incompletos, não concluir; dizer o escopo; repetir a consulta em pergunta de acompanhamento). O aviso de resposta cortada ficou explícito ("RESPOSTA CORTADA... INCOMPLETOS").
  - Docstrings em português nas rotas que não tinham (Clientes, Máquinas, Backups, Conta, contas da plataforma, configurações, auditoria, notificações personalizadas) e nas de equipamentos/câmeras apontando para as consultas. Nenhuma rota mudou de nome (os nomes das ferramentas continuam os mesmos).
- **Testes**: `server/api/tests/test_consultas.py` (soma das câmeras de todas as máquinas, Defense sem câmeras não é problema, câmera avulsa não soma duas vezes, filtros e limite, máquina offline, panorama, catálogo do MCP com as consultas primeiro); suíte da API: 220 OK, 2 pulados (venv local; inclui um teste com SQLite: nome exato × parcial, nome ambíguo = 409, Cliente de outra conta invisível).
---

### [2026-12-01] — MCP: fotos de câmera aparecem no ChatGPT (link temporário e quadro de fotos)

- **Problema**: pelo MCP, o ChatGPT não mostrava as fotos das câmeras (`ver_imagem_camera`, `test_equipamento_rtsp`). As fotos iam só como bloco de imagem do MCP, que o Claude mostra, mas o conector do ChatGPT descarta (a resposta chega vazia e ele diz que a ferramenta não devolveu nada; relatos no fórum da OpenAI).
- **Correção** (`server/api/mcp_server/imagens.py`, `servidor.py`): cada foto agora ganha um **link temporário** `GET /mcp/imagem/<token>` (token aleatório, sem login, vale 30 min, só na memória do processo, teto de 40 MB; vale com 1 worker uvicorn, como o resto) citado no texto da resposta, e as ferramentas de foto apontam para um **quadro de fotos** (recurso `ui://trilan/fotos-camera.html`, padrão MCP Apps e ChatGPT Apps: `_meta.ui.resourceUri` e `openai/outputTemplate`; CSP libera só o endereço da API) que desenha as fotos a partir de `structuredContent.imagens`. O servidor agora responde `resources/list` e `resources/read`. Quando o pedido vem do ChatGPT (User-Agent com `openai`), não manda o bloco de imagem (só link e quadro); para os outros apps continua mandando. O log do MCP passou a registrar o User-Agent, para conferir a detecção.
- **Testes**: `server/api/tests/test_mcp.py` (link, ChatGPT sem bloco de imagem, recurso do quadro); suíte da API: 211 OK (venv local).

---

### [2026-11-30] — Agente 1.1.75: agenda do backup diária, semanal ou mensal no Cliente, na Máquina e no Equipamento

- **Pedido do usuário**: o horário do backup era só da máquina/Cliente e sempre diário; alguns equipamentos fazem backup mensal e outros semanal. Queria a agenda também por equipamento, "de forma profissional", com diária, semanal (dia da semana + hora) e mensal (dia + hora).
- **Decisões (perguntadas antes)**: agenda nos três níveis, com herança Cliente -> Máquina -> Equipamento (equipamento começa em "Seguir a agenda da máquina"); frequência simples: semanal = um dia da semana, mensal = dia 1 a 28 (existe em todo mês); em cada horário o agente faz só os equipamentos agendados nele e os do mesmo horário saem no mesmo ZIP/e-mail; "Fazer backup agora" da máquina continua fazendo todos e cada equipamento ganhou "Fazer backup só deste".
- **Banco** (migração inline em `main.py`): `client_groups` e `clients` ganharam `agenda_frequencia` (`DIARIA` padrão), `agenda_dia_semana`, `agenda_dia_mes` (o horário continua em `backup_hour/backup_minute`); `clients.backup_equipamentos` (ids do backup pedido; NULL = todos); `nvrs.agenda` (JSON, NULL = segue a da máquina) e `nvrs.ultimo_backup_em`; `customer_backup_runs.agendado_para`.
- **Servidor**: `services/agenda.py` reescrito (montar/normalizar, herança, última/próxima ocorrência, equipamentos atrasados, máquinas esperadas num horário). `/agent/config` manda `id` e a `agenda` que vale para cada equipamento. Recuperação de backup perdido agora é **por equipamento** (cada um pela sua agenda; pede só os atrasados em `backup_equipamentos`; não dispara com backup em andamento; o filtro antigo "algum backup nas últimas 2 h" saiu, porque um backup parcial não cobre os outros equipamentos). O relatório grava `ultimo_backup_em` de cada equipamento. Rodadas agendadas do Cliente: uma por horário (`agendado_para`), esperando só as máquinas com equipamento naquele horário (antes um equipamento mensal em outro horário deixaria a rodada diária PARCIAL). Agente antigo (sem `agendado_para`): vale o último horário diário da máquina, como antes. Visão Geral "sem backup" por equipamento (lista os atrasados). Rota nova `POST /machines/{id}/equipamentos/{eq_id}/trigger-backup`. Alterar a agenda do Cliente/Máquina continua reiniciando o agente (os antigos só releem assim); a do equipamento não precisa.
- **Agente** (Windows e Mikrotik): `src/application/agenda.py` calcula o próximo horário e os equipamentos dele; `run_backup`/`executar_backup_tunel` aceitam `somente` (ids) e `agendado_para` (vai no relatório). O próximo horário é calculado depois do último executado (um horário que passou durante um backup demorado não é pulado); a trava de 60 s contra pedido duplicado não vale mais para o agendado. Config relida a cada 5 min. Pedido de backup que chega durante outro: descartado só se já foi atendido (antes todos eram descartados).
- **Painel**: componente `AgendaBackupCampos` (Diária/Semanal/Mensal, dia, horário e prévia dos próximos 3 backups) no Cliente, na Máquina (nova e edição) e no Equipamento ("Seguir a agenda da máquina/do cliente" ou "Agenda própria"); card do equipamento mostra a agenda (própria ou da máquina) e o último backup dele, com "Fazer backup só deste" no menu; listas e cabeçalhos mostram a agenda (`fmtAgenda`/`fmtAgendaCurta`).
- **Compatibilidade**: agentes < 1.1.75 ignoram os campos novos e seguem fazendo todos os equipamentos, todo dia, no horário da máquina; "Fazer backup só deste" faz a máquina inteira neles.
- **Testes**: `server/api/tests/test_agenda_equipamento.py` e `test_agenda_rotas.py` (rotas reais em SQLite: recuperação só do atrasado, uma vez; pedido de um equipamento; rodada por horário); suíte da API: 209 OK (venv local com FastAPI/Pydantic mais novos; o Docker não estava rodando). `agent/tests/test_agenda_backup.py`; suíte do agente: 413 OK. `npx tsc` e `npm run build` do painel OK.
- **Versão**: 1.1.75 (servidor, painel e agente).

---

### [2026-11-30] — Agente 1.1.74: sufixo alfanumérico do HikCentral era ignorado (backup ficava "antigo")

- **Relato do usuário**: cliente Gramado Termas Resort (`HIKC-GTR`) fez backup manual no HikCentral às 10:52 de hoje e também disparou pelo painel, mas o resultado veio `BACKUP_ANTIGO`. Log do agente: `Data do backup mais recente: 27/11/2026` (três dias antes), mesmo com a pasta `VSM_V2.6.0.0_BACKUP_20261130105241_0EADE` já em `D:\BACKUP HIKCENTRAL` (confirmado por print do Explorer).
- **Causa**: `PADRAO_HIKCENTRAL` (`agent/src/backup/file_manager/parsers.py`) só aceitava sufixo **numérico** depois da data (`_\d+`, ex.: `_42904`), herdado do único exemplo visto até então. O backup manual de hoje veio com sufixo hexadecimal (`_0EADE`), não bateu no regex (ancorado com `$`) e foi ignorado silenciosamente — o agente então comparava com a pasta de 27/11, que batia, e reportava `BACKUP_ANTIGO`.
- **Correção**: troca de `(?:_\d+)?` por `(?:_\w+)?`, aceitando qualquer sufixo alfanumérico depois da data.
- **Testes**: `agent/tests/test_hikcentral.py::test_sufixo_alfanumerico_tambem_vale` reproduz o caso (`..._20261130105241_0EADE`). Suíte do agente OK (único erro é `ModuleNotFoundError: requests`, ambiente sem a dependência, não relacionado).
- **Versão**: 1.1.74 (muda `agent/`); precisa de release, cadastro no painel e reinício dos agentes para o Gramado Termas Resort receber a correção.

---

### [2026-11-27] — Merge do ramo `helena` + agente 1.1.73

- **Entrou**: tipo novo **HIKCENTRAL** (backup do HikCentral Professional/VSM pela pasta `VSM_V<versão>_BACKUP_<AAAAMMDDHHMMSS>_<n>`, local, SMB ou SFTP, com teste de conexão e formulário no painel) e **novas tentativas do relatório e do ZIP** no fim do backup quando o pedido com certeza não chegou ao servidor (DNS, conexão recusada, tempo de conexão, 502/503), detalhados nas duas entradas abaixo.
- **Auditoria**: sem data com fuso, sem segredo (o `hikcentral` em usuário/senha é o marcador fixo de equipamento por pasta, como no Digifort), sem rota nova em `routers` (só `TIPOS_EQUIPAMENTO`), sem compose/nginx/models/requirements. Nada bloqueado. Conflito só no changelog (mantidos os dois lados).
- Versão 1.1.73 (inclui a 1.1.72, verificação de gravação com dias não verificados).

### [2026-11-27] — Novo tipo de equipamento HIKCENTRAL (backup do HikCentral pela pasta)

- **Pedido**: fazer o backup do HikCentral (VSM) como o do UNM2000, lendo direto da pasta (ex.: `D:\BACKUP HIKCENTRAL`), cujo conteúdo são pastas `VSM_V2.6.0.0_BACKUP_20261127123703_42904` (versão, data/hora `AAAAMMDDHHMMSS`, número).
- **Agente**: `HikCentralParser` (`file_manager/parsers.py`) acha a pasta mais recente pelo nome (também aceita arquivo compactado com o mesmo nome) em pasta local, SMB ou SFTP; a pasta é copiada inteira, com o nome original (reaproveita a cópia de diretório do Digifort). `parse_backup_date` entende a data de 14 dígitos. `processar_hikcentral` em `backup_job.py`, também no túnel do Mikrotik (`tunel.py`) e no teste de conexão. Mesmas regras de validade do UNM2000: backup do dia ou das últimas 24 h; senão `BACKUP_ANTIGO`.
- **API e painel**: `HIKCENTRAL` em `TIPOS_EQUIPAMENTO` e no e-mail; no painel, tipo na lista, ícone/cor e o campo "Pasta de backup do HikCentral" (com acesso remoto SMB no agente do Mikrotik).
- **Testes**: `agent/tests/test_hikcentral.py` (9 casos); suíte do agente: 379 OK.
- **Pendente**: versão do agente não subida (só vale com release e cadastro); deploy do painel/servidor pelo `server/deploy_producao.ps1`. Se o HikCentral gerar backups com menos frequência que a cada 24 h, a regra de data precisa de janela maior.

---

### [2026-11-26] — Relatório e ZIP do backup com novas tentativas quando o servidor não foi alcançado

- **Origem**: na Horizontes, o backup manual de 26/11 às 12:10 (6 equipamentos, todos OK) terminou às 12:16:49, mas o `POST /agent/backup/report` falhou com `NameResolutionError` (queda de DNS da máquina de menos de 1 minuto: às 12:20 tudo normal). O `run_backup` apagava `tmp_backup_work`/`tmp_backup_final` sem tentar de novo: a rodada inteira se perdeu, sem registro nem e-mail. As linhas `[VSOL] Nenhum cookie retornado pela OLT` que seguiam a cada 10 min são da coleta de status das ONUs (`vsol_status`), não do backup, e são normais (essa OLT não usa cookie).
- **Correção**: `agent/src/application/api_client.py` ganhou `_com_novas_tentativas_servidor`, usado por `post_report` e `upload_zip`: repete após 30 s, 1, 2 e 4 min (5 tentativas, ~7,5 min) **só** quando o pedido com certeza não chegou ao servidor (`_nao_chegou_ao_servidor`: DNS, conexão recusada, tempo de conexão esgotado) ou quando o proxy respondeu 502/503. Tempo de leitura esgotado, conexão caída no meio, 500/504 e 4xx não repetem: o servidor pode ter gravado o relatório, e repetir criaria backup duplicado e avançaria a fila do Cliente duas vezes. O `upload_zip` reabre o arquivo a cada tentativa. Vale para o Windows e para o túnel do Mikrotik (`tunel.py` usa o mesmo `post_report`); o `upload_zip_stream` não repete (o iterador não volta ao início).
- **Fora do escopo (decisão do usuário)**: guardar a rodada no disco para reenviar no ciclo seguinte. Exigiria mudar o servidor (id da rodada contra duplicata, hora original, não avançar a fila nem sobrescrever câmeras com dados velhos).
- **Folga**: as esperas ficam muito abaixo do `BACKUP_TRAVADO_MIN` (120 min) do servidor.
- **Testes**: `agent/tests/test_novas_tentativas_servidor.py` (7). Suíte do agente 370 OK.
- **Versão**: muda `agent/`; precisa de versão nova do agente no merge do dono.
### [2026-11-27] — Agente 1.1.72: dia cuja busca de gravação falha fica "não verificado", não "sem gravação"

- **Problema (relato do usuário)**: no NVR 03 da Horizontes (Hikvision DS-7616NI-K2, 192.168.5.4), PLACAS VISITANTES (canal 9) aparecia com gravação só em 25-27/11 e CASA ZANON (canal 10) só em 13-16/11 e "não verificado" hoje; no NVR as duas tinham os 15 dias gravados. Conferido por consulta direta ao NVR (ISAPI `ContentMgmt/search`, um dia por vez): os 15 dias com trechos nos dois canais.
- **Causa**: quando o NVR não respondia à busca de um dia (tempo esgotado ou erro; o DS-7616NI-K2 fica com 98% de RAM e trava o serviço web logo depois do download da configuração, e a verificação daquela rodada levou ~10 min em vez de ~3), o agente só tratava a falha do **dia de hoje** (`NAO_VERIFICADO` + nova verificação). Nos outros 14 dias a falha virava ░ ("não gravou") no mapa, sem aviso, e os dias gravados ficavam "—".
- **Correção** (`agent/src/nvr/factory.py`): cada busca que falha (qualquer dia dos 15, ou a dos dias gravados) é guardada; depois de 60 s o agente refaz **só essas buscas**, uma por vez, e repete mais uma vez após 120 s se ainda faltar alguma. O que continuar sem resposta vai no mapa como `?` e em `dias_nao_verificados` (nunca como ░). A nova verificação para depois de 2 câmeras seguidas sem nenhuma resposta (NVR fora do ar não prende o backup por horas). Teste ao vivo no NVR 03 com o código novo: as 14 câmeras iguais ao NVR (PLACAS VISITANTES e CASA ZANON com 15/15).
- **Painel** (`MiniCalendar.tsx`, `types.ts`): o dia `?` aparece cinza tracejado com "Não verificado (o NVR não respondeu à busca deste dia)", em vez do vermelho de "Falhou".
- **Testes**: `agent/tests/test_dias_nao_verificados.py` (dia antigo refeito, dia que nunca responde, hoje sem resposta, dias gravados refeitos, NVR mudo encerra a rodada). Suíte do agente: 389 OK.

### [2026-11-27] — Link público do dashboard ocupa a tela inteira

- **Pedido do usuário**: o link compartilhado do Dashboard por Cliente ficava limitado a 1600 px no centro, com margem dos lados; os componentes deviam ocupar a tela toda, para ficarem mais folgados e caberem mais.
- **Correção** (`server/dashboard/src/pages/Dashboards/PublicDashboardPage.tsx`): sem o limite de largura e com margem menor (14 px × 16 px). A grade continua com 24 colunas proporcionais, então os layouts salvos não mudam de posição: cada componente só fica mais largo nas telas grandes.

### [2026-11-27] — Dashboard por Cliente: "Câmeras e gravação" só com gravadores e câmeras, e câmera avulsa com status próprio

- **Problema (relato do usuário)**: na configuração do widget "Câmeras e gravação", o seletor listava todos os equipamentos da máquina (Mikrotik, OLT, câmeras avulsas...), e escolher uma câmera avulsa (tipo `CAMERA`) não mostrava nada. Causa: o seletor não tinha filtro de tipo, e o widget só exibe equipamentos com `last_recording_status`; a câmera avulsa não tem status próprio, porque quem a testa é o gravador/VMS da mesma máquina (Digifort/Defense/NVR), que a reporta na lista dele.
- **Correção**: o seletor lista só NVR, DIGIFORT, DEFENSE, MIXED e CAMERA (`registry.tsx`). No servidor (`construir_cameras`), tipos sem câmera são ignorados mesmo se já estiverem num layout salvo, e a câmera avulsa escolhida aparece sozinha com o status que o gravador da mesma máquina informa, casada pelo IP e, sem IP que case, pelo nome (`_status_camera_avulsa`; o IP não sai na resposta). Sem nenhum gravador que a informe, aparece "Ainda sem status" em vez de um quadro vazio. Sem filtro, as avulsas continuam só dentro do gravador (sem duplicar).
- **Testes**: `server/api/tests/test_dashboard_status_equipamentos.py` (Mikrotik ignorado, avulsa por IP, por nome e sem status). Suíte da API: 197 OK.

### [2026-11-27] — Dashboard por Cliente: OLT com gráficos de ONUs e de sinal e lista de ONUs com nome e sinal

- **Pedido do usuário**: no dash da OLT, mostrar as ONUs online e offline e a potência do sinal. Escolhas (perguntadas antes): gráfico de situação, gráfico de qualidade do sinal, lista das ONUs com problema e lista de todas as ONUs com nome e sinal; identificação por posição + nome **também no link público**; dentro do widget `status_olt` existente (não um widget novo); cor da OLT com a regra de sempre (vermelho com mais de 5% fora).
- **Servidor** (`server/api/services/dashboards/widgets.py`): `olt_publico` passa a devolver por OLT `qualidade` (bom acima de -25,5 dBm, atenção de -25,5 a -27, ruim a partir de -27, sem leitura; só das ONUs online, mesmos limites do agente) e `onus` (posição slot/PON/ONU, nome, estado, sinal em dBm e nível; nunca serial, MAC, IP nem tipo), com as ONUs com problema primeiro e no máximo 2048 por OLT. O sinal é o lido na OLT (UNM2000) ou na ONU (VSOL/Huawei). Config nova: `mostrar_graficos`, `mostrar_onus_problema` e `mostrar_todas_onus` (todas ligadas por padrão; com a lista completa desligada o servidor manda só as ONUs com problema, e com as duas desligadas não manda nenhuma).
- **Painel** (`server/dashboard/src/pages/Dashboards/widgets/StatusOltWidget.tsx`, `types.ts`, `registry.tsx`): por OLT, duas roscas (situação: online, sem energia, offline ou falha; sinal das ONUs online) com legenda e números; lista das ONUs com problema (15 primeiras e botão "mostrar mais"); botão "Ver todas as ONUs (N)" que abre a tabela posição, nome, situação e sinal.
- **Testes**: `server/api/tests/test_dashboard_status_equipamentos.py` (qualidade, ordem, preferência do sinal da OLT, serial/MAC/tipo fora da resposta, lista conforme a config). Sem mudança no agente.

### [2026-11-27] — Agente 1.1.71: foto da gravação insiste em outros trechos quando o NVR não entrega o vídeo

- **Problema**: NVR 02 do Horizontes (192.168.5.3, Hikvision), canal 24 "PORTAO CAMPO", câmera offline desde 27/11 09:19. O teste de imagem (modo referência) mostrou "Ao vivo: câmera sem vídeo. Gravação: Tempo esgotado ao ler o vídeo (25s)". Pelo log do agente, a busca achou gravação de hoje (05:51 e 03:45), mas o agente só tentava os 2 trechos mais recentes, 5 s antes do fim de cada um, com 25 s de espera: os dois estouraram o tempo e ele desistiu. O fim de um trecho de câmera que está caindo costuma ser justamente o pedaço que o NVR não entrega, e com codec inteligente (H.264+/H.265+) o quadro-chave pode demorar mais que os 5 s da janela (o ffmpeg usa `-skip_frame nokey` e fica esperando).
- **Correção** (`agent/src/camera/rtsp_client.py`): Hikvision e Intelbras usam a mesma rotina `_gravacao_recente`, que faz até 5 tentativas de 15 s em pontos diferentes (30 s antes do fim de cada trecho e, nos trechos longos, também no meio), seguindo para trechos e janelas de 6 h mais antigos quando os recentes não vêm, sempre dentro do prazo de 100 s. Cada leitura pede 20 s de vídeo em vez de 10. Trechos com menos de 3 s ficam de fora, e senha recusada para na hora. Quando todas as tentativas estouram o tempo, a mensagem diz que há gravação e quando é a mais recente ("o NVR tem gravação (a mais recente perto de 27/11 05:21), mas não entregou o vídeo em 5 tentativas (tempo esgotado)"), em vez de só "Tempo esgotado".
- **Testes**: `agent/tests/test_gravacao_recente.py` (novo); suíte do agente com 383 testes OK.

### [2026-11-26] — Painel: detalhe da máquina com a configuração primeiro

- **Pedido do usuário**: no detalhe da máquina, os cartões de Configuração da Máquina, Status do Agente e Saúde do Servidor voltam a aparecer logo abaixo do cabeçalho, antes de Equipamentos (corrige a ordem da entrada "detalhe da máquina com equipamentos primeiro", `ab163d1`).
- **Arquivo**: `server/dashboard/src/pages/Machines/MachineDetail/index.tsx`. Sem mudança no agente (versão continua 1.1.70).

### [2026-11-26] — Painel: acessibilidade (rótulos, foco, teclado, movimento) e carregamento mais rápido (Notificações e pacote dividido)

- **Problema** (revisão de experiência do painel, item 10): 112 rótulos sem ligação com o campo; áreas clicáveis que não eram botão nem link (fora do alcance do teclado); foco visível em uma regra só; 6 `transition: all`; telas levando 3 a 5 s; Notificações com mais de 4 s só no indicador. Medido em produção: `GET /notificacoes/cameras` levava ~32 s porque buscava as câmeras de cada equipamento uma a uma **com as fotos** (base64 de centenas de kB cada); o painel era um arquivo JavaScript único de 1,1 MB.
- **API**: `services/camera_offline.opcoes_cameras_sem_fotos()` (câmeras numa consulta só, sem as colunas de foto) usado em `GET /notificacoes/cameras` (com a máquina junto) e na verificação periódica de câmera offline (`services/notificacoes.py`), que fazia o mesmo a cada ciclo.
- **Painel**: telas carregadas sob demanda com `React.lazy` (o arquivo inicial caiu de 1,1 MB para ~310 kB; 98 kB comprimido) e a biblioteca de Excel (`xlsx`, ~430 kB) só baixa ao importar uma planilha; Notificações mostra a tela assim que o resto chega e as câmeras chegam à parte ("Carregando as câmeras...").
- **Acessibilidade**: `utils/rotulosCampos.ts` liga sozinho rótulo e campo quando o grupo tem um de cada (mesmo esquema do `tabelaCartoes.ts`; ligado em `main.tsx`, vale para login e modais); foco visível em tudo que se alcança pelo Tab; `utils/clicavel.ts` (`propsClicavel`) dá foco e Enter/Espaço às áreas clicáveis (cards da Visão Geral, rodadas do cliente, câmeras da Galeria) e os nomes nas listas de Clientes e Contas viraram links; `transition: all` trocado pelas propriedades que mudam (`--transicao-padrao`); `prefers-reduced-motion` desliga animações e transições. Os 6 números da Visão Geral cabem numa linha.
- **Conferido** com o painel local apontando para a API de produção: nenhum rótulo sem ligação em login, Visão Geral, Configurações, detalhe da máquina, Notificações, Contas e Clientes; Tab mostra o contorno em todos os elementos. Testes da API: 195 OK (2 skipped). Sem mudança no agente (versão continua 1.1.70).

### [2026-11-26] — Painel: celular com o essencial na primeira tela e filtros das listas no endereço da página

- **Problema** (revisão de experiência do painel, itens 8 e 9): no celular, a primeira tela da Visão Geral só tinha o aviso da conta, os botões e os números um embaixo do outro; em Backups e Auditoria os filtros ocupavam a tela inteira. Só a página Backups guardava os filtros na URL: não dava para mandar o link de uma lista filtrada nem voltar de um detalhe sem perder o filtro.
- **Celular**: os números da Visão Geral ficam em duas colunas, mais baixos e sem os enfeites; os botões Personalizar, Clientes e Máquinas somem (os dois últimos já estão no menu), então a lista de problemas aparece logo. Em Backups e Auditoria os filtros ficam atrás do botão "Filtros (n)", que mostra quantos estão ativos (componente novo `components/FiltrosRecolhiveis.tsx`).
- **Filtros na URL**: novo `utils/filtrosNaUrl.ts` (`lerFiltro` + `useFiltrosNaUrl`, grava com `replace` para não encher o histórico). Máquinas (`?cliente=`), Auditoria (`cliente`, `maquina`, `usuario`, `q`, `de`, `ate`) e Contas (`q`, `situacao`, `tipo`) leem e gravam os filtros; Backups já fazia desde a rodada da Visão Geral.
- **Conferido** com o painel local apontando para a API de produção: em 390 px, Visão Geral, Backups (`?status=PARTIAL` mostra "Filtros 1") e Auditoria; no computador, Auditoria e Contas abrem com os filtros da URL e Máquinas mantém o cliente escolhido depois de recarregar. Só painel (sem API nem agente; versão continua 1.1.70).

### [2026-11-26] — Painel: termos do dia a dia no lugar do jargão e Configurações enxuta

- **Problema** (revisão de experiência do painel, itens 6 e 7): textos com jargão ("API Key", "Client ID", "Mover de conta", "ping", "Teste RTSP", "Status RTSP", "Telemetria") e Configurações misturando tudo, com campos sem rótulo ligado, carregamento que travava no indicador se a API falhasse e o botão Salvar sempre ativo.
- **Termos**: "chave do agente" (nova máquina, troca de tipo de agente), "ID da máquina (vai no agent.conf)", "Transferir para outra conta", "contato" no lugar de "ping" (eventos do agente e avisos de backup/reinício), "teste de imagem"/"Imagem ao vivo" nas câmeras, "Saúde" (do gravador) no lugar de "Telemetria", "Latência" nas antenas. Corrigido também o aviso de troca para MikroTik, que ainda dizia que só UNM2000/Digifort faziam backup lá (desde a 1.1.60 todos os tipos fazem, sem gravar no roteador).
- **Configurações** (`pages/Settings.tsx`): seções nomeadas pelo que fazem (e-mail de envio dos relatórios, tempo de guarda dos backups, senha do administrador), rótulos ligados aos campos, erro de carregamento com "Tentar novamente", Salvar só ativo quando algo mudou (com aviso "Alterações não salvas"), envia só o que mudou e limpa os campos de senha depois de salvar. As versões do agente seguem na página própria.
- Só painel (sem API nem agente; versão continua 1.1.70).

### [2026-11-26] — Painel: detalhe da máquina com os equipamentos primeiro, ações perigosas em "Mais ações" e página própria para as versões do agente

- **Problema** (revisão de experiência do painel, itens 4 e 5): o detalhe da máquina abria com ID da máquina, prefixo da API Key e versão; os equipamentos ficavam recolhidos lá embaixo; "Rodar API Key" ficava ao lado de "Gerar Backup" e "Apagar Câmeras" (vermelho) ao lado de "Adicionar Câmera"; a lista de Máquinas tinha a lixeira colada ao "ver" em toda linha. Configurações tinha ~45 versões do agente na mesma página (6.340 px no computador).
- **Detalhe da máquina**: cabeçalho com conexão (online/offline) e último backup; "Fazer backup agora" (principal) e "Editar máquina" na fileira; "Reiniciar agente" e "Gerar nova chave do agente" (antes "Rodar API Key", com aviso do que acontece) em **Mais ações**. Equipamentos logo abaixo do cabeçalho, abertos com os grupos abertos; os cards de Configuração/Status/Saúde vêm depois; ID da máquina, chave e versão ficam em "Dados técnicos do agente" (recolhido). Card do equipamento: "Editar" visível; pausar e remover no menu "⋯". Câmeras: "Adicionar câmera" e "Testar todas" visíveis; importar planilha, baixar imagens e **apagar todas** no menu.
- **Lista de Máquinas**: sem a coluna "API Key" e o ID cortado; o último backup ganha o selo de status; "Excluir máquina" vai para o menu "⋯" da linha.
- **Versões do agente**: nova página `/versoes-agente` (menu Plataforma, só administrador da plataforma) com a versão oferecida (Windows e Mikrotik: a MAIOR versão ativa, como o servidor escolhe), as últimas 5 (botão "Mostrar todas"), editar/pausar/apagar no menu (pausar a versão em uso pede confirmação) e o cadastro manual recolhido. Configurações só aponta para ela.
- **Componente novo** `components/MenuAcoes.tsx`: menu acessível (Esc, setas, clique fora), ações perigosas em vermelho e separadas; lista em posição fixa para não ser cortada dentro de `.table-wrap`.
- **Conferido** nas telas (computador e celular) com o painel local apontando para a API de produção: menus abrem dentro da tela, inclusive na última linha da tabela. Só painel (sem API nem agente; versão continua 1.1.70).

### [2026-11-26] — Visão Geral: números do dia de Brasília com parciais, "sem backup desde o horário" e problemas primeiro

- **Problema** (revisão de experiência do painel, 26/11): o topo da Visão Geral contava "hoje" pelo dia UTC (às 21:00 de Brasília já virava o dia seguinte), não mostrava os PARCIAIS nem respeitava as máquinas liberadas ao usuário (`filtrar_maquinas`): mostrava "Backups OK hoje 16" enquanto a página Backups tinha 10 OK, 4 parciais e 1 erro. Máquina que não fez o backup (ex.: Georgina offline) não aparecia em lugar nenhum. Os cards seguiam a ordem de cadastro e tinham o Cliente como título (5 cards "Navarro").
- **API** (`GET /api/v1/stats`, `main.py`): "hoje" = meia-noite de Brasília em diante; novos campos `backups_partial`, `machines_online`, `dia_inicio` e `sem_backup` (máquinas ativas, com equipamento ativo, sem backup desde o último horário agendado, com 2 h de folga para a fila; horário do Cliente quando a máquina tem um, fuso da telemetria). Novo `services/agenda.py` com o cálculo do horário agendado e do fuso, que saiu de `routers/agent.py` (a recuperação de backup perdido importa de lá). `ultimo_horario_agendado` volta mais um dia quando o de ontem ainda está na folga (00:30 com agendamento às 23:00).
- **Painel**: os números viram botões (OK, Parciais e Erros abrem `/backups?status=...`; a página Backups lê e grava os filtros na URL: `cliente`, `maquina`, `status`, `de`, `ate`); número e lista "Sem backup desde o horário agendado" com atraso, último backup e comunicação; cards por gravidade (offline > sem backup > erro > parcial > saúde crítica > ok > desativada) com a opção "Minha ordem" (a do Personalizar), título = máquina e Cliente embaixo, aviso "Sem backup desde ..." no card, rodapé maior; modo **Lista** compacto. Preferência de ordem e modo no navegador (`trilan.overview.vista.v1`).
- **Arquivos**: `server/api/main.py`, `schemas.py` (`StatsResponse`, `MaquinaSemBackup`), `services/agenda.py`, `routers/agent.py`, `tests/test_agenda_sem_backup.py`; `server/dashboard/src/pages/Overview/{index.tsx,MachineHealthCard.tsx,gravidade.ts}`, `pages/Backups.tsx`, `api/{types.ts,client.ts}`, `index.css`. Testes da API: 195 OK (2 skipped). Sem mudança no agente (versão continua 1.1.70).

### [2026-11-26] — Agente 1.1.70: merge da Helena (OLT Huawei com sessão exclusiva e novas tentativas; backup de pasta aceita 24 h)

- **Versão**: 1.1.70 em `updater.py`, `installer.iss`, `server/dashboard/package.json` e `package-lock.json`, levando o merge do ramo `helena`. `requirements-linux.txt` intacto. Testes: suíte do agente 374 OK (1 skipped).
- **Entrou** (helenaoc-dotcom: `ac68026` e `701a75f`): ver as duas entradas abaixo, escritas pela Helena.

### [2026-11-26] — Agente 1.1.70: merge da Helena (OLT Huawei, backup de pasta) + logout limpo da OLT Huawei

- **Merge `helena`** (helenaoc-dotcom, 26/11: `ac68026` validador de data, `701a75f` sessões da OLT Huawei): ver as duas entradas abaixo, escritas pela Helena. **Auditoria**: só `agent/` e `docs/CHANGELOG.md` (11 arquivos, +370/−37); sem segredos, sem servidor/painel/compose/requirements; `tools/verificar_regras.py`: 0 erro, 0 aviso. Nada bloqueado. Conflito só no topo do changelog (as duas entradas mantidas).
- **Acrescentado no merge (logout limpo)**: a investigação do dono no mesmo dia chegou à mesma causa (sessões SSH da OLT Huawei esgotadas: Georgina falhou dia sim, dia não de 20 a 26/11; Recanto Real em 19 e 26/11) e viu um ponto que faltava: o backup (`huawei_active`), o backup do túnel (`huawei_texto`) e a coleta de status (`huawei_status`) terminavam com `ssh.close()` sem logout, o que pode deixar a sessão contando na OLT até o idle-timeout. Novo `huawei_sessao.sair_da_olt(shell)`: `return`, `quit` e `y` no "Are you sure to log out? (y/n)", sem nunca levantar erro, chamado antes do `close` nos três. Testes em `test_huawei_sessao.py` (`TestSairDaOlt`). Recomendação ao cliente continua: conferir `display users` e o `idle-timeout` das linhas VTY das duas OLTs.
- **Testes**: agente 376 OK. **Versão**: 1.1.70 em `updater.py`, `installer.iss`, `package.json` e `package-lock.json`. `requirements-linux.txt` intacto.

### [2026-11-26] — OLT Huawei: uma sessão SSH por vez, nova tentativa quando a OLT fecha o login e mensagem certa no backup

- **Corrige a entrada "Backup de pasta (UNM2000/Huawei/Digifort) aceita o arquivo das últimas 24 h"** (abaixo): Georgina e Recanto Real não usam a mesma OLT, e a senha do `root` não mudou.
- **Origem**: o backup das OLTs Huawei da Recanto Real e da Georgina (OLTs diferentes, com o mesmo IP `10.11.104.2` em redes distintas) falhou em 26/11 às 02:00 com "Usuario ou senha incorretos", e o "Testar conexão" da Recanto Real às 13:55 com "A OLT fechou a conexão durante o login". A coleta de status entrou nas duas às 13:56 com o mesmo `root`: a senha está certa. A OLT recusa sessões quando já há outra do usuário aberta (a coleta de status do agente abre SSH a cada 5 min; o backup das 02:00 e o teste caíam em cima dela). Desde 23/11 a coleta da Recanto Real já registrava esse EOF umas 5 vezes por dia.
- **Mensagem errada**: `huawei_active` tratava toda `paramiko.AuthenticationException` como senha incorreta, mas o EOF ("transport shut down or saw EOF") é a mesma exceção. Agora usa `explicar_erro_ssh`, como o teste de conexão.
- **Correção**: novo `agent/src/olt/huawei_sessao.py`. `sessao_exclusiva(ip)` é uma trava por IP: coleta de status, teste e backup (Windows e Mikrotik) esperam um ao outro, até 600 s (depois disso, `OltOcupada` com explicação própria). `conectar_com_novas_tentativas` repete o login, com 30 s de pausa, só quando a OLT fechou a conexão sem avaliar a senha: 3 vezes no backup, 2 na coleta e no teste. Senha recusada de verdade não é repetida, para não bloquear o usuário. `huawei_status.abrir_ssh_huawei` cria um cliente novo a cada tentativa. `sftp_origem.abrir_ssh` (Mikrotik) mantém o texto original do paramiko e separa "fechou a conexão durante o login" de "usuário/senha recusados".
- **Limite**: a trava vale dentro de um agente. Sessões de fora (outra máquina ou alguém do provedor logado como `root`) continuam podendo esgotar as sessões; a nova tentativa cobre a maior parte desses casos.
- **Testes**: `agent/tests/test_huawei_sessao.py` (11; os 2 do backup Windows pulam sem o `pyftpdlib` e passam com ele); `test_huawei_status.py` sem a pausa real. Suíte do agente 363 OK.
- **Versão**: muda `agent/`; precisa de versão nova do agente no merge do dono.

### [2026-11-26] — Backup de pasta (UNM2000/Huawei/Digifort) aceita o arquivo das últimas 24 h

- **Origem**: investigação das OLTs com falha em 26/11. O teste-mk-maquina (agenda 02:00) e um backup manual do Chiquinho (00:58) deram `BACKUP_ANTIGO` porque o UNM2000 só exporta às 03:00: depois da meia-noite o agente exigia o arquivo do dia novo e achava o de ontem, com menos de 24 h.
- **Correção**: `Validator.is_expected_date` (`agent/src/backup/file_manager/validators.py`) aceita o grupo do mesmo dia ou feito até `JANELA_BACKUP_RECENTE` (24 h) antes da hora do agente; mais velho continua `BACKUP_ANTIGO` (ex.: Hot Beach Resort, parado em 15/11). O log "Data esperada" passa a dizer "(ou backup das últimas 24 h)". Teste: `agent/tests/test_validador_data_backup.py`; suíte do agente 352 OK.
- **Painel (sem código)**: horário do cliente teste-mk de 02:00 para 04:00 (depois da exportação do UNM).
- **Achados sem correção no código** (dependem do cliente): Georgina e Recanto Real usam a mesma OLT Huawei `10.11.104.2` e as duas recusaram o login do `root` a partir de 26/11 02:00 (senha trocada ou usuário bloqueado); Hot Beach Resort sem exportação do UNM2000 desde 15/11; Server Defense Trilan com `STATUS_ACCESS_DENIED` para a conta `unm2000` em `\\192.168.91.6\emsback` (falta permissão de compartilhamento/NTFS).
- **Versão**: muda `agent/`; precisa de versão nova do agente no merge do dono.

### [2026-11-26] — Agente 1.1.69: NVR Hikvision com a configuração antes da verificação de gravação, nova verificação das câmeras e motivo do PARCIAL

### [2026-11-26] — Agente 1.1.68: merge da Helena (Digifort pela pasta de cada câmera, NVR Hikvision com novas tentativas)

- **Versão**: 1.1.68 em `updater.py`, `installer.iss`, `server/dashboard/package.json` e `package-lock.json`, levando o merge abaixo. `requirements-linux.txt` intacto. Testes: agente OK, API 188 aprovados, tipos do painel OK.

### [2026-11-26] — Merge `helena`: Digifort pela pasta de cada câmera e NVR Hikvision com novas tentativas

- **Entrou** (helenaoc-dotcom, 25-26/11: `e2a22ce` conserto NVR Horizontes, `9e417e7` e `f629db5` Digifort): ver a entrada abaixo, escrita pela Helena.
- **Auditoria**: 20 arquivos (agente, servidor, painel); sem data com fuso no servidor, sem segredos, sem rota nova (só o campo `pasta_gravacao` na resposta de câmeras, já dentro da rota com `ctx`), sem compose/nginx/models/migrações/requirements. `tools/verificar_regras.py`: 0 erro, 0 aviso. Atenção operacional: com o NVR Hikvision sem responder, as novas tentativas (3 × 60 s no status, no `.bin` e no `.xls`) somam até ~6 min ao backup daquele equipamento (dentro do limite de 2 h).
- **Conflito**: só no `PROJECT_SPEC.md` (a Helena registrou no changelog antigo, que foi movido para este arquivo em 26/11): a entrada dela veio para cá sem mudança de texto.

### [2026-11-26] — Digifort: pasta de gravação de cada câmera lida direto da planilha; NVR Hikvision com nova tentativa da configuração

- **Origem (Digifort)**: na CFTV 03 do Navarro, a câmera "4° ANDAR A FUNDO CORREDOR" aparecia sem gravação nenhuma, mas os arquivos existiam. O equipamento não tinha "Local de gravação", então o agente deduzia a gravação do ping (câmera offline = 15 dias sem gravar). O export do Digifort já traz a coluna "Diretório de gravação" com o caminho de cada câmera (`D:\17\`, `D:\18\`...).
- **Painel**: `pastaGravacaoDoCaminho` guarda o caminho completo quando a célula tem unidade ou é UNC (`D:\17`, sem a barra final); sem unidade, continua o último trecho. Saíram `raizComumCaminhos`/`raizGravacaoDaPlanilha` e o preenchimento automático do "Local de gravação" (Galeria e formulário): com câmeras em discos diferentes não há raiz comum, e no caso da CFTV 03 a raiz saía `D:`, que no Windows é a pasta atual do disco, não `D:\`. O formulário do Digifort mostra "Pastas de gravação: lidas da planilha (N de M)" no lugar do campo; o campo continua para planilha sem a coluna ou para completar as câmeras sem caminho.
- **Servidor**: `NVRCameraResponse` e `GET .../cameras` (VMS) devolvem `pasta_gravacao`; `NVRCameraConfigItem.pasta_gravacao` com `max_length=255` (tamanho da coluna); `com_nomes_da_galeria` mostra o caminho completo como está (só o nome da subpasta continua virando o nome da Galeria). Sem migração.
- **Agente**: `digifort_gravacoes.pastas_das_cameras` / `calcular_gravacoes_pastas` leem direto a pasta de cada câmera da Galeria com caminho completo; `_resumos_gravacao_digifort` junta essas pastas com as subpastas do "Local de gravação" (a mesma pasta entra uma vez só) e o vínculo volta à câmera pela chave igual ao texto da Galeria. `normalizar_raiz` corrige "D:" digitado no campo. Câmeras só com o nome da subpasta (importações antigas) seguem como antes.
- **Origem (NVR)**: o NVR 03 da Horizontes (Hikvision DS-7616NI-K2) ficou PARCIAL em 23 e 25/11: o serviço web travou no meio da verificação de gravação (canais 9 a 14 `NAO_VERIFICADO`) e a configuração não baixou. `factory.WORKERS_GRAVACAO_HIKVISION` passa de 10 para 4 buscas simultâneas; `downloader.com_novas_tentativas` (3 tentativas, 60 s de pausa) e `isapi_responde` envolvem o status ISAPI e os downloads do `.bin`/`.xls`, no Windows (`backup_job`) e no Mikrotik (`tunel_preparo`).
- **Testes**: agente 338 OK (novos: `test_novas_tentativas_nvr.py`, `TestPastaCompletaDaPlanilha` e `normalizar_raiz` em `test_digifort_gravacoes.py`); servidor `test_galeria_pasta_gravacao.py` + `test_planilha_vms.py` + `test_galeria_sync_defense.py` 28 OK; painel `tsc --noEmit` limpo. Não testado no navegador nem numa máquina Digifort real.
- **Versão**: muda `agent/`; precisa de versão nova do agente no merge do dono.

### [2026-11-26] — Organização de pastas, documentos e nomes (sem mudança de comportamento)

- **Changelog**: saiu da seção 16 do `PROJECT_SPEC.md` para `docs/CHANGELOG.md` (178 entradas, texto intacto); o spec caiu de 2.879 para 1.137 linhas e a seção 17 passou a apontar para o checklist do `CLAUDE.md`. Referências atualizadas no `CLAUDE.md` e nas skills (Claude e Gemini) que mandavam registrar "no changelog do PROJECT_SPEC". Título do spec: "Trilan Backups".
- **`docs/CONVENCOES.md`** (novo): glossário conceito × modelo × tabela × rota (Cliente = `Customer`/`client_groups`, Máquina = `Machine`/`clients`, Equipamento = `NVR`/`nvrs` de qualquer tipo, `X-Client-ID` = id da Máquina), convenções de nomes para código novo (português sem acento, sem renomear o que existe) e onde cada tipo de arquivo fica.
- **`legacy/` juntado a `archive/`**: `archive/fiberhome-zabbix/` (templates Zabbix, scripts FiberHome/UNM, protótipos `dash-kpi/` e `lista-onus/`, nomes sem espaço) e `archive/relatorios/2026-10-27-sincronizacao-onedrive.md`. Removidos o `Template OLT FH.rar` (cópia da pasta já extraída) e a cópia repetida de `fiberhome_onu_discovery_name.py`. A cópia que ficou tinha a senha do banco do UNM escrita no código (repositório público): passou a ler `UNM_DB_USER`/`UNM_DB_PASS`; **a senha continua no histórico do git e deve ser trocada no banco do UNM**.
- **`agent/ferramentas/`** (novo): `baixar_fotos_facial*.py`, `build_baixar_fotos.ps1` e `testar_olt_loop.py` saíram da raiz de `agent/` (que fica só com o produto e o build); `testar_olt_loop.py` acha o código e o `agent.conf` pelo próprio caminho.
- **Credenciais locais** (fora do git): os três `.md` da raiz com nomes inconsistentes foram para `.credenciais/` (`servidor-windows-hyperv.md`, `vm-linux-dokploy.md`, `dokploy-painel.md`), ignorada pelo `.gitignore`; `server/deploy_producao.ps1`, `CLAUDE.local.md` e a skill `conciliar-backups-onedrive` apontam para lá.
- **Outros**: `skills-lock.json` removido (era do `npx skills`, que o projeto não usa; a origem foi para o frontmatter da skill `find-skills`); `tools/README.md` reescrito (tinha dois títulos e não listava o `verificar_regras.py`); `archive/README.md` e `agent/ferramentas/README.md`; README da raiz e árvore da seção 3 do spec atualizados; pastas vazias soltas removidas (`mikrotik/`, `teste backup motorola/`, `agent/src/camera;C`).

### [2026-11-25] — Agente 1.1.67: Fase 1 da auditoria (CI, TLS do agente, API sem bloquear o laço, senha do admin com bcrypt)

- **CI (DOC-02)**: `.github/workflows/ci.yml` roda em push (`isaque`, `producao`, `integracao-equipamentos`, `helena`) e PR: regras da auditoria de merge (`tools/verificar_regras.py`: segredo, arquivo de credencial ou binário >5 MB nas linhas/arquivos adicionados reprovam; REGRA-001, REGRA-010, `verify=False` novo no agente e senha padrão em lugar novo geram aviso), pytest da API (Python 3.11, como a produção), unittest do agente (Windows, Python 3.14, como o build) e `npm ci` + `npm run build` do painel. Não faz deploy.
- **Testes da API**: `server/api/requirements-dev.txt` (pytest, httpx) e `tests/conftest.py` comum. A suíte ficou 100% verde pela primeira vez: as "8 falhas antigas" eram a chave Fernet de teste inválida (corrigida em 32 arquivos), 3 testes de `test_storage.py` ainda na estrutura de pastas abandonada em out/2026 (reescritos para `_sem_cliente/<NOME>_<UUID>`), um teste com data fixa que "venceu" em 18/11 (`test_dashboard_status_equipamentos`) e o nome curto 8.3 da pasta temporária no Windows (resolvido no conftest).
- **API-01**: `test_equipamento_rtsp`, `comandar_central_alarme` (`routers/equipamentos.py`) e as rotas do OAuth do MCP (`mcp_server/oauth.py`) não consultam mais o banco nem rodam bcrypt no laço de eventos (trabalho síncrono em `asyncio.to_thread`, como o ping; o OAuth continua async só para ler o corpo). Mesmo padrão que derrubou a API em 23/11. Testes: `tests/test_rotas_async_sem_bloquear.py`.
- **API-05**: senha do login legado (só senha) em bcrypt. `conferir_senha_admin` aceita o valor antigo em texto puro uma vez e o regrava como hash; sem valor gravado vale `ADMIN_PASSWORD`. `PUT /settings` trata `admin_password_hash` como senha nova (mín. 10 caracteres, grava hash, recusa valor com formato de hash) e o GET não a devolve; a tela de Configurações mostra o motivo da recusa. Testes: `tests/test_senha_admin.py`.
- **AGT-02**: `api_client` com `requests.Session` única e cabeçalhos num lugar só; as 15 chamadas ao servidor passam a validar o certificado. Plano B: falha de **verificação** do certificado liga o modo antigo (`verify=False`) até o processo reiniciar e manda um aviso `[TLS]` ao painel uma vez; outros erros de TLS sobem como antes; `http://` continua funcionando com aviso `[TLS]`. Antes de tornar a validação obrigatória, procurar `[TLS]` nos logs. Equipamentos da LAN (NVR, câmeras, OLT, PABX, Defense) continuam `verify=False`. O update-check do Windows já validava (agora explícito, sem plano B). `installer.iss` sugere `https://server.suportetrilan.com.br`. Testes: `tests/test_api_client_tls.py`.
- **AGT-09**: `agent/requirements.txt` com versões fixas (`==`, do venv validado); `pypiwin32` trocado por `pywin32==312` (só Windows).
- **AGT-10**: `build.ps1` para no primeiro erro (confere o código de saída de pip/PyInstaller/python), confere a versão nos três lugares, roda a suíte de testes antes do PyInstaller e não recria o venv; salvo em UTF-8 com BOM.
- **Versão**: 1.1.67 em `updater.py`, `installer.iss`, `server/dashboard/package.json` (e `package-lock.json`). `requirements-linux.txt` intacto.

### [2026-11-25] — Agente 1.1.66: Fase 0 da auditoria (OTA Linux com certificado, segredo fora do log, README, .gitignore)

- **Origem**: auditoria de organização, padronização e documentação de 25/11/2026 (relatório no claude.ai, IDs AGT/API/WEB/DOC). Esta rodada aplica a Fase 0, exceto a senha padrão de câmera no código (AGT-03/API-06), que o dono decidiu manter por ora.
- **AGT-01**: `updater_linux.verificar_e_instalar` deixou de usar `verify=False` no `update-check`. A resposta escolhe a URL e o SHA-256 do pacote executado no container; sem validar o certificado, quem interceptasse a conexão trocaria os dois. O agente Linux já exige `https://server.suportetrilan.com.br` (certificado público). Teste: `test_update_check_valida_o_certificado`.
- **AGT-12**: `backup/downloader.py` ganhou `sem_query()`: os logs de HTTP de erro e de exceção não levam mais a query da URL. A URL do backup Hikvision traz `secretkey=...&iv=...` (dá para recuperar a senha do ZIP) e as mensagens do `requests` repetem a URL, o que o `split('?')` antigo não cobria. Teste: `agent/tests/test_downloader_log.py`.
- **API-03**: `test_isolamento_contas.py` usa `pytest.skip` sem `TRILAN_TESTE_ISOLAMENTO=1` (antes fazia `return` e aparecia como aprovado sem verificar nada).
- **WEB-02**: `npm run build` do painel passa a ser `tsc --noEmit && vite build` (erro de tipo derruba o build em vez de ir para a produção); novo script `typecheck`.
- **DOC-04**: `.gitignore` versionado com padrões de segredo (`*.local.md`, `.env.*` exceto os exemplos, `*.pem`, `*.key`, `id_rsa*`, `acesso*.md`, `chave api*.md`, `.pytest_cache/`); antes só o `.git/info/exclude` local protegia as credenciais da raiz.
- **DOC-01**: `README.md` da raiz reescrito (estava corrompido e falava só do agente de setembro): arquitetura, pastas, ambiente local, testes, instalação do agente, ramos e deploy pelo `server/deploy_producao.ps1`.
- **DOC-09/10**: skill `especialista-dashboard` com a regra de deploy nova; cópia do Gemini de `criar-novo-agente` com a linha da planilha `.xlsx` (nunca grava usuário/senha).
- **Versão**: 1.1.66 em `updater.py`, `installer.iss` e `server/dashboard/package.json`. `requirements-linux.txt` intacto. Suíte do agente: 328 testes OK.

### [2026-11-25] — Merge helena: Defense (planilha manda no acesso dos canais de gravador) e usuário SSH padrão `trilan_backup`

- **Entrou** (commits `17ddfd8` e `d87cfb6` da Helena, 13 arquivos, +231/−21, só servidor e painel): `services/planilha_vms.py` (`gravadores_da_planilha` traz `usuario`/`senha` da linha do gravador; `casar_cameras_por_ip` compara nomes sem pontuação), `services/galeria_vms.py` (`cameras_do_relatorio_sem_par` cria o canal com o acesso do gravador; novo `credenciais_dos_gravadores`), `PUT /machines/{id}/equipamentos/{id}/planilha` (Defense: atualiza usuário e senha cifrada dos canais de gravador já na Galeria), painel (coluna de usuário na importação da planilha, campo Usuário SSH com padrão `trilan_backup` e aviso) e o script `server/dashboard/public/preparar_acesso_ssh.ps1`, mais testes novos em `test_planilha_vms.py` e `test_galeria_sync_defense.py`.
- **Auditoria**: sem data com fuso (a rota segue com `datetime.utcnow()`), sem segredos (só valores fictícios nos testes; o script pede a senha na hora e não grava), rota alterada continua com `ctx` (`get_contexto`) e `_get_machine_or_404` com a conta e o equipamento filtrado pela máquina; a senha é gravada com `encrypt`. Nenhum arquivo sensível (compose, nginx, `models.py`, migrações, `requirements*`, `build.ps1`, `installer.iss`, `.env*`), nenhum arquivo na raiz nem binário. Nada bloqueado.
- **Testes**: `server/api/tests` com as mesmas 8 falhas antigas de antes do merge (`test_storage*`, `test_dashboard_status_equipamentos`); os testes novos passam. Sem mudança em `agent/`: sem versão nova do agente, sem build, release ou cadastro; deploy de Backend e Frontend pelo `server/deploy_producao.ps1`.

### [2026-11-25] — Usuário SSH padrão "trilan_backup" e script de preparo da máquina do cliente

- **Problema**: no Defense da `teste-mk-maquina` (agente no MikroTik), o backup falhava com `Connection reset by peer` no SSH de 192.168.75.41. Teste direto mostrou que o OpenSSH for Windows 9.5 derruba a conexão já no pedido de login do usuário `Administrator` (antes da senha); `Administrador`, `SERVIDOR-DEFENSE` e até um usuário inexistente recebiam a lista de métodos normalmente. Em Windows em português a conta interna é `Administrador` (e vem desativada); com `SERVIDOR-DEFENSE` o backup passou. Não existe nome de administrador comum a todos os Windows.
- **Solução** (escolhida pelo usuário): conta padrão `trilan_backup`, criada por um script. `server/dashboard/public/preparar_acesso_ssh.ps1` (baixável no painel em `/preparar_acesso_ssh.ps1`, idempotente): instala e liga o OpenSSH Server, libera a porta 22, cria ou redefine a conta `trilan_backup` (senha digitada na hora, nunca gravada) e a põe no grupo Administradores achado pelo SID `S-1-5-32-544` (vale em qualquer idioma); mostra o IP e a impressão digital da chave SSH. No formulário do equipamento (seção de acesso remoto, só agente MikroTik) o campo de usuário SSH vem preenchido com `trilan_backup` (`USUARIO_SSH_PADRAO` em `MachineDetail/utils.ts`), editável, com o link do script e o aviso sobre `Administrator`. Cadastros existentes com usuário preenchido não mudam.
- **Testes**: `tsc --noEmit` limpo; sintaxe do script conferida pelo parser do PowerShell e a busca do grupo pelo SID ("Administradores" neste Windows). O script não foi executado numa máquina de cliente.

### [2026-11-25] — Defense: a planilha manda no que a Galeria pegou sozinha

- **Problema**: a Galeria do Defense recebe câmeras sozinha (IP e marca do relatório do agente, senha padrão `navarro@123`) e a planilha exportada do Defense (com usuário e senha de cada dispositivo) só atualizava o que casava por IP ou nome exato, ignorava a coluna de usuário (o painel mandava sempre `admin`) e deixava os canais de DVR/NVR criados pelo relatório com a senha padrão, embora a linha do gravador na planilha traga a senha real.
- **Regra** (escolhida pelo usuário): a planilha manda nos casos casados; nada é apagado (câmeras que a planilha não traz, como canais de DVR do relatório, ficam com as imagens).
- **Servidor**: `casar_cameras_por_ip` compara nomes sem pontuação, espaços e maiúsculas ("1 ANDAR- ACESSO" = "1 andar - acesso"), para a câmera criada sozinha ser atualizada em vez de duplicada. `gravadores_da_planilha` passa a trazer `usuario` e `senha` da linha do gravador (quando as colunas existem). `cameras_do_relatorio_sem_par` (Sincronizar da Máquina) cria o canal de gravador já com esse usuário e senha. Novo `credenciais_dos_gravadores`: ao guardar a planilha (`PUT /{id}/planilha`) de um DEFENSE, os canais de gravador que já estão na Galeria passam a usar o usuário e a senha da linha do gravador (o log de alterações informa quantos).
- **Painel**: `rowsToCameras` lê a coluna "Nome de usuário"/"Usuário"/"User" e o usuário vai em `username` na importação (Galeria e formulário do Digifort); sem a coluna segue `admin`. A coluna de usuário não é mais confundida com a de nome da câmera.
- **Testes**: `test_planilha_vms.py` e `test_galeria_sync_defense.py` (casos novos); `tsc --noEmit` do painel limpo. Não testado contra o servidor real nem com a planilha de verdade do Defense; versão do agente não alterada (mudança só em servidor e painel).

### [2026-11-25] — Produção passa a vir do ramo `producao` do repositório público (deploy pelo script)

- **Problema**: desde 24/11 à tarde nenhum deploy entrava: o GitHub App do Dokploy (`dokploy-2026-08-12-thuirh`, ligado a `projetoswmfa/trilan-backup-automation`) passou a responder "Bad credentials" e não existe mais no GitHub; o deploy do Frontend da 1.1.65 ficou "running" por 14 h e travou a fila. O backend seguiu com o código das 13:42 de 24/11 e o pool do banco esgotou de novo na madrugada (API fora do ar até o reinício do serviço às 09:21). Recriar o App exigiria o login da conta `projetoswmfa` (dono do repositório; o nosso acesso é de colaborador, sem admin).
- **Mudança**: Backend e Frontend no Dokploy passaram para a fonte Git `https://github.com/isaqueschaffer/backup-automation.git`, ramo `producao` (público, sem credencial; caminhos `/server/api` e `/server/dashboard` mantidos; o GitHub App continua configurado mas fora de uso). O ramo `producao` tem o ruleset `producao-somente-admin` (update/creation/deletion/non-fast-forward bloqueados, com passe livre só para o administrador do repositório): Helena e `projetoswmfa` têm escrita no repositório público mas não atualizam `producao`. Sem webhook (o `gh` não tem `admin:repo_hook`), então o deploy é disparado pelo novo `server/deploy_producao.ps1` (push `isaque` -> `producao`, `application.deploy` do Backend e depois do Frontend pela API do Dokploy, espera cada um; credenciais lidas do arquivo local fora do git). Regras atualizadas em `CLAUDE.md` (produção, checklist da versão, merge), `.agents/rules/git-deploy.md` (o Gemini não empurra em `producao` nem faz deploy), skills `gerenciar-containers` (Claude e Gemini) e seção 11 deste arquivo.
- **Também**: o primeiro build pelo novo caminho falhou no `apt` (`OpenPGP signature verification failed`) porque o relógio da VM estava 48 min atrasado (chrony sem `makestep` depois de a VM ficar pausada); corrigido com `chronyc makestep` (autorizado pelo usuário). A fila travada foi limpa com `application.cleanQueues` (`cancelDeployment` não existe no Dokploy self-hosted) e o serviço `dokploy` foi reiniciado a pedido do usuário.

### [2026-11-24] — Servidor: pool do banco esgotado (API fora do ar de 16:35 a ~17:30)

- **Problema**: às 16:35 a API parou de atender toda rota com banco, inclusive o login (`QueuePool limit of size 5 overflow 10 reached`, 2.811 erros até 17:21). No Postgres havia 15 conexões `idle in transaction` (10 s a 13 min) esperando o backend: sessões abertas que não voltavam ao pool. Pouco antes: `Falha ao fechar a rodada … can't subtract offset-naive and offset-aware datetimes` e `Falha geral ao verificar licenças da UNM2000`. O disco da VM lento (iowait 48–72%) piorava. Voltou com o redeploy (container novo, pool vazio).
- **Causas encontradas no código**: (1) colunas `timestamptz` em produção devolvem data com fuso, e o fechamento das rodadas (`backup_runs._is_due/_still_running/finish_queue_run`) e `verificar_agentes_offline` comparavam com `datetime.utcnow()`; (2) `verificar_notificacoes` seguia para as próximas etapas sem `rollback` depois de uma falha, com a sessão em erro; (3) a sessão ficava numa transação aberta durante esperas longas sem banco: SMTP (até ~100 s), upload do ZIP (minutos, túnel do Mikrotik) e montagem do ZIP do Cliente no disco lento; (4) no ping, ler `machine.id` depois do commit fazia um SELECT síncrono no laço de eventos.
- **Correção**: `services/datas.para_utc_naive` (REGRA-001) aplicada nessas comparações; `verificar_notificacoes` grava cada etapa e desfaz só a que falhar; `database.encerrar_transacao` grava e devolve a conexão antes do SMTP (`email_service`, `notificacoes`, `avisos_conta`), do upload (`routers/agent._preparar_upload`, comum aos dois endpoints de upload) e da montagem dos ZIPs (`backup_runs._montar_zip`, que também unifica as três montagens); `get_db` faz rollback em erro; `sincronizar_imagens_existentes` fecha a transação por lote; `machine.id` lido antes do commit no ping. Rede de segurança no engine (Postgres): `pool_timeout` 10 s, `pool_recycle` 1800 s e `idle_in_transaction_session_timeout` 120 s (o banco encerra a sessão esquecida), configuráveis por `DB_*` em `config.py`; SQLite (testes) só `pool_pre_ping`. Diagnóstico no início: o log avisa quais colunas são `timestamptz` (só leitura).
- **Testes**: `server/api/tests/test_pool_e_datas.py` (4 novos). Suíte: 162 OK; 8 falhas em `test_storage*`/`test_dashboard_status_equipamentos` já existiam antes da mudança (mesmas 8 com o código anterior, nesta máquina Windows).
- **Sem versão do agente** (só servidor). Trabalho iniciado por um subagente que foi interrompido; revisado e concluído na sessão principal.

### [2026-11-24] — Merge `helena` + Agente 1.1.65: backup restaurável dos NVR Motorola

- **Entrou** (commit `e1390a4` da Helena): `agent/src/nvr/motorola/backup.py` (exportação da configuração sem plugin, pelo protocolo binário da porta de serviço ou pelo WebSocket H5; entrada abaixo), integração em `backup_job.processar_nvr` (Windows) e `tunel_preparo.preparar_nvr` (Mikrotik, em memória), `sessionId` do `reqLogin` em `motorola/cameras.py`, testes `test_motorola_backup.py` e ajuste em `test_tunel_sftp.py`, docs (`DOCUMENTACAO_AGENTE.md`, `README_MIKROTIK.md`).
- **Auditoria**: só `agent/` e docs (9 arquivos, +736/−10); sem data com fuso, sem segredos (a senha só vai no login da porta de serviço do NVR e não aparece em log), sem rotas do servidor, compose, nginx, models ou requirements; sem dependência nova. Conflito apenas no changelog (mantidas as duas entradas). Nada bloqueado. Suíte do agente: 324 testes OK.
- **Versão**: 1.1.65 em `updater.py`, `installer.iss` e `server/dashboard/package.json` (a 1.1.64 foi publicada no GitHub mas não chegou a ser cadastrada no painel; a 1.1.65 a substitui). `requirements-linux.txt` intacto.

### [2026-11-24] — Backup restaurável da configuração dos NVR Motorola, sem plugin

- **Problema**: a exportação da configuração dos NVR Motorola (OEM TVT, NVMS-9000) só existia pela tela web com o plugin ActiveX no Internet Explorer; o agente só verificava gravações e o backup ficava `SEM_ARQUIVOS`.
- **Investigação**: com um relay TCP entre o plugin e o NVR, a captura mostrou que o plugin não cifra nada: o arquivo já sai cifrado do NVR e os bytes da rede são exatamente o arquivo salvo (SHA-256 igual). O plugin só faz login e transporte na porta de serviço.
- **Implementação** (`agent/src/nvr/motorola/backup.py`, Python puro, sem dependência nova): `exportConfig` (HTTP, com a configuração de rede) e então um de dois caminhos: (1) protocolo binário da porta de serviço (`queryUPnPCfg`, item SERVICE; 6036 por padrão), pacotes `1111` + tamanho: login (usuário/senha), info, abertura `EXPORT_CONFIG_FILE` (a resposta traz o tamanho), blocos de 4 KB com ACK, fim e fechamento; (2) modo H5 dos firmwares 1.4.x (plugin v5): WebSocket `/requestWebsocketConnection?sessionID=<sessionId do reqLogin>` com `/device/file/download/start|step|stop` (cliente WebSocket mínimo próprio, RFC 6455). O caminho é escolhido sem tentar login (o firmware H5 serve `js/lib/websocket.download.js`); se falhar por protocolo, o outro é tentado; os dois falhando, uma 2ª rodada após 10 s (o TD-3316B2-A1 fechou a conexão uma vez). Login HTTP recusado não insiste (evita bloquear o usuário). Prazo total de 300 s; tamanho conferido com o anunciado pelo NVR. `abrir_sessao_motorola` guarda o `sessionId` do `reqLogin` em `tvt_session_id`.
- **Integração**: `processar_nvr` (Windows) grava `CONFIG_MOTOROLA_<data>.bin`; `preparar_nvr` (túnel do Mikrotik) leva o arquivo em memória (`LIMITE_MEMORIA`). Status `OK`, ou `PARCIAL` se a exportação falhar. No túnel o container precisa alcançar também a porta de serviço do NVR.
- **Validação** (24/11/2026, 192.168.124.2 a .10): TD-3116B2 1.3.3 e TD-3316B2-A1 1.3.4 (plugin v2), TD-2008NS-HL 1.3.7 e TD-2116NS-HL 1.3.8 (plugin v3) pelo protocolo binário; TD-3316B2-A1 1.4.8 (plugin v5) pelo WebSocket. Arquivos de 88 a 169 KB em 3 a 7 s, todos com o mesmo cabeçalho de arquivo do NVR; o do .2 é idêntico ao exportado pelo plugin. Testes: `agent/tests/test_motorola_backup.py` (NVR falso local com os dois protocolos). Não testado: restaurar um desses arquivos (reinicia o NVR) e senha errada num NVR real.
- **Versão**: não alterada (entra na próxima). `requirements-linux.txt` intacto.

### [2026-11-24] — Merge `helena` + Agente 1.1.64: marca da câmera do Defense na captura noturna RTSP

- **Entrou** (commit `3775bc6` da Helena, pelo merge `808e2b4`): `agent/src/vms/defense.py` lê a marca do dispositivo na árvore do Defense pelo campo `protocol` (1 = Intelbras/Dahua, 2 = Hikvision, 99 = ONVIF, caso das Motorola MTI/DIH), com `manufacturer` de reserva, e grava `marca` em cada câmera de `extrair_cameras_defense_tree`. Nova `completar_marca_cameras_defense` preenche a marca das câmeras da Galeria sem marca (casa por IP; sem IP, pelo nome) antes da captura noturna (`captura_noite_vms.py`, só tipo DEFENSE; falha na API só registra aviso e a captura segue deduzindo pelo modelo). `rtsp_client.capturar_imagens_noite_vms` passa `marca` à tarefa RTSP. Testes em `test_defense_api.py` e `test_captura_noite_vms.py`.
- **Auditoria**: só `agent/` (5 arquivos, +144); sem data com fuso, sem segredos, sem rotas do servidor, compose, nginx, models ou requirements. Nada bloqueado. Suíte do agente: 307 testes OK.
- **Versão**: 1.1.64 em `updater.py`, `installer.iss` e `server/dashboard/package.json`. `requirements-linux.txt` intacto.

### [2026-11-23] — Agente 1.1.63: foto pela API HTTP da Hikvision quando o RTSP não entrega imagem

- **Problema**: no Digifort do CFTV 01 - Navarro, 12 câmeras de elevador (Hikvision DS-2CD1101-I, 2º ao 13º andar) nunca tiveram imagem ideal nem da noite: todos os caminhos RTSP (Hikvision, Intelbras, ONVIF, Grandstream), em TCP e UDP, davam "Tempo esgotado". Não era modelo (o 1º andar, que funciona, é o mesmo DS-2CD1101-I), caminho (seria 404) nem senha (seria 401; as credenciais vieram todas da mesma importação de 11/11). Com o `-timeout` de 5 s do ffmpeg, câmera muda daria erro em 5 s: estourar os 18 s indica que o RTSP troca dados mas não sai quadro (provável taxa de quadros baixa ou intervalo de quadro-chave longo, com `-skip_frame nokey`). O tempo esgotado descartava a saída do ffmpeg, e o diagnóstico ficava cego.
- **Correção** (`agent/src/camera/rtsp_client.py`): (1) o tempo esgotado do ffmpeg leva a última linha da saída dele (`[ffmpeg: ...]`, sem credenciais); (2) em câmera Hikvision/genérica, se o RTSP falhar sem 401, `test_rtsp_camera` pede a foto pela API HTTP (`/ISAPI/Streaming/channels/<ch>01/picture`, depois `/Streaming/channels/<ch>01/picture`), com autenticação digest e a mesma senha. Vale para ao vivo, referência e imagem da noite de VMS. 401/403 no HTTP para na hora (bloqueio de usuário); 401 no RTSP nem tenta o HTTP. Testes: `agent/tests/test_foto_hikvision.py`.
- **Versão**: 1.1.63 em `updater.py`, `installer.iss` e `server/dashboard/package.json`. `requirements-linux.txt` intacto.

### [2026-11-23] — Agente 1.1.62: câmeras do Defense no backup em túnel do MikroTik

- **Problema**: na máquina do MikroTik, o teste de conexão do Defense listava as 20 câmeras, mas a Galeria e a Gravação do equipamento ficavam vazias. O `preparar_defense` do túnel (`agent/src/backup/tunel_preparo.py`) só achava o arquivo de backup e mandava `cameras: None` no relatório; no Windows, `realizar_backup_defense` também monta o status das câmeras pela API.
- **Correção**: `preparar_defense` chama `_montar_status_cameras_defense` (mesma função do Windows: online e gravações pela API do Defense, nada gravado no roteador) e põe as câmeras no relatório em qualquer desfecho do arquivo (inclusive ERRO por falta de `pasta_origem`). Falha na API só deixa `cameras` vazio. A busca do arquivo virou `_preparar_arquivo_defense`, sem mudança. Teste: `agent/tests/test_tunel_defense_cameras.py`.
- **Versão**: 1.1.62 em `updater.py`, `installer.iss` e `server/dashboard/package.json`. `requirements-linux.txt` intacto. Vai junto a correção do ping da API (entrada abaixo).

### [2026-11-23] — API: ping do agente sem consulta síncrona no laço de eventos (impasse que derrubou a produção)

- **Incidente**: a VM 192.168.75.112 reiniciou às 02:35 UTC e o `dokploy-postgres` subiu sem IP na `dokploy-network` ("invalid IP"); o Dokploy reiniciava a cada 2 min ("Postgres not reachable") e `dokploy.suportetrilan.com.br` dava 502. Corrigido com `docker service update --force dokploy-postgres`. O push da 1.1.61 tinha se perdido nesse intervalo; o redeploy manual subiu um container novo do Backend que travou: as 15 conexões do pool (5 + 10) ficaram em "idle in transaction", toda requisição esperava 30 s e falhava (`QueuePool limit … reached`), e até um 404 demorava 25 s.
- **Causa**: `POST /agent/ping` é `async def`, mas fazia `commit`, `_read_request_flags` (5x no long-poll), `db.get` e a poda de logs direto no laço de eventos. Com o pool cheio, o laço parava 30 s esperando conexão; as conexões presas eram de outros pings, que pegaram a conexão na resolução das dependências (thread) e só a devolveriam quando o laço voltasse a rodar. Na subida de um container novo os 18 agentes chegam juntos e o impasse se instala.
- **Correção** (`server/api/routers/agent.py`): a parte síncrona do ping foi para `_iniciar_ping` e `_concluir_ping`, chamadas com `asyncio.to_thread`, assim como `db.close()` e `_read_request_flags`. O laço só faz a espera e aciona os `asyncio.Event` das tarefas RTSP/alarme. Teste: `server/api/tests/test_ping_sem_bloquear.py`.
- **Pendente**: os erros "can't compare offset-naive and offset-aware datetimes" em `services/notificacoes.py:228` (`verificar_agentes_offline`) e `services/backup_runs.py:266` (`_is_due`) aparecem no log (capturados, não derrubam a API), contrariando a REGRA-001; tratar à parte.

### [2026-11-23] — Agente 1.1.61: imagem da noite e de referência pela gravação em NVR Intelbras

- **Problema**: na Galeria do NVR Intelbras 192.168.75.6 (iNVD 3016), "Capturar imagem da noite" respondia "NVR não entregou o trecho gravado" em todas as câmeras. A captura pela gravação (modos `noite` e `referencia` da tarefa RTSP) só tinha playback Hikvision e Motorola; sem marca Motorola, caía no playback Hikvision (`/Streaming/tracks/<canal>01`) e o NVR Dahua respondia 404. Não era do túnel do MikroTik: o agente Windows faria o mesmo.
- **Correção** (`agent/src/camera/rtsp_client.py`, `agent/src/nvr/intelbras/recordings.py`): playback Dahua `rtsp://…:554/cam/playback?channel=N&subtype=0&starttime=AAAA_MM_DD_HH_MM_SS&endtime=…` (horário do relógio do NVR). Trechos pela busca `mediaFileFind.cgi` (`buscar_trechos_intelbras`: lista de (início, fim), `[]` sem gravação, `None` se a busca falhou). Noite: 02:00 limitado ao trecho, como no Hikvision; sem busca, horários fixos com tempo curto; desiste após `MAX_FALHAS_CAPTURA`. Referência: fim do trecho mais recente, em janelas de 6 h até `DIAS_BUSCA`.
- **Escolha da marca** (`_eh_intelbras`): "Intelbras"/"Dahua" na marca ou no modelo do equipamento decide; "Motorola"/"Hikvision" exclui; marca vazia sonda `magicBox.cgi?action=getDeviceType` uma vez por tarefa. Câmera direta (VMS) segue só ao vivo. "INTELBRAS" saiu de `_sem_playback` (antes um NVR com "Intelbras" no modelo recebia "captura pela gravação não suportada").
- **Testes**: `agent/tests/test_playback_intelbras.py` (8, com o CGI e o ffmpeg simulados). Não testado contra o NVR real antes da release.
- **Versão**: 1.1.61 em `updater.py`, `installer.iss` e `server/dashboard/package.json`. `requirements-linux.txt` intacto (a OTA do MikroTik aceita).

### [2026-11-19] — Agente 1.1.60: backup de todos os tipos no túnel do MikroTik (SFTP, memória, nada em disco)

- **Versão**: 1.1.60 em `updater.py`, `installer.iss` e `server/dashboard/package.json` (este estava em 1.1.59 e foi corrigido). Sem biblioteca nova (`requirements-linux.txt` intacto: paramiko 3.4 já traz SFTP).
- **Alarmes do Defense — correção revertida**: a 1.1.60 inicial (`33735f0`) trocou o token CSRF de `gerar_token_csrf()` para HMAC-SHA1. Conferido no Defense IA real (192.168.75.41:3001) em 19/11: SHA1 simples é aceito (login com senha errada → 401 "credenciais inválidas") e HMAC é recusado (403 "Token CSRF inválido"). Voltou o SHA1 simples (o teste `test_formato_do_pacote_csrf` já esperava isso); sem a reversão, a 1.1.60 quebraria status e armar/desarmar das centrais em todos os agentes.
- **Regra central**: o MikroTik é ponte; nenhum dado de backup é gravado no roteador, nem temporário (a 1.1.60 inicial gravava o NVR Intelbras em `data/tmp_nvr`; removido). Tudo passa por `backup/tunel.py` (ZIP AES em fluxo -> `PUT /agent/backup/upload-stream/{id}`). Origens do ZIP: SMB, **SFTP**, **memória** (configs pequenas, até `LIMITE_MEMORIA` = 64 MB; acima disso o equipamento vira ERRO com mensagem clara) e **fluxo HTTP** (PABX grande/sem Content-Length). Planilhas do NVR entram no ZIP global em `NVR/PLANILHA/` (mesmos nomes do Windows).
- **Origem SFTP** (`agent/src/backup/sftp_origem.py`): para UNM2000, Digifort e Defense o agente entra por SSH na máquina do cliente (OpenSSH Server do Windows ou Linux) e lê por SFTP em blocos; nada é criado no cliente (sem usuário novo, share ou porta 445). Somente leitura (`PastaSftp` só tem listar/stat/tamanho/abrir) e todo caminho é conferido contra a `pasta_origem` (`..` e fora da pasta são recusados); `D:UNM2000/emsback` vira `/D:/UNM2000/emsback`. A seleção do backup é a do Windows (`UNM2000Parser._find_backups_sftp`, mesmas regras de data esperada, completude e estabilidade; Digifort `DIGIFORT_DIR` pasta inteira).
- **Método**: `config_extra.acesso_remoto` = `sftp` | `smb`. Ausente = comportamento anterior (SMB provisionado por SSH), para não quebrar cadastros que já funcionam; o formulário novo grava `sftp` por padrão (cadastro antigo sem o campo aparece como `smb`). O agente Windows ignora o campo.
- **Segurança SSH**: fim do `AutoAddPolicy` nos caminhos do túnel. TOFU como o OpenSSH: a 1ª conexão grava a impressão digital em `/app/data/known_hosts_trilan` (e registra no log do painel), chave diferente depois = recusa "a chave SSH de <host> mudou" (status ERRO). `ssh_fingerprint` (SHA256:...) no cadastro prevalece e é exigida. Autenticação por senha ou por chave privada (`ssh_chave`, só em memória). Senha e chave nunca vão ao log. O provisionamento SMB por SSH (`smb_ssh_provisioner`) também passa a verificar a chave quando roda no Linux; no Windows segue como antes.
- **Servidor/painel**: `ssh_chave` entra em `SEGREDOS` (`services/segredos_config.py`): cifrada em `ssh_chave_enc`, o painel só recebe `ssh_chave_definida`, vazio mantém, só o agente recebe o texto (igual à `ssh_senha`). `validar_acesso_remoto` (criar e editar equipamento) valida `acesso_remoto`, chave privada, `ssh_fingerprint` e `ssh_porta`. `config_extra` é JSON: sem migração de banco. Formulário (`SmbConfigSection`, só com `agenteTipo === "MIKROTIK"`; UNM2000, Digifort e Defense): IP da máquina, método, usuário/senha/porta SSH, chave privada (textarea) e impressão digital. Corrigido: o payload do Defense não enviava os campos de acesso remoto.
- **Equipamentos de rede, tudo em memória**: NVR Intelbras (CGI) e Hikvision (`.bin` com secretkey da senha do ZIP + `.xls`), Motorola = SEM_ARQUIVOS, com `cameras` (status de gravação), `telemetria` e planilha como no Windows (planilha que falha não muda o status); PABX Issabel (memória se Content-Length <= limite, senão HTTP em fluxo); OLT VSOL (HTTP em memória, mantendo `_parece_config/_parece_html`); MIKROTIK (SSH no roteador-alvo, `/system backup save` + `/export`, SFTP em blocos, depois remove os dois arquivos do alvo; eles ficam transitoriamente na flash do alvo, inevitável porque o RouterOS só gera backup em arquivo); OLT Huawei: sem FTP efêmero (exigiria porta 21 e NAT no roteador), o agente lê `display current-configuration` por SSH (paginação tratada) e envia `current-configuration_<nome>_<data>.txt`: é a config em texto (restaurável colando no terminal), diferente do binário `backup configuration`/`backup data` do Windows. CAMERA e ANTENA seguem sem backup. Defense sem `pasta_origem` = ERRO ("configure a pasta de backup do Defense"; sem dump de banco).
- **Windows**: o agente Windows continua gravando em disco como antes (as funções ganharam variantes em memória: `baixar_configuracao_intelbras_memoria`, `baixar_bytes`, `realizar_backup_vsol(em_memoria=True)`, planilhas aceitam `BytesIO`).
- **Testes**: `agent/tests/test_tunel_sftp.py` (servidor SSH/SFTP real em 127.0.0.1: conversão de caminho, `..`/fora da pasta, TOFU, fingerprint, chave privada, leitura em blocos, ZIP com origens SFTP + memória + HTTP, nenhum arquivo criado fora do known_hosts, seleção UNM2000/Digifort, NVR, PABX, Huawei) e `server/api/tests/test_segredos_config.py`.
- **Arquivos**: agent/src/backup/{sftp_origem,tunel,tunel_preparo,downloader,smb_ssh_provisioner}.py, agent/src/backup/file_manager/{models,parsers,manager,validators}.py, agent/src/application/backup_job.py, agent/src/olt/{huawei_texto,vsol}.py, agent/src/pabx/issabel.py, agent/src/mikrotik/routeros.py, agent/src/nvr/*/planilha.py, agent/src/nvr/intelbras/backup.py, agent/README_MIKROTIK.md, server/api/services/segredos_config.py, server/api/routers/equipamentos.py, server/dashboard/src/{api/types.ts,pages/Machines/MachineDetail/utils.ts,.../components/EquipamentoFormModal.tsx}, server/dashboard/package.json.

### [2026-11-19] — Agente 1.1.59: compatibilização de comandos e script de provisionamento RouterOS

- **Versão**: bumped para 1.1.59 em `updater.py` (`CURRENT_VERSION`), `installer.iss` (`AppVersion`) e `server/dashboard/package.json`.
- **Conteúdo da versão**: incorpora script `agent/mikrotik/setup.rsc` para provisionamento no RouterOS e alinhamento do schema `PingResponse` (`alarme_task`).
- **Arquivos**: agent/src/application/updater.py, agent/installer.iss, server/dashboard/package.json, PROJECT_SPEC.md.

### [2026-11-19] — Merge do ramo `helena` — alarme_task no schema PingResponse

- **Schema da API (`server/api/schemas.py`)**: adicionado `alarme_task: Optional[dict] = None` ao schema `PingResponse`. O endpoint de ping (`routers/agent.py`) já retornava `alarme_task=comando["task"]` para despachar comandos de armar/desarmar central do DEFENSE (agente >= 1.1.50), e agora o campo está explicitamente declarado no modelo de resposta Pydantic.
- **Auditoria**: sem datas com fuso, sem segredos ou credenciais, sem impacto em regras de isolamento.
- **Sem alteração em código executável do agente ou painel**: nenhuma nova versão do agente foi gerada.
- **Arquivos**: server/api/schemas.py, PROJECT_SPEC.md.

### [2026-11-19] — Merge do ramo `helena` — script `setup.rsc` e provisionamento de rede/firewall no MikroTik

- **Provisionamento MikroTik (`agent/mikrotik/setup.rsc`)**: script idempotente para RouterOS v7 que provisiona as regras de firewall e encaminhamento necessárias quando o container do agente roda no próprio MikroTik:
  - Libera entrada SSH (TCP/22) vindo da bridge do container (`br-trilan`, sub-rede `172.30.250.0/30`) antes do primeiro drop da chain input (`TRILAN-SSH-ANTENAS`);
  - Inclui a sub-rede no `available-from` do serviço `/ip service ssh` se houver restrição configurada;
  - Libera encaminhamento (`forward`) da bridge para alcançar antenas e equipamentos em outras sub-redes (`TRILAN-FORWARD-CONTAINER`);
  - Aplica regra de NAT `masquerade` para a sub-rede do container alcançar a rede das antenas (`TRILAN-NAT-CONTAINER`).
- **Documentação (`agent/README_MIKROTIK.md`)**: adicionada seção detalhada "Regras de rede e firewall (SSH e Antenas)" instruindo a execução do script `/import setup.rsc`.
- **Auditoria**: sem datas com fuso, sem segredos ou credenciais, sem conflitos com regras do projeto.
- **Sem alteração em código executável do agente, servidor ou painel**: nenhuma nova versão do agente foi gerada.
- **Arquivos**: agent/mikrotik/setup.rsc (novo), agent/README_MIKROTIK.md, PROJECT_SPEC.md.

### [2026-11-18] — Painel: trocar "onde o agente roda" (Windows/MikroTik) de uma máquina já criada

**Problema:** o tipo do agente (`clients.agente_tipo`, WINDOWS | MIKROTIK) só era escolhido na criação da máquina; se o cliente trocasse (ex.: tirou o Windows e passou a usar o MikroTik, ou o contrário), era preciso criar outra máquina e perder o histórico. O backend já aceitava o campo no `PUT /api/v1/machines/{id}` (`MachineUpdate.agente_tipo`) e já o registrava nos Eventos do Agente ("onde o agente roda"), mas o modal "Editar Máquina" não mostrava o campo.
**Alteração (painel):** `EditMachineModal` ganha o seletor "Onde o agente roda" (mesmos textos da criação) e, quando o valor muda, um aviso do que fazer: instalar o agente no novo lugar com o mesmo Client ID/API Key da máquina (histórico preservado), revisar os equipamentos (IP de cada um; UNM2000/Digifort com o IP da máquina da pasta) e, no MikroTik, que só o backup em túnel de UNM2000/Digifort roda. `MachineDetail` envia `agente_tipo` no salvar.
**Testes:** `server/api/tests/test_agente_tipo_edicao.py` (novo, 3: troca nos dois sentidos com registro do evento, editar outro campo não muda o tipo, valor inválido recusado); `tsc` e build do painel OK.
**Arquivos:** server/dashboard/src/pages/Machines/MachineDetail/{index.tsx,components/EditMachineModal.tsx}, server/api/tests/test_agente_tipo_edicao.py (novo), PROJECT_SPEC.md.

### [2026-11-18] — Agente 1.1.58: Mikrotik como túnel (backup em fluxo, nada gravado no roteador), coletas e OTA que instala biblioteca nova

**Decisão:** o Mikrotik é **ponte** até o servidor: pouco processamento e nada gravado no roteador. Faz backup só **em túnel** (lê do cliente por SMB e envia ao servidor em fluxo, sem arquivo no roteador; decisão de 18/11, ver abaixo), não roda os webhooks Defense/Digifort (gravam CSV que só o relatório do backup lê) e a imagem da noite só sai quando pedida na Galeria (o ciclo automático da madrugada liga só com `TRILAN_NOITE_AUTOMATICA=true`).
**Problema:** o agente Linux não tinha as coletas do Windows; cada versão que mudava o `requirements-linux.txt` (a 1.1.57 trouxe `smbprotocol`) exigia gerar e trocar a imagem à mão. A imagem usava Python 3.11 e o build do Windows usa 3.14: o `smb_storage.py` da 1.1.57 não compilava no 3.11, e a OTA do Linux (que confere a sintaxe) recusaria o pacote. Faltava `ping`, e sem `TZ` o container rodava em UTC. O ffmpeg do Debian deixava a imagem com ~482 MB (o RB4011 tem ~479 MB livres).
**Alteração (agente):** `service_linux.py` ganha as rotinas do `service.py` que cabem numa ponte: presença das câmeras, status das OLTs, antenas, alarmes do Defense (coleta e `alarme_task` armar/desarmar, com `recursos_extra=("comando_alarme",)` no ping) e vigia de backup travado. `updater_linux.garantir_requisitos`: em vez de recusar qualquer mudança no `requirements-linux.txt`, confere cada linha com `importlib.metadata` + `packaging` e instala as que faltam com `pip install --user --only-binary=:all:` em `PYTHONUSERBASE=/app/data/pyuser` (o `service_linux.py` põe essa pasta no `sys.path` também em imagens antigas); só recusa se o pip falhar. `smb_storage.py` (linha 252) sem `\\` dentro de f-string (compatível com Python < 3.12). Windows: sem mudança de comportamento.
**Alteração (imagem, `Dockerfile.mikrotik`):** base `python:3.14-slim-trixie`; ffmpeg 7.1.1 compilado no build só com RTSP/RTP, H.264/H.265/MJPEG/MPEG-4 e saída JPEG (hash do código-fonte conferido); `iputils-ping`; `TZ=America/Sao_Paulo`; sem `mysqldump` (o túnel só lê pasta de rede); `smbprotocol` no `requirements-linux.txt` (backup em túnel); imagem sem o SMB: 193 MB instalada, 60 MB no `docker save`, captura ao vivo e referência OK no NVR Intelbras (~4 s por foto no emulador); `verificar_imagem.py` roda no fim do build e reprova a imagem se faltar programa, fuso, biblioteca ou se algum módulo não compilar/importar. Precisa de uma troca manual da imagem no RouterOS (ver `agent/README_MIKROTIK.md`).
**Backup em túnel (18/11):** o Mikrotik é ponte também no backup: `agent/src/backup/tunel.py` lê o backup do UNM2000/Digifort por SMB e o envia ao servidor **em fluxo**, sem arquivo temporário no roteador. Antes (e ainda no Windows) o `backup_job` copia para `tmp_backup_work`, faz o ZIP interno, o ZIP global com senha em `tmp_backup_final` e só então envia. Agora o ZIP global (AES, senha da máquina) e o `backup.zip` de cada equipamento são montados com `pyzipper`/`zipfile` num destino só-escrita (data descriptors), uma fila de ~2 MB faz a contrapressão e o corpo vai num `PUT` em pedaços; memória em poucos MB, qualquer tamanho. Estrutura do ZIP idêntica à do Windows. Conferência pelo tamanho lido contra o `stat` do cliente (não há cópia local para comparar hash); divergência = `CORROMPIDO`, o envio aborta, o servidor descarta o `.part` e o ZIP é refeito sem aquele equipamento. Compressão desligada por padrão (`TRILAN_TUNEL_COMPRESSAO=deflate` liga). Só UNM2000 e Digifort por pasta de rede; NVR, PABX, VSOL, Huawei, Mikrotik e Defense respondem `TIPO_NAO_SUPORTADO` (gravam em disco: ficam com o agente Windows); o status de gravação das câmeras do Digifort (lido dos arquivos copiados) não sai pelo túnel. `FileManager.process_equipment(..., somente_preparar=True)` (e `processar_olt`/`realizar_backup_olt`) reaproveita a busca, a validação e a espera de estabilidade e devolve `PRONTO` com os arquivos de origem em vez de copiar.
**Servidor (18/11):** `PUT /api/v1/agent/backup/upload-stream/{backup_id}` (corpo em pedaços, mesmas regras do upload comum; `save_zip_async_stream` grava em `.part` e só então substitui; o resto saiu para `_registrar_zip_recebido`, comum aos dois envios) e `POST /api/v1/agent/backup/{backup_id}/resultado` (corrige o status de um equipamento depois do relatório, que sai antes do envio com os prontos como OK provisório; recalcula `backup.status` e, se for o último backup, `machine.last_backup_status`). Sem mudança no envio do Windows, em rotas existentes ou em migrações.
**Testes (18/11):** agente `test_tunel_linux.py` (novo, 11: ZIP com senha confere conteúdo e não cria arquivo, tamanho divergente, falha do SMB, pasta recursiva, memória limitada com 40 MB, desistência do envio, refazer sem o equipamento, falha de rede); servidor `test_upload_tunel.py` (novo, 6). Verificado com HTTP de verdade (60 MB em pedaços, direto no uvicorn e também pelo `nginx.conf` do projeto): conteúdo idêntico, divergência não deixa arquivo. `verificar_imagem.py` ganhou um autoteste do túnel. Não validado ainda: backup real de um UNM2000 pelo Mikrotik e o caminho do Traefik/Dokploy em produção (corpo em pedaços; o limite de 200 MB do nginx vale igual ao envio comum).
**Testes:** `agent/tests/test_rotinas_linux.py` (novo, 6), `agent/tests/test_ota_linux.py` (regra nova de bibliotecas, 4).
**Arquivos:** agent/{service_linux.py,src/backup/tunel.py (novo),src/backup/file_manager/manager.py,src/olt/unm2000.py,src/application/{backup_job.py,api_client.py},tests/test_tunel_linux.py (novo),verificar_imagem.py (novo),Dockerfile.mikrotik,requirements-linux.txt,pacote_linux.py,README_MIKROTIK.md}, agent/src/application/{updater_linux.py,updater.py}, agent/src/backup/smb_storage.py, agent/tests/{test_rotinas_linux.py,test_ota_linux.py}, agent/installer.iss, server/dashboard/package.json, server/api/{routers/agent.py,services/storage_service.py,tests/test_upload_tunel.py (novo)}, PROJECT_SPEC.md.

### [2026-11-17] — Agente no MikroTik: captura RTSP, leitura de pastas por SSH/SMB e escolha "onde o agente roda"

- **Máquina**: nova coluna `clients.agente_tipo` (`WINDOWS` padrão | `MIKROTIK`, migração inline em `main.py`); `MachineCreate/Update/Response` ganham `agente_tipo`. Na criação da máquina o painel pergunta onde o agente roda; com `MIKROTIK`, o formulário de UNM2000/Digifort mostra o acesso remoto e exige o IP da máquina (`smb_host`).
- **Agente Linux** (`service_linux.py`, `rtsp_client.py`, `Dockerfile.mikrotik`): `rtsp_task` do ping e laço da imagem da noite (DIGIFORT/DEFENSE) agora rodam no Linux, sequenciais (`RTSP_LOCK`); ffmpeg do sistema no container, `-update 1` nas saídas.
- **Pastas remotas** (`smb_storage.py`, `smb_ssh_provisioner.py`): leitura por SMB; com `config_extra.ssh_usuario/ssh_senha/ssh_porta` o agente entra por SSH, cria o usuário somente leitura `trilan_leitura` e um share oculto por pasta, guarda a credencial em `data/smb_leitura.json` e recria sozinho se o acesso falhar (backup e teste de conexão). `ssh_senha` entra em `SEGREDOS` (Fernet).
- Breaking change: nenhum (campos opcionais; agentes antigos ignoram). Branch: `helena`.

### [2026-11-17] — Merge do ramo `helena` — agente 1.1.57 (SMB, Defense/ONVIF por canal, captura no Mikrotik, notificações por usuário)

- Reúne o que dependia de agente novo: **coleta de ANTENAS** (`_antena_loop`, leitura SSH do MikroTik, ping, marca detectada), **Defense**: gravadores DVR/NVR com `dispositivo` no relatório e captura **ONVIF com o canal** (`rtsp_client`, tarefa com `gravador`). Versão em `updater.py`, `installer.iss` e `package.json`.
- **Backup em pasta de rede (SMB)**: `agent/src/backup/smb_storage.py` (`smbprotocol`), usado pelo copiador, validadores, parsers e pelo teste de conexão; `smb_senha`/`smb_password` entram em `segredos_config.SEGREDOS` (cifrados no banco).
- **Agente Linux (Mikrotik)**: atende `rtsp_task` da Galeria (uma captura por vez, `RTSP_LOCK`) e roda a imagem da noite das câmeras Digifort/Defense (`noite_loop`); `rtsp_client._ffmpeg_exe()` usa o ffmpeg do sistema fora do Windows; `Dockerfile.mikrotik` instala `ffmpeg`. **Precisa de imagem nova do container** (ffmpeg e `smbprotocol` em `requirements-linux.txt`: a OTA do Linux recusa a versão até a troca). Teste local em ARMv7: ao vivo e referência OK; a imagem com o ffmpeg do Debian ocupa ~482 MB, acima do livre no RB4011 (~479 MB), a reduzir antes da troca.
- **Auditoria**: mostra o nome do usuário (`usuario_nome`, `UsuarioAuditoriaOpcao`); no merge, a busca dos nomes passou a filtrar pela conta (REGRA-010).
- No merge, as entradas 1.1.55 e 1.1.56 abaixo (que o ramo tinha sobrescrito) foram restauradas.

### [2026-11-16] — Notificações por e-mail escolhidas por usuário; botão "Ativar/Desativar todas" por máquina

- **Quem recebe** (`services/notificacoes.destinatarios_notificacao(db, conta, tipo, machine_id)`): o e-mail de contato da conta (sempre) + os usuários **ativos** da conta com `usuarios.notif_email` ligado, que aceitam o tipo (`usuarios.notif_tipos`: lista, `NULL` = todos) e enxergam a máquina (ADMIN vê todas; VISUALIZADOR/LEITURA sem máquinas marcadas veem todas; notificação personalizada não tem máquina). Antes saía sempre para o contato + todos os admins. Tipos: `LICENCA_UNM2000`, `CAMERA_OFFLINE`, `ALARME`, `ANTENA_OFFLINE`, `ONU_OFFLINE`, `SINAL_OPTICO`, `PERSONALIZADA` (`schemas.TIPOS_EMAIL_NOTIFICACAO`; `BACKUP_FALHOU` e `AGENTE_OFFLINE` só aparecem no painel). O aviso de vencimento da conta (`services/avisos_conta.destinatarios`) não mudou (contato + admins).
- **E-mail de backup continua separado**: usa só as listas `email_to` da máquina/cliente. Decisão: **não** incluir o admin automaticamente (mandaria um relatório por máquina/rodada a quem não pediu, e as listas podem ter contatos do cliente); o admin que quiser coloca o próprio e-mail na lista. Um opt-in "receber relatório de backup" por usuário fica como evolução possível.
- **Migração**: colunas `usuarios.notif_email BOOLEAN NOT NULL DEFAULT FALSE` e `usuarios.notif_tipos JSON`; na criação da coluna, os admins atuais ficam ligados (nada muda no primeiro dia) e os demais desligados. Usuário novo: ADMIN liga por padrão, os outros não.
- **API/painel**: `UsuarioCreate/Update/Response` ganham `notif_email` e `notif_tipos` (em `PUT`, `notif_tipos: null` = todos e ausente = não mexe; tipo inválido = 422). Tela Usuários: coluna "Notificações" e o campo `NotificacoesUsuarioCampo` (liga/desliga, "todos os tipos" ou só os marcados).
- **Notificações (painel)**: em cada máquina das seções Câmeras offline, OLTs e Alarmes, botão **Ativar todas / Desativar todas** (só os itens que mudam são enviados; some para somente leitura/visualizador).
- **Testes**: `server/api/tests/test_destinatarios_notificacao.py` (6). **Arquivos:** server/api/{models.py,main.py,schemas.py,routers/conta.py,services/notificacoes.py}, server/dashboard/src/{api/types.ts,api/contas.ts,pages/Contas/{UsuariosSection.tsx,NotificacoesUsuarioCampo.tsx},pages/Notificacoes/NotificacoesPage.tsx}.

### [2026-11-16] — Agente 1.1.56: log do agente do Mikrotik (Linux) no painel

**Problema:** o agente Linux (`service_linux.py`) só escrevia o log na saída do processo, dentro do Mikrotik; a teste-mk-maquina não tinha nenhum evento do agente no painel. Os pedidos de backup com `TRILAN_ENABLE_BACKUPS` desligado eram ignorados sem aviso visível (e o servidor dispara todo dia um backup de recuperação pelo das 02:00 que não rodou).
**Alteração:** `service_linux.py` instala o `log_remoto` logo após carregar a configuração e roda `logs_loop` (envio a cada 20 s, mesma rotina do Windows, log completo da 1.1.55); ao parar (reinício, OTA) faz um último envio. O aviso de backup desativado passa a dizer em português que o pedido foi ignorado. Sem mudança em `requirements-linux.txt` (a OTA do Linux aceita a versão). Agentes Windows: sem mudança de comportamento.
**Arquivos:** agent/service_linux.py, agent/tests/test_log_linux.py (novo), agent/src/application/updater.py, agent/installer.iss, server/dashboard/package.json, PROJECT_SPEC.md.

### [2026-11-16] — Agente 1.1.55: log completo do agente no painel

**Problema:** o agente só mandava ao servidor avisos, erros e marcos do backup; para saber o passo a passo (o que o backup fez antes de falhar, testes, OLT, alarmes) era preciso abrir o `servico.log` no cliente.
**Alteração (agente 1.1.55):** `log_remoto.ManipuladorLogRemoto` passa a enfileirar todas as linhas de INFO para cima; as INFO comuns vão com `detalhe: true`. `extra={"enviar_servidor": False}` (em `service.log(..., remoto=False)`) deixa a linha só no arquivo local: usado no ping de 15 em 15 s, que o servidor já registra. Fila local de 500 para 5.000 itens; deduplicação de 10 min e ocultação de segredos continuam valendo para todas as linhas.
**Servidor:** `LogAgenteItem.detalhe` (padrão `false`; agentes antigos seguem iguais). Linhas de detalhe gravadas como `agent_log_detalhe` e podadas à parte em `podar_logs` (7 dias, até 20.000 por máquina), sem contar no teto de 5.000 dos eventos principais. `GET /machines/{id}/logs` ganha `incluir_detalhe` (padrão `true`) e `limit` até 1.000.
**Painel:** Eventos do Agente ganham o filtro "Log completo" (marcado por padrão) e o rótulo cinza "Log" para essas linhas; "Ver mais" de 200 em 200 até 1.000.
**Arquivos:** agent/src/application/log_remoto.py, agent/service.py, agent/tests/test_log_remoto.py (novo), server/api/{schemas.py,routers/agent.py,routers/machines.py,services/agent_logs.py}, server/api/tests/test_log_completo_agente.py (novo), server/dashboard/src/api/client.ts, server/dashboard/src/pages/Machines/MachineDetail/{index.tsx,components/AgentLogs.tsx}, agent/src/application/updater.py, agent/installer.iss, server/dashboard/package.json, PROJECT_SPEC.md.

### [2026-11-13] — Merge do ramo `helena` (perfil Visualizador, isolamento por máquina e avisos de OLT)

**Incorporado:** `7595a31` (Notificações: seção "OLTs" com avisos de ONU offline e de sinal óptico crítico, tipos `ONU_OFFLINE`/`SINAL_OPTICO`) e `532fe4a` (perfil `VISUALIZADOR` e isolamento por máquina para Visualizador/Somente leitura, tabela `usuario_maquinas`). Detalhes nas entradas abaixo.
**Auditoria:** nenhuma data com fuso nas linhas adicionadas (REGRA-001 ok); nenhum segredo (só fixtures de teste); rotas novas/alteradas com `ctx` e `filtrar_por_conta`/`filtrar_maquinas`/`obter_maquina` (REGRA-010 ok, `GET/PUT /notificacoes/olts` filtrados pela conta); migração inline só acrescenta `nvrs.olt_notificar`/`nvrs.olt_alertas` (JSON anuláveis) e recria `ck_usuarios_papel` e `ck_notificacoes_tipo` de forma idempotente; `usuario_maquinas` nasce pelo `create_all`. Compose, nginx, `requirements*.txt`, `agent/`, `build.ps1` e `installer.iss` não foram tocados.
**Bloqueado:** nada. Conflito só no changelog, resolvido mantendo os dois lados.
**Versão:** nenhuma (o ramo não mexeu em `agent/`; só deploy do servidor e do painel).

### [2026-11-13] — Dashboard por Cliente: grade livre (posição x/y, 24 colunas), desfazer/refazer e rolagem do mouse corrigida

**Alteração:** a edição do Dashboard por Cliente deixa de ser uma lista em ordem (CSS grid de 12 colunas × 50 px) e passa a ser uma grade livre como a do Grafana.
- **Layout schema 3:** cada widget ganha `x`/`y`; a grade tem 24 colunas e linhas de 31 px. Cada linha já inclui o respiro entre cartões, então duas linhas novas equivalem a uma antiga. `services/dashboards/layout.py` migra o schema 2 ao validar: refaz o posicionamento automático do CSS grid antigo para achar x/y e dobra largura e altura, então a aparência fica igual. A migração também cobre uma aba aberta antes do deploy que salve no formato antigo. Ao validar, o servidor também limita `x`, põe no primeiro lugar livre o widget sem posição, desfaz sobreposições e sobe os widgets para não deixar buracos. Os tamanhos padrão dos tipos foram dobrados (`widgets.py` e `registry.tsx`); os mínimos ficaram com o mesmo número, então dá para deixar o widget com metade do tamanho mínimo de antes.
- **Editor** (`DashboardCanvas.tsx` + `gradeLayout.ts`): arrastar pelo cabeçalho inteiro para qualquer ponto da grade, com um contorno mostrando onde o widget vai cair. Os outros abrem espaço e sobem. Ao arrastar perto da borda da janela, a página rola. Alças nos quatro lados e nos quatro cantos; dois cliques na borda de cima ou de baixo ajustam a altura ao conteúdo. O redimensionamento não encolhe mais o widget sozinho ao soltar. Em telas de até 1000 px os widgets ficam empilhados na ordem de leitura, sem arrastar.
- **Desfazer/refazer** (`useDashboardDraft.ts`): até 100 passos, com botões na barra de edição e Ctrl+Z / Ctrl+Y (ou Ctrl+Shift+Z). Arrastar e redimensionar contam como um passo cada, gravado ao soltar.
- **Rolagem:** o corpo do widget tinha `overscroll-behavior: contain`, que prendia a roda do mouse no widget mesmo sem nada para rolar. Agora o widget rola só quando o conteúdo passa da caixa; sem rolagem, ou no fim dela, a página rola.
**Testes:** `server/api/tests/test_dashboard_grade.py` (migração do schema 2, lugar livre, sobreposição, limite de `x`, layout padrão).
**Breaking change:** não (os layouts salvos são migrados ao ler e ao salvar). **Requer:** deploy do servidor e do painel juntos; sem mudança no agente.

### [2026-11-13] — Dashboard por Cliente: widgets de antenas, OLT e centrais de alarme; skill `especialista-dashboard`

**Alteração:** três tipos de widget novos em `services/dashboards/widgets.py`, cada um com a sua lista branca e com nível de cor (`critico`/`atencao`/`ok`) calculado no servidor:
- `antenas` ("Antenas Wi-Fi", lê `antena_status`): "X/Y online" por equipamento e lista das antenas com o pior estado no topo. Vermelha quando está fora do ar ou com erro há mais de 10 min (mesmo limiar da notificação ANTENA_OFFLINE); amarela quando caiu há menos tempo ou está sem registro. A latência é opcional. O `resumo` ganha `antenas_total`/`antenas_online` (cartão "Antenas online" aparece só quando há antenas).
- `status_olt` ("OLTs e ONUs", lê `olt_status`): totais de ONUs por OLT (online, offline, falha, sem energia, sinal ruim), PONs com problema e licença da UNM2000. Vermelho com falha de leitura ou mais de 5% das ONUs fora; amarelo com qualquer ONU fora ou com sinal ruim. A licença fica amarela a 10 dias do vencimento e vermelha depois de vencida. Só contagens: nome de assinante, serial, MAC e IP das ONUs não saem.
- `alarmes_defense` ("Centrais de alarme", lê `last_alarm_status`): centrais com disparo (vermelho), desconectadas (amarelo) e partições. Desarmada é estado normal (cinza). **No link público o estado armada/desarmada não é enviado** (só disparo e desconexão): o `ContextoDados` ganhou `publico` (preenchido por `montar_dados(..., publico=True)` em `routers/public_dashboard.py`). As centrais de incêndio aparecem só pelo nome, porque o significado do `status` delas não foi confirmado.

Nos três, os dados com mais de 20 min (antenas e alarmes) ou 15 min (OLT) aparecem como "Sem atualização". `ids_referenciados` (`layout.py`) passa a cobrir a chave `equipamentos` dos três tipos, para manter o 422 de isolamento. Front: `AntenasWidget`, `StatusOltWidget`, `AlarmesDefenseWidget` e as peças comuns em `widgets/statusComum.tsx`. Testes em `server/api/tests/test_dashboard_status_equipamentos.py` (lista branca, níveis, filtro, link público, isolamento) e em `tools/teste_dashboards_e2e.py` (422 com equipamento de outro cliente). Nenhum histórico novo: os três tipos continuam guardando só o último status.
**Skill:** nova skill do Claude `especialista-dashboard` (`.claude/skills/`). Ela descobre o que um equipamento novo envia, pergunta ao usuário o que mostrar e mantém a tabela de cobertura por tipo. A `criar-novo-agente` passou a apontar para ela.

### [2026-11-13] — Merge do ramo `helena` (antenas Wi-Fi via MikroTik e galeria do Defense) — agente 1.1.54

**Incorporado:** `bd3b3bc` (galeria do Defense: "Sincronizar da máquina" passa a trazer as câmeras que o Defense lista e a Galeria não tem, a partir do relatório do agente; `cameras_do_relatorio_sem_par` em `services/galeria_vms.py`), `914fcc5` (merge de `integracao-equipamentos` em `helena`) e `727c770` (equipamento tipo ANTENA, entrada abaixo).
**Auditoria:** datas novas em `datetime.utcnow()` naive (REGRA-001 ok); nenhum segredo nas linhas adicionadas (só fixtures de teste); rota nova do painel (`GET .../antena-status`) com `ctx` via `_get_machine_or_404` e a do agente com `get_current_machine` (REGRA-010 ok); migração inline só acrescenta `nvrs.antena_status` e o tipo `ANTENA_OFFLINE` no `ck_notificacoes_tipo`; compose, nginx, `requirements*.txt`, `build.ps1` e `installer.iss` não foram tocados.
**Bloqueado:** nada. Conflito só no changelog, resolvido mantendo os dois lados.
**Versão:** agente 1.1.54 (o ramo mexeu em `agent/`; é a versão que leva o `_antena_loop` às máquinas).

### [2026-11-13] — Gravação do Digifort: verde acima de 10% e vermelho só sem nenhum registro (agente 1.1.53)

**Problema:** uma câmera aparecia como falha no sistema e tinha gravação no próprio Digifort. Em `segundos_por_dia`
(`agent/src/vms/digifort_gravacoes.py`), um trecho de um registro só (início == fim: quadro isolado, clipe curto de
movimento) somava 0 s, e o dia ficava vermelho mesmo com registro no índice.
**Correção:** `LIMIAR_GRAVOU` passou de `0.20` para `0.10` (acima de 10% = verde; acima de 0% até 10% = amarelo).
Vermelho continua sendo 0%, mas agora 0% quer dizer **nenhum registro no índice do dia**: um trecho de um registro só
conta `MINIMO_TRECHO_S = 1` s no seu dia (fica amarelo e conta como "gravou hoje", `COM_GRAVACAO`). O cache dos índices
guarda os trechos, não os segundos, então não precisa ser invalidado.
**Arquivos:** agent/src/vms/digifort_gravacoes.py, agent/tests/test_digifort_gravacoes.py,
server/dashboard/src/pages/Machines/MachineDetail/components/MiniCalendar.tsx (legenda), versão nos três lugares.
**Breaking Change:** Não. Nenhuma rota nem migração.

### [2026-11-13] — Recuperação de backup perdido passa a olhar o último horário agendado (e não só o de hoje)

**Problema:** os backups das 23:00 de 11/11 e 12/11 não existem para as 12 máquinas agendadas nesse horário. Nas duas noites o servidor estava fora do ar: em 11/11 o host Windows desligou sem shutdown limpo às 21:09; em 12/11 a VM ficou lenta a partir de ~22:40, foi pausada pelo Hyper-V às 02:43 por **disco C: do host cheio** (VHDX dinâmico e `.VMRS` no C:), desligada às 03:13 e só voltou às 08:41. O agente rodou no horário, não conseguiu `GET /agent/config` (timeout) e abortou sem ZIP nem registro. A recuperação no ping (`routers/agent.py`) comparava só com o horário agendado de **hoje**: depois da meia-noite as 23:00 "de hoje" ainda estavam no futuro, então a recuperação nunca disparava para agendamentos noturnos.
**Correção:** `_ultimo_horario_agendado(agora_local, hora, minuto)` devolve o último horário que já passou há mais de 30 min (o de hoje ou o de ontem). Há backup a recuperar quando `last_backup_at` (hora local) é anterior a esse horário, não houve backup nas últimas 2 h e não houve `ping_recovery` desde esse horário. Logo após o deploy, as máquinas sem backup desde a última janela recebem um backup de recuperação no próximo ping.
**Conciliação feita:** a sincronização com o OneDrive estava correta (VM `/opt/trilan/backups` e a pasta do OneDrive no servidor Windows idênticas por cliente). Procedimento e comandos na skill `.claude/skills/conciliar-backups-onedrive` (só do Claude).
**Arquivos:** server/api/routers/agent.py, server/api/tests/test_recuperacao_backup.py, .claude/skills/conciliar-backups-onedrive/SKILL.md, CLAUDE.md, PROJECT_SPEC.md
**Breaking Change:** Não. **Requer:** só o deploy do servidor (sem versão nova do agente).
### [2026-11-13] — Isolamento por máquina para Visualizador e Somente leitura (editado pelo admin)

- **Regra** (decisões do usuário): o admin da conta escolhe, na edição do usuário, quais máquinas um **VISUALIZADOR** ou **LEITURA** vê. **Nenhuma marcada = todas** (os usuários atuais não mudam). O **ADMIN sempre vê todas** (a lista dele fica vazia). Escolha por máquina, agrupada por Cliente, com "marcar todas do cliente"; máquina nova não entra sozinha.
- **Banco**: tabela nova `usuario_maquinas` (`usuario_id` → usuarios ON DELETE CASCADE, `machine_id` → clients ON DELETE CASCADE, PK nos dois; criada pelo `create_all`). Model `UsuarioMaquina` e `Usuario.maquinas` (lista de ids).
- **Contexto** (`auth.py`): `Contexto.maquinas_permitidas` (frozenset; None = todas), lido a cada requisição (mudança do admin vale na hora, sem novo login).
- **Onde vale** (`services/escopo.py`): `obter_maquina` devolve 404 para máquina fora da lista (cobre detalhe da máquina, equipamentos, Galeria, logs, testes); `obter_cliente` 404 para cliente sem nenhuma máquina liberada; `filtrar_maquinas` nas listas de máquinas, backups (também detalhe/download/reenvio de backup) e nas listas da tela de Notificações (câmeras, alarmes, OLTs); a lista de alertas mostra só os das máquinas liberadas e os que não são de máquina (personalizadas). Clientes: a lista e o detalhe mostram só as máquinas liberadas (totais e saúde contam só elas). **O que junta o cliente inteiro exige todas as máquinas dele** (`exigir_cliente_inteiro`): ZIP do cliente e ZIP de rodada (403), dashboard do cliente (403); a lista de rodadas volta vazia.
- **Regra para rota nova** (extensão da REGRA-010): buscar máquina por `obter_maquina` e filtrar listas com `filtrar_maquinas(consulta, <coluna machine_id>, ctx)` além do `filtrar_por_conta`; dado que junta várias máquinas de um cliente passa por `exigir_cliente_inteiro`.
- **API**: `UsuarioCreate`/`UsuarioUpdate` aceitam `maquinas` (lista de ids da conta; outra conta = 400; `[]` = todas; ausente no update = não muda); `UsuarioResponse.maquinas`.
- **Painel**: tela de usuários com a coluna "Máquinas" ("Todas" ou "N máquina(s)") e, para Visualizador/Somente leitura, o campo "Máquinas que o usuário vê" (`pages/Contas/MaquinasUsuarioCampo.tsx`: "Todas as máquinas da conta" ou "Só as máquinas marcadas", agrupadas por cliente).
- **Testes**: `server/api/tests/test_isolamento_maquina.py` (6). Teste real no local: Visualizador limitado a "Teste PABX" vê 1 de 6 máquinas, outra máquina e os equipamentos dela 404, backups só da liberada, cliente "Central" com 1 de 3 máquinas, ZIP do cliente 403, rodadas vazias, cliente "Segunda" 404, 1 de 6 alertas; máquina de outra conta recusada (400). Usuário de teste voltou a "todas" e foi desativado. Sem mudança no agente.
- **Arquivos:** server/api/{models.py,auth.py,schemas.py,services/escopo.py,routers/{conta.py,machines.py,backups.py,customers.py,dashboards.py,notificacoes.py},tests/test_isolamento_maquina.py}, server/dashboard/src/{api/{types.ts,contas.ts},pages/Contas/{UsuariosSection.tsx,MaquinasUsuarioCampo.tsx}}, PROJECT_SPEC.md.

### [2026-11-13] — Perfil de usuário VISUALIZADOR (vê tudo e roda testes, não altera nada)

- **Papéis**: `usuarios.papel` passa a aceitar `VISUALIZADOR` (além de SUPER_ADMIN, ADMIN e LEITURA); `ck_usuarios_papel` recriado na migração inline. Criado e editado na tela de usuários da conta ("Visualizador (vê e testa, não altera)").
- **O que pode**: tudo que o LEITURA vê, mais os **testes**: "Testar conexão" de qualquer equipamento (o "Atualizar" do modal de ONUs usa o mesmo teste) e, na Galeria, o novo **"Testar ao vivo"**, que pede um quadro ao vivo da câmera e só mostra na tela (**nada é salvo**: nem referência, nem noite, nem a câmera recuperada do relatório do agente).
- **O que não pode** (decisões do usuário): capturar/salvar referência ou imagem da noite (a da noite só se vê), disparar backup manual (só admin), armar/desarmar centrais de alarme (só vê o status), cadastrar/editar/pausar/remover qualquer coisa, ligar avisos de notificação, ver a Auditoria.
- **Como é aplicado** (`auth.py`): o VISUALIZADOR é `somente_leitura` (o `_bloquear_escrita` barra POST/PUT/DELETE como no LEITURA). Nova dependência **`get_contexto_teste`**, usada só nas rotas de teste (`POST .../test-rtsp` e `POST .../testar-conexao`), deixa passar quem tem `Contexto.pode_testar` (todos menos LEITURA; ninguém com a conta vencida/suspensa). No `test-rtsp`, o VISUALIZADOR só pode `modo=ao_vivo` (403 nos outros). Rota nova de escrita continua bloqueada por padrão: só entra na lista de teste quem usar `get_contexto_teste`. `/auth/me` devolve `pode_testar` (painel: hook `usePodeTestar()`).
- **Auditoria**: os testes passam a ser registrados para qualquer usuário ("testou a conexão do equipamento X", "testou a captura ao vivo da câmera Y do equipamento X (sem salvar)").
- **Painel**: faixa própria ("Seu acesso é de visualizador..."); Auditoria escondida (como no LEITURA); na Galeria, os botões de importar/limpar planilha, sincronizar, editar RTSP, capturas em lote, capturar/enviar referência e capturar noite somem para LEITURA e VISUALIZADOR; o botão "Testar" do card e o "Atualizar" das ONUs aparecem para quem pode testar.
- **Testes**: `server/api/tests/test_visualizador.py` (6). Teste real no servidor local: usuário VISUALIZADOR criado, `testar-conexao` 200, editar equipamento/capturar noite/referência/backup manual/Auditoria 403, teste registrado na Auditoria; usuário de teste desativado (não há rota para apagar usuário). Sem mudança no agente.
- **Arquivos:** server/api/{auth.py,models.py,main.py,schemas.py,services/contas.py,routers/{auth_router.py,conta.py,auditoria.py,equipamentos.py},tests/test_visualizador.py}, server/dashboard/src/{App.tsx,api/{types.ts,contas.ts},contexts/AuthContext.tsx,components/{Sidebar.tsx,AvisoConta.tsx},pages/Contas/{contaUi.tsx,UsuariosSection.tsx},pages/Machines/MachineDetail/{index.tsx,components/{EqCard.tsx,NVRCamerasGalleryModal.tsx,OltStatusModal.tsx}}}, PROJECT_SPEC.md.

### [2026-11-13] — Notificações: seção "OLTs" com aviso de ONU offline e de sinal óptico crítico

- **Tela** (Notificações): nova seção **OLTs**, no mesmo formato das de câmeras e alarmes (máquina → OLT → opções). Em cada OLT, dois avisos independentes, ligados/desligados separadamente: **ONU offline** (sem energia, fibra desconectada ou offline) e **Sinal óptico crítico** (ONU online com qualidade `RUIM`, -27 dBm ou pior, a mesma classificação do modal de ONUs). Mostra o que está acontecendo agora (contagem por causa) e quando foi a última leitura. Começam desativados (opt-in); perfil LEITURA só vê.
- **Regra** (`services/notificacoes.verificar_olt_equipamento`, chamada ao receber o status da OLT e no ciclo de 10 min): a ONU entra no aviso depois de **10 min** no problema (`LIMIAR_OLT_MIN`; o momento em que entrou fica em `nvrs.olt_alertas`). **Um alerta por OLT** (`referencia` = nome da OLT), com a contagem por causa e a lista das ONUs (até 15, depois "+N outras"); fecha sozinho quando nenhuma ONU está mais no problema. **E-mail** quando o alerta abre e quando entram ONUs ainda não avisadas (não repete todo dia); se o envio falhar, tenta na leitura seguinte; ONU que volta e cai de novo é avisada de novo. OLT que não respondeu na leitura mantém o alerta e as contagens como estavam; status com mais de 20 min não abre nem fecha nada. Desligar o aviso fecha o alerta aberto.
- **Tipos novos** `ONU_OFFLINE` e `SINAL_OPTICO` em `notificacoes.tipo` (`ck_notificacoes_tipo` recriado na migração). **Colunas** `nvrs.olt_notificar` e `nvrs.olt_alertas` (migração inline). **API**: `GET /api/v1/notificacoes/olts` e `PUT /api/v1/notificacoes/olts/{nvr_id}` (`{onu_offline?, sinal_critico?}`, admin da conta), filtradas pela conta (REGRA-010).
- **Sem versão nova do agente**: usa o `olt_status` que UNM2000, Huawei e VSOL já enviam (`estado` e `qualidade` de cada ONU).
- **Testes**: `server/api/tests/test_olt_notificacao.py` (7). **Arquivos:** server/api/{models.py,main.py,schemas.py,routers/{agent.py,notificacoes.py},services/notificacoes.py,tests/test_olt_notificacao.py}, server/dashboard/src/{api/{types.ts,client.ts},utils/notificacoes.ts,pages/Notificacoes/NotificacoesPage.tsx}, PROJECT_SPEC.md.

### [2026-11-13] — Equipamento tipo ANTENA: status das antenas Wi-Fi (Ruijie etc.) lido pelo MikroTik

- **Motivo**: acompanhar antenas sem depender da API da Ruijie (o `appid`/`secret` só sai por pedido à Ruijie). O agente entra por SSH no MikroTik da rede e vê as antenas pelo ponto de vista dele. Testado no MikroTik da sede (RouterOS 7.25): a antena Ruijie `9C:2B:A6:71:6A:CF` aparece com o MAC `...6A:D0` (+1), IP 192.168.75.123, sem LLDP: só DHCP, ARP e tabela da bridge a enxergam.
- **Cadastro** (`nvrs.tipo = 'ANTENA'`): `ip`/`username`/`password` são o acesso SSH ao MikroTik (senha criptografada como nos outros; recomendado usuário só de leitura, `policy=ssh,read,test`); `config_extra`: `porta_ssh` (22), `prefixos_mac` (OUI da busca automática, ex.: `9C:2B:A6, 54:16:51`) e `antenas` (`[{nome, mac, ip?, marca?, notificar}]`, até 200; `marca` com até 40 caracteres, opcional). `services/antenas.normalizar_config` valida e normaliza no POST/PUT (MAC em `AA:BB:CC:DD:EE:FF`, sem repetição; erro vira 400 com a mensagem).
- **MAC com tolerância**: a antena é cadastrada por um MAC e vale qualquer MAC do **mesmo fabricante (3 primeiros bytes) a até 32 endereços de diferença** (`TOLERANCIA_MAC`), porque porta e rádios têm MACs consecutivos. O painel recusa cadastrar um MAC já coberto por outra antena.
- **Agente** (`src/mikrotik/antenas.py`, `src/application/status_antena.py`; laço `_antena_loop` no `service.py`, a cada 3 min, `INTERVALO_ANTENA_S`): lê `/ip neighbor`, `/ip arp`, `/ip dhcp-server lease` e `/interface bridge host` (só `print`, nada é alterado no MikroTik), junta por MAC e avalia cada antena: **ONLINE** (respondeu ao ping, ou ARP `reachable`/`delay`/`probe`, ou foi vista na bridge sem IP), **OFFLINE** (IP conhecido que não responde), **SEM_REGISTRO** (nenhum MAC dela no MikroTik e sem IP). Ping ICMP em paralelo (até 8) com a latência. **Busca automática** (`descobertas`): vizinhos com capacidade `wlan-ap` ou nome Ruijie/Reyee e MACs com prefixo de `prefixos_mac`, fora das já cadastradas; MACs próximos viram um só. "Testar conexão" do tipo ANTENA: rede (SSH), leitura, conferência das antenas e envio. O backup diário ignora o tipo (`backup_job.py`, como a câmera avulsa).
- **Servidor**: coluna `nvrs.antena_status` (migração inline); `POST /api/v1/agent/antenas/status` (agente) grava via `services/antenas.mesclar_status` (guarda `ultimo_online`, `offline_desde` na primeira queda e o último IP/hostname quando a antena some; erro de leitura do MikroTik mantém o estado anterior); `GET /api/v1/machines/{id}/equipamentos/{id}/antena-status` (painel). As antenas são editadas pelo `PUT` do equipamento (lista inteira em `config_extra.antenas`), então cada mudança entra na Auditoria.
- **Marca da antena**: o agente detecta a marca pelo que o vizinho (LLDP/CDP/MNDP) e o DHCP anunciam (`marca_do_texto` em `src/mikrotik/antenas.py`; por enquanto só **Ruijie** (palavras `ruijie`, `reyee`), **Aruba** e **Xixian**, uma lista de palavras, não de MACs; outras marcas ficam sem detecção até serem acrescentadas aqui e em `MARCAS` de `AntenasModal.tsx`). Cada antena traz `marca` (a do cadastro, que vale sobre a detectada, ou, sem ela, a detectada) e `marca_detectada`; a busca automática também traz `marca`. Quando o LLDP não identifica (caso da antena Ruijie testada, que não anuncia LLDP), o usuário escolhe a marca no formulário "Adicionar pelo MAC" ou no seletor Marca da linha da antena (lista fechada Ruijie/Aruba/Xixian; uma marca já gravada fora da lista continua aparecendo; o servidor aceita qualquer texto até 40 caracteres). A marca é só informação: não muda a busca nem o cruzamento de MACs.
- **Notificação `ANTENA_OFFLINE`** (nova no `ck_notificacoes_tipo`, recriado na migração; `services/notificacoes.py`): uma por antena (`referencia` = MAC), aberta quando a antena marcada para notificar fica fora do ar há mais de 10 min (`LIMIAR_ANTENA_OFFLINE_MIN`) e resolvida sozinha quando volta; "FALHA" quando o agente não consegue ler o MikroTik. E-mail no máximo 1 por dia por alerta e, se o alerta já tinha e-mail, outro "voltou" ao resolver (não avisa "voltou" se a antena foi removida). Relatório com mais de 20 min não abre nem fecha alerta (a queda do agente tem notificação própria).
- **Painel**: novo tipo "Antenas" no formulário (IP/porta SSH/usuário/senha do MikroTik e prefixos de MAC); botão **Antenas** no card abre `AntenasModal` (status, IP, MAC cadastrado e "visto como", ping, offline desde, sino por antena, remover), a **busca automática** com "Adicionar" e o formulário **Adicionar pelo MAC** (aceita `9C:2B:A6:71:6A:CF`, `9c2b.a671.6acf` e `9c-2b-...`).
- **Limites**: precisa de agente novo (**versão a publicar pelo dono**: sem ela o `_antena_loop` não existe na máquina e o status não chega); o agente precisa alcançar o MikroTik pelo SSH, e o ping parte da máquina do agente (se ela estiver em outra rede e bloquear ICMP, vale o ARP do MikroTik). Antena que some do ARP/DHCP/bridge sem IP fixo no cadastro fica "Não encontrada" (o IP opcional da antena serve de reserva). Não usa a API da Ruijie Cloud (sem `appid`/`secret` ainda).
- **Testes**: `agent/tests/test_antenas.py` (27) e `server/api/tests/test_antenas.py` (18). **Arquivos:** agent/{service.py,src/mikrotik/antenas.py,src/application/{status_antena.py,api_client.py,teste_conexao.py,backup_job.py}}, server/api/{models.py,main.py,schemas.py,routers/{agent.py,equipamentos.py},services/{antenas.py,notificacoes.py}}, server/dashboard/src/{api/types.ts,utils/notificacoes.ts,pages/Machines/MachineDetail/{index.tsx,utils.ts,components/{AntenasModal.tsx,EqCard.tsx,EquipamentoFormModal.tsx,eqTipos.tsx}},pages/Notificacoes/NotificacoesPage.tsx}, PROJECT_SPEC.md.

### [2026-11-13] — Avisos de confirmação no padrão do sistema (dashboard)

Os 28 `confirm()` do navegador foram trocados por um diálogo próprio: `components/ConfirmDialog.tsx` (`ConfirmProvider` no `App.tsx` e hook `useConfirm()`, que devolve `Promise<boolean>`). Opções: `title`, `message`, `confirmLabel`, `cancelLabel` e `variant` (`danger` vermelho, `warning` âmbar, `info` roxo). Esc e clique fora cancelam. Regra: não usar `alert/confirm/prompt` nativos; usar `useConfirm()` (confirmações) e `useToast()` (avisos). Só dashboard, sem mudança no agente nem na API.

### [2026-11-12] — Atualização automática (OTA) do agente Linux no Mikrotik (agente 1.1.52)

O agente Linux do container RouterOS não tinha OTA (o do Windows troca `.exe` com `.bat`/`sc`), então ficava na
versão da imagem; o painel mostrava "— (agente anterior à 1.1.49)" para a máquina `teste-mk-maquina`. Agora a OTA
troca só o código Python (`dist/TrilanAgentLinux.tar.gz`, gerado por `agent/pacote_linux.py` no `build.ps1` e anexado à
release); as bibliotecas compiladas para ARM ficam na imagem. Novo `agent/launcher_linux.py` (CMD da imagem: escolhe o
código, religa o agente ao encerrar, desfaz versão que não sobe) e `agent/src/application/updater_linux.py`
(verificação, download, SHA-256, extração segura, checagens, troca de pastas). `service_linux.py` verifica a OTA a cada
hora, confirma a versão no 1º ping e sai com código 3 se a versão nova não pingar em 10 min. `src/core/config.py`:
`DIR_AGENT` aceita `TRILAN_AGENT_DIR` (a imagem define `/app`, onde ficam `agent.conf`, logs e temporários).
**Servidor:** colunas `agent_versions.url_linux` (TEXT) e `sha256_linux` (VARCHAR(64)), migração inline; schemas de
criar/editar/listar versão e `UpdateCheckResponse` com os dois campos; `GET /agent/update-check` aceita
`plataforma=linux` (só versões com pacote Linux; resposta só com `url_linux`/`sha256_linux`). Painel (Configurações ->
OTA) mostra hash e link do pacote Linux. `publish_version.ps1` ganhou `-UrlLinux`. Testes: `agent/tests/test_ota_linux.py`.
**Limite:** a imagem precisa ser trocada à mão uma vez (a anterior não tem launcher nem OTA); depois, só quando o
`requirements-linux.txt` mudar. Sem breaking change (Windows segue igual; campos opcionais). Branch `isaque`.

### [2026-11-12] — Merge com a Helena (5ª rodada): tela de Auditoria

**Incorporado (ramo `helena`, `611267e`):** tela `/auditoria` e `GET /api/v1/auditoria` (+ `/usuarios`), que registram quem
alterou o quê pelo painel (equipamentos, câmeras, planilhas, máquinas, pedidos de backup/reinício e comandos de alarme)
em `agent_logs`, com a coluna nova `usuario` (migração inline `VARCHAR(255)` nula e índice parcial
`ix_agent_logs_usuario_created`). Eventos de usuário ficam 365 dias fora da poda comum. Detalhes na entrada "Tela de
Auditoria na barra lateral" abaixo. **Auditoria:** sem data com fuso, sem segredo (os eventos guardam só os nomes dos
campos, nunca os valores), rota nova com `ctx` e `filtrar_por_conta` (REGRA-010), sem mudança em compose, nginx,
requirements, agente, build ou instalador. Conflito só nos imports de `server/dashboard/src/api/client.ts` (mantidos
`ConexaoTeste` e `PaginatedAuditoria`). `tsc` sem erro; testes da API com o mesmo resultado antes e depois do merge.
**Bloqueado:** nada. **Versão:** sem mudança no agente; segue a 1.1.51.

### [2026-11-12] — Gravação do Digifort: novas faixas para câmeras por movimento (agente 1.1.51)

Caso real: no CFTV 01 do Navarro, a maioria das câmeras grava por movimento e ficava amarela nos dias úteis e vermelha
nos fins de semana e feriados. A "CATRACA (A) - SUBSOLO 3", com pouco movimento, mostrava 12 dias cinza ("sem
histórico") mesmo tendo gravação, porque nenhum dia passava de 11%. Novas faixas em `resumir_camera`
(`agent/src/vms/digifort_gravacoes.py`): acima de 20% = gravou (`█`); acima de 0% até 20% = parcial (`▒`); 0% (nenhum
segundo gravado) = não gravou (`░`). Qualquer gravação no dia agora entra em `dias_com_gravacao`/`total_dias` e conta
como "gravou hoje". O cinza `·` fica só para dias sem nenhuma gravação antes da primeira gravação da janela (retenção ou
câmera nova). `LIMIAR_GRAVOU = 0.20` e `LIMIAR_PARCIAL = 0.0`, os dois com comparação "acima de". Textos do
`MiniCalendar` atualizados. Só agente e texto do painel; nenhuma rota nem migração.

### [2026-11-12] — Merge com a Helena (4ª rodada): alarmes do DEFENSE, notificação ALARME e versão 1.1.50 do agente

**Incorporado (ramo `helena`, `2af33d4` e `4d8e355`):** alarmes das centrais Intelbras do DEFENSE reativados (saem de
`legacy/defense_alarmes/`), com login no painel de alarmes, centrais de incêndio, armar/desarmar central pelo painel e a
notificação `ALARME` opt-in por central (detalhes na entrada da Helena abaixo). Migrações: `nvrs.alarmes_notificar`,
`notificacoes.referencia` e `ck_notificacoes_tipo` com `ALARME`. **Auditoria:** sem data com fuso, sem segredo (só
`password="x"` em fixture de teste); rotas novas isoladas por conta (`_get_machine_or_404`/`filtrar_por_conta`, caso novo
em `test_isolamento_contas.py`); compose, nginx, requirements, build.ps1 e `.env` intocados. **Corrigido no merge:** o
`alarme_task` do ping leva a senha do DEFENSE e era entregue a qualquer agente; os agentes até 1.1.49 só tiram
`rtsp_task`/`conexao_task` do log do ping (que vai também ao painel), então gravariam a senha. Agora o serviço do Windows
declara `"comando_alarme"` em `recursos` (`ping_server(conf, recursos_extra=...)`; o `service_linux.py` não declara, pois
não executa o comando) e o servidor só entrega a quem declara; os demais recebem na hora "agente anterior à 1.1.50".
**Conflitos:** `models.py`, `schemas.py`, `routers/{agent,equipamentos}.py`, `test_isolamento_contas.py`, `service.py`,
`client.ts`, `EqCard.tsx` e `MachineDetail/index.tsx` (resolvidos mantendo "Testar conexão" e "Alarmes" lado a lado) e
este changelog; versões mantidas as da `isaque` (o ramo trazia 1.1.44). **Bloqueado:** nada. **Versão:** agente 1.1.50.

### [2026-11-12] — Versão do agente no ping e no painel (agente 1.1.49)

O agente passa a mandar `versao` (`CURRENT_VERSION`) no corpo do `POST /api/v1/agent/ping` (`api_client.ping_server`).
O servidor grava em `clients.agent_version` (coluna nova `VARCHAR(20)`, migração inline em `main.py`) e o
`MachineResponse` devolve `agent_version`. O card "Configuração da Máquina" (`MachineInfoCards.tsx`) ganhou a linha
"Versão" (`v1.1.49`; sem valor: "— (agente anterior à 1.1.49)"). Campo opcional: agentes antigos continuam pingando
sem ele e a versão gravada não é apagada. Arquivos: `server/api/{models,schemas,main}.py`, `server/api/routers/agent.py`,
`server/dashboard/src/api/types.ts`, `agent/src/application/api_client.py`. Sem breaking change. Branch `isaque`.

### [2026-11-12] — Gravação do Digifort por faixas de cobertura (agente 1.1.48)

`resumir_camera` (`agent/src/vms/digifort_gravacoes.py`) deixou de tratar qualquer gravação abaixo de 90% como parcial.
Cobertura do dia (hoje: do tempo já decorrido): 40% a 100% = gravou (`█`, verde); 11% a 39% = parcial (`▒`, amarelo);
0% a 10% = não gravou (`░`, vermelho). Dia com 10% ou menos não entra em `dias_com_gravacao`/`total_dias` e não conta como
"gravou hoje" (`status_gravacao`), o que também corrige o e-mail e o `RecordingModal`. Novo campo `percentual_hoje` no
resumo da câmera (ainda sem uso no painel). Textos do `MiniCalendar` atualizados. Constantes `LIMIAR_GRAVOU` e
`LIMIAR_PARCIAL`. Só agente e texto do painel; nenhuma rota nem migração.

### [2026-11-12] — Merge com a Helena (3ª rodada): login da OLT VSOL e versão 1.1.47 do agente

**Incorporado (ramo `helena`, `e1e7126`):** `_parece_tela_login` em `agent/src/olt/vsol.py` reconhece a tela de login da
VSOL em qualquer idioma (algumas só têm o texto em inglês, sem "senha") e o redirect de sessão inválida
(`location.href="login.html"`); o status (`vsol_status._pedir`) passa a falhar com o motivo "sessão não autenticada" em
vez de devolver 0 ONUs sem explicação. Testes em `agent/tests/test_vsol_login.py`. **Auditoria:** sem data com fuso, sem
segredo, nenhuma rota de servidor, compose, nginx, models, migrações, requirements, build.ps1, installer.iss ou `.env`
tocados. **Bloqueado:** `fiberhome_out.txt` (despejo binário de depuração da tela do Telnet da FiberHome, solto na
raiz do repositório). **Conflitos:** nenhum. **Versão:** agente 1.1.47.

### [2026-11-12] — Erro de SSH da OLT Huawei explicado no painel (agente 1.1.46)

**Problema:** a falha do login SSH chegava ao painel com o texto cru do paramiko ("Authentication failed: transport
shut down or saw EOF"), que parece senha errada mas significa que a OLT fechou a conexão durante o login. **Alteração:**
`explicar_erro_ssh` (`agent/src/olt/huawei_status.py`) classifica a falha e diz o que fazer: OLT fechou a conexão
(sessões SSH ocupadas, usuário bloqueado ou sem serviço SSH), senha/usuário recusados, algoritmo SSH incompatível
(firmware antigo), tempo esgotado e conexão recusada (SSH desligado ou porta errada). Vale no "Testar conexão", no
"Atualizar" do modal de ONUs e no status das OLTs. O agente passou a aceitar mensagens de até 700 caracteres no teste
(antes 300). **Arquivos:** `agent/src/olt/huawei_status.py`, `agent/src/application/teste_conexao.py`,
`agent/tests/test_huawei_status.py`. **Breaking change:** nenhum. **Branch:** `isaque`. **Versão:** agente 1.1.46.

### [2026-11-12] — Botão "Atualizar" do modal de ONUs da OLT passa a ler a OLT e mostrar o andamento

**Problema:** o "Atualizar" só relia do servidor o último status salvo (instantâneo e, sem mudança, a tela ficava igual:
nenhum sinal de que algo aconteceu). **Alteração:** o botão pede ao agente uma leitura nova da OLT pelo mesmo fluxo do
"Testar conexão" (`POST .../testar-conexao`, exige agente >= 1.1.44) e mostra barra de progresso, etapa atual e
cronômetro; ao terminar recarrega os dados e avisa por toast ("Status atualizado em N s." ou o motivo da falha); em
falha o motivo fica na tela. Sem clique, o modal mostra "Última leitura: data (há N min) · próxima automática em mm:ss".
Fechar a janela não interrompe a leitura. A lógica de acompanhar o teste virou o hook `MachineDetail/useTesteConexao.ts`,
usado também por `ConexaoTesteModal.tsx`. **Arquivos:** `server/dashboard/src/pages/Machines/MachineDetail/{useTesteConexao.ts,
components/{OltStatusModal,ConexaoTesteModal}.tsx}`. **Breaking change:** nenhum; só painel (sem versão nova do agente).

### [2026-11-12] — Merge com a Helena (2ª rodada): limpar planilha e importação por IP, sem versão nova do agente

**Incorporado (ramo `helena`, `bff8c37`):** botão "Limpar planilha" da Galeria e do formulário do Digifort
(`DELETE /machines/{id}/equipamentos/{nvr_id}/cameras`, só DIGIFORT/DEFENSE) e importação que substitui a câmera de mesmo
IP (`casar_cameras_por_ip`); detalhes na entrada de 12/11 da Helena abaixo. **Auditoria:** sem data com fuso, sem
segredo, rota nova isolada por conta (`obter_maquina` e equipamento filtrado pela máquina), sem alteração em compose,
nginx, models, migrações, requirements, build.ps1, installer.iss, `.env` ou `agent/`. **Conflitos:** nenhum.
**Bloqueado:** nada. **Versão:** o ramo não mexeu em `agent/`; nenhum executável novo, a 1.1.45 continua a vigente e
não houve cadastro no painel. Só o servidor e o painel mudam, via deploy do push na `isaque`.

### [2026-11-12] — Merge com a Helena e versão 1.1.45 do agente

**Incorporado (ramo `helena`, `52d3610`):** notificação de câmera offline (`CAMERA_OFFLINE`, opt-in por câmera:
`nvr_cameras.notificar_offline`, `notificacoes.camera_id`, rotas `GET/PUT /notificacoes/cameras`) e a captura RTSP que só
confere a porta 554 depois da 1ª falha (Hikvision antigas davam timeout). **Auditoria:** sem data com fuso, sem segredo
novo (o `navarro@123` está só numa fixture de teste, IC-012), rotas novas isoladas por conta (`filtrar_por_conta`),
migrações idempotentes; compose, nginx, requirements, build.ps1, installer.iss e `.env` intocados. **Conflitos:**
`main.py` (migrações: mantidas as duas colunas novas), `client.ts` (imports) e este changelog, resolvidos mantendo os dois
lados. **Bloqueado:** nada. **Versão:** agente 1.1.45 (`rtsp_client.py`); inclui o "Testar conexão" da 1.1.44, que não
chegou a ser cadastrada no painel.

### [2026-11-12] — "Testar conexão" dos equipamentos com barra de progresso (agente 1.1.44)

**Contexto:** depois de cadastrar um equipamento não havia como saber se o IP e as credenciais estavam certos antes do
backup da madrugada (na OLT, o painel só dizia que as ONUs podiam levar 5 min). **Alteração:** (1) Ao salvar um
equipamento (cadastro ou edição), o painel abre o modal "Testando conexão" (`ConexaoTesteModal.tsx`): barra de
progresso por etapa, cronômetro, lista de etapas (✓/girando/✗ com detalhe) e a mensagem final; o card ganha o botão
"Testar" e o selo do último teste (Conectado / Falha na conexão / Conexão não testada + data), guardado em
`nvrs.conexao_status` (migração inline). (2) Rotas `POST .../testar-conexao` e `GET .../testar-conexao/{task_id}`
(isoladas por conta, `obter_maquina`) e `POST /agent/conexao-progresso`. Estado em memória em
`services/teste_conexao.py` (mesma limitação de 1 worker do teste RTSP). (3) Agente (`src/application/teste_conexao.py`):
roda na thread do ping (funciona durante um backup) com as mesmas rotinas do backup: NVR (porta HTTP, login
Hikvision ISAPI / Intelbras CGI / Motorola NVMS, contagem de câmeras), OLT (pasta de origem da UNM2000, porta de cada
OLT, login e leitura das ONUs pelo `coletar_status_olts` e **envio imediato** do status ao painel, sem esperar o ciclo
de 5 min), PABX Issabel (login e acesso ao backup), Mikrotik (SSH e identidade), Defense IA (API e câmeras), Digifort
(pasta de origem) e demais tipos (porta TCP). A senha é mascarada nas mensagens e o pedido não aparece no log do ping.
(4) **Segurança com agentes antigos:** o pedido leva a senha do equipamento e os agentes até 1.1.43 gravam a resposta
do ping no log; por isso o agente novo declara `"recursos": ["teste_conexao"]` no ping e o servidor só entrega a quem
declara (os demais recebem na hora "agente anterior à 1.1.44"). **Arquivos:** `server/api/{models,main,schemas}.py`,
`routers/{agent,equipamentos}.py`, `services/teste_conexao.py`, `tests/test_teste_conexao.py`,
`tests/test_isolamento_contas.py`; `agent/service.py`, `service_linux.py`, `src/application/{api_client,teste_conexao}.py`,
`tests/test_teste_conexao.py`; dashboard `api/{client,types}.ts`, `index.css`, `MachineDetail/index.tsx`,
`components/{EqCard,ConexaoTesteModal,EquipamentoFormModal,OltStatusModal}.tsx`. **Breaking change:** nenhum (campos
novos opcionais). **Branch:** `isaque`. **Versão:** agente 1.1.44.

### [2026-11-12] — Alarmes do DEFENSE reativados com o login do painel de alarmes, e notificação de alarmes (tipo ALARME)

**Alteração:** a função retirada em 11/11 (`legacy/defense_alarmes/`) voltou aos caminhos originais, agora com a
autenticação certa. O painel de alarmes (Next.js, porta padrão 3001) não aceita HTTP Basic Auth: o agente
reproduz o login do navegador — gera o token CSRF no formato do pacote npm `csrf`, assinado com o segredo padrão
`"secret-key"` (lido no JavaScript do painel), manda no cookie `csrfToken` junto do `POST /api/auth/login`
(`{username, password}`) e leva o `token.token` recebido no cookie `token` em `GET /api/alarm-centrals` (o header
`Authorization` é recusado com 400). Credenciais: as mesmas do equipamento DEFENSE; só a porta é configurável
(`config_extra.porta_alarme`, padrão 3001). `parse_alarmes` passou a copiar `id` da central e `id`/`disparada`
(`alarm`) das partições, e continua sem copiar `Bridge.private_key`/`access_key`, que a resposta do painel traz.
Religados: `_alarmes_loop` (5 min) em `agent/service.py`, `send_status_alarmes`, `POST /agent/defense/alarmes/status`,
`GET /machines/{id}/equipamentos/{nvr_id}/alarmes`, botão "Alarmes" no card do DEFENSE (`AlarmesModal`, agora com a
coluna de disparo) e o campo "Porta dos Alarmes" no formulário.
Notificação nova `ALARME`, opt-in por central (coluna nova `nvrs.alarmes_notificar`, JSON com os ids das centrais
marcadas; vazio até o usuário marcar). Uma notificação por situação, separadas pela coluna nova
`notificacoes.referencia`: `<central>:<partição>:DISPARO`, `<central>:DESCONECTADA` (status diferente de 1),
`<central>:<partição>:DESARMADA` e `FALHA` (agente não conseguiu consultar o painel; enquanto falha, as outras
ficam como estavam). Status com mais de 20 min (`LIMIAR_ALARME_SEM_DADOS_MIN`) não abre nem fecha alerta. A
verificação roda ao receber o relatório do agente (o disparo aparece na hora), ao ligar/desligar uma central e no
ciclo de 10 min; e-mail 1x por dia corrido por alerta aberto. Endpoints novos: `GET /notificacoes/alarmes` e
`PUT /notificacoes/alarmes/{nvr_id}/{central_id}` (isolados por conta). Painel: card "Alarmes" na página
Notificações, por máquina (recolhível, como o de câmeras), com as centrais de cada DEFENSE e o botão por central.
Migração inline: `nvrs.alarmes_notificar`, `notificacoes.referencia` e `ck_notificacoes_tipo` com `ALARME`.
Centrais de incêndio (tela `/central-incendio` do painel): o agente também lê `GET /api/firestations` na mesma sessão
e manda `incendio: [{id, nome, modelo, status}]` (sem o `hmac` nem a bridge); falha só nessa consulta vira lista
vazia. Fica em `last_alarm_status.incendio` e aparece numa seção do modal "Alarmes"; ainda não gera notificação.
Armar/desarmar central (botões no modal "Alarmes", com caixa de confirmação; só ADMIN da conta e super admin, pois o
`get_contexto` barra POST de LEITURA e conta vencida): `POST /machines/{id}/equipamentos/{nvr_id}/alarmes/comando`
(`{central_id, acao: ARMAR|DESARMAR}`) cria a tarefa em `pending_alarme_tasks` (memória, 1 por máquina, mesma
limitação de 1 worker do teste RTSP), entregue no long-poll do ping como `alarme_task`; o agente (thread disparada no
próprio ping, para não esperar o loop principal durante backup) faz login, confirma o modelo da central em
`/api/alarm-centrals` e manda o que a tela `/arm-disarm` do painel manda: `PATCH /api/commands/AMT8000/Arm|Desarm`
com `{"station_id"}` para AMT 8000, ou `PATCH /api/commands/arm-disarm` com `{station_id, command: 1|0,
partitionsState}` (4010: partições A-D; demais: A e B). Devolve em `POST /agent/defense/alarmes/comando-resultado`
e, se deu certo, reenvia o status da central 8 s depois. O servidor espera até 75 s, recusa máquina offline (409) e
grava pedido e resultado nos logs da máquina (`event_type="alarme_comando"`, com o e-mail de quem pediu). Arme
parcial, bypass e restauração do painel (`/api/commands/AMT8000/{ArmParcial,Bypass,Restore}`) ficaram de fora.
**Arquivos:** agent/{service.py,src/application/{api_client.py,status_alarmes_defense.py},src/vms/defense_alarmes.py,tests/test_defense_alarmes.py}, server/api/{models.py,main.py,schemas.py,routers/{agent.py,equipamentos.py,notificacoes.py},services/notificacoes.py,tests/test_alarmes_notificacao.py}, server/dashboard/src/{api/{client.ts,types.ts},utils/notificacoes.ts,pages/Notificacoes/NotificacoesPage.tsx,pages/Machines/MachineDetail/{index.tsx,utils.ts,components/{AlarmesModal.tsx,EqCard.tsx,EquipamentoFormModal.tsx}}}, legacy/defense_alarmes (removido), PROJECT_SPEC.md.
**Breaking change:** não (colunas novas são opcionais; agente antigo só não envia alarmes).
**Versão do agente:** 1.1.44 (updater.py, installer.iss, package.json). Inclui também a correção do login da VSOL
(`e1e7126`). Gerada em 12/11 só para teste local na máquina da Helena (venv Python 3.13, sem Inno Setup); a
release oficial fica para o merge na `isaque`.
**Branch:** helena.


### [2026-11-12] — Notificação de câmera offline (tipo CAMERA_OFFLINE), para NVR, DIGIFORT e DEFENSE

**Alteração:** novo tipo de alerta `CAMERA_OFFLINE`, opt-in por câmera (não por conta, ao contrário dos 3
tipos automáticos existentes): o usuário escolhe quais câmeras quer acompanhar na aba Notificações, e cada
câmera nova já cadastrada começa com a notificação desativada. `NVRCamera` ganhou a coluna
`notificar_offline` (BOOLEAN, default FALSE) e `Notificacao` ganhou `camera_id` (FK para `nvr_cameras`, `ON
DELETE CASCADE`) — migração inline em `main.py` (`_MIGRACOES_COLUNAS` + recriação de `ck_notificacoes_tipo`
com o valor `CAMERA_OFFLINE`). `services/notificacoes.py` ganhou `verificar_cameras_offline`, para
equipamentos `tipo IN ('NVR', 'DIGIFORT', 'DEFENSE')` (testado primeiro só com DEFENSE, depois estendido aos
outros dois, a pedido do usuário); o pareamento de cada `NVRCamera` com o `last_recording_status` do agente
usa a mesma regra de cada tipo — função nova e compartilhada `services/galeria_vms.status_por_camera`
(pasta/nome via `parear_cameras` para DIGIFORT/DEFENSE; canal físico, via `canal_int`, para NVR tradicional
— a mesma distinção que `routers/equipamentos.py:get_nvr_cameras` já fazia pra Galeria). Usa
`services/camera_offline.segundos_offline` para medir o tempo offline; limiar de 15 min
(`LIMIAR_CAMERA_OFFLINE_MIN`, igual ao de agente offline) antes de abrir o alerta, com e-mail diário (1x/dia
corrido enquanto continuar offline, mesmo padrão da licença/personalizada). Endpoints novos em
`routers/notificacoes.py`: `GET /notificacoes/cameras` (lista os equipamentos com câmeras da conta, de
qualquer um dos 3 tipos, com estado atual e a flag; cada item já vem com `machine_id`/`nvr_id`/`nvr_tipo`
pra agrupar no painel) e `PUT /notificacoes/cameras/{camera_id}` (liga/desliga, ADMIN da conta ou super
admin), ambos isolados por conta (REGRA-010) via `Machine.conta_id`. Painel: nova seção "Câmeras offline"
em `NotificacoesPage.tsx`, agrupada primeiro por Máquina e depois por equipamento (ícone/cor/rótulo do tipo
vindos de `eqTipos.tsx`, o mesmo usado nos cards de equipamento), com um botão ativar/desativar por câmera
(mesmo padrão visual dos 3 tipos automáticos); ícone/cor do tipo de notificação em `utils/notificacoes.ts`
(`VideoOff`, vermelho). Testes de unidade com SQLite em memória em
`server/api/tests/test_cameras_offline_notificacao.py` (sem Postgres): opt-in por câmera, limiar de tempo,
volta a ficar online, e o pareamento por canal físico (NVR tradicional) separado do pareamento por nome.
**Arquivos:** server/api/{models.py,main.py,schemas.py,routers/notificacoes.py,services/{notificacoes.py,galeria_vms.py},tests/test_cameras_offline_notificacao.py}, server/dashboard/src/{api/{client.ts,types.ts},utils/notificacoes.ts,pages/Notificacoes/NotificacoesPage.tsx}, PROJECT_SPEC.md.

### [2026-11-13] — Defense: câmeras de DVR/NVR voltam à Galeria ("Sincronizar da Máquina" traz tudo que o Defense lista)

- **Sintoma** (Defense Trilan): a Galeria tinha só as 10 câmeras de IP próprio; os 5 canais do DVR-CATANDUVA, os 3 do ESTOQUE CATANDUVA, o canal do NVR INTELBRAS e a LATERAL TERRENO (10 de 20) não apareciam, sem estado, gravação nem imagem.
- **Causa**: (1) a importação da planilha só aceita linhas do tipo "câmera" (`d0e682e`, 26/10) e a planilha do Defense não traz os canais dos gravadores; (2) desde 29/10 (`248d255`) o agente, havendo câmeras na Galeria, reporta só as câmeras da Galeria (antes inventava estado para o que não achava); (3) câmeras de IP compartilhado precisam de `canal_rtsp` para a captura (`7cc188e`). A API do Defense sempre devolveu as 20 câmeras, com estado e gravação.
- **Agente** (`src/vms/defense.py`): `_casar_cameras_defense` acrescenta ao relatório as câmeras que o Defense lista e a Galeria não tem (por nome, nome do canal ou, em câmera de IP próprio, IP); essas entradas levam `modelo` e `canal_rtsp`. `canal_rtsp` sai do código do canal (`1000079$1$0$3` = canal 4 do gravador) e só existe para canais de DVR/NVR. Entradas da Galeria não mudam. Testes: `agent/tests/test_defense_cameras_fora_da_galeria.py`. **Precisa de versão nova do agente.**
- **Servidor**: `POST .../cameras/import` com `sync_from_machine` num DEFENSE cria também as câmeras do relatório sem par na Galeria (`cameras_do_relatorio_sem_par` e `marca_pelo_modelo` em `services/galeria_vms.py`): nome e IP do Defense, `canal_rtsp` do gravador, marca pelo modelo (DS-=Hikvision, MTI/DIH=ONVIF, MHDX/VIP/iNVD=Intelbras) e a senha padrão do projeto (a do gravador não vem do Defense: editar na câmera se for outra). Sem nada para trazer responde 400 com o motivo. Testes: `server/api/tests/test_galeria_sync_defense.py`.
- **Painel**: mesma tela e botão "Sincronizar da Máquina" (só o texto da dica muda no DEFENSE). Depois do agente novo, as câmeras de gravador já aparecem na Galeria (só com estado e gravação); o botão as cadastra para a captura das imagens.
- **Suposição não testada**: o canal físico do gravador é o último número do código + 1 (ESTOQUE CATANDUVA, MHDX 1108-C de 8 canais, tem os canais 6, 7 e 8). Conferir a primeira captura de cada gravador.

### [2026-11-12] — Tela de Auditoria na barra lateral

- **Tela**: `/auditoria` ("Auditoria", ícone de relógio, entre Notificações e Minha conta). Tabela com data/hora, usuário, máquina (com o cliente) e o que mudou, filtros por cliente, máquina, usuário, período e texto, paginada de 30 em 30. Só ADMIN da conta e super admin veem; o perfil LEITURA não vê o item e a API responde 403.
- **Dados**: lê os eventos de `agent_logs` com `usuario` preenchido (nova coluna `agent_logs.usuario`, migração inline em `main.py`, índice parcial por data). `registrar_alteracao()` grava o `usuario`; o pedido de armar/desarmar central de alarme também (o resultado do comando, que vem do agente, não). Eventos anteriores a esta versão não têm `usuario` e não aparecem na tela (continuam em "Eventos do Agente").
- **API**: `GET /api/v1/auditoria` (filtros `machine_id`, `customer_id`, `usuario`, `q`, `date_from`, `date_to`, `page`, `size`) e `GET /api/v1/auditoria/usuarios`. Sempre limitada às máquinas da conta do contexto (REGRA-010). O filtro de datas usa o dia no horário do Brasil (UTC-3), como a lista de Backups.
- **Retenção**: eventos com `usuario` não entram na poda de 30 dias / 5000 por máquina; ficam 365 dias (`DIAS_RETENCAO_AUDITORIA` em `services/agent_logs.py`, podados junto com os pings da máquina).
- **Fora do escopo**: o histórico é por máquina; alterações de Cliente, usuários, contas e dashboards (sem máquina) não entram. E apagar a máquina apaga os eventos dela.

### [2026-11-12] — Eventos do Agente: alterações feitas por usuários e admins no painel

- **O que**: toda alteração feita pelo painel numa máquina ou nos equipamentos dela vira um evento `alteracao_usuario` (etiqueta roxa "Alteração") em "Eventos do Agente", como já era feito com os comandos de alarme (`alarme_comando`). A mensagem traz quem fez (`ctx.feito_por`: e-mail do usuário ou "admin") e o horário é o `created_at` do evento, mostrado na linha.
- **Onde**: `registrar_alteracao()` em `services/agent_logs.py`, chamada na mesma sessão da alteração (o evento só existe se a alteração foi gravada). Cobre: cadastro/alteração/remoção de equipamento; importação, edição, remoção e imagem de referência de câmeras da Galeria; planilha importada, removida ou limpa; cadastro e alteração da máquina; nova chave de API; pedido de backup e de reinício do agente (um a um e "em todas as máquinas online").
- **Alterar mostra só os nomes dos campos** ("nome, IP, senha, configurações (pasta_gravacoes)"), nunca os valores, para não gravar senha nem segredo no evento. Salvar sem mudar nada não gera evento.
- **Fora do escopo**: o evento pertence a uma máquina (`agent_logs.client_id`), então alterações de Cliente, usuários, contas e dashboards não aparecem aqui; remover a máquina apaga os eventos dela junto. A retenção é a dos outros eventos (30 dias / 5000 por máquina).

### [2026-11-12] — Digifort/Defense: botão "Limpar planilha" e câmera de mesmo IP é substituída na importação

- **Limpar planilha**: botão na Galeria (DIGIFORT/DEFENSE) e no campo "Planilha das câmeras" do formulário do Digifort. Pede confirmação e chama `DELETE /machines/{id}/equipamentos/{nvr_id}/cameras`, que apaga todas as câmeras da Galeria (com as imagens de referência e da noite) e a planilha guardada. No formulário, se há planilha carregada e ainda não salva, o botão só a descarta.
- **Mesmo IP substitui**: `POST .../cameras/import` casava pelo nome antes do IP; se o nome da planilha nova era de uma câmera e o IP era de outra, a primeira recebia o IP da segunda e as duas ficavam com o mesmo IP (câmeras em dobro). Agora `casar_cameras_por_ip` (`services/planilha_vms.py`) dá prioridade ao IP: IP que aparece uma só vez na planilha e em uma só câmera da Galeria é a mesma câmera (renomeia e atualiza, preservando as imagens). IP repetido (equipamento com vários canais) continua casando pelo nome. Cada câmera antiga casa com no máximo uma linha.
- Câmera nova não toma mais o canal de uma câmera que continua na Galeria (antes podia haver dois itens com o mesmo canal).
- Testes em `server/api/tests/test_planilha_vms.py`.

### [2026-11-11] — Captura RTSP: porta 554 conferida só depois da 1ª falha (Hikvision antigas davam timeout)

- **Sintoma**: na CFTV 01 - Navarro, as câmeras Hikvision DS-2CD2012-I (e a 2 ANDAR, DS-2CD2020-I) falhavam na captura do painel com "Tempo esgotado (18s) via TCP" em todas as URLs, com IP, usuário e senha certos; Grandstream e a DS-2CD1001-I funcionavam.
- **Causa** (medida na própria máquina): `test_rtsp_camera` abria e fechava uma conexão TCP na porta 554, sem requisição, antes de chamar o ffmpeg (sonda de 21/10, `0b49f0c`). Esses firmwares ficam ~18 s sem atender o RTSP depois disso: o ffmpeg levou 18,4 s com a sonda e 0,06 s sem ela (ffmpeg 7.1, o mesmo do agente, e o 9.0.2 deram o mesmo resultado). O agente encerrava a 1ª URL aos 18 s e as seguintes também esbarravam na câmera ocupada.
- **Correção** (`agent/src/camera/rtsp_client.py`): a sonda virou `_porta_rtsp_aberta()` e roda só depois que a 1ª tentativa TCP falha (exceto 401). Câmera que responde não recebe conexão extra; câmera desligada ou IP errado continua parando na 1ª falha com "Porta RTSP 554 inacessível". Testes em `agent/tests/test_rtsp_sonda_porta.py`.
- Vale para a captura pelo painel e para a imagem da noite dos VMS (mesma função). Precisa de versão nova do agente para chegar às máquinas.

### [2026-11-11] — Piloto do agente MikroTik (ARMv7): build corrigido, imagem no GHCR e documentação do agente

**Contexto:** avaliar rodar o agente como container no MikroTik RB4011 do cliente (RouterOS 7, ARMv7) em vez de um PC
Windows. O colega adicionou ao `isaque` (merge `762dd99`) `service_linux.py`, `requirements-linux.txt`,
`Dockerfile.mikrotik` e `README_MIKROTIK.md`; a versão Windows não mudou. **Build:** o `Dockerfile.mikrotik` original
falhava no `pip install` (sem `gcc` e sem `make`: o PyPI não tem wheel ARMv7 de `pynacl`, `pycryptodome(x)`, `psutil`,
`Pillow` e `cffi`). Passou a ter dois estágios (compilação no `builder`, imagem final só com o resultado e
`libffi8`/`libjpeg62-turbo`/`zlib1g`) e ganhou `agent/.dockerignore`. **Resultado:** imagem `linux/arm/v7` de ~60 MB;
teste emulado (`armv7l`) importa todas as dependências e os módulos do agente. Build sem cache leva ~1h40 sob QEMU.
**Imagem:** `agent/mikrotik/trilan-agent-armv7.tar` (60,2 MB, SHA-256 `35fbdde5…3433f`), versionada no repositório
para o colega subir no RB4011 de teste. **Não
validado:** execução contra o servidor, importação no RouterOS, desempenho no roteador, SSH do `paramiko` 3.4.0 com as
OLTs Huawei antigas. **Docs:** `agent/DOCUMENTACAO_AGENTE.md` (funcionamento completo do agente Windows e do piloto) e
seção em português no `agent/README_MIKROTIK.md` (build, como gerar a imagem e configuração do teste).

### [2026-11-11] — Merge com a Helena e versão 1.1.43 do agente

**Incorporado (ramo `helena`, `f7cca54`):** importação do Digifort com pasta de gravação por câmera e raiz automática; alarmes do Defense movidos para `legacy/defense_alarmes/` (retirada pedida na entrada da Helena; a coluna `nvrs.last_alarm_status` permanece sem uso); OLT Huawei: campo `fabricante` no status e ONT sem estado de `DESCONHECIDO` para `OFFLINE`. **Auditoria:** sem data com fuso, sem segredo novo, nenhuma rota nova sem `ctx`/filtro de conta; compose, nginx, models, migrações, requirements, build.ps1, installer.iss e `.env` intocados. **Bloqueado:** nada. **Observação:** o dashboard continua usando `navarro@123` como senha padrão de câmera (IC-012, já aberto). **Versão:** agente 1.1.43 (agente mexeu em `service.py`, `api_client.py`, `status_olt.py`, `huawei_status.py`).

### [2026-11-11] — Importação do Digifort: pasta de gravação por câmera e raiz automática

**Alteração:** a importação da planilha do Digifort (Galeria e formulário do equipamento, mesma função
`rowsToCameras`) agora lê a coluna "Diretório de gravação" / "pasta de gravação" quando presente. Para cada
câmera, o último trecho do caminho (qualquer nome: número como "34" ou texto longo como "1 ANDAR - ELEVADOR
B") é gravado como vínculo explícito (`pasta_gravacao` da `NVRCamera`, enviado por `cameras/import` no campo
`pasta_gravacao` do item) — assim o agente casa a pasta de gravação com a câmera mesmo que o nome dela não
tenha nada a ver com o nome da pasta (ex.: câmera "44" com pasta "SALA ADM"), sem depender do
aprendizado automático por nome igual (`aprender_pastas` em `galeria_vms.py`, que só generaliza quando
nome da câmera == nome da pasta). A raiz comum dos caminhos da coluna (ex.: "F:\GRAVACAO DIGIFORT") passa a
preencher sozinho o campo "Local de gravação das câmeras" do formulário do Digifort quando o usuário
confirma a planilha ("Usar esta planilha" no campo, ou "Importar câmeras" na Galeria de um equipamento
existente): não precisa mais digitar o caminho manualmente quando a planilha já trouxer essa informação.
**Arquivos:** server/api/schemas.py (`NVRCameraConfigItem.pasta_gravacao`), server/api/routers/equipamentos.py
(`import_cameras` grava `pasta_gravacao` quando enviado), server/dashboard/.../hooks/useCameraImport.ts
(`raizGravacaoDaPlanilha`, `pastaGravacaoDoCaminho`, `raizComumCaminhos`, coluna detectada em
`rowsToCameras`), server/dashboard/.../planilhaVms.ts, server/dashboard/.../components/
PlanilhaCamerasCampo.tsx, server/dashboard/.../components/NVRCamerasGalleryModal.tsx, server/dashboard/.../
index.tsx (`onPastaGravacoesDetectada` grava a raiz no `config_extra` do equipamento ao confirmar import).
**Breaking Change:** Não (campo novo opcional; comportamento antigo mantido quando a planilha não tem a
coluna).
**Branch:** helena

### [2026-11-11] — Alarmes do Defense (Intelbras) movidos para legacy/

**Alteração:** retirada "por enquanto" da funcionalidade que lia as centrais de alarme Intelbras de um
equipamento DEFENSE (`/api/alarm-centrals`) e mostrava status/partições num modal do dashboard. Os quatro
arquivos (`status_alarmes_defense.py`, `defense_alarmes.py`, `test_defense_alarmes.py`, `AlarmesModal.tsx`)
foram movidos sem alteração para `legacy/defense_alarmes/` (com um README explicando como reativar); os
pontos de ligação que continuavam ativos foram apenas removidos (não movidos): a thread `_alarmes_loop` e
seu start em `agent/service.py`, `send_status_alarmes` em `api_client.py`, a rota `POST
/defense/alarmes/status` (e o import de `StatusAlarmeReport`) em `routers/agent.py`, a rota `GET
/{id}/alarmes` em `routers/equipamentos.py`, os schemas `EquipamentoStatusAlarme`/`StatusAlarmeReport`, e no
dashboard o botão "Alarmes" do `EqCard`, o campo "Porta dos Alarmes" do `EquipamentoFormModal` e os tipos
`AlarmPartition`/`AlarmCentral`/`AlarmeStatusResponse`/`porta_alarme`. A coluna `last_alarm_status` em `NVR`
fica no banco sem uso (migração só é aditiva). O cadastro e o backup de equipamentos DEFENSE continuam
normais; só a tela/coleta de alarmes saiu.
**Arquivos:** legacy/defense_alarmes/ (novo), agent/service.py, agent/src/application/api_client.py,
server/api/routers/agent.py, server/api/routers/equipamentos.py, server/api/schemas.py,
server/dashboard/src/pages/Machines/MachineDetail/components/EqCard.tsx, index.tsx,
EquipamentoFormModal.tsx, server/dashboard/src/pages/Machines/MachineDetail/utils.ts,
server/dashboard/src/api/types.ts, PROJECT_SPEC.md
**Breaking Change:** Não (a coluna do banco é mantida; agentes antigos que ainda enviarem o status antigo
recebem 404 na rota removida, sem afetar o resto do ping/backup).
**Branch:** helena

### [2026-11-10] — WhatsApp retirado (solução arquivada)

**Decisão do usuário:** tirar tudo o que foi feito para o WhatsApp e guardar a solução documentada, para uso futuro. **Feito:** revertido o commit `9804e4c`: ponte `server/whatsapp/`, `whatsapp_service`, `whatsapp_relatorios`, `whatsapp_numero`, `routers/whatsapp_router.py`, `tests/test_whatsapp.py`; campos `whatsapp_to`/`whatsapp_contato` nos models, schemas e rotas; envios por WhatsApp em `agent.py`, `backups.py`, `backup_runs.py`, `notificacoes.py` e `avisos_conta.py`; variáveis `WHATSAPP_*` no `config.py` e nos `.env*.example`; serviço e volume nos dois compose; cartão em Configurações e campos do painel. O e-mail volta a ser o único canal, como antes de 09/11. **Mantido:** `server/dashboard/.dockerignore` (correção do build, sem relação com o WhatsApp). **Documentação:** `archive/whatsapp/README.md` (como funcionava, decisões, riscos e como trazer de volta).

**Banco:** as colunas `client_groups.whatsapp_to`, `clients.whatsapp_to` (`TEXT[] NOT NULL DEFAULT '{}'`) e `contas.whatsapp_contato` (`VARCHAR(30)`) foram **apagadas** (`DROP COLUMN IF EXISTS`, rodado no startup de um deploy único, commit `3723b7b`, e depois retirado do código). Os números cadastrados se perderam. Motivo: sem o campo no model, a coluna NOT NULL sem default (criada pelo `create_all`) fazia o cadastro de Cliente falhar com "null value in column whatsapp_to", reproduzido no banco local. Conta, Cliente e Máquina são criados normalmente depois do DROP (testado no banco local). Nenhuma rota do agente mudou (o agente não sabia do WhatsApp). **Dokploy:** o Application "WhatsApp" (criado em 09/11, Dockerfile `server/whatsapp/Dockerfile`, volume `whatsapp-auth`) foi **excluído** e as variáveis `WHATSAPP_BRIDGE_URL`/`WHATSAPP_BRIDGE_KEY` foram removidas da aba Environment do Backend, a pedido do usuário. Também foram removidos o container e o volume locais e a linha do `server/.env`.

### [2026-11-10] — Versão 1.1.42: merge `helena` (detecção de GPON na OLT Huawei)

**Incorporado** (`5d23696`, `d5ab86b`, merge `f0c1ea5`):
- `agent/src/olt/huawei_status.py`: o `interface gpon 0/<slot>` que dá certo não imprime nada além do eco e do prompt novo, e o `comando()` cortava justamente a última linha (o prompt); por isso toda placa era tratada como "sem GPON" e a coleta voltava sem ONUs. Agora o teste é feito contra o prompt guardado em `prompt_atual`.
- `agent/tests/test_huawei_status.py`: teste de regressão com o diálogo real da MA5800 (eco + prompt).
- `agent/requirements.txt`: `paramiko` fixado em `3.4.0` (antes `>=3.4.0,<4.0.0`), para manter `ssh-rsa`/`ssh-dss` com OLTs Huawei antigas. Conferido no venv do build: funciona com `cryptography` 50.0.2 (só avisos de depreciação do TripleDES).

**Auditoria:** sem datas com fuso, sem segredos, sem mudança em compose, nginx, models, migrações, build ou instalador. **Bloqueado:** nada.

### [2026-11-09] — Correção da documentação: a produção são Applications do Dokploy, não o `docker-compose.yml`

**Descoberta:** o WhatsApp em produção respondia "container não está respondendo" e o log do Backend mostrava `Failed to resolve 'whatsapp'`. Consultando o Dokploy (só leitura), o projeto "Sistema de Backup" não tem Compose: são os Applications **Backend** (`/server/api`) e **Frontend** (`/server/dashboard`), ambos com build Railpack a partir da `isaque`, mais um Postgres do próprio Dokploy. O `server/docker-compose.yml` nunca foi lido pela produção; por isso o serviço `whatsapp` adicionado nele (entrada "WhatsApp só por QR code", acima) não foi criado.

**Corrigido:** seção 11 (tabela dos serviços reais), estrutura de pastas e diagrama da seção 2, auditoria de merge (o compose não rege a produção), `CLAUDE.md` (nova seção "Produção no Dokploy"; acesso do Claude descrito em `CLAUDE.local.md`, fora do git), skill `gerenciar-containers` (cópias do Claude e do Gemini), `.agents/rules/git-deploy.md` e um aviso no topo do `server/docker-compose.yml`. A IC-015 e o incidente de 06/10 perdem a gravidade de "banco vazio": a troca de volume nunca atingiu a produção.

**Pendente para o WhatsApp funcionar em produção (no Dokploy, a pedido do usuário):** criar um Application "WhatsApp" (`/server/whatsapp`, build pelo Dockerfile, volume em `/data`, `API_KEY` igual à `WHATSAPP_BRIDGE_KEY` do Backend, `INSTANCE_NAME=trilan`, sem domínio) e no Backend definir `WHATSAPP_BRIDGE_URL=http://<appName do WhatsApp>:3000`. Atenção: o Backend tem **duas** linhas `WHATSAPP_BRIDGE_KEY` com valores diferentes; deixar só uma.

### [2026-11-09] — WhatsApp só por QR code: removida a opção de Evolution API externa

**Decisão do usuário:** o WhatsApp passa a funcionar apenas pelo container `whatsapp` com QR code; sem Evolution. **Esta entrada substitui o que as duas entradas de WhatsApp de 09/11/2026 dizem sobre `evolution_*`/`EVOLUTION_*`.**

**Removido:** as chaves `evolution_url`/`evolution_instance`/`evolution_apikey` da tabela `settings` e do `GET/PUT /api/v1/settings` (e os campos de URL/instância/chave no painel); `POST /api/v1/settings/whatsapp/teste`; as variáveis `EVOLUTION_*`; o `environment` do compose local. **Como fica a configuração:** `config.py` ganhou `WHATSAPP_BRIDGE_KEY` (sem ela o WhatsApp fica desligado), `WHATSAPP_BRIDGE_URL` (padrão `http://whatsapp:3000`) e `WHATSAPP_INSTANCE` (padrão `trilan`); a API recebe a chave pelo `env_file` (`server/.env`), sem bloco `environment`. `whatsapp_service.whatsapp_config()` não consulta mais o banco. Rotas, todas só do admin global em `routers/whatsapp_router.py`: `GET /api/v1/whatsapp/conexao` (`configurado`, `disponivel`, `connected`, `numero`, `qr`), `POST /api/v1/whatsapp/desconectar` e `POST /api/v1/whatsapp/teste` (antes em `/settings`). **Painel:** Configurações mostra só o cartão WhatsApp (QR, número conectado, Desconectar e envio de teste, que aparece depois de conectar); avisa quando falta a chave ou o container não responde. As rotas de envio da ponte (`/message/sendText|sendMedia/:instance`) mantêm o formato antigo só por conveniência; o Trilan não depende da Evolution.

**Testado:** 26 testes (WhatsApp, e-mail com imagens e avisos da conta) passam em container; `tsc --noEmit` do painel limpo; com a API recriada, a sessão já conectada seguiu ativa (conferido só em leitura). 

**Produção (mesma data):** `server/docker-compose.yml` ganhou o serviço `whatsapp` (build de `./whatsapp`, sem porta publicada, volume nomeado `whatsapp_auth` para a sessão, `API_KEY: ${WHATSAPP_BRIDGE_KEY:-}`). Nada mais do arquivo foi tocado (nginx `7005:7001` e `pg_data_local` ficaram como estavam). A chave usa `:-`, e não `:?`, para o deploy nunca falhar por falta dela; sem a chave o container `whatsapp` fica ocioso com um aviso no log (em vez de reiniciar em loop) e o WhatsApp fica desligado, sem afetar o resto. A API lê a mesma `WHATSAPP_BRIDGE_KEY` do `.env`.

**Breaking Change:** Não. **Requer, depois do deploy:** definir `WHATSAPP_BRIDGE_KEY` (aleatória, mínimo 16 caracteres) nas variáveis de ambiente do Dokploy, reimplantar, e ler o QR code em Configurações > WhatsApp (a sessão local não vai para o servidor).

### [2026-11-09] — WhatsApp sem servidor externo: container `whatsapp` (Baileys) com conexão por QR code no painel

**Motivo:** o usuário não quer instalar/manter uma Evolution API. Modelo tirado do repositório `isaqueschaffer/BotMercadolivre` (Baileys direto no processo, sessão em volume, QR no dashboard).

**Novo serviço `server/whatsapp/`** (Node 22 + `@whiskeysockets/baileys` ^6.7.16 + express): mantém uma sessão do WhatsApp Web e expõe, só na rede interna do Docker (sem porta publicada), as **mesmas rotas de envio da Evolution v2** (`POST /message/sendText|sendMedia/:instance`, header `apikey`), então `services/whatsapp_service.py` não mudou. Extras: `GET /status`, `GET /qr` (PNG em data URL), `POST /logout` (apaga a sessão e volta a gerar QR) e `GET /health`. Resolve o número com `onWhatsApp` (cobre o 9º dígito dos celulares BR; número sem WhatsApp = 404), usa `fetchLatestBaileysVersion` (o WhatsApp recusa versões antigas do protocolo) e reconecta sozinho (inclusive o reinício que o WhatsApp pede logo após ler o QR). A chave `API_KEY` (≥16 caracteres) é obrigatória e comparada em tempo constante. A sessão fica no volume `whatsapp_auth_local` (`/data/auth`): sem volume, pede QR a cada recriação.

**API:** `routers/whatsapp_router.py`, só admin global: `GET /api/v1/whatsapp/conexao` (`configurado`, `suportado`, `connected`, `numero`, `qr`; `suportado=false` quando o envio usa uma Evolution externa, que não tem `/status`/`/qr`) e `POST /api/v1/whatsapp/desconectar`. **Painel:** o cartão de WhatsApp em Configurações mostra o QR (atualiza a cada 3 s), o número conectado e o botão Desconectar; os campos URL/instância/chave só são preenchidos para usar uma Evolution externa (têm prioridade sobre as variáveis `EVOLUTION_*`).

**Compose:** só `server/docker-compose.local.yml` foi alterado (serviço `whatsapp`, volume `whatsapp_auth_local`, e a API recebe `EVOLUTION_API_URL=http://whatsapp:3000`, `EVOLUTION_INSTANCE=trilan`, `EVOLUTION_API_KEY=${WHATSAPP_BRIDGE_KEY}`). A chave `WHATSAPP_BRIDGE_KEY` fica em `server/.env` (exemplo em `.env.local.example`). **`server/docker-compose.yml` (produção) NÃO foi alterado**: para usar em produção é preciso replicar o serviço, o volume e a variável lá (o push na `isaque` dispara o deploy no Dokploy). Também foi criado `server/dashboard/.dockerignore` (o build do painel tentava copiar `node_modules` da pasta do OneDrive).

**Riscos:** a biblioteca não é oficial; o número pode ser bloqueado pelo WhatsApp e a versão do Baileys pode precisar de atualização quando o protocolo mudar. **Testado:** ponte rodando no compose local (gera QR; 401 sem chave, 503 sem conexão, 404 instância errada), ligação API → ponte e rota `/whatsapp/conexao` conferidas por dentro do container da API, `tsc --noEmit` do painel sem erros. **Não testado:** envio real (depende de ler o QR com um celular).

**Breaking Change:** Não. **Requer:** build do novo container no deploy (quando for levado à produção).

### [2026-11-09] — WhatsApp: os mesmos relatórios e avisos do e-mail, pela Evolution API

**Pedido:** poder cadastrar números de WhatsApp para receber o que hoje sai por e-mail. **Decisões (perguntadas ao usuário):** provedor = Evolution API própria; vão por WhatsApp o relatório de backup, as notificações da conta e os avisos da conta; o número é cadastrado ao lado dos e-mails; formato = texto resumido + imagens das câmeras offline.

**Banco (migração inline em `_MIGRACOES_COLUNAS`, idempotente):** `client_groups.whatsapp_to TEXT[]` (Cliente) e `clients.whatsapp_to TEXT[]` (Máquina), ambos `NOT NULL DEFAULT '{}'`; `contas.whatsapp_contato VARCHAR(30)`. Números guardados só com dígitos e DDI (`5511999998888`): `server/api/whatsapp_numero.py` normaliza e valida (10/11 dígitos sem `+` = Brasil, ganha o 55; com `+` ou `00` vale o DDI informado, 8 a 15 dígitos) e é usado nos validadores Pydantic (`whatsapp_to` em Cliente/Máquina, `whatsapp_contato` em Conta). Número inválido = 422.

**Servidor:** `services/whatsapp_service.py` (config em `settings` com fallback para `EVOLUTION_*`; `POST {url}/message/sendText|sendMedia/{instância}` com header `apikey`; 3 tentativas só em falha de rede/5xx; pausas entre mensagens; nunca levanta exceção) e `services/whatsapp_relatorios.py` (monta o texto resumido reaproveitando os helpers do e-mail: status geral, contagens, só os equipamentos com falha, contagem de câmeras, link de download; envia depois as imagens de referência das câmeras offline, no máximo `MAX_OFFLINE_IMAGES`=10; `disparar_em_segundo_plano` roda numa thread com sessão própria e grava `AgentLog` `whatsapp_sent`/`whatsapp_error`). Pontos de envio: upload do ZIP de máquina sem Cliente (`routers/agent.py`), reenvio do relatório (`routers/backups.py`), fechamento/reenvio da rodada do Cliente (`services/backup_runs.send_run_email`, números do Cliente), notificações de licença e personalizadas (`services/notificacoes._enviar_email`) e avisos de vencimento (`services/avisos_conta.enviar_aviso`), estes dois para o `whatsapp_contato` da conta. O e-mail continua igual: falha ou ausência de WhatsApp nunca afeta o e-mail, e o aviso conta como enviado se saiu por pelo menos um canal. Máquina com Cliente herda os números do Cliente (como os e-mails; `PUT /machines` recusa mudar `whatsapp_to` de máquina vinculada). Rotas novas: `GET/PUT /api/v1/settings` ganham `evolution_url`, `evolution_instance`, `evolution_apikey` (a chave não volta; só `evolution_apikey_configurada`) e `POST /api/v1/settings/whatsapp/teste` (admin global; manda uma mensagem de teste).

**Painel:** Configurações ganha o cartão "WhatsApp (Evolution API)" com botão de teste; campo "WhatsApp do relatório" nos formulários de Cliente e de Máquina (travado na máquina vinculada) e no cartão da Máquina; "WhatsApp de contato" no formulário e no detalhe da Conta; o log da máquina mostra "WhatsApp enviado"/"Erro de WhatsApp".

**Atenção:** as notificações personalizadas continuam com a caixa "enviar e-mail"; o WhatsApp acompanha essa caixa (sai para o número da conta se ele existir). Pré-requisito de operação: servidor Evolution API v2 próprio, com uma instância conectada (QR code) ao número remetente; número não oficial pode ser bloqueado pelo WhatsApp. **Testado:** `tests/test_whatsapp.py` (18 testes: normalização, configuração, envio com retentativas, montagem das mensagens e limite de imagens) e as demais suítes da API rodadas uma a uma em container Python 3.12 (todas passam, exceto `test_storage.py` e `test_galeria_pasta_gravacao.py`, que já falham por variável de ambiente ausente nos próprios testes: `ADMIN_PASSWORD`, `DATABASE_URL`, `SECRET_KEY`); `tsc --noEmit` do painel sem erros. **Não testado contra uma Evolution API real.**

**Breaking Change:** Não (colunas novas com padrão vazio). **Requer:** deploy do servidor e do painel; sem mudança no agente nem no compose.

### [2026-11-09] — Merge auditado do ramo `helena` (39a028a): OLT Huawei e alarmes do DEFENSE (agente 1.1.41)

**Tipo:** merge real (`git merge --no-ff`), sem conflitos; mexeu em `agent/`, então nova versão **1.1.41** (updater.py, installer.iss, package.json), build, release e cadastro (fluxo "merge com a Helena").

**Incorporado:** status das OLTs Huawei (`agent/src/olt/huawei_status.py`, integrado a `status_olt.py`); alarmes das centrais Intelbras cadastradas no DEFENSE (`agent/src/vms/defense_alarmes.py`, `status_alarmes_defense.py`, laço no `service.py`, envio no `api_client.py`); servidor: coluna `nvrs.last_alarm_status` (JSON; modelo `NVR` e migração inline em `_MIGRACOES_COLUNAS`), schemas `StatusAlarmeReport`/`EquipamentoStatusAlarme`, rota do agente `POST /api/v1/agent/defense/alarmes/status` e rota do painel `GET /api/v1/machines/{machine_id}/equipamentos/{id}/alarmes`; painel: `AlarmesModal.tsx`, `EqCard.tsx`, formulário de equipamento, tipos; testes `test_huawei_status.py` e `test_defense_alarmes.py`.
**Verificado e sem problema:** rota do agente filtra pela própria máquina (`machine.id`) e bloqueia conta suspensa; rota do painel recebe `ctx` e usa `_get_machine_or_404` (REGRA-010); `last_alarm_status` gravado em UTC naive (REGRA-001); migração idempotente; compose, nginx, requirements, build.ps1, installer.iss e `.env` intocados; nenhum segredo (só a leitura de `api_key` da configuração do equipamento).
**Bloqueado:** nada.

**Breaking Change:** Não. **Requer:** deploy do servidor e do painel (push em `isaque` dispara o Dokploy; a coluna nova é criada na subida) e atualização OTA do agente.

### [2026-11-09] — Merge auditado do ramo `helena` (04a3f9e): status de OLT VSOL e UNM2000 (agente 1.1.40)

**Tipo:** merge real (`git merge --no-ff`), sem conflitos; mexeu em `agent/`, então nova versão **1.1.40** (updater.py, installer.iss, package.json), build, release e cadastro no painel (fluxo "merge com a Helena").

**Incorporado:** monitoramento de status de OLT da VSOL (novo `agent/src/olt/vsol_status.py`, por HTTP, usando IP/usuário/senha do cadastro do equipamento) e ajustes no status das ONUs da UNM2000 em `status_olt.py`; testes `agent/tests/test_vsol_status.py`; painel: `OltStatusModal.tsx`, `StatusBadge.tsx` e `api/types.ts`.
**Verificado e sem problema:** nenhum arquivo sensível (compose, nginx, models, main.py, requirements, build.ps1, installer.iss, .env) nem rota do servidor no diff; nenhuma data com fuso (REGRA-001); sem segredos reais (só credenciais fictícias nos testes).
**Bloqueado:** nada.

**Breaking Change:** Não. **Requer:** deploy do painel (push em `isaque`) e atualização OTA do agente.

### [2026-11-06] — Merge auditado do ramo `helena` (66c1dc3): notificações do painel

**Tipo:** merge real (`git merge --no-ff`), sem conflitos; só servidor e painel (nenhum arquivo em `agent/`), então sem nova versão do agente, build ou cadastro.

**Incorporado:** sistema de notificações (licença da UNM2000, backup com falha, agente offline e personalizadas recorrentes ou por data): tabelas `notificacoes`, `configuracoes_notificacao` e `notificacoes_personalizadas`, router `/api/v1/notificacoes`, `services/notificacoes.py` (tarefa de fundo a cada 10 min, com e-mail pelos destinatários da Conta), pop-up ao logar e aba Notificações no painel (detalhes nas duas entradas da Helena abaixo).
**Verificado e sem problema:** toda rota nova recebe `ctx` e usa `filtrar_por_conta` (REGRA-010); escrita só com `exigir_admin_conta`; nenhuma data com fuso (REGRA-001); migração inline idempotente (coluna `definicao_id` em `_MIGRACOES_COLUNAS` e recriação de `ck_notificacoes_tipo`), sem alterar `docker-compose`, `nginx`, `requirements` ou `.env`; nenhum segredo.
**Bloqueado:** nada.

**Breaking Change:** Não. **Requer:** deploy do servidor e do painel (o push em `isaque` dispara o Dokploy).

### [2026-11-06] — Notificações: cor por tipo e notificação personalizada (recorrente ou por data)

**Alteração:** tabela nova `notificacoes_personalizadas` (modelo `NotificacaoPersonalizada`: título/mensagem, `enviar_email`, `mostrar_popup`, `ativo`, `modo` RECORRENTE/DATA, `intervalo_dias`, `data_alvo`, `dias_antes`, `ultimo_disparo_em`) e coluna `notificacoes.definicao_id` (FK para ela, `ON DELETE SET NULL`) — migração inline em `main.py` (`_MIGRACOES_COLUNAS` + recriação de `ck_notificacoes_tipo` com o valor `PERSONALIZADA`, já que a tabela `notificacoes` já existia). `services/notificacoes.py` ganhou `verificar_personalizadas`: no modo DATA funciona como a licença (1 notificação aberta, atualizada a cada ciclo; depois que a data passa continua "venceu há N dias" até desativar/apagar — decisão do usuário); no modo RECORRENTE, a cada `intervalo_dias` fecha o alerta anterior e cria um novo (fica histórico). `enviar_email`/`mostrar_popup` não mudam o que é gravado — só o que o router filtra: `GET /notificacoes?apenas_popup=true` (usado pelo pop-up) tira as personalizadas com `mostrar_popup=false`; a aba Notificações sempre mostra todas. CRUD em `routers/notificacoes.py` (`/notificacoes/personalizadas`, ADMIN da conta ou super admin; schemas com validação cruzada por `modo` em `schemas.py`). Painel: cor e ícone por tipo (`utils/notificacoes.ts`: licença=âmbar, backup=vermelho, agente offline=roxo, personalizada=verde — tokens `--warn/--err/--accent/--ok` já existentes), usados no pop-up e na lista; seção "Notificações personalizadas" e `NotificacaoPersonalizadaFormModal.tsx` em `NotificacoesPage.tsx`.
**Decisão (perguntada ao usuário):** depois que a data de uma personalizada por data passa, continua avisando "venceu" (não some sozinha); no modo recorrente cada disparo cria um alerta novo (histórico, não só atualiza um existente); só ADMIN da conta cria/edita/apaga (LEITURA só vê).
**Testado:** no container local — `tests/test_isolamento_contas.py` (11 asserções, sem regressão) + CRUD e os dois modos exercitados via `TestClient` direto contra o Postgres local (criação, validação 422 sem campo obrigatório, disparo do modo DATA na hora, disparo do modo RECORRENTE simulando `agora` adiantado — confirmado o fechamento do alerta anterior e a criação do novo no 2º disparo —, filtro `apenas_popup` excluindo a personalizada com `mostrar_popup=false` da lista do pop-up mas não da aba, e `DELETE` fechando o alerta aberto); dados de teste removidos ao final.
**Breaking Change:** Não. Requer o deploy do servidor (tabela nova + migração da coluna/constraint, ambas idempotentes) e o build novo do dashboard.

### [2026-11-06] — Notificações (licença UNM2000, backup com falha, agente offline): pop-up ao logar + aba configurável

**Alteração:** tabelas `notificacoes` (uma linha aberta por conta/tipo/equipamento; `resolvido_em` fecha sozinha quando a condição deixa de valer) e `configuracoes_notificacao` (liga/desliga por conta e tipo; ausente = ativo), modelos `Notificacao`/`ConfiguracaoNotificacao` (`models.py`) — criadas pelo próprio `create_all` (tabelas novas). Serviço `services/notificacoes.py`: `verificar_licencas_unm2000` (usa `licenca_da_config`; abre/atualiza a notificação enquanto faltar <= 10 dias ou já vencida, e manda 1 e-mail por dia corrido — dedup em `notificacoes.ultimo_email_em` — reaproveitando `services/avisos_conta.destinatarios` e o SMTP de `email_service.py`), `verificar_backups_falhos` (pelo `Machine.last_backup_status`) e `verificar_agentes_offline` (`Machine.last_seen` > 15 min; ignora máquina que nunca conectou). As três rodam a cada 10 min numa tarefa de fundo (`main.py`, mesmo padrão do laço de vencimentos das Contas) chamadas por `verificar_notificacoes`, cada uma isolada por `try/except`. Rotas novas em `routers/notificacoes.py` (tabela na seção 8); painel: `pages/Notificacoes/NotificacoesPage.tsx` (lista + toggle de preferências), `components/NotificacoesPopup.tsx` (pop-up com as notificações abertas, 1 vez por login — `sessionStorage`, limpo em `AuthContext.login`), link "Notificações" no `Sidebar.tsx`.
**Decisão (perguntada ao usuário):** e-mail da licença vai para os mesmos destinatários dos avisos de vencimento da Conta (não um campo novo no equipamento); isolamento por conta igual ao resto do painel — super admin sem conta escolhida fica na conta da plataforma (não vê "todas as contas juntas"; para ver uma conta específica, troca pelo seletor existente, igual Clientes/Máquinas); primeira entrega já cobre os três tipos (licença + backup com falha + agente offline); pop-up aparece a cada login, sem "não mostrar de novo".
**Testado:** `tests/test_isolamento_contas.py` (11ª asserção: conta A vê a sua, conta B não vê, super admin sem conta não vê/ com `X-Conta-ID` vê, `PUT config` exige admin) rodado de ponta a ponta no container local; `services/notificacoes.verificar_notificacoes` chamado contra um OLT real (licença a 5 dias) e confirmada a notificação com o texto certo (e-mail só não saiu por falta de SMTP configurado no ambiente local — tratado sem erro).
**Breaking Change:** Não. Requer o deploy do servidor (tabelas novas, criadas automaticamente) e o build novo do dashboard.

### [2026-11-05] — Merge auditado do ramo `helena` (27670b1) e agente 1.1.39

**Tipo:** merge real (`git merge --no-ff`), sem conflitos; auditado pelo checklist do CLAUDE.md.

**Incorporado:** FiberHome UNM2000 (resolução dos nomes das ONUs, leitura óptica/sinal por PON no modo clássico, status das OLTs), licença da UNM2000 no cadastro (`services/licenca_unm.py`, `licenca` na resposta de `GET .../olt-status`), `EquipamentoFormModal` e `OltStatusModal` do painel, utilitário `baixar_fotos_facial` (script + tela + `build_baixar_fotos.ps1`, para fotos da facial Intelbras), `.gitignore` das pastas de build das ferramentas, material de referência em `legacy/Template OLT FH`.
**Bloqueado/ajustado:** `server/docker-compose.local.yml` voltou a `7001:7001` (a Helena trazia `7005`); `datetime.now(timezone.utc).replace(tzinfo=None)` em `agent/src/olt/unm_telnet.py` virou `datetime.utcnow()` (REGRA-001). O `legacy/Template OLT FH.rar` (binário) entrou junto com a pasta extraída.

**Verificado e sem problema:** nenhuma rota nova (a alteração em `equipamentos.py` só acrescenta `licenca` ao retorno de uma rota que já usa `obter_maquina`; REGRA-010 mantida), nenhum `nginx`/`models`/migração/`requirements`/`.env` alterado.
**Atenção (não bloqueado):** o código do agente traz credenciais padrão da UNM2000 (`SENHA_PADRAO` do MySQL e `ROOT_SENHA`), ambas trocáveis por `TRILAN_UNM_DB_PASS` e `TRILAN_UNM_ROOT_PASS`; já estavam públicas no ramo da Helena.

**Breaking Change:** Não. **Requer:** nova build do agente (1.1.39 em `updater.py`, `installer.iss` e `package.json`).

### [2026-11-04] — Agente 1.1.38: merge com a Helena (status das OLTs UNM2000, backup travado, Digifort por pasta, Defense, imagem da noite dos VMS)

**Incorporado (ramo `helena`, até `a0a5577`):**
1. **Status das OLTs FiberHome da UNM2000 (agente e painel):** nova thread `_olt_loop` (a cada 300 s) consulta por Telnet (porta 23) cada OLT listada em `config_extra.olts` (um IP por linha ou `Nome=IP`) com `telnet_usuario`/`telnet_senha`/`telnet_enable` (`agent/src/olt/unm_telnet.py`). Só comandos de leitura (`dir`, `show version`, `show onu_state`, `show authorization`, `show optic_module`, `show onu active-state all`, `show onu optical-info`, `show card`; `config`/`interface pon`/`exit` só navegam): estado de cada ONU, totais por PON, placas/firmware e sinal óptico (rodízio de até 150 s por ciclo; BOM acima de -25,9 dBm, mesmo corte do Zabbix). Duas famílias de CLI (clássica V104 / AN5516 e `config` V105 / AN6000-AN6001). Nomes das ONUs lidos (só `SELECT`) do MySQL da UNM2000 (`t_ontdevice`, `nomes_db_*` no `config_extra`; nova dependência `pymysql`). Envio por `POST /api/v1/agent/olt/status` → `nvrs.olt_status` (migração inline); painel: `GET .../equipamentos/{id}/olt-status` e `OltStatusModal`.
2. **Senhas dentro do `config_extra` (`services/segredos_config.py`):** `telnet_senha`, `telnet_enable` e `nomes_db_senha` ficam em Fernet (`<campo>_enc`); o painel recebe só `<campo>_definida` (o `NVRResponse` mascara) e campo em branco ao editar mantém a senha; o agente recebe em texto pelo `/agent/config` (`config_extra_para_agente`).
3. **Backup travado:** cada equipamento roda com limite de 2 h (`_executar_com_limite`; passado o limite vira ERRO e o backup segue); o vigia (`_vigia_backup_loop`) reinicia o serviço com backup em andamento há 6 h; o ping passa `backup_ha_min` e o servidor deixa o reinício pelo painel passar quando o backup está há 120 min ou mais (`BACKUP_TRAVADO_MIN`), e o agente então se reinicia à força. `threads_iniciadas` impede threads duplicadas quando o `_run_loop` roda de novo. Equipamento com exceção inesperada vira ERRO em vez de derrubar o backup.
4. **Digifort:** `nvr_cameras.pasta_gravacao` (migração inline) é a chave do vínculo câmera × pasta: aprendida no relatório quando o nome é igual (`aprender_pastas`), passada ao agente em `cameras_config` e usada primeiro no pareamento; a câmera pode ser renomeada na Galeria sem perder o histórico, e o painel mostra o nome da Galeria. Câmera sem IP para o ping sai com comunicação `NAO_VERIFICADO` (não é queda).
5. **Defense:** gravações pela API (`/brms/api/v1.0/SS/Record/QueryRecords`, só consulta); sem câmeras na Galeria o agente descobre todas pela API (o servidor não manda mais as câmeras avulsas da máquina como fallback para DEFENSE).
6. **Imagem da noite das câmeras DIGIFORT/DEFENSE:** thread `_noite_loop` captura ao vivo (RTSP) na janela 19h30–4h, uma vez por noite e por câmera, repetindo as falhas a cada 30 min; o horário da captura ao vivo vai em UTC naive (antes ia a hora local e o painel deslocava).
7. Bandeja: o monitor do serviço é encerrado e recriado junto com o ícone ao reiniciar após erro. SHA-256 em blocos de 1 MB. `legacy/fiberhome_onu_discovery_name.py` (script original do Zabbix) entra e `legacy/digifort_snmp.py` sai.
**Bloqueado/ajustado no merge:**
- `legacy/fiberhome_onu_discovery_name.py` trazia usuário e senha do MySQL da UNM2000 fixos no código: passam a vir de `UNM_DB_USER`/`UNM_DB_PASS`. **A senha continua no histórico do ramo `helena` do repositório público: trocar a senha do usuário `zabbix_reader`.**
- REGRA-001: `datetime.now(timezone.utc).replace(tzinfo=None)` em `unm_telnet.py` e `rtsp_client.py` virou `datetime.utcnow()` (mesmo valor, padrão do projeto).
- O limite de tempo roda o equipamento em outra thread e o nome do equipamento do log remoto é por thread: `_executar_com_limite` repassa o contexto (senão os logs do backup perdiam o equipamento no painel).
- E-mail: com a regra nova de `NAO_VERIFICADO`, o "Resultado do Serviço" e os anexos de câmeras offline passam a seguir o mesmo critério da seção de câmeras (não conta como queda; só a falta de gravação conta).
- Restaurado um comentário apagado em `tray.py`.
**Atenção:** o `NVRResponse` de equipamento DIGIFORT carrega as câmeras da Galeria (com as imagens base64) para trocar os nomes; a listagem de equipamentos de máquina com Digifort grande fica mais pesada. A coleta das OLTs consulta o `/agent/config` a cada 5 min em toda máquina (mesmo sem OLT).
**Arquivos:** agent/service.py, agent/tray.py, agent/requirements.txt, agent/src/application/{api_client.py, backup_job.py, captura_noite_vms.py, estado.py, status_olt.py, webhook_digifort.py, updater.py}, agent/src/olt/{unm_telnet.py, unm_nomes.py}, agent/src/vms/{defense.py, digifort_gravacoes.py}, agent/src/backup/file_manager/{manager.py, copier.py}, agent/src/camera/rtsp_client.py, agent/installer.iss, agent/tests/*, server/api/{main.py, models.py, schemas.py}, server/api/routers/{agent.py, equipamentos.py}, server/api/services/{email_service.py, galeria_vms.py, segredos_config.py}, server/api/tests/*, server/dashboard/src/**, server/dashboard/package.json, legacy/*, PROJECT_SPEC.md.
**Breaking Change:** Não (colunas novas anuláveis; agentes antigos não enviam `backup_ha_min` nem status de OLT).
**Branch:** isaque

### [2026-11-04] — E-mail do relatório seletivo: só os equipamentos que o cliente possui

**Problema:** o e-mail de backup era igual para todos: sempre trazia a seção "Verificação de Câmeras dos CFTVs" (com "Nenhum equipamento do tipo CFTV verificado"), o título fixo "Backup de Equipamentos (NVR, PABX, Mikrotik...)", as linhas "Monitoramento (Câmeras/Gravações): Sem dados" e o assunto "Verificação de câmeras e Backup dos equipamentos", mesmo para cliente sem câmeras.
**Alteração (`services/email_service.py`, decisões do dono):**
1. **Assunto e cabeçalho dinâmicos:** com equipamento de câmeras (`NVR`, `DIGIFORT`, `DEFENSE`, `CAMERA`) continua "Verificação de câmeras e Backup dos equipamentos"; sem, vira "Backup dos equipamentos". O "Serviço executado" cita só os tipos presentes (ex.: "Backup das configurações dos equipamentos (Mikrotik, OLT)."). Os tipos vêm dos resultados da rodada somados aos equipamentos ativos cadastrados nas máquinas (`_tipos_cadastrados`), para o assunto não mudar quando a máquina das câmeras não reporta. Rodapé "Trilan CFTV" → "Trilan" (inclusive nas respostas encadeadas com imagens).
2. **Backup em lista única:** igual a antes, mas o título cita só os tipos presentes, na ordem do painel: `Backup de Equipamentos (NVR/DVR, Mikrotik, PABX)`.
3. **Por máquina:** a seção de câmeras (e a nota das imagens offline, no e-mail da máquina sem Cliente) só aparece se aquela máquina tiver equipamento de câmeras; as linhas "Monitoramento (Câmeras/Gravações)" do "Resultado do Serviço" seguem a mesma regra. A numeração das seções é sequencial (sem câmeras: 1 Backup, 2 Resultado).
4. **Câmeras não verificadas:** equipamento de câmeras em `ERRO` sem lista de câmeras ganha a linha "❌ Câmeras não verificadas (equipamento sem resposta ou falha no login)" e deixa o monitoramento como "Concluída com problemas" (antes contava como zero câmeras e saía "Concluída"). O total da seção passa a ser "Total de equipamentos com câmeras" (antes a conta misturava todos os equipamentos).
Resultado antigo sem `tipo` (reenvio de backup antigo): vale como `NVR` se trouxe câmeras; senão, tipo desconhecido (não entra no título).
**Arquivos:** server/api/services/email_service.py, server/api/tests/test_email_offline_images.py (NVR falso ganha `tipo` e `active`), PROJECT_SPEC.md.
**Breaking Change:** Não (só o texto do e-mail). **Atenção:** o assunto muda para clientes sem câmeras; regras/filtros de e-mail dos clientes baseados no assunto antigo deixam de casar. Só servidor; versão do agente não muda.
**Branch:** isaque

### [2026-10-30] — Agente 1.1.35: laço de atualização OTA (a 1.1.32 não trocava o executável)

**Problema:** publicada a 1.1.34, agentes 1.1.32 baixavam a versão, o `apply_update.bat` trocava a bandeja mas não o serviço, e o serviço voltava na 1.1.32 cerca de 2 min 15 s depois e baixava tudo de novo (~78 MB e ~2 min parado a cada 2,5 min). O processo antigo do `TrilanAgentService.exe` não saía: na OTA o `SvcDoRun` retornava normalmente e o Python esperava threads/pools pendentes; o .bat esperava 90 s, a cópia falhava 15 vezes (arquivo em uso) e o serviço religava a versão antiga. Mitigação na hora: 1.1.33 e 1.1.34 desativadas no painel (só a 1.1.32 ativa).
**Alteração:**
1. **Servidor:** `GET /agent/update-check` oferece a atualização à mesma máquina no máximo 1 vez por hora (dicionário em memória; a API roda com um worker). Vale para os agentes antigos, que pedem a atualização logo ao iniciar.
2. **Agente (`service.py`):** depois de baixar a atualização, o serviço avisa `SERVICE_STOPPED` ao Windows e sai com `os._exit(0)`, sem esperar threads e pools (avisar antes evita a recuperação do Windows religar a versão antiga).
3. **Agente (`updater.py`):** o `.bat` espera até ~45 s o processo antigo sair e, se não sair, roda `taskkill /F /IM TrilanAgentService.exe` (sem `/T`, porque o .bat é filho do serviço) antes de copiar. A versão recebida do servidor entra no `.bat` só com `[0-9A-Za-z._-]` (até a 1.1.34 entrava sem filtro e virava comando).
4. **Passagem 1.1.32 → 1.1.35 sem ir às máquinas (servidor):** o `.bat` dos agentes < 1.1.35 é gerado pela versão instalada e grava a versão sem filtro na 2ª linha. Para eles o `update-check` devolve `version` = `1.1.35` + `COMANDOS_ENCERRAR_PROCESSO_ANTIGO` (espera 25 s, `sc stop`, `taskkill /F /IM TrilanAgentService.exe`, registra no `atualizacao.log`), que encerra o processo preso antes da cópia. Agentes >= 1.1.35 recebem a versão pura. Linha testada no `cmd` com os comandos neutralizados.
5. **Piloto:** `OTA_PILOTO_MAQUINAS` com o ID da máquina do log do laço; com IDs no conjunto, só elas recebiam atualização. Confirmado em 30/10/2026 11:27–11:28: a máquina saiu da 1.1.32, executou os comandos do item 4 (sem laço, sem erro) e chegou em "Versão atual (1.1.35) está atualizada." Conjunto esvaziado no mesmo dia, liberando para as 122 máquinas.
**Arquivos:** `server/api/routers/agent_update.py`, `agent/service.py`, `agent/src/application/updater.py`, `agent/installer.iss`, `server/dashboard/package.json`, `PROJECT_SPEC.md`.
**Breaking Change:** Não. **Atenção:** o .bat é gerado pela versão instalada, então as correções 2 e 3 só valem a partir da 1.1.35; a passagem 1.1.32 → 1.1.35 depende do item 4 (com o limite do servidor, no máximo uma tentativa por hora por máquina).
**Branch:** isaque

### [2026-11-03] — Agente 1.1.37: travamento do serviço pelo log remoto (causa real do "offline")

**Problema:** desde a 1.1.32 o serviço travava por inteiro: ping, presença, backup, OTA, comandos da bandeja e a própria parada do serviço. Em `log_remoto.ManipuladorLogRemoto.__init__`, `self.lock = threading.Lock()` substituía o lock reentrante (`RLock`) do `logging.Handler`, que o `handle()` já segura durante o `emit()`; o `emit()` fazia `with self.lock:` de novo e a thread travava para sempre. Gatilho: a primeira linha de aviso/erro, ou marcada `enviar_servidor` (ex.: "INICIANDO BACKUP"), depois que a thread de logs instala o handler. Cada thread que registrasse log depois gravava a linha no `servico.log` (o FileHandler vem antes) e travava em seguida — por isso o log terminava com uma última linha de cada thread e sem "ENCERRADO" após "Parada solicitada.". O laço de OTA (1.1.32→1.1.34) reiniciava as máquinas a cada 2,5 min e escondia o problema; com a 1.1.35 elas travaram no backup agendado das 23:00 de 30/10. Na 1.1.35 o ping de rotina não gera log, então a thread de ping seguia pingando até receber uma instrução (por isso parte das máquinas continuava online). A suspeita de rede/DNS registrada na 1.1.36 estava errada: a falha de conexão na porta 7001 era só mais um gatilho (linha de erro).
**Alteração:** `agent/src/application/log_remoto.py`: a fila e a deduplicação usam um lock próprio (`trava_fila`); o `self.lock` do handler não é mais sobrescrito. Base da 1.1.36 mantida (sem as correções da auditoria 1.1.34).
**Arquivos:** agent/src/application/log_remoto.py, agent/src/application/updater.py, agent/installer.iss, server/dashboard/package.json, PROJECT_SPEC.md.
**Breaking Change:** Não. **Atenção:** máquinas travadas na 1.1.32–1.1.36 não verificam atualização (a thread principal está presa) e só recebem a 1.1.37 depois que o serviço for reiniciado (reinício do Windows ou `taskkill /F /IM TrilanAgentService.exe` + `sc.exe start TrilanAgentNVR` como administrador); depois disso, a verificação de atualização logo no início pega a 1.1.37 antes do primeiro gatilho, a não ser que uma linha de erro venha antes.
**Branch:** isaque

### [2026-11-03] — Agente 1.1.36: volta à base da 1.1.33, reaplicando só o fix do laço OTA

**Problema:** depois da 1.1.35 ir para as 122 máquinas, várias passaram a aparecer offline no painel por horas/dias (ping, presença e backup silenciosos ao mesmo tempo). Revisado o diff 1.1.33→1.1.35 inteiro: nenhuma regressão óbvia de travamento foi encontrada (as mudanças da auditoria 1.1.34 são majoritariamente correções de robustez, não causas de travamento) — o padrão de silêncio em todas as threads juntas é mais consistente com instabilidade de rede/DNS do hostname `publico.suportetrilan.com.br:7001` (usado por parte das máquinas, as com `agent.conf` mais antigo) do que com o código do agente. Mesmo assim, a decisão foi voltar a um ponto de partida mais simples.
**Alteração:** `agent/` revertido ao estado da 1.1.33 (commit `53dbaa2`), perdendo portanto as 19 correções da auditoria (changelog de 2026-10-29) e os ajustes posteriores de telemetria/codificação/dependências fixas. Reaplicado por cima, isoladamente:
1. **Laço de atualização OTA** (changelog de 2026-10-30, itens 2 e 3): `service.py` sai com `os._exit(0)` após `SERVICE_STOPPED` ao aplicar a atualização; `updater.py` espera ~45 s o processo antigo encerrar e, se não encerrar, mata à força antes de copiar.
2. **Versão filtrada no `.bat`** (changelog de 2026-10-30, item do `2696570`): a string de versão recebida do servidor só entra no `.bat` com `[0-9A-Za-z._-]`, mesmo não sendo mais estritamente necessário para agentes >= 1.1.35 (o servidor já não envia o payload de comandos para eles) — mantido como segurança em profundidade.
3. **URL padrão do instalador:** mantida `http://publico.suportetrilan.com.br:7001` (valor original da 1.1.33). Cheguei a trocar para `https://server.suportetrilan.com.br` por suspeitar dessa URL na instabilidade observada, mas o usuário confirmou que o servidor está na mesma rede de quem testa e que a URL funciona normalmente de fora da rede — revertido a pedido dele.
4. **Build:** mantido `py -3.14` fixo e `pyinstaller==6.22.3`/`pywin32==312` pinados em `build.ps1` (só infraestrutura de build, sem efeito no comportamento do agente).
**Arquivos:** agent/service.py, agent/src/application/updater.py, agent/installer.iss, agent/build.ps1, e os demais arquivos de `agent/` revertidos ao estado da 1.1.33 (ver changelog de 2026-10-29 para a lista completa do que se perde).
**Breaking Change:** Sim, comportamental: volta a perder as 19 correções da auditoria 1.1.34 (status de NVR/Intelbras, resiliência por equipamento, Defense IA via API, telemetria, etc. — ver changelog de 2026-10-29). **Pendente:** a causa real do "offline" (suspeita de rede/DNS em `publico.suportetrilan.com.br:7001`) não foi investigada a fundo nem corrigida nesta entrega; se o problema persistir na 1.1.36, a causa não é o código revertido.
**Branch:** isaque

### [2026-10-29] — Agente 1.1.34: correções da auditoria do agente 1.1.33 (19 itens)

**Alteração:** correções dos 19 problemas encontrados na auditoria do agente 1.1.33.
1. **NVR fora do ar/senha errada não aparece mais como OK.** `motorola/cameras.py`: login falho = `(None, None)`; logou e não achou câmeras = `({}, sessão)`. `intelbras/cameras.py`: `None` quando nenhuma das consultas CGI (ChannelTitle, RemoteDevice) respondeu HTTP 200; `{}` quando respondeu sem câmeras. `factory.py`: Motorola sem sessão e Intelbras sem CGI nem ISAPI viram `DESCONHECIDO`, e o `processar_nvr` devolve ERRO "NVR INACESSIVEL ou falha no login" (antes: Motorola `SEM_ARQUIVOS`, verde no painel; Intelbras `PARCIAL`). `api_client.post_report` manda `cameras: null` quando o equipamento não informou câmeras (antes `[]`, que apagava a lista no servidor). Servidor (`routers/agent.py`, `receive_backup_report`): ERRO com `cameras` nulo ou vazio (cobre agentes antigos) e lista anterior não vazia grava uma cópia com `status_comunicacao`/`status_gravacao` = `NAO_VERIFICADO` e `online` nulo, mantendo os demais campos (`offline_desde`, `offline_desde_aprox`, `imagem_noite`, `mapa`...); o `nvr_results` do backup (base do e-mail) não muda e segue sem câmeras para esse equipamento. `camera_offline.py` trata `NAO_VERIFICADO` como estado incerto (mantém a marca `offline_desde`; a presença seguinte volta a ONLINE/OFFLINE) e os widgets do dashboard o contam como "não online", como já faziam com `ERRO_COMUNICACAO`; o `StatusBadge` já o mostra como "Não Verificado".
2. **Um equipamento com erro não derruba mais o backup da máquina.** `backup_job.run_backup`: exceção no processamento de um equipamento (inclusive pasta final e ZIP interno) vira `{"status": "ERRO", "cameras": None}` com o traceback no log, e o backup segue. `copier.copy_file`: a limpeza do temporário funciona para pasta (Digifort) e arquivo e nunca levanta exceção. `file_manager/manager.py`: `parse_config_extra` no lugar de `equipamento.get("config_extra", {})` (quebrava com `None`) e saiu o ramo morto do DEFENSE, que lia a `pasta_origem` como CSV. `vms/defense.py`: leitura da pasta de origem (`exists`/`iterdir`/`stat`) protegida (erro = ERRO com as câmeras já montadas).
3. e 11. **Defense IA: status real, gravação com o significado do NVR e presença pela API.** Com a API sem resposta, o plano B lê o CSV do webhook (`config_extra.caminho_log_csv` ou o padrão `C:\Relatorios_Defense\status_cameras.csv`), nunca a `pasta_origem` (pasta dos backups); câmera sem informação fica `online: null`, `ERRO_COMUNICACAO` (antes todas viravam online com 15 dias de gravação inventados). Sem dado de gravação da API, a câmera fica `NAO_VERIFICADO` (total 0, mapa vazio), nada é deduzido do estado online. `consultar_gravacoes_defense_api`: HTTP diferente de 200, JSON inválido, resposta sem `data`, erro de rede ou canal sem código = `NAO_VERIFICADO`; resposta válida sem registros = `SEM_GRAVACAO`; `COM_GRAVACAO` só se HOJE tem gravação (como no `factory.py`), com mapa, total e dias cobrindo os 15 dias. Se a página de 1000 registros vier cheia e sem hoje, consulta só o dia de hoje (falha nessa consulta = `NAO_VERIFICADO`). Presença: nova `coletar_presenca_defense` (só handshake, login e árvore de dispositivos, `incluir_gravacoes=False`, sem RTSP), com o mesmo casamento de nomes do backup (`_casar_cameras_defense`: Galeria primeiro, senão as câmeras da API), só câmeras com online True/False; API sem resposta não envia nada; a presença não lê mais o CSV.
4. **UNM2000:** a exportação na hora aceita `trigger` `manual` (bandeja) e `manual_dashboard` ("backup agora" do painel e "Iniciar fila" do Cliente); o agendado continua sem exportação.
5. **Mikrotik e OLT Huawei** devolvem o nome original do equipamento no resultado (o sanitizado fica só nos arquivos); antes o servidor não achava o equipamento e gravava tipo "NVR".
6. **Status geral do backup:** `SEM_ARQUIVOS` conta como OK (mesmo `_OK_STATUSES` de `backup_runs.py`); máquina só com OK e Motorola deixa de sair PARTIAL. ERROR continua sendo "todos ERRO".
7. **Threads únicas:** ping, presença e envio de logs são iniciadas uma vez por processo (o laço de resiliência do `SvcDoRun` criava mais três a cada erro). O horário recebido do servidor é validado (hora 0-23, minuto 0-59) na leitura inicial e na ressincronização; inválido = erro no log e 02:00.
8. **Teste RTSP durante o backup:** a `rtsp_task` é disparada direto na thread de ping (`_ping_loop`), ao receber a resposta; saíram os disparos do `_process_ping_responses` (inclusive o da drenagem), que só rodavam com o laço principal livre (o servidor desiste em 55 s).
9. **RTSP ao vivo do canal 1 de NVR Motorola** (`rtsp_client.test_rtsp_camera`): o ramo de NVR (`/chID={canal}&streamType=main` primeiro) vale para Motorola sem `direct_camera`, com canal e (sem `stream_principal` OU canal > 1); antes o canal 1 caía no ramo de câmera avulsa e o limite de 4 URLs cortava o `chID=1`. No ramo de câmera avulsa, com canal, `/chID={ch}&streamType=main` entra logo após `/profile1`. Canal não numérico não levanta exceção.
10. **Intelbras: estado real das câmeras** pela CGI `LogicDeviceManager.cgi?action=getCameraState&uniqueChannels[0]=-1` (Digest; `Connected` = online, `Disconnected` = offline, outro valor/erro/canal ausente = desconhecido); antes toda câmera habilitada era "online". Canal analógico (ChannelTitle) = desconhecido. A consulta só é feita quando há câmeras IP. **Precisa de validação num NVR Intelbras real** (formato da resposta não conferido em equipamento). Nota da planilha ajustada ("A configuração lida pelo CGI não informa...").
12. **Log:** ping sem instrução não é mais registrado (só com restart/backup/rtsp_task, pelo `_resumo_ping`, e a volta do servidor); falhas seguidas de ping registram a primeira e depois no máximo uma linha a cada 10 min com a contagem. `log()` só manda ao Log de Eventos do Windows os erros e as marcas de início/parada do serviço. Rotação simples na inicialização: `servico.log` acima de 10 MB vira `servico.1.log`.
13. **OTA:** falha de certificado (SSL) no `update-check` vira `logger.error` com mensagem clara (certificado inválido na URL do servidor; atualização automática desativada até corrigir a URL em `agent.conf`), que chega aos logs do painel; a verificação do certificado continua ligada. As outras falhas seguem como aviso.
14. **Instalador:** URL padrão `https://server.suportetrilan.com.br` (antes `http://publico.suportetrilan.com.br:7001`).
15. **Webhook do Defense:** escuta só em `127.0.0.1:8181` (antes `0.0.0.0`, sem autenticação) e interpreta o `status` por comparação exata, sem maiúsculas/minúsculas (`ok`, `online`, `normal`, `restaurada`, `restaurado`, `restore`, `restored` ou começando com `restaura`); antes "broken" virava OK por conter "ok". **Atenção:** o Defense IA precisa chamar o webhook na mesma máquina do agente.
16. **Senha errada não mantém o NVR bloqueado:** a presença põe em espera crescente (por nome + IP) o NVR/DEFENSE sem resposta: pula 5, 10, 20, 40 e depois 60 min a cada falha seguida e zera na primeira leitura com sucesso. DEFENSE sem senha da API não é consultado.
17. **Fuso da recuperação de backup:** o agente manda `utc_offset_min` na telemetria (`time.localtime().tm_gmtoff // 60`); o servidor usa o do ping ou, se ausente, o de `machine.telemetry` (inteiro de -720 a 840; senão -180) e calcula tudo naive (`datetime.utcnow()` + deslocamento) para "agora", o horário agendado de hoje e a data do `last_backup_at`. Saiu o `timezone(timedelta(hours=-3))` (REGRA-001: a exceção documentada do `ping_agent` foi removida). Máquina em outro fuso deixa de receber dois backups por noite.
18. **Codificação explícita** (Python 3.15 muda o padrão): `servico.log` em `cp1252` com `errors="replace"` (formato que a bandeja lê); saída do `sc.exe` na bandeja e o `apply_update.bat` do OTA em `oem` com `errors="replace"`.
19. **Dependências fixas:** `agent/requirements.txt` com `==` (requests 2.34.2, pyzipper 0.4.0, pycryptodome 3.24.0, pywin32 312 no lugar de `pypiwin32>=223`, pystray 0.19.5, Pillow 12.3.0, paramiko 3.5.1, pyftpdlib 2.2.0, imageio-ffmpeg 0.6.0, psutil 7.2.2, GPUtil 1.4.0, pysnmp 7.1.30, openpyxl 3.1.5); `build.ps1` cria o venv com `py -3.14` e instala `pyinstaller==6.22.3` e `pywin32==312`.

Testes do Defense ajustados ao comportamento novo (`agent/tests/test_defense_api.py`: gravou ontem e não hoje = `SEM_GRAVACAO`; câmera sem dado de gravação = `NAO_VERIFICADO`). Nenhuma suíte foi executada nesta entrega (só `py_compile` dos arquivos alterados).
**Precisa de teste em equipamento real:** item 9 (canal 1 de NVR Motorola ao vivo pelo painel), item 10 (`getCameraState` num Intelbras), presença do Defense pela API (itens 3 e 11) e o plano B pelo CSV, a espera crescente da presença com senha errada (item 16) e a recuperação de backup com `utc_offset_min` (item 17).
**Arquivos:** agent/service.py, agent/tray.py, agent/build.ps1, agent/installer.iss, agent/requirements.txt, agent/src/application/{api_client.py,backup_job.py,presenca_cameras.py,updater.py,webhook_defense.py}, agent/src/backup/file_manager/{copier.py,manager.py}, agent/src/camera/rtsp_client.py, agent/src/mikrotik/routeros.py, agent/src/nvr/{factory.py,intelbras/cameras.py,intelbras/planilha.py,motorola/cameras.py}, agent/src/olt/{huawei_active.py,unm2000.py}, agent/src/vms/defense.py, agent/tests/test_defense_api.py, server/api/routers/agent.py, server/dashboard/package.json, PROJECT_SPEC.md

**Breaking Change:** Não. Os campos novos são opcionais: o servidor aceita `cameras: null` e `[]` e, sem `utc_offset_min`, usa -180 como antes; agentes < 1.1.34 seguem funcionando (e passam a ter a lista de câmeras preservada no ERRO). **Atenção:** webhook do Defense só local (item 15). **Requer:** deploy do servidor e a versão 1.1.34 do agente (build, release e cadastro no painel, fora desta entrega).
**Branch:** claude/auditoria-agente-1.1.34

### [2026-10-29] — Agente 1.1.33: merge com a Helena (Intelbras Defense IA via API REST)

**Incorporado (commit `42271ff` do ramo `helena`):** o status e o histórico de gravações das câmeras do DEFENSE passam a vir da API REST do Defense IA (`agent/src/vms/defense.py`: login com assinatura MD5 em duas etapas, `X-Subject-Token`, árvore de câmeras e gravações dos últimos 15 dias; porta em `config_extra.porta_api`, padrão 4433), com o CSV do webhook como plano B quando a API não responde. O backup em si segue igual (copia o arquivo mais recente de `pasta_origem`; sem pasta, cai no dump MySQL). Testes novos em `agent/tests/test_defense_api.py`. No painel, o formulário do DEFENSE pede IP/host, usuário (padrão `system`), senha da API e porta (`EquipamentoFormModal.tsx`, `utils.ts`, `types.ts`); na edição, senha em branco é descartada (a salva é mantida).
**Atenção:** o usuário e a senha do equipamento DEFENSE passam a ser os da API; no modo 2 (dump MySQL, sem `pasta_origem`) o agente reaproveita esse mesmo usuário/senha como credencial do MySQL, que antes era o par fixo `defense`/`defense`. Quem usar o dump precisa de `pasta_origem` ou de ajuste.
**Auditoria:** sem alteração em compose, nginx, models, migrações, requirements, build.ps1, installer.iss ou `.env`; sem rotas de servidor (REGRA-010 não se aplica); só `datetime.now()` sem fuso (REGRA-001 ok); sem segredos (senha e IPs fictícios só nos testes). Nada foi bloqueado. Merge automático, sem conflito.
**Arquivos:** agent/src/vms/defense.py, agent/tests/test_defense_api.py, server/dashboard/src/{api/types.ts,pages/Machines/MachineDetail/utils.ts,pages/Machines/MachineDetail/components/EquipamentoFormModal.tsx}, updater.py, installer.iss, server/dashboard/package.json

**Breaking Change:** Não para DEFENSE com `pasta_origem` (a maioria); equipamentos antigos sem senha de API continuam só com o CSV. **Requer:** a versão 1.1.33 cadastrada no painel; DEFENSE novo precisa de IP, usuário e senha da API.

### [2026-10-29] — Agente 1.1.32: log do agente visível no painel, por máquina

**Alteração:** o log do agente deixa de existir só no cliente (`C:\ProgramData\Trilan NVR Backup Agent\logs\servico.log`). Um handler no logger raiz (`agent/src/application/log_remoto.py`, instalado pela thread `_logs_loop` em `service.py`) enfileira os avisos e erros (WARNING/ERROR, com traceback) e os marcos do backup (início, fim, resultado de cada equipamento, marcados com `extra={"enviar_servidor": True}`) e os envia em lote a cada 20 s para `POST /api/v1/agent/logs`. Fila local de 500 itens (servidor fora do ar não perde o recente), deduplicação de 10 min para o mesmo aviso, equipamento atribuído por contexto de thread (`equipamento_atual`) ou por `extra`. Segredos são ocultados antes do envio (senha em URL, `password=`/`senha`/`token`/`api_key`..., e a `api_key` do agente). O envio nunca chama `logging.error` (evita laço).
**Servidor:** `agent_logs` ganha `nivel` e `equipamento` (migração inline e índice `(client_id, created_at)`). Nova rota `POST /api/v1/agent/logs` (autenticada como máquina, só grava na própria máquina; o horário vem de `segundos_atras`, REGRA-005; aceita conta bloqueada). `GET /machines/{id}/logs` ganha filtros `nivel`, `q`, `equipamento` e `limit` até 500 (isolamento por conta inalterado, REGRA-010). `email_error` passa a nível `ERROR`.
**Retenção (REGRA-006 alterada, a pedido do usuário):** 30 dias por máquina e o ping não conta no limite (ping: 50 mais recentes; demais eventos: 30 dias e no máximo 5000). Antes eram 50 logs incluindo ping, e um erro sumia em ~12 min. Nova função `podar_logs` em `services/agent_logs.py`.
**Painel:** o card "Eventos do Agente" da Máquina ganha filtro por nível (todos / só erros / avisos e erros), por equipamento e busca por texto (debounce de 400 ms), badge de nível, chip do equipamento, "Ver mais" (de 100 até 500), e a linha expande para mostrar a mensagem completa com botão Copiar.
**Fora do escopo:** tela geral de erros de todas as máquinas e alerta por e-mail.
**Arquivos:** server/api/{models.py,main.py,schemas.py}, server/api/services/agent_logs.py (novo), server/api/routers/{agent.py,machines.py,backups.py}, server/api/services/backup_runs.py, server/dashboard/src/api/{client.ts,types.ts}, server/dashboard/src/pages/Machines/MachineDetail/{index.tsx,components/AgentLogs.tsx}, agent/src/application/{log_remoto.py (novo),api_client.py,backup_job.py,presenca_cameras.py}, agent/service.py, updater.py, installer.iss, server/dashboard/package.json, PROJECT_SPEC.md

**Breaking Change:** Não (colunas novas com padrão; agentes antigos continuam funcionando, só não enviam log). **Requer:** deploy do servidor/painel e a versão 1.1.32 do agente cadastrada no painel para os logs começarem a chegar.

### [2026-10-29] — Agente 1.1.31: tempo que cada câmera está offline ("offline há 3h", "offline há 5 dias")

**Alteração:** o agente passa a avisar o servidor, a cada 5 minutos, se cada câmera está online ou offline (`agent/src/application/presenca_cameras.py`, thread `_presenca_loop` em `service.py`, `send_presenca_cameras` em `api_client.py`). NVR (Hikvision/Intelbras/Motorola): `buscar_cameras`, só câmeras com estado conhecido; NVR inacessível não é reportado (estado desconhecido não é offline). DIGIFORT: lê `_ultimo_status_cameras` (ping ICMP a cada 60 s). DEFENSE: CSV do webhook. Pula o ciclo com backup em andamento; espera inicial de 90 s.
**Servidor:** nova rota `POST /api/v1/agent/cameras/status` (autenticada como máquina; só toca equipamentos DA máquina; 403 com conta bloqueada; limites de 200 equipamentos e 1000 câmeras no schema). Novo `services/camera_offline.py`: guarda `offline_desde` (UTC naive, `AAAA-MM-DDTHH:MM:SS`) e `offline_desde_aprox` por câmera dentro de `nvr.last_recording_status` (sem coluna nova); a marca nasce na queda, some ao voltar ONLINE e é mantida em estado incerto. Câmera que já estava offline sem marca (dado anterior) ganha `offline_desde` = agora − 1 dia com `offline_desde_aprox` (aparece como "há mais de 1 dia" e segue contando). O relatório de backup (`receive_backup_report`) aplica a mesma lógica e leva `offline_desde` para o `nvr_results` do e-mail. Efeito colateral útil: `status_comunicacao` e os contadores online/offline do widget passam a atualizar a cada ~5 min, não só no backup diário.
**Onde aparece (só nas offline):** widget Câmeras do dashboard (`offline_segundos`/`offline_aprox` em `construir_cameras`, vale no link público), galeria de câmeras do NVR (`NVRCameraResponse`) e linha da câmera offline no e-mail ("— offline há 3h"). Texto idêntico em `formatar_offline_ha` (Python) e `fmtOfflineHa` (`utils/date.ts`): `há 40 min`, `há 3h`, `há 5 dias`, `há mais de 1 dia`.
**Atenção:** o NVR Motorola faz login a cada 5 minutos para ler o estado das câmeras (o backup já faz isso uma vez por dia); observar se o equipamento aceita. A versão do agente precisa ser cadastrada no painel para chegar às máquinas.
**Arquivos:** server/api/services/camera_offline.py (novo), schemas.py, routers/agent.py, routers/equipamentos.py, services/dashboards/widgets.py, services/email_service.py, server/dashboard/src/utils/date.ts, pages/Dashboards/types.ts, pages/Dashboards/widgets/CamerasWidget.tsx, api/types.ts, pages/Machines/MachineDetail/components/NVRCamerasGalleryModal.tsx, agent/src/application/presenca_cameras.py (novo), api_client.py, service.py, updater.py, installer.iss, server/dashboard/package.json, PROJECT_SPEC.md

**Breaking Change:** Não. **Requer:** deploy do servidor/painel e nova versão do agente (1.1.31) cadastrada para o tempo ficar em horas; sem ela o tempo só avança a cada backup diário.

### [2026-10-29] — Imagens de referência das câmeras também em arquivo, na pasta de backup do Cliente

**Alteração:** a imagem de referência (`nvr_cameras.perfect_image_base64`) passa a ser gravada também em arquivo, FORA da pasta das máquinas: `BACKUP_STORAGE_PATH/<CLIENTE>_<uuid>/imagens das câmeras/<MÁQUINA>/<NVR>/<CÂMERA>.jpg` (Máquina sem Cliente: `_sem_cliente/imagens das câmeras/...`). Nomes legíveis, sem UUID (`_nome_legivel` mantém espaços e acentos); duas câmeras com o mesmo nome no NVR viram `<nome> (canal N)`; extensão pela assinatura dos bytes (`.jpg`, `.png`, `.webp`).
**Regras:** só a referência vai para arquivo (a imagem da noite não); o banco continua com o base64, então e-mail de câmera offline, galeria e API não mudam. Na subida do servidor, `sincronizar_imagens_existentes` grava as imagens que já estão no banco (em segundo plano, em lotes, sem regravar arquivo idêntico). Gravação atômica (`.part` + `replace`).
**Acompanham renomeação/troca:** renomear a Máquina, o NVR ou a câmera move a pasta/arquivo; vincular/desvincular a Máquina de um Cliente e excluir o Cliente movem a pasta de imagens da Máquina para a pasta do novo Cliente (ou `_sem_cliente`); excluir a Máquina move as imagens para `lixeira/imagens das câmeras/`. Excluir câmera ou NVR NÃO apaga os arquivos (ficam como cópia de backup). Renomear o Cliente já renomeia a pasta inteira.
**Limites conhecidos:** a câmera de NVR comum renomeada só pelo relatório do agente (`routers/agent.py`) reflete o nome novo no arquivo na próxima gravação da referência ou na próxima subida do servidor; a sincronização do OneDrive (`robocopy /XO`) não apaga na nuvem o que foi renomeado aqui.
**Arquivos:** server/api/services/storage_service.py, main.py, routers/equipamentos.py, routers/machines.py, routers/customers.py, PROJECT_SPEC.md

**Breaking Change:** Não. **Requer:** só o deploy do servidor (sem nova versão do agente nem do painel).

### [2026-10-27] — Infraestrutura: limpeza, Samba e sincronização dos backups com o OneDrive (registro, sem código)

**Tipo:** operação de infraestrutura feita fora do repositório (servidor Linux do Dokploy e máquinas Windows); registrada aqui para referência. Nenhum arquivo de código foi alterado.

- **Limpeza:** 7 pastas órfãs de teste (`Teste_*`, UUIDs sem registro em `clients`) removidas de `/opt/trilan/backups` (bind-mount de `/data/backups` da API), com confirmação do usuário; as pastas dos clientes reais foram mantidas.
- **Samba:** a seção `[backups]` do `/etc/samba/smb.conf` passou a usar `force user = root`, `force group = root`, `create mask = 0777` e `directory mask = 0777`, e a pasta recebeu `chmod -R 777`. Causa: a API roda como `root` no container e grava `root:root` (755), o que impedia o usuário `trilan` do compartilhamento de apagar pelo Windows. Backup do arquivo original em `smb.conf.bak`.
- **OneDrive:** o `rclone` direto no Linux foi descartado (o Entra ID da Trilan exige consentimento de administrador para apps de terceiros); foi revertido por completo. A sincronização roda no Windows: tarefa agendada `Trilan_Sync_Backups_OneDrive` (de hora em hora) executa `C:\TrilanSync\sync_backups_onedrive.ps1`, que copia `\\<servidor>\backups` com `robocopy /E /XO /R:3 /W:5` para a pasta `Arquivos de Admin - Backups Clientes` do OneDrive da Trilan; o cliente oficial do OneDrive envia para a nuvem. Carga inicial: 447 arquivos, 4,835 GB, 0 falhas.
- **Servidor Windows 24h:** o erro 1219 do `net use` (conexão anterior ao mesmo IP com outro usuário) foi resolvido com `net use * /delete /y` antes de reconectar.
- **Pendências conhecidas (decisão do dono: manter como está):** os scripts `sync_backups_onedrive.ps1` e `instalar_no_outro_servidor.ps1` citados no relatório não estão em `tools/` do repositório; a credencial do compartilhamento aparece em texto puro nesses scripts; o Samba com `force user = root` e `777` dá escrita total a quem autentica. O relatório completo (`RELATORIO_SINCRONIZACAO_BACKUPS.md`) fica só na máquina local, fora do git, por conter essa credencial e o repositório ser espelhado em um público.

**Breaking Change:** Não. **Requer:** nada no código; nova build do agente não é necessária.

### [2026-10-29] — Merge auditado do ramo `helena` (4198296) e agente 1.1.30

**Tipo:** merge real (`git merge --no-ff`), com 3 conflitos de texto resolvidos mantendo os dois lados; auditado pelo checklist do CLAUDE.md.

**Incorporado:** leitura de gravações do Digifort pelos índices `.dix` (`agent/src/vms/digifort_gravacoes.py`, mapa com `▒` e `·`), monitoramento por ping ICMP, status das câmeras em qualquer desfecho do backup, planilha das câmeras obrigatória no formulário do Digifort, coluna "Pasta de gravação" no modal de Gravação e `▒` como "gravou hoje" no e-mail (detalhes nas entradas da Helena abaixo).
**Conflitos:** `PROJECT_SPEC.md` (entradas dos dois lados mantidas), `types.ts` (`dias_gravados` e `pasta_gravacao` juntos) e `RecordingModal.tsx` (coluna "Pasta de gravação" + "Dias gravados" reais da 1.1.29; o Digifort, sem `dias_gravados`, continua com `N/15`).

**Verificado e sem problema:** nenhuma rota nova (REGRA-010 não afetada), nenhum `compose`/`nginx`/`models`/migração/`requirements`/`.env`/binário alterado, nenhum segredo; os únicos `datetime.now()` são naive e só do agente (REGRA-001).

**Breaking Change:** Não. **Requer:** nova build do agente (1.1.30 em `updater.py`, `installer.iss` e `package.json`).
**Branch:** isaque

---

### [2026-10-29] — Digifort: o status das câmeras e a gravação saem em qualquer desfecho do backup

**Alteração:** o bloco que calcula o status das câmeras do Digifort (ping, tempo de gravação pelos índices e pasta usada) ficava dentro do caminho "backup da configuração copiado agora" de `FileManager.process_equipment`. Quando o backup era `BACKUP_ANTIGO`, `JA_PROCESSADO` ou `NAO_ENCONTRADO` (o normal em testes repetidos e sempre que o Digifort não gerou backup novo no dia), o resultado voltava com `cameras: None`; o agente envia `r.get("cameras") or []` e o servidor, ao receber lista vazia, **substituía o `last_recording_status`** e o modal de Gravação ficava sem dados (relato: "após o backup o campo de gravações não aparece"; no log de 29/10 10:02 o desfecho foi `BACKUP_ANTIGO`). Agora `process_equipment` é um invólucro: roda `_processar_backup` (o fluxo de antes) e, se o equipamento é DIGIFORT e `cameras` veio vazio, chama o novo `_status_cameras_digifort` (o bloco extraído, sem mudança de regra). A imagem da noite via RTSP continua só no backup novo (`capturar_imagens=False` no invólucro: capturar todas as câmeras a cada execução seria pesado), e o `quedas_cameras.csv` é copiado para a pasta do equipamento nos dois casos. O status do backup (`BACKUP_ANTIGO` etc.) não muda. Para a pasta de gravações vale o que está na entrada anterior: raiz com uma subpasta por câmera (cada uma com `Dados` e `Indices`) ou pasta de uma câmera só, que leva o nome da pasta; um exemplo de configuração errada é apontar para uma pasta acima da raiz, que vira "uma câmera" com o nome da própria pasta. **Validação:** 3 testes novos (backup antigo, backup não encontrado e outros tipos sem câmeras) e reprodução com a configuração real (`C:\dbbackup` com backup de 27/10 e raiz `...\OneDrive - Trilan\Cliente`): status `BACKUP_ANTIGO`, câmera "Cliente" `ONLINE`, `COM_GRAVACAO`, pasta `Cliente`. O agente instalado precisa ser reiniciado para carregar o código novo. **Arquivos:** agent/src/backup/file_manager/manager.py, agent/tests/test_digifort_gravacoes.py, PROJECT_SPEC.md
**Breaking Change:** Não.
**Branch:** helena

### [2026-10-29] — Digifort: formulário com a planilha das câmeras (obrigatória) e pasta usada por câmera no relatório

**Alteração:** o formulário de equipamento DIGIFORT (`EquipamentoFormModal`) fica com **Local de backup do Digifort** (obrigatório), **Local de gravação das câmeras** (opcional; sem ele o agente só usa o ping) e **Planilha das câmeras** (obrigatória), no formato e com a prévia da Galeria. Os campos de CSV e de LOG já tinham saído do formulário (valores antigos continuam no `config_extra` e são reenviados ao salvar). **Planilha:** novo `PlanilhaCamerasCampo` lê o CSV/XLSX com o mesmo parser da Galeria (`useCameraImport`: Nome ou Descrição, senhas ocultas na prévia), mostra a prévia (`PlanilhaVmsModal`, em portal; o `Esc` fecha só a prévia) e guarda o resultado em `EqForm.planilhaNova`. Ao salvar, `handleSaveEquipamento` cria/atualiza o equipamento e só então chama `enviarPlanilhaVms` (novo `planilhaVms.ts`): `POST /equipamentos/{id}/cameras/import` e `PUT /equipamentos/{id}/planilha`, os mesmos endpoints da Galeria; se a importação falhar, o equipamento fica salvo e o aviso manda importar pela Galeria. Ao editar, o campo consulta a Galeria (`GET cameras` e `GET planilha`): equipamento que já tem câmeras ou planilha guardada cumpre a exigência sem novo envio (`EqForm.planilhaSalva`), e "Trocar planilha" reimporta (câmeras de mesmo nome ou IP são atualizadas). `buildEqPayload` recusa DIGIFORT sem planilha nova nem salva. **Associação câmera × pasta:** continua automática pelo nome normalizado (a planilha dá os nomes). O relatório do agente passa a trazer `pasta_gravacao` em cada câmera DIGIFORT quando a pasta de gravações está configurada (nome da pasta usada, ou `null` = nenhuma pasta com o nome da câmera; ausente quando não configurada). O servidor guarda o relatório como está (`cameras: List[Dict]`), sem mudança; o modal de **Gravação** mostra a coluna "Pasta de gravação" (e "Sem pasta" em destaque) só quando o agente informa o campo. **Validação:** 26 verificações do painel em Node (renderização do formulário e do modal, validação, leitura de CSV no formato Digifort, envio à Galeria com a API simulada), `tsc --noEmit` e `vite build`; 29 testes do agente. Não testado em navegador: interação real (escolher arquivo, prévia sobre o formulário, salvar contra a API). **Arquivos:** server/dashboard/src/api/types.ts, server/dashboard/src/pages/Machines/MachineDetail/{index.tsx, utils.ts, planilhaVms.ts, components/EquipamentoFormModal.tsx, components/PlanilhaCamerasCampo.tsx, components/RecordingModal.tsx}, agent/src/backup/file_manager/manager.py, agent/tests/test_digifort_gravacoes.py, PROJECT_SPEC.md
**Breaking Change:** Não. Campo novo e opcional no relatório do agente; agentes antigos não o enviam e o painel esconde a coluna.
**Branch:** helena

### [2026-10-29] — Digifort: tempo de gravação real pelos arquivos de índice (`.dix`)

**Alteração:** o mapa de 15 dias, os dias com gravação e o `status_gravacao` das câmeras DIGIFORT deixam de ser deduzidos do ping (câmera respondendo = 15 de 15 dias gravados) e passam a sair dos arquivos que o Digifort grava. Novo `agent/src/vms/digifort_gravacoes.py`. **Formato (observado em 25 arquivos reais, de 3 câmeras):** `<raiz>/<câmera>/Dados/AAAAMMDD_NN.dar` e `Indices/AAAAMMDD_NN.dix`; `NN` é a meia hora do dia de 1 a 48 (1 = 00:00–00:30); o `.dix` tem cabeçalho de 26 bytes (`DGFDB2…`) e um registro de 69 bytes por quadro: marcador `-REG-`, data (double, TDateTime do Delphi), hora (double, fração do dia), hash de 32 caracteres e 16 bytes de posição no `.dar`; os horários são locais. Também é aceita a pasta de uma câmera só (com `Dados` e `Indices` direto; o nome da câmera é o da pasta). **Cálculo:** tempo gravado do dia = soma dos trechos em que um quadro segue o outro em até 30 s; salto maior é interrupção (exemplo real: 389 s sem gravar em `20261028_18`). A leitura amostra 1 registro a cada 600 e só varre tudo onde há salto entre amostras (os horários são crescentes, então o resultado é idêntico ao da leitura completa: conferido nos 16 índices dos exemplos e da pasta ao vivo). Cache por arquivo (nome, tamanho e data de modificação) em `cache_gravacoes_digifort_<hash>.json` na pasta do agente: dias fechados não são relidos; limite de 900 s por execução (o que sobra continua na próxima, e a câmera incompleta sai como `NAO_VERIFICADO`, nunca como "sem gravação"). **Regra do dia (decisão do dono):** qualquer tempo gravado = dia gravado; abaixo de 90% do dia = parcial (hoje é medido contra o tempo já decorrido desde a meia-noite). **Mapa de 15 dias:** `█` gravou, `▒` parcial, `░` não gravou, `·` sem histórico (dia anterior à primeira gravação encontrada: retenção ou câmera nova; evita falsa falha). `total_dias` = dias com gravação; `status_gravacao` = `COM_GRAVACAO` se hoje teve gravação, senão `SEM_GRAVACAO`; câmera sem pasta correspondente ou leitura incompleta = `NAO_VERIFICADO`. **Casamento câmera × pasta:** pelo nome normalizado (sem acento, pontuação e caixa) e, se não houver, ignorando também os espaços quando só uma pasta combina (`One Drive - Trilan` = `OneDrive - Trilan`, caso real de 29/10), contra o nome da câmera da Galeria (planilha importada, Nome ou Descrição conforme a escolha na importação). **Config:** `config_extra.pasta_gravacoes` (nova); o formulário do Digifort passa a ter só "Local de backup do Digifort" (`pasta_origem`) e "Local de gravação das câmeras" (opcional: sem ela o agente mantém o comportamento anterior, só ping); os campos de CSV e de LOG saíram do formulário, mas valores já salvos continuam no `config_extra` e funcionando. Sem CSV, o monitor de ping (`start_webhook`) usa as câmeras da Galeria (`cameras_config`) para o histórico de quedas; câmeras novas na Galeria só entram nesse histórico após reiniciar o agente (o status do backup já considera todas). **Painel/e-mail:** `MiniCalendar` mostra `▒` em amarelo e `·` em cinza, e `RecordingModal` e `email_service` (fallback de agentes antigos) tratam `▒` como "gravou hoje". Nesta primeira etapa não havia campo novo na API nem tela nova; o `pasta_gravacao` e a planilha obrigatória no formulário vieram na entrada seguinte. **Ajuste de robustez:** `ping_camera` lê a saída do `ping` com `errors="replace"` (no Windows pt-BR ela sai em CP850; em Python com modo UTF-8 a decodificação falhava e a câmera aparecia offline). **Validação:** 23 testes novos (`agent/tests/test_digifort_gravacoes.py`, com índices sintéticos no formato real e os arquivos de exemplo) e os 6 do ping passam; câmera 192.168.75.45 (nome "Cliente") respondendo ao ping e gravando ao vivo (08:21:52 até a hora do teste, sem lacunas, 57,7 min no dia, hoje `▒` por estar medido desde a meia-noite). Não testado: Digifort com `Dados`/`Indices` em rede (UNC) ou OneDrive sob demanda, e dias com mais de 15 de retenção. Versão do agente não alterada.
**Arquivos:** agent/src/vms/digifort_gravacoes.py, agent/src/backup/file_manager/manager.py, agent/src/application/webhook_digifort.py, agent/service.py, agent/tests/test_digifort_gravacoes.py, server/dashboard/src/api/types.ts, server/dashboard/src/pages/Machines/MachineDetail/{utils.ts, components/EquipamentoFormModal.tsx, components/MiniCalendar.tsx, components/RecordingModal.tsx}, server/api/services/email_service.py, PROJECT_SPEC.md
**Breaking Change:** Não. `pasta_gravacoes` é opcional; sem ela nada muda. O mapa ganha dois caracteres novos (`▒`, `·`); o painel e o e-mail desta versão os entendem, e um painel antigo mostraria esses dias como "Falhou".
**Branch:** helena

### [2026-10-29] — Administrador da plataforma deixa de ver as contas misturadas

**Problema:** o login só com senha (SUPER_ADMIN) sem `X-Conta-ID` tinha `conta_id = None`, que `filtrar_por_conta` trata como "ver tudo". O setor criado numa conta de Cliente final aparecia na tela do administrador misturado com os Clientes dos integradores, com o rótulo padrão "Cliente". Não era vazamento entre contas de usuário (o teste de isolamento já cobria), e sim a visão global do super admin.
**Alteração (decisão do usuário):** o super admin sem `X-Conta-ID` passa a ficar na **conta da plataforma** (Trilan): `_montar_contexto` em `auth.py` carrega essa conta quando não há header. Para ver outra conta ele a escolhe no seletor (`X-Conta-ID`) e o painel usa os rótulos dela ("Setor" na CLIENTE_FINAL). Não existe mais visão "todas as contas"; se a conta da plataforma não existir, o contexto cai no comportamento antigo (`conta_id` None) como último recurso. Painel: `Sidebar.tsx` sem a opção "Todas as contas"; o seletor mostra a conta atual e escolher a conta da plataforma volta ao padrão. Usuários ADMIN/LEITURA continuam presos à própria conta (REGRA-010 inalterada). Rotas só da plataforma (`verify_admin_token`/`exigir_super_admin`) não mudam.
**Teste:** `test_isolamento_contas.py` (passo 7) agora exige que o super admin sem conta NÃO veja cA nem cB, que `/auth/me` mostre a conta da plataforma, e que com `X-Conta-ID` veja só a conta escolhida (A e B).
**Verificado em Docker local:** isolamento aprovado, 27 testes unitários aprovados (as mesmas 4 falhas antigas de `test_storage`/`test_planilha_vms`), `tsc` do painel sem erro e roteiro de ponta a ponta com 23/23.
**Breaking Change:** Não para o agente nem para usuários de conta; o super admin deixa de ver as contas juntas (muda o que ele vê ao entrar).
**Arquivos:** server/api/auth.py, server/api/tests/test_isolamento_contas.py, server/dashboard/src/components/Sidebar.tsx, PROJECT_SPEC.md
**Branch:** isaque

---

### [2026-10-28] — "Dias gravados" reais por câmera (Hikvision, Motorola, Intelbras) e agente 1.1.29

**Alteração:** a janela "Gravação" mostrava `N/15` (só olhava os últimos 15 dias). Cada câmera passa a informar há quantos dias grava de verdade: dias corridos desde a gravação mais antiga até hoje, contando o primeiro dia e hoje (primeira gravação há 59 dias ⇒ 60). Buracos no meio entram na conta.
- Agente (`factory.py`): novo campo `dias_gravados` em cada item de `cameras` do relatório de NVR (`int >= 1`; `0` = consulta ok e sem gravação; `None` = não foi possível descobrir). Motorola usa a data mais antiga que `queryDatesExistRec` já devolve (sem consulta extra). Hikvision e Intelbras usam `descobrir_dias_gravados`: busca binária (≈10 consultas por câmera, em paralelo com as 15 do mapa) sobre o predicado monótono "há gravação entre o início da janela e o fim do dia X"; funciona com buracos e sem depender da ordem dos resultados do NVR. Janela máxima `DIAS_MAX_RETENCAO = 730` (valor 730 = "730 ou mais").
- Agente (`hikvision/recordings.py`, `intelbras/recordings.py`): `tem_gravacao_entre`, tri-estado (True/False/None); na Intelbras o erro nunca vira "sem gravação".
- Painel (`RecordingModal.tsx`, `types.ts`): célula `Dias gravados: 60` (`730+` no limite; `—` quando o agente não conseguiu). Relatório antigo e Digifort/Defense continuam com `N/15`. Sem legenda (decisão do usuário).
- Servidor: sem mudança (`last_recording_status` é JSON e repassa o campo).
**Fora desta entrega (decisão do usuário):** e-mail de relatório, widgets do Dashboard, Digifort/Defense.
**Ponto de atenção:** a busca de 730 dias nunca foi exercitada em equipamento real nesta entrega; se algum firmware recusar intervalo tão largo, o campo vem `null` e o painel mostra `—` (o mapa de 15 dias não é afetado).
**Breaking Change:** Não. **Requer:** nova build do agente (1.1.29 em `updater.py`, `installer.iss` e `package.json`).
**Arquivos:** agent/src/nvr/factory.py, agent/src/nvr/hikvision/recordings.py, agent/src/nvr/intelbras/recordings.py, server/dashboard/src/api/types.ts, server/dashboard/src/pages/Machines/MachineDetail/components/RecordingModal.tsx, PROJECT_SPEC.md
**Branch:** isaque

---

### [2026-10-28] — Merge auditado do ramo `helena` (e841429) e agente 1.1.28

**Tipo:** merge real (`git merge --no-ff`), sem conflitos; auditado pelo checklist do CLAUDE.md.

**Incorporado:**
- Agente (`webhook_digifort.py`): leitura do SNMP do Digifort reescrita — extração de textos da trap por ASN.1 (OCTET STRING) e varredura ampla, detecção de falha/restauração por OID e por palavras-chave, `SO_REUSEADDR` no soquete da porta 162, mensagem de erro com a causa provável quando a porta está ocupada e o nome da câmera tirado direto da trap quando não está na planilha; `start_webhook` não sobrescreve o CSV de log com valor vazio.
- Agente (`manager.py`): câmeras só configuradas no servidor (fora do export local) entram também no status e no mapa de gravação do Digifort.
- Servidor: `nvrs.ip` e `nvr_cameras.ip` passam a `VARCHAR(255)` (modelo + `ALTER COLUMN` idempotente no `main.py`, mesmo padrão `_run_ddl` da REGRA-007).
- Painel: para DIGIFORT e OLT UNM2000 o `ip` do equipamento grava `127.0.0.1` e a pasta fica só em `config_extra.pasta_origem`; cadastros antigos (pasta no `ip`) continuam abrindo no formulário.

**Verificado e sem problema:** nenhuma rota nova (REGRA-010 não afetada), nenhum `compose`/`nginx`/`requirements`/`.env`/binário alterado, nenhum segredo, nenhum fuso horário (o único `datetime.now` é naive e só alimenta uma linha de log, REGRA-001).

**Ponto de atenção (não bloqueado):** no sniffer SNMP, quando a câmera não é achada na planilha, qualquer texto da trap que não seja palavra reservada vira "nome de câmera" e gera um evento; um pacote UDP estranho na porta 162 pode registrar um nome lixo. Revisar se aparecerem eventos de câmeras inexistentes.

**Breaking Change:** Não. **Requer:** nova build do agente (versão 1.1.28 em `updater.py`, `installer.iss` e `package.json`).
**Branch:** isaque

---

### [2026-10-27] — Multi-contas (etapa 5): telas de Contas, Planos e Minha conta

**Alteração:** super admin ganha a tela "Contas" (`/contas`: lista com busca e filtros por situação e tipo, resumo, criação da conta com o primeiro administrador, modal de Planos e seção de administradores da plataforma) e o detalhe da conta (`/contas/:id`: renovar com prévia da nova validade, ajustar a validade à mão até o fim do dia escolhido em Brasília, suspender/reativar, usuários da conta e histórico de validade, "Entrar na conta"). Todos os usuários têm "Minha conta" (`/minha-conta`: plano, validade, histórico, usuários para o ADMIN e troca da própria senha). No detalhe do Cliente/Setor, o super admin pode movê-lo (com as máquinas) para outra conta. Menu: "Minha conta" para todos e seção "Plataforma" (Contas, Configurações) para o super admin. Revisão: o campo de validade passou a mostrar o dia local (`diaLocalDaValidade`), igual ao cartão; antes usava o dia em UTC e podia aparecer um dia depois. Validado no ambiente local: tsc, `vite build` e 23 verificações de ponta a ponta pela API (criar conta, renovar 30 + 365 = 395 dias, login do cliente com "Setores", usuário LEITURA, último admin protegido, suspender/reativar, ajuste para data passada = VENCIDA, conta da plataforma protegida).
**Arquivos:** server/dashboard/src/{App.tsx,components/Sidebar.tsx,pages/Contas/{ContasPage,ContaDetalhePage,ContaFormModal,PlanosModal,UsuariosSection,HistoricoValidade,contaUi}.tsx,pages/MinhaConta.tsx,pages/Customers/CustomerDetail/index.tsx,pages/Customers/CustomerDetail/components/CustomerHeader.tsx}, PROJECT_SPEC.md
**Breaking Change:** Não.
**Branch:** isaque

### [2026-10-27] — Multi-contas (etapa 6): documentação, regra de isolamento e skills

**Alteração:** ADR-009 (multi-contas: tipos de conta, validade, bloqueio da conta vencida, conta da plataforma, fora do escopo), REGRA-010 (isolamento por conta nas rotas do painel), REGRA-003 atualizada (login por usuário com bcrypt e papéis; senha única do administrador da plataforma mantida), seção 7 (fluxo de login e `X-Conta-ID`) e seção 8 (rotas novas; rotas só da plataforma marcadas). Skills e subagentes do Claude e do Gemini passam a ensinar `get_contexto` + `services/escopo.py` no lugar de `verify_admin_token` (`criar-endpoint-fastapi` nas duas cópias, `revisao-de-codigo`, `seguranca-e-endurecimento`, `revisor`, `backend-fastapi`); o revisor trata violação da REGRA-010 como crítica. CLAUDE.md: checagem de isolamento no merge de ramos de colaboradores.
**Arquivos:** PROJECT_SPEC.md, CLAUDE.md, .claude/skills/criar-endpoint-fastapi/SKILL.md, .agents/skills/{criar-endpoint-fastapi,revisao-de-codigo,seguranca-e-endurecimento}/SKILL.md, .agents/agents/{revisor,backend-fastapi}/agent.md
**Breaking Change:** Não (só documentação e instruções).
**Branch:** isaque

### [2026-10-27] — Multi-contas (etapa 4b): rótulo Cliente/Setor nas telas e modo somente leitura

**Alteração:** as telas de Clientes, Máquinas, Backups, Visão Geral e Dashboard usam o rótulo da conta (`useRotulos`): "Setor/Setores" na conta de cliente final e "Cliente/Clientes" no integrador e no super admin sem conta escolhida (rotas, nomes de campos e o dashboard público não mudam). Com conta vencida/suspensa ou usuário LEITURA (`useSomenteLeitura`), ficam ocultos: criar/excluir Cliente/Setor e Máquina, editar, backup em fila, parar fila, adicionar/remover máquina da fila e arrastar a ordem, editar máquina, girar chave, gerar backup, reiniciar agente, adicionar/editar/pausar/remover equipamento, editar o dashboard e o compartilhamento. Downloads, galeria, gravações, telemetria e consultas continuam. O servidor já recusa a escrita com 403. No compartilhamento do dashboard, "o cliente" virou "quem recebe o link".
**Arquivos:** server/dashboard/src/pages/{Customers/CustomersPage.tsx,Customers/components/CustomerFormModal.tsx,Customers/CustomerDetail/index.tsx,Customers/CustomerDetail/components/{AddMachineModal,CustomerHeader,CustomerRuns,QueueSection}.tsx,Machines/MachinesPage.tsx,Machines/components/NewMachineModal.tsx,Machines/MachineDetail/index.tsx,Machines/MachineDetail/components/{EditMachineModal,EqCard,MachineHeader,MachineInfoCards}.tsx,Backups.tsx,Overview/{index,MachineHealthCard}.tsx,Dashboards/{DashboardAdminPage,WidgetConfigModal,SharePanel}.tsx}, PROJECT_SPEC.md
**Breaking Change:** Não.
**Branch:** isaque

### [2026-10-27] — Multi-contas (etapa 4a): painel com login por e-mail, faixa de vencimento e seletor de conta

**Alteração:** login por e-mail e senha (o administrador da plataforma entra pelo botão "Entrar como administrador da plataforma", só com a senha). O painel carrega `GET /auth/me` (recarrega a cada 10 min e ao voltar à aba) e mostra no topo a faixa da validade (amarela a partir de 15 dias, vermelha a partir de 3 dias, vermelha fixa quando vencida/suspensa com aviso de somente leitura) e, para usuário LEITURA, "Seu acesso é somente leitura". O super admin escolhe a conta no menu lateral (enviada em `X-Conta-ID`, guardada em `localStorage`; uma requisição que já traga o header não é sobrescrita); "Configurações" só aparece para ele. O item do menu vira "Setores" em conta de cliente final.
**Arquivos:** server/dashboard/src/{App.tsx,api/types.ts,api/client.ts,api/contas.ts,contexts/AuthContext.tsx,utils/date.ts,pages/Login.tsx,components/AvisoConta.tsx,components/Layout.tsx,components/Sidebar.tsx}, PROJECT_SPEC.md
**Breaking Change:** Não (a tela de login muda: a senha única fica no botão "Entrar como administrador da plataforma").
**Branch:** isaque

### [2026-10-27] — Multi-contas (etapa 3): avisos de vencimento por e-mail e testes de isolamento

**Alteração:** tarefa de fundo de hora em hora (`main.py`, `services/avisos_conta.py`) envia e-mail ao contato e aos administradores da conta a 7, 3 e 1 dia do vencimento e no dia em que vence (marcos gravados em `contas.avisos_enviados`, zerados ao renovar; só o marco mais urgente é enviado; SMTP fora do ar tenta de novo na hora seguinte). Testes: `test_avisos_conta.py` (marcos) e `test_isolamento_contas.py` (integração contra o PostgreSQL local, só com `TRILAN_TESTE_ISOLAMENTO=1` e `httpx` no container de teste). Executado em 27/10/2026 no ambiente local: isolamento 10/10 aprovado (conta A não vê nem vincula dados da B, LEITURA e conta vencida recebem 403, super admin filtra por `X-Conta-ID`, agente da conta vencida recebe config vazia e 403 no relatório, troca de senha derruba o token antigo). Rodar o de integração num processo separado dos testes unitários (estes trocam `DATABASE_URL` para SQLite ao serem importados). Os 4 testes que falham em `test_storage.py`/`test_planilha_vms.py` já falhavam antes do multi-contas (mesmo resultado no commit `688b9ed`; a do `test_planilha_vms.py` é a chave Fernet de teste com 31 bytes).
**Arquivos:** server/api/main.py, server/api/services/avisos_conta.py, server/api/tests/{test_avisos_conta.py,test_isolamento_contas.py}, PROJECT_SPEC.md
**Breaking Change:** Não.
**Branch:** isaque

### [2026-10-27] — Multi-contas (etapa 2b): isolamento por conta e bloqueio da conta vencida

**Alteração:** as rotas do painel (Clientes, Máquinas, Equipamentos, Backups, Dashboards e `/stats`) recebem o `Contexto` e só enxergam a conta do usuário (helpers em `services/escopo.py`; recurso de outra conta = 404; super admin sem `X-Conta-ID` vê tudo e cria na conta da plataforma). Vincular máquina a Cliente de outra conta → 409. Conta vencida/suspensa: `/agent/config` devolve a lista de equipamentos vazia (o agente encerra o backup sem erro de rede), o ping não dispara backup nem recuperação, `report`/upload respondem 403 e o link público do dashboard responde 404. `conta_id` passa a NOT NULL em `client_groups` e `clients` depois do backfill. Contrato do agente sem mudança.
**Arquivos:** server/api/{main.py,models.py}, server/api/routers/{customers.py,machines.py,equipamentos.py,backups.py,dashboards.py,agent.py}, server/api/services/{escopo.py,contas.py}, server/api/services/dashboards/compartilhamento.py, PROJECT_SPEC.md
**Breaking Change:** Não para o agente nem para o super admin; usuários de conta só veem a própria conta.
**Branch:** isaque

### [2026-10-27] — Multi-contas (etapa 2a): login por usuário e rotas de contas

**Alteração:** login por e-mail e senha (bcrypt, `services/senhas.py`) com papéis SUPER_ADMIN, ADMIN e LEITURA; o login só com senha continua sendo o administrador da plataforma (JWT `sub=admin`). Dependência `get_contexto` (`auth.py`) com a conta do usuário, `X-Conta-ID` para o super admin escolher a conta e bloqueio de escrita (403) para conta vencida/suspensa ou usuário LEITURA. `verify_admin_token` passa a aceitar só o super admin até as rotas serem isoladas por conta (etapa 2b). Rotas novas: `GET /auth/me`, `POST /auth/trocar-senha`, `/admin/planos`, `/admin/contas` (criar, editar, renovar, suspender, reativar), `/admin/clientes/{id}/mover-conta`, `/admin/super-admins`, `/conta` e `/conta/usuarios`. Limite de 10 tentativas de login erradas por IP em 5 min (429). `bcrypt==4.2.1` nas dependências.
**Arquivos:** server/api/{auth.py,schemas.py,main.py,requirements.txt}, server/api/routers/{auth_router.py,contas_admin.py,conta.py}, server/api/services/{senhas.py,contas.py}, PROJECT_SPEC.md
**Breaking Change:** Não (login só com senha mantido).
**Branch:** isaque

### [2026-10-27] — Multi-contas (etapa 1): banco de contas, planos e usuários

**Alteração:** primeira etapa do multi-contas (Integradores com Clientes e Clientes finais com Setores, cada conta com plano e validade). Novas tabelas `planos`, `contas`, `conta_renovacoes` e `usuarios`; colunas `conta_id` (nullable, com índice) em `client_groups` e `clients`. No startup: semente dos planos (Teste 15, Mensal 30, Trimestral 90, Semestral 180, Anual 365, só com a tabela vazia), conta da plataforma "Trilan" (INTEGRADOR, sem validade, id em `settings.conta_plataforma_id`) e backfill de `conta_id` dos Clientes e Máquinas sem conta (a Máquina herda a do Cliente). Regras de validade em `services/contas.py` (`status_da_conta`: OK, AVISO ≤ 15 dias, CRITICO ≤ 3, VENCIDA, SUSPENSA, VITALICIA). Nenhuma rota ou tela muda nesta etapa.
**Arquivos:** server/api/models.py, server/api/main.py, server/api/services/contas.py, server/api/tests/test_contas_status.py, PROJECT_SPEC.md
**Breaking Change:** Não.
**Branch:** isaque

### [2026-10-27] — Merge do ramo `helena` em `isaque` (auditado)

**Alteração:** incorporados 3 commits de `helena` (`d0e682e`, `236459c`, `004a025`): planilha do Defense carrega só dispositivos que são câmeras, modal de importação de câmeras com escolha Nome/Descrição (Digifort, Teste RTSP e Galeria) e colunas de usuário/senha de câmera nas planilhas dos NVR Motorola, Hikvision e Intelbras (entradas abaixo). Auditoria: sem arquivos sensíveis (compose, nginx, models, main, requirements, build, installer), sem `datetime.now`/`timezone` nas linhas adicionadas, sem segredos (`_SEM_SENHA` é só texto de substituição). Conflitos em `PROJECT_SPEC.md` e `MachineDetail/index.tsx` (agrupamento por tipo de `isaque` com o `useCameraImport` ampliado de `helena`) resolvidos mantendo as duas versões. Nada bloqueado. Atenção: as planilhas dos NVR agora levam o usuário (e, na Motorola, a senha em texto puro) das câmeras; a planilha vai na pasta do pacote final, que o agente compacta em zip AES com a senha da máquina; se a máquina estiver sem senha de zip, o zip sai sem proteção (`archiver.criar_zip`) e essas credenciais ficam legíveis.
**Arquivos:** PROJECT_SPEC.md, server/dashboard/src/pages/Machines/MachineDetail/index.tsx (resolução), agent/src/nvr/{motorola,hikvision,intelbras}/planilha.py, ImportCamerasModal.tsx, PlanilhaVmsModal.tsx, NVRCamerasGalleryModal.tsx, hooks/useCameraImport.ts
**Breaking Change:** Não.
**Branch:** isaque

### [2026-10-27] — Painel: equipamentos da Máquina agrupados por tipo

**Alteração:** na tela da Máquina, a seção "Equipamentos" deixa de ser uma fila única e passa a ser dividida por tipo (NVR/DVR, Digifort, Defense IA, OLT, ONU, Mikrotik, PABX, Misto), cada grupo com cabeçalho (ícone, nome e contagem) e os equipamentos em ordem alfabética. Ícone, cor e rótulo dos tipos foram centralizados em `components/eqTipos.tsx` (antes duplicados no `EqCard`). Só visual; sem mudança de API. Os grupos são recolhíveis (cabeçalho clicável com seta) e começam todos recolhidos ao abrir a tela; o estado fica só na memória da página.
**Arquivos:** server/dashboard/src/pages/Machines/MachineDetail/{index.tsx,components/EqCard.tsx,components/eqTipos.tsx}, PROJECT_SPEC.md
**Breaking Change:** Não.
**Branch:** isaque

### [2026-10-27] — Planilhas dos NVR passam a incluir usuário e senha de cada câmera

**Alteração:** a aba **Câmeras** (e, por consequência, a **Câmeras (completo)**) de cada planilha ganhou as colunas "Usuário da câmera" e "Senha da câmera", a pedido do dono do projeto (a regra anterior descartava as duas). O que cada marca entrega: *Motorola* (`queryDevList`) devolve usuário e senha em texto puro; *Hikvision* (ISAPI `InputProxy`) devolve só o usuário, a senha aparece como `(não exposta pelo NVR)`; *Intelbras* (`RemoteDevice`) devolve o usuário e a senha mascarada (`******`), mostrada como `(mascarada pelo NVR)`. Não há tentativa de obter a senha por outro caminho. Continuam descartados usuário e senha de qualquer outro recurso (e-mail, DDNS, usuários do NVR, listas de senhas de fábrica do `queryBasicCfg`) e a senha de login do próprio NVR. Implementação: Motorola e Hikvision leem os campos direto do XML; na Intelbras o `_Dahua.obter`/`config` ganhou `com_credenciais`, usado só na leitura do `RemoteDevice`. A aba Resumo de cada planilha avisa que o arquivo contém credenciais. **Risco:** a planilha vai no ZIP global da máquina (protegido pela senha do ZIP; sem senha configurada no servidor o ZIP segue sem proteção) e sobe ao servidor, então as credenciais das câmeras passam a existir nesse pacote; tratar o arquivo como sensível. **Validação:** Motorola 192.168.124.2 (16 câmeras, usuário `admin` e senha preenchidos), Hikvision 192.168.20.2 (26, usuário) e Intelbras 192.168.75.6 (2 câmeras com IP, usuário e senha mascarada); a senha de login de cada NVR não aparece em nenhuma planilha. Versão do agente não alterada.
**Arquivos:** agent/src/nvr/motorola/planilha.py, agent/src/nvr/hikvision/planilha.py, agent/src/nvr/intelbras/planilha.py, PROJECT_SPEC.md
**Breaking Change:** Não. Duas colunas novas nas planilhas.
**Branch:** helena

### [2026-10-27] — Digifort: opção de escolha entre Nome ou Descrição na importação de planilhas (Teste RTSP e Galeria)

**Alteração:** Em planilhas exportadas pelo Digifort (que possuem colunas distintas de "Nome" e "Descrição"), o usuário agora pode escolher qual dos dois campos será registrado como o nome/identificador das câmeras no sistema. A opção foi adicionada em dois pontos de inserção:
1. **No Teste RTSP (`CamerasSection` / `useCameraImport`):** ao selecionar o CSV/XLSX, abre um modal de importação (`ImportCamerasModal`) exibindo a detecção da planilha Digifort, opção de seleção por rádio entre "Descrição" e "Nome" (com exemplos reais extraídos do arquivo), prévia das primeiras câmeras com o nome resultante atualizado em tempo real e botão de confirmação.
2. **Na Galeria de Câmeras (`NVRCamerasGalleryModal` / `PlanilhaVmsModal`):** na prévia interativa da planilha antes da importação, foi adicionado um controle para alternar entre "Descrição" e "Nome", re-renderizando instantaneamente a tabela de câmeras lidas e atualizando o pareamento de situação (nova/atualiza) antes de persistir no banco.
Todas as demais informações (IP/Endereço, Modelo/Fabricante e Senha) continuam sendo lidas e atribuídas exatamente como antes, sem qualquer alteração.
**Arquivos:** server/dashboard/src/pages/Machines/MachineDetail/hooks/useCameraImport.ts, server/dashboard/src/pages/Machines/MachineDetail/components/ImportCamerasModal.tsx, server/dashboard/src/pages/Machines/MachineDetail/components/PlanilhaVmsModal.tsx, server/dashboard/src/pages/Machines/MachineDetail/components/NVRCamerasGalleryModal.tsx, server/dashboard/src/pages/Machines/MachineDetail/index.tsx, PROJECT_SPEC.md
**Breaking Change:** Não.
**Branch:** isaque

### [2026-10-26] — Digifort/Defense: captura RTSP da Galeria estourava o tempo (regressão de 21/10)

**Alteração:** Na Galeria de câmeras de equipamentos Digifort/Defense, capturas RTSP falhavam com "Tempo esgotado (5s) via UDP" (60 de 155 câmeras do Navarro falhavam). Causa: tentativas com timeout de apenas 5–6 s (insuficientes para esperar o próximo quadro-chave em streams H.265+/Smart Codec) e UDP gastando metade do limite de 4 tentativas, testando apenas 2 URLs candidatas e reportando apenas o erro da última tentativa UDP.
Solução:
- Agente (`rtsp_client.py`): removidos `-analyzeduration` e `-probesize` (retorno ao padrão do ffmpeg); timeout TCP de 18 s na URL principal e 8 s nas alternativas; fallback UDP seletivo (8 s na principal, 6 s nas alternativas) executado apenas após falhas de tempo ("Tempo esgotado") ou conexão ("Connection reset", "Connection refused", "timed out", "Invalid data found"); erros 404 e 400 não repetem em UDP; 401 continua parando na 1ª tentativa para evitar lockout; limite de até 4 URLs diferentes dentro de um prazo total de 40 s; motivo de cada tentativa acumulado na mensagem de erro (sem credenciais); no ramo genérico (Hikvision e marca incerta) a ordem das URLs passou a ser `Channels/{n}01`, `Channels/{n}02`, caminho Intelbras/Dahua (`/cam/realmonitor?channel={n}&subtype=0`), ONVIF (`/profile1`) e por último `Channels/{n}` (como só as 4 primeiras são usadas, câmera de outra marca cadastrada como Hikvision agora chega aos caminhos dela); com 404 a mensagem lista cada caminho como "Caminho RTSP não encontrado" e traz uma única dica para conferir o modelo. Versão 1.1.27 do agente (`updater.py`, `installer.iss`, `package.json`).
- Servidor (`equipamentos.py`): espera do painel em modo ao vivo no `test_equipamento_rtsp` elevada de 35 s para 55 s.
As câmeras com `Usuário ou senha RTSP recusados` (credenciais da Galeria erradas) e `Caminho RTSP não encontrado` (modelo cadastrado errado) continuam exigindo correção do cadastro; exige nova versão do agente.
**Arquivos:** agent/src/camera/rtsp_client.py, server/api/routers/equipamentos.py, PROJECT_SPEC.md
**Breaking Change:** Não.
**Branch:** isaque

### [2026-10-26] — Galeria DIGIFORT/DEFENSE: prévia e guarda da planilha importada

**Alteração:** O usuário não conseguia conferir o conteúdo da planilha antes da importação nem consultá-la depois. Implementada prévia interativa com abas de câmeras lidas (situação nova/atualiza) e visualização da planilha completa antes de importar; o servidor agora armazena a última planilha importada por equipamento DIGIFORT/DEFENSE na tabela `nvr_planilhas`, com os dados integralmente criptografados via Fernet (REGRA-004). Na listagem da planilha salva, as colunas de senha vêm mascaradas por padrão e podem ser reveladas pelo admin via interruptor "Mostrar senhas". Adicionado botão "Planilha importada" na barra de ações da Galeria e rotas PUT/GET/DELETE dedicadas.
**Arquivos:** server/api/models.py, server/api/schemas.py, server/api/services/planilha_vms.py, server/api/routers/equipamentos.py, server/api/tests/test_planilha_vms.py, server/dashboard/src/api/types.ts, server/dashboard/src/pages/Machines/MachineDetail/hooks/useCameraImport.ts, server/dashboard/src/pages/Machines/MachineDetail/components/PlanilhaVmsModal.tsx, server/dashboard/src/pages/Machines/MachineDetail/components/NVRCamerasGalleryModal.tsx, PROJECT_SPEC.md
**Breaking Change:** Não.
**Branch:** isaque

### [2026-10-23] — Agente 1.1.26: captura da imagem da noite respeita o canal das câmeras de IP compartilhado

**Alteração:** versão 1.1.26 do agente, que leva a correção da Galeria DIGIFORT/DEFENSE (entrada abaixo): `canal_rtsp` na captura e no envio da imagem da noite, câmera de IP compartilhado sem canal marcada com FALHA e motivo, e pareamento por IP só quando é único. Versão em `updater.py`, `installer.iss` e `package.json`. As câmeras de IP compartilhado só voltam a receber imagem da madrugada depois que o `canal_rtsp` de cada uma for preenchido na Galeria.
**Arquivos:** agent/src/application/updater.py, agent/installer.iss, server/dashboard/package.json, PROJECT_SPEC.md
**Breaking Change:** Não.
**Branch:** isaque

### [2026-10-23] — Armazenamento dos backups no servidor segue Cliente > Máquina

**Alteração:** no disco, cada máquina era uma pasta solta na raiz (`<MAQUINA>_<uuid>/`) mesmo com o painel já organizado em Cliente > Máquina. A estrutura passa a ser `BACKUP_STORAGE_PATH/<CLIENTE>_<uuid_cliente>/<MAQUINA>_<uuid_maquina>/backup_*.zip`; máquina sem Cliente em `_sem_cliente/<MAQUINA>_<uuid>/`; `lixeira/` como antes. O UUID no fim do nome é a identidade (a pasta é achada por sufixo `_<uuid>`, então renomear Cliente ou Máquina não perde arquivos). **Leitura** (`get_zip_path`, agora com `customer=`): procura a pasta canônica e depois QUALQUER pasta da máquina (raiz legada, outro Cliente, `_sem_cliente`), mantendo as estruturas legadas. **Escrita** (`save_zip_stream`, `customer=machine.customer`): usa a pasta canônica; se ela não existe mas a máquina já tem pasta (estrutura antiga), continua nela (não divide a máquina); só cria a canônica quando a máquina não tem pasta. **Movimentação:** `reorganizar_maquina` (mover/unir sem sobrescrever; conflitos são reportados) roda, em melhor esforço e sem derrubar a rota, ao adicionar/remover a máquina de um Cliente, ao excluir o Cliente (máquinas vão para `_sem_cliente` e a pasta vazia do Cliente é removida) e `renomear_pasta_do_cliente` ao renomear o Cliente. **Dados antigos:** `POST /api/v1/admin/storage/reorganizar?aplicar=false|true` (admin) simula/executa a mudança de todas as máquinas, devolvendo resumo por ação e caminhos relativos. Sem mudança de banco nem de agente. `delete_old_backups` passou a usar `datetime.utcnow()` (REGRA-001). **Executado em produção em 23/10/2026:** simulação (15 máquinas a mover, nenhum conflito) e depois `aplicar=true`: as 15 pastas legadas foram movidas para `<CLIENTE>_<uuid>/`; nova simulação = 15 `ja_ok` e o download de um backup de cada máquina abre normalmente. Teste novo `tests/test_storage_hierarquia.py` (8 casos), rodado em container; os testes antigos de `tests/test_storage.py` já estavam desatualizados em relação ao nome da pasta e não foram tocados.
**Arquivos:** server/api/services/storage_service.py, routers/storage_admin.py (novo), routers/customers.py, routers/backups.py, routers/agent.py, services/backup_runs.py, main.py, tests/test_storage_hierarquia.py (novo), PROJECT_SPEC.md
**Breaking Change:** Não (leitura aceita todas as estruturas; os dados antigos só mudam de lugar ao rodar a reorganização ou ao vincular/desvincular a máquina).
**Branch:** isaque

### [2026-10-23] — Galeria DIGIFORT/DEFENSE: câmeras de IP compartilhado recebiam a imagem do mesmo canal

**Alteração:** num equipamento DIGIFORT, câmeras diferentes compartilhavam o mesmo IP (gravador/encoder com vários canais; ex.: ELEVADOR A/B/C em um IP e D/E/F em outro) e a captura RTSP (painel e agente) usava só o IP, sempre o canal 1: as imagens da Galeria dessas câmeras eram a mesma. Confirmado com as imagens reais da produção. **Correção:** (1) `nvr_cameras.canal_rtsp` (migração inline; editável em `PUT .../cameras/{canal}` e no formulário da Galeria, "Canal no equipamento"). (2) IP compartilhado = mesmo IP em 2 ou mais câmeras da mesma Galeria (`ips_compartilhados` em `services/galeria_vms.py`). Câmera de IP compartilhado SEM `canal_rtsp` não é capturada (o `test-rtsp` do painel devolve erro explicativo e o agente marca FALHA com o motivo) e não aceita upload de imagem da noite; COM `canal_rtsp` a captura usa o canal (`test-rtsp` envia `canal = canal_rtsp`; o agente repassa `canal_rtsp` ao `test_rtsp_camera`). (3) `POST /agent/nvr-cameras/night-image` aceita `canal_rtsp` e, em IP compartilhado, só grava se o canal enviado for o da câmera da Galeria (agentes antigos não enviam e têm o upload ignorado, em vez de gravar a imagem errada); upload sem par e com IP já existente na Galeria também é ignorado. (4) `parear_cameras` pareia por IP somente quando há exatamente 1 câmera livre com aquele IP (antes pegava a primeira, trocando nome/status/imagem). (5) Agente (`manager.py`, DIGIFORT): o índice por IP guarda a lista de câmeras e só casa por IP quando é única (antes guardava a última). (6) `GET /agent/config` envia `canal_rtsp` e `ip_compartilhado` em `cameras_config`; `GET .../cameras` devolve `canal_rtsp` e `ip_compartilhado`; o painel mostra o selo "IP compartilhado: informe o canal". As imagens já gravadas NÃO são apagadas (o selo avisa que podem estar trocadas). Exige nova versão do agente para a captura da madrugada usar o canal. `tsc` e `pyflakes` conferidos em container.
**Arquivos:** server/api/models.py, main.py, schemas.py, services/galeria_vms.py, routers/equipamentos.py, routers/agent.py, agent/src/backup/file_manager/manager.py, agent/src/camera/rtsp_client.py, server/dashboard/src/api/types.ts, pages/Machines/MachineDetail/components/NVRCamerasGalleryModal.tsx, PROJECT_SPEC.md
**Breaking Change:** Não (campo novo opcional; câmeras de IP único seguem como antes).
**Branch:** isaque

### [2026-10-23] — Painel: página "Backups" (/backups) mais limpa

**Alteração:** a tabela passa de 9 para 7 colunas (Máquina com o Cliente embaixo, Data/Hora com a origem embaixo em português: Agendado, Fila, Avulso, Manual; Status; Equipamentos; Tamanho; E-mail; Baixar). "Equipamentos" deixa de usar blocos de cor sólida e passa a usar o selo `.badge` do painel (`TIPO ok/total`, clicável) com o detalhe num `Modal` padrão (sem o overlay feito à mão e sem o link "Detalhes"); linhas com erro ou parcial ganham uma faixa lateral colorida; e-mail enviado vira ícone de check e o reenvio vira botão de ícone; campos de data no mesmo estilo dos filtros; subtítulo corrigido (o download desta página é o ZIP da máquina) e resumo "N backup(s) · página X de Y". Removido o import sem uso de `Backups.tsx`: `tsc --noEmit` do painel passa sem erros.
**Arquivos:** server/dashboard/src/pages/Backups.tsx, PROJECT_SPEC.md
**Breaking Change:** Não.
**Branch:** isaque

### [2026-10-23] — Painel: telas do Cliente e da Máquina simplificadas (feedback de uso)

**Alteração:** a tela ficou confusa (pontinhos sem significado, mesmas máquinas em três lugares, histórico e eventos escondidos). **Cliente:** a seção "Situação por máquina" (`CustomerMachines.tsx`, removido) deixa de existir, porque a fila já mostrava por máquina o estado online, a data do último backup e o último status; a seção passa a se chamar "Máquinas e fila de backup" (`QueueSection`) e ganha, em cada linha, a faixa de pontinhos dos últimos resultados (`historicoDaMaquina` em `runUtils.ts`) com contador "N/M OK" e uma legenda (`StatusLegend` em `components/StatusDots.tsx`: OK, parcial/em andamento, erro/não executou, aguardando; do mais antigo ao mais recente); a lista de rodadas ganhou a dica "Clique em uma rodada para ver o resultado de cada máquina". **Máquina:** o histórico mostra sempre as linhas compactas (sem pontinhos, sem cartão de destaque, sem botão para esconder) com o selo "último" na primeira; "Eventos do Agente" começa aberto (continua só com instruções e erros, interruptor "Mostrar pings" desligado por padrão). Sem mudança de API. `tsc` conferido em container: sem erros novos.
**Arquivos:** server/dashboard/src/components/StatusDots.tsx, pages/Customers/CustomerDetail/{index.tsx,runUtils.ts,components/QueueSection.tsx,CustomerRuns.tsx}, pages/Machines/MachineDetail/components/{BackupHistory.tsx,AgentLogs.tsx}, PROJECT_SPEC.md
**Breaking Change:** Não.
**Branch:** isaque

### [2026-10-23] — Painel: telas do Cliente e da Máquina mais limpas

**Alteração:** **Cliente:** resumo no topo (`CustomerSummary`: última rodada, sucesso em 7 dias, máquinas com falha, e-mail da última rodada); "Rodadas de backup" em linhas compactas e expansíveis (5 últimas, "Ver todas"; rodada aberta sempre expandida; o modal de detalhes deixou de existir); a tabela "Backups por máquina" foi substituída por "Situação por máquina" (`CustomerMachines`: faixa de pontinhos dos últimos 10 resultados, último status, download do ZIP; máquinas com problema primeiro). Tudo é derivado das rodadas (`GET /clients/{id}/runs`), então a tela deixou de chamar `GET /backups?customer_id=`. "Problema" = erro ou parcial (`isStatusProblem`); backup em andamento não conta como falha. **Máquina:** "Histórico de Backups" vira faixa de pontinhos + último backup em destaque (lista dos 10 atrás de um botão); "Eventos do Agente" começa recolhido, com resumo do último ping (online/offline e data) e interruptor "Mostrar pings" (desligado por padrão). **API:** `GET /machines/{id}/logs` ganha `incluir_pings` (padrão `true`; com `false` filtra o tipo `ping` no servidor, senão o limite de 50 eventos ficaria cheio de pings e esconderia as instruções). Componentes compartilhados: `components/StatusDots.tsx` e `utils/statusTone.ts`. Removidos: `CustomerBackups.tsx` e `RunDetailsModal.tsx`. `tsc` conferido em container: sem erros novos (o único erro, `Backups.tsx:3` import sem uso, já existia e não bloqueia o build, que é só `vite build`).
**Arquivos:** server/api/routers/machines.py, server/dashboard/src/api/client.ts, components/StatusDots.tsx, utils/statusTone.ts, pages/Customers/CustomerDetail/{index.tsx,runUtils.ts,components/CustomerSummary.tsx,CustomerRuns.tsx,CustomerMachines.tsx}, pages/Machines/MachineDetail/{index.tsx,components/AgentLogs.tsx,BackupHistory.tsx}, PROJECT_SPEC.md
**Breaking Change:** Não (parâmetro novo opcional).
**Branch:** isaque

### [2026-10-23] — Agente 1.1.25: planilhas da configuração dos NVR, telemetria de rede/SMART Motorola e NVR Intelbras completo

**Alteração:** versão 1.1.25 do agente, que leva o trabalho da Helena incorporado no merge da entrada abaixo (planilha `.xlsx` por NVR no pacote do backup, telemetria de rede e SMART dos discos Motorola, uptime do Intelbras por SNMP, NVR Intelbras completo, mapa de gravação de 15 dias do Digifort/Defense) e o `openpyxl` como dependência nova. Versão em `updater.py`, `installer.iss` e `package.json`. O painel ganha, no mesmo deploy, o widget "Gravadores" personalizável, o termômetro, o ajuste de altura dos widgets e os HDs alinhados em colunas.
**Arquivos:** agent/src/application/updater.py, agent/installer.iss, server/dashboard/package.json, PROJECT_SPEC.md
**Breaking Change:** Não.
**Branch:** isaque

### [2026-10-23] — Merge do ramo `helena` em `isaque` (auditado)

**Alteração:** merge de `isaque_repo/helena` (`f379534`): planilha `.xlsx` da configuração dos NVR (Motorola, Hikvision e Intelbras), telemetria de rede e SMART dos discos Motorola, uptime do NVR Intelbras via SNMP, suporte completo ao NVR Intelbras (câmeras, gravações, backup), correção do mapa de gravação dos VMS Digifort/Defense, `openpyxl` no `agent/requirements.txt` e `customer_name` opcional em `GET /agent/config`. **Verificação do CLAUDE.md:** compose, nginx, `models.py`, migrações e `.env*` sem mudança; nenhum segredo nas linhas adicionadas; sem `queryPlatformCfg`; sem `datetime.now(timezone.utc)` (os `datetime.now()` sem fuso do agente são só data local de consulta de gravação e rótulo "Coletado em" das planilhas, nada vai para o banco). **Bloqueado no merge:** a pasta `teste backup motorola/` (um backup binário de configuração de NVR, `ConfigurationBackupFile`, que pode conter credenciais, e dois scripts de dump) por ser material solto de teste e o repositório de `integracao-equipamentos` ser público; permanecem no ramo `helena`. **Atenção operacional:** a telemetria e a planilha Motorola usam endpoints de leitura além da lista que o spec validou (`queryNetCfg`, `queryDiskDetailInfo`, `queryBasicCfg` e outros); a Helena registra validação em equipamentos reais, mas firmware 1.3.x é frágil (ver `queryPlatformCfg`), então a primeira rodada em Motorola de cliente deve ser acompanhada. Conflito único resolvido: ordem das entradas do changelog.
**Arquivos:** agent/src/**, server/api/routers/agent.py, server/api/schemas.py, agent/requirements.txt, .gitignore, PROJECT_SPEC.md
**Breaking Change:** Não.
**Branch:** isaque (merge de helena)

### [2026-10-23] — Dashboard: HDs do widget "Gravadores" alinhados em colunas

**Alteração:** cada HD era uma linha flexível com o grupo da direita alinhado ao fim, então um texto de idade mais curto ("1 mês") deslocava o termômetro e a temperatura em relação às demais linhas. A lista de HDs de cada gravador passa a ser uma grade CSS compartilhada (colunas `max-content`: nome, selo de saúde, uso, termômetro, capacidade e idade; só entram as colunas que têm dado em algum HD do gravador), dentro de um contêiner com `overflowX: auto`. Células sem dado ficam vazias para manter as colunas; o HD sem nenhum dado mostra "sem dados do disco" ao lado do nome.
**Arquivos:** server/dashboard/src/pages/Dashboards/widgets/TelemetriaEquipamentosWidget.tsx, PROJECT_SPEC.md
**Breaking Change:** Não.
**Branch:** isaque

### [2026-10-23] — Dashboard: widget ajustado ao conteúdo ao redimensionar (sem espaço vazio)

**Alteração:** a altura do widget (linhas fixas de 50 px) deixava espaço vazio quando o conteúdo era menor, e o "ajustar ao conteúdo" nunca encolhia (media `scrollHeight`, que com `height: 100%` é sempre a altura da caixa). Agora `WidgetFrame` envolve o corpo em `data-widget-conteudo` (`height: 100%`, layout igual ao anterior) e o novo `medirConteudo.ts` (`linhasDoConteudo`) mede a altura natural zerando a altura do invólucro por um instante. `ajustarAoConteudo` usa essa medida (sem aplicar `alturaMin`, o conteúdo real manda); ao soltar a alça de redimensionamento a altura só DIMINUI até o conteúdo (`somenteReduzir`, nunca cresce nem corta); durante o arraste a altura mínima passa a ser `min(alturaMin, conteúdo)`. Duplo clique na alça continua ajustando exatamente (cresce ou encolhe). Widgets com `alturaFluida: true` (por ora só `historico_backups`, cujo gráfico preenche a caixa) ficam fora. Folga restante: até uma linha da grade (~60 px), pois a altura é em linhas.
**Arquivos:** server/dashboard/src/pages/Dashboards/medirConteudo.ts, WidgetFrame.tsx, DashboardCanvas.tsx, DashboardWorkspace.tsx, widgets/registry.tsx, PROJECT_SPEC.md
**Breaking Change:** Não (layouts salvos não mudam; só o comportamento do redimensionamento).
**Branch:** isaque

### [2026-10-23] — Skills e subagentes do Antigravity (Gemini) em `.agents/`

**Alteração:** o executor Antigravity (`agy`) passa a ter skills e subagentes próprios, versionados. `.agents/skills/` (10 skills em português: as 4 do projeto, `fastapi`, `docker-compose-patterns`, `react-vite-boas-praticas`, `seguranca-e-endurecimento`, `revisao-de-codigo`, `depuracao-sistematica`; as 3 últimas adaptadas de `addyosmani/agent-skills`, MIT, commit `aeac41d`), `.agents/agents/` (`backend-fastapi`, `frontend-dashboard`, `agente-windows`, e os somente leitura `revisor` e `depurador`) e `.agents/rules/subagentes.md` (regra `always_on` de quando delegar). Substitui a regra anterior do CLAUDE.md "skills só do Claude, nunca em `.agents/skills/`". As skills do Claude continuam em `.claude/skills/`, em cópias separadas. Teste headless: o `agy` lista os 5 subagentes e as 10 skills e a delegação ao `revisor` funcionou sem alterar arquivos. Também corrigida a skill `gerenciar-containers` (a produção usa a porta 7001, não 7005). Sem mudança de código do produto.
**Arquivos:** .agents/skills/**, .agents/agents/**, .agents/rules/subagentes.md, .claude/skills/gerenciar-containers/SKILL.md, CLAUDE.md, PROJECT_SPEC.md
**Breaking Change:** Não.
**Branch:** isaque

### [2026-10-23] — Dashboard: widget "Gravadores" personalizável e termômetro de temperatura dos HDs

**Alteração:** a temperatura dos HDs deixa de ser um anel e vira um termômetro vertical com escala 0–70 °C e marcas de atenção (50) e crítico (60) (`Overview/Thermometer.tsx`, usado no modal do NVR e no widget; `percentualTemperaturaHd` removida). O widget `telemetria_equipamentos` ganha dois campos de configuração: `metricas` (lista de `cpu`, `ram`, `uptime`, `disco_uso`, `disco_temperatura`, `disco_saude`, `disco_capacidade`, `disco_idade`; vazio = todas) e `discos` (objeto `{id do gravador: [nomes dos HDs]}`; ausente ou vazio = todos os HDs daquele gravador). O servidor projeta a resposta só com o que foi escolhido (vale também para o link público) e devolve `metricas` com a lista efetiva; o selo "Atenção/Saudável" continua calculado com a telemetria completa. `GET .../dashboard/opcoes` passa a trazer `discos` (nomes dos HDs) em cada equipamento, e as chaves de `discos` entram na validação de isolamento por cliente (`ids_referenciados`). O modal de configuração ganhou o editor `TelemetriaConfigEditor.tsx` (botões de marcar, atalhos e seleção de HDs por gravador). Sem mudança de banco.
**Arquivos:** server/api/services/dashboards/widgets.py, layout.py, esquemas.py, dados.py, server/dashboard/src/pages/Dashboards/TelemetriaConfigEditor.tsx, WidgetConfigModal.tsx, types.ts, widgets/registry.tsx, widgets/TelemetriaEquipamentosWidget.tsx, server/dashboard/src/pages/Overview/Thermometer.tsx, PROJECT_SPEC.md
**Breaking Change:** Não (campos novos opcionais; dashboards antigos exibem tudo como antes).
**Branch:** isaque

### [2026-10-23] — Planilha da configuração dos NVR (Motorola, Hikvision e Intelbras) gerada junto com o backup

**Alteração:** todo backup de NVR/DVR passa a gerar uma planilha `.xlsx` com a configuração lida do equipamento. É um inventário legível (ajuda a reconfigurar o NVR na mão), não um arquivo restaurável: não muda o status do backup (Motorola segue `SEM_ARQUIVOS`; Hikvision e Intelbras seguem com o `.bin`/`.backup` de sempre). Um módulo por marca, escolhido pelo tipo detectado (`PLANILHAS_NVR` em `backup_job.py`: `MOTOROLA`, `INTELBRAS`, `NVR`/`DVR` = Hikvision): `motorola/planilha.py` (NVMS-9000), `hikvision/planilha.py` (ISAPI, só GET) e `intelbras/planilha.py` (CGI Dahua, só `getConfig` e consultas de leitura). A parte comum (estilo, `eh_sensivel`, `SMART_NOMES`, aba **Câmeras (completo)**) fica em `nvr/planilha_comum.py`. **Abas:** Resumo; **Câmeras (completo)** (uma linha por câmera, cada dado em sua coluna, grupos coloridos `Stream |`, `Gravação |`/`Agenda |`, `Movimento |`, `Eventos |`, `Imagem |`; é a aba que abre por padrão); Câmeras; Stream; Gravação/Agendamento; Movimento; Eventos; Imagem; Discos; SMART (Motorola e Hikvision); Rede; configuração do sistema e **Comandos** (resultado de cada consulta, para ver o que o firmware não oferece). Por marca: *Hikvision* (validada no DS-7732NI-K4/16P, firmware V4.74.210, 26 canais): InputProxy (IP, modelo, série, firmware e força da senha de cada câmera, online), Streaming (principal/sub/terceiro: codec, resolução, CBR/VBR, bitrate, FPS, GOP, Smart Codec, áudio), trilhas de gravação e agenda, movimento por canal (sensibilidade, área, agenda), ações por tipo de evento, imagem/OSD, discos com SMART, rede, NTP, portas, UPnP, DDNS, IO; consultas por canal só nas câmeras online (as offline respondem 403). *Intelbras* (validada no iNVD 3016, firmware 4.001, 16 canais): ChannelTitle, RemoteDevice (IP, portas, modelo, série, firmware), Encode (3 formatos principais e 2 sub-streams), Record/RecordMode e agenda (índice 7 = feriado), MotionDetect (área em `MotionDetectWindow[n]` no firmware V3.0), perda de vídeo e máscara, ações dos eventos do sistema, alarmes, discos, rede. O CGI não informa se a câmera está online. *Motorola*: ver entrada anterior (refatorada para usar o módulo comum; ganhou nova tentativa quando a conexão cai). **Segurança:** `userName`/`password` (tag, atributo ou chave) de qualquer recurso nunca vão para a planilha (`eh_sensivel`), exceto as credenciais das câmeras na aba Câmeras (entrada de 27/10/2026); a consulta de usuários do NVR (`userManager`) não é usada; só leitura, pausa entre consultas, timeout, nova tentativa em queda de conexão e limite total de 300 s por NVR; o primeiro recurso (`deviceInfo`/`getSystemInfo`) sem resposta aborta a coleta sem insistir (evita bloquear a conta por login inválido). Uma seção com erro de leitura fica vazia sem derrubar o resto. **Pacote:** `processar_nvr` grava a planilha na pasta de trabalho e devolve o caminho em `_planilha`; `run_backup` remove essa chave antes de reportar ao servidor e move o arquivo para `NVR/PLANILHA/<cliente>_<máquina>_<DD-MM-AAAA>.xlsx` dentro do pacote final (ZIP global da máquina; fica fora do `backup.zip` do equipamento). Com mais de um NVR na máquina, o nome do NVR entra no nome de todas as planilhas; sem `customer_name` (servidor antigo ou máquina sem Cliente) o nome fica `<máquina>_<data>.xlsx`. API: `GET /agent/config` ganhou `customer_name` (opcional). Dependência nova: `openpyxl>=3.1.0` (se não carregar, só as planilhas somem). Tempo acrescentado por NVR: cerca de 15 a 40 s. **Validação:** `processar_equipamento` do agente nos equipamentos reais (Motorola 192.168.124.2, Hikvision 192.168.20.2, Intelbras 192.168.75.6); formato dos XMLs da Motorola conferido também em 192.168.5.2 e 192.168.5.5. Não testados: firmware Motorola 1.4.x, DVR analógico Hikvision/Intelbras e o build do PyInstaller com `openpyxl`. Versão do agente não alterada (entra na próxima).
**Arquivos:** agent/src/nvr/planilha_comum.py, agent/src/nvr/motorola/planilha.py, agent/src/nvr/hikvision/planilha.py, agent/src/nvr/intelbras/planilha.py, agent/src/application/backup_job.py, agent/requirements.txt, server/api/schemas.py, server/api/routers/agent.py, PROJECT_SPEC.md
**Breaking Change:** Não. Campo novo e opcional em `GET /agent/config`; agentes antigos o ignoram e servidores antigos não o enviam.
**Branch:** helena

### [2026-10-23] — Agente 1.1.24: backup manual do UNM2000 gera uma exportação nova na hora

**Alteração:** versão 1.1.24 do agente, que leva a exportação sob demanda do UNM2000 (entrada abaixo). Versão em `updater.py`, `installer.iss` e `package.json`.
**Arquivos:** agent/src/application/updater.py, agent/installer.iss, server/dashboard/package.json, PROJECT_SPEC.md
**Breaking Change:** Não.
**Branch:** isaque

### [2026-10-23] — UNM2000: o backup manual dispara uma exportação nova pela API local

**Alteração:** no equipamento OLT/UNM2000 (agente instalado no próprio servidor do UNM2000), o backup MANUAL do dashboard passa a pedir ao UNM2000 uma exportação completa da configuração antes de copiar o zip (hoje o agente só copiava o `AAAAMMDD_HHMMSS_allback.zip` gerado pelo agendamento das 03:00 do próprio UNM2000, na pasta de origem). Novo `agent/src/olt/unm2000_api.py` (`exportar_configuracao_unm2000`): `POST http://127.0.0.1:52302/unmcmcgi` (JSON), `Logon` (senha em MD5), lista os zips (`GetStoreFileInfo`, `storeflag` 1), espera ficar ocioso (`GetExportEMSCfgStatus`), `ExportEMSCfg` (`type` 0) e aguarda um zip novo aparecer e o status voltar a 100%; limite de 10 minutos; só esses 4 operadores (sem `Logout`, que devolve erro 502 no UNM2000). A exportação leva cerca de 46 s (medido em produção). `trigger` passa por `run_backup` → `processar_equipamento` → `processar_olt` → `realizar_backup_olt`; o backup agendado NÃO muda (usa o zip das 03:00). A exportação é OPT-IN: só roda com `config_extra.exportar_no_manual` verdadeiro, gravado pelo painel quando o formulário do UNM2000 recebe usuário e senha da API (campos novos e opcionais em `EquipamentoFormModal.tsx`/`utils.ts`; em branco o equipamento fica como antes, com o preenchimento `unm2000`/`unm2000`). Host `127.0.0.1` e porta `52302` por padrão (`config_extra.host_api` e `porta_api` opcionais, sem campo no painel). Falha ou tempo esgotado da exportação marca o equipamento como ERRO. Atenção: a retenção local do UNM2000 (10 arquivos, definida pelo cliente) faz cada exportação apagar o zip mais antigo da pasta; o agente copia o novo logo em seguida. Um teste real em 23/10/2026 confirmou a API e a rotação. Fluxo validado com respostas simuladas (sintaxe e 4 cenários) no Docker.
**Arquivos:** agent/src/olt/unm2000_api.py, agent/src/olt/unm2000.py, agent/src/application/backup_job.py, server/dashboard/src/api/types.ts, server/dashboard/src/pages/Machines/MachineDetail/utils.ts, server/dashboard/src/pages/Machines/MachineDetail/components/EquipamentoFormModal.tsx, PROJECT_SPEC.md
**Breaking Change:** Não.
**Branch:** isaque

### [2026-10-23] — Agente 1.1.23: telemetria de HD dos NVR/DVR Motorola

**Alteração:** versão 1.1.23 do agente, que leva a telemetria de HD da Motorola (detalhes na entrada abaixo). Validada em 23/10/2026 nos equipamentos reais .9 (firmware 1.4.8), .10 (DVR, 1.3.8) e .8 (1.3.4): capacidade, idade e temperatura coincidem com o relatório da exploração, e a descoberta de câmeras (login extraído) continua igual. Versão em `updater.py`, `installer.iss` e `package.json`. Sem mudança de contrato nem de banco.
**Arquivos:** agent/src/application/updater.py, agent/installer.iss, server/dashboard/package.json, PROJECT_SPEC.md
**Breaking Change:** Não.
**Branch:** isaque

### [2026-10-23] — Telemetria de HD dos NVR/DVR Motorola (NVMS-9000)

**Alteração:** a Motorola (TVT, protocolo NVMS-9000) passa a ter telemetria de discos, no mesmo formato da Hikvision: novo `agent/src/nvr/motorola/telemetry.py` (`coletar_telemetria_motorola`) consulta SOMENTE `queryStorageDevInfo` (modelo/capacidade em MB; o id do disco é um GUID), `queryDiskStatus` (`read/write`, `read` ou `bad`; o XML muda entre firmware 1.3.x, texto no `<item>`, e 1.4.x, filho `<diskStatus>`) e `queryDiskSmartInfo` por disco (`powerOnDays`, `temperature`, `diskStatus` good/lowHealth/bad). Resultado: `{"disks": [{device: "HDD<slot>", status, percent: None, total_gb, free_gb: None, power_on_days, temperature_c}]}`; `freeSpace` é sempre 0 (gravação em loop), então não há percentual de uso. Status: `ERRO` (estado `bad` ou SMART `bad`) > `SAUDE_BAIXA` (SMART `lowHealth`) > `SOMENTE_LEITURA` (estado `read`) > `OK`; `StatusBadge` ganhou `SOMENTE_LEITURA` e `SAUDE_BAIXA`. Sem CPU, RAM, uptime nem rede (a Motorola não expõe). Chamadas em sequência, pausa de 1 s e timeout de 30 s (os DVR respondem em até 30 s); qualquer falha devolve `None` e o backup segue. O login NVMS-9000 foi extraído de `buscar_cameras` para `abrir_sessao_motorola` (`cameras.py`), sem mudança de comportamento; a telemetria faz um login próprio por execução. **Regra de segurança:** o código usa lista fixa de endpoints; `queryPlatformCfg` reiniciou três NVR com firmware 1.3.3 em 22/10/2026 e nunca deve ser chamado; o XML bruto (alguns endpoints devolvem senha em texto claro) e o serial dos discos não vão para log. O agente ainda não foi liberado em versão nova; validação nos equipamentos reais pendente.
**Arquivos:** agent/src/nvr/motorola/telemetry.py, agent/src/nvr/motorola/cameras.py, agent/src/nvr/factory.py, server/dashboard/src/components/StatusBadge.tsx, server/dashboard/src/pages/Dashboards/widgets/TelemetriaEquipamentosWidget.tsx, PROJECT_SPEC.md
**Breaking Change:** Não.
**Branch:** isaque

### [2026-10-22] — Agente 1.1.22: uptime, idade e temperatura dos HDs dos NVR Hikvision

**Alteração:** versão 1.1.22 do agente, que leva a coleta de `uptime_seconds` e, por disco, `power_on_days` e `temperature_c` (detalhes e correção do `freeSpace` 0 na entrada abaixo). Servidor e painel já estavam em produção desde o commit `1c2e970`; os cartões dos HDs só mostram idade e temperatura depois que a máquina atualiza para a 1.1.22 e faz um backup. Versão em `updater.py`, `installer.iss` e `package.json`. Sem mudança de contrato nem de banco.
**Arquivos:** agent/src/application/updater.py, agent/installer.iss, server/dashboard/package.json, PROJECT_SPEC.md
**Breaking Change:** Não.
**Branch:** isaque

### [2026-10-22] — Telemetria do NVR Hikvision: uptime, idade e temperatura dos HDs, capacidade correta e medidores em anel

**Alteração:** a telemetria Hikvision passa a incluir `uptime_seconds` (`ISAPI/System/status`, `deviceUpTime`) e, por disco, `power_on_days` e `temperature_c` (`ISAPI/ContentMgmt/Storage/hdd/<id>/SMARTTest/status`, campos `powerOnDay` e `temprature`; consulta com timeout de 5 s por disco e falha isolada, nunca derruba a coleta). Verificado em dois NVR reais (DS-7732NI-K4/16P e DS-96256NI-I16): `powerOnDay` é o atributo SMART 9 (horas ligado) dividido por 24. **Correção:** os NVR em gravação por sobrescrita devolvem `freeSpace` = 0 em todos os discos, o que virava `percent` 100 e `free_gb` 0 (painel com "0 GB livres" e alerta de disco cheio falso); agora `freeSpace` 0 vira "desconhecido" (`percent` e `free_gb` nulos) e só a capacidade total é exibida. Servidor: `telemetria_equipamento_publica` repassa os campos novos (só numéricos) e `construir_telemetria_equipamentos` envia `uptime_seconds` ao widget. Painel: `RingGauge` ganhou `valueLabel` e `nivel` (opcionais; os usos atuais não mudam) e `label` opcional; `NVRTelemetryModal` mostra CPU e RAM em anel, tempo ligado em texto e um cartão por disco com anel de uso (quando o percentual é real), anel de temperatura (escala 0–70 °C, atenção acima de 50 e crítico acima de 60), capacidade e idade (`fmtIdade`); o widget "Gravadores" segue o mesmo padrão. Idade, uptime e rede ficam em texto (sem limite de 0 a 100%). Intelbras não muda (sem SMART/uptime; os campos novos ficam em "—"). Só o agente precisa de versão nova para coletar os dados; servidor e painel já os aceitam.
**Arquivos:** agent/src/nvr/hikvision/telemetry.py, server/api/services/dashboards/widgets.py, server/dashboard/src/api/types.ts, server/dashboard/src/pages/Dashboards/types.ts, server/dashboard/src/pages/Dashboards/widgets/TelemetriaEquipamentosWidget.tsx, server/dashboard/src/pages/Machines/MachineDetail/telemetry.ts, server/dashboard/src/pages/Machines/MachineDetail/components/NVRTelemetryModal.tsx, server/dashboard/src/pages/Overview/RingGauge.tsx, PROJECT_SPEC.md
**Breaking Change:** Não.
**Branch:** isaque

### [2026-10-22] — Agente 1.1.21: telemetria de rede dos NVR chega aos clientes

**Alteração:** versão 1.1.21 do agente, que leva a coleta de interfaces e tráfego de rede (`networks`) dos NVR Hikvision (ISAPI) e Intelbras (SNMP), integrada de `helena` no merge `dda48bc`. Servidor e painel já estavam em produção desde esse merge; o bloco de rede só aparece nos modais depois que a máquina atualiza para a 1.1.21. Versão em `updater.py`, `installer.iss` e `package.json`. Sem mudança de contrato nem de banco.
**Arquivos:** agent/src/application/updater.py, agent/installer.iss, server/dashboard/package.json, PROJECT_SPEC.md
**Breaking Change:** Não.
**Branch:** isaque

### [2026-10-22] — Telemetria de NVR: interfaces e tráfego de rede (Hikvision e Intelbras)

**Alteração (branch helena, integrada em isaque):** a telemetria de NVR/DVR passa a incluir `networks` (lista de interfaces com `name`, `ip`, `mac`, `status` UP/DOWN, `speed_mbps`, `recv_mbps` e `sent_mbps`). Hikvision: `ISAPI/System/Network/statistics` (taxa de entrada/saída em kbps, convertida para Mbps) e `ISAPI/System/Network/interfaces` (NIC, IP, MAC e velocidade); a taxa global vai na primeira interface. Intelbras: `IF-MIB` por SNMP (`1.3.6.1.2.1.2.2.1` e `1.3.6.1.2.1.31.1.1.1`), com taxa instantânea por amostragem de octetos. Servidor: `telemetria_equipamento_publica` (`widgets.py`) sanitiza `networks` (até 8 itens, textos em 50 caracteres, números validados) e só descarta a telemetria se CPU, RAM, discos e redes estiverem vazios. Painel: `NVRTelemetryModal.tsx` mostra um cartão por interface com setas de recebimento/envio em Mbps, MAC e selos de status e velocidade; `StatusBadge` ganhou `UP` (Conectado) e `DOWN` (Desconectado). Sem mudança de contrato nem de banco (a telemetria é JSON).
**Integração (merge em isaque):** as correções de RAM total/usada, do `post_report` (`telemetria`) e do `gerar_secretkey` que o changelog da colaboradora listava já estavam em `isaque` (1.1.19 e 1.1.20) e não vinham neste merge. **Bloqueado:** `archive/legacy_scripts/teste_motorola_telemetria.py` (script de teste de NVR Motorola com a senha padrão de equipamento gravada no código); não entra no repositório. Auditoria do merge: sem `datetime.now`/`timezone` nas linhas adicionadas; compose, nginx, `models.py`, migrações, `requirements*.txt` e `build.ps1` intocados. O agente continua em 1.1.20 (nenhuma versão nova foi gerada).
**Arquivos:** agent/src/nvr/hikvision/telemetry.py, agent/src/nvr/intelbras/telemetry.py, server/api/services/dashboards/widgets.py, server/dashboard/src/api/types.ts, server/dashboard/src/components/StatusBadge.tsx, server/dashboard/src/pages/Machines/MachineDetail/components/NVRTelemetryModal.tsx, PROJECT_SPEC.md
**Breaking Change:** Não.
**Branch:** helena, isaque

### [2026-10-22] — Checagem obrigatória de merge de colaboradores

**Alteração:** análise do merge de 06/10 (`538600f`, ADR-006) e do merge de 22/10 (`28212ef`, telemetria de NVR, limpo). O merge de 06/10 levou 25 arquivos, entre eles `models.py` e `routers/agent.py` com `datetime.now(timezone.utc)`, `docker-compose.yml` com `7005`/`pg_data_local`, `nginx.conf` reescrito e arquivos soltos na raiz; a correção real foi o merge auditado de 09/10 (`415f0cc`). O compose voltou em 13/10 (`4c18e45`, merge `7ec3cc4`), e desde então houve 13 merges de `helena` em `isaque` sem entrada de auditoria. Passa a valer a checagem descrita na seção 11 ("Auditoria de merge de ramos de colaboradores") e no `CLAUDE.md`. Nova incompatibilidade IC-016 (`nginx.conf` com `error_log debug`).
**Arquivos:** PROJECT_SPEC.md, CLAUDE.md
**Breaking Change:** Não.
**Branch:** isaque

### [2026-10-22] — Auditoria do PROJECT_SPEC contra o código (só documentação)

**Alteração:** as descrições do documento foram conferidas com o código e corrigidas. Nenhum código, REGRA, ADR (exceto a redação abaixo) ou contrato mudou.
- Seção 2: `python-dotenv`, `pyzipper` (servidor) e `pysnmp` (agente).
- Seção 3: `agent/src/application/estado.py`, `agent/src/nvr/intelbras/`, `services/backup_runs.py`, `api/dashboards.ts`; `routers/nvrs.py` descrito como ativo e oculto do OpenAPI.
- Seção 5: tabelas `client_groups`, `nvr_cameras` e `customer_backup_runs`; colunas `clients.group_id`, `clients.queue_order` e `backups.run_id`; `clients.api_key_hash` é UNIQUE.
- Seção 8: `GET /backups/{id}`, `POST .../cameras/import`, `PUT/DELETE .../cameras/{canal}`, `X-Publish-Token` no registro de versões e as rotas legadas `/clients/{machine_id}/nvrs`.
- Seção 9: nome exibido do serviço (`Trilan — Agente Backup`), `agent.conf` com a seção `[auth]`, e a marca (`config_extra.marca`) decidindo antes da ordem de detecção do factory.
- Seção 12: `PUBLISH_TOKEN`, `MAX_UPLOAD_MB` e `RUN_*`.
- Seção 13: `DVR` e `MOTOROLA` são tipos detectados pelo agente, nunca gravados em `nvrs.tipo` (a marca fica em `config_extra.marca`); NVR Intelbras (SNMP).
- Seção 17: entrada no índice; `OutputBaseFilename` do instalador é fixo.
- Seção 11: tabela de ramos corrigida — `isaque` em `projetoswmfa` (privado) é a produção; `helena` e `integracao-equipamentos` são de colaboradores, sem acesso direto à `isaque`. A porta 7001 do documento estava certa e **não** mudou. `CLAUDE.md`: o repositório `trilan-nvr-backup-automation` é o mesmo `backup-automation` (renomeado) e foi acrescentada a linha com os papéis dos ramos.
- ADR-008: redação ajustada para `.claude/` (exceto `.claude/skills/`, que é versionada). REGRA-003: documentados `X-Publish-Token` e `X-Dashboard-Token` (rotas específicas) e que `rotate-key` também devolve a chave; o contrato não mudou.
- Seção 15: IC-013 (repositório público com histórico exposto — crítica), IC-014 (link do dashboard montado com `PUBLIC_URL`) e IC-015 (`docker-compose.yml` versionado com `7005` e `pg_data_local`, valores de uma colaboradora; a produção usa 7001).
- Não alterado: o texto da REGRA-001 (exceções de `machines.py`, `storage_service.py` e `customers.py:375` aguardam aprovação) e o changelog de 09/10, que continua como registro histórico (a rejeição de `7005`/`pg_data_local` ali descrita foi desfeita no ramo `isaque` em 13/10).
**Arquivos:** PROJECT_SPEC.md, CLAUDE.md
**Breaking Change:** Não.
**Branch:** isaque

### [2026-10-22] — Painel: pausar/retomar equipamento não recarrega mais a página inteira

**Problema:** em `MachineDetail/index.tsx`, depois de pausar/retomar, salvar ou remover um equipamento (e salvar a máquina ou gerar nova API Key), o código chamava `load()` com o spinner (`setLoading(true)`), que troca a tela inteira pelo carregando (`if (loading) return <spinner/>`). A página desmontava e o usuário perdia a posição (tinha de voltar à seção de equipamentos).
**Correção:** essas ações passam a chamar `load(true)` (recarga silenciosa, a mesma do polling de 10 s): a lista atualiza no lugar, sem spinner e sem perder a rolagem. Só frontend; o servidor e o agente não mudam. Os fluxos de importação/exclusão de câmeras em lote continuam com o spinner de propósito (`setBusy`).
**Arquivos:** server/dashboard/src/pages/Machines/MachineDetail/index.tsx, PROJECT_SPEC.md
**Breaking Change:** Não.
**Branch:** isaque

### [2026-10-22] — Agente 1.1.20: RAM total/usada na telemetria dos NVR (Hikvision e Intelbras)

**Alteração (branch helena, integrada em isaque):** a telemetria passa a incluir `ram_total_gb` e `ram_used_gb`. Hikvision: `_calcular_ram` em `telemetry.py` lê `memoryUsage` e `memoryAvailable` (MB) e calcula o percentual, o total e o usado em GB; sem `memoryAvailable`, mantém o valor bruto como percentual quando está entre 0 e 100. Intelbras: o SNMP lê também o OID de RAM total (`1.3.6.1.4.1.1004849.2.1.9.1.0`, em MB) e deriva o usado a partir do percentual. `crypto.gerar_secretkey` passa a aceitar senha `None` (tratada como vazia). Servidor: `telemetria_equipamento_publica` repassa os dois campos novos (só numéricos; o resto vira `None`). Painel: `types.ts`, `NVRTelemetryModal.tsx` e `ServerHealthCard.tsx` exibem a RAM em GB quando disponível. Sem mudança de contrato nem de banco (a telemetria é JSON). O efeito aparece a cada backup após a máquina atualizar para a 1.1.20.
**Arquivos:** agent/src/backup/crypto.py, agent/src/nvr/hikvision/telemetry.py, agent/src/nvr/intelbras/telemetry.py, server/api/services/dashboards/widgets.py, server/dashboard/src/api/types.ts, server/dashboard/src/pages/Machines/MachineDetail/components/NVRTelemetryModal.tsx, server/dashboard/src/pages/Machines/MachineDetail/components/ServerHealthCard.tsx, agent/src/application/updater.py, agent/installer.iss, server/dashboard/package.json
**Breaking Change:** Não.
**Branch:** helena, isaque

### [2026-10-22] — Agente 1.1.19: correção: telemetria dos NVR nunca chegava ao servidor

**Problema:** `post_report` (`agent/src/application/api_client.py`) montava cada item de `nvr_results` com `nome`, `tipo`, `status` e `cameras`, mas **não** com `telemetria`. O agente coletava CPU/RAM/discos (Hikvision por ISAPI, Intelbras por SNMP), o servidor já sabia gravar `nvrs.last_telemetry_status`, porém o campo se perdia no envio — `last_telemetry_status` ficava vazio e os widgets "Gravadores" e os indicadores de disco do "Resumo" apareciam sem dados. Afetava todas as versões do agente até a 1.1.18 (inclusive a branch `helena`).

**Correção:** `post_report` passa a enviar `"telemetria": r.get("telemetria")` (`None` continua sendo ignorado pelo servidor). Sem mudança de contrato nem de servidor. Teste de regressão: `tools/teste_telemetria_nvr_e2e.py`. Liberada na versão 1.1.19 do agente; o efeito aparece a cada backup após a máquina atualizar.

### [2026-10-23] — Telemetria de NVRs Motorola (CPU, RAM, Discos e Rede)

**Alteração:** Suporte a coleta de telemetria em gravadores Motorola (arquitetura NVMS-9000 / TVT):
1. Script de diagnóstico e dump (`teste backup motorola/dump_motorola_telemetria.py`): baseado no padrão do `dump_motorola_cameras.py`, conecta via NVMS-9000 (`reqLogin`/`doLogin` com SHA-512 ou Base64), testa envelopes gerais e com `requireField` para armazenamento (`queryDiskStatus`, `queryDiskDetailInfo`, `queryStorageCapacity`), CPU/RAM (`queryCpuStatus`, `queryMemoryStatus`, `queryDevStatus`) e rede (`queryNetCfg`, `queryNetStatus`), salvando os XMLs brutos em `respostas_telemetria_<ip>/` e exibindo o resumo consolidado e o JSON formatado.
2. Agente (`agent/src/nvr/motorola/telemetry.py`): novo módulo `coletar_telemetria_motorola` extrai CPU (`%`), RAM (`%`, total e usado em GB), tabela de discos (identificador, status normalizado para o `StatusBadge`, percentual de uso, capacidade total e livre em GB) e interfaces de rede (nome, status UP/DOWN, IP, MAC, velocidade e taxas de envio/recebimento).
3. Despacho no `agent/src/nvr/factory.py`: `coletar_telemetria_nvr()` roteia para `coletar_telemetria_motorola` quando `marca == "MOTOROLA"` ou `tipo_nvr == "MOTOROLA"`, integrando diretamente à tela de telemetria (`NVRTelemetryModal`) e aos widgets de gravadores sem exigir mudanças no backend ou frontend.
**Arquivos:** agent/src/nvr/motorola/telemetry.py, agent/src/nvr/factory.py, teste backup motorola/dump_motorola_telemetria.py, teste backup motorola/dump_motorola_cameras.py, PROJECT_SPEC.md
**Breaking Change:** Não.
**Branch:** helena

### [2026-10-21] — Agente 1.1.18: Telemetria de NVR Intelbras via SNMP

**Alteração:** NVR com `config_extra.marca = "Intelbras"` agora coleta telemetria por SNMPv2c (porta 161, community "Public" por padrão, configurável em `config_extra.snmp_community`) em vez de ISAPI: novo `agent/src/nvr/intelbras/telemetry.py` (`coletar_telemetria_intelbras`, usando `pysnmp.hlapi.asyncio`) lê RAM (`%` de uso, OID da MIB proprietária Intelbras) e a tabela de HDs (dispositivo, status, capacidade e livre em GB), traduzindo o status (Normal/Error/Abnormal/...) para os rótulos do `StatusBadge`. Sem OID de CPU na MIB Intelbras — o card mostra "—" nesse campo, igual a qualquer equipamento sem o dado. `factory.coletar_telemetria_nvr()` passa a receber `marca`/`snmp_community` e rotear para SNMP (Intelbras) ou ISAPI (Hikvision e demais); `buscar_cameras()` trata `marca="Intelbras"` como `"HIKVISION"` (câmeras/gravações continuam via ISAPI, que os NVRs Intelbras também falam). O resultado tem o mesmo formato do Hikvision (`cpu_percent`/`ram_percent`/`disks`), então `NVRTelemetryModal` exibe os dois fabricantes sem nenhuma mudança de frontend. Novo seletor "Intelbras" na Marca do NVR (`EquipamentoFormModal.tsx`, antes agrupado em "Hikvision / Intelbras / Outros"). Build: `pysnmp` no `requirements.txt` e `--collect-all pysnmp`/`--collect-all pyasn1` no `build.ps1` (MIBs e módulos carregados dinamicamente, precisam ser coletados à parte pelo PyInstaller).
Integração (merge em isaque): a dependência foi fixada em `pysnmp>=7.1,<8.0.0` — com a faixa original (`>=6.1.2,<7`) o pip instalava a 6.2.6, que não tem `get_cmd`/`walk_cmd` (`ImportError`), o que derrubaria o processamento de NVRs; o módulo foi validado contra um simulador SNMP (RAM, discos e status; community errada devolve `None`) com pysnmp 7.1.30 em Python 3.12 e 3.14. O import em `factory.py` passou a ser protegido (`try/except`): falha do pysnmp desativa só a telemetria Intelbras e nunca o backup. Versão do agente 1.1.18.
**Arquivos:** agent/src/nvr/intelbras/telemetry.py, agent/src/nvr/intelbras/__init__.py, agent/src/nvr/factory.py, agent/src/application/backup_job.py, agent/requirements.txt, agent/build.ps1, server/dashboard/src/pages/Machines/MachineDetail/components/EquipamentoFormModal.tsx, PROJECT_SPEC.md
**Breaking Change:** Não.
**Branch:** helena, isaque

### [2026-10-21] — Dashboards por Cliente: redimensionar com o mouse e conteúdo adaptável (rodada B)

**Alteração:** Em modo de edição cada componente ganha alças (borda direita, borda inferior e canto) para redimensionar com o mouse como uma janela, com encaixe na grade (colunas de 1/12 da largura e linhas de 50px), tamanho mínimo por tipo de widget, etiqueta "N col × M lin" durante o arrasto e atualização ao vivo do layout; "Largura total" e "Ajustar ao conteúdo" (também por duplo clique no canto) substituem os seletores de ¼/½. O conteúdo dos componentes se reorganiza conforme a área (quebra de linha, grades `auto-fit`, gráfico do histórico desenhado no tamanho real) e, no limite, rola dentro do quadro: nenhuma informação é cortada. O componente "Saúde do servidor" passou a mostrar sempre "Atualizado há …" (o servidor envia `segundos_desde_contato` e o tempo continua envelhecendo no navegador) e "Aguardando a primeira comunicação" quando a máquina nunca se comunicou; `iso()` deixou de gerar datas com fuso duplicado.
**Arquivos:** server/dashboard/src/pages/Dashboards/DashboardCanvas.tsx, WidgetAcoesEdicao.tsx, DashboardWorkspace.tsx, WidgetFrame.tsx, types.ts, widgets/*, server/dashboard/src/index.css, server/api/services/dashboards/widgets.py
**Breaking Change:** Não.
**Branch:** isaque

### [2026-10-21] — Dashboards por Cliente: tamanho livre dos componentes e pizza de status dos NVRs (rodada A)

**Alteração:** O tamanho dos componentes deixa de ser fixo: `largura` vale 2 a 12 colunas e `altura` 1 a 40 linhas de 50px (antes 1–4 linhas de 150px). Layouts antigos (`schema_version` 1) são convertidos na leitura (altura × 3) para `schema_version` 2, sem tocar no banco até o próximo salvamento. Cada tipo de widget ganha tamanho mínimo no front (`larguraMin`/`alturaMin`) para o conteúdo não quebrar. Novo widget `status_nvr` ("Status dos NVRs (pizza)"): gráfico de pizza SVG da situação das câmeras de cada NVR (gravando, sem gravação, offline, não verificado) com cores fixas por status, uma pizza por NVR ou uma agregada; reaproveita `last_recording_status` e a lista branca de campos/isolamento por cliente (`ids_referenciados` cobre a chave `equipamentos` do novo tipo).
**Arquivos:** server/api/services/dashboards/layout.py, widgets.py, server/dashboard/src/pages/Dashboards/types.ts, useElementSize.ts, PieChart.tsx, widgets/StatusNvrWidget.tsx, widgets/registry.tsx, server/dashboard/src/index.css
**Breaking Change:** Não (layouts antigos são convertidos na leitura).
**Branch:** isaque

### [2026-10-21] — Dashboards por Cliente: componente "Gravadores" e indicadores de disco no Resumo

**Alteração:** A telemetria dos NVR/DVR Hikvision (`nvrs.last_telemetry_status`: CPU, RAM e discos) passa a alimentar o dashboard do Cliente. Novo tipo de widget `telemetria_equipamentos` ("Gravadores (CPU, RAM e discos)": anéis de CPU/RAM, status e ocupação de cada disco, alerta quando o disco tem status diferente de OK/REPOUSO ou ocupação >= 90%, filtro de gravadores e opção "apenas com problema") e três indicadores novos no Resumo (`gravadores_com_telemetria`, `discos_total`, `discos_com_problema`; os tiles de disco só aparecem se houver telemetria). A resposta usa lista branca de campos (sem IP, usuário, senha ou `config_extra`) e o isolamento por cliente cobre a chave `equipamentos` do novo widget (`ids_referenciados`). Nenhuma mudança no agente nem no banco.
**Arquivos:** server/api/services/dashboards/widgets.py, server/api/services/dashboards/layout.py, server/dashboard/src/pages/Dashboards/types.ts, widgets/TelemetriaEquipamentosWidget.tsx, widgets/registry.tsx, widgets/ResumoWidget.tsx, WidgetConfigModal.tsx
**Breaking Change:** Não.
**Branch:** isaque

### [2026-10-21] — Telemetria de NVR Hikvision (CPU/RAM/Discos) e status no painel

**Alteração:** (1) Agente: novo `src/nvr/hikvision/telemetry.py` (`coletar_telemetria_hikvision`) lê `ISAPI/System/status` (CPU/RAM) e `ISAPI/ContentMgmt/Storage/hdd` (discos: capacidade, livre, status) de NVR/DVR Hikvision, convertendo MB→GB e calculando o percentual de uso de cada disco; `factory.py` expõe `coletar_telemetria_nvr()`, que só roda para `tipo_nvr` `NVR`/`DVR` (Motorola retorna `None`). `backup_job.processar_nvr` inclui o resultado em `"telemetria"` no retorno do backup. (2) API: `NVRResult.telemetria` (relatório do agente) grava em `NVR.last_telemetry_status` (coluna JSON nova, migração inline em `main.py`); exposta em `NVRResponse.last_telemetry_status`. (3) Painel: botão "Telemetria" no card de equipamento NVR (`EqCard.tsx`) abre `NVRTelemetryModal.tsx`, reaproveitando `MetricTile`/`PctBar` (CPU, RAM) e `StatusBadge` (status de cada disco: OK, Erro, Não Inicializado, Não Formatado, Repouso, Desconhecido — novas entradas no mapa de `StatusBadge.tsx`) e `fmtGb`/`fmtPct` de `telemetry.ts`. Sem dado (equipamento não-Hikvision ou offline na última coleta): modal mostra "Sem dados de telemetria disponíveis.".
**Arquivos:** agent/src/nvr/hikvision/telemetry.py, agent/src/nvr/factory.py, agent/src/application/backup_job.py, server/api/schemas.py, server/api/models.py, server/api/main.py, server/api/routers/agent.py, server/dashboard/src/api/types.ts, server/dashboard/src/components/StatusBadge.tsx, server/dashboard/src/pages/Machines/MachineDetail/components/NVRTelemetryModal.tsx, server/dashboard/src/pages/Machines/MachineDetail/components/EqCard.tsx, server/dashboard/src/pages/Machines/MachineDetail/index.tsx, PROJECT_SPEC.md
**Breaking Change:** Não.
**Branch:** helena, isaque

### [2026-10-21] — Agente 1.1.17: Suporte Completo a Câmeras IP Motorola / ONVIF (MTIDM022603)

**Alteração:** (1) Agente (`rtsp_client.py`): Diferenciação entre NVRs Motorola multiplexados (NVMS-9000, que usam `/chID=N&streamType=main`) e câmeras IP standalone Motorola / ONVIF Profile S (como a Dome 2MP `MTIDM022603`), que passam a tentar as URLs padrão `/profile1` (stream principal), `/profile2` (sub-stream), `/live/ch0`, `/live/ch1`, `/?chID=1&streamType=main`, `/onvif1` e fallback ONVIF genérico. Evita que câmeras avulsas tentem endpoints exclusivos de NVR ou caiam no padrão Hikvision (`/Streaming/Channels/101`). (2) `_eh_motorola` e `_sem_playback`: câmeras diretas (`direct_camera=True`) ou modelos MTI/ONVIF são identificadas como câmeras avulsas sem playback em NVR, prevenindo tentativas de login NVR via SOAP/NVMS. (3) Frontend: Adicionada detecção de prefixo `MTI`/`MTIDM` e marca `MOTOROLA` como protocolo ONVIF no importador CSV (`useCameraImport.ts`) e opção explícita "Motorola (ONVIF)" nos modais de edição (`NVRCamerasGalleryModal.tsx` e `EquipamentoFormModal.tsx`).
(4) Proteção anti-lockout: no máximo 4 tentativas por captura e parada imediata em `401 Unauthorized`. Na integração (merge em isaque) ficou junto da checagem prévia da porta 554 e das mensagens de erro traduzidas sem usuário/senha, e a parada considera só `401 Unauthorized`.
**Arquivos:** agent/src/camera/rtsp_client.py, server/dashboard/src/pages/Machines/MachineDetail/hooks/useCameraImport.ts, server/dashboard/src/pages/Machines/MachineDetail/components/NVRCamerasGalleryModal.tsx, server/dashboard/src/pages/Machines/MachineDetail/components/EquipamentoFormModal.tsx, agent/src/application/updater.py, agent/installer.iss, server/dashboard/package.json, PROJECT_SPEC.md
**Breaking Change:** Não.
**Branch:** helena, isaque

### [2026-10-21] — Dashboards por Cliente (etapa 3: documentação e testes)

**Alteração:** Dashboard por Cliente documentado nas seções 3 (estrutura), 5 (tabela `customer_dashboards`), 7 (fluxo do link público: token com hash, fragmento da URL, 404 genérico, limites por IP, isolamento e listas brancas) e 8 (rotas). Nova skill do Claude `criar-widget-dashboard` (como registrar um tipo de widget no backend e no front). Testes de ponta a ponta no repositório: `tools/teste_dashboards_e2e.py` (API: isolamento entre clientes, token inválido/expirado/revogado/regenerado, limite de tentativas, permissão de edição, token sem acesso a rotas admin, resposta pública sem IP/credenciais) e `tools/dashboards_ui/` (Chromium headless em Docker: página pública e de administração, personalizar, salvar, compartilhar e revogar).
**Arquivos:** PROJECT_SPEC.md, CLAUDE.md, .claude/skills/criar-widget-dashboard/SKILL.md, tools/teste_dashboards_e2e.py, tools/dashboards_ui/*, tools/README.md
**Breaking Change:** Não.
**Branch:** isaque

### [2026-10-21] — Dashboards por Cliente (etapa 2B-2: compartilhamento e personalização pelo cliente)

**Alteração:** Painel "Compartilhar" na página do dashboard (admin): gerar o link (validade: sem validade, 7/30/90 dias ou data; permitir ou não a personalização pelo cliente), copiar o link (mostrado uma única vez — o servidor guarda só o hash), ativar/desativar, alterar a validade e a permissão de edição, gerar novo link (invalida o anterior) e revogar. A página pública `/d` passou a usar o mesmo editor (`DashboardWorkspace`): quando o link tem permissão de edição o cliente vê "Personalizar" (sem "Restaurar padrão" nem "Compartilhar") e o layout é salvo no servidor com controle de versão; sem permissão a página é somente leitura.
**Arquivos:** server/dashboard/src/pages/Dashboards/SharePanel.tsx, DashboardAdminPage.tsx, PublicDashboardPage.tsx
**Breaking Change:** Não.
**Branch:** isaque

### [2026-10-21] — Dashboards por Cliente (etapa 2B-1: editor e página de administração)

**Alteração:** Editor de dashboard (`DashboardWorkspace`): adicionar/remover componentes, arrastar para reordenar, largura (¼ a total) e altura por componente, configuração por componente (máquinas, equipamentos, tipos, período, visual) gerada a partir dos `campos` de cada tipo de widget (registro modular), filtro geral de período, prévia com dados reais do rascunho (`POST .../dashboard/preview`, admin e público com permissão de edição), salvar com controle de versão (409 em edição concorrente), descartar e restaurar o padrão. Nova página `/clientes/:id/dashboard` e botão "Dashboard" no detalhe do cliente.
**Arquivos:** server/dashboard/src/pages/Dashboards/*, server/dashboard/src/api/dashboards.ts, server/dashboard/src/App.tsx, server/dashboard/src/pages/Customers/CustomerDetail/*, server/api/routers/dashboards.py, server/api/routers/public_dashboard.py, server/api/services/dashboards/esquemas.py
**Breaking Change:** Não.
**Branch:** isaque

### [2026-10-21] — Dashboards por Cliente (etapa 2A: visão pública e widgets)

**Alteração:** Registro de widgets no front (resumo, saúde do servidor, status e histórico de backups, câmeras, equipamentos, texto), grade de 12 colunas (`.dash-grid`) e página pública `/d` (sem menu e sem login) que lê o token do fragmento da URL (`/d#<token>`), envia em `X-Dashboard-Token` por um cliente HTTP separado (sem JWT do painel) e atualiza os dados a cada 30 s. Novas rotas de opções para o editor: `GET /api/v1/clients/{id}/dashboard/opcoes` (admin) e `GET /api/v1/public/dashboard/opcoes` (só com permissão de edição). A rota `/d` do nginx do dashboard envia `Referrer-Policy: no-referrer`, `X-Robots-Tag: noindex` e `Cache-Control: no-store`.
**Arquivos:** server/dashboard/src/pages/Dashboards/*, server/dashboard/src/api/dashboards.ts, server/dashboard/src/App.tsx, server/dashboard/src/index.css, server/dashboard/nginx-spa.conf, server/api/routers/dashboards.py, server/api/routers/public_dashboard.py, server/api/services/dashboards/{dados,esquemas}.py
**Breaking Change:** Não.
**Branch:** isaque

### [2026-10-21] — Dashboards por Cliente (etapa 1: API)

**Alteração:** Nova tabela `customer_dashboards` (um dashboard por Cliente: layout JSON versionado + compartilhamento por link). Registro de tipos de widget plugáveis (`services/dashboards/`: resumo, saúde do servidor, status e histórico de backups, câmeras/gravação, equipamentos, texto) que montam os dados a partir de telemetria, backups e `last_recording_status` já existentes. Rotas de admin (JWT) em `/api/v1/clients/{id}/dashboard` (layout com controle de versão, link de compartilhamento: gerar/regenerar, ativar, validade, permitir edição, revogar) e catálogo em `/api/v1/dashboards/widgets`. Rotas públicas em `/api/v1/public/dashboard` autenticadas só por `X-Dashboard-Token` (token aleatório de 256 bits, guardado como hash SHA-256, mostrado uma única vez; 404 genérico para inválido/expirado/revogado; limite de requisições e de tentativas inválidas por IP em memória, válido para 1 worker). O servidor filtra tudo pelo cliente do token e a resposta pública omite IPs, credenciais e configurações dos equipamentos.
**Arquivos:** server/api/models.py, server/api/main.py, server/api/services/dashboards/*, server/api/routers/dashboards.py, server/api/routers/public_dashboard.py
**Breaking Change:** Não.
**Branch:** isaque

### [2026-10-21] — Agente 1.1.16: Fallback RTSP (TCP/UDP e sub-stream) e pareamento por nome/IP na Galeria VMS

**Alteração:** (1) Agente (`rtsp_client.py`): `test_rtsp_camera` agora utiliza fallback automático entre protocolos de transporte (TCP -> UDP) com `-stimeout 5000000` (5s), além de tentar o stream secundário (`102`) e formato simplificado (`/Streaming/Channels/1`) se o principal estiver saturado. Isso resolve o erro de timeout de 15s no FFmpeg em câmeras Hikvision mais antigas (ex: DS-2CD2012-I e DS-2CD2020-I) que funcionavam no VLC (que usa UDP por padrão) mas travavam no TCP forçado enquanto o VMS gravava. (2) Servidor (`equipamentos.py`): `get_nvr_cameras` para VMS pareia câmeras por nome e por IP (não apenas por número sequencial de canal), garantindo que nomes e IPs não se misturem e que câmeras sem registro prévio no banco utilizem o IP reportado pelo agente (eliminando câmeras "sem IP"). (3) `test_equipamento_rtsp`: recupera o IP do relatório de status e persiste automaticamente se o canal ainda não possuía IP cadastrado na galeria, evitando o erro falso "sem IP configurado". (4) `import_cameras`: casa câmeras existentes por nome/IP antes de casar por canal ao importar CSV/XLSX, preservando referências e imagens ao reimportar. (5) Integração (merge de helena em isaque): a captura ao vivo usa `-timeout` (o `-stimeout` não existe no ffmpeg 7.1 do agente e fazia toda captura falhar com "Unrecognized option"), checa a porta 554 antes das tentativas, limita o total a 20 s e devolve motivo traduzido sem usuário/senha. O pareamento de câmeras (nome, IP e nome parecido único, nunca por canal) foi extraído para `services/galeria_vms.py` e é usado pela Galeria, pela captura do painel e pelo envio da imagem da noite.
**Arquivos:** agent/src/camera/rtsp_client.py, agent/src/backup/file_manager/manager.py, server/api/routers/equipamentos.py, server/dashboard/src/pages/Machines/MachineDetail/hooks/useCameraImport.ts, agent/src/application/updater.py, agent/installer.iss, server/dashboard/package.json, server/api/services/galeria_vms.py, server/api/routers/agent.py
**Breaking Change:** Não.
**Branch:** helena, isaque

### [2026-10-21] — Agente 1.1.15: Galeria DIGIFORT/DEFENSE com câmeras casadas pelo nome e erro de captura sem senha

**Alteração:** Em equipamentos DIGIFORT/DEFENSE, o servidor passou a casar relatório, imagem da noite e status de captura pelo **nome** da câmera (antes era pelo canal, e a numeração do agente — ordem do export local — difere da da Galeria, o que trocava nome/IP/imagem entre câmeras). O agente envia o canal da Galeria e deduplica por nome. A captura ao vivo do agente verifica a porta 554 antes do ffmpeg, usa timeout de 20 s e devolve o motivo traduzido (porta inacessível, senha recusada, caminho RTSP não encontrado, tempo esgotado); a URL RTSP com usuário/senha nunca vai na mensagem, e o servidor também mascara credenciais recebidas de agentes antigos (rtsp-result, relatório e leitura da Galeria).
**Arquivos:** server/api/routers/agent.py, server/api/routers/equipamentos.py, agent/src/backup/file_manager/manager.py, agent/src/camera/rtsp_client.py
**Breaking Change:** Não (o servidor já corrige a leitura com agentes atuais; a correção do agente chega às máquinas na 1.1.15).
**Branch:** isaque

### [2026-10-20] — Visão Geral: Saúde do Servidor em destaque e layout personalizável

**Alteração:** Cada máquina da Visão Geral é um card com o nome do **cliente** como título e o nome da máquina pequeno, status do último backup, comunicação ("Atualizado agora/há N s", ou última comunicação quando offline) e a Saúde do Servidor como conteúdo principal em medidores em anel (CPU, RAM, GPU e um anel por disco) e as placas de rede físicas em linhas compactas. A página atualiza a cada 10 s. O botão "Personalizar" liga o modo de edição: arrastar e soltar para reordenar, largura por card (¼, ⅓, ½, ⅔, total, grade de 12 colunas) e escolha de quais máquinas aparecem. A escolha fica no `localStorage` do navegador (chave `trilan.overview.layout.v1`), sem mudança no servidor; máquinas novas aparecem sozinhas no fim. O card é compacto (largura padrão ¼) para ver muitas máquinas de uma vez.
**Arquivos:** server/dashboard/src/pages/Overview/ (index.tsx, layout.ts, MachineHealthCard.tsx, RingGauge.tsx), pages/Machines/MachineDetail/components/ServerHealthCard.tsx (exports), src/index.css
**Breaking Change:** Não.
**Branch:** isaque

### [2026-10-20] — Skills: três externas instaladas e as do projeto atualizadas

**Alteração:** (1) Instaladas em `.claude/skills/`, baixadas direto do GitHub e revisadas antes: `fastapi` (fastapi/fastapi@6f28852), `vercel-react-best-practices` (vercel-labs/agent-skills@063bee9) e `docker-compose-patterns` (docker/skills@38df58b). (2) Reescritas com a estrutura atual: `criar-novo-agente` (apontava para `agente_unm.py`, que não existe mais), `criar-endpoint-fastapi` (agora com REGRA-001/002/003/004/005/007 e o fluxo dashboard/PROJECT_SPEC) e `gerenciar-containers` (usa o `docker-compose.local.yml`; o de produção é só do Dokploy; testes em container). (3) `CLAUDE.md` registra como aplicar as externas neste projeto e como instalar novas sem `npx skills`.
**Arquivos:** .claude/skills/*, CLAUDE.md, PROJECT_SPEC.md
**Breaking Change:** Não.
**Branch:** isaque

### [2026-10-20] — Skills só para o Claude Code

**Alteração:** As skills do projeto saem de `.agents/skills/` (lida automaticamente pelo Antigravity/agy, usado como executor) e passam para `.claude/skills/`, que só o Claude Code lê: `criar-endpoint-fastapi`, `criar-novo-agente`, `gerenciar-containers` e `find-skills`. O `professional-frontend` foi removido. O `.gitignore` versiona só `.claude/skills/`; o resto de `.claude/` (permissões locais) continua fora do git. `.agents/` fica só com `rules/git-deploy.md`.
**Arquivos:** .gitignore, .claude/skills/*, .agents/skills/* (removidos), CLAUDE.md, PROJECT_SPEC.md
**Breaking Change:** Não.
**Branch:** isaque

### [2026-10-20] — Painel: Saúde do Servidor com resumo e detalhes

**Alteração:** O card "Saúde do Servidor" da página da máquina mostra um status geral (Saudável/Atenção/Crítico, ou Offline), quando os dados foram atualizados, blocos de CPU, RAM e GPU, a lista de todos os discos (usado, livre, total e barra) e todas as placas de rede (físicas em destaque, virtuais atenuadas, com envio e recebimento). O botão "Ver detalhes" abre um modal com cada disco (sistema, usado, livre, total), memória usada/livre, cada placa de rede (física ou virtual) e a GPU com memória. A barra de rede comparada a 1 Gbps fixo saiu. Limites únicos em `telemetry.ts`: atenção acima de 75%, crítico acima de 90%. Sem mudança no agente nem na API: usa a telemetria que já chega no ping.
**Arquivos:** server/dashboard/src/pages/Machines/MachineDetail/telemetry.ts, components/ServerHealthCard.tsx, components/ServerHealthModal.tsx, components/TelemetryBar.tsx, components/MachineInfoCards.tsx, utils.ts, index.tsx
**Breaking Change:** Não.
**Branch:** isaque

### [2026-10-20] — Agente 1.1.14: Galeria RTSP para DIGIFORT e DEFENSE

**Alteração:** Equipamentos DIGIFORT e DEFENSE ganham a mesma Galeria de Câmeras do NVR (Referência Ideal + Imagem da Noite via RTSP), já que cada câmera é uma câmera IP própria (ip/usuário/senha/modelo individuais), não um canal do mesmo NVR. (1) `nvr_cameras` ganha `ip`, `username`, `password` (Fernet) e `modelo`, opcionais (NULL em NVR comum). (2) Três formas de popular a galeria: `POST .../cameras/import` (CSV/XLSX exportado do equipamento, ou `sync_from_machine=true` para copiar as câmeras avulsas tipo `CAMERA` da máquina) e `PUT/DELETE .../cameras/{canal}` para editar/remover uma câmera manualmente. (3) `GET .../cameras` resolve o canal "N/A" que DIGIFORT/DEFENSE reportam (casa pelo nome com a galeria ou usa o próximo canal livre) e devolve `ip`/`username`/`modelo`/`has_password`. (4) `POST .../test-rtsp` em equipamento DIGIFORT/DEFENSE exige `canal`, busca a câmera da galeria e monta a tarefa com `direct_camera=True` + `stream_principal=True` (sem canal de NVR); o agente (`executar_tarefa_rtsp`) captura sempre ao vivo nesse caso, para os modos `ao_vivo`/`referencia`/`noite`. (5) `GET /agent/config` envia `cameras_config` (ip/usuário/senha decriptada/modelo) de cada equipamento DIGIFORT/DEFENSE; no backup da madrugada, `capturar_imagens_noite_vms` (novo, em `rtsp_client.py`) captura 1 frame por câmera (stream principal), respeitando um orçamento de 20 min (`LIMITE_IMAGENS_NVR_S`), e envia para `POST /agent/nvr-cameras/night-image` (que agora aceita `ip`/`modelo` opcionais). DIGIFORT cruza isso com `export_cameras.csv` local (`get_detalhes_cameras`, novo); DEFENSE usa só `cameras_config` (o status de queda ainda vem do Webhook CSV). (6) Dashboard: Galeria mostra os botões "Importar CSV/XLSX", "Sincronizar da Máquina" e "+ Câmera" (editar IP/usuário/senha/modelo) quando o equipamento é DIGIFORT/DEFENSE; botões "Galeria" e "Gravações" no card do equipamento passam a aparecer para DEFENSE também (DIGIFORT já tinha).
**Arquivos:** server/api/models.py, server/api/main.py, server/api/schemas.py, server/api/routers/agent.py, server/api/routers/equipamentos.py, agent/src/camera/rtsp_client.py, agent/src/application/webhook_digifort.py, agent/src/backup/file_manager/manager.py, agent/src/olt/unm2000.py, agent/src/application/backup_job.py, agent/src/vms/defense.py, server/dashboard/src/api/types.ts, server/dashboard/src/pages/Machines/MachineDetail/hooks/useCameraImport.ts, server/dashboard/src/pages/Machines/MachineDetail/components/EqCard.tsx, server/dashboard/src/pages/Machines/MachineDetail/components/NVRCamerasGalleryModal.tsx, server/dashboard/src/pages/Machines/MachineDetail/index.tsx, agent/src/application/updater.py, agent/installer.iss, server/dashboard/package.json
**Breaking Change:** Não (NVR comum não é afetado; agente antigo em DIGIFORT/DEFENSE simplesmente não recebe `cameras_config` nem captura a imagem da noite, como hoje).
**Branch:** helena

### [2026-10-19] — Publicação de versões: release no repositório público e cadastro sob demanda

**Alteração:** (1) Ao gerar os executáveis, a release (tag = versão, título `v<versão>`, só `TrilanAgentService.exe` e `TrilanAgentTray.exe`) é publicada em `isaqueschaffer/backup-automation` (público; os agentes baixam daqui). (2) O cadastro da versão no painel é sob demanda: só quando o usuário pedir e informar a senha do painel, via `agent/publish_version.ps1`. (3) Servidor: `POST /api/v1/admin/agent-version` passa a aceitar também o header `X-Publish-Token` (variável `PUBLISH_TOKEN`; vazia = desativado), que só serve para registrar versões. Regras fixas registradas em `CLAUDE.md`.
**Arquivos:** CLAUDE.md, agent/publish_version.ps1, server/api/auth.py, server/api/config.py, server/api/routers/agent_update.py, server/.env.example
**Breaking Change:** Não.
**Branch:** isaque

### [2026-10-19] — Agente 1.1.13: nome do serviço no Windows

**Alteração:** O nome exibido do serviço em services.msc passa de "Trilan — Agente Backup NVR" para "Trilan — Agente Backup" (`_svc_display_name_` em `service.py`). Máquinas já instaladas recebem o novo nome sozinhas: `_configurar_recuperacao_servico` aplica `sc config TrilanAgentNVR DisplayName=` a cada início. O nome interno do serviço (`TrilanAgentNVR`) não mudou.
**Arquivos:** agent/service.py, agent/src/application/updater.py, agent/installer.iss, server/dashboard/package.json
**Breaking Change:** Não.
**Branch:** isaque

### [2026-10-16] — Agente 1.1.12: reinício pelo painel e atualização OTA confiáveis

**Problema:** "Reiniciar todos" parava os agentes e eles não voltavam. Causa: o script que religa o serviço era iniciado com `DETACHED_PROCESS`; sem console o PowerShell fecha sem executar nada (1.1.9–1.1.11). Até a 1.1.8, `ping 3s && sc start` tentava uma vez só, cedo demais. No .bat da OTA, `timeout /t` não espera sem console (as pausas fixas nunca aconteceram).
**Alteração:** (1) Scripts auxiliares iniciados com `CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP` e stdin/stdout/stderr nulos (nunca `DETACHED_PROCESS`). (2) Reinício por dois caminhos independentes: `SCRIPT_REINICIO` espera o processo do serviço (o bootloader) sair, tenta `Start-Service` até 5x, confere e registra em `logs/reinicio.log`; e o processo termina com `os._exit(1)`, para a recuperação do Windows (`sc failure ... restart/5000/10000/30000`, reaplicada a cada início por `garantir_recuperacao_windows`) religar em 5 s. (3) .bat da OTA: espera o processo antigo sair (até 90 s), copia com novas tentativas, inicia e confere `RUNNING` (até 5x), pausas com `ping`, log em `logs/atualizacao.log`. Uma OTA para a 1.1.12 ainda é aplicada pelo .bat da versão antiga.
**Arquivos:** agent/service.py, agent/src/application/updater.py
**Breaking Change:** Não. Cada reinício pelo painel gera no Visualizador de Eventos um aviso de "serviço terminou inesperadamente" (é o gatilho da recuperação).
**Branch:** isaque

### [2026-10-16] — Agente 1.1.11: backup sem imagem da noite; captura sem imagem cinza; galeria reorganizada

**Alteração:** (1) O backup (manual e agendado) não captura mais a imagem da noite — atrasava muito o backup. A captura é só sob demanda pela Galeria (tarefa RTSP `modo=noite`). (2) Todas as capturas ffmpeg usam `-skip_frame nokey` antes do `-i`: só quadros-chave são decodificados; antes, a conexão que começava entre dois quadros-chave gerava imagem cinza (H.265, intermitente). (3) Servidor: o relatório do agente substitui `last_recording_status`; `_manter_imagem_noite` preserva o `imagem_noite` anterior nos canais sem esse campo; falha da captura da noite pelo painel grava `FALHA`+motivo no canal (`_marcar_imagem_noite`). (4) Galeria: ações em lote no topo por tipo (Referência / Noite) com contador "x/y com imagem", "Capturar faltantes (n)" (padrão) e "Todas", progresso, cancelamento e lista de falhas; lateral com filtros Todas / Sem referência / Sem noite e chips REF/NOITE por câmera; botões de cada imagem abaixo do respectivo painel.
**Arquivos:** agent/src/application/backup_job.py, agent/src/camera/rtsp_client.py, server/api/routers/agent.py, server/api/routers/equipamentos.py, server/dashboard/src/pages/Machines/MachineDetail/components/NVRCamerasGalleryModal.tsx
**Breaking Change:** Não (agentes antigos continuam capturando a noite no backup; o servidor aceita os dois).
**Branch:** isaque

### [2026-10-16] — Agente 1.1.10: instalador, bandeja e reabertura da bandeja após atualização

**Alteração:** (1) Instalador: `--startup=auto` antes da ação (pywin32 usa getopt e ignorava a opção após `install`); `remove` antes do `install`; `PrepareToInstall` para o serviço e fecha a bandeja antes de copiar os arquivos. (2) Bandeja: "Reiniciar serviço" em um único `Restart-Service` elevado; instância única por mutex `Local\TrilanAgentTray` (por sessão). (3) A atualização OTA fecha a bandeja para trocar o arquivo; ao iniciar, o serviço (SYSTEM, sessão 0) a reabre como o usuário de cada sessão ativa/desconectada que não a tem aberta (`WTSQueryUserToken` + `CreateProcessAsUser`), só se o `TrilanAgentTray.exe` foi trocado nos últimos 15 min — não reabre uma bandeja fechada pelo usuário num reinício comum. Na atualização 1.1.9 → 1.1.10 quem aplica é o atualizador antigo; a reabertura funciona porque é feita pelo serviço novo ao iniciar.
**Arquivos:** agent/service.py, agent/tray.py, agent/installer.iss, agent/src/application/updater.py
**Breaking Change:** Não.
**Branch:** isaque

### [2026-10-15] — Reinício do agente espera o backup terminar

**Alteração:** No `/agent/ping`, se o agente informa `telemetry.backup_em_andamento` (>= 1.1.8), o servidor não entrega `restart` e mantém `restart_requested` até o ping seguinte sem backup em andamento (evita perder o backup por "Reiniciar"/"Reiniciar todos" no meio). O dashboard mostra "Reinício agendado" no cabeçalho da máquina. Agentes antigos reiniciam como antes. Backup manual não é afetado.
**Arquivos:** server/api/routers/agent.py, server/dashboard/src/pages/Machines/MachineDetail/components/MachineHeader.tsx
**Breaking Change:** Não.
**Branch:** isaque

### [2026-10-15] — Imagem da noite: limite de falhas; rodada espera máquina em backup (agente 1.1.8)

**Alteração:** (1) `capture_night_image` (Hikvision) desiste da câmera após 2 falhas de vídeo (`MAX_FALHAS_CAPTURA`) em vez de testar até 40 trechos de 25 s; Motorola testa 1 trecho por modo de horário (local/utc), no máximo 2 falhas. Há também um orçamento de 20 min por NVR para todas as imagens da noite (`LIMITE_IMAGENS_NVR_S`); câmeras restantes ficam com "Tempo limite…". (2) Trecho que atravessa a meia-noite é cortado em 00:00 (a URL usava a data pedida para início e fim, gerando intervalo invertido e 400). (3) O ping do agente informa `telemetry.backup_em_andamento`; passado o prazo (`RUN_DEADLINE_HOURS`), a rodada do Cliente espera a máquina esperada que ainda não reportou e está em backup (ping < 120 s), até `RUN_MAX_HOURS` (6 h) desde o início. Agentes < 1.1.8 mantêm o fechamento no prazo. (4) Log do agente grava só o motivo do ffmpeg, não o banner inteiro.
**Arquivos:** agent/src/camera/rtsp_client.py, agent/src/application/backup_job.py, agent/src/application/api_client.py, agent/src/application/estado.py, agent/service.py, server/api/services/backup_runs.py, server/api/config.py, server/dashboard/src/pages/Customers/CustomerDetail/components/RunDetailsModal.tsx
**Breaking Change:** Não.
**Branch:** isaque

### [2026-10-15] — Captura pela gravação: referência de câmera offline e imagem da noite sob demanda (agente 1.1.6)

**Alteração:** `POST .../equipamentos/{id}/test-rtsp` ganhou `modo` (`ao_vivo` padrão | `referencia` | `noite`) e `nome`. A tarefa vai ao agente com `modo`; agentes < 1.1.6 ignoram e capturam ao vivo.
- `referencia`: ao vivo; se falhar (câmera offline), o agente usa o frame do fim do trecho gravado mais recente, buscando do agora para trás até 15 dias (Hikvision: ISAPI em janelas de 6h; Motorola: `queryChlRecLog`).
- `noite`: madrugada (00h–06h) mais recente com gravação, da noite mais nova para a mais antiga, até 15 dias (desiste após 2 falhas de vídeo). O servidor salva em `nvr_cameras.night_image_*` e marca `imagem_noite` OK no `last_recording_status` do canal. Resposta sem `horario` (agente antigo) é recusada.
- `RTSPTestResponse` ganhou `horario` e `origem` ("ao_vivo" | "gravacao"). Espera do servidor: 35s ao vivo, 130s pela gravação (o agente encerra em ~100s); a sessão do banco é liberada durante a espera. Envio do resultado pelo agente: timeout 10s → 60s.
- Galeria: "Capturar referência" (com fallback), "Capturar imagem da noite" e "Enviar imagem"; "Atualizar todas as referências" agora inclui câmeras offline.
**Arquivos:** agent/src/camera/rtsp_client.py, agent/service.py, agent/src/application/api_client.py, agent/src/application/updater.py, agent/installer.iss, server/api/routers/equipamentos.py, server/api/schemas.py, server/dashboard/src/pages/Machines/MachineDetail/components/NVRCamerasGalleryModal.tsx, server/dashboard/package.json
**Breaking Change:** Não (sem `modo` o comportamento é o anterior; agente antigo recebe a tarefa como ao vivo).
**Branch:** isaque

### [2026-10-15] — Upload da imagem de referência; acesso às máquinas pela fila do Cliente

**Alteração:** Na Galeria do NVR, além de "Capturar da câmera" (RTSP pelo agente), o botão "Enviar imagem" sobe um arquivo do computador como referência do canal. O navegador converte para JPEG (qualidade 0,9; lado maior até 3840 px) e usa o mesmo endpoint `POST .../cameras/perfect-image`. `NVRCameraSetPerfect.image_base64` agora é validado: base64 válido, JPEG (`FF D8`), até 10 MB; aceita prefixo `data:`. Na fila do Cliente, a linha da máquina (ou o botão "Abrir") abre `/maquinas/:id`; na máquina, o cabeçalho mostra "Cliente: X › Máquina" e o voltar retorna ao Cliente.
**Arquivos:** server/api/schemas.py, server/dashboard/src/pages/Machines/MachineDetail/components/NVRCamerasGalleryModal.tsx, server/dashboard/src/pages/Machines/MachineDetail/components/MachineHeader.tsx, server/dashboard/src/pages/Machines/MachineDetail/index.tsx, server/dashboard/src/pages/Customers/CustomerDetail/components/QueueSection.tsx
**Breaking Change:** Não (a captura RTSP do agente já envia JPEG).
**Branch:** isaque

### [2026-10-14] — E-mail anexa a imagem de referência das câmeras offline

**Alteração:** O e-mail de relatório (máquina avulsa e rodada do Cliente) anexa a imagem perfeita (`nvr_cameras.perfect_image_base64`) de cada câmera não ONLINE, para o técnico identificar a câmera no local. Sem mudança no agente nem no banco.
**Regras:** só câmeras offline (mesmo critério da seção de câmeras); só a imagem de referência (não a da noite); arquivo `<nome da câmera>.jpg` (caracteres inválidos viram `_`, nomes repetidos ganham ` (2)`); no máximo 10 imagens por e-mail (`MAX_OFFLINE_IMAGES`). O corpo informa quantas foram anexadas, quantas passaram do limite e quantas câmeras offline não têm imagem cadastrada. A câmera é achada pelo NVR (máquina + nome, como no recebimento do relatório) e pelo canal.
**Arquivos:** server/api/services/email_service.py, server/api/services/backup_runs.py, server/api/routers/agent.py, server/api/routers/backups.py, server/api/tests/test_email_offline_images.py
**Breaking Change:** Não (`machine_id` é parâmetro opcional; sem ele o e-mail sai sem imagens).
**Branch:** isaque

### [2026-10-14] — Backup e e-mail por Cliente (rodadas)

**Alteração:** Cliente com várias máquinas recebe 1 e-mail por rodada de backup, com o relatório de todas as máquinas e um ZIP unificado.
**Antes:** 1 e-mail por upload de cada máquina, para os e-mails da máquina (5 máquinas = 5 e-mails); máquina sem ZIP não gerava e-mail.
**Depois:**
- Nova tabela `customer_backup_runs` e `backups.run_id`; `client_groups.email_to` (populado na criação com a união dos e-mails das máquinas). Migração inline idempotente; datetimes naive (REGRA-001).
- Rodada `scheduled` (aberta no 1º relatório agendado), `queue` (aberta no backup em fila do cliente) e `manual_machine` (backup avulso de uma máquina: e-mail só dela). Fecha quando todas as máquinas esperadas reportaram + 90 s para o ZIP chegar (`RUN_UPLOAD_GRACE_SECONDS`), ou no prazo de 2 h (`RUN_DEADLINE_HOURS`); fila que termina pulando máquinas offline fecha logo após o último ZIP. Quem não reportou aparece como "não executou".
- Fechamento por tarefa de fundo a cada 30 s (`services/backup_runs.py`, 1 worker uvicorn) com `UPDATE ... WHERE closed_at IS NULL` para nunca enviar o e-mail duas vezes.
- E-mail do cliente (`send_customer_report`): resumo por máquina, seções de câmeras e backup de cada máquina e link `PUBLIC_URL/api/v1/backups/public-run-download/{run_id}` (sem `PUBLIC_URL`, diz "ZIP disponível no painel"). Máquina sem cliente: e-mail por upload como antes.
- E-mails da máquina com cliente são os do cliente (PUT alterando = 400). Painel: e-mails no cliente, seção "Rodadas de backup" (detalhes, baixar ZIP, reenviar), e-mail travado na máquina.
**Requisito de produção:** definir `PUBLIC_URL` no `.env` para o link do ZIP sair no e-mail automático.
**Verificação:** simulação com SMTP interceptado (rodada completa, máquina faltando, avulso, fila, cancelamento, máquina sem cliente, downloads, reenvio, duplicidade, contrato do agente inalterado) e as 45 chamadas do painel conferidas contra a API.
**Breaking Change:** Não para o agente. A API admin ganhou campos e rotas (o painel foi atualizado junto).
**Branch:** isaque

### [2026-10-14] — Cliente e Máquina reorganizados; fila com arrastar e soltar

**Alteração:** Nomenclatura única (ver ADR-007) em telas, código e API admin; telas planas por entidade.
**Antes:** A lista de máquinas se chamava "Clientes" e criava "Novo Cliente"; clientes apareciam como "Unidade"; a posição na fila era digitada; não havia como remover máquina de um cliente; máquinas de um cliente eram vistas num acordeão.
**Depois:**
- Backend: `Machine`/`Customer` (ORM com colunas antigas), `routers/machines.py` e `routers/customers.py`; novas rotas para vincular/remover máquina e reordenar a fila (409 com fila ativa; fila renumerada ao remover); filtros `customer_id`/`unassigned` em máquinas e `machine_id`/`customer_id` em backups; `BackupResponse` com máquina e cliente; `StatsResponse` com `machines_total`, `machines_active`, `customers_total`; e-mail diz "Máquina:".
- Dashboard: `/clientes`, `/clientes/:id` (fila com arrastar e soltar nativo, adicionar/remover máquina, backups do cliente), `/maquinas`, `/maquinas/:id` (cliente com link; horário travado quando herdado); Backups com colunas e filtros de Cliente e Máquina.
- Contrato JSON admin: `group_id/group_name` → `customer_id/customer_name`; `agents_total/online` e `clients` → `machines_total/online` e `machines`; `client_id/client_name` em backups → `machine_id/machine_name`; NVR e logs usam `machine_id`.
**Verificação:** simulação do app real (SQLite) cobrindo vínculo, fila, horário herdado, filtros e o fluxo do agente; as 42 chamadas do dashboard conferidas contra as 51 rotas do OpenAPI; `tsc` e `vite build` sem erros.
**Breaking Change:** Sim para a API admin (só o dashboard a consome, atualizado junto). Não para o agente.
**Branch:** isaque

### [2026-10-14] — Agente 1.1.5: correções da auditoria

**Alteração:** Versão do agente elevada para 1.1.5 para distribuir, via OTA, as correções da auditoria (todos os clientes estavam na 1.1.4, e o OTA só atualiza para versão maior).
**Inclui:** não loga credenciais de câmera; OTA defensivo (exige https, exceção não derruba o serviço); `buscar_trechos` sem "dummy"; `rtsp_task` não se perde durante backup manual; timeouts em mysqldump/Mikrotik; `ConfigError`; hidden-imports no build.
**Atenção:** Atualizações OTA com URL `http://` passam a ser ignoradas (use https no GitHub Release).
**Arquivos:** agent/src/application/updater.py, agent/installer.iss, server/dashboard/package.json
**Breaking Change:** Não.
**Branch:** isaque

### [2026-10-13] — Auditoria geral: correções, reestruturação do repositório e do dashboard

**Alteração:** Auditoria por área (API, dashboard, agente, higiene do repositório) seguida das correções seguras.
**Repositório:** `agent/dist`, `__pycache__` e `.claude/settings.json` deixam de ser versionados; removidos `.bat` com API key, `index.xml`, `scratch_test/` (config real de OLT), imagens de teste e arquivos soltos da raiz; scripts avulsos em `tools/`, legado em `archive/legacy_scripts/`; `.gitignore` ampliado. Seção 3 e rotas da seção 8 reescritas conforme o código.
**API:** corrige `UnboundLocalError` do auto-recovery do ping (importava `AgentLog` depois do uso); upload de ZIP sem path traversal, em streaming (`MAX_UPLOAD_MB`) e fora do event loop; ping libera a sessão do banco no long-poll; `test-rtsp` devolve 409 se já houver tarefa; `compare_digest` em senha admin e API key; `backup_hour/minute` validados na entrada (respostas sem limite); `group_id` inexistente = 404; lixeira só após o commit; menos N+1; `update-check` escolhe a maior versão ativa e valida X.Y.Z/SHA-256; migrações inline com um ALTER por transação e logging.
**Agente:** não loga credenciais de `rtsp_task` nem senha da URL RTSP; OTA defensivo (https obrigatório, `tmp_dir` limpo, exceção não derruba o serviço); `buscar_trechos` não devolve mais "dummy" (busca inconclusiva cai nos horários fixos); pings drenados durante backup manual não perdem o `rtsp_task`; timeouts em mysqldump e Mikrotik; `ConfigError` no lugar de `sys.exit`; hidden-imports adicionais no `build.ps1`.
**Dashboard:** `ClientDetail.tsx` (~1580 linhas) dividido em `pages/ClientDetail/` (index, utils, components, hooks); `utils/date.ts`; aliases CSS das variáveis inexistentes; tipos alinhados ao backend; tratamento de erro/corrida nos carregamentos; correção do 422 ao editar máquina sem grupo e da regex `\s` nos nomes de arquivo; `tsc` e `vite build` verificados em cópia fora do projeto.
**Pendente (decisão do dono):** IC-007 a IC-009 e IC-012; rotacionar a API key do agente e a `SECRET_KEY`/senha de dev que estavam versionadas; reescrever o histórico do git para tirar EXEs e segredos.
**Breaking Change:** Não nos contratos de API. Uploads acima de `MAX_UPLOAD_MB` agora recebem 413; atualizações OTA com URL `http://` deixam de ser aplicadas.
**Branch:** isaque

### [2026-10-13] — Ações em massa: reiniciar/backup de todos os clientes e atualizar todas as referências da galeria

**Alteração:** Três botões novos, sem mudança no agente.
**API:** `POST /api/v1/machines/restart-agent-all` e `POST /api/v1/machines/trigger-backup-all` marcam `restart_requested` / `backup_requested` em todos os clientes ativos e online (ping < 180s); offline ficam de fora. Resposta: `{"queued": n, "skipped_offline": m}`. Reaproveitam o fluxo existente de flags consumidas no ping.
**Dashboard:** tela Clientes ganha "Reiniciar todos" e "Backup de todos" (com confirmação). Na galeria do NVR, "Atualizar todas as referências" atualiza uma câmera por vez (todas as não OFFLINE), com progresso, cancelar e resumo de falhas; é sequencial porque `pending_rtsp_tasks` guarda uma única tarefa RTSP por cliente (~15–20s por câmera, limitado pelo ping do agente).
**Arquivos:** server/api/routers/clients.py, server/dashboard/src/api/client.ts, server/dashboard/src/pages/Clients.tsx, server/dashboard/src/pages/ClientDetail.tsx
**Breaking Change:** Não.
**Branch:** isaque

### [2026-10-13] — Agente 1.1.4: Galeria/imagem da noite para NVR Motorola (NVMS-9000)

**Alteração:** Captura da imagem da noite e da referência ideal passa a funcionar em NVR Motorola, e a galeria lista as câmeras Motorola.
**Antes:** O backup marcava toda câmera Motorola como `NAO_SUPORTADO`; a referência usava a URL RTSP da Hikvision (404); o canal Motorola era reportado como GUID (`{0000000N-0000-...}`) e o servidor descartava (`int()` falhava), então a galeria ficava vazia.
**Depois:**
- RTSP Motorola: ao vivo `rtsp://.../chID=N&streamType=main`; playback `chID=N&date=AAAA-MM-DD&time=HH:MM:SS&timelen=10&streamType=main`. A rota `test-rtsp` agora envia também `marca` (NVR guarda a marca em `config_extra.marca`, não em `modelo`).
- `factory.py`: o canal Motorola é reportado como inteiro (N do GUID; GUID original em `canal_guid`) e com `dias_com_gravacao`. O servidor também converte GUID de relatórios de agentes antigos (`_canal_int`).
- `motorola/recordings.py`: `buscar_trechos_motorola` usa `queryChlRecLog` (mesmo comando da tela de gravação do NVR; resposta em UTC; erro `noRecord` = sem gravação) para achar o trecho real da madrugada.
- `rtsp_client.capture_night_image_motorola`: 02:00 limitado ao trecho (até 2 trechos por interpretação de horário). Alguns NVRs (ex.: relógio/fuso reconfigurado) exibem/reproduzem no horário UTC cru da busca em vez do fuso local; o agente testa as duas interpretações ("local"/"utc") e lembra a que funcionou por NVR (`_MODO_HORARIO_MOTOROLA`). Sem gravação na madrugada = `SEM_GRAVACAO`; busca falhou = horários fixos como fallback.
- `backup_job.py`: um login Motorola para todas as câmeras; antes das 06h usa o último dia anterior a hoje (a madrugada de hoje ainda não terminou).
**Validação (8 NVRs Motorola, VPN, madrugada de 12/10):** imagem capturada na grande maioria das câmeras com gravação; as restantes são `SEM_GRAVACAO` ou falha com motivo (NVR lista trecho mas não entrega o vídeo em 1–3 canais por NVR).
**Limitação conhecida:** num NVR com fuso divergente e gravação contínua, a interpretação errada do horário poderia devolver um quadro de outro horário; o horário reportado é o solicitado ao NVR.
**Arquivos:** agent/src/camera/rtsp_client.py, agent/src/nvr/factory.py, agent/src/nvr/motorola/recordings.py, agent/src/application/backup_job.py, agent/src/application/updater.py, agent/installer.iss, server/api/routers/equipamentos.py, server/dashboard/package.json
**Breaking Change:** Não. Relatórios Motorola passam a trazer `canal` inteiro; o servidor aceita os dois formatos.
**Branch:** isaque

### [2026-10-09] — Agente 1.1.3: Captura de imagem da noite via histórico ISAPI e Galeria unificada

**Alteração:** Agente busca trechos de gravação na madrugada via ISAPI (`buscar_trechos`) antes de tentar baixar a imagem via RTSP, evitando tentativas cegas (e timeouts) em NVRs que não têm gravação. A galeria do NVR agora une os dados da tabela `nvr_cameras` com `last_recording_status`, listando todas as câmeras gravadas (mesmo as que falharam na imagem).
**Antes:** O ffmpeg tentava baixar 15s de RTSP em horários fixos. Câmeras sem gravação ficavam até 15s bloqueadas. A galeria só mostrava câmeras com imagem capturada com sucesso (`nvr_cameras`).
**Depois:** A galeria lista todas as câmeras. Falhas mostram o motivo (traduzido do log do ffmpeg).
**Arquivos:** `agent/src/nvr/hikvision/recordings.py`, `agent/src/camera/rtsp_client.py`, `agent/src/application/backup_job.py`, `agent/src/application/api_client.py`, `server/api/schemas.py`, `server/api/routers/equipamentos.py`, `server/dashboard/src/pages/ClientDetail.tsx`
**Breaking Change:** Não.
**Branch:** isaque

### [2026-10-09] — Agente 1.1.2: ping em cadência fixa + telemetria sem NaN

**Alteracao:** Ping do agente movido para thread própria com cadência fixa de 15s (início a início); telemetria sanitizada; "Próximo contato (estimado)" sincronizado com o ping real.
**Antes:** O ping só era verificado quando o loop principal acordava (espera de até 60s, e bloqueado durante backups), então saía a cada ~60s enquanto o dashboard contava 15s e ficava em 00:00. GPUtil devolvia NaN para campos `[N/A]` do nvidia-smi e o `requests` recusava serializar o JSON, derrubando todos os pings (cliente aparecia offline e não recebia OTA).
**Depois:** `service.py` roda `_ping_loop` em thread (`PING_INTERVAL_S = 15`); as instruções do ping são enfileiradas e executadas no loop principal via evento `hPingResp`. `hWaitStop` virou manual-reset para as duas threads verem a parada. `api_client._json_safe` troca NaN/inf por null e falha de telemetria não impede o ping. Dashboard mostra "aguardando…" ao passar do horário e consulta o cliente a cada 1s por até 30s.
**Imagem de referência (1.1.2):** `rtsp_client.test_rtsp_camera` passa a capturar o stream principal (`{canal}01` / `subtype=0`) quando a tarefa traz `canal` (galeria do NVR), igual à origem da imagem da noite; antes usava o secundário (`{canal}02` / `subtype=1`), com resolução e proporção diferentes. O teste de câmera direta (sem canal) continua no secundário.
**Galeria do NVR (dashboard):** os painéis "Referência Ideal" e "Último backup (noite)" usam o mesmo componente `CameraImagePanel`, com `object-fit: contain` (quadro inteiro, sem corte) e a resolução da imagem ao lado do título. Antes eram dois blocos duplicados com `cover`, que cortava imagens fora de 16:9.
**Arquivos:** agent/service.py, agent/src/application/api_client.py, agent/src/camera/rtsp_client.py, agent/src/application/updater.py, agent/installer.iss, server/dashboard/src/pages/ClientDetail.tsx, server/dashboard/package.json
**Breaking Change:** Não. Clientes na 1.1.1 com GPU que retorna NaN não pingam e portanto não recebem OTA: atualizar manualmente.
**Branch:** isaque

---

### [2026-10-09] — Versão do agente 1.1.1

**Alteracao:** Versão do agente elevada para 1.1.1 (build com telemetria psutil/GPUtil do merge `helena`).
**Antes:** `CURRENT_VERSION = "1.1.0"`, `AppVersion=1.1.0`.
**Depois:** `CURRENT_VERSION = "1.1.1"`, `AppVersion=1.1.1`, dashboard `package.json` 1.1.1.
**Arquivos:** agent/src/application/updater.py, agent/installer.iss, server/dashboard/package.json
**Breaking Change:** Não. Requer build (`agent/build.ps1`), GitHub Release v1.1.1 e registro no OTA Manager.
**Branch:** isaque

---

### [2026-10-07] — Merge Seletivo da Branch `helena` (Câmeras RTSP)

**Alteracao:** Adicionado suporte ao tipo `CAMERA` e roteador de testes de preview de imagem RTSP.
**Antes:** A branch `helena` tentou alterar novamente o fuso horário para UTC no banco e alterar as portas/volumes do Docker, violando o ADR-001 e a REGRA-001.
**Depois:** Foi realizado o "cherry-pick" manual focando apenas no Dashboard e nas rotas de teste RTSP. O banco permanece Naive e os Contratos intactos.
**Arquivos Adicionados/Modificados:** `server/api/routers/rtsp_test.py`, `server/api/schemas.py`, `server/api/requirements.txt`, Componentes React (Frontend).
**Breaking Change:** Não.
**Branch:** isaque

---

### [2026-10-07] — Merge Seletivo da Branch `helena` (Intelbras Defense)

**Alteracao:** Adicionado suporte ao Intelbras Defense e scripts acessórios, além da função de Lixeira de clientes.
**Antes:** A branch `helena` possuía quebras de contrato de banco (`docker-compose.yml`) e datetime que impossibilitavam o merge.
**Depois:** Foi realizado um "cherry-pick" manual arquitetural. Arquivos perigosos de infra e modelos foram bloqueados de acordo com a REGRA-001 e a sanidade do Proxy. As features de VMS e Storage (Lixeira) foram incorporadas com segurança.
**Arquivos Adicionados/Modificados:** `agent/src/vms/defense.py`, `server/api/schemas.py`, `server/api/services/storage_service.py`, `server/api/routers/clients.py`
**Breaking Change:** Não.
**Branch:** isaque

---

### [2026-10-07] — OTA do TrilanAgentTray.exe

**Alteracao:** Suporte a atualizacao do Tray via OTA
**Antes:** check_and_apply_update() so baixava TrilanAgentService.exe
**Depois:** Baixa tambem TrilanAgentTray.exe (opcional) se url_tray + sha256_tray forem fornecidos
**Arquivos:** agent/src/application/updater.py, server/api/schemas.py, server/dashboard/src/pages/Settings.tsx
**Breaking Change:** Nao (retrocompativel)
**Branch:** isaque | **Commit:** dcef965

---

### [2026-10-07] — Logs em Tempo Real no Tray

**Alteracao:** Menu do Tray agora abre PowerShell com log em tempo real
**Antes:** Abria servico.log no Notepad (estatico)
**Depois:** Abre janela PowerShell com `Get-Content -Wait -Tail 50`
**Arquivos:** agent/tray.py
**Breaking Change:** Nao
**Branch:** isaque | **Commit:** dcef965

---

### [2026-10-07] — Rollback do merge com a branch `helena`

**Alteracao:** Revertido para commit da6dc80 antes do merge
**Motivo:** Erros 500 em producao por migracao de datetime para TIMESTAMP WITH TIME ZONE
**Antes:** Codigo pos-merge com alteracoes de timezone da helena
**Depois:** Codigo revertido ao estado estavel anterior
**Breaking Change:** Sim (reverteu features da helena)
**Branch:** isaque | **Commit:** da6dc80 (reset)

---

### [2026-10-08] — Galeria de Imagens de Câmeras (NVR) Lado a Lado

**Alteracao:** Implementado sistema completo para salvar "Perfect Image" e extrair automaticamente "Night Image" das câmeras de NVR. Limitado para Hikvision/Intelbras para garantir estabilidade.
**Antes:** As câmeras atreladas aos NVRs apenas recebiam mapeamento em texto dos dias gravados.
**Depois:** Banco de dados recebe tabela `nvr_cameras`. UI do Dashboard agora possui a Galeria (Botão "Galeria" no Card do NVR). Agente extrai a imagem noturna usando o endpoint RTSP de Playback (02:00:00 da última gravação válida) logo após verificar as gravações do NVR.
**Arquivos:** `server/api/models.py`, `server/api/schemas.py`, `server/api/routers/equipamentos.py`, `server/api/routers/agent.py`, `agent/src/camera/rtsp_client.py`, `agent/src/application/backup_job.py`, `server/dashboard/src/pages/ClientDetail.tsx`
**Breaking Change:** Não
**Branch:** isaque

---

### [2026-10-09] — Correcao da edicao de versoes OTA no Dashboard

**Alteracao:** `Settings.tsx` chamava `PUT /api/v1/admin/agent-versions/{id}` (plural, rota inexistente) via `fetch` cru, sem `API_BASE`, exibindo sucesso mesmo com 404.
**Depois:** Usa `editAgentVersion` de `api/client.ts` (`PUT /admin/agent-version/{id}`). IC-005 encerrado.
**Arquivos:** `server/dashboard/src/pages/Settings.tsx`
**Breaking Change:** Nao
**Branch:** isaque

---

### [2026-10-09] — Sincronizacao do "Ultimo contato" com o ping

**Alteracao:** `ping_agent` setava `last_seen` mas o `db.refresh(client)` do long-polling descartava o valor antes do commit; "Ultimo contato" so atualizava em `/agent/config`.
**Depois:** `last_seen` e commitado logo no inicio do ping. Dashboard calcula "Proximo contato" com intervalo de 15s (antes 5 min) e contagem regressiva continua usando o skew do relogio do servidor.
**Arquivos:** `server/api/routers/agent.py`, `server/dashboard/src/pages/ClientDetail.tsx`, `server/dashboard/src/api/types.ts`
**Breaking Change:** Nao
**Branch:** isaque

---

### [2026-10-09] — Merge auditado da branch `helena` (isaque_repo/helena @ 13f066c)

**Tipo:** merge real (`git merge --no-ff`) com resolução seletiva, auditado contra este documento.

**Incorporado:**
- Telemetria do agente (CPU, RAM, disco, rede por placa, GPU) enviada no body do ping; coluna `clients.telemetry` (JSON) via migração inline (REGRA-007); card "Saúde do Servidor" no ClientDetail.
- Importação de câmeras via CSV robusto (aspas, `;`/`,`) e XLSX (`xlsx` 0.18.5), mapeamento dinâmico de colunas, limpeza de `\0`, botão "Apagar Câmeras".
- `service.py`: inicia webhooks Digifort/Defense conforme equipamentos; se iniciou sem servidor, reinicia ao reconectar para buscar config; restart via `ping -n 4` (o `timeout` falha sem console no contexto de serviço).
- `backup_job.py`: equipamentos `CAMERA` ignorados no backup automático.
- `.agents/rules/git-deploy.md`: nome correto do repo secundário.

**Bloqueado / ajustado na resolução:**
- `docker-compose.yml`: porta `7005` e volume `pg_data_local` **rejeitados** (o volume novo apontaria produção para um banco vazio). Mantido `7001` + `pg_data`.
- `datetime.now(timezone.utc).replace(tzinfo=None)` em `models.py`/`agent.py` revertido para `datetime.utcnow()` (REGRA-001 / ADR-001).
- `routers/rtsp_test.py` + `numpy`/`opencv` no servidor: **rejeitados** — sem consumidor no frontend, o container não alcança a LAN do cliente, credencial padrão hardcoded; o teste RTSP já é feito pelo agente.
- `numpy`/`opencv` no agente: removidos (agente usa `imageio-ffmpeg` desde a v1.0.8).
- `webhook_defense.py`: versão de debug (POST não registrava evento) rejeitada.
- `vms/defense_api.py`: esqueleto com TODOs, não referenciado — não incorporado.
- Scripts avulsos/backup (`fix.py`, `resolve.py`, `patch_client_detail*.py`, `insert_cameras.py`, `scratch_test*`, `clientdetail.bak`, `cameras.csv`) não incorporados.
- `service.py`: corrigido mojibake (`â€”`, `Ã£`) inclusive no `_svc_display_name_`; `config_extra` nulo não derruba mais a carga de config (evita restart em loop).
- Ping: `last_seen` e `telemetry` commitados antes do long-polling (5s), preservando a correção anterior.

**Breaking Change:** Não (body do ping é opcional; agentes antigos continuam funcionando).
**Requer:** nova build do agente para enviar telemetria.
**Branch:** isaque

---

### [2026-10-23] — Telemetria de NVR Motorola (NVMS-9000 / TVT)

**Alteração:** Suporte completo à telemetria de NVRs Motorola (protocolo NVMS-9000 / arquitetura TVT, modelo MTR16IP / TD-3116B2).
**Implementação:**
- Módulo `agent/src/nvr/motorola/telemetry.py` integrado à `factory.coletar_telemetria_nvr`.
- Autenticação com desafio SHA-512 (`reqLogin`/`doLogin`) e fallback Base64.
- Coleta de Rede: status de interface (`nicStatus` online -> `UP`), IP, MAC, e taxa de transferência real extraída de `<bandwidth>` (`totalBandwidth` - `remainBandwidth` para Rx de câmeras; `sendTotalBandwidth` - `sendRemainBandwidth` para Tx de visualização).
- Coleta de Discos: status de operação (`queryDiskStatus` read/write -> `OK`), dados S.M.A.R.T (`queryDiskSmartInfo`: temperatura em °C, dias de operação `powerOnDays`, integridade física).
- CPU e RAM: tratados como nulos de forma segura (`—`), exibindo traço no modal de telemetria do dashboard (`NVRTelemetryModal.tsx`).
- Script de diagnóstico e dump offline: `teste backup motorola/dump_motorola_telemetria.py`.
**Arquivos:** `agent/src/nvr/motorola/telemetry.py`, `agent/src/nvr/factory.py`, `teste backup motorola/dump_motorola_telemetria.py`
**Breaking Change:** Não
**Branch:** helena

---

### [2026-11-24] — Servidor MCP (Claude, ChatGPT, Gemini)

IA conectada ao sistema pelo Model Context Protocol, em `server/api/mcp_server/` (dentro do Backend, sem serviço novo no Dokploy).
- **Endereço:** `POST https://server.suportetrilan.com.br/mcp` (Streamable HTTP sem estado, respostas JSON; GET/DELETE = 405).
- **Ferramentas:** geradas das rotas do painel (`/api/v1`) que usam `get_contexto` e afins, com o esquema do OpenAPI (~100). Ficam de fora `/api/v1/auth`, `/api/v1/mcp`, `/api/v1/public`, `/api/v1/agent`, o cadastro de versão OTA e uploads multipart. Rota só do super admin só aparece para ele; o super admin escolhe a conta pelo argumento `contexto_conta_id` (vira `X-Conta-ID`). GET = `readOnlyHint`; DELETE, `*-all`, `rotate-key` = `destructiveHint` (o app pede confirmação). Rota nova do painel entra sozinha.
- **Execução:** a ferramenta chama a rota dentro do processo (ASGI) com um JWT de 5 min do usuário com `"via": "mcp"`: valem papel, somente leitura e REGRA-010; a Auditoria grava `<e-mail> (IA via MCP)` (`Contexto.feito_por`). Senhas aparecem como no painel (decisão do usuário).
- **Quem conecta:** só `SUPER_ADMIN` e `ADMIN` com e-mail (o login legado só com senha não).
- **Autenticação:** OAuth 2.1 para Claude, ChatGPT e app do Gemini (metadados RFC 9728/8414 em `/.well-known/...`, registro dinâmico `POST /oauth/register` e client_id por URL (CIMD, só HTTPS em IP público), login em `/oauth/authorize`, PKCE S256 obrigatório, `POST /oauth/token` com access de 1 h e refresh de 90 dias com rotação, `POST /oauth/revoke`). Token pessoal (`trilan_mcp_...`, sem validade) para Antigravity/Gemini CLI, criado em "Minha conta". Trocar a senha ou o papel derruba todos os acessos (`token_versao`).
- **Tabelas novas:** `mcp_tokens` (só o SHA-256), `mcp_oauth_clientes`, `mcp_oauth_codigos` (criadas pelo `create_all`).
- **Rotas do painel:** `GET /api/v1/mcp/info`, `GET|POST /api/v1/mcp/tokens`, `DELETE /api/v1/mcp/tokens/{id}`. Tela: card "Conectar IA (MCP)" em Minha conta.
- **Imagens (`mcp_server/imagens.py`):** fotos em base64 dentro do JSON (`image_base64`, `perfect_image_base64`, `night_image_base64`) saem do texto e vão como conteúdo de imagem do MCP (até 4 por resposta, 8 MB); no JSON fica `[IMAGEM n]`. Antes, a foto ia como texto e era cortada em 80 mil caracteres.
- **Incidente 24/11/2026 13:13 (-03):** a primeira versão da `ver_imagem_camera` lia a galeria inteira (todas as fotos de um NVR grande, dezenas de MB) a cada chamada; o Claude disparou várias em paralelo, o pool do banco esgotou e o uvicorn chegou a 3,9 GB e foi morto por falta de memória (VM de 5 GB, 1 CPU), derrubando junto o Postgres e o Dokploy por alguns minutos. Correção: `GET /api/v1/machines/{id}/equipamentos/{eq}/cameras/{canal}/imagem` (rota `ver_imagem_camera`, carrega só um canal); `get_nvr_cameras` ganhou `incluir_imagens` (o MCP sempre manda `false`: não carrega as fotos e põe um aviso no lugar; o painel continua igual); no máximo 3 chamadas de ferramenta ao mesmo tempo; resposta acima de 15 MB não é aberta.
- **Config opcional:** `MCP_BASE_URL` (vazio = deduz de `X-Forwarded-Proto/Host`).
- **Painel 24 h (mesmo dia):** `POST /api/v1/auth/renovar` (o painel renova o JWT a cada 30 min) e `/version.json` no build do painel (recarrega sozinho após deploy).
