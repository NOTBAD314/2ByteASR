"""Use the raster compositor's frame clock for a cut recording with local transforms."""
from bisect import bisect_right
from dataclasses import dataclass, replace
from fractions import Fraction
from math import ceil, floor
from pathlib import Path

from .cuda_effect_route import Unsupported, _fixed_disk
from .cut_frames import PictureClock, frame_count, painted_by_cut
from .static_caption_clock import BlackWindow


@dataclass(frozen=True)
class RasterCut:
    first: int
    last: int
    path: str
    shape: tuple
    media: object
    start: Fraction             # the instant the painter reads frame 0 at: half a millisecond into it
    rate: Fraction
    clip: dict
    paint: bool
    identity: tuple
    clock: PictureClock
    layers: tuple = ()
    black = False

    def source(self, frame):
        """What the painter asks its decoder for at this frame."""
        return self.clock.stamp(frame)

    def stamp(self, frame):
        # The raster decoder holds the preceding picture, including when PTS wobble around a cut.
        media = self.media
        target = (self.source(frame) + media.origin) / media.time_base
        # All packet PTS are integers. Floor once before the binary search,
        # including for negative PTS, instead of comparing every tick to a Fraction.
        pos = max(0, bisect_right(media.pts, floor(target)) - 1)
        return media.pts[pos] * media.time_base - media.origin


def _card_shape(file, stat):
    """What ``_stream_shape`` reads when NVDEC and the BT.709 kernel can take this file, else None."""
    from .native_frame_windows import _stream_shape
    if file.suffix.lower() not in {'.mp4', '.mov'} or not _fixed_disk(file):
        return None
    try:
        shape = _stream_shape(str(file), stat.st_size, stat.st_mtime_ns, infer_matrix=False, recording=True)
    except Exception:                       # an open timeout or an unreadable header: the CPU decoder decides
        return None
    return shape if shape and shape[6] == (1, 1, 1, 1) else None


def _indexed_windows(plan, graph, size, rate):
    """Sweep the original, preflighted composition on its exact output grid.

    A missing active layer means black only when we have the complete plan.
    Audio length, AAC delay, caption bounds and encoder partitions do not
    decide whether a picture exists. Never trim/retime a virtual handle.
    """
    from .export_filtergraph import _DEFAULTS, _default_geometry
    from ..timeline.studio_transitions import transition_effect, transition_fx_active
    count = plan['frame_count']
    clock = plan['frame_clock']
    if (clock['frame_range'] != [0, count] or count < 1
            or abs(float(clock['duration_seconds']) * float(rate) - count) > 1e-6
            or clock['requested_start_seconds'] != plan['start']
            or max(size) > 4096 or any(x % 2 for x in size)):
        raise Unsupported('clock', 'inconsistent raster output grid')
    painted = painted_by_cut(plan, graph)
    start, clocks = painted['start'], painted['cut_clocks']

    def boundary(ms):
        return max(0, min(count, ceil((Fraction(ms, 1000)-start)*rate)))

    sources, entries, ends, resolved = {}, {}, {}, {}
    edges = {0, count}
    for index, clip in enumerate(plan['clips']):
        a, b = boundary(clip['timeline_in_ms']), boundary(clip['timeline_out_ms'])
        if a >= b:
            continue  # same unsampled clips as preflight_video_job
        fx = clip.get('effects') or {}
        if ((clip.get('transform') or {}).keys() - _DEFAULTS.keys()
                or fx.keys() - {'chromaKey', 'blendMode', 'crop'}
                or clip.get('playback_rate', 1) <= 0):
            raise Unsupported('geometry', 'unsupported layer requires the original compositor')
        asset = plan['assets'][clip['asset_id']]
        source = asset['canonical_source']
        if source not in resolved:
            resolved[source] = Path(source).resolve()
        file = resolved[source]
        path = str(file)
        if path not in sources:
            media = plan['indexes'].get(path)
            if not media or not media.pts or media.corrupt_frames or media.rejected_packets or media.damaged_head:
                raise Unsupported('source', 'missing or damaged raster source')
            stat = file.stat()
            identity = (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns)
            shape = _card_shape(file, stat)
            # A source NVDEC or the BT.709 kernel cannot take is painted by the CPU decoder,
            # only while it is on screen. Every other clip stays on the card.
            sources[path] = shape, media, identity
        shape, media, identity = sources[path]
        paint = (not shape or not _default_geometry(clip) or shape[:2] != size or fx.get('blendMode', 'normal') != 'normal'
                 or bool((fx.get('chromaKey') or {}).get('enabled')))
        layer = RasterCut(a, b, path, shape, media, start, rate, clip, paint, identity, clocks[clip['track_id'], clip['id']])
        entries.setdefault(a, {})[index] = layer
        ends.setdefault(b, []).append(index)
        edges.update((a, b))
        for env in clip.get('envelopes', ()):
            edges.update((boundary(env['start_ms']), boundary(env['end_ms'])))

    if not sources:
        raise Unsupported('source', 'no decoder context for this range')
    # All layers are already sorted by Studio's track/z-order. Keep that order
    # even when a lower layer starts halfway through an upper one.
    reference = next((path for path, item in sources.items() if item[0]), None)
    if reference is None:
        raise Unsupported('source', 'no source the card can decode')
    active, cuts = {}, []
    ordered = sorted(edges)
    for a, b in zip(ordered, ordered[1:]):
        for index in ends.get(a, ()):
            active.pop(index)
        active.update(entries.get(a, {}))
        if not active:
            cuts.append(BlackWindow(a, b, reference, sources[reference][2]))
            continue
        layers = tuple(active[i] for i in sorted(active))
        base = layers[0]
        paint = len(layers) > 1 or base.paint
        # Use the same transition function at both boundaries. The authored
        # interval itself is always painted, even for an identity first frame.
        envs = base.clip.get('envelopes') or ()
        if envs and not paint:
            paint = any(boundary(e['start_ms']) <= a < boundary(e['end_ms']) for e in envs)
            for frame in (a, b-1):
                fx = transition_effect(envs, (start + frame/rate)*1000)
                paint |= transition_fx_active(fx) or fx['opacity'] < 1.
        cuts.append(replace(base, first=a, last=b, paint=paint, layers=layers if paint else ()))
    if not any(not c.black and not c.paint for c in cuts):
        raise Unsupported('geometry', 'whole range needs the original painter')
    return cuts


def _audio_tail(graph, plan, start, rate, edge, clip):
    # Do not interpret a skipped/unsupported clip or an arbitrary trim as
    # silence in the picture track. Only a short audio overhang at film end
    # qualifies, on the same half-open clock as _compose_frames.
    requested = plan.get('frame_clock', {}).get('requested_duration_seconds')
    if requested is None:
        return False
    end = (Fraction(str(plan['start'])) + Fraction(str(requested))) * 1000
    last = clip['timeline_out_ms']
    return (end == graph.get('duration_ms') and 0 < end - last <= 100
            and ceil((Fraction(last, 1000)-start)*rate) == edge
            and frame_count(requested, rate) == plan['frame_count']
            and any(a['timeline_in_ms'] <= last and a['timeline_out_ms'] >= end
                    for a in graph.get('audio_mix') or ()))


def raster_windows(job, rate):
    from .video_export import composed_stream_feeder, check_raster_sources
    from .native_frame_windows import _stream_shape
    from .export_filtergraph import _DEFAULTS, _default_geometry
    from ..playback.canvas_background import normalized, shows
    feed = composed_stream_feeder(job)
    check_raster_sources(feed)
    graph, plan = getattr(feed, 'raster_plan', (None, None))
    size = job.settings.width, job.settings.height
    if (not graph or graph.get('chapter_bar')
            or shows(normalized(graph.get('canvas_background')))
            or size != (plan['width'], plan['height'])
            or rate != Fraction(str(plan['fps'])).limit_denominator(100100)
            or job.export_context.get('damage_recovery')):
        raise Unsupported('geometry')
    if 'assets' in plan and 'frame_range' in plan.get('frame_clock', {}):
        # Source selection uses the exact preflight decimal, including 29.97
        # and 59.94 clocks. The encoder separately uses a bounded rational.
        return _indexed_windows(plan, graph, size, Fraction(str(plan['fps'])))
    if (graph.get('clip_transitions') or len(graph['video_tracks']) != 1 or len(plan['indexes']) != 1
            or rate != Fraction(str(plan['fps']))):
        raise Unsupported('geometry')
    path, media = next(iter(plan['indexes'].items()))
    file = Path(path)
    if (file.suffix.lower() not in {'.mp4', '.mov'} or not _fixed_disk(file)
            or media.corrupt_frames or media.rejected_packets or media.damaged_head):
        raise Unsupported('source')
    stat = file.stat()
    identity = (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns)
    shape = _stream_shape(path, stat.st_size, stat.st_mtime_ns, infer_matrix=False, recording=True)
    if (not shape or shape[:2] != size or shape[4] != rate or not shape[5]
            or shape[6] != (1, 1, 1, 1) or max(size) > 4096 or any(x % 2 for x in size)):
        raise Unsupported('source')
    painted = painted_by_cut(plan, graph)
    start, clocks = painted['start'], painted['cut_clocks']
    count = plan['frame_count']
    cuts, edge = [], 0
    for clip in sorted(plan['clips'], key=lambda c: c['timeline_in_ms']):
        first = max(0, ceil((Fraction(clip['timeline_in_ms'], 1000)-start)*rate))
        last = min(count, ceil((Fraction(clip['timeline_out_ms'], 1000)-start)*rate))
        if first >= last:
            continue
        fx = clip.get('effects') or {}
        if (first != edge or clip.get('playback_rate', 1) != 1 or clip.get('envelopes')
                or (clip.get('transform') or {}).keys() - _DEFAULTS.keys()
                or fx.keys() - {'chromaKey', 'blendMode'} or fx.get('blendMode', 'normal') != 'normal'
                or (fx.get('chromaKey') or {}).get('enabled')):
            raise Unsupported('geometry')
        cuts.append(RasterCut(first, last, path, shape, media, start, rate, clip, not _default_geometry(clip), identity, clocks[clip['track_id'], clip['id']]))
        edge = last
    if not any(not cut.paint for cut in cuts):
        raise Unsupported('geometry')
    if edge != count:
        if (job.settings.audio_codec == 'none' or not job.export_context.get('expected_output_audio', True)
                or not _audio_tail(graph, plan, start, rate, edge, cuts[-1].clip)):
            raise Unsupported('geometry', f'picture ends at frame {edge}, output ends at {count}')
        cuts.append(BlackWindow(edge, count, path, identity))
    return cuts


def painted(size, clip, pixels):
    """One picture of the output's size where QPainter puts it for this clip, as the bytes of ``PaintedLayer``'s canvas."""
    from PySide6.QtGui import QImage
    w, h = size
    canvas = _on_canvas(w, h, [(clip, None, QImage(pixels, w, h, w*4, QImage.Format.Format_ARGB32))])
    return bytes(canvas.constBits())


def _on_canvas(width, height, pictures):
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QImage, QPainter
    from .video_export import paint_layer
    canvas = QImage(width, height, QImage.Format.Format_ARGB32_Premultiplied)
    canvas.fill(Qt.GlobalColor.black)
    painter = QPainter(canvas)
    try:
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        for clip, fx, image in pictures:
            paint_layer(painter, width, height, image, clip, fx)
    finally:
        painter.end()
    return canvas


def painters():
    """Pictures of one cut that are drawn at the same time. Each is a canvas of its own, so the order of drawing cannot matter."""
    import os
    return max(1, min(3, (os.cpu_count() or 1)//4))


class PaintedLayer:
    """An opaque Qt canvas only during a transform, transition or layer stack."""
    def __init__(self, lane, cut):
        from collections import deque
        from concurrent.futures import ThreadPoolExecutor
        from .video_export import SequentialExportDecoder, _painted_fit
        self.lane, self.cut = lane, cut
        from contextlib import ExitStack
        spec = getattr(lane.pump, 'spec', {})
        self.width = spec.get('width', cut.shape[0])
        self.height = spec.get('height', cut.shape[1])
        self.sources = []
        with ExitStack() as resources:
            for layer in getattr(cut, 'layers', ()) or (cut,):
                fit, key = _painted_fit(layer.clip, self.width, self.height)
                decoder = SequentialExportDecoder(layer.media, cancelled=lane.halted)
                resources.callback(decoder.close)
                self.sources.append((layer, decoder, fit, key))
            self.resources = resources.pop_all()
        # One thread reads the sources forward, in order. The pictures it has read are drawn side by side.
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='raster-transform')
        self.ahead = painters()
        self.drawing = ThreadPoolExecutor(max_workers=self.ahead, thread_name_prefix='raster-transform-draw')
        self.pending, self.until = deque(), None

    def close(self):
        self.pool.shutdown(wait=True, cancel_futures=True)
        self.drawing.shutdown(wait=True, cancel_futures=True)
        self.resources.close()

    def _read(self, frame):
        from ..timeline.studio_transitions import transition_effect, transition_fx_active
        pictures = []
        for layer, decoder, fit, key in self.sources:
            picture, _ = decoder.read(layer.source(frame), fit=fit, fit_key=key)
            clip = layer.clip
            fx = transition_effect(clip.get('envelopes', ()), (layer.start + frame/layer.rate)*1000)
            transform = dict(clip.get('transform') or {})
            transform['opacity'] = float(transform.get('opacity', 1.)) * fx['opacity']
            pictures.append((dict(clip, transform=transform), fx if transition_fx_active(fx) else None, picture))
        return pictures

    def _draw(self, read):
        from PySide6.QtGui import QImage
        return _on_canvas(self.width, self.height, [
            (clip, fx, QImage(pixels, w, h, w*4, QImage.Format.Format_ARGB32)) for clip, fx, (w, h, pixels) in read.result()])

    def _paint(self, frame):
        """One picture, read and drawn in the calling thread."""
        from concurrent.futures import Future
        read = Future()
        read.set_result(self._read(frame))
        return self._draw(read)

    def _ask(self, frame):
        self.pending.append(self.drawing.submit(self._draw, self.pool.submit(self._read, frame)))
        self.until = frame+1

    def texture(self, frame):
        import numpy as np
        # The next Qt frames can be prepared while NVENC consumes this one.
        # A few per lane, never outside its own half-open cut.
        lane = self.lane
        if not self.pending:
            self._ask(frame)
        canvas = self.pending.popleft().result()
        while len(self.pending) < self.ahead and self.until < min(lane.last, self.cut.last):
            self._ask(self.until)
        if not getattr(lane, 'paint_buffer', None):
            lane.paint_buffer = lane.pump.buffers.alloc(self.width*self.height*4)
        lane.pump.driver.upload(lane.paint_buffer, np.frombuffer(canvas.constBits(), dtype=np.uint8))
        # Pageable uploads can return after staging. A nonblocking CUDA lane
        # must not read the previous texture's tail during the first changed frame.
        lane.pump.driver.synchronize()
        return lane.paint_buffer, self.width, 0, 0
