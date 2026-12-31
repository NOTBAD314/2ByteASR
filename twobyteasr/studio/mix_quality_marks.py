"""Shared risk list and clickable marks in the existing audio ruler."""
from __future__ import annotations

from bisect import bisect_left, bisect_right

from PySide6.QtCore import QAbstractListModel, QEvent, QModelIndex, QRect, QSize, Qt
from PySide6.QtGui import QColor, QPainter, QRegion
from PySide6.QtWidgets import QStyledItemDelegate

from PySide6.QtWidgets import QWidget

from ..i18n import ui_literal
from .live_audio_meter import TimelinePeaks
from .vocal_split_lanes import clock, theme


class Risks(QAbstractListModel):
    def __init__(self, parent):
        super().__init__(parent)
        self.rows = ()
        self.starts = ()
        self.labels = {}

    def replace(self, report=None):
        self.beginResetModel()
        self.rows = report.risks if report else ()
        self.starts = tuple(r.start for r in self.rows)
        self.labels = report.measured.snapshot.labels if report else {}
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def lanes(self, risk):
        return '、'.join(f'{k} · {self.labels[k]}' if self.labels[k] != k else k for k in risk.lanes)

    @staticmethod
    def title(risk):
        if risk.kind in ('speaker_low', 'speaker_high'):
            person, label = risk.title.rsplit(' ', 1)
            return person + ' ' + ui_literal(label)
        return ui_literal(risk.title)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or not 0 <= index.row() < len(self.rows):
            return None
        risk = self.rows[index.row()]
        if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.AccessibleTextRole):
            return f'{clock(risk.start)}  {self.title(risk)}  {self.lanes(risk)}'
        if role == Qt.ItemDataRole.ToolTipRole:
            return f'{clock(risk.start)} – {clock(risk.end)}  {self.lanes(risk)}\n' + ui_literal(f'{risk.reason}\n{risk.advice}')


class RiskRow(QStyledItemDelegate):
    def sizeHint(self, option, index):
        return QSize(240, max(34, option.fontMetrics.height() + 14))

    def paint(self, painter, option, index):
        from PySide6.QtWidgets import QStyle
        t = theme()
        risk = index.model().rows[index.row()]
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        area = option.rect.adjusted(3, 2, -3, -2)
        painter.setPen(Qt.PenStyle.NoPen)
        if option.state & (QStyle.StateFlag.State_Selected | QStyle.StateFlag.State_MouseOver):
            painter.setBrush(QColor(t.accent_soft if option.state & QStyle.StateFlag.State_Selected else t.panel))
            painter.drawRoundedRect(area, 7, 7)
        color = QColor(t.danger if risk.urgent else t.warning)
        painter.setBrush(color)
        painter.drawRoundedRect(QRect(area.left()+8, area.top()+6, 4, area.height()-12), 2, 2)
        align = Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft
        middle = Qt.TextElideMode.ElideRight
        fm = option.fontMetrics
        width = fm.horizontalAdvance('00:00:00.000') + 7
        painter.setPen(QColor(t.text_secondary))
        painter.drawText(area.adjusted(21, 0, 0, 0), align, clock(risk.start))
        name = area.adjusted(21+width, 0, -10, 0)
        tag = ' · '.join(risk.lanes)
        # Fractional DPI may round a tight font advance down by one pixel.
        # Never elide a short lane id when there is room for its full text.
        width_needed = fm.horizontalAdvance(tag) + 6
        room = min(width_needed, max(48, name.width()//2))
        shown = tag if width_needed <= room else fm.elidedText(tag, middle, room)
        painter.drawText(name, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, shown)
        painter.setPen(QColor(t.text))
        painter.drawText(name, align, fm.elidedText(index.model().title(risk), middle, max(0, name.width()-room-10)))
        painter.restore()


class RiskMarks(TimelinePeaks):
    """Keep the existing 7-pixel peak row intact. Only marker pixels take clicks."""
    def __init__(self, timeline, model, seek):
        self.active = -1
        self._marks = {}
        super().__init__(timeline, model, seek)
        model.destroyed.connect(self.deleteLater)
        self.setObjectName('mixQualityMarks')
        self.setToolTip('混音检查 · 点击跳到问题位置，再点可查看同一处的其他提示')

    def sync(self):
        view = self.timeline
        self.setGeometry(view.TRACK_HEADER_WIDTH, max(0, view.RULER_HEIGHT-15),
                         max(1, view.width()-view.TRACK_HEADER_WIDTH), 7)
        self._place()
        self.raise_()

    def eventFilter(self, owner, event):
        if event.type() == QEvent.Type.Resize:
            self.sync()
        elif event.type() == QEvent.Type.Paint and self.model.rowCount():
            viewport = (owner.visible_start_ms, owner.visible_duration_ms, owner.width())
            if getattr(self, '_viewport', None) != viewport:
                self._place()
        return False

    def _place(self):
        view = self.timeline
        start = view.visible_start_ms
        self._viewport = (start, view.visible_duration_ms, view.width())
        starts = self.model.starts
        marks = {}
        a = bisect_left(starts, start)
        b = bisect_right(starts, start + max(1, view.visible_duration_ms))
        while a < b:
            x = round(view._time_to_x(starts[a]))-self.x()
            stop = max(a+1, bisect_left(starts, view._x_to_time(int(x+self.x()+4)), a+1, b))
            marks[x] = (a, stop)
            a = stop
        self._marks = marks
        region = QRegion()
        for x in marks:
            region |= QRegion(x-4, 0, 9, 7)
        self.setMask(region)
        self.setVisible(bool(marks))
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        t = theme()
        for x, (first, stop) in self._marks.items():
            active = first <= self.active < stop
            color = t.danger if self.model.rows[first].urgent else t.warning
            painter.fillRect(x-3, 0, 7, 7, QColor(t.accent if active else color))
            if active:
                painter.fillRect(x-1, 1, 3, 5, QColor(t.text_on_accent))
        painter.end()

    def mousePressEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton or not self._marks:
            event.ignore()
            return
        key = min(self._marks, key=lambda x: abs(event.position().x()-x))
        first, stop = self._marks[key]
        self.seek(self.active+1 if first <= self.active < stop-1 else first)

    def dispose(self):
        self.timeline.removeEventFilter(self)
        self.hide()
        self.deleteLater()


class BalanceOverview(QWidget):
    """Compact level comparison. Cache one plot per width, never rescan while listening."""
    def __init__(self):
        super().__init__()
        self.report = None
        self.cursor = None
        self.region = None
        self.paths = {}
        self.setFixedHeight(59)
        self.hide()
        self.setAccessibleName('原声中的人声和背景音量')
        self.setToolTip('两条线使用相同的音量刻度。人声低于背景的部分建议复听。底色标出将要调整的时段。')

    def show_report(self, report):
        self.paths.clear()
        self.report = report
        self.cursor = self.region = None
        self.setVisible(report is not None)
        self.update()

    def _lines(self, width):
        import numpy as np
        from PySide6.QtGui import QPainterPath
        from .mix_quality import BACKGROUND, db
        width = max(2, width)
        if width in self.paths:
            return self.paths[width]
        roles = set(self.report.roles.values())
        sources = []
        if roles & BACKGROUND:
            sources.append(('背景', self.report.background, 'warning'))
        if 'voice' in roles:
            sources.append(('人声', self.report.voice, 'accent'))
        if not sources:
            sources.append(('混音', self.report.measured.mix.power, 'accent'))
        lines = []
        for name, power, color in sources:
            bins = min(width, len(power))
            cuts = np.linspace(0, len(power), bins+1, dtype=int)
            values = np.add.reduceat(power, cuts[:-1], dtype=np.float64)/np.diff(cuts)
            ys = np.clip(-db(values)/54., 0., 1.)*(self.height()-14)+7
            path = QPainterPath()
            path.moveTo(0, float(ys[0]))
            for i, y in enumerate(ys):
                path.lineTo(i*width/max(1, bins-1), float(y))
            if bins == 1:
                path.lineTo(width, float(ys[0]))
            lines.append((name, path, color))
        self.paths = {width: lines}
        return lines

    def paintEvent(self, event):
        if self.report is None:
            return
        from PySide6.QtGui import QPen
        t = theme()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        width = max(2, self.width()-64)
        duration = self.report.measured.snapshot.duration
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(t.input_surface))
        painter.drawRoundedRect(self.rect(), 7, 7)
        if self.region:
            lo, hi = self.region
            fill = QColor(t.accent)
            fill.setAlpha(26)
            left = round(lo*width/duration)
            painter.fillRect(57+left, 3, max(1, round(hi*width/duration)-left), self.height()-6, fill)
        lines = self._lines(width)
        for i, (name, path, tone) in enumerate(reversed(lines)):
            color = QColor(getattr(t, tone))
            y = self.height()//2 if len(lines)==1 else 19+i*21
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(color)
            painter.drawRoundedRect(QRect(9, y-3, 7, 7), 3, 3)
            painter.setPen(QColor(t.text_secondary))
            painter.drawText(QRect(21, y-10, 36, 20), Qt.AlignmentFlag.AlignVCenter, ui_literal(name))
        painter.translate(57, 0)
        for _, path, tone in lines:
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(getattr(t, tone)), 1.5))
            painter.drawPath(path)
        if self.cursor is not None:
            painter.setPen(QPen(QColor(t.text), 1.4))
            x = round(self.cursor*width/duration)
            painter.drawLine(x, 3, x, self.height()-3)
        painter.end()
