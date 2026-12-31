"""What a stretch of the programme's sound is like, second by second: talk, a tune, or neither (2026-12-23).

The voice check (FireRedVAD) calls singing and many tunes a voice, and a quiet voice under a tune is missed, so
it never decides alone. This module measures five more things on the rendered programme (16 kHz mono) and
``cut_stretches`` weighs them together. Arithmetic on short pieces only: no model, no network, and never more
than ``BLOCK`` seconds of sound in memory, whatever the length of the film.
"""
from __future__ import annotations

RATE = 16000
BLOCK = 30                      # seconds read at a time
SILENT_DB = -52                 # below this nothing is heard next to a voice
MEASURES = ("pauses", "glide", "held", "steady", "purity", "flux")
# A logistic line through those measures, found on real recordings: a streamer's separated voice alone, over the
# game and over three tunes, against the game and eight tunes alone (docs/architecture/cut-list.md).
WEIGHTS = (7.952, 6.517, 3.775, -30.826, -1.201, -1.9)
BIAS = 25.278


def measure(samples):
    """One row per second: level in dB and the ``MEASURES``. ``samples``: float32, whole seconds."""
    import numpy as np
    count = len(samples) // RATE
    if not count:
        return np.zeros((0, 1 + len(MEASURES)), "float32")
    x = np.asarray(samples[:count * RATE], "float32")
    # 20 ms steps: how much of a second falls well under its own mean (words have gaps, a tune does not).
    fine = np.sqrt(np.mean(x.reshape(count, 50, 320) ** 2, axis=2) + 1e-12)
    level = 20 * np.log10(np.sqrt(np.mean(fine ** 2, axis=1)) + 1e-9)
    pauses = np.mean(fine < .5 * fine.mean(axis=1, keepdims=True), axis=1)
    # 40 ms pictures of the spectrum: does the next one look the same, and do a few tones hold all of it?
    frames = x.reshape(count, 25, 640) * np.hanning(640).astype("float32")
    mag = np.abs(np.fft.rfft(frames, axis=2)).astype("float32")
    norm = mag / np.maximum(np.linalg.norm(mag, axis=2, keepdims=True), 1e-8)
    steady = np.median((norm[:, :-1] * norm[:, 1:]).sum(axis=2), axis=1)
    purity = np.mean(np.partition(norm ** 2, -6, axis=2)[..., -6:].sum(axis=2), axis=1)
    flux = np.mean(np.maximum(0, norm[:, 1:] - norm[:, :-1]).sum(axis=2), axis=1)
    # The strongest tone between 80 and 1200 Hz: held on one note, or sliding as a voice does?
    pad = np.concatenate((x, np.zeros(1024, "float32")))
    window = np.lib.stride_tricks.sliding_window_view(pad, 1024)[::320][:count * 50]
    tone = np.abs(np.fft.rfft(window * np.hanning(1024).astype("float32"), axis=1))[:, 4:78]
    peak = np.clip(np.argmax(tone, axis=1), 1, tone.shape[1] - 2)
    row = np.arange(len(peak))
    left, mid, right = tone[row, peak - 1], tone[row, peak], tone[row, peak + 1]
    shift = .5 * (left - right) / np.minimum(left - 2 * mid + right, -1e-9)
    pitch = 12 * np.log2((peak + 4 + np.clip(shift, -.5, .5)) * RATE / 1024)
    step = np.abs(np.diff(pitch, append=pitch[-1:])).reshape(count, 50)
    held, glide = np.mean(step < .2, axis=1), np.mean((step >= .2) & (step < 2.5), axis=1)
    return np.stack((level, pauses, glide, held, steady, purity, flux), axis=1).astype("float32")


def talk_of(rows):
    """How much each second sounds like somebody talking, 0 to 1."""
    import numpy as np
    return 1 / (1 + np.exp(-np.clip(rows[:, 1:] @ np.array(WEIGHTS) + BIAS, -30, 30)))


def bursts(samples):
    """Where the vocal band suddenly swells: a laugh, a gasp, a shout. [(start_ms, end_ms, how many times louder)]"""
    import numpy as np
    x = np.asarray(samples[:len(samples) // 640 * 640], "float32").reshape(-1, 640)
    if len(x) < 25:
        return []
    rms = np.sqrt(np.mean(x ** 2, axis=1))
    mag = np.abs(np.fft.rfft(x * np.hanning(640).astype("float32")))
    vocal = np.sum(mag[:, 4:160] ** 2, axis=1) / np.maximum(np.sum(mag ** 2, axis=1), 1e-9)
    floor = max(.002, float(np.median(rms)))
    loud = (rms > max(.025, floor * 2.8)) & (vocal > .55)
    edges = np.flatnonzero(np.diff(np.r_[False, loud, False])).reshape(-1, 2)
    return [(int(i) * 40, int(j) * 40, float(rms[i:j].max() / floor)) for i, j in edges if 3 <= j - i <= 40]


def read(stream, start_ms, end_ms, check=lambda: None):
    """``measure`` and ``bursts`` over any length of an open 16 kHz mono PCM16 file, a block at a time."""
    import numpy as np
    rows, swells = [], []
    first, last = round(start_ms * RATE / 1000), min(stream.getnframes(), round(end_ms * RATE / 1000))
    while last - first >= RATE:
        check()
        stream.setpos(first)
        size = min(BLOCK * RATE, (last - first) // RATE * RATE)
        x = np.frombuffer(stream.readframes(size), dtype="<i2").astype("float32") / 32768
        if len(x) < size:
            break
        rows.append(measure(x))
        at = round(first * 1000 / RATE)
        swells.extend((at + a, at + b, k) for a, b, k in bursts(x))
        first += size
    return (np.concatenate(rows) if rows else np.zeros((0, 1 + len(MEASURES)), "float32")), swells
