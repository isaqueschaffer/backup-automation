# 0006 — Pilha tecnológica e a peça de maior risco

- **Data:** 14/12/2026
- **Status:** Aceito
- **Quem decidiu:** o dono do projeto
- **Itens da Fábrica:** 3.1 e 3.5

## Contexto

A pilha cresceu por etapas, desde 2025, e estava descrita só em tabelas do `PROJECT_SPEC.md` (seção 2) e em regras do
`CLAUDE.md`. Faltava registrar o porquê de cada camada, o que se descartou e qual é a peça que mais pode dar errado.

## Decisão

| Camada | Escolha | Observação |
|---|---|---|
| API | FastAPI 0.111, Uvicorn, Pydantic 2 | Um worker (IC-010) |
| Acesso a dados | SQLAlchemy 2.0 **síncrono**, `psycopg2-binary`, HTTP com `requests` | Não migrar para SQLModel nem HTTPX |
| Banco | PostgreSQL 15 | O Dokploy oferece o serviço |
| Painel | React 18, TypeScript 5, Vite 5, SPA | Sem Next.js nem biblioteca de estado nova sem decisão |
| Agente | Python 3.14, compilado com PyInstaller para Windows (Service e Tray); versão Linux em container para o Mikrotik | Dependências com versão fixa (`==`) |
| Produção | Dokploy numa VM, Applications separados para Backend e Frontend, build Railpack | O `docker-compose.yml` do repositório não rege a produção |
| CI e entrega | GitHub Actions; deploy pela API do Dokploy depois do CI verde | `.github/workflows/ci.yml` |
| Binários do agente | Releases do GitHub, registradas no painel (OTA) | ADR-008 no `PROJECT_SPEC.md` |

A pilha foi escolhida para ser operada por poucas pessoas, rodar localmente sem conta em serviço de terceiros e usar
uma linguagem só (Python) no servidor e no agente.

## Alternativas descartadas

| Camada | Alternativa | Por que não |
|---|---|---|
| API | Django, ou Node com NestJS | O trabalho do projeto é falar com equipamentos (SSH, SNMP, ISAPI, FTP, planilhas). As bibliotecas de Python para isso já existem e são usadas no agente. FastAPI gera a documentação e o contrato da API sem etapa extra, e essa documentação alimenta as ferramentas do MCP |
| Dados | SQLAlchemy assíncrono | A API chama bibliotecas bloqueantes, e o ganho não compensa a reescrita. Rotas pesadas já rodam fora do laço de eventos (testes `test_rotas_async_sem_bloquear.py`) |
| Dados | SQLite em produção | Muitos pings concorrentes e várias contas num banco. SQLite fica só nos testes |
| Painel | Next.js | Sem página pública para buscadores e sem necessidade de renderização no servidor. O painel é SPA servido pelo nginx |
| Agente | Reescrever em Go ou .NET | Perderia as bibliotecas Python de equipamento e o código existente. O custo: o PyInstaller gera executáveis grandes (cerca de 50 MB cada, ADR-008) |
| Produção | `docker-compose` em VM própria | Foi o começo. O Dokploy deu deploy por Git, variáveis de ambiente e acompanhamento. Dois arquivos compose ficaram no repositório só como referência e ambiente local |
| Produção | Serviço gerenciado (PaaS ou nuvem) | Custo recorrente maior. A confirmar pelo dono se foi avaliado com números |

## A peça de maior risco

**Proposta deste registro (a confirmar pelo dono): a atualização automática do agente (OTA).**

Um executável novo cadastrado no servidor chega a todas as máquinas dos clientes, em até uma hora, e passa a rodar
com os direitos do serviço do Windows, dentro de redes que alcançam NVRs, OLTs, roteadores e PABX. Se alguém
cadastrasse um executável malicioso, ou um erro grave passasse numa versão, o efeito atingiria todas as contas de
uma vez.

O que já protege:

- o agente só baixa por `https://` e confere o SHA-256 cadastrado (REGRA-008);
- só o administrador da plataforma ou quem tem o token de publicação cadastra versão (REGRA-003). Esse token não abre
  o painel;
- uma versão pode ser desativada (`active = false`) como rollback de emergência;
- o servidor oferece a atualização no máximo uma vez por hora por máquina;
- no Mikrotik, a imagem do container só é trocada pelo colega que cuida do roteador.

O que ainda falta (itens abertos no `PROJECT_SPEC.md`):

- assinatura do executável (IC-008): hoje só há a conferência do hash;
- o agente chama o servidor com `verify=False` (IC-009), o que enfraquece a proteção do `https://`;
- o token de publicação e a conta que cadastra versões são pontos únicos. Quem os tiver pode publicar para todos.

Outras peças de risco, em ordem de peso:

1. **Isolamento entre contas só na aplicação** (REGRA-010), sem proteção no banco (ADR-009: RLS fora do escopo). Um
   erro numa rota nova pode mostrar dados de outra conta. Mitigado pelo teste de isolamento, pela auditoria de merge
   e pelo CI (`docs/fundacao/pendencias.md`, itens 7.1, 7.2 e 7.4).
2. **A VM única do Dokploy.** O build do Frontend chegou a esgotar a memória (5 GB) em 10/12/2026 e derrubou o
   Dokploy, o banco e os serviços por cerca de 20 minutos (changelog). Os deploys agora rodam um de cada vez.

## Custo

- O servidor roda com um worker e estado em memória, o que limita o crescimento horizontal.
- O projeto depende de versões antigas de bibliotecas fixadas à mão (FastAPI 0.111). Atualizar é trabalho de
  verificar o impacto, sem prazo definido.
- O painel usa `^` nas versões do `package.json`; o `package-lock.json` e `npm ci` no CI dão a repetibilidade.
- Imagens-base de Docker (`python:3.12-slim`, `node:20-alpine`, `nginx:1.25-alpine`) usam etiquetas móveis e não
  entram na produção (o Railpack escolhe a base). Item 3.3, em `docs/fundacao/pendencias.md`.

## Consequências

- Mudança de camada (por exemplo trocar de ORM) pede um ADR novo que substitua este.
- **Quando rever:** quando a assinatura do agente for decidida (item IC-008), quando a API precisar de mais de um
  worker, ou quando a VM única for um limite real.
