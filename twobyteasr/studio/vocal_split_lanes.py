"""The lanes of the vocal-separation window (2026-12-17, the user's draft B 「波形上直接框、直接聽」).

On top the sound of the chosen track, with the part to separate framed on it; below it one lane per stem, in
the same scale, with S and M to listen to it before anything is put on the timeline. All lanes show the same
part of the project (``Wave.view``): the wheel zooms it, Shift + wheel moves it.
"""
from __future__ import annotations

from math import ceil, floor

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout, QWidget

from ..app.ui_zoom import px
from ..i18n import bind_text, tr

HEAD_WIDTH = 152
COLUMNS = 1600              # the loudness kept of a lane; the width it is shown at is drawn from these
SHORTEST = 100              # ms, the least that can be framed
ROLE_NAMES = {'vocal': '人声', 'other': '背景声', 'music': '音乐', 'sfx': '音效', 'audio': '提取出来的声音'}
ROLE_COLOURS = {            # on a dark window, on a light one
    'vocal': ('#EE8CB0', '#C2477A'), 'other': ('#8CB4C4', '#3F7D95'), 'music': ('#93ABF0', '#4467C4'),
    'sfx': ('#E8B36A', '#A86F27'), 'audio': ('#7CCBBB', '#2F8A78')}


def theme():
    from ..design.theme_manager import theme_definition, theme_key
    return theme_definition(theme_key())


def is_dark(t) -> bool:
    return QColor(t.app_background).lightness() < 128


def role_name(role, mode='') -> str:
    return '对白' if role == 'vocal' and mode == 'three' else ROLE_NAMES[role]


def clock(milliseconds) -> str:
    """「02:10」「02:10.4」「1:02:10」"""
    seconds, rest = divmod(int(milliseconds), 1000)
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    said = f'{hours}:{minutes:02d}:{seconds:02d}' if hours else f'{minutes:02d}:{seconds:02d}'
    return said + (f'.{rest:03d}'.rstrip('0') if rest else '')


def from_clock(said):
    """Milliseconds of 「130」「2:10」「1:02:10.5」, or None."""
    parts = str(said).strip().replace('：', ':').split(':')
    try:
        numbers = [float(part) for part in parts]
    except ValueError:
        return None
    if len(numbers) > 3 or any(number < 0 for number in numbers):
        return None
    total = 0.0
    for number in numbers:
        total = total * 60 + number
    return round(total * 1000)


def lane_loudness(timeline, project, track_id, view, columns=COLUMNS):
    """(loudness of ``view`` in ``columns`` steps, all of it known) from the waveforms the timeline has."""
    begin, wide = view[0], max(1, view[1] - view[0])
    loud, known = np.zeros(columns, np.float32), True
    assets = {asset.asset_id: asset for asset in project.media_pool}
    track = next((row for row in project.audio_tracks if row.id == track_id), None)
    find = getattr(timeline, 'waveform_cache_for_source', None)
    for clip in track.clips if track is not None else ():
        asset = assets.get(clip.asset_id)
        start, end = max(view[0], clip.timeline_in_ms), min(view[1], clip.timeline_out_ms)
        if not clip.enabled or asset is None or end <= start:
            continue
        cache = find(asset.canonical_source, clip.stream_index) if find is not None else None
        left, right = (start - begin) / wide * columns, (end - begin) / wide * columns
        first, last = max(0, floor(left)), min(columns, max(floor(left) + 1, ceil(right)))
        rate = (clip.source_out_ms - clip.source_in_ms) / max(1, clip.timeline_out_ms - clip.timeline_in_ms)
        heard = [clip.source_in_ms + (at - clip.timeline_in_ms) * rate for at in (start, end)]
        if cache is None or last <= first:
            known = known and cache is not None
            continue
        try:
            _level, pairs = cache.read_window(*heard, last - first)
        except (OSError, ValueError):
            known = False
            continue
        if not len(pairs):
            continue
        peaks = np.abs(np.asarray(pairs, np.float32)).max(axis=1)
        if len(peaks) > last - first:
            at = np.minimum(last - 1, first + np.arange(len(peaks)) * (last - first) // len(peaks))
            np.maximum.at(loud, at, peaks)
        else:
            loud[first:last] = np.maximum(loud[first:last], peaks[np.arange(last - first) * len(peaks) // (last - first)])
    return np.clip(loud, 0.0, 1.0), known


class Wave(QWidget):
    """Loudness of [start, end] drawn at its place in the part of the project that is shown."""
    sought = Signal(int)            # project ms
    zoomed = Signal(float, int)     # the shown length becomes this many times as long, about this time
    moved_by = Signal(float)        # the shown part moves by this much of its length

    def __init__(self, role=''):
        super().__init__()
        self.role = role
        self.duration = 1
        self.view = (0, 1)
        self.loud = None
        self.start, self.end = 0, 1
        self.scale = 1.0
        self.playhead = None
        self.faint = False          # muted, or another stem is heard alone
        self.note = ''
        self.setMinimumWidth(px(200))

    def show_sound(self, loud, start, end, scale=1.0):
        self.loud, self.start, self.end, self.scale = loud, start, max(start + 1, end), scale
        self.update()

    def show_part(self, duration, view):
        if (duration, view) != (self.duration, self.view):
            self.duration, self.view = duration, view
            self.update()

    def wheelEvent(self, event):
        turn = event.angleDelta()
        steps = (turn.y() or turn.x()) / 120
        if steps and (event.modifiers() & Qt.KeyboardModifier.ShiftModifier or not turn.y()):
            self.moved_by.emit(-steps * .12)
        elif steps:
            self.zoomed.emit(.8 ** steps, round(self.time_at(event.position().x())))
        event.accept()

    def set_playhead(self, time_ms):
        if time_ms == self.playhead:
            return
        for at in (self.playhead, time_ms):
            if at is not None:
                self.update(round(self.x_of(at)) - 3, 0, 7, self.height())
        self.playhead = time_ms

    def x_of(self, time_ms):
        begin, end = self.view
        return (time_ms - begin) / max(1, end - begin) * self.width()

    def time_at(self, x):
        begin, end = self.view
        return max(0, min(self.duration, begin + x / max(1, self.width()) * (end - begin)))

    def colour(self, t):
        pair = ROLE_COLOURS.get(self.role)
        return QColor(pair[0 if is_dark(t) else 1]) if pair else QColor('#93A2B5' if is_dark(t) else '#6B7A8D')

    def bars(self, painter, left, right, colour):
        """The loudness between two x, one bar a pixel."""
        if self.loud is None or not len(self.loud):
            return
        begin, finish = self.x_of(self.start), self.x_of(self.end)
        wide = max(1e-6, finish - begin)
        first, last = max(floor(begin), floor(left)), min(ceil(finish), ceil(right))
        if last <= first:
            return
        edges = np.clip((np.arange(first, last + 1) - begin) / wide * len(self.loud), 0, len(self.loud) - 1).astype(int)
        middle, reach = self.height() / 2, self.height() * 0.44
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(colour)
        for index in range(last - first):
            peak = float(self.loud[edges[index]:max(edges[index] + 1, edges[index + 1])].max()) * self.scale
            tall = max(0.75, min(1.0, peak) * reach)
            painter.drawRect(QRectF(first + index, middle - tall, 1, 2 * tall))

    def paintEvent(self, event):
        t = theme()
        painter = QPainter(self)
        area = QRectF(event.rect())
        colour = self.colour(t)
        if self.faint:
            colour.setAlpha(80)
        if self.loud is not None:
            self.bars(painter, area.left(), area.right(), colour)
        elif self.note:
            painter.setPen(QColor(t.text_muted))
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, tr(self.note))
        self.paint_playhead(painter, t)
        painter.end()

    def paint_playhead(self, painter, t):
        if self.playhead is not None:
            painter.fillRect(QRectF(round(self.x_of(self.playhead)), 0, 1.5, self.height()), QColor(t.text))

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.loud is not None:
            self.sought.emit(round(max(self.start, min(self.end, self.time_at(event.position().x())))))


class RangeWave(Wave):
    """The chosen track; the framed part is what gets separated."""
    framed = Signal(int, int)       # while a side is dragged, and when it is let go

    def __init__(self):
        super().__init__()
        self.setMouseTracking(True)
        self.frame = (0, 1)
        self._drag = None           # ('left' / 'right', x at the press - x of the side), or ('new', x)
        self._hover = ''
        bind_text(self, '拖两端的把手改范围；在波形上拖一段重新框；双击选回整条。滚轮放大缩小，按住 Shift 左右移', property='toolTip')
        bind_text(self, '要分离的范围', property='accessibleName')

    def set_frame(self, start, end):
        self.frame = (start, end)
        self.update()

    def side_at(self, x):
        near = [(abs(x - self.x_of(at)), side) for side, at in zip(('left', 'right'), self.frame)]
        distance, side = min(near)
        if near[0][0] == near[1][0]:
            side = 'left' if x < self.x_of(self.frame[0]) else 'right'
        return side if distance <= px(9) else ''

    def _frame_to(self, start, end):
        step = 100 if (self.view[1] - self.view[0]) / max(1, self.width()) > 5 else 10      # ms a drag moves in
        start, end = (round(at / step) * step if 0 < at < self.duration else round(at) for at in (start, end))
        if end - start >= min(SHORTEST, self.duration) and (start, end) != self.frame:
            self.set_frame(start, end)
            self.framed.emit(start, end)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            x = event.position().x()
            side = self.side_at(x)
            self._drag = (side, x - self.x_of(self.frame[side == 'right'])) if side else ('new', x)

    def mouseMoveEvent(self, event):
        x = event.position().x()
        if self._drag is None:
            hover = self.side_at(x)
            if hover != self._hover:
                self._hover = hover
                self.setCursor(Qt.CursorShape.SizeHorCursor if hover else Qt.CursorShape.CrossCursor)
                self.update()
            return
        kind, offset = self._drag
        # Past an edge the lanes follow in small steps, however far out the pointer is.
        out = self.width() * .03
        x = max(-out, min(self.width() + out, x))
        if kind == 'new':
            if abs(x - offset) >= px(5):
                self._frame_to(*sorted((self.time_at(offset), self.time_at(x))))
        elif kind == 'left':
            self._frame_to(min(self.time_at(x - offset), self.frame[1] - SHORTEST), self.frame[1])
        else:
            self._frame_to(self.frame[0], max(self.time_at(x - offset), self.frame[0] + SHORTEST))

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag = None

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and not self.side_at(event.position().x()):
            self._drag = None
            self._frame_to(0, self.duration)

    def leaveEvent(self, event):
        self._hover = ''
        self.update()

    def paintEvent(self, event):
        t = theme()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        left, right = (self.x_of(at) for at in self.frame)
        accent = QColor(t.accent)
        tint = QColor(accent)
        tint.setAlpha(46 if is_dark(t) else 34)
        painter.fillRect(QRectF(left, 0, right - left, self.height()), tint)
        colour = self.colour(t)
        outside = QColor(colour)
        outside.setAlpha(72)
        if self.loud is not None:
            self.bars(painter, 0, left, outside)
            self.bars(painter, right, self.width(), outside)
            self.bars(painter, left, right, colour)
        if self.note:
            painter.setPen(QColor(t.text_muted))
            painter.drawText(self.rect().adjusted(0, 0, -px(10), -px(4)),
                             Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignBottom, tr(self.note))
        self.paint_playhead(painter, t)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self.view != (0, self.duration):                     # where in the project this is
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(t.border_strong))
            begin, end = (at / self.duration * self.width() for at in self.view)
            painter.drawRoundedRect(QRectF(begin, self.height() - 4, max(12.0, end - begin), 3), 1.5, 1.5)
        wide, tall, middle = px(10), px(26), self.height() / 2
        for side, x in (('left', left), ('right', right)):
            if not -1 <= x <= self.width() + 1:
                continue
            x = max(1.0, min(self.width() - 1.0, x))
            painter.fillRect(QRectF(x - 1.25, 0, 2.5, self.height()), accent)
            held = side == self._hover or self._drag is not None and self._drag[0] == side
            box = QRectF(max(0.0, min(self.width() - wide, x - wide / 2)), middle - tall / 2, wide, tall)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(accent.lighter(115) if held else accent)
            painter.drawRoundedRect(box, wide / 2, wide / 2)
            painter.setPen(QPen(QColor(40, 20, 30, 190), 1.4))
            painter.drawLine(QPointF(box.center().x(), middle - tall * .22), QPointF(box.center().x(), middle + tall * .22))
        painter.end()


class SplitLane(QFrame):
    """A head with the lane's name, and its wave."""
    listen = Signal(str, str, bool)     # role, 'solo' / 'mute', on

    def __init__(self, wave, least, most):
        super().__init__()
        self.setObjectName('splitLane')
        self.setProperty('stem', bool(wave.role))
        self.wave = wave
        self.setMinimumHeight(least)
        self.setMaximumHeight(most)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        row = QHBoxLayout(self)
        row.setContentsMargins(1, 1, 1, 1)
        row.setSpacing(0)
        head = QFrame()
        head.setObjectName('splitLaneHead')
        head.setFixedWidth(HEAD_WIDTH)
        column = QVBoxLayout(head)
        column.setContentsMargins(13, 6, 8, 6)
        column.setSpacing(5)
        column.addStretch(1)
        self.name = QLabel()
        self.name.setObjectName('splitLaneName')
        column.addWidget(self.name)
        self.solo = self.mute = None
        if wave.role:
            pair = ROLE_COLOURS[wave.role]
            self.name.setStyleSheet(f'color: {pair[0 if is_dark(theme()) else 1]};')
            buttons = QHBoxLayout()
            buttons.setContentsMargins(0, 0, 0, 0)
            buttons.setSpacing(5)
            self.solo = self._button('S', 'solo', '只听这一条，再点一下停')
            self.mute = self._button('M', 'mute', '试听时不放这一条')
            buttons.addWidget(self.solo)
            buttons.addWidget(self.mute)
            buttons.addStretch(1)
            column.addLayout(buttons)
        else:
            self.detail = QLabel()
            self.detail.setObjectName('splitLaneDetail')
            column.addWidget(self.detail)
        column.addStretch(1)
        row.addWidget(head)
        row.addWidget(wave, 1)

    def _button(self, letter, kind, tip):
        button = QPushButton(letter)
        button.setObjectName('splitLane' + kind.title())
        button.setCheckable(True)
        button.setEnabled(False)
        button.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        bind_text(button, tip, property='toolTip')
        bind_text(button, tip, property='accessibleName')
        button.clicked.connect(lambda on: self.listen.emit(self.wave.role, kind, on))
        return button
