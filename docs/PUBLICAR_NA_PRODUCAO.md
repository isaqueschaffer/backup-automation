# Como a Helena publica na produção

Vale desde 09/12/2026 (publicação em um comando desde 10/12/2026). Antes, só o Isaque punha código no ar.

Ninguém precisa aprovar nada: quem aprova é o CI (a auditoria automática). Tudo acontece no repositório público
`isaqueschaffer/backup-automation`, onde você já tem acesso de escrita, e você também tem o Dokploy para ver logs e
variáveis.

## Publicar (um comando)

1. Faça o commit no ramo `helena`, com a entrada no topo do `docs/CHANGELOG.md` (data, problema, correção e arquivos).
2. Na raiz do repositório, rode:

   ```powershell
   ./tools/publicar_producao.ps1
   ```

   Ele faz tudo sozinho:
   - traz a `producao` para o `helena`;
   - envia o `helena`;
   - abre o pull request `helena` -> `producao`, ou reaproveita o que já estiver aberto;
   - liga o **auto-merge**: o GitHub faz o merge sozinho quando os 4 checks do CI ficam verdes;
   - acompanha até o deploy terminar. Com `-SemEsperar`, ele sai logo depois de abrir o PR e o resto acontece igual.

   Se der conflito no merge da `producao`, resolva mantendo os dois lados quando for só texto ou campos (no
   changelog, as entradas novas ficam no topo), faça o commit e rode de novo. Se o CI falhar, nada entra nem vai ao
   ar: o PR fica aberto mostrando o erro. Corrija, faça o commit e rode de novo, que o mesmo PR é aproveitado.

Se preferir fazer à mão, os passos equivalentes são:

```bash
git fetch origin && git merge origin/producao && git push origin helena
gh pr create -R isaqueschaffer/backup-automation -B producao -H helena --title "<resumo>" --body "<o que muda>"
gh pr merge --auto --merge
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

Variável de ambiente ou serviço novo na produção: crie você mesma no Dokploy antes do merge (variável no Backend:
aba Environment e redeploy). Nunca coloque o valor no repositório.

## O deploy automático

O merge é um push em `producao`. Ele roda o CI de novo e, com os 4 checks verdes, o último job do CI (**Deploy no Dokploy**) faz o deploy
do Backend e depois o do Frontend no Dokploy, em uns 10 a 15 minutos cada. Desde 16/12/2026 ele só faz o deploy do que
mudou: `server/api` -> Backend, `server/dashboard` -> Frontend; mudança só no agente ou em documentação não vai ao
Dokploy. Para acompanhar:

```bash
gh run list -R isaqueschaffer/backup-automation -b producao -L 3
gh run watch <id>
```

Se o deploy falhar, o log do job mostra em qual etapa, e o log do build está no Dokploy (aba Deployments do
Application). Para repetir um deploy sem mudar código: `gh workflow run CI --ref producao -R isaqueschaffer/backup-automation`.

## Versão nova do agente

Siga esta parte só se a publicação mexeu em `agent/`.

1. **Antes de publicar**, suba a versão nos três lugares (no mesmo commit ou num commit antes do `publicar_producao.ps1`):
   - `agent/src/application/updater.py` (`CURRENT_VERSION`);
   - `agent/installer.iss` (`AppVersion`);
   - `server/dashboard/package.json` (`version`).

   O número é a última release mais um. Confira a última com `gh release list -R isaqueschaffer/backup-automation -L 1`.
2. **Depois que o deploy terminar**, no Windows, com o código da `producao`:
   ```powershell
   git fetch origin; git checkout producao; git pull
   Get-Process TrilanAgent* -ErrorAction SilentlyContinue | Stop-Process -Force
   cd agent; $iscc = "$env:LOCALAPPDATA\Programs\Inno Setup 7\ISCC.exe"   # ou C:\Program Files (x86)\Inno Setup 7\ISCC.exe
   ./build.ps1; & $iscc installer.iss
   ./build.ps1 -Win7; & $iscc /DWin7 installer.iss      # build do Windows 7 (desde 1.1.95; ver agent/README_WIN7.md)
   Get-FileHash dist\*.exe,dist\TrilanAgentLinux.tar.gz -Algorithm SHA256
   ```
   O `build.ps1 -Win7` baixa o Python do Windows 7 na primeira vez e para se algum binário usar função do Windows 8.
3. **Release** (a tag é a versão, sem "v"; o alvo é o commit da `producao`):
   ```powershell
   gh release create <versão> dist/TrilanAgentService.exe dist/TrilanAgentTray.exe dist/TrilanAgentSetup.exe dist/TrilanAgentLinux.tar.gz dist/TrilanAgentService-win7.exe dist/TrilanAgentTray-win7.exe dist/TrilanAgentSetup-win7.exe -R isaqueschaffer/backup-automation --title "v<versão>" --target "$(git rev-parse HEAD)" --notes-file notas.md
   (gh release view <versão> -R isaqueschaffer/backup-automation --json assets | ConvertFrom-Json).assets | ForEach-Object { "$($_.name) $($_.digest)" }
   ```
   As notas vão num arquivo (`--notes-file`), e a conferência usa `ConvertFrom-Json` em vez de `--jq`, porque o
   PowerShell 5.1 tira as aspas de dentro dos argumentos e quebra o comando.
   Os `digest` precisam bater com os hashes do passo 2. Se o `agent/requirements-linux.txt` mudou, o Mikrotik precisa
   de uma imagem nova (`agent/README_MIKROTIK.md`), e a troca da imagem é feita pelo colega que cuida do roteador.
4. **Cadastro** (libera a versão para todos os agentes de todos os clientes). Use o seu token de publicação, que vale
   só para cadastrar versão e não abre o painel:
   ```powershell
   $env:TRILAN_PUBLISH_TOKEN = "<seu token>"   # só nesta janela; nunca grave em arquivo do repositório
   $u = "https://github.com/isaqueschaffer/backup-automation/releases/download/<versão>"
   ./publish_version.ps1 -Version <versão> -ServerUrl https://server.suportetrilan.com.br -Notes "<resumo>" -UrlService "$u/TrilanAgentService.exe" -UrlTray "$u/TrilanAgentTray.exe" -UrlLinux "$u/TrilanAgentLinux.tar.gz" -UrlServiceWin7 "$u/TrilanAgentService-win7.exe" -UrlTrayWin7 "$u/TrilanAgentTray-win7.exe"
   ```
   Sem `-UrlLinux`, o agente do Mikrotik não recebe a versão; sem `-UrlServiceWin7`, as máquinas com Windows 7 não
   recebem. Máquinas sem acesso ao GitHub baixam pela cópia da API (a partir da 2ª oferta, em até 2 h).
5. Os agentes atualizam sozinhos em até 1 hora. Para a conta Trilan atualizar na hora, use o reinício de todos os
   agentes no painel (você é ADMIN da conta).

## Cuidados

- Não empurre direto para `producao`: o GitHub recusa. O caminho é o `tools/publicar_producao.ps1`.
- Nunca faça commit de senha, token ou credencial de equipamento. O repositório é público.
- Se o seu token de publicação vazar, troque o `PUBLISH_TOKEN` do Backend no Dokploy (e faça redeploy) e avise o Isaque.
