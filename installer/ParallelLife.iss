; Per-user Windows installer. Build: python installer\build.py build\stage, then
; ISCC /DVersion=x.y.z /DStage=<absolute staging folder> installer\ParallelLife.iss
#ifndef Version
  #error Version is required
#endif
#ifndef Stage
  #error Stage is required
#endif

[Setup]
AppId=Bl0ck154.ParallelLife
AppName=ParallelLife
AppVersion={#Version}
AppVerName=ParallelLife {#Version}
AppPublisher=Bl0ck154
AppPublisherURL=https://github.com/Bl0ck154/ParallelLife
VersionInfoVersion={#Version}
DefaultDirName={localappdata}\Programs\ParallelLife
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
DisableWelcomePage=yes
DisableDirPage=yes
DisableProgramGroupPage=yes
DisableReadyPage=yes
CloseApplications=no
WizardStyle=modern
ShowLanguageDialog=no
SetupIconFile=..\assets\ParallelLife.ico
UninstallDisplayIcon={app}\assets\ParallelLife.ico
Compression=lzma2/ultra64
SolidCompression=yes
OutputBaseFilename=ParallelLife-Setup

[Languages]
Name: "en"; MessagesFile: "compiler:Default.isl"
Name: "uk"; MessagesFile: "compiler:Languages\Ukrainian.isl"

[CustomMessages]
en.InUse=ParallelLife is open or is creating a wallpaper. Close it, wait for the wallpaper to finish and try again.
uk.InUse=ParallelLife відкрито або створює шпалери. Закрийте програму, дочекайтеся завершення і спробуйте ще раз.
en.SourceCopy=ParallelLife is already installed here from its source code and updates itself. Nothing was changed.
uk.SourceCopy=Тут уже встановлено ParallelLife з вихідного коду, і він оновлюється сам. Нічого не змінено.
en.PersonalData=This folder holds ParallelLife photos and settings. Choose another folder. Nothing was changed.
uk.PersonalData=У цій папці лежать фото й налаштування ParallelLife. Виберіть іншу. Нічого не змінено.
en.UninstallBusy=ParallelLife could not be removed yet. Close it, wait for the wallpaper to finish and try again.
uk.UninstallBusy=Поки не вдалося видалити ParallelLife. Закрийте програму, дочекайтеся завершення створення шпалер і спробуйте ще раз.

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"

[InstallDelete]
; Modules and packages removed in a newer version must not linger.
Type: filesandordirs; Name: "{app}\parallellife"
Type: filesandordirs; Name: "{app}\.dependencies"

[Files]
Source: "{#Stage}\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{autoprograms}\ParallelLife"; Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\StartPython.pyw"""; WorkingDir: "{app}"; IconFilename: "{app}\assets\ParallelLife.ico"; AppUserModelID: "Bl0ck154.ParallelLife"
Name: "{autodesktop}\ParallelLife"; Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\StartPython.pyw"""; WorkingDir: "{app}"; IconFilename: "{app}\assets\ParallelLife.ico"; AppUserModelID: "Bl0ck154.ParallelLife"; Tasks: desktopicon; Check: not IsUpdate

[Run]
Filename: "{app}\python\python.exe"; Parameters: "-m parallellife setup --glamour on"; WorkingDir: "{app}"; Flags: runhidden; Check: Glamour
Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\StartPython.pyw"""; WorkingDir: "{app}"; Description: "{cm:LaunchProgram,ParallelLife}"; Flags: postinstall nowait skipifsilent

[UninstallDelete]
; Application files only. Photos, wallpapers and settings live in another folder and are kept.
Type: filesandordirs; Name: "{app}\python"
Type: filesandordirs; Name: "{app}\parallellife"
Type: filesandordirs; Name: "{app}\.dependencies"
Type: filesandordirs; Name: "{app}\.update"
Type: files; Name: "{app}\.updates-off"
Type: files; Name: "{app}\.parallellife-ui.lock"
Type: dirifempty; Name: "{app}"

[Code]
var
  Installing: THandle;

function CreateMutexW(Attributes: Cardinal; Owner: Cardinal; Name: String): THandle;
  external 'CreateMutexW@kernel32.dll stdcall';
function CloseHandle(Handle: THandle): Cardinal;
  external 'CloseHandle@kernel32.dll stdcall';

function IsUpdate: Boolean;
begin
  Result := ExpandConstant('{param:UPDATE|0}') = '1';
end;

function Glamour: Boolean;
begin
  Result := ExpandConstant('{param:GLAMOUR|0}') = '1';
end;

{ Windows refuses write access to an executable while it is running. }
function Running(const Path: String): Boolean;
var
  Stream: TFileStream;
begin
  Result := False;
  if not FileExists(Path) then
    Exit;
  try
    Stream := TFileStream.Create(Path, fmOpenReadWrite);
    Stream.Free;
  except
    Result := True;
  end;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Attempts: Integer;
begin
  Result := '';
  if DirExists(ExpandConstant('{app}\.git')) then
  begin
    Result := CustomMessage('SourceCopy');
    Exit;
  end;
  { Never clean a folder that holds personal data, whatever /DIR says. }
  if FileExists(ExpandConstant('{app}\parallellife\settings.json')) or
     FileExists(ExpandConstant('{app}\parallellife\history.json')) or
     DirExists(ExpandConstant('{app}\parallellife\references')) then
  begin
    Result := CustomMessage('PersonalData');
    Exit;
  end;
  { From here on a newly started ParallelLife exits at once instead of meeting half-replaced files. }
  if Installing = 0 then
    Installing := CreateMutexW(0, 0, 'Local\ParallelLife-Installing');
  Attempts := 0;
  while Running(ExpandConstant('{app}\python\pythonw.exe')) or Running(ExpandConstant('{app}\python\python.exe')) do
  begin
    Attempts := Attempts + 1;
    { An update is started by the application itself, which needs a moment to exit. }
    if (not IsUpdate) or (Attempts > 120) then
    begin
      Result := CustomMessage('InUse');
      Exit;
    end;
    Sleep(500);
  end;
end;

{ Reopen after an update from the open window, also when that update could not be installed. }
procedure DeinitializeSetup;
var
  Code: Integer;
begin
  if Installing <> 0 then
    CloseHandle(Installing);
  if ExpandConstant('{param:REOPEN|0}') = '1' then
    Exec(ExpandConstant('{param:DIR}\python\pythonw.exe'), '"' + ExpandConstant('{param:DIR}\StartPython.pyw') + '"',
      ExpandConstant('{param:DIR}'), SW_SHOWNORMAL, ewNoWait, Code);
end;

{ After the user confirms: the application's own script refuses while it is busy and removes only this copy's task. }
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  Code: Integer;
begin
  if CurUninstallStep <> usAppMutexCheck then
    Exit;
  if not Exec(ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe'),
    '-NoProfile -NonInteractive -ExecutionPolicy RemoteSigned -File "' + ExpandConstant('{app}\Uninstall.ps1') + '"',
    ExpandConstant('{tmp}'), SW_HIDE, ewWaitUntilTerminated, Code) or (Code <> 0) then
  begin
    SuppressibleMsgBox(CustomMessage('UninstallBusy'), mbError, MB_OK, IDOK);
    Abort;
  end;
end;
