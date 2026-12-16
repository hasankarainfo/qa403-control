#!/usr/bin/env bash
# Builds the Windows installer QA403Control-Setup-<version>.exe.
# Run inside the MSYS2 UCRT64 shell: bash build_windows.sh
# Needs MSYS2 (msys2.org) and Inno Setup 6 (jrsoftware.org) installed; ISCC may point elsewhere.
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
TOOL="$(cd "$HERE/.." && pwd)"
BUILD="$HERE/build"
REDIST="$BUILD/redist"
ISCC="${ISCC:-/c/Program Files (x86)/Inno Setup 6/ISCC.exe}"
ASIO401_TAG="${ASIO401_TAG:-latest}"
PREFIX=mingw-w64-ucrt-x86_64

if [ "${MSYSTEM:-}" != "UCRT64" ]; then
    echo "open the MSYS2 UCRT64 shell and run this again"
    exit 1
fi
if [ ! -x "$ISCC" ]; then
    echo "Inno Setup 6 not found at: $ISCC"
    exit 1
fi
mkdir -p "$REDIST"

echo "== 1. GTK 3, Python, PyGObject"
pacman -S --needed --noconfirm "$PREFIX-gtk3" "$PREFIX-python" "$PREFIX-python-gobject" \
    "$PREFIX-python-pip" "$PREFIX-gcc" curl

echo "== 2. PyInstaller (the MSYS2 package, else pip in a venv over the system packages)"
if ! pacman -S --needed --noconfirm "$PREFIX-pyinstaller"; then
    python -m venv --system-site-packages "$BUILD/venv"
    # shellcheck disable=SC1091
    . "$BUILD/venv/bin/activate"
    pip install --upgrade pyinstaller
fi

echo "== 3. ASIO401, unmodified, from its GitHub release ($ASIO401_TAG)"
if [ "$ASIO401_TAG" = "latest" ]; then
    api=https://api.github.com/repos/dechamps/ASIO401/releases/latest
else
    api=https://api.github.com/repos/dechamps/ASIO401/releases/tags/$ASIO401_TAG
fi
curl -fsSL "$api" -o "$REDIST/release.json"
read -r tag url < <(python - "$REDIST/release.json" <<'PY'
import json, sys
release = json.load(open(sys.argv[1], encoding="utf-8"))
assets = [a for a in release.get("assets", []) if a["name"].lower().endswith(".exe")]
if not assets:
    sys.exit("no .exe installer in ASIO401 release " + release.get("tag_name", "?"))
print(release["tag_name"], assets[0]["browser_download_url"])
PY
)
curl -fL "$url" -o "$REDIST/ASIO401-setup.exe"
curl -fL "https://raw.githubusercontent.com/dechamps/ASIO401/$tag/LICENSE.txt" -o "$REDIST/ASIO401-LICENSE.txt"
echo "$tag $url" > "$REDIST/ASIO401-source.txt"
sha256sum "$REDIST/ASIO401-setup.exe" | tee -a "$REDIST/ASIO401-source.txt"

echo "== 4. The window as a frozen app (dist/QA403Control)"
pyinstaller --noconfirm --clean --windowed --name QA403Control \
    --paths "$TOOL" --hidden-import backend_windows \
    --distpath "$BUILD/dist" --workpath "$BUILD/work" --specpath "$BUILD" \
    "$TOOL/analyzer_control.py"

echo "== 5. The installer"
MSYS2_ARG_CONV_EXCL='*' "$ISCC" \
    "/DSourceDir=$(cygpath -w "$BUILD/dist/QA403Control")" \
    "/DRedistDir=$(cygpath -w "$REDIST")" \
    "/DNoticeFile=$(cygpath -w "$HERE/NOTICE.txt")" \
    "/O$(cygpath -w "$BUILD/output")" \
    "$(cygpath -w "$HERE/analyzer_control.iss")"

echo "done: $(ls "$BUILD"/output/*.exe)"
