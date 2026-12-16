#!/bin/sh
# One-time system setup for the analyzer as a sound card. Run with: sudo sh install.sh
# Everything it installs points back into this folder, so a rebuild of the driver needs no reinstall.
set -e

HERE="$(cd "$(dirname "$0")" && pwd)"
PLUGIN_DIR=/usr/lib/x86_64-linux-gnu/alsa-lib
PLUGIN_NAME=libasound_module_pcm_qa40x.so

if [ "$(id -u)" != "0" ]; then
    echo "run with sudo: sudo sh $0"
    exit 1
fi

# 1. Offline packages, when the bundle carries them (packages/*.deb).
if ls "$HERE"/packages/*.deb >/dev/null 2>&1; then
    dpkg -i "$HERE"/packages/*.deb
fi

# 2. Build the driver when the bundled build is missing and a compiler is present.
if [ ! -f "$HERE/driver/$PLUGIN_NAME" ]; then
    make -C "$HERE/driver"
fi

# 3. Device access for the logged-in user (must sort before the seat rules numbered 73).
cat > /etc/udev/rules.d/70-qa40x.rules <<'RULE'
SUBSYSTEM=="usb", ATTR{idVendor}=="16c0", ATTR{idProduct}=="4e39", TAG+="uaccess"
RULE
rm -f /etc/udev/rules.d/99-qa40x.rules
udevadm control --reload-rules
udevadm trigger --subsystem-match=usb --attr-match=idVendor=16c0

# 4. The driver, linked into the system sound plugin folder.
ln -sf "$HERE/driver/$PLUGIN_NAME" "$PLUGIN_DIR/$PLUGIN_NAME"

# 5. The sound devices: qa40x (raw, 32-bit stereo) and qa40x_plug (converts formats).
cat > /etc/alsa/conf.d/60-qa40x.conf <<CONF
pcm.qa40x {
    type qa40x
    control_file "$HERE/levels.conf"
    hint.description "QA403 analyzer"
}

pcm.qa40x_plug {
    type plug
    slave.pcm "qa40x"
    hint.description "QA403 analyzer (format conversion)"
}
CONF

# 6. Start menu entry for the control window.
cat > /usr/share/applications/qa403-control.desktop <<DESKTOP
[Desktop Entry]
Type=Application
Name=QA403 Control
Comment=Switch the analyzer between desktop sound and direct measurement, set its ranges
Exec=python3 $HERE/analyzer_control.py
Icon=$HERE/qa403_icon.svg
Terminal=false
Categories=AudioVideo;Audio;
DESKTOP

# 7. A user service that lets the analyzer go when a virtual machine takes it, and takes it back after.
TARGET_USER="${SUDO_USER:-}"
if [ -n "$TARGET_USER" ]; then
    USER_HOME="$(getent passwd "$TARGET_USER" | cut -d: -f6)"
    USER_RUNTIME="/run/user/$(id -u "$TARGET_USER")"
    UNIT_DIR="$USER_HOME/.config/systemd/user"
    sudo -u "$TARGET_USER" mkdir -p "$UNIT_DIR"
    sudo -u "$TARGET_USER" tee "$UNIT_DIR/qa403-usb-watch.service" >/dev/null <<UNIT
[Unit]
Description=QA403: let the analyzer go when a virtual machine takes it

[Service]
ExecStart=/usr/bin/python3 $HERE/usb_watcher.py
Restart=on-failure
RestartSec=2

[Install]
WantedBy=default.target
UNIT
    sudo -u "$TARGET_USER" XDG_RUNTIME_DIR="$USER_RUNTIME" systemctl --user daemon-reload
    sudo -u "$TARGET_USER" XDG_RUNTIME_DIR="$USER_RUNTIME" systemctl --user enable --now qa403-usb-watch.service
fi

echo "done: unplug the analyzer and plug it in again, then open QA403 Control"
