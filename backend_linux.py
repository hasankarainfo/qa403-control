"""Linux back end: the bundled ALSA plugin driver, PipeWire and REW through rew-asound.conf."""
import glob
import json
import os
import shutil
import struct
import subprocess
import threading

from gi.repository import GLib

PLATFORM = "linux"
FEATURES = {"desktop", "eq", "rate", "highpass", "meter"}
RANGE_TOOLTIP = "The driver switches the relays at once."

HERE = os.path.dirname(os.path.abspath(__file__))
# An installed copy (under /usr) keeps the settings and filter files in ~/.config/qa403-control, where its ALSA
# configuration points the driver; a source clone keeps them in its own folder, where install.sh points it.
INSTALLED = HERE.startswith("/usr/")
USER_FOLDER = os.path.join(os.path.expanduser("~"), ".config", "qa403-control")
DATA_FOLDER = USER_FOLDER if INSTALLED else HERE
LEVELS_FILE = os.path.join(DATA_FOLDER, "levels.conf")
REW_SOUND_CONFIG = os.path.join(HERE, "rew-asound.conf")

VENDOR_ID = "16c0"
PRODUCT_ID = "4e39"
OUTPUT_NODE = "qa403-output"
INPUT_NODE = "qa403-input"
METER_RATE = 48000
HARDWARE_RATES = (48000, 96000, 192000)

# Desktop sound rate: "auto" lets PipeWire follow the music (44.1 kHz material goes to 48 kHz,
# the closest rate the hardware has); a number fixes the whole sound system at that rate.
RATE_CHOICES = [
    ("auto", "Auto (follows the music)"),
    ("48000", "48 kHz"),
    ("96000", "96 kHz"),
    ("192000", "192 kHz"),
]

INPUT_RANGES = [
    (0, "+42 dBV (least sensitive)"),
    (1, "+32 dBV"),
    (2, "+22 dBV"),
    (3, "+12 dBV"),
    (4, "+2 dBV"),
    (5, "-8 dBV (most sensitive)"),
]
OUTPUT_RANGES = [
    (0, "-12 dBV (lowest)"),
    (1, "-2 dBV"),
    (2, "+8 dBV"),
    (3, "+18 dBV (highest)"),
]
OUTPUT_CONFIRM_FROM = 2

REW_CANDIDATES = [
    "roomeqwizard",
    os.path.expanduser("~/REW/roomeqwizard"),
    "/opt/REW/roomeqwizard",
    "/opt/roomeqwizard/roomeqwizard",
]


# ---------- settings file ----------

DEFAULT_LEVELS = {"input_range": 0, "output_range": 0, "input_highpass": 1, "sample_rate": "auto"}
LEVEL_KEYS = ("input_range", "output_range", "input_highpass", "sample_rate")


def read_levels():
    values = dict(DEFAULT_LEVELS)
    try:
        with open(LEVELS_FILE, encoding="utf-8") as handle:
            for line in handle:
                key, _, value = line.strip().partition("=")
                if key in ("input_range", "output_range", "input_highpass") and value.isdigit():
                    values[key] = int(value)
                elif key == "sample_rate" and value in dict(RATE_CHOICES):
                    values[key] = value
    except OSError:
        pass
    return values


def write_levels(values):
    """The driver reads the ranges and the input high-pass; the sample rate is this window's own."""
    os.makedirs(DATA_FOLDER, exist_ok=True)
    temporary = LEVELS_FILE + ".tmp"
    with open(temporary, "w", encoding="utf-8") as handle:
        for key in LEVEL_KEYS:
            handle.write("%s=%s\n" % (key, values[key]))
    os.replace(temporary, LEVELS_FILE)


def apply_rate(choice):
    """Sets the PipeWire clock: allowed rates and a forced rate (0 means none)."""
    if choice == "auto":
        allowed, forced = HARDWARE_RATES, 0
    else:
        allowed, forced = (int(choice),), int(choice)
    rates = "[ %s ]" % " ".join(str(rate) for rate in allowed)
    for key, value in (("clock.allowed-rates", rates), ("clock.force-rate", str(forced))):
        subprocess.run(["pw-metadata", "-n", "settings", "0", key, value],
                       capture_output=True, text=True, timeout=10)


# ---------- device and PipeWire ----------

def device_present():
    for folder in glob.glob("/sys/bus/usb/devices/*"):
        try:
            with open(os.path.join(folder, "idVendor")) as vendor, open(os.path.join(folder, "idProduct")) as product:
                if vendor.read().strip() == VENDOR_ID and product.read().strip() == PRODUCT_ID:
                    return True
        except OSError:
            continue
    return False


def analyzer_nodes():
    """Node ids of the analyzer's PipeWire nodes, by node name."""
    try:
        dump = subprocess.run(["pw-dump"], capture_output=True, text=True, timeout=10).stdout
        objects = json.loads(dump or "[]")
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return {}
    found = {}
    for item in objects:
        if item.get("type") != "PipeWire:Interface:Node":
            continue
        props = (item.get("info") or {}).get("props") or {}
        name = props.get("node.name")
        if name in (OUTPUT_NODE, INPUT_NODE):
            found[name] = item["id"]
    return found


def node_properties(factory, name, description, media_class):
    return (
        "{ factory.name=%s node.name=%s node.description=\"%s\" media.class=%s "
        "api.alsa.path=qa40x api.alsa.disable-mmap=true audio.format=S32LE "
        "audio.allowed-rates=[ %s ] audio.channels=2 audio.position=[ FL FR ] object.linger=true }"
        % (factory, name, description, media_class, " ".join(str(rate) for rate in HARDWARE_RATES))
    )


def desktop_on():
    present = analyzer_nodes()
    if OUTPUT_NODE not in present:
        subprocess.run(["pw-cli", "create-node", "adapter",
                        node_properties("api.alsa.pcm.sink", OUTPUT_NODE, "QA403 output", "Audio/Sink")],
                       capture_output=True, text=True, timeout=10)
    if INPUT_NODE not in present:
        subprocess.run(["pw-cli", "create-node", "adapter",
                        node_properties("api.alsa.pcm.source", INPUT_NODE, "QA403 input", "Audio/Source")],
                       capture_output=True, text=True, timeout=10)
    # the analyzer input becomes the system microphone, so every program records from it
    for _ in range(20):
        if INPUT_NODE in subprocess.run(["pactl", "list", "short", "sources"],
                                        capture_output=True, text=True, timeout=10).stdout:
            subprocess.run(["pactl", "set-default-source", INPUT_NODE], capture_output=True, timeout=10)
            return
        GLib.usleep(100000)


def desktop_off():
    for node_id in analyzer_nodes().values():
        subprocess.run(["pw-cli", "destroy", str(node_id)], capture_output=True, text=True, timeout=10)


# ---------- per-channel equalizer ----------
# A PipeWire filter chain in front of the analyzer output: a sink named qa403-eq whose left
# and right channels each run their own parametric filters, read from a filter file per
# channel in the Equalizer APO text format that REW exports (eq/left.txt, eq/right.txt).
# The same files can later hold a crossover filter per driver channel.

EQ_FOLDER = os.path.join(DATA_FOLDER, "eq")
EQ_FILES = {"left": os.path.join(EQ_FOLDER, "left.txt"), "right": os.path.join(EQ_FOLDER, "right.txt")}
EQ_CONFIG = os.path.join(EQ_FOLDER, "qa403-eq.conf")
EQ_SINK = "qa403-eq"
EQ_UNIT = "qa403-eq"
FLAT_FILTER_FILE = "Preamp: 0 dB\n"


def ensure_eq_files():
    os.makedirs(EQ_FOLDER, exist_ok=True)
    for path in EQ_FILES.values():
        if not os.path.exists(path):
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(FLAT_FILTER_FILE)


def write_eq_config():
    """The filter chain configuration; it names the two filter files by absolute path."""
    text = """context.properties = { log.level = 0 }
context.spa-libs = {
    audio.convert.* = audioconvert/libspa-audioconvert
    support.* = support/libspa-support
}
context.modules = [
    { name = libpipewire-module-rt args = { } flags = [ ifexists nofail ] }
    { name = libpipewire-module-protocol-native }
    { name = libpipewire-module-client-node }
    { name = libpipewire-module-adapter }
    { name = libpipewire-module-filter-chain
        args = {
            node.description = "QA403 EQ"
            media.name = "QA403 EQ"
            filter.graph = {
                nodes = [
                    { type = builtin name = eq label = param_eq
                      config = { filename1 = "%s" filename2 = "%s" } }
                ]
                inputs = [ "eq:In 1" "eq:In 2" ]
                outputs = [ "eq:Out 1" "eq:Out 2" ]
            }
            audio.channels = 2
            audio.position = [ FL FR ]
            capture.props = { node.name = "%s" media.class = Audio/Sink }
            playback.props = { node.name = "qa403-eq-output" node.passive = true
                               target.object = "%s" stream.dont-remix = true }
        }
    }
]
""" % (EQ_FILES["left"], EQ_FILES["right"], EQ_SINK, OUTPUT_NODE)
    temporary = EQ_CONFIG + ".tmp"
    with open(temporary, "w", encoding="utf-8") as handle:
        handle.write(text)
    os.replace(temporary, EQ_CONFIG)


def move_streams(from_sink, to_sink):
    """Moves the playing streams from one sink to another, except the chain's own output."""
    def run_json(*arguments):
        output = subprocess.run(["pactl", "-f", "json"] + list(arguments),
                                capture_output=True, text=True, timeout=10).stdout
        try:
            return json.loads(output or "[]")
        except ValueError:
            return []
    sinks = {sink.get("name"): sink.get("index") for sink in run_json("list", "sinks")}
    source_index = sinks.get(from_sink)
    if source_index is None or to_sink not in sinks:
        return
    for stream in run_json("list", "sink-inputs"):
        name = (stream.get("properties") or {}).get("node.name")
        if stream.get("sink") == source_index and name != "qa403-eq-output":
            subprocess.run(["pactl", "move-sink-input", str(stream.get("index")), to_sink],
                           capture_output=True, timeout=10)


def eq_running():
    state = subprocess.run(["systemctl", "--user", "is-active", EQ_UNIT],
                           capture_output=True, text=True, timeout=10).stdout.strip()
    return state == "active"


def eq_on():
    """Starts the filter chain as a user service and makes it the default output."""
    ensure_eq_files()
    write_eq_config()
    eq_off(keep_default=True)
    subprocess.run(["systemd-run", "--user", "--unit=" + EQ_UNIT, "--collect", "--quiet",
                    "pipewire", "-c", EQ_CONFIG], capture_output=True, text=True, timeout=10)
    for _ in range(20):
        if EQ_SINK in subprocess.run(["pactl", "list", "short", "sinks"],
                                     capture_output=True, text=True, timeout=10).stdout:
            subprocess.run(["pactl", "set-default-sink", EQ_SINK], capture_output=True, timeout=10)
            move_streams(OUTPUT_NODE, EQ_SINK)
            return True
        GLib.usleep(100000)
    return False


def eq_off(keep_default=False):
    """Stops the filter chain; playing streams go straight to the analyzer output again."""
    if eq_running():
        move_streams(EQ_SINK, OUTPUT_NODE)
    if not keep_default:
        subprocess.run(["pactl", "set-default-sink", OUTPUT_NODE], capture_output=True, timeout=10)
    subprocess.run(["systemctl", "--user", "stop", EQ_UNIT], capture_output=True, text=True, timeout=10)


def find_rew():
    for candidate in REW_CANDIDATES:
        path = shutil.which(candidate) if os.sep not in candidate else candidate
        if path and os.access(path, os.X_OK):
            return path
    return None


# ---------- level meter (desktop mode only) ----------

class LevelReader:
    """Reads the analyzer input through PipeWire and reports the peak of each channel."""

    BLOCK_FRAMES = 4800

    def __init__(self, on_levels):
        self.on_levels = on_levels
        self.process = None
        self.thread = None

    def start(self):
        if self.process:
            return
        program = shutil.which("parec")
        if not program:
            return
        self.process = subprocess.Popen(
            [program, "--device=" + INPUT_NODE, "--raw", "--format=s32le",
             "--rate=%d" % METER_RATE, "--channels=2", "--latency-msec=50"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()

    def stop(self):
        if self.process:
            self.process.terminate()
            try:
                self.process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self.process.kill()
            self.process = None

    def run(self):
        process = self.process
        size = self.BLOCK_FRAMES * 8
        while process and process.poll() is None:
            data = process.stdout.read(size)
            if not data or len(data) < size:
                break
            samples = struct.unpack("<%di" % (len(data) // 4), data)
            left = max(abs(v) for v in samples[0::2])
            right = max(abs(v) for v in samples[1::2])
            GLib.idle_add(self.on_levels, left / 2 ** 31, right / 2 ** 31)


def share_filter_files():
    """A source clone copies its REW filter files to the user folder once, when that has none, for an installed copy."""
    if INSTALLED:
        return
    target = os.path.join(USER_FOLDER, "eq")
    if any(os.path.exists(os.path.join(target, name)) for name in ("left.txt", "right.txt")):
        return
    sources = [path for path in EQ_FILES.values() if os.path.exists(path)]
    if sources:
        os.makedirs(target, exist_ok=True)
        for path in sources:
            shutil.copy2(path, target)


def startup():
    """Rewrite on every start, so an older file gains the keys added since; share the filter files once."""
    write_levels(read_levels())
    share_filter_files()


def on_open():
    """Switches desktop sound on as if its button were pressed; returns an error text or None."""
    if vm_holders():
        return "In use by the virtual machine."
    if device_present() and not analyzer_nodes():
        desktop_on()
        if not analyzer_nodes():
            return DESKTOP_FAILED
    return None


def on_exit():
    """Exit from the tray menu lets the device go."""
    eq_off(keep_default=True)
    desktop_off()


def start_rew():
    """Frees the device and starts REW; returns (process, message)."""
    program = find_rew()
    if not program:
        return None, "REW not found. Install it, then try again."
    eq_off()
    desktop_off()
    environment = dict(os.environ, ALSA_CONFIG_PATH=REW_SOUND_CONFIG)
    process = subprocess.Popen([program], env=environment, start_new_session=True)
    return process, "In REW choose the device named default for input and output."


def driver_problem():
    """Short text when the driver side is not ready, else None."""
    return None


# ---------- virtual machine hand-over ----------

DESKTOP_FAILED = "PipeWire did not accept the device. Is the one-time setup done?"
DESKTOP_USAGE = "in use by: system sound (input and output)"
VM_PROGRAMS = ("VirtualBoxVM", "VBoxHeadless")
RELEASE_MARK = os.path.join(os.environ.get("XDG_RUNTIME_DIR") or HERE, "qa403-released-for-vm")


def usb_node():
    """The device's node under /dev/bus/usb, or None."""
    for folder in glob.glob("/sys/bus/usb/devices/*"):
        try:
            with open(os.path.join(folder, "idVendor")) as vendor, open(os.path.join(folder, "idProduct")) as product:
                if vendor.read().strip() != VENDOR_ID or product.read().strip() != PRODUCT_ID:
                    continue
            with open(os.path.join(folder, "busnum")) as bus, open(os.path.join(folder, "devnum")) as number:
                return "/dev/bus/usb/%03d/%03d" % (int(bus.read()), int(number.read()))
        except (OSError, ValueError):
            continue
    return None


def vm_holders():
    """(pid, program) of every virtual machine process holding the device's USB node open."""
    node = usb_node()
    if not node:
        return []
    found = []
    for pid in os.listdir("/proc"):
        if not pid.isdigit():
            continue
        try:
            with open("/proc/%s/comm" % pid) as handle:
                program = handle.read().strip()
            if program not in VM_PROGRAMS:
                continue
            folder = "/proc/%s/fd" % pid
            if any(os.readlink(os.path.join(folder, entry)) == node for entry in os.listdir(folder)):
                found.append((pid, program))
        except OSError:
            continue
    return found


def release_for_vm():
    """Removes the PipeWire nodes so the virtual machine gets the device; marks it for the way back."""
    eq_off(keep_default=True)
    desktop_off()
    with open(RELEASE_MARK, "w", encoding="utf-8") as handle:
        handle.write("released\n")
