"""The caption's 视频 page in the clip page's form (2026-12-06, user: "all of them the new keyframes").

Four rows — 位置, 缩放 (with the link), 旋转, 不透明度 — each with its coloured numbers, ‹ ◆ ›
and a key track over the cue, as ``studio/video_motion_list.MotionList`` shows a clip. The
numbers, the ◆ buttons and the writing stay the panel's own (``CaptionTransformPanel``,
``CaptionKeys``, ``CaptionKeyframeEditor``); this module only lays them out and draws the tracks.
A click on a diamond picks that key: the easing / copy / paste / delete row of the key editor
opens for it, and closes on a click on an empty part of a track.
"""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

from ..studio.video_motion_list import (DIVIDER_W, KEYS_W, NAME_W, VALUE_W, SplitColumns, ValueGrid, _Icon, _dark, _theme,
                                       colour, short_time, style_number)
from .caption_keyframes import layer

GROUPS = dict(position=('position_x', 'position_y'), scale=('scale_x', 'scale_y'), rotation=('rotation',),
              opacity=('opacity',))
TITLES = dict(position='位置', scale='缩放', rotation='旋转', opacity='不透明度')
# Caption numbers keep two decimals (100.00%); the clip list's 150 px column cut them (real window).
CAPTION_VALUE_W = VALUE_W + 26


class _CueStrip(QWidget):
    """Cue-local time (0 … cue length) across the strip."""
    INSET = 6

    def __init__(self, owner):
        super().__init__()
        self.owner = owner
        self.setMinimumWidth(48)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def length(self):
        cue = self.owner.cue
        return max(1, cue.end_ms - cue.start_ms) if cue is not None else 1

    def x_of(self, ms):
        return self.INSET + max(1., self.width() - 2 * self.INSET) * ms / self.length()

    def ms_at(self, x):
        width = max(1., self.width() - 2 * self.INSET)
        return int(round(min(max(x - self.INSET, 0.), width) / width * self.length()))

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.owner.cue is not None:
            self.pressed(event.position())
            event.accept()

    def pressed(self, point):
        self.owner.editor.seek(self.ms_at(point.x()))

    def playhead(self, painter):
        stamp = self.owner.stamp
        if stamp is None:
            return
        painter.setPen(QPen(QColor(_theme().accent), 1.5))
        x = self.x_of(stamp)
        painter.drawLine(QPointF(x, 0), QPointF(x, self.height()))


class CueRuler(_CueStrip):
    def __init__(self, owner):
        super().__init__(owner)
        self.setFixedHeight(22)
        self.setToolTip('点击移动播放头')

    def paintEvent(self, _event):
        theme, cue = _theme(), self.owner.cue
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        base = self.height() - 1.5
        painter.setPen(QPen(QColor(theme.border_strong), 1.))
        painter.drawLine(QPointF(self.INSET, base), QPointF(self.width() - self.INSET, base))
        if cue is None:
            return
        font = QFont(self.font())
        font.setPixelSize(10)
        painter.setFont(font)
        painter.setPen(QColor(theme.text_muted))
        for value, align in ((cue.start_ms, Qt.AlignmentFlag.AlignLeft), (cue.end_ms, Qt.AlignmentFlag.AlignRight)):
            painter.drawText(QRectF(0, 0, self.width(), 12), align, short_time(value))
        for step in range(1, 4):
            x = self.INSET + (self.width() - 2 * self.INSET) * step / 4
            painter.drawLine(QPointF(x, base - 4), QPointF(x, base))
        stamp = self.owner.stamp
        if stamp is not None:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(theme.accent))
            marker = QPainterPath()
            marker.addRoundedRect(QRectF(self.x_of(stamp) - 5, base - 9, 10, 10), 3, 3)
            painter.drawPath(marker)


class CueKeyTrack(_CueStrip):
    def __init__(self, owner, name):
        super().__init__(owner)
        self.name = name
        self.setFixedHeight(34)
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.setToolTip('点菱形选中这个关键帧（下面出现缓动、复制、删除），左右拖动移动它；点空白处移动播放头')

    def times(self):
        cue, lang = self.owner.cue, self.owner.lang
        if cue is None:
            return []
        curves = layer(cue, lang).get('keyframes', {})
        return sorted({point[0] for key in GROUPS[self.name] for point in curves.get(key, ())})

    def pressed(self, point):
        near = [ms for ms in self.times() if abs(self.x_of(ms) - point.x()) <= 6]
        self.grab = None
        if near:
            chosen = min(near, key=lambda ms: abs(self.x_of(ms) - point.x()))
            self.grab = (point, chosen)
            self.owner.pick(self.name, chosen)
            self.setFocus(Qt.FocusReason.MouseFocusReason)
        else:
            self.owner.pick(None, None)
            super().pressed(point)

    def mouseReleaseEvent(self, event):
        grab, self.grab = getattr(self, 'grab', None), None
        if grab is None or event.button() != Qt.MouseButton.LeftButton:
            return
        start, ms = grab
        if abs(event.position().x() - start.x()) <= 4:
            return
        # A dragged diamond moves its key (and its partner's, 位置 X / Y) as the old strip did.
        delta = self.ms_at(event.position().x()) - self.ms_at(start.x())
        if delta:
            self.owner.move_picked(delta)

    def keyPressEvent(self, event):
        from PySide6.QtGui import QKeySequence
        for shortcut, action in ((QKeySequence.StandardKey.Copy, 'copy'), (QKeySequence.StandardKey.Paste, 'paste'),
                                 (QKeySequence.StandardKey.Delete, 'delete')):
            if event.matches(shortcut):
                self.owner.act(action)
                return
        super().keyPressEvent(event)

    def paintEvent(self, _event):
        theme = _theme()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        middle = self.height() / 2
        painter.setPen(QPen(QColor(theme.border), 1.))
        painter.drawLine(QPointF(self.INSET, middle), QPointF(self.width() - self.INSET, middle))
        times, tint = self.times(), colour(self.name)
        if len(times) > 1:
            band = QColor(tint)
            band.setAlpha(0x55 if not _dark() else 0x66)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(band)
            left, right = self.x_of(times[0]), self.x_of(times[-1])
            painter.drawRoundedRect(QRectF(left, middle - 4, max(1., right - left), 8), 4, 4)
        picked = self.owner.picked
        for ms in times:
            x = self.x_of(ms)
            here = ms == self.owner.stamp or picked == (self.name, ms)
            size = 6.5 if here else 5.
            diamond = QPolygonF([QPointF(x, middle - size), QPointF(x + size, middle),
                                 QPointF(x, middle + size), QPointF(x - size, middle)])
            painter.setPen(QPen(tint, 1.5) if here else Qt.PenStyle.NoPen)
            painter.setBrush(QColor(theme.surface) if here else tint)
            painter.drawPolygon(diamond)
        self.playhead(painter)


class CaptionMotionRow(QFrame):
    def __init__(self, owner, name, values, keys):
        super().__init__()
        self.setObjectName('motionRow')
        self.setFixedHeight(42)
        row = QHBoxLayout(self)
        row.setContentsMargins(4, 0, 4, 0)
        row.setSpacing(0)
        self.head = head = QWidget()
        head.setFixedWidth(NAME_W)
        head_row = QHBoxLayout(head)
        head_row.setContentsMargins(2, 0, 4, 0)
        head_row.setSpacing(6)
        self.icon = _Icon(name)
        head_row.addWidget(self.icon)
        self.label = label = QLabel(TITLES[name])
        label.setObjectName('motionRowName')
        head_row.addWidget(label, 1)
        row.addWidget(head)
        for widget in values:
            if hasattr(widget, 'value'):
                style_number(widget, name)
        self.box = box = ValueGrid(values)
        box.setFixedWidth(CAPTION_VALUE_W)
        row.addWidget(box)
        holder = QWidget()
        holder.setFixedWidth(KEYS_W)
        key_row = QHBoxLayout(holder)
        key_row.setContentsMargins(0, 0, 0, 0)
        key_row.addWidget(keys, 0, Qt.AlignmentFlag.AlignCenter)
        keys.prev.setFixedSize(15, 28)
        keys.next.setFixedSize(15, 28)
        keys.diamond.setFixedSize(22, 22)
        row.addWidget(holder)
        row.addSpacing(DIVIDER_W)                  # the list's divider sits here
        self.track = CueKeyTrack(owner, name)
        row.addWidget(self.track, 1)
        tint = colour(name).name()
        theme = _theme()
        self.setStyleSheet(
            f" QLabel#motionRowName {{ color: {theme.text}; font-weight: 500; }}"
            f" QAbstractSpinBox {{ background: transparent; border: 0;"
            f" color: {tint}; font-size: 14px; font-weight: 600; padding: 0 1px; border-radius: 4px; }}"
            f" QAbstractSpinBox:hover {{ background: {theme.surface_elevated}; }}"
            f" QAbstractSpinBox:disabled {{ color: {theme.disabled}; }}")


class CaptionMotionList(QWidget, SplitColumns):
    """Ruler and four rows over the cue; ``refresh`` follows the playhead and the keys."""

    def __init__(self, panel, editor):
        super().__init__()
        self.panel, self.editor = panel, editor
        self.cue = self.lang = self.stamp = None
        self.picked = None
        self.setObjectName('captionMotionList')
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        header = QHBoxLayout()
        header.setContentsMargins(4, 0, 4, 0)
        self.hint = hint = QLabel('数字按住左右拖：Shift 快 · Alt 细')
        hint.setObjectName('softMeta')
        hint.setFixedWidth(NAME_W + CAPTION_VALUE_W + KEYS_W)
        header.addWidget(hint)
        header.addSpacing(DIVIDER_W)
        self.ruler = CueRuler(self)
        header.addWidget(self.ruler, 1)
        layout.addLayout(header)
        controls, keys = panel.controls, panel.key_buttons
        self.rows = {
            'position': CaptionMotionRow(self, 'position', [controls['position_x'], controls['position_y']], keys['position_x']),
            'scale': CaptionMotionRow(self, 'scale', [controls['scale_x'], controls['scale_y'], panel.link], keys['scale_x']),
            'rotation': CaptionMotionRow(self, 'rotation', [controls['rotation']], keys['rotation']),
            'opacity': CaptionMotionRow(self, 'opacity', [controls['opacity']], keys['opacity']),
        }
        for row in self.rows.values():
            layout.addWidget(row)
        self._init_split('studio/caption_motion_split', CAPTION_VALUE_W)
        self.apply_split()

    def showEvent(self, event):
        super().showEvent(event)
        self.apply_split()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.apply_split()

    def pick(self, name, ms):
        """A diamond (or nothing): the key editor's selection follows, and its row opens or closes."""
        self.picked = (name, ms) if name is not None else None
        editor = self.editor
        editor.selection = {(key, ms) for key in GROUPS[name]} if name is not None else set()
        editor.set_open(name is not None)
        if name is not None:
            editor.seek(ms)
        self.update_tracks()

    def move_picked(self, delta):
        if self.picked is None:
            return
        name, ms = self.picked
        self.editor.change('move', delta)
        if (GROUPS[name][0], ms + delta) in self.editor.selection:
            self.picked = (name, ms + delta)
        self.update_tracks()

    def act(self, action):
        """Copy / paste / delete on the picked key (Ctrl+C / Ctrl+V / Delete on a track)."""
        self.editor.change(action)
        if action == 'delete':
            self.pick(None, None)
        self.update_tracks()

    def refresh(self):
        cue, lang, stamp = self.editor.target()
        if cue is not self.cue or lang != self.lang:
            self.picked = None
            self.editor.set_open(False)
        self.cue, self.lang, self.stamp = cue, lang, stamp
        self.update_tracks()

    def update_tracks(self):
        self.ruler.update()
        for row in self.rows.values():
            row.track.update()
