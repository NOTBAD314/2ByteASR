"""The keyframes of the chosen shape as small tracks on the 动画 page (2026-12-11, the user's draft 2).

One row per value: its diamond, its name, a bar as long as the clip with the value's keys on it, the number at
the playhead. One playhead runs through all rows. A click on a bar moves the playhead there (dragging scrubs), a
click on a key goes to the key, a dragged key changes its time; the diamond adds or removes the key at the
playhead. The seven values every shape has are always shown; a path, a soft edge or a path effect gets a row while it
has keys (``show(..., extra=...)``).

``KeyTracks`` only draws and tells: ``seek(ms)`` and ``key_moved(row, from, to)`` in the clip's source time.
"""
from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFontMetricsF, QPainter, QPen
from PySide6.QtWidgets import QSizePolicy, QWidget

from ..i18n import current_language, tr
from .mask_draft_kit import font_px
from .shape_card_parts import mix, value_font
from .shape_card_widgets import KeyDiamond, diamond_path, look

ROW, BAR = 28, 20
LEFT, RIGHT = 76, 64                # where the bars begin; the room of the numbers
WIDEST = 112                        # where they begin at most, when the names of another language need more room
PLAYHEAD = '#f08f78'
GRAB, SNAP = 8., 6.                 # pixels: a key is taken this near; a dragged one stops at the playhead


class Track:
    """One row: ``name`` (what ``key_moved`` tells), its words, its diamond, and its number (or ready text)."""

    def __init__(self, name, label, key, value=None, text=''):
        self.name, self.label, self.key, self.value, self.text = name, label, key, value, text
        self.times, self.state = (), 'none'


class KeyTracks(QWidget):
    seek = Signal(int, bool)                        # source ms, let go
    key_moved = Signal(object, int, int)
    toggled = Signal(object)                        # the diamond of an extra row

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('video_shape_tracks')
        self.rows, self.extra, self._spare = [], [], []
        self.span, self.now = (0, 1), 0
        self.left = LEFT
        self.hot = self.drag = None
        self.setMouseTracking(True)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setFixedHeight(ROW)
        self._wanted = None                         # where a scrub wants the playhead: told once per frame
        self._calm = QTimer(self, interval=16, singleShot=True)
        self._calm.timeout.connect(self._tell)

    def add(self, name, label, key, value):
        """A row that is always there; ``value``: its ``PlainValue``."""
        key.setParent(self)
        value.setParent(self)
        self.rows.append(Track(name, label, key, value))
        self._lay()

    def all(self):
        return [*self.rows, *self.extra]

    def show_keys(self, span, now, rows, extra):
        """``rows``: name -> (times, state) of the standing rows; ``extra``: (name, label, times, state, text) ones."""
        self.span, self.now = (int(span[0]), max(int(span[0])+1, int(span[1]))), int(now)
        for row in self.rows:
            row.times, row.state = rows.get(row.name, ((), 'none'))
        while len(self.extra) < len(extra):
            key = self._spare.pop() if self._spare else self._diamond()
            key.show()
            self.extra.append(Track(None, '', key))
        while len(self.extra) > len(extra):
            key = self.extra.pop().key
            key.hide()
            self._spare.append(key)
        for row, (name, label, times, state, text) in zip(self.extra, extra):
            row.name, row.label, row.times, row.state, row.text = name, label, times, state, text
            row.key.set_state(state)
            row.key.setEnabled(self.isEnabled())
        self._lay()
        self.update()

    def set_now(self, now):
        """The playhead alone (while playing)."""
        if int(now) != self.now:
            self.now = int(now)
            self.update()

    def _diamond(self):
        key = KeyDiamond(self)
        key.clicked.connect(lambda _on=False: self.toggled.emit(next(row.name for row in self.extra if row.key is key)))
        return key

    # ---- places
    def _room(self):
        """Room for the names: as drawn for Chinese, more when another language needs it."""
        if current_language().startswith('zh'):
            return LEFT
        metrics = QFontMetricsF(font_px(self.font(), 12.5, True))
        need = max((math.ceil(metrics.horizontalAdvance(tr(row.label))) for row in self.all()), default=0)+18
        return min(WIDEST, max(LEFT, need))

    def _lay(self):
        rows = self.all()
        self.left = self._room()
        self.setFixedHeight(max(1, len(rows))*ROW)
        for index, row in enumerate(rows):
            row.key.move(-3, index*ROW+(ROW-row.key.height())//2)
            if row.value is not None:
                row.value.setFixedWidth(RIGHT-4)
                row.value.move(self.width()-RIGHT+4, index*ROW+(ROW-row.value.height())//2)

    def resizeEvent(self, event):
        self._lay()
        super().resizeEvent(event)

    def bar(self):
        """(left, right) of the time on the bars: inside their rounded ends."""
        return self.left+7., self.width()-RIGHT-7.

    def x_of(self, ms):
        left, right = self.bar()
        return left+(right-left)*min(1., max(0., (ms-self.span[0])/(self.span[1]-1-self.span[0] or 1)))

    def ms_at(self, x):
        left, right = self.bar()
        share = min(1., max(0., (x-left)/max(1., right-left)))
        return round(self.span[0]+share*(self.span[1]-1-self.span[0]))

    # ---- the mouse
    def _at(self, point):
        """(row number, key time or None) under the pointer, or None off the bars."""
        index = int(point.y()//ROW)
        rows = self.all()
        if not (0 <= index < len(rows) and self.left-4 <= point.x() <= self.width()-RIGHT+4):
            return None
        near = min(rows[index].times, key=lambda at: abs(self.x_of(at)-point.x()), default=None)
        return index, near if near is not None and abs(self.x_of(near)-point.x()) <= GRAB else None

    def mousePressEvent(self, event):
        hit = self._at(event.position()) if event.button() == Qt.LeftButton else None
        if hit is None or not self.isEnabled():
            return super().mousePressEvent(event)
        self.drag = dict(row=hit[0], key=hit[1], at=hit[1], from_=event.position().x(), moved=False)
        if hit[1] is None:
            self._want(self.ms_at(event.position().x()))
        event.accept()

    def mouseMoveEvent(self, event):
        x = event.position().x()
        if self.drag is None:
            hit = self._at(event.position())
            if hit != self.hot:
                self.hot = hit
                self.setCursor(Qt.PointingHandCursor) if hit else self.unsetCursor()
                self.update()
            return
        if self.drag['key'] is None:
            self._want(self.ms_at(x))
        elif self.drag['moved'] or abs(x-self.drag['from_']) >= 3:
            self.drag['moved'] = True
            self.drag['at'] = self.now if abs(x-self.x_of(self.now)) <= SNAP else self.ms_at(x)
            self.update()
        event.accept()

    def mouseReleaseEvent(self, event):
        drag, self.drag = self.drag, None
        if drag is None or event.button() != Qt.LeftButton:
            return super().mouseReleaseEvent(event)
        if drag['key'] is None:
            self._calm.stop()
            self._wanted = None
            self.seek.emit(self.ms_at(event.position().x()), True)
        elif drag['moved']:
            if drag['at'] != drag['key']:
                self.key_moved.emit(self.all()[drag['row']].name, int(drag['key']), int(drag['at']))
        else:
            self.seek.emit(int(drag['key']), True)
        self.update()
        event.accept()

    def leaveEvent(self, event):
        if self.hot is not None and self.drag is None:
            self.hot = None
            self.update()
        super().leaveEvent(event)

    def _want(self, ms):
        self._wanted = ms
        self.now = ms
        self.update()
        if not self._calm.isActive():
            self._calm.start()

    def _tell(self):
        if self._wanted is not None:
            wanted, self._wanted = self._wanted, None
            self.seek.emit(wanted, False)

    # ---- painting
    def paintEvent(self, event):
        c = look()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        if not self.isEnabled():
            painter.setOpacity(.5)
        rows = self.all()
        font = font_px(self.font(), 12.5, True)
        metrics = QFontMetricsF(font)
        line = QColor(mix(c.input, c.key, .45))
        for index, row in enumerate(rows):
            middle = index*ROW+ROW/2
            painter.setFont(font)
            painter.setPen(QColor(c.tx2))
            words = metrics.elidedText(tr(row.label), Qt.ElideRight, self.left-17)
            painter.drawText(QRectF(16, index*ROW, self.left-16, ROW), Qt.AlignVCenter | Qt.AlignLeft, words)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(c.input))
            painter.drawRoundedRect(QRectF(self.left, middle-BAR/2, self.width()-self.left-RIGHT, BAR), 6, 6)
            times = sorted(self.drag['at'] if self.drag and self.drag['row'] == index and at == self.drag['key'] else at
                           for at in row.times)
            if len(times) > 1:
                painter.setBrush(line)
                painter.drawRoundedRect(QRectF(self.x_of(times[0]), middle-1.5, self.x_of(times[-1])-self.x_of(times[0]), 3), 1.5, 1.5)
            if row.value is None and row.text:
                painter.setFont(value_font(self))
                painter.setPen(QColor(c.key if row.state == 'on' else c.tx))
                painter.drawText(QRectF(self.width()-RIGHT, index*ROW, RIGHT, ROW), Qt.AlignVCenter | Qt.AlignRight, row.text)
        x = self.x_of(self.now)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(PLAYHEAD))
        painter.drawRoundedRect(QRectF(x-1, 0, 2, len(rows)*ROW), 1, 1)
        for index, row in enumerate(rows):
            for at in row.times:
                held = self.drag is not None and self.drag['row'] == index and at == self.drag['key']
                self._key(painter, QPointF(self.x_of(self.drag['at'] if held else at), index*ROW+ROW/2),
                          held or (at == self.now and row.state == 'on'), self.hot == (index, at), c)
        painter.end()

    @staticmethod
    def _key(painter, centre, here, hot, c):
        half = 6.6 if hot else 5.6
        if here:
            halo = QColor(c.key)
            halo.setAlphaF(.24)
            painter.setPen(Qt.NoPen)
            painter.setBrush(halo)
            painter.drawPath(diamond_path(centre, half+4))
        painter.setPen(QPen(QColor(c.key), 1.6))
        painter.setBrush(QColor(c.key if here else c.input))
        painter.drawPath(diamond_path(centre, half))
