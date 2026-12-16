# QA403 Control on Windows

## Build (in the Windows VM, once per release)

1. Install MSYS2 from https://www.msys2.org and Inno Setup 6 from https://jrsoftware.org/isdl.php (default folders).
2. Copy the whole `SpeakerLab/lab/analyzer/` folder into the VM, e.g. to `C:\analyzer`.
3. Open **MSYS2 UCRT64** from the Start menu and run:

   ```
   cd /c/analyzer/windows
   bash build_windows.sh
   ```

   It installs GTK 3, Python and PyGObject with pacman, PyInstaller, downloads the latest ASIO401 release
   (unmodified, with its LICENSE.txt), freezes the window and builds the installer.
   A fixed ASIO401 release: `ASIO401_TAG=<tag> bash build_windows.sh`.
4. The result: `C:\analyzer\windows\build\output\QA403Control-Setup-0.1.0.exe`.

## Install

1. Double-click `QA403Control-Setup-0.1.0.exe` and accept the administrator prompt.
2. If ASIO401 is not installed, its own installer opens during setup: finish it.
3. Start menu: **SpeakerLab > QA403 Control**.

## First test

1. Plug in the QA403 (and pass it to the VM: VirtualBox > Devices > USB > the QA403).
2. Open QA403 Control. Top right should read **device found** (not *device not connected*, not *ASIO401 not installed*).
3. Change **Input range** and **Output range**. Open `C:\Users\<you>\ASIO401.toml` in Notepad:
   `fullScaleInputLevelDBV` and `fullScaleOutputLevelDBV` follow the choice.
4. Press **Start REW**. In REW: Preferences > Soundcard > Driver **ASIO**, device **ASIO401**.
   REW must list the QA403 inputs and outputs. A range change takes effect when REW opens the device again.
5. Desktop sound, EQ, sample rate, high-pass and the level meter are greyed out on Windows for now.

## If something fails

- Build stops at step 2 (PyInstaller): send the last 30 lines of the shell.
- *ASIO401 not installed* although it was installed: run `regedit` and check that
  `HKEY_LOCAL_MACHINE\SOFTWARE\ASIO\ASIO401` exists; send what you see.
- *device not connected* with the QA403 plugged in: check the VirtualBox USB filter, then Device Manager.
