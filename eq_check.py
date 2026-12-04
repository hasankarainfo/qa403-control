"""Measures what the equalizer chain does: plays a tone into the qa403-eq sink, records what
reaches the analyzer output (its monitor), and prints the level of each channel.

Usage: python3 -I eq_check.py <frequency Hz> [<frequency Hz> ...]
The tone is quiet (-30 dB full scale) and lasts about one second per frequency.
"""
import math
import struct
import subprocess
import sys
import time

RATE = 48000
LEVEL_DB = -30.0
SECONDS = 1.5


def tone(frequency):
    amplitude = 10 ** (LEVEL_DB / 20)
    frames = []
    for index in range(int(RATE * SECONDS)):
        value = amplitude * math.sin(2 * math.pi * frequency * index / RATE)
        frames.append(struct.pack("<ff", value, value))
    return b"".join(frames)


def level(samples):
    mean_square = sum(v * v for v in samples) / len(samples)
    return 20 * math.log10(math.sqrt(mean_square) * math.sqrt(2)) if mean_square > 0 else None


def measure(frequency):
    recorder = subprocess.Popen(
        ["parec", "--device=qa403-output.monitor", "--raw", "--format=float32le",
         "--rate=%d" % RATE, "--channels=2", "--latency-msec=20"],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    time.sleep(0.3)
    player = subprocess.Popen(
        ["pacat", "--device=qa403-eq", "--raw", "--format=float32le",
         "--rate=%d" % RATE, "--channels=2"], stdin=subprocess.PIPE, stderr=subprocess.DEVNULL)
    player.communicate(tone(frequency))
    time.sleep(0.3)
    recorder.terminate()
    data = recorder.stdout.read()
    count = len(data) // 4
    samples = struct.unpack("<%df" % count, data[: count * 4])
    left, right = samples[0::2], samples[1::2]
    # Keep only the loud middle of the recording: the tone, not the silence around it.
    peak = max(abs(v) for v in left + right) or 1.0
    start = next(i for i, v in enumerate(right) if abs(v) > peak * 0.3) + RATE // 4
    stop = start + RATE // 2
    return level(left[start:stop]), level(right[start:stop])


def main():
    for frequency in (float(argument) for argument in sys.argv[1:]):
        left, right = measure(frequency)
        print("%7.0f Hz  left %6.1f dB  right %6.1f dB  difference %5.1f dB"
              % (frequency, left, right, left - right))


if __name__ == "__main__":
    main()
