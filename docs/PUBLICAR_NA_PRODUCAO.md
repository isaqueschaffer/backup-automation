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
do Backend e depois o do Frontend no Dokploy, em uns 10 a 15 minutos ao todo. Para acompanhar:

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
   cd agent; ./build.ps1; & "C:\Program Files (x86)\Inno Setup 7\ISCC.exe" installer.iss
   Get-FileHash dist\TrilanAgentService.exe,dist\TrilanAgentTray.exe,dist\TrilanAgentSetup.exe,dist\TrilanAgentLinux.tar.gz -Algorithm SHA256
   ```
3. **Release** (a tag é a versão, sem "v"; o alvo é o commit da `producao`):
   ```powershell
   gh release create <versão> dist/TrilanAgentService.exe dist/TrilanAgentTray.exe dist/TrilanAgentSetup.exe dist/TrilanAgentLinux.tar.gz -R isaqueschaffer/backup-automation --title "v<versão>" --target "$(git rev-parse HEAD)" --notes "<resumo>"
   gh release view <versão> -R isaqueschaffer/backup-automation --json assets --jq '.assets[] | "\(.name) \(.digest)"'
   ```
   Os `digest` precisam bater com os hashes do passo 2. Se o `agent/requirements-linux.txt` mudou, o Mikrotik precisa
   de uma imagem nova (`agent/README_MIKROTIK.md`), e a troca da imagem é feita pelo colega que cuida do roteador.
4. **Cadastro** (libera a versão para todos os agentes de todos os clientes). Use o seu token de publicação, que vale
   só para cadastrar versão e não abre o painel:
   ```powershell
   $env:TRILAN_PUBLISH_TOKEN = "<seu token>"   # só nesta janela; nunca grave em arquivo do repositório
   $u = "https://github.com/isaqueschaffer/backup-automation/releases/download/<versão>"
   ./publish_version.ps1 -Version <versão> -ServerUrl https://server.suportetrilan.com.br -Notes "<resumo>" -UrlService "$u/TrilanAgentService.exe" -UrlTray "$u/TrilanAgentTray.exe" -UrlLinux "$u/TrilanAgentLinux.tar.gz"
   ```
   Sem `-UrlLinux`, o agente do Mikrotik não recebe a versão.
5. Os agentes atualizam sozinhos em até 1 hora. Para a conta Trilan atualizar na hora, use o reinício de todos os
   agentes no painel (você é ADMIN da conta).

## Cuidados

- Não empurre direto para `producao`: o GitHub recusa. O caminho é o `tools/publicar_producao.ps1`.
- Nunca faça commit de senha, token ou credencial de equipamento. O repositório é público.
- Se o seu token de publicação vazar, troque o `PUBLISH_TOKEN` do Backend no Dokploy (e faça redeploy) e avise o Isaque.
