"""Deterministic media-graph raster pass shared by native/Advanced exports.

Uses the preview's QPainter geometry, RGB key and blend operators at export
resolution. A lossless, range-local intermediate feeds the existing subtitle
and encoder routes. Memory is bounded by active clips, never by video length.
"""
from __future__ import annotations

import math
import subprocess
import tempfile
import threading
import time
from contextlib import contextmanager
from dataclasses import asdict, replace
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QPainter

from .processes import popen_hidden_subprocess
from .video_decode_pipe import VideoDecodePipe
from .video_compositor import apply_chroma_key, layer_geometry, _BLEND_COMPOSITION_MODES


def capture_video_graph(project) -> dict:
    from .audio_export import capture_audio_mix
    from .studio_media_pool import validate_media_graph
    from .studio_edit_sequence import sequence_of
    validate_media_graph(project)
    return dict(media_pool=[asdict(x) for x in project.media_pool],
                audio_mix=capture_audio_mix(project) if project.studio_state.get("audio_track_gain_db") else None,
                video_tracks=[asdict(x) for x in project.video_tracks],
                width=project.media.width or 1920, height=project.media.height or 1080,
                fps=next((float((a.video_metadata or {}).get("fps") or 0.) for a in project.media_pool
                          if a.canonical_source == project.media.path), 0.),
                duration_ms=max(sequence_of(project).timeline_duration_ms,
                                max((c.timeline_out_ms for t in project.video_tracks for c in t.clips), default=0)))


def requires_video_composition(graph: dict) -> bool:
    # Even a single V1 may be hidden, transformed, keyed or use another asset.
    return bool(graph.get("video_tracks"))


def paint_layer(painter: QPainter, width: int, height: int, image: QImage, clip: dict) -> None:
    effects = clip.get("effects") or {}
    chroma = effects.get("chromaKey") or {}
    if chroma.get("enabled"):
        image = apply_chroma_key(image, chroma)
    transform = clip.get("transform") or {}
    local, matrix = layer_geometry(width, height, clip, image.width(), image.height())
    painter.save()
    painter.setOpacity(max(0., min(1., float(transform.get("opacity", 1.)))))
    painter.setCompositionMode(_BLEND_COMPOSITION_MODES.get(effects.get("blendMode", "normal"),
                                                           QPainter.CompositionMode.CompositionMode_SourceOver))
    painter.setTransform(matrix)
    painter.drawImage(local, image)
    painter.restore()


def _audio_arguments(ffmpeg, job) -> list[str]:
    from .studio_render import media_has_audio
    if job.settings.audio_codec == "none":
        return ["-an"]
    if job.video_graph.get("audio_mix") is not None:
        from .audio_export import audio_mix_arguments
        return audio_mix_arguments(ffmpeg, job, job.video_graph["audio_mix"])
    if job.settings.audio_codec == "none" or not media_has_audio(ffmpeg, job.media_path):
        return ["-an"]
    slices = job.edit_segments
    if slices:
        graph = []
        labels = []
        for i, (a, b) in enumerate(slices):
            graph.append(f"[1:a]atrim=start={a:.6f}:end={b:.6f},asetpts=PTS-STARTPTS[a{i}]")
            labels.append(f"[a{i}]")
        graph.append("".join(labels) + f"concat=n={len(labels)}:v=0:a=1[audio]")
        return ["-i", job.media_path, "-filter_complex", ";".join(graph), "-map", "[audio]", "-c:a", "pcm_s16le"]
    return ["-ss", f"{job.start_seconds or 0.:.6f}", "-i", job.media_path, "-map", "1:a:0", "-c:a", "pcm_s16le"]


def compose_video(ffmpeg: Path, job, output: Path, *, cancelled=None, progress=None) -> dict:
    from .studio_render import export_progress, STAGE_PREPARE_PROJECT
    graph = job.video_graph
    width = int(job.settings.width or graph["width"])
    height = int(job.settings.height or graph["height"])
    fps = float(job.settings.fps or graph.get("fps") or 0.)
    if fps <= 0:
        from fractions import Fraction
        import json
        from .processes import run_hidden_subprocess
        probe = run_hidden_subprocess([str(ffmpeg.with_name("ffprobe.exe" if ffmpeg.suffix == ".exe" else "ffprobe")),
                                       "-v", "error", "-select_streams", "v:0", "-show_entries",
                                       "stream=avg_frame_rate", "-of", "json", job.media_path],
                                      purpose="export frame rate", capture_output=True, timeout=10, check=True)
        value = json.loads(probe.stdout)["streams"][0]["avg_frame_rate"]
        fps = float(Fraction(value)) if value != "0/0" else 30.
    start = float(job.start_seconds or 0.)
    duration = float(job.duration_seconds or max(.001, graph["duration_ms"] / 1000 - start))
    frame_count = max(1, math.ceil(duration * fps - 1e-8))
    assets = {x["asset_id"]: x for x in graph["media_pool"]}
    clips = [c for t in sorted(graph["video_tracks"], key=lambda t: (t.get("z_index", 0), t["id"]))
             if t.get("enabled", True) for c in t.get("clips", []) if c.get("enabled", True)
             and (assets[c["asset_id"]].get("video_metadata") or {}).get("has_video") is not False]
    command = [str(ffmpeg), "-hide_banner", "-loglevel", "error", "-y", "-nostdin",
               "-f", "rawvideo", "-pix_fmt", "bgra", "-s", f"{width}x{height}",
               "-r", f"{fps:.9f}", "-i", "pipe:0", *_audio_arguments(ffmpeg, job),
               "-map", "0:v:0", "-c:v", "ffv1", "-level", "3", "-threads", "2",
               "-t", f"{duration:.6f}", str(output)]
    decoders: dict[str, VideoDecodePipe] = {}
    errors = output.with_suffix(".stderr")
    done = threading.Event()
    heartbeat = [time.monotonic()]
    with errors.open("wb") as stderr:
        process = popen_hidden_subprocess(command, purpose="Studio media graph raster export",
                                          stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=stderr)
        def monitor():
            while not done.wait(.1):
                if (cancelled and cancelled()) or time.monotonic() - heartbeat[0] > 60:
                    if process.poll() is None:
                        process.kill()
                    return
        watcher = threading.Thread(target=monitor, daemon=True, name="studio-compose-watchdog")
        watcher.start()
        try:
            for index in range(frame_count):
                if cancelled and cancelled():
                    raise InterruptedError("render cancelled")
                timeline_ms = (start + index / fps) * 1000
                active = [c for c in clips if c["timeline_in_ms"] <= timeline_ms < c["timeline_out_ms"]]
                active_ids = {c["id"] for c in active}
                for key in list(decoders):
                    if key not in active_ids:
                        decoders.pop(key).close()
                image = QImage(width, height, QImage.Format.Format_ARGB32_Premultiplied)
                image.fill(Qt.GlobalColor.black)
                painter = QPainter(image)
                painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
                try:
                    for clip in active:
                        rate = float(clip.get("playback_rate") or 1.)
                        source_ms = round(clip["source_in_ms"] + (timeline_ms - clip["timeline_in_ms"]) * rate)
                        decoder = decoders.get(clip["id"])
                        if decoder is None:
                            decoder = VideoDecodePipe(ffmpeg, max_size=None, sample_fps=fps / rate)
                            decoders[clip["id"]] = decoder
                        decoder.request(assets[clip["asset_id"]]["canonical_source"], source_ms, 0, True, rate)
                        deadline = time.monotonic() + 10
                        frame = None
                        while frame is None:
                            if cancelled and cancelled():
                                raise InterruptedError("render cancelled")
                            frame = decoder.take_frame()
                            stats = decoder.snapshot()
                            if stats["eof"] or stats["failures"] >= 3 or time.monotonic() > deadline:
                                raise RuntimeError(f"视频片段 {clip['id']} 无法解码 {source_ms}ms: {stats['error'] or stats['state']}")
                            if frame is None:
                                time.sleep(.001)
                        layer = QImage(frame.pixels, frame.width, frame.height, frame.width * 4,
                                       QImage.Format.Format_ARGB32)
                        paint_layer(painter, width, height, layer, clip)
                finally:
                    painter.end()
                process.stdin.write(image.constBits())
                heartbeat[0] = time.monotonic()
                if progress and (index % max(1, round(fps)) == 0 or index == frame_count - 1):
                    progress(export_progress(STAGE_PREPARE_PROJECT,
                              message=f"合成视频轨 {index + 1}/{frame_count} 帧", percent=100 * (index + 1) / frame_count))
            process.stdin.close()
            returncode = process.wait(timeout=60)
            if returncode:
                raise RuntimeError(f"视频轨合成失败 ({returncode})")
        except BaseException as exc:
            if cancelled and cancelled():
                raise InterruptedError("render cancelled") from exc
            raise
        finally:
            done.set()
            if process.poll() is None:
                process.kill()
            process.wait(timeout=2)
            if process.stdin:
                process.stdin.close()
            watcher.join(timeout=1)
            for decoder in decoders.values():
                decoder.close()
    return {"fps": fps, "duration_seconds": duration}


@contextmanager
def prepared_video_job(ffmpeg, job, *, cancelled=None, progress=None):
    if not job.video_graph or not requires_video_composition(job.video_graph):
        yield replace(job, video_graph=None)
        return
    parent = Path(job.output_path).resolve().parent
    parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".video-composition-", dir=parent) as folder:
        output = Path(folder) / "video.mkv"
        composed = compose_video(Path(ffmpeg), job, output, cancelled=cancelled, progress=progress)
        # Original ASS/Advanced timestamps remain in project time; media now
        # starts at the range origin and must not be input-seeked a second time.
        audio = job.settings.audio_codec
        settings = replace(job.settings, fps=composed["fps"],
                           audio_codec=("opus" if job.settings.container == "webm" else "aac") if audio == "copy" else audio)
        yield replace(job, media_path=str(output), settings=settings, edit_segments=(),
                      video_graph=None, composition_resolved=True, duration_seconds=composed["duration_seconds"])
