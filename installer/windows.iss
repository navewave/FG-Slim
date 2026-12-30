; The Windows installer. Built by tools/build_release.py, which sets Version, Files and Out.
; It installs for the current user only, so FG-Slim can update itself and needs no admin rights.

[Setup]
AppId={{8B7E1C52-3F0D-4B6A-9C3E-5D2A7F1E6B94}
AppName=FG-Slim
AppVersion={#Version}
AppVerName=FG-Slim
AppPublisherURL=https://github.com/navewave/FG-Slim
VersionInfoVersion={#Version}
DefaultDirName={localappdata}\Programs\FG-Slim
DisableDirPage=no
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
MinVersion=10.0
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
SetupIconFile=logo.ico
UninstallDisplayIcon={app}\FG-Slim.exe
WizardStyle=modern
Compression=lzma2/max
SolidCompression=yes
CloseApplications=yes
; FG-Slim would inherit this when opened from the last page, and Windows would then block the
; links to safety copies on another drive (error 448).
RedirectionGuard=no
RestartApplications=no
OutputDir={#Out}
OutputBaseFilename=FG-Slim-Windows-Installer

[Tasks]
Name: desktopicon; Description: "Create a desktop shortcut"; Flags: unchecked

[InstallDelete]
; Files of an older version. The tools folder can hold files that were added by hand.
Type: filesandordirs; Name: "{app}\fg_slim"
Type: filesandordirs; Name: "{app}\python"

[Files]
Source: "{#Files}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{userprograms}\FG-Slim"; Filename: "{app}\FG-Slim.exe"
Name: "{userdesktop}\FG-Slim"; Filename: "{app}\FG-Slim.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\FG-Slim.exe"; Description: "Open FG-Slim"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; What updates have added since. Settings and trim records in {localappdata}\FG-Slim stay.
Type: filesandordirs; Name: "{app}\fg_slim"
Type: filesandordirs; Name: "{app}\python"
Type: filesandordirs; Name: "{app}\stub"
Type: filesandordirs; Name: "{app}\tools"
Type: filesandordirs; Name: "{app}\licenses"
Type: filesandordirs; Name: "{app}\.update"
