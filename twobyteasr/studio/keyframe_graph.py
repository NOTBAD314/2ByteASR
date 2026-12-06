"""Value / speed graph of the 关键帧 section (2026-12-04 keyframe motion tools).

- 数值: the selected property over the clip. The key under the playhead (or the segment
  the playhead is in) shows its bezier handles: drag them to reshape the curve — up and
  down past the key values for overshoot / anticipation (y is kept within -2..3), Shift drags
  horizontally only, a double-click puts that side back to linear.
  Of an X / Y pair (位置) the handles hang from the axis that moves more in that segment
  (|ΔX| >= |ΔY| → X, else Y), so a mostly vertical move is not edited on a flat X line.
- 速度: how fast the value changes (px/s for 位置, °/s for 旋转, %/s for 缩放 / 不透明度).
  Its handles are the influence of each side: drag one left or right to change how long
  the ease lasts. The reach is the segment's bezier x1 (出) / x2 (入); y1 / y2 are kept.
- 回弹 / 弹跳 results are drawn dashed; the view then pads about 20 % above and below, as it
  does when a handle or the curve leaves the key range, so nothing is cut off.
- The header button switches the graph between 104 px and 232 px.

While a handle is dragged the graph redraws at once from a local copy and the video preview
follows within a frame (``keyframe_live_preview``); the project gets one write on release.
"""
from __future__ import annotations

import math
from bisect import bisect_right

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget

from ..timeline import easing
from .video_keyframe_editor import sample

COMPACT, EXPANDED = 104, 232
HANDLE_RADIUS, HIT_RADIUS = 4.5, 8.
TIP = ('拖动曲线上的手柄改变缓动：可以拉到上下范围之外做过冲 / 蓄力；按住 Shift 只水平拖；'
       '双击手柄恢复线性；点其他地方跳到该时间')
SPEED_TIP = ('左右拖动手柄改变这一侧的影响度：拉得越远，这一侧的缓动持续越久；'
             '双击手柄恢复线性；点其他地方跳到该时间')
SPEED_REACH = .05           # the least reach of a speed handle, so the speed at its key stays finite


def _theme():
    from ..design.studio_theme import _active_theme
    return _active_theme(None)


def speed_at(points, ms):
    """Units per second of keyed ``points`` at ``ms`` (exact slope of the eased segment)."""
    if not points:
        return 0.
    index = bisect_right(points, ms, key=lambda point: point[0])
    if not index or index == len(points):
        return 0.
    (t0, v0, curve), (t1, v1, _) = points[index - 1][:3], points[index][:3]
    if t1 <= t0:
        return 0.
    return easing.slope((ms - t0) / (t1 - t0), curve) * (float(v1) - float(v0)) / ((t1 - t0) / 1000.)


def speed_unit(lane, canvas):
    """(factor per axis, suffix) for the speed graph of ``lane``."""
    key = lane.field.key if lane.field else ''
    if lane.group != 'motion':
        return (1., 1.), '/s'
    if key in ('position_x', 'position_y'):
        return (float(canvas[0]), float(canvas[1])), ' px/s'
    if key == 'rotation':
        return (1., 1.), ' °/s'
    return (100., 100.), ' %/s'


class CurvePlot(QWidget):
    """Value curve of the selected property across the clip, with bezier handles."""

    def __init__(self, editor):
        super().__init__()
        self.editor = editor
        self.mode = 'value'
        self.expanded = False
        self.drag = None            # dict while a handle is dragged
        self.pending = None         # {segment start ms: curve} not yet written
        self.view = None            # (low ms, high ms, top value, bottom value) of the last paint
        self.handle_spots = []      # [(segment start ms, side, handle QPointF)]
        self.peak_text = ''
        self.setFixedHeight(COMPACT)
        self.setMouseTracking(True)
        self.setAccessibleName('数值曲线')
        self.setToolTip(TIP)

    # ---- state
    def set_expanded(self, expanded):
        self.expanded = bool(expanded)
        self.setFixedHeight(EXPANDED if self.expanded else COMPACT)
        self.update()

    def set_mode(self, mode):
        self.mode = 'speed' if mode == 'speed' else 'value'
        self.setAccessibleName('速度曲线' if self.mode == 'speed' else '数值曲线')
        self.setToolTip(SPEED_TIP if self.mode == 'speed' else TIP)
        self.update()

    def numeric_lane(self):
        lane = self.editor.lane
        if lane and lane.field and lane.field.control not in ('color', 'text'):
            return lane
        return None

    def editable(self, lane):
        locked = bool(self.editor.signature and self.editor.signature[-1])
        return bool(lane is not None and lane.group in ('motion', 'effect') and lane.field.interpolation != 'hold'
                    and not locked)

    def shown_points(self, axis):
        """``axis.points`` with a handle drag that is not written yet."""
        if not self.pending:
            return list(axis.points)
        return [(ms, value, self.pending.get(ms, curve)) for ms, value, curve in axis.points]

    def handle_segments(self, points):
        """[(segment index, side)]: the current key's two sides, else the playhead's segment."""
        stamp = self.editor.ms
        if stamp is None or len(points) < 2:
            return []
        exact = next((index for index, point in enumerate(points) if point[0] == stamp), None)
        if exact is not None:
            wanted = ([(exact, 'out')] if exact < len(points) - 1 else []) + ([(exact - 1, 'in')] if exact else [])
        else:
            index = bisect_right(points, stamp, key=lambda point: point[0]) - 1
            wanted = [(index, 'out'), (index, 'in')] if 0 <= index < len(points) - 1 else []
        return [(index, side) for index, side in wanted if easing.handles(points[index][2]) is not None]

    @staticmethod
    def handle_value(points, index, side):
        """(ms, value) of a handle and (ms, value) of the key it hangs from."""
        (t0, v0, curve), (t1, v1, _) = points[index][:3], points[index + 1][:3]
        x1, y1, x2, y2 = easing.handles(curve)
        v0, v1 = float(v0), float(v1)
        if side == 'out':
            return (t0 + x1 * (t1 - t0), v0 + y1 * (v1 - v0)), (t0, v0)
        return (t0 + x2 * (t1 - t0), v0 + y2 * (v1 - v0)), (t1, v1)

    def handle_axis(self, lane, index):
        """The row a segment's value handles hang from: of an X / Y pair, the axis that moves more."""
        other = lane.partner
        if other is None:
            return lane
        own, their = lane.points, other.points
        if (len(own) != len(their) or index + 1 >= len(own) or own[index][0] != their[index][0]
                or own[index + 1][0] != their[index + 1][0]):
            return lane
        factors = speed_unit(lane, self.editor.canvas_size())[0]
        along_x = abs(float(own[index + 1][1]) - float(own[index][1])) * factors[0]
        along_y = abs(float(their[index + 1][1]) - float(their[index][1])) * factors[1]
        return lane if along_x >= along_y else other

    def speed_level(self, lane, index, fraction):
        """What the speed graph shows at one end (``fraction`` 0 or 1) of segment ``index``."""
        factors = speed_unit(lane, self.editor.canvas_size())[0]
        speeds = []
        for axis in [lane] + ([lane.partner] if lane.partner is not None else []):
            points = self.shown_points(axis)
            if index + 1 >= len(points):
                speeds.append(0.)
                continue
            (t0, v0, curve), (t1, v1, _) = points[index][:3], points[index + 1][:3]
            speeds.append(easing.slope(fraction, curve) * (float(v1) - float(v0)) / ((t1 - t0) / 1000.)
                          if t1 > t0 else 0.)
        if lane.field.key == 'position_x' and len(speeds) == 2:
            return math.hypot(speeds[0] * factors[0], speeds[1] * factors[1])
        return speeds[0] * factors[0]

    def speed_handle(self, lane, index, side):
        """(ms, speed) of a speed-graph handle and of its key: level with the key, its reach away."""
        points = self.shown_points(lane)
        (t0, _v0, curve), (t1, _v1, _) = points[index][:3], points[index + 1][:3]
        x1, _y1, x2, _y2 = easing.handles(curve)
        level = self.speed_level(lane, index, 0. if side == 'out' else 1.)
        if side == 'out':
            return (t0 + x1 * (t1 - t0), level), (t0, level)
        return (t0 + x2 * (t1 - t0), level), (t1, level)

    # ---- geometry
    def _x(self, ms):
        low, high = self.view[:2] if self.view else self.editor.bounds
        return 8 + (self.width() - 16) * min(1., max(0., (ms - low) / max(1, high - low)))

    def _y(self, value):
        _, _, top, bottom = self.view
        return 10 + (self.height() - 20) * (top - value) / (top - bottom)

    def _ms_at(self, x):
        low, high = self.view[:2]
        return low + (high - low) * (x - 8) / max(1., self.width() - 16)

    def _value_at(self, y):
        _, _, top, bottom = self.view
        return top - (y - 10) / max(1., self.height() - 20) * (top - bottom)

    # ---- painting
    def _series(self, lane, stamps):
        """(solid series list, dashed series list, colors, key dots) for the current mode."""
        theme = _theme()
        editor = self.editor
        hold = lane.field.interpolation == 'hold'
        axes = [lane] + ([lane.partner] if lane.partner is not None else [])
        points = {id(axis): self.shown_points(axis) for axis in axes}
        physics = editor.physics_series(lane, stamps) or [None, None]
        colors = [QColor(theme.warning), QColor(theme.info or theme.accent)]
        if self.mode == 'value':
            solid = [[float(sample(points[id(axis)], ms, axis.base, hold=hold)) for ms in stamps] for axis in axes]
            if len(solid) == 2 and solid[0] == solid[1]:
                solid, axes = solid[:1], axes[:1]
            dashed = [physics[index] if index < len(solid) else None for index in range(2)]
            dots = [[(ms, float(value)) for ms, value, _ in points[id(axis)]] for axis in axes]
            return solid, dashed, colors, dots, axes
        factors, suffix = speed_unit(lane, editor.canvas_size())
        raw = [[speed_at(points[id(axis)], ms) for ms in stamps] for axis in axes]

        def numeric(series):
            if not series:
                return None
            result = []
            for index in range(len(series)):
                a, b = max(0, index - 1), min(len(series) - 1, index + 1)
                span = (stamps[b] - stamps[a]) / 1000.
                result.append((series[b] - series[a]) / span if span > 0 else 0.)
            return result
        wobble = [numeric(series) for series in physics]
        if lane.field.key == 'position_x' and lane.partner is not None:
            # 位置 is one motion: its speed is the length of the X / Y velocity, in canvas pixels.
            solid = [[math.hypot(x * factors[0], y * factors[1]) for x, y in zip(*raw)]]
            dashed = [[math.hypot(x * factors[0], y * factors[1]) for x, y in zip(*wobble)]
                      if wobble[0] and wobble[1] else None, None]
        else:
            solid = [[value * factors[index] for value in series] for index, series in enumerate(raw)]
            if len(solid) == 2 and solid[0] == solid[1]:
                solid = solid[:1]
            dashed = [[value * factors[index] for value in series] if series and index < len(solid) else None
                      for index, series in enumerate(wobble)]
        peak = max((abs(value) for series in solid for value in series), default=0.)
        self.peak_text = f'最快 {peak:.0f}{suffix}' if peak >= 10 else f'最快 {peak:.2f}{suffix}'
        return solid, dashed, colors, [], axes[:len(solid)]

    def paintEvent(self, event):
        editor, theme = self.editor, _theme()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        rect = QRectF(self.rect()).adjusted(.5, .5, -.5, -.5)
        painter.setPen(QPen(QColor(theme.border), 1))
        painter.setBrush(QColor(theme.input_surface))
        painter.drawRoundedRect(rect, 8, 8)
        lane = self.numeric_lane()
        self.handle_spots = []
        if lane is None:
            painter.setPen(QColor(theme.text_muted))
            painter.drawText(rect, Qt.AlignCenter, '选中一个数值属性查看曲线' if editor.rows else '选中视频片段后显示')
            painter.end()
            self.view = None
            return
        low, high = editor.bounds
        steps = max(2, int(self.width() - 16))
        stamps = [low + (high - 1 - low) * i / (steps - 1) for i in range(steps)]
        solid, dashed, colors, dots, axes = self._series(lane, stamps)
        points = self.shown_points(lane)
        handles = []
        if self.editable(lane):
            for index, side in self.handle_segments(points):
                if self.mode == 'speed':
                    handles.append((points[index][0], side, *self.speed_handle(lane, index, side)))
                else:
                    axis = self.handle_axis(lane, index)
                    handles.append((points[index][0], side,
                                    *self.handle_value(self.shown_points(axis), index, side)))
        if self.drag and self.view:
            top, bottom = self.view[2:]        # the view holds still under a dragged handle
        else:
            keyed = [value for series in dots for _, value in series] or [value for series in solid for value in series]
            everything = [value for series in solid for value in series]
            everything += [value for series in dashed if series for value in series]
            if self.mode == 'speed':
                everything.append(0.)
            else:
                everything += [handle[1] for _, _, handle, _ in handles]
            top, bottom = max(everything), min(everything)
            overshoot = any(series for series in dashed) or top > max(keyed) + 1e-9 or bottom < min(keyed) - 1e-9
            if top - bottom < 1e-9:
                top, bottom = top + .5, bottom - .5
            pad = (top - bottom) * (.2 if overshoot else .12)
            top, bottom = top + pad, bottom - pad
        self.view = (low, high, top, bottom)

        painter.setPen(QPen(QColor(theme.border), 1, Qt.DashLine))
        for fraction in (.25, .5, .75):
            level = 10 + (self.height() - 20) * fraction
            painter.drawLine(QPointF(8, level), QPointF(self.width() - 8, level))
        if self.mode == 'speed' and top > 0 > bottom:
            painter.setPen(QPen(QColor(theme.text_muted), 1))
            painter.drawLine(QPointF(8, self._y(0.)), QPointF(self.width() - 8, self._y(0.)))
        accent = QColor(theme.accent)

        def line(series, pen):
            path = QPainterPath(QPointF(self._x(stamps[0]), self._y(series[0])))
            for ms, value in zip(stamps[1:], series[1:]):
                path.lineTo(self._x(ms), self._y(value))
            painter.setPen(pen)
            painter.setBrush(Qt.NoBrush)
            painter.drawPath(path)
        for index in reversed(range(2)):
            if dashed[index]:
                color = QColor(colors[index])
                color.setAlpha(190)
                line(dashed[index], QPen(color, 1.6, Qt.DashLine))
        for index in reversed(range(len(solid))):
            line(solid[index], QPen(colors[index], 2))
        for index in reversed(range(len(dots))):
            for ms, value in dots[index]:
                if low <= ms < high:
                    painter.setPen(QPen(QColor(theme.surface), 1.5))
                    painter.setBrush(accent if ms == editor.ms else colors[index])
                    painter.drawEllipse(QPointF(self._x(ms), self._y(value)), 4.5, 4.5)
        for segment, side, (hms, hvalue), (kms, kvalue) in handles:
            if self.mode == 'speed':        # a vertical start (influence 0) has no finite speed: stay in view
                hvalue = kvalue = min(top, max(bottom, hvalue))
            spot = QPointF(self._x(hms), self._y(hvalue))
            painter.setPen(QPen(QColor(theme.text_secondary), 1))
            painter.drawLine(QPointF(self._x(kms), self._y(kvalue)), spot)
            active = bool(self.drag and self.drag['segment'] == segment and self.drag['side'] == side)
            painter.setPen(QPen(accent, 1.8))
            painter.setBrush(accent if active else QColor(theme.surface))
            painter.drawEllipse(spot, HANDLE_RADIUS, HANDLE_RADIUS)
            self.handle_spots.append((segment, side, spot))
        legend = []
        if self.mode == 'speed':
            legend.append(self.peak_text)
        elif len(axes) == 2:
            legend.append('黄 X · 蓝 Y')
        if any(series for series in dashed):
            legend.append('虚线 = 物理')
        if legend:
            painter.setPen(QColor(theme.text_muted))
            painter.drawText(QRectF(12, 6, self.width() - 24, 16), Qt.AlignRight | Qt.AlignVCenter, ' · '.join(legend))
        if editor.ms is not None:
            painter.setPen(QPen(accent, 1.5))
            painter.drawLine(QPointF(self._x(editor.ms), 6), QPointF(self._x(editor.ms), self.height() - 6))
        painter.end()

    # ---- mouse
    def handle_at(self, point):
        hits = [(math.hypot(spot.x() - point.x(), spot.y() - point.y()), segment, side)
                for segment, side, spot in self.handle_spots]
        hits = [hit for hit in hits if hit[0] <= HIT_RADIUS]
        return min(hits)[1:] if hits else None

    def mousePressEvent(self, event):
        if event.button() != Qt.LeftButton or not self.editor.rows:
            return
        hit = self.handle_at(event.position()) if self.view else None
        lane = self.numeric_lane()
        if hit is not None and self.editable(lane):
            segment, side = hit
            points = self.shown_points(lane)
            curve = next(point[2] for point in points if point[0] == segment)
            self.drag = {'segment': segment, 'side': side, 'start': easing.handles(curve), 'moved': False,
                         'token': lane.token}
            self.update()
            return
        low, high = self.editor.bounds
        fraction = (event.position().x() - 8) / max(1, self.width() - 16)
        self.editor.seek(low + round((high - low) * min(1., max(0., fraction))))

    def mouseMoveEvent(self, event):
        drag = self.drag
        if drag is None:
            near = self.handle_at(event.position()) if self.view else None
            grab = Qt.SizeHorCursor if self.mode == 'speed' else Qt.SizeAllCursor
            self.setCursor(grab if near else Qt.ArrowCursor)
            return
        lane = self.numeric_lane()
        if lane is None or lane.token != drag['token'] or self.view is None:
            return
        index = next((i for i, point in enumerate(lane.points) if point[0] == drag['segment']), None)
        if index is None or index >= len(lane.points) - 1:
            return
        points = list(self.handle_axis(lane, index).points)      # the axis the handle is drawn on
        (t0, v0, curve), (t1, v1, _) = points[index][:3], points[index + 1][:3]
        x = (self._ms_at(event.position().x()) - t0) / max(1e-9, t1 - t0)
        span = float(v1) - float(v0)
        start = drag['start']
        side = drag['side']
        old_y = start[1] if side == 'out' else start[3]
        if self.mode == 'speed':
            # Influence only: the handle's reach is the bezier x1 (出) / x2 (入); its height is kept.
            x = max(SPEED_REACH, x) if side == 'out' else min(1 - SPEED_REACH, x)
            y = old_y
        elif event.modifiers() & Qt.ShiftModifier or abs(span) < 1e-12:
            y = old_y                                          # Shift: horizontal only
        else:
            y = (self._value_at(event.position().y()) - float(v0)) / span
        y = min(easing.Y_LIMIT[1], max(easing.Y_LIMIT[0], y))
        x = min(1., max(0., x))
        shaped = easing.with_out_handle(curve, x, y) if side == 'out' else easing.with_in_handle(curve, x, y)
        drag['moved'] = True
        pending = self.pending = {drag['segment']: shaped}
        self.update()
        self.editor._show_influence(True, pending)        # the 出 / 入 percentages follow the handle
        # The picture follows within a frame; the project is written once, on release.
        self.editor.live.queue(lambda: self.editor.curve_property(pending))

    def mouseReleaseEvent(self, event):
        if event.button() != Qt.LeftButton or self.drag is None:
            return
        pending = dict(self.pending or {}) if self.drag['moved'] else {}
        self.drag = None
        self.pending = None
        self.editor.write_previewed(lambda: bool(pending) and self.editor.set_curves(pending, '拖动曲线手柄'))
        self.editor.select_lane()
        self.update()

    def mouseDoubleClickEvent(self, event):
        hit = self.handle_at(event.position()) if self.view else None
        lane = self.numeric_lane()
        if hit is None or not self.editable(lane):
            return
        segment, side = hit
        curve = next(point[2] for point in lane.points if point[0] == segment)
        third = 1 / 3
        reset = (easing.with_out_handle(curve, third, third) if side == 'out'
                 else easing.with_in_handle(curve, 2 * third, 2 * third))
        self.drag = None
        self.pending = None
        if self.editor.set_curves({segment: reset}, '手柄恢复线性'):
            self.editor.status.setText('这一侧的手柄已恢复线性。')
        self.update()
