#!/usr/bin/env python3
"""Builds the Windows installer on Linux: MSYS2 UCRT64 packages unpacked into a portable tree, packed by NSIS.

Usage: python3 cross_build.py --cache <download folder> [--update]
The first run (or --update) resolves the package set from the MSYS2 database and writes packages-lock.json;
every later run downloads exactly the pinned files, checks their sha256 and rebuilds the same tree.
"""
import argparse
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import urllib.request
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.dirname(HERE)
BUILD = os.path.join(HERE, "build")
TREE = os.path.join(BUILD, "tree")
OUTPUT = os.path.join(BUILD, "output")
LOCK = os.path.join(HERE, "packages-lock.json")
NSIS_SCRIPT = os.path.join(HERE, "analyzer_control.nsi")

REPOSITORY = "https://repo.msys2.org/mingw/ucrt64/"
DATABASE = "ucrt64.db"
PREFIX = "mingw-w64-ucrt-x86_64-"
ROOTS = ["python", "gtk3", "python-gobject", "libusb", "python-numpy"]
ASIO401_API = "https://api.github.com/repos/dechamps/ASIO401/releases/latest"
ASIO401_LICENSE = "https://raw.githubusercontent.com/dechamps/ASIO401/%s/LICENSE.txt"
VB_DOWNLOADS = "https://download.vb-audio.com/Download_CABLE/"
VBCABLE_ARCHIVE = "VBCABLE_Driver_Pack46.zip"
HIFI_ARCHIVE = "HiFiCableAsioBridgeSetup_v1007.zip"
VBCABLE_DIR = os.path.join(BUILD, "vbcable")
USER_AGENT = "speakerlab-cross-build"

APP_FILES = ["analyzer_control.py", "backend_windows.py", "audio_bridge.py", "qa403_usb.py", "wasapi.py", "rew_filters.py"]
LICENSE_FILES = ["LICENSE", "NOTICE.txt", "packages-lock.json"]
SKIPPED = re.compile(
    r"^ucrt64/(include/|share/(doc|man|info|gtk-doc|locale)/|lib/(cmake|pkgconfig)/|lib/python3[^/]*/test/)"
    r"|^ucrt64/lib/.*\.a$")


def fetch(url):
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=120) as response:
        return response.read()


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def cached(cache, name, url, expected=None):
    """Returns the path of a downloaded file, fetching it when missing or when its hash differs."""
    path = os.path.join(cache, name)
    if os.path.exists(path):
        with open(path, "rb") as handle:
            if expected is None or sha256(handle.read()) == expected:
                return path
    data = fetch(url)
    if expected is not None and sha256(data) != expected:
        sys.exit("sha256 mismatch: " + url)
    with open(path + ".part", "wb") as handle:
        handle.write(data)
    os.replace(path + ".part", path)
    return path


def unzstd(path):
    return subprocess.run(["zstd", "-dc", path], capture_output=True, check=True).stdout


# ---------- package resolution ----------

def read_database(cache):
    path = cached(cache, DATABASE, REPOSITORY + DATABASE)
    with open(path, "rb") as handle:
        raw = handle.read()
    data = unzstd(path) if raw[:4] == b"\x28\xb5\x2f\xfd" else raw
    packages, provides = {}, {}
    with tarfile.open(fileobj=io.BytesIO(data)) as archive:
        for member in archive:
            if not member.name.endswith("/desc"):
                continue
            fields, key = {}, None
            for line in archive.extractfile(member).read().decode("utf-8").splitlines():
                if line.startswith("%") and line.endswith("%"):
                    key = line.strip("%")
                    fields[key] = []
                elif line and key:
                    fields[key].append(line)
            name = fields["NAME"][0]
            packages[name] = fields
            for item in fields.get("PROVIDES", []):
                provides.setdefault(re.split(r"[<>=]", item)[0], name)
    return packages, provides


def resolve(packages, provides):
    wanted, queue = [], [PREFIX + root for root in ROOTS]
    while queue:
        dependency = re.split(r"[<>=]", queue.pop(0))[0]
        name = dependency if dependency in packages else provides.get(dependency)
        if name is None:
            sys.exit("unresolved dependency: " + dependency)
        if name in wanted:
            continue
        wanted.append(name)
        queue.extend(packages[name].get("DEPENDS", []))
    return [{"name": name,
             "version": packages[name]["VERSION"][0],
             "filename": packages[name]["FILENAME"][0],
             "sha256": packages[name]["SHA256SUM"][0]} for name in sorted(wanted)]


def resolve_asio401(cache):
    release = json.loads(fetch(ASIO401_API))
    assets = [a for a in release["assets"] if a["name"].lower().endswith(".exe")]
    if not assets:
        sys.exit("no .exe installer in ASIO401 release " + release["tag_name"])
    asset = assets[0]
    path = cached(cache, asset["name"], asset["browser_download_url"])
    with open(path, "rb") as handle:
        digest = sha256(handle.read())
    return {"tag": release["tag_name"], "installer": asset["name"], "url": asset["browser_download_url"],
            "sha256": digest, "license_url": ASIO401_LICENSE % release["tag_name"]}


def resolve_vb_audio(cache, archive):
    """Pins one of VB-Audio's packs by its download address and sha256."""
    url = VB_DOWNLOADS + archive
    path = cached(cache, archive, url)
    with open(path, "rb") as handle:
        digest = sha256(handle.read())
    return {"archive": archive, "url": url, "sha256": digest}


def extend_lock(lock, cache):
    """Adds new roots and VB-Audio's packs to an existing lock; packages already pinned keep their version."""
    roots = [PREFIX + root for root in ROOTS]
    if lock.get("roots") != roots:
        packages, provides = read_database(cache)
        pinned = {package["name"]: package for package in lock["packages"]}
        lock["packages"] = [pinned.get(p["name"], p) for p in resolve(packages, provides)]
        lock["roots"] = roots
    lock.pop("scream", None)
    if "vbcable" not in lock:
        lock["vbcable"] = resolve_vb_audio(cache, VBCABLE_ARCHIVE)
    if "hificable" not in lock:
        lock["hificable"] = resolve_vb_audio(cache, HIFI_ARCHIVE)
    return lock


def write_lock(lock):
    text = json.dumps(lock, indent=2, ensure_ascii=False) + "\n"
    json.loads(text)
    with open(LOCK + ".tmp", "w", encoding="utf-8") as handle:
        handle.write(text)
    os.replace(LOCK + ".tmp", LOCK)


# ---------- the tree ----------

OWNERS = {}


def unpack(path, tree):
    data = unzstd(path)
    with tarfile.open(fileobj=io.BytesIO(data)) as archive:
        for member in archive:
            if not member.name.startswith("ucrt64/") or SKIPPED.search(member.name):
                continue
            archive.extract(member, tree, filter="tar")
            OWNERS[member.name] = os.path.basename(path)


def build_tree(lock, cache):
    if os.path.isdir(TREE):
        shutil.rmtree(TREE)
    os.makedirs(TREE)
    for package in lock["packages"]:
        path = cached(cache, package["filename"], REPOSITORY + package["filename"], package["sha256"])
        unpack(path, TREE)
    schemas = os.path.join(TREE, "ucrt64", "share", "glib-2.0", "schemas")
    if os.path.isdir(schemas) and shutil.which("glib-compile-schemas"):
        subprocess.run(["glib-compile-schemas", schemas], check=True)
    app = os.path.join(TREE, "app")
    os.makedirs(app)
    for name in APP_FILES:
        shutil.copy2(os.path.join(TOOL, name), app)
    licenses = os.path.join(TREE, "licenses")
    os.makedirs(licenses)
    for name in LICENSE_FILES:
        shutil.copy2(os.path.join(HERE, name), licenses)
    asio = lock["asio401"]
    license_path = cached(cache, "ASIO401-%s-LICENSE.txt" % asio["tag"], asio["license_url"])
    shutil.copy2(license_path, os.path.join(licenses, "ASIO401-LICENSE.txt"))
    vbcable = lock["vbcable"]
    archive = cached(cache, vbcable["archive"], vbcable["url"], vbcable["sha256"])
    if os.path.isdir(VBCABLE_DIR):
        shutil.rmtree(VBCABLE_DIR)
    with zipfile.ZipFile(archive) as bundle:
        bundle.extractall(VBCABLE_DIR)
    shutil.copy2(os.path.join(VBCABLE_DIR, "readme.txt"), os.path.join(licenses, "VB-CABLE-readme.txt"))
    hifi = lock["hificable"]
    cached(cache, hifi["archive"], hifi["url"], hifi["sha256"])


def nsis_text(text):
    return text.replace("$", "$$")


def write_file_list():
    """Writes build/install-manifest.ini (size and sha256 per file, a hash per unit) and build/files.nsh,
    which installs unit by unit; a unit is one package, the app, the licences or the build's own files."""
    units = {}
    for folder, _folders, names in os.walk(TREE):
        for name in names:
            full = os.path.join(folder, name)
            relative = os.path.relpath(full, TREE).replace(os.sep, "/")
            with open(full, "rb") as handle:
                digest = sha256(handle.read())
            unit = OWNERS.get(relative) or ("generated" if relative.startswith("ucrt64/") else relative.split("/")[0])
            units.setdefault(unit, []).append((relative, os.path.getsize(full), digest))
    manifest = ["[units]"]
    files = ["[files]"]
    script = []
    for index, (unit, entries) in enumerate(sorted(units.items())):
        entries.sort()
        unit_hash = sha256("\n".join("%s %d %s" % entry for entry in entries).encode("utf-8"))
        manifest.append("%s=%s" % (unit, unit_hash))
        files.extend("%s=%d %s" % (relative.replace("/", "\\"), size, digest) for relative, size, digest in entries)
        probe, probe_size = entries[0][0].replace("/", "\\"), entries[0][1]
        script += ['StrCpy $1 "%s"' % nsis_text(unit), 'StrCpy $2 "%s"' % unit_hash,
                   'StrCpy $3 "%s"' % nsis_text(probe), 'StrCpy $4 "%d"' % probe_size,
                   "Call UnitNeeded", "StrCmp $0 1 0 unit_skip_%d" % index,
                   'DetailPrint "Writing %s"' % nsis_text(unit)]
        current = None
        for relative, _size, _digest in entries:
            folder = os.path.dirname(relative)
            if folder != current:
                target = "$INSTDIR\\" + nsis_text(folder.replace("/", "\\")) if folder else "$INSTDIR"
                script.append('SetOutPath "%s"' % target)
                current = folder
            script.append('File "%s"' % nsis_text(os.path.join(TREE, relative)))
        script.append("unit_skip_%d:" % index)
    for path, lines in ((os.path.join(BUILD, "install-manifest.ini"), manifest + files),
                        (os.path.join(BUILD, "files.nsh"), script)):
        with open(path + ".tmp", "w", encoding="utf-8") as handle:
            handle.write("\n".join(lines) + "\n")
        os.replace(path + ".tmp", path)
    print("manifest:", len(files) - 1, "files in", len(units), "units")


ICON_SIZES = (16, 32, 48, 256)


def write_icon():
    """Copies the SVG icon into the tree and renders it into app/qa403.ico (one PNG image per size)."""
    import struct
    import gi
    gi.require_version("GdkPixbuf", "2.0")
    from gi.repository import GdkPixbuf
    source = os.path.join(TOOL, "qa403_icon.svg")
    app = os.path.join(TREE, "app")
    shutil.copy2(source, app)
    images = []
    for size in ICON_SIZES:
        pixbuf = GdkPixbuf.Pixbuf.new_from_file_at_size(source, size, size)
        _ok, data = pixbuf.save_to_bufferv("png", [], [])
        images.append((size, bytes(data)))
    directory, blobs = b"", b""
    offset = 6 + 16 * len(images)
    for size, data in images:
        directory += struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(data), offset + len(blobs))
        blobs += data
    target = os.path.join(app, "qa403.ico")
    with open(target + ".tmp", "wb") as handle:
        handle.write(struct.pack("<HHH", 0, 1, len(images)) + directory + blobs)
    os.replace(target + ".tmp", target)


def run_makensis(lock, cache):
    write_icon()
    os.makedirs(OUTPUT, exist_ok=True)
    hifi = lock["hificable"]
    shutil.copy2(cached(cache, hifi["archive"], hifi["url"], hifi["sha256"]), os.path.join(OUTPUT, hifi["archive"]))
    write_file_list()
    os.makedirs(OUTPUT, exist_ok=True)
    asio = lock["asio401"]
    setup = cached(cache, asio["installer"], asio["url"], asio["sha256"])
    outfile = os.path.join(OUTPUT, "QA403Control-Setup-%s.exe" % lock["app_version"])
    result = subprocess.run(["makensis", "-V3", "-DTREE=" + TREE, "-DASIO401_SETUP=" + setup,
                             "-DVBCABLE_DIR=" + VBCABLE_DIR,
                             "-DHIFI_URL=" + lock["hificable"]["url"],
                             "-DHIFI_SHA256=" + lock["hificable"]["sha256"],
                             "-DHIFI_ARCHIVE=" + lock["hificable"]["archive"],
                             "-DAPP_VERSION=" + lock["app_version"], "-DOUTFILE=" + outfile, NSIS_SCRIPT],
                            capture_output=True, text=True)
    sys.stdout.write(result.stdout[-3000:])
    sys.stderr.write(result.stderr)
    if result.returncode != 0:
        sys.exit("makensis failed")
    print("installer:", outfile, os.path.getsize(outfile), "bytes")


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--cache", required=True, help="download folder, outside the repository")
    parser.add_argument("--update", action="store_true", help="resolve the newest packages and rewrite the lock")
    arguments = parser.parse_args()
    cache = os.path.abspath(arguments.cache)
    os.makedirs(cache, exist_ok=True)
    if arguments.update or not os.path.exists(LOCK):
        packages, provides = read_database(cache)
        lock = {"app_version": "0.1.0", "repository": REPOSITORY, "roots": [PREFIX + r for r in ROOTS],
                "packages": resolve(packages, provides), "asio401": resolve_asio401(cache),
                "vbcable": resolve_vb_audio(cache, VBCABLE_ARCHIVE),
                "hificable": resolve_vb_audio(cache, HIFI_ARCHIVE)}
        write_lock(lock)
        print("lock written:", len(lock["packages"]), "packages")
    with open(LOCK, encoding="utf-8") as handle:
        lock = json.load(handle)
    before = json.dumps(lock, sort_keys=True)
    lock = extend_lock(lock, cache)
    if json.dumps(lock, sort_keys=True) != before:
        write_lock(lock)
        print("lock extended:", len(lock["packages"]), "packages,", lock["vbcable"]["archive"], lock["hificable"]["archive"])
    build_tree(lock, cache)
    run_makensis(lock, cache)


if __name__ == "__main__":
    main()
