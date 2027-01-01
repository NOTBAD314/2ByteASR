"""Opt-in bridge from the existing Studio painters to RenderFrameIR.

Do not load a driver, touch settings or cache an environment value on import.
The playing and paused canvases share an engine, each export owns a new one.
"""
from __future__ import annotations

from bisect import bisect_right
from fractions import Fraction
import logging
import os
import threading

SWITCH = 'TWOBYTEASR_UNIFIED_WGPU'
log = logging.getLogger(__name__)
_preview_lock = threading.Lock()
WAIT_FOR_LAYERS = object()


class Unavailable(RuntimeError):
    """A render route could not draw a complete frame. The original graph is still needed."""


def enabled():
    return os.environ.get(SWITCH, '').strip().lower() in ('1', 'auto')


def preview_stamp(milliseconds, fps):
    """Use the exporter's half-millisecond sampling rule, including rounded edits."""
    from ..exports.cut_frames import HALF, on_grid
    if not fps:
        return milliseconds
    instant = Fraction(str(milliseconds))/1000
    return (on_grid(instant, Fraction(str(fps))) + HALF)*1000


def source_for_preview(clip, window, transform, effects, opacity):
    """Keep the inputs before UI keyframe decoration and transition opacity."""
    def field(key):
        return window[key] if key in window else getattr(clip, key)

    return dict(timeline_in_ms=field('timeline_in_ms'), timeline_out_ms=field('timeline_out_ms'),
                source_in_ms=field('source_in_ms'), source_out_ms=field('source_out_ms'),
                hold_tail=window.get('hold_tail', False), playback_rate=getattr(clip, 'playback_rate', 1.),
                envelopes=window.get('envelopes', ()), grade_origin_ms=clip.timeline_in_ms,
                transform=dict(transform, opacity=opacity), effects=effects)


def retain_sources(page, layers, clock):
    """Retain the unkeyed pose and edit bounds alongside the UI's display row.

    The timeline may be spliced in place. Index once per playback revision,
    always from original clips rather than the expanded transition windows.
    """
    if not layers or not page.project:
        return layers
    from .playback_plan import playback_plan, project_fps
    plan = playback_plan(page.project)
    indexed = getattr(plan, '_render_sources', None)
    if indexed is None or indexed[0] != plan.revision:
        plan._render_fps = project_fps(page.project) or 30.
        lookup = {(track.id, clip.id): (track, clip) for track in page.project.video_tracks for clip in track.clips}
        edges = {0, plan.duration_ms}
        for key, (track, clip) in lookup.items():
            if track.enabled and clip.enabled:
                span = plan.windows.get(key) or vars(clip)
                edges.update((span['timeline_in_ms'], span['timeline_out_ms']))
        indexed = plan._render_sources = (plan.revision, lookup, sorted(edges))
    edges = indexed[2]
    cut = bisect_right(edges, clock)
    interval = (edges[max(0, cut-1)], edges[cut] if cut < len(edges) else plan.duration_ms)
    result = []
    for row in layers:
        key = row.get('track_id'), row.get('clip_id')
        selected = indexed[1].get(key)
        if not selected:
            result.append(dict(row, render_edit=True))
            continue
        track, original = selected
        window = plan.windows.get(key, {})
        asset = plan.assets[original.asset_id]
        source = source_for_preview(original, window, row['transform'], row.get('effects') or {},
                                    original.transform.opacity)
        editing = bool(page._video_transform_preview_overrides.get(original.id)
                       or page._video_effects_preview_overrides.get(original.id))
        result.append(dict(row, render_source=source, render_edit=editing, render_fps=plan._render_fps,
                           render_interval=interval,
                           render_clock=preview_clock(plan, track, original, asset, window)))
    return result


def preview_clock(plan, track, clip, asset, window):
    """Use the same picture clock for a follower as for the final encoder.

    Keep the per-track slice table on the revision-bound playback plan.
    The retained tree is never serialized into the project or the IR.
    """
    from ..exports.cut_frames import PictureClock, in_slices
    # A razor splice shallow-copies its plan. Do not let a new clip read
    # a table (including its take origin) inherited from another revision.
    cached = getattr(plan, '_unified_clocks', None)
    if cached is None or cached[0] != plan.revision:
        cached = plan._unified_clocks = (plan.revision, {})
    clocks = cached[1]
    if track.id not in clocks:
        slices = in_slices([vars(item) for item in track.clips])
        clocks[track.id] = {item['id']: item for item in slices}
    raw = clocks[track.id][clip.id]
    span = window or raw
    edge = {key: span[key] for key in ('timeline_in_ms', 'source_out_ms', 'hold_tail') if key in span}
    return PictureClock(raw, edge, vars(asset), Fraction(0), Fraction(str(plan._render_fps)))


def demand(row, moment):
    from ..exports.cut_frames import on_grid
    clock = row.get('render_clock')
    if clock is None or row.get('one_frame') or row.get('cut_preview') or row.get('final_source_edge_ms'):
        return None
    at = on_grid(Fraction(str(moment))/1000, clock.fps)
    return float(clock.stamp(at*clock.fps)*1000)


def source_colour(row, info, planes=None):
    """Tag the original YUV planes even when already converted to BGRA."""
    if not info:
        return row
    from .render_frame_ir import ColorSpec
    matrix = info.get('matrix')
    if matrix not in (0, 1, 5, 6):
        raise Unavailable('unsupported source matrix')
    spec = ColorSpec('bt601' if matrix in (5, 6) else 'bt709',
                     'full' if matrix == 0 or info.get('full') else 'limited', info.get('chroma_location', 'left'))
    if info.get('plane_error'):
        raise Unavailable(info['plane_error'])
    if planes is not None:
        from .unified_planes import Planes
        return dict(row, color_spec=spec, render_planes=Planes(info['layout'], bytes(planes)))
    return dict(row, color_spec=spec)


def _engine(native, engine):
    from . import gpu_engine
    from .render_frame_ir import VERSION
    if (getattr(native, 'RENDER_FRAME_VERSION', None) != VERSION
            or getattr(native, 'READBACK_CAPACITY', 0) < 2):
        raise Unavailable('missing extension or incompatible RenderFrameIR')
    if engine is None:
        raise Unavailable('no active adapter')
    if engine.adapter()['device_type'] == 'Cpu' and not gpu_engine._engine_options()['force_software']:
        raise Unavailable('software adapter requires explicit selection')
    return engine


def export_engine():
    """A separate queue and texture namespace for each in-flight export."""
    from . import gpu_engine
    if gpu_engine.backend_choice() == 'off':
        raise Unavailable('GPU compositor disabled')
    native = gpu_engine.module()
    if native is None:
        raise Unavailable('native engine unavailable')
    try:
        return _engine(native, native.Engine(**gpu_engine._engine_options()))
    except Exception as exc:
        raise Unavailable(str(exc)) from exc


def prepare(size, stamp, rows, pictures, *, opaque=True, captions=(), color=None):
    """Return one immutable IR plus its separately owned texture payloads.

    A caption is ((left, top), premultiplied RGBA ndarray), the existing
    libass tile contract. Picture payloads are (width, height, BGRA bytes).
    The caller retains any borrowed buffers until upload returns.
    """
    from .render_frame_ir import ColorSpec, evaluate_frame
    if len(rows) != len(pictures):
        raise Unavailable('incomplete picture stack')
    sources = [dict(row, source_w=row.get('source_w') or w, source_h=row.get('source_h') or h)
               for row, (w, h, _) in zip(rows, pictures)]
    if color is None and sources and all(row.get('color_spec') and row['color_spec'].matrix == 'bt601'
                                         for row in sources):
        color = ColorSpec('bt601')
    rects = [(x, y, tile.shape[1], tile.shape[0]) for (x, y), tile in captions]
    frame = evaluate_frame(size, stamp, sources, color=color or ColorSpec(),
                           background=(0., 0., 0., float(opaque)), captions=rects)
    if len(frame.layers) != len(pictures)+len(rects):
        raise Unavailable('source and project clocks disagree')
    for layer in frame.layers:
        if layer.deferred:
            raise Unavailable(','.join(layer.deferred))
    payloads = [(w, h, row.get('render_planes', pixels), 'bgra') for row, (w, h, pixels) in zip(rows, pictures)]
    payloads.extend((tile.shape[1], tile.shape[0], tile, 'rgba') for _, tile in captions)
    return frame, payloads


def upload(engine, frame, payloads, *, serial=None):
    from .unified_planes import Planes
    from .gpu_scene import _plain
    import json
    if len(frame.layers) != len(payloads):
        raise Unavailable('missing texture')
    for layer, (width, height, pixels, fmt) in zip(frame.layers, payloads):
        if isinstance(pixels, Planes):
            engine.upload_yuv(layer.layer_id, width, height, pixels.pixels, pixels.layout,
                              json.dumps(_plain(layer.color)), content_hash=serial)
        else:
            engine.upload(layer.layer_id, width, height, pixels, pixel_format=fmt,
                          content_hash=serial if layer.kind == 'video' else None)


def _pixels(image):
    from PySide6.QtGui import QImage
    if image is None or image.isNull():
        raise Unavailable('picture not ready')
    if image.format() not in (QImage.Format_ARGB32_Premultiplied, QImage.Format_RGB32):
        image = image.convertToFormat(QImage.Format_ARGB32_Premultiplied)
    if image.bytesPerLine() != image.width()*4:
        image = image.copy()
    return image


def _route(owner, consumer, reason, frame=None):
    message = (consumer, reason)
    if message != getattr(owner, '_unified_route', None):
        log.info('unified_wgpu %s %s', consumer, reason)
    if owner is not None:
        owner._unified_route = message
        owner._unified_frame = frame


def preview_reason(rows):
    """Reject the whole stack before asking a follower for extra planes."""
    from . import gpu_engine, space_composer
    from .render_frame_ir import deferred_effects
    if not rows:
        return 'no raster layers'
    if gpu_engine.backend_choice() == 'off':
        return 'GPU compositor disabled'
    if space_composer.wants(rows) and space_composer._watching:
        return 'additional 3D views'
    for row in rows:
        if (row.get('picture_masks') or row.get('shields') or row.get('frame_ms') or row.get('render_edit')
                or row.get('cut_preview') or row.get('render_cache_key') or (row.get('transform') or {}).get('camera')):
            return 'mask, shutter, edit, camera or pre-rendered media'
        stage = row.get('transition_fx') or {}
        if stage.get('color_pass'):
            stage = stage.get('prior') or {}
        if stage.get('catalog') or stage.get('motion'):
            return 'catalog transition or motion samples'
        try:
            blocked = deferred_effects((row.get('render_source') or row).get('effects') or {})
        except (ValueError, TypeError, KeyError, AttributeError):
            return 'unknown effect parameters'
        if blocked:
            return ','.join(sorted(blocked))
    return ''


def preview(owner, consumer, size, stamp, rows, images, *, opaque=True, captions=(), ready=None, color=None):
    """Return an owned QImage, or None to continue the original painter."""
    if not enabled():
        return None
    from PySide6.QtGui import QImage
    from . import gpu_engine, space_composer
    try:
        if blocked := preview_reason(rows):
            raise Unavailable(blocked)
        # Keep Python owners alive while the extension borrows their memory.
        owned = [image if row.get('render_planes') is not None else _pixels(image)
                 for row, image in zip(rows, images)]
        pictures = [(im.width(), im.height(), im.constBits()) for im in owned]
        frame, payloads = prepare(size, stamp, rows, pictures, opaque=opaque, captions=captions, color=color)
        # Check capabilities before the first texture upload. Opening the
        # device is off the GUI thread, with a redraw once it is available.
        engine = space_composer._engine(ready is None, ready)
        if engine is None:
            raise Unavailable('adapter disabled, unavailable or starting')
        engine = _engine(gpu_engine.module(), engine)
        with _preview_lock:
            try:
                upload(engine, frame, payloads)
                image = QImage(*size, QImage.Format_ARGB32_Premultiplied)
                if image.isNull():
                    raise Unavailable('preview allocation failed')
                engine.render_frame_into(frame.to_json(), image.bits())
            except Exception as error:
                gpu_engine.report_failure(error)
                raise
        gpu_engine.report_success()
    except Exception as error:
        _route(owner, consumer, f'legacy: {error}')
        return None
    _route(owner, consumer, 'wgpu', frame)
    return image


def matches(row, source, requested):
    """Strictly reject a stale neighbouring frame, even at 60 fps."""
    if row.get('one_frame'):
        return True
    details = getattr(getattr(source, 'last_frame', source), 'render_info', None)
    if details and details.get('first') and 0 <= requested < details['pts']:
        return True
    if details is not None and details.get('end') is not None:
        return details['pts'] <= requested < details['end']
    pts = getattr(source, 'pts_ms', -1)
    if pts < 0:
        return False
    end = getattr(source, 'frame_end_ms', 0)
    if end > pts:
        return pts <= requested < end
    # Some decoders report only the rounded start PTS. For those use
    # half-open rounded frame boundaries, never a fixed ms tolerance.
    fps = float(row.get('fps') or 0)
    if fps <= 0:
        return pts == requested
    stop = round((round(pts*fps/1000)+1)*1000/fps)
    return pts <= requested < stop


def paused(scene, size):
    """Read already decoded full layers only. Leave handles and visibility to the widget."""
    if not enabled():
        return None
    if (not scene._paused or not scene._composes_base or scene._backdrop or scene._chapter_bar
            or getattr(scene, '_verify_block', None)):
        _route(scene, 'pause', 'legacy: native base, backdrop or cache probe')
        return None
    images, rows = [], []
    for row in scene._layers:
        source = scene._players.get(str(row.get('clip_id')))
        target = demand(row, scene._project_ms)
        requested = int(row.get('source_ms', 0)) if target is None else target
        generation = getattr(source, 'generation', 0)
        if (source is None or getattr(source, '_image_generation', generation) != generation
                or getattr(source, '_published_epoch', None) != getattr(source, '_epoch', None)
                or not matches(row, source, requested)):
            _route(scene, 'pause', 'legacy: decoder generation or PTS pending')
            return None
        try:
            last = getattr(source, 'last_frame', None)
            rows.append(source_colour(row, getattr(last, 'render_info', None), getattr(last, 'planes', None)))
        except (Unavailable, ValueError) as error:
            _route(scene, 'pause', f'legacy: {error}')
            return None
        images.append(getattr(source, 'image', None))
    return preview(scene, 'pause', size, preview_stamp(scene._project_ms, getattr(scene, '_render_fps', None)),
                   rows, images, captions=scene._caption_track.at(scene._project_ms) if scene._caption_track else (),
                   ready=scene._space_engine_opened.emit)


def playing(worker, state, current, moment):
    if not enabled():
        return None
    coordinated = state.get('unified_stack')
    if coordinated and len(current) != len(state['layers']):
        return WAIT_FOR_LAYERS
    if coordinated and current and (interval := current[0][0].get('render_interval')):
        # A new stack may no longer contain the outgoing clip. Its own
        # layers can all look valid at an old PTS before the actual cut.
        if not interval[0] <= moment < interval[1]:
            return WAIT_FOR_LAYERS
    if (not state['base'] or len(current) != len(state['layers']) or not current
            or state.get('background') or state.get('chapter_bar') or state.get('verify_block')):
        _route(worker, 'play', 'legacy: direct placement or incomplete stack')
        return None
    try:
        ahead = moment-state['project_ms']
        for layer, frame in current:
            if coordinated:
                source = layer['render_source']
                if not source['timeline_in_ms'] <= moment < source['timeline_out_ms']:
                    return WAIT_FOR_LAYERS
            requested = demand(layer, moment)
            if requested is None:
                requested = round(layer.get('source_ms', moment)+ahead*float(layer.get('playback_rate') or 1.))
            if not matches(layer, frame, requested):
                if coordinated:
                    return WAIT_FOR_LAYERS
                _route(worker, 'play', 'legacy: decoder PTS pending')
                return None
        rows = [source_colour(layer, getattr(frame, 'render_info', None), getattr(frame, 'planes', None))
                for layer, frame in current]
        images = [worker._pixels(layer, frame) for layer, frame in current]
        track = state.get('caption_track')
        return preview(worker, 'play', state['size'], preview_stamp(moment, state.get('render_fps')), rows, images,
                       captions=track.at(moment) if track else ())
    except Exception as error:
        _route(worker, 'play', f'legacy: {error}')
        return None
