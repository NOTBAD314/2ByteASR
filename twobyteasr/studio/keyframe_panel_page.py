"""关键帧 section of the 视频 tool page: every keyable property of the selected clip.

2026-12-04 (user): no separate 关键帧 page. The section sits under the transform
card of 视频 (whose rows carry their own keyframe buttons); effect, mask and
range keys follow further down the same strip. The time scale above the strip
is clickable and moves the playhead. Position and scale are one row each (X and Y
are keyed together and edited as a pair of values), per the user's follow-up.


2026-12-03 (user): the page follows the approved draft — previous / add / next,
the easing of the key under the playhead, a property list with a time ruler and
diamonds, the selected property's value curve, and time / value / copy / paste /
delete for the current key. It is a second view over the Video inspector's
keyframe model (``video_keyframe_editor``): same lanes, same source-time keys,
same undoable commands, so both views always agree.
"""
from __future__ import annotations

from PySide6.QtCore import QEvent, QPoint, QPointF, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QKeySequence, QColor, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import (QBoxLayout, QButtonGroup, QComboBox, QDoubleSpinBox, QFrame, QHBoxLayout, QLabel,
                               QLayout, QLineEdit, QPushButton, QScrollArea, QSizePolicy, QToolButton,
                               QToolTip, QVBoxLayout, QWidget)

import copy

from ..timeline.object_masks import EFFECT_KEY
from ..timeline import easing, keyframe_modifiers
from ..timeline.clip_time_mapper import project_to_source, source_to_project
from ..timeline.studio_clip_edit import video_track_locked
from .keyframe_graph import CurvePlot
from .keyframe_live_preview import LivePreview
from .keyframe_tools import (MODIFIER_NAMES, InfluenceRow, ModifierCard, PresetDrawer, add_custom_preset,
                             load_custom_presets, tool_icon)
from .studio_helpers import format_timeline_timecode, parse_timeline_timecode
from .video_keyframe_editor import (CURVES, FIELD_BY_KEY, FX, MODIFIERS, MOTION, MiniTimeline, VideoKeyframeEditor,
                                    batch_command, edit_command, edited_property, lanes_for, merge_axes, property_command,
                                    sample)


def _theme():
    from ..design.studio_theme import _active_theme
    return _active_theme(None)


def lane_heading(lane):
    """(group heading, row label) for a lane of ``lanes_for``."""
    if lane.group == 'motion':
        return '变换', lane.title
    if lane.group == 'mask':
        return lane.title.split(' · ')[0], '轮廓'
    if lane.group == 'range':
        return '效果 · ' + lane.title.split(' · ')[0], '生效区间'
    head, _, label = lane.title.partition(' / ')
    return '效果 · ' + head, label or lane.title


def lane_factor(lane):
    return 100 if lane.group == 'motion' and lane.field and lane.field.key != 'rotation' else 1


def axis_unit(lane, canvas=None):
    """(factor, suffix, decimals) the value of a motion lane is shown with."""
    key = lane.field.key if lane.field else ''
    if lane.group != 'motion':
        return 1, '', 3
    if key == 'rotation':
        return 1, ' °', 2
    if canvas and key in ('position_x', 'position_y'):
        return canvas[key == 'position_y'], ' px', 0
    return 100, ' %', 1


def lane_value(lane, ms, canvas=None):
    """Short text for the value column at source time ``ms``."""
    if lane.partner is not None:
        pair = [float(sample(axis.points, ms, axis.base) if ms is not None else axis.base) * axis_unit(axis, canvas)[0]
                for axis in (lane, lane.partner)]
        if canvas and lane.field.key == 'position_x':
            return f'{pair[0]:.0f}, {pair[1]:.0f}'
        return f'{pair[0]:.0f}%' if abs(pair[0] - pair[1]) < .5 else f'{pair[0]:.0f} × {pair[1]:.0f}%'
    if lane.group == 'mask':
        return f'{len(lane.points)} 个'
    if lane.group == 'range':
        return f'{(lane.span[1] - lane.span[0]) / 1000:.1f} 秒' if lane.span else ''
    field = lane.field
    value = sample(lane.points, ms, lane.base, hold=field.interpolation == 'hold') if ms is not None else lane.base
    if field.control in ('color', 'text'):
        return str(value)
    value = float(value) * lane_factor(lane)
    if lane_factor(lane) == 100:
        return f'{value:.0f}%'
    if field.key == 'rotation':
        return f'{value:.0f}°'
    return f'{value:.2f}'.rstrip('0').rstrip('.')


GROUP_TINTS = ('#f08fb2', '#56d8c8', '#e8b866', '#b49cff', '#7fd4a0', '#7cb7ff')


def group_tint(index, theme=None):
    """Colour of a heading (蒙版 1, 效果 · 模糊 …): the same on its rows, keys and span band."""
    theme = theme or _theme()
    tint = QColor(GROUP_TINTS[index % len(GROUP_TINTS)])
    return tint if QColor(theme.surface).lightness() < 128 else tint.darker(140)


def _short_time(project_ms):
    """00:01:02.500 → 1:02.5 (ruler ticks)."""
    text = format_timeline_timecode(project_ms)
    hours, minutes, rest = text.split(':')
    seconds, millis = rest.split('.')
    head = f'{int(hours)}:{minutes}:' if int(hours) else f'{int(minutes)}:'
    tail = millis.rstrip('0')
    return f'{head}{seconds}' + (f'.{tail}' if tail else '')


class PropertyLanes(MiniTimeline):
    """Draft A (2026-12-06, user): names on the left with ‹ ◆ › (and ◀ ▶ tracking on a mask's
    轮廓), the keys on the right over the zoomed part of the clip.

    Heading rows show every key of their group. Click a diamond: that key opens below its row
    (easing, time / value, copy / paste / delete). Drag on an empty stretch to box-select across
    properties, Ctrl / Shift-click to add or remove a key, drag a selected diamond to move the whole
    selection, drag the bracket ends around two or more keys to stretch their timing. Alt or Ctrl +
    wheel zooms the time scale around the pointer; the bar under the strip zooms and pans.
    """

    row_height, header_height = 28, 26
    STRETCH_PAD = 8
    DETAIL_GAP = 6

    def __init__(self, editor):
        super().__init__(editor)
        self.setToolTip('')
        self.setFocusPolicy(Qt.StrongFocus)
        self.entries = []
        self.band = None
        self.head_index = {}

    @property
    def label_width(self):
        return 150 if getattr(self.editor, 'compact', False) else 176

    # ---- selection geometry
    def lane_rows(self):
        return {entry[1]: (entry[2], entry[3]) for entry in self.entries if entry[0] == 'lane'}

    def selection_span(self):
        """(first ms, last ms, top y, bottom y) of a selection of 2+ keys at different times."""
        editor = self.editor
        picked = editor.selected_keys()
        stamps = [ms for keys in picked.values() for ms in keys]
        if len(stamps) < 2 or max(stamps) == min(stamps):
            return None
        rows = self.lane_rows()
        spans = [rows[index] for index, lane in enumerate(editor.rows) if lane.token in picked and index in rows]
        if not spans:
            return None
        return (min(stamps), max(stamps), min(top for top, _ in spans) + 2,
                max(top + height for top, height in spans) - 2)

    def display_ms(self, lane, ms):
        """Where a key is drawn while a group move or a stretch is being dragged."""
        editor = self.editor
        if (lane.token, ms) not in editor.selection:
            return ms
        if self.band and self.band[0] == 'stretch':
            return editor.stretched_ms(ms, *self.band[1:5])
        token, kind, old, ghost, *_ = self.gesture or (None, None, None, None)
        if kind == 'key' and (token, old) in editor.selection and len(editor.selection) > 1:
            return ms + ghost - old
        return ms

    def relayout(self):
        editor, entries, y, last = self.editor, [], 0, None
        heads = {}
        detail = getattr(editor, 'detail', None)
        opened = getattr(editor, 'detail_token', None)
        placed = None
        for index, lane in enumerate(editor.rows):
            head, _ = lane_heading(lane)
            if getattr(editor, 'motion_hidden', False) and lane.group == 'motion':
                continue    # 2026-12-05: the 变换 list above shows these rows with their keys
            if head != last:
                heads.setdefault(head, len(heads))
                entries.append(('head', head, y, self.header_height))
                y += self.header_height
                last = head
            if head not in editor.collapsed:
                entries.append(('lane', index, y, self.row_height))
                y += self.row_height
                if detail is not None and lane.token == opened:
                    height = editor.detail_height(max(120, self.width() - 16)) + 2 * self.DETAIL_GAP
                    entries.append(('detail', index, y, height))
                    placed = (y, height)
                    y += height
        self.head_index = heads
        self.entries = entries
        if detail is not None:
            if placed is None:
                detail.hide()
            else:
                top, height = placed
                detail.setGeometry(8, top + self.DETAIL_GAP, max(120, self.width() - 16), height - 2 * self.DETAIL_GAP)
                detail.show()
                detail.raise_()
        self.setMinimumHeight(max(y, self.row_height))
        self.update()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if getattr(self.editor, 'detail_token', None) is not None:
            self.relayout()

    def entry_at(self, y):
        return next((entry for entry in self.entries if entry[2] <= y < entry[2] + entry[3]), None)

    def tint_of(self, lane):
        return group_tint(self.head_index.get(lane_heading(lane)[0], 0))

    def row_buttons(self, lane, top, height):
        """[(kind, rect)] of the small buttons at the right of the name column: ◀ ▶ (a mask's 轮廓
        only) and ‹ ◆ › (rows that take keys). Kept tight together (user, on draft A)."""
        if not (lane.field or lane.mask):
            return []
        cells = [('prev', 14), ('key', 18), ('next', 14)]
        if lane.mask is not None:
            cells = [('back', 14), ('forward', 14), ('gap', 4)] + cells
        right = self.label_width - 6
        found = []
        for kind, width in reversed(cells):
            right -= width
            if kind != 'gap':
                found.append((kind, QRectF(right, top + (height - 22) / 2, width, 22)))
        return found[::-1]

    BUTTON_TIPS = {'prev': '上一个关键帧（这一行）', 'next': '下一个关键帧（这一行）',
                   'key': '在播放头添加 / 删除这一行的关键帧',
                   'back': '从播放头往前（片头方向）追踪，追到的每一帧写成轮廓关键帧',
                   'forward': '从播放头往后（片尾方向）追踪，追到的每一帧写成轮廓关键帧'}

    def button_at(self, point):
        entry = self.entry_at(point.y())
        if entry is None or entry[0] != 'lane' or point.x() >= self.label_width:
            return None
        lane = self.editor.rows[entry[1]]
        return next(((kind, entry[1]) for kind, rect in self.row_buttons(lane, entry[2], entry[3])
                     if rect.adjusted(-1, 0, 1, 0).contains(point)), None)

    def owns_shortcut(self, sequence):
        return sequence in {'Ctrl+A', 'Ctrl+C', 'Ctrl+X', 'Ctrl+V', 'Del', 'Delete', 'Backspace'}

    def event(self, event):
        if event.type() in (QEvent.ShortcutOverride, QEvent.KeyPress):
            sequence = QKeySequence(event.keyCombination()).toString(QKeySequence.PortableText)
            if self.owns_shortcut(sequence):
                if event.type() == QEvent.KeyPress:
                    editor = self.editor
                    editor.refresh()
                    if sequence == 'Ctrl+A':
                        editor.box_select({(editor.rows[i].token, ms) for i in self.lane_rows()
                                           if editor.selectable(editor.rows[i])
                                           for ms, _, _ in editor.rows[i].points
                                           if editor.bounds[0] <= ms < editor.bounds[1]})
                    elif sequence == 'Ctrl+V':
                        editor.paste_key()
                    elif sequence in ('Ctrl+C', 'Ctrl+X'):
                        if editor.copy_key() and sequence == 'Ctrl+X':
                            editor.delete_key()
                    else:
                        editor.delete_key()
                    self.setFocus(Qt.ShortcutFocusReason)
                event.accept()
                return True
        if event.type() == QEvent.ToolTip:
            point = QPointF(event.pos())
            hit = self.button_at(point)
            entry = self.entry_at(point.y())
            if hit is not None:
                text = self.BUTTON_TIPS[hit[0]]
            elif entry is not None and entry[0] == 'head':
                text = '点名字收起 / 展开这一组；右侧可开始框选'
            elif entry is not None and entry[0] == 'lane':
                text = ('点菱形选中它，下面展开缓动和时间 / 数值；拖动菱形改时间；空白处拖框可跨属性多选；'
                        'Ctrl / Shift 点菱形加减选取；Alt + 滚轮缩放时间')
            else:
                text = ''
            if text:
                QToolTip.showText(event.globalPos(), text, self)
            else:
                QToolTip.hideText()
            return True
        return super().event(event)

    def group_times(self, head):
        low, high = self.editor.view_range()
        return sorted({ms for lane in self.editor.rows if lane_heading(lane)[0] == head and lane.group != 'range'
                       and not (getattr(self.editor, 'motion_hidden', False) and lane.group == 'motion')
                       for ms, _, _ in lane.points if low <= ms < high})

    @staticmethod
    def _diamond(painter, x, y, size):
        painter.drawPolygon(QPolygonF([QPointF(x, y - size), QPointF(x + size, y),
                                       QPointF(x, y + size), QPointF(x - size, y)]))

    def _paint_buttons(self, painter, lane, top, height, theme, tint):
        editor = self.editor
        stamp = editor.ms
        keyed = bool(lane.points)
        exact = stamp is not None and any(ms == stamp for ms, _, _ in lane.points)
        muted = QColor(theme.text_muted)
        for kind, rect in self.row_buttons(lane, top, height):
            centre = rect.center()
            if kind in ('prev', 'next'):
                times = [ms for ms, _, _ in lane.points if editor.bounds[0] <= ms < editor.bounds[1]]
                live = bool(times) and stamp is not None and (
                    any(ms < stamp for ms in times) if kind == 'prev' else any(ms > stamp for ms in times))
                painter.setPen(QPen(QColor(theme.text_secondary) if live else muted, 1.5, Qt.SolidLine, Qt.RoundCap,
                                    Qt.RoundJoin))
                painter.setBrush(Qt.NoBrush)
                sign = -1 if kind == 'prev' else 1
                painter.drawPolyline(QPolygonF([QPointF(centre.x() - sign * 2, centre.y() - 4.5),
                                                QPointF(centre.x() + sign * 2, centre.y()),
                                                QPointF(centre.x() - sign * 2, centre.y() + 4.5)]))
            elif kind == 'key':
                if exact:
                    painter.setPen(Qt.NoPen)
                    painter.setBrush(tint)
                else:
                    painter.setPen(QPen(tint if keyed else muted, 1.3))
                    painter.setBrush(Qt.NoBrush)
                self._diamond(painter, centre.x(), centre.y(), 5.5 if exact else 4.5)
            else:
                busy = getattr(getattr(getattr(editor.page, 'video', None), 'object_masks', None), 'tracking', None)
                painter.setPen(Qt.NoPen)
                painter.setBrush(muted if busy else QColor(theme.text_secondary))
                sign = -1 if kind == 'back' else 1
                painter.drawPolygon(QPolygonF([QPointF(centre.x() - sign * 3.5, centre.y() - 4),
                                               QPointF(centre.x() + sign * 3.5, centre.y()),
                                               QPointF(centre.x() - sign * 3.5, centre.y() + 4)]))

    def paintEvent(self, event):
        editor, theme = self.editor, _theme()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.fillRect(event.rect(), QColor(theme.surface))
        line = QColor(theme.border)
        accent = QColor(theme.accent)
        token, kind, old, ghost, *_ = self.gesture or (None, None, None, None)
        font = painter.font()
        label_width = self.label_width
        for entry in self.entries:
            what, item, top, height = entry
            if top + height < event.rect().top() or top > event.rect().bottom():
                continue
            if what == 'detail':
                continue
            if what == 'head':
                tint = group_tint(self.head_index.get(item, 0), theme)
                painter.fillRect(QRectF(0, top, self.width(), height), QColor(theme.surface_elevated))
                painter.setPen(QPen(line, 1))
                painter.drawLine(QPointF(0, top + .5), QPointF(self.width(), top + .5))
                painter.setPen(QPen(QColor(theme.text_muted), 1.4, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
                cx, cy = 10, top + height / 2
                folded = item in editor.collapsed
                painter.drawPolyline(QPolygonF([QPointF(cx - 2, cy - 3.5), QPointF(cx + 1.5, cy), QPointF(cx - 2, cy + 3.5)])
                                     if folded else
                                     QPolygonF([QPointF(cx - 3.5, cy - 1.5), QPointF(cx, cy + 2), QPointF(cx + 3.5, cy - 1.5)]))
                painter.setPen(Qt.NoPen)
                painter.setBrush(tint)
                painter.drawRoundedRect(QRectF(20, cy - 4, 8, 8), 2, 2)
                bold = painter.font(); bold.setBold(True); painter.setFont(bold)
                painter.setPen(QColor(theme.text))
                title = painter.fontMetrics().elidedText(item, Qt.ElideRight, label_width - 38)
                painter.drawText(QRectF(34, top, label_width - 38, height), Qt.AlignVCenter, title)
                painter.setFont(font)
                times = self.group_times(item)
                painter.setPen(Qt.NoPen)
                if len(times) > 1:
                    band = QColor(tint); band.setAlpha(60)
                    painter.setBrush(band)
                    left, right = self.coordinate(times[0]), self.coordinate(times[-1])
                    painter.drawRoundedRect(QRectF(left, cy - 3, max(1., right - left), 6), 3, 3)
                painter.setBrush(tint)
                for ms in times:
                    self._diamond(painter, self.coordinate(ms), cy, 3.5)
                continue
            lane = editor.rows[item]
            tint = self.tint_of(lane)
            mid = top + height / 2
            if item == editor.selector.currentIndex():
                painter.fillRect(QRectF(0, top, self.width(), height), QColor(theme.accent_soft))
            _, label = lane_heading(lane)
            painter.setPen(QColor(theme.text if lane.points or lane.span else theme.text_muted))
            buttons = self.row_buttons(lane, top, height)
            room = (buttons[0][1].left() if buttons else label_width - 6) - 26
            painter.drawText(QRectF(24, top, max(10., room), height), Qt.AlignVCenter,
                             painter.fontMetrics().elidedText(label, Qt.ElideRight, int(max(10., room))))
            self._paint_buttons(painter, lane, top, height, theme, tint)
            painter.setPen(QPen(line, 1))
            painter.drawLine(QPointF(label_width, mid), QPointF(self.width() - 10, mid))
            active = token == lane.token
            if lane.span:
                start, end = lane.span
                if active and kind == 'in': start = ghost
                if active and kind == 'out': end = ghost
                left, right = self.coordinate(start), self.coordinate(end)
                painter.setPen(QPen(tint, 3))
                painter.drawLine(QPointF(left, top + height - 5), QPointF(right, top + height - 5))
                for pos in (left, right):
                    painter.drawLine(QPointF(pos, top + height - 8), QPointF(pos, top + height - 2))
            shown_points = [ms for ms, _, _ in lane.points if editor.bounds[0] <= ms < editor.bounds[1]]
            if len(shown_points) > 1:
                band = QColor(tint); band.setAlpha(55)
                painter.setPen(Qt.NoPen); painter.setBrush(band)
                left, right = self.coordinate(shown_points[0]), self.coordinate(shown_points[-1])
                painter.drawRoundedRect(QRectF(left, mid - 3.5, max(1., right - left), 7), 3.5, 3.5)
            opened = getattr(editor, 'detail_token', None) == lane.token
            for ms in shown_points:
                shown = self.display_ms(lane, ms)
                dragged = active and kind == 'key' and old == ms
                if not editor.in_view(shown) and not dragged:
                    continue
                pos = self.coordinate(ghost if dragged and shown == ms else shown)
                chosen = (lane.token, ms) in editor.selection
                here = ms == editor.ms
                if opened and here:
                    glow = QColor(tint); glow.setAlpha(70)
                    painter.setPen(Qt.NoPen); painter.setBrush(glow)
                    painter.drawEllipse(QPointF(pos, mid), 10, 10)
                    painter.setPen(QPen(tint, 2))
                    painter.setBrush(QColor(theme.surface))
                else:
                    painter.setPen(QPen(QColor(theme.text), 1.6) if chosen else Qt.NoPen)
                    painter.setBrush(tint)
                self._diamond(painter, pos, mid, 7. if here else 6.)
        span = self.selection_span()
        if span:
            first, last, top, bottom = span
            if self.band and self.band[0] == 'stretch':
                first, last = sorted(editor.stretched_ms(ms, *self.band[1:5]) for ms in (first, last))
            left, right = self._bracket(first, last)
            soft = QColor(theme.accent)
            soft.setAlpha(28)
            painter.setPen(QPen(QColor(theme.accent), 1, Qt.DashLine))
            painter.setBrush(soft)
            painter.drawRoundedRect(QRectF(left, top, right - left, bottom - top), 4, 4)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(theme.accent))
            for edge in (left, right):
                painter.drawRoundedRect(QRectF(edge - 2.5, top + 2, 5, max(6., bottom - top - 4)), 2, 2)
        if self.band and self.band[0] == 'box':
            _, x0, y0, x1, y1, _additive = self.band
            soft = QColor(theme.accent)
            soft.setAlpha(40)
            painter.setPen(QPen(QColor(theme.accent), 1))
            painter.setBrush(soft)
            painter.drawRect(QRectF(QPointF(min(x0, x1), min(y0, y1)), QPointF(max(x0, x1), max(y0, y1))))
        if editor.playhead_stamp is not None and editor.in_view(editor.playhead_stamp):
            pos = self.coordinate(editor.playhead_stamp)
            painter.setPen(QPen(accent, 1.5))
            painter.drawLine(QPointF(pos, 0), QPointF(pos, self.height()))
        painter.end()

    # Keys at the start of the view sit a little right of the name column, so a diamond and the
    # stretch bracket around it never cover the buttons.
    INSET = 12

    def coordinate(self, ms):
        low, high = self.editor.view_range()
        room = self.width() - self.label_width - self.INSET - 10
        return self.label_width + self.INSET + room * min(1., max(0., (ms - low) / max(1, high - low)))

    def stamp(self, x, *, out=False):
        low, high = self.editor.view_range()
        room = max(1, self.width() - self.label_width - self.INSET - 10)
        value = low + round((high - low) * (x - self.label_width - self.INSET) / room)
        first, last = self.editor.bounds
        return max(first, min(value, last if out else last - 1))

    def _bracket(self, first, last):
        """x of the bracket ends: a little outside the keys, never over the name column."""
        left = max(self.label_width + 2., self.coordinate(first) - self.STRETCH_PAD)
        right = min(self.width() - 3., self.coordinate(last) + self.STRETCH_PAD)
        return left, right

    def _stretch_handle(self, point):
        span = self.selection_span()
        if not span or point.x() < self.label_width - 4:
            return None
        first, last, top, bottom = span
        if not top - 2 <= point.y() <= bottom + 2:
            return None
        for side, edge in zip(('left', 'right'), self._bracket(first, last)):
            if abs(edge - point.x()) <= 4:
                return side, first, last
        return None

    def wheelEvent(self, event):
        """Alt / Ctrl + wheel zooms the time scale around the pointer; a plain wheel scrolls the page."""
        if not event.modifiers() & (Qt.AltModifier | Qt.ControlModifier) or event.position().x() < self.label_width:
            event.ignore()
            return
        delta = event.angleDelta().y() or event.angleDelta().x()
        if delta:
            self.editor.zoom_by(0.8 if delta > 0 else 1.25, self.stamp(event.position().x()))
        event.accept()

    def mousePressEvent(self, event):
        if event.button() != Qt.LeftButton:
            return
        self.setFocus(Qt.MouseFocusReason)
        editor, point = self.editor, event.position()
        additive = bool(event.modifiers() & (Qt.ControlModifier | Qt.ShiftModifier))
        handle = self._stretch_handle(point)
        if handle is not None:
            side, first, last = handle
            edge = first if side == 'left' else last
            self.band = ('stretch', side, first, last, edge, editor.clip_id)
            return
        entry = self.entry_at(point.y())
        if entry is None or entry[0] == 'detail':
            return
        if entry[0] == 'head':
            if point.x() < self.label_width:
                editor.collapsed ^= {entry[1]}
                self.relayout()
                editor._fit_scroll()
            else:
                self.band = ('box', point.x(), point.y(), point.x(), point.y(), additive)
            return
        hit = self.button_at(point)
        if hit is not None:
            editor.row_button(*hit)
            return
        _, index, top, height = entry
        editor.selector.setCurrentIndex(index)
        if point.x() < self.label_width - 4:
            return
        lane = editor.rows[index]
        if point.y() - top >= height - 10 and lane.span:
            candidates = list(zip(('in', 'out'), (max(editor.bounds[0], lane.span[0]), min(editor.bounds[1], lane.span[1]))))
        elif abs(point.y() - (top + height / 2)) <= 7:
            candidates = [('key', ms) for ms, _, _ in lane.points if editor.in_view(ms)]
        else:
            # Leave a clear strip for starting a marquee even at one key per pixel.
            candidates = []
        kind, ms = min(candidates, key=lambda item: abs(self.coordinate(item[1]) - point.x()), default=('', 0))
        if kind and abs(self.coordinate(ms) - point.x()) <= 8:
            if kind == 'key' and editor.selectable(lane):
                if additive:
                    editor.selection ^= {(lane.token, ms)}
                    self.update()
                    editor.select_lane()
                    return
                if (lane.token, ms) not in editor.selection:
                    editor.selection = {(lane.token, ms)}
            self.gesture = (lane.token, kind, ms, ms, point.x(), editor.clip_id)
        else:
            self.band = ('box', point.x(), point.y(), point.x(), point.y(), additive)

    def mouseMoveEvent(self, event):
        if not self.band:
            return super().mouseMoveEvent(event)
        point = event.position()
        if self.band[0] == 'box':
            self.band = self.band[:3] + (point.x(), point.y(), self.band[5])
        else:
            kind, side, first, last, _edge, clip_id = self.band
            self.band = (kind, side, first, last, self.stamp(point.x()), clip_id)
        self.update()

    def mouseReleaseEvent(self, event):
        if event.button() != Qt.LeftButton:
            return
        self.finish_gesture(event)
        self.setFocus(Qt.MouseFocusReason)

    def finish_gesture(self, event):
        editor, point = self.editor, event.position()
        band, self.band = self.band, None
        if band and band[0] == 'box':
            _, x0, y0, _x1, _y1, additive = band
            if abs(point.x() - x0) < 3 and abs(point.y() - y0) < 3:
                if not additive:
                    editor.selection = set()
                    editor.close_detail()
                    editor.select_lane()
            else:
                editor.box_select(self._boxed(x0, y0, point.x(), point.y()), additive)
            self.update()
            return
        if band and band[0] == 'stretch':
            _, side, first, last, _edge, clip_id = band
            if editor.clip_id == clip_id:
                editor.stretch_selection(side, first, last, self.stamp(point.x()))
            self.update()
            return
        gesture = self.gesture
        self.gesture = None
        if not gesture:
            return
        token, kind, old, _, start, clip_id = gesture
        editor.refresh()
        if editor.clip_id != clip_id or not editor.lane or editor.lane.token != token:
            return
        if abs(start - point.x()) < 3:
            if kind == 'key':
                # The detail editor can address a diamond without moving the playhead.
                editor.ms = old
                editor.open_detail(token)
        else:
            new = self.stamp(point.x(), out=kind == 'out')
            if kind == 'key' and (token, old) in editor.selection:
                if editor.shift_selection(new - old) and editor.detail_token == token:
                    editor.ms = new
                    editor.select_lane()
            else:
                editor.move(kind, old, new)
        self.update()

    def _boxed(self, x0, y0, x1, y1):
        """{(token, ms)} of the keys inside the dragged box."""
        editor = self.editor
        left, right, top, bottom = min(x0, x1), max(x0, x1), min(y0, y1), max(y0, y1)
        found = set()
        for index, (row_top, height) in self.lane_rows().items():
            lane = editor.rows[index]
            if row_top + height < top or row_top > bottom or not editor.selectable(lane):
                continue
            for ms, _, _ in lane.points:
                if editor.in_view(ms) and left - 5 <= self.coordinate(ms) <= right + 5:
                    found.add((lane.token, ms))
        return found


class TimeScale(QWidget):
    """Time ticks of the zoomed part over the strip, and the playhead time over the names.
    Click or drag it to move the playhead."""

    def __init__(self, editor):
        super().__init__()
        self.editor = editor
        self.setFixedHeight(26)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip('点击或拖动时间刻度，播放头跟着走')
        self.setAccessibleName('关键帧时间刻度')

    def _x(self, strip_x):
        strip = self.editor.strip
        return self.mapFromGlobal(strip.mapToGlobal(QPoint(int(round(strip_x)), 0))).x()

    def _strip_x(self, x):
        strip = self.editor.strip
        return strip.mapFromGlobal(self.mapToGlobal(QPoint(int(round(x)), 0))).x()

    def ticks(self):
        """[(x, text)] of the labelled ticks in the zoomed part, in project time."""
        editor, strip = self.editor, self.editor.strip
        _, clip = editor.page._selected_video_clip() if getattr(editor.page, 'project', None) is not None else (None, None)
        if clip is None or not editor.clip_id:
            return []
        low, high = editor.view_range()
        room = max(1., strip.width() - strip.label_width - strip.INSET - 10)
        count = max(2, int(room // (52 if not editor.compact else 60)))
        step = next((value for value in (40, 50, 100, 200, 250, 500, 1000, 2000, 5000, 10000, 15000, 30000, 60000,
                                          120000, 300000, 600000) if (high - low) / value <= count), 600000)
        stamp = -(-low // step) * step
        found = []
        while stamp <= high:
            project_ms = source_to_project(clip, stamp)
            if project_ms is not None:
                found.append((self._x(strip.coordinate(stamp)), _short_time(project_ms)))
            stamp += step
        return found

    def paintEvent(self, _event):
        editor, theme = self.editor, _theme()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        strip = editor.strip
        left = self._x(strip.label_width)
        base = self.height() - 1.5
        painter.setPen(QPen(QColor(theme.border), 1))
        painter.drawLine(QPointF(left, base), QPointF(self.width(), base))
        font = painter.font()
        font.setPixelSize(10)
        painter.setFont(font)
        metrics = painter.fontMetrics()
        _, clip = editor.page._selected_video_clip() if getattr(editor.page, 'project', None) is not None else (None, None)
        if clip is not None and editor.playhead_stamp is not None:
            project_ms = source_to_project(clip, editor.playhead_stamp)
            if project_ms is not None:
                painter.setPen(QColor(theme.text_secondary))
                painter.drawText(QRectF(8, 0, max(0, left - 12), self.height()), Qt.AlignVCenter,
                                 '播放头 ' + _short_time(project_ms))
        painter.setPen(QPen(QColor(theme.text_muted), 1))
        for x, text in self.ticks():
            painter.drawLine(QPointF(x, base - 6), QPointF(x, base))
            width = metrics.horizontalAdvance(text)
            at = min(max(x - width / 2, left + 1), self.width() - width - 2)
            painter.drawText(QPointF(at, 11), text)
        if editor.playhead_stamp is not None and editor.in_view(editor.playhead_stamp):
            x = self._x(strip.coordinate(editor.playhead_stamp))
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(theme.accent))
            marker = QPainterPath()
            marker.moveTo(x - 5, base - 11); marker.lineTo(x + 5, base - 11); marker.lineTo(x + 5, base - 6)
            marker.lineTo(x, base - 1); marker.lineTo(x - 5, base - 6); marker.closeSubpath()
            painter.drawPath(marker)
        painter.end()

    def _seek(self, event):
        editor = self.editor
        x = self._strip_x(event.position().x())
        if (editor.rows or editor.clip_id) and x >= editor.strip.label_width:
            editor.seek(editor.strip.stamp(x))
            editor.strip.setFocus(Qt.MouseFocusReason)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._seek(event)

    def mouseMoveEvent(self, event):
        if event.buttons() & Qt.LeftButton:
            self._seek(event)


class ZoomTrack(QWidget):
    """Premiere's zoom bar: the thumb is the shown part of the clip. Drag a round end to zoom,
    the middle to pan; click beside the thumb to move it there; double-click shows the whole clip."""

    END = 7

    def __init__(self, editor):
        super().__init__()
        self.editor = editor
        self.drag = None
        self.setFixedHeight(20)
        self.setMinimumWidth(60)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setMouseTracking(True)
        self.setAccessibleName('关键帧缩放条')
        self.setToolTip('拖两端圆点缩放时间 · 拖中间平移 · 双击显示整段 · 在关键帧区 Alt + 滚轮也能缩放')

    def _span(self):
        low, high = self.editor.bounds
        return low, max(low + 1, high)

    def x_of(self, ms):
        low, high = self._span()
        room = max(1., self.width() - 2 * self.END)
        return self.END + room * (ms - low) / (high - low)

    def ms_at(self, x):
        low, high = self._span()
        room = max(1., self.width() - 2 * self.END)
        return low + (x - self.END) / room * (high - low)

    def thumb(self):
        low, high = self.editor.view_range()
        return self.x_of(low), self.x_of(high)

    def paintEvent(self, _event):
        theme = _theme()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        middle = self.height() / 2
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(theme.surface_elevated))
        painter.drawRoundedRect(QRectF(self.END - 4, middle - 3, self.width() - 2 * self.END + 8, 6), 3, 3)
        left, right = self.thumb()
        painter.setBrush(QColor(theme.border_strong))
        painter.drawRoundedRect(QRectF(left - self.END + 1, middle - 6, right - left + 2 * self.END - 2, 12), 6, 6)
        for x in (left, right):
            painter.setPen(QPen(QColor(theme.accent), 2))
            painter.setBrush(QColor(theme.text))
            painter.drawEllipse(QPointF(x, middle), 5.5, 5.5)
        painter.end()

    def mousePressEvent(self, event):
        if event.button() != Qt.LeftButton:
            return
        x = event.position().x()
        left, right = self.thumb()
        low, high = self.editor.view_range()
        if abs(x - left) <= self.END + 1 and abs(x - left) <= abs(x - right):
            self.drag = ('left', x, low, high)
        elif abs(x - right) <= self.END + 1:
            self.drag = ('right', x, low, high)
        elif left < x < right:
            self.drag = ('pan', x, low, high)
        else:
            width = high - low
            centre = self.ms_at(x)
            self.editor.set_view(centre - width / 2, centre + width / 2, keep_width=True)
            self.drag = ('pan', x, *self.editor.view_range())

    def mouseMoveEvent(self, event):
        if self.drag is None:
            left, right = self.thumb()
            x = event.position().x()
            near = min(abs(x - left), abs(x - right)) <= self.END + 1
            self.setCursor(Qt.SizeHorCursor if near else Qt.OpenHandCursor if left < x < right else Qt.PointingHandCursor)
            return
        kind, start, low, high = self.drag
        shift = self.ms_at(event.position().x()) - self.ms_at(start)
        if kind == 'pan':
            self.editor.set_view(low + shift, high + shift, keep_width=True)
        elif kind == 'left':
            self.editor.set_view(min(low + shift, high - self.editor.min_view_span()), high)
        else:
            self.editor.set_view(low, max(high + shift, low + self.editor.min_view_span()))

    def mouseReleaseEvent(self, _event):
        self.drag = None

    def mouseDoubleClickEvent(self, _event):
        self.editor.fit_view()


class KeyframePanel(VideoKeyframeEditor):
    """The 关键帧 page. Reuses the inspector editor's logic with the draft's layout.

    One row of everything needs about 374 px. Narrower than ``COMPACT_BELOW`` (the side panel at
    its 320–360 px minimum leaves the section about 260–300 px) the rows re-arrange instead of
    squeezing: six easing buttons in 3 × 2, 时间 above 值, slimmer tool buttons, two ruler ticks
    (``set_compact``). The side panel at its default 480 px leaves 417 px and stays on one row.
    """

    COMPACT_BELOW = 380

    def __init__(self, page):
        QFrame.__init__(self)
        self.page = page
        self.compact = False
        self.rows, self.clip_id, self.ms = [], None, None
        self.bounds = (0, 1)
        self.signature = self.paint_state = self.effects_ref = None
        self.keyed_only, self.collapsed, self.clipboard = False, set(), None
        self.selection = set()           # {(lane token, source ms)} picked in the strip
        self.view = None                 # (first, last) source ms shown in the strip; None = the whole clip
        self.detail_token = None         # the row whose key detail is open below it
        self._detail_shape = None
        self._labelled = object()
        self._auto_clip = None
        self.setObjectName('keyframePage')
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(8)

        head = QHBoxLayout()
        self.target = QLabel('在时间线上选中一个视频片段')
        self.target.setObjectName('keyframeTarget')
        self.target.setWordWrap(True)
        self.target.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        head.addWidget(self.target, 1)
        outer.addLayout(head)

        nav = QHBoxLayout()
        nav.setSpacing(6)
        self.prev = QPushButton('‹  上一个')
        self.diamond = QPushButton('◇  添加关键帧')
        self.next = QPushButton('下一个  ›')
        self.diamond.setObjectName('keyframeDiamond')
        for button, tip in ((self.prev, '上一个关键帧'), (self.diamond, '在播放头添加 / 删除关键帧'),
                            (self.next, '下一个关键帧')):
            button.setMinimumHeight(34)
            button.setToolTip(tip)
            button.setAccessibleName(tip)
            button.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            nav.addWidget(button, 2 if button is self.diamond else 1)
        self.prev.clicked.connect(lambda: self.jump(-1))
        self.next.clicked.connect(lambda: self.jump(1))
        self.diamond.clicked.connect(self.toggle)
        outer.addLayout(nav)

        # Draft A (2026-12-06): easing, influence, curve, time / value and the key tools live in a
        # card that opens below the clicked key's row inside the strip, so it never covers the other rows.
        self.detail = QFrame()
        self.detail.setObjectName('keyframeDetail')
        detail_box = QVBoxLayout(self.detail)
        detail_box.setContentsMargins(10, 6, 8, 10)
        detail_box.setSpacing(8)
        detail_head = QHBoxLayout()
        detail_head.setSpacing(4)
        self.detail_title = QLabel()
        self.detail_title.setObjectName('keyframeDetailTitle')
        self.detail_title.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        detail_head.addWidget(self.detail_title, 1)
        self.detail_close = QToolButton()
        self.detail_close.setObjectName('keyframeZoom')
        self.detail_close.setText('×')
        self.detail_close.setFixedSize(24, 22)
        self.detail_close.setToolTip('收起（点关键帧区的空白处也会收起）')
        self.detail_close.setAccessibleName('收起关键帧设置')
        self.detail_close.clicked.connect(self.close_detail)
        detail_head.addWidget(self.detail_close)
        detail_box.addLayout(detail_head)

        # The easing combo keeps the inspector logic; the page shows it as segments.
        self.ease = QComboBox(self)
        self.ease.hide()
        for key, label in CURVES.items():
            self.ease.addItem(label, key)
        self.ease.activated.connect(self.change_ease)
        easing_row = self.ease_rows = QBoxLayout(QBoxLayout.LeftToRight)
        easing_row.setSpacing(2)
        ease_halves = [QHBoxLayout(), QHBoxLayout()]      # 线性 缓入 缓出 | 缓入缓出 定格 预设
        for half, share in zip(ease_halves, (3, 5)):
            half.setSpacing(2)
            easing_row.addLayout(half, share)
        self.ease_group = QButtonGroup(self)
        self.ease_group.setExclusive(False)
        self.ease_buttons = []
        for index, (key, label) in enumerate(CURVES.items()):
            button = QPushButton(label)
            button.setObjectName('keyframeEase')
            button.setCheckable(True)
            button.setMinimumHeight(30)
            button.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            button.setToolTip('定格：停在这一帧的值，到下一帧时直接跳变（卡点闪切、抽帧）'
                              if key == easing.HOLD else '当前关键帧到下一个关键帧的变化方式')
            button.clicked.connect(lambda _checked=False, i=index: self.pick_ease(i))
            self.ease_group.addButton(button, index)
            self.ease_buttons.append(button)
            ease_halves[index // 3].addWidget(button, 2 if len(label) > 2 else 1)
        self.preset_button = QToolButton()
        self.preset_button.setObjectName('keyframePresets')
        self.preset_button.setText('预设 ▾')
        self.preset_button.setCheckable(True)
        self.preset_button.setMinimumHeight(30)
        self.preset_button.setToolTip('曲线预设：Expo、Quart、Back 过冲、蓄力……；也可把当前曲线存成自己的预设')
        self.preset_button.clicked.connect(self.open_presets)
        self.preset_button.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        ease_halves[1].addWidget(self.preset_button, 2)
        detail_box.addLayout(easing_row)
        self.influence = InfluenceRow(self)
        self.influence.moved.connect(self.influence_moved)
        self.influence.finished.connect(self.influence_finished)
        detail_box.addWidget(self.influence)
        self._influence_pending = None
        # A dragged slider / handle is drawn at once (60 fps) and written when it is let go.
        self.live = LivePreview(self)
        self.ease_clipboard = None

        self.ruler_bar = TimeScale(self)
        self.ruler_labels = []
        outer.addWidget(self.ruler_bar)

        self.selector = QComboBox(self)
        self.selector.hide()
        self.strip = PropertyLanes(self)
        self.scroll = QScrollArea()
        self.scroll.setObjectName('keyframeLanes')
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setWidget(self.strip)
        self.scroll.setMinimumHeight(120)
        self.scroll.setMaximumHeight(420)
        outer.addWidget(self.scroll)
        self.detail.setParent(self.strip)
        self.detail.hide()
        # Draft A drops the 「只看有关键帧的」 filter from the page; the switch stays for old callers.
        self.keyed_button = QToolButton(self)
        self.keyed_button.setObjectName('keyframeFilter')
        self.keyed_button.setText('只看有关键帧的')
        self.keyed_button.setCheckable(True)
        self.keyed_button.toggled.connect(self.set_keyed_only)
        self.keyed_button.hide()
        zoom_row = QHBoxLayout()
        zoom_row.setSpacing(4)

        def zoom_button(text, tip, callback, width=24):
            button = QToolButton()
            button.setObjectName('keyframeZoom')
            button.setText(text)
            button.setFixedHeight(22)
            button.setMinimumWidth(width)
            button.setToolTip(tip)
            button.setAccessibleName(tip.split('（')[0])
            button.clicked.connect(callback)
            zoom_row.addWidget(button)
            return button
        self.zoom_out = zoom_button('−', '缩小时间（看更长一段）', lambda: self.zoom_by(1.5))
        self.zoom_track = ZoomTrack(self)
        zoom_row.addWidget(self.zoom_track, 1)
        self.zoom_in = zoom_button('+', '放大时间（看得更细）', lambda: self.zoom_by(1 / 1.5))
        self.zoom_fit = zoom_button('适合', '显示整个片段（双击缩放条也可以）', self.fit_view, 40)
        outer.addLayout(zoom_row)

        graph_head = QHBoxLayout()
        graph_head.setSpacing(4)
        self.curve_title = QLabel('数值曲线')
        self.curve_title.setObjectName('keyframeSection')
        self.curve_title.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        graph_head.addWidget(self.curve_title, 1)
        self.graph_modes = {}
        for mode, label, tip in (('value', '数值', '曲线显示数值，可拖动手柄'),
                                 ('speed', '速度', '曲线显示变化快慢（位置为每秒像素）')):
            button = QPushButton(label)
            button.setObjectName('keyframeGraphMode')
            button.setCheckable(True)
            button.setChecked(mode == 'value')
            button.setToolTip(tip)
            button.setFixedHeight(24)
            button.setMinimumWidth(button.fontMetrics().horizontalAdvance(label) + 20)
            button.clicked.connect(lambda _checked=False, m=mode: self.set_graph_mode(m))
            graph_head.addWidget(button)
            self.graph_modes[mode] = button
        self.expand_button = QToolButton()
        self.expand_button.setObjectName('keyframeTool')
        self.expand_button.setFixedSize(28, 24)
        self.expand_button.setIconSize(QSize(16, 16))
        self.expand_button.setToolTip('放大曲线图')
        self.expand_button.setAccessibleName('放大曲线图')
        self.expand_button.clicked.connect(self.toggle_graph_size)
        graph_head.addWidget(self.expand_button)
        detail_box.addLayout(graph_head)
        self.curve = CurvePlot(self)
        detail_box.addWidget(self.curve)
        self.modifier = ModifierCard(self)
        self.modifier.changed.connect(self.modifier_changed)
        self.modifier.finished.connect(self.modifier_finished)
        # 回弹 / 弹跳 belong to the transform values, whose rows the 变换 list above shows: the card
        # stays under the strip and appears when that list points this section at one of them.
        outer.addWidget(self.modifier)
        self._modifier_pending = None

        fields = self.field_rows = QBoxLayout(QBoxLayout.LeftToRight)
        fields.setSpacing(6)
        time_row, value_row = QHBoxLayout(), QHBoxLayout()
        time_row.setSpacing(6)
        value_row.setSpacing(6)
        fields.addLayout(time_row, 1)
        fields.addLayout(value_row, 1)
        time_row.addWidget(QLabel('时间'))
        self.time_edit = QLineEdit()
        self.time_edit.setAccessibleName('关键帧时间')
        self.time_edit.setToolTip('改时间：当前有关键帧就移动它，没有就跳过去')
        self.time_edit.setMinimumWidth(96)
        self.time_edit.editingFinished.connect(self.edit_time)
        time_row.addWidget(self.time_edit, 1)
        self.value_label = QLabel('值')
        value_row.addWidget(self.value_label)
        self.value = QDoubleSpinBox()
        self.value.setKeyboardTracking(False)
        self.value.setAccessibleName('关键帧值')
        self.text = QLineEdit()
        self.text.setAccessibleName('效果关键帧值')
        self.value_y = QDoubleSpinBox()
        self.value_y.setKeyboardTracking(False)
        self.value_y.setAccessibleName('关键帧值 Y')
        self.value_y.setToolTip('Y 方向的值')
        self.value_y.hide()
        value_row.addWidget(self.value, 1)
        value_row.addWidget(self.value_y, 1)
        value_row.addWidget(self.text, 1)
        detail_box.addLayout(fields)
        # 2026-12-04: a compact icon toolbar replaces the three wide buttons.
        actions = QHBoxLayout()
        actions.setSpacing(3)
        self.tool_buttons, self.tool_tips = {}, {}

        def tool(kind, tip, callback):
            button = QToolButton()
            button.setObjectName('keyframeTool')
            button.setIconSize(QSize(18, 18))
            button.setFixedSize(34, 30)
            button.setToolTip(tip)
            button.setAccessibleName(tip.split('：')[0])
            button.setProperty('iconKind', kind)
            button.clicked.connect(callback)
            actions.addWidget(button)
            self.tool_buttons[kind], self.tool_tips[kind] = button, tip
            return button

        def gap():
            line = QFrame()
            line.setObjectName('keyframeToolGap')
            line.setFixedSize(1, 18)
            actions.addWidget(line, 0, Qt.AlignVCenter)
        self.copy_button = tool('copy', '复制关键帧：值和缓动', self.copy_key)
        self.paste_button = tool('paste', '粘贴关键帧：贴到播放头（同类属性）', self.paste_key)
        gap()
        self.ease_copy_button = tool('ease-copy', '仅复制缓动：这一帧的出 / 入曲线（不含时间和数值）', self.copy_ease)
        self.ease_paste_button = tool('ease-paste', '仅贴上缓动：保留目标帧的时间和数值，只换出 / 入曲线'
                                      '（选了多个关键帧就全部换上）', self.paste_ease)
        gap()
        self.clone_button = tool('clone', '克隆到播放头：把选中的关键帧（没选就是这一行全部）照原样复制到播放头',
                                 lambda: self.clone_keys(False))
        self.reverse_button = tool('reverse', '倒序克隆：复制到播放头并倒着播放（去程变回程，缓动跟着翻转）',
                                   lambda: self.clone_keys(True))
        actions.addStretch(1)
        self.delete_button = tool('delete', '删除关键帧', self.delete_key)
        detail_box.addLayout(actions)
        self.paint_tool_icons()
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setObjectName('softMeta')
        outer.addWidget(self.status)
        outer.addStretch(1)

        self.selector.currentIndexChanged.connect(self.select_lane)
        self.value.editingFinished.connect(self.edit_value)
        self.text.editingFinished.connect(self.edit_value)
        self.value_y.editingFinished.connect(self.edit_value_y)
        self.timer = QTimer(self, interval=75)
        self.timer.timeout.connect(self.refresh)
        if hasattr(page, 'undo_stack'):
            getattr(page.undo_stack, 'inspectorIndexChanged', page.undo_stack.indexChanged).connect(self.invalidate)
        self.restyle()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.set_compact(self.width() < self.COMPACT_BELOW)

    def set_compact(self, compact):
        """Re-arrange for a narrow side panel (see the class note)."""
        compact = bool(compact)
        if compact == self.compact:
            return
        self.compact = compact
        turn = QBoxLayout.TopToBottom if compact else QBoxLayout.LeftToRight
        self.ease_rows.setDirection(turn)
        self.field_rows.setDirection(turn)
        for button in self.tool_buttons.values():
            button.setFixedSize(30 if compact else 34, 30)
        self.modifier.set_compact(compact)
        self.setProperty('compactPadding',compact)
        # Only button padding changes at this breakpoint. Reapplying the whole
        # palette also repolished every child and rasterized every toolbar icon.
        for button in self.findChildren(QPushButton):
            style=button.style()
            style.unpolish(button);style.polish(button)
            button.updateGeometry();button.update()
        self._labelled = object()            # ruler ticks and titles
        self.signature = None
        if self.isVisible():
            self.refresh()

    def restyle(self):
        theme = _theme()
        self.setProperty('compactPadding',self.compact)
        self.setStyleSheet(f'''
            QFrame#keyframePage {{ background: transparent; }}
            QFrame#keyframePage QLabel {{ color: {theme.text_secondary}; background: transparent; }}
            QLabel#keyframeTarget {{ color: {theme.text}; font-weight: 600; }}
            QLabel#keyframeSection {{ color: {theme.text}; font-weight: 700; }}
            QLabel#keyframeRuler {{ color: {theme.text_muted}; font-size: 11px; }}
            QFrame#keyframePage QPushButton {{ background: {theme.surface_elevated}; color: {theme.text};
                border: 1px solid transparent; border-radius: 8px; padding: 4px 10px; }}
            QFrame#keyframePage[compactPadding="true"] QPushButton {{ padding: 4px 4px; }}
            QFrame#keyframePage QPushButton:hover {{ border-color: {theme.accent}; }}
            QFrame#keyframePage QPushButton:disabled {{ color: {theme.disabled}; background: {theme.surface}; }}
            QPushButton#keyframeDiamond {{ color: {theme.warning}; border-color: {theme.warning}; font-weight: 700; }}
            QPushButton#keyframeEase:checked {{ background: {theme.accent_soft}; color: {theme.accent_text};
                border-color: {theme.accent}; font-weight: 700; }}
            QToolButton#keyframeLink, QToolButton#keyframeFilter {{ color: {theme.text_secondary}; background: transparent;
                border: 1px solid {theme.border}; border-radius: 7px; padding: 2px 8px; }}
            QToolButton#keyframeFilter:checked {{ color: {theme.accent_text}; border-color: {theme.accent};
                background: {theme.accent_soft}; }}
            QScrollArea#keyframeLanes {{ border: 1px solid {theme.border}; border-radius: 8px; background: {theme.surface}; }}
            QToolButton#keyframePresets {{ background: {theme.surface_elevated}; color: {theme.text};
                border: 1px solid transparent; border-radius: 8px; padding: 2px 8px; }}
            QToolButton#keyframePresets:hover {{ border-color: {theme.accent}; }}
            QToolButton#keyframePresets:checked {{ background: {theme.accent_soft}; color: {theme.accent_text};
                border-color: {theme.accent}; font-weight: 700; }}
            QToolButton#keyframePresets:disabled {{ color: {theme.disabled}; background: {theme.surface}; }}
            QToolButton#keyframeTool {{ background: {theme.surface_elevated}; border: 1px solid transparent;
                border-radius: 7px; padding: 0; }}
            QToolButton#keyframeTool:hover {{ border-color: {theme.accent}; }}
            QToolButton#keyframeTool:disabled {{ background: transparent; border-color: transparent; }}
            QFrame#keyframeToolGap {{ background: {theme.border}; }}
            QLabel#keyframeInfluenceCaption {{ color: {theme.text_secondary}; font-weight: 600; }}
            QLabel#keyframeInfluenceValue {{ color: {theme.text_muted}; font-size: 11px; }}
            QSlider#keyframeInfluence::groove:horizontal {{ height: 4px; border-radius: 2px; background: {theme.border}; }}
            QSlider#keyframeInfluence::sub-page:horizontal {{ height: 4px; border-radius: 2px; background: {theme.warning}; }}
            QSlider#keyframeInfluence::handle:horizontal {{ width: 12px; height: 12px; margin: -5px 0; border-radius: 6px;
                background: {theme.text}; border: 2px solid {theme.warning}; }}
            QSlider#keyframeInfluence::sub-page:horizontal:disabled {{ background: {theme.border}; }}
            QSlider#keyframeInfluence::handle:horizontal:disabled {{ background: {theme.surface}; border-color: {theme.border}; }}
            QFrame#keyframeModifier {{ background: {theme.surface}; border: 1px solid {theme.border}; border-radius: 8px; }}
            QFrame#keyframePage QPushButton#keyframeModifierKind {{ padding: 2px 8px; border-radius: 7px; }}
            QPushButton#keyframeModifierKind:checked {{ background: {theme.accent_soft}; color: {theme.accent_text};
                border-color: {theme.accent}; font-weight: 700; }}
            QLabel#keyframeModifierHint {{ color: {theme.text_muted}; font-size: 11px; }}
            QFrame#keyframePage QPushButton#keyframeGraphMode {{ padding: 1px 8px; border-radius: 6px; font-size: 11px; }}
            QPushButton#keyframeGraphMode:checked {{ background: {theme.accent_soft}; color: {theme.accent_text};
                border-color: {theme.accent}; font-weight: 700; }}
            QFrame#keyframeDetail {{ background: {theme.surface_elevated}; border: 1px solid {theme.border};
                border-radius: 10px; }}
            QFrame#keyframeDetail QPushButton {{ background: {theme.surface}; }}
            QFrame#keyframeDetail QToolButton#keyframePresets, QFrame#keyframeDetail QToolButton#keyframeTool {{
                background: {theme.surface}; }}
            QLabel#keyframeDetailTitle {{ color: {theme.text}; font-weight: 700; }}
            QToolButton#keyframeZoom {{ background: transparent; color: {theme.text_secondary};
                border: 1px solid {theme.border}; border-radius: 6px; padding: 0 5px; }}
            QToolButton#keyframeZoom:hover {{ border-color: {theme.accent}; color: {theme.text}; }}
        ''')
        if hasattr(self, 'tool_buttons'):
            self.paint_tool_icons()

    refresh_theme_palette = restyle

    def hideEvent(self, event):
        if self.live.stop():            # a drag cut short by leaving the page: nothing was written
            self._influence_pending = self._modifier_pending = None
            self.curve.pending = self.curve.drag = None
            self.live.resync()
        super().hideEvent(event)

    def paint_tool_icons(self):
        theme = _theme()
        for kind, button in self.tool_buttons.items():
            button.setIcon(tool_icon(kind, theme.warning if kind.startswith('ease') else theme.text))
        if hasattr(self, 'expand_button'):
            self.expand_button.setIcon(tool_icon('collapse' if self.curve.expanded else 'expand', theme.text, 16))

    # ---- graph header
    def set_graph_mode(self, mode):
        for key, button in self.graph_modes.items():
            button.setChecked(key == mode)
        self.curve.set_mode(mode)
        self.select_lane()

    def toggle_graph_size(self):
        self.curve.set_expanded(not self.curve.expanded)
        tip = '收起曲线图' if self.curve.expanded else '放大曲线图'
        self.expand_button.setToolTip(tip)
        self.expand_button.setAccessibleName(tip)
        self.paint_tool_icons()

    # ---- model hooks
    def visible_lanes(self, rows):
        rows = merge_axes(rows)
        if not self.keyed_only:
            return rows
        return [lane for lane in rows if lane.points]

    def canvas_size(self):
        media = getattr(getattr(self.page, 'project', None), 'media', None)
        width, height = int(getattr(media, 'width', 0) or 0), int(getattr(media, 'height', 0) or 0)
        return (width or 1920, height or 1080)

    def factor(self):
        lane = self.lane
        return axis_unit(lane, self.canvas_size())[0] if lane else 1

    def edit_value_y(self):
        lane = self.lane
        if not lane or lane.partner is None or self.ms is None:
            return
        self.ms = self.filled_ms
        if self.ms is None:
            return
        other = lane.partner
        value = other.field.clean(self.value_y.value() / axis_unit(other, self.canvas_size())[0])
        if value != sample(other.points, self.ms, other.base):
            self.put(sample(lane.points, self.ms, lane.base), self.current_curve(), partner=value)

    def set_keyed_only(self, checked):
        self.keyed_only = bool(checked)
        self.signature = None
        self.refresh()

    def refresh(self):
        if getattr(self.page, 'project', None) is None or not hasattr(self.page, '_selected_video_clip'):
            return
        detail_ms, clock, clip_id = self.ms, self.playhead_stamp, self.clip_id
        super().refresh()
        if (self.detail_token and self.lane and self.lane.token == self.detail_token
                and clip_id == self.clip_id and clock == self.playhead_stamp and detail_ms != self.ms
                and (self.detail_token, detail_ms) in self.selection
                and any(t == detail_ms for t, _, _ in self.lane.points)):
            self.ms = detail_ms
            self.select_lane()
        if self.signature is self._labelled:
            return
        self._labelled = self.signature
        track, clip = self.page._selected_video_clip()
        if clip is None:
            self.target.setText('选中视频片段后，这里列出它所有能打关键帧的值。')
        else:
            asset = next((item for item in self.page.project.media_pool if item.asset_id == clip.asset_id), None)
            keyed = sum(1 for lane in self.rows if lane.points and lane.group != 'range'
                        and not (self.motion_hidden and lane.group == 'motion'))
            if self.motion_hidden:
                self.target.setText(f'蒙版与效果：{keyed} 个值有关键帧 · 点菱形在下面设缓动' if keyed
                                    else '蒙版和效果的关键帧显示在这里；变换的关键帧在上面的列表里')
            else:
                self.target.setText(f'{keyed} 个值有关键帧 · 点时间刻度跳转，点菱形编辑' if keyed
                                    else '还没有关键帧：点上面每个值右边的 ◇，或在下面选一行再点「添加关键帧」')
            if self._auto_clip != clip.id:
                # A newly selected clip opens on its first keyed property.
                self._auto_clip = clip.id
                self.selection = set()
                self.view = None
                self.detail_token = None
                if self.lane is not None and not self.lane.points:
                    first = next((index for index, lane in enumerate(self.rows) if lane.points), None)
                    if first is not None:
                        self.selector.setCurrentIndex(first)
        layout_key = (tuple(lane.token for lane in self.rows), self.motion_hidden, frozenset(self.collapsed),
                      self.detail_token)
        if layout_key == getattr(self, '_strip_layout_key', None):
            self.strip.update()
            return
        self._strip_layout_key = layout_key
        self.strip.relayout()
        self._fit_scroll()

    def _fit_scroll(self):
        """Every row is in view (the page itself scrolls); only a very long list scrolls inside."""
        cap = 760 if self.detail_token is not None and not self.detail.isHidden() else 420
        self.scroll.setFixedHeight(min(cap, max(120, self.strip.minimumHeight() + 4)))

    # ---- zoomed view (draft A: Alt + wheel, the zoom bar, − / + / 适合)
    def view_range(self):
        low, high = self.bounds
        if self.view is None:
            return low, high
        first, last = max(low, self.view[0]), min(high, self.view[1])
        return (first, last) if last > first else (low, high)

    def in_view(self, ms):
        low, high = self.view_range()
        return low <= ms <= high

    def min_view_span(self):
        low, high = self.bounds
        return max(40, (high - low) // 500)

    def set_view(self, first, last, keep_width=False):
        """Show source ms ``first``–``last`` (kept inside the clip; a pan keeps its width)."""
        low, high = self.bounds
        full = max(1, high - low)
        span = min(full, max(self.min_view_span(), last - first))
        first = max(low, min(first, high - span))
        self.view = None if span >= full else (int(round(first)), int(round(first + span)))
        self.strip.update()
        self.ruler_bar.update()
        self.zoom_track.update()

    def zoom_by(self, factor, anchor=None):
        """Zoom around ``anchor`` (source ms; the middle of the view when None): < 1 zooms in."""
        first, last = self.view_range()
        anchor = (first + last) / 2 if anchor is None else min(max(anchor, first), last)
        ratio = (anchor - first) / max(1, last - first)
        span = (last - first) * factor
        self.set_view(anchor - span * ratio, anchor - span * ratio + span)

    def fit_view(self):
        self.set_view(*self.bounds)

    @property
    def playhead_stamp(self):
        return self.paint_state[0] if self.paint_state else None

    def seek(self, source_ms):
        self.ms = self.playhead_stamp
        if self.view is not None and not self.in_view(source_ms):
            first, last = self.view_range()
            half = (last - first) / 2
            self.set_view(source_ms - half, source_ms + half, keep_width=True)
        super().seek(source_ms)

    # ---- the key detail below a row
    def detail_height(self, width):
        """Height the detail card needs at ``width``. Its layouts are measured fresh: while the card
        is hidden, nested layouts keep size hints from before a row changed what they show."""
        for layout in self.detail.findChildren(QLayout):
            layout.invalidate()
        layout = self.detail.layout()
        layout.invalidate()
        if layout.hasHeightForWidth():
            return max(layout.totalMinimumSize().height(), layout.totalHeightForWidth(width))
        return layout.totalSizeHint().height()

    def open_detail(self, token):
        """Open the key detail below the row of ``token`` (edit the selected key)."""
        lane = self.lane_for(token)
        if lane is None or not (lane.field or lane.mask):
            return self.close_detail()
        self.detail_token = token
        self._detail_shape = None
        self.select_lane()
        self.strip.relayout()
        self._fit_scroll()
        QTimer.singleShot(0, self._reveal_detail)

    def close_detail(self):
        if self.detail_token is None:
            return
        self.detail_token = self._detail_shape = None
        if self.ms != self.playhead_stamp:
            self.ms = self.playhead_stamp
            self.select_lane()
        self.strip.relayout()
        self._fit_scroll()

    def _reveal_detail(self):
        """Scroll the strip and the page so the opened card is in view."""
        if self.detail_token is None or self.detail.isHidden():
            return
        geometry = self.detail.geometry()
        self.scroll.ensureVisible(geometry.center().x(), geometry.bottom(), 0, 8)
        self.scroll.ensureVisible(geometry.center().x(), max(0, geometry.top() - self.strip.row_height), 0, 4)
        parent = self.parentWidget()
        while parent is not None and not isinstance(parent, QScrollArea):
            parent = parent.parentWidget()
        if parent is not None:
            parent.ensureWidgetVisible(self.detail, 0, 12)

    def _place_detail(self, lane, exact):
        """Keep the open card on the selected row, its title current and its height right."""
        if self.detail_token is None:
            return
        if lane is None or not (lane.field or lane.mask):
            self.close_detail()
            return
        moved = lane.token != self.detail_token
        self.detail_token = lane.token
        head, label = lane_heading(lane)
        when = self._clock_text(self.ms) if exact is not None and self.ms is not None else '播放头不在关键帧上'
        self.detail_title.setText(f'{head} · {label} · {when}')
        shape = (lane.token, exact is not None, self.compact, self.detail.width(),
                 tuple(not widget.isHidden() for widget in (self.curve, self.value, self.value_y,
                                                            self.text, self.value_label, self.influence)))
        if moved or shape != self._detail_shape:
            self._detail_shape = shape
            self.strip.relayout()
            self._fit_scroll()

    # ---- row buttons (‹ ◆ › and a mask's ◀ ▶)
    def row_button(self, kind, index):
        if not 0 <= index < len(self.rows):
            return False
        lane = self.rows[index]
        if self.selector.currentIndex() != index:
            self.selector.setCurrentIndex(index)
        if kind in ('prev', 'next'):
            low, high = self.bounds
            times = sorted(ms for ms, _, _ in lane.points if low <= ms < high)
            if kind == 'prev':
                times.reverse()
            sign = -1 if kind == 'prev' else 1
            dest = next((ms for ms in times if self.ms is None or sign * (ms - self.ms) > 0), None)
            if dest is None:
                return False
            self.seek(dest)
            return True
        if kind == 'key':
            self.select_lane()
            before = len(lane.points)
            self.toggle()
            return self.lane is not None and len(self.lane.points) != before
        return self.track_mask(lane, 'backward' if kind == 'back' else 'forward')

    def track_mask(self, lane, direction, attempts=30):
        """◀ / ▶ on a mask's 轮廓 row: track that mask from the playhead (opens the mask tool)."""
        page = self.page
        controller = getattr(getattr(page, 'video', None), 'object_masks', None)
        if controller is None or lane.mask is None:
            return False
        if controller.tracking:
            self.status.setText('正在追踪，等这一次结束再追。')
            return False
        page.video.set_paused(True)
        if not getattr(page, 'object_mask_button', None) or not page.object_mask_button.isChecked():
            from twobyteasr.studio.object_mask_tool import set_mask_tool
            set_mask_tool(page, True)
        mask_id = lane.mask.id
        left = [attempts]

        def go():
            if controller.tracking:
                return
            if controller.opened and controller.target and controller.selected != mask_id:
                controller.select(mask_id)
            if controller.opened and controller.frame is not None and controller.selected == mask_id \
                    and controller.editable():
                controller.track(direction)
                return
            left[0] -= 1
            if left[0] > 0:
                QTimer.singleShot(100, go)
            else:
                self.status.setText('蒙版工具还没读到暂停的画面，请再点一次。')
        go()
        return True

    def select_lane(self, *_):
        if self.detail_token and self.lane and self.lane.token != self.detail_token:
            self.ms = self.playhead_stamp
        super().select_lane()
        lane, stamp = self.lane, self.ms
        if lane and lane.field and lane.group == 'motion':
            canvas = self.canvas_size()
            boxes = [(self.value, lane)] + ([(self.value_y, lane.partner)] if lane.partner else [])
            for box, axis in boxes:
                factor, suffix, decimals = axis_unit(axis, canvas)
                number = sample(axis.points, stamp, axis.base) if stamp is not None else axis.base
                box.blockSignals(True)
                box.setDecimals(decimals)
                box.setRange(axis.field.minimum * factor, axis.field.maximum * factor)
                box.setSingleStep(1 if suffix == ' px' else axis.field.step * factor)
                box.setSuffix(suffix)
                box.setPrefix(('X  ' if axis is lane else 'Y  ') if lane.partner else '')
                if not box.hasFocus():
                    box.setValue(float(number) * factor)
                box.setEnabled(self.value.isEnabled())
                box.blockSignals(False)
        else:
            self.value.setPrefix('')
        self.value_y.setVisible(bool(lane and lane.partner))
        exact = next((point for point in (lane.points if lane else ()) if point[0] == stamp), None)
        self.diamond.setText('◆  删除关键帧' if exact else '◇  添加关键帧')
        enabled = self.ease.isEnabled() and exact is not None
        mask = bool(lane and lane.group == 'mask')
        curve = exact[2] if exact else None
        for key, button in zip(CURVES, self.ease_buttons):
            button.setEnabled(enabled and not (mask and key == easing.HOLD))
            button.setChecked(curve == key)
        custom = bool(curve and curve.startswith(easing.PREFIX))
        self.preset_button.setEnabled(enabled and not mask)
        self.preset_button.setChecked(custom)
        self.preset_button.setText(self._preset_title(curve) if custom else '预设 ▾')
        self._show_influence(enabled and not mask)
        _, clip = self.page._selected_video_clip() if getattr(self.page, 'project', None) is not None else (None, None)
        if not self.time_edit.hasFocus():
            project_ms = source_to_project(clip, stamp) if clip is not None and stamp is not None else None
            self.time_edit.setText(format_timeline_timecode(project_ms) if project_ms is not None else '')
        self.time_edit.setEnabled(clip is not None)
        heading = lane_heading(lane)[1] if lane else ''
        kind = '速度' if self.curve.mode == 'speed' else '数值'
        if not self.compact or not (lane and self.curve.numeric_lane()):
            kind += '曲线'               # narrow: "不透明度 · 速度" still fits beside the three buttons
        self.curve_title.setText(f'{heading} · {kind}' if lane and self.curve.numeric_lane() else kind)
        picked = self.selected_keys()
        many = sum(len(keys) for keys in picked.values()) > 1
        locked = bool(self.signature and self.signature[-1])
        self.copy_button.setEnabled(bool(picked or exact))
        self.paste_button.setEnabled(bool(not locked and self.clipboard and lane and stamp is not None
                                          and self.paste_fits(lane)))
        self.delete_button.setEnabled(not locked and (bool(picked) or bool(exact) and not (lane.mask and len(lane.points) <= 1)))
        self.ease_copy_button.setEnabled(bool(exact) and enabled)
        self.ease_paste_button.setEnabled(self.ease_clipboard is not None and not locked and (
            (bool(exact) and enabled and self.ease_fits(lane)) or many))
        sources = self.clone_sources()
        can_clone = bool(sources) and stamp is not None and not locked
        self.clone_button.setEnabled(can_clone)
        self.reverse_button.setEnabled(can_clone and sum(len(keys) for keys in sources.values()) > 1)
        # A greyed tool says why (2026-12-04): nothing picked, or nothing copied yet.
        off_key = '轨道已锁定' if locked else '播放头不在关键帧上'
        self._explain_tools({
            'copy': off_key,
            'paste': off_key if locked else ('还没有复制过关键帧' if not self.clipboard else '复制的关键帧贴不到这一行'),
            'ease-copy': off_key,
            'ease-paste': '轨道已锁定' if locked else ('还没有复制过缓动' if self.ease_clipboard is None
                                                 else '播放头不在关键帧上，也没有选中多个关键帧'),
            'clone': '轨道已锁定' if locked else '这一行还没有关键帧',
            'reverse': '轨道已锁定' if locked else '至少要有两个关键帧',
            'delete': '轨道已锁定' if locked else '播放头不在关键帧上，也没有选中关键帧'})
        self._show_modifier()
        if self.motion_hidden:
            # The 变换 list already shows and edits the transform values.
            numeric = not (lane and lane.group == 'motion')
            self.value_label.setVisible(numeric)
            if not numeric:
                for box in (self.value, self.value_y, self.text):
                    box.hide()
            self.curve.setVisible(bool(lane and self.curve.numeric_lane()))
        self._place_detail(lane, exact)
        self.curve.update()
        self.ruler_bar.update()
        self.zoom_track.update()

    motion_hidden = False

    def hide_motion_rows(self):
        """2026-12-05: inside the 视频 page the transform list above lists 位置 / 缩放 / 旋转 / 不透明度
        with their keys and the Motion-style easing editor, so this section keeps only the other
        keyed values (蒙版, 效果, 生效区间) and drops its own key buttons (each row has ‹ ◆ ›). The easing
        row, influence and value curve open below a row when one of its keys is clicked (draft A)."""
        self.motion_hidden = True
        for widget in (self.prev, self.diamond, self.next, self.curve_title, *self.graph_modes.values(),
                       self.expand_button):
            widget.hide()
        self.signature = None
        self._labelled = object()

    def _explain_tools(self, reasons):
        for kind, reason in reasons.items():
            button, tip = self.tool_buttons[kind], self.tool_tips[kind]
            button.setToolTip(tip if button.isEnabled() else f'{tip}' + chr(10) + f'现在不能用：{reason}')

    def times(self):
        """Previous / next step through every key of the clip, not only the selected row."""
        low, high = self.bounds
        return sorted({point[0] for lane in self.rows if lane.group != 'range'
                       for point in lane.points if low <= point[0] <= high})

    # ---- actions
    def pick_ease(self, index):
        self.ease.setCurrentIndex(index)
        self.change_ease()

    # ---- easing tools (2026-12-04 keyframe motion tools)
    def _segment(self):
        """(lane, points, index of the key under the playhead or None)."""
        lane = self.lane
        points = list(lane.points) if lane else []
        index = next((i for i, point in enumerate(points) if point[0] == self.ms), None)
        return lane, points, index

    @staticmethod
    def _preset_title(curve):
        for _key, label, preset in easing.PRESETS:
            if preset == curve:
                return label.split(' ')[0] + ' ▾'
        for name, preset in load_custom_presets():
            if preset == curve:
                return name + ' ▾'
        return '自订 ▾'

    @staticmethod
    def _influence_view(curve, side):
        """(slider percent, label) of one side: flat handles show their influence."""
        shape = easing.handles(curve)
        if shape is None:
            return None, '—'
        x, y = (shape[0], shape[1]) if side == 'out' else (1 - shape[2], 1 - shape[3])
        if abs(y) < 1e-4:
            return x * 100, f'{round(x * 100)}%'
        if abs(x - y) < 1e-3:
            return 0., '0%'          # straight (linear) handle: no ease on this side
        return x * 100, '曲线'        # overshoot / custom handle from the graph or a preset

    def _show_influence(self, enabled, pending=None):
        """The 出 / 入 row for the key at the playhead. ``pending``: curves a handle drag is
        showing but has not written ({segment start ms: curve}), so the row follows the drag."""
        _lane, points, index = self._segment()
        views = {'out': (None, '—'), 'in': (None, '—')}
        curve = lambda at: (pending or {}).get(points[at][0], points[at][2])
        if enabled and index is not None:
            if index < len(points) - 1 and points[index][2] != easing.HOLD:
                views['out'] = self._influence_view(curve(index), 'out')
            if index > 0 and points[index - 1][2] != easing.HOLD:
                views['in'] = self._influence_view(curve(index - 1), 'in')
        for side, (percent, label) in views.items():
            self.influence.show_value(side, percent, percent is not None)
            if percent is not None and not self.influence.sliders[side].isSliderDown():
                self.influence.labels[side].setText(label)

    def _influence_curves(self, side, percent):
        _lane, points, index = self._segment()
        curves = {}
        if index is None:
            return curves
        if side in ('out', 'both') and index < len(points) - 1 and points[index][2] != easing.HOLD:
            curves[points[index][0]] = easing.with_out(points[index][2], percent)
        if side in ('in', 'both') and index > 0 and points[index - 1][2] != easing.HOLD:
            curves[points[index - 1][0]] = easing.with_in(points[index - 1][2], percent)
        return curves

    def curve_property(self, curves):
        """``{effects name: value}`` of the selected row with ``curves`` in place; nothing is written."""
        lane = self.lane
        _track, clip = self.page._selected_video_clip()
        if not lane or not curves or lane.group == 'mask' or clip is None or clip.id != self.clip_id:
            return {}
        points = [(ms, value, curves.get(ms, curve)) for ms, value, curve in lane.points]
        name, _before, updated = edited_property(clip, lane, points=points)
        return {name: updated}

    def write_previewed(self, write):
        """End a live preview with one project write (``write()`` says whether it wrote)."""
        shown = self.live.stop()
        if not write() and shown:
            self.live.resync()          # nothing changed after all: back to the project's picture

    def influence_moved(self, side, percent, live):
        curves = self._influence_curves(side, percent)
        if not live:
            self.set_curves(curves, '调整缓动影响度')
            return
        # While dragging: the graph and the picture follow at once; one write on release.
        self._influence_pending = curves
        self.curve.pending = dict(curves)
        self.curve.update()
        self.live.queue(lambda: self.curve_property(curves))

    def influence_finished(self):
        pending, self._influence_pending = self._influence_pending, None
        self.curve.pending = None
        self.write_previewed(lambda: bool(pending) and self.set_curves(pending, '调整缓动影响度'))
        self.select_lane()

    def open_presets(self):
        _lane, points, index = self._segment()
        self.select_lane()               # the click toggled the button; its state follows the key
        if index is None:
            return None
        current = points[index][2]
        drawer = PresetDrawer(self)
        drawer.populate(current, can_save=current != easing.HOLD)
        drawer.picked.connect(self.apply_preset)
        drawer.save_requested.connect(self.save_preset)
        drawer.destroyed.connect(lambda *_: self.preset_button.setDown(False))
        anchor = self.preset_button.mapToGlobal(QPoint(self.preset_button.width(), self.preset_button.height() + 4))
        spot = QPoint(anchor.x() - drawer.width(), anchor.y())
        screen = self.screen().availableGeometry() if self.screen() else None
        if screen is not None:
            spot.setX(max(screen.left() + 4, min(spot.x(), screen.right() - drawer.width() - 4)))
            if spot.y() + drawer.height() > screen.bottom():
                spot.setY(self.preset_button.mapToGlobal(QPoint(0, 0)).y() - drawer.height() - 4)
        drawer.move(spot)
        drawer.show()
        self.preset_drawer = drawer
        return drawer

    def apply_preset(self, curve):
        _lane, points, index = self._segment()
        if index is not None and self.set_curves({points[index][0]: curve}, '套用缓动预设'):
            self.status.setText(f'已套用曲线「{self._preset_title(curve)[:-2]}」到离开这一帧的一段。')

    def save_preset(self):
        _lane, points, index = self._segment()
        if index is None:
            return None
        name = add_custom_preset(points[index][2])
        if name:
            self.status.setText(f'已存为「{name}」，在「预设」里的「我的预设」可以找到（右键可删除）。')
            self.select_lane()
        return name

    def ease_fits(self, lane):
        source = self.ease_clipboard
        if not source or not lane:
            return False
        if lane.group == 'mask':
            return source['out'] in easing.LEGACY
        return not (lane.field and lane.field.interpolation == 'hold')

    def copy_ease(self):
        lane, points, index = self._segment()
        if index is None:
            return False
        self.ease_clipboard = {'out': points[index][2], 'in': points[index - 1][2] if index > 0 else None}
        self.status.setText(f'已复制「{lane_heading(lane)[1]}」这一帧的出 / 入缓动；到别的帧点「仅贴上缓动」。')
        self.select_lane()
        return True

    def ease_curves_for(self, points, index, mask=False):
        """{ms: curve} that gives key ``index`` of ``points`` the copied out / in easing."""
        source = self.ease_clipboard
        curves = {points[index][0]: source['out']}
        incoming = source.get('in')
        if index > 0 and incoming not in (None, easing.HOLD) and not mask:
            target = points[index - 1][2]
            shape = easing.handles(incoming)
            if target != easing.HOLD and shape is not None and target != incoming:
                curves[points[index - 1][0]] = easing.with_in_handle(target, shape[2], shape[3])
        return curves

    def paste_ease(self):
        picked = self.selected_keys()
        if self.ease_clipboard is not None and sum(len(keys) for keys in picked.values()) > 1:
            edits = []
            for token, stamps in picked.items():
                lane = self.lane_for(token)
                if lane is None or not self.ease_fits(lane):
                    continue
                points = list(lane.points)
                for stamp in stamps:   # in time order, so a selected neighbour keeps both of its sides
                    index = next(i for i, point in enumerate(points) if point[0] == stamp)
                    curves = self.ease_curves_for(points, index, lane.group == 'mask')
                    points = [(ms, value, curves.get(ms, curve)) for ms, value, curve in points]
                edits.append((token, points, None))
            changed = self.apply_lanes('仅贴上缓动', edits)
            if changed:
                self.status.setText(f'已把复制的缓动换到选中的 {sum(len(k) for k in picked.values())} 个关键帧；时间和数值没变。')
            return changed
        lane, points, index = self._segment()
        if index is None or not self.ease_fits(lane):
            return False
        changed = self.set_curves(self.ease_curves_for(points, index, lane.group == 'mask'), '仅贴上缓动')
        if changed:
            self.status.setText('已换上复制的缓动；这一帧的时间和数值没变。')
        return changed

    # ---- multi-key selection, clone, stretch (2026-12-04 motion tools)
    @staticmethod
    def selectable(lane):
        return bool(lane and (lane.mask or lane.group in ('motion', 'effect') and lane.field))

    def lane_for(self, token):
        return next((lane for lane in self.rows if lane.token == token), None)

    def selected_keys(self):
        """{lane token: sorted source ms} of the selection that still exists."""
        result = {}
        for lane in self.rows:
            if not self.selectable(lane):
                continue
            stamps = sorted(ms for ms, _, _ in lane.points if (lane.token, ms) in self.selection)
            if stamps:
                result[lane.token] = stamps
        return result

    def box_select(self, keys, additive=False):
        self.selection = (self.selection | keys) if additive else set(keys)
        count = len(self.selection)
        if count:
            lanes = len(self.selected_keys())
            self.status.setText(f'选中 {count} 个关键帧（{lanes} 行）：拖动其中一个可整体移动，拖动括号两端可等比缩放时间，'
                                '也可克隆、贴上缓动或删除。')
        self.select_lane()

    def apply_lanes(self, label, edits):
        """Write new points for several lanes as one undo step.

        ``edits``: ``[(lane token, points, partner values or None)]``. Each edit is applied to
        a working copy, so later lanes see earlier ones (position and scale share one dict).
        """
        track, clip = self.page._selected_video_clip()
        if clip is None or clip.id != self.clip_id or self.effects_ref is not clip.effects:
            return False
        project = self.page.project
        if video_track_locked(project, track):
            self.status.setText('轨道已锁定，请先解锁。')
            return False
        original = dict(clip.effects or {})
        working = copy.copy(clip)
        working.effects = dict(original)
        for token, points, partner in edits:
            lane = next((item for item in merge_axes(lanes_for(working)) if item.token == token), None)
            if lane is None:
                return False
            if lane.mask:
                from .video_keyframe_editor import edited_mask
                if not points:
                    self.status.setText('每个蒙版至少保留一个轮廓。要移除整个蒙版，请在蒙版工具中删除。')
                    return False
                old_times = {key.ms for key in lane.mask.keys}
                if lane.mask.range_locked and any(
                        not lane.mask.start_ms <= ms < lane.mask.end_ms and ms not in old_times
                        for ms, _, _ in points):
                    self.status.setText('轮廓超出锁定的蒙版区间，请先调整生效范围。')
                    return False
                updated = edited_mask(self.lane_for(token).mask, sorted(points), partner)
                working.effects[EFFECT_KEY] = [updated.to_dict() if item['id'] == lane.identity else item
                                               for item in working.effects[EFFECT_KEY]]
                continue
            command = edit_command(project, track, working, lane, points=points, label=label,
                                   partner_values=partner if lane.partner is not None else None)
            if command is None:
                if points and len({point[0] for point in points}) != len(points):
                    return False
                continue
            effects = dict(working.effects)
            if command.after:
                effects[command.name] = command.after
            else:
                effects.pop(command.name, None)
            working.effects = effects
        names = [name for name in (MOTION, FX, EFFECT_KEY) if working.effects.get(name) != original.get(name)]
        if not names:
            return False
        parts = [property_command(project, track.id, clip.id, name, original.get(name), working.effects.get(name), label)
                 for name in names]
        self.page.undo_stack.push(batch_command(parts, label))
        self.invalidate()
        if names != [MOTION]:
            self.page._sync_video_compositor(int(self.page.timeline.playhead_ms))
        return True

    def _partner_value(self, lane, ms):
        return sample(lane.partner.points, ms, lane.partner.base) if lane.partner is not None else None

    def retime(self, mapping, label):
        """Move selected keys: ``mapping(token, ms) -> new ms``. Refuses collisions and the clip edges."""
        picked = self.selected_keys()
        low, high = self.bounds
        edits, chosen = [], set()
        for token, stamps in picked.items():
            lane = self.lane_for(token)
            moved = {ms: int(round(mapping(token, ms))) for ms in stamps}
            if any(not low <= new < high for new in moved.values()):
                self.status.setText('移动后有关键帧超出片段范围，已取消。')
                return False
            points = [(moved.get(ms, ms), value, curve) for ms, value, curve in lane.points]
            if len({point[0] for point in points}) != len(points):
                self.status.setText('移动后会和别的关键帧落在同一时间，已取消。')
                return False
            partner = ({moved.get(ms, ms): self._partner_value(lane, ms) for ms, _, _ in lane.points}
                       if lane.partner is not None else None)
            edits.append((token, points, partner))
            chosen |= {(token, new) for new in moved.values()}
        if not edits or not self.apply_lanes(label, edits):
            return False
        self.selection = chosen
        self.select_lane()
        return True

    def shift_selection(self, delta):
        if not delta:
            return False
        return self.retime(lambda _token, ms: ms + delta, '移动多个关键帧')

    @staticmethod
    def stretched_ms(ms, side, first, last, edge):
        """Time of ``ms`` when the bracket ``first``–``last`` has its ``side`` end dragged to ``edge``."""
        if last <= first:
            return ms
        if side == 'right':
            anchor, end = first, max(first + 1, edge)
            return anchor + (ms - anchor) * (end - anchor) / (last - first)
        anchor, start = last, min(last - 1, edge)
        return anchor - (anchor - ms) * (anchor - start) / (last - first)

    def stretch_selection(self, side, first, last, edge):
        if edge == (first if side == 'left' else last):
            return False
        changed = self.retime(lambda _token, ms: self.stretched_ms(ms, side, first, last, edge), '缩放关键帧时间')
        if changed:
            span = abs(self.stretched_ms(last if side == 'right' else first, side, first, last, edge)
                       - (first if side == 'right' else last))
            self.status.setText(f'已把选中关键帧的时间等比缩放到 {span / max(1, last - first) * 100:.0f}%。')
        return changed

    def clone_sources(self):
        """{token: ms list} a clone copies: the selection, else every key of the selected row."""
        picked = self.selected_keys()
        if picked:
            return picked
        lane = self.lane
        if self.selectable(lane) and lane.points:
            low, high = self.bounds
            stamps = [ms for ms, _, _ in lane.points if low <= ms < high]
            return {lane.token: stamps} if stamps else {}
        return {}

    def clone_keys(self, reverse=False):
        """Copy the source keys to the playhead, keeping their spacing (reversed for 倒序克隆)."""
        sources = self.clone_sources()
        if not sources or self.playhead_stamp is None:
            return False
        first = min(ms for keys in sources.values() for ms in keys)
        last = max(ms for keys in sources.values() for ms in keys)
        at = self.playhead_stamp
        if at + (last - first) >= self.bounds[1]:
            self.status.setText('播放头之后放不下这段关键帧（会超出片段结尾），把播放头往前移一点再试。')
            return False
        edits, chosen = [], set()
        for token, stamps in sources.items():
            lane = self.lane_for(token)
            keyed = {ms: (value, curve) for ms, value, curve in lane.points}
            cloned = []
            for index, ms in enumerate(stamps):
                value, curve = keyed[ms]
                if reverse:
                    new = at + (last - ms)
                    # the new key leaves towards the copy of the key before it: that segment, reversed
                    curve = easing.reversed_curve(keyed[stamps[index - 1]][1]) if index > 0 else keyed[stamps[-1]][1]
                else:
                    new = at + (ms - first)
                cloned.append((new, value, curve, ms))
            targets = {new for new, *_ in cloned}
            points = [point for point in lane.points if point[0] not in targets]
            points += [(new, value, curve) for new, value, curve, _ in cloned]
            partner = None
            if lane.partner is not None:
                partner = {ms: self._partner_value(lane, ms) for ms, _, _ in lane.points if ms not in targets}
                partner.update({new: self._partner_value(lane, source) for new, _, _, source in cloned})
            edits.append((token, sorted(points, key=lambda point: point[0]), partner))
            chosen |= {(token, new) for new in targets}
        if not self.apply_lanes('倒序克隆关键帧' if reverse else '克隆关键帧', edits):
            self.status.setText('克隆没有改变任何关键帧（播放头就在原来的位置）。')
            return False
        self.selection = chosen
        count = len(chosen)
        self.status.setText(f'已{"倒序" if reverse else ""}克隆 {count} 个关键帧到播放头。')
        self.select_lane()
        return True

    def move(self, kind, old, new):
        token = self.lane.token if self.lane else None
        if kind == 'key' and (token, old) in self.selection and len(self.selection) == 1:
            return self.shift_selection(new - old)
        moved = super().move(kind, old, new)
        if moved and kind == 'key' and (token, old) in self.selection:
            self.selection = (self.selection - {(token, old)}) | {(token, new)}
        return moved

    # ---- 回弹 / 弹跳 (non-destructive physics of one property group)
    def modifier_group(self):
        lane = self.lane
        if lane and lane.group == 'motion' and lane.field:
            return keyframe_modifiers.GROUP_OF.get(lane.field.key)
        return None

    def _show_modifier(self):
        group = self.modifier_group()
        self.modifier.setVisible(group is not None)
        if group is None or self.modifier.dragging():
            return
        effects = self.effects_ref or {}
        record = keyframe_modifiers.modifiers_of(effects).get(group)
        curves = effects.get(MOTION) or {}
        keyed = any(len(curves.get(key) or ()) >= 2 for key in keyframe_modifiers.GROUPS[group])
        locked = bool(self.signature and self.signature[-1])
        title = {'position': '位置', 'scale': '缩放', 'rotation': '旋转', 'opacity': '不透明度'}[group]
        self.modifier.title.setText(f'物理 · {title}')
        kind = record['kind'] if record else ''
        if kind == 'wiggle':
            hint = '在原来的值附近晃动，关键帧本身不变；同一个种子，预览和导出抖法一样。'
        elif not keyed:
            hint = '至少要有两个关键帧，回弹 / 弹跳 / 循环才有作用；摆动不需要关键帧。'
        elif kind == 'loop':
            hint = '最后一个关键帧之后，关键帧按选的方式再播；关键帧本身不变，曲线图里的虚线就是结果。'
        elif record:
            weak = keyframe_modifiers.weak_arrivals(curves, group, sample)
            name = '回弹' if record['kind'] == 'elastic' else '弹跳'
            if weak:
                hint = (f'到达 {self._clock_text(weak[0])} 那一帧时几乎静止（缓出尾巴太长），{name}看不出来：'
                        '把那一帧的「入」影响度调小，或改成线性 / 缓入。')
            else:
                hint = f'{name}从动画停下的那一帧开始，关键帧本身不变；曲线图里的虚线就是结果。'
        else:
            hint = ''
        self.modifier.show_record(record, keyed and not locked, hint, group=group, keyless=not locked)

    def _clock_text(self, source_ms):
        _, clip = self.page._selected_video_clip()
        project_ms = source_to_project(clip, source_ms) if clip is not None else None
        return format_timeline_timecode(project_ms)[3:-1] if project_ms is not None else f'{source_ms} ms'

    def physics_series(self, lane, stamps):
        """[X series, Y series] with the group's physics, or None when the row has none."""
        group = self.modifier_group()
        effects = self.live.effects(self.effects_ref or {})      # a slider or handle being dragged counts
        record = keyframe_modifiers.modifiers_of(effects).get(group) if group else None
        if not record or lane is not self.lane:
            return None
        curves = effects.get(MOTION) or {}
        result = []
        for axis in (lane, lane.partner):
            key = axis.field.key if axis is not None else None
            if not key or not curves.get(key):
                result.append(None)
                continue
            series = []
            for ms in stamps:
                values = {key: sample(curves[key], ms, axis.base)}
                keyframe_modifiers.apply(values, curves, {group: record}, ms, sample, FIELD_BY_KEY)
                series.append(float(values[key]))
            result.append(series)
        return result

    def modifier_changed(self, record, live):
        if not live:
            self.live.stop()
            self._modifier_pending = None
            self._write_modifier(record, None)
            return
        self._modifier_pending = (record,)
        self.live.queue(lambda: self.modifier_property(record))
        self.curve.update()                 # the dashed line follows the slider

    def modifier_finished(self):
        pending, self._modifier_pending = self._modifier_pending, None
        self.write_previewed(lambda: pending is not None and self._write_modifier(pending[0], None))
        self.select_lane()

    def _modifier_edit(self, record):
        """(track, clip, value now, value with ``record``) of the row's physics, or None."""
        group = self.modifier_group()
        track, clip = self.page._selected_video_clip()
        if group is None or clip is None or clip.id != self.clip_id:
            return None
        if video_track_locked(self.page.project, track):
            return None
        before = (clip.effects or {}).get(MODIFIERS)
        after = dict(before) if isinstance(before, dict) else {}
        if record:
            after[group] = dict(record)
        else:
            after.pop(group, None)
        return track, clip, before, after or None

    def modifier_property(self, record):
        edit = self._modifier_edit(record)
        return {MODIFIERS: edit[3]} if edit else {}

    def _write_modifier(self, record, merge):
        edit = self._modifier_edit(record)
        if edit is None:
            return False
        track, clip, before, after = edit
        if after == before:
            return False
        old = keyframe_modifiers.clean((before or {}).get(self.modifier_group()) if isinstance(before, dict) else None)
        label = (f"调整{MODIFIER_NAMES[record['kind']]}" if record else
                 f"关闭{MODIFIER_NAMES.get((old or {}).get('kind'), '物理效果')}")
        self.page.undo_stack.push(property_command(self.page.project, track.id, clip.id, MODIFIERS, before, after,
                                                   label, merge=merge))
        self.invalidate()
        self.page._sync_video_compositor(int(self.page.timeline.playhead_ms))
        return True

    def copy_key(self):
        picked = self.selected_keys()
        lane = self.lane
        if not picked and lane and any(ms == self.ms for ms, _, _ in lane.points):
            picked = {lane.token: [self.ms]}
        if not picked:
            return False
        first = min(stamps[0] for stamps in picked.values())
        rows = []
        for token, stamps in picked.items():
            lane = self.lane_for(token)
            selected = set(stamps)
            extras = {key.ms: key for key in lane.mask.keys} if lane.mask else {}
            rows.append((token, lane.title, [(ms-first, value, curve,
                                             extras.get(ms) if lane.mask else self._partner_value(lane, ms))
                                            for ms, value, curve in lane.points if ms in selected]))
        self.clipboard = rows
        self.status.setText(f'已复制 {sum(map(len, picked.values()))} 个关键帧，粘贴时从播放头开始。')
        self.select_lane()
        return True

    def paste_targets(self, current):
        # Across clips, IDs differ. A single row follows the chosen compatible
        # destination. Never silently collapse multiple masks onto one.
        targets = []
        for token, title, _ in self.clipboard:
            matches = [row for row in self.rows if row.token[::2] == token[::2]
                       and (row.mask or row.title == title)]
            if len(self.clipboard) == 1 and current in matches:
                target = current
            else:
                target = next((row for row in matches if row.token == token), None)
                if target is None and len(matches) == 1:
                    target = matches[0]
            if target is None or target.token in targets:
                return []
            targets.append(target.token)
        return targets

    def paste_fits(self, lane):
        return bool(self.paste_targets(lane))

    def paste_key(self):
        if not self.clipboard or self.playhead_stamp is None:
            return False
        targets = self.paste_targets(self.lane)
        if not targets:
            self.status.setText('请选中相同的效果属性或目标蒙版轮廓。')
            return False
        edits, chosen = [], set()
        for token, (_, _, rows) in zip(targets, self.clipboard):
            lane = self.lane_for(token)
            points = {ms: (ms, value, curve) for ms, value, curve in lane.points}
            extra = {}
            for offset, value, curve, other in rows:
                ms = self.playhead_stamp + offset
                if not self.bounds[0] <= ms < self.bounds[1]:
                    self.status.setText('粘贴后超出片段，请把播放头往前移。')
                    return False
                chosen.add((token, ms))
                points[ms] = (ms, value, curve)
                extra[ms] = other
            edits.append((token, sorted(points.values()), extra))
        if not self.apply_lanes('粘贴关键帧', edits):
            return False
        self.selection = chosen
        self.select_lane()
        return True

    def delete_key(self):
        picked = self.selected_keys()
        if picked:
            edits = []
            for token, stamps in picked.items():
                removed = set(stamps)
                edits.append((token, [pt for pt in self.lane_for(token).points if pt[0] not in removed], None))
            if self.apply_lanes('删除关键帧', edits):
                self.status.setText(f'已删除 {sum(len(k) for k in picked.values())} 个关键帧。')
                self.selection = set()
                self.select_lane()
            return
        lane = self.lane
        if lane and any(point[0] == self.ms for point in lane.points):
            self.toggle()

    def edit_time(self):
        track, clip = self.page._selected_video_clip()
        project_ms = parse_timeline_timecode(self.time_edit.text())
        if clip is None or project_ms is None:
            self.select_lane()
            return
        target = project_to_source(clip, project_ms)
        if target is None:
            self.status.setText('这个时间不在所选片段内。')
            return
        self.ms = self.filled_ms
        lane = self.lane
        if lane and self.ms is not None and any(point[0] == self.ms for point in lane.points):
            if self.move('key', self.ms, target):
                self.seek(target)
            return
        self.seek(target)

    def edit_pip(self):
        from ..timeline.pip_keyframes import edit_keyframes
        return edit_keyframes(self.page)
