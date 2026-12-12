; Inno Setup: builds dist/termy-<version>-setup.exe from the folder dist/termy. See README.md, "Windows program".
; The program is installed as a folder, so nothing is unpacked at the start (ADR-030).

#define Version ReadIni(SourcePath + "..\pyproject.toml", "project", "version", "")
#if Version == ""
  #error The version is missing in pyproject.toml
#endif

[Setup]
; Never change the AppId: it is how an update finds the installed version.
AppId={{6E0B7B0C-3C53-4C5E-9D5B-8B0F6B1C7A52}
AppName=termy
AppVersion={#Version}
AppVerName=termy {#Version}
AppPublisher=0xemgy
AppPublisherURL=https://github.com/0xemgy/termy
; For the current user, without administrator rights: {autopf} is %LOCALAPPDATA%\Programs.
; Settings and projects are elsewhere, in %LOCALAPPDATA%\termy, and are never touched.
PrivilegesRequired=lowest
DefaultDirName={autopf}\termy
DisableProgramGroupPage=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
ChangesAssociations=yes
UninstallDisplayIcon={app}\termy.exe
OutputDir=..\dist
OutputBaseFilename=termy-{#Version}-setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern

[Languages]
Name: "en"; MessagesFile: "compiler:Default.isl"
Name: "de"; MessagesFile: "compiler:Languages\German.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; Flags: unchecked
Name: "associate"; Description: "{cm:AssocFileExtension,termy,.termy}"; Flags: unchecked

[InstallDelete]
; Libraries of an older version must not stay next to the new ones.
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "..\dist\termy\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{autoprograms}\termy"; Filename: "{app}\termy.exe"
Name: "{autodesktop}\termy"; Filename: "{app}\termy.exe"; Tasks: desktopicon

[Registry]
; Uninstalling goes from the last entry to the first, so the subkey is gone before its parent.
Root: HKA; Subkey: "Software\Classes\.termy"; ValueType: string; ValueData: "termy.project"; Flags: uninsdeletevalue uninsdeletekeyifempty; Tasks: associate
Root: HKA; Subkey: "Software\Classes\.termy\OpenWithProgids"; ValueType: string; ValueName: "termy.project"; ValueData: ""; Flags: uninsdeletevalue uninsdeletekeyifempty; Tasks: associate
Root: HKA; Subkey: "Software\Classes\termy.project"; ValueType: string; ValueData: "termy project"; Flags: uninsdeletekey; Tasks: associate
Root: HKA; Subkey: "Software\Classes\termy.project\DefaultIcon"; ValueType: string; ValueData: "{app}\termy.exe,0"; Tasks: associate
Root: HKA; Subkey: "Software\Classes\termy.project\shell\open\command"; ValueType: string; ValueData: """{app}\termy.exe"" ""%1"""; Tasks: associate

[Run]
Filename: "{app}\termy.exe"; Description: "{cm:LaunchProgram,termy}"; Flags: nowait postinstall skipifsilent
