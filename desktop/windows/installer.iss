#define AppName "DIAVIFIN"
#define AppVersion "5.1.0"
[Setup]
AppId={{BA3DB2C4-A8B9-4B06-92D9-73B3A58F14C2}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher=DIAVIFIN
DefaultDirName={autopf}\DIAVIFIN
DefaultGroupName=DIAVIFIN
DisableDirPage=yes
DisableProgramGroupPage=yes
PrivilegesRequired=admin
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.22000
OutputDir=artifacts
OutputBaseFilename=DIAVIFIN_SETUP
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
UninstallDisplayIcon={app}\DIAVIFIN.exe
CloseApplications=yes
RestartApplications=no

[Languages]
Name: "french"; MessagesFile: "compiler:Languages\French.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[Files]
Source: "publish\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "server-origin.example"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\DIAVIFIN"; Filename: "{app}\DIAVIFIN.exe"
Name: "{commondesktop}\DIAVIFIN"; Filename: "{app}\DIAVIFIN.exe"; Tasks: desktopicon

[Tasks]
Name: "desktopicon"; Description: "Creer un raccourci sur le bureau"; Flags: unchecked
