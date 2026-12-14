# Segurança

Este documento diz como relatar uma falha, o que o sistema protege e o que fica por conta de quem opera. Ele
descreve o que foi conferido no código em 14/12/2026. Onde não se conferiu, está escrito.

## Como relatar uma falha

**Não abra uma issue pública com detalhes da falha.** O repositório é público e qualquer um leria.

- **Canal:** a confirmar pelo dono. Enquanto não houver um canal definido, use o relato privado de vulnerabilidade do
  GitHub (aba Security do repositório `isaqueschaffer/backup-automation`), se estiver ligado. A confirmar pelo dono
  se ele está ligado. Um canal de e-mail também pode ser definido pelo dono.
- **O que incluir:** o que você viu, como repetir, o que acredita estar exposto e a versão do agente ou a data em que
  viu. Não inclua dados de clientes nem credenciais reais.
- **Prazo de resposta:** a confirmar pelo dono.
- **O que está coberto:** a API, o painel, o servidor MCP, o agente Windows e Linux e as releases do repositório.
  Equipamentos de terceiros (NVR, OLT, PABX etc.) são do fabricante.

Se o relato for sobre um segredo que apareceu no repositório (chave, senha, token), avise também o dono por fora do
GitHub, para a troca do segredo acontecer antes de qualquer outra coisa.

## O que o sistema protege

Cada item abaixo indica onde foi conferido. O que não aparece aqui não foi afirmado.

### Isolamento entre contas

Cada rota do painel enxerga só a conta de quem chama (REGRA-010 no `PROJECT_SPEC.md`). A rota recebe o contexto de
`get_contexto` e busca Cliente e Máquina por `obter_cliente`, `obter_maquina` ou `filtrar_por_conta`. Um recurso de
outra conta responde 404, igual a "não encontrado", para não revelar que ele existe.

Limites: o isolamento é feito pela aplicação, não pelo banco (sem RLS no PostgreSQL, ADR-009). Segundo o relatório de
conformidade, das 25 tabelas, 9 têm `conta_id`; as demais chegam à conta através da Máquina (item 7.1 do relatório de conformidade). O teste
`server/api/tests/test_isolamento_contas.py` cobre um cenário fixo. Até 14/12/2026 o CI o pulava por falta da variável
`TRILAN_TESTE_ISOLAMENTO=1`; nesta rodada ele passa a rodar contra PostgreSQL (`docs/fundacao/pendencias.md`, 7.4).

### Senhas e segredos guardados

- **Senhas de equipamentos**, senhas de ZIP e senhas de acesso remoto guardadas em `config_extra`
  (Telnet, SMB, SSH, API) são cifradas com Fernet (`server/api/services/crypto_service.py`) usando a variável
  `FERNET_KEY` (REGRA-004). Para as senhas de `config_extra`, o painel não recebe o valor de volta, só a indicação
  de que a senha existe (`services/segredos_config.py`). Para os demais campos, não conferi o que o painel recebe.
- O agente recebe a senha do equipamento em texto, porque precisa dela para entrar no equipamento. Quem controla a
  máquina do agente controla essas senhas.
- **Senhas de usuário do painel** usam bcrypt, de 10 a 72 bytes (`services/senhas.py`).
- **Chave de API do agente**: formato `sk_trilan_<token>`, gerada com `secrets.token_urlsafe(32)`. Só o hash SHA-256
  vai para o banco. A chave aparece uma única vez, ao criar a Máquina ou ao rotacionar. Rotacionar invalida a anterior.
- **Token do link público do dashboard** (`dsh_<token>`, 256 bits): só o hash fica no banco, e o token aparece uma
  vez. O link leva o token no fragmento da URL (`#`), que o navegador não envia ao servidor. A página responde com
  `no-referrer`, `noindex` e `no-store`. Token inválido, expirado ou revogado responde o mesmo 404. O link público
  usa listas de campos permitidas e não mostra IPs, usuários, senhas, `config_extra` nem chaves.
- **Token só de publicação** (`PUBLISH_TOKEN`): só cadastra versão do agente. Não abre o painel (REGRA-003).
- Nem todo segredo guardado é cifrado hoje. A lista está em `docs/fundacao/pendencias.md` (item 6.8).

### Sessão e login

- O token do painel é um JWT de 8 horas (HS256, `ACCESS_TOKEN_EXPIRE_HOURS`). Cada requisição recarrega o usuário.
  Trocar senha, e-mail, papel ou desativar a pessoa invalida os tokens já emitidos (`token_versao`).
- O login com e-mail responde a mesma mensagem ("E-mail ou senha incorretos") para e-mail inexistente, senha errada e
  usuário inativo (`routers/auth_router.py`).
- Papéis: `SUPER_ADMIN` (plataforma), `ADMIN`, `VISUALIZADOR` e `LEITURA`. Conta vencida ou suspensa fica somente
  leitura. A verificação do papel ainda é feita à mão em algumas rotas (`docs/fundacao/pendencias.md`, 6.2).

### Limite de tentativas

O limite é por endereço de origem, não por e-mail, para que ninguém tranque o acesso de outra pessoa.

| Ponto | Limite |
|---|---|
| Login do painel | 10 erros em 5 minutos, depois resposta 429 |
| Login e registro do OAuth do servidor MCP | 10 erros em 5 minutos (login); 30 registros por hora |
| Link público do dashboard | 240 pedidos por minuto; 10 tokens inválidos em 5 minutos |

Nesta rodada o endereço IPv6 passa a contar pelo prefixo /64 (um endereço novo dentro do mesmo /64 não é uma pessoa
nova), e as chaves vencidas saem da memória. Os contadores ficam na memória do processo, valem para um worker só e
zeram quando a API reinicia.

### Segredos no repositório

O repositório é espelhado em um público. Duas proteções existem ou entram:

- O job `Regras da auditoria de merge` do CI (`tools/verificar_regras.py`) reprova linhas adicionadas com chave
  `sk_trilan_`, chave privada, token do GitHub ou chave da AWS, e arquivos de credencial ou binários grandes.
- Nesta rodada entra uma varredura com `gitleaks` no CI (regras em `.gitleaks.toml`), que também cobre o que o
  verificador acima não conhece. Ela olha só os commits novos de cada push ou PR, não o histórico antigo.
- O `.gitignore` bloqueia `*.local.md`, `.env*`, `*.pem`, `*.key`, `agent.conf` e arquivos de acesso.

### Atualização do agente

O agente só baixa atualização por `https://` e confere o SHA-256 cadastrado antes de instalar (REGRA-008). A
atualização não é assinada (ver "Limites conhecidos").

## Limites conhecidos

Estão abertos no `PROJECT_SPEC.md`, seção 15, e não foram resolvidos:

- **Token de sessão em `localStorage`** (IC-006): exposto a roubo se houver falha de script no painel.
- **Link de download de backup enviado por e-mail sem expiração** (IC-007): o identificador do backup é o único
  segredo.
- **Executável do agente sem assinatura** (IC-008): só há a conferência do hash.
- **O agente chama o servidor sem verificar o certificado** (`verify=False`, IC-009).
- **Senha padrão de câmera** no teste de RTSP (IC-012).
- **Histórico do git com segredos antigos** (IC-013 e ADR-008): o histórico antigo pode conter segredos. Reescrever o
  histórico não basta; os segredos expostos precisam ser trocados. Decisão em aberto do dono.
- A documentação interativa da API pode carregar scripts de uma CDN pública (`docs/fundacao/contatos-externos.md`).

## O que é responsabilidade do operador (a Trilan)

- Guardar `SECRET_KEY`, `FERNET_KEY`, `ADMIN_PASSWORD` e `PUBLISH_TOKEN` só nas variáveis do Dokploy, nunca no
  repositório. Perder a `FERNET_KEY` deixa as senhas cifradas ilegíveis. Trocá-la sem recifrar tem o mesmo efeito.
  O procedimento de troca: a confirmar pelo dono.
- Usar uma senha forte no administrador da plataforma (login legado só com senha).
- Conferir quem tem acesso ao Dokploy, ao GitHub e à VM, e remover quem saiu.
- Manter cópia do banco e dos ZIPs guardados. A restauração ainda não foi testada (item 11.8, em
  `docs/fundacao/pendencias.md`).
- Trocar o `PUBLISH_TOKEN` (edição da variável e redeploy do Backend) se ele vazar.
- Manter as dependências e o sistema da VM atualizados e o relógio da VM certo.

## O que é responsabilidade do administrador de cada conta

- Criar usuários com o papel certo e desativar quem sai da empresa.
- Não compartilhar o link público do dashboard além do necessário, e revogá-lo quando não for mais preciso.
- Trocar a chave do agente (rotacionar) se a máquina for perdida ou trocada.
- Proteger a máquina onde o agente roda: nela ficam as senhas dos equipamentos em uso.

## Se um segredo vazar

1. Avise o dono.
2. Troque o segredo no ponto de origem: senha do equipamento, chave do agente (rotação no painel), token de
   publicação (variável no Dokploy e redeploy), senha do administrador.
3. Para `SECRET_KEY` (derruba todas as sessões) e `FERNET_KEY`, siga o procedimento que o dono definir. A confirmar.
4. Registre o que aconteceu em `docs/CHANGELOG.md`, sem repetir o valor do segredo.
