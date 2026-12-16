"""Plays Windows sound to the QA403: receives the Scream virtual sound card's stream and sends it over USB.

It owns the device while it runs, so ASIO401 cannot open it; the window stops it before REW starts.
The output and input ranges follow ASIO401.toml, re-read four times a second and switched at once.
"""
import json
import os
import socket
import struct
import threading
import time

import backend_windows as settings
import qa403_usb

SCREAM_GROUP = "239.255.77.77"
SCREAM_PORT = 4010
HEADER_SIZE = 5
RANGE_CHECK_SECONDS = 0.25
STATUS_SECONDS = 1.0
MAX_BUFFERED_CHUNKS = 4


def input_register(index):
    """ASIO401's input steps (+42 to 0 dBV) mapped to the nearest hardware range (+42 to -8 dBV, 10 dB apart)."""
    return max(0, min(5, round((42.0 - settings.INPUT_DBV[index]) / 10.0)))


def scream_rate(marker):
    base = 44100 if marker & 0x80 else 48000
    return base * max(1, marker & 0x7F)


def to_device(data, width, channels):
    """Scream PCM (16, 24 or 32 bit, any channel count) to 32-bit stereo with the device's swapped channel order."""
    frame = width * channels
    frames = len(data) // frame
    data = data[:frames * frame]
    out = bytearray(frames * 8)
    right = 1 if channels > 1 else 0
    for slot, channel in ((0, right), (1, 0)):
        for byte in range(width):
            out[slot * 4 + (4 - width) + byte::8] = data[channel * width + byte::frame]
    return bytes(out)


class Bridge:
    def __init__(self):
        self.device = qa403_usb.Device()
        self.lock = threading.Lock()
        self.buffer = bytearray()
        self.rate = 48000
        self.wanted_rate = 48000
        self.unsupported = None
        self.packets = 0
        self.running = True
        self.config_stamp = None

    def receive(self):
        receiver = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
        receiver.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        receiver.bind(("", SCREAM_PORT))
        membership = struct.pack("4s4s", socket.inet_aton(SCREAM_GROUP), socket.inet_aton("0.0.0.0"))
        try:
            receiver.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, membership)
        except OSError:
            pass
        receiver.settimeout(0.5)
        while self.running:
            try:
                packet = receiver.recv(2048)
            except socket.timeout:
                continue
            if len(packet) <= HEADER_SIZE:
                continue
            rate, width, channels = scream_rate(packet[0]), packet[1] // 8, packet[2]
            if rate not in qa403_usb.RATE_REGISTER or width not in (2, 3, 4) or channels < 1:
                self.unsupported = "%d Hz %d bit" % (rate, width * 8)
                continue
            self.unsupported = None
            samples = to_device(packet[HEADER_SIZE:], width, channels)
            with self.lock:
                self.wanted_rate = rate
                self.buffer += samples
                excess = len(self.buffer) - MAX_BUFFERED_CHUNKS * qa403_usb.CHUNK_SIZE
                if excess > 0:
                    del self.buffer[:excess - excess % 8]
                self.packets += 1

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
        status = {"pid": os.getpid(), "state": state, "time": time.time(), "rate": self.rate,
                  "packets": self.packets, "unsupported": self.unsupported}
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
            time.sleep(2)
        threading.Thread(target=self.receive, daemon=True).start()
        input_reg, output_reg = self.ranges(force=True)
        self.device.start(self.rate, input_reg, output_reg)
        silence = bytes(qa403_usb.CHUNK_SIZE)
        last_range, last_status = 0.0, 0.0
        try:
            while not self.stop_requested():
                now = time.monotonic()
                if now - last_range >= RANGE_CHECK_SECONDS:
                    last_range = now
                    changed = self.ranges()
                    if changed:
                        input_reg, output_reg = changed
                        self.device.set_register(qa403_usb.REG_INPUT_GAIN, input_reg)
                        self.device.set_register(qa403_usb.REG_OUTPUT_GAIN, output_reg)
                if now - last_status >= STATUS_SECONDS:
                    last_status = now
                    self.write_status("playing")
                with self.lock:
                    if self.wanted_rate != self.rate:
                        self.rate = self.wanted_rate
                        self.buffer.clear()
                        restart = True
                    else:
                        restart = False
                    if len(self.buffer) >= qa403_usb.CHUNK_SIZE:
                        chunk = bytes(self.buffer[:qa403_usb.CHUNK_SIZE])
                        del self.buffer[:qa403_usb.CHUNK_SIZE]
                    else:
                        chunk = silence
                if restart:
                    self.device.start(self.rate, input_reg, output_reg)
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
