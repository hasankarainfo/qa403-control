; One installer: QA403 Control with its portable Python and GTK tree, and ASIO401's own unmodified
; installer run when ASIO401 is missing. Built by cross_build.py, which passes TREE, ASIO401_SETUP,
; APP_VERSION and OUTFILE.

Unicode true
!include "MUI2.nsh"
!include "x64.nsh"

!ifndef TREE
  !error "pass -DTREE= (cross_build.py does)"
!endif
!ifndef ASIO401_SETUP
  !error "pass -DASIO401_SETUP= (cross_build.py does)"
!endif
!ifndef APP_VERSION
  !error "pass -DAPP_VERSION= (cross_build.py does)"
!endif
!ifndef OUTFILE
  !error "pass -DOUTFILE= (cross_build.py does)"
!endif

!define APP_NAME "QA403 Control"
!define UNINSTALL_KEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\QA403Control"
!define ASIO401_KEY "SOFTWARE\ASIO\ASIO401"
!define SCREAM_KEY "SYSTEM\CurrentControlSet\Services\Scream"
!ifndef SCREAM_DIR
  !error "pass -DSCREAM_DIR= (cross_build.py does)"
!endif
!define START_FOLDER "$SMPROGRAMS\SpeakerLab"
!define PYTHONW "$INSTDIR\ucrt64\bin\pythonw.exe"

Name "${APP_NAME}"
OutFile "${OUTFILE}"
InstallDir "$PROGRAMFILES64\SpeakerLab\QA403 Control"
RequestExecutionLevel admin
SetCompressor /SOLID lzma
VIProductVersion "${APP_VERSION}.0"
VIAddVersionKey "ProductName" "${APP_NAME}"
VIAddVersionKey "ProductVersion" "${APP_VERSION}"
VIAddVersionKey "FileDescription" "${APP_NAME} installer"
VIAddVersionKey "FileVersion" "${APP_VERSION}"
VIAddVersionKey "LegalCopyright" "SpeakerLab contributors, MIT licence"

!insertmacro MUI_PAGE_LICENSE "${TREE}\licenses\LICENSE"
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "English"

Function .onInit
  ${IfNot} ${RunningX64}
    MessageBox MB_ICONSTOP "${APP_NAME} needs 64-bit Windows."
    Abort
  ${EndIf}
  SetRegView 64
FunctionEnd

Function un.onInit
  SetRegView 64
FunctionEnd

; ASIO drivers register under HKLM\SOFTWARE\ASIO\<name> with a CLSID value; both registry views are checked.
Function InstallAsio401IfMissing
  SetRegView 64
  ReadRegStr $0 HKLM "${ASIO401_KEY}" "CLSID"
  ${If} $0 == ""
    SetRegView 32
    ReadRegStr $0 HKLM "${ASIO401_KEY}" "CLSID"
    SetRegView 64
  ${EndIf}
  ${If} $0 != ""
    DetailPrint "ASIO401 is installed."
    Return
  ${EndIf}
  InitPluginsDir
  File "/oname=$PLUGINSDIR\ASIO401-setup.exe" "${ASIO401_SETUP}"
  DetailPrint "Installing the ASIO401 driver..."
  ExecWait '"$PLUGINSDIR\ASIO401-setup.exe"' $1
  DetailPrint "ASIO401 installer exit code: $1"
  Delete "$PLUGINSDIR\ASIO401-setup.exe"
FunctionEnd

; Scream's own unmodified batch installer runs when its driver service is missing; its stream is then sent
; to this machine (unicast 127.0.0.1:4010) unless the user has set a target already.
Function InstallScreamIfMissing
  ReadRegDWORD $0 HKLM "${SCREAM_KEY}" "Type"
  ${If} $0 == ""
    InitPluginsDir
    SetOutPath "$PLUGINSDIR\Scream"
    File /r "${SCREAM_DIR}\*"
    DetailPrint "Installing the Scream virtual sound card..."
    ExecWait '"$SYSDIR\cmd.exe" /c "$PLUGINSDIR\Scream\Install-x64.bat"' $1
    DetailPrint "Scream installer exit code: $1"
    SetOutPath "$INSTDIR"
  ${Else}
    DetailPrint "Scream is installed."
  ${EndIf}
  ReadRegStr $0 HKLM "${SCREAM_KEY}\Options" "UnicastIPv4"
  ${If} $0 == ""
    WriteRegStr HKLM "${SCREAM_KEY}\Options" "UnicastIPv4" "127.0.0.1"
    WriteRegDWORD HKLM "${SCREAM_KEY}\Options" "UnicastPort" 4010
  ${EndIf}
FunctionEnd

Section "Install"
  SetOutPath "$INSTDIR"
  File /r "${TREE}\*"

  DetailPrint "Preparing the GTK runtime..."
  nsExec::ExecToLog '"$INSTDIR\ucrt64\bin\gdk-pixbuf-query-loaders.exe" --update-cache'
  Pop $0
  nsExec::ExecToLog '"$INSTDIR\ucrt64\bin\glib-compile-schemas.exe" "$INSTDIR\ucrt64\share\glib-2.0\schemas"'
  Pop $0

  Call InstallAsio401IfMissing
  Call InstallScreamIfMissing

  SetShellVarContext all
  CreateDirectory "${START_FOLDER}"
  SetOutPath "$INSTDIR\app"
  CreateShortcut "${START_FOLDER}\${APP_NAME}.lnk" "${PYTHONW}" '"$INSTDIR\app\analyzer_control.py"' "${PYTHONW}" 0
  CreateShortcut "$SMSTARTUP\QA403 sound bridge.lnk" "${PYTHONW}" '"$INSTDIR\app\scream_bridge.py"' "${PYTHONW}" 0
  CreateShortcut "${START_FOLDER}\Uninstall ${APP_NAME}.lnk" "$INSTDIR\Uninstall.exe"

  WriteUninstaller "$INSTDIR\Uninstall.exe"
  WriteRegStr HKLM "${UNINSTALL_KEY}" "DisplayName" "${APP_NAME}"
  WriteRegStr HKLM "${UNINSTALL_KEY}" "DisplayVersion" "${APP_VERSION}"
  WriteRegStr HKLM "${UNINSTALL_KEY}" "Publisher" "SpeakerLab"
  WriteRegStr HKLM "${UNINSTALL_KEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKLM "${UNINSTALL_KEY}" "UninstallString" '"$INSTDIR\Uninstall.exe"'
  WriteRegDWORD HKLM "${UNINSTALL_KEY}" "NoModify" 1
  WriteRegDWORD HKLM "${UNINSTALL_KEY}" "NoRepair" 1
SectionEnd

; Removes only what the installer wrote; ASIO401 stays, it has its own uninstaller.
Section "Uninstall"
  SetShellVarContext all
  Delete "${START_FOLDER}\${APP_NAME}.lnk"
  Delete "${START_FOLDER}\Uninstall ${APP_NAME}.lnk"
  RMDir "${START_FOLDER}"
  RMDir /r "$INSTDIR\ucrt64"
  RMDir /r "$INSTDIR\app"
  RMDir /r "$INSTDIR\licenses"
  Delete "$INSTDIR\Uninstall.exe"
  RMDir "$INSTDIR"
  DeleteRegKey HKLM "${UNINSTALL_KEY}"
SectionEnd
