; One installer: QA403 Control with its portable Python and GTK tree; ASIO401's own installer runs when missing.
; VB-CABLE (VB-Audio's driver pack, unmodified, with VB-Audio's permission) is installed silently when missing;
; Hi-Fi Cable is not included: the user installs it, offered as a download after the install.
; Every step goes to logs\install.log. Built by cross_build.py, which passes the defines checked below.

Unicode true
!include "MUI2.nsh"
!include "x64.nsh"
!include "nsDialogs.nsh"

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
!ifndef VBCABLE_DIR
  !error "pass -DVBCABLE_DIR= (cross_build.py does)"
!endif

!define APP_NAME "QA403 Control"
!define UNINSTALL_KEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\QA403Control"
!define ASIO401_KEY "SOFTWARE\ASIO\ASIO401"
!define SCREAM_KEY "SYSTEM\CurrentControlSet\Services\Scream"
!define START_FOLDER "$SMPROGRAMS\QA403 Control"
!define OLD_INSTALL_DIR "$PROGRAMFILES64\SpeakerLab\QA403 Control"
!define OLD_START_FOLDER "$SMPROGRAMS\SpeakerLab"
!define PYTHONW "$INSTDIR\ucrt64\bin\pythonw.exe"
!define PYTHON "$INSTDIR\ucrt64\bin\python.exe"
!define POWERSHELL "$WINDIR\System32\WindowsPowerShell\v1.0\powershell.exe"
!define APP_ICON "$INSTDIR\app\qa403.ico"
!define MUI_ICON "${TREE}\app\qa403.ico"
!define MUI_UNICON "${TREE}\app\qa403.ico"
!define LOG_FILE "$INSTDIR\logs\install.log"
!define BRIDGE_LINK "QA403 sound bridge.lnk"
!define VBCABLE_SITE "https://vb-cable.com"

Name "${APP_NAME}"
OutFile "${OUTFILE}"
InstallDir "$PROGRAMFILES64\QA403 Control"
RequestExecutionLevel admin
SetCompressor /SOLID lzma
VIProductVersion "${APP_VERSION}.0"
VIAddVersionKey "ProductName" "${APP_NAME}"
VIAddVersionKey "ProductVersion" "${APP_VERSION}"
VIAddVersionKey "FileDescription" "${APP_NAME} installer"
VIAddVersionKey "FileVersion" "${APP_VERSION}"
VIAddVersionKey "LegalCopyright" "SpeakerLab contributors, MIT licence"

; Install type: "changes" writes only the units whose manifest hash differs, "clean" removes the app folders first.
Var Mode
Var Earlier
Var RadioChanges
Var RadioClean
Var FinishText
Var LogHandle
Var CableMissing
Var VBCableMissing
Var HiFiMissing
Var VBCableInstalled
!define CABLE_DOWNLOAD_PAGE "https://vb-audio.com/Cable/"
!define VBCABLE_ZIP_URL "https://download.vb-audio.com/Download_CABLE/VBCABLE_Driver_Pack46.zip"
!define HIFI_ZIP_URL "https://download.vb-audio.com/Download_CABLE/HiFiCableAsioBridgeSetup_v1007.zip"
!define VBCABLE_SETUP "VBCABLE_Setup_x64.exe"

!define MUI_FINISHPAGE_TEXT "$FinishText"
!define MUI_FINISHPAGE_TEXT_REBOOT "$FinishText"
Page custom ModePage ModePageLeave
!define MUI_PAGE_CUSTOMFUNCTION_PRE SkipOnChanges
!insertmacro MUI_PAGE_LICENSE "${TREE}\licenses\LICENSE"
Page custom CreditPage
!define MUI_PAGE_CUSTOMFUNCTION_PRE SkipOnChanges
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_COMPONENTS
!insertmacro MUI_PAGE_INSTFILES
Page custom CablesPage
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "English"

!macro Log TEXT
  FileWrite $LogHandle "${TEXT}$\r$\n"
  DetailPrint "${TEXT}"
!macroend

Function .onInit
  ${IfNot} ${RunningX64}
    MessageBox MB_ICONSTOP "${APP_NAME} needs 64-bit Windows."
    Abort
  ${EndIf}
  SetRegView 64
  ReadRegStr $0 HKLM "${UNINSTALL_KEY}" "InstallLocation"
  ${If} $0 != ""
  ${AndIf} $0 != "${OLD_INSTALL_DIR}"
    StrCpy $INSTDIR $0
  ${EndIf}
  ${If} $0 != ""
  ${OrIf} ${FileExists} "$INSTDIR\install-manifest.ini"
    StrCpy $Earlier 1
    StrCpy $Mode "changes"
  ${Else}
    StrCpy $Earlier 0
    StrCpy $Mode "clean"
  ${EndIf}
  StrCpy $FinishText "${APP_NAME} is installed."
  StrCpy $CableMissing ""
FunctionEnd

Function un.onInit
  SetRegView 64
FunctionEnd

Function ModePage
  !insertmacro MUI_HEADER_TEXT "Install type" "QA403 Control"
  nsDialogs::Create 1018
  Pop $0
  ${If} $Earlier == 1
    ${NSD_CreateRadioButton} 0 0 100% 12u "Only changes"
    Pop $RadioChanges
    ${NSD_AddStyle} $RadioChanges ${WS_GROUP}
    ${NSD_CreateRadioButton} 0 20u 100% 12u "Clean install"
    Pop $RadioClean
    ${If} $Mode == "clean"
      ${NSD_Check} $RadioClean
    ${Else}
      ${NSD_Check} $RadioChanges
    ${EndIf}
  ${Else}
    ${NSD_CreateLabel} 0 0 100% 12u "No earlier install found: full install."
    Pop $0
  ${EndIf}
  nsDialogs::Show
FunctionEnd

Function ModePageLeave
  ${If} $Earlier == 1
    ${NSD_GetState} $RadioClean $0
    ${If} $0 == ${BST_CHECKED}
      StrCpy $Mode "clean"
    ${Else}
      StrCpy $Mode "changes"
    ${EndIf}
  ${EndIf}
FunctionEnd

Function SkipOnChanges
  ${If} $Mode == "changes"
    Abort
  ${EndIf}
FunctionEnd

; VB-Audio's four points for VB-CABLE, what this installer does with it, and Hi-Fi Cable not being included.
Function CreditPage
  !insertmacro MUI_HEADER_TEXT "VB-CABLE by VB-Audio" "Donationware"
  nsDialogs::Create 1018
  Pop $0
  ${NSD_CreateLabel} 0 0 100% 12u "VB-CABLE is developed by VB-Audio."
  Pop $0
  ${NSD_CreateLabel} 0 14u 100% 12u "Its official website is www.vb-cable.com:"
  Pop $0
  ${NSD_CreateLink} 0 28u 100% 12u "${VBCABLE_SITE}"
  Pop $1
  ${NSD_OnClick} $1 OpenCableSite
  ${NSD_CreateLabel} 0 42u 100% 12u "VB-CABLE is distributed as donationware."
  Pop $0
  ${NSD_CreateLabel} 0 56u 100% 20u "If you find it useful, you are welcome to support VB-Audio by a donation or a licence."
  Pop $0
  ${NSD_CreateLabel} 0 80u 100% 20u "This installer includes VB-CABLE unmodified and installs it only when it is missing."
  Pop $0
  ${NSD_CreateLabel} 0 104u 100% 20u "Hi-Fi Cable (the QA403 as a microphone) is not included; it is offered as a download after the install."
  Pop $0
  nsDialogs::Show
FunctionEnd

Function OpenCableSite
  Pop $0
  ExecShell "open" "${VBCABLE_SITE}"
FunctionEnd

; Stops every process whose program lies under the install folder or the old folder (the tray app holds the
; runtime's files), logs each one, and waits up to 5 seconds until none is left.
!macro StopAppProcesses PREFIX
Function ${PREFIX}StopAppProcesses
  ${DisableX64FSRedirection}
  nsExec::ExecToStack `"${POWERSHELL}" -NoProfile -ExecutionPolicy Bypass -Command "$$folders = @('$INSTDIR\', '${OLD_INSTALL_DIR}\'); for ($$round = 0; $$round -lt 10; $$round++) { $$left = @(Get-Process | Where-Object { $$p = $$_.Path; $$_.Id -ne $$PID -and $$p -and @($$folders | Where-Object { $$p -like ($$_ + '*') }).Count -gt 0 }); if ($$left.Count -eq 0) { 'none left'; exit 0 }; foreach ($$proc in $$left) { 'stopping ' + $$proc.Id + ' ' + $$proc.Path; Stop-Process -Id $$proc.Id -Force -ErrorAction SilentlyContinue }; Start-Sleep -Milliseconds 500 }; 'still running after 5 s'; exit 1"`
  Pop $5
  Pop $6
  ${EnableX64FSRedirection}
  !insertmacro Log "Running app processes, exit $5: $6"
FunctionEnd
!macroend
!insertmacro StopAppProcesses ""
!insertmacro StopAppProcesses "un."

; The install moved from the SpeakerLab folders to QA403 Control: removes the old program folder whole, then the
; SpeakerLab parent only if empty, and the old Start menu shortcuts with their folder only if empty. The user's
; settings live outside the program folder and are not touched.
Function RemoveOldFolders
  ${If} ${FileExists} "${OLD_INSTALL_DIR}\*.*"
    RMDir /r "${OLD_INSTALL_DIR}"
    ${If} ${FileExists} "${OLD_INSTALL_DIR}\*.*"
      !insertmacro Log "Old folder ${OLD_INSTALL_DIR}: some files could not be removed (in use)."
    ${Else}
      !insertmacro Log "Old folder ${OLD_INSTALL_DIR}: removed."
    ${EndIf}
    RMDir "$PROGRAMFILES64\SpeakerLab"
  ${EndIf}
  SetShellVarContext all
  ${If} ${FileExists} "${OLD_START_FOLDER}\${APP_NAME}.lnk"
    Delete "${OLD_START_FOLDER}\${APP_NAME}.lnk"
    Delete "${OLD_START_FOLDER}\Uninstall ${APP_NAME}.lnk"
    RMDir "${OLD_START_FOLDER}"
    !insertmacro Log "Old Start menu shortcuts in ${OLD_START_FOLDER}: removed."
  ${EndIf}
FunctionEnd

; In: $1 unit, $2 its new hash, $3 a probe file, $4 its size. Out: $0 = 1 when the unit must be written.
Function UnitNeeded
  StrCpy $0 1
  StrCmp $Mode "clean" unit_done
  ReadINIStr $5 "$INSTDIR\install-manifest.ini" "units" $1
  StrCmp $5 $2 0 unit_done
  ClearErrors
  FileOpen $6 "$INSTDIR\$3" r
  IfErrors unit_done
  FileSeek $6 0 END $7
  FileClose $6
  StrCmp $7 $4 0 unit_done
  StrCpy $0 0
  unit_done:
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
    !insertmacro Log "ASIO401: installed."
    Return
  ${EndIf}
  InitPluginsDir
  File "/oname=$PLUGINSDIR\ASIO401-setup.exe" "${ASIO401_SETUP}"
  !insertmacro Log "ASIO401: running its installer."
  ExecWait '"$PLUGINSDIR\ASIO401-setup.exe"' $1
  !insertmacro Log "ASIO401: installer exit code $1."
  Delete "$PLUGINSDIR\ASIO401-setup.exe"
FunctionEnd

; Removes what the Scream attempts left: the empty *Scream device nodes and the options this installer wrote.
Function RemoveScreamLeftovers
  ReadRegStr $0 HKLM "${SCREAM_KEY}\Options" "UnicastIPv4"
  ${If} $0 == "127.0.0.1"
    DeleteRegValue HKLM "${SCREAM_KEY}\Options" "UnicastIPv4"
    DeleteRegValue HKLM "${SCREAM_KEY}\Options" "UnicastPort"
    DeleteRegKey /ifempty HKLM "${SCREAM_KEY}\Options"
    DeleteRegKey /ifempty HKLM "${SCREAM_KEY}"
    !insertmacro Log "Scream: options written by this installer removed."
  ${EndIf}
  ${DisableX64FSRedirection}
  nsExec::ExecToStack `"${POWERSHELL}" -NoProfile -ExecutionPolicy Bypass -Command "Get-PnpDevice | Where-Object { $$_.HardwareID -contains '*Scream' } | ForEach-Object { 'removing ' + $$_.InstanceId; pnputil /remove-device $$_.InstanceId }"`
  Pop $5
  Pop $6
  ${EnableX64FSRedirection}
  !insertmacro Log "Scream device nodes, exit $5: $6"
  RMDir /r "$INSTDIR\scream"
  Delete "$INSTDIR\logs\scream-install.log"
  Delete "$INSTDIR\app\scream_bridge.py"
FunctionEnd

; In: $1 --has-capture or --has-render, $2 the endpoint name. Out: $0 = 1 when Windows has that endpoint.
Function EndpointPresent
  nsExec::ExecToStack '"${PYTHON}" "$INSTDIR\app\wasapi.py" $1 "$2"'
  Pop $3
  Pop $4
  !insertmacro Log "Endpoint $2, exit $3: $4"
  StrCpy $0 0
  ${If} $3 == "0"
    StrCpy $0 1
  ${EndIf}
FunctionEnd

; Makes the stereo "CABLE Input" Windows' default playback device when the default is "CABLE In 16 Ch".
Function SetCableDefault
  nsExec::ExecToStack '"${PYTHON}" "$INSTDIR\app\wasapi.py" --default-starts "CABLE In 16 Ch"'
  Pop $8
  Pop $9
  !insertmacro Log "Default playback device, exit $8: $9"
  ${If} $8 == "0"
    nsExec::ExecToStack '"${PYTHON}" "$INSTDIR\app\wasapi.py" --set-default-render "CABLE Input"'
    Pop $8
    Pop $9
    !insertmacro Log "Default playback device set, exit $8: $9"
  ${EndIf}
FunctionEnd

; Logs whether each cable is present. A missing VB-CABLE is installed with VB-Audio's own setup from the bundled
; pack, silently and from the pack's folder; exit 0 sets the reboot flag (its devices appear after the restart),
; another exit code keeps it missing. Hi-Fi Cable is only detected. Names the missing ones.
; Out: $R8 = 1 when at least one cable is present now (its ends are then renamed).
Function CheckCables
  StrCpy $R8 0
  StrCpy $1 "--has-capture"
  StrCpy $2 "CABLE Output"
  Call EndpointPresent
  ${If} $0 == 1
    !insertmacro Log "VB-CABLE: present."
    StrCpy $R8 1
    Call SetCableDefault
  ${Else}
    InitPluginsDir
    SetOutPath "$PLUGINSDIR\vbcable"
    File /r "${VBCABLE_DIR}\*"
    !insertmacro Log "VB-CABLE: missing; running VB-Audio's setup: ${VBCABLE_SETUP} -h -i -H"
    ExecWait '"$PLUGINSDIR\vbcable\${VBCABLE_SETUP}" -h -i -H' $6
    SetOutPath "$INSTDIR"
    ${If} $6 == 0
      !insertmacro Log "VB-CABLE: setup exit code 0, installed; its devices appear after the restart."
      SetRebootFlag true
      StrCpy $VBCableInstalled 1
    ${Else}
      !insertmacro Log "VB-CABLE: setup exit code $6: the driver is in use (a player, this program or the sound control panel) or the setup did not run as administrator."
      StrCpy $CableMissing "$CableMissing VB-CABLE,"
      StrCpy $VBCableMissing 1
    ${EndIf}
  ${EndIf}
  StrCpy $1 "--has-render"
  StrCpy $2 "Hi-Fi Cable Input"
  Call EndpointPresent
  ${If} $0 == 1
    !insertmacro Log "Hi-Fi Cable: present."
    StrCpy $R8 1
  ${Else}
    !insertmacro Log "Hi-Fi Cable: not installed (not included; ${VBCABLE_SITE})."
    StrCpy $CableMissing "$CableMissing Hi-Fi Cable,"
    StrCpy $HiFiMissing 1
  ${EndIf}
FunctionEnd

; Shown after the install only when a cable is still missing (Hi-Fi Cable, or VB-CABLE whose setup failed): one
; download button per missing cable, opening that cable's zip on VB-Audio's own server in the browser.
Function CablesPage
  ${If} $CableMissing == ""
    Abort
  ${EndIf}
  nsDialogs::Create 1018
  Pop $0
  ${NSD_CreateLabel} 0 0 100% 20u "VB-CABLE and Hi-Fi Cable are VB-Audio products (donationware) and are not included."
  Pop $0
  ${If} $VBCableMissing == 1
    ${NSD_CreateButton} 0 24u 45% 14u "Download VB-CABLE"
    Pop $1
    ${NSD_OnClick} $1 DownloadVBCable
    ${NSD_CreateLabel} 47% 27u 53% 12u "Windows sound through the QA403"
    Pop $0
  ${EndIf}
  ${If} $HiFiMissing == 1
    ${NSD_CreateButton} 0 42u 45% 14u "Download Hi-Fi Cable"
    Pop $1
    ${NSD_OnClick} $1 DownloadHiFiCable
    ${NSD_CreateLabel} 47% 45u 53% 12u "The QA403 as a microphone in other programs"
    Pop $0
  ${EndIf}
  ${NSD_CreateLabel} 0 64u 100% 30u "Extract the zip, run its setup as administrator and restart Windows. QA403 Control finishes the rest by itself on its next start."
  Pop $0
  ${NSD_CreateLink} 0 98u 100% 12u "${CABLE_DOWNLOAD_PAGE}"
  Pop $1
  ${NSD_OnClick} $1 OpenCablesPage
  nsDialogs::Show
FunctionEnd

Function DownloadVBCable
  Pop $0
  ExecShell "open" "${VBCABLE_ZIP_URL}"
FunctionEnd

Function DownloadHiFiCable
  Pop $0
  ExecShell "open" "${HIFI_ZIP_URL}"
FunctionEnd

Function OpenCablesPage
  Pop $0
  ExecShell "open" "${CABLE_DOWNLOAD_PAGE}"
FunctionEnd

Section "QA403 Control" SectionMain
  SectionIn RO
  CreateDirectory "$INSTDIR\logs"
  FileOpen $LogHandle "${LOG_FILE}" w
  !insertmacro Log "${APP_NAME} ${APP_VERSION}: install type $Mode, folder $INSTDIR"
  Call StopAppProcesses
  ${If} $INSTDIR != "${OLD_INSTALL_DIR}"
    Call RemoveOldFolders
  ${EndIf}
  ${If} $Mode == "clean"
    RMDir /r "$INSTDIR\ucrt64"
    RMDir /r "$INSTDIR\app"
    RMDir /r "$INSTDIR\licenses"
    Delete "$INSTDIR\install-manifest.ini"
  ${EndIf}
  !include "${TREE}\..\files.nsh"
  SetOutPath "$INSTDIR"
  File "/oname=install-manifest.ini" "${TREE}\..\install-manifest.ini"

  nsExec::ExecToStack '"$INSTDIR\ucrt64\bin\gdk-pixbuf-query-loaders.exe" --update-cache'
  Pop $0
  Pop $1
  !insertmacro Log "GTK image loaders, exit $0"
  nsExec::ExecToStack '"$INSTDIR\ucrt64\bin\glib-compile-schemas.exe" "$INSTDIR\ucrt64\share\glib-2.0\schemas"'
  Pop $0
  Pop $1
  !insertmacro Log "GTK settings schemas, exit $0"

  Call InstallAsio401IfMissing
  Call RemoveScreamLeftovers
  Call CheckCables
  ${If} $R8 == 1
    nsExec::ExecToStack '"${PYTHON}" "$INSTDIR\app\wasapi.py" --rename'
    Pop $0
    Pop $1
    !insertmacro Log "Device names, exit $0: $1"
  ${EndIf}

  SetShellVarContext all
  CreateDirectory "${START_FOLDER}"
  SetOutPath "$INSTDIR\app"
  CreateShortcut "${START_FOLDER}\${APP_NAME}.lnk" "${PYTHONW}" '"$INSTDIR\app\analyzer_control.py"' "${APP_ICON}" 0
  CreateShortcut "${START_FOLDER}\Uninstall ${APP_NAME}.lnk" "$INSTDIR\Uninstall.exe" "" "${APP_ICON}" 0
  Delete "$SMSTARTUP\${BRIDGE_LINK}"
  Delete "$DESKTOP\${APP_NAME}.lnk"

  WriteUninstaller "$INSTDIR\Uninstall.exe"
  WriteRegStr HKLM "${UNINSTALL_KEY}" "DisplayName" "${APP_NAME}"
  WriteRegStr HKLM "${UNINSTALL_KEY}" "DisplayVersion" "${APP_VERSION}"
  WriteRegStr HKLM "${UNINSTALL_KEY}" "Publisher" "SpeakerLab"
  WriteRegStr HKLM "${UNINSTALL_KEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKLM "${UNINSTALL_KEY}" "UninstallString" '"$INSTDIR\Uninstall.exe"'
  WriteRegStr HKLM "${UNINSTALL_KEY}" "DisplayIcon" "${APP_ICON}"
  WriteRegDWORD HKLM "${UNINSTALL_KEY}" "NoModify" 1
  WriteRegDWORD HKLM "${UNINSTALL_KEY}" "NoRepair" 1
SectionEnd

Section /o "Desktop icon" SectionDesktop
  SetShellVarContext all
  SetOutPath "$INSTDIR\app"
  CreateShortcut "$DESKTOP\${APP_NAME}.lnk" "${PYTHONW}" '"$INSTDIR\app\analyzer_control.py"' "${APP_ICON}" 0
  !insertmacro Log "Desktop icon created."
SectionEnd

Section "Start at login" SectionLogin
  SetShellVarContext all
  SetOutPath "$INSTDIR\app"
  CreateShortcut "$SMSTARTUP\${BRIDGE_LINK}" "${PYTHONW}" '"$INSTDIR\app\analyzer_control.py" --tray' "${APP_ICON}" 0
  !insertmacro Log "QA403 Control starts in the tray at sign-in (desktop sound on)."
SectionEnd

Section "-Finish"
  ${If} $VBCableInstalled == 1
    StrCpy $FinishText "$FinishText VB-CABLE was installed: Windows must restart to finish it."
  ${EndIf}
  ${If} $CableMissing != ""
    StrCpy $FinishText "$FinishText Not installed:$CableMissing see ${VBCABLE_SITE}. Log: ${LOG_FILE}"
    !insertmacro Log "Cables not installed:$CableMissing"
  ${EndIf}
  !insertmacro Log "Done."
  FileClose $LogHandle
SectionEnd

; Removes only what the installer wrote; ASIO401 and VB-Audio's cables stay, they have their own uninstallers.
Section "Uninstall"
  Call un.StopAppProcesses
  SetShellVarContext all
  Delete "${START_FOLDER}\${APP_NAME}.lnk"
  Delete "${START_FOLDER}\Uninstall ${APP_NAME}.lnk"
  Delete "$SMSTARTUP\${BRIDGE_LINK}"
  Delete "$DESKTOP\${APP_NAME}.lnk"
  Delete "$INSTDIR\install-manifest.ini"
  RMDir "${START_FOLDER}"
  nsExec::ExecToLog '"${PYTHON}" "$INSTDIR\app\wasapi.py" --restore'
  Pop $0
  RMDir /r "$INSTDIR\scream"
  RMDir /r "$INSTDIR\logs"
  RMDir /r "$INSTDIR\ucrt64"
  RMDir /r "$INSTDIR\app"
  RMDir /r "$INSTDIR\licenses"
  Delete "$INSTDIR\Uninstall.exe"
  RMDir "$INSTDIR"
  DeleteRegKey HKLM "${UNINSTALL_KEY}"
SectionEnd
