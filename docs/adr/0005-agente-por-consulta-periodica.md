# 0005 — O agente consulta o servidor a cada poucos segundos

- **Data:** 14/12/2026
- **Status:** Aceito
- **Quem decidiu:** o dono do projeto
- **Itens da Fábrica:** 5.7

## Contexto

O agente roda em máquinas Windows (ou num container no Mikrotik) dentro da rede de cada cliente. Essas redes ficam
atrás de NAT e de firewall, e a Trilan não controla nenhuma delas. O servidor precisa saber se o agente está vivo e
precisa mandar ordens a ele: fazer backup agora, reiniciar, testar a conexão de um equipamento, ler as câmeras,
fazer um teste RTSP.

Hoje isso funciona assim (`PROJECT_SPEC.md`, seção 4):

- O agente chama `POST /api/v1/agent/ping` a cada 15 segundos. O servidor responde com as ordens pendentes. O agente é
  considerado online se o último ping tem menos de 180 segundos.
- Desde o agente 1.1.82 existe o **ping longo**: o servidor segura o ping por até 13 segundos e responde assim que
  aparece uma ordem. O agente manda o próximo logo depois. Sempre há um ping aberto, e o pedido do painel ou da IA
  sai na hora. Sem essa resposta, o agente volta ao ping de 15 segundos.
- O servidor nunca abre conexão com a máquina do cliente. Quem inicia é sempre o agente.

## Decisão

O agente consulta o servidor por intervalo (ping a cada 15 segundos, com ping longo quando o servidor suporta). Todas
as conexões partem do agente.

## Alternativas descartadas

| Alternativa | Por que não |
|---|---|
| O servidor chama o agente (webhook, porta aberta) | Exigiria abrir porta e ter endereço fixo em cada rede de cliente. Não é viável, e abrir porta é risco de segurança |
| Conexão permanente (WebSocket, MQTT, SSE) iniciada pelo agente | Resolveria a latência sem abrir porta. Exige manter conexões abertas no servidor (hoje com um worker, IC-010) e reconectar com cuidado atrás de proxies e antivírus de clientes. O ping longo dá o efeito parecido com o mesmo tipo de conexão que já funciona |
| VPN ou túnel reverso para cada cliente | Mais uma peça para instalar, monitorar e renovar em cada rede de cliente |

## Custo

- O servidor recebe um pedido contínuo de cada máquina, mesmo sem nada a fazer. A carga cresce em linha reta com o
  número de máquinas. O limite não foi medido (item 3.4 da Fábrica: memória e disco da VPS não medidos).
- O estado dos pedidos pendentes (por exemplo `pending_rtsp_tasks`) fica na memória do processo, e por isso a API
  usa um worker só (IC-010). Mais de um worker exigiria Redis ou uma tabela.
- Cada ping consome uma conexão com o banco por pouco tempo. Em 24/11/2026 o pool de conexões esgotou e a API ficou
  fora do ar por cerca de uma hora (changelog). Os testes `test_ping_longo.py` e `test_ping_sem_bloquear.py` existem
  para garantir que o ping longo não segure conexão do banco enquanto espera.
- Há atraso entre o pedido e a ação quando o ping longo não está ativo (até 15 segundos).

## Consequências

- Ordens novas ao agente (por exemplo uma leitura pedida pelo painel) devem chamar `services/aviso_ping.acordar` para
  sair na hora.
- Máquina offline não recebe nada até voltar. Backups e testes pedidos a ela esperam.
- **Quando rever:** se a carga dos pings passar a ser o limite do servidor, se a API precisar de mais de um worker,
  ou se algum cliente exigir tempo de resposta menor do que o ping longo entrega.
