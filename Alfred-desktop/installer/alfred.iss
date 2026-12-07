; Installer di Alfred per Windows (Inno Setup 6.3 o successivo: https://jrsoftware.org/isdl.php).
; Prima: flutter build windows --release   (oppure .\build.ps1 -Installer, che fa tutto)
; Risultato: installer\Output\Alfred-Setup-<versione>.exe

#define AppName "Alfred"
#define AppVersion "1.0.0"
#define AppExe "alfred_desktop.exe"

[Setup]
AppId={{7E3B6C1A-4D2F-4F8B-9A61-2C5D8E0F1A73}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher=Alfred di famiglia
DefaultDirName={autopf}\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
OutputDir=Output
OutputBaseFilename=Alfred-Setup-{#AppVersion}
SetupIconFile=..\assets\app_icon.ico
UninstallDisplayIcon={app}\{#AppExe}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
; si installa anche senza diritti di amministratore (nella cartella dell'utente)
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog

[Languages]
Name: "italian"; MessagesFile: "compiler:Languages\Italian.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"
Name: "autostart"; Description: "Avvia Alfred all'accensione del PC"; GroupDescription: "Avvio"; Flags: unchecked

[Files]
Source: "..\build\windows\x64\runner\Release\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon
Name: "{userstartup}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: autostart

[Run]
Filename: "{app}\{#AppExe}"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall skipifsilent
