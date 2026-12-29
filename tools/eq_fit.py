#!/usr/bin/env python3
"""Fit the buds' 10-band EQ to a measured frequency response and a target.

Measurement: EarFun Clip 2, AAC, left bud, by dhrme.nl/sound (points read off their graph,
relative values only). Target: approximately the Harman in-ear 2019 curve, relative to 1 kHz.
Prints the fitted gains (the "neutral" preset), and the EQ that reproduces EarFun's own
"Bass Boost" measurement, which checks the filter model (peaking, Q 0.7).
"""
import math

# Hz: (dB default EQ, dB EarFun "Bass Boost"), as plotted (absolute level is arbitrary).
MEASURED = {
    25: (27.6, 31.1), 31.5: (32.3, 35.1), 40: (36.9, 40.4), 50: (41.5, 45.3), 63: (44.6, 49.2),
    80: (46.7, 51.3), 100: (47.6, 51.8), 125: (47.8, 51.5), 160: (46.9, 50.0), 200: (46.4, 48.8),
    250: (46.6, 48.4), 315: (47.6, 48.9), 400: (48.5, 49.3), 500: (49.7, 50.2), 630: (50.9, 51.2),
    800: (51.8, 52.0), 1000: (52.4, 52.5), 1250: (53.3, 53.3), 1600: (55.5, 55.5),
    2000: (59.0, 58.9), 2500: (65.0, 64.9), 3150: (68.9, 68.8), 4000: (66.2, 66.1),
    5000: (67.3, 67.2), 6300: (63.4, 63.3), 8000: (55.3, 55.2), 10000: (53.7, 53.6),
    12500: (48.6, 48.6), 16000: (30.0, 30.0),
}
TARGET = {20: 9.5, 31.5: 9.3, 50: 8.6, 63: 8.2, 100: 6.5, 125: 5.6, 200: 2.8, 300: 1.0, 500: 0.2,
          1000: 0, 1500: 1.5, 2000: 4.0, 2500: 7.0, 3000: 8.5, 4000: 7.5, 5000: 5.5, 6300: 3.0,
          8000: 1.0, 10000: -1.0, 12500: -3.0, 16000: -6.0}
HZ = [31.5, 63, 125, 250, 500, 1000, 2000, 4000, 8000, 16000]
GAINS = [-6, -5, -4, -3.5, -3, -2.5, -2, -1.5, -1, -0.5, 0, 0.5, 1, 1.5, 2, 2.5, 3, 3.5, 4, 5, 6]
FREQS = sorted(MEASURED)


def peaking(f, f0, gain, q=0.7, fs=48000):
    a, w0 = 10 ** (gain / 40), 2 * math.pi * f0 / fs
    alpha = math.sin(w0) / (2 * q)
    b = (1 + alpha * a, -2 * math.cos(w0), 1 - alpha * a)
    d = (1 + alpha / a, -2 * math.cos(w0), 1 - alpha / a)
    z = complex(math.cos(2 * math.pi * f / fs), -math.sin(2 * math.pi * f / fs))
    return 20 * math.log10(abs((b[0] + b[1] * z + b[2] * z * z) / (d[0] + d[1] * z + d[2] * z * z)))


def eq(f, gains):
    return sum(peaking(f, f0, g) for f0, g in zip(HZ, gains) if g)


def target(f):
    xs = sorted(TARGET)
    for a, b in zip(xs, xs[1:]):
        if a <= f <= b:
            t = (math.log10(f) - math.log10(a)) / (math.log10(b) - math.log10(a))
            return TARGET[a] + t * (TARGET[b] - TARGET[a])
    return TARGET[xs[-1]]


def weight(f):
    return 1.0 if 60 <= f <= 12000 else 0.2  # open-ear bass and the top octave can't be trusted


def descend(err, limits):
    """Greedy search over the allowed gain steps, one band at a time."""
    g = [0] * 10
    best = err(g)
    while True:
        improved = False
        for i in range(10):
            for v in GAINS:
                if limits[i][0] <= v <= limits[i][1]:
                    trial = g[:i] + [v] + g[i + 1:]
                    e = err(trial)
                    if e < best - 1e-9:
                        g, best, improved = trial, e, True
        if not improved:
            return g


def deviation(g):
    """Weighted error from the target; a constant offset (volume) is free."""
    d = [(MEASURED[f][0] - MEASURED[1000][0] + eq(f, g) - target(f), weight(f)) for f in FREQS]
    off = sum(x * w for x, w in d) / sum(w for _, w in d)
    return sum(w * (x - off) ** 2 for x, w in d)


if __name__ == "__main__":
    neutral = descend(deviation, [(-6, 6)] * 9 + [(-6, 0)])
    print("neutral gains (dB):", neutral)
    print("slider positions:  ", [GAINS.index(g) - 10 for g in neutral])

    def boost_error(g):
        return sum((MEASURED[f][1] - MEASURED[f][0] - eq(f, g)) ** 2 for f in FREQS if f <= 2000)
    boost = descend(boost_error, [(-6, 6)] * 5 + [(0, 0)] * 5)
    n = sum(1 for f in FREQS if f <= 2000)
    print(f"EarFun's Bass Boost ~ {boost[:5]} dB at {HZ[:5]} Hz, "
          f"rms {math.sqrt(boost_error(boost) / n):.2f} dB")
