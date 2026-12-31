"""The caption's 视频 page in the clip page's form (2026-12-06, user: "all of them the new keyframes").

Four rows — 位置, 缩放 (with the link), 旋转, 不透明度 — each with its coloured numbers, ‹ ◆ ›
and a key track over the cue, made of the same parts as ``studio/video_motion_list.MotionList``
and with the same divider (``LaneSplit``). The numbers, the ◆ buttons and the writing stay the
panel's own (``CaptionTransformPanel``, ``CaptionKeys``, ``CaptionKeyframeEditor``); this module
only lays them out and draws the tracks. A click on a diamond picks that key: the easing / copy /
paste / delete row of the key editor opens for it, and closes on a click on an empty part of a track.
"""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QFrame, QHBoxLayout, QSizePolicy, QVBoxLayout, QWidget

from ..studio.video_motion_list import (KEYS_GAP, LANE_GAP, LINE_H, ROW_RIGHT, RULER_H, STEP_KEYS, TRACK_MIN, LaneSplit,
                                       MotionList, NumberLine, RulerMarks, _assemble, _dark, _head, _theme, colour,
                                       compact_keys, dress_row, paint_lane, style_number)
from .caption_keyframes import layer

GROUPS = dict(position=('position_x', 'position_y'), scale=('scale_x', 'scale_y'), rotation=('rotation',),
              opacity=('opacity',))
TITLES = dict(position='位置', scale='缩放', rotation='旋转', opacity='不透明度')


class _CueStrip(QWidget):
    """Cue-local time (0 … cue length) across the strip."""
    INSET = 6

    def __init__(self, owner):
        super().__init__()
        self.owner = owner
        self.setMinimumWidth(TRACK_MIN)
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
        painter.setPen(QPen(QColor(_theme().accent), 2.))
        x = self.x_of(stamp)
        painter.drawLine(QPointF(x, 0), QPointF(x, self.height()))


class CueRuler(_CueStrip, RulerMarks):
    def __init__(self, owner):
        super().__init__(owner)
        self.setFixedHeight(RULER_H)
        self.setToolTip('点击移动播放头')

    def project_span(self):
        cue = self.owner.cue
        return (cue.start_ms, cue.end_ms) if cue is not None else None

    def x_at(self, project_ms):
        return self.x_of(project_ms - self.owner.cue.start_ms)

    def paintEvent(self, _event):
        stamp = self.owner.stamp
        self.paint_ruler(self.x_of(stamp) if stamp is not None else None)


class CueKeyTrack(_CueStrip):
    def __init__(self, owner, name):
        super().__init__(owner)
        self.name, self.last = name, False
        self.setFixedHeight(LINE_H)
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
        painter = QPainter(self)
        if not painter.isActive():
            return
        try:
            self._draw_contents(painter, _event)
        finally:
            painter.end()

    def _draw_contents(self, painter, _event):
        theme = _theme()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        paint_lane(painter, QRectF(self.rect()), bottom=self.last)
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
    wash = None

    def __init__(self, owner, name, values, keys):
        super().__init__()
        self.name = self.kind = name
        self.setObjectName('motionRow')
        self.setFixedHeight(LINE_H)
        numbers = [widget for widget in values if hasattr(widget, 'value')]
        self.beside = [widget for widget in values if widget not in numbers]      # the 等比 link
        for widget in numbers:
            style_number(widget, name)
        self.head, self.icon, self.label, line, self.cell = _head(name, TITLES[name])
        for widget in self.beside:
            self.cell.layout().insertWidget(1, widget)
        self.box = NumberLine(numbers)
        compact_keys(keys)
        line.addWidget(self.box, 1)
        line.addSpacing(KEYS_GAP)
        line.addWidget(keys)
        self.track = CueKeyTrack(owner, name)
        _assemble(self, self.head, self.track)


class CaptionMotionList(LaneSplit, QWidget):
    """Ruler and four rows over the cue; ``refresh`` follows the playhead and the keys."""
    KEYS_ROOM = STEP_KEYS                                # no ×: the ◆ button and the key editor delete
    NUMBERS_ROOM = {2: (88, 98)}                         # two decimals (119.85)

    def __init__(self, panel, editor):
        super().__init__()
        self.panel, self.editor = panel, editor
        self.cue = self.lang = self.stamp = None
        self.picked = None
        self.setObjectName('captionMotionList')
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)                             # the lanes touch: one band, one playhead line
        header = QHBoxLayout()
        header.setContentsMargins(0, 0, ROW_RIGHT, 0)
        header.setSpacing(0)
        self.corner = QWidget()
        self.corner.setObjectName('motionListCorner')
        self.corner.setToolTip(MotionList.HINT)
        header.addWidget(self.corner)
        header.addSpacing(LANE_GAP)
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
            row.label.setToolTip(MotionList.HINT)
            row.icon.setToolTip(row.label.text())        # the name, also when only the icon is left
            layout.addWidget(row)
        row.track.last = True                            # the band's round corners end here
        self._init_split()
        self.restyle()

    def split_rows(self):
        return list(self.rows.values())

    def restyle(self):
        for row in self.split_rows():
            dress_row(row)
        self.apply_split()

    refresh_theme_palette = restyle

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

    def refresh(self, *, target=None):
        cue, lang, stamp = target or self.editor.target()
        identity = (id(self.panel.page.project), getattr(cue, 'id', None), lang)
        if identity != getattr(self, '_identity', None):
            self._identity = identity
            self.picked = None
            self.editor.set_open(False)
        self.cue, self.lang, self.stamp = cue, lang, stamp
        self.update_tracks()

    def update_tracks(self):
        self.ruler.update()
        for row in self.rows.values():
            row.track.update()
