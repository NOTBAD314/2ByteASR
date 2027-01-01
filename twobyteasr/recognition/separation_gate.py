"""Paired, polarity-invariant arbitration of a single time-aligned voice.

Production has no isolated target. Require agreement of the ASR posterior,
a speech-band noise-floor estimate and active-frame spectral concentration.
A clean reference, when supplied for an offline trial, replaces the last two
proxies with SI-SNR and aligned speech-band magnitude similarity. Never use a
solo *different sentence* from the speaker vault as a waveform reference.
"""
from __future__ import annotations

from dataclasses import dataclass
from math import log10, sqrt

import numpy as np

from .speaker_vault_audio import mono


@dataclass(frozen=True)
class TrackQuality:
    snr_db: float
    clarity: float
    confidence: float | None
    correlation: float | None = None


@dataclass(frozen=True)
class GateDecision:
    accepted: bool
    reasons: tuple[str, ...]
    mixture: TrackQuality
    separated: TrackQuality
    mix_correlation: float


def _cosine(left, right):
    divisor = sqrt(float(np.sum(left * left)) * float(np.sum(right * right)))
    return min(1., abs(float(np.sum(left * right))) / divisor) if divisor else 0.


def _speech_band(samples, rate):
    # A 32 ms frame and 10 ms hop keep the bin spacing stable at all input rates.
    width = round(.032 * rate)
    frames = np.lib.stride_tricks.sliding_window_view(samples, width)[::round(.01 * rate)]
    band = slice(3, 120)  # about 94–3720 Hz
    # Bound the temporary FFT even on a 20 s, 192 kHz archive.
    window = np.hanning(width)
    return np.concatenate([np.abs(np.fft.rfft(frames[i:i + 96] * window, axis=1)[:, band])
                           for i in range(0, len(frames), 96)])


def _measure(wave, rate, confidence, target):
    if confidence is not None and not 0 <= confidence <= 1:
        raise ValueError("invalid ASR confidence")
    spectrum = _speech_band(wave, rate)
    if target is not None:
        ref, reference_spectrum = target
        corr = _cosine(wave, ref)
        snr = 10 * log10(max(1e-10, corr ** 2) / max(1e-10, 1 - corr ** 2))
        return TrackQuality(snr, _cosine(spectrum, reference_spectrum), confidence, corr)
    power = spectrum ** 2
    energy = power.sum(axis=1)
    active = energy > energy.max() * .01
    if not np.any(active):
        return TrackQuality(-100., 0., confidence)
    # Ignore pause length; neither adding silence nor turning the gain down
    # should count as denoising. Use active per-bin low quantiles as noise.
    floor = np.quantile(power[active], .1, axis=0).sum()
    snr = 10 * log10(max(1e-10, float(energy[active].mean()) / max(1e-16, float(floor)) - 1))
    weights = power[active] / energy[active, None]
    entropy = -(weights * np.log(weights + 1e-16)).sum(axis=1).mean()
    clarity = float(np.clip(1 - entropy / np.log(power.shape[1]), 0, 1))
    return TrackQuality(snr, clarity, confidence)


def assess_separation(mixture, separated, sample_rate, *, mix_confidence=None,
                      separated_confidence=None, reference=None, peer=None) -> GateDecision:
    """Compare a candidate with its own mixture. Missing confidence is not zero.

    Invalid clocks or PCM raise ValueError; valid but weak evidence always
    returns a negative decision. Neither array is modified or discarded.
    """
    def centered(samples):
        data = mono(samples, sample_rate).astype(np.float64)
        if len(data) != len(mixture) or not .032 * sample_rate <= len(data) <= 20 * sample_rate:
            raise ValueError("expected a bounded time-aligned window")
        return data - data.mean()

    mix, stem = centered(mixture), centered(separated)
    target = None
    if reference is not None:
        ref = centered(reference)
        target = ref, _speech_band(ref, sample_rate)
    a = _measure(mix, sample_rate, mix_confidence, target)
    b = _measure(stem, sample_rate, separated_confidence, target)
    corr = _cosine(mix, stem)
    problems = []
    if len(mix) < .18 * sample_rate or min(mix.std(), stem.std()) < 1e-5:
        problems.append("insufficient_signal")
    if corr >= .995:
        problems.append("duplicate_mix")
    if b.snr_db - a.snr_db < 1.5:
        problems.append("snr")
    if b.clarity - a.clarity < .015:
        problems.append("clarity")
    if reference is None:
        if corr < .55:
            problems.append("weak_mix_support")
        if peer is not None:
            other = centered(peer)
            # A missing second voice, duplicate channels, or a large residual
            # after scale/sign adjustment is evidence of separation artifacts.
            if other.std() < 1e-5 or _cosine(stem, other) > .70:
                problems.append("peer")
            else:
                basis = np.stack((stem, other), axis=1)
                coef = np.linalg.lstsq(basis, mix, rcond=None)[0]
                if np.std(mix - basis @ coef) > .45 * mix.std():
                    problems.append("reconstruction")
        if mix_confidence is None or separated_confidence is None:
            problems.append("missing_confidence")
    elif b.correlation < .80 or b.correlation < a.correlation + .03:
        problems.append("reference")
    if separated_confidence is not None:
        if separated_confidence < .75 or (
                mix_confidence is not None and separated_confidence < mix_confidence + .05):
            problems.append("confidence")
    return GateDecision(not problems, tuple(problems), a, b, corr)


def lane_decisions(samples, rate, speakers, originals, candidates):
    """Use comparable source/ASR rows only. Studio placeholders are not posteriors."""
    def field(row, name):
        return row.get(name) if isinstance(row, dict) else getattr(row, name, None)

    def score(rows, speaker, reduce):
        values, models = [], set()
        for row in rows:
            if field(row, "speaker") != speaker:
                continue
            value = field(row, "confidence")
            source = field(row, "primary_source")
            receipt = field(row, "caption_arbitration") or {}
            kind = receipt.get("confidence_kind")
            provider = receipt.get("provider_source") or {}
            if (not source or source == "studio" or type(value) not in (float, int)
                    or not 0 <= value <= 1 or value == 0 and kind != "measured"
                    or kind in {"adapter_compatibility_default", "not_reported", "unknown"}
                    or provider.get("confidence_available") is False):
                return None, None
            models.add(source)
            values.append(value)
        return (reduce(values), models.pop()) if len(models) == 1 else (None, None)

    mixture, left, right = samples
    result = {}
    for speaker, track, peer in zip(speakers, (left, right), (right, left), strict=True):
        old, base = score(originals, speaker, max)
        new, model = score(candidates, speaker, min)
        result[speaker] = assess_separation(mixture, track, rate, peer=peer,
                                            mix_confidence=old if base == model else None,
                                            separated_confidence=new)
    return result


@dataclass(frozen=True)
class Audition:
    start_ms: int
    end_ms: int
    speakers: tuple[str, str]
    rate: int
    tracks: tuple
    quality: dict[str, GateDecision]
    path: str
    stamp: tuple
    original_ids: tuple


def archive_stamp(path):
    info = path.stat()
    return info.st_size, info.st_mtime_ns, info.st_ino


def archive_tracks(path, rate):
    """Read a bounded W11 PCM archive without pickle, ZIP or eager allocation."""
    if (not path.is_absolute() or str(path).startswith(("//", "\\\\")) or path.resolve() != path
            or path.name != "audio.npy" or not path.parent.name.startswith("overlap-")
            or path.stat().st_size > 3 * 20 * rate * 4 + 4096):
        raise ValueError("unexpected overlap file")
    with path.open("rb") as stream:
        if stream.read(6) != b"\x93NUMPY":
            raise ValueError("expected a NumPy array")
    data = np.load(path, mmap_mode="r", allow_pickle=False)
    if data.dtype != np.float32 or data.ndim != 2 or data.shape[0] != 3 or data.shape[1] > 20 * rate:
        raise ValueError("unexpected overlap layout")
    return tuple(data)


def audition(record, offset_ms=0) -> Audition:
    """Validate both old W11 receipts and new bounded in-memory previews."""
    import json
    from pathlib import Path

    path = getattr(record, "path", record)
    stamp = ()
    if path:
        root = Path(path)
        receipt = root / "receipt.json"
        if (not root.is_absolute() or str(root).startswith(("//", "\\\\")) or receipt.resolve() != receipt
                or not root.name.startswith("overlap-") or receipt.stat().st_size > 2 ** 20):
            raise ValueError("unexpected overlap receipt")
        data = json.loads(receipt.read_text(encoding="utf-8"))
        if data["version"] != 1:
            raise ValueError("unknown overlap receipt version")
        window = data["window"]
        a, b, labels = window["start"], window["end"], window["speakers"]
        speakers, rate = tuple(data["speakers"]), data["sample_rate"]
        original, candidates = data["original"], data["candidates"]
        identities = tuple((r["segment_id"], r["speaker"]) for r in original)
        status = data["status"]
    else:
        a, b, labels = record.window.start, record.window.end, record.window.speakers
        speakers, rate = tuple(record.speakers), record.sample_rate
        original, candidates = record.original, record.candidates
        identities = tuple((r.segment_id, r.speaker) for r in original)
        status = record.status
    if (type(rate) is not int or not 8000 <= rate <= 192000 or type(offset_ms) is not int
            or not 0 <= a < b or not .032 <= b - a <= 20.00001
            or len(speakers) != 2 or len(set(speakers)) != 2 or sorted(speakers) != sorted(labels)
            or not all(isinstance(s, str) and s for s in speakers)):
        raise ValueError("invalid overlap clock or voice permutation")
    if path:
        path = root / "audio.npy"
        stamp = archive_stamp(path)
        tracks = archive_tracks(path, rate)
    else:
        tracks = tuple(mono(track, rate).copy() for track in record.audio())
    if len(tracks) != 3 or any(len(track) != round(b * rate) - round(a * rate) for track in tracks):
        raise ValueError("overlap media does not match receipt")
    decisions = lane_decisions(tracks, rate, speakers, original, candidates)
    if status not in {"partial", "merged"}:
        decisions = {key: GateDecision(False, d.reasons + ("review",), d.mixture, d.separated, d.mix_correlation)
                     for key, d in decisions.items()}
    return Audition(offset_ms + round(a * 1000), offset_ms + round(b * 1000), speakers, rate,
                    tracks if not path else (), decisions, str(path or ""), stamp, identities)
