"""Voice features and non-overlapping speech selection. No project or DB writes."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from itertools import groupby
from pathlib import Path
import tempfile

import numpy as np


@dataclass(frozen=True)
class Activity:
    start: float
    end: float
    speaker: str
    confidence: float = 1.0


def mono(samples, sample_rate):
    if not isinstance(sample_rate, int) or not 8000 <= sample_rate <= 192000:
        raise ValueError("unsupported sample rate")
    signal = np.asarray(samples, dtype=np.float32)
    block = 60 * sample_rate
    if signal.ndim != 1 or not len(signal) or any(
            not np.isfinite(signal[i:i+block]).all() for i in range(0, len(signal), block)):
        raise ValueError("expected finite mono PCM")
    return signal


def activity_spans(segments, sample_rate, length):
    """Sweep sample-aligned changes. Duplicate rows of one speaker are not a duet."""
    events = []
    for index, row in enumerate(segments):
        if hasattr(row, "speaker_id"):
            a, b, label = row.start_ms / 1000, row.end_ms / 1000, row.speaker_id
        else:
            a, b, label = row.start, row.end, row.speaker
        score = float(getattr(row, "confidence", 1.0))
        if not (0 <= score <= 1 and 0 <= a < b) or not str(label or "").strip():
            raise ValueError("invalid speaker activity")
        lo, hi = round(a * sample_rate), min(length, round(b * sample_rate))
        if hi > lo:
            events.extend([(lo, index, str(label), score), (hi, index, str(label), None)])
    active = defaultdict(dict)
    left = 0
    for right, changes in groupby(sorted(events), key=lambda e: e[0]):
        if active and right > left:
            yield left, right, {label: max(rows.values()) for label, rows in active.items()}
        for _, index, label, score in changes:
            if score is None:
                del active[label][index]
                if not active[label]:
                    del active[label]
            else:
                active[label][index] = score
        left = right


def solo_samples(audio, sample_rate, spans):
    """Keep at most 12 s per speaker. Never fill gaps with another speaker."""
    ranges = defaultdict(list)
    for lo, hi, active in spans:
        if len(active) != 1:
            continue
        label = next(iter(active))
        rows = ranges[label]
        if rows and rows[-1][1] == lo:
            lo, _ = rows.pop()
        rows.append((lo, hi))
    result = {}
    for label, pieces in ranges.items():
        parts = []
        left = 12 * sample_rate
        for lo, hi in sorted(pieces, key=lambda ab: ab[0] - ab[1]):
            if min(hi - lo, left) < sample_rate * .25:
                break
            part = audio[lo:min(hi, lo + left)]
            if np.mean(part ** 2) < 1e-7:
                continue
            parts.append(part)
            left -= len(part)
        if parts and 12 * sample_rate - left >= .60 * sample_rate:
            result[label] = np.concatenate(parts)
    return result


def unit(vector):
    value = np.asarray(vector, dtype=np.float64)
    if value.ndim != 1 or not 2 <= len(value) <= 8192 or not np.isfinite(value).all():
        raise ValueError("invalid embedding")
    norm = np.linalg.norm(value)
    if not np.isfinite(norm) or norm < 1e-9:
        raise ValueError("empty embedding")
    return value / norm


def spectral_embedding(audio, sample_rate):
    """Small deterministic fallback for offline replay, not an ECAPA substitute.

    Whitened log spectral envelope plus distribution of voiced pitch. Frequency
    bins are normalized to Hz, so pitches are comparable across sample rates.
    """
    pcm = mono(audio, sample_rate)
    size = round(.05 * sample_rate)
    if len(pcm) < size:
        raise ValueError("insufficient speech")
    frames = np.lib.stride_tricks.sliding_window_view(pcm, size)[::size // 2]
    power = np.mean(frames ** 2, axis=1)
    voiced = frames[power > max(1e-7, float(np.max(power)) * .003)]
    if not len(voiced):
        raise ValueError("silent sample")
    spec = np.abs(np.fft.rfft(voiced * np.hanning(size), n=2 * size)) ** 2
    bands = np.sqrt(spec[:, :400].reshape(len(spec), 80, 5).sum(axis=2))
    envelope = np.mean(np.log1p(50 * bands / (bands.max(axis=1, keepdims=True) + 1e-12)), axis=0)
    shape = np.diff(envelope)
    corr = np.fft.irfft(spec)[:, :size]
    lo, hi = round(sample_rate / 400), round(sample_rate / 75)
    lag = np.argmax(corr[:, lo:hi], axis=1) + lo
    strength = corr[np.arange(len(lag)), lag] / (corr[:, 0] + 1e-12)
    pitch = np.histogram(sample_rate / lag, bins=40, range=(75, 400),
                         weights=np.maximum(strength - .25, 0))[0]
    pitch = np.convolve(pitch, [1, 2, 1], mode="same")
    features = [part / max(1e-9, np.linalg.norm(part)) for part in (shape, pitch)]
    return unit(np.concatenate(features))


spectral_embedding.model = "spectral-v1"


@dataclass(frozen=True)
class EcapaEmbedder:
    main_python: str
    worker_path: str
    model_dir: str
    cancel_check: object = None
    model = "ecapa-v1"

    @classmethod
    def local(cls, *, cancel_check=None):
        from ..runtime_paths import get_runtime_paths, resolve_model_dir
        from ..system.processes import main_python_executable

        install = get_runtime_paths().install_root
        worker = install / "workers" / "speaker_embed_worker.py"
        if not worker.is_file():
            worker = install / "speaker_embed_worker.py"
        return cls(main_python_executable(), str(worker), str(resolve_model_dir("spkrec-ecapa-voxceleb")),
                   cancel_check)

    def __call__(self, audio, sample_rate):
        return self.batch([audio], sample_rate)[0]

    def batch(self, signals, sample_rate):
        from ..model_integrity import verify_model_files
        from ..system.processes import run_speaker_embed_worker

        if sample_rate != 16000:
            raise ValueError("ECAPA expects 16 kHz mono PCM")
        model = verify_model_files("speaker_embedding", self.model_dir)
        parts, segments, offset = [], [], 0
        for i, part in enumerate(signals):
            part = mono(part, sample_rate)
            if len(part) < .52 * sample_rate or np.mean(part ** 2) < 1e-7:
                raise ValueError("insufficient speech for ECAPA")
            parts.append(part)
            segments.append(dict(speaker=str(i), start=offset / sample_rate,
                                 end=(offset + len(part)) / sample_rate))
            offset += len(part)
        with tempfile.TemporaryDirectory(prefix="w11-ecapa-") as folder:
            path = Path(folder) / "audio.npy"
            np.save(path, np.concatenate(parts), allow_pickle=False)
            manifest = dict(audio_npy=str(path), model_dir=str(model), sample_rate=sample_rate,
                            max_audio_seconds=12, chunk_overlap_seconds=0, audio_seconds=offset / sample_rate,
                            piece_normalization="robust_rms", threads=4, batch_size=8,
                            chunks=[dict(offset=0, duration=offset / sample_rate, segments=segments)])
            vectors = run_speaker_embed_worker(worker_path=self.worker_path, main_python=self.main_python,
                                               manifest=manifest, cancel_check=self.cancel_check)
        return [unit(vectors[f"0|{i}"]) for i in range(len(parts))]


def embed_batch(embedder, parts, sample_rate):
    if hasattr(embedder, "batch"):
        return embedder.batch(parts, sample_rate)
    return [unit(embedder(part, sample_rate)) for part in parts]


def extract_voices(audio, sample_rate, segments, *, embedder=spectral_embedding):
    """Extract one vector per local ID from solo speech; do not persist samples."""
    pcm = mono(audio, sample_rate)
    solos = solo_samples(pcm, sample_rate, activity_spans(segments, sample_rate, len(pcm)))
    if not solos:
        return {}
    return dict(zip(solos, embed_batch(embedder, list(solos.values()), sample_rate), strict=True))
