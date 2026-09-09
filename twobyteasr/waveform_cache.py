"""Disk-backed multi-resolution waveform cache for long Studio timelines."""

from __future__ import annotations

import hashlib
import json
import os
import queue
import shutil
import subprocess
import tempfile
import threading
import uuid
from dataclasses import dataclass
from collections import OrderedDict
from pathlib import Path
from typing import Callable, Mapping

import numpy as np

from .studio_project import waveform_cache_root
from .processes import popen_hidden_subprocess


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
    source_start_ms: float = 0.0
    stream_start_ms: float = 0.0
    sample_timeline_origin_ms: float = 0.0
    coverage_end_ms: int = 0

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
            source_start_ms=float(payload.get("source_start_ms", 0.0) or 0.0),
            stream_start_ms=float(payload.get("stream_start_ms", payload.get("audio_start_ms", 0.0)) or 0.0),
            sample_timeline_origin_ms=float(payload.get("sample_timeline_origin_ms", payload.get("stream_start_ms", 0.0)) or 0.0),
            coverage_end_ms=int(payload.get("coverage_end_ms", payload.get("duration_ms", 0)) or 0),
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
            "source_start_ms": self.source_start_ms,
            "stream_start_ms": self.stream_start_ms,
            "sample_timeline_origin_ms": self.sample_timeline_origin_ms,
            "coverage_end_ms": self.coverage_end_ms,
            "levels": [level.__dict__ for level in self.levels],
        }


def media_cache_key(media_path: str | os.PathLike[str]) -> str:
    path = Path(media_path).resolve()
    stat = path.stat()
    identity = f"{path}|{stat.st_size}|{stat.st_mtime_ns}"
    return hashlib.sha256(identity.encode("utf-8")).hexdigest()[:32]


def clip_waveform_cache_key(
    asset_fingerprint: str,
    audio_stream: int,
    source_in_ms: int,
    source_out_ms: int,
) -> str:
    """Stable per-clip identity layered over the source-level waveform cache."""

    identity = "|".join((
        str(asset_fingerprint or "missing-fingerprint"),
        str(max(0, int(audio_stream))),
        str(max(0, int(source_in_ms))),
        str(max(0, int(source_out_ms))),
    ))
    return hashlib.sha256(identity.encode("utf-8", "replace")).hexdigest()[:32]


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
    sample_rate: int = SAMPLE_RATE,
    window_samples: int = WINDOW_SAMPLES,
    start_seconds: float = 0.0,
    max_duration_seconds: float | None = None,
) -> tuple[int, int]:
    command = [
        str(ffmpeg_path),
        "-hide_banner",
        "-loglevel",
        "error",
    ]
    if float(start_seconds) > 0.0:
        command.extend(["-ss", f"{max(0.0, float(start_seconds)):.3f}"])
    command.extend([
        "-i",
        str(media_path),
        "-map",
        "0:a:0",
        "-vn",
        "-ac",
        "1",
        "-ar",
        str(max(1, int(sample_rate))),
        "-f",
        "s16le",
        "pipe:1",
    ])
    if max_duration_seconds is not None:
        # ``-t`` belongs after the input for decoded duration limiting.
        command[command.index("-vn"):command.index("-vn")] = ["-t", f"{max(0.01, float(max_duration_seconds)):.3f}"]
    process = popen_hidden_subprocess(
        command,
        purpose="ffmpeg waveform",
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    pending = np.empty(0, dtype=np.int16)
    frames = 0
    samples = 0
    chunks: queue.Queue[bytes] = queue.Queue()
    reader_done = threading.Event()
    reader_errors: list[BaseException] = []

    def read_stdout() -> None:
        try:
            while process.stdout:
                chunk = process.stdout.read(64 * 1024)
                if not chunk:
                    break
                chunks.put(chunk)
        except BaseException as exc:
            reader_errors.append(exc)
        finally:
            reader_done.set()

    reader = threading.Thread(
        target=read_stdout,
        daemon=True,
        name="waveform-ffmpeg-reader",
    )
    reader.start()
    try:
        with output_path.open("wb") as output:
            while True:
                if cancelled and cancelled():
                    raise InterruptedError("waveform generation cancelled")
                try:
                    chunk = chunks.get(timeout=0.05)
                except queue.Empty:
                    if reader_done.is_set():
                        break
                    continue
                decoded = np.frombuffer(chunk, dtype="<i2")
                samples += len(decoded)
                if pending.size:
                    decoded = np.concatenate((pending, decoded))
                complete = (len(decoded) // window_samples) * window_samples
                if complete:
                    grouped = decoded[:complete].reshape(-1, window_samples)
                    pairs = np.column_stack((grouped.min(axis=1), grouped.max(axis=1)))
                    output.write((pairs.astype(np.float32) / 32768.0).tobytes())
                    frames += len(pairs)
                pending = decoded[complete:].copy()
            if reader_errors:
                raise reader_errors[0]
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
        try:
            process.wait(timeout=1.0)
        except subprocess.TimeoutExpired:
            pass
        reader.join(timeout=1.0)
        raise
    reader.join(timeout=1.0)
    return frames, samples


def generate_waveform_cache(
    media_path: str | os.PathLike[str],
    ffmpeg_path: str | os.PathLike[str],
    *,
    cache_root: str | os.PathLike[str] | None = None,
    cancelled: Callable[[], bool] | None = None,
    time_mapping: Mapping[str, object] | None = None,
) -> Path:
    return _generate_waveform_variant(
        media_path,
        ffmpeg_path,
        cache_root=cache_root,
        cancelled=cancelled,
        sample_rate=SAMPLE_RATE,
        window_samples=WINDOW_SAMPLES,
        key_suffix="",
        time_mapping=time_mapping,
    )


def _generate_waveform_variant(
    media_path: str | os.PathLike[str],
    ffmpeg_path: str | os.PathLike[str],
    *,
    cache_root: str | os.PathLike[str] | None,
    cancelled: Callable[[], bool] | None,
    sample_rate: int,
    window_samples: int,
    key_suffix: str,
    time_mapping: Mapping[str, object] | None = None,
    start_seconds: float = 0.0,
    max_duration_seconds: float | None = None,
) -> Path:
    media = Path(media_path).resolve()
    ffmpeg = Path(ffmpeg_path).resolve()
    if not media.is_file():
        raise FileNotFoundError(media)
    if not ffmpeg.is_file():
        raise FileNotFoundError(ffmpeg)
    root = Path(cache_root) if cache_root else waveform_cache_root()
    target = root / f"{media_cache_key(media)}{key_suffix}"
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
                and metadata.sample_rate == int(sample_rate)
                and metadata.window_samples == int(window_samples)
                and all(key in json.loads(metadata_path.read_text(encoding="utf-8"))
                        for key in ("source_start_ms", "stream_start_ms", "sample_timeline_origin_ms"))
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
            media,
            ffmpeg,
            staging / "lod0.f32",
            cancelled=cancelled,
            sample_rate=sample_rate,
            window_samples=window_samples,
            start_seconds=start_seconds,
            max_duration_seconds=max_duration_seconds,
        )
        if frames <= 0:
            raise WaveformGenerationError("media contains no decodable audio waveform")
        milliseconds_per_frame = window_samples * 1000.0 / sample_rate
        levels = build_lod_pyramid(
            staging, frames, milliseconds_per_frame=milliseconds_per_frame
        )
        stat = media.stat()
        metadata = WaveformMetadata(
            schema_version=WAVEFORM_SCHEMA_VERSION,
            source_path=str(media),
            source_size=stat.st_size,
            source_mtime_ns=stat.st_mtime_ns,
            sample_rate=sample_rate,
            window_samples=window_samples,
            duration_ms=round(samples * 1000 / sample_rate),
            levels=levels,
            source_start_ms=float((time_mapping or {}).get("source_start_ms", 0.0) or 0.0),
            stream_start_ms=float((time_mapping or {}).get("audio_start_ms", (time_mapping or {}).get("stream_start_ms", 0.0)) or 0.0),
            sample_timeline_origin_ms=float((time_mapping or {}).get("sample_timeline_origin_ms", (time_mapping or {}).get("audio_start_ms", 0.0)) or 0.0),
            coverage_end_ms=round(float(start_seconds) * 1000.0 + samples * 1000.0 / sample_rate),
        )
        _write_metadata(staging / "metadata.json", metadata)
        if target.exists():
            shutil.rmtree(target)
        os.replace(staging, target)
        return target
    finally:
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)


def generate_progressive_waveform_cache(
    media_path: str | os.PathLike[str],
    ffmpeg_path: str | os.PathLike[str],
    *,
    cache_root: str | os.PathLike[str] | None = None,
    cancelled: Callable[[], bool] | None = None,
    on_ready: Callable[[str, Path], None] | None = None,
    before_refine: Callable[[], bool] | None = None,
    time_mapping: Mapping[str, object] | None = None,
) -> Path:
    """Publish a coarse mmap cache first, followed by the full-resolution cache."""
    media = Path(media_path).resolve()
    root = Path(cache_root) if cache_root else waveform_cache_root()
    final_path = root / media_cache_key(media)
    if final_path.joinpath("metadata.json").is_file():
        try:
            warm = generate_waveform_cache(
                media, ffmpeg_path, cache_root=root, cancelled=cancelled,
                time_mapping=time_mapping,
            )
            if on_ready:
                on_ready("full", warm)
            return warm
        except (OSError, ValueError, KeyError, TypeError, WaveformGenerationError):
            pass
    coarse = _generate_waveform_variant(
        media,
        ffmpeg_path,
        cache_root=root,
        cancelled=cancelled,
        sample_rate=2_000,
        window_samples=1_024,
        key_suffix="-coarse-v1",
        time_mapping=time_mapping,
        start_seconds=0.0,
        max_duration_seconds=120.0,
    )
    if on_ready:
        on_ready("coarse", coarse)
    if cancelled and cancelled():
        raise InterruptedError("waveform generation cancelled")
    if before_refine is not None and not before_refine():
        raise InterruptedError("waveform refinement cancelled")
    final = generate_waveform_cache(
        media, ffmpeg_path, cache_root=root, cancelled=cancelled,
        time_mapping=time_mapping,
    )
    if on_ready:
        on_ready("full", final)
    return final


class WaveformCache:
    def __init__(self, cache_dir: str | os.PathLike[str]) -> None:
        self.root = Path(cache_dir)
        self.metadata = WaveformMetadata.from_dict(
            json.loads((self.root / "metadata.json").read_text(encoding="utf-8"))
        )
        self._maps = {}
        self._tiles = OrderedDict()
        self.stats = {'hits':0, 'misses':0, 'points':0}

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
        # The decoded sample at index zero is not necessarily project time
        # zero.  FLV audio commonly starts with a non-zero stream PTS; use the
        # persisted sample origin so waveform clicks address the same source
        # time as live playback.
        origin_ms = float(self.metadata.sample_timeline_origin_ms or 0.0)
        first = max(0, int((float(start_ms) - origin_ms) / level.milliseconds_per_frame))
        last = min(
            level.frames,
            int(np.ceil((float(end_ms) - origin_ms) / level.milliseconds_per_frame)),
        )
        if last <= first:
            return level, np.empty((0, 2), dtype=np.float32)
        mapped = self._maps.get(level.file)
        if mapped is None:
            mapped = self._maps[level.file] = np.memmap(self.root/level.file,
                dtype=np.float32,mode='r',shape=(level.frames,2))
        chunks=[]
        for tile_index in range(first//256,(last-1)//256+1):
            key=(level.file,tile_index)
            tile=self._tiles.get(key)
            if tile is None:
                tile=np.asarray(mapped[tile_index*256:min(level.frames,(tile_index+1)*256)]).copy()
                self._tiles[key]=tile
                self.stats['misses']+=1
                while len(self._tiles)>128:self._tiles.popitem(last=False)
            else:
                self._tiles.move_to_end(key)
                self.stats['hits']+=1
            chunks.append(tile[max(0,first-tile_index*256):min(256,last-tile_index*256)])
        self.stats['points']+=last-first
        return level, np.concatenate(chunks)
