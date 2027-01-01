"""Project snapshot -> private playback EDL. Never edits a project or probes on a tick."""

from __future__ import annotations

import json
import math
from fractions import Fraction
from pathlib import Path


def rational_rate(value):
    if not value:
        return [0, 0]
    rate = Fraction(str(value)).limit_denominator(1001)
    if not 0 < rate <= 1000 or abs(float(rate) - float(value)) >= 1e-4:
        return [0, 0]
    return [rate.numerator, rate.denominator]


def project_edl(project, plan=None):
    """Project frames follow cut_frames. Audio follows the resolved routing,
    including the linked master, independent lanes, automation and stream ordinals.
    """
    from ..timeline.caption_frame_time import project_frame_rate
    from ..timeline.studio_media_pool import asset_has_video
    from .audio_graph import capture_audio_graph
    from .native_placement import paint
    from .playback_plan import playback_plan

    plan = plan or playback_plan(project)
    fps = project_frame_rate(project) or 30
    video = []
    warnings = set()
    for track in project.video_tracks:
        if not track.enabled:
            continue
        for clip in track.clips:
            if not clip.enabled or clip.timeline_out_ms <= clip.timeline_in_ms:
                continue
            asset = plan.assets.get(clip.asset_id)
            if not asset or asset.offline or not asset_has_video(asset) or not asset.canonical_source:
                continue
            meta = asset.video_metadata or {}
            video.append(
                {
                    "path": str(asset.canonical_source),
                    "track_id": track.id,
                    "id": clip.id,
                    "asset_id": clip.asset_id,
                    "z_index": int(getattr(track, "z_index", 0)),
                    "timeline_in_ms": clip.timeline_in_ms,
                    "timeline_out_ms": clip.timeline_out_ms,
                    "source_in_ms": clip.source_in_ms,
                    "source_out_ms": clip.source_out_ms,
                    "playback_rate": float(clip.playback_rate or 1),
                    "source_fps": rational_rate(meta.get("fps")),
                    "style": paint(project, clip, meta, warnings),
                }
            )
    audio = []
    for layer in capture_audio_graph(project)["segments"]:
        # The input graph has already routed solos, mutes and split/detached
        # streams. Don't re-apply the audio-master decision at a later instant.
        if (
            layer["timeline_out_ms"] <= layer["timeline_in_ms"]
            or layer["source_out_ms"] <= layer["source_in_ms"]
        ):
            continue
        row = {
            k: layer[k]
            for k in (
                "stream_index",
                "stream_start_ms",
                "timeline_in_ms",
                "timeline_out_ms",
                "source_in_ms",
                "source_out_ms",
                "playback_rate",
                "gain_db",
                "project_gain_db",
                "audio_envelopes",
            )
        }
        row.update(path=str(layer["source_path"]), track_id=str(layer["audio_track_id"]))
        audio.append(row)
    return {
        "duration_ms": int(max(plan.duration_ms, plan.graph_duration_ms)),
        "fps": rational_rate(fps),
        "video": video,
        "audio": audio,
        "warnings": sorted(warnings),
    }


def file_edl(path):
    """Standalone monitor. An editor project uses its existing metadata instead."""
    import av

    path = str(Path(path).resolve())
    with av.open(path, timeout=2.0) as media:
        videos = media.streams.video
        sounds = media.streams.audio
        duration = math.ceil((media.duration or 0) / 1000)
        if duration <= 0:
            duration = max(
                (
                    math.ceil(s.duration * s.time_base * 1000)
                    for s in media.streams
                    if s.duration and s.time_base
                ),
                default=0,
            )
        if not duration:
            raise ValueError("无法确定预览素材时长。")
        fps = rational_rate(videos[0].average_rate if videos else 30)
        line = {
            "path": path,
            "timeline_in_ms": 0,
            "timeline_out_ms": duration,
            "source_in_ms": 0,
            "source_out_ms": duration,
        }
        video = [dict(line, source_fps=fps)] if videos else []
        audio = []
        if sounds:
            source = sounds[0]
            start_ms = (
                float((source.start_time or 0) * source.time_base) * 1000 - (media.start_time or 0) / 1000
            )
            audio = [dict(line, track_id="A1", stream_start_ms=max(0.0, start_ms))]
        return {"duration_ms": duration, "fps": fps if fps[0] else [30, 1], "video": video, "audio": audio}


def encode(plan):
    return json.dumps(plan, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
