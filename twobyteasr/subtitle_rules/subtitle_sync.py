"""Retiming a subtitle track against the media's speech (2026-12-09).

Every retime is one linear map ``new = scale * old + offset`` (milliseconds):
a manual offset is ``scale = 1``, a frame-rate conversion is
``scale = from_fps / to_fps``, a two-point stretch solves both from two
captions whose correct times the user gives, and the automatic sync finds
both by cross-correlating the media's speech activity (an energy VAD over the
waveform envelope or decoded audio) with the track's caption on/off signal.

Pure numpy; no Qt, no project mutation. The Studio dialog turns a map into
one undoable ``ReplaceCuesCommand``.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable, Sequence

import numpy as np

FRAME_MS = 50
FPS_PRESETS = (23.976, 24.0, 25.0, 29.97, 30.0)
_FPS_SCALES = sorted({1.0, *(a / b for a in FPS_PRESETS for b in FPS_PRESETS if a != b)})
MAX_SEARCH_MS = 10 * 60_000


@dataclass(frozen=True)
class LinearMap:
    scale: float = 1.0
    offset_ms: float = 0.0

    def __call__(self, ms: float) -> int:
        return int(round(self.scale * float(ms) + self.offset_ms))

    def then(self, other: "LinearMap") -> "LinearMap":
        """This map followed by ``other``."""
        return LinearMap(other.scale * self.scale, other.scale * self.offset_ms + other.offset_ms)

    @property
    def identity(self) -> bool:
        return abs(self.scale - 1.0) < 1e-9 and abs(self.offset_ms) < 0.5


@dataclass
class SyncEstimate:
    mapping: LinearMap
    score: float              # normalised correlation of the chosen map, 0..1
    baseline: float           # the same for the unchanged track
    confidence: float         # peak / runner-up peak (> 1.5 reads as reliable)
    reason: str = ""
    candidates: list = field(default_factory=list)

    @property
    def reliable(self) -> bool:
        return not self.reason and self.score > 0.15 and self.confidence >= 1.25


def fps_map(from_fps: float, to_fps: float) -> LinearMap:
    """Captions timed for ``from_fps`` footage onto ``to_fps`` footage (e.g. PAL 25 → film 23.976)."""
    if from_fps <= 0 or to_fps <= 0:
        raise ValueError("帧率必须大于 0")
    return LinearMap(float(from_fps) / float(to_fps), 0.0)


def two_point_map(old_a: float, new_a: float, old_b: float, new_b: float) -> LinearMap:
    if abs(old_b - old_a) < 1:
        raise ValueError("两个参考点不能是同一时间")
    scale = (float(new_b) - float(new_a)) / (float(old_b) - float(old_a))
    if not 0.5 <= scale <= 2.0:
        raise ValueError("两点算出的速率超出 0.5–2 倍，请检查参考点")
    return LinearMap(scale, float(new_a) - scale * float(old_a))


def retimed(intervals: Iterable[tuple[int, int]], mapping: LinearMap) -> tuple[list[tuple[int, int]], int]:
    """Mapped intervals, clamped to start at 0 with at least 1 ms; also how many were clamped."""
    out, clamped = [], 0
    for start, end in intervals:
        new_start, new_end = mapping(start), mapping(end)
        if new_start < 0:
            clamped += 1
            new_end = max(1, new_end - new_start) if new_end <= 0 else new_end
            new_start = 0
        out.append((new_start, max(new_start + 1, new_end)))
    return out, clamped


# ---------------------------------------------------------------------------
# Activity signals


def envelope_activity(amplitude: Sequence[float], *, frame_ms: float, out_frame_ms: int = FRAME_MS) -> np.ndarray:
    """Speech-ish activity (0/1 per ``out_frame_ms``) from a peak or RMS envelope."""
    amp = np.abs(np.asarray(amplitude, dtype=np.float64).reshape(-1))
    if amp.size == 0:
        return np.zeros(0, dtype=np.float32)
    duration = amp.size * frame_ms
    count = max(1, int(np.ceil(duration / out_frame_ms)))
    edges = (np.arange(amp.size) * frame_ms / out_frame_ms).astype(np.int64).clip(0, count - 1)
    pooled = np.zeros(count)
    np.maximum.at(pooled, edges, amp)
    db = 20 * np.log10(pooled + 1e-6)
    floor, peak = np.percentile(db, 15), np.percentile(db, 95)
    if peak - floor < 6:
        return np.zeros(count, dtype=np.float32)
    active = db > floor + 0.4 * (peak - floor)
    return _smooth(active, close=int(300 / out_frame_ms), drop=int(100 / out_frame_ms)).astype(np.float32)


def samples_activity(samples: np.ndarray, sample_rate: int, *, out_frame_ms: int = FRAME_MS) -> np.ndarray:
    """Activity from decoded mono samples (RMS per frame)."""
    samples = np.asarray(samples, dtype=np.float32).reshape(-1)
    hop = max(1, int(sample_rate * out_frame_ms / 1000))
    usable = samples[: samples.size // hop * hop]
    if usable.size == 0:
        return np.zeros(0, dtype=np.float32)
    rms = np.sqrt(np.mean(usable.reshape(-1, hop).astype(np.float64) ** 2, axis=1))
    return envelope_activity(rms, frame_ms=out_frame_ms, out_frame_ms=out_frame_ms)


def waveform_activity(peaks: np.ndarray, *, frame_ms: float, origin_ms: float = 0.0,
                      out_frame_ms: int = FRAME_MS) -> np.ndarray:
    """Activity from a waveform cache window (``(n, 2)`` min/max per frame)."""
    peaks = np.asarray(peaks, dtype=np.float64)
    if peaks.ndim == 2 and peaks.shape[1] >= 2:
        amp = (peaks[:, 1] - peaks[:, 0]) / 2
    else:
        amp = np.abs(peaks.reshape(-1))
    lead = int(max(0.0, origin_ms) // frame_ms)
    if lead:
        amp = np.concatenate([np.zeros(lead), amp])
    return envelope_activity(amp, frame_ms=frame_ms, out_frame_ms=out_frame_ms)


def cue_activity(intervals: Iterable[tuple[int, int]], length: int, *, frame_ms: int = FRAME_MS,
                 mapping: LinearMap | None = None) -> np.ndarray:
    signal = np.zeros(max(1, int(length)), dtype=np.float32)
    for start, end in intervals:
        if mapping is not None:
            start, end = mapping(start), mapping(end)
        first, last = int(start // frame_ms), int(np.ceil(end / frame_ms))
        first, last = max(0, first), min(signal.size, last)
        if last > first:
            signal[first:last] = 1.0
    return signal


def _smooth(active: np.ndarray, *, close: int, drop: int) -> np.ndarray:
    active = active.astype(bool).copy()
    runs = _runs(active)
    for value, start, end in runs:              # fill short pauses inside speech
        if not value and 0 < start and end < active.size and end - start <= close:
            active[start:end] = True
    for value, start, end in _runs(active):     # drop clicks
        if value and end - start <= drop:
            active[start:end] = False
    return active


def _runs(values: np.ndarray):
    if values.size == 0:
        return []
    change = np.flatnonzero(np.diff(values.astype(np.int8))) + 1
    starts = np.concatenate([[0], change])
    ends = np.concatenate([change, [values.size]])
    return [(bool(values[s]), int(s), int(e)) for s, e in zip(starts, ends)]


# ---------------------------------------------------------------------------
# Cross-correlation


def _correlate(speech: np.ndarray, subs: np.ndarray, max_lag: int) -> tuple[np.ndarray, int]:
    """Correlation for lags ``-max_lag..max_lag`` (subs shifted later by +lag frames)."""
    a = speech - speech.mean()
    b = subs - subs.mean()
    n = int(2 ** np.ceil(np.log2(a.size + b.size + 1)))
    spectrum = np.fft.rfft(a, n) * np.conj(np.fft.rfft(b, n))
    full = np.fft.irfft(spectrum, n)
    lags = np.arange(-max_lag, max_lag + 1)
    values = full[lags % n]
    norm = float(np.sqrt((a * a).sum() * (b * b).sum())) or 1.0
    return values / norm, max_lag


def best_offset(speech: np.ndarray, subs: np.ndarray, *, frame_ms: int = FRAME_MS,
                max_offset_ms: int = MAX_SEARCH_MS, around_ms: float | None = None,
                window_ms: int | None = None) -> tuple[float, float, float]:
    """(offset_ms, score, confidence) moving ``subs`` onto ``speech``."""
    length = max(speech.size, subs.size)
    speech = np.pad(speech, (0, length - speech.size))
    subs = np.pad(subs, (0, length - subs.size))
    if speech.std() == 0 or subs.std() == 0:
        return 0.0, 0.0, 0.0
    max_lag = int(min(max_offset_ms, length * frame_ms) // frame_ms)
    values, centre = _correlate(speech, subs, max_lag)
    if around_ms is not None and window_ms is not None:
        lo = int(round(around_ms / frame_ms)) - int(window_ms // frame_ms) + centre
        hi = int(round(around_ms / frame_ms)) + int(window_ms // frame_ms) + centre
        mask = np.zeros(values.size, dtype=bool)
        mask[max(0, lo):min(values.size, hi + 1)] = True
        values = np.where(mask, values, -np.inf)
    peak = int(np.argmax(values))
    score = float(values[peak])
    guard = max(1, int(1000 // frame_ms))
    rest = values.copy()
    rest[max(0, peak - guard):peak + guard + 1] = -np.inf
    runner = float(np.max(rest)) if np.isfinite(rest).any() else 0.0
    confidence = score / runner if runner > 1e-9 else (9.99 if score > 0 else 0.0)
    # Sub-frame refinement (parabola through the peak).
    offset = float(peak - centre)
    if 0 < peak < values.size - 1 and np.isfinite(values[peak - 1]) and np.isfinite(values[peak + 1]):
        left, mid, right = values[peak - 1], values[peak], values[peak + 1]
        denom = left - 2 * mid + right
        if denom < 0:
            offset += float(np.clip(0.5 * (left - right) / denom, -0.5, 0.5))
    return offset * frame_ms, score, float(confidence)


def estimate(speech: np.ndarray, intervals: Sequence[tuple[int, int]], *, frame_ms: int = FRAME_MS,
             max_offset_ms: int = MAX_SEARCH_MS, detect_rate: bool = True) -> SyncEstimate:
    """The linear map that best lines the captions up with the speech."""
    intervals = [(int(s), int(e)) for s, e in intervals if int(e) > int(s)]
    if len(intervals) < 3:
        return SyncEstimate(LinearMap(), 0.0, 0.0, 0.0, reason="字幕太少，至少要 3 条")
    speech = np.asarray(speech, dtype=np.float32)
    if speech.size == 0 or speech.std() == 0:
        return SyncEstimate(LinearMap(), 0.0, 0.0, 0.0, reason="没有检测到语音")
    last = max(end for _start, end in intervals)
    length = int(max(speech.size, np.ceil(last * 1.3 / frame_ms))) + 1

    def score_of(mapping: LinearMap) -> float:
        subs = cue_activity(intervals, length, frame_ms=frame_ms, mapping=mapping)
        s = np.pad(speech, (0, max(0, length - speech.size)))[:length]
        a, b = s - s.mean(), subs - subs.mean()
        norm = float(np.sqrt((a * a).sum() * (b * b).sum())) or 1.0
        return float((a * b).sum() / norm)

    baseline = score_of(LinearMap())
    scales = _FPS_SCALES if detect_rate else [1.0]
    candidates = []
    for scale in scales:
        subs = cue_activity(intervals, length, frame_ms=frame_ms, mapping=LinearMap(scale, 0.0))
        offset, score, confidence = best_offset(speech, subs, frame_ms=frame_ms, max_offset_ms=max_offset_ms)
        candidates.append((score, scale, offset, confidence))
    candidates.sort(reverse=True)
    plain = next(row for row in candidates if row[1] == 1.0)
    best = candidates[0]
    if best[1] != 1.0 and best[0] < plain[0] * 1.03:      # a rate change has to earn its place
        best = plain
    score, scale, offset, confidence = best
    mapping = LinearMap(scale, offset)
    if detect_rate and len(intervals) >= 20:
        mapping = _refine_drift(speech, intervals, mapping, length, frame_ms) or mapping
        score = max(score, score_of(mapping))
    mapping = _refine_onsets(speech, intervals, mapping, frame_ms)
    reason = "" if score > 0.15 else "语音和字幕对不上（可能不是同一个视频）"
    return SyncEstimate(mapping, score, baseline, confidence, reason=reason,
                        candidates=[(round(s, 6), round(o), round(c, 4)) for c, s, o, _q in candidates[:5]])


def _refine_onsets(speech, intervals, mapping: LinearMap, frame_ms: int) -> LinearMap:
    """Captions start when people start talking, while their ends linger: the correlation peak
    is a plateau as wide as that linger. Anchor on the median caption-start → speech-onset gap."""
    active = np.asarray(speech) > 0.5
    onsets = (np.flatnonzero(active[1:] & ~active[:-1]) + 1) * frame_ms
    if onsets.size < 3:
        return mapping
    gaps = []
    for start, _end in intervals:
        at = mapping(start)
        index = int(np.searchsorted(onsets, at))
        near = [onsets[i] - at for i in (index - 1, index) if 0 <= i < onsets.size]
        if near:
            gap = min(near, key=abs)
            if abs(gap) <= 700:
                gaps.append(gap)
    if len(gaps) < max(3, 0.4 * len(intervals)):
        return mapping
    correction = float(np.median(gaps))
    if abs(correction) < frame_ms / 2 or abs(correction) > 1000:
        return mapping
    return mapping.then(LinearMap(1.0, correction))


def _refine_drift(speech, intervals, mapping: LinearMap, length: int, frame_ms: int) -> LinearMap | None:
    """Fit a small residual rate from the local offsets of the first and last third."""
    mapped = sorted(intervals)
    third = max(3, len(mapped) // 3)
    points = []
    for part in (mapped[:third], mapped[-third:]):
        subs = cue_activity(part, length, frame_ms=frame_ms, mapping=mapping)
        offset, score, _conf = best_offset(speech, subs, frame_ms=frame_ms, max_offset_ms=5000,
                                           around_ms=0.0, window_ms=5000)
        if score <= 0.1:
            return None
        middle = mapping((part[0][0] + part[-1][1]) / 2)
        points.append((middle, offset))
    (t1, o1), (t2, o2) = points
    if t2 - t1 < 30_000 or abs(o2 - o1) < frame_ms:
        return None
    extra = 1.0 + (o2 - o1) / (t2 - t1)
    if not 0.98 <= extra <= 1.02:
        return None
    correction = LinearMap(extra, o1 - (extra - 1.0) * t1)
    return mapping.then(correction)
