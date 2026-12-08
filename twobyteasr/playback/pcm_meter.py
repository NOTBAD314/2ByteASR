"""Project-bus peak and EBU R128 loudness measured on the PCM the sink plays.

2026-12-06: the Studio loudness strip used to start its own FFmpeg process
(K-weighting biquads + join) every time playback resumed or jumped, decoding
the same audio the endpoint was already playing (136 processes in five
minutes on a real session). The audio endpoint now measures the exact float
mix it hands to the native sink and sends a tiny ``(peak_l, peak_r, short,
integrated)`` record at most 20 times a second.

The K-weighting filter is the ITU-R BS.1770 two-stage IIR (shelf + RLB
high-pass). Coefficients are derived for the negotiated output rate the same
way libebur128 does, so 44.1 kHz or 96 kHz endpoints measure correctly.
Filtering is exact (no FIR truncation): each block is ``T @ x + Z @ state``
where ``T`` is the lower-triangular Toeplitz impulse-response matrix and ``Z``
maps the four direct-form-I state values onto the block. Both are computed
once per rate; the matrix product runs in BLAS, so a 10 ms block costs tens
of microseconds and the whole stage needs NumPy only (SciPy is not shipped).
"""
from __future__ import annotations

from collections import deque
import math
import time

import numpy as np

BLOCK_FRAMES = 256
PUBLISH_INTERVAL_S = 0.05     # at most 20 records per second
# 400 ms gating blocks with 75 % overlap; short term = 3 s.
_HOP_SECONDS = 0.1


def k_weighting_coefficients(sample_rate: float):
    """Return ((b, a) shelf, (b, a) high-pass) for ``sample_rate`` (libebur128)."""
    fs = float(sample_rate)
    f0 = 1681.974450955533
    gain = 3.999843853973347
    q = 0.7071752369554196
    k = math.tan(math.pi * f0 / fs)
    vh = 10.0 ** (gain / 20.0)
    vb = vh ** 0.4996667741545416
    a0 = 1.0 + k / q + k * k
    shelf_b = ((vh + vb * k / q + k * k) / a0, 2.0 * (k * k - vh) / a0, (vh - vb * k / q + k * k) / a0)
    shelf_a = (1.0, 2.0 * (k * k - 1.0) / a0, (1.0 - k / q + k * k) / a0)
    f0 = 38.13547087602444
    q = 0.5003270373238773
    k = math.tan(math.pi * f0 / fs)
    a0 = 1.0 + k / q + k * k
    highpass_b = (1.0, -2.0, 1.0)
    highpass_a = (1.0, 2.0 * (k * k - 1.0) / a0, (1.0 - k / q + k * k) / a0)
    return (shelf_b, shelf_a), (highpass_b, highpass_a)


class _Biquad:
    """Exact block biquad: y = T @ x + Z @ [x[-1], x[-2], y[-1], y[-2]]."""

    def __init__(self, b, a, block: int = BLOCK_FRAMES) -> None:
        b0, b1, b2 = (float(value) for value in b)
        _, a1, a2 = (float(value) for value in a)
        self.block = int(block)

        def run(x, state):
            x1, x2, y1, y2 = state
            out = np.empty(self.block)
            for index in range(self.block):
                value = x[index]
                y = b0 * value + b1 * x1 + b2 * x2 - a1 * y1 - a2 * y2
                out[index] = y
                x2, x1, y2, y1 = x1, value, y1, y
            return out

        zeros = np.zeros(self.block)
        impulse = zeros.copy()
        impulse[0] = 1.0
        response = run(impulse, (0.0, 0.0, 0.0, 0.0))
        rows = np.arange(self.block)
        lag = rows[:, None] - rows[None, :]
        self.toeplitz = np.where(lag >= 0, response[np.clip(lag, 0, None)], 0.0)
        self.state_map = np.column_stack([
            run(zeros, state) for state in ((1., 0., 0., 0.), (0., 1., 0., 0.), (0., 0., 1., 0.), (0., 0., 0., 1.))
        ])
        self.state = None

    def reset(self, channels: int) -> None:
        self.state = np.zeros((4, channels))

    def process(self, values: np.ndarray) -> np.ndarray:
        """Filter ``values`` (frames, channels) float64, carrying state across calls."""
        frames, channels = values.shape
        if self.state is None or self.state.shape[1] != channels:
            self.reset(channels)
        output = np.empty_like(values)
        start = 0
        while start < frames:
            stop = min(frames, start + self.block)
            count = stop - start
            chunk = values[start:stop]
            filtered = self.toeplitz[:count, :count] @ chunk + self.state_map[:count] @ self.state
            output[start:stop] = filtered
            state = self.state
            if count >= 2:
                state[0], state[1] = chunk[-1], chunk[-2]
                state[2], state[3] = filtered[-1], filtered[-2]
            else:
                state[1], state[0] = state[0].copy(), chunk[-1]
                state[3], state[2] = state[2].copy(), filtered[-1]
            start = stop
        return output


def _loudness(power: float) -> float:
    return -0.691 + 10.0 * math.log10(power) if power > 0 else -math.inf


def _channel_weights(channels: int) -> np.ndarray:
    """BS.1770 channel weights for the sink layout (LFE excluded in 5.1/7.1)."""
    weights = np.ones(max(1, int(channels)))
    if channels >= 6:
        weights[3] = 0.0               # LFE
        weights[4:] = 1.41             # surrounds
    return weights


class PcmLoudnessMeter:
    """Streaming peak + short-term/integrated LUFS for interleaved float PCM."""

    def __init__(self, sample_rate: int, channels: int) -> None:
        self.sample_rate = int(sample_rate)
        self.channels = max(1, int(channels))
        shelf, highpass = k_weighting_coefficients(self.sample_rate)
        self._stages = (_Biquad(*shelf), _Biquad(*highpass))
        self._weights = _channel_weights(self.channels)
        self._hop = max(1, round(self.sample_rate * _HOP_SECONDS))
        self.reset()

    def reset(self) -> None:
        for stage in self._stages:
            stage.reset(self.channels)
        self._energy = 0.0
        self._samples = 0
        self._window: deque[float] = deque(maxlen=30)
        self._count = np.zeros(16001, dtype=np.int64)
        self._power = np.zeros(16001)
        self._total = 0.0
        self._blocks = 0
        self.short = -math.inf
        self.integrated = -math.inf
        self._peaks = np.zeros(2)
        self._last_publish = 0.0
        self._last_record = None
        self.frames = 0

    def feed(self, values: np.ndarray) -> None:
        """Measure ``values`` shaped (frames, channels), float in [-1, 1] full scale."""
        if values is None or not len(values):
            return
        pcm = np.asarray(values, dtype=np.float64).reshape(-1, self.channels)
        self.frames += len(pcm)
        peaks = np.abs(pcm[:, :2]).max(axis=0)
        if len(peaks) == 1:
            peaks = np.repeat(peaks, 2)
        np.maximum(self._peaks, peaks, out=self._peaks)
        weighted = pcm
        for stage in self._stages:
            weighted = stage.process(weighted)
        squares = (weighted * weighted) @ self._weights
        position = 0
        total = len(squares)
        while position < total:
            take = min(self._hop - self._samples, total - position)
            self._energy += float(squares[position:position + take].sum())
            self._samples += take
            position += take
            if self._samples == self._hop:
                self._close_hop()

    def _close_hop(self) -> None:
        self._window.append(self._energy / self._samples)
        self._energy = 0.0
        self._samples = 0
        window = self._window
        if len(window) == 30:
            self.short = _loudness(sum(window) / 30.0)
        if len(window) < 4:
            return
        mean = (window[-1] + window[-2] + window[-3] + window[-4]) / 4.0
        level = _loudness(mean)
        if level < -70.0:
            return
        bucket = max(0, min(16000, round((level + 70.0) * 100)))
        self._count[bucket] += 1
        self._power[bucket] += mean
        self._total += mean
        self._blocks += 1
        gate = min(16000, max(0, math.ceil((_loudness(self._total / self._blocks) - 10.0 + 70.0) * 100)))
        count = int(self._count[gate:].sum())
        self.integrated = _loudness(float(self._power[gate:].sum()) / count) if count else -math.inf

    def take_record(self, now: float | None = None, *, force: bool = False):
        """Return a new record at most every 50 ms and only when it changed.

        Peaks are the maxima since the previous record, so a 1-sample over
        between two records is never lost. Values are rounded to what the
        strip can show (0.1 dB) before the change test.
        """
        now = time.monotonic() if now is None else float(now)
        if not force and now - self._last_publish < PUBLISH_INTERVAL_S:
            return None
        peaks = (float(self._peaks[0]), float(self._peaks[1]))
        self._peaks[:] = 0.0
        self._last_publish = now
        def rounded(value):
            return round(value, 1) if math.isfinite(value) else None
        signature = (tuple(round(20 * math.log10(p), 1) if p > 0 else None for p in peaks),
                     rounded(self.short), rounded(self.integrated))
        if signature == self._last_record and not force:
            return None
        self._last_record = signature
        return {'peaks': [round(peaks[0], 6), round(peaks[1], 6)],
                'short': rounded(self.short), 'integrated': rounded(self.integrated),
                'frames': int(self.frames)}


def record_values(record):
    """Decode a meter record into ``((peak_l, peak_r), short, integrated)``."""
    peaks = tuple(float(x) for x in (record.get('peaks') or (0., 0.)))[:2]
    def level(value):
        return -math.inf if value is None else float(value)
    return peaks, level(record.get('short')), level(record.get('integrated'))


__all__ = ['PcmLoudnessMeter', 'k_weighting_coefficients', 'record_values', 'PUBLISH_INTERVAL_S']
