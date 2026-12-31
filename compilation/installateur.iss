; Inno Setup : iscc /DVERSION=1.0 compilation\installateur.iss
[Setup]
AppId={{6B1C6E0B-6D0F-4C0E-9C55-0F8B7A3E2D41}
AppName=Phylactère
AppVersion={#VERSION}
AppVerName=Phylactère {#VERSION}
AppPublisher=Laurent Laget
AppPublisherURL=https://github.com/Quickslator/phylactere
DefaultDirName={autopf}\Phylactere
DefaultGroupName=Phylactère
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
OutputDir=..\sortie
OutputBaseFilename=Phylactere-{#VERSION}-Windows-installateur
SetupIconFile=phylactere.ico
UninstallDisplayIcon={app}\Phylactere.exe
WizardStyle=modern
Compression=lzma2/max
SolidCompression=yes
ChangesAssociations=yes
CloseApplications=yes

[Languages]
Name: "fr"; MessagesFile: "compiler:Languages\French.isl"

[Tasks]
Name: "bureau"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[InstallDelete]
; Une nouvelle version remplace entièrement l'ancienne.
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "..\dist\Phylactere\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{autoprograms}\Phylactère"; Filename: "{app}\Phylactere.exe"
Name: "{autodesktop}\Phylactère"; Filename: "{app}\Phylactere.exe"; Tasks: bureau

[Registry]
Root: HKA; Subkey: "Software\Classes\.phylactere"; ValueType: string; ValueData: "Phylactere.Projet"; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\Classes\Phylactere.Projet"; ValueType: string; ValueData: "Projet Phylactère"; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Classes\Phylactere.Projet\DefaultIcon"; ValueType: string; ValueData: "{app}\Phylactere.exe,0"
Root: HKA; Subkey: "Software\Classes\Phylactere.Projet\shell\open\command"; ValueType: string; ValueData: """{app}\Phylactere.exe"" ""%1"""

[Run]
Filename: "{app}\Phylactere.exe"; Description: "{cm:LaunchProgram,Phylactère}"; Flags: nowait postinstall skipifsilent
