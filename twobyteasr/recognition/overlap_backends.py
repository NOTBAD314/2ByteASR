"""Two-source plug-in contract, replay separator and local ASR adapter."""
from __future__ import annotations

from dataclasses import dataclass
import json
import math
import os
from pathlib import Path
import subprocess
import tempfile
import time
from typing import Mapping, Protocol

import numpy as np

from .speaker_vault_audio import EcapaEmbedder, mono, spectral_embedding
from .transcript_data import SpeechSegment, WordUnit


@dataclass(frozen=True)
class Sources:
    tracks: tuple[np.ndarray, np.ndarray]
    # Unordered sources are not identities. Only set labels for a known assignment.
    speakers: tuple[str, str] | None = None


class SeparationBackend(Protocol):
    def separate(self, audio: np.ndarray, sample_rate: int, *, speakers: tuple[str, str],
                 anchors: Mapping[str, np.ndarray]) -> Sources:
        """Return two finite float32 arrays, aligned sample for sample with the mixture."""
        ...


@dataclass(frozen=True)
class SpectralSeparator:
    """Complementary soft spectral masks for controlled tests, not a neural model.

    With no explicit low-band label, use the two independently observed solo
    spectra as priors. Refuse silent or nearly identical reference spectra.
    """
    low_speaker: str = ""
    crossover_hz: float = 900.

    def separate(self, audio, sample_rate, *, speakers, anchors):
        signal = mono(audio, sample_rate)
        size = 2 ** round(math.log2(sample_rate * .04))
        hop = size // 4
        win = np.hanning(size)

        def frames(pcm):
            return np.lib.stride_tricks.sliding_window_view(pcm, size)[::hop]

        if self.low_speaker:
            if self.low_speaker not in speakers or not 0 < self.crossover_hz < sample_rate / 2:
                raise ValueError("invalid low-band speaker or crossover")
            mask = 1. / (1. + (np.fft.rfftfreq(size, 1 / sample_rate) / self.crossover_hz) ** 8)
            if self.low_speaker != speakers[0]:
                mask = 1. - mask
        else:
            if any(s not in anchors for s in speakers):
                raise ValueError("solo references required")
            profiles = []
            for speaker in speakers:
                power = np.abs(np.fft.rfft(frames(anchors[speaker]) * win)) ** 2
                profile = power.mean(axis=0)
                profiles.append(profile / max(1e-12, profile.sum()))
            a, b = profiles
            if np.sum(np.abs(a - b)) < .1:
                raise ValueError("ambiguous speaker spectra")
            mask = (a + 1e-10) / (a + b + 2e-10)
        padded = np.pad(signal, size)
        numerator = np.zeros_like(padded, dtype=np.float64)
        denominator = np.zeros_like(numerator)
        filtered = np.fft.irfft(np.fft.rfft(frames(padded) * win) * mask) * win
        for i, frame in enumerate(filtered):
            cut = slice(i * hop, i * hop + size)
            numerator[cut] += frame
            denominator[cut] += win ** 2
        first = (numerator[size:-size] / denominator[size:-size]).astype("float32")
        return Sources((first, signal - first), speakers)


@dataclass(frozen=True)
class WorkerSeparator:
    """Trusted local worker argv + --manifest <path>, no shell or provider settings.

    Read version, sample_rate, samples, speakers and anchor indices in the
    manifest. Input files are mixture.npy and optional anchor_{0,1}.npy.
    Write tracks.npy (float32 [2,N]) and, only if identity is known, a
    response.json object with speakers in the same order as the output.
    """
    command: tuple[str, ...]
    timeout: float = 120.
    embedder: object = spectral_embedding
    cancellation_token: object = None

    def separate(self, audio, sample_rate, *, speakers, anchors):
        from ..system.processes import popen_hidden_subprocess, stop_process_tree, utf8_worker_environment

        if not self.command or not 0 < self.timeout <= 600:
            raise ValueError("invalid worker configuration")
        if self.cancellation_token:
            self.cancellation_token.raise_if_cancelled()
        pcm = mono(audio, sample_rate)
        with tempfile.TemporaryDirectory(prefix="w11-separate-") as folder:
            root = Path(folder)
            np.save(root / "mixture.npy", pcm, allow_pickle=False)
            available = []
            for i, label in enumerate(speakers):
                if label in anchors:
                    np.save(root / f"anchor_{i}.npy", anchors[label], allow_pickle=False)
                    available.append(i)
            manifest = root / "manifest.json"
            manifest.write_text(json.dumps(dict(version=1, sample_rate=sample_rate, samples=len(pcm),
                                                speakers=speakers, anchors=available)), encoding="utf-8")
            allowed = {
                "PATH", "PATHEXT", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "HOME", "USERPROFILE",
                "LOCALAPPDATA", "APPDATA", "PROGRAMDATA", "CUDA_VISIBLE_DEVICES", "OMP_NUM_THREADS",
                "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS", "HF_HOME", "TORCH_HOME", "XDG_CACHE_HOME",
                "TWOBYTEASR_TEST_ROOT", "2BYTEASR_USER_DATA_ROOT", "2BYTEASR_MODEL_ROOT",
            }
            env = utf8_worker_environment({k: v for k, v in os.environ.items() if k.upper() in allowed})
            env.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1")
            child = popen_hidden_subprocess([*self.command, "--manifest", str(manifest)], cwd=folder,
                                            purpose="Two-source speech separation", env=env, shell=False,
                                            own_process_tree=True, stdin=subprocess.DEVNULL,
                                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            deadline = time.monotonic() + self.timeout
            try:
                while child.poll() is None:
                    if self.cancellation_token:
                        self.cancellation_token.raise_if_cancelled()
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise TimeoutError("separation worker timeout")
                    try:
                        child.wait(timeout=min(.2, remaining))
                    except subprocess.TimeoutExpired:
                        continue
                if child.returncode != 0:
                    raise RuntimeError("separation worker failed")
            finally:
                if child.poll() is None:
                    stop_process_tree(child)
            path = root / "tracks.npy"
            if path.is_symlink() or path.stat().st_size > pcm.nbytes * 2 + 4096:
                raise ValueError("invalid worker output")
            tracks = np.load(path, allow_pickle=False, mmap_mode="r")
            if tracks.shape != (2, len(pcm)) or tracks.dtype != np.float32 or not np.isfinite(tracks).all():
                del tracks
                raise ValueError("invalid worker tracks")
            values = tuple(np.array(t) for t in tracks)
            del tracks  # release mapped file before Windows removes the directory
            response = root / "response.json"
            ordered = None
            if response.exists():
                if response.is_symlink() or response.stat().st_size > 4096:
                    raise ValueError("invalid worker response")
                ordered = tuple(json.loads(response.read_text(encoding="utf-8"))["speakers"])
                if sorted(ordered) != sorted(speakers):
                    raise ValueError("unrecognized worker labels")
            return Sources(values, ordered)


class SepFormer(WorkerSeparator):
    def __init__(self, main_python, model_dir, *, embedder=spectral_embedding, timeout=120.,
                 cancellation_token=None):
        worker = Path(__file__).with_name("overlap_sepformer_worker.py").resolve()
        super().__init__((str(Path(main_python).absolute()), "-B", "-I", "-X", "utf8", str(worker),
                          "--model-dir", str(Path(model_dir).resolve())), timeout, embedder, cancellation_token)

    @classmethod
    def local(cls, *, embedder=None, timeout=120., cancellation_token=None):
        from ..runtime_paths import resolve_model_dir
        from ..system.processes import main_python_executable

        if embedder is None:
            check = (lambda: cancellation_token.is_cancelled) if cancellation_token else None
            embedder = EcapaEmbedder.local(cancel_check=check)
        return cls(main_python_executable(), resolve_model_dir("sepformer-whamr16k"),
                   embedder=embedder, timeout=timeout, cancellation_token=cancellation_token)


LOCAL_ASR_BACKENDS = ("qwen_local", "sensevoice", "funasr_nano", "whisper_turbo", "firered", "paraformer")


@dataclass(frozen=True)
class PrimaryASR:
    """Run the existing local primary dispatch against an isolated 16 kHz window."""
    backend: str = "qwen_local"
    language: str = "auto"
    cancellation_token: object = None

    def __post_init__(self):
        if self.backend not in LOCAL_ASR_BACKENDS:
            raise ValueError("expected a local ASR backend")

    def __call__(self, audio, sample_rate):
        if os.environ.get("TWOBYTEASR_ASR_NEXTGEN") != "1":
            raise RuntimeError("next-generation ASR is disabled")
        from . import asr
        from .run_context import RuntimeContext, local_runtime_context

        if sample_rate != 16000:
            raise ValueError("primary ASR expects 16 kHz mono PCM")
        pcm = mono(audio, sample_rate)
        duration = len(pcm) / sample_rate
        context = RuntimeContext(requested_language=self.language, cancellation_token=self.cancellation_token)
        with tempfile.TemporaryDirectory(prefix="w11-primary-") as folder, local_runtime_context(context):
            path = str(Path(folder) / "speech.wav")
            context.media_path = path
            asr.write_pcm16_wav(path, pcm)
            try:
                rows = asr.transcribe_primary_reference(self.backend, path,
                                                        [{"start": 0., "end": duration}], pcm, duration)
            except asr.NoRecognizedTextError:
                return []
        result = []
        for index, row in enumerate(rows, 1):
            if not str(row.get("text") or "").strip():
                continue
            score = float(row.get("confidence") or 0.)
            words = [WordUnit(float(w["start"]), float(w["end"]), str(w["text"]),
                              float(w.get("probability", w.get("confidence")) or 0.))
                     for w in row.get("tokens") or row.get("words") or []]
            start, end = float(row["start"]), float(row["end"])
            if not 0 <= start < min(duration, end) or end > duration + .05 or not 0 <= score <= 1:
                raise ValueError("invalid local ASR result")
            result.append(SpeechSegment(index, start, min(duration, end), row["text"], score, words,
                                        speaker=row.get("speaker") or "S00", primary_source=self.backend,
                                        final_text_owner=self.backend, final_timing_owner=self.backend,
                                        caption_arbitration={"timestamp_source": row.get("timestamp_source", "")}))
        return result
