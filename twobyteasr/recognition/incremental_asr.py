"""Bounded, resumable ASR chunks and immutable CueDelta events."""

from __future__ import annotations

import hashlib
import json
import os
import threading
import time
import uuid
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import Callable, Iterable, Mapping

from ..system.processes import popen_hidden_subprocess, stop_process_tree
from ..storage.atomic_files import write_text_atomic
from ..system.resource_governor import GLOBAL_RESOURCE_GOVERNOR, ResourceGovernor, ResourceKind
from ..storage.runtime_cache import CacheIdentity, GLOBAL_RUNTIME_CACHE, RuntimeCacheManager


ASR_MANIFEST_SCHEMA = 1


def _freeze(value: object) -> object:
    if isinstance(value, Mapping):
        return MappingProxyType({str(key): _freeze(item) for key, item in value.items()})
    if isinstance(value, (list, tuple)):
        return tuple(_freeze(item) for item in value)
    return value


def _thaw(value: object) -> object:
    if isinstance(value, Mapping):
        return {str(key): _thaw(item) for key, item in value.items()}
    if isinstance(value, tuple):
        return [_thaw(item) for item in value]
    return value


@dataclass(frozen=True)
class CueDelta:
    source_path: str
    manifest_key: str
    backend: str
    chunk_index: int
    state: str
    cues: tuple[Mapping[str, object], ...]
    reused: bool = False
    replacement_mapping: Mapping[str, tuple[str, ...]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "cues",
            tuple(_freeze(dict(item)) for item in self.cues),
        )
        object.__setattr__(
            self,
            "replacement_mapping",
            MappingProxyType({
                str(key): tuple(str(item) for item in value)
                for key, value in self.replacement_mapping.items()
            }),
        )

    def to_payload(self) -> dict[str, object]:
        return {
            "source_path": self.source_path,
            "manifest_key": self.manifest_key,
            "backend": self.backend,
            "chunk_index": self.chunk_index,
            "state": self.state,
            "cues": [_thaw(item) for item in self.cues],
            "reused": self.reused,
            "replacement_mapping": {
                key: list(value) for key, value in self.replacement_mapping.items()
            },
        }


@dataclass(frozen=True)
class ASRChunkSpec:
    index: int
    start_ms: int
    end_ms: int


@dataclass
class ASRChunkRecord:
    index: int
    start_ms: int
    end_ms: int
    status: str = "PENDING"
    cues: list[dict[str, object]] = field(default_factory=list)
    error: str = ""
    elapsed_ms: float = 0.0


class IncrementalASRPipeline:
    """Decode and recognize one bounded source range at a time."""

    def __init__(
        self,
        source_path: str | os.PathLike[str],
        *,
        duration_ms: int,
        backend: str,
        model_revision: str,
        settings: Mapping[str, object] | None,
        ffmpeg_path: str | os.PathLike[str],
        cache_root: str | os.PathLike[str],
        recognize_chunk: Callable[[Path, ASRChunkSpec], Iterable[Mapping[str, object]]],
        event_sink: Callable[[CueDelta], None] | None = None,
        cancelled: Callable[[], bool] | None = None,
        chunk_ms: int = 45_000,
        overlap_ms: int | None = None,
        cache_manager: RuntimeCacheManager | None = None,
        governor: ResourceGovernor | None = None,
        audio_stream: Mapping[str, object] | None = None,
    ) -> None:
        self.source = Path(source_path).resolve()
        # 2026-10-24: the stream a home-page entry picked (audio_stream_choice);
        # None keeps the first audio stream and the cache key of before.
        self.audio_stream = dict(audio_stream or {})
        self.duration_ms = max(1, int(duration_ms))
        self.audio_clock = self._uneven_clock(ffmpeg_path, cancelled)
        if self.audio_clock is not None:
            # The container is longer than the sound the rest of the run is given.
            self.duration_ms = max(1, round(self.audio_clock.to_content(self.duration_ms) + self._stream_shift()))
        self.backend = str(backend)
        self.model_revision = str(model_revision)
        self.settings = dict(settings or {})
        self.ffmpeg_path = Path(ffmpeg_path).resolve()
        self.cache_root = Path(cache_root).resolve()
        self.recognize_chunk = recognize_chunk
        self.event_sink = event_sink
        self.cancelled = cancelled or (lambda: False)
        self.chunk_ms = max(5_000, int(chunk_ms))
        self.quiet_seams = overlap_ms is None and self.backend in {"qwen_local", "whisper_turbo", "funasr_nano", "sensevoice"}
        default_overlap = 0 if self.quiet_seams else 500
        self.overlap_ms = max(0, min(self.chunk_ms // 4, int(default_overlap if overlap_ms is None else overlap_ms)))
        self.cache_manager = cache_manager or GLOBAL_RUNTIME_CACHE
        self.governor = governor or GLOBAL_RESOURCE_GOVERNOR
        self.identity = CacheIdentity.for_file(
            "asr-chunks",
            self.source,
            schema=ASR_MANIFEST_SCHEMA,
            settings={
                **self.settings,
                "duration_ms": self.duration_ms,
                "chunk_ms": self.chunk_ms,
                **({"quiet_boundary_version": 1} if self.quiet_seams else {}),
                **({"local_pause_windows": 3} if self.backend in {
                    "sensevoice", "funasr_nano", "qwen_local", "whisper_turbo", "paraformer"} else {}),
                "overlap_ms": self.overlap_ms,
                **({"audio_stream": {key: self.audio_stream.get(key) for key in
                                     ("ordinal", "stream_index", "offset_ms", "lead_ms")}}
                   if self.audio_stream else {}),
                **({"audio_clock": [[round(a, 1), round(b, 1)] for a, b in self.audio_clock.pieces]}
                   if self.audio_clock is not None else {}),
            },
            model=f"{self.backend}:{self.model_revision}",
        )
        self.root = self.cache_root / self.identity.key
        self.manifest_path = self.root / "manifest.json"
        self._manifest_lock = threading.Lock()

    def _stream_shift(self) -> float:
        """A picked stream lies on the first stream's clock: how much later it starts (ms)."""
        return self.audio_clock.lead_ms - self.audio_clock.first_ms if self.audio_stream else 0.0

    def _uneven_clock(self, ffmpeg_path, cancelled):
        """The clock of the audio stream when a chunk time is not a timestamp of the file, else None.

        Every other step of a run reads one decode of the whole file, where a second is 16000 samples.
        A chunk used to be cut by timestamp: in a file whose sound starts 2.3 s late, or whose
        timestamps jump, the text of the chunks then lay beside the rest by that much, and a run could
        end with 主力转写候选时间超出输入音频."""
        from ..playback.listen_clock import clock_of
        ordinal = int(self.audio_stream.get("ordinal", 0)) if self.audio_stream else 0
        try:
            clock = clock_of(self.source, ordinal, Path(ffmpeg_path).resolve(), cancelled=cancelled)
        except (OSError, RuntimeError):
            return None                    # not measurable: the chunks are cut as before
        even = len(clock.pieces) == 1 and (bool(self.audio_stream) or clock.lead_ms < 1.0)
        return None if even else clock

    def specs(self) -> tuple[ASRChunkSpec, ...]:
        result: list[ASRChunkSpec] = []
        cursor = 0
        index = 0
        step = max(1, self.chunk_ms - self.overlap_ms)
        while cursor < self.duration_ms:
            end = min(self.duration_ms, cursor + self.chunk_ms)
            result.append(ASRChunkSpec(index=index, start_ms=cursor, end_ms=end))
            if end >= self.duration_ms:
                break
            cursor += step
            index += 1
        return tuple(result)

    def run(self) -> tuple[dict[str, object], ...]:
        self.root.mkdir(parents=True, exist_ok=True)
        manifest = self._load_manifest()
        records = {
            int(item["index"]): ASRChunkRecord(**item)
            for item in manifest.get("chunks", [])
            if isinstance(item, Mapping)
        }
        all_cues: list[dict[str, object]] = []
        specs = self.specs()
        cuts = {0: 0, len(specs): self.duration_ms}

        def cut(index):
            if index not in cuts:
                nominal = specs[index].start_ms
                prev = records.get(index - 1)
                if prev and nominal - 1000 <= prev.end_ms <= nominal:
                    cuts[index] = prev.end_ms
                else:
                    cuts[index] = self._quiet_boundary(index, nominal)
            return cuts[index]

        def owned(index):
            return ASRChunkSpec(index, cut(index), cut(index + 1)) if self.quiet_seams else specs[index]


        def completed(spec: ASRChunkSpec) -> bool:
            record = records.get(spec.index)
            return bool(
                record is not None
                and record.status == "COMPLETE"
                and record.start_ms == spec.start_ms
                and record.end_ms == spec.end_ms
            )

        decode_future: Future[None] | None = None
        decode_index = -1

        def start_decode(executor: ThreadPoolExecutor, start_index: int) -> None:
            nonlocal decode_future, decode_index
            if decode_future is not None:
                return
            for i in range(start_index, len(specs)):
                candidate = owned(i)
                if completed(candidate):
                    continue
                target = self.root / "chunks" / f"{candidate.index:06d}.wav"
                decode_index = candidate.index
                decode_future = executor.submit(self._extract_chunk, candidate, target)
                return

        with ThreadPoolExecutor(max_workers=1, thread_name_prefix="asr-decode-ahead") as decoder:
            start_decode(decoder, 0)
            for spec_offset in range(len(specs)):
                self._raise_if_cancelled()
                spec = owned(spec_offset)
                record = records.get(spec.index) or ASRChunkRecord(
                    index=spec.index,
                    start_ms=spec.start_ms,
                    end_ms=spec.end_ms,
                )
                records[spec.index] = record
                if completed(spec):
                    rows = tuple(dict(item) for item in record.cues)
                    all_cues.extend(rows)
                    self.cache_manager.telemetry.record(
                        "hit", key=f"{self.identity.key}:{spec.index}", tier="asr_manifest",
                    )
                    self._emit(spec, rows, reused=True)
                    continue
                record.start_ms, record.end_ms = spec.start_ms, spec.end_ms
                record.status = "RUNNING"
                record.error = ""
                self._save_manifest(records)
                started = time.perf_counter()
                chunk_path = self.root / "chunks" / f"{spec.index:06d}.wav"
                try:
                    if decode_future is None or decode_index != spec.index:
                        self._extract_chunk(spec, chunk_path)
                    else:
                        decode_future.result()
                        decode_future = None
                        decode_index = -1
                    # One bounded slot decodes N+1 while the ASR owner consumes N.
                    start_decode(decoder, spec_offset + 1)
                    self._raise_if_cancelled()
                    with self.governor.lease(
                        ResourceKind.ASR,
                        foreground=False,
                        cancelled=self.cancelled,
                    ) as allowed:
                        if not allowed:
                            raise InterruptedError("ASR cancelled")
                        raw_rows = tuple(self.recognize_chunk(chunk_path, spec))
                    rows = self._normalize_rows(spec, raw_rows)
                    record.cues = [dict(item) for item in rows]
                    record.status = "COMPLETE"
                    record.elapsed_ms = round((time.perf_counter() - started) * 1000.0, 3)
                    self._save_manifest(records)
                    all_cues.extend(rows)
                    self.cache_manager.telemetry.record(
                        "generate",
                        key=f"{self.identity.key}:{spec.index}",
                        generation_ms=record.elapsed_ms,
                        completed=True,
                    )
                except BaseException as exc:
                    record.status = "CANCELLED" if isinstance(exc, InterruptedError) or self.cancelled() else "FAILED"
                    record.error = str(exc)
                    record.elapsed_ms = round((time.perf_counter() - started) * 1000.0, 3)
                    self._save_manifest(records)
                    if record.status == "CANCELLED":
                        self.cache_manager.record_cancel(f"{self.identity.key}:{spec.index}")
                    raise
                # A response may race cancellation. Keep the completed chunk for
                # the next run, but do not publish it or report success now.
                self._raise_if_cancelled()
                self._emit(spec, rows, reused=False)
        self._raise_if_cancelled()
        return tuple(all_cues)

    def _emit(self, spec: ASRChunkSpec, rows: tuple[dict[str, object], ...], *, reused: bool) -> None:
        if self.event_sink is None:
            return
        self.event_sink(CueDelta(
            source_path=str(self.source),
            manifest_key=self.identity.key,
            backend=self.backend,
            chunk_index=spec.index,
            state="provisional",
            cues=rows,
            reused=reused,
        ))

    def _normalize_rows(
        self,
        spec: ASRChunkSpec,
        rows: Iterable[Mapping[str, object]],
    ) -> tuple[dict[str, object], ...]:
        result: list[dict[str, object]] = []
        chunk_seconds = max(0.001, (spec.end_ms - spec.start_ms) / 1000.0)
        for row_index, raw in enumerate(rows):
            text = str(raw.get("text") or "").strip()
            if not text:
                continue
            try:
                relative_start = max(0.0, float(raw.get("start") or 0.0))
                relative_end = float(raw.get("end") or chunk_seconds)
            except (TypeError, ValueError):
                relative_start, relative_end = 0.0, chunk_seconds
            start_ms = min(spec.end_ms - 1, spec.start_ms + round(min(chunk_seconds, relative_start) * 1000))
            end_ms = spec.start_ms + round(min(chunk_seconds, relative_end) * 1000)
            if end_ms <= start_ms:
                end_ms = min(spec.end_ms, start_ms + 20)
            stable = hashlib.sha256(
                f"{self.identity.key}:{spec.index}:{row_index}".encode("utf-8")
            ).hexdigest()[:20]
            result.append({
                "id": f"asr-{stable}",
                "start_ms": start_ms,
                "end_ms": end_ms,
                "text": text,
                "speaker_id": str(raw.get("speaker") or raw.get("speaker_id") or "S00"),
                "state": "provisional",
                "chunk_index": spec.index,
                "source": str(raw.get("source") or self.backend),
            })
        return tuple(result)

    def _quiet_boundary(self, index, nominal):
        import wave
        import numpy as np
        from .quiet_cut import quiet_offset
        self._raise_if_cancelled()
        start = max(0, nominal - 1000)
        path = self.root / "seams" / f"{index:06d}.wav"
        self._extract_chunk(ASRChunkSpec(index, start, nominal), path)
        try:
            with wave.open(str(path), "rb") as reader:
                if reader.getsampwidth() != 2 or reader.getnchannels() != 1:
                    return nominal
                rate = reader.getframerate()
                pcm = np.frombuffer(reader.readframes(rate), dtype="<i2")
            if len(pcm) < round((nominal-start)*rate/1000):
                return nominal
            return min(nominal, start + round(quiet_offset(pcm, rate)*1000/rate))
        except (OSError, wave.Error, EOFError):
            return nominal

    def _extract_chunk(self, spec: ASRChunkSpec, target: Path) -> None:
        if not self.ffmpeg_path.is_file():
            raise FileNotFoundError(self.ffmpeg_path)
        if target.is_file() and target.stat().st_size > 44:
            self.cache_manager.telemetry.record(
                "disk_hit", key=f"{self.identity.key}:pcm:{spec.index}",
                bytes=target.stat().st_size,
            )
            return
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = target.with_name(f".{target.name}.{uuid.uuid4().hex}.tmp.wav")
        from .audio_stream_choice import chunk_window
        seek, silence_ms = chunk_window(self.audio_stream, spec.start_ms)
        stream = int(self.audio_stream.get("ordinal", 0)) if self.audio_stream else 0
        # A picked stream that starts later than the first one gets the
        # missing lead as silence, so chunk time stays shared-audio time.
        delay = ["-af", f"adelay={silence_ms:.0f}:all=1"] if round(silence_ms) > 0 else []
        command = [
            str(self.ffmpeg_path), "-hide_banner", "-loglevel", "error", "-y",
            "-ss", f"{seek:.3f}",
            "-t", f"{(spec.end_ms - spec.start_ms) / 1000.0:.3f}",
            "-i", str(self.source), "-map", f"0:a:{stream}", "-vn", *delay,
            "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(temporary),
        ]
        if self.audio_clock is not None:
            # By samples: seek to where this sample lies, then count - a hole in the middle has no samples.
            content = spec.start_ms - self._stream_shift()
            silence_ms, content = max(0.0, -content), max(0.0, content)
            length = (spec.end_ms - spec.start_ms - silence_ms) / 1000.0
            filters = [f"asetpts=N/SR/TB,atrim=end={max(0.001, length):.3f}"]
            if round(silence_ms) > 0:
                filters.append(f"adelay={silence_ms:.0f}:all=1")
            command = [
                str(self.ffmpeg_path), "-hide_banner", "-loglevel", "error", "-y",
                "-ss", f"{self.audio_clock.to_file(content) / 1000.0:.3f}", "-i", str(self.source),
                "-map", f"0:a:{stream}", "-vn", "-af", ",".join(filters),
                "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(temporary),
            ]
        process = popen_hidden_subprocess(command, purpose="ffmpeg incremental ASR chunk")
        try:
            while process.poll() is None:
                if self.cancelled():
                    stop_process_tree(process)
                    raise InterruptedError("ASR chunk extraction cancelled")
                time.sleep(0.03)
            if process.returncode != 0 or not temporary.is_file() or temporary.stat().st_size <= 44:
                raise RuntimeError(f"ASR chunk extraction failed ({process.returncode})")
            os.replace(temporary, target)
        finally:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass

    def _load_manifest(self) -> dict[str, object]:
        if not self.manifest_path.is_file():
            return {}
        try:
            payload = json.loads(self.manifest_path.read_text(encoding="utf-8"))
            if (
                int(payload.get("schema_version", 0)) == ASR_MANIFEST_SCHEMA
                and str(payload.get("identity_key")) == self.identity.key
            ):
                return payload
        except (OSError, ValueError, TypeError):
            pass
        return {}

    def _save_manifest(self, records: Mapping[int, ASRChunkRecord]) -> None:
        payload = {
            "schema_version": ASR_MANIFEST_SCHEMA,
            "identity_key": self.identity.key,
            "source": dict(self.identity.source),
            "backend": self.backend,
            "model_revision": self.model_revision,
            "settings": self.settings,
            "chunk_ms": self.chunk_ms,
            "overlap_ms": self.overlap_ms,
            "updated_at": time.time(),
            "chunks": [asdict(records[index]) for index in sorted(records)],
        }
        with self._manifest_lock:
            write_text_atomic(self.manifest_path, json.dumps(payload, ensure_ascii=False, indent=2) + "\n")

    def _raise_if_cancelled(self) -> None:
        if self.cancelled():
            raise InterruptedError("ASR cancelled")


def split_chunk_overlaps(
    rows: Iterable[Mapping[str, object]],
    *,
    keys: tuple[str, str] = ("start_ms", "end_ms"),
    margin: float = 20,
) -> tuple[list[dict[str, object]], int]:
    """Give the audio two adjacent chunks share to one row each.

    Chunks overlap by ``overlap_ms`` so a word on the seam is heard whole, but
    their rows are still one stream in chunk order. Left overlapping, the first
    line of chunk N+1 can start before the last line of chunk N, and every later
    step that sorts by time puts their characters out of source order
    (2026-10-21: a Japanese SenseVoice episode failed the Stage 9 conservation
    check). The seam goes to the middle of the overlap; texts are untouched.

    2026-10-23: the whole-file SenseVoice / Fun-ASR Nano rows (the fallback
    when incremental recognition fails) are whole padded chunks in seconds
    (``keys=("start", "end")``, ``margin=0.02``); two speech regions closer
    than both pads overlap the same way (0.13 s at 46.92 s in a user log).
    """
    start_key, end_key = keys
    number = int if isinstance(margin, int) else float  # manifest rows keep whole ms
    result = [dict(row) for row in rows]
    seams = 0
    for previous, current in zip(result, result[1:]):
        previous_end = number(previous[end_key])
        current_start = number(current[start_key])
        if current_start >= previous_end:
            continue
        seam = number((current_start + previous_end) / 2)
        left, right = number(previous[start_key]), number(current[end_key])
        if right - left < 2 * margin:
            # A short reply can fall wholly inside the other chunk's tail.
            # Split the available span in source order instead of imposing
            # two 20 ms margins that would invert the reply.
            tick = 1 if number is int else .001
            if right - left < 2 * tick:
                right = current[end_key] = max(previous_end, left + 2 * tick)
            seam = number((left + right) / 2)
        else:
            seam = max(left + margin, min(right - margin, seam))
        previous[end_key] = seam
        current[start_key] = seam
        seams += 1
    return result, seams


__all__ = [
    "ASR_MANIFEST_SCHEMA", "ASRChunkSpec", "ASRChunkRecord", "CueDelta",
    "IncrementalASRPipeline", "split_chunk_overlaps",
]
