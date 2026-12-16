"""The QA403 over libusb, with the register protocol of driver/usb_driver.c: start, rate, ranges, stream."""
import ctypes
import ctypes.util
import os
import sys
import threading

VENDOR_ID = 0x16C0
PRODUCT_ID = 0x4E39
ENDPOINT_REGISTERS = 0x01
ENDPOINT_PLAYBACK = 0x02
ENDPOINT_CAPTURE = 0x82
CHUNK_SIZE = 16384
REG_INPUT_GAIN = 5
REG_OUTPUT_GAIN = 6
REG_START_STOP = 8
REG_SAMPLE_RATE = 9
RATE_REGISTER = {48000: 0, 96000: 1, 192000: 2}
ERROR_TIMEOUT = -7


def load_libusb():
    if sys.platform == "win32":
        folder = os.path.dirname(sys.executable)
        if hasattr(os, "add_dll_directory"):
            os.add_dll_directory(folder)
        return ctypes.CDLL(os.path.join(folder, "libusb-1.0.dll"))
    return ctypes.CDLL(ctypes.util.find_library("usb-1.0") or "libusb-1.0.so.0")


class Device:
    """One claimed QA403; every method runs on the caller's thread except the capture drain."""

    def __init__(self):
        self.lib = load_libusb()
        self.lib.libusb_open_device_with_vid_pid.restype = ctypes.c_void_p
        self.lib.libusb_open_device_with_vid_pid.argtypes = [ctypes.c_void_p, ctypes.c_uint16, ctypes.c_uint16]
        self.lib.libusb_bulk_transfer.argtypes = [ctypes.c_void_p, ctypes.c_ubyte, ctypes.c_char_p, ctypes.c_int,
                                                  ctypes.POINTER(ctypes.c_int), ctypes.c_uint]
        for name in ("libusb_claim_interface", "libusb_release_interface"):
            getattr(self.lib, name).argtypes = [ctypes.c_void_p, ctypes.c_int]
        self.lib.libusb_close.argtypes = [ctypes.c_void_p]
        self.lib.libusb_exit.argtypes = [ctypes.c_void_p]
        self.context = ctypes.c_void_p()
        self.handle = None
        self.draining = False
        self.drain_thread = None
        self.on_capture = None

    def open(self):
        """Opens and claims the device; False when it is missing or held by another program."""
        if self.lib.libusb_init(ctypes.byref(self.context)) != 0:
            return False
        self.handle = self.lib.libusb_open_device_with_vid_pid(self.context, VENDOR_ID, PRODUCT_ID)
        if not self.handle:
            self.lib.libusb_exit(self.context)
            return False
        if self.lib.libusb_claim_interface(self.handle, 0) != 0:
            self.lib.libusb_close(self.handle)
            self.lib.libusb_exit(self.context)
            self.handle = None
            return False
        return True

    def transfer(self, endpoint, data, timeout_ms=1000):
        actual = ctypes.c_int(0)
        result = self.lib.libusb_bulk_transfer(self.handle, endpoint, data, len(data), ctypes.byref(actual),
                                               timeout_ms)
        return result, actual.value

    def set_register(self, register, value):
        packet = bytes([register]) + int(value).to_bytes(4, "big")
        self.transfer(ENDPOINT_REGISTERS, packet)

    def start(self, rate, input_register, output_register):
        self.stop_stream()
        self.set_register(REG_START_STOP, 0)
        threading.Event().wait(0.1)
        self.set_register(REG_SAMPLE_RATE, RATE_REGISTER[rate])
        self.set_register(REG_INPUT_GAIN, input_register)
        self.set_register(REG_OUTPUT_GAIN, output_register)
        self.set_register(REG_START_STOP, 5)
        self.draining = True
        self.drain_thread = threading.Thread(target=self.drain, daemon=True)
        self.drain_thread.start()

    def drain(self):
        """Reads the capture endpoint so the device keeps streaming; each block goes to on_capture when set."""
        buffer = ctypes.create_string_buffer(CHUNK_SIZE)
        while self.draining:
            result, length = self.transfer(ENDPOINT_CAPTURE, buffer)
            if result == 0 and length and self.on_capture:
                self.on_capture(buffer.raw[:length])

    def play(self, chunk):
        """Sends one CHUNK_SIZE block of 32-bit stereo samples, device channel order; blocks at the device rate."""
        return self.transfer(ENDPOINT_PLAYBACK, chunk)[0]

    def stop_stream(self):
        if self.drain_thread:
            self.draining = False
            self.drain_thread.join(timeout=2)
            self.drain_thread = None

    def close(self):
        if self.handle:
            self.stop_stream()
            self.set_register(REG_START_STOP, 0)
            self.lib.libusb_release_interface(self.handle, 0)
            self.lib.libusb_close(self.handle)
            self.lib.libusb_exit(self.context)
            self.handle = None
