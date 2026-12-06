"""Calculate project-clock BGM automation from normalized PCM, not from subtitle times."""
from __future__ import annotations

from dataclasses import dataclass
from math import isfinite

import numpy as np

from ..timeline.audio_keyframes import GainCurve, Keyframe


@dataclass(frozen=True)
class DuckingSettings:
    threshold_db: float = -32.
    depth_db: float = 14.
    attack_ms: int = 70
    release_ms: int = 350
    hold_ms: int = 150
    window_ms: int = 20

    def __post_init__(self):
        if not isfinite(self.threshold_db) or not -100 <= self.threshold_db <= 0:
            raise ValueError('阈值应为 −100 至 0 dBFS')
        if not isfinite(self.depth_db) or not 0 <= self.depth_db <= 60:
            raise ValueError('压低量应为 0 至 60 dB')
        for duration in (self.attack_ms, self.release_ms, self.hold_ms, self.window_ms):
            if not isinstance(duration, int) or not 0 <= duration <= 60000:
                raise ValueError('时间必须为 0 至 60000 毫秒')
        if not self.window_ms:
            raise ValueError('RMS 窗口必须大于 0')


def window_power(pcm, window):
    """Mean squared amplitude per frame window; retain anti-phase stereo energy."""
    samples = np.asarray(pcm)
    if samples.ndim == 1:
        samples = samples[:, None]
    if samples.ndim != 2 or not samples.shape[1] or window < 1 or samples.dtype.kind not in 'if':
        raise ValueError('需要浮点或有符号整型 PCM [帧, 声道]')
    count, channels = samples.shape
    blocks, tail = divmod(count, window)
    power = np.empty(blocks + bool(tail), dtype=np.float32)
    scale = float(2 ** (8 * samples.itemsize - 1)) if samples.dtype.kind == 'i' else 1.
    if blocks:
        rows = samples[:blocks * window].reshape(blocks, window * channels)
        np.einsum('ij,ij->i', rows, rows, dtype=np.float32, casting='unsafe', out=power[:blocks])
        power[:blocks] *= 1. / (window * channels * scale * scale)
    if tail:
        last = samples[-tail:].astype(np.float32, copy=False).ravel()
        power[-1] = np.dot(last, last) / (len(last) * scale * scale)
    return power


def ducking_curve(pcm, sample_rate, settings=None, *, start_ms=0):
    settings = settings or DuckingSettings()
    if not isinstance(sample_rate, int) or sample_rate <= 0 or start_ms < 0:
        raise ValueError('无效采样率或起始时间')
    window = max(1, round(settings.window_ms * sample_rate / 1000))
    power = window_power(pcm, window)
    active = power >= 10. ** (settings.threshold_db / 10)
    if not active.any() or not settings.depth_db:
        return GainCurve()
    edges = np.flatnonzero(np.diff(active, prepend=False, append=False))
    edge_times = np.rint(np.minimum(edges * window, len(pcm)) * (1000. / sample_rate)).astype(np.int64)
    starts, ends = edge_times[::2], edge_times[1::2] + settings.hold_ms
    separate = starts[1:] > ends[:-1]
    starts = starts[np.r_[True, separate]] + start_ms
    ends = ends[np.r_[separate, True]] + start_ms
    points = []

    def put(time_ms, db, interpolation='linear'):
        item = Keyframe(int(time_ms), float(db), interpolation)
        if points and points[-1].time_ms == item.time_ms:
            points[-1] = item
        else:
            points.append(item)

    put(0, 0., 'hold')
    target = -settings.depth_db
    level, last_end = 0., 0
    for onset, end in zip(starts.tolist(), ends.tolist()):
        if last_end and settings.release_ms:
            recovery = min(1., (onset - last_end) / settings.release_ms)
            if recovery >= 1.:
                put(last_end + settings.release_ms, 0., 'hold')
            level *= 1. - recovery
        else:
            level = 0.
        if not settings.attack_ms:
            if onset and points[-1].time_ms < onset and level != target:
                put(onset - 1, level, 'hold')
            put(onset, target)
            level = target
        else:
            put(onset, level)
            transition = min(settings.attack_ms, end - onset)
            level += (target - level) * transition / settings.attack_ms
            put(onset + transition, level)
        if settings.release_ms:
            put(end, level)
        else:
            if end > points[-1].time_ms:
                put(end - 1, level, 'hold')
            put(end, 0., 'hold')
        last_end = end
    if settings.release_ms:
        put(last_end + settings.release_ms, 0.)
    return GainCurve(tuple(points))
