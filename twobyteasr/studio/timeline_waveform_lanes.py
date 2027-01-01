"""Timeline audio lanes: waveform envelopes, tiles and lane labels.

Part of ``WaveformTimeline`` (see ``studio_timeline.py``).
"""

from __future__ import annotations

from .studio_track_header import CONTENT_LEFT, button_rect, paint_button, paint_track_tag, paint_track_title
from .timeline_media_lanes import _aligned_picture
from .studio_video_track import speed_label
from collections import OrderedDict
import os
import re
from pathlib import Path
from time import perf_counter
from PySide6.QtCore import QPointF, QRectF, QTimer, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QRegion, QPolygonF, QTransform, QPen
from ..design.typography import weighted_font
from ..timeline.studio_edit_sequence import runtime_of, sequence_of
from ..design.themed_icons import paint_cached_icon
from ..design.timeline_theme import TimelinePalette, mix
from ..playback.audio_playback_graph import tracks_with_solo
from ..playback.waveform_cache import WaveformCache, clip_waveform_cache_key
from ..i18n import tr


# Vertical waveform display scale. Buckets carry absolute float amplitude in
# [-1, 1]; the display maps |amplitude| through a fixed dBFS curve so the same
# audio keeps the same visual strength at every zoom level (no per-view AGC).
WAVEFORM_FLOOR_DB = 48.0


class _PeakTiles(OrderedDict):
    """A cut may occupy only a few pixels. Budget the peaks, not 96 clips."""

    MAX_POINTS = 96 * (1024 + 8)  # the old budget for full-width envelopes
    MAX_ENTRIES = 2048
    _points = 0

    def __setitem__(self, key, value):
        previous = self.get(key)
        if previous is not None:
            self._points -= previous[0].elementCount()
        super().__setitem__(key, value)
        self.move_to_end(key)
        self._points += value[0].elementCount()
        while self._points > self.MAX_POINTS or len(self) > self.MAX_ENTRIES:
            _, (path, _) = self.popitem(last=False)
            self._points -= path.elementCount()

    def clear(self):
        super().clear()
        self._points = 0


def _compact_speed(painter, body, colors, rate, view_left, view_right):
    """Keep the multiplier on a short independent lane without rescaling the wave."""
    left = max(body.left(), view_left) + 3
    room = min(body.right(), view_right) - left - 3
    if room < 16 or body.height() < 14:
        return
    text = speed_label('', rate).strip()
    painter.save()
    try:
        font = painter.font()
        font.setPixelSize(10)
        painter.setFont(font)
        width = painter.fontMetrics().horizontalAdvance(text) + 6
        if width > room:
            return  # never elide a rate into a different number
        box = QRectF(left, body.top() + 1, width, 13)
        painter.setPen(Qt.NoPen)
        painter.setBrush(colors.pill)
        painter.drawRoundedRect(box, 3, 3)
        painter.setPen(colors.text)
        painter.drawText(box, Qt.AlignCenter, text)
    finally:
        painter.restore()


_RESOLVED_SOURCES: dict[str, str] = {}


def _resolved_source(path: str) -> str:
    """Path.resolve() opens every component on Windows; the timeline asked
    for the same few media paths three times per paint (every playback frame)."""
    resolved = _RESOLVED_SOURCES.get(path)
    if resolved is None:
        resolved = os.path.normcase(os.path.abspath(os.fspath(path)))
        if len(_RESOLVED_SOURCES) > 256:
            _RESOLVED_SOURCES.clear()
        _RESOLVED_SOURCES[path] = resolved
    return resolved


def envelope_at_gain(path: QPainterPath, gain_db: float) -> QPainterPath:
    """A unit envelope (``waveform_db_heights``) as the same sound looks ``gain_db`` louder.

    2026-12-15 (user): the waveform follows the track's volume. The heights are a dB scale, so a
    louder sound is the same shape moved away from the middle: two tracks that sound equally loud
    are drawn equally tall, whatever their files were. Silence stays flat; 0 dBFS is the lane's edge.
    The envelope keeps nothing under the scale's floor, so the hiss just above it is raised gradually.
    """
    shift = float(gain_db) / WAVEFORM_FLOOR_DB
    if abs(shift) < 1e-4 or path.isEmpty():
        return path
    import numpy as np
    points = path.toFillPolygon()
    ys = np.fromiter((point.y() for point in points), float, len(points))
    heights = np.abs(ys)
    raised = shift * np.minimum(1., heights / .15) if shift > 0 else shift
    heights = np.clip(heights + raised, 0., 1.) * np.sign(ys)
    moved = QPainterPath()
    moved.addPolygon(QPolygonF([QPointF(point.x(), y) for point, y in zip(points, heights.tolist())]))
    moved.closeSubpath()
    return moved


def _gained(timeline, path: QPainterPath) -> QPainterPath:
    """``envelope_at_gain`` for the lane being painted (``_waveform_gain_db``: its track's volume and
    the clip's own); a tile is moved once per volume, not per paint."""
    gain = round(float(getattr(timeline, '_waveform_gain_db', 0.)), 2)
    if not gain or path.isEmpty():
        return path
    moved = getattr(timeline, '_waveform_gained', None)
    if moved is None:
        moved = timeline._waveform_gained = OrderedDict()
    held = moved.get((id(path), gain))
    if held is None or held[0] is not path:
        held = moved[id(path), gain] = path, envelope_at_gain(path, gain)
        while len(moved) > 96:
            moved.popitem(last=False)
    else:
        moved.move_to_end((id(path), gain))
    return held[1]


def waveform_cache_slot(asset_id: str, audio_stream: int = 0) -> str:
    """Key of one stream's waveform; the first stream keeps the asset id."""
    return str(asset_id) if int(audio_stream or 0) <= 0 else f"{asset_id}#a{int(audio_stream)}"


def waveform_db_heights(values, floor_db: float = WAVEFORM_FLOOR_DB):
    """Map bucket min/max amplitudes to display heights in [0, 1].

    1.0 (0 dBFS) draws at full amplitude, -floor_db and below draws flat.
    Digital silence (0.0) maps to 0 — genuinely silent stretches stay visibly
    silent while quiet-but-real speech (-30 dB or so) stays clearly visible.
    """
    import numpy as np

    magnitude = np.abs(values)
    db = 20.0 * np.log10(np.maximum(magnitude, 1e-5))
    return np.clip((db + float(floor_db)) / float(floor_db), 0.0, 1.0)


class TimelineWaveformLanesMixin:
    _waveform_repaint_region = None

    def _waveform_pairs(self, content_width: int):
        start = self.visible_start_ms
        end = self.visible_start_ms + self.visible_duration_ms
        sequence = sequence_of(self.project) if self.project else None
        if sequence is None or sequence.is_linear_source():
            return self.cache.read_window(start, end, content_width)
        import numpy as np
        duration = max(1, end - start)
        chunks = []
        runtime = runtime_of(self.project) if self.project else None
        visible_segments = (
            runtime.visible_segments(start, end) if runtime is not None
            else tuple(sequence.segments)
        )
        for segment in visible_segments:
            overlap_in = max(start, segment.timeline_in_ms)
            overlap_out = min(end, segment.timeline_out_ms)
            if overlap_out <= overlap_in:
                continue
            from ..timeline.media_edit_time import source_at
            source_in = round(source_at(segment, overlap_in))
            source_out = round(source_at(segment, overlap_out))
            pixels = max(1, round(content_width * (overlap_out - overlap_in) / duration))
            _level, pairs = self.cache.read_window(source_in, source_out, pixels)
            if len(pairs):
                chunks.append(pairs)
        if not chunks:
            return self.cache.read_window(0, 1, 1)
        return None, np.concatenate(chunks, axis=0)

    def waveform_cache_for_source(self, source_path: str, audio_stream: int = 0) -> WaveformCache | None:
        """Waveform of one audio stream of a source (2026-10-24: per stream)."""
        if not self.project:
            return None
        try:
            source = _resolved_source(str(source_path))
            asset = next(
                (
                    item for item in self.project.media_pool
                    if _resolved_source(str(item.canonical_source)) == source
                ),
                None,
            )
            slot = waveform_cache_slot(asset.asset_id, audio_stream) if asset is not None else ""
            cache = self.waveform_caches.get(slot) if asset is not None else None
            cache_source = _resolved_source(str(cache.metadata.source_path)) if cache is not None else ""
        except (OSError, ValueError):
            return None
        # A relink retains the asset ID, but its old waveform belongs to a
        # different source. Never let the queue mistake that cache for ready.
        if cache is not None and cache_source != source:
            self.waveform_caches.pop(slot, None)
            self.waveform_clip_keys.clear()
            return None
        return cache

    def _waveform_envelope(self, cache, source_in, source_out, pixels, left, right, rect):
        """Reuse static waveforms while only the playhead moves (no disk read)."""
        paths = getattr(self, "_waveform_envelope_cache", None)
        if paths is None:
            paths = self._waveform_envelope_cache = {}
        key = (id(cache), source_in, source_out, pixels, right-left, rect.height())
        cached = paths.get(key)
        if cached is not None:
            self._paint_envelope_hits = getattr(self, '_paint_envelope_hits', 0) + 1
            self._last_waveform_envelope_stats = cached[2]
            return QTransform.fromTranslate(left, rect.center().y()).map(cached[1])
        self._paint_envelope_misses = getattr(self, '_paint_envelope_misses', 0) + 1
        envelope_started = perf_counter()
        try:
            _level, pairs = cache.read_window(source_in, source_out, pixels)
        except (OSError, ValueError):
            return None
        if not len(pairs):
            return None
        import numpy as np
        amplitude = rect.height() * 0.36
        # Absolute dBFS display heights in [0, 1] — see waveform_db_heights.
        # The previous per-view AGC (gain = 0.72 / visible-peak) tied the
        # vertical scale to the zoom level: zoomed out the view always
        # contained the global peak, so ordinary speech collapsed to ~1px
        # ("looks like silence"), while zooming into a quiet stretch boosted
        # the same audio up to 4x. One sound must keep one visual strength.
        heights = waveform_db_heights
        stride = max(1, int(np.ceil(len(pairs) / max(1, pixels / 2))))
        # Map buckets by *time*, not by count: while a level is still filling,
        # read_window returns only the covered prefix — stretching that prefix
        # across the whole clip width used to draw covered audio at the wrong
        # positions. The uncovered tail stays blank instead of faking data.
        expected_buckets = max(
            1.0, (float(source_out) - float(source_in)) / _level.milliseconds_per_frame
        )
        x_scale = max(1.0, right - left) / expected_buckets
        indices=np.arange(0,len(pairs),stride)
        highs=heights(np.maximum.reduceat(pairs[:,1],indices))
        lows=heights(np.minimum.reduceat(pairs[:,0],indices))
        upper=[QPointF(float(i*x_scale),float(-v*amplitude)) for i,v in zip(indices,highs)]
        lower=[QPointF(float(i*x_scale),float(v*amplitude)) for i,v in zip(indices,lows)]
        if not upper:
            return None
        envelope = QPainterPath()
        envelope.addPolygon(QPolygonF(upper+list(reversed(lower))))
        envelope.closeSubpath()
        self._last_waveform_envelope_stats = dict(level=_level.level,
            milliseconds_per_bucket=_level.milliseconds_per_frame,
            buckets=len(pairs), vertices=len(upper)+len(lower),
            render_ms=round((perf_counter()-envelope_started)*1000.0, 2))
        self._trace_waveform_lod(_level, self._last_waveform_envelope_stats)
        paths[key] = (cache, envelope, self._last_waveform_envelope_stats)
        while len(paths) > 32:
            paths.pop(next(iter(paths)))
        return QTransform.fromTranslate(left, rect.center().y()).map(envelope)

    # Width of one cached waveform tile in device-independent pixels.
    WAVEFORM_TILE_PX = 1024

    def _waveform_envelope_tiles(self, cache, source_in, source_out, left, right, rect, clip_in, clip_out):
        """Envelope pieces on a fixed time grid: [(path at origin, x), ...].

        Playback follow scrolls the view every frame. Building the envelope
        for "the visible part" re-read and re-bucketed the waveform and
        created thousands of QPointF per paint (about a third of the GUI
        thread at 4x). Tiles anchored to multiples of a fixed width in
        source time stay valid while only the view moves; the bucket grid no
        longer shifts with the scroll position either. Incomplete
        (still-decoding) tiles are not cached.

        2026-10-22: tiles are kept at unit amplitude and scaled to the lane
        height here. Keyed by height, every step of a panel-divider drag
        that changed the lane height re-read the waveform from disk.
        """
        span = float(source_out) - float(source_in)
        width = float(right) - float(left)
        if span <= 0 or width <= 0:
            return []
        ms_per_px = float(f"{span / width:.5g}")
        if ms_per_px <= 0:
            return []
        tile_ms = self.WAVEFORM_TILE_PX * ms_per_px
        tiles = getattr(self, "_waveform_tile_cache", None)
        if tiles is None:
            tiles = self._waveform_tile_cache = _PeakTiles()
        to_lane = QTransform.fromScale(1.0, rect.height() * 0.36)
        # 2026-11-23 (user: the waveform keeps flickering while it loads):
        # each progressive publication is a new cache object, so every tile
        # key missed at once and missed tiles were left blank until the
        # worker rebuilt them. The last picture of a tile, keyed without the
        # cache object, now stays on screen until its replacement is ready.
        shown = getattr(self, "_waveform_tile_shown", None)
        if shown is None:
            shown = self._waveform_tile_shown = OrderedDict()
        metadata = getattr(cache, "metadata", None)
        identity = ((str(getattr(metadata, "source_path", "")), int(getattr(metadata, "audio_stream", 0) or 0))
                    if metadata is not None else id(cache))
        if getattr(cache,'published_stage',None)=='indexed':
            identity = (identity,id(cache),cache.epoch)
        pieces = []
        first = int(float(source_in) // tile_ms)
        last = int(max(float(source_in), float(source_out) - 1e-6) // tile_ms)
        damage = getattr(self, '_waveform_repaint_region', None)
        for index in range(first, last + 1):
            start = max(float(clip_in), index * tile_ms)
            end = min(float(clip_out), (index + 1) * tile_ms)
            if end <= start:
                continue
            origin = float(left) + (start - float(source_in)) / ms_per_px
            area = QRectF(origin, rect.top(), (end-start)/ms_per_px, rect.height()).toAlignedRect()
            area = area.intersected(QRectF(left, rect.top(), right-left, rect.height()).toAlignedRect())
            if damage is not None and not damage.intersects(area):
                continue
            pixels = max(1, round((end - start) / ms_per_px))
            source = cache.tile_source(start,end,pixels) if isinstance(cache,WaveformCache) else cache
            publication = getattr(cache, "publication", None)
            windows = getattr(self, "_display_wave_windows", None)
            if publication is not None and windows is not None:
                requests = windows.setdefault(publication, {})
                if requests is not None:
                    requests[(start,end,pixels)] = source
                    if len(requests) > 1024:
                        # A complex viewport may ask for many disjoint pieces.
                        # Fall back to ordinary invalidation until the next full paint.
                        windows[publication] = None
            key = (source, index, round(start, 3), round(end, 3), ms_per_px)
            locations = getattr(self, '_display_wave_rects', None)
            if locations is not None:
                locations[key] = locations.get(key, QRegion()) | QRegion(area)
            shown_key = (identity, index, round(start, 3), round(end, 3), ms_per_px)
            cached = tiles.get(key)
            partials = getattr(self, '_waveform_partial_tiles', {})
            partial = partials.get(key)
            if cached is None and partial is not None and partial[0] is cache:
                expired = partial[3] <= perf_counter()
                asynchronous = getattr(self, '_paint_geometry_cache', None) is not None
                if not expired or asynchronous:
                    cached = partial[1:3]
                if expired and asynchronous and damage is None:
                    jobs = getattr(self, '_waveform_tile_jobs', None)
                    if jobs is not None:
                        jobs[key] = (cache,start,end,max(1,round((end-start)/ms_per_px)),(end-start)/ms_per_px)
            if cached is not None:
                if key in tiles:tiles.move_to_end(key)
                self._paint_envelope_hits = getattr(self, '_paint_envelope_hits', 0) + 1
                self._last_waveform_envelope_stats = cached[1]
                path = cached[0]
            else:
                self._paint_envelope_misses = getattr(self, '_paint_envelope_misses', 0) + 1
                if getattr(self, '_paint_geometry_cache', None) is not None:
                    jobs = getattr(self, '_waveform_tile_jobs', None)
                    # Neighbouring tiles can touch the same rounded pixel.
                    # An arrival only updates pixels; submitting its tiny
                    # subset would retire the rest of the viewport's work.
                    if jobs is not None and damage is None:
                        jobs[key] = (cache,start,end,max(1,round((end-start)/ms_per_px)),(end-start)/ms_per_px)
                    previous = shown.get(shown_key)
                    if previous is None:
                        # Paint the most recent available geometry for each
                        # overlapping source interval at the new horizontal scale.
                        gaps = [(max(start,source_in),min(end,source_out))]
                        for (source_id, _, old_in, old_out, old_scale), old_path in reversed(shown.items()):
                            if source_id != identity or old_in >= end or old_out <= start or old_path.isEmpty():
                                continue
                            remaining = []
                            for lo, hi in gaps:
                                a, b = max(lo,old_in), min(hi,old_out,old_in+old_path.boundingRect().right()*old_scale)
                                if b <= a:
                                    remaining.append((lo,hi)); continue
                                clip = QPainterPath()
                                clip.addRect(QRectF((a-old_in)/old_scale,-2,(b-a)/old_scale,4))
                                scale = QTransform.fromScale(old_scale/ms_per_px,rect.height()*.36)
                                pieces.append((scale.map(_gained(self, old_path).intersected(clip)),left+(old_in-source_in)/ms_per_px))
                                if lo < a: remaining.append((lo,a))
                                if b < hi: remaining.append((b,hi))
                            gaps = remaining
                            if not gaps: break
                        continue
                    shown.move_to_end(shown_key)
                    pieces.append((to_lane.map(_gained(self, previous)), float(left) + (start - float(source_in)) / ms_per_px))
                    continue
                built = self._build_waveform_envelope(cache, start, end, max(1, round((end - start) / ms_per_px)),
                                                      (end - start) / ms_per_px, rect.height(), amplitude=1.0)
                if built is None:
                    previous = shown.get(shown_key)
                    if previous is not None:
                        pieces.append((to_lane.map(_gained(self, previous)), float(left) + (start - float(source_in)) / ms_per_px))
                    continue
                path, stats, complete = built
                if complete:
                    tiles[key] = (path, stats)
            previous = shown.get(shown_key)
            arrivals = getattr(self, '_wave_arrivals', None)
            if arrivals is not None and (previous is None or previous.isEmpty()) and not path.isEmpty() and not area.isEmpty():
                arrivals.append(area)
            if (key not in tiles and previous is not None and
                    previous.boundingRect().right() > path.boundingRect().right()):
                path = previous
            shown[shown_key] = path
            shown.move_to_end(shown_key)
            while len(shown) > 192:
                shown.popitem(last=False)
            pieces.append((to_lane.map(_gained(self, path)), float(left) + (start - float(source_in)) / ms_per_px))
        return pieces

    def _waveform_tile_ready(self, epoch, key, cache, result):
        if epoch is not self.project or result is None:
            return
        path, stats, complete = result
        if getattr(cache,'published_stage',None)=='indexed':
            if cache.link.closed or cache not in self.waveform_caches.values():
                return
            if self.waveform_state=='LOADING' and stats.get('buckets'):
                self.set_waveform_state("READY")
        if complete:
            getattr(self, '_waveform_partial_tiles', {}).pop(key, None)
            tiles = getattr(self, '_waveform_tile_cache', None)
            if tiles is None:
                self._waveform_tile_cache = tiles = _PeakTiles()
            tiles[key] = (path,stats)
        else:
            partials = getattr(self, '_waveform_partial_tiles', None)
            if partials is None:self._waveform_partial_tiles = partials = {}
            partials[key] = (cache,path,stats,perf_counter()+.12)
            while len(partials)>96:partials.pop(next(iter(partials)))
            retry = getattr(self, '_waveform_retry_timer', None)
            if retry is None:
                retry = self._waveform_retry_timer = QTimer(self)
                retry.setSingleShot(True)
                retry.timeout.connect(lambda:self._media_refinement_ready(throttle=True, scope="waveform"))
            if not retry.isActive():
                retry.start(140)
        region = getattr(self, '_display_wave_rects', {}).get(key)
        if region is not None:
            self._media_refinement_ready(throttle=True, scope="waveform", region=region)

    def _build_waveform_envelope(self, cache, source_in, source_out, pixels, width, height, *, amplitude=None):
        """Envelope polygon at x=0..width, y around 0 (same drawing as before).

        ``amplitude`` overrides the lane-height scale (1.0 = unit tiles).
        """
        envelope_started = perf_counter()
        try:
            _level, pairs = cache.read_window(source_in, source_out, pixels)
        except (OSError, ValueError):
            return None
        from .waveform_tiles import window_complete
        complete = window_complete(cache, _level, source_in, source_out, len(pairs))
        if not len(pairs):
            if complete:
                stats = dict(level=_level.level,milliseconds_per_bucket=_level.milliseconds_per_frame,
                    buckets=0,vertices=0,render_ms=(perf_counter()-envelope_started)*1000)
                self._last_waveform_envelope_stats = stats
                return QPainterPath(),stats,True
            return None
        import numpy as np
        amplitude = height * 0.36 if amplitude is None else float(amplitude)
        heights = waveform_db_heights
        stride = max(1, int(np.ceil(len(pairs) / max(1, pixels / 2))))
        indices = np.arange(0, len(pairs), stride)
        highs = heights(np.maximum.reduceat(pairs[:, 1], indices)).tolist()
        lows = heights(np.minimum.reduceat(pairs[:, 0], indices)).tolist()
        # Each bucket at its own source time, outer edges included: a stream that starts after the window
        # (a dub track 3 s into the file) begins at its origin, and two tiles meet without a gap that looks
        # like a cut in the sound (2026-10-24, 2026-12-18).
        from .waveform_tiles import bucket_geometry
        middles, first_x, last_x = bucket_geometry(cache, _level, source_in, source_out, width, len(pairs), indices)
        xs = [first_x, *middles.tolist(), last_x]
        highs = [highs[0], *highs, highs[-1]]
        lows = [lows[0], *lows, lows[-1]]
        upper = [QPointF(x, -v * amplitude) for x, v in zip(xs, highs)]
        lower = [QPointF(x, v * amplitude) for x, v in zip(xs, lows)]
        envelope = QPainterPath()
        envelope.addPolygon(QPolygonF(upper + list(reversed(lower))))
        envelope.closeSubpath()
        stats = dict(level=_level.level, milliseconds_per_bucket=_level.milliseconds_per_frame,
                     buckets=len(pairs), vertices=len(upper) + len(lower),
                     render_ms=round((perf_counter() - envelope_started) * 1000.0, 2))
        self._last_waveform_envelope_stats = stats
        self._trace_waveform_lod(_level, stats)
        return envelope, stats, complete

    def _trace_waveform_lod(self, level, stats: dict) -> None:
        """Log LOD selection only on change or slow rebuilds — zoom stays cheap to diagnose."""
        signature = (level.file, int(level.frames))
        slow = float(stats.get('render_ms') or 0.0) > 30.0
        last = getattr(self, '_waveform_lod_last', None)
        if signature == last and not slow:
            return
        self._waveform_lod_last = signature
        try:
            from ..diagnostics.runtime_trace import GLOBAL_STUDIO_TRACE
            GLOBAL_STUDIO_TRACE.emit("WaveformLOD", {
                "level": int(level.level), "level_file": level.file,
                "level_frames": int(level.frames),
                "milliseconds_per_bucket": round(float(level.milliseconds_per_frame), 2),
                "buckets": int(stats.get('buckets') or 0),
                "vertices": int(stats.get('vertices') or 0),
                "render_ms": float(stats.get('render_ms') or 0.0),
            })
        except Exception:
            pass

    def _audio_lane_caption(self, track):
        """Second header line of a lane playing one stream of a multi-track source."""
        if track is None or not self.project:
            return None
        from ..media.audio_streams import asset_streams, stream_caption, stream_by_ordinal
        # The label uses only the first resolved source. The tooltip still
        # lists every source. At equal start times lane_sources orders by ID.
        assets = {asset.asset_id: asset for asset in self.project.media_pool}
        first = None
        for clip in track.clips:
            if first is not None and clip.timeline_in_ms > first.timeline_in_ms and not self._clip_drag:
                break  # committed AudioTrack.validate sorts by start time
            if clip.asset_id in assets and (first is None or
                    (clip.timeline_in_ms, clip.id) < (first.timeline_in_ms, first.id)):
                first = clip
        if first is None:
            return None
        asset = assets[first.asset_id]
        record = stream_by_ordinal(asset, int(first.stream_index))
        if record is None or (getattr(track, 'stream_ordinal', -1) < 0 and len(asset_streams(asset)) < 2):
            return None
        return stream_caption(record)

    def audio_lane_tooltip(self, audio_id: str) -> str:
        """Full name, language, channels, length and indexes of one lane."""
        track = next((t for t in self.project.audio_tracks if t.id == audio_id), None) if self.project else None
        if track is None:
            return ''
        from ..timeline.audio_stream_lanes import lane_sources
        from ..media.audio_streams import stream_by_ordinal, stream_details, stream_label
        lines = []
        for asset, ordinal in lane_sources(self.project, track):
            record = stream_by_ordinal(asset, ordinal)
            if record is None:
                continue
            lines.append(f"{Path(asset.canonical_source).name}\n{stream_label(record)}")
            lines.extend(str(line) for line in stream_details(record))
        if not lines:
            return ''
        if track.muted:
            lines.append(str(tr('此音轨已静音：播放和导出听不到它，仍可试听和识别')))
        return "\n".join(lines)

    def _paint_audio_lane_label(self, painter, palette, audio_id, track, rect) -> None:
        # 2026-11-23 (header draft B): [A2] 音轨 on the shared card, the volume (once on the
        # waveform) under it since the lock took its place beside it (2026-12-23);
        # the name or language of a stream replaces 音轨 when there is one (its number is in the tooltip).
        from .timeline_track_gain import shown_gain

        caption = str(self._audio_lane_caption(track) or '').rpartition('｜')[2]
        toggle = self._stream_toggle_rect(audio_id, rect)
        right = button_rect('audio', 'muted', rect).left() - 6
        # A lane made by a tool (separated stems, a dub) has a long id nobody should read: 「A」 and its own name.
        numbered = len(str(audio_id)) <= 4
        x = paint_track_tag(painter, palette, str(audio_id) if numbered else 'A', CONTENT_LEFT, rect.center().y()) + 7
        if not caption and not numbered and track is not None:
            caption = re.sub(r'^\W+', '', track.name)         # without its coloured dot
        try:
            gain = f"{shown_gain(self, audio_id):+.1f} dB" if self.project else ""
        except (KeyError, ValueError, AttributeError):
            gain = ""
        if not numbered and gain == '+0.0 dB':
            gain = ''                                           # its name needs the room
        if toggle.isNull() or rect.height() >= self.AUDIO_TWO_LINES:
            # The fold button of further streams stands on the second line, and in a low row instead of the name.
            paint_track_title(painter, palette, x, right, rect, caption or tr("音轨"),
                              second_line=gain if toggle.isNull() else ' ', two_lines_from=self.AUDIO_TWO_LINES)
        if not toggle.isNull():
            video_id = next((g.video_track_id for g in self.project.av_track_groups
                             if g.audio_track_id == audio_id and g.video_track_id), '')
            collapsed = self.stream_lanes_collapsed(video_id)
            hovered = self._hover_header_action == (f"audio:{audio_id}", 'streams')
            painter.save()
            if hovered:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(palette.header_hover))
                painter.drawRoundedRect(toggle, 4, 4)
            icon_box = QRectF(toggle.left() + 3, toggle.center().y() - 6, 12, 12).toRect()
            paint_cached_icon(painter, 'fa5s.chevron-right' if collapsed else 'fa5s.chevron-down',
                              palette.header_icon, icon_box, state='hover' if hovered else 'normal')
            count_font = QFont(painter.font())
            count_font.setPointSize(8)
            weighted_font(count_font, 700)
            painter.setFont(count_font)
            painter.setPen(QColor(palette.header_icon))
            painter.drawText(QRectF(toggle.left() + 16, toggle.top(), toggle.width() - 18, toggle.height()),
                             Qt.AlignmentFlag.AlignVCenter, f"+{len(self._stream_lanes(video_id))}")
            painter.restore()

    def _paint_linked_audio_tracks(
        self,
        painter: QPainter,
        palette: TimelinePalette,
    ) -> None:
        if not self.audio_layers_visible:
            return
        rects = self._audio_track_rects()
        from .timeline_lane_target import painting_snapshot
        snapshot = painting_snapshot(self._clip_drag)
        tracks = {track.id: track for track in (snapshot[1] if snapshot else self.project.audio_tracks)} if self.project else {}
        assets = {asset.asset_id: asset for asset in self.project.media_pool} if self.project else {}
        linked_groups = {group.id for group in self.project.av_track_groups if group.linked} if self.project else set()
        pictures = None
        visible_start = int(self.visible_start_ms)
        visible_end = visible_start + int(self.visible_duration_ms)
        changed = getattr(self, '_waveform_repaint_region', None)
        in_header = self._patch_needs_headers() and (
            changed is None or changed.boundingRect().left() < self.TRACK_HEADER_WIDTH)
        source_caches = {}
        from ..timeline.studio_track_gain import audio_track_locked
        from ..timeline.clip_time_mapper import project_to_source
        solos = tracks_with_solo(self.project) if self.project and in_header else ()
        painter.save()
        for audio_id, rect in rects.items():
            if rect.bottom() < 0 or rect.top() >= self.height() or not self._patch_intersects(rect):
                continue
            row_damage = None
            if changed is not None:
                row_damage = changed.intersected(rect.adjusted(0, -1, self._render_extra_px, 1).toAlignedRect())
                if row_damage.isEmpty():
                    continue
            # Retain the empty-lane grid; each real audio clip owns its fill.
            track = tracks.get(audio_id)
            muted = bool(track and track.muted)
            locked = bool(in_header and track and audio_track_locked(self.project, audio_id))
            if in_header:
                self._paint_audio_lane_label(painter, palette, audio_id, track, rect)
            soloed = audio_id in solos
            for action, icon_name in (
                ("muted", "fa5s.volume-mute" if muted else "fa5s.volume-up"),
                ("solo", "S"),
                ("locked", "fa5s.lock" if locked else "fa5s.unlock"),
                ("delete", "fa5s.trash-alt"),
            ) if in_header else ():
                active = (self._hover_header_action == (f"audio:{audio_id}", action)
                          or action == 'muted' and muted or action == 'solo' and soloed or action == 'locked' and locked)
                paint_button(painter, palette, 'audio', action, rect, icon_name,
                             active=active, solo=action == 'solo' and soloed,
                             disabled=action == 'delete' and locked)
            if track is None or not track.enabled or not track.clips:
                # 四十五轮（agy 两轮评审）：空轨不再画文字提示（228px 轨头放不下
                # 三个字，曾先后与图标穿模/被截断）——整行半透明压暗表达空态。
                # 四十七轮 agy 评审：压暗只覆盖泳道画布，轨头列（0~228px）保持
                # 与其它轨头一致的浅底——整列米白里一块黑=轨道控制列"被挖走"。
                painter.fillRect(
                    QRectF(
                        self.TRACK_HEADER_WIDTH,
                        rect.top(),
                        self._content_right() - self.TRACK_HEADER_WIDTH,
                        rect.height(),
                    ),
                    QColor(0, 0, 0, 90),
                )
                painter.drawLine(self.TRACK_HEADER_WIDTH, round(rect.bottom()), self._content_right(), round(rect.bottom()))
                continue

            painter.save()
            painter.setClipRect(QRectF(
                self.TRACK_HEADER_WIDTH,
                rect.top(),
                self._content_right() - self.TRACK_HEADER_WIDTH,
                rect.height(),
            ))
            # 2026-12-17 (draft D): flush cards in the source's tint, the waveform in its colour, a
            # crease at every cut; sound on its own carries its name above the waveform, sound that
            # follows a picture leaves the name to the picture (``audio_clip_trim.owner``'s rule).
            from .media_clip_folder import (CREASE_THIN, card_band, clip_shape, format_clip_duration, media_colors,
                                            paint_audio_card, paint_clip_name, paint_cut_crease)
            card_top, card_height = card_band(rect)

            def follows_picture(item):
                nonlocal pictures
                key = item.linked_video_clip_id
                if not key or (item.link_group_id not in linked_groups and track.stream_ordinal < 0):
                    return False
                # Followers normally share one interval with their picture.
                # Detached timing and drag previews still resolve by exact ID.
                if pictures is None:
                    if any(_aligned_picture(lane.clips, item, key) is not None for lane in self.project.video_tracks):
                        return True
                    pictures = {clip.id for lane in self.project.video_tracks for clip in lane.clips}
                return key in pictures

            colors_for_asset = {}
            def clip_colors(item):
                if item.asset_id not in colors_for_asset:
                    item_asset = assets.get(item.asset_id)
                    colors_for_asset[item.asset_id] = media_colors(
                        palette, item_asset.canonical_source if item_asset else item.asset_id,
                        offline=item_asset is None or bool(item_asset.offline))
                return colors_for_asset[item.asset_id]

            cuts = []
            short_rates = []
            from .timeline_track_gain import shown_gain
            lane_gain = shown_gain(self, str(audio_id)) if self.project else 0.
            content_right = self._content_right()
            first_cut = self._x_to_time(self.TRACK_HEADER_WIDTH - 20) - 1
            last_cut = self._x_to_time(content_right + 20) + 1
            damage = getattr(self, '_partition_time_window', None)
            if row_damage is not None:
                # Preserve the original clip geometry and source grid. Include
                # both sides of a cut, whose crease extends one pixel each way.
                bounds = row_damage.boundingRect()
                damage = (self._x_to_time(bounds.left() - 2) - 1,
                          self._x_to_time(bounds.right() + 3) + 1)
            if damage is not None:
                first_cut, last_cut = max(first_cut, damage[0]), min(last_cut, damage[1])
            # Include neighbours beyond both viewport edges for flush corners
            # and creases. A detached drag snapshot has no committed index.
            clips = track.clips
            if not snapshot and len(clips) > 64:
                from ..timeline.native_intervals import media
                window = media(self, track, first_cut - 1, last_cut + 1)
                if window is not None:
                    clips = window
                else:
                    from ..timeline.media_lane_index import index_for
                    clips = index_for(self.project, track).window(first_cut - 1, last_cut + 1)
            by_out = {int(item.timeline_out_ms): item for item in clips}
            by_in = {int(item.timeline_in_ms): item for item in clips}
            for clip in clips:
                if not first_cut <= clip.timeline_in_ms <= last_cut:
                    continue
                previous = by_out.get(int(clip.timeline_in_ms))
                x = self._time_to_x(clip.timeline_in_ms)
                if previous is None or previous is clip or x < self.TRACK_HEADER_WIDTH - 20 or x > content_right + 20:
                    continue
                cuts.append((x, min(x - self._time_to_x(previous.timeline_in_ms),
                                    self._time_to_x(clip.timeline_out_ms) - x) < CREASE_THIN))
            for clip in clips:
                overlap_in = max(visible_start, int(clip.timeline_in_ms))
                overlap_out = min(visible_end, int(clip.timeline_out_ms))
                if damage is not None and (overlap_out < damage[0] or overlap_in > damage[1]):
                    continue
                if overlap_out <= overlap_in:
                    continue
                if row_damage is not None and not row_damage.intersects(QRectF(
                        self._time_to_x(overlap_in) - 2, rect.top(),
                        self._time_to_x(overlap_out) - self._time_to_x(overlap_in) + 4,
                        rect.height()).toAlignedRect()):
                    continue
                asset = assets.get(clip.asset_id)
                colors = clip_colors(clip)
                previous = by_out.get(int(clip.timeline_in_ms))
                following = by_in.get(int(clip.timeline_out_ms))
                previous = None if previous is clip else previous
                following = None if following is clip else following
                shape = clip_shape(
                    self._time_to_x(clip.timeline_in_ms), self._time_to_x(clip.timeline_out_ms),
                    card_top, card_height, self.TRACK_HEADER_WIDTH, self._content_right(),
                    flush_left=previous is not None, flush_right=following is not None)
                silhouette = shape.path()
                paint_audio_card(painter, shape, colors)
                independent = not follows_picture(clip)
                named = independent and paint_clip_name(
                    painter, shape, colors, speed_label(asset.display_name if asset else tr('素材缺失'),
                                                        clip.playback_rate),
                    format_clip_duration(clip.timeline_out_ms - clip.timeline_in_ms),
                    self.TRACK_HEADER_WIDTH, self._content_right(), shade=False)
                if independent and not named and clip.playback_rate != 1.:
                    short_rates.append((shape.body, colors, clip.playback_rate))
                # Under its name the waveform has the rest of the card to itself.
                wave = QRectF(rect.left(), card_top + 14, rect.width(), card_height - 14) if named else rect
                painter.save()
                painter.setClipPath(silhouette, Qt.ClipOperation.IntersectClip)
                # Each lane draws its own stream, never another lane's copy.
                if asset is None:
                    painter.restore()
                    continue
                source_in = project_to_source(clip, overlap_in)
                source_out = (clip.source_out_ms if overlap_out == clip.timeline_out_ms
                              else project_to_source(clip, overlap_out))
                left = max(self.TRACK_HEADER_WIDTH, self._time_to_x(overlap_in))
                right = min(self._content_right(), self._time_to_x(overlap_out))
                if self.spectrogram_visible and self._spectrogram_tiles is not None:
                    self._spectrogram_tiles.paint(painter, asset, clip.stream_index,
                                                 source_in, source_out, left, right, rect)
                cache = None
                if self.waveform_visible:
                    slot = (asset.canonical_source, clip.stream_index)
                    if slot not in source_caches:
                        source_caches[slot] = self.waveform_cache_for_source(*slot)
                    cache = source_caches[slot]
                center = wave.center().y()
                if self.waveform_visible:
                    guide = QColor(colors.ink)
                    guide.setAlphaF(0.35)
                    painter.setPen(QPen(guide, 1.0))
                    painter.drawLine(round(left), round(center), round(right), round(center))
                if cache is None:
                    painter.restore()
                    continue
                self.waveform_clip_keys[clip.id] = clip_waveform_cache_key(
                    asset.fingerprint,
                    clip.stream_index,
                    source_in,
                    source_out,
                )
                self._waveform_gain_db = (lane_gain + float(getattr(clip, 'gain_db', 0.) or 0.)
                                          + (getattr(self, '_clip_gain_previews', None) or {}).get(clip.id, 0.))
                pieces = self._waveform_envelope_tiles(
                    cache, source_in, source_out, left, right, wave,
                    int(clip.source_in_ms), int(clip.source_out_ms))
                if not pieces:
                    painter.restore()
                    continue
                metadata = getattr(cache, "metadata", None)
                decoded_x = right
                if metadata is not None and bool(getattr(metadata, "incomplete", False)):
                    coverage = float(getattr(metadata, "coverage_end_ms", 0) or 0)
                    span = max(1e-6, float(source_out) - float(source_in))
                    decoded_x = max(left, min(right, left + (coverage - float(source_in)) * (right - left) / span))
                detail = QColor(colors.ink)
                detail.setAlphaF(0.88 if palette.dark else 0.72)
                overview = QColor(colors.ink)
                overview.setAlphaF(0.28)
                painter.setPen(Qt.PenStyle.NoPen)
                # The min/max envelope already samples physical-width bins.
                # Coverage antialiasing of its dense zig-zag polygon dominates
                # every zoom paint; keep pixel coverage exact for this raster.
                antialias = painter.testRenderHint(QPainter.RenderHint.Antialiasing)
                painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
                for brush, span_left, span_right in ((detail, left, decoded_x), (overview, decoded_x, right)):
                    if span_right - span_left < 0.5:
                        continue
                    painter.save()
                    painter.setClipRect(QRectF(span_left, rect.top(), span_right - span_left, rect.height()),
                                        Qt.ClipOperation.IntersectClip)
                    painter.setBrush(brush)
                    for path, origin_x in pieces:
                        painter.translate(origin_x, center)
                        painter.drawPath(path)
                        painter.translate(-origin_x, -center)
                    painter.restore()
                counted=self._count_paint_item('waveform_items', bounds=rect)
                stats=getattr(self, '_paint_item_counts', None)
                if stats is not None and counted:
                    stats.setdefault('waveforms', []).append(dict(self._last_waveform_envelope_stats))
                painter.setRenderHint(QPainter.RenderHint.Antialiasing, antialias)
                painter.restore()
            for body, colors, rate in short_rates:
                _compact_speed(painter, body, colors, rate, self.TRACK_HEADER_WIDTH, content_right)
            for x, thin in cuts:
                if self.TRACK_HEADER_WIDTH <= x <= content_right:
                    paint_cut_crease(painter, palette, x, card_top, card_height, thin=thin)
            painter.restore()
            painter.setPen(QPen(mix(palette.grid_minor, palette.background, 0.4), 1))
            painter.drawLine(0, round(rect.bottom()), self._content_right(), round(rect.bottom()))
        painter.restore()
        from .timeline_track_gain import paint
        paint(self, painter)
        if self.waveform_visible and self.waveform_state == "LOADING" and self.waveform_message:
            first_rect = next(iter(rects.values()), None)
            if first_rect is not None:
                message_font = painter.font()
                message_font.setPointSize(9)
                painter.setFont(message_font)
                painter.setPen(QColor(palette.waveform_header_text))
                painter.drawText(
                    QRectF(
                        self.TRACK_HEADER_WIDTH + 12,
                        first_rect.top(),
                        self._content_right() - self.TRACK_HEADER_WIDTH - 24,
                        first_rect.height(),
                    ),
                    Qt.AlignmentFlag.AlignVCenter,
                    self.waveform_message,
                )
