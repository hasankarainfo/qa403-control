#!/usr/bin/env python3
"""Builds linux/build/output/qa403-control_<version>_amd64.deb from this repository, as the normal user (no sudo).

The package installs the control window, the bundled ALSA driver, the sound devices qa40x and qa40x_plug, device
access for the logged-in user and a menu entry; each user's settings live in ~/.config/qa403-control.
"""
import os
import re
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
BUILD = os.path.join(HERE, "build")
STAGE = os.path.join(BUILD, "package")
OUTPUT = os.path.join(BUILD, "output")

PACKAGE = "qa403-control"
VERSION = "0.1.1"
ARCHITECTURE = "amd64"
TOOL_DIR = "usr/lib/qa403-control"
PLUGIN = "libasound_module_pcm_qa40x.so"
PLUGIN_DIR = "usr/lib/x86_64-linux-gnu/alsa-lib"
TOOL_FILES = ["analyzer_control.py", "backend_linux.py", "rew_filters.py", "qa403_icon.svg"]

# Read from the code: the window imports gi (GTK 3) and runs pw-dump, pw-cli, pw-metadata, pipewire (the
# equalizer's filter chain module), pactl, parec, systemctl and systemd-run; the driver links libasound and libusb.
DEPENDS = [
    "python3 (>= 3.8)",
    "python3-gi",
    "gir1.2-gtk-3.0",
    "gir1.2-ayatanaappindicator3-0.1",
    "libasound2t64 | libasound2",
    "libusb-1.0-0",
    "pipewire-bin",
    "libpipewire-0.3-modules",
    "pulseaudio-utils",
    "systemd",
]

USER_CONTROL_FILE = """{
        @func concat
        strings [
            { @func getenv vars [ HOME ] default "" }
            "/.config/qa403-control/levels.conf"
        ]
    }"""

ALSA_CONF = """# QA403 analyzer: qa40x (raw, 32-bit stereo) and qa40x_plug (converts formats). The driver reads the ranges
# from the control file in the home folder of the user whose program opens the device.
pcm.qa40x {
    type qa40x
    control_file %s
    hint.description "QA403 analyzer"
}

pcm.qa40x_plug {
    type plug
    slave.pcm "qa40x"
    hint.description "QA403 analyzer (format conversion)"
}
""" % USER_CONTROL_FILE

UDEV_RULE = 'SUBSYSTEM=="usb", ATTR{idVendor}=="16c0", ATTR{idProduct}=="4e39", TAG+="uaccess"\n'

LAUNCHER = """#!/bin/sh
exec python3 /usr/lib/qa403-control/analyzer_control.py "$@"
"""

DESKTOP = """[Desktop Entry]
Type=Application
Name=QA403 Control
Comment=Switch the analyzer between desktop sound and direct measurement, set its ranges
Exec=qa403-control
Icon=qa403-control
Terminal=false
Categories=AudioVideo;Audio;
"""

AUTOSTART = """[Desktop Entry]
Type=Application
Name=QA403 Control
Comment=Starts QA403 Control in the tray with desktop sound
Exec=qa403-control --tray
Icon=qa403-control
Terminal=false
"""

UDEV_RELOAD = """#!/bin/sh
set -e
if command -v udevadm >/dev/null 2>&1; then
    udevadm control --reload-rules || true
    udevadm trigger --subsystem-match=usb --attr-match=idVendor=16c0 || true
fi
"""

DESCRIPTION = """Description: control window for the QuantAsylum QA403 used as a sound card
 Sets the QA403's input and output ranges, a per-channel equalizer and the input
 high-pass, switches between desktop sound through PipeWire and direct measurement
 with REW, and installs the bundled ALSA driver and the qa40x sound devices."""


def write(relative, text, mode=0o644):
    path = os.path.join(STAGE, relative)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)
    os.chmod(path, mode)


def copy(source, relative, mode=0o644):
    path = os.path.join(STAGE, relative)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    shutil.copyfile(source, path)
    os.chmod(path, mode)


def rew_config():
    """The direct-mode configuration with its control file in the user's folder."""
    with open(os.path.join(ROOT, "rew-asound.conf"), encoding="utf-8") as handle:
        text = handle.read()
    text, count = re.subn(r'control_file\s+"[^"]*"', lambda _match: "control_file " + USER_CONTROL_FILE, text)
    if count != 1:
        sys.exit("rew-asound.conf: expected one control_file line, found %d" % count)
    return text


def driver():
    path = os.path.join(ROOT, "driver", PLUGIN)
    if not os.path.exists(path):
        subprocess.run(["make", "-C", os.path.join(ROOT, "driver")], check=True)
    return path


def installed_size_kb():
    total = 0
    for folder, _folders, names in os.walk(STAGE):
        if os.path.relpath(folder, STAGE).split(os.sep)[0] == "DEBIAN":
            continue
        total += sum(os.path.getsize(os.path.join(folder, name)) for name in names)
    return (total + 1023) // 1024


def main():
    os.umask(0o022)
    if os.path.isdir(STAGE):
        shutil.rmtree(STAGE)
    for name in TOOL_FILES:
        copy(os.path.join(ROOT, name), os.path.join(TOOL_DIR, name))
    write(os.path.join(TOOL_DIR, "rew-asound.conf"), rew_config())
    copy(driver(), os.path.join(PLUGIN_DIR, PLUGIN))
    write("usr/lib/udev/rules.d/70-qa40x.rules", UDEV_RULE)
    write("etc/alsa/conf.d/60-qa40x.conf", ALSA_CONF)
    write("usr/bin/qa403-control", LAUNCHER, 0o755)
    write("usr/share/applications/qa403-control.desktop", DESKTOP)
    write("etc/xdg/autostart/qa403-control.desktop", AUTOSTART)
    copy(os.path.join(ROOT, "qa403_icon.svg"), "usr/share/icons/hicolor/scalable/apps/qa403-control.svg")
    with open(os.path.join(ROOT, "LICENSE"), encoding="utf-8") as handle:
        notice = "QA403 Control, MIT License:\n\n" + handle.read()
    with open(os.path.join(ROOT, "driver", "license"), encoding="utf-8") as handle:
        notice += "\n\nThe ALSA driver " + PLUGIN + " (from QA40x-ALSA-plug), GPL-3.0:\n\n" + handle.read()
    write("usr/share/doc/qa403-control/copyright", notice)

    write("DEBIAN/control", "\n".join([
        "Package: " + PACKAGE,
        "Version: " + VERSION,
        "Architecture: " + ARCHITECTURE,
        "Maintainer: QA403 Control contributors",
        "Section: sound",
        "Priority: optional",
        "Installed-Size: %d" % installed_size_kb(),
        "Depends: " + ", ".join(DEPENDS),
        DESCRIPTION,
    ]) + "\n")
    write("DEBIAN/conffiles", "/etc/alsa/conf.d/60-qa40x.conf\n/etc/xdg/autostart/qa403-control.desktop\n")
    write("DEBIAN/postinst", UDEV_RELOAD, 0o755)
    write("DEBIAN/postrm", UDEV_RELOAD, 0o755)

    os.makedirs(OUTPUT, exist_ok=True)
    target = os.path.join(OUTPUT, "%s_%s_%s.deb" % (PACKAGE, VERSION, ARCHITECTURE))
    subprocess.run(["dpkg-deb", "--root-owner-group", "--build", STAGE, target], check=True)
    print("package:", target, os.path.getsize(target), "bytes")


if __name__ == "__main__":
    main()
