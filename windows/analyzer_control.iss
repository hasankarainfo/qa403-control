; One installer: QA403 Control with its GTK libraries, and the unmodified ASIO401 installer run when ASIO401 is missing.
; Built by build_windows.sh, which passes SourceDir, RedistDir and NoticeFile.

#define AppName "QA403 Control"
#define AppVersion "0.1.0"
#define AppExe "QA403Control.exe"

[Setup]
AppId={{B590FEF4-66B2-4BDC-BF14-E27436F085E9}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher=SpeakerLab
DefaultDirName={autopf}\SpeakerLab\QA403 Control
DefaultGroupName=SpeakerLab
OutputBaseFilename=QA403Control-Setup-{#AppVersion}
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequired=admin
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
UninstallDisplayIcon={app}\{#AppExe}

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#RedistDir}\ASIO401-setup.exe"; DestDir: "{tmp}"; Flags: deleteafterinstall; Check: NeedsAsio401
Source: "{#RedistDir}\ASIO401-LICENSE.txt"; DestDir: "{app}\licenses"
Source: "{#RedistDir}\ASIO401-source.txt"; DestDir: "{app}\licenses"
Source: "{#NoticeFile}"; DestDir: "{app}\licenses"; DestName: "NOTICE.txt"
Source: "{#NoticeFile}\..\..\LICENSE"; DestDir: "{app}\licenses"; DestName: "LICENSE.txt"

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExe}"
Name: "{group}\Uninstall {#AppName}"; Filename: "{uninstallexe}"

[Run]
Filename: "{tmp}\ASIO401-setup.exe"; StatusMsg: "Installing the ASIO401 driver..."; Flags: waituntilterminated; Check: NeedsAsio401
Filename: "{app}\{#AppExe}"; Description: "Open {#AppName}"; Flags: nowait postinstall skipifsilent

[Code]
function NeedsAsio401: Boolean;
begin
  Result := not (RegKeyExists(HKLM64, 'SOFTWARE\ASIO\ASIO401') or RegKeyExists(HKLM32, 'SOFTWARE\ASIO\ASIO401'));
end;
