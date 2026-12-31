"""Disposable, UI-thread projections. Never borrow a project history or own edit state."""
import logging
import math
import os
from operator import attrgetter

from ..timeline.rust_bridge import RustTimeline

_log = logging.getLogger(__name__)
_order = attrgetter("start_ms", "end_ms", "id")


def _caption_row(c):
    return c.id, c.speaker_id, c.start_ms, c.end_ms, 0


def publish(view, tree, old=None, changed=None):
    """A trusted adjacent publication can patch IDs, including structural splices."""
    previous = getattr(view, "_native_caption", None)
    view._native_caption = None
    if not os.environ.get("TWOBYTE_TIMELINE_DLL") or getattr(view, "project", True) is None:
        return
    owner = getattr(tree, '_transport_owner', None)
    if owner and hasattr(owner(), 'native_receipts'):
        # The Document Core already published a revision-pinned interval
        # tree with lazy range offsets. Query that same view directly. The
        # compatibility DLL only accepts expanded, per-caption records.
        return
    if previous and previous[1].revision != previous[2]:
        previous = None
    token = tree if tree is not None else view._cues_by_start
    if previous and tree is not None and previous[0] is tree:
        view._native_caption = previous
        return
    if previous and previous[0] is old and old is not None and tree is not None and changed is not None:
        index = previous[1]
        rows, removed = [], []
        for key in changed:
            row = tree.get_by_id(key)
            if row is not None:
                rows.append(_caption_row(row))
            elif old.get_by_id(key) is not None:
                removed.append(key)
        if (not rows and not removed) or index.sync(rows, removed):
            view._native_caption = token, index, index.revision
        # Failed sync closes the handle. Use Python until a new baseline.
        return
    index = previous[1] if previous else RustTimeline.from_env()
    if index and index.replace(map(_caption_row, token)):
        view._native_caption = token, index, index.revision


def captions(view, start, end, tree):
    native = getattr(view, "_native_caption", None)
    if not native or native[0] is not (tree if tree is not None else view._cues_by_start):
        return None
    index = native[1]
    if index.revision != native[2]:
        view._native_caption = None
        return None
    if not math.isfinite(start) or not math.isfinite(end):
        return None
    ids = index.query(math.floor(start), math.ceil(end))
    if ids is None:
        view._native_caption = None
        return None
    lookup = view._timeline_cue_by_id
    try:
        if tree is not None:
            rows = sorted((lookup[key] for key in ids), key=_order)
        else:
            rows = [lookup[k] for k in sorted(ids, key=view._timeline_row_by_id.__getitem__)]
    except KeyError:
        view._native_caption = None
        return None
    if index.shadow:
        source = tree.query_range(start, end) if tree is not None else (
            c for c in view._cues_by_start if c.start_ms < end and c.end_ms > start)
        if [c.id for c in rows] != [c.id for c in source]:
            _log.error("Caption index mismatch; reverting to published Python view")
            view._native_caption = None
            return None
    return rows


class Lane:
    def __init__(self, track):
        self.index = RustTimeline.from_env()
        self.items = track.clips
        self.positions = {c.id: i for i, c in enumerate(self.items)}
        if self.index and not self.index.replace(
                (c.id, track.id, c.timeline_in_ms, c.timeline_out_ms, c.source_in_ms)
                for c in self.items):
            self.index = None
        self.revision = self.index.revision if self.index else None


def media(view, track, start, end):
    """Original lane order determines overlapping clip precedence."""
    runtime = getattr(view.project, "_studio_state_runtime", None)
    if (runtime is None or not os.environ.get("TWOBYTE_TIMELINE_DLL")
            or getattr(view, "_clip_drag", None) or not hasattr(runtime, "playback_revision")):
        return None
    cache = getattr(view, "_native_lanes", None)
    if cache is None or cache[0] is not runtime or cache[1] != runtime.playback_revision:
        cache = view._native_lanes = (runtime, runtime.playback_revision, {})
    key = id(track)
    lane = cache[2].get(key)
    if lane is None or lane.items is not track.clips or len(lane.positions) != len(track.clips):
        lane = cache[2][key] = Lane(track)
    if not lane.index or lane.index.revision != lane.revision:
        cache[2].pop(key, None)
        return None
    ids = lane.index.query(math.floor(start), math.ceil(end))
    if ids is None or lane.index.revision != lane.revision or any(k not in lane.positions for k in ids):
        cache[2].pop(key, None)
        return None
    result = [lane.items[i] for i in sorted(lane.positions[k] for k in ids)]
    if lane.index.shadow:
        expected = [c.id for c in lane.items if c.timeline_in_ms < end and c.timeline_out_ms > start]
        if [c.id for c in result] != expected:
            _log.error("Media index mismatch; reverting to Python")
            lane.index = None
            return None
    return result
