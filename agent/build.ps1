# Build do agente Windows (Service, Tray) e do pacote do agente Linux.
# Aborta na primeira falha (AGT-10, auditoria de 25/11/2026): versões divergentes, pip, testes, PyInstaller ou o pacote Linux.
# Salvo em UTF-8 COM BOM: o PowerShell 5.1 lê sem BOM como ANSI e quebra os acentos.
#
# -Win7 (desde 11/12/2026, 1.1.95): build separado para Windows 7 / Server 2008 R2. O Python oficial 3.9+ não roda
# no Windows 7; usa o Python 3.14 do projeto PythonVista (adang1345, mesmo autor do antigo PythonWin7), baixado
# numa versão fixa e conferido pelo SHA-256, em venv próprio (venv-win7). Gera dist\TrilanAgentService-win7.exe e
# dist\TrilanAgentTray-win7.exe (assets da release e cadastro com -UrlServiceWin7/-UrlTrayWin7 no
# publish_version.ps1). Rodar DEPOIS do build comum (o comum limpa a pasta build). Na máquina com Windows 7 o
# agente precisa das atualizações KB2533623 (ou KB3063858) e KB2999226 (UCRT): ver README_WIN7.md.
param([switch]$Win7)
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot

$Venv = if ($Win7) { 'venv-win7' } else { 'venv' }
$Python = ".\$Venv\Scripts\python.exe"
# Python do Windows 7: pacote NuGet do PythonVista (o python.exe fica em tools\, com a api-ms-win-core-path-l1-1-0.dll
# que o Windows 7 não tem e o PyInstaller leva junto). Trocar a versão = mudar URL e SHA-256 juntos.
$PythonWin7Url = 'https://github.com/adang1345/PythonVista/releases/download/v3.14.11/python.3.14.11.nupkg'
$PythonWin7Sha256 = '56629f5224059382a2163a7e62b10e4be415a0a44814c620360cf8883bfa89f5'
$PythonWin7Dir = Join-Path $PSScriptRoot '.python-win7'

function Invoke-Nativo {
    # Programas externos não respeitam $ErrorActionPreference: o que vale é o código de saída.
    # Durante a execução a preferência fica em Continue porque pip e PyInstaller escrevem avisos no stderr, e o
    # PowerShell 5.1 transforma isso em erro quando a saída está redirecionada.
    param([string]$Etapa, [string]$Exe, [string[]]$Argumentos)
    $anterior = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        & $Exe @Argumentos
        $codigo = $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $anterior
    }
    if ($codigo -ne 0) {
        throw "FALHOU: $Etapa (código de saída $codigo). Build abortado."
    }
}

Write-Host "Conferindo a versão nos três lugares..."
$updater = Get-Content -Raw -Encoding UTF8 'src\application\updater.py'
$iss = Get-Content -Raw -Encoding UTF8 'installer.iss'
$pacote = Get-Content -Raw -Encoding UTF8 '..\server\dashboard\package.json' | ConvertFrom-Json
$vUpdater = if ($updater -match 'CURRENT_VERSION\s*=\s*"([^"]+)"') { $Matches[1] } else { $null }
$vIss = if ($iss -match '(?m)^\s*AppVersion\s*=\s*(\S+)\s*$') { $Matches[1] } else { $null }
$vPainel = $pacote.version
if (-not $vUpdater -or -not $vIss -or -not $vPainel -or $vUpdater -ne $vIss -or $vUpdater -ne $vPainel) {
    throw ("Versões divergentes: updater.py (CURRENT_VERSION)='$vUpdater', installer.iss (AppVersion)='$vIss', " +
           "server/dashboard/package.json (version)='$vPainel'. Iguale as três antes do build.")
}
Write-Host "Versão $vUpdater (updater.py, installer.iss e package.json iguais)."

if (Test-Path $Python) {
    Write-Host "Ambiente virtual ($Venv) já existe; reaproveitando."
} elseif ($Win7) {
    $PythonWin7 = Join-Path $PythonWin7Dir 'tools\python.exe'
    if (-not (Test-Path $PythonWin7)) {
        Write-Host "Baixando o Python do Windows 7 (PythonVista)..."
        $pacote = Join-Path $env:TEMP 'python-win7.nupkg.zip'
        [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
        Invoke-WebRequest -Uri $PythonWin7Url -OutFile $pacote -UseBasicParsing
        $hash = (Get-FileHash $pacote -Algorithm SHA256).Hash.ToLower()
        if ($hash -ne $PythonWin7Sha256) {
            Remove-Item $pacote -Force
            throw "SHA-256 do Python do Windows 7 não confere (esperado $PythonWin7Sha256, recebido $hash). Build abortado."
        }
        if (Test-Path $PythonWin7Dir) { Remove-Item -Recurse -Force $PythonWin7Dir }
        Expand-Archive -Path $pacote -DestinationPath $PythonWin7Dir
        Remove-Item $pacote -Force
    }
    Write-Host "Criando ambiente virtual do Windows 7..."
    Invoke-Nativo 'criar o venv do Windows 7' $PythonWin7 @('-m', 'venv', $Venv)
} else {
    Write-Host "Criando ambiente virtual..."
    # Python fixo (o build atual usa o 3.14.8), não o que estiver no PATH
    Invoke-Nativo 'criar o venv (py -3.14)' 'py' @('-3.14', '-m', 'venv', 'venv')
}
$vPython = (& $Python -c "import sys; print('%d.%d' % sys.version_info[:2])").Trim()
if ($LASTEXITCODE -ne 0 -or $vPython -ne '3.14') {
    throw "O venv usa o Python '$vPython', e o build exige o 3.14. Apague a pasta $Venv e rode o build de novo."
}

Write-Host "Instalando dependências..."
Invoke-Nativo 'pip install -r requirements.txt' $Python @('-m', 'pip', 'install', '-r', 'requirements.txt')
Invoke-Nativo 'pip install pyinstaller/pywin32' $Python @('-m', 'pip', 'install', 'pyinstaller==6.22.3', 'pywin32==312')
if ($Win7) {
    # cryptography >= 43 e bcrypt >= 4.1.3 (Rust) importam funções do Windows 8 (WaitOnAddress, ProcessPrng) e não
    # abrem no Windows 7: ficam nas últimas versões sem isso. pefile = conferência dos binários no fim do build.
    Invoke-Nativo 'pip install (fixas do Windows 7)' $Python @('-m', 'pip', 'install', 'cryptography==42.0.8', 'bcrypt==4.1.2', 'pefile==2024.8.26')
}

Write-Host "Rodando a suíte de testes do agente..."
Invoke-Nativo 'testes do agente (unittest)' $Python @('-m', 'unittest', 'discover', '-s', 'tests')

$PyInstaller = ".\$Venv\Scripts\pyinstaller.exe"
# Windows 7: pastas próprias, para não misturar com o build comum
$Pastas = if ($Win7) { @('--distpath', 'dist-win7', '--workpath', 'build-win7', '--specpath', 'build-win7', '--paths', $PSScriptRoot) } else { @() }

Write-Host "Compilando serviço em background (service.exe)..."
# O serviço Windows no PyInstaller precisa ser Console (não windowed) para o pywin32 funcionar
Invoke-Nativo 'PyInstaller do TrilanAgentService' $PyInstaller (@(
    '--noconfirm', '--onefile',
    '--hidden-import', 'win32timezone',
    '--hidden-import', 'win32serviceutil',
    '--hidden-import', 'win32service',
    '--hidden-import', 'servicemanager',
    '--hidden-import', 'agent',
    '--hidden-import', 'src.application.updater',
    '--hidden-import', 'src.application.discos_fisicos',
    '--hidden-import', 'src.application.controladora_raid',
    '--hidden-import', 'src.application.smartctl_discos',
    '--hidden-import', 'src.application.eventos_windows',
    '--hidden-import', 'src.application.hardware',
    '--hidden-import', 'src.application.gpu_uso',
    '--hidden-import', 'src.application.backup_job',
    '--hidden-import', 'src.application.webhook_digifort',
    '--hidden-import', 'src.application.webhook_defense',
    '--hidden-import', 'src.olt.huawei_active',
    '--hidden-import', 'src.application.status_hikcentral',
    '--hidden-import', 'src.vms.hikcentral_api',
    '--hidden-import', 'src.application.status_pabx',
    '--hidden-import', 'src.pabx.issabel_status',
    '--hidden-import', 'psutil',
    '--hidden-import', 'GPUtil',
    '--collect-all', 'imageio_ffmpeg',
    '--collect-all', 'pysnmp',
    '--collect-all', 'pyasn1',
    '--name', 'TrilanAgentService',
    (Join-Path $PSScriptRoot 'service.py')
) + $Pastas)

Write-Host "Compilando aplicativo da bandeja (tray.exe)..."
Invoke-Nativo 'PyInstaller do TrilanAgentTray' $PyInstaller (@(
    '--noconfirm', '--onefile', '--windowed',
    '--collect-all', 'pystray',
    '--collect-all', 'PIL',
    '--hidden-import', 'pystray',
    '--hidden-import', 'pystray._win32',
    '--name', 'TrilanAgentTray',
    (Join-Path $PSScriptRoot 'tray.py')
) + $Pastas)

if ($Win7) {
    Write-Host "Conferindo que nenhum binário usa função que só existe do Windows 8 em diante..."
    Invoke-Nativo 'conferência do Windows 7 (checar_win7.py)' $Python @('checar_win7.py', 'build-win7', 'dist-win7')
    if (-not (Test-Path 'dist')) { New-Item -ItemType Directory 'dist' | Out-Null }
    Copy-Item 'dist-win7\TrilanAgentService.exe' 'dist\TrilanAgentService-win7.exe' -Force
    Copy-Item 'dist-win7\TrilanAgentTray.exe' 'dist\TrilanAgentTray-win7.exe' -Force
    Remove-Item -Recurse -Force 'build-win7', 'dist-win7'
    Write-Host "======================================"
    Write-Host "Build $vUpdater do Windows 7 concluído: dist\TrilanAgentService-win7.exe e dist\TrilanAgentTray-win7.exe"
    Write-Host "Instalador: ISCC.exe /DWin7 installer.iss (gera dist\TrilanAgentSetup-win7.exe)"
    Write-Host "======================================"
    return
}

Write-Host "Gerando o pacote de código do agente Linux (Mikrotik, OTA)..."
Invoke-Nativo 'pacote do agente Linux (pacote_linux.py)' $Python @('pacote_linux.py')

Write-Host "Limpando arquivos temporários..."
foreach ($item in @('build', 'TrilanAgentService.spec', 'TrilanAgentTray.spec')) {
    if (Test-Path $item) { Remove-Item -Recurse -Force $item }
}

Write-Host "======================================"
Write-Host "Build $vUpdater concluído! Executáveis na pasta 'dist'"
Write-Host "======================================"
