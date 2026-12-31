[Setup]
AppId=Shijindu.Windows
AppName=Shijindu
AppVersion=3.0.0-beta.1
AppPublisher=JJJbin
AppPublisherURL=https://github.com/JJJbin/shijindu
DefaultDirName={localappdata}\Programs\Shijindu
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
DisableProgramGroupPage=yes
DisableDirPage=yes
UninstallDisplayIcon={app}\Shijindu.exe
OutputDir=..\dist
OutputBaseFilename=Shijindu-3.0.0-beta.1-windows-x64
WizardStyle=modern
SetupIconFile=Shijindu.ico
Compression=lzma2
SolidCompression=yes
CloseApplications=yes
RestartApplications=no

[Files]
Source: "..\.local\win\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "GUIDE.md"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{userprograms}\拾进度"; Filename: "{app}\Shijindu.exe"
Name: "{userdesktop}\拾进度"; Filename: "{app}\Shijindu.exe"; Tasks: desktopicon

[Tasks]
Name: "desktopicon"; Description: "创建桌面快捷方式"; Flags: unchecked

[Run]
Filename: "{app}\Shijindu.exe"; Description: "打开拾进度"; Flags: nowait postinstall skipifsilent

[Code]
procedure CurUninstallStepChanged(Step: TUninstallStep);
var
  Current: String;
begin
  if (Step = usUninstall) and RegQueryStringValue(HKCU,'Software\Microsoft\Windows\CurrentVersion\Run','Shijindu',Current) then
    if Current = ExpandConstant('"{app}\Shijindu.exe"') then
      RegDeleteValue(HKCU,'Software\Microsoft\Windows\CurrentVersion\Run','Shijindu');
end;
