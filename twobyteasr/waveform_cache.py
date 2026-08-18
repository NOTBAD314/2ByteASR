"""Disk-backed multi-resolution waveform cache for long Studio timelines."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import numpy as np

from .studio_project import waveform_cache_root


WAVEFORM_SCHEMA_VERSION = 1
SAMPLE_RATE = 16_000
WINDOW_SAMPLES = 256
LOD_FACTOR = 4
MAX_LOD_LEVELS = 8


class WaveformGenerationError(RuntimeError):
    pass


@dataclass(frozen=True)
class WaveformLevel:
    level: int
    frames: int
    milliseconds_per_frame: float
    file: str


@dataclass(frozen=True)
class WaveformMetadata:
    schema_version: int
    source_path: str
    source_size: int
    source_mtime_ns: int
    sample_rate: int
    window_samples: int
    duration_ms: int
    levels: tuple[WaveformLevel, ...]

    @classmethod
    def from_dict(cls, payload: dict) -> "WaveformMetadata":
        if int(payload.get("schema_version", 0)) != WAVEFORM_SCHEMA_VERSION:
            raise WaveformGenerationError("unsupported waveform cache schema")
        return cls(
            schema_version=WAVEFORM_SCHEMA_VERSION,
            source_path=str(payload["source_path"]),
            source_size=int(payload["source_size"]),
            source_mtime_ns=int(payload["source_mtime_ns"]),
            sample_rate=int(payload["sample_rate"]),
            window_samples=int(payload["window_samples"]),
            duration_ms=int(payload["duration_ms"]),
            levels=tuple(WaveformLevel(**item) for item in payload["levels"]),
        )

    def to_dict(self) -> dict:
        return {
            "schema_version": self.schema_version,
            "source_path": self.source_path,
            "source_size": self.source_size,
            "source_mtime_ns": self.source_mtime_ns,
            "sample_rate": self.sample_rate,
            "window_samples": self.window_samples,
            "duration_ms": self.duration_ms,
            "levels": [level.__dict__ for level in self.levels],
        }


def media_cache_key(media_path: str | os.PathLike[str]) -> str:
    path = Path(media_path).resolve()
    stat = path.stat()
    identity = f"{path}|{stat.st_size}|{stat.st_mtime_ns}"
    return hashlib.sha256(identity.encode("utf-8")).hexdigest()[:32]


def _write_metadata(path: Path, metadata: WaveformMetadata) -> None:
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=".metadata.", suffix=".tmp", dir=str(path.parent)
    )
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as stream:
            json.dump(metadata.to_dict(), stream, ensure_ascii=False, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary_name, path)
    finally:
        try:
            os.unlink(temporary_name)
        except OSError:
            pass


def _reduce_level(source_path: Path, source_frames: int, target_path: Path) -> int:
    source = np.memmap(source_path, dtype=np.float32, mode="r", shape=(source_frames, 2))
    target_frames = (source_frames + LOD_FACTOR - 1) // LOD_FACTOR
    target = np.memmap(target_path, dtype=np.float32, mode="w+", shape=(target_frames, 2))
    chunk_target_frames = 65_536
    for target_start in range(0, target_frames, chunk_target_frames):
        target_end = min(target_frames, target_start + chunk_target_frames)
        source_start = target_start * LOD_FACTOR
        source_end = min(source_frames, target_end * LOD_FACTOR)
        block = np.asarray(source[source_start:source_end])
        pad = (-len(block)) % LOD_FACTOR
        if pad:
            block = np.pad(block, ((0, pad), (0, 0)), mode="edge")
        grouped = block.reshape(-1, LOD_FACTOR, 2)
        target[target_start:target_end, 0] = grouped[:, :, 0].min(axis=1)
        target[target_start:target_end, 1] = grouped[:, :, 1].max(axis=1)
    target.flush()
    del target
    del source
    return target_frames


def build_lod_pyramid(
    cache_dir: str | os.PathLike[str],
    level0_frames: int,
    *,
    milliseconds_per_frame: float,
    max_levels: int = MAX_LOD_LEVELS,
) -> tuple[WaveformLevel, ...]:
    root = Path(cache_dir)
    levels = [
        WaveformLevel(0, int(level0_frames), float(milliseconds_per_frame), "lod0.f32")
    ]
    source_frames = int(level0_frames)
    for level_number in range(1, max(1, int(max_levels))):
        if source_frames <= 1:
            break
        target_path = root / f"lod{level_number}.f32"
        source_frames = _reduce_level(
            root / levels[-1].file, source_frames, target_path
        )
        levels.append(
            WaveformLevel(
                level_number,
                source_frames,
                milliseconds_per_frame * (LOD_FACTOR ** level_number),
                target_path.name,
            )
        )
    return tuple(levels)


def _decode_level0(
    media_path: Path,
    ffmpeg_path: Path,
    output_path: Path,
    *,
    cancelled: Callable[[], bool] | None = None,
) -> tuple[int, int]:
    command = [
        str(ffmpeg_path),
        "-hide_banner",
        "-loglevel",
        "error",
        "-i",
        str(media_path),
        "-map",
        "0:a:0",
        "-vn",
        "-ac",
        "1",
        "-ar",
        str(SAMPLE_RATE),
        "-f",
        "s16le",
        "pipe:1",
    ]
    startupinfo = None
    creationflags = 0
    if os.name == "nt":
        startupinfo = subprocess.STARTUPINFO()
        startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    process = subprocess.Popen(
        command,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        startupinfo=startupinfo,
        creationflags=creationflags,
    )
    pending = np.empty(0, dtype=np.int16)
    frames = 0
    samples = 0
    try:
        with output_path.open("wb") as output:
            while True:
                if cancelled and cancelled():
                    raise InterruptedError("waveform generation cancelled")
                chunk = process.stdout.read(1024 * 1024) if process.stdout else b""
                if not chunk:
                    break
                decoded = np.frombuffer(chunk, dtype="<i2")
                samples += len(decoded)
                if pending.size:
                    decoded = np.concatenate((pending, decoded))
                complete = (len(decoded) // WINDOW_SAMPLES) * WINDOW_SAMPLES
                if complete:
                    grouped = decoded[:complete].reshape(-1, WINDOW_SAMPLES)
                    pairs = np.column_stack((grouped.min(axis=1), grouped.max(axis=1)))
                    output.write((pairs.astype(np.float32) / 32768.0).tobytes())
                    frames += len(pairs)
                pending = decoded[complete:].copy()
            if pending.size:
                pairs = np.array([[pending.min(), pending.max()]], dtype=np.float32) / 32768.0
                output.write(pairs.tobytes())
                frames += 1
        stderr = process.stderr.read().decode("utf-8", errors="replace") if process.stderr else ""
        return_code = process.wait()
        if return_code != 0:
            raise WaveformGenerationError(
                f"ffmpeg waveform decode failed ({return_code}): {stderr[-1200:]}"
            )
    except BaseException:
        if process.poll() is None:
            process.kill()
            process.wait()
        raise
    return frames, samples


def generate_waveform_cache(
    media_path: str | os.PathLike[str],
    ffmpeg_path: str | os.PathLike[str],
    *,
    cache_root: str | os.PathLike[str] | None = None,
    cancelled: Callable[[], bool] | None = None,
) -> Path:
    media = Path(media_path).resolve()
    ffmpeg = Path(ffmpeg_path).resolve()
    if not media.is_file():
        raise FileNotFoundError(media)
    if not ffmpeg.is_file():
        raise FileNotFoundError(ffmpeg)
    root = Path(cache_root) if cache_root else waveform_cache_root()
    target = root / media_cache_key(media)
    metadata_path = target / "metadata.json"
    if metadata_path.is_file():
        try:
            metadata = WaveformMetadata.from_dict(
                json.loads(metadata_path.read_text(encoding="utf-8"))
            )
            stat = media.stat()
            if (
                metadata.source_size == stat.st_size
                and metadata.source_mtime_ns == stat.st_mtime_ns
                and all((target / item.file).is_file() for item in metadata.levels)
            ):
                return target
        except (OSError, ValueError, KeyError, TypeError, WaveformGenerationError):
            pass

    root.mkdir(parents=True, exist_ok=True)
    staging = root / f".{target.name}.{uuid.uuid4().hex}.new"
    staging.mkdir(parents=True)
    try:
        frames, samples = _decode_level0(
            media, ffmpeg, staging / "lod0.f32", cancelled=cancelled
        )
        if frames <= 0:
            raise WaveformGenerationError("media contains no decodable audio waveform")
        milliseconds_per_frame = WINDOW_SAMPLES * 1000.0 / SAMPLE_RATE
        levels = build_lod_pyramid(
            staging, frames, milliseconds_per_frame=milliseconds_per_frame
        )
        stat = media.stat()
        metadata = WaveformMetadata(
            schema_version=WAVEFORM_SCHEMA_VERSION,
            source_path=str(media),
            source_size=stat.st_size,
            source_mtime_ns=stat.st_mtime_ns,
            sample_rate=SAMPLE_RATE,
            window_samples=WINDOW_SAMPLES,
            duration_ms=round(samples * 1000 / SAMPLE_RATE),
            levels=levels,
        )
        _write_metadata(staging / "metadata.json", metadata)
        if target.exists():
            shutil.rmtree(target)
        os.replace(staging, target)
        return target
    finally:
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)


class WaveformCache:
    def __init__(self, cache_dir: str | os.PathLike[str]) -> None:
        self.root = Path(cache_dir)
        self.metadata = WaveformMetadata.from_dict(
            json.loads((self.root / "metadata.json").read_text(encoding="utf-8"))
        )

    def choose_level(self, start_ms: int, end_ms: int, pixel_width: int) -> WaveformLevel:
        span_ms = max(1, int(end_ms) - int(start_ms))
        desired_ms_per_pixel = span_ms / max(1, int(pixel_width))
        candidates = [
            level
            for level in self.metadata.levels
            if level.milliseconds_per_frame <= desired_ms_per_pixel * 2.0
        ]
        return candidates[-1] if candidates else self.metadata.levels[0]

    def read_window(
        self, start_ms: int, end_ms: int, pixel_width: int
    ) -> tuple[WaveformLevel, np.ndarray]:
        level = self.choose_level(start_ms, end_ms, pixel_width)
        first = max(0, int(start_ms / level.milliseconds_per_frame))
        last = min(level.frames, int(np.ceil(end_ms / level.milliseconds_per_frame)))
        if last <= first:
            return level, np.empty((0, 2), dtype=np.float32)
        mapped = np.memmap(
            self.root / level.file,
            dtype=np.float32,
            mode="r",
            shape=(level.frames, 2),
        )
        return level, np.asarray(mapped[first:last]).copy()
