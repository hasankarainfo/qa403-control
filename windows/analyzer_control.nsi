; One installer: QA403 Control with its portable Python and GTK tree; ASIO401's own installer and VB-Audio's
; VB-CABLE setup (shipped as is) run when missing; Hi-Fi Cable is downloaded from vb-audio.com when missing.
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
!ifndef VBCABLE_DIR
  !error "pass -DVBCABLE_DIR= (cross_build.py does)"
!endif
!ifndef HIFI_URL
  !error "pass -DHIFI_URL= (cross_build.py does)"
!endif
!ifndef HIFI_SHA256
  !error "pass -DHIFI_SHA256= (cross_build.py does)"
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
!define START_FOLDER "$SMPROGRAMS\SpeakerLab"
!define PYTHONW "$INSTDIR\ucrt64\bin\pythonw.exe"
!define PYTHON "$INSTDIR\ucrt64\bin\python.exe"
!define POWERSHELL "$WINDIR\System32\WindowsPowerShell\v1.0\powershell.exe"
!define APP_ICON "$INSTDIR\app\qa403.ico"
!define MUI_ICON "${TREE}\app\qa403.ico"
!define MUI_UNICON "${TREE}\app\qa403.ico"
!define LOG_FILE "$INSTDIR\logs\install.log"
!define BRIDGE_LINK "QA403 sound bridge.lnk"
!define VBCABLE_SITE "https://vb-cable.com"
!define VBAUDIO_DONATE "https://shop.vb-audio.com"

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

; Install type: "changes" writes only the units whose manifest hash differs, "clean" removes the app folders first.
Var Mode
Var Earlier
Var RadioChanges
Var RadioClean
Var FinishText
Var LogHandle
Var CableMissing

!define MUI_FINISHPAGE_TEXT "$FinishText"
Page custom ModePage ModePageLeave
!define MUI_PAGE_CUSTOMFUNCTION_PRE SkipOnChanges
!insertmacro MUI_PAGE_LICENSE "${TREE}\licenses\LICENSE"
Page custom CreditPage
!define MUI_PAGE_CUSTOMFUNCTION_PRE SkipOnChanges
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_COMPONENTS
!insertmacro MUI_PAGE_INSTFILES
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

; VB-Audio's distribution terms: the user sees VB-CABLE as a VB-Audio product, its origin and that it is donationware.
Function CreditPage
  !insertmacro MUI_HEADER_TEXT "VB-CABLE by VB-Audio" "Donationware"
  nsDialogs::Create 1018
  Pop $0
  ${NSD_CreateLabel} 0 0 100% 36u "VB-CABLE and Hi-Fi Cable are VB-Audio products.$\r$\nVB-CABLE is a donationware, all participations are welcome."
  Pop $0
  ${NSD_CreateLink} 0 44u 100% 12u "${VBCABLE_SITE}"
  Pop $1
  ${NSD_OnClick} $1 OpenCableSite
  ${NSD_CreateLink} 0 62u 100% 12u "Donate: ${VBAUDIO_DONATE}"
  Pop $2
  ${NSD_OnClick} $2 OpenDonation
  nsDialogs::Show
FunctionEnd

Function OpenCableSite
  Pop $0
  ExecShell "open" "${VBCABLE_SITE}"
FunctionEnd

Function OpenDonation
  Pop $0
  ExecShell "open" "${VBAUDIO_DONATE}"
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

; VB-CABLE's own setup, shipped as is: silent first, visible when the cable is still missing.
Function InstallVBCable
  StrCpy $1 "--has-capture"
  StrCpy $2 "CABLE Output"
  Call EndpointPresent
  ${If} $0 == 1
    !insertmacro Log "VB-CABLE: present."
    Return
  ${EndIf}
  InitPluginsDir
  SetOutPath "$PLUGINSDIR\vbcable"
  File /r "${VBCABLE_DIR}\*"
  !insertmacro Log "VB-CABLE: running its setup (silent)."
  ExecWait '"$PLUGINSDIR\vbcable\VBCABLE_Setup_x64.exe" -i -h' $5
  !insertmacro Log "VB-CABLE: setup exit code $5."
  Sleep 3000
  Call EndpointPresent
  ${If} $0 != 1
    !insertmacro Log "VB-CABLE: still missing; running its setup visibly."
    ExecWait '"$PLUGINSDIR\vbcable\VBCABLE_Setup_x64.exe"' $5
    !insertmacro Log "VB-CABLE: setup exit code $5."
    Sleep 3000
    Call EndpointPresent
  ${EndIf}
  ${If} $0 != 1
    StrCpy $CableMissing "$CableMissing VB-CABLE"
  ${Else}
    StrCpy $R9 1
  ${EndIf}
  SetOutPath "$INSTDIR"
FunctionEnd

; Makes "CABLE Input" (stereo) Windows' default playback device when this installer just installed VB-CABLE
; ($R9 = 1) or when the default is "CABLE In 16 Ch".
Function SetCableDefault
  ${If} $R9 != 1
    nsExec::ExecToStack '"${PYTHON}" "$INSTDIR\app\wasapi.py" --default-starts "CABLE In 16 Ch"'
    Pop $8
    Pop $9
    !insertmacro Log "Default playback device, exit $8: $9"
    ${If} $8 != "0"
      Return
    ${EndIf}
  ${EndIf}
  nsExec::ExecToStack '"${PYTHON}" "$INSTDIR\app\wasapi.py" --set-default-render "CABLE Input"'
  Pop $8
  Pop $9
  !insertmacro Log "Default playback device set, exit $8: $9"
FunctionEnd

; Hi-Fi Cable: the pinned zip next to this installer when it is there and its hash matches, else downloaded
; from vb-audio.com (same hash checked), then its own setup runs.
Function InstallHiFiCable
  Call SetCableDefault
  StrCpy $1 "--has-render"
  StrCpy $2 "Hi-Fi Cable Input"
  Call EndpointPresent
  ${If} $0 == 1
    !insertmacro Log "Hi-Fi Cable: present."
    Return
  ${EndIf}
  InitPluginsDir
  !insertmacro Log "Hi-Fi Cable: looking for $EXEDIR\${HIFI_ARCHIVE}, else downloading ${HIFI_URL}"
  ${DisableX64FSRedirection}
  nsExec::ExecToStack `"${POWERSHELL}" -NoProfile -ExecutionPolicy Bypass -Command "$$ErrorActionPreference='Stop'; $$zip='$PLUGINSDIR\hifi.zip'; $$local='$EXEDIR\${HIFI_ARCHIVE}'; if ((Test-Path $$local) -and ((Get-FileHash $$local -Algorithm SHA256).Hash -eq '${HIFI_SHA256}')) { Copy-Item $$local $$zip; 'using the file next to the installer' } else { [Net.ServicePointManager]::SecurityProtocol='Tls12'; Invoke-WebRequest -UseBasicParsing -Uri '${HIFI_URL}' -OutFile $$zip; 'downloaded' }; if ((Get-FileHash $$zip -Algorithm SHA256).Hash -ne '${HIFI_SHA256}') { 'sha256 mismatch'; exit 3 }; Expand-Archive -Force $$zip '$PLUGINSDIR\hifi'; 'unpacked'"`
  Pop $5
  Pop $6
  ${EnableX64FSRedirection}
  !insertmacro Log "Hi-Fi Cable: download exit $5: $6"
  StrCpy $0 0
  ${If} $5 == "0"
    !insertmacro Log "Hi-Fi Cable: running its setup (silent)."
    ExecWait '"$PLUGINSDIR\hifi\HiFiCableAsioBridgeSetup.exe" -i -h' $5
    !insertmacro Log "Hi-Fi Cable: setup exit code $5."
    Sleep 3000
    Call EndpointPresent
    ${If} $0 != 1
      !insertmacro Log "Hi-Fi Cable: still missing; running its setup visibly."
      ExecWait '"$PLUGINSDIR\hifi\HiFiCableAsioBridgeSetup.exe"' $5
      !insertmacro Log "Hi-Fi Cable: setup exit code $5."
      Sleep 3000
      Call EndpointPresent
    ${EndIf}
  ${EndIf}
  ${If} $0 != 1
    StrCpy $CableMissing "$CableMissing Hi-Fi Cable"
  ${EndIf}
FunctionEnd

Section "QA403 Control" SectionMain
  SectionIn RO
  ${If} $Mode == "clean"
    RMDir /r "$INSTDIR\ucrt64"
    RMDir /r "$INSTDIR\app"
    RMDir /r "$INSTDIR\licenses"
    Delete "$INSTDIR\install-manifest.ini"
  ${EndIf}
  !include "${TREE}\..\files.nsh"
  SetOutPath "$INSTDIR"
  File "/oname=install-manifest.ini" "${TREE}\..\install-manifest.ini"

  CreateDirectory "$INSTDIR\logs"
  FileOpen $LogHandle "${LOG_FILE}" w
  !insertmacro Log "${APP_NAME} ${APP_VERSION}: install type $Mode, folder $INSTDIR"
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
  Call InstallVBCable
  Call InstallHiFiCable
  nsExec::ExecToStack '"${PYTHON}" "$INSTDIR\app\wasapi.py" --rename'
  Pop $0
  Pop $1
  !insertmacro Log "Device names, exit $0: $1"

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
  CreateShortcut "$SMSTARTUP\${BRIDGE_LINK}" "${PYTHONW}" '"$INSTDIR\app\audio_bridge.py"' "${APP_ICON}" 0
  !insertmacro Log "Sound bridge starts at login."
SectionEnd

Section "-Finish"
  ${If} $CableMissing != ""
    StrCpy $FinishText "${APP_NAME} is installed, but not found:$CableMissing. A restart may be needed.$\r$\nWithout internet: keep ${HIFI_ARCHIVE} next to the installer.$\r$\nLog: ${LOG_FILE}"
    !insertmacro Log "Missing after setup:$CableMissing"
  ${EndIf}
  StrCpy $FinishText "$FinishText$\r$\n$\r$\nVB-CABLE by VB-Audio is donationware: ${VBCABLE_SITE}"
  !insertmacro Log "Done."
  FileClose $LogHandle
SectionEnd

; Removes only what the installer wrote; ASIO401 and VB-Audio's cables stay, they have their own uninstallers.
Section "Uninstall"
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
