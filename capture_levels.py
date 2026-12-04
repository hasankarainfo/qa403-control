"""Print the level of each channel of a 32-bit stereo recording made from the analyzer.

Usage: python3 -I capture_levels.py <recording file> [seconds to skip at the start]
"""
import math
import struct
import sys

HEADER_BYTES = 44
FULL_SCALE = 2 ** 31


def decibels(value):
    return round(20 * math.log10(value / FULL_SCALE), 1) if value else None


def main():
    path = sys.argv[1]
    skip_seconds = float(sys.argv[2]) if len(sys.argv) > 2 else 0.1
    with open(path, "rb") as handle:
        data = handle.read()[HEADER_BYTES:]
    count = len(data) // 4
    samples = struct.unpack("<%di" % count, data[: count * 4])
    skip_frames = int(skip_seconds * 48000)
    for channel in (0, 1):
        values = samples[channel::2][skip_frames:]
        if not values:
            print("channel", channel, "no data")
            continue
        mean_square_root = math.sqrt(sum(v * v for v in values) / len(values))
        peak = max(abs(v) for v in values)
        nonzero = sum(1 for v in values if v)
        print(
            "channel", channel,
            "frames", len(values),
            "nonzero", nonzero,
            "average level dB full scale", decibels(mean_square_root),
            "peak dB full scale", decibels(peak),
        )
        block = 4800
        for start in range(0, len(values) - block + 1, block):
            part = values[start:start + block]
            offset = sum(part) / block
            spread = math.sqrt(sum((v - offset) ** 2 for v in part) / block)
            print(
                "  block at second", round((skip_frames + start) / 48000, 1),
                "offset dB full scale", decibels(abs(offset)),
                "variation dB full scale", decibels(spread),
                "peak dB full scale", decibels(max(abs(v) for v in part)),
            )


if __name__ == "__main__":
    main()
