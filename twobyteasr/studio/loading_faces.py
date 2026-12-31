"""Painted parts of the two loading faces (2026-11-02 redesign).

Opening a project shows the poster face: the project's cover with a
playback-style progress bar (the bunny's face is the knob) and a subtitle-
style line, beside the real stages. Entering the project library shows the
library face: the bunny, the build stages and a fan of recent projects; a
picked card opens as soon as the workbench is ready.

Progress only advances with completed stages; the current stage is shown by
motion (hopping dots), never by an invented percentage.
"""
from __future__ import annotations

import math
import time

from PySide6.QtCore import QPointF, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (QColor, QFont, QFontMetricsF, QImage, QLinearGradient, QPainter,
                           QPainterPath, QPen, QPixmap, QTransform)
from PySide6.QtWidgets import QWidget
from ..design.typography import weighted_font

STAGE_ICONS = {
    '创建工作台界面': 'fa5s.th-large', '读取工程': 'fa5s.folder-open', '建立时间轴': 'fa5s.stream',
    '准备播放器': 'fa5s.play', '准备音频': 'fa5s.volume-up', '准备字幕': 'fa5s.closed-captioning',
    '首屏绘制': 'fa5s.magic',
    '搭工作台框架': 'fa5s.th-large', '装工具面板': 'fa5s.toolbox', '铺时间轴': 'fa5s.stream',
    '摆工程库': 'fa5s.book-open', '读取工程列表': 'fa5s.th',
}
STAGE_DETAILS = {
    '创建工作台界面': '第一次进入时建立界面', '读取工程': '工程文件与素材清单', '建立时间轴': '字幕与说话人轨',
    '准备播放器': '启动播放器', '准备音频': '连接音频输出', '准备字幕': '字体与样式', '首屏绘制': '画出第一屏',
    '搭工作台框架': '工具栏、字幕列表、视频区', '装工具面板': 'AI、样式、动效、剪辑、素材',
    '铺时间轴': '时间轴工具栏与轨道', '摆工程库': '工程库布局与导航', '读取工程列表': '名称、封面、字幕条数',
}
# Loading status is tied to the real stage; no rotating decorative phrases.
STAGE_LINES = {
    '创建工作台界面': '正在准备工作台', '读取工程': '正在读取工程', '建立时间轴': '正在加载时间轴',
    '准备播放器': '正在准备播放器', '准备音频': '正在加载音频', '准备字幕': '正在加载字幕',
    '首屏绘制': '正在准备预览',
    '搭工作台框架': '正在准备工作台', '装工具面板': '正在准备工具面板', '铺时间轴': '正在加载时间轴',
    '摆工程库': '正在准备工程库', '读取工程列表': '正在读取工程列表',
}
FAILED_LINE = '无法打开工程'
READY_LINE = '准备好了'
DEFAULT_LINE = '正在处理工程'
MISSING_MEDIA_LINE = '素材缺失，可继续编辑字幕'


def failure_line(stage, error):
    """Keep the reason readable over the poster; the status pane keeps full details."""
    reason = str(error or '').strip().splitlines()[0] if str(error or '').strip() else ''
    if reason.startswith(('工程文件不存在', 'Project file not found')):
        return _tr('工程文件不存在')
    if reason and len(reason) <= 36 and not any(mark in reason for mark in ('\\', '/')):
        return reason
    return _tr('{stage}失败').replace('{stage}', _tr(stage)) if stage else _tr(FAILED_LINE)


def active_theme():
    from ..design.theme_manager import theme_definition, theme_key
    from PySide6.QtWidgets import QApplication
    return theme_definition(getattr(QApplication.instance(), '_applied_theme_key', None) or theme_key())


def _tr(text: str) -> str:
    from ..i18n import current_language, translate
    language = current_language()
    return translate(text, language) if language != 'zh' else text


def _alpha(color, alpha: float) -> QColor:
    value = QColor(color)
    value.setAlphaF(alpha)
    return value


_ICON_CACHE: dict = {}


def stage_icon(name: str, color: str, size: int, ratio: float) -> QPixmap:
    key = (name, color, size, ratio)
    pixmap = _ICON_CACHE.get(key)
    if pixmap is None:
        try:
            import qtawesome as qta
            pixmap = qta.icon(name, color=color).pixmap(QSize(size, size), ratio)
        except Exception:
            pixmap = QPixmap()
        if len(_ICON_CACHE) >= 192:
            _ICON_CACHE.pop(next(iter(_ICON_CACHE)))
        _ICON_CACHE[key] = pixmap
    return pixmap


def _draw_check(painter, center: QPointF, color, scale=1.0):
    painter.setPen(QPen(QColor(color), 2.2 * scale, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                        Qt.PenJoinStyle.RoundJoin))
    c = center
    painter.drawPolyline([QPointF(c.x() - 4.2 * scale, c.y() + .2 * scale), QPointF(c.x() - 1.2 * scale, c.y() + 3.2 * scale),
                          QPointF(c.x() + 4.6 * scale, c.y() - 3 * scale)])


def _draw_cross(painter, center: QPointF, color, scale=1.0):
    painter.setPen(QPen(QColor(color), 2.2 * scale, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    d = 3.6 * scale
    painter.drawLine(QPointF(center.x() - d, center.y() - d), QPointF(center.x() + d, center.y() + d))
    painter.drawLine(QPointF(center.x() - d, center.y() + d), QPointF(center.x() + d, center.y() - d))


def _draw_dots(painter, right: float, cy: float, color, now: float):
    painter.setPen(Qt.PenStyle.NoPen)
    for index in range(3):
        phase = (now * 1.0 - index * .15) % 1.0
        lift = math.sin(phase / .3 * math.pi) * 4 if phase < .3 else 0.0
        painter.setBrush(_alpha(color, .45 + (.55 if lift > .5 else .0)))
        painter.drawEllipse(QPointF(right - 22 + index * 8, cy - lift), 2.6, 2.6)


class ReadinessSteps(QWidget):
    """The real opening stages: done ✓ with its time, current (hopping dots), waiting, failed ✕.

    ``compact`` is the library face's vertical list; otherwise rows with icon tiles.
    """

    ROW = 44
    completion_painted = Signal()
    completion_finished = Signal()

    def __init__(self, tasks, parent=None, *, compact=False):
        super().__init__(parent)
        self.tasks = tuple(tasks)
        self.compact = compact
        self.row = 40 if compact else self.ROW
        self.completed: set[str] = set()
        self.current = ''
        self.failed = ''
        self.failed_detail = ''
        self.skipped = {}
        self.reused = {}
        self.times: dict[str, float] = {}
        self._finishing = False
        self._finish_started = None
        self.setMinimumHeight(self.row * len(self.tasks))
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._update_active_row)

    def sizeHint(self):
        return QSize(360, self.row * len(self.tasks))

    def _update_active_row(self):
        if self._finishing:
            self.update()
            return
        if self.current in self.tasks:
            index=self.tasks.index(self.current)
            self.update(QRect(0,index*self.row,self.width(),self.row))

    def set_dense(self, dense: bool):
        """Shorter rows while an error message needs the room (project face)."""
        row = (34 if self.compact else 36) if dense else (40 if self.compact else self.ROW)
        if row != self.row:
            self.row = row
            self.setMinimumHeight(self.row * len(self.tasks))
            self.updateGeometry()
            self.update()

    def set_state(self, completed, current='', failed=''):
        desired=(set(completed),str(current or ''),str(failed or ''))
        if (self.completed,self.current,self.failed)==desired:return
        self.completed,self.current,self.failed=desired
        if self.failed or set(self.tasks) - self.completed:
            self.cancel_completion()
        self._sync_timer()
        self.update()

    def _sync_timer(self):
        animate = bool((self.current or self._finishing) and not self.failed and self.isVisible())
        if animate and not self._timer.isActive():
            self._timer.start()
        elif not animate:
            self._timer.stop()

    def finish_after_paint(self):
        """Start the success gesture only when every final row is painted."""
        self._finishing = True
        self._finish_started = None
        self._sync_timer()
        self.update()

    def cancel_completion(self):
        self._finishing = False
        self._finish_started = None

    def showEvent(self, event):
        self._sync_timer()
        super().showEvent(event)

    def hideEvent(self, event):
        self._timer.stop()
        super().hideEvent(event)

    def state_of(self, task):
        if task == self.failed:
            return 'failed'
        if task in self.completed:
            return 'reused' if task in self.reused else 'done'
        if task == self.current:
            return 'active'
        return 'waiting'

    def paintEvent(self, event):
        final = self._finishing and not self.failed and set(self.tasks) <= self.completed
        first_final_paint = final and self._finish_started is None
        if first_final_paint:
            self._finish_started = time.perf_counter()
        painter = QPainter(self)
        self._paint_rows(painter, event.rect() if event is not None else self.rect())
        painter.end()
        if first_final_paint:
            self.completion_painted.emit()
        if final:
            self._finishing = False
            self._sync_timer()
            self.completion_finished.emit()

    def _paint_rows(self, painter, clip):
        theme = active_theme()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        ratio = self.devicePixelRatioF()
        now = time.perf_counter()
        base = QFont(self.font())
        mono = QFont('Cascadia Mono')
        mono.setStyleHint(QFont.StyleHint.Monospace)
        mono.setPixelSize(12)
        width = self.width()
        if self.compact:
            painter.setPen(QPen(QColor(theme.border), 2))
            painter.drawLine(QPointF(15, self.row / 2), QPointF(15, self.row * (len(self.tasks) - .5)))
        for index, task in enumerate(self.tasks):
            top = index * self.row
            if not clip.intersects(QRect(0,top,width,self.row)):continue
            state = self.state_of(task)
            label = _tr(task) + ((' · ' + _tr('已复用')) if task in self.reused else
                                (' · ' + _tr('无需准备')) if task in self.skipped else '')
            if self.compact:
                tile = QRectF(0, top + (self.row - 30) / 2, 30, 30)
                text_left = 44
            else:
                row = QRectF(0, top + 2, width, self.row - 4)
                if state in ('active', 'failed'):
                    painter.setPen(Qt.PenStyle.NoPen)
                    painter.setBrush(QColor(theme.accent_soft if state == 'active' else theme.danger_soft))
                    painter.drawRoundedRect(row, 15, 15)
                tile = QRectF(7, top + (self.row - 32) / 2, 32, 32)
                text_left = 52
            fill, ink, border = {
                'reused': (theme.accent if self.compact else _alpha(theme.success, .16), theme.text_on_accent if self.compact else theme.success, None),
                'done': (theme.accent if self.compact else _alpha(theme.success, .16), theme.text_on_accent if self.compact else theme.success, None),
                'active': (theme.accent if not self.compact else theme.accent_soft, theme.text_on_accent if not self.compact else theme.accent_text, theme.accent if self.compact else None),
                'failed': (theme.danger, '#ffffff', None),
                'waiting': (theme.panel if not self.compact else theme.app_background, theme.text_muted, theme.border_strong),
            }[state]
            painter.setBrush(QColor(fill))
            if border:
                pen = QPen(QColor(border), 1.4)
                if state == 'waiting':
                    pen.setStyle(Qt.PenStyle.DashLine)
                painter.setPen(pen)
            else:
                painter.setPen(Qt.PenStyle.NoPen)
            if self.compact:
                painter.drawEllipse(tile)
            else:
                painter.drawRoundedRect(tile, 11, 11)
            center = tile.center()
            if state in ('done','reused'):
                _draw_check(painter, center, ink)
            elif state == 'failed':
                _draw_cross(painter, center, ink)
            else:
                icon = stage_icon(STAGE_ICONS.get(task, 'fa5s.circle'), QColor(ink).name(), 15, ratio)
                painter.drawPixmap(QPointF(center.x() - 7.5, center.y() - 7.5), icon)
            font = QFont(base)
            font.setPixelSize(14 if not self.compact else 13)
            weighted_font(font, QFont.Weight.Bold if state in ('active', 'failed') else QFont.Weight.Medium)
            painter.setFont(font)
            color = {'active': theme.accent_text, 'failed': theme.danger,
                     'done': theme.text_secondary, 'reused': theme.text_secondary}.get(state, theme.text_muted)
            painter.setPen(QColor(color))
            right_space = 64
            detail = ''
            if not self.compact and state in ('active', 'failed') and self.row >= 40:
                detail = self.failed_detail if state == 'failed' and self.failed_detail else _tr(STAGE_DETAILS.get(task, ''))
            if detail:
                painter.drawText(QRectF(text_left, top + 5, width - text_left - right_space, self.row / 2),
                                 Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, label)
                small = QFont(base)
                small.setPixelSize(11)
                painter.setFont(small)
                painter.setPen(_alpha(color, .78))
                metrics = QFontMetricsF(small)
                painter.drawText(QRectF(text_left, top + self.row / 2 - 2, width - text_left - right_space, self.row / 2 - 4),
                                 Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                                 metrics.elidedText(detail, Qt.TextElideMode.ElideRight, width - text_left - right_space))
            else:
                painter.drawText(QRectF(text_left, top, width - text_left - right_space, self.row),
                                 Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, label)
            cy = top + self.row / 2
            if state == 'done':
                seconds = self.times.get(task)
                if seconds is not None and task not in self.skipped:
                    painter.setFont(mono)
                    painter.setPen(QColor(theme.success if not self.compact else theme.text_muted))
                    painter.drawText(QRectF(width - right_space - 14, top, right_space, self.row),
                                     Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, f'{seconds:.1f}s')
            elif state == 'active':
                _draw_dots(painter, width - 8, cy, theme.accent_text, now)
            elif state in ('failed', 'waiting') and not self.compact:
                small = QFont(base)
                small.setPixelSize(12)
                weighted_font(small, QFont.Weight.Bold if state == 'failed' else QFont.Weight.Medium)
                painter.setFont(small)
                painter.setPen(QColor(theme.danger if state == 'failed' else theme.text_muted))
                painter.drawText(QRectF(width - right_space - 14, top, right_space, self.row),
                                 Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
                                 _tr('失败') if state == 'failed' else _tr('等待'))


def _rounded(rect: QRectF, radius: float) -> QPainterPath:
    path = QPainterPath()
    path.addRoundedRect(rect, radius, radius)
    return path


def cover_placeholder(size: QSize) -> QPixmap:
    """No cover yet: a soft gradient in theme colours with a large CC."""
    theme = active_theme()
    pixmap = QPixmap(max(1, size.width()), max(1, size.height()))
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    gradient = QLinearGradient(0, 0, size.width(), size.height())
    gradient.setColorAt(0, QColor(theme.media))
    gradient.setColorAt(1, QColor(theme.accent).darker(170))
    painter.fillRect(pixmap.rect(), gradient)
    font = QFont(painter.font())
    font.setPixelSize(max(24, size.height() // 4))
    weighted_font(font, QFont.Weight.Black)
    painter.setFont(font)
    painter.setPen(QColor(255, 255, 255, 46))
    painter.drawText(QRectF(pixmap.rect()), Qt.AlignmentFlag.AlignCenter, 'CC')
    painter.end()
    return pixmap


class RecentFan(QWidget):
    """Up to five recent projects fanned out; clicking one picks it to open when ready."""

    picked = Signal(int)
    EDGE = 10       # room round a card's picture for its shadow and the ring of a picked one

    # Record indices always denote recency. Slots are independent of selection.
    SLOTS = ((0, 0), (-8, 2), (8, 2), (-16, 10), (16, 10))

    def __init__(self, parent=None):
        super().__init__(parent)
        self.entries: list[dict] = []
        self.selected = 0
        self.armed = False
        self.dealt = False          # ``library_arrival`` has the cards: nothing to paint here
        self._covers: dict = {}
        self.setMouseTracking(True)
        self.setMinimumSize(320, 260)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def set_entries(self, entries):
        self.entries = list(entries)[:5]
        self.selected = 0
        self.armed = False
        self.chosen = False
        self._covers.clear()
        self.update()

    def set_armed(self, armed: bool, index: int | None = None):
        if index is not None:
            self.selected = index
        self.chosen = True
        self.armed = bool(armed and self.entries)
        self.update()

    def selected_entry(self):
        return self.entries[self.selected] if self.entries and 0 <= self.selected < len(self.entries) else None

    def card_width(self) -> float:
        return min(300.0, self.width() * .44)

    def _card_size(self):
        width = self.card_width()
        return width, width * 10 / 16 + 66

    # ------------------------------------------------ the cards as pictures, for the way to the shelf
    def cards(self) -> list[dict]:
        """Each card from the lowest to the top one: its entry, the middle of it in the fan, and its angle."""
        width, height = self._card_size()
        return [dict(index=index, entry=self.entries[index], angle=float(self.SLOTS[index][0]),
                     centre=transform.map(QPointF(width / 2, height / 2))) for index, transform in self._transforms()]

    def card_picture(self, index: int, ratio: float) -> QImage:
        """One card upright, in desktop pixels, with ``EDGE`` around it."""
        width, height = self._card_size()
        image = QImage(round((width + 2 * self.EDGE) * ratio), round((height + 2 * self.EDGE) * ratio),
                       QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(Qt.GlobalColor.transparent)
        painter = QPainter(image)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.scale(ratio, ratio)
        painter.translate(self.EDGE, self.EDGE)
        self._paint_card(painter, index, ratio)
        painter.end()
        return image

    @classmethod
    def cover_in_picture(cls, width: float) -> QRectF:
        """Where the project's picture is in ``card_picture`` of a card ``width`` wide."""
        return QRectF(cls.EDGE + 10, cls.EDGE + 10, width - 20, (width - 20) * 10 / 16)

    def _transforms(self):
        width, height = self._card_size()
        angles = self.SLOTS[:len(self.entries)]
        origin = QPointF(self.width() / 2, self.height() * .52 + height * 2.1)
        result = []
        for index, (angle, drop) in enumerate(angles):
            lift = max(-24, height / 2 + 4 - self.height() * .52) if index == self.selected else 0
            transform = QTransform()
            transform.translate(origin.x(), origin.y())
            transform.rotate(angle)
            transform.translate(-origin.x(), -origin.y())
            transform.translate(self.width() / 2 - width / 2, self.height() * .52 - height / 2 + drop + lift)
            result.append((index, transform))
        return sorted(result, key=lambda item: (item[0] == self.selected, -abs(angles[item[0]][0])))

    def _cover(self, index, size: QSize, ratio):
        key = (index, size.width(), size.height(), ratio)
        pixmap = self._covers.get(key)
        if pixmap is None:
            image = self.entries[index].get('cover_image')
            source = QPixmap.fromImage(image) if image is not None else QPixmap()
            target = QSize(round(size.width() * ratio), round(size.height() * ratio))
            if source.isNull():
                source = cover_placeholder(target)
            scaled = source.scaled(target, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                                   Qt.TransformationMode.SmoothTransformation)
            x, y = (scaled.width() - target.width()) // 2, (scaled.height() - target.height()) // 2
            pixmap = scaled.copy(x, y, target.width(), target.height())
            pixmap.setDevicePixelRatio(ratio)
            self._covers[key] = pixmap
        return pixmap

    def paintEvent(self, _event):
        if not self.entries or self.dealt:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        ratio = self.devicePixelRatioF()
        for index, transform in self._transforms():
            painter.save()
            painter.setTransform(transform)
            self._paint_card(painter, index, ratio)
            painter.restore()
        painter.end()

    def _paint_card(self, painter, index, ratio):
        theme = active_theme()
        width, height = self._card_size()
        card = QRectF(0, 0, width, height)
        cover = QRectF(10, 10, width - 20, (width - 20) * 10 / 16)
        base = QFont(self.font())
        entry = self.entries[index]
        top = index == self.selected
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(30, 18, 10, 26))
        painter.drawRoundedRect(card.translated(0, 6), 22, 22)
        painter.setBrush(QColor(theme.surface))
        painter.setPen(QPen(QColor(theme.border), 1))
        painter.drawRoundedRect(card, 22, 22)
        painter.save()
        painter.setClipPath(_rounded(cover, 15))
        painter.drawPixmap(cover.topLeft(), self._cover(index, cover.size().toSize(), ratio))
        painter.restore()
        if top:
            title = QFont(base)
            title.setPixelSize(14)
            weighted_font(title, QFont.Weight.Bold)
            painter.setFont(title)
            painter.setPen(QColor(theme.text))
            text_rect = QRectF(14, cover.bottom() + 8, width - 28, 22)
            painter.drawText(text_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                             QFontMetricsF(title).elidedText(str(entry.get('name') or ''), Qt.TextElideMode.ElideRight, text_rect.width()))
            meta = QFont(base)
            meta.setPixelSize(12)
            painter.setFont(meta)
            painter.setPen(QColor(theme.text_muted))
            parts = []
            if entry.get('count'):
                parts.append(_tr('{count} 条字幕').replace('{count}', str(entry['count'])))
            if entry.get('edited'):
                parts.append(str(entry['edited']))
            painter.drawText(QRectF(14, cover.bottom() + 30, width - 28, 20),
                             Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, ' · '.join(parts))
        if top and self.armed:
            painter.setPen(QPen(QColor(theme.accent), 3))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(card.adjusted(-1.5, -1.5, 1.5, 1.5), 23, 23)
            badge_font = QFont(base)
            badge_font.setPixelSize(11)
            weighted_font(badge_font, QFont.Weight.Bold)
            text = _tr('就绪后打开')
            badge = QRectF(18, 18, QFontMetricsF(badge_font).horizontalAdvance(text) + 20, 24)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(theme.accent))
            painter.drawRoundedRect(badge, 12, 12)
            painter.setFont(badge_font)
            painter.setPen(QColor(theme.text_on_accent))
            painter.drawText(badge, Qt.AlignmentFlag.AlignCenter, text)

    def _hit(self, point):
        width, height = self._card_size()
        face = _rounded(QRectF(0, 0, width, height), 22)
        for index, transform in reversed(self._transforms()):
            inverse, ok = transform.inverted()
            if ok and face.contains(inverse.map(QPointF(point))):
                return index
        return None

    def keyPressEvent(self, event):
        if not self.entries or event.modifiers() != Qt.KeyboardModifier.NoModifier:
            return super().keyPressEvent(event)
        key = event.key()
        if key in (Qt.Key.Key_Left, Qt.Key.Key_Right):
            order = sorted(range(len(self.entries)), key=lambda i: self.SLOTS[i][0])
            offset = order.index(self.selected) + (1 if key == Qt.Key.Key_Right else -1)
            if 0 <= offset < len(order):
                self.set_armed(self.armed, order[offset])
        elif key in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self.set_armed(True)
        else:
            return super().keyPressEvent(event)
        self.picked.emit(self.selected)
        event.accept()

    def mouseMoveEvent(self, event):
        hit = self._hit(event.position())
        self.setCursor(Qt.CursorShape.PointingHandCursor if hit is not None else Qt.CursorShape.ArrowCursor)
        super().mouseMoveEvent(event)

    def mousePressEvent(self, event):
        hit = self._hit(event.position()) if event.button() == Qt.MouseButton.LeftButton else None
        if hit is None:
            return super().mousePressEvent(event)
        self.set_armed(True, hit)
        self.picked.emit(hit)
        event.accept()


__all__ = ['ReadinessSteps', 'RecentFan', 'STAGE_LINES', 'FAILED_LINE', 'READY_LINE',
           'STAGE_ICONS', 'active_theme', 'cover_placeholder']
