"""Which lane a drag over the timeline points at, and how that is shown (2026-12-10).

User, 12-10: moving a clip up or down should make a track above, put one in between, or add one
below -- "with a preview, not a track silently made at the top" -- and the lane it goes to should be
marked as clearly as the red 「不能放置」 bar. Files dragged in from Explorer follow the same rule and
show the same pictures.

``resolve`` answers for a point: an existing video track, a new track at a place in
``project.video_tracks`` (0 is the bottom; lanes are drawn bottom-up), or nowhere and why. A band of
``edge_px`` on either side of the seam between two lanes means a new track there; above the top lane,
one lane high, a new top track; under the bottom lane's rows, a new bottom track -- unless the bottom
lane is the main picture, which stays the bottom lane (``lowest_new_index``).

``paint`` draws it on the timeline's dynamic layer: the target lane tinted with words, a placeholder
lane with 「松手新建 V5」 / 「在此插入新轨道 V5」 where the new lane will appear (the lanes themselves do
not move while the button is held: a lane appearing under the pointer would change what it points
at), or the red bar.
"""
from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen

from ..i18n import tr

GREEN = '#3fae7a'
RED = '#E66B79'
OUTSIDE = '请放到视频轨道或其关联音频行；移出泳道将取消'
MAIN_STAYS = '主画面轨要留在最下面，不能在它下方新建轨道；放到两条轨之间的缝里可以插入新轨道'


@dataclass(frozen=True)
class LaneTarget:
    kind: str                   # 'track', 'new', 'none', or 'note' (words only: sound for a new A lane)
    track_id: str = ''          # 'track': the video track under the pointer
    index: int | None = None    # 'new': its place in video_tracks; 'track': where one goes if the spot is taken
    where: str = ''             # 'new': 'above', 'between' or 'below'
    reason: str = ''            # 'none': why not (untranslated; tr() it to show)


def edge_px(timeline) -> int:
    """How close to a seam (on either side) counts as "between the lanes"."""
    return max(6, min(14, round(timeline._video_track_height() * .22)))


def lowest_new_index(project) -> int:
    """1 when the bottom lane is the main picture (nothing goes under it), else 0."""
    from ..timeline.studio_media_pool import lowest_new_index as lowest, primary_video_track_id
    return lowest(project.video_tracks, primary_video_track_id(project))


def lane_groups(timeline):
    """[(track id, video row, bottom of its rows)] from the top lane down; a lane's A rows and its
    puppet's open rows belong to it."""
    rects, whole, audio = timeline._video_track_rects(), timeline._lanes_with_rows(), timeline._audio_track_rects()
    paired = timeline._paired_audio_lanes()
    groups = []
    for track in timeline.project.video_tracks:
        row = rects.get(track.id)
        if row is None:
            continue
        lanes = [paired.get(track.id, '')] + [lane.id for lane in timeline._shown_stream_lanes(track.id)]
        groups.append((track.id, row, max([whole[track.id].bottom()] + [audio[lane].bottom() for lane in lanes if lane in audio])))
    return sorted(groups, key=lambda group: group[1].top())


def painting_snapshot(drag):
    """Trims resize cards in place. A move's trial graph is for validation and ghosts only."""
    return drag.get('snapshot') if drag and drag.get('mode') != 'move' else None


def reorder_target(timeline, drag, y):
    """The slot left after lifting the source. Cross each other group's centre by 8 px to change it."""
    groups = lane_groups(timeline)
    ids = [key for key, _, _ in groups]
    source = drag['track_id']
    if source not in ids:
        return ''
    held = drag.get('target_track_id')
    slot = ids.index(held if held in ids else source)
    others = [(row.top() + bottom) / 2 for key, row, bottom in groups if key != source]
    while slot and y < others[slot - 1] - 8:
        slot -= 1
    while slot < len(others) and y > others[slot] + 8:
        slot += 1
    return ids[slot] if ids[slot] != source else ''


def resolve(timeline, point, previous=None) -> LaneTarget:
    project = timeline.project
    if project is None or not project.video_tracks:
        return LaneTarget('none', reason=OUTSIDE)
    groups = lane_groups(timeline)
    if not groups:
        return LaneTarget('none', reason=OUTSIDE)
    ids = [track.id for track in project.video_tracks]
    y, edge = float(point.y()), edge_px(timeline)
    reach = max(36, timeline._video_track_height())
    low = lowest_new_index(project)
    top = groups[0][1]
    def band(index, key):
        # Leave enough room to hit the seam even at the minimum track height.
        if previous is not None:
            if previous.kind == 'new' and previous.index == index:
                return edge + min(8, edge - 2)
            if previous.kind == 'track' and previous.track_id == key:
                return max(2, edge - 4)
        return edge

    if y < top.top() + band(len(ids), groups[0][0]):
        if y >= max(timeline.RULER_HEIGHT, top.top() - reach):
            return LaneTarget('new', index=len(ids), where='above')
        return LaneTarget('none', reason=OUTSIDE)
    for position, (track_id, row, bottom) in enumerate(groups):
        last = position == len(groups) - 1
        if not (row.top() <= y < bottom or (last and bottom <= y < bottom + reach)):
            continue
        at = ids.index(track_id)
        if position and y < row.top() + band(at + 1, track_id):
            return LaneTarget('new', index=at + 1, where='between')
        if not last and y >= bottom - band(at, track_id):
            return LaneTarget('new', index=at, where='between')
        if last and y >= bottom:
            if at < low:
                return LaneTarget('none', track_id=track_id, reason=MAIN_STAYS)
            return LaneTarget('new', index=at, where='below')
        # A taken spot makes a track on the side of the lane the pointer is on (2026-12-09).
        middle = (row.top() + bottom) / 2
        if previous is not None and previous.kind == 'track' and previous.track_id == track_id:
            middle += 8 if previous.index == at + 1 else -8
        return LaneTarget('track', track_id=track_id, index=max(low, at + 1 if y < middle else at))
    return LaneTarget('none', reason=OUTSIDE)


def drop_target(timeline, point, usable) -> LaneTarget:
    """Where something dropped at ``point`` goes: ``resolve`` plus what a drop needs.

    ``usable(track)``: it fits on that track (free at its time, not locked). A free spot on the lane
    under the pointer: that lane; a taken one: a new track on the side of the lane the pointer is on,
    as for a moved clip. Above the lanes (the subtitle rows, the ruler) the drop still lands, as
    since 2026-11-18: on the lowest track free at that time (the main track left to the main video),
    else on a new top track."""
    project = timeline.project
    tracks = project.video_tracks
    lane = resolve(timeline, point)
    if lane.kind == 'none' and lane.reason == OUTSIDE and tracks:
        top = timeline._video_track_rects().get(tracks[-1].id)
        if top is not None and point.y() < top.top():
            from ..timeline.studio_media_pool import primary_video_track_id
            primary = primary_video_track_id(project)
            free = next((t for t in tracks if (t.id != primary or not t.clips) and usable(t)), None)
            if free is not None:
                return LaneTarget('track', track_id=free.id, index=len(tracks))
            return LaneTarget('new', index=len(tracks), where='above')
        return lane
    if lane.kind == 'track' and not usable(next(t for t in tracks if t.id == lane.track_id)):
        return new_at(timeline, lane.index)
    return lane


def new_at(timeline, index: int) -> LaneTarget:
    """A new track at ``index`` (a taken spot sends a drag there), named for where it appears."""
    count = len(timeline.project.video_tracks)
    return LaneTarget('new', index=index, where='above' if index >= count else 'below' if index <= 0 else 'between')


def nearest_track(timeline, point) -> str:
    """The video track whose row is nearest ``point`` (up or down), or ''."""
    rows = timeline._video_track_rects()
    return min(rows, key=lambda key: abs(rows[key].center().y() - point.y())) if rows else ''


def refused(timeline, point, lane: LaneTarget) -> dict:
    """What the timeline paints (``set_file_drop_preview``) for a drop ``lane`` says cannot go there:
    the red bar on its track (else the nearest) and why."""
    return dict(lane=lane, message=tr(lane.reason or OUTSIDE),
                fallback_track=lane.track_id or nearest_track(timeline, point))


def in_a_row(start: int, items) -> list:
    """[(start, end, name)]: ``items`` ((name, length ms) each) one after another from ``start``."""
    ghosts, at = [], start
    for name, length in items:
        ghosts.append((at, at + length, name))
        at += length
    return ghosts


def new_track_name(project) -> str:
    from ..timeline.studio_media_pool import next_video_track_id
    return next_video_track_id(project)


def placeholder(timeline, index: int):
    """(the placeholder lane, the y of the seam it opens, 'above' / 'between' / 'below') for a new track."""
    ids = [track.id for track in timeline.project.video_tracks]
    groups = {track_id: (row, bottom) for track_id, row, bottom in lane_groups(timeline)}
    height = float(timeline._video_track_height())
    width = float(timeline.width())
    if index >= len(ids):
        row = groups[ids[-1]][0]
        line = row.top()
        top = max(float(timeline.RULER_HEIGHT), line - height)
        if line - top < 22:      # no room above: the placeholder overlaps the top lane instead
            top = line - 22
        return QRectF(0, top, width, max(22., line - top)), line, 'above'
    if index <= 0:
        line = groups[ids[0]][1]
        band = QRectF(0, line, width, height)
        bottom = float(timeline._canvas_bottom())
        if band.bottom() > bottom:
            band.moveBottom(bottom)
        return band, line, 'below'
    line = groups[ids[index - 1]][0].top()
    size = max(24., round(height * .62))
    return QRectF(0, line - size / 2, width, size), line, 'between'


def label_for(project, lane: LaneTarget) -> str:
    if lane.kind == 'new':
        name = new_track_name(project)
        return tr('在此插入新轨道 {name}', name=name) if lane.where == 'between' else tr('松手新建 {name}', name=name)
    if lane.kind == 'track':
        return tr('放到 {name}', name=lane.track_id)
    return ''


def _badge(painter, rect, text, color):
    painter.setPen(QPen(color, 1.2))
    painter.setBrush(QColor(30, 30, 35, 235))
    painter.drawRoundedRect(rect, rect.height() / 2, rect.height() / 2)
    painter.setPen(QColor(Qt.GlobalColor.white))
    painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)


def _ghosts(painter, timeline, band, ghosts, color):
    """The clips where they will land, inside ``band``; returns the right edge of the last one."""
    left, right = float(timeline.TRACK_HEADER_WIDTH), float(timeline._content_right())
    fill = QColor(color)
    fill.setAlpha(165)
    edge = left
    for start, end, text in ghosts:
        x0, x1 = timeline._time_to_x(start), timeline._time_to_x(end)
        rect = QRectF(x0, band.top() + 3, max(6., x1 - x0), max(6., band.height() - 6)).intersected(
            QRectF(left, band.top(), right - left, band.height()))
        if rect.isEmpty():
            continue
        painter.setPen(QPen(QColor(color).lighter(130), 1.2))
        painter.setBrush(fill)
        painter.drawRoundedRect(rect, 4, 4)
        if text and rect.width() > 30:
            painter.setPen(QColor(Qt.GlobalColor.white))
            painter.drawText(rect.adjusted(6, 0, -4, 0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                             painter.fontMetrics().elidedText(str(text), Qt.TextElideMode.ElideRight, round(rect.width()) - 10))
        edge = max(edge, rect.right())
    return edge


def paint(timeline, painter: QPainter, palette, lane: LaneTarget | None, *, ghosts=(), label='', invalid='',
          fallback_track='') -> None:
    """Draw where a drag will land: a tinted lane, a placeholder lane, or (``invalid``) the red bar."""
    if timeline.project is None:
        return
    left, right = float(timeline.TRACK_HEADER_WIDTH), float(timeline._content_right())
    rects = {**timeline._audio_track_rects(), **timeline._video_track_rects()}
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    if lane is not None and lane.kind == 'note' and not invalid:
        # Sound for a new A lane, added under the others: only the words, at the bottom of the lanes.
        text = label or lane.reason
        width = painter.fontMetrics().horizontalAdvance(text) + 22
        bottom = float(timeline._stack_bottom())
        _badge(painter, QRectF(left + 8, bottom - 28, width, 22), text, QColor(GREEN))
        painter.restore()
        return
    if invalid or lane is None or lane.kind == 'none':
        row = rects.get((lane.track_id if lane is not None else '') or fallback_track)
        if row is not None:
            color = QColor(RED)
            painter.setPen(QPen(color, 2))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(QRectF(left, row.top(), right - left, row.height()))
            bar = QRectF(left, row.top(), right - left, 24)
            painter.fillRect(bar, QColor(35, 25, 30, 235))
            painter.drawText(bar.adjusted(8, 0, -8, 0), Qt.AlignmentFlag.AlignVCenter,
                             tr('不能放置：{reason}', reason=tr(invalid or (lane.reason if lane else OUTSIDE))))
        painter.restore()
        return
    color = QColor(GREEN)
    if lane.kind == 'track':
        row = rects.get(lane.track_id)
        if row is not None:
            wash = QColor(color)
            wash.setAlpha(34)
            painter.fillRect(QRectF(left, row.top(), right - left, row.height()), wash)
            painter.setPen(QPen(color, 2))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(QRectF(left, row.top(), right - left, row.height()))
            edge = _ghosts(painter, timeline, row, ghosts, color) if ghosts else left
            if label:
                width = painter.fontMetrics().horizontalAdvance(label) + 22
                x = min(max(left + 6, edge + 8), right - width - 6)
                _badge(painter, QRectF(x, row.top() + (row.height() - 22) / 2, width, 22), label, color)
        painter.restore()
        return
    band, line, where = placeholder(timeline, lane.index)
    background = QColor(palette.background)
    background.setAlpha(238)
    painter.fillRect(band, background)
    wash = QColor(color)
    wash.setAlpha(52)
    painter.fillRect(band, wash)
    # The header cell of the lane-to-be: its name, as the real headers show theirs.
    header = QRectF(0, band.top(), left, band.height())
    font = QFont(painter.font())
    font.setBold(True)
    painter.setFont(font)
    painter.setPen(color)
    painter.drawText(header.adjusted(14, 0, -8, 0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                     '+ ' + new_track_name(timeline.project))
    font.setBold(False)
    painter.setFont(font)
    painter.setPen(QPen(color, 1.6, Qt.PenStyle.DashLine))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawRoundedRect(band.adjusted(1.5, 1.5, -1.5, -1.5), 5, 5)
    painter.setPen(QPen(color, 2.4))
    painter.drawLine(QPointF(left, line), QPointF(right, line))
    edge = _ghosts(painter, timeline, band, ghosts, color)
    text = label or label_for(timeline.project, lane)
    width = painter.fontMetrics().horizontalAdvance(text) + 22
    height = min(22., band.height() - 4)
    x = min(max(left + 6, edge + 8), right - width - 6)
    _badge(painter, QRectF(x, band.center().y() - height / 2, width, height), text, color)
    painter.restore()
