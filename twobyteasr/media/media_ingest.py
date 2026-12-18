"""Pure contracts for asynchronous Studio media ingest."""

from __future__ import annotations

import os
import re
import time
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Mapping

from ..studio.studio_helpers import probe_media_identity


@dataclass(frozen=True)
class MediaIngestResult:
    generation: int
    project_token: str
    source_path: str
    duration_ms: int = 0
    width: int = 0
    height: int = 0
    fps: float = 0.0
    has_video: bool = False
    has_audio: bool = False
    video_codec: str = ""
    audio_codec: str = ""
    video_timebase: str = ""
    audio_timebase: str = ""
    container_start_ms: float = 0.0
    source_start_ms: float = 0.0
    video_start_ms: float = 0.0
    audio_start_ms: float = 0.0
    video_first_pts_ms: float = 0.0
    audio_first_pts_ms: float = 0.0
    video_best_effort_timestamp_ms: float = 0.0
    audio_best_effort_timestamp_ms: float = 0.0
    sample_timeline_origin_ms: float = 0.0
    sample_rate: int = 0
    channels: int = 0
    # Every audio stream (media.audio_streams records), in file order.
    audio_streams: tuple = ()
    rotation: int = 0
    size: int = 0
    mtime_ns: int = 0
    fingerprint: str = ""
    xml_candidates: tuple[str, ...] = ()
    auto_xml_path: str = ""
    error: str = ""
    elapsed_ms: float = 0.0
    subtitle_candidates: tuple[str, ...] = ()
    subtitle_bundle: dict | None = None
    subtitle_error: str = ""
    # 2026-12-14: 'yes' transparency the app keeps, 'lost' (VP8/VP9 WebM) dropped by the built-in decoder
    pixel_format: str = ""
    alpha: str = ""


ALPHA_LOST_NOTICE = ("「{name}」带透明通道，但它是 WebM（VP8/VP9），兔白字幕内置的解码器读不到这种透明，"
                     "透明的地方会变成黑色。要叠加透明画面，请导出成 FFV1（.mkv，像素格式 bgra 或 yuva444p）"
                     "或 ProRes 4444（.mov）。")


def alpha_notice(name: str, alpha: str) -> str:
    """A plain warning for a file whose transparency will not survive, else ''."""
    return ALPHA_LOST_NOTICE.format(name=name) if alpha == "lost" else ""


def alpha_notices(results) -> str:
    """The warnings of a batch of ingest results, one line each."""
    return "\n".join(filter(None, (alpha_notice(Path(r.source_path).name, r.alpha) for r in results)))


def _normalized_stem(value: str) -> str:
    # NFC: the same name typed and copied may differ in composed/decomposed form.
    stem = unicodedata.normalize("NFC", value).casefold().strip()
    stem = re.sub(r"[\s_-]+", "", stem)
    return stem


def discover_same_stem_xml(media_path: str | Path) -> tuple[tuple[str, ...], str]:
    """Find bounded same-directory XML matches; ambiguity never auto-binds."""
    media = Path(media_path).resolve()
    if not media.parent.is_dir():
        return (), ""
    wanted = _normalized_stem(media.stem)
    # Only candidate XML files need a path object or a filesystem query.
    with os.scandir(media.parent) as entries:
        matches = [Path(entry.path) for entry in entries
                   if entry.name.casefold().endswith(".xml") and Path(entry.name).suffix
                   and _normalized_stem(Path(entry.name).stem) == wanted and entry.is_file()]
    candidates = tuple(str(path.resolve()) for path in sorted(matches, key=lambda p: p.name.casefold()))
    return candidates, candidates[0] if len(candidates) == 1 else ""


def ingest_media(
    media_path: str | Path,
    *,
    generation: int,
    project_token: str,
    probe: Callable[[str | Path], Mapping[str, object]] = probe_media_identity,
    discover_subtitles: bool = True,
    cancelled=None, progress=None,
) -> MediaIngestResult:
    """Probe one media source for a background Page worker."""
    started = time.perf_counter()
    source = Path(media_path).resolve()
    try:
        stat = source.stat()
        if cancelled and cancelled():
            raise InterruptedError('素材准备已取消')
        if probe is probe_media_identity and (cancelled or progress):
            from .media_service import GLOBAL_MEDIA_SERVICE
            identity = GLOBAL_MEDIA_SERVICE.metadata(source, cancelled=cancelled, progress=progress).to_dict()
        else:
            identity = dict(probe(source))
        if cancelled and cancelled():
            raise InterruptedError('素材准备已取消')
        candidates, automatic = discover_same_stem_xml(source)
        subtitle_candidates, subtitle_bundle, subtitle_error = (), None, ""
        if discover_subtitles:
            from .link_manifest import discover_companions, load_bundle, local_subtitle_bundle
            try:
                companions = discover_companions(source)
                subtitle_candidates = tuple(companions["candidates"])
                subtitle_error = companions["error"]
                if companions["automatic"]:
                    chosen = Path(companions["automatic"])
                    subtitle_bundle = (load_bundle(chosen) if chosen.name.endswith(".2byte-download.json")
                                       else local_subtitle_bundle(source, chosen))
            except (OSError, ValueError, KeyError, TypeError) as exc:
                subtitle_error = str(exc)
        return MediaIngestResult(
            generation=int(generation),
            project_token=str(project_token),
            source_path=str(source),
            duration_ms=max(0, int(identity.get("duration_ms") or 0)),
            width=max(0, int(identity.get("width") or 0)),
            height=max(0, int(identity.get("height") or 0)),
            fps=max(0.0, float(identity.get("fps") or 0.0)),
            has_video=bool(identity.get("has_video")),
            has_audio=bool(identity.get("has_audio")),
            video_codec=str(identity.get("video_codec") or ""),
            audio_codec=str(identity.get("audio_codec") or ""),
            video_timebase=str(identity.get("video_timebase") or ""),
            audio_timebase=str(identity.get("audio_timebase") or ""),
            container_start_ms=float(identity.get("container_start_ms", identity.get("format_start_ms", 0.0)) or 0.0),
            source_start_ms=float(identity.get("source_start_ms", identity.get("container_start_ms", 0.0)) or 0.0),
            video_start_ms=float(identity.get("video_start_ms", 0.0) or 0.0),
            audio_start_ms=float(identity.get("audio_start_ms", 0.0) or 0.0),
            video_first_pts_ms=float(identity.get("video_first_pts_ms", 0.0) or 0.0),
            audio_first_pts_ms=float(identity.get("audio_first_pts_ms", 0.0) or 0.0),
            video_best_effort_timestamp_ms=float(identity.get("video_best_effort_timestamp_ms", 0.0) or 0.0),
            audio_best_effort_timestamp_ms=float(identity.get("audio_best_effort_timestamp_ms", 0.0) or 0.0),
            sample_timeline_origin_ms=float(identity.get("sample_timeline_origin_ms", identity.get("audio_start_ms", 0.0)) or 0.0),
            sample_rate=max(0, int(identity.get("sample_rate") or 0)),
            channels=max(0, int(identity.get("channels") or 0)),
            audio_streams=tuple(dict(row) for row in identity.get("audio_streams") or ()),
            rotation=int(identity.get("rotation") or 0),
            size=int(identity.get("size") or stat.st_size),
            mtime_ns=int(stat.st_mtime_ns),
            fingerprint=str(identity.get("fingerprint") or ""),
            xml_candidates=candidates,
            auto_xml_path=automatic,
            elapsed_ms=round((time.perf_counter() - started) * 1000, 1),
            subtitle_candidates=subtitle_candidates,
            subtitle_bundle=subtitle_bundle,
            subtitle_error=subtitle_error,
            pixel_format=str(identity.get("pixel_format") or ""),
            alpha=str(identity.get("alpha") or ""),
        )
    except Exception as exc:
        return MediaIngestResult(
            generation=int(generation),
            project_token=str(project_token),
            source_path=str(source),
            error=str(exc) or type(exc).__name__,
            elapsed_ms=round((time.perf_counter() - started) * 1000, 1),
        )


def result_matches_request(
    result: MediaIngestResult,
    generation: int,
    project_token: str,
    source_path: str | Path,
) -> bool:
    try:
        source = str(Path(source_path).resolve())
    except (OSError, ValueError):
        return False
    return (
        result.generation == int(generation)
        and result.project_token == str(project_token)
        and result.source_path == source
    )


__all__ = [
    "ALPHA_LOST_NOTICE",
    "MediaIngestResult",
    "alpha_notice",
    "alpha_notices",
    "discover_same_stem_xml",
    "ingest_media",
    "result_matches_request",
]
