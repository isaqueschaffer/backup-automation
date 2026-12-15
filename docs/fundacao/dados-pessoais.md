# Dados pessoais: o que é guardado, quem responde e por quanto tempo

Resolve parcialmente o item 9.8 do relatório de conformidade (`conformidade-2026-12-14.md`, nesta pasta): diz o que o
sistema guarda, o que `retention_days` faz de fato, quem responde e como um titular pede acesso ou exclusão. O item
continua aberto até o dono preencher os responsáveis e os prazos marcados "a confirmar pelo dono".

Levantado em 14/12/2026 por leitura do código do ramo `isaque` (`server/api`, `server/dashboard`, `server/nginx`).
Só entra o que foi confirmado no código; a referência é `arquivo:linha`. Quando uma afirmação vem de outro documento,
está dito.

## 1. Inventário

### 1.1 Banco de dados (PostgreSQL)

| Dado pessoal | Tabela e coluna | Quem aparece | Referência |
|---|---|---|---|
| Nome, e-mail, hash bcrypt da senha, último login, papel | `usuarios`: `nome`, `email`, `senha_hash`, `ultimo_login` | Pessoas com acesso ao painel (Trilan, integradores, clientes) | `server/api/models.py:85`, `:86`, `:87`, `:92` |
| Vínculo do usuário com máquinas liberadas | `usuario_maquinas` | Mesmas pessoas | `models.py:109-114` |
| Nome, CNPJ ou CPF, e-mail e telefone de contato da conta | `contas`: `nome`, `documento`, `email_contato`, `telefone`, `observacoes` | Empresas e pessoas físicas (CPF) | `models.py:36`, `:38`, `:39`, `:40`, `:46` |
| E-mails de destino dos relatórios de backup | `client_groups.email_to` (Cliente) e `clients.email_to` (Máquina) | Contatos indicados pelo cliente | `models.py:136`, `:231` |
| E-mail de quem alterou algo no painel e nome do equipamento | `agent_logs.usuario`, `agent_logs.equipamento`, `agent_logs.message` (texto livre gravado por `registrar_alteracao`) | Usuários do painel, inclusive IAs que agem pelo MCP | `models.py:383`, `:385`, `:388`; `server/api/services/agent_logs.py:27-45` |
| Nome e IP do ramal, nome e IP do aparelho, nomes de troncos | `nvrs.pabx_status` (JSON) | Ramais de funcionários do cliente | `models.py:287`; `server/api/services/consultas_pabx.py:79-80` |
| IP do equipamento e usuário de acesso a câmera | `nvr_cameras.ip`, `nvr_cameras.username` | Equipamentos de terceiros (não são pessoas, mas identificam o local) | `models.py:324`, `:325` |
| Nomes de câmera e de equipamento, rótulos de ONU e de OLT | `nvr_cameras.nome`, `historico_eventos.item_nome`, `historico_leituras.rotulo` | Pessoas podem estar no nome (ex.: câmera de sala de alguém) | `models.py:322`, `:431`, `:409` |
| Conteúdo de planilha de VMS importada (linhas em JSON) | `nvr_planilhas.dados` (cifrado com Fernet) | Não confirmei o conteúdo típico; pode ter nomes | `models.py:350` |
| Nome do aplicativo de IA e identificador do cliente OAuth ligados ao usuário | `mcp_tokens.usuario_id`, `mcp_tokens.nome`, `mcp_tokens.client_id` | Usuários que conectaram IA ao painel | `models.py:556`, `:558`, `:563` |
| Senhas de equipamento, de ZIP e de câmera | `nvrs.password`, `nvrs.config_extra`, `clients.zip_password`, `nvr_cameras.password` (cifradas com Fernet) | Credenciais de terceiros, não de pessoas | `models.py:230`, `:276`, `:277`, `:326`; `services/crypto_service.py` |
| Senha do SMTP | `settings` (chave `smtp_password`), **sem cifra** | Credencial da Trilan | `server/api/routers/settings_router.py:16`, `:53-57`; `docs/fundacao/pendencias.md` (6.8) |

Colunas cifradas com Fernet não são dado pessoal legível no banco, mas a chave (`FERNET_KEY`) fica nas variáveis do
Dokploy (`SECURITY.md`).

### 1.2 Disco do servidor (`BACKUP_STORAGE_PATH`, padrão `/data/backups`)

| Dado pessoal | Pasta | Referência |
|---|---|---|
| ZIPs de backup dos equipamentos (configuração, e o que o equipamento guarda dentro dele) | `<CLIENTE>_<UUID>/<MAQUINA>_<UUID>/backup_<dd-mm-aaaa>.zip` | `server/api/config.py:43`; `services/storage_service.py:82-106` |
| Imagens de referência e da noite das câmeras (pessoas que aparecem no enquadramento) | Pasta de imagens da máquina e do gravador | `services/storage_service.py:527-535`, `:596` (salvar), `:586` (apagar a anterior) |
| Lixeira (máquinas e pastas excluídas) | `lixeira/` dentro de `BACKUP_STORAGE_PATH` | `services/storage_service.py:336-362`, `:708-728` |
| Arquivos enviados ao servidor por equipamento (guardados) | Pasta do equipamento, por `pasta_do_equipamento` | `server/api/services/backup_guardado.py:58-64` |

Não li o conteúdo dos ZIPs. O que há dentro depende do equipamento; o `GOVERNANCE.md` diz que podem trazer nomes de
usuários configurados nos equipamentos. Isso não está confirmado no código.

### 1.3 Logs e acessos

| Dado | Onde fica | Prazo | Referência |
|---|---|---|---|
| IP de quem acessa a API e o painel | Log de acesso do nginx (`/var/log/nginx/access.log`). Não há tabela com IP | Não definido no repositório | `server/nginx/nginx.conf:11` |
| IP de origem de link público do dashboard | Memória do processo (limitador); não grava em tabela | Até reiniciar a API | `services/dashboards/compartilhamento.py:112-116` |
| IP do servidor MCP (repassado ao executor) | Memória / cabeçalho interno da chamada | Não gravado em tabela | `server/api/mcp_server/executor.py:54`; `mcp_server/oauth.py` |
| Tentativas de login (limite por endereço) | Memória do processo | Zera ao reiniciar a API | `SECURITY.md` ("Limite de tentativas") |
| Último login do usuário | `usuarios.ultimo_login` | Enquanto o usuário existir | `models.py:92` |

Não achei no código gravação de IP em tabela nem em registro de auditoria. Os logs do uvicorn e do Dokploy não foram
conferidos.

### 1.4 Fora do escopo deste inventário

- O **agente** instalado nas máquinas dos clientes guarda as senhas dos equipamentos para usá-las (`SECURITY.md`) e
  tem log local. Não inventariei o que fica no computador do cliente.
- A **pasta do OneDrive** do servidor Windows (cópia dos backups) e a **VM Linux** (`/opt/trilan/backups`) são cópias
  dos mesmos arquivos, fora do repositório.
- O **GLPI** (nome de requerente e de técnico) é lido sob demanda; o que fica em cache é o nome do autor, na memória
  (`GOVERNANCE.md`).

## 2. Retenção: o que roda hoje

### 2.1 `retention_days` (Configurações) não apaga nada

- A tela de Configurações pede "Retenção de Backups" (valor padrão `30`) e diz: "Backups mais antigos que isso são
  apagados sozinhos do disco do servidor." (`server/dashboard/src/pages/Settings.tsx:21`, `:137-140`).
- O valor é gravado na tabela `settings` (`routers/settings_router.py:16`, `:53-57`) e lido só de volta para o formulário
  (`:24-30`, `schemas.py:776`).
- A função que apagaria os ZIPs existe: `delete_old_backups(machine_id, machine_name, keep_days)` em
  `server/api/services/storage_service.py:310-333`. **Ela não tem nenhuma chamada** em `server/api` nem em `agent/src`
  (busca em todos os arquivos versionados: `git grep`). Só é usada nos testes (`server/api/tests/test_storage.py:92-103`).
- Nenhum laço de fundo chama essa função (`server/api/main.py`, `_iniciar_tarefas_de_fundo`, linhas 571-588: fechamento
  de rodadas, vencimentos, notificações, histórico, imagens).
- A conclusão: **o valor de `retention_days` não é lido por nenhuma rotina de limpeza**. A promessa da tela é falsa
  hoje. Isto é um defeito a corrigir (ou a tela deve parar de prometer), não só uma pendência.
- Não encontrei rotina de limpeza na VM nem na tarefa do OneDrive dentro do repositório. Não conferi essas máquinas.

### 2.2 O que tem prazo de verdade

| Dado | Prazo | Quem apaga | Quando roda | Referência |
|---|---|---|---|---|
| Pings do agente | Só os 50 mais recentes por máquina | `podar_logs` | A cada ping e a cada envio de log do agente | `services/agent_logs.py:61-68`; chamadas em `routers/agent.py:516` e `:1240` |
| Eventos do agente que não são ping nem de usuário | 30 dias, no máximo 5.000 por máquina | `podar_logs` | Igual ao acima | `agent_logs.py:13-15`, `:70-79`, `:88-99` |
| Eventos de alteração feita por usuário (`usuario` preenchido, tela de Auditoria) | **365 dias** | `podar_logs` | Igual ao acima | `agent_logs.py:16`, `:82-86`; exibido na tela em `routers/auditoria.py:106` |
| Log completo do agente (`agent_log_detalhe`) | 7 dias, no máximo 20.000 por máquina | `podar_logs` | Igual ao acima | `agent_logs.py:19-21`, `:102-115` |
| Leituras de 5 em 5 minutos (`historico_leituras`) | 90 dias | `historico.manutencao` | De hora em hora | `services/historico.py:24`, `:521-528`; `main.py:520-521` |
| Leituras por hora | 2 anos (730 dias) | `historico.manutencao` | De hora em hora | `services/historico.py:25`, `:525-528` |
| Resumo por dia e eventos de `historico_eventos` | Sem prazo | Ninguém | — | `services/historico.py:522-523` (comentário e código) |
| Imagem de referência de câmera | Substituída pela nova; a antiga é apagada | `_apagar_outros` | Ao salvar nova imagem | `services/storage_service.py:586-593`, `:596` |
| Sessão do painel | 8 horas | Expira sozinha | — | `SECURITY.md` |

**Quando a limpeza do agente roda, e o que isso traz de problema.** `podar_logs` só roda quando a máquina manda ping ou
logs. Se uma máquina para de falar com o servidor, os logs dela ficam para sempre. Isso não está escrito em lugar
nenhum; é consequência do código.

### 2.3 O que não tem retenção nenhuma

- **ZIPs de backup** em `BACKUP_STORAGE_PATH`: nada apaga. Só o `retention_days` prometeria isso (ver 2.1).
- **Lixeira** (`lixeira/`): quem move para lá (exclusão de máquina em `routers/machines.py:271-276`, exclusão de Cliente
  em `routers/customers.py:250`) não tem rotina que esvazie a pasta. Não há nenhum `unlink`/`rmtree` sobre `lixeira`
  fora de `storage_service.py`, e lá só se move.
- **Imagens de câmera ao excluir a câmera**: a exclusão (`routers/equipamentos.py:1272-1290`) apaga as linhas do banco
  e não apaga o arquivo da imagem. A imagem fica na pasta do gravador.
- **Imagens ao excluir máquina ou Cliente**: vão para a lixeira (`storage_service.py:708-728`), sem prazo para sair.
- **Histórico de eventos** (`historico_eventos`): sem prazo, por decisão no código.
- **Registros de auditoria**: há prazo de 365 dias no código (ver 2.2), mas o `GOVERNANCE.md` diz "sem prazo definido".
  Os dois não batem; o código é a regra que vale hoje, e o texto do GOVERNANCE precisa ser corrigido.
- **Usuário excluído**: não há exclusão de usuário pela API (`routers/conta.py` tem só criar e alterar,
  `:95`, `:126`). A pessoa é desativada (`ativo = False`), e o registro com nome e e-mail fica.
- **Conta suspensa**: nada é apagado (`routers/contas_admin.py:281-297`, `ativo = False` em `:293`).
- **Exclusão de máquina** apaga no banco, em cascata, os logs do agente (`models.py:381`), o histórico de leituras
  (`:405`) e o de eventos (`:426`); os backups do banco são apagados à mão (`routers/machines.py:263`).

## 3. Responsáveis

| Papel na LGPD | Quem | Situação |
|---|---|---|
| **Controlador** (decide para que os dados são usados) | A conta cliente ou integrador dona dos dados (`contas`, Clientes, Máquinas) | Proposta deste texto. **A confirmar pelo dono** se a Trilan aceita esse enquadramento por tipo de conta |
| **Operador** (trata os dados em nome do controlador) | A Trilan, que hospeda o sistema (`docs/adr/0001-produto-hospedado.md`) | Proposta deste texto. **A confirmar pelo dono** |
| **Encarregado** (canal com o titular e a ANPD) | Não há nome no repositório | **A confirmar pelo dono** |

Dentro da Trilan, o repositório já diz quem tem acesso aos dados (`GOVERNANCE.md`, tabela de papéis):

- **Dono** (Isaque): administra o Dokploy, o GitHub e as contas; decide. Pode tudo.
- **Colaboradora** (Helena): tem acesso aos logs e às variáveis do Dokploy e é administradora da conta Trilan no painel.
  Logo, tem acesso aos dados pessoais de todas as contas da plataforma.
- **IAs de apoio** (Claude Code e Gemini): trabalham no repositório e em ferramentas do painel. Não recebem credenciais
  do dono (regra do `CLAUDE.md`).
- **Quem cuida do roteador de teste**: não tem acesso a dados de clientes (`GOVERNANCE.md`).

Quem responde ao titular pelo administrador da conta do cliente (quem cria e desativa usuários) está descrito em
`SECURITY.md` ("O que é responsabilidade do administrador de cada conta"). Não está dito o que o integrador deve fazer
com os dados do cliente final.

## 4. Pedido de acesso, correção ou exclusão de um titular

### 4.1 Como é feito hoje

- **Canal**: não há. `GOVERNANCE.md` diz "a confirmar pelo dono"; hoje o contato é o dono.
- **Acesso (ver quais dados a Trilan tem sobre a pessoa)**: não há rota que junte os dados de uma pessoa. Não
  encontrei exportação por titular na API.
- **Correção**: o administrador da conta edita o usuário (`PUT /api/v1/conta/usuarios/{id}`, `routers/conta.py:126`) ou
  o dono corrige a conta (`routers/contas_admin.py:222`). Isso vale para usuário, não para as demais pessoas citadas
  no inventário (contatos de e-mail, nomes de câmera).
- **Exclusão de usuário**: não existe. Só desativar (`ativo = False`, `routers/conta.py`).
- **Exclusão de conta**: não existe. Só suspender (`routers/contas_admin.py:281`).
- **Exclusão de Cliente, Máquina ou equipamento**: existe pela API (`routers/customers.py:250`,
  `routers/machines.py:248`, `routers/equipamentos.py:304`), mas move arquivos para a lixeira e não apaga nada de fato.
- **Exclusão de imagem de câmera**: não há rota própria; some só ao substituir a imagem.

### 4.2 O que falta

1. Canal e prazo de resposta ao titular, com nome de quem responde (ver 3).
2. Rotina de exclusão de um usuário de verdade, ou a regra de que o registro desativado fica (escrever a razão).
3. Rota de exportação dos dados de um usuário (nome, e-mail, último login, alterações feitas por ele em `agent_logs`).
4. Apagar a imagem de câmera ao excluir a câmera, e a pasta da lixeira após um prazo.
5. Decidir se o e-mail de quem alterou algo (`agent_logs.usuario`) é apagado quando a pessoa pede exclusão, já que a
   Auditoria precisa dele por 365 dias.
6. Como tratar o que está dentro dos ZIPs de backup quando o pedido é de uma pessoa: hoje não há como localizar o nome
   de uma pessoa dentro de um ZIP.

## 5. Pendências

- **Corrigir a promessa da tela** (`Settings.tsx:139-140`) ou ligar uma rotina de retenção ao `retention_days`. Quem
  decide é o dono. Se a rotina vier, ela precisa de teste e entrada no `docs/CHANGELOG.md`.
- **Corrigir o `GOVERNANCE.md`**: a linha de auditoria diz "sem prazo", mas o código guarda 365 dias.
- **Logs de máquina parada**: a poda só roda com ping (ver 2.2). Decidir se precisa de rotina de fundo.
- **Senha do SMTP em texto puro** em `settings` (`pendencias.md`, 6.8).
- **Lixeira e imagens de câmera excluídas**: sem prazo (ver 2.3).
- **Responsáveis e prazo** de pedidos de titulares: a confirmar pelo dono (ver 3 e 4).
- **Retenção dos ZIPs**: decidir o prazo e quem apaga (o dono). A `retention_days` atual não serve.
- Este texto não é parecer jurídico. A base legal para cada dado (contrato com o cliente, execução de contrato,
  legítimo interesse) não foi definida no repositório.
