# Leva o ramo `isaque` para a producao.
#
# Desde 09/12/2026 o deploy e automatico: um push em `producao` (do Isaque por este script, ou da Helena pelo merge de
# um pull request) roda o CI no GitHub e, com o CI verde, o ultimo job do CI (`.github/workflows/ci.yml`, "Deploy no Dokploy") faz o deploy do
# Backend e depois o do Frontend no Dokploy. Este script empurra `isaque` -> `producao` e ESPERA esse deploy terminar
# (acompanha pelo painel do Dokploy). Antes do push confere que tudo o que a Helena ja pos em `producao` esta no
# `isaque`, para um push nao apagar o trabalho dela (o push sem fast-forward e bloqueado pelo ruleset de qualquer jeito).
# As credenciais do Dokploy vem do arquivo local `.credenciais/dokploy-painel.md` (fora do git) e nunca sao exibidas.
#
# Uso (na raiz do repositorio):
#   ./server/deploy_producao.ps1                      # push isaque -> producao e espera o deploy automatico
#     (desde 16/12/2026 o CI so faz o deploy do que mudou: server/api -> Backend, server/dashboard -> Frontend; o
#     script espera so esses e, se nenhum mudou, sai logo depois do push)
#   ./server/deploy_producao.ps1 -DeployDireto        # dispara o deploy pela API daqui (Actions fora do ar, CI travado)
#   ./server/deploy_producao.ps1 -Apenas Backend -DeployDireto -SemPush   # so um dos dois, do que ja esta em producao
param(
    [ValidateSet("Ambos", "Backend", "Frontend")] [string]$Apenas = "Ambos",
    [switch]$SemPush,
    [switch]$SemEsperar,
    [switch]$DeployDireto,
    [int]$LimiteMin = 30
)
$ErrorActionPreference = "Stop"
$raiz = (git rev-parse --show-toplevel).Trim()
$painel = "https://dokploy.suportetrilan.com.br/api"

if (-not $SemPush) {
    $ramo = (git rev-parse --abbrev-ref HEAD).Trim()
    if ($ramo -ne "isaque") { throw "Rode a partir do ramo isaque (atual: $ramo)." }
    git fetch -q origin isaque
    if ((git rev-parse HEAD) -ne (git rev-parse origin/isaque)) { throw "O isaque local difere de origin/isaque: faca o push para origin isaque antes." }
    git fetch -q isaque_repo producao
    git merge-base --is-ancestor isaque_repo/producao HEAD
    if ($LASTEXITCODE -ne 0) {
        throw "A producao tem commits que nao estao no isaque (merge da Helena?). Rode 'git merge isaque_repo/producao', confira, faca o push duplo e rode de novo."
    }
    # O GitHub escreve no stderr ("Bypassed rule violations" do ruleset de producao) mesmo quando o push da certo; com
    # $ErrorActionPreference = "Stop" o PowerShell 5.1 tratava isso como erro e parava antes do deploy. Vale o codigo de saida.
    $baseProducao = (git rev-parse isaque_repo/producao).Trim()
    $ErrorActionPreference = "Continue"
    git push isaque_repo isaque:producao 2>&1 | ForEach-Object { "$_" }
    $codigoPush = $LASTEXITCODE
    $ErrorActionPreference = "Stop"
    if ($codigoPush -ne 0) { throw "Falha no push para producao." }
}
$commit = (git rev-parse --short isaque).Trim()
$inicio = (Get-Date).ToUniversalTime()

$arq = Join-Path $raiz ".credenciais/dokploy-painel.md"
if (-not (Test-Path $arq)) { throw "Arquivo local '$arq' nao encontrado (credenciais do Dokploy)." }
$txt = Get-Content $arq -Raw -Encoding UTF8
$email = [regex]::Match($txt, '\*\*E-mail / Usu[^|]*\|\s*`([^`]+)`').Groups[1].Value
$senha = [regex]::Match($txt, '\*\*Senha\*\*\s*\|\s*`([^`]+)`').Groups[1].Value
if (-not $email -or -not $senha) { throw "Nao achei e-mail/senha do painel em '$arq'." }

$sessao = New-Object Microsoft.PowerShell.Commands.WebRequestSession
Invoke-RestMethod -Method Post -Uri "$painel/auth/sign-in/email" -WebSession $sessao -ContentType "application/json" `
    -Body (@{ email = $email; password = $senha } | ConvertTo-Json) -TimeoutSec 60 | Out-Null
Remove-Variable senha

$apps = @{}
foreach ($p in (Invoke-RestMethod -Uri "$painel/project.all" -WebSession $sessao -TimeoutSec 60)) {
    foreach ($env in $p.environments) { foreach ($a in $env.applications) { $apps[$a.name] = $a.applicationId } }
}
$alvos = if ($Apenas -eq "Ambos") { @("Backend", "Frontend") } else { @($Apenas) }
if (-not $SemPush -and -not $DeployDireto) {
    # Mesma regra do CI: so espera o deploy do que mudou neste push (o CI pode levar mais, se um deploy anterior falhou)
    $mudou = @(git diff --name-only $baseProducao isaque)
    $alvos = @($alvos | Where-Object {
        ($_ -eq "Backend" -and ($mudou -match '^server/api/')) -or ($_ -eq "Frontend" -and ($mudou -match '^server/dashboard/'))
    })
    if ($alvos.Count -eq 0) {
        Write-Host "Nada em server/api nem server/dashboard: o CI roda os testes e nao faz deploy no Dokploy."
        return
    }
    Write-Host "O CI vai fazer o deploy de: $($alvos -join ', ')"
}

function Get-UltimoDeploy($id) {
    # O painel do Dokploy as vezes responde 502/timeout com a VM ocupada pelo build: tenta de novo antes de desistir
    for ($t = 1; $t -le 6; $t++) {
        try {
            $app = Invoke-RestMethod -Uri "$painel/application.one?applicationId=$id" -WebSession $sessao -TimeoutSec 60
            return ($app.deployments | Sort-Object createdAt | Select-Object -Last 1)
        } catch {
            if ($t -eq 6) { throw }
            Start-Sleep -Seconds 20
        }
    }
}

foreach ($nome in $alvos) {
    if (-not $apps.ContainsKey($nome)) { throw "Application '$nome' nao encontrado no Dokploy." }
    $antes = (Get-UltimoDeploy $apps[$nome]).createdAt
    if ($DeployDireto -or $SemPush) {
        Invoke-RestMethod -Method Post -Uri "$painel/application.deploy" -WebSession $sessao -ContentType "application/json" `
            -Body (@{ applicationId = $apps[$nome] } | ConvertTo-Json) -TimeoutSec 60 | Out-Null
        Write-Host "Deploy de $nome disparado ($commit)."
    } else {
        # O deploy vem do GitHub Actions (CI ~3 min + Backend antes do Frontend): so vale deploy criado depois do push
        $antes = $inicio.ToString("yyyy-MM-ddTHH:mm:ss")
        Write-Host "Esperando o deploy automatico de $nome (CI e job Deploy no Dokploy; acompanhe com 'gh run list -R isaqueschaffer/backup-automation -b producao')..."
    }
    if ($SemEsperar) { continue }
    # Um de cada vez: o build do Railpack pesa na VM e dois juntos ja travaram a fila (24/11/2026)
    $fim = (Get-Date).AddMinutes($LimiteMin)
    do {
        Start-Sleep -Seconds 30
        $d = Get-UltimoDeploy $apps[$nome]
        $novo = if ($DeployDireto -or $SemPush) { $d.createdAt -ne $antes } else { [string]$d.createdAt -gt $antes }
    } while (((-not $novo) -or ($d.status -eq "running")) -and (Get-Date) -lt $fim)
    if (-not $novo) {
        throw "Nenhum deploy novo de $nome em $LimiteMin min. Veja o CI/Deploy em 'gh run list -R isaqueschaffer/backup-automation' (CI vermelho = nada vai ao ar) ou use -DeployDireto."
    }
    Write-Host "  $nome -> $($d.status)"
    if ($d.status -ne "done") {
        throw "Deploy de $nome terminou como '$($d.status)'. Log na VM: /etc/dokploy/logs/<appName>/ (ver CLAUDE.md)."
    }
}
Write-Host "Producao atualizada com $commit."
