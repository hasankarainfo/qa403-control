# QA403 Control

Use the QuantAsylum QA403 audio analyzer as a sound card on Linux and Windows: a control window for the input and
output ranges, a per-channel equalizer and an input high-pass, and room measurements with REW.

## Windows

Download `QA403Control-Setup-<version>.exe` from [Releases](../../releases) and run it. ASIO401 is installed by the
setup when it is missing; in REW choose the ASIO driver ASIO401.

VB-Audio's cables are not included. Install them yourself from [vb-cable.com](https://vb-cable.com) (donationware):
VB-CABLE for Windows sound through the QA403, Hi-Fi Cable for the QA403 as a microphone in other programs. Without
them the window, the ranges and REW work.

Building the installer on Linux: [windows/README.md](windows/README.md).

## Linux

Clone the repository and run `sudo sh install.sh`: it installs the bundled ALSA driver, the sound devices `qa40x`
and `qa40x_plug`, device access and a menu entry for the control window.

## License

The tool is under the MIT License ([LICENSE](LICENSE)). The Linux driver in [driver/](driver/) comes from
[QA40x-ALSA-plug](https://github.com/WACKYprog/QA40x-ALSA-plug) and keeps its own GPL-3.0 licence
([driver/license](driver/license)). The third-party parts shipped on Windows are listed in
[windows/NOTICE.txt](windows/NOTICE.txt).

QA403 is a product of QuantAsylum; this project is not affiliated with QuantAsylum, VB-Audio or Steinberg.
