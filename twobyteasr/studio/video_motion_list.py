"""The 视频 page's transform list: values and their keyframes in one place (2026-12-05).

User (on the drafts, version 4): no small preview picture, no separate keyframe row and no
value shown twice. Each of 位置 / 缩放 / 旋转 / 不透明度 is one row: coloured name, large
numbers that drag left / right (Shift fast, Alt fine), ‹ ◆ › and that property's keys on a
strip under a shared time ruler. Under the list sits a Motion-style easing editor: one large
curve where dragging the left half sets 出 and the right half 入, 平滑 / 线性 / 定格, six
presets, and the 3×3 anchor grid beside them.

Nothing here owns data. Values stay in the page's existing boxes (the rest of Studio reads
them); keys are written by ``video_property_keys``; curves go through the keyframe section's
``set_curves`` / live preview, so every edit is one undo step as before.
"""
from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QMenu, QPushButton, QSizePolicy, QToolButton,
                               QVBoxLayout, QWidget)

from ..timeline import easing
from ..timeline.clip_time_mapper import project_to_source, source_to_project
from . import video_property_keys as keys

# Row colours of the approved draft (light) and lighter ones for dark themes.
COLORS = {'position': ('#9A5A0C', '#E0A75A'), 'scale': ('#3F7D4E', '#7CC48E'),
          'rotation': ('#2F6FB5', '#79AEEA'), 'opacity': ('#7A55B8', '#B596EA')}
NAME_W, VALUE_W, KEYS_W = 84, 150, 56
# (name, 出 %, 入 %) of the draft's six presets.
PRESETS = (('线性', 0, 0), ('缓入', 55, 0), ('缓出', 0, 55), ('缓入缓出', 50, 50),
           ('急起缓停', 8, 85), ('缓起急停', 85, 8))
SMOOTH = (33, 33)


def _theme():
    from ..design.studio_theme import _active_theme
    return _active_theme(None)


def _dark():
    return QColor(_theme().surface).lightnessF() < .5


def colour(name):
    light, dark = COLORS[name]
    return QColor(dark if _dark() else light)


class _Icon(QWidget):
    def __init__(self, name, parent=None):
        super().__init__(parent)
        self.name = name
        self.setFixedSize(24, 24)

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        tint = colour(self.name)
        back = QColor(tint)
        back.setAlpha(40)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(back)
        painter.drawRoundedRect(QRectF(0, 0, 24, 24), 7, 7)
        painter.setPen(QPen(tint, 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        line = lambda x1, y1, x2, y2: painter.drawLine(QPointF(x1, y1), QPointF(x2, y2))
        if self.name == 'position':
            line(12, 5, 12, 19); line(5, 12, 19, 12)
            for a, b, c, d, e, f in ((10, 7, 12, 5, 14, 7), (10, 17, 12, 19, 14, 17),
                                     (7, 10, 5, 12, 7, 14), (17, 10, 19, 12, 17, 14)):
                line(a, b, c, d); line(c, d, e, f)
        elif self.name == 'scale':
            line(6, 18, 18, 6); line(13, 6, 18, 6); line(18, 6, 18, 11); line(6, 13, 6, 18); line(6, 18, 11, 18)
        elif self.name == 'rotation':
            painter.drawArc(QRectF(6, 6, 12, 12), 30 * 16, 290 * 16)
            line(17.5, 4.5, 17.5, 8.5); line(17.5, 8.5, 13.5, 8.5)
        else:
            painter.drawEllipse(QRectF(6, 6, 12, 12))
            line(12, 6, 12, 18); line(14.5, 7, 14.5, 17); line(16.5, 9, 16.5, 15)


# ------------------------------------------------------------ time strip


class _Strip(QWidget):
    """Shared clip-time mapping for the ruler and the key tracks."""
    INSET = 6

    def __init__(self, owner, parent=None):
        super().__init__(parent)
        self.owner = owner
        self.setMinimumWidth(48)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._dragging = False

    def span(self):
        clip = self.owner.clip
        return (clip.source_in_ms, clip.source_out_ms) if clip is not None else (0, 1)

    def x_of(self, source_ms):
        low, high = self.span()
        width = max(1., self.width() - 2 * self.INSET)
        return self.INSET + width * (source_ms - low) / max(1, high - low)

    def ms_at(self, x):
        low, high = self.span()
        width = max(1., self.width() - 2 * self.INSET)
        return int(round(low + (min(max(x - self.INSET, 0.), width) / width) * (high - low)))

    def seek_source(self, source_ms):
        clip, page = self.owner.clip, self.owner.page
        if clip is None:
            return
        project_ms = source_to_project(clip, int(source_ms))
        if project_ms is None:
            return
        project_ms = max(clip.timeline_in_ms, min(clip.timeline_out_ms - 1, project_ms))
        page._seek(project_ms / 1000., cut_jump=True)
        page.timeline.set_playhead(project_ms)
        self.owner.refresh(force=True)

    def mousePressEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton or self.owner.clip is None:
            return
        self._dragging = True
        self.pressed(event.position())
        event.accept()

    def pressed(self, point):
        self.seek_source(self.ms_at(point.x()))

    def mouseMoveEvent(self, event):
        if self._dragging:
            self.seek_source(self.ms_at(event.position().x()))

    def mouseReleaseEvent(self, event):
        self._dragging = False

    def playhead_line(self, painter, top, bottom):
        stamp = self.owner.stamp
        if stamp is None:
            return
        low, high = self.span()
        if not low <= stamp <= high:
            return
        painter.setPen(QPen(QColor(_theme().accent), 1.5))
        x = self.x_of(stamp)
        painter.drawLine(QPointF(x, top), QPointF(x, bottom))


def short_time(ms):
    """m:ss.s — two of them fit over a narrow strip."""
    ms = max(0, int(ms))
    minutes, rest = divmod(ms, 60_000)
    return f'{minutes}:{rest / 1000:04.1f}'


class TimeRuler(_Strip):
    def __init__(self, owner, parent=None):
        super().__init__(owner, parent)
        self.setFixedHeight(22)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip('点或拖动移动播放头')

    def paintEvent(self, _event):
        theme, clip = _theme(), self.owner.clip
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        base = self.height() - 1.5
        painter.setPen(QPen(QColor(theme.border_strong), 1.))
        painter.drawLine(QPointF(self.INSET, base), QPointF(self.width() - self.INSET, base))
        if clip is None:
            return
        font = QFont(self.font())
        font.setPixelSize(10)
        painter.setFont(font)
        painter.setPen(QColor(theme.text_muted))
        for value, align in ((clip.timeline_in_ms, Qt.AlignmentFlag.AlignLeft),
                             (clip.timeline_out_ms, Qt.AlignmentFlag.AlignRight)):
            painter.drawText(QRectF(0, 0, self.width(), 12), align, short_time(value))
        for step in range(1, 4):
            x = self.INSET + (self.width() - 2 * self.INSET) * step / 4
            painter.drawLine(QPointF(x, base - 4), QPointF(x, base))
        stamp = self.owner.stamp
        low, high = self.span()
        if stamp is not None and low <= stamp <= high:
            x = self.x_of(stamp)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(theme.accent))
            marker = QPainterPath()
            marker.addRoundedRect(QRectF(x - 5, base - 9, 10, 10), 3, 3)
            painter.drawPath(marker)


class KeyTrack(_Strip):
    """One property's keys: a light tinted band from the first to the last, diamonds in its colour."""

    def __init__(self, owner, name, parent=None):
        super().__init__(owner, parent)
        self.name = name
        self.setFixedHeight(34)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip('点菱形跳到那个关键帧；点空白处移动播放头')

    def times(self):
        return keys.key_times(self.owner.clip, keys.GROUPS[self.name])

    def pressed(self, point):
        self.owner.select(self.name)
        near = [ms for ms in self.times() if abs(self.x_of(ms) - point.x()) <= 6]
        if near:
            self._dragging = False
            chosen = min(near, key=lambda ms: abs(self.x_of(ms) - point.x()))
            self.seek_source(chosen)
            self.owner.key_picked.emit(self.name, int(chosen))
        else:
            self.owner.key_cleared.emit()
            super().pressed(point)

    def paintEvent(self, _event):
        theme = _theme()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        middle = self.height() / 2
        painter.setPen(QPen(QColor(theme.border), 1.))
        painter.drawLine(QPointF(self.INSET, middle), QPointF(self.width() - self.INSET, middle))
        times = self.times()
        tint = colour(self.name)
        if len(times) > 1:
            band = QColor(tint)
            band.setAlpha(0x55 if not _dark() else 0x66)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(band)
            left, right = self.x_of(times[0]), self.x_of(times[-1])
            painter.drawRoundedRect(QRectF(left, middle - 4, max(1., right - left), 8), 4, 4)
        stamp = self.owner.stamp
        for ms in times:
            x = self.x_of(ms)
            here = ms == stamp
            size = 6.5 if here else 5.
            diamond = QPolygonF([QPointF(x, middle - size), QPointF(x + size, middle),
                                 QPointF(x, middle + size), QPointF(x - size, middle)])
            painter.setPen(QPen(tint, 1.5) if here else Qt.PenStyle.NoPen)
            painter.setBrush(QColor(theme.surface) if here else tint)
            painter.drawPolygon(diamond)
        self.playhead_line(painter, 0, self.height())


# ------------------------------------------------------------ rows


def style_number(spin, name):
    """A large coloured number without a frame or arrows; drags left / right."""
    from PySide6.QtWidgets import QAbstractSpinBox
    spin.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
    spin.setFrame(False)
    spin.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
    spin.scrub_shift_fast = True
    spin.setProperty('motionNumber', name)
    spin.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
    spin.setMinimumWidth(30)
    spin.setFixedHeight(26)


class MotionRow(QFrame):
    def __init__(self, owner, name, title, values, property_keys):
        super().__init__()
        self.owner, self.name, self.values, self.keys = owner, name, list(values), property_keys
        self.setObjectName('motionRow')
        self.setFixedHeight(42)
        row = QHBoxLayout(self)
        row.setContentsMargins(4, 0, 4, 0)
        row.setSpacing(0)
        head = QWidget()
        head.setFixedWidth(NAME_W)
        head_row = QHBoxLayout(head)
        head_row.setContentsMargins(2, 0, 4, 0)
        head_row.setSpacing(6)
        self.icon = _Icon(name)
        head_row.addWidget(self.icon)
        self.label = QLabel(title)
        self.label.setObjectName('motionRowName')
        head_row.addWidget(self.label, 1)
        row.addWidget(head)
        box = QWidget()
        box.setFixedWidth(VALUE_W)
        value_row = QHBoxLayout(box)
        value_row.setContentsMargins(0, 0, 0, 0)
        value_row.setSpacing(2)
        for widget in self.values:
            value_row.addWidget(widget, 1 if hasattr(widget, 'value') else 0, Qt.AlignmentFlag.AlignVCenter)
        row.addWidget(box)
        holder = QWidget()
        holder.setFixedWidth(KEYS_W)
        key_row = QHBoxLayout(holder)
        key_row.setContentsMargins(0, 0, 0, 0)
        key_row.addWidget(property_keys, 0, Qt.AlignmentFlag.AlignCenter)
        property_keys.prev.setFixedSize(15, 28)
        property_keys.next.setFixedSize(15, 28)
        property_keys.diamond.setFixedSize(22, 22)
        row.addWidget(holder)
        self.track = KeyTrack(owner, name)
        row.addWidget(self.track, 1)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def mousePressEvent(self, event):
        self.owner.select(self.name)
        super().mousePressEvent(event)


class _Picker(QObject):
    """Choosing a row by touching any of its numbers or buttons."""

    def __init__(self, owner, name):
        super().__init__(owner)
        self.owner, self.name = owner, name

    def eventFilter(self, _watched, event):
        if event.type() in (QEvent.Type.MouseButtonPress, QEvent.Type.FocusIn):
            self.owner.select(self.name)
        return False


class MotionList(QWidget):
    """Header (hint + ruler) and the four rows."""
    selected = Signal(str)
    # 2026-12-06 (user): the easing editor opens when a diamond is clicked, and closes on a click
    # on an empty part of a key track.
    key_picked = Signal(str, int)
    key_cleared = Signal()

    def __init__(self, page, parent=None):
        super().__init__(parent)
        self.page = page
        self.setObjectName('motionList')
        self.rows: dict[str, MotionRow] = {}
        self.clip, self.stamp, self._state = None, None, None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        header = QHBoxLayout()
        header.setContentsMargins(4, 0, 4, 0)
        header.setSpacing(0)
        self.hint = QLabel('数字按住左右拖：Shift 快 · Alt 细')
        self.hint.setObjectName('softMeta')
        self.hint.setFixedWidth(NAME_W + VALUE_W + KEYS_W)
        header.addWidget(self.hint)
        self.ruler = TimeRuler(self)
        header.addWidget(self.ruler, 1)
        layout.addLayout(header)
        self.body = layout
        self.timer = QTimer(self, interval=90)
        self.timer.timeout.connect(self.follow_clock)
        if hasattr(page, 'undo_stack'):
            getattr(page.undo_stack, 'inspectorIndexChanged', page.undo_stack.indexChanged).connect(lambda *_: self.isVisible() and self.refresh(force=True))
        self.ease = None

    def follow_clock(self):
        self.refresh()
        for row in self.rows.values():
            if row.keys.isVisible():
                row.keys.refresh()

    def add_row(self, name, title, values, property_keys):
        property_keys.clock_owner = self
        property_keys.timer.stop()
        row = MotionRow(self, name, title, values, property_keys)
        self.rows[name] = row
        self.body.addWidget(row)
        for widget in list(values) + [property_keys.prev, property_keys.diamond, property_keys.next]:
            widget.installEventFilter(_Picker(self, name))
            line = getattr(widget, 'lineEdit', None)
            if callable(line):
                line().installEventFilter(_Picker(self, name))
        self.restyle()
        return row

    def active(self):
        return keys.active_group(self.page)

    def select(self, name):
        if name not in keys.GROUPS:
            return
        changed = self.active() != name
        self.page._active_key_group = name
        if changed:
            self.restyle()
            self.selected.emit(name)

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh(force=True)
        self.timer.start()

    def hideEvent(self, event):
        self.timer.stop()
        super().hideEvent(event)

    def refresh(self, force=False):
        page = self.page
        clip = None
        if getattr(page, 'project', None) is not None and hasattr(page, '_selected_video_clip'):
            clip = page._selected_video_clip()[1]
        stamp = keys.playhead_source_ms(page, clip) if clip is not None else None
        motion = ((clip.effects or {}).get(keys.MOTION) if clip is not None else None)
        state = (id(clip), id(motion), stamp, clip.source_in_ms if clip else None,
                 clip.source_out_ms if clip else None, self.active())
        if state == self._state and not force:
            return
        new_clip = clip is not self.clip
        if new_clip and clip is not None and not keys.key_times(clip, keys.GROUPS[self.active()]):
            # A newly selected clip opens on its first animated row.
            first = next((name for name in keys.GROUPS if keys.key_times(clip, keys.GROUPS[name])), None)
            if first is not None:
                self.page._active_key_group = first
                self.restyle()
                state = state[:-1] + (first,)
        previous = self._state
        self._state = state
        self.clip, self.stamp = clip, stamp
        if previous and previous[:2] == state[:2] and previous[3:] == state[3:] and getattr(page.video, 'playback_intended', False):
            prior_stamp = previous[2]
            for strip in (self.ruler, *(row.track for row in self.rows.values())):
                if stamp is None or prior_stamp is None or round(strip.x_of(stamp)) != round(strip.x_of(prior_stamp)):
                    strip.update()
            return
        self.ruler.update()
        for row in self.rows.values():
            row.track.update()
        if self.ease is not None:
            if new_clip:
                self.ease.set_open(False)          # another clip: its keys have not been clicked yet
                self.ease.follow_row()
            else:
                self.ease.refresh()

    def restyle(self):
        theme = _theme()
        active = self.active()
        for name, row in self.rows.items():
            tint = colour(name).name()
            on = name == active
            back = QColor(colour(name))
            back.setAlpha(26)
            row.setStyleSheet(
                f"QFrame#motionRow {{ background: {back.name(QColor.NameFormat.HexArgb) if on else 'transparent'};"
                f" border-radius: 10px; }}"
                f" QLabel#motionRowName {{ color: {theme.text}; font-weight: {600 if on else 500}; }}"
                f" QAbstractSpinBox {{ background: transparent; border: 0; border-bottom: 1px dotted {tint};"
                f" color: {tint}; font-size: 15px; font-weight: 600; padding: 0 2px; border-radius: 4px; }}"
                f" QAbstractSpinBox:hover {{ background: {theme.surface_elevated}; }}"
                f" QAbstractSpinBox:disabled {{ color: {theme.disabled}; border-bottom-color: {theme.border}; }}")
            row.icon.update()
            row.track.update()

    refresh_theme_palette = restyle


# ------------------------------------------------------------ blend chip


def blend_chip(page):
    """「正常 ▾」: the blend mode as a small chip; the hidden combo stays the source of truth."""
    chip = QToolButton()
    chip.setObjectName('motionBlendChip')
    chip.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
    chip.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
    chip.setToolTip('混合模式')
    chip.setAccessibleName('混合模式')
    menu = QMenu(chip)
    combo = page.video_blend_mode

    def pick(index):
        if combo.currentIndex() != index:
            combo.setCurrentIndex(index)
            page._video_effects_control_committed()

    for index in range(combo.count()):
        action = menu.addAction(combo.itemText(index))
        action.triggered.connect(lambda _checked=False, i=index: pick(i))
    chip.setMenu(menu)

    def sync(*_):
        chip.setText((combo.currentText() or '正常') + ' ▾')
        chip.setEnabled(combo.isEnabled())
    combo.currentIndexChanged.connect(sync)
    sync()
    theme = _theme()
    chip.setStyleSheet(f"QToolButton#motionBlendChip {{ font-size: 11px; color: {theme.text_secondary};"
                       f" border: 1px solid {theme.border}; background: {theme.input_surface}; border-radius: 6px;"
                       f" padding: 0 5px; }} QToolButton#motionBlendChip::menu-indicator {{ image: none; width: 0; }}")
    chip.setFixedHeight(20)
    chip.sync = sync
    return chip


# ------------------------------------------------------------ easing editor


class EaseCurve(QWidget):
    """Horizontal influence rails, with the graph halves as fallback drag areas."""
    moved = Signal(str, float)      # side, percent (while dragging)
    finished = Signal()

    PAD = 18
    HANDLE_HIT_RADIUS = 14

    def __init__(self, editor, parent=None):
        super().__init__(parent)
        self.editor = editor
        self.setMinimumHeight(150)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(160)
        self.setMouseTracking(True)
        self.setToolTip('拖圆点或左右半边调整「出」「入」，双击圆点归零')
        self._drag = None
        self._hover = None

    def box(self):
        return QRectF(self.PAD, self.PAD, self.width() - 2 * self.PAD, self.height() - 2 * self.PAD)

    def handle_points(self, curve):
        out, inn = easing.out_influence(curve), easing.in_influence(curve)
        if out is None or inn is None:
            return {}
        box = self.box()
        return {
            'out': QPointF(box.left() + box.width() * out / 100, box.bottom()),
            'in': QPointF(box.right() - box.width() * inn / 100, box.top()),
        }

    def _hit_handle(self, pos):
        for side, point in self.handle_points(self.editor.shown_curve()).items():
            offset = pos - point
            if offset.x() ** 2 + offset.y() ** 2 <= self.HANDLE_HIT_RADIUS ** 2:
                return side
        return None

    def _set_hover(self, side):
        if side != self._hover:
            self._hover = side
            self.update()

    def leaveEvent(self, event):
        self._set_hover(None)
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton or not self.editor.editable():
            return
        pos = event.position()
        side = self._hit_handle(pos) or ('out' if pos.x() < self.width() / 2 else 'in')
        value = self.editor.influence(side)
        if value is None:
            return
        self._drag = (side, pos.x(), value, value)
        self.update()
        event.accept()

    def mouseMoveEvent(self, event):
        if self._drag is None:
            hit = self._hit_handle(event.position()) if self.testAttribute(Qt.WidgetAttribute.WA_SetCursor) else None
            self._set_hover(hit)
            return
        side, start, value, last = self._drag
        delta = (event.position().x() - start) / max(1., self.box().width()) * 100
        percent = max(0., min(100., round(value + (delta if side == 'out' else -delta), 1)))
        if percent != last:
            self._drag = (side, start, value, percent)
            self.moved.emit(side, percent)
        event.accept()

    def mouseReleaseEvent(self, event):
        if self._drag is not None and event.button() == Qt.MouseButton.LeftButton:
            self._drag = None
            self.finished.emit()
            self._set_hover(self._hit_handle(event.position()))
            self.update()
            event.accept()

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.editor.editable():
            side = self._hit_handle(event.position())
            if side is not None:
                self._drag = None
                self.moved.emit(side, 0.)
                self.finished.emit()
                self._set_hover(self._hit_handle(event.position()))
                self.update()
                event.accept()
                return
        super().mouseDoubleClickEvent(event)

    def paintEvent(self, _event):
        theme = _theme()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        frame = QRectF(.5, .5, self.width() - 1, self.height() - 1)
        painter.setPen(QPen(QColor(theme.border), 1.))
        painter.setBrush(QColor(theme.input_surface))
        painter.drawRoundedRect(frame, 10, 10)
        box = self.box()
        grid = QPen(QColor(theme.border), 1., Qt.PenStyle.DashLine)
        painter.setPen(grid)
        for step in (1, 2, 3):
            x = box.left() + box.width() * step / 4
            y = box.top() + box.height() * step / 4
            painter.drawLine(QPointF(x, box.top()), QPointF(x, box.bottom()))
            painter.drawLine(QPointF(box.left(), y), QPointF(box.right(), y))
        tint = self.editor.tint()
        curve = self.editor.shown_curve()
        if curve is None:
            painter.setPen(QColor(theme.text_muted))
            painter.drawText(box, Qt.AlignmentFlag.AlignCenter, self.editor.empty_text())
            return
        at = lambda fx, fy: QPointF(box.left() + box.width() * fx, box.bottom() - box.height() * fy)
        if curve == easing.HOLD:
            path = QPainterPath(at(0, 0))
            path.lineTo(at(1, 0))
            path.lineTo(at(1, 1))
        else:
            samples = easing.sample_points(curve, 49)
            # Average each visible time bin. The instantaneous slope right at a
            # key can change as soon as a collapsed handle starts moving.
            speeds = [max(0., (y1 - y0) / (x1 - x0))
                      for (x0, y0), (x1, y1) in zip(samples, samples[1:])]
            top = min(6., max(1., max(speeds)))
            heights = [.85 * min(speed, 6.) / top for speed in speeds]
            fill = QPainterPath(at(0, 0))
            fill.lineTo(at(0, heights[0]))
            for index, height in enumerate(heights):
                fill.lineTo(at((index + .5) / len(heights), height))
            fill.lineTo(at(1, heights[-1]))
            fill.lineTo(at(1, 0))
            fill.closeSubpath()
            band = QColor(tint)
            band.setAlpha(46)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(band)
            painter.drawPath(fill)
            path = QPainterPath(at(*samples[0]))
            for f, y in samples[1:]:
                path.lineTo(at(f, max(-.12, min(1.12, y))))
        points = self.handle_points(curve)
        active_side = self._drag[0] if self._drag is not None else self._hover
        for side, point in points.items():
            colour = QColor(tint)
            colour.setAlpha(145 if side == active_side else 85)
            painter.setPen(QPen(colour, 1.5))
            painter.drawLine(QPointF(box.left(), point.y()), QPointF(box.right(), point.y()))
            painter.setPen(QPen(tint, 2.))
            painter.drawLine(at(0, 0) if side == 'out' else at(1, 1), point)
        painter.setPen(QPen(tint, 3., Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(path)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(tint)
        for corner in (at(0, 0), at(1, 1)):
            painter.drawPolygon(QPolygonF([corner + QPointF(0, -5), corner + QPointF(5, 0),
                                           corner + QPointF(0, 5), corner + QPointF(-5, 0)]))
        for side, point in points.items():
            radius = 9. if side == active_side else 7.
            painter.setPen(QPen(tint, 2.5))
            painter.setBrush(tint if side == active_side else QColor(theme.surface))
            painter.drawEllipse(point, radius, radius)
        # 出 / 入 read-outs in the corners.
        font = QFont(self.font())
        font.setPixelSize(12)
        for side, rect, align in (('out', QRectF(box.left() - 6, 4, 90, 16), Qt.AlignmentFlag.AlignLeft),
                                  ('in', QRectF(box.right() - 84, self.height() - 20, 90, 16),
                                   Qt.AlignmentFlag.AlignRight)):
            value = easing.out_influence(curve) if side == 'out' else easing.in_influence(curve)
            text = ('出 ' if side == 'out' else '入 ') + (f'{value:g}%' if value is not None else '—')
            font.setBold(side == active_side)
            painter.setFont(font)
            painter.setPen(tint if side == active_side else QColor(theme.text))
            painter.drawText(rect, align | Qt.AlignmentFlag.AlignVCenter, text)


class _PresetButton(QPushButton):
    def __init__(self, name, out, inn, parent=None):
        super().__init__(name, parent)
        self.out, self.inn = out, inn
        self.curve = easing.from_influence(out, inn)
        self.setObjectName('easePreset')
        self.setCheckable(True)
        self.setFixedHeight(46)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setToolTip(f'{name}：出 {out}% · 入 {inn}%')

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        colour_ = self.palette().buttonText().color()
        painter.setPen(QPen(colour_, 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        w = self.width()
        left, right, top, bottom = w / 2 - 15, w / 2 + 15, 6., 22.
        path = QPainterPath(QPointF(left, bottom))
        path.cubicTo(QPointF(left + 30 * self.out / 100, bottom), QPointF(right - 30 * self.inn / 100, top),
                     QPointF(right, top))
        painter.drawPath(path)


class EaseEditor(QFrame):
    """出 / 入 of the segment at the playhead of the chosen row, plus presets and the anchor grid."""

    def __init__(self, page, motion_list, anchor_grid, anchor_label=None, parent=None):
        super().__init__(parent)
        self.page, self.list = page, motion_list
        self.anchor_grid, self.anchor_label = anchor_grid, anchor_label
        self.setObjectName('easeEditor')
        self._pending = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 4, 0, 0)
        layout.setSpacing(8)
        head = QHBoxLayout()
        head.setSpacing(8)
        self.swatch = QLabel()
        self.swatch.setFixedSize(10, 10)
        head.addWidget(self.swatch)
        self.title = QLabel('缓动')
        self.title.setObjectName('easeTitle')
        head.addWidget(self.title)
        self.segment_label = QLabel()
        self.segment_label.setObjectName('softMeta')
        head.addWidget(self.segment_label, 1)
        self.head = head
        self.modes = {}
        for key, label, tip in (('smooth', '平滑', '两端都缓（出 33% · 入 33%）'),
                                ('linear', '线性', '匀速'),
                                ('hold', '定格', '停在这一帧的值，到下一帧时直接跳变')):
            button = QPushButton(label)
            button.setObjectName('easeMode')
            button.setCheckable(True)
            button.setFixedHeight(24)
            button.setToolTip(tip)
            button.clicked.connect(lambda _checked=False, k=key: self.set_mode(k))
            head.addWidget(button)
            self.modes[key] = button
        self.close_button = QPushButton('×')
        self.close_button.setObjectName('easeMode')
        self.close_button.setFixedSize(24, 24)
        self.close_button.setToolTip('收起缓动')
        self.close_button.clicked.connect(lambda: self.set_open(False))
        head.addWidget(self.close_button)
        self.head_host = QWidget()
        self.head_host.setLayout(head)
        layout.addWidget(self.head_host)
        self.curve = EaseCurve(self)
        self.curve.moved.connect(self.influence_moved)
        self.curve.finished.connect(self.influence_finished)
        layout.addWidget(self.curve)
        lower = QHBoxLayout()
        lower.setSpacing(12)
        grid_host = QWidget()
        from PySide6.QtWidgets import QGridLayout
        grid = QGridLayout(grid_host)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(6)
        self.presets = []
        for index, (name, out, inn) in enumerate(PRESETS):
            button = _PresetButton(name, out, inn)
            button.clicked.connect(lambda _checked=False, o=out, i=inn: self.apply_influence(o, i, '缓动预设'))
            grid.addWidget(button, index // 3, index % 3)
            self.presets.append(button)
        lower.addWidget(grid_host, 1)
        self.presets_host = grid_host
        self.closed_hint = QLabel('点关键帧轨道上的菱形，调整它到下一帧的缓动。')
        self.closed_hint.setObjectName('softMeta')
        self.closed_hint.setWordWrap(True)
        lower.addWidget(self.closed_hint, 1)
        anchor_box = QVBoxLayout()
        anchor_box.setSpacing(4)
        anchor_box.addWidget(anchor_grid, 0, Qt.AlignmentFlag.AlignHCenter)
        if anchor_label is not None:
            anchor_box.addWidget(anchor_label, 0, Qt.AlignmentFlag.AlignHCenter)
        lower.addLayout(anchor_box)
        layout.addLayout(lower)
        motion_list.ease = self
        motion_list.selected.connect(lambda _name: self.follow_row())
        motion_list.key_picked.connect(lambda _name, _ms: self.set_open(True))
        motion_list.key_cleared.connect(lambda: self.set_open(False))
        self.opened = None
        self.set_open(False)
        self.restyle()

    def set_open(self, opened):
        """2026-12-06 (user): the curve, its modes and presets show only for a clicked keyframe;
        the anchor grid next to them stays."""
        opened = bool(opened)
        if opened == self.opened:
            return
        self.opened = opened
        for widget in (self.head_host, self.curve, self.presets_host):
            widget.setVisible(opened)
        self.closed_hint.setVisible(not opened)
        if opened:
            self.refresh()

    # ---- the keyframe section does the writing
    def panel(self):
        return getattr(self.page, 'keyframe_page', None)

    def follow_row(self):
        """Point the keyframe section at the chosen row's lane so curve edits land there."""
        panel = self.panel()
        if panel is None:
            return
        panel.refresh()
        first = keys.GROUPS[self.list.active()][0]
        index = next((i for i, lane in enumerate(getattr(panel, 'rows', ()))
                      if getattr(lane, 'group', '') == 'motion' and getattr(getattr(lane, 'field', None), 'key', '') == first),
                     None)
        if index is not None and panel.selector.currentIndex() != index:
            panel.selector.setCurrentIndex(index)
        self.refresh()

    def lane(self):
        panel = self.panel()
        if panel is None:
            return None
        # The section below may be folded (its own timer idle): bring its rows up to date first.
        if panel.effects_ref is not getattr(self.list.clip, 'effects', None) or panel.clip_id != getattr(self.list.clip, 'id', None):
            panel.refresh()
        lane = panel.lane
        if lane is None or getattr(lane, 'group', '') == 'mask':
            return None
        return lane

    def segment(self):
        """(points, index of the key that starts the segment around the playhead) or (points, None)."""
        lane = self.lane()
        points = list(lane.points) if lane is not None else []
        stamp = self.list.stamp
        if len(points) < 2 or stamp is None:
            return points, None
        index = max((i for i, point in enumerate(points) if point[0] <= stamp), default=0)
        return points, min(index, len(points) - 2)

    def editable(self):
        points, index = self.segment()
        return index is not None and points[index][2] != easing.HOLD and not self._locked()

    def _locked(self):
        panel = self.panel()
        signature = getattr(panel, 'signature', None)
        return bool(signature and signature[-1])

    def shown_curve(self):
        points, index = self.segment()
        if index is None:
            return None
        if self._pending is not None:
            return self._pending
        return points[index][2]

    def influence(self, side):
        curve = self.shown_curve()
        if curve is None or curve == easing.HOLD:
            return None
        return easing.out_influence(curve) if side == 'out' else easing.in_influence(curve)

    def tint(self):
        lane = self.lane()
        group = self.list.active()
        if lane is not None and getattr(lane, 'group', '') != 'motion':
            return QColor(_theme().accent)
        return colour(group)

    def empty_text(self):
        if self.list.clip is None:
            return '先在时间线上选中一个视频片段'
        return '这一行要有两个以上关键帧才有缓动'

    def _write(self, curve, label):
        points, index = self.segment()
        panel = self.panel()
        if index is None or panel is None:
            return False
        done = panel.set_curves({points[index][0]: curve}, label)
        self.refresh()
        return done

    def set_mode(self, mode):
        if mode == 'hold':
            self._write(easing.HOLD, '定格')
        elif mode == 'linear':
            self._write('linear', '线性缓动')
        else:
            self.apply_influence(*SMOOTH, '平滑缓动')

    def apply_influence(self, out, inn, label):
        self._write(easing.from_influence(out, inn), label)

    def influence_moved(self, side, percent):
        points, index = self.segment()
        panel = self.panel()
        if index is None or panel is None or self._locked():
            return
        base = points[index][2]
        if base == easing.HOLD:
            return
        curve = easing.with_out(base, percent) if side == 'out' else easing.with_in(base, percent)
        if curve == (self._pending or base):
            return
        self._pending = curve
        curves = {points[index][0]: curve}
        if hasattr(panel, 'live'):
            panel.live.queue(lambda: panel.curve_property(curves))
        self._sync_buttons(curve, usable=True)
        self.curve.update()

    def influence_finished(self):
        pending, self._pending = self._pending, None
        panel = self.panel()
        if pending is None or panel is None:
            return
        points, index = self.segment()
        if index is None:
            return
        curves = {points[index][0]: pending}
        if hasattr(panel, 'write_previewed'):
            panel.write_previewed(lambda: panel.set_curves(curves, '调整缓动'))
        else:
            panel.set_curves(curves, '调整缓动')
        self.refresh()

    # ---- view
    def _sync_buttons(self, curve, *, usable):
        shape = easing.handles(curve)
        smooth = shape == easing.handles(easing.from_influence(*SMOOTH))
        modes = {'smooth': smooth, 'linear': curve == 'linear', 'hold': curve == easing.HOLD}
        for key, button in self.modes.items():
            button.setEnabled(usable)
            button.setChecked(usable and modes[key])
        for button in self.presets:
            button.setEnabled(usable)
            button.setChecked(usable and shape == easing.handles(button.curve))

    def refresh(self):
        lane = self.lane()
        points, index = self.segment()
        curve = self.shown_curve()
        group = self.list.active()
        title = keys.GROUP_TITLES[group] if lane is None or getattr(lane, 'group', '') == 'motion' \
            else getattr(lane, 'title', '关键帧')
        self.title.setText(f'{title} · 缓动')
        self.segment_label.setText(f'第 {index + 1} → {index + 2} 帧' if index is not None else '')
        usable = index is not None and not self._locked()
        self._sync_buttons(curve, usable=usable)
        if usable and easing.out_influence(curve) is not None:
            self.curve.setCursor(Qt.CursorShape.SizeHorCursor)
        else:
            self.curve.unsetCursor()
            self.curve._set_hover(None)
        tint = self.tint().name()
        if tint != getattr(self, '_swatch_tint', None):
            self._swatch_tint = tint
            self.swatch.setStyleSheet(f'background: {tint}; border-radius: 3px;')
        if self.anchor_label is not None:
            # The anchor boxes are filled with their signals blocked; read the grid's own source.
            ax, ay = self.anchor_grid.current
            self.anchor_label.setText(f'锚点 {round(ax * 100)}, {round(ay * 100)}')
            self.anchor_grid.update()
        self.curve.update()

    def restyle(self):
        theme = _theme()
        self.setStyleSheet(f'''
            QLabel#easeTitle {{ font-size: 14px; font-weight: 700; color: {theme.text}; }}
            QPushButton#easeMode {{ background: {theme.input_surface}; border: 1px solid {theme.border};
                border-radius: 7px; padding: 0 9px; color: {theme.text}; font-size: 12px; }}
            QPushButton#easeMode:checked {{ background: {theme.selected}; border-color: {theme.accent}; }}
            QPushButton#easeMode:disabled {{ color: {theme.disabled}; }}
            QPushButton#easePreset {{ background: {theme.input_surface}; border: 1px solid {theme.border};
                border-radius: 8px; padding: 26px 0 3px 0; color: {theme.text_secondary}; font-size: 11px; }}
            QPushButton#easePreset:hover {{ border-color: {theme.accent}; }}
            QPushButton#easePreset:checked {{ background: {theme.selected}; border-color: {theme.accent};
                color: {theme.text}; }}
            QPushButton#easePreset:disabled {{ color: {theme.disabled}; }}
        ''')
        self.refresh()

    refresh_theme_palette = restyle
