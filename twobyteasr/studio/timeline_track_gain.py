"""Whole-track gain gesture; no clip/timing mutation while a pointer is held."""
from PySide6.QtCore import QEvent, Qt, QRectF, QPointF
from PySide6.QtGui import QColor, QMouseEvent, QPen
from PySide6.QtWidgets import QWidget
from ..i18n import tr
from ..timeline.studio_track_gain import track_gain_db, audio_track_locked


def shown_gain(timeline, track_id):
    """The track's volume as it is heard now: the one being dragged (here or in the mixer), else the stored one."""
    drag = getattr(timeline, '_track_gain_drag', None)
    if drag and drag['project'] is timeline.project and drag['track'] == track_id:
        return drag['value']
    previews = getattr(timeline, '_gain_previews', None) or {}
    return previews[track_id] if track_id in previews else track_gain_db(timeline.project, track_id)


def show_previews(timeline, values):
    """Volumes tried out in the mixer, or none: the waveforms and the line follow them."""
    values = dict(values or {})
    if values != (getattr(timeline, '_gain_previews', None) or {}):
        timeline._gain_previews = values
        timeline.update()


def geometry(timeline, track_id, row, value=None):
    value = track_gain_db(timeline.project, track_id) if value is None else value
    # Below the clip's name (2026-12-18: at 0 dB the line and its handle lay over the first letters).
    top, height = row.top()+20, max(8., row.height()-30)
    y = top+(24.-value)/84.*height
    return QRectF(timeline.TRACK_HEADER_WIDTH+8, y-5,
                  max(1, timeline._content_right()-timeline.TRACK_HEADER_WIDTH-16), 10)


def _track_clips(timeline, track_id):
    drag = getattr(timeline, '_clip_drag', None)
    from .timeline_lane_target import painting_snapshot
    snapshot = painting_snapshot(drag)
    tracks = snapshot[1] if snapshot else timeline.project.audio_tracks
    track = next((item for item in tracks if item.id == track_id), None)
    if track is None:
        return ()
    if not snapshot and len(track.clips) >= 64 and hasattr(timeline, 'visible_start_ms'):
        from ..timeline.media_lane_index import index_for
        start = timeline.visible_start_ms
        return index_for(timeline.project, track).window(start-1, start+timeline.visible_duration_ms+1)
    return track.clips


def segments(timeline, track_id, row, value=None):
    """The gain line of each clip on the track: [QRectF], only within each clip's own span.

    2026-11-27 (user: on A1 the yellow volume line ran past the clip to the timeline's right
    edge): the line used to cross the whole lane. It now sits on the clips, like their cards,
    clipped to the visible lane."""
    line = geometry(timeline, track_id, row, value)
    left_edge, right_edge = float(timeline.TRACK_HEADER_WIDTH), float(timeline._content_right())
    result = []
    for clip in sorted(_track_clips(timeline, track_id), key=lambda item: int(item.timeline_in_ms)):
        left = max(left_edge, timeline._time_to_x(int(clip.timeline_in_ms))+2)
        right = min(right_edge, timeline._time_to_x(int(clip.timeline_out_ms))-2)
        if right - left >= 1:
            result.append(QRectF(left, line.top(), right-left, line.height()))
    return result


def own_gains(timeline, track_id, row):
    """[(where, dB)]: the tags of clips whose own volume (G, ``clip_gain``) is not 0, tried values included."""
    tried = getattr(timeline, '_clip_gain_previews', None) or {}
    left_edge, right_edge = float(timeline.TRACK_HEADER_WIDTH), float(timeline._content_right())
    result = []
    for clip in _track_clips(timeline, track_id):
        value = round(float(getattr(clip, 'gain_db', 0.) or 0.) + tried.get(clip.id, 0.), 1)
        if not value: continue
        text = f'{value:+.1f} dB'
        width = timeline.fontMetrics().horizontalAdvance(text) + 12
        left = max(left_edge, timeline._time_to_x(int(clip.timeline_in_ms))) + 5
        if min(right_edge, timeline._time_to_x(int(clip.timeline_out_ms))) - left >= width + 4:
            result.append((QRectF(left, row.bottom() - 21, width, 17), text))
    return result


def aim(timeline, point):
    """Remember the A row under the pointer: only that row shows its volume line (2026-12-17, user:
    the yellow line was always there and got in the way of reading the waveform)."""
    over = ''
    if point is not None and timeline.project and point.x() >= timeline.TRACK_HEADER_WIDTH:
        over = next((key for key, row in timeline._audio_track_rects().items() if row.contains(point)), '')
    before = getattr(timeline, '_track_gain_row', '')
    if over != before:
        timeline._track_gain_row = over
        for key, row in timeline._audio_track_rects().items():
            if key in (before, over):
                # The line lies over the kept picture of the lanes: only these rows are shown again.
                QWidget.update(timeline, row.adjusted(0, -8, 0, 8).toAlignedRect())


def line_shown(timeline, track_id):
    drag = getattr(timeline, '_track_gain_drag', None)
    return bool(drag and drag['track'] == track_id) or getattr(timeline, '_track_gain_row', '') == track_id


def paint(timeline, painter):
    """The tags of clips with a volume of their own; they are part of the lanes' kept picture."""
    if not timeline.project or not timeline.waveform_visible: return
    painter.save()
    # Media rows may be pinned below the scrolling subtitle viewport.
    painter.setClipRect(timeline.rect())
    for key, row in timeline._audio_track_rects().items():
        for box, text in own_gains(timeline, key, row) if row.height() >= 40 else ():
            painter.setPen(Qt.NoPen); painter.setBrush(QColor(48, 44, 53, 205)); painter.drawRoundedRect(box, 8, 8)
            painter.setPen(QColor('#ffffff')); painter.drawText(box, Qt.AlignCenter, text)
    painter.restore()


def paint_line(timeline, painter):
    """The volume line of the row under the pointer (or being dragged), over the kept picture."""
    if not timeline.project or not timeline.waveform_visible or not timeline.audio_layers_visible: return
    drag = getattr(timeline, '_track_gain_drag', None)
    painter.save()
    painter.setClipRegion(timeline._feedback_region())
    for key, row in timeline._audio_track_rects().items():
        if not line_shown(timeline, key) or audio_track_locked(timeline.project, key): continue
        value = shown_gain(timeline, key)
        pieces = segments(timeline, key, row, value)
        if not pieces: continue
        pen = QPen(QColor('#e6bf7b'), 2 if drag and drag['track'] == key else 1.5)
        pen.setCapStyle(Qt.FlatCap)
        painter.setPen(pen)
        for piece in pieces:
            painter.drawLine(piece.topLeft()+QPointF(0,5), piece.topRight()+QPointF(0,5))
        # The handle sits at the start of the first clip in view (when there is room for it).
        rect = next((piece for piece in pieces if piece.width() >= 24), pieces[0])
        if rect.width() >= 24:
            painter.setBrush(QColor('#e6bf7b')); painter.drawRoundedRect(QRectF(rect.left()+5, rect.top(), 14, 10), 3, 3)
        # The track header has the value; over the waveform it only shows while the line is dragged
        # (2026-12-18: it also popped up whenever the pointer passed over the line).
        if not (drag and drag['track'] == key):
            continue
        painter.setPen(QColor('#ffffff')); painter.setBrush(QColor('#302c35'))
        label = (f'{key}  ' if len(key) <= 4 else '') + tr('轨道音量') + f' {value:+.1f} dB'
        box = QRectF(rect.left()+25, rect.top()-16, timeline.fontMetrics().horizontalAdvance(label)+14, 20)
        painter.drawRoundedRect(box, 3, 3); painter.drawText(box, Qt.AlignCenter, label)
    painter.restore()


def hit(timeline, point):
    if not timeline.project or not timeline.waveform_visible or not QRectF(timeline.rect()).contains(point): return ''
    if timeline._media_edge_at(point.toPoint()): return ''     # an end of the clip: its length, not its volume
    for key, row in timeline._audio_track_rects().items():
        if not geometry(timeline, key, row).adjusted(-8, 2, 8, -2).contains(point):
            continue
        if not audio_track_locked(timeline.project, key) and any(
                piece.adjusted(0,2,0,-2).contains(point) for piece in segments(timeline, key, row)): return key
    return ''


def press(timeline, event):
    if event.button() != Qt.LeftButton or timeline.tool_mode != 'selection' or getattr(timeline, '_gain_line_click', False):
        return False
    key = hit(timeline, event.position())
    if not key: return False
    before = track_gain_db(timeline.project, key)
    timeline._track_gain_drag = dict(project=timeline.project, track=key, before=before, value=before, y=event.position().y(),
                                     press=(event.position(), event.globalPosition(), event.modifiers()), moved=False)
    timeline.selected_audio_track_id = key
    timeline.setFocus(Qt.MouseFocusReason); timeline.grabMouse(); timeline.setCursor(Qt.SizeVerCursor)
    timeline.interaction_changed.emit(True)
    return True


def move(timeline, event):
    drag = getattr(timeline, '_track_gain_drag', None)
    if drag is None: return False
    if timeline.project is not drag['project']:
        finish(timeline, cancel=True); return True
    row = timeline._audio_track_rects().get(drag['track'])
    if row is None: finish(timeline, cancel=True); return True
    multiplier = .25 if event.modifiers() & Qt.ShiftModifier else 5. if event.modifiers() & Qt.ControlModifier else 1.
    value = round(max(-60., min(24., drag['before']+(drag['y']-event.position().y())*84/max(120.,row.height()-24)*multiplier)), 1)
    if value != drag['value']:
        drag['value'] = value; drag['moved'] = True
        timeline.track_gain_preview.emit(drag['track'], value); timeline.update()
    return True


def finish(timeline, *, cancel=False):
    drag = getattr(timeline, '_track_gain_drag', None)
    if drag is None: return False
    timeline._track_gain_drag = None
    timeline.releaseMouse(); timeline.unsetCursor(); timeline.interaction_changed.emit(False)
    if not cancel and drag['project'] is timeline.project and drag['value'] != drag['before']:
        timeline.track_gain_committed.emit(drag['track'], drag['value'])
    else:
        timeline.track_gain_cancelled.emit()
    timeline.update()
    if not cancel and not drag['moved'] and drag['project'] is timeline.project:
        _click_the_sound(timeline, *drag['press'])
    return True


def _click_the_sound(timeline, position, spot, modifiers):
    """The line was clicked, not dragged: the click is meant for the sound under it (2026-12-18)."""
    timeline._gain_line_click = True
    try:
        for kind, act, held in ((QEvent.Type.MouseButtonPress, timeline.mousePressEvent, Qt.LeftButton),
                                (QEvent.Type.MouseButtonRelease, timeline.mouseReleaseEvent, Qt.NoButton)):
            act(QMouseEvent(kind, position, spot, Qt.LeftButton, held, modifiers))
    finally:
        timeline._gain_line_click = False


def connect(page):
    def preview(key, value):
        page._gain_preview_values = {key: value}
        page._refresh_audio_mix_only()
    def cancel():
        page._gain_preview_values = {}; page._refresh_audio_mix_only()
    def commit(key, value):
        from ..timeline.studio_track_gain import gain_command
        page._gain_preview_values = {}
        show_previews(page.timeline, {})
        try: page.undo_stack.push(gain_command(page.project, key, value))
        except ValueError as exc: page.save_state.setText(str(exc)); page._refresh_audio_mix_only()
    page.timeline.track_gain_preview.connect(preview)
    page.timeline.track_gain_cancelled.connect(cancel)
    page.timeline.track_gain_committed.connect(commit)
