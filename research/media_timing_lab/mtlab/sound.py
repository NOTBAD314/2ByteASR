"""Sound that says where it came from.

Every stream is its own band-limited noise (200 Hz to 7 kHz, no notes, no rhythm), made from a
seed. It is defined as a continuous function of time, so the same instant can be evaluated at
any sample rate and between samples, and a few milliseconds of an export are enough to find
the exact source position by correlation.
"""
from __future__ import annotations

from fractions import Fraction
from functools import lru_cache

import numpy as np

from .timebase import as_fraction, ceil, floor

LOW, HIGH, LEVEL = 200, 7000, 0.1            # Hz, Hz, RMS (-20 dBFS)


def stream_key(key: int, stream: int = 0) -> int:
    return key * 16 + stream


@lru_cache(maxsize=64)
def _spectrum(identity: int, period_cs: int):
    period = period_cs / 100
    low, high = int(LOW * period), int(HIGH * period)
    rng = np.random.default_rng(0x2B17E000 + identity)
    bins = rng.normal(size=(high - low + 1, 2)) @ np.array([1, 1j])
    return low, bins * (LEVEL / np.sqrt(np.sum(np.abs(bins) ** 2) / 2))


@lru_cache(maxsize=24)
def _table(identity: int, period_cs: int, rate: int, shift: Fraction):
    """One whole period sampled at ``shift + i / rate`` seconds."""
    count = rate * period_cs // 100
    low, bins = _spectrum(identity, period_cs)
    spectrum = np.zeros(count // 2 + 1, complex)
    index = np.arange(low, low + len(bins))
    spectrum[index] = bins / 2 * np.exp(2j * np.pi * index * float(shift) * 100 / period_cs)
    return np.fft.irfft(spectrum, count) * count


def _period(seconds: Fraction) -> int:
    """Length of the repeating noise, a second longer than the stream, in 10 ms steps."""
    return ceil(seconds * 100) + 100


def programme(identity: int, seconds, rate: int, begin=0, count: int | None = None) -> np.ndarray:
    """``count`` samples of a stream from source position ``begin`` (seconds after its first sample).

    Outside the stream there is silence, as in the file.
    """
    seconds, begin = as_fraction(seconds), as_fraction(begin)
    count = floor(seconds * rate) if count is None else count
    first = floor(begin * rate)
    table = _table(identity, _period(seconds), rate, begin - Fraction(first, rate))
    index = np.arange(first, first + count)
    out = np.take(table, index, mode='wrap')
    time = begin + 0                                    # exact test of the stream's own edges
    before = max(0, min(count, ceil(-time * rate)))
    after = max(0, min(count, ceil((seconds - time) * rate)))
    out[:before] = 0
    out[after:] = 0
    return out


def correlate(piece: np.ndarray, reference: np.ndarray):
    """Normalised correlation of ``piece`` at every position of ``reference``: (position, score)."""
    size = len(piece)
    if size == 0 or len(reference) < size:
        return 0., 0.
    power = float(np.dot(piece, piece))
    if power < size * 1e-10:
        return 0., 0.
    length = 1 << (len(reference) + size - 1).bit_length()
    product = np.fft.irfft(np.fft.rfft(reference, length) * np.conj(np.fft.rfft(piece, length)), length)
    raw = product[:len(reference) - size + 1]
    energy = np.concatenate([[0.], np.cumsum(reference ** 2)])
    local = np.maximum(energy[size:] - energy[:-size], power * 1e-3)
    score = raw / np.sqrt(local * power)
    best = int(np.argmax(score))
    place = float(best)
    if 0 < best < len(score) - 1:                       # the peak between samples
        a, b, c = score[best - 1:best + 2]
        curve = a - 2 * b + c
        if curve < 0:
            place += .5 * (a - c) / curve
    return place, float(score[best])


def change_point(piece: np.ndarray, before: np.ndarray, after: np.ndarray) -> int:
    """Sample at which ``piece`` stops being ``before`` and starts being ``after`` (least squares)."""
    first = np.concatenate([[0.], np.cumsum((piece - before) ** 2)])
    second = np.cumsum(((piece - after) ** 2)[::-1])[::-1]
    return int(np.argmin(first + np.concatenate([second, [0.]])))
