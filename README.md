# QA403 Control

Use the QuantAsylum QA403 audio analyzer as a sound card on Linux and Windows: a control window for the input and
output ranges, a per-channel equalizer and an input high-pass, and room measurements with REW.

![The QA403 Control window on Windows](screenshots/qa403-control-window.png)

## Windows

Download `QA403Control-Setup-<version>.exe` from [Releases](../../releases) and run it. ASIO401 is installed by the
setup when it is missing; in REW choose the ASIO driver ASIO401.

VB-Audio's cables are not included. Install them yourself from [vb-cable.com](https://vb-cable.com) (donationware):
VB-CABLE for Windows sound through the QA403, Hi-Fi Cable for the QA403 as a microphone in other programs. Without
them the window, the ranges and REW work.

Building the installer on Linux: [windows/README.md](windows/README.md).

## Linux

Download `qa403-control_<version>_amd64.deb` from [Releases](../../releases) and install it with a double click,
or with `sudo apt install ./qa403-control_0.1.0_amd64.deb`. It installs the control window (menu entry
**QA403 Control**, command `qa403-control`), the bundled ALSA driver, the sound devices `qa40x` and `qa40x_plug` and
device access; each user's settings and filter files live in `~/.config/qa403-control`. Unplug the analyzer and plug
it in again after the install. Remove it with `sudo apt remove qa403-control`.

From a source clone instead: run `sudo sh install.sh` in the clone; it sets up the same things pointing at the clone.

## License

The tool is under the MIT License ([LICENSE](LICENSE)). The Linux driver in [driver/](driver/) comes from
[QA40x-ALSA-plug](https://github.com/WACKYprog/QA40x-ALSA-plug) and keeps its own GPL-3.0 licence
([driver/license](driver/license)). The third-party parts shipped on Windows are listed in
[windows/NOTICE.txt](windows/NOTICE.txt).

QA403 is a product of QuantAsylum; this project is not affiliated with QuantAsylum, VB-Audio or Steinberg.
