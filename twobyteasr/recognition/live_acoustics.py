"""Small acoustic measurements shared by growing recordings and the director.

Labels are listening cues, not verified emotion classes. Times on the returned
curve are absolute project milliseconds. Input speech times are chunk-relative.
"""
from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Iterable

import numpy as np

from .live_media import RATE
from .transcript_data import SpeechSegment

_FRAME = RATE // 50
_STEP = RATE // 2


@dataclass(frozen=True)
class EnergyPoint:
    at_ms: int
    dbfs: float
    units_s: float
    score: float
    events: tuple[str, ...] = ()


def _rms(frames):
    return np.sqrt(np.mean(np.square(frames, dtype=np.float64), axis=1))


def quiet_cut(pcm: np.ndarray, nominal: int, lookback: int) -> int:
    """Prefer the middle of the last >=80 ms rest within a stable window."""
    lo = max(0, nominal - lookback)
    count = (min(nominal, len(pcm)) - lo) // _FRAME
    if count < 4:
        return nominal
    rms = _rms(pcm[lo:lo + count * _FRAME].reshape(count, _FRAME))
    quiet = rms <= min(.012, max(.002, float(np.percentile(rms, 80)) * .12))
    for start, end in np.flatnonzero(np.diff(quiet, prepend=False, append=False)).reshape(-1, 2)[::-1]:
        if end - start >= 4:
            return lo + int(start + end) * _FRAME // 2
    return nominal


def _rate(segment: SpeechSegment):
    # Count Han/kana characters and space-delimited words, never punctuation.
    count = len(re.findall(r"[\u3040-\u30ff\u3400-\u9fff]|[a-zA-Z0-9]+", segment.text))
    return count / max(.35, segment.end - segment.start)


def _laugh(rms, spectra):
    """A short run of voiced, spectrally similar, separated syllables."""
    if len(rms) < 24:
        return False
    peak = np.percentile(rms, 90)
    active = rms >= max(.015, peak * .38)
    spans = np.flatnonzero(np.diff(active, prepend=False, append=False)).reshape(-1, 2)
    pulses = [(int(a), int(b)) for a, b in spans if 3 <= b-a <= 11]
    for i in range(len(pulses) - 2):
        run = pulses[i:i + 3]
        distance = np.diff([a for a, _ in run])
        if min(distance) < 5 or max(distance) > 18 or np.ptp(distance) > 4:
            continue
        bands = np.array([spectra[a:b, 2:65].mean(axis=0) for a, b in run])
        if not np.all(bands.max(axis=1) > 4 * bands.mean(axis=1)):
            continue
        bands /= np.linalg.norm(bands, axis=1, keepdims=True) + 1e-9
        if (bands @ bands.T).min() > .82:
            return True
    return False


def acoustic_curve(pcm: np.ndarray, segments: Iterable[SpeechSegment] = (), *, offset_ms=0,
                   previous_db: float | None = None) -> tuple[EnergyPoint, ...]:
    """Half-second bins, 20 ms voiced bursts, relative level jumps and speech rate."""
    pcm = np.asarray(pcm, dtype=np.float32)
    if pcm.ndim != 1 or not np.isfinite(pcm).all():
        raise ValueError("expected finite mono PCM")
    if not len(pcm):
        return ()
    frames = np.pad(pcm, (0, (-len(pcm)) % _FRAME)).reshape(-1, _FRAME)
    rms = _rms(frames)
    spectra = np.abs(np.fft.rfft(frames * np.hanning(_FRAME)))
    rates = [(s.start, s.end, _rate(s)) for s in segments]
    result = []
    for start in range(0, len(pcm), _STEP):
        left = start // _FRAME
        right = min(len(frames), left + _STEP // _FRAME)
        level = float(20 * np.log10(max(1e-5, np.sqrt(np.mean(rms[left:right] ** 2)))))
        units = max((v for a, b, v in rates if b > start/RATE and a < (start + _STEP)/RATE), default=0.)
        jump = 0. if previous_db is None else min(35., level - max(-60., previous_db))
        events = []
        if jump >= 10 and level > -29:
            events.append("surge")
        if units >= 7.5 and level > -40:
            events.append("rapid")
        loud = rms[left:right] > .105
        block = spectra[left:right, 1:]
        pitch = (np.argmax(block, axis=1) + 1) * (RATE / _FRAME)
        high = loud & (pitch >= 450) & (pitch <= 1650) & (block.max(axis=1) > 5 * block.mean(axis=1))
        if high.sum() >= 7:
            events.append("scream")
        window = slice(max(0, left - 24), min(len(rms), right + 13))
        if level > -38 and _laugh(rms[window], spectra[window]):
            events.append("laugh")
        raw = .46 * np.clip((level + 50) / 40, 0, 1) + .25 * np.clip(jump / 18, 0, 1)
        raw += .14 * min(1., units / 8) + .32 * bool(set(events) & {"laugh", "scream"})
        result.append(EnergyPoint(offset_ms + start * 1000 // RATE, round(level, 2),
                                  round(units, 2), round(min(1., float(raw)), 3), tuple(events)))
        previous_db = level
    return tuple(result)
