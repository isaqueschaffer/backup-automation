# Como a Helena publica na produção

Vale desde 09/12/2026. Antes, só o Isaque punha código no ar.

Resumo: você abre um pull request do ramo `helena` para o ramo `producao`. O GitHub roda o CI (a auditoria). Com o
CI verde, você faz o merge e o deploy acontece sozinho. Versão nova do agente: depois do merge, você gera os
executáveis, cria a release e cadastra a versão com o seu token de publicação.

Tudo acontece no repositório público `isaqueschaffer/backup-automation`, onde você já tem acesso de escrita.

## 1. Deixar o `helena` em dia com a produção

```bash
git fetch origin
git checkout helena
git merge origin/producao      # obrigatório: o GitHub só aceita o merge se o ramo estiver em dia com a producao
```

Se aparecer conflito, resolva mantendo os dois lados quando o conflito for só de texto ou de campos. Em
`docs/CHANGELOG.md`, as entradas novas ficam no topo.

## 2. Registrar e enviar

- Escreva a entrada no `docs/CHANGELOG.md`, no topo: data, problema, correção e arquivos.
- `git push origin helena`. O CI roda no push (aba **Actions** do repositório).

## 3. Pull request e merge

```bash
gh pr create -R isaqueschaffer/backup-automation -B producao -H helena --title "<resumo>" --body "<o que muda>"
gh pr checks --watch           # espera os 4 checks
gh pr merge --merge            # só funciona com os 4 checks verdes
```

O CI confere quatro coisas, e as quatro precisam passar:

- **Regras da auditoria de merge**: datas com fuso (REGRA-001), segredos e isolamento por conta nas rotas (REGRA-010).
- **API (pytest)**: os testes da API.
- **Agente (unittest, Windows)**: os testes do agente.
- **Painel (tipos + build)**: a checagem de tipos e o build do painel.

O CI não confere tudo. Revise você mesma:

- `server/api/models.py` e as migrações em `server/api/main.py`: o banco da produção tem dados de clientes, então nada de migração destrutiva.
- Os arquivos `server/docker-compose*.yml`. Eles não regem a produção; o compose local continua em `7001:7001`.
- `server/nginx/nginx.conf`, os `requirements*.txt` e os arquivos `.env*`.
- Arquivos soltos na raiz e binários.

Variável de ambiente ou serviço novo na produção precisa ser criado no Dokploy, e só o Isaque tem acesso. Nesse caso,
avise o Isaque antes do merge.

## 4. O deploy automático

O merge é um push em `producao`. Ele roda o CI de novo e, com os 4 checks verdes, o último job do CI (**Deploy no Dokploy**) faz o deploy
do Backend e depois o do Frontend no Dokploy, em uns 10 a 15 minutos ao todo. Para acompanhar:

```bash
gh run list -R isaqueschaffer/backup-automation -b producao -L 3
gh run watch <id>
```

Se o deploy falhar, o log do job mostra em qual etapa. Avise o Isaque: o log do build fica na VM.

## 5. Versão nova do agente

Siga esta parte só se o merge mexeu em `agent/`.

1. **No pull request** (antes do merge), suba a versão nos três lugares:
   - `agent/src/application/updater.py` (`CURRENT_VERSION`);
   - `agent/installer.iss` (`AppVersion`);
   - `server/dashboard/package.json` (`version`).

   O número é a última release mais um. Confira a última com `gh release list -R isaqueschaffer/backup-automation -L 1`.
2. **Depois do merge**, no Windows, com o código da `producao`:
   ```powershell
   git fetch origin; git checkout producao; git pull
   Get-Process TrilanAgent* -ErrorAction SilentlyContinue | Stop-Process -Force
   cd agent; ./build.ps1; & "C:\Program Files (x86)\Inno Setup 7\ISCC.exe" installer.iss
   Get-FileHash dist\TrilanAgentService.exe,dist\TrilanAgentTray.exe,dist\TrilanAgentSetup.exe,dist\TrilanAgentLinux.tar.gz -Algorithm SHA256
   ```
3. **Release** (a tag é a versão, sem "v"; o alvo é o commit da `producao`):
   ```powershell
   gh release create <versão> dist/TrilanAgentService.exe dist/TrilanAgentTray.exe dist/TrilanAgentSetup.exe dist/TrilanAgentLinux.tar.gz -R isaqueschaffer/backup-automation --title "v<versão>" --target "$(git rev-parse HEAD)" --notes "<resumo>"
   gh release view <versão> -R isaqueschaffer/backup-automation --json assets --jq '.assets[] | "\(.name) \(.digest)"'
   ```
   Os `digest` precisam bater com os hashes do passo 2. Se o `agent/requirements-linux.txt` mudou, avise o Isaque: o
   Mikrotik precisa de uma imagem nova (`agent/README_MIKROTIK.md`).
4. **Cadastro** (libera a versão para todos os agentes de todos os clientes). Use o seu token de publicação, que vale
   só para cadastrar versão e não abre o painel:
   ```powershell
   $env:TRILAN_PUBLISH_TOKEN = "<seu token>"   # só nesta janela; nunca grave em arquivo do repositório
   $u = "https://github.com/isaqueschaffer/backup-automation/releases/download/<versão>"
   ./publish_version.ps1 -Version <versão> -ServerUrl https://server.suportetrilan.com.br -Notes "<resumo>" -UrlService "$u/TrilanAgentService.exe" -UrlTray "$u/TrilanAgentTray.exe" -UrlLinux "$u/TrilanAgentLinux.tar.gz"
   ```
   Sem `-UrlLinux`, o agente do Mikrotik não recebe a versão.
5. Os agentes atualizam sozinhos em até 1 hora. Para atualizar na hora, o Isaque reinicia todos os agentes
   (`agent/reiniciar_agentes.ps1`, que usa a senha do painel).

## Cuidados

- Nunca empurre direto para `producao`: o GitHub recusa, e o caminho é o pull request.
- Nunca faça commit de senha, token ou credencial de equipamento. O repositório é público.
- Se o seu token de publicação vazar, avise o Isaque para trocar o `PUBLISH_TOKEN` no Dokploy.
