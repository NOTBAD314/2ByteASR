"""The length of a transition, set by hand: its ends dragged on the timeline (2026-12-17, user: 「希望像
Premiere一樣能直接操作」).

The arithmetic is shared with the strip in the tool panel (``transition_seam_strip``): a length is whole
frames, between one frame and what the clips and their material allow. On a cut both sides change
together, the cut stays in the middle; a fade moves only the end away from its clip's edge.

A drag changes nothing in the project until the button is let go: the kept picture of the lanes leaves
the transition out while ``timeline._transition_drag`` is set and ``paint`` draws it over the picture.
"""
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPen
from PySide6.QtWidgets import QApplication, QWidget

from ..i18n import tr
from ..timeline.caption_frame_time import project_frame_rate

GRAB = 7            # px inside an end that take hold of it
OUTSIDE = 4         # and outside


def frame_ms(project) -> float:
    return 1000.0 / max(1.0, float(project_frame_rate(project) or 30))


def whole(value, step, most) -> int:
    """``value`` ms as the nearest whole number of frames, at least one, at most ``most`` ms."""
    return max(2, min(int(most), round(max(1, round(value / step)) * step)))


def text(value, step) -> str:
    return tr('{seconds} 秒 · {frames} 帧', seconds=f'{value / 1000:.2f}', frames=max(1, round(value / step)))


def span(item, value) -> tuple[int, int]:
    """(start, end) of ``item`` when it is ``value`` ms long."""
    if item['edge'] == 'in':
        return item['start_ms'], item['start_ms'] + value
    if item['edge'] == 'out':
        return item['end_ms'] - value, item['end_ms']
    start = item['start_ms'] + item['duration_ms'] // 2 - value // 2
    return start, start + value


def side_at(timeline, item, point) -> str:
    """'left' / 'right': the end of ``item`` under ``point`` that can be dragged, or ''."""
    rect = next((rect for other, rect in timeline._transition_rects() if other['id'] == item['id']), None)
    tracks = timeline.project.video_tracks if item['media'] == 'video' else timeline.project.audio_tracks
    if rect is None or next((track.locked for track in tracks if track.id == item['track_id']), True):
        return ''
    inside = min(GRAB, rect.width() / 3)
    if item['edge'] != 'in' and -OUTSIDE <= point.x() - rect.left() <= inside:
        return 'left'
    if item['edge'] != 'out' and -OUTSIDE <= rect.right() - point.x() <= inside:
        return 'right'
    return ''


def press(timeline, event, item) -> None:
    side = side_at(timeline, item, event.position())
    if not side:
        return
    from ..timeline.studio_transitions import longest
    timeline._transition_drag = dict(project=timeline.project, item=item, id=item['id'], side=side, x=event.position().x(),
                                     value=item['duration_ms'], step=frame_ms(timeline.project),
                                     most=longest(timeline.project, item), moved=False)
    timeline.setCursor(Qt.CursorShape.SizeHorCursor)
    timeline.interaction_changed.emit(True)


def move(timeline, event) -> bool:
    drag = timeline._transition_drag
    if drag is None:
        return False
    if drag['project'] is not timeline.project:
        return finish(timeline, cancel=True)
    dx = event.position().x() - drag['x']
    if not drag['moved']:
        if abs(dx) < QApplication.startDragDistance():
            return True
        drag['moved'] = True
        drag['x'] += dx          # what it took to start the drag is not part of it
        dx = 0
        timeline.update()        # the kept picture once more, without this transition
    content = max(1, timeline._content_right() - timeline.TRACK_HEADER_WIDTH)
    change = dx * timeline.visible_duration_ms / content * (1 if drag['side'] == 'right' else -1)
    value = whole(drag['item']['duration_ms'] + change * (2 if drag['item']['edge'] == 'seam' else 1), drag['step'], drag['most'])
    if value != drag['value']:
        before = _room(timeline)
        drag['value'] = value
        QWidget.update(timeline, before.united(_room(timeline)).toAlignedRect())
        timeline.transition_length_preview.emit(drag['id'], value)
    return True


def finish(timeline, *, cancel=False) -> bool:
    drag = timeline._transition_drag
    if drag is None:
        return False
    timeline._transition_drag = None
    timeline.unsetCursor()
    timeline.interaction_changed.emit(False)
    if drag['moved']:
        timeline.update()
        if not cancel and drag['project'] is timeline.project and drag['value'] != drag['item']['duration_ms']:
            timeline.transition_length_committed.emit(drag['id'], drag['value'])
        else:
            timeline.transition_length_preview.emit(drag['id'], drag['item']['duration_ms'])
    return True


def _dragged_rect(timeline) -> QRectF:
    return next((rect for item, rect in timeline._transition_rects() if item['id'] == timeline._transition_drag['id']), QRectF())


def _room(timeline) -> QRectF:
    """What ``paint`` covers: the dragged transition and its label."""
    rect = _dragged_rect(timeline)
    reach = max(0.0, (260 - rect.width()) / 2)
    return rect.adjusted(-reach - 6, -34, reach + 6, 34)


def paint(timeline, painter, palette) -> None:
    drag = timeline._transition_drag
    if drag is None or not drag['moved']:
        return
    rect = _dragged_rect(timeline)
    if rect.isEmpty():
        return
    painter.save()
    painter.setClipRect(QRectF(timeline.TRACK_HEADER_WIDTH, timeline.RULER_HEIGHT,
                               timeline._content_right() - timeline.TRACK_HEADER_WIDTH, timeline.height()))
    timeline._paint_transitions(painter, palette, only=drag['id'])
    label = text(drag['value'], drag['step'])
    if drag['value'] >= drag['most']:
        label += ' · ' + tr('已到最长')
    width = painter.fontMetrics().horizontalAdvance(label) + 20
    left = min(max(rect.center().x() - width / 2, timeline.TRACK_HEADER_WIDTH + 4), timeline._content_right() - width - 4)
    top = rect.top() - 28 if rect.top() - 28 > timeline.RULER_HEIGHT else rect.bottom() + 6
    box = QRectF(left, top, width, 22)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(22, 18, 26, 235))
    painter.drawRoundedRect(box, 11, 11)
    painter.setPen(QColor('#fff6e6'))
    painter.drawText(box, Qt.AlignmentFlag.AlignCenter, label)
    painter.restore()


def paint_grips(painter, item, rect, ink) -> None:
    """Two short lines at each end that can be dragged, when there is room between them."""
    if rect.width() < 34:
        return
    painter.setPen(QPen(ink, 1.3))
    half = rect.height() * 0.24
    for end, x in (('in', rect.left() + 4), ('out', rect.right() - 6.5)):
        if item['edge'] == end:          # a fade's end on its clip's edge stays there
            continue
        for dx in (0, 2.5):
            painter.drawLine(QPointF(x + dx, rect.center().y() - half), QPointF(x + dx, rect.center().y() + half))
