"""Read-only bridge from published Studio rows to the native interval index.

A long document can expose lazy translated suffixes after a ripple. Asking it
to expand every affected ID would destroy that property. Bind the displayed
time range and a margin, extend it on demand, and only send changes. A fitted
overview binds the complete document. No command, file or clock lives here.
"""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections import defaultdict
from itertools import accumulate, pairwise
from math import floor
from operator import attrgetter
from pathlib import Path

from ..projects.document_read import read_value
from ..timeline.audio_keyframes import track_curve
from ..timeline.studio_edit_sequence import sequence_of
from ..timeline.studio_track_gain import MAX_GAIN_DB, MIN_GAIN_DB
from .timeline_waveform_lanes import waveform_cache_slot

DIGIT, ORIGINAL, TRANSLATION, VIDEO, AUDIO, THUMB, MARKER = range(7)
PREFIX = {ORIGINAL: 's:', VIDEO: 'v:', AUDIO: 'a:'}


def _coverage(timeline):
    """One extra time window in each direction, with a floor for fine zoom."""
    start, length = timeline.visible_start_ms, timeline.visible_duration_ms
    extra = max(15_000, length)
    return max(0, start - extra), min(timeline._duration_ms(), start + length + extra)


def _fits(bounds, timeline):
    return (
        bounds is not None
        and bounds[0] <= max(0, timeline.visible_start_ms)
        and bounds[1] >= min(timeline._duration_ms(), timeline.visible_start_ms + timeline.visible_duration_ms)
    )


def _caption_rows(timeline, bounds):
    tree = getattr(timeline, '_caption_tree', None)
    if tree is not None:
        return tree.query_range(*bounds)
    return timeline._cues_intersecting(*bounds)


def _caption_token(timeline):
    tree = getattr(timeline, '_caption_tree', None)
    return (
        id(tree if tree is not None else timeline._cues_by_start),
        getattr(timeline, '_indexed_caption_token', None),
        timeline.bilingual,
        timeline.subtitle_target_language,
    )


def _media_token(timeline):
    project = timeline.project
    state = getattr(project, '_studio_state_runtime', None)
    return (
        getattr(state, 'playback_revision', None),
        tuple(
            (id(track.clips), len(track.clips), track.id)
            for tracks in (project.video_tracks, project.audio_tracks)
            for track in tracks
        ),
    )


def _curve_points(project, key):
    curve = track_curve(project, key)
    # Preserve the original curve's interpolation when sampled for display.
    times = set(curve.times)
    for a, b in zip(curve.points, curve.points[1:]):
        if a.interpolation == 'hold':
            times.add(b.time_ms - 1)
        elif a.interpolation == 'smooth':
            times.update(a.time_ms + i * (b.time_ms - a.time_ms) // 16 for i in range(1, 16))
    return [(t, (curve.at(t) - MIN_GAIN_DB) / (MAX_GAIN_DB - MIN_GAIN_DB)) for t in sorted(times)]


class TimelineProjection:
    """Caches the correspondence with one document, never an undo snapshot."""

    def __init__(self, canvas):
        self.canvas = canvas
        self.owner = None
        self.caption_token = self.media_token = self.marker_token = None
        self.caption_bounds = self.media_bounds = None
        self.caption_keys = {}
        self.media = {}
        self.columns = {}
        self.identities = {}
        self.visible_assets = set()
        self.soft_thumbnails = {}
        self.media_titles = {}
        self.assets = {}
        self.wave_tokens = {}
        self.translations = {}
        self.marker_titles = {}
        self.dirty = set()
        self.preview = set()
        self.selection = None
        self.selection_input = self.feedback = None
        self.revision = 0
        self.reset_titles = False
        self.media_dirty = False

    def reset(self, project):
        canvas = self.canvas
        canvas.clear()
        self.__init__(canvas)
        self.owner = project

    def published(self, timeline, previous, ids):
        """Only a bounded, adjacent change can reuse the rest of the index."""
        if (
            self.caption_token
            and self.caption_token[0] == id(previous)
            and ids is not None
            and isinstance(ids, (set, frozenset, list, tuple))
            and len(ids) <= 512
        ):
            self.dirty.update(ids)
            self.caption_token = _caption_token(timeline)
        else:
            self.caption_token = None

    def current(self, timeline):
        return (
            self.owner is timeline.project
            and self.caption_token == _caption_token(timeline)
            and not self.dirty
            and not self.preview
            and not timeline._timing_preview
            and _fits(self.caption_bounds, timeline)
        )

    def _sync_captions(self, timeline):
        token = _caption_token(timeline)
        changed = self.caption_token != token
        draft = timeline._timing_preview
        dirty = self.dirty | self.preview | draft.keys()
        if self.reset_titles or changed:
            self.canvas.invalidate(ORIGINAL)
            self.canvas.invalidate(TRANSLATION)
        if changed or dirty or self.reset_titles:
            self.translations = (
                (read_value(timeline.project, 'generation_metadata', 'translations', {}) or {})
                if timeline.bilingual
                else {}
            )
        if self.reset_titles and not changed:
            dirty.update(
                key for key, entry in self.caption_keys.items() if entry[3] != bool(self.translations.get(key))
            )
        self.reset_titles = False
        old = self.caption_keys
        full = changed or not _fits(self.caption_bounds, timeline)
        if not full and not dirty:
            return
        if full:
            self.caption_bounds = _coverage(timeline)
            rows = _caption_rows(timeline, self.caption_bounds)
            new = {
                c.id: (c.speaker_id, int(c.start_ms), int(c.end_ms), bool(self.translations.get(c.id)))
                for c in rows
            }
        else:
            # Work in place, copying only the keys involved in the edit.
            new = old
            old = {key: new[key] for key in dirty if key in new}
        for key in dirty:
            row = draft.get(key) or timeline._timeline_cue_by_id.get(key)
            if row is None or row.end_ms <= self.caption_bounds[0] or row.start_ms >= self.caption_bounds[1]:
                new.pop(key, None)
            else:
                new[key] = (row.speaker_id, int(row.start_ms), int(row.end_ms), bool(self.translations.get(key)))
        additions, removals = defaultdict(list), defaultdict(list)
        for key, (speaker, *_) in old.items():
            if key not in new or new[key][0] != speaker:
                removals[speaker].append(key)
        for key in new if full else dirty:
            data = new.get(key)
            if data is not None and (key in dirty or old.get(key) != data):
                speaker, a, b, translated = data
                if b > a:
                    additions[speaker].append((key, a, b, translated))
                elif key in old:
                    removals[old[key][0]].append(key)
        for speaker in additions.keys() | removals.keys():
            self.canvas.lane('s:' + speaker, additions[speaker], removals[speaker], [], False)
        self.caption_keys = new
        self.revision += 1
        self.caption_token = token
        self.dirty.clear()
        self.preview = set(draft)

    def _sync_media(self, timeline):
        token = _media_token(timeline)
        if token == self.media_token and not self.media_dirty and _fits(self.media_bounds, timeline):
            return
        project = timeline.project
        self.media_bounds = _coverage(timeline)
        if self.media_dirty or self.media_token != token:
            self.columns.clear()
        assets = {item.asset_id: item for item in project.media_pool}
        paths = {key: str(item.canonical_source) for key, item in assets.items() if not item.offline}
        if paths != self.assets:
            self.canvas.invalidate(THUMB)
            self.canvas.invalidate(VIDEO)
            self.assets = paths
            self.soft_thumbnails.clear()
            self.identities.clear()
        if self.media_dirty:
            self.canvas.invalidate(VIDEO)
        self.media_titles.clear()
        self.visible_assets.clear()
        live = set()
        for kind, tracks in ((VIDEO, project.video_tracks), (AUDIO, project.audio_tracks)):
            for track in tracks:
                lane = PREFIX[kind] + track.id
                live.add(lane)
                old = self.media.get(lane, {})
                rows = self._bound_clips(lane, track.clips)
                new, patches, sources, cleared = {}, [], [], []
                for clip in rows:
                    a, b = int(clip.timeline_in_ms), int(clip.timeline_out_ms)
                    if a >= b:
                        continue
                    source = clip.asset_id
                    asset = assets.get(source)
                    if kind == AUDIO:
                        source = waveform_cache_slot(source, clip.stream_index)
                    else:
                        self.media_titles[lane, clip.id] = (
                            str(asset.display_name or Path(asset.canonical_source).name) if asset else str(clip.id)
                        )
                        if source not in paths:
                            source = ''
                        else:
                            self.visible_assets.add(source)
                    src = (
                        source,
                        float(clip.source_in_ms),
                        float(clip.source_out_ms),
                        float(getattr(clip, 'gain_db', 0.0) or 0.0),
                    )
                    value = (a, b, src, clip)
                    new[clip.id] = value
                    if clip.id not in old or value[:3] != old[clip.id][:3]:
                        patches.append((clip.id, a, b, False))
                        # A generated title or still may have no source timeline.
                        if src[2] > src[1]:
                            sources.append((clip.id, *src))
                        elif clip.id in old:
                            cleared.append(clip.id)
                removed = list(old.keys() - new.keys()) + cleared
                if removed or patches:
                    self.canvas.lane(lane, patches, removed, sources, False)
                if kind == AUDIO:
                    self.canvas.curve(lane, _curve_points(project, track.id))
                self.media[lane] = new
        for name in self.media.keys() - live:
            self.canvas.drop_lane(name)
            del self.media[name]
        self.media_token = token
        self.media_dirty = False

    def _bound_clips(self, lane, clips):
        """Find a padded slice without building an unrelated audio playback plan.

        The project normally orders clips at validation. Keep the original
        input order for overlap precedence even for imported unsorted lanes.
        """
        if len(clips) <= 256:
            return clips
        if lane not in self.columns:
            starts = tuple(map(attrgetter('timeline_in_ms'), clips))
            if any(a > b for a, b in pairwise(starts)):
                self.columns[lane] = None
            else:
                ends = tuple(accumulate(map(attrgetter('timeline_out_ms'), clips), max))
                self.columns[lane] = starts, ends
        columns = self.columns[lane]
        low, high = self.media_bounds
        if columns is None:
            return (c for c in clips if c.timeline_in_ms < high and c.timeline_out_ms > low)
        starts, ends = columns
        first, stop = bisect_right(ends, low), bisect_left(starts, high)
        return (row for row in clips[first:stop] if row.timeline_out_ms > low)

    def check_filmstrip(self, t):
        cache = t._thumbnails
        if not t.filmstrip_visible:
            if cache.views:
                cache.set_view([])
            return
        for asset in self.visible_assets:
            path = self.assets.get(asset)
            if not path:
                continue
            key = cache.identity(path)
            if self.identities.get(asset, key) != key:
                self.canvas.invalidate(THUMB)
                self.soft_thumbnails.clear()
            self.identities[asset] = key
        for key, request in tuple(self.soft_thumbnails.items()):
            if key in cache.memory:
                self.canvas.forget(request)
                del self.soft_thumbnails[key]

    def _sync_waves(self, timeline):
        # The cache owns decoding, per-stream identity and the origin. Use its
        # reader once per publication. Never open a media file from the canvas.
        available = {}
        for slot, cache in tuple(timeline.waveform_caches.items()):
            meta = cache.metadata
            if timeline.waveform_cache_for_source(meta.source_path, getattr(meta, 'audio_stream', 0)) is not cache:
                continue
            token = cache, getattr(meta, 'coverage_end_ms', 0), getattr(meta, 'duration_ms', 0)
            old = self.wave_tokens.get(slot)
            if old and old[0] == token:
                available[slot] = old
                continue
            origin = float(getattr(meta, 'sample_timeline_origin_ms', 0) or 0)
            end = int(meta.duration_ms + max(0, origin))
            # Cap per-asset storage at a little over a six-hour 16 ms cache.
            if not end or not getattr(meta, 'levels', ()):
                self.canvas.drop_wave(slot)
                continue
            try:
                publication = getattr(cache, 'publication', None)
                if old and publication is not None and publication is old[1] and origin == old[2]:
                    # Publication is a lease on an append-only pyramid. Only
                    # reuse a prefix at the identical resolution and origin.
                    first = old[5]
                    finest = cache.choose_level(floor(origin), end, 3_000_000)
                    if (finest.file, finest.milliseconds_per_frame) == old[3:5] and finest.frames >= first:
                        at = origin + first * old[4]
                        level, tail = cache.read_window(at, end, 3_000_000)
                        if (
                            level.file == finest.file
                            and cache.window_first_ms(level, at) == at
                            and first + len(tail) <= level.frames
                        ):
                            if len(tail):
                                self.canvas.append_wave(slot, first, tail.astype('<f4', copy=False).tobytes('C'))
                            available[slot] = (token, *old[1:5], first + len(tail))
                            continue
                level, pairs = cache.read_window(floor(origin), end, 3_000_000)
            except (OSError, ValueError):
                self.canvas.drop_wave(slot)
                continue
            if len(pairs):
                self.canvas.wave(
                    slot, origin, level.milliseconds_per_frame, pairs.astype('<f4', copy=False).tobytes('C')
                )
                available[slot] = (
                    token,
                    publication,
                    origin,
                    getattr(level, 'file', None),
                    level.milliseconds_per_frame,
                    len(pairs),
                )
            else:
                self.canvas.drop_wave(slot)
        for slot in self.wave_tokens.keys() - available.keys():
            self.canvas.drop_wave(slot)
        self.wave_tokens = available

    def _sync_markers(self, timeline, palette):
        sequence = sequence_of(timeline.project)
        marks = (
            [(m.time_ms, 'm:' + m.id, str(m.label), palette.clip_selected_border) for m in sequence.markers]
            if sequence
            else []
        )
        bar = timeline.project.studio_state.get('chapter_bar') or {}
        if isinstance(bar, dict):
            marks.extend(
                (
                    int(row['start_ms']),
                    'ch:' + str(i),
                    str(row.get('title') or row.get('label') or ''),
                    palette.playhead,
                )
                for i, row in enumerate(bar.get('chapters', ()))
                if isinstance(row, dict) and isinstance(row.get('start_ms'), (int, float))
            )
        if self.marker_token != marks:
            from PySide6.QtGui import QColor

            self.marker_titles = {key: label for _, key, label, _ in marks}
            self.canvas.markers([(time, key, QColor(color).rgba()) for time, key, _, color in marks])
            self.marker_token = marks

    def _sync_selection(self, t):
        from ..timeline.selection_scope import SelectionMode

        grips = [t._resize_hover] if t._resize_hover else []
        if t._drag and t._drag[1] in ('left', 'right'):
            grips.append(t._drag[:2])
        if t._drag and t._drag[1] == 'roll':
            grips.extend(((t._roll_pair[0], 'right'), (t._roll_pair[1], 'left')))
        feedback = getattr(t, 'active_cue_ids', frozenset()), tuple(grips)
        if self.feedback != feedback:
            self.canvas.feedback(list(feedback[0]), [(key, side == 'right') for key, side in grips])
            self.feedback = feedback
        scope = t.selection_scope
        signature = (
            scope,
            t.selected_id,
            self.revision if scope.mode == SelectionMode.ROW_RANGE else None,
            t.active_subtitle_layer,
            frozenset(t.translation_selected_ids),
            t._media_selection_key(),
        )
        if signature == self.selection_input:
            return
        self.selection_input = signature
        original = scope.explicit_ids
        if scope.mode == SelectionMode.ROW_RANGE:
            original = frozenset(
                key for key in self.caption_keys if scope.contains(key, row=t._timeline_row_by_id.get(key))
            )
        if t.selected_id:
            original = original | {t.selected_id}
        translated = (
            frozenset(t.translation_selected_ids) if t.active_subtitle_layer == 'translation' else frozenset()
        )
        videos = frozenset(t.selected_segment_ids) | ({t.selected_video_clip_id, t.selected_segment_id} - {''})
        ids = (original, translated, videos, frozenset(t.selected_audio_clip_ids))
        key = scope.mode == SelectionMode.ALL, ids, t.selected_id
        if key != self.selection:
            self.canvas.selection(key[0], [list(group) for group in ids], t.selected_id)
            self.selection = key

    def sync(self, timeline):
        if self.owner is not timeline.project:
            self.reset(timeline.project)
        self._sync_captions(timeline)
        self._sync_media(timeline)
        self.check_filmstrip(timeline)
        if timeline.waveform_visible:
            self._sync_waves(timeline)
        self._sync_markers(timeline, timeline._timeline_palette())
        self._sync_selection(timeline)
