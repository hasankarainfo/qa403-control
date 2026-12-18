# QA403 Control on Windows

## Build on Linux (main route)

Needs python3, zstd and NSIS (`makensis`); no Wine, no MinGW compiler.

```
cd qa403-control/windows
python3 cross_build.py --cache <download folder outside the repository>
```

- Downloads the MSYS2 UCRT64 packages (Python, GTK 3, PyGObject and their dependencies) from repo.msys2.org and the
  ASIO401 installer and LICENSE.txt from its GitHub release, checks each file's sha256 against `packages-lock.json`,
  unpacks them into `build/tree/`, adds the app and the licences, and runs makensis.
- The result: `build/output/QA403Control-Setup-0.1.1.exe` (`build/` is not in git).
- `packages-lock.json` pins every package version and hash; the same command rebuilds the same tree.
  `--update` resolves the newest packages and rewrites the lock.

## Install (Windows)

VB-CABLE is included unmodified, with VB-Audio's permission: it is developed by VB-Audio, its official website is
www.vb-cable.com, it is distributed as donationware, and you are welcome to support VB-Audio by a donation or a
licence if you find it useful. When VB-CABLE is missing, the installer runs VB-Audio's own setup silently and offers
a restart at the end. Hi-Fi Cable is not included: when it is missing, a page after the install has a button that
opens its zip on VB-Audio's server in the browser; extract it, run its setup as administrator and restart Windows.
QA403 Control finishes the rest on its next start: in desktop sound mode it makes "CABLE Input" Windows' default
output, and it asks once for administrator permission to rename the cables.

- Without the cables: the window, the input and output ranges, and REW over ASIO401 work.
- VB-CABLE is needed for Windows sound (YouTube, any program) through the QA403.
- Hi-Fi Cable is needed for the QA403 input as a microphone in other programs.
- Installing a cable later: run the installer again ("Only changes") so the cable's devices are renamed.

1. Double-click `QA403Control-Setup-0.1.1.exe` and accept the administrator prompt.
2. If ASIO401 is not installed, its own installer opens during setup: finish it.
3. Start menu: **QA403 Control** (starts the window with `pythonw`, no console).
4. Closing the window leaves a tray icon (click it to open the window); Exit in its right-click menu quits
   entirely, stops the sound bridge and gives back the default output the window replaced.
5. Uninstall: Start menu or Windows Settings > Apps. ASIO401 stays; it has its own uninstaller.

## First test

1. Plug in the QA403 (in a VM: VirtualBox > Devices > USB > the QA403).
2. Open QA403 Control. Top right should read **device found** (not *device not connected*, not *ASIO401 not installed*).
3. Change **Input range** and **Output range**. Open `C:\Users\<you>\ASIO401.toml` in Notepad:
   `fullScaleInputLevelDBV` and `fullScaleOutputLevelDBV` follow the choice.
4. Press **Start REW**. In REW: Preferences > Soundcard > Driver **ASIO**, device **ASIO401**.
   REW must list the QA403 inputs and outputs. A range change takes effect when REW opens the device again.
5. With VB-CABLE installed, **Desktop sound** plays Windows sound through the QA403; the sample rate stays greyed
   out on Windows.

## If something fails

- The window does not open: run `"C:\Program Files\QA403 Control\ucrt64\bin\python.exe" "C:\Program Files\QA403 Control\app\analyzer_control.py"`
  in a command prompt and send the error text.
- *ASIO401 not installed* although it was installed: run `regedit` and check that
  `HKEY_LOCAL_MACHINE\SOFTWARE\ASIO\ASIO401` exists; send what you see.
- *device not connected* with the QA403 plugged in: check the VirtualBox USB filter, then Device Manager.

## Fallback route (build inside Windows)

`build_windows.sh` (MSYS2 UCRT64 shell, PyInstaller) and `analyzer_control.iss` (Inno Setup 6) build the same
installer inside Windows, if the Linux route ever stops working.
