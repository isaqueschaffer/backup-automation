# Agente no Windows 7 / Windows Server 2008 R2

Desde a 1.1.95 (11/12/2026) o agente tem um build próprio para o Windows 7 e o Server 2008 R2. O Python oficial
3.9+ não roda nesses sistemas, então o build comum (Windows 8 em diante) não abre lá. Exemplo: em 10/12/2026 o CFTV 1
do Cliente Teste recebeu a 1.1.94 comum pela atualização automática e ficou offline.

## Antes de instalar, na máquina com Windows 7

Instale as atualizações abaixo (catálogo da Microsoft, versão x64) e reinicie:

- **KB2533623** ou **KB3063858**: dão ao Windows 7 a função `AddDllDirectory`. Sem elas o agente fecha com "não foi
  possível encontrar o procedimento especificado".
- **KB2999226**: Universal C Runtime (UCRT).

Para conferir, rode no cmd: `wmic qfe get hotfixid | findstr "KB2533623 KB3063858 KB2999226"`.

## Instalar

Rode o `TrilanAgentSetup-win7.exe` da release como administrador. Ele vem na release de cada versão em
https://github.com/isaqueschaffer/backup-automation/releases. Se a máquina não abrir o GitHub, baixe o arquivo em
outro computador e copie.

Para trocar os executáveis à mão, sem o instalador, abra o cmd como administrador:

```
cd "C:\Program Files (x86)\Trilan NVR Backup Agent"
sc stop TrilanAgentNVR
taskkill /f /im TrilanAgentTray.exe
copy /y <pasta>\TrilanAgentService-win7.exe TrilanAgentService.exe
copy /y <pasta>\TrilanAgentTray-win7.exe TrilanAgentTray.exe
sc start TrilanAgentNVR
```

## Atualização automática

O agente informa a plataforma `windows7` e recebe só versões cadastradas com o build do Windows 7 (`url_service_win7`).
Versão sem esse build não é oferecida: a máquina fica na versão que tem.

Os builds de teste anteriores à 1.1.95 se apresentam como `windows` e receberiam o executável comum. Por isso precisam
ser trocados à mão pela 1.1.95 do Windows 7, uma única vez.

## Gerar o build (quem publica a versão)

Na máquina de build, depois do build comum:

```powershell
cd agent
./build.ps1 -Win7                                                # dist\TrilanAgentService-win7.exe e dist\TrilanAgentTray-win7.exe
& "$env:LOCALAPPDATA\Programs\Inno Setup 7\ISCC.exe" /DWin7 installer.iss   # dist\TrilanAgentSetup-win7.exe
```

O `build.ps1 -Win7` faz o seguinte:

- Na primeira vez, baixa o Python 3.14 do projeto PythonVista (adang1345) em versão fixa, confere o SHA-256 e cria o
  `venv-win7`.
- Fixa `cryptography==42.0.8` e `bcrypt==4.1.2`. As versões seguintes, feitas em Rust, usam funções do Windows 8.
- Roda os testes com o Python do Windows 7.
- No fim, o `checar_win7.py` confere que nenhum binário importa função que só existe do Windows 8 em diante. Se achar
  alguma, o build para.

Publique os três arquivos `-win7` na mesma release e cadastre com
`publish_version.ps1 ... -UrlServiceWin7 <url> -UrlTrayWin7 <url>`.

## O que ainda não funciona no Windows 7

O inventário de hardware, o SMART e os eventos de disco usam comandos do PowerShell que o Windows 7 (PowerShell 2.0)
não tem. O agente registra aviso e segue sem esses dados.
