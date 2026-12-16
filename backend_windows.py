"""Windows back end: the QA403 through ASIO401 for REW, and the Scream sound bridge for Windows sound."""
import ctypes
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
from ctypes import wintypes

PLATFORM = "windows"
FEATURES = {"desktop", "meter", "eq", "highpass"}
RANGE_TOOLTIP = "Switched at once while the sound bridge plays; ASIO401 reads it when REW opens the device."
UNAVAILABLE_TOOLTIP = "Not yet available on Windows."
DESKTOP_FAILED = "The sound bridge did not start."
DESKTOP_USAGE = "in use by: Windows sound (VB-CABLE bridge)"

HARDWARE_ID = "VID_16C0&PID_4E39"
ASIO401_REGISTRY_KEY = r"SOFTWARE\ASIO\ASIO401"
CONFIG_FILE = os.path.join(os.path.expanduser("~"), "ASIO401.toml")
INPUT_KEY = "fullScaleInputLevelDBV"
OUTPUT_KEY = "fullScaleOutputLevelDBV"
BRIDGE_FOLDER = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "QA403Control")
BRIDGE_STATUS = os.path.join(BRIDGE_FOLDER, "bridge.json")
BRIDGE_STOP = os.path.join(BRIDGE_FOLDER, "bridge.stop")
BRIDGE_MICROPHONE = os.path.join(BRIDGE_FOLDER, "microphone.on")
BRIDGE_SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "audio_bridge.py")
LEVEL_PORT = 4011

RATE_CHOICES = [("auto", "Set in REW")]

INPUT_RANGES = [
    (0, "+42 dBV (least sensitive)"),
    (1, "+36 dBV"),
    (2, "+30 dBV"),
    (3, "+24 dBV"),
    (4, "+18 dBV"),
    (5, "+12 dBV"),
    (6, "+6 dBV"),
    (7, "0 dBV (most sensitive)"),
]
INPUT_DBV = {0: 42.0, 1: 36.0, 2: 30.0, 3: 24.0, 4: 18.0, 5: 12.0, 6: 6.0, 7: 0.0}
OUTPUT_RANGES = [
    (0, "-12 dBV (lowest)"),
    (1, "-2 dBV"),
    (2, "+8 dBV"),
    (3, "+18 dBV (highest)"),
]
OUTPUT_DBV = {0: -12.0, 1: -2.0, 2: 8.0, 3: 18.0}
OUTPUT_CONFIRM_FROM = 2

DEFAULT_LEVELS = {"input_range": 0, "output_range": 0, "input_highpass": 1, "sample_rate": "auto"}

REW_CANDIDATES = [
    os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "REW", "roomeqwizard.exe"),
    os.path.join(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"), "REW", "roomeqwizard.exe"),
    os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "REW", "roomeqwizard.exe"),
]


# ---------- ASIO401 configuration file ----------

def _number(text):
    try:
        return float(text.split("#", 1)[0].strip())
    except ValueError:
        return None


def read_highpass():
    """The input high-pass switch, kept in the user's data folder (on when never set)."""
    try:
        with open(os.path.join(BRIDGE_FOLDER, "highpass"), encoding="utf-8") as handle:
            return 0 if handle.read().strip() == "0" else 1
    except OSError:
        return 1


def write_highpass(value):
    os.makedirs(BRIDGE_FOLDER, exist_ok=True)
    path = os.path.join(BRIDGE_FOLDER, "highpass")
    with open(path + ".tmp", "w", encoding="utf-8") as handle:
        handle.write("%d\n" % (1 if value else 0))
    os.replace(path + ".tmp", path)


def read_levels():
    values = dict(DEFAULT_LEVELS)
    values["input_highpass"] = read_highpass()
    try:
        with open(CONFIG_FILE, encoding="utf-8") as handle:
            lines = handle.read().splitlines()
    except OSError:
        return values
    for line in lines:
        key, _, value = line.partition("=")
        number = _number(value)
        for name, field, table in ((INPUT_KEY, "input_range", INPUT_DBV), (OUTPUT_KEY, "output_range", OUTPUT_DBV)):
            if key.strip() == name and number is not None:
                for index, level in table.items():
                    if level == number:
                        values[field] = index
    return values


def write_levels(values):
    """Writes the two range keys into ASIO401.toml, keeping every other line, and the high-pass switch."""
    if values.get("input_highpass", 1) != read_highpass():
        write_highpass(values.get("input_highpass", 1))
    wanted = {INPUT_KEY: INPUT_DBV[values["input_range"]], OUTPUT_KEY: OUTPUT_DBV[values["output_range"]]}
    try:
        with open(CONFIG_FILE, encoding="utf-8") as handle:
            lines = handle.read().splitlines()
    except OSError:
        lines = []
    kept, written = [], set()
    for line in lines:
        match = re.match(r"\s*([A-Za-z0-9_]+)\s*=", line)
        name = match.group(1) if match else None
        if name in wanted:
            if name not in written:
                kept.append("%s = %+.1f" % (name, wanted[name]))
                written.add(name)
            continue
        kept.append(line)
    for name, level in wanted.items():
        if name not in written:
            kept.append("%s = %+.1f" % (name, level))
    temporary = CONFIG_FILE + ".tmp"
    with open(temporary, "w", encoding="utf-8") as handle:
        handle.write("\n".join(kept) + "\n")
    os.replace(temporary, CONFIG_FILE)


def apply_rate(_choice):
    """The rate is chosen by the ASIO host (REW) or by the Scream stream."""


# ---------- device and drivers ----------

class _DeviceInfo(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("ClassGuid", ctypes.c_byte * 16),
                ("DevInst", wintypes.DWORD), ("Reserved", ctypes.c_void_p)]


def device_present():
    """True when a QA403 is plugged in, by its USB hardware id."""
    try:
        setupapi = ctypes.WinDLL("setupapi", use_last_error=True)
    except (AttributeError, OSError):
        return False
    setupapi.SetupDiGetClassDevsW.restype = ctypes.c_void_p
    setupapi.SetupDiGetClassDevsW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR, wintypes.HWND, wintypes.DWORD]
    setupapi.SetupDiEnumDeviceInfo.argtypes = [ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(_DeviceInfo)]
    setupapi.SetupDiGetDeviceInstanceIdW.argtypes = [ctypes.c_void_p, ctypes.POINTER(_DeviceInfo),
                                                     wintypes.LPWSTR, wintypes.DWORD, ctypes.c_void_p]
    setupapi.SetupDiDestroyDeviceInfoList.argtypes = [ctypes.c_void_p]
    digcf_present, digcf_allclasses = 0x2, 0x4
    handle = setupapi.SetupDiGetClassDevsW(None, "USB", None, digcf_present | digcf_allclasses)
    if not handle or handle == ctypes.c_void_p(-1).value:
        return False
    try:
        info = _DeviceInfo()
        info.cbSize = ctypes.sizeof(_DeviceInfo)
        buffer = ctypes.create_unicode_buffer(512)
        index = 0
        while setupapi.SetupDiEnumDeviceInfo(handle, index, ctypes.byref(info)):
            if setupapi.SetupDiGetDeviceInstanceIdW(handle, ctypes.byref(info), buffer, 512, None):
                if HARDWARE_ID in buffer.value.upper():
                    return True
            index += 1
        return False
    finally:
        setupapi.SetupDiDestroyDeviceInfoList(handle)


def registry_key_exists(path):
    try:
        import winreg
    except ImportError:
        return False
    for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
        try:
            winreg.CloseKey(winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path, 0, winreg.KEY_READ | view))
            return True
        except OSError:
            continue
    return False


def asio401_installed():
    return registry_key_exists(ASIO401_REGISTRY_KEY)


def driver_problem():
    """Short text when the driver side is not ready, else None."""
    if not asio401_installed():
        return "ASIO401 not installed"
    problems = bridge_status().get("problems") or []
    return "\n".join(problems) if problems else None


# ---------- desktop sound: the Scream bridge ----------

def bridge_status():
    try:
        with open(BRIDGE_STATUS, encoding="utf-8") as handle:
            status = json.load(handle)
    except (OSError, ValueError):
        return {}
    if status.get("state") == "stopped" or time.time() - status.get("time", 0) > 3:
        return {}
    return status


def analyzer_nodes():
    """The running bridge, by its process id; empty when Windows sound does not reach the QA403."""
    status = bridge_status()
    return {"bridge": status["pid"]} if status else {}


def wait_for(condition, seconds=4.0):
    deadline = time.time() + seconds
    while time.time() < deadline:
        if condition():
            return True
        time.sleep(0.2)
    return False


def desktop_on():
    if bridge_status():
        return
    try:
        os.remove(BRIDGE_STOP)
    except OSError:
        pass
    pythonw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    subprocess.Popen([pythonw, BRIDGE_SCRIPT], creationflags=flags, close_fds=True)
    wait_for(lambda: bool(bridge_status()))
    finish_cable_setup(desktop_mode=True)


def desktop_off():
    if not bridge_status():
        return
    os.makedirs(BRIDGE_FOLDER, exist_ok=True)
    with open(BRIDGE_STOP, "w", encoding="utf-8") as handle:
        handle.write("stop\n")
    wait_for(lambda: not bridge_status())


# ---------- equalizer: not on Windows yet ----------

EQ_FOLDER = os.path.join(BRIDGE_FOLDER, "eq")
EQ_FILES = {"left": os.path.join(EQ_FOLDER, "left.txt"), "right": os.path.join(EQ_FOLDER, "right.txt")}
BRIDGE_EQ = os.path.join(BRIDGE_FOLDER, "eq.on")
FLAT_FILTER_FILE = "Preamp: 0 dB\n"


def ensure_eq_files():
    os.makedirs(EQ_FOLDER, exist_ok=True)
    for path in EQ_FILES.values():
        if not os.path.exists(path):
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(FLAT_FILTER_FILE)


def eq_running():
    return os.path.exists(BRIDGE_EQ)


def eq_on():
    """Switches the bridge's equalizer on; rewriting the switch file makes it reload the filter files."""
    ensure_eq_files()
    with open(BRIDGE_EQ, "w", encoding="utf-8") as handle:
        handle.write("%f\n" % time.time())
    return True


def eq_off(keep_default=False):
    try:
        os.remove(BRIDGE_EQ)
    except OSError:
        pass


class LevelReader:
    """The input switch: turns the bridge's microphone direction on and shows the QA403 input level it sends."""

    def __init__(self, on_levels):
        self.on_levels = on_levels
        self.receiver = None

    def start(self):
        if self.receiver:
            return
        os.makedirs(BRIDGE_FOLDER, exist_ok=True)
        with open(BRIDGE_MICROPHONE, "w", encoding="utf-8") as handle:
            handle.write("on\n")
        self.receiver = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.receiver.bind(("127.0.0.1", LEVEL_PORT))
        self.receiver.settimeout(0.3)
        threading.Thread(target=self.run, args=(self.receiver,), daemon=True).start()

    def stop(self):
        try:
            os.remove(BRIDGE_MICROPHONE)
        except OSError:
            pass
        if self.receiver:
            self.receiver.close()
            self.receiver = None

    def run(self, receiver):
        from gi.repository import GLib
        while receiver is self.receiver:
            try:
                left, right = (float(part) for part in receiver.recv(64).decode("ascii").split())
            except (OSError, ValueError):
                continue
            GLib.idle_add(self.on_levels, left, right)


# ---------- the cables: default output and names, finished by the window ----------

def ask_for_rename():
    """Asks Windows for administrator permission (its elevation prompt) to rename the cable ends; True when started."""
    python = os.path.join(os.path.dirname(sys.executable), "python.exe")
    script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "wasapi.py")
    result = ctypes.windll.shell32.ShellExecuteW(None, "runas", python, '"%s" --rename' % script, None, 0)
    return result > 32


CABLE_MARK = os.path.join(BRIDGE_FOLDER, "cable-rename-asked.json")
WINDOW_LOG = os.path.join(BRIDGE_FOLDER, "window.log")
PREVIOUS_DEFAULT = os.path.join(BRIDGE_FOLDER, "previous-default-output.json")


def cable_of(end):
    return "Hi-Fi Cable" if end.startswith("Hi-Fi") else "VB-CABLE"


def cable_actions(ends, asked):
    """(make the stereo VB-CABLE end the default output, ask once for the rename, the cables present).
    ends: {VB-Audio's end name: current name or None}; asked: the cables present when the window last asked."""
    present = sorted({cable_of(end) for end, name in ends.items() if name})
    vbcable = bool(ends.get("CABLE Input"))
    vb_names_left = any(name and name.startswith(end) for end, name in ends.items())
    return vbcable, vb_names_left and present != asked, present


def read_mark():
    try:
        with open(CABLE_MARK, encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return None


def write_mark(present):
    os.makedirs(BRIDGE_FOLDER, exist_ok=True)
    with open(CABLE_MARK + ".tmp", "w", encoding="utf-8") as handle:
        json.dump(present, handle, indent=2)
    os.replace(CABLE_MARK + ".tmp", CABLE_MARK)


def log_line(text):
    os.makedirs(BRIDGE_FOLDER, exist_ok=True)
    with open(WINDOW_LOG, "a", encoding="utf-8") as handle:
        handle.write("%s %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), text))


def finish_cable_setup(desktop_mode):
    """In desktop sound mode makes VB-CABLE's stereo end Windows' default output; asks once for the rename."""
    try:
        import wasapi
        wasapi.start_com()
        ends = wasapi.cable_ends()
    except OSError as error:
        log_line("cables: %s" % error)
        return
    make_default, ask, present = cable_actions(ends, read_mark())
    if desktop_mode and make_default:
        try:
            name, identity = wasapi.default_render()
            if not name.endswith(wasapi.CABLE_ENDS["CABLE Input"][1]):
                os.makedirs(BRIDGE_FOLDER, exist_ok=True)
                with open(PREVIOUS_DEFAULT + ".tmp", "w", encoding="utf-8") as handle:
                    json.dump({"name": name, "id": identity}, handle, indent=2, ensure_ascii=False)
                os.replace(PREVIOUS_DEFAULT + ".tmp", PREVIOUS_DEFAULT)
            done = wasapi.set_default_render("CABLE Input")
            log_line("default output VB-CABLE: %s" % ("set" if done else "not found"))
        except OSError as error:
            log_line("default output VB-CABLE: %s" % error)
    if ask:
        write_mark(present)
        log_line("rename asked for %s: %s" % (", ".join(present), "started" if ask_for_rename() else "refused"))


# ---------- REW ----------

def find_rew():
    for candidate in ["roomeqwizard"] + REW_CANDIDATES:
        path = shutil.which(candidate) if os.sep not in candidate else candidate
        if path and os.path.isfile(path):
            return path
    return None


def startup():
    pass


def on_open():
    """Starts the sound bridge as the Linux window starts desktop sound and finishes the cable setup; returns an
    error text or None."""
    if device_present() and not analyzer_nodes():
        desktop_on()
        if not analyzer_nodes():
            return DESKTOP_FAILED
    else:
        finish_cable_setup(desktop_mode=bool(analyzer_nodes()))
    return None


def on_exit():
    """Exit from the tray menu: stops the bridge and gives back the default output the window replaced."""
    desktop_off()
    try:
        with open(PREVIOUS_DEFAULT, encoding="utf-8") as handle:
            previous = json.load(handle)
    except (OSError, ValueError):
        return
    try:
        import wasapi
        wasapi.start_com()
        wasapi.set_default_id(previous["id"])
        log_line("default output given back to %s" % previous.get("name", previous["id"]))
    except (OSError, KeyError) as error:
        log_line("default output not given back: %s" % error)
    os.remove(PREVIOUS_DEFAULT)


def start_rew():
    """Stops the bridge so ASIO401 can open the device, then starts REW."""
    program = find_rew()
    if not program:
        return None, "REW not found. Install it, then try again."
    desktop_off()
    flags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    process = subprocess.Popen([program], creationflags=flags)
    return process, "In REW choose the ASIO driver ASIO401."
