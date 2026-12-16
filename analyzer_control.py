#!/usr/bin/env python3
"""Control window for the QA403 analyzer used as a sound card.

Desktop sound: the analyzer is added to PipeWire as an input and an output, so the system
sound settings and every program can use it.
Direct: the PipeWire nodes are removed, the USB device is free, and the measurement program
(REW) opens it itself through the sound configuration in rew-asound.conf.
The ranges are written to levels.conf; the driver re-reads it and switches the relays at once.
"""
import glob
import json
import math
import os
import shutil
import struct
import subprocess
import threading

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import GLib, Gtk  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
LEVELS_FILE = os.path.join(HERE, "levels.conf")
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

EQ_FOLDER = os.path.join(HERE, "eq")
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


def to_decibels(fraction):
    return 20 * math.log10(fraction) if fraction > 0 else -150.0


# ---------- window ----------

class ControlWindow(Gtk.Window):
    METER_FLOOR_DB = -100.0

    def __init__(self):
        super().__init__(title="QA403 Control")
        self.set_border_width(16)
        self.set_default_size(460, 0)
        self.rew_process = None
        self.updating = False
        self.reader = LevelReader(self.show_levels)

        grid = Gtk.Grid(column_spacing=12, row_spacing=10)
        self.add(grid)

        self.device_label = Gtk.Label(xalign=1)
        title = Gtk.Label(xalign=0)
        title.set_markup("<b>Analyzer Control</b>")
        grid.attach(title, 0, 0, 2, 1)
        grid.attach(self.device_label, 2, 0, 1, 1)

        grid.attach(Gtk.Label(label="Mode", xalign=0), 0, 1, 1, 1)
        self.desktop_button = Gtk.RadioButton.new_with_label(None, "Desktop sound")
        self.direct_button = Gtk.RadioButton.new_with_label_from_widget(self.desktop_button, "Direct (REW)")
        for button in (self.desktop_button, self.direct_button):
            button.set_mode(False)
            button.connect("toggled", self.on_mode)
        mode_box = Gtk.Box(spacing=6)
        mode_box.pack_start(self.desktop_button, True, True, 0)
        mode_box.pack_start(self.direct_button, True, True, 0)
        grid.attach(mode_box, 1, 1, 2, 1)

        self.usage_label = Gtk.Label(xalign=0)
        grid.attach(self.usage_label, 1, 2, 2, 1)

        levels = read_levels()
        grid.attach(Gtk.Label(label="Input range", xalign=0), 0, 3, 1, 1)
        self.input_combo = self.range_combo(INPUT_RANGES, levels["input_range"])
        grid.attach(self.input_combo, 1, 3, 2, 1)
        grid.attach(Gtk.Label(label="Output range", xalign=0), 0, 4, 1, 1)
        self.output_combo = self.range_combo(OUTPUT_RANGES, levels["output_range"])
        grid.attach(self.output_combo, 1, 4, 2, 1)
        self.output_choice = levels["output_range"]
        self.levels = levels

        grid.attach(Gtk.Label(label="Input high-pass", xalign=0), 0, 11, 1, 1)
        self.highpass_switch = Gtk.Switch(active=bool(levels["input_highpass"]), halign=Gtk.Align.START)
        self.highpass_switch.connect("notify::active", self.on_highpass)
        grid.attach(self.highpass_switch, 1, 11, 1, 1)
        grid.attach(Gtk.Label(label="2 Hz", xalign=1), 2, 11, 1, 1)

        grid.attach(Gtk.Label(label="Input level", xalign=0), 0, 5, 1, 1)
        # The meter keeps the sound system running at its own rate, which stops the automatic
        # rate from following the music; so it is a switch, off by default.
        self.meter_switch = Gtk.Switch(active=False, halign=Gtk.Align.START)
        self.meter_switch.connect("notify::active", lambda *_: self.refresh())
        grid.attach(self.meter_switch, 1, 5, 1, 1)
        self.meters = []
        for row, name in ((6, "Left"), (7, "Right")):
            grid.attach(Gtk.Label(label=name, xalign=0), 0, row, 1, 1)
            bar = Gtk.LevelBar(min_value=0.0, max_value=1.0, hexpand=True)
            value_label = Gtk.Label(label="no data", xalign=1, width_chars=10)
            grid.attach(bar, 1, row, 1, 1)
            grid.attach(value_label, 2, row, 1, 1)
            self.meters.append((bar, value_label))

        self.rew_button = Gtk.Button(label="Start REW")
        self.rew_button.connect("clicked", self.on_rew)
        grid.attach(self.rew_button, 1, 9, 2, 1)

        grid.attach(Gtk.Label(label="Sample rate", xalign=0), 0, 8, 1, 1)
        self.rate_combo = Gtk.ComboBoxText()
        for value, label in RATE_CHOICES:
            self.rate_combo.append(value, label)
        self.rate_choice = levels["sample_rate"]
        self.rate_combo.set_active_id(self.rate_choice)
        self.rate_combo.connect("changed", self.on_rate)
        grid.attach(self.rate_combo, 1, 8, 2, 1)
        apply_rate(self.rate_choice)

        self.message_label = Gtk.Label(xalign=0)
        self.message_label.set_line_wrap(True)
        grid.attach(self.message_label, 0, 15, 3, 1)

        ensure_eq_files()
        grid.attach(Gtk.Label(label="EQ", xalign=0), 0, 12, 1, 1)
        self.eq_switch = Gtk.Switch(active=eq_running(), halign=Gtk.Align.START)
        self.eq_switch.connect("notify::active", self.on_eq)
        grid.attach(self.eq_switch, 1, 12, 1, 1)
        self.eq_labels = {}
        for row, channel, title in ((13, "left", "Left filter"), (14, "right", "Right filter")):
            button = Gtk.Button(label=title)
            button.connect("clicked", self.on_filter_file, channel)
            grid.attach(button, 0, row, 1, 1)
            label = Gtk.Label(xalign=0)
            grid.attach(label, 1, row, 2, 1)
            self.eq_labels[channel] = label
        self.show_filter_counts()

        self.connect("destroy", self.on_close)
        # on opening, desktop sound is switched on as if its button were pressed
        if device_present() and not analyzer_nodes():
            desktop_on()
            if not analyzer_nodes():
                self.message_label.set_text("PipeWire did not accept the device. Is the one-time setup done?")
        self.refresh()
        GLib.timeout_add_seconds(2, self.refresh)

    def range_combo(self, ranges, selected):
        combo = Gtk.ComboBoxText()
        for value, label in ranges:
            combo.append(str(value), label)
        combo.set_active_id(str(selected))
        combo.connect("changed", self.on_range)
        return combo

    # --- state ---

    def refresh(self):
        present = device_present()
        self.device_label.set_markup(
            "<span foreground='#5cbf6a'>device found</span>" if present
            else "<span foreground='#e05050'>device not connected</span>")
        nodes = analyzer_nodes()
        desktop = bool(nodes)
        rew_running = self.rew_process is not None and self.rew_process.poll() is None
        self.updating = True
        (self.desktop_button if desktop else self.direct_button).set_active(True)
        if hasattr(self, "eq_switch"):
            self.eq_switch.set_active(eq_running())
        self.updating = False
        if desktop:
            self.usage_label.set_text("in use by: system sound (input and output)")
            if self.meter_switch.get_active():
                self.reader.start()
            else:
                self.reader.stop()
                self.clear_meters()
        else:
            self.reader.stop()
            self.clear_meters()
            self.usage_label.set_text("in use by: REW" if rew_running else "free for REW")
        self.rew_button.set_sensitive(present and not desktop and not rew_running)
        return True

    def clear_meters(self):
        for bar, value_label in self.meters:
            bar.set_value(0.0)
            value_label.set_text("no data")

    def show_levels(self, left, right):
        for (bar, value_label), peak in zip(self.meters, (left, right)):
            decibels = to_decibels(peak)
            bar.set_value(max(0.0, min(1.0, 1 - decibels / self.METER_FLOOR_DB)))
            value_label.set_text("%.1f dBFS" % decibels)
        return False

    # --- actions ---

    def on_mode(self, button):
        if self.updating or not button.get_active():
            return
        self.message_label.set_text("")
        if button is self.desktop_button:
            if self.rew_process is not None and self.rew_process.poll() is None:
                self.message_label.set_text("Close REW first: it holds the device.")
                self.refresh()
                return
            desktop_on()
            if not analyzer_nodes():
                self.message_label.set_text("PipeWire did not accept the device. Is the one-time setup done?")
        else:
            self.reader.stop()
            eq_off()
            desktop_off()
        self.refresh()

    def on_range(self, _combo):
        input_range = int(self.input_combo.get_active_id())
        output_range = int(self.output_combo.get_active_id())
        if output_range >= OUTPUT_CONFIRM_FROM and output_range != self.output_choice:
            dialog = Gtk.MessageDialog(
                transient_for=self, modal=True, message_type=Gtk.MessageType.WARNING,
                buttons=Gtk.ButtonsType.OK_CANCEL,
                text="Raise the output to %s?" % dict(OUTPUT_RANGES)[output_range])
            dialog.format_secondary_text("This level can overdrive an amplifier input. Turn the amplifier down first.")
            answer = dialog.run()
            dialog.destroy()
            if answer != Gtk.ResponseType.OK:
                self.output_combo.set_active_id(str(self.output_choice))
                return
        self.output_choice = output_range
        self.levels.update(input_range=input_range, output_range=output_range)
        write_levels(self.levels)

    def on_rate(self, _combo):
        self.rate_choice = self.rate_combo.get_active_id()
        self.levels["sample_rate"] = self.rate_choice
        write_levels(self.levels)
        apply_rate(self.rate_choice)

    def show_filter_counts(self):
        for channel, label in self.eq_labels.items():
            count, preamp = 0, "0"
            try:
                with open(EQ_FILES[channel], encoding="utf-8") as handle:
                    for line in handle:
                        text = line.strip()
                        if text.startswith("Filter") and " ON " in " %s " % text:
                            count += 1
                        elif text.startswith("Preamp:"):
                            preamp = text.split(":", 1)[1].strip()
            except OSError:
                pass
            label.set_text("flat" if count == 0 and preamp in ("0", "0 dB", "0.0 dB")
                           else "%d filters, preamp %s" % (count, preamp))

    def on_eq(self, switch, _param):
        if self.updating:
            return
        if switch.get_active():
            if not analyzer_nodes():
                self.message_label.set_text("EQ works in desktop sound mode.")
                self.updating = True
                switch.set_active(False)
                self.updating = False
                return
            if not eq_on():
                self.message_label.set_text("The EQ chain did not start.")
        else:
            eq_off()

    def on_filter_file(self, _button, channel):
        dialog = Gtk.FileChooserDialog(title="Filter file for the %s channel" % channel, transient_for=self,
                                       action=Gtk.FileChooserAction.OPEN)
        dialog.add_buttons("Cancel", Gtk.ResponseType.CANCEL, "Use", Gtk.ResponseType.ACCEPT)
        text_filter = Gtk.FileFilter()
        text_filter.set_name("REW filter export (text)")
        text_filter.add_pattern("*.txt")
        dialog.add_filter(text_filter)
        answer = dialog.run()
        chosen = dialog.get_filename()
        dialog.destroy()
        if answer != Gtk.ResponseType.ACCEPT or not chosen:
            return
        shutil.copyfile(chosen, EQ_FILES[channel] + ".tmp")
        os.replace(EQ_FILES[channel] + ".tmp", EQ_FILES[channel])
        self.show_filter_counts()
        if eq_running():
            eq_on()

    def on_highpass(self, switch, _param):
        self.levels["input_highpass"] = 1 if switch.get_active() else 0
        write_levels(self.levels)

    def on_rew(self, _button):
        program = find_rew()
        if not program:
            self.message_label.set_text("REW not found. Install it, then try again.")
            return
        eq_off()
        desktop_off()
        environment = dict(os.environ, ALSA_CONFIG_PATH=REW_SOUND_CONFIG)
        self.rew_process = subprocess.Popen([program], env=environment, start_new_session=True)
        self.message_label.set_text("In REW choose the device named default for input and output.")
        self.refresh()

    def on_close(self, _window):
        self.reader.stop()
        Gtk.main_quit()


def main():
    # Rewrite on every start, so an older file gains the keys added since.
    write_levels(read_levels())
    window = ControlWindow()
    window.show_all()
    Gtk.main()


if __name__ == "__main__":
    main()
