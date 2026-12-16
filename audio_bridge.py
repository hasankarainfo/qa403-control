"""Windows sound to the QA403, and the QA403 input to a microphone, through VB-Audio's virtual cables.

Play: records "CABLE Output" (what Windows plays into "CABLE Input") and sends it to the QA403 over USB.
Microphone, while the window's input switch is on: the QA403 input goes into "Hi-Fi Cable Input", so programs
record it from "Hi-Fi Cable Output". The input level goes to the window over UDP on this machine.
It owns the device while it runs, so ASIO401 cannot open it; the window stops it before REW starts.
The ranges follow ASIO401.toml, re-read four times a second and switched at once.
"""
import array
import json
import os
import socket
import threading
import time

import numpy

import backend_windows as settings
import qa403_usb
import rew_filters
import wasapi


def to_frames(chunk):
    """32-bit stereo bytes to an (n, 2) array of floats in -1..1."""
    return numpy.frombuffer(chunk, dtype="<i4").reshape(-1, 2) / 2.0 ** 31


def to_bytes(frames):
    return (numpy.clip(frames, -1.0, 1.0 - 2.0 ** -31) * 2.0 ** 31).astype("<i4").tobytes()

PLAY_SOURCE = "CABLE Output"
MICROPHONE_ACCESS_OFF = "microphone access is off: Settings > Privacy > Microphone (allow desktop apps)"
MICROPHONE_TARGET = "Hi-Fi Cable Input"
RATE = 48000
RANGE_CHECK_SECONDS = 0.25
STATUS_SECONDS = 1.0
LEVEL_SECONDS = 0.1
RETRY_SECONDS = 2.0
MAX_BUFFERED_CHUNKS = 4
STEP_SECONDS = 0.005


def input_register(index):
    """ASIO401's input steps (+42 to 0 dBV) mapped to the nearest hardware range (+42 to -8 dBV, 10 dB apart)."""
    return max(0, min(5, round((42.0 - settings.INPUT_DBV[index]) / 10.0)))


def swap_channels(data):
    """32-bit stereo with left and right exchanged: Windows order to the device's order."""
    data = data[:len(data) - len(data) % 8]
    out = bytearray(len(data))
    for byte in range(4):
        out[byte::8] = data[4 + byte::8]
        out[4 + byte::8] = data[byte::8]
    return bytes(out)


def trim(buffer, limit):
    excess = len(buffer) - limit
    if excess > 0:
        del buffer[:excess - excess % 8]


class Bridge:
    def __init__(self):
        self.device = qa403_usb.Device()
        self.device.on_capture = self.on_capture
        self.lock = threading.Lock()
        self.play_buffer = bytearray()
        self.microphone_buffer = bytearray()
        self.running = True
        self.config_stamp = None
        self.problems = {}
        self.microphone_on = False
        self.level_peaks = [0, 0]
        self.level_time = time.monotonic()
        self.level_socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.equalizers = None
        self.eq_stamp = None
        self.highpass_on = False
        self.highpasses = [rew_filters.HighPass(RATE), rew_filters.HighPass(RATE)]

    # --- play direction: CABLE Output to the QA403 ---

    def record(self):
        wasapi.start_com()
        stream = None
        while self.running:
            if stream is None:
                try:
                    stream = wasapi.Stream(wasapi.CAPTURE, PLAY_SOURCE, RATE)
                    self.problems.pop("play", None)
                except LookupError:
                    self.problems["play"] = "VB-CABLE not found"
                except PermissionError:
                    self.problems["play"] = MICROPHONE_ACCESS_OFF
                except OSError as error:
                    self.problems["play"] = "VB-CABLE: %s" % error
                if stream is None:
                    time.sleep(RETRY_SECONDS)
                    continue
            try:
                data = stream.read()
            except OSError:
                stream.close()
                stream = None
                continue
            if data:
                with self.lock:
                    self.play_buffer += swap_channels(data)
                    trim(self.play_buffer, MAX_BUFFERED_CHUNKS * qa403_usb.CHUNK_SIZE)
            time.sleep(STEP_SECONDS)
        if stream:
            stream.close()

    # --- microphone direction: the QA403 input to Hi-Fi Cable Input ---

    def update_filters(self):
        """Loads the filter files while the EQ switch is on and reloads them when one changes; the high-pass switch."""
        self.highpass_on = settings.read_levels()["input_highpass"] == 1
        if not os.path.exists(settings.BRIDGE_EQ):
            self.equalizers, self.eq_stamp = None, None
            return
        paths = [settings.BRIDGE_EQ] + list(settings.EQ_FILES.values())
        stamp = tuple(os.stat(path).st_mtime_ns if os.path.exists(path) else 0 for path in paths)
        if stamp != self.eq_stamp:
            self.eq_stamp = stamp
            self.equalizers = {channel: rew_filters.Equalizer(path, RATE)
                               for channel, path in settings.EQ_FILES.items()}

    def equalize(self, chunk):
        """The left and right filter files on a device-order chunk (right first, then left)."""
        frames = to_frames(chunk)
        out = numpy.empty_like(frames)
        out[:, 0] = self.equalizers["right"].process(frames[:, 0])
        out[:, 1] = self.equalizers["left"].process(frames[:, 1])
        return to_bytes(out)

    def high_pass(self, chunk):
        frames = to_frames(chunk)
        out = numpy.empty_like(frames)
        for channel in (0, 1):
            out[:, channel] = self.highpasses[channel].process(frames[:, channel])
        return to_bytes(out)

    def on_capture(self, chunk):
        """Called by the USB drain thread for each block of 32-bit stereo input samples."""
        chunk = chunk[:len(chunk) - len(chunk) % 8]
        if self.highpass_on:
            chunk = self.high_pass(chunk)
        samples = array.array("i")
        samples.frombytes(chunk)
        if samples:
            self.level_peaks[0] = max(self.level_peaks[0], max(map(abs, samples[0::2])))
            self.level_peaks[1] = max(self.level_peaks[1], max(map(abs, samples[1::2])))
        now = time.monotonic()
        if now - self.level_time >= LEVEL_SECONDS:
            self.level_time = now
            message = "%.6f %.6f" % (self.level_peaks[0] / 2 ** 31, self.level_peaks[1] / 2 ** 31)
            self.level_peaks = [0, 0]
            try:
                self.level_socket.sendto(message.encode("ascii"), ("127.0.0.1", settings.LEVEL_PORT))
            except OSError:
                pass
        if self.microphone_on:
            with self.lock:
                self.microphone_buffer += chunk
                trim(self.microphone_buffer, MAX_BUFFERED_CHUNKS * qa403_usb.CHUNK_SIZE)

    def microphone(self):
        wasapi.start_com()
        stream = None
        while self.running:
            if not self.microphone_on:
                if stream:
                    stream.close()
                    stream = None
                with self.lock:
                    self.microphone_buffer.clear()
                time.sleep(RANGE_CHECK_SECONDS)
                continue
            if stream is None:
                try:
                    stream = wasapi.Stream(wasapi.RENDER, MICROPHONE_TARGET, RATE)
                    self.problems.pop("microphone", None)
                except (LookupError, OSError):
                    self.problems["microphone"] = "Hi-Fi Cable not found"
                    time.sleep(RETRY_SECONDS)
                    continue
            with self.lock:
                pending = bytes(self.microphone_buffer)
            if pending:
                try:
                    taken = stream.write(pending)
                except OSError:
                    stream.close()
                    stream = None
                    continue
                with self.lock:
                    del self.microphone_buffer[:taken]
            time.sleep(STEP_SECONDS)
        if stream:
            stream.close()

    # --- ranges, status, main loop ---

    def ranges(self, force=False):
        try:
            stamp = os.stat(settings.CONFIG_FILE).st_mtime_ns
        except OSError:
            stamp = 0
        if stamp == self.config_stamp and not force:
            return None
        self.config_stamp = stamp
        levels = settings.read_levels()
        return input_register(levels["input_range"]), levels["output_range"]

    def write_status(self, state):
        os.makedirs(settings.BRIDGE_FOLDER, exist_ok=True)
        status = {"pid": os.getpid(), "state": state, "time": time.time(), "rate": RATE,
                  "microphone": self.microphone_on, "problems": sorted(self.problems.values())}
        temporary = settings.BRIDGE_STATUS + ".tmp"
        with open(temporary, "w", encoding="utf-8") as handle:
            json.dump(status, handle, indent=2)
        os.replace(temporary, settings.BRIDGE_STATUS)

    def stop_requested(self):
        return os.path.exists(settings.BRIDGE_STOP)

    def run(self):
        while not self.device.open():
            self.write_status("waiting for the device")
            if self.stop_requested():
                return
            time.sleep(RETRY_SECONDS)
        threading.Thread(target=self.record, daemon=True).start()
        threading.Thread(target=self.microphone, daemon=True).start()
        input_reg, output_reg = self.ranges(force=True)
        self.device.start(RATE, input_reg, output_reg)
        silence = bytes(qa403_usb.CHUNK_SIZE)
        last_range, last_status = 0.0, 0.0
        try:
            while not self.stop_requested():
                now = time.monotonic()
                if now - last_range >= RANGE_CHECK_SECONDS:
                    last_range = now
                    self.microphone_on = os.path.exists(settings.BRIDGE_MICROPHONE)
                    self.update_filters()
                    changed = self.ranges()
                    if changed:
                        input_reg, output_reg = changed
                        self.device.set_register(qa403_usb.REG_INPUT_GAIN, input_reg)
                        self.device.set_register(qa403_usb.REG_OUTPUT_GAIN, output_reg)
                if now - last_status >= STATUS_SECONDS:
                    last_status = now
                    self.write_status("playing")
                with self.lock:
                    if len(self.play_buffer) >= qa403_usb.CHUNK_SIZE:
                        chunk = bytes(self.play_buffer[:qa403_usb.CHUNK_SIZE])
                        del self.play_buffer[:qa403_usb.CHUNK_SIZE]
                    else:
                        chunk = silence
                if self.equalizers:
                    chunk = self.equalize(chunk)
                result = self.device.play(chunk)
                if result not in (0, qa403_usb.ERROR_TIMEOUT):
                    break
        finally:
            self.running = False
            self.device.close()
            self.write_status("stopped")


def main():
    try:
        os.remove(settings.BRIDGE_STOP)
    except OSError:
        pass
    Bridge().run()


if __name__ == "__main__":
    main()
