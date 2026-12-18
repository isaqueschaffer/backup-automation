# Publica o ramo `helena` na producao com um comando so (desde 10/12/2026). Pensado para a Helena e para a IA dela.
#
# O que faz: traz a `producao` para o `helena` (merge), envia o `helena`, abre (ou reaproveita) o pull request
# helena -> producao e liga o auto-merge. Ninguem precisa aprovar: o GitHub faz o merge sozinho quando os 4 checks do
# CI ficam verdes, e o merge dispara o CI na producao, que faz o deploy no Dokploy. CI vermelho = nada entra nem vai
# ao ar (o PR fica aberto mostrando o erro; corrija, rode de novo).
#
# Uso (na raiz do repositorio, no ramo helena, com tudo commitado):
#   ./tools/publicar_producao.ps1               # publica e acompanha ate o deploy terminar
#   ./tools/publicar_producao.ps1 -SemEsperar   # publica e sai (o resto acontece sozinho)
param(
    [switch]$SemEsperar,
    [string]$Titulo = "",
    [int]$LimiteMin = 60
)
$ErrorActionPreference = "Stop"
$Repo = "isaqueschaffer/backup-automation"

function Invoke-Git {
    # O git escreve progresso no stderr; vale o codigo de saida (PowerShell 5.1)
    $ErrorActionPreference = "Continue"
    $saida = & git @args 2>&1 | ForEach-Object { "$_" }
    $codigo = $LASTEXITCODE
    $ErrorActionPreference = "Stop"
    if ($codigo -ne 0) { $saida | Write-Host; throw "git $($args -join ' ') falhou." }
    return $saida
}

$remoto = (git remote -v | Select-String "isaqueschaffer/backup-automation" | Select-Object -First 1)
if (-not $remoto) { throw "Nenhum remoto aponta para $Repo." }
$remoto = ($remoto.Line -split "\s+")[0]

$ramo = (git rev-parse --abbrev-ref HEAD).Trim()
if ($ramo -ne "helena") { throw "Rode a partir do ramo helena (atual: $ramo)." }
if (git status --porcelain --untracked-files=no) { throw "Ha mudancas sem commit. Faca o commit (com a entrada no docs/CHANGELOG.md) e rode de novo." }

Write-Host "1/4 Trazendo a producao para o helena..."
Invoke-Git fetch -q $remoto | Out-Null
$ErrorActionPreference = "Continue"
git merge --no-edit "$remoto/producao" 2>&1 | ForEach-Object { "$_" } | Write-Host
$codigo = $LASTEXITCODE
$ErrorActionPreference = "Stop"
if ($codigo -ne 0) { throw "Conflito no merge da producao. Resolva (mantendo os dois lados quando for so texto), faca o commit e rode de novo." }

Write-Host "2/4 Enviando o helena..."
Invoke-Git push -q $remoto helena | Out-Null
$commit = (git rev-parse HEAD).Trim()

Write-Host "3/4 Pull request helena -> producao..."
$pr = gh pr list -R $Repo --head helena --base producao --state open --json number --jq ".[0].number"
if (-not $pr) {
    if (-not $Titulo) { $Titulo = (git log -1 --format=%s).Trim() }
    $corpo = "Publicacao automatica (tools/publicar_producao.ps1). Entra sozinho quando o CI fica verde.`n`n" +
             ((git log --format="- %s" "$remoto/producao..HEAD" | Select-Object -First 30) -join "`n")
    gh pr create -R $Repo --base producao --head helena --title $Titulo --body $corpo | Out-Null
    $pr = gh pr list -R $Repo --head helena --base producao --state open --json number --jq ".[0].number"
}
if (-not $pr) { throw "Nao foi possivel abrir o pull request." }
if ((gh pr view $pr -R $Repo --json state --jq .state) -eq "OPEN") {
    $ErrorActionPreference = "Continue"
    $saida = gh pr merge $pr -R $Repo --auto --merge 2>&1 | ForEach-Object { "$_" }
    $codigo = $LASTEXITCODE
    $ErrorActionPreference = "Stop"
    if ($codigo -ne 0) {
        # Checks ja verdes: o GitHub nao aceita "auto" e o merge comum resolve
        gh pr merge $pr -R $Repo --merge
        if ($LASTEXITCODE -ne 0) { $saida | Write-Host; throw "Nao foi possivel ligar o auto-merge do PR #$pr." }
    }
}
Write-Host "4/4 PR #$pr com auto-merge: entra sozinho quando os 4 checks do CI ficarem verdes e o deploy sai em seguida."
Write-Host "    https://github.com/$Repo/pull/$pr"
if ($SemEsperar) { return }

$fim = (Get-Date).AddMinutes($LimiteMin)
do {
    Start-Sleep -Seconds 30
    # Sem --jq com aspas: o PowerShell 5.1 tira as aspas internas dos argumentos de programas externos (falhou em 10/12/2026)
    $info = gh pr view $pr -R $Repo --json state,mergeCommit | ConvertFrom-Json
    $estado = "$($info.state) $($info.mergeCommit.oid)"
    $falhou = @(gh pr checks $pr -R $Repo --json bucket 2>$null | ConvertFrom-Json | Where-Object { $_.bucket -eq "fail" }).Count
    if ($falhou -and [int]$falhou -gt 0 -and $estado -notlike "MERGED*") {
        throw "O CI do PR #$pr falhou: nada foi ao ar. Veja com 'gh pr checks $pr -R $Repo', corrija e rode de novo."
    }
} while ($estado -notlike "MERGED*" -and (Get-Date) -lt $fim)
if ($estado -notlike "MERGED*") { throw "O PR #$pr nao entrou em $LimiteMin min. Veja 'gh pr view $pr -R $Repo'." }
$merge = ($estado -split " ")[1]
Write-Host "PR #$pr entrou na producao ($merge). Esperando o CI e o deploy..."

$run = $null
do {
    Start-Sleep -Seconds 20
    $run = gh run list -R $Repo -b producao -c $merge -w CI --json databaseId --jq ".[0].databaseId"
} while (-not $run -and (Get-Date) -lt $fim)
if (-not $run) { throw "O CI da producao nao comecou. Veja 'gh run list -R $Repo -b producao'." }
gh run watch $run -R $Repo --exit-status | Out-Null
if ($LASTEXITCODE -ne 0) {
    throw "O CI/deploy da producao falhou (execucao $run). Veja 'gh run view $run -R $Repo --log-failed' e o log no Dokploy."
}
Write-Host "No ar com $merge (o CI so faz o deploy do que mudou: server/api -> Backend, server/dashboard -> Frontend)."
