#!/usr/bin/env python3
"""Control window for the QA403 analyzer used as a sound card, on Linux and Windows.

The window is shared; everything that touches the device lives in a platform back end:
backend_linux.py (the bundled ALSA plugin, PipeWire desktop and direct modes, the equalizer)
and backend_windows.py (ASIO401, its configuration file, REW over ASIO).
"""
import math
import os
import shutil
import sys

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import GLib, Gtk  # noqa: E402

if sys.platform == "win32":
    import backend_windows as backend  # noqa: E402
else:
    import backend_linux as backend  # noqa: E402

UNAVAILABLE_TOOLTIP = getattr(backend, "UNAVAILABLE_TOOLTIP", "")


def available(feature):
    return feature in backend.FEATURES


def mark_unavailable(widget, feature):
    """Greys a control out, with the reason in its tooltip, when the back end lacks the feature."""
    if not available(feature):
        widget.set_sensitive(False)
        widget.set_tooltip_text(UNAVAILABLE_TOOLTIP)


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
        self.reader = backend.LevelReader(self.show_levels)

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
        mark_unavailable(self.desktop_button, "desktop")

        self.usage_label = Gtk.Label(xalign=0)
        grid.attach(self.usage_label, 1, 2, 2, 1)

        levels = backend.read_levels()
        grid.attach(Gtk.Label(label="Input range", xalign=0), 0, 3, 1, 1)
        self.input_combo = self.range_combo(backend.INPUT_RANGES, levels["input_range"])
        grid.attach(self.input_combo, 1, 3, 2, 1)
        grid.attach(Gtk.Label(label="Output range", xalign=0), 0, 4, 1, 1)
        self.output_combo = self.range_combo(backend.OUTPUT_RANGES, levels["output_range"])
        grid.attach(self.output_combo, 1, 4, 2, 1)
        self.output_choice = levels["output_range"]
        self.levels = levels

        grid.attach(Gtk.Label(label="Input high-pass", xalign=0), 0, 11, 1, 1)
        self.highpass_switch = Gtk.Switch(active=bool(levels["input_highpass"]), halign=Gtk.Align.START)
        self.highpass_switch.connect("notify::active", self.on_highpass)
        grid.attach(self.highpass_switch, 1, 11, 1, 1)
        mark_unavailable(self.highpass_switch, "highpass")
        grid.attach(Gtk.Label(label="2 Hz", xalign=1), 2, 11, 1, 1)

        grid.attach(Gtk.Label(label="Input level", xalign=0), 0, 5, 1, 1)
        # The meter keeps the sound system running at its own rate, which stops the automatic
        # rate from following the music; so it is a switch, off by default.
        self.meter_switch = Gtk.Switch(active=False, halign=Gtk.Align.START)
        self.meter_switch.connect("notify::active", lambda *_: self.refresh())
        grid.attach(self.meter_switch, 1, 5, 1, 1)
        mark_unavailable(self.meter_switch, "meter")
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
        for value, label in backend.RATE_CHOICES:
            self.rate_combo.append(value, label)
        self.rate_choice = levels["sample_rate"]
        self.rate_combo.set_active_id(self.rate_choice)
        self.rate_combo.connect("changed", self.on_rate)
        grid.attach(self.rate_combo, 1, 8, 2, 1)
        mark_unavailable(self.rate_combo, "rate")
        backend.apply_rate(self.rate_choice)

        self.message_label = Gtk.Label(xalign=0)
        self.message_label.set_line_wrap(True)
        grid.attach(self.message_label, 0, 15, 3, 1)

        backend.ensure_eq_files()
        grid.attach(Gtk.Label(label="EQ", xalign=0), 0, 12, 1, 1)
        self.eq_switch = Gtk.Switch(active=backend.eq_running(), halign=Gtk.Align.START)
        mark_unavailable(self.eq_switch, "eq")
        self.eq_switch.connect("notify::active", self.on_eq)
        grid.attach(self.eq_switch, 1, 12, 1, 1)
        self.eq_labels = {}
        for row, channel, title in ((13, "left", "Left filter"), (14, "right", "Right filter")):
            button = Gtk.Button(label=title)
            button.connect("clicked", self.on_filter_file, channel)
            grid.attach(button, 0, row, 1, 1)
            mark_unavailable(button, "eq")
            label = Gtk.Label(xalign=0)
            grid.attach(label, 1, row, 2, 1)
            self.eq_labels[channel] = label
        self.show_filter_counts()

        self.connect("destroy", self.on_close)
        # on opening, desktop sound is switched on as if its button were pressed
        problem = backend.on_open()
        if problem:
            self.message_label.set_text(problem)
        self.refresh()
        GLib.timeout_add_seconds(2, self.refresh)

    def range_combo(self, ranges, selected):
        combo = Gtk.ComboBoxText()
        for value, label in ranges:
            combo.append(str(value), label)
        combo.set_active_id(str(selected))
        combo.connect("changed", self.on_range)
        combo.set_tooltip_text(backend.RANGE_TOOLTIP)
        return combo

    # --- state ---

    def refresh(self):
        present = backend.device_present()
        problem = backend.driver_problem()
        if problem:
            short = "; ".join(line.split(":")[0] for line in problem.splitlines())
            self.device_label.set_markup("<span foreground='#e05050'>%s</span>" % GLib.markup_escape_text(short))
            self.device_label.set_tooltip_text(problem)
        else:
            self.device_label.set_tooltip_text(None)
            self.device_label.set_markup(
                "<span foreground='#5cbf6a'>device found</span>" if present
                else "<span foreground='#e05050'>device not connected</span>")
        nodes = backend.analyzer_nodes()
        desktop = bool(nodes)
        rew_running = self.rew_process is not None and self.rew_process.poll() is None
        self.updating = True
        (self.desktop_button if desktop else self.direct_button).set_active(True)
        if hasattr(self, "eq_switch"):
            self.eq_switch.set_active(backend.eq_running())
        self.updating = False
        if desktop:
            self.usage_label.set_text(backend.DESKTOP_USAGE)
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
            backend.desktop_on()
            if not backend.analyzer_nodes():
                self.message_label.set_text(backend.DESKTOP_FAILED)
        else:
            self.reader.stop()
            backend.eq_off()
            backend.desktop_off()
        self.refresh()

    def on_range(self, _combo):
        input_range = int(self.input_combo.get_active_id())
        output_range = int(self.output_combo.get_active_id())
        if output_range >= backend.OUTPUT_CONFIRM_FROM and output_range != self.output_choice:
            dialog = Gtk.MessageDialog(
                transient_for=self, modal=True, message_type=Gtk.MessageType.WARNING,
                buttons=Gtk.ButtonsType.OK_CANCEL,
                text="Raise the output to %s?" % dict(backend.OUTPUT_RANGES)[output_range])
            dialog.format_secondary_text("This level can overdrive an amplifier input. Turn the amplifier down first.")
            answer = dialog.run()
            dialog.destroy()
            if answer != Gtk.ResponseType.OK:
                self.output_combo.set_active_id(str(self.output_choice))
                return
        self.output_choice = output_range
        self.levels.update(input_range=input_range, output_range=output_range)
        backend.write_levels(self.levels)

    def on_rate(self, _combo):
        self.rate_choice = self.rate_combo.get_active_id()
        self.levels["sample_rate"] = self.rate_choice
        backend.write_levels(self.levels)
        backend.apply_rate(self.rate_choice)

    def show_filter_counts(self):
        if not available("eq"):
            return
        for channel, label in self.eq_labels.items():
            count, preamp = 0, "0"
            try:
                with open(backend.EQ_FILES[channel], encoding="utf-8") as handle:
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
            if not backend.analyzer_nodes():
                self.message_label.set_text("EQ works in desktop sound mode.")
                self.updating = True
                switch.set_active(False)
                self.updating = False
                return
            if not backend.eq_on():
                self.message_label.set_text("The EQ chain did not start.")
        else:
            backend.eq_off()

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
        target = backend.EQ_FILES[channel]
        shutil.copyfile(chosen, target + ".tmp")
        os.replace(target + ".tmp", target)
        self.show_filter_counts()
        if backend.eq_running():
            backend.eq_on()

    def on_highpass(self, switch, _param):
        self.levels["input_highpass"] = 1 if switch.get_active() else 0
        backend.write_levels(self.levels)

    def on_rew(self, _button):
        process, message = backend.start_rew()
        self.message_label.set_text(message)
        if process is None:
            return
        self.rew_process = process
        self.refresh()

    def on_close(self, _window):
        self.reader.stop()
        backend.on_close()
        Gtk.main_quit()


ICON_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "qa403_icon.svg")
APP_ID = "SpeakerLab.QA403Control"


def set_identity():
    """Our icon on every window; on Windows also a taskbar identity of its own instead of pythonw's."""
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
        except (AttributeError, OSError):
            pass
    try:
        Gtk.Window.set_default_icon_from_file(ICON_FILE)
    except GLib.Error:
        pass


def main():
    set_identity()
    backend.startup()
    window = ControlWindow()
    window.show_all()
    Gtk.main()


if __name__ == "__main__":
    main()
