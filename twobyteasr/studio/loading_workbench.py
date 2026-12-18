"""The workbench coming in while a project opens: its outline, the cover in the monitor, the playhead.

2026-12-18 (user, about the loading page): a solid picture blown up to the whole window is stiff, its
mottled ground is tiresome, the blurred cover before it was too soft, and everything always grew from the
left whatever was clicked. From three drafts they picked A 「直接落位」: there is no loading page. The
cover of the clicked project flies to where the preview monitor is, the parts of the workbench come in
from the four sides and light up as they are ready, and the progress is a playhead over the timeline.

The parts stand where the real ones stood the last time (``remember``), so the workbench takes over
without a jump. ``loading_motion`` moves the same pictures with Windows' compositor; here they are painted.
"""
from __future__ import annotations

import json
import logging
import time

from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer, QVariantAnimation
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QProgressBar, QWidget

from ..design.typography import weighted_font
from .loading_faces import ReadinessSteps, _alpha, active_theme, stage_icon

log = logging.getLogger(__name__)

TOP = 53                        # the workbench's toolbar
HEADER = 228                    # the timeline's track names
RULER = 34
GUTTER = 5                      # the workspace's splitter handles
PARTS = ('top', 'list', 'monitor', 'tools', 'bar', 'timeline')
# Which parts are ready once a stage is.
LIGHTS = {'创建工作台界面': ('tools', 'bar'), '建立时间轴': ('timeline',), '准备字幕': ('list',)}


# ------------------------------------------------------------------ where the parts are
def default_outline(width: int, height: int) -> dict:
    """The workbench as it is laid out the first time (``_apply_default_workspace_layout``)."""
    tools = min(480, max(420, round(width * .24)))
    left = min(420, max(290, round(width * .22)))
    upper = max(240, round((height - TOP) * .55))
    middle = max(200, width - left - tools - 2 * GUTTER)
    lower = TOP + upper + GUTTER
    return dict(size=[width, height], top=[0, 0, width, TOP], list=[0, TOP, left, upper],
                monitor=[left + GUTTER, TOP, middle, upper], picture=[left + GUTTER, TOP + 44, middle, upper - 88],
                tools=[left + middle + 2 * GUTTER, TOP, tools, upper],
                bar=[0, lower, width, 106], timeline=[0, lower + 106, width, max(60, height - lower - 106)])


def measure(window: QWidget, page) -> dict | None:
    """Where the parts of the workbench on the screen are, in ``window``."""
    def place(widget):
        if widget is None or not widget.isVisibleTo(window) or widget.width() < 24 or widget.height() < 16:
            return None
        at = widget.mapTo(window, QPoint())
        return [at.x(), at.y(), widget.width(), widget.height()]

    found = dict(size=[window.width(), window.height()], top=place(getattr(page, 'studio_toolbar', None)),
                 list=place(getattr(page, 'source_tabs', None)), monitor=place(getattr(page, 'center_splitter', None)),
                 picture=place(getattr(page, 'video', None)), tools=place(getattr(page, 'context_panel', None)))
    host, rows = place(getattr(page, 'timeline_host', None)), place(getattr(page, 'timeline', None))
    if not (found['top'] and found['monitor'] and host and rows):
        return None
    found['bar'] = [host[0], host[1], host[2], max(0, rows[1] - host[1])]
    found['timeline'] = rows
    return {key: value for key, value in found.items() if value}


def _store():
    from ..runtime_paths import user_data_root
    return user_data_root() / 'cache' / 'workbench-outline.json'


_known: dict | None = None


def recall(width: int, height: int) -> dict:
    """The outline for a window of this size: the last one seen, stretched the way the splitters do."""
    global _known
    if _known is None:
        try:
            _known = json.loads(_store().read_text('utf8'))
            if not isinstance(_known, dict) or not all(
                    len(_known[key]) == count for key, count in (('size', 2), ('top', 4), ('monitor', 4), ('bar', 4),
                                                                ('timeline', 4))):
                _known = {}
        except (OSError, ValueError, KeyError, TypeError):
            _known = {}
    if not _known:
        return default_outline(width, height)
    return fit(_known, width, height)


def fit(outline: dict, width: int, height: int) -> dict:
    """``outline`` in a window of another size: side panels keep their width, the split its proportion."""
    old_width, old_height = outline['size']
    if (old_width, old_height) == (width, height):
        return dict(outline)
    _mx, top, monitor, upper = outline['monitor']
    dx = width - old_width
    if monitor + dx < 160 or height - top < 320:
        return default_outline(width, height)
    stretch = (height - top) / max(1, old_height - top)
    edge = outline['monitor'][0] + monitor
    result = dict(size=[width, height])
    for name in (*PARTS, 'picture'):
        if name not in outline:
            continue
        x, y, w, h = outline[name]
        if name == 'top' or w >= old_width - 2:
            w += dx
        elif name in ('monitor', 'picture'):
            w += dx
        elif x >= edge:
            x += dx
        if name in ('bar', 'timeline'):
            lower = top + round((outline['bar'][1] - top) * stretch)
            y = lower if name == 'bar' else lower + outline['bar'][3]
            h = h if name == 'bar' else height - y
        elif name == 'picture':
            h = round(upper * stretch) - (upper - h)
        elif name != 'top':
            h = round(h * stretch)
        result[name] = [x, y, w, max(1, h)]
    return result


def remember(window, page) -> None:
    """Keep the workbench's outline for the next opening (a small file among the caches)."""
    global _known
    found = measure(window, page)
    if found is None or found == _known:
        return
    _known = found
    try:
        target = _store()
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(found), 'utf8')
    except OSError:
        log.debug('the workbench outline was not kept', exc_info=True)


# ------------------------------------------------------------------ the parts, before they are ready
def _bars(painter, color, rows):
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(color)
    for x, y, width, height in rows:
        painter.drawRoundedRect(QRectF(x, y, width, height), min(6, height / 2), min(6, height / 2))


def paint_part(painter: QPainter, name: str, rect: QRectF, outline: dict) -> None:
    """The bare shape of one part of the workbench at ``rect``, in the colours the real one has."""
    from ..design.timeline_theme import timeline_palette
    theme = active_theme()
    x, y, w, h = rect.x(), rect.y(), rect.width(), rect.height()
    quiet, faint = _alpha(theme.text_muted, .20), _alpha(theme.text_muted, .11)
    painter.save()
    painter.setClipRect(rect)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    if name == 'top':
        painter.fillRect(rect, QColor(theme.shell))
        painter.fillRect(QRectF(x, y + h - 1, w, 1), QColor(theme.shell_border))
        left = x + max(300, w * .33)
        for width in (210, 125, 129):
            if left + width < x + w - 360:
                _bars(painter, faint, [(left, y + 7, width, 38)])
                left += width + 6
        if w > 900:
            _bars(painter, faint, [(x + w - 348, y + 10, 102, 32)])
            _bars(painter, QColor(theme.accent_soft), [(x + w - 242, y + 10, 104, 32)])
    elif name == 'list':
        painter.fillRect(rect, QColor(theme.app_background))
        painter.fillRect(QRectF(x, y, w, 36), QColor(theme.panel))
        _bars(painter, QColor(theme.accent_soft), [(x + 6, y + 3, 72, 30)])
        _bars(painter, faint, [(x + 92, y + 12, 28, 12), (x + 136, y + 12, 44, 12)])
        _bars(painter, faint, [(x + 11, y + 46, w - 22, 34), (x + 11, y + 88, w - 22, 34)])
        top, index = y + 136, 0
        while top < y + h - 60:
            painter.setPen(QPen(QColor(theme.border), 1))
            painter.setBrush(QColor(theme.surface))
            painter.drawRoundedRect(QRectF(x + 17.5, top + .5, w - 51, 79), 10, 10)
            _bars(painter, quiet, [(x + 28, top + 16, (w - 70) * .42, 9),
                                   (x + 28, top + 38, (w - 70) * (.92, .74, .84, .6)[index % 4], 12)])
            top, index = top + 87, index + 1
    elif name == 'tools':
        painter.fillRect(rect, QColor(theme.panel))
        _bars(painter, faint, [(x + 12, y + 14, 110, 14), (x + w - 130, y + 10, 118, 22)])
        step = (w - 24) / 8
        for index in range(8):
            center = x + 12 + step * (index + .5)
            if index == 1:
                _bars(painter, QColor(theme.accent_soft), [(center - step / 2 + 2, y + 42, step - 4, 54)])
            _bars(painter, quiet, [(center - 8, y + 50, 16, 16), (center - 12, y + 76, 24, 8)])
        top = y + 110
        for rows in (3, 5):
            box = QRectF(x + 11, top, w - 30, rows * 40 + 14)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(theme.surface_elevated))
            painter.drawRoundedRect(box, 10, 10)
            for row in range(rows):
                line = top + 12 + row * 40
                _bars(painter, quiet, [(x + 36, line + 9, 46, 11)])
                _bars(painter, faint, [(x + 94, line, (w - 130) * (1, .82, .5)[row % 3], 30)])
            top += box.height() + 18
    elif name == 'bar':
        painter.fillRect(rect, QColor(theme.surface))
        middle = x + w / 2
        _bars(painter, faint, [(x + 12, y + 12, 278, 38), (middle - 60, y + 7, max(120, w / 2 + 50), 46)])
        _bars(painter, faint, [(x + 12, y + 60, 208, 38), (x + 230, y + 60, 170, 38)] if h > 90 else [])
        painter.setBrush(QColor(theme.accent))
        painter.drawEllipse(QPointF(middle + 10, y + 30), 16, 16)
        from PySide6.QtGui import QPolygonF
        painter.setBrush(QColor(theme.text_on_accent))
        painter.drawPolygon(QPolygonF([QPointF(middle + 6, y + 23), QPointF(middle + 6, y + 37),
                                       QPointF(middle + 17, y + 30)]))
    elif name == 'timeline':
        palette = timeline_palette()
        header = min(HEADER, w / 3)
        painter.fillRect(rect, QColor(palette.background))
        painter.fillRect(QRectF(x, y, w, RULER), QColor(palette.ruler))
        for index in range(1, int((w - header) // 176) + 1):
            _bars(painter, faint, [(x + header + index * 176 - 18, y + 12, 36, 10)])
        top = y + RULER
        for index, height in enumerate((52, 56, 52, 52)):
            if top + 20 > y + h:
                break
            painter.fillRect(QRectF(x + header, top, w - header, height),
                             QColor(palette.track_alternate if index % 2 else palette.track_background))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(_alpha(theme.text_muted, .13))
            painter.drawRoundedRect(QRectF(x + 5, top + 3, header - 11, height - 6), 8, 8)
            _bars(painter, quiet, [(x + 22, top + height / 2 - 6, (72, 96, 54, 80)[index], 12)])
            top += height
    painter.restore()


def gutters(painter: QPainter, outline: dict) -> None:
    """The handles between the parts of the upper half, and the one under it."""
    color = QColor(active_theme().border)
    x, y, w, h = outline['monitor']
    for name in ('list', 'tools'):
        if name in outline:
            side = outline[name]
            left, right = (side[0] + side[2], x) if side[0] < x else (x + w, side[0])
            if 0 < right - left <= 12:
                painter.fillRect(QRectF(left, y, right - left, h), color)
    below = outline['bar'][1]
    if 0 < below - (y + h) <= 12:
        painter.fillRect(QRectF(0, y + h, outline['size'][0], below - y - h), color)


# ------------------------------------------------------------------ the cover in the monitor
def tile(size: QSize, ratio: float, *, blank: bool) -> QPixmap:
    """A project without a picture: a quiet dark frame, a plus for an empty new one."""
    theme = active_theme()
    width, height = max(1, round(size.width() * ratio)), max(1, round(size.height() * ratio))
    image = QImage(width, height, QImage.Format.Format_RGB32)
    image.fill(QColor(theme.media))
    painter = QPainter(image)
    side = max(16, min(width, height) // 5)
    icon = stage_icon('fa5s.plus' if blank else 'fa5s.closed-captioning',
                      QColor(theme.accent_text if blank else theme.text_muted).name(), side, 1.0)
    painter.setOpacity(1.0 if blank else .5)
    painter.drawPixmap(QPointF((width - side) / 2, (height - side) / 2), icon)
    painter.end()
    return QPixmap.fromImage(image)


class MonitorCover(QWidget):
    """The project's cover, sharp, in the place of the preview picture."""

    FADE_MS = 320

    def __init__(self, parent=None):
        super().__init__(parent)
        self.cover = QPixmap()
        self.blank = False              # an empty new project: a plus instead of a picture
        self.line = ''
        self.failed = False
        self._scaled = None
        self._prior = None
        self._fade = QVariantAnimation(self)
        self._fade.setDuration(self.FADE_MS)
        self._fade.setStartValue(0.0)
        self._fade.setEndValue(1.0)
        self._fade.valueChanged.connect(lambda _value: self.update())
        self._fade.finished.connect(self._settled)

    def set_cover(self, pixmap: QPixmap, *, blank: bool = False):
        """A cover that arrives late takes over from what is shown instead of cutting to it."""
        from ..design.transitions import enabled
        before = self._scaled[1] if self._scaled is not None and self.isVisible() and enabled() else None
        self.cover = pixmap if pixmap is not None else QPixmap()
        self.blank = blank
        self._scaled = None
        self._settled()
        if before is not None:
            self._prior = before
            self._fade.start()
        self.update()

    def _settled(self):
        self._fade.stop()
        self._prior = None

    def set_line(self, text: str):
        self.line = text

    def set_failed(self, failed: bool):
        if failed != self.failed:
            self.failed = failed
            self._scaled = None
            self.update()

    def picture_rect(self) -> QRectF:
        """Where the picture is in the monitor: whole, never cropped, like the player shows it."""
        size = QSize(16, 9) if self.cover.isNull() else self.cover.size()
        return self.fitted(size, QRectF(self.rect()))

    @staticmethod
    def fitted(size: QSize, box: QRectF) -> QRectF:
        scale = min(box.width() / max(1, size.width()), box.height() / max(1, size.height()))
        width, height = size.width() * scale, size.height() * scale
        return QRectF(box.x() + (box.width() - width) / 2, box.y() + (box.height() - height) / 2, width, height)

    def picture(self) -> QPixmap:
        """The cover in the pixels it has on the screen."""
        ratio, rect = self.devicePixelRatioF(), self.picture_rect()
        size = rect.size().toSize()
        key = (size.width(), size.height(), ratio, self.failed, self.blank, self.cover.cacheKey())
        if self._scaled is None or self._scaled[0] != key:
            if self.cover.isNull():
                shown = tile(size, ratio, blank=self.blank)
            else:
                shown = self.cover.scaled(QSize(max(1, round(rect.width() * ratio)), max(1, round(rect.height() * ratio))),
                                          Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
            if self.failed:
                shown = QPixmap.fromImage(shown.toImage().convertToFormat(QImage.Format.Format_Grayscale8))
            shown.setDevicePixelRatio(ratio)
            self._scaled = (key, shown)
        return self._scaled[1]

    def resizeEvent(self, event):
        self._scaled = None
        self._settled()
        super().resizeEvent(event)

    def hideEvent(self, event):
        self._settled()
        super().hideEvent(event)

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), Qt.GlobalColor.black)
        rect, shown = self.picture_rect(), self.picture()
        if self._prior is not None:
            before = self._prior
            size = before.deviceIndependentSize()
            painter.drawPixmap(QPointF((self.width() - size.width()) / 2, (self.height() - size.height()) / 2), before)
            painter.setOpacity(float(self._fade.currentValue() or 0.0))
        painter.drawPixmap(rect.topLeft(), shown)
        if self.failed:
            painter.setOpacity(1.0)
            painter.fillRect(rect, _alpha(active_theme().media, .55))
        painter.end()


# ------------------------------------------------------------------ the progress
class Playhead(QProgressBar):
    """How far the opening is, as the playhead going over the timeline; its label says what is being done."""

    LABEL = 24

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setTextVisible(False)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.failed = False
        self.finished = False
        self.carried = False            # ``loading_motion`` shows it: nothing to paint here
        self.line = ''
        self._goal = None               # where the real playhead is, once that is known
        self._shown = 0.0
        self._ease_from = 0.0
        self._ease_started = time.perf_counter()
        self._timer = QTimer(self)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._ease)
        self.valueChanged.connect(self._retarget)

    def set_place(self, rect: QRect):
        """The app's style makes every progress bar 14 px high; this one is as high as the timeline."""
        tall = f'QProgressBar {{height:{rect.height()}px; border:0; background:transparent;}}'
        if tall != self.styleSheet():
            self.setStyleSheet(tall)
            self.ensurePolished()
        self.setGeometry(rect)

    def set_line(self, text: str):
        if text != self.line:
            self.line = text
            self.update()

    def _retarget(self, _value):
        self._ease_from = self._shown
        self._ease_started = time.perf_counter()
        self._timer.start()

    def _target(self):
        span = max(1, self.maximum() - self.minimum())
        return (self.value() - self.minimum()) / span + (.5 / span if self.failed else 0.0)

    def _ease(self):
        target = self._target()
        progress = min(1., max(0., (time.perf_counter()-self._ease_started)/.18))
        before = self._band()
        self._shown = self._ease_from + (target-self._ease_from)*(1.-(1.-progress)**3)
        if progress >= 1.:
            self._shown = target
            self._timer.stop()
        if not self.carried:
            self.update(before.united(self._band()))

    def reset_progress(self):
        self._timer.stop()
        self._shown = 0.0
        self._goal = None
        self._ease_from = 0.0
        self._ease_started = time.perf_counter()
        self.failed = self.finished = False
        self.update()

    def show_terminal_value(self):
        """The ready frame shows the actual completed value before the cover retires."""
        self._timer.stop()
        self._shown = self._target()
        self.update()

    def x_at(self, fraction: float) -> float:
        """Where the playhead is at ``fraction``, in this widget. It ends on the real one and never goes
        past it: that is in the middle of the timeline when a project opens, unless it was left elsewhere."""
        goal = self._goal if self._goal is not None else (self.width() - 14) / 2
        return max(0.0, min(1.0, fraction)) * max(1.0, min(goal, self.width() - 4)) + 1

    def set_goal(self, x: float | None):
        if x != self._goal:
            self._goal = x
            self.update()

    def _band(self) -> QRect:
        return QRect(round(self.x_at(self._shown)) - 110, 0, 220, self.height())

    @classmethod
    def label_font(cls, base: QFont) -> QFont:
        font = QFont(base)
        font.setPixelSize(12)
        weighted_font(font, QFont.Weight.Bold)
        return font

    @classmethod
    def paint_label(cls, painter: QPainter, text: str, base: QFont, failed=False) -> QRectF:
        """The label with its left edge at 0; returns its box."""
        from ..design.timeline_theme import timeline_palette
        palette, theme = timeline_palette(), active_theme()
        font = cls.label_font(base)
        box = QRectF(0, 0, QFontMetricsF(font).horizontalAdvance(text) + 20, cls.LABEL)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(theme.danger if failed else palette.playhead))
        painter.drawRoundedRect(box, 5, 5)
        painter.setFont(font)
        painter.setPen(QColor(palette.playhead_label_text))
        painter.drawText(box, Qt.AlignmentFlag.AlignCenter, text)
        return box

    def line_color(self) -> QColor:
        from ..design.timeline_theme import timeline_palette
        return QColor(active_theme().danger if self.failed else timeline_palette().playhead)

    def paintEvent(self, _event):
        if self.carried:
            return
        painter = QPainter(self)
        x = self.x_at(self._shown)
        painter.fillRect(QRectF(x - 1, 0, 2, self.height()), self.line_color())
        if self.line:
            painter.translate(x - 1, 4)
            self.paint_label(painter, self.line, self.font(), self.failed)
        painter.end()


# ------------------------------------------------------------------ the whole
class WorkbenchSteps(ReadinessSteps):
    """Every real stage of the opening, shown as the workbench it builds.

    A part is bare until its stage is done and then shows what the real one shows (``light``).
    """

    def __init__(self, tasks, parent=None):
        super().__init__(tasks, parent)
        self.setMinimumHeight(0)
        self.outline = default_outline(1280, 800)
        self.lit: dict[str, QPixmap] = {}

    def sizeHint(self):
        return QSize(1280, 800)

    def set_dense(self, dense: bool):
        pass

    def _update_active_row(self):
        if self._finishing:
            self.update(QRect(0, 0, 1, 1))

    def set_outline(self, outline: dict):
        if outline != self.outline:
            self.outline = outline
            self.lit.clear()
            self.update()

    def rect_of(self, name: str) -> QRectF:
        return QRectF(*self.outline[name]) if name in self.outline else QRectF()

    def darken(self):
        """A new opening: nothing of it is ready."""
        if self.lit:
            self.lit.clear()
            self.update()

    def light(self, name: str, picture: QPixmap) -> bool:
        """The real part, if it is as large as the place kept for it."""
        rect = self.rect_of(name)
        size = picture.deviceIndependentSize()
        if rect.isEmpty() or abs(size.width() - rect.width()) > 2 or abs(size.height() - rect.height()) > 2:
            return False
        self.lit[name] = picture
        self.update(rect.toAlignedRect())
        return True

    def part_picture(self, name: str, ratio: float) -> QImage:
        """One part alone, in desktop pixels."""
        rect = self.rect_of(name)
        image = QImage(max(1, round(rect.width() * ratio)), max(1, round(rect.height() * ratio)),
                       QImage.Format.Format_RGB32)
        painter = QPainter(image)
        painter.scale(ratio, ratio)
        painter.translate(-rect.topLeft())
        self._paint_one(painter, name)
        painter.end()
        return image

    def _paint_one(self, painter, name):
        picture = self.lit.get(name)
        if picture is not None:
            painter.drawPixmap(self.rect_of(name).topLeft(), picture)
        else:
            paint_part(painter, name, self.rect_of(name), self.outline)

    def _paint_rows(self, painter, clip):
        ground = QColor(active_theme().app_background)
        painter.fillRect(clip, ground)
        for name in PARTS:
            rect = self.rect_of(name)
            if rect.isEmpty() or not rect.intersects(QRectF(clip)):
                continue
            if name == 'monitor':
                painter.fillRect(rect, Qt.GlobalColor.black)
            else:
                self._paint_one(painter, name)
        gutters(painter, self.outline)


__all__ = ['LIGHTS', 'MonitorCover', 'PARTS', 'Playhead', 'WorkbenchSteps', 'default_outline', 'fit', 'gutters',
           'measure', 'paint_part', 'recall', 'remember', 'tile']
