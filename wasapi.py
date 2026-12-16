"""Windows audio endpoints through WASAPI in shared mode, with ctypes only: find one by name, record or play.

As a program: python wasapi.py --list | --has-capture NAME | --has-render NAME (exit 0 when found).
"""
import ctypes
import sys
import uuid
from ctypes import wintypes

CONTEXT_ALL = 23
RENDER, CAPTURE = 0, 1
STATE_ACTIVE = 1
SHARED = 0
CONVERT_FLAGS = 0x80000000 | 0x08000000
BUFFER_DURATION = 1000000
SILENT_PACKET = 0x2


class Guid(ctypes.Structure):
    _fields_ = [("data", ctypes.c_byte * 16)]


def make_guid(text):
    value = Guid()
    ctypes.memmove(value.data, uuid.UUID(text).bytes_le, 16)
    return value


class PropertyKey(ctypes.Structure):
    _fields_ = [("group", Guid), ("number", wintypes.DWORD)]


class PropertyValue(ctypes.Structure):
    _fields_ = [("kind", ctypes.c_ushort), ("reserved1", ctypes.c_ushort), ("reserved2", ctypes.c_ushort),
                ("reserved3", ctypes.c_ushort), ("pointer", ctypes.c_void_p), ("extra", ctypes.c_void_p)]


class WaveFormat(ctypes.Structure):
    _pack_ = 1
    _fields_ = [("tag", ctypes.c_ushort), ("channels", ctypes.c_ushort), ("rate", ctypes.c_uint32),
                ("byte_rate", ctypes.c_uint32), ("block_align", ctypes.c_ushort), ("bits", ctypes.c_ushort),
                ("extra_size", ctypes.c_ushort), ("valid_bits", ctypes.c_ushort), ("channel_mask", ctypes.c_uint32),
                ("subformat", Guid)]


ENUMERATOR_CLASS = make_guid("BCDE0395-E52F-467C-8E3D-C4579291692E")
ENUMERATOR_INTERFACE = make_guid("A95664D2-9614-4F35-A746-DE8DB63617E6")
CLIENT_INTERFACE = make_guid("1CB9AD4C-DBFA-4C32-B178-C2F568A703B2")
CAPTURE_INTERFACE = make_guid("C8ADBD64-E71E-48A0-A4DE-185C395CD317")
RENDER_INTERFACE = make_guid("F294ACFC-3146-4483-A7BF-ADDCA7C260E2")
PCM_FORMAT = make_guid("00000001-0000-0010-8000-00AA00389B71")
FRIENDLY_NAME = PropertyKey(make_guid("A45C254E-DF1C-4EFD-8020-67D146A850E0"), 14)


def method(instance, index, *argument_types):
    """Binds slot index of a COM object's method table to that object."""
    table = ctypes.cast(ctypes.c_void_p(instance), ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    function = ctypes.WINFUNCTYPE(ctypes.HRESULT, ctypes.c_void_p, *argument_types)(table[index])
    return lambda *arguments: function(instance, *arguments)


def release(instance):
    if instance:
        method(instance, 2)()


def start_com():
    """Joins this thread to COM; a thread already joined in another mode keeps its mode."""
    try:
        ctypes.OleDLL("ole32").CoInitializeEx(None, 0)
    except OSError:
        pass


def endpoints(flow):
    """[(friendly name, device object)] of the active endpoints of one flow; the caller releases the devices."""
    ole = ctypes.OleDLL("ole32")
    enumerator = ctypes.c_void_p()
    ole.CoCreateInstance(ctypes.byref(ENUMERATOR_CLASS), None, CONTEXT_ALL, ctypes.byref(ENUMERATOR_INTERFACE),
                         ctypes.byref(enumerator))
    collection = ctypes.c_void_p()
    method(enumerator.value, 3, ctypes.c_int, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p))(
        flow, STATE_ACTIVE, ctypes.byref(collection))
    count = ctypes.c_uint()
    method(collection.value, 3, ctypes.POINTER(ctypes.c_uint))(ctypes.byref(count))
    found = []
    for index in range(count.value):
        device = ctypes.c_void_p()
        method(collection.value, 4, ctypes.c_uint, ctypes.POINTER(ctypes.c_void_p))(index, ctypes.byref(device))
        store = ctypes.c_void_p()
        method(device.value, 4, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p))(0, ctypes.byref(store))
        value = PropertyValue()
        method(store.value, 5, ctypes.POINTER(PropertyKey), ctypes.POINTER(PropertyValue))(
            ctypes.byref(FRIENDLY_NAME), ctypes.byref(value))
        name = ctypes.wstring_at(value.pointer) if value.pointer else ""
        ole.PropVariantClear(ctypes.byref(value))
        release(store.value)
        found.append((name, device.value))
    release(collection.value)
    release(enumerator.value)
    return found


# The cables' ends by VB-Audio's own name: direction, the bracket part a rename keeps, and this tool's name.
CABLE_ENDS = {
    "CABLE Input": (RENDER, "(VB-Audio Virtual Cable)", "QA403 Output"),
    "CABLE Output": (CAPTURE, "(VB-Audio Virtual Cable)", "QA403 bridge (internal)"),
    "Hi-Fi Cable Input": (RENDER, "(VB-Audio Hi-Fi Cable)", "QA403 bridge (internal)"),
    "Hi-Fi Cable Output": (CAPTURE, "(VB-Audio Hi-Fi Cable)", "QA403 Microphone"),
}
OTHER_END = "CABLE In 16"
DEVICE_DESCRIPTION = PropertyKey(make_guid("A45C254E-DF1C-4EFD-8020-67D146A850E0"), 2)
TEXT_VALUE = 31
WRITE_ACCESS = 2


def find(flow, prefix):
    """The device whose name starts with prefix; a cable end asked for by VB-Audio's name is found by its
    direction and bracket part instead, so it is still found after a rename. None when missing."""
    end = CABLE_ENDS.get(prefix)
    chosen = None
    for name, device in endpoints(flow):
        if end and end[0] == flow:
            match = name.endswith(end[1]) and not name.startswith(OTHER_END)
        else:
            match = name.startswith(prefix)
        if chosen is None and match:
            chosen = device
        else:
            release(device)
    return chosen


def set_description(device, text):
    """Renames an endpoint's own name part (the part before the brackets)."""
    store = ctypes.c_void_p()
    method(device, 4, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p))(WRITE_ACCESS, ctypes.byref(store))
    buffer = ctypes.create_unicode_buffer(text)
    value = PropertyValue()
    value.kind = TEXT_VALUE
    value.pointer = ctypes.addressof(buffer)
    method(store.value, 6, ctypes.POINTER(PropertyKey), ctypes.POINTER(PropertyValue))(
        ctypes.byref(DEVICE_DESCRIPTION), ctypes.byref(value))
    method(store.value, 7)()
    release(store.value)


def cable_ends():
    """{VB-Audio's name of each cable end: that end's current name, or None when its cable is missing}."""
    found = {}
    for original, (flow, bracket, _ours) in CABLE_ENDS.items():
        name = None
        for current, device in endpoints(flow):
            if name is None and current.endswith(bracket) and not current.startswith(OTHER_END):
                name = current
            release(device)
        found[original] = name
    return found


def rename_ends(restore=False):
    """Gives the cable ends this tool's names, or VB-Audio's back; returns (all done, lines for the log)."""
    lines, done = [], True
    for original, (flow, _bracket, ours) in CABLE_ENDS.items():
        device = find(flow, original)
        if not device:
            lines.append("missing: " + original)
            done = False
            continue
        text = original if restore else ours
        try:
            set_description(device, text)
            lines.append("%s -> %s" % (original, text))
        except OSError as error:
            lines.append("%s: %s" % (original, error))
            done = False
        release(device)
    return done, lines


class Stream:
    """A shared-mode stream at 48 kHz, 32-bit integer stereo; Windows converts from the endpoint's own format."""

    def __init__(self, flow, prefix, rate=48000, channels=2, bits=32):
        self.device = find(flow, prefix)
        if not self.device:
            raise LookupError(prefix)
        client = ctypes.c_void_p()
        method(self.device, 3, ctypes.POINTER(Guid), wintypes.DWORD, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p))(
            ctypes.byref(CLIENT_INTERFACE), CONTEXT_ALL, None, ctypes.byref(client))
        self.client = client.value
        self.frame_bytes = channels * bits // 8
        wave = WaveFormat(0xFFFE, channels, rate, rate * self.frame_bytes, self.frame_bytes, bits, 22, bits, 3,
                          PCM_FORMAT)
        method(self.client, 3, ctypes.c_int, wintypes.DWORD, ctypes.c_longlong, ctypes.c_longlong, ctypes.c_void_p,
               ctypes.c_void_p)(SHARED, CONVERT_FLAGS, BUFFER_DURATION, 0, ctypes.byref(wave), None)
        frames = ctypes.c_uint32()
        method(self.client, 4, ctypes.POINTER(ctypes.c_uint32))(ctypes.byref(frames))
        self.buffer_frames = frames.value
        self.padding = method(self.client, 6, ctypes.POINTER(ctypes.c_uint32))
        service = ctypes.c_void_p()
        interface = CAPTURE_INTERFACE if flow == CAPTURE else RENDER_INTERFACE
        method(self.client, 14, ctypes.POINTER(Guid), ctypes.POINTER(ctypes.c_void_p))(
            ctypes.byref(interface), ctypes.byref(service))
        self.service = service.value
        if flow == CAPTURE:
            self.next_size = method(self.service, 5, ctypes.POINTER(ctypes.c_uint32))
            self.get = method(self.service, 3, ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(ctypes.c_uint32),
                              ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p, ctypes.c_void_p)
            self.done = method(self.service, 4, ctypes.c_uint32)
        else:
            self.get = method(self.service, 3, ctypes.c_uint32, ctypes.POINTER(ctypes.c_void_p))
            self.done = method(self.service, 4, ctypes.c_uint32, wintypes.DWORD)
        method(self.client, 10)()

    def read(self):
        """Every recorded packet waiting, as bytes (silence where Windows marks it)."""
        out = bytearray()
        size = ctypes.c_uint32()
        self.next_size(ctypes.byref(size))
        while size.value:
            data, frames, flags = ctypes.c_void_p(), ctypes.c_uint32(), wintypes.DWORD()
            self.get(ctypes.byref(data), ctypes.byref(frames), ctypes.byref(flags), None, None)
            length = frames.value * self.frame_bytes
            if flags.value & SILENT_PACKET or not data.value:
                out += bytes(length)
            else:
                out += ctypes.string_at(data.value, length)
            self.done(frames.value)
            self.next_size(ctypes.byref(size))
        return bytes(out)

    def write(self, data):
        """Plays as much of data as the buffer has room for; returns the bytes taken."""
        padding = ctypes.c_uint32()
        self.padding(ctypes.byref(padding))
        frames = min(self.buffer_frames - padding.value, len(data) // self.frame_bytes)
        if frames <= 0:
            return 0
        target = ctypes.c_void_p()
        self.get(frames, ctypes.byref(target))
        ctypes.memmove(target.value, data, frames * self.frame_bytes)
        self.done(frames, 0)
        return frames * self.frame_bytes

    def close(self):
        if self.client:
            method(self.client, 11)()
        for instance in (self.service, self.client, self.device):
            release(instance)
        self.service = self.client = self.device = None


POLICY_CLASS = make_guid("870AF99C-171D-4F9E-AF0D-E63DF40C2BC9")
POLICY_INTERFACE = make_guid("F8679F50-850A-41CF-9C72-430F290290C8")


def friendly_name(device):
    store = ctypes.c_void_p()
    method(device, 4, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p))(0, ctypes.byref(store))
    value = PropertyValue()
    method(store.value, 5, ctypes.POINTER(PropertyKey), ctypes.POINTER(PropertyValue))(
        ctypes.byref(FRIENDLY_NAME), ctypes.byref(value))
    name = ctypes.wstring_at(value.pointer) if value.pointer else ""
    ctypes.OleDLL("ole32").PropVariantClear(ctypes.byref(value))
    release(store.value)
    return name


def create(class_guid, interface_guid):
    instance = ctypes.c_void_p()
    ctypes.OleDLL("ole32").CoCreateInstance(ctypes.byref(class_guid), None, CONTEXT_ALL,
                                            ctypes.byref(interface_guid), ctypes.byref(instance))
    return instance.value


def device_id(device):
    """The endpoint id string of a device object."""
    identity = ctypes.c_void_p()
    method(device, 5, ctypes.POINTER(ctypes.c_void_p))(ctypes.byref(identity))
    text = ctypes.wstring_at(identity.value)
    ctypes.windll.ole32.CoTaskMemFree(identity)
    return text


def default_render():
    """(name, endpoint id) of Windows' default playback device."""
    enumerator = create(ENUMERATOR_CLASS, ENUMERATOR_INTERFACE)
    device = ctypes.c_void_p()
    method(enumerator, 4, ctypes.c_int, ctypes.c_int, ctypes.POINTER(ctypes.c_void_p))(
        RENDER, 0, ctypes.byref(device))
    name, identity = friendly_name(device.value), device_id(device.value)
    release(device.value)
    release(enumerator)
    return name, identity


def default_render_name():
    """The name of Windows' default playback device."""
    return default_render()[0]


def set_default_id(identity):
    """Makes the playback endpoint with this id the default for every role."""
    policy = create(POLICY_CLASS, POLICY_INTERFACE)
    setter = method(policy, 13, ctypes.c_wchar_p, ctypes.c_int)
    for role in (0, 1, 2):
        setter(identity, role)
    release(policy)


def set_default_render(prefix):
    """Makes the playback device whose name starts with prefix the default for every role."""
    device = find(RENDER, prefix)
    if not device:
        return False
    identity = device_id(device)
    release(device)
    set_default_id(identity)
    return True


def main(arguments):
    start_com()
    if len(arguments) == 2 and arguments[0] == "--default-starts":
        name = default_render_name()
        print("default playback: " + name)
        return 0 if name.startswith(arguments[1]) else 1
    if len(arguments) == 2 and arguments[0] == "--set-default-render":
        done = set_default_render(arguments[1])
        print(("default playback set: " if done else "missing: ") + arguments[1])
        return 0 if done else 1
    if arguments[:1] in (["--rename"], ["--restore"]):
        done, lines = rename_ends(restore=arguments[0] == "--restore")
        print("; ".join(lines))
        return 0 if done else 1
    if arguments[:1] == ["--list"]:
        for flow, title in ((RENDER, "render"), (CAPTURE, "capture")):
            for name, device in endpoints(flow):
                print(title, name)
                release(device)
        return 0
    if len(arguments) == 2 and arguments[0] in ("--has-capture", "--has-render"):
        device = find(CAPTURE if arguments[0] == "--has-capture" else RENDER, arguments[1])
        release(device)
        print(("found: " if device else "missing: ") + arguments[1])
        return 0 if device else 1
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
