"""REW's filter export (Equalizer APO text) read for every platform: the filters, their response, and processors
for blocks of samples (numpy when present, pure Python otherwise). Also the 2 Hz input high-pass."""
import cmath
import math
import re

try:
    import numpy
except ImportError:
    numpy = None

FLAT_TEXT = "Preamp: 0 dB\n"
TAPS = 16384
DEFAULT_Q = 0.7071
KINDS = {"PK", "LS", "LSC", "HS", "HSC", "LP", "LPQ", "HP", "HPQ", "NO", "AP"}
FILTER_LINE = re.compile(r"Filter\s*\d*\s*:\s*ON\s+(\w+)(.*)", re.I)


def _number(pattern, text, default=None):
    match = re.search(pattern, text, re.I)
    return float(match.group(1)) if match else default


def parse(path):
    """(preamp dB, [(kind, fc, gain dB, q)]) of the filters switched on; kinds not in KINDS are skipped."""
    preamp, filters = 0.0, []
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            lines = handle.read().splitlines()
    except OSError:
        return preamp, filters
    for line in lines:
        text = line.strip()
        if text.lower().startswith("preamp:"):
            preamp = _number(r"(-?\d+(?:\.\d+)?)", text, 0.0)
            continue
        match = FILTER_LINE.match(text)
        if not match:
            continue
        kind, rest = match.group(1).upper(), match.group(2)
        fc = _number(r"Fc\s+(\d+(?:\.\d+)?)", rest)
        if kind not in KINDS or fc is None:
            continue
        filters.append((kind, fc, _number(r"Gain\s+(-?\d+(?:\.\d+)?)", rest, 0.0),
                        _number(r"Q\s+(\d+(?:\.\d+)?)", rest)))
    return preamp, filters


def coefficients(kind, fc, gain, q, rate):
    """Normalised biquad (b0, b1, b2, a1, a2) by the audio EQ cookbook formulas."""
    amplitude = 10 ** (gain / 40.0)
    omega = 2 * math.pi * fc / rate
    cosine, sine = math.cos(omega), math.sin(omega)
    alpha = sine / (2 * (q or DEFAULT_Q))
    if kind == "PK":
        b = (1 + alpha * amplitude, -2 * cosine, 1 - alpha * amplitude)
        a = (1 + alpha / amplitude, -2 * cosine, 1 - alpha / amplitude)
    elif kind in ("LS", "LSC", "HS", "HSC"):
        root = 2 * math.sqrt(amplitude) * alpha
        plus, minus = amplitude + 1, amplitude - 1
        if kind in ("LS", "LSC"):
            b = (amplitude * (plus - minus * cosine + root), 2 * amplitude * (minus - plus * cosine),
                 amplitude * (plus - minus * cosine - root))
            a = (plus + minus * cosine + root, -2 * (minus + plus * cosine), plus + minus * cosine - root)
        else:
            b = (amplitude * (plus + minus * cosine + root), -2 * amplitude * (minus + plus * cosine),
                 amplitude * (plus + minus * cosine - root))
            a = (plus - minus * cosine + root, 2 * (minus - plus * cosine), plus - minus * cosine - root)
    elif kind in ("LP", "LPQ"):
        b = ((1 - cosine) / 2, 1 - cosine, (1 - cosine) / 2)
        a = (1 + alpha, -2 * cosine, 1 - alpha)
    elif kind in ("HP", "HPQ"):
        b = ((1 + cosine) / 2, -(1 + cosine), (1 + cosine) / 2)
        a = (1 + alpha, -2 * cosine, 1 - alpha)
    elif kind == "NO":
        b = (1, -2 * cosine, 1)
        a = (1 + alpha, -2 * cosine, 1 - alpha)
    else:
        b = (1 - alpha, -2 * cosine, 1 + alpha)
        a = (1 + alpha, -2 * cosine, 1 - alpha)
    return b[0] / a[0], b[1] / a[0], b[2] / a[0], a[1] / a[0], a[2] / a[0]


def response_db(sections, gain, frequency, rate):
    """The cascade's level in dB at one frequency."""
    z = cmath.exp(-1j * 2 * math.pi * frequency / rate)
    total = complex(gain)
    for b0, b1, b2, a1, a2 in sections:
        total *= (b0 + b1 * z + b2 * z * z) / (1 + a1 * z + a2 * z * z)
    return 20 * math.log10(abs(total))


def run_sections(sections, states, samples):
    """Pure Python cascade (transposed direct form II); states are updated in place."""
    out = list(samples)
    for (b0, b1, b2, a1, a2), state in zip(sections, states):
        first, second = state
        for index, value in enumerate(out):
            result = b0 * value + first
            first = b1 * value - a1 * result + second
            second = b2 * value - a2 * result
            out[index] = result
        state[0], state[1] = first, second
    return out


class Equalizer:
    """One channel: a filter file's preamp and filters applied to blocks of float samples, state kept between blocks."""

    def __init__(self, path, rate, taps=TAPS):
        preamp, filters = parse(path)
        self.gain = 10 ** (preamp / 20.0)
        self.sections = [coefficients(kind, fc, gain, q, rate) for kind, fc, gain, q in filters]
        self.flat = not self.sections and preamp == 0
        self.states = [[0.0, 0.0] for _ in self.sections]
        self.taps = None
        if numpy is not None and not self.flat:
            impulse = [0.0] * taps
            impulse[0] = self.gain
            self.taps = numpy.array(run_sections(self.sections, [[0.0, 0.0] for _ in self.sections], impulse))
            self.tail = numpy.zeros(taps - 1)
            self.spectra = {}

    def process(self, samples):
        """Filtered copy of samples (a numpy array with numpy, else a list)."""
        if self.flat:
            return samples
        if self.taps is None:
            return [value * self.gain for value in run_sections(self.sections, self.states, samples)]
        count = len(samples)
        size = 1 << (count + len(self.taps) - 2).bit_length()
        if size not in self.spectra:
            self.spectra[size] = numpy.fft.rfft(self.taps, size)
        full = numpy.fft.irfft(numpy.fft.rfft(samples, size) * self.spectra[size], size)[:count + len(self.taps) - 1]
        full[:len(self.tail)] += self.tail
        self.tail = full[count:].copy()
        return full[:count]


class HighPass:
    """First-order high-pass (bilinear), 2 Hz by default, for one channel; state kept between blocks."""

    def __init__(self, rate, corner=2.0):
        k = math.tan(math.pi * corner / rate)
        self.b0 = 1 / (1 + k)
        self.pole = (1 - k) / (1 + k)
        self.last_input = 0.0
        self.last_output = 0.0

    def response_db(self, frequency, rate):
        z = cmath.exp(-1j * 2 * math.pi * frequency / rate)
        return 20 * math.log10(abs(self.b0 * (1 - z) / (1 - self.pole * z)))

    def process(self, samples):
        if numpy is None:
            out = []
            for value in samples:
                self.last_output = self.pole * self.last_output + self.b0 * (value - self.last_input)
                self.last_input = value
                out.append(self.last_output)
            return out
        samples = numpy.asarray(samples, dtype=float)
        result = numpy.empty_like(samples)
        for start in range(0, len(samples), 4096):
            block = samples[start:start + 4096]
            drive = self.b0 * numpy.diff(block, prepend=self.last_input)
            powers = self.pole ** numpy.arange(len(block))
            values = powers * (self.pole * self.last_output + numpy.cumsum(drive / powers))
            result[start:start + len(block)] = values
            self.last_input, self.last_output = block[-1], values[-1]
        return result
