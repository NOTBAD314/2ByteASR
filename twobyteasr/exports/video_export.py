"""Deterministic media-graph raster pass shared by native/Advanced exports.

Uses the preview's QPainter geometry, RGB key and blend operators at export
resolution. A lossless, range-local intermediate feeds the existing subtitle
and encoder routes. Memory is bounded by active clips, never by video length.
"""
from __future__ import annotations

import os
import queue
import subprocess
import tempfile
import threading
import time
from contextlib import contextmanager, ExitStack
from dataclasses import asdict, replace
from pathlib import Path
from fractions import Fraction
import json
import logging
import uuid

from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QPainter

from ..system.processes import popen_hidden_subprocess
from . import cut_frames
from .export_media import SequentialExportDecoder, probe_media, identity_video_graph
from .export_filtergraph import _default_geometry
from .command_budget import fitted_command
from ..timeline.clip_time_mapper import project_to_source_exact
from ..playback import adjustment_transform, blend_modes, layer_crop, space_composer
from .export_scratch import diagnostic_path, temporary_artifact
from ..playback.video_compositor import apply_chroma_key, layer_geometry, _BLEND_COMPOSITION_MODES

_END_OF_FRAMES = object()


def capture_video_graph(project) -> dict:
    from .audio_export import capture_audio_mix
    from ..timeline.studio_media_pool import validate_media_graph
    from ..timeline.studio_edit_sequence import timeline_duration_ms
    validate_media_graph(project)
    from ..playback.playback_plan import project_fps
    from ..projects.studio_project import film_size
    used_video = {c.asset_id for t in project.video_tracks for c in t.clips}
    reference = next((a for a in project.media_pool if a.canonical_source == project.media.path), None)
    reference = reference or next((a for a in project.media_pool if a.asset_id in used_video), None)
    width, height = film_size(reference.video_metadata if reference else None)
    return dict(media_pool=[asdict(x) for x in project.media_pool],
                audio_mix=capture_audio_mix(project),
                clip_transitions=__import__("copy").deepcopy(project.studio_state.get("clip_transitions", [])),
                **_canvas_background(project),
                **_chapter_bar(project),
                video_tracks=export_tracks([asdict(x) for x in project.video_tracks], project.media_pool),
                audio_tracks=[asdict(x) for x in project.audio_tracks],
                width=project.media.width or width or 1920,
                height=project.media.height or height or 1080,
                fps=project_fps(project),
                duration_ms=timeline_duration_ms(project))


def export_tracks(tracks: list, media_pool) -> list:
    """The tracks as every export route reads them: parents solved, and nothing that paints nothing."""
    from ..timeline.camera3d import stamped_tracks
    from ..timeline.clip_matte import marked_tracks
    from ..timeline.parenting import freeze_tracks
    tracks = _without_control_layers(_without_idle_looks(_without_unused_masks(marked_tracks(
        stamped_tracks(freeze_tracks(tracks, media_pool)), media_pool))))
    from ..timeline import content_paint
    assets = None
    for track in tracks:
        for clip in track.get("clips", ()):
            if content_paint.has_paint(clip.get("effects")):
                from ..playback.paint_sources import bound_effects
                if assets is None:
                    assets = {(a.get("asset_id") if isinstance(a, dict) else a.asset_id): a for a in media_pool}
                clip["effects"] = bound_effects(clip["effects"], assets)
    return tracks


def _without_idle_looks(tracks: list) -> list:
    """A look that is switched off or at strength 0 keeps its settings in the project, not in the export."""
    from ..playback.color_grading_engine import LOOKS, has_look
    for track in tracks:
        for clip in track.get('clips') or ():
            # Pitch lives on the frozen audio segments. It paints no pixels.
            (clip.get('effects') or {}).pop('playbackPitchV1', None)
            if LOOKS in (clip.get('effects') or {}) and not has_look(clip['effects']):
                del clip['effects'][LOOKS]
    return tracks


def _without_unused_masks(tracks: list) -> list:
    """Drop object masks that have no use yet (use 'none', 2026-12-04): a selection the user has
    only drawn or tracked changes no pixel, so no export path has to know about it. The look on
    the clip may work on that very object; then it stays."""
    from ..playback.looks_engine import uses_masks
    for track in tracks:
        for clip in track.get('clips') or ():
            effects = clip.get('effects') or {}
            rows = effects.get('object_masks')
            if rows and any(row.get('use') == 'none' for row in rows) and not uses_masks(effects.get('looksV1')):
                kept = [row for row in rows if row.get('use') != 'none' or row.get('id') == effects.get('dual_view',{}).get('mask')]
                if kept:
                    effects['object_masks'] = kept
                else:
                    del effects['object_masks']
    return tracks


def _without_control_layers(tracks: list) -> list:
    """Control layers (nulls) paint nothing, so no export path has to know about them."""
    for track in tracks:
        if any(adjustment_transform.is_control(clip.get('effects')) for clip in track.get('clips') or ()):
            track['clips'] = [clip for clip in track['clips'] if not adjustment_transform.is_control(clip.get('effects'))]
    return tracks


def _canvas_background(project) -> dict:
    """The project's 画布背景 as a graph entry; nothing at all for the plain black canvas."""
    from ..playback.canvas_background import KEY, of_project, shows
    setting = of_project(project)
    return {KEY: setting} if shows(setting) else {}


def _chapter_bar(project) -> dict:
    """The project's 章节进度条 as a graph entry; nothing at all when it is off or has no chapters."""
    from ..playback.chapter_progress_bar import KEY, of_project, shows
    setting = of_project(project)
    return {KEY: setting} if shows(setting) else {}


def requires_video_composition(graph: dict) -> bool:
    # Even a single V1 may be hidden, transformed, keyed or use another asset.
    return bool(graph.get("video_tracks") or graph.get('audio_mix'))


def _redacted_read(result, clip: dict, asset: dict, source_ms: float):
    """Draw the clip's redaction boxes into a decoded BGRA frame (2026-11-30)."""
    from ..media.redaction import active_redactions, apply_redactions_array
    boxes = active_redactions(clip.get("effects"))
    if not boxes:
        return result
    import numpy as np
    (fw, fh, pixels), receipt = result
    array = np.frombuffer(pixels, dtype=np.uint8).reshape(fh, fw, 4).copy()
    metadata = asset.get("video_metadata") or {}
    if apply_redactions_array(array, source_ms, boxes, int(metadata.get("width") or fw),
                              int(metadata.get("height") or fh), channel_order="BGRA"):
        return (fw, fh, array.tobytes()), receipt
    return result


def paint_layer(painter: QPainter, width: int, height: int, image: QImage, clip: dict, fx: dict | None = None,
                under=None, space=None, source_ms=None, mattes=None, as_matte=False) -> None:
    """Paint one clip's frame. ``under`` (``canvas_background.Backdrop.frame()``) lays the project's
    画布背景 first, once per output frame, using this -- the lowest -- layer's picture.

    ``space`` (``space_composer.Frame``): the frame holds 3D layers, so this layer is handed to it
    in its place in the stack instead of being painted here.

    ``mattes`` (``matte_paint.MatteFrame``): the frame holds a layer cut by another; ``as_matte``: this
    pass draws the layer as a matte only."""
    if under is not None:
        under.lay(painter, width, height, image)
        if space is not None:
            space.backdrop_painted()
    effects = clip.get("effects") or {}
    chroma = effects.get("chromaKey") or {}
    if chroma.get("enabled"):
        image = apply_chroma_key(image, chroma)
    if not adjustment_transform.is_adjustment(effects):
        image = layer_crop.picture(image, clip, source_ms)
    transform = clip.get("transform") or {}
    # ``picture_size``: what the layer is placed by when its picture was drawn smaller (a puppet).
    local, matrix = layer_geometry(width, height, clip, *(clip.get('picture_size') or (image.width(), image.height())))
    if clip.get('vector_view') is not None:
        from ..playback.content_layer import drawing_box
        local = drawing_box(local, clip['vector_view'])
    mode = _BLEND_COMPOSITION_MODES.get(effects.get("blendMode", "normal"),
                                        QPainter.CompositionMode.CompositionMode_SourceOver)
    if mattes is not None and mattes.paint(painter, clip, as_matte, image, local, matrix, mode=mode, fx=fx, source_ms=source_ms,
                                           opacity=float(transform.get("opacity", 1.)), stamp=source_ms, space=space):
        return
    if space is not None:
        space.add(clip, image, local, matrix, opacity=float(transform.get("opacity", 1.)), mode=mode, fx=fx,
                  source_ms=source_ms, stamp=source_ms)
        return
    if fx:
        # A transition look on this frame: the preview's painter, export size.
        from ..playback.transition_looks import paint_with_effects
        paint_with_effects(painter, (width, height), image, local, matrix, fx,
                           opacity=float(transform.get("opacity", 1.)), mode=mode)
        return
    painter.save()
    painter.setOpacity(max(0., min(1., float(transform.get("opacity", 1.)))))
    painter.setTransform(matrix)
    blend_modes.draw(painter, local, image, mode)      # the modes Qt has not got too (2026-12-10)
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
    # The raster output is frame-bounded, while source audio keeps the
    # requested time range. Do not extend or stretch it to the video frame end.
    requested_duration = float(job.duration_seconds or max(.001,
        job.video_graph["duration_ms"] / 1000 - float(job.start_seconds or 0.)))
    slices = job.edit_segments
    if slices:
        graph = []
        labels = []
        for i, (a, b) in enumerate(slices):
            graph.append(f"[1:a]atrim=start={a:.6f}:end={b:.6f},asetpts=PTS-STARTPTS[a{i}]")
            labels.append(f"[a{i}]")
        graph.append("".join(labels) + f"concat=n={len(labels)}:v=0:a=1[joined]")
        graph.append(f"[joined]atrim=duration={requested_duration:.6f}[audio]")
        return ["-i", job.media_path, "-filter_complex", ";".join(graph), "-map", "[audio]", "-c:a", "pcm_s16le"]
    return ["-ss", f"{job.start_seconds or 0.:.6f}", "-t", f"{requested_duration:.6f}",
            "-i", job.media_path, "-map", "1:a:0", "-c:a", "pcm_s16le"]


def _video_frame_clock(ffmpeg: Path, job):
    """One output sampling clock for preflight and the actual raster pass."""
    graph = job.video_graph
    fps = float(job.settings.fps or graph.get("fps") or 0.)
    from ..media.animated_gif import is_frame_image
    if not job.settings.fps and is_frame_image(job.media_path):
        from ..media.animated_gif import prepare_gif, sampling_fps
        _, metadata = prepare_gif(job.media_path)
        fps = sampling_fps(metadata)
    if fps <= 0:
        from ..system.processes import run_hidden_subprocess
        probe = run_hidden_subprocess([str(ffmpeg.with_name("ffprobe.exe" if ffmpeg.suffix == ".exe" else "ffprobe")),
                                       "-v", "error", "-select_streams", "v:0", "-show_entries",
                                       "stream=avg_frame_rate", "-of", "json", job.media_path],
                                      purpose="export frame rate", capture_output=True, timeout=10, check=True)
        value = json.loads(probe.stdout)["streams"][0]["avg_frame_rate"]
        fps = float(Fraction(value)) if value != "0/0" else 30.
    start = float(job.start_seconds or 0.)
    duration = float(job.duration_seconds or max(.001, graph["duration_ms"] / 1000 - start))
    return fps, start, duration, cut_frames.frame_count(duration, Fraction(str(fps)))


def _painted_fit(clip, width, height):
    """Conversion box for a layer that is painted smaller than its source.

    Decoding stays exact; only the BGRA conversion targets the size QPainter
    will draw (like the preview's follower decode). Converting and keying a
    1080p source painted at 35% cost about three times the painted size.
    Clips with transition looks keep full resolution (zoom/push move pixels).
    """
    if clip.get('envelopes'):
        return None, None
    transform = {'fit_mode': 'contain', 'scale_x': 1., 'scale_y': 1., **(clip.get('transform') or {})}
    sx, sy = abs(float(transform['scale_x'])), abs(float(transform['scale_y']))
    mode = str(transform['fit_mode'] or 'contain')
    crop = layer_crop.of(clip.get('effects'))

    def fit(display_width, display_height):
        if mode == 'stretch':
            k = max(width*sx/display_width, height*sy/display_height)
        else:
            pick = max if mode == 'cover' else min
            k = pick(width/display_width, height/display_height)*max(sx, sy)
        k *= layer_crop.magnification(clip.get('effects'), width, height, display_width, display_height)
        if k >= .9:
            return (display_width*16, display_height*16)
        return (display_width*k+1, display_height*k+1)
    return fit, (width, height, mode, round(sx, 6), round(sy, 6), crop if crop and crop.zoom else None)


def _composition_plan(ffmpeg, job, *, cancelled=None, indexes=None):
    graph = job.video_graph
    width = int(job.settings.width or graph["width"])
    height = int(job.settings.height or graph["height"])
    fps, start, duration, frame_count = _video_frame_clock(ffmpeg, job)
    assets = {x["asset_id"]: x for x in graph["media_pool"]}
    clips = [dict(c,track_id=t["id"]) for t in sorted(graph["video_tracks"], key=lambda t: (t.get("z_index", 0), t["id"]))
             if t.get("enabled", True) for c in t.get("clips", []) if c.get("enabled", True)
             and (assets[c["asset_id"]].get("video_metadata") or {}).get("has_video") is not False]
    from ..timeline.studio_transitions import transition_windows
    windows = transition_windows(graph, "video")
    clips = [dict(c, **{k:v for k,v in windows.get((c["track_id"],c["id"]),windows.get(c["id"], {})).items() if k != "id"}) for c in clips]
    if indexes is None:
        used = {c['asset_id'] for c in clips}
        from .mp4_source_ranges import truncation_check
        missing = truncation_check(graph, job)
        indexes = {str(Path(a['canonical_source']).resolve()): probe_media(ffmpeg,a['canonical_source'],cancelled=cancelled,truncation_check=missing) for a in graph['media_pool'] if a['asset_id'] in used}
    output_duration = float(Fraction(frame_count) / Fraction(str(fps)))
    frame_clock = dict(fps=fps, frame_count=frame_count,
        requested_start_seconds=start, requested_duration_seconds=duration,
        duration_seconds=output_duration,
        frame_range=[0, frame_count],
        first_sample_pts=str(Fraction(str(start))),
        last_sample_pts=str(Fraction(str(start)) + Fraction(frame_count - 1) / Fraction(str(fps))),
        output_end_pts=str(Fraction(frame_count) / Fraction(str(fps))),
        audio_range_policy="original requested range; no stretch or extension")
    return dict(width=width, height=height, fps=fps, start=start, frame_count=frame_count,
                clips=clips, assets=assets, indexes=indexes, frame_clock=frame_clock)


def _compose_frames(job, plan, sink, *, cancelled=None, progress=None, preview=True, heartbeat=None):
    """Decode, paint and hand every output frame to ``sink`` (bytes writer).

    Three canvases rotate between painting and a writer thread, so decode and
    paint of frame N+1 overlap the write (and the encoder) of frame N.
    Returns timing counters; writes the decode receipts and frame clock.
    """
    from .studio_render import export_progress, STAGE_COMPOSE_VIDEO
    from ..timeline.studio_transitions import transition_effect, transition_fx_active
    plan = cut_frames.painted_by_cut(plan, job.video_graph)
    width, height, fps, start, clocks = plan['width'], plan['height'], plan['fps'], plan['start'], plan['cut_clocks']
    frame_count, clips, assets, indexes = plan['frame_count'], plan['clips'], plan['assets'], plan['indexes']
    heartbeat = heartbeat if heartbeat is not None else [time.monotonic()]
    fits = {clip['id']: _painted_fit(clip, width, height) for clip in clips}
    from ..playback.canvas_background import for_graph
    backdrop = for_graph(job.video_graph)        # None: the canvas stays black, as before
    from ..playback import chapter_progress_bar
    chapters = chapter_progress_bar.for_graph(job.video_graph)
    decoders = {}
    job_id = uuid.uuid4().hex
    clock_file = diagnostic_path(job, '.composition-frame-clock.json')
    clock_file.write_text(json.dumps(dict(plan['frame_clock'], status='planned', written_frames=0),
        ensure_ascii=False, indent=2), encoding='utf8')
    receipt_file = diagnostic_path(job, '.decode-requests.jsonl')
    receipts = receipt_file.open('w',encoding='utf-8') if os.environ.get('TWOBYTEASR_EXPORT_DECODE_TRACE') == '1' else None
    preview_at = 0.
    canvases = queue.Queue()
    for _ in range(3):
        canvases.put(QImage(width, height, QImage.Format.Format_ARGB32_Premultiplied))
    written = queue.Queue(maxsize=2)
    writer_failure = []
    timings = dict(canvas_and_paint_seconds=0., decoder_read_seconds=0., pipe_write_seconds=0.,
                   producer_wait_seconds=0., receipt_json_seconds=0., raw_video_bytes=0, canvas_allocations=3)
    started = time.perf_counter()

    def write_frames():
        while True:
            frame = written.get()
            if frame is _END_OF_FRAMES:
                return
            try:
                if not writer_failure:
                    write_started = time.perf_counter()
                    sink(frame.constBits())
                    timings['pipe_write_seconds'] += time.perf_counter()-write_started
                    heartbeat[0] = time.monotonic()
            except BaseException as exc:
                writer_failure.append(exc)
            finally:
                canvases.put(frame)

    def handoff(target, item):
        """Blocking put/get that still notices a dead writer or a cancel."""
        while True:
            if writer_failure:
                raise writer_failure[0]
            if cancelled and cancelled():
                raise InterruptedError("render cancelled")
            try:
                return target(item) if item is not None else target()
            except (queue.Empty, queue.Full):
                continue

    writer = threading.Thread(target=write_frames, daemon=True, name="studio-compose-writer")
    index = None
    from concurrent.futures import ThreadPoolExecutor
    # Each clip owns its decoder; PyAV releases the GIL while decoding and
    # converting. Stacked layers decode together, and frame N+1 decodes while
    # frame N is painted. A decoder never has more than one request in flight.
    decode_pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix='studio-compose-decode')

    def frame_time(i):
        timeline_seconds = Fraction(str(start)) + Fraction(i) / Fraction(str(fps))
        timeline_ms = timeline_seconds * 1000
        return timeline_seconds, timeline_ms, [c for c in clips if c["timeline_in_ms"] <= timeline_ms < c["timeline_out_ms"]]

    def request(i):
        """Start the decode of frame ``i`` (decoders are opened here, in order)."""
        timeline_seconds, _, active = frame_time(i)
        for clip in active:
            if clip["id"] not in decoders:
                path = str(Path(assets[clip['asset_id']]['canonical_source']).resolve())
                decoders[clip["id"]] = SequentialExportDecoder(indexes[path], cancelled=cancelled)
        def read(clip):
            source_seconds = project_to_source_exact(clip, timeline_seconds)
            fit, fit_key = fits[clip['id']]
            result = decoders[clip["id"]].read(clocks[clip['track_id'],clip['id']].stamp(i),context=dict(export_job_id=job_id,
                clip_id=clip['id'],timeline_frame_index=i,timeline_pts=str(timeline_seconds),
                clip_local_pts=str(timeline_seconds-Fraction(clip['timeline_in_ms'],1000)),
                clip_in=clip['source_in_ms'],clip_out=clip['source_out_ms']), fit=fit, fit_key=fit_key)
            return _redacted_read(result, clip, assets[clip['asset_id']], float(source_seconds) * 1000)
        return [decode_pool.submit(read, clip) for clip in active]

    pending = None
    from .effect_frames import drawn_flat
    fallback_count = 0
    composer = space_composer.Composer('export')
    writer.start()          # from here on somebody ends it
    try:
        pending = request(0) if frame_count else []
        for index in range(frame_count):
            if cancelled and cancelled():
                raise InterruptedError("render cancelled")
            timeline_seconds, timeline_ms, active = frame_time(index)
            decode_started = time.perf_counter()
            reads = [future.result() for future in pending]
            pending = []
            frame_decode = time.perf_counter()-decode_started
            upcoming = frame_time(index+1)[2] if index+1 < frame_count else []
            keep = {c["id"] for c in active} | {c["id"] for c in upcoming}
            for key in list(decoders):
                if key not in keep:
                    decoders.pop(key).close()
            if index+1 < frame_count:
                # Decoded bytes are immutable; frame N's stay valid while N+1 decodes.
                pending = request(index+1)
            wait_started = time.perf_counter()
            image = handoff(lambda: canvases.get(timeout=.1), None)
            timings['producer_wait_seconds'] += time.perf_counter()-wait_started
            frame_started = time.perf_counter()
            frame_json = 0.
            first_opaque = False
            # A frame with a 3D layer is drawn by the shared composer (flat frames: exactly as before).
            space = (composer.frame(width, height, opaque=True, project_ms=timeline_ms)
                     if space_composer.wants(active) else None)
            if active:
                clip, ((fw, fh, pixels), receipt) = active[0], reads[0]
                fx = transition_effect(clip.get("envelopes",[]),timeline_ms)
                effects = clip.get('effects') or {}
                # An untransformed opaque bottom layer at output size is the
                # canvas itself: copy it in instead of a black fill plus a blit.
                first_opaque = (space is None and receipt["source_opaque"] and (fw, fh) == (width, height) and _default_geometry(clip)
                                and not transition_fx_active(fx) and fx['opacity'] >= 1.
                                and effects.get('blendMode', 'normal') == 'normal'
                                and not (effects.get('chromaKey') or {}).get('enabled'))
            if first_opaque:
                memoryview(image.bits())[:] = memoryview(pixels).cast('B')
            else:
                image.fill(Qt.GlobalColor.black)
            painter = QPainter(image)
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            under = backdrop.frame() if backdrop is not None and not first_opaque else None
            try:
                for layer_index, (clip, ((fw,fh,pixels), receipt)) in enumerate(zip(active, reads)):
                    if receipts is not None:
                        json_started = time.perf_counter()
                        receipts.write(json.dumps(receipt)+'\n')
                        frame_json += time.perf_counter()-json_started
                    if layer_index == 0 and first_opaque:
                        continue
                    layer = QImage(pixels, fw, fh, fw * 4,
                                   QImage.Format.Format_ARGB32)
                    sampled = dict(clip, transform=dict(clip.get("transform") or {}))
                    fx = transition_effect(clip.get("envelopes",[]),timeline_ms)
                    sampled["transform"]["opacity"] = float(sampled["transform"].get("opacity",1.)) * fx["opacity"]
                    paint_layer(painter, width, height, layer, sampled, fx if transition_fx_active(fx) else None,
                                under=under, space=space,
                                source_ms=float(project_to_source_exact(clip, timeline_seconds)*1000) if space is not None or (clip.get("effects") or {}).get("dual_view") else None)
            finally:
                painter.end()
            if space is not None:
                fallback_count += int(drawn_flat(space.finish(image)))
            if chapters is not None:
                chapter_progress_bar.paint_on(image, chapters, float(timeline_ms - plan['late']*1000))
            timings['decoder_read_seconds'] += frame_decode
            timings['receipt_json_seconds'] += frame_json
            timings['canvas_and_paint_seconds'] += time.perf_counter()-frame_started-frame_json
            timings['raw_video_bytes'] += width*height*4
            now = time.monotonic()
            if preview and job.preview_callback and now - preview_at >= .5:
                preview_at = now
                job.preview_callback(image.scaled(640, 360, Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation), float(timeline_ms), '视频轨合成 · 字幕尚未烧录')
            handoff(lambda frame: written.put(frame, timeout=.1), image)
            if progress and (index % max(1, round(fps)) == 0 or index == frame_count - 1):
                progress(export_progress(STAGE_COMPOSE_VIDEO,
                          message=f"合成视频轨 {index + 1}/{frame_count} 帧", percent=100 * (index + 1) / frame_count,
                          frame=str(index+1), total_frames=frame_count, out_time_us=round(float(timeline_seconds-start)*1000000)))
        handoff(lambda end: written.put(end, timeout=.1), _END_OF_FRAMES)
        writer.join()
        if writer_failure:
            raise writer_failure[0]
        job.completion_metadata["picture_fallback_frames"] = fallback_count
        clock_file.write_text(json.dumps(dict(plan['frame_clock'], status='raster_written',
            written_frames=frame_count), ensure_ascii=False, indent=2), encoding='utf8')
    except BaseException as exc:
        if not isinstance(exc, InterruptedError) and not (cancelled and cancelled()):
            details = dict(getattr(exc, 'receipt', {}), export_job_id=job_id,
                timeline_frame_index=index, log_path=str(receipt_file))
            if receipts is None:
                receipts = receipt_file.open('w', encoding='utf-8')
            receipts.write(json.dumps(dict(error=details),ensure_ascii=False)+'\n')
            exc.compose_details = details
        raise
    finally:
        # A failed sink fails any blocked write; then end the writer.
        while writer.is_alive():
            try:
                written.put_nowait(_END_OF_FRAMES)
                break
            except queue.Full:
                try:
                    canvases.put(written.get_nowait())
                except queue.Empty:
                    pass
        writer.join(timeout=5)
        for future in pending or ():
            future.cancel()
        decode_pool.shutdown(wait=True)
        for decoder in decoders.values():
            decoder.close()
        if receipts is not None:
            receipts.close()
    timings.update(wall_seconds=time.perf_counter()-started,
                   decoder_read_seconds_note='wait for frames decoded ahead, not decode CPU')
    return timings


def compose_video(ffmpeg: Path, job, output: Path, *, cancelled=None, progress=None, indexes=None) -> dict:
    """Raster pass into a lossless FFV1 intermediate (advanced/static caption routes)."""
    plan = _composition_plan(ffmpeg, job, cancelled=cancelled, indexes=indexes)
    width, height, fps, frame_count = plan['width'], plan['height'], plan['fps'], plan['frame_count']
    # FFV1 level 3 threads only across slices. Two threads held 1080p to about
    # 60 fps, so the lossless intermediate alone capped the pass at real time.
    encoder_threads = max(2, min(8, (os.cpu_count() or 4) - 1))
    from .effect_stream import _source_color
    from .native_frame_windows import painter_yuv
    color_job = replace(job, export_context=dict(job.export_context or {}, _roughcut_color=_source_color(plan)))
    layers = None if job.settings.audio_codec == 'none' else (job.video_graph or {}).get('audio_mix')
    with fitted_command(ffmpeg, job, lambda audio: [str(ffmpeg), "-hide_banner", "-loglevel", "error", "-y", "-nostdin",
               "-f", "rawvideo", "-pix_fmt", "bgra", "-s", f"{width}x{height}",
               "-r", f"{fps:.9f}", "-i", "pipe:0", *_audio_arguments(ffmpeg, _with_layers(job, audio)),
               "-map", "0:v:0", "-vf", painter_yuv(color_job) + "format=yuv444p", "-c:v", "ffv1", "-level", "3", "-slices", "12",
               "-threads", str(encoder_threads),
               "-frames:v", str(frame_count), str(output)], layers, strict=False,
               cancelled=cancelled, progress=progress) as command:
        return _compose_to(command, job, plan, output, cancelled=cancelled, progress=progress)


def _with_layers(job, layers):
    if layers is None or layers is job.video_graph.get('audio_mix'):
        return job
    return replace(job, video_graph=dict(job.video_graph, audio_mix=layers))


def _compose_to(command, job, plan, output, *, cancelled=None, progress=None):
    frame_count = plan['frame_count']
    errors = output.with_suffix(".stderr")
    done = threading.Event()
    heartbeat = [time.monotonic()]
    clock_file = diagnostic_path(job, '.composition-frame-clock.json')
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
            timings = _compose_frames(job, plan, process.stdin.write, cancelled=cancelled,
                                      progress=progress, heartbeat=heartbeat)
            process.stdin.close()
            returncode = process.wait(timeout=60)
            if returncode:
                raise RuntimeError(f"视频轨合成失败 ({returncode})")
            clock_file.write_text(json.dumps(dict(plan['frame_clock'], status='raster_encoded',
                written_frames=frame_count, encoder_exit_code=returncode),
                ensure_ascii=False, indent=2), encoding='utf8')
        except BaseException as exc:
            if cancelled and cancelled():
                raise InterruptedError("render cancelled") from exc
            details = dict(getattr(exc, 'compose_details', None) or getattr(exc, 'receipt', {}),
                stderr_tail=errors.read_text(encoding='utf8',errors='replace')[-3000:],
                encoder_exit_code=process.poll())
            diagnostic_path(job, '.diagnostic.json').write_text(json.dumps(details,ensure_ascii=False,indent=2),encoding='utf8')
            raise
        finally:
            done.set()
            if process.poll() is None:
                process.kill()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:       # what stopped the export is the news, not this
                logging.getLogger(__name__).warning('合成用的 FFmpeg 结束后还没有退出')
            if process.stdin:
                try:
                    process.stdin.close()
                except OSError:
                    pass
            watcher.join(timeout=1)
    timings.update(temporary_ffv1_bytes=output.stat().st_size, route='ffv1_intermediate',
        includes='sequential producer counters; pipe waits overlap the FFV1 child encoder')
    from .export_run_log import note_export
    note_export('video_composition_timings', timings)
    return plan['frame_clock']


# Composed frames for a final encode that reads raw video from its stdin. The
# job only carries this token: export_context is serialized into run logs.
_STREAMS = {}


def composed_stream_feeder(job):
    """The stdin writer for a job prepared with ``stream=True``, else None."""
    if job.export_context.get('_matte_feeder'):
        return job.export_context['_matte_feeder']
    token = (job.export_context.get('effect_stream') or job.export_context.get('raw_video_input')
             or job.export_context.get('cuda_effects_stream') or {}).get('token')
    return _STREAMS.get(token) if token else None


def _render_audio_track(ffmpeg, job, target, *, cancelled=None, progress=None, prepared_args=None):
    """The raster job's audio (mix, slices or source range) as PCM, or None."""
    from ..rendering.advanced_renderer import _run_streaming_process
    from .export_failure import ffmpeg_failure
    from .studio_render import export_progress, STAGE_PREPARE_PROJECT
    if cancelled and cancelled():
        raise InterruptedError("render cancelled")
    original_layers = job.video_graph.get('audio_mix')
    if prepared_args is None:
        prepared_args = _audio_arguments(ffmpeg, job)
    if prepared_args == ['-an']:
        return None
    duration = float(job.duration_seconds or job.video_graph['duration_ms'] / 1000 - float(job.start_seconds or 0))
    from .export_progress import rising
    batches, progress = rising(progress, 60, 85), rising(progress, 85, 100)

    def report(line):
        key, _, value = line.strip().partition('=')
        if progress and key == 'out_time_us' and value.isdigit():
            progress(export_progress(STAGE_PREPARE_PROJECT, stage_label='混合音轨', message='正在混合音轨…',
                                     percent=100 * min(1., int(value) / 1e6 / max(.001, duration))))

    # _audio_arguments addresses its inputs from index 1 (index 0 is video).
    def build(audio):
        args = prepared_args if audio is original_layers else _audio_arguments(ffmpeg, _with_layers(job, audio))
        return [str(ffmpeg), '-hide_banner', '-loglevel', 'error', '-y', '-nostdin', '-progress', 'pipe:1',
                '-nostats', '-f', 'lavfi', '-i', 'anullsrc=r=48000:cl=stereo', *args, str(target)]

    with fitted_command(ffmpeg, job, build, original_layers, strict=False,
                        cancelled=cancelled, progress=batches) as command:
        code, log = _run_streaming_process(command, on_line=report, cancelled=cancelled, purpose='Studio raster export audio')
    if cancelled and cancelled():
        raise InterruptedError("render cancelled")
    if code:
        raise ffmpeg_failure(code, log, encoder='pcm_s16le')
    return target


def _source_identities(sources):
    from .parallel_video_export import SourceChanged
    from ..system.cache_identity import file_revision
    result = {}
    try:
        for path in sources:
            # Existing raster feeders pin four stat fields. Fresh jobs
            # use the filesystem change clock as well (or the full digest).
            if isinstance(sources, dict) and isinstance(sources[path], tuple):
                st = Path(path).stat()
                result[path] = (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns)
            else:
                result[path] = file_revision(path)
    except OSError as exc:
        raise SourceChanged('导出时无法读取原素材，已停止发布') from exc
    return result


def _raster_sources(job):
    from .render_inputs import render_inputs
    active = render_inputs(job.video_graph, job)
    return _source_identities(active.picture | active.audio)


def _check_source_identities(original):
    if original and _source_identities(original) != original:
        from .parallel_video_export import SourceChanged
        raise SourceChanged('导出期间录像或音轨已改变，已停止发布')


def check_raster_sources(feed):
    _check_source_identities(getattr(feed, 'sources', None))


def _prepare_pcm(ffmpeg, job, target, resources, feed, *, cancelled, progress):
    """Mix once while the detached static renderer prepares its caption pictures.

    The future belongs to this private feeder, never to a saved queue entry.
    Its pool is joined before the outer composition folder can be removed.
    """
    from .export_run_log import note_export
    from .gpu_caption_layers import enabled
    settings = job.settings
    if not hasattr(feed, 'sources'):
        feed.sources = _raster_sources(job)
    check_raster_sources(feed)
    overlap = (job.export_context.get('advanced_display') and enabled(job)
               and not job.export_context.get('damage_recovery')
               and settings.encoder == 'h264_nvenc' and settings.audio_codec in ('copy', 'aac')
               and settings.container in ('mp4', 'mov') and job.video_graph.get('audio_mix'))
    started = time.perf_counter()
    if not overlap:
        audio = _render_audio_track(ffmpeg, job, target, cancelled=cancelled, progress=progress)
        check_raster_sources(feed)
        note_export('raster_pcm', dict(seconds=time.perf_counter()-started, present=bool(audio), overlap=False))
        return audio
    if cancelled and cancelled():
        raise InterruptedError('render cancelled')
    prepared_args = _audio_arguments(ffmpeg, job)
    check_raster_sources(feed)
    if prepared_args == ['-an']:
        return None
    from concurrent.futures import ThreadPoolExecutor
    from contextvars import copy_context
    stop = threading.Event()
    pool = resources.enter_context(ThreadPoolExecutor(max_workers=1, thread_name_prefix='raster-pcm'))
    resources.callback(stop.set)

    def mix():
        # Foreground progress belongs to the renderer. Background FFmpeg
        # subprocess receipts and cancellation stay with the original job.
        check_raster_sources(feed)
        result = _render_audio_track(ffmpeg, job, target, prepared_args=prepared_args,
                                     cancelled=lambda: stop.is_set() or (cancelled and cancelled()))
        check_raster_sources(feed)
        note_export('raster_pcm', dict(seconds=time.perf_counter()-started, present=True, overlap=True))
        return result

    feed.pcm = pool.submit(copy_context().run, mix)
    if progress:
        progress({'notice':'正在同时准备混音和字幕画面。'})
    return target


def wait_for_pcm(job, *, cancelled=None):
    """A failed or cancelled mix must never be used as a partial audio source."""
    feed = composed_stream_feeder(job)
    future = getattr(feed, 'pcm', None)
    if future is not None:
        if cancelled is not None:
            # The PCM producer belongs to the enclosing composition. A failed
            # lane must not keep the audio consumer waiting for a whole mix.
            from concurrent.futures import wait
            while not future.done():
                if cancelled():
                    raise InterruptedError('已停止等待混音')
                wait([future], timeout=.05)
        future.result()
    check_raster_sources(feed)


def _stream_feeder(ffmpeg, job, plan, *, cancelled=None):
    from .export_run_log import current_export_log
    logger = current_export_log()
    def feed(stdin):
        timings = _compose_frames(job, plan, stdin.write, cancelled=cancelled, preview=False)
        timings.update(route='streamed_final_encode', intermediate_video=False,
                       includes='frames written straight into the final encoder')
        if logger is not None:
            logger.note('video_composition_timings', timings)
        from . import export_bottleneck
        export_bottleneck.record(job, export_bottleneck.of_painter(timings), logger.note if logger is not None else None)
    # The active feeder owns the immutable preflight. Keep large packet
    # indexes out of the serialized job and expire them with the stream.
    feed.raster_plan = (job.video_graph, plan)
    return feed


def composed_input_args(job, overlays):
    """Keep overlay indices stable by placing an optional PCM source last."""
    raw = (job.export_context or {}).get('raw_video_input')
    if raw is None:
        from .studio_render import video_input_acceleration
        return [*video_input_acceleration(job), '-i', str(Path(job.media_path).resolve()), *overlays], '0:a?'
    args = ['-f', 'rawvideo', '-pix_fmt', 'bgra', '-s', f"{raw['width']}x{raw['height']}",
            '-framerate', f"{float(raw['fps']):.9f}", '-thread_queue_size', '4', '-i', 'pipe:0', *overlays]
    if raw.get('audio'):
        wait_for_pcm(job)
        index = args.count('-i')
        return [*args, '-i', str(Path(job.media_path).resolve())], f'{index}:a'
    return args, None


def composed_video_frame_count(job):
    """Exact video cap for a resolved raster, never for original-media exports."""
    if not job.composition_resolved:
        return None
    clock = (job.export_context or {}).get("composed_video_frame_clock")
    if not clock:
        return None  # Older internal queue entries have no raster clock receipt.
    count = clock.get("frame_count")
    if (isinstance(count, bool) or not isinstance(count, int) or count <= 0
            or abs(float(job.duration_seconds) * float(job.settings.fps) - count) > 1e-6):
        raise ValueError("Resolved composition frame count does not match its output clock")
    return count


@contextmanager
def prepared_video_job(ffmpeg, job, *, cancelled=None, progress=None, stream=False, unified_engine=None):
    """Resolve a media graph into a job whose media the caption routes can consume.

    ``stream=True`` (including static and advanced captions): no intermediate
    file. The yielded job's final encode reads composed BGRA frames from its
    stdin (``composed_stream_feeder``) and the audio from a prepared PCM file,
    so decode/paint and the final encode run once, concurrently.
    """
    unified = stream and unified_engine is not None
    if not job.video_graph or not requires_video_composition(job.video_graph):
        yield replace(job, video_graph=None)
        return
    from .timeline_media import resolve_video_graph, export_range_graph
    from .export_performance import export_phase
    graph = export_range_graph(job.video_graph, job.start_seconds, job.duration_seconds)
    # Resolution can spend time building a seekable copy. Preserve the
    # original identity even if the resolver replaces the path in place.
    with export_phase('raster_source_lookup'):
        originals = _raster_sources(replace(job, video_graph=graph))
        job = replace(job, video_graph=resolve_video_graph(graph, ffmpeg, cancelled=cancelled))
        sources = _raster_sources(job) | originals
        if unified and job.ass_path:
            sources.update(_source_identities({str(Path(job.ass_path).resolve())}))
        _check_source_identities(sources)
    parent = Path(job.output_path).resolve().parent
    parent.mkdir(parents=True, exist_ok=True)
    if (not unified and not job.export_context.get('damage_recovery') and not job.video_graph.get('clip_transitions')
            and identity_video_graph(job.video_graph, job.media_path)):
        # No application decoder will request source PTS here. FFmpeg already
        # owns the source clock, including VFR/nonzero origins; do not decode
        # the entire film merely to prove that no raster pass is needed.
        from .studio_render import media_has_audio
        from .export_run_log import note_export
        job.export_context['expected_output_audio'] = (job.settings.audio_codec != 'none'
            and media_has_audio(ffmpeg, job.media_path))
        fps, _, _, _ = _video_frame_clock(Path(ffmpeg), job)
        note_export('export_route', dict(route='identity_media', reason='unchanged source video and audio',
            timestamp_index='not_required', intermediate_video=False))
        _check_source_identities(sources)
        yield replace(job, video_graph=None, edit_segments=(), settings=replace(job.settings, fps=fps))
        return
    fps, start, _, _ = _video_frame_clock(Path(ffmpeg), job)
    job = replace(job, video_graph=cut_frames.without_slivers(job.video_graph, Fraction(str(start)), Fraction(str(fps))))
    try:
        with export_phase('raster_media_preflight'):
            indexes = preflight_video_job(ffmpeg,job,cancelled=cancelled,progress=progress)
    except Exception as exc:
        if isinstance(exc, InterruptedError):raise
        diagnostic=diagnostic_path(job, '.diagnostic.json')
        diagnostic.write_text(json.dumps(dict(getattr(exc,'receipt',{}),stage='media_preflight',detail=str(exc)),ensure_ascii=False,indent=2),encoding='utf8')
        raise RuntimeError(f'{exc}\n诊断日志：{diagnostic}') from exc
    _check_source_identities(sources)
    if (not unified and not job.export_context.get("damage_recovery") and not job.video_graph.get("clip_transitions") and identity_video_graph(job.video_graph,job.media_path)
            and str(Path(job.media_path).resolve()) in indexes):
        index = indexes[str(Path(job.media_path).resolve())]
        yield replace(job,video_graph=None,edit_segments=(),settings=replace(job.settings,fps=job.settings.fps or float(index.fps)))
        return
    if stream:
        with temporary_artifact(job.output_path, 'composition') as folder, ExitStack() as resources:
            with export_phase('raster_composition_plan'):
                plan = _composition_plan(Path(ffmpeg), job, cancelled=cancelled, indexes=indexes)
            if unified:
                from .unified_export import stream_feeder
                feed = stream_feeder(Path(ffmpeg), job, plan, cancelled=cancelled, opening=unified_engine)
            else:
                feed = _stream_feeder(Path(ffmpeg), job, plan, cancelled=cancelled)
            feed.sources = sources
            with export_phase('raster_pcm_start'):
                audio = _prepare_pcm(ffmpeg, job, Path(folder) / 'audio.wav', resources, feed,
                                     cancelled=cancelled, progress=progress)
            from .effect_stream import _source_color
            token = uuid.uuid4().hex
            _STREAMS[token] = feed
            resources.callback(_STREAMS.pop, token, None)
            from .export_run_log import note_export
            note_export('export_route', dict(route='unified_wgpu' if unified else 'streamed_raster_composition',
                reason='media graph needs the raster compositor; frames stream into the final encode',
                intermediate_video=False, audio_track=bool(audio)))
            settings = replace(job.settings, fps=plan['fps'],
                               audio_codec=("opus" if job.settings.container == "webm" else "aac")
                               if job.settings.audio_codec == "copy" else job.settings.audio_codec)
            yield replace(job, media_path=str(audio or job.media_path), settings=settings, edit_segments=(),
                          ass_path='' if unified else job.ass_path,
                          video_graph=None, composition_resolved=True,
                          duration_seconds=plan['frame_clock']['duration_seconds'],
                          export_context=dict(job.export_context or {}, composed_video_frame_clock=plan['frame_clock'],
                              expected_output_audio=bool(audio) and job.settings.audio_codec != 'none',
                              _roughcut_color=_source_color(plan),
                              raw_video_input=dict(token=token, width=plan['width'], height=plan['height'],
                                                   fps=plan['fps'], audio=bool(audio),
                                                   **({'wgpu_format': feed.details['pixel_format']} if unified else {}))))
            if hasattr(feed, 'pcm'):
                feed.pcm.result()
        return
    with temporary_artifact(job.output_path, 'composition') as folder:
        output = Path(folder) / "video.mkv"
        composed = compose_video(Path(ffmpeg), job, output, cancelled=cancelled, progress=progress,indexes=indexes)
        _check_source_identities(sources)
        # Original ASS/Advanced timestamps remain in project time; media now
        # starts at the range origin and must not be input-seeked a second time.
        audio = job.settings.audio_codec
        settings = replace(job.settings, fps=composed["fps"],
                           audio_codec=("opus" if job.settings.container == "webm" else "aac") if audio == "copy" else audio)
        yield replace(job, media_path=str(output), settings=settings, edit_segments=(),
                      video_graph=None, composition_resolved=True, duration_seconds=composed["duration_seconds"],
                      export_context=dict(job.export_context or {}, composed_video_frame_clock=composed))


def preflight_video_job(ffmpeg, job, *, cancelled=None, progress=None):
    from .studio_render import export_progress, STAGE_PREPARE_PROJECT
    from .export_progress import rising
    if progress: progress(export_progress(STAGE_PREPARE_PROJECT,message='检查媒体实际首尾 PTS 与完整可解码性…'))
    report = rising(progress, 0, 60)
    graph=job.video_graph;assets={a['asset_id']:a for a in graph['media_pool']};indexes={};receipts=[]
    resolved = {}
    fps, start, duration, frame_count = _video_frame_clock(Path(ffmpeg), job)
    origin, rate = Fraction(str(start)), Fraction(str(fps))
    from ..timeline.studio_transitions import transition_windows
    windows=transition_windows(graph,'video')
    from .mp4_source_ranges import path_key, source_ranges, truncation_check
    missing = truncation_check(graph, job)
    # Never decode hours of a recording for the minutes this export shows.
    used = source_ranges(graph, job)
    checks = max(1, len({asset.get('canonical_source') for asset in graph['media_pool']
                         if any(key[0] == 'video' for key in used.get(path_key(asset.get('canonical_source') or ''), ()))}))
    layers = graph.get('audio_mix') or () if getattr(job.settings, 'audio_codec', None) != 'none' else ()
    for audio_path in {a['source_path'] for a in layers if a.get('source_path')}:
        if missing(audio_path):
            from .export_media import ExportMediaError
            raise ExportMediaError('TRUNCATED_SOURCE', dict(path=audio_path), '所选素材范围包含已截断的数据')
    for track in graph['video_tracks']:
        if not track.get('enabled',True):continue
        for clip in track.get('clips',[]):
            if not clip.get('enabled',True):continue
            clip=dict(clip,track_id=track['id'])
            clip=dict(clip,**{k:v for k,v in windows.get((track['id'],clip['id']),windows.get(clip['id'],{})).items() if k!='id'})
            asset=assets[clip['asset_id']]
            if asset.get('video_metadata',{}).get('has_video') is False:continue
            # The clip and export are half-open intervals on the exact output
            # frame grid. Neither exclusive out nor a clip outside this range
            # is an actual decoder request for this job.
            first=max(0,cut_frames.frame_index(clip['timeline_in_ms'],origin,rate))
            last=min(frame_count-1,cut_frames.frame_index(clip['timeline_out_ms'],origin,rate)-1)
            if first>last:
                receipts.append(dict(clip_id=clip['id'],status='not_sampled',
                    reason='no active output frame in requested range',export_start_seconds=start,
                    export_duration_seconds=duration,export_fps=fps,export_frame_count=frame_count))
                continue
            source = asset['canonical_source']
            if source not in resolved:
                resolved[source] = str(Path(source).resolve())
            path=resolved[source]
            try:
                new=path not in indexes
                if new:
                    number=len(indexes)
                    def checked(fraction,number=number,name=Path(path).name):
                        report(export_progress(STAGE_PREPARE_PROJECT,stage_label='检查素材',message='正在检查用到的画面…',
                            percent=100*min(1.,(number+fraction)/checks),source=name))
                    spans=[(float(lo),float(hi)) for lo,hi,_ in used.get(path_key(path),{}).get(('video',0),())]
                    indexes[path]=probe_media(ffmpeg,path,cancelled=cancelled,truncation_check=missing,
                        **(dict(ranges=spans) if spans else {}),**(dict(report=checked) if progress else {}))
                media=indexes[path]
            except Exception as exc:
                if isinstance(exc,InterruptedError):raise
                from .export_media import ExportMediaError
                raise ExportMediaError('MEDIA_PREFLIGHT',dict(clip_id=clip['id'],path=path),exc) from exc
            if new and (media.rejected_packets or media.corrupt_frames):
                # Played and exported like FFmpeg/mpv: the skipped pictures
                # hold the previous one. Keep where, for the run log.
                damage=dict(clip_id=clip['id'],status='damaged_source',path=path,rejected_packets=len(media.rejected_packets),
                    corrupt_frames=media.corrupt_frames,damaged_head=media.damaged_head,decoded_frames=len(media.pts),
                    approx_seconds=[round(float(p*media.time_base-media.origin),3)
                                    for p in media.rejected_packets[:50] if p is not None])
                receipts.append(damage)
                from .export_run_log import note_export
                note_export('source_damaged_packets',damage)
            # Positive affine clip mapping is bounded by actual first/last
            # samples. Check representative interior/tail frames as well.
            samples=sorted({first,(first+last)//2,max(first,last-2),max(first,last-1),last})
            for index in samples:
                timeline=max(origin+Fraction(index)/rate,Fraction(clip['timeline_in_ms'],1000))
                value=project_to_source_exact(clip,timeline)
                if value is None:raise RuntimeError('Preflight/raster active-frame disagreement')
                try: target=media.target(value)
                except ValueError as exc:
                    from .export_media import ExportMediaError
                    raise ExportMediaError('CLIP_MAPPING',dict(clip_id=clip['id'],timeline_frame_index=index,
                        timeline_pts=str(timeline),source_ms=float(value)*1000),exc) from exc
                receipts.append(dict(clip_id=clip['id'],source_pts=str(value),resolved_pts=str(target),
                    timeline_frame_index=index,timeline_pts=str(timeline),boundary_clamped=target!=value,
                    boundary_policy='hold the nearest decodable picture at container edges',
                    decoded_last_seconds=str(media.last),source_frame_interval=str(media.interval),
                    clip_first_output_frame=first,clip_last_output_frame=last,
                    export_start_seconds=start,export_duration_seconds=duration,export_fps=fps,export_frame_count=frame_count,
                    time_base=str(media.time_base),last_pts=media.pts[-1],frame_count=len(media.pts),probe_seconds=media.elapsed))
    destination=diagnostic_path(job, '.preflight.json')
    destination.write_text(json.dumps(receipts,indent=2),encoding='utf-8')
    return indexes
