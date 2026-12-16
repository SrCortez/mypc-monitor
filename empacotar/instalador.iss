; Instalador do MyPC Monitor (Inno Setup 6). Compilar por empacotar\construir.ps1,
; que passa Versao, Programa (saida do PyInstaller), Lhm (LHM extraido) e Saida.

#define Nome "MyPC Monitor"
#define Exe "MyPC Monitor.exe"

[Setup]
; /DTeste: variante para conferir arquivos numa pasta qualquer, sem tarefas, atalhos nem administrador
#ifdef Teste
AppId=MyPCMonitorTesteDoInstalador
PrivilegesRequired=lowest
#else
AppId={{6F1C2E0B-9A55-4E1E-9C0A-3B7D2F4E8A11}
PrivilegesRequired=admin
#endif
AppName={#Nome}
AppVersion={#Versao}
AppVerName={#Nome} {#Versao}
AppPublisher=SrCortez
AppPublisherURL=https://mypcmonitor.pages.dev
AppSupportURL=https://github.com/SrCortez/mypc-monitor/issues
AppUpdatesURL=https://github.com/SrCortez/mypc-monitor/releases
VersionInfoVersion={#Versao}
DefaultDirName={autopf}\{#Nome}
DisableProgramGroupPage=yes
DisableDirPage=auto
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
WizardStyle=modern
SetupIconFile=..\mypc_monitor\gui\icone.ico
UninstallDisplayIcon={app}\{#Exe}
UninstallDisplayName={#Nome}
Compression=lzma2/max
SolidCompression=yes
OutputDir={#Saida}
OutputBaseFilename=MyPC-Monitor-Setup-{#Versao}
CloseApplications=yes
RestartApplications=no

[Languages]
Name: "en"; MessagesFile: "compiler:Default.isl"
Name: "ptbr"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"

[CustomMessages]
en.Configurando=Creating the scheduled tasks...
ptbr.Configurando=Criando as tarefas agendadas...
en.Abrir=Open MyPC Monitor
ptbr.Abrir=Abrir o MyPC Monitor
en.SetupFalhou=The files were installed, but Windows did not create all the scheduled tasks. Details are in %1. You can try again by running "MyPC Monitor.exe" setup as administrator.
ptbr.SetupFalhou=Os arquivos foram instalados, mas o Windows não criou todas as tarefas agendadas. Os detalhes estão em %1. Dá para tentar de novo rodando "MyPC Monitor.exe" setup como administrador.
en.OutraInstalacao=This PC already has MyPC Monitor scheduled tasks that point to another installation (for example, one run from the source code).%n%nIf you continue, those tasks will point to this installation instead, and it will use its own data folder.%n%nContinue?
ptbr.OutraInstalacao=Este PC já tem tarefas agendadas do MyPC Monitor apontando para outra instalação (por exemplo, uma feita pelo código-fonte).%n%nSe você continuar, essas tarefas passam a apontar para esta instalação, que usa a própria pasta de dados.%n%nContinuar?
en.Cancelado=Installation cancelled. Nothing was changed.
ptbr.Cancelado=Instalação cancelada. Nada foi alterado.

#ifndef Teste
[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

#endif

[Files]
Source: "{#Programa}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#Lhm}\*"; DestDir: "{app}\LibreHardwareMonitor"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "THIRD-PARTY-NOTICES.txt"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\LICENSE"; DestDir: "{app}"; DestName: "LICENSE.txt"; Flags: ignoreversion

[InstallDelete]
; atualizacao: bibliotecas da versao anterior nao podem sobrar misturadas
Type: filesandordirs; Name: "{app}\_internal"

#ifndef Teste
[Icons]
Name: "{autoprograms}\{#Nome}"; Filename: "{app}\{#Exe}"; Parameters: "interface"; AppUserModelID: "SrCortez.MyPCMonitor"
Name: "{autodesktop}\{#Nome}"; Filename: "{app}\{#Exe}"; Parameters: "interface"; AppUserModelID: "SrCortez.MyPCMonitor"; Tasks: desktopicon

[Run]
Filename: "{app}\{#Exe}"; Parameters: "interface"; Description: "{cm:Abrir}"; Flags: nowait postinstall skipifsilent runasoriginaluser

[UninstallRun]
Filename: "{app}\{#Exe}"; Parameters: "desinstalar"; Flags: runhidden waituntilterminated; RunOnceId: "tarefas"
Filename: "{sys}\WindowsPowerShell\v1.0\powershell.exe"; Parameters: "-NoProfile -NonInteractive -Command ""Get-Process | Where-Object {{ $_.Path -like '{app}\*' } | Stop-Process -Force; Start-Sleep -Seconds 1"""; Flags: runhidden waituntilterminated; RunOnceId: "processos"

#endif

[UninstallDelete]
; o LHM grava a propria configuracao ao lado do .exe
Type: filesandordirs; Name: "{app}\LibreHardwareMonitor"

#ifndef Teste
[Code]
function PowerShell(Comando: String): Integer;
var
  Codigo: Integer;
begin
  if not Exec(ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe'),
     '-NoProfile -NonInteractive -Command "' + Comando + '"', '', SW_HIDE,
     ewWaitUntilTerminated, Codigo) then
    Codigo := -1;
  Result := Codigo;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  App: String;
  Codigo: Integer;
begin
  Result := '';
  App := ExpandConstant('{app}');
  StringChangeEx(App, '''', '''''', True);
  Codigo := PowerShell('$t = Get-ScheduledTask -TaskName ''MyPC Monitor - Coletor'' -ErrorAction SilentlyContinue;'
    + ' if ($t -and -not ($t.Actions | Where-Object { $_.Execute -like ''*' + App + '\*'' })) { exit 3 }; exit 0');
  if Codigo = 3 then
  begin
    if SuppressibleMsgBox(CustomMessage('OutraInstalacao'), mbConfirmation, MB_YESNO or MB_DEFBUTTON2, IDNO) <> IDYES then
    begin
      Result := CustomMessage('Cancelado');
      exit;
    end;
  end;
  { para o que estiver rodando desta instalacao (ou das tarefas), para os arquivos poderem ser trocados }
  PowerShell('foreach ($n in ''MyPC Monitor - Coletor'',''MyPC Monitor - Overlay'',''MyPC Monitor - LibreHardwareMonitor'')'
    + ' { Stop-ScheduledTask -TaskName $n -ErrorAction SilentlyContinue };'
    + ' Get-Process | Where-Object { $_.Path -like ''' + App + '\*'' } | Stop-Process -Force; Start-Sleep -Seconds 1');
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  Codigo: Integer;
begin
  if CurStep = ssPostInstall then
  begin
    WizardForm.StatusLabel.Caption := CustomMessage('Configurando');
    if not Exec(ExpandConstant('{app}\{#Exe}'), 'setup', '', SW_HIDE, ewWaitUntilTerminated, Codigo) then
      Codigo := -1;
    if Codigo <> 0 then
      SuppressibleMsgBox(FmtMessage(CustomMessage('SetupFalhou'), [ExpandConstant('{localappdata}\mypc-monitor\setup.log')]), mbError, MB_OK, IDOK);
    { liga ja, sem esperar o proximo logon }
    PowerShell('foreach ($n in ''MyPC Monitor - LibreHardwareMonitor'',''MyPC Monitor - Coletor'')'
      + ' { Start-ScheduledTask -TaskName $n -ErrorAction SilentlyContinue }');
  end;
end;
#endif
