; Installer script for OmniPixel Studio. Build with Inno Setup 6:
;   ISCC.exe OmniPixelStudio.iss
; The installer needs no admin rights. It installs under the user's own folder.

#define MyAppName "OmniPixel Studio"
#ifndef MyAppVersion
  #define MyAppVersion "1.1.0"
#endif
#define MyAppPublisher "Jello-yellow"
#define MyAppURL "https://github.com/Jello-yellow/omnipixel-studio"
#define MyAppExeName "OmniPixelStudio.exe"

[Setup]
AppId={{8F3C6D2A-5B14-4C7E-9A21-7D3E5F0C1B44}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}
AppUpdatesURL={#MyAppURL}/releases
DefaultDirName={localappdata}\OmniPixelStudio
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=dist
OutputBaseFilename=OmniPixelStudio-Setup-{#MyAppVersion}
SetupIconFile=omnipixel.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "dist\OmniPixelStudio\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
; That tree holds source\ and, when built with -FreeCAD, the freecad\ engine.

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{group}\{cm:UninstallProgram,{#MyAppName}}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#MyAppName}}"; Flags: nowait postinstall skipifsilent
