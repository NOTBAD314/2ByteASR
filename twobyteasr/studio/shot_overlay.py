"""View-only shot hints. No document markers, selection or history entries."""
from bisect import bisect_left, bisect_right
from dataclasses import dataclass

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QWidget

from ..i18n import tr

# Higher priority alerts stay visible when several hints share a ruler cell.
_LABELS = {'cut': '镜头切点', 'black': '黑帧', 'flash': '闪帧', 'residual': '残留帧'}
_COLORS = {'cut': '#32D5C4', 'black': '#A9B5C3', 'flash': '#FFBA45', 'residual': '#FF637D'}
_CELL = 8


@dataclass
class _Layer:
    project_id: int
    times: tuple
    by_kind: dict
    visible: bool
    snap: bool
    window: tuple = ()
    positions: tuple = ()


def set_events(timeline, events, *, visible=True, snap=True):
    layer = None
    if events:
        groups = {kind: [] for kind in _LABELS}
        for event in events:
            if event.kind in groups and event.time_ms >= 0:
                groups[event.kind].append(int(event.time_ms))
        groups = {k: tuple(sorted(v)) for k, v in groups.items() if v}
        times = tuple(sorted(t for group in groups.values() for t in group))
        if times:
            layer = _Layer(id(timeline.project), times, groups, visible, snap)
    timeline._shot_layer = layer
    # Invalidate sticky drag and cached hover decisions before repainting.
    timeline._snap_target = None
    timeline._razor_resolved = timeline._media_cut_key = None
    timeline._refresh_pointer_feedback()
    QWidget.update(timeline)


def _visible(timeline):
    layer = getattr(timeline, '_shot_layer', None)
    if layer and layer.visible and layer.project_id == id(timeline.project):
        return layer


def near(timeline, value, radius):
    """Only the exact events around a moving edge. Never snap to a pixel cluster."""
    layer = _visible(timeline)
    if not layer or not layer.snap or not timeline.snap_enabled:
        return
    start = max(value - radius, timeline.visible_start_ms)
    end = min(value + radius, timeline.visible_start_ms + timeline.visible_duration_ms)
    if end < start:
        return
    for kind, times in reversed(layer.by_kind.items()):
        if kind not in ('cut', 'residual'):
            continue
        first, stop = bisect_left(times, start), bisect_right(times, end)
        if first < stop:
            label = tr(_LABELS[kind])
            for i in range(first, stop):
                yield times[i], label


def scrub_time(timeline, x, modifiers):
    value = timeline._x_to_time(x)
    if not modifiers & Qt.AltModifier and getattr(timeline, '_shot_layer', None):
        radius = 8 * timeline.visible_duration_ms / max(1, timeline._content_right()-timeline.TRACK_HEADER_WIDTH)
        value = min((t for t, _ in near(timeline, value, radius)), key=lambda t: abs(t-value), default=value)
    return timeline._bounded_time_ms(value)


def marks(timeline):
    """Skip dense runs by bisection, with at most one mark every eight pixels."""
    layer = _visible(timeline)
    if not layer:
        return ()
    start, duration = timeline.visible_start_ms, timeline.visible_duration_ms
    left, right = timeline.TRACK_HEADER_WIDTH, timeline._content_right()
    key = start, duration, left, right
    if key == layer.window:
        return layer.positions
    step = _CELL * duration / max(1, right-left)
    times = layer.times
    i, stop = bisect_left(times, start), bisect_right(times, start+duration)
    positions = []
    while i < stop:
        first = times[i]
        nxt = bisect_left(times, first + step, i+1, stop)
        last = times[nxt-1]
        for kind, group in reversed(layer.by_kind.items()):
            pos = bisect_left(group, first)
            if pos < len(group) and group[pos] <= last:
                positions.append((round(timeline._time_to_x(first)), kind, nxt-i))
                break
        i = nxt
    layer.window, layer.positions = key, tuple(positions)
    return layer.positions


def paint(timeline, painter):
    positions = marks(timeline)
    if not positions:
        return
    # Major time labels end at 23px. Keep the symbols entirely below them.
    left, y = timeline.TRACK_HEADER_WIDTH, timeline.RULER_HEIGHT-8
    painter.save()
    painter.setClipRect(QRect(left,y,timeline._content_right()-left,8),Qt.IntersectClip)
    painter.setRenderHint(QPainter.Antialiasing,False)
    colors = {kind:QColor(color) for kind,color in _COLORS.items()}
    for x, kind, count in positions:
        color = colors[kind]
        width = 7 if count > 1 else 5
        painter.fillRect(x-width//2, y, width, 3, color)
        painter.fillRect(x-1, y+3, 3 if count>1 else 2, 4, color)
    painter.restore()
