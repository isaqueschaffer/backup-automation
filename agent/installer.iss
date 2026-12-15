; Trilan NVR Backup Agent - Installer Script
; Windows 7 / Server 2008 R2: ISCC.exe /DWin7 installer.iss (usa os executaveis -win7 do build.ps1 -Win7 e gera
; TrilanAgentSetup-win7.exe). Sem /DWin7, o instalador comum (Windows 8 em diante).
#ifdef Win7
  #define Sufixo "-win7"
#else
  #define Sufixo ""
#endif

[Setup]
AppName=Trilan NVR Backup Agent
AppVersion=1.1.100
DefaultDirName={pf}\Trilan NVR Backup Agent
DefaultGroupName=Trilan NVR
OutputBaseFilename=TrilanAgentSetup{#Sufixo}
Compression=lzma
SolidCompression=yes
PrivilegesRequired=admin
OutputDir=dist

[Files]
Source: "dist\TrilanAgentService{#Sufixo}.exe"; DestDir: "{app}"; DestName: "TrilanAgentService.exe"; Flags: ignoreversion
Source: "dist\TrilanAgentTray{#Sufixo}.exe"; DestDir: "{app}"; DestName: "TrilanAgentTray.exe"; Flags: ignoreversion

[Dirs]
; Utilitario da controladora RAID (perccli64.exe / MegaCli64.exe), copiado pelo tecnico: o agente le o estado do RAID
Name: "{app}\ferramentas"

[Icons]
Name: "{group}\Trilan Agent Tray"; Filename: "{app}\TrilanAgentTray.exe"
Name: "{commonstartup}\Trilan Agent Tray"; Filename: "{app}\TrilanAgentTray.exe"

[Run]
; pywin32 usa getopt: as opcoes (--startup) precisam vir ANTES da acao, senao sao ignoradas.
; "remove" antes do "install" recria o servico mesmo em reinstalacao/mudanca de pasta (erro ignorado se nao existir).
; "delayed-auto" evita o timeout de 30s do SCM (Erro 1053) enquanto o PyInstaller --onefile descompacta no boot.
Filename: "{app}\TrilanAgentService.exe"; Parameters: "remove"; Flags: runhidden
Filename: "{app}\TrilanAgentService.exe"; Parameters: "--startup=delayed install"; Flags: runhidden
Filename: "sc.exe"; Parameters: "config TrilanAgentNVR start= delayed-auto"; Flags: runhidden
Filename: "sc.exe"; Parameters: "failure TrilanAgentNVR reset= 86400 actions= restart/5000/restart/10000/restart/30000"; Flags: runhidden
Filename: "sc.exe"; Parameters: "failureflag TrilanAgentNVR 1"; Flags: runhidden
Filename: "{app}\TrilanAgentService.exe"; Parameters: "start"; Flags: runhidden
Filename: "netsh"; Parameters: "advfirewall firewall add rule name=""Trilan Agent Tray FTP"" dir=in action=allow program=""{app}\TrilanAgentTray.exe"" enable=yes protocol=TCP localport=21"; Flags: runhidden
Filename: "netsh"; Parameters: "advfirewall firewall add rule name=""Trilan Agent Service FTP"" dir=in action=allow program=""{app}\TrilanAgentService.exe"" enable=yes protocol=TCP localport=21"; Flags: runhidden
Filename: "{app}\TrilanAgentTray.exe"; Flags: nowait postinstall; Description: "Iniciar o Trilan Agent Tray agora"

[UninstallDelete]
Type: files; Name: "{app}\vigia.ps1"
Type: files; Name: "{app}\vigia_tarefa.xml"

[UninstallRun]
; antes de parar o servico, senao a tarefa de vigia o religaria durante a desinstalacao
Filename: "schtasks.exe"; Parameters: "/Delete /TN TrilanAgentVigia /F"; Flags: runhidden
Filename: "{app}\TrilanAgentService.exe"; Parameters: "stop"; Flags: runhidden
Filename: "{app}\TrilanAgentService.exe"; Parameters: "remove"; Flags: runhidden
Filename: "taskkill"; Parameters: "/f /im TrilanAgentTray.exe"; Flags: runhidden
Filename: "netsh"; Parameters: "advfirewall firewall delete rule name=""Trilan Agent Tray FTP"""; Flags: runhidden
Filename: "netsh"; Parameters: "advfirewall firewall delete rule name=""Trilan Agent Service FTP"""; Flags: runhidden

[Code]
var
  ConfigPage: TInputQueryWizardPage;

procedure InitializeWizard;
begin
  ConfigPage := CreateInputQueryPage(wpSelectDir,
    'Configuracao do Agente Trilan',
    'Insira os dados de conexao com o servidor na nuvem.',
    'Esses dados serao salvos no arquivo agent.conf.');

  ConfigPage.Add('URL do Servidor:', False);
  ConfigPage.Add('Client ID:', False);
  ConfigPage.Add('API Key:', False);

  ConfigPage.Values[0] := 'https://server.suportetrilan.com.br';
  ConfigPage.Values[1] := '';
  ConfigPage.Values[2] := '';
end;

function NextButtonClick(CurPageID: Integer): Boolean;
begin
  Result := True;
  if CurPageID = ConfigPage.ID then
  begin
    if Trim(ConfigPage.Values[0]) = '' then
    begin
      MsgBox('Por favor, informe a URL do Servidor.', mbError, MB_OK);
      Result := False;
      Exit;
    end;
    if Trim(ConfigPage.Values[1]) = '' then
    begin
      MsgBox('Por favor, informe o Client ID do cliente.', mbError, MB_OK);
      Result := False;
      Exit;
    end;
    if Trim(ConfigPage.Values[2]) = '' then
    begin
      MsgBox('Por favor, informe a API Key.', mbError, MB_OK);
      Result := False;
      Exit;
    end;
  end;
end;

// Reinstalacao/atualizacao: para o servico e fecha a bandeja antes de copiar os arquivos
// (executavel em uso nao pode ser substituido).
function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  ResultCode: Integer;
begin
  // Sem a tarefa de vigia durante a copia (o servico a recria ao iniciar)
  Exec(ExpandConstant('{sys}\schtasks.exe'), '/Delete /TN TrilanAgentVigia /F', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  Exec(ExpandConstant('{sys}\sc.exe'), 'stop TrilanAgentNVR', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  Exec(ExpandConstant('{sys}\taskkill.exe'), '/f /im TrilanAgentTray.exe', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  Sleep(5000);
  Exec(ExpandConstant('{sys}\taskkill.exe'), '/f /im TrilanAgentService.exe', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  Result := '';
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  ConfigFile: String;
  FileContent: String;
  FileHandle: Integer;
begin
  if CurStep = ssPostInstall then
  begin
    ConfigFile := ExpandConstant('{app}\agent.conf');

    // Constroi o conteudo do arquivo
    FileContent :=
      '[server]' + #13#10 +
      'url = ' + Trim(ConfigPage.Values[0]) + #13#10 +
      '' + #13#10 +
      '[auth]' + #13#10 +
      'client_id = ' + Trim(ConfigPage.Values[1]) + #13#10 +
      'api_key = ' + Trim(ConfigPage.Values[2]) + #13#10;

    // Salva o arquivo
    if not SaveStringToFile(ConfigFile, FileContent, False) then
    begin
      MsgBox('ERRO: Nao foi possivel criar o arquivo agent.conf em:' + #13#10 +
             ConfigFile + #13#10#13#10 +
             'Verifique as permissoes da pasta de instalacao.',
             mbError, MB_OK);
    end;
  end;
end;
