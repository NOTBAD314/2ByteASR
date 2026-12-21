"""新手教学: the painted parts of its page (2026-12-21, approved picture 「二和三合起来」).

Step cards with their picture, the six kinds as posters, the lines of a film with the wrong word struck out.
Colours are looked up while painting; every size follows the interface zoom.
"""
from __future__ import annotations

from functools import lru_cache

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFontMetricsF, QPainter, QPainterPath, QPen, QPixmap, QTextLayout, QTextOption
from PySide6.QtWidgets import QFrame, QSizePolicy, QWidget

from ..design.home_colours import home_colours, mix
from ..design.ui_widgets import AnimatedButton
from .home_paint import InkLabel, PlateMixin, body_font, brighter, draw_glyph, paint_chosen, paint_focus, paint_plate
from .ui_zoom import px

WRAP = int(Qt.TextFlag.TextWordWrap)


@lru_cache(maxsize=64)
def _file(path: str) -> QPixmap:
    return QPixmap(path)


def recipe_picture(name: str) -> QPixmap:
    from .film_recipes import picture_path
    return _file(str(picture_path(name)))


@lru_cache(maxsize=96)
def _covering(key: int, path_key: str, width: int, height: int) -> QPixmap:
    source = _PIXMAPS[path_key]
    scaled = source.scaled(QSize(width, height), Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                           Qt.TransformationMode.SmoothTransformation)
    return scaled.copy((scaled.width() - width) // 2, (scaled.height() - height) // 2, width, height)


_PIXMAPS: dict[str, QPixmap] = {}


def draw_picture(painter: QPainter, rect: QRectF, picture: QPixmap, radius: float, ratio: float = 1.0) -> None:
    """``picture`` fills ``rect`` (what is too much is cut off), with round corners."""
    if picture is None or picture.isNull():
        return
    name = str(picture.cacheKey())
    if name not in _PIXMAPS:
        if len(_PIXMAPS) > 64:
            _PIXMAPS.clear()
            _covering.cache_clear()
        _PIXMAPS[name] = picture
    fitted = _covering(picture.cacheKey(), name, max(1, round(rect.width() * ratio)), max(1, round(rect.height() * ratio)))
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    shape = QPainterPath()
    shape.addRoundedRect(rect, px(radius), px(radius))
    painter.setClipPath(shape, Qt.ClipOperation.IntersectClip)
    painter.drawPixmap(rect, fitted, QRectF(fitted.rect()))
    painter.restore()


def _lines(font, width: float, text: str) -> list[str]:
    layout = QTextLayout(text, font)
    layout.setTextOption(QTextOption(Qt.AlignmentFlag.AlignLeft))
    layout.beginLayout()
    found = []
    while (line := layout.createLine()).isValid():
        line.setLineWidth(width)
        found.append(text[line.textStart():line.textStart() + line.textLength()])
    layout.endLayout()
    return found


@lru_cache(maxsize=512)
def _together(key: str, width: int, text: str) -> str:
    from PySide6.QtGui import QFont
    font = QFont()
    font.fromString(key)
    lines = _lines(font, width, text)
    if len(lines) < 2 or len(lines[-1].strip()) > 2:
        return text
    step = max(2.0, QFontMetricsF(font).height() / 4)
    for less in range(1, 17):
        tried = _lines(font, width - less * step, text)
        if len(tried) != len(lines):
            break
        if len(tried[-1].strip()) > 2:
            return '\n'.join(line.rstrip() for line in tried)
    return text


def together(font, width: float, text: str) -> str:
    """``text`` with its line breaks moved so that the last line is never one or two characters (「…照着 / 写。」).
    It takes as many lines as before."""
    return _together(font.toString(), int(width), text) if text and '\n' not in text else text


def text_height(font, width: float, text: str) -> float:
    return QFontMetricsF(font).boundingRect(QRectF(0, 0, max(1.0, width), 99999), WRAP, text).height() if text else 0.0


def balanced(font, width: float, text: str) -> str:
    """A title that needs a second line breaks at its comma, not before its last character."""
    metrics = QFontMetricsF(font)
    if metrics.horizontalAdvance(text) <= width:
        return text
    for mark in ('，', '、', ', '):
        head, found, tail = text.partition(mark)
        if found and max(metrics.horizontalAdvance(head + mark.strip()), metrics.horizontalAdvance(tail)) <= width:
            return head + mark.strip() + '\n' + tail
    return text


class InkText(InkLabel):
    """Words of the page over as many lines as they need."""

    def __init__(self, text: str = '', size: float = 16, ink=None, *, heavy: bool = False, playful: bool = False, parent=None):
        super().__init__(text, size, ink, heavy=heavy, parent=parent)
        self.playful = playful
        policy = QSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)

    def text_font(self):
        return body_font(self.text_size, heavy=self.heavy, playful=self.playful)

    def heightForWidth(self, width: int) -> int:  # noqa: N802 - Qt override
        return round(text_height(self.text_font(), width, self.text())) + 2

    def hasHeightForWidth(self) -> bool:  # noqa: N802 - Qt override
        return True

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt override
        width = max(px(60), self.width() if self.width() > px(60) else px(320))
        return QSize(min(width, self.text_width() + px(4)), self.heightForWidth(width))

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return QSize(px(60), round(QFontMetricsF(self.text_font()).height()))

    def is_elided(self) -> bool:
        return False

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        painter.setFont(self.text_font())
        painter.setPen(QColor(self._ink(home_colours())))
        painter.drawText(QRectF(self.rect()), WRAP | int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop),
                         together(self.text_font(), self.width(), self.text()))
        painter.end()


class Sheet(PlateMixin, QFrame):
    """One flat frame of the page."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.plate_kind = 'calm'


class Still(QWidget):
    """A small picture of a step beside a few words."""

    def __init__(self, picture: QPixmap, parent=None, *, width: int = 168):
        super().__init__(parent)
        self.picture = picture
        self.setFixedSize(px(width), px(width * 5 // 8))

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        draw_picture(painter, QRectF(self.rect()), self.picture, 13, self.devicePixelRatioF())
        painter.end()


class FilmPicture(QWidget):
    """A picture of the film, 16 : 9, or a quiet place for it until there is one."""

    def __init__(self, parent=None, *, ratio: float = 16 / 9, radius: float = 14):
        super().__init__(parent)
        self.picture, self.shape_ratio, self.radius = QPixmap(), ratio, radius
        self.highest = None                    # called for the most height it may take: the buttons below stay in view
        policy = QSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)

    def set_picture(self, picture: QPixmap) -> None:
        self.picture = picture if picture is not None else QPixmap()
        self.update()

    def hasHeightForWidth(self) -> bool:  # noqa: N802 - Qt override
        return True

    def heightForWidth(self, width: int) -> int:  # noqa: N802 - Qt override
        height = round(width / self.shape_ratio)
        return min(height, round(self.highest())) if self.highest is not None else height

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt override
        width = self.width() if self.width() > px(60) else px(430)
        return QSize(width, self.heightForWidth(width))

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return QSize(px(120), px(68))

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        height = min(self.height(), self.heightForWidth(self.width()))
        rect = QRectF(0, 0, min(self.width(), height * self.shape_ratio), height)
        if self.picture.isNull():
            home = home_colours()
            paint_plate(painter, rect.adjusted(1, 1, -1, -1), home.calm.cell, home.calm.line, self.radius)
            draw_glyph(painter, 'fa5s.film', home.calm.cell_soft, rect.center(), px(34))
        else:
            draw_picture(painter, rect, self.picture, self.radius, self.devicePixelRatioF())
        painter.end()


# ---------------------------------------------------------------- the road
class StepCard(AnimatedButton):
    """One of the five steps: its picture, its name, one line. Done, now (the big one) or later."""

    HEIGHT, SIDE = 112, 6

    def __init__(self, title: str, picture: QPixmap, parent=None):
        super().__init__(title, parent)
        self.picture, self.state, self.note = picture, 'later', ''
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setProperty('uiZoomOwnSize', True)
        self.setProperty('flexibleWidth', True)
        self.setProperty('pressMotion', False)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)

    def set_state(self, state: str, note: str) -> None:
        self.state, self.note = state, note
        self.setAccessibleDescription(note)
        self.setToolTip(note)
        self.updateGeometry()
        self.update()

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return QSize(px(250), px(self.HEIGHT + self.SIDE))

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return QSize(px(120), px(self.HEIGHT + self.SIDE))

    def apply_ui_zoom(self, _factor) -> None:
        self.updateGeometry()
        self.update()

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        home, painter = home_colours(), QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        hover, down = self.underMouse() and self.isEnabled(), self.isDown()
        now, done = self.state == 'now', self.state == 'done'
        body = QRectF(0, 0, self.width(), px(self.HEIGHT))
        if now:
            whole = QRectF(0, px(3) if down else 0, self.width(), px(self.HEIGHT + self.SIDE) - (px(3) if down else 0))
            paint_chosen(painter, whole, home.main, 18, self.SIDE - (3 if down else 0))
            body.translate(0, px(3) if down else 0)
            ink, quiet = home.main.ink, home.main.ink
        elif done:
            paint_plate(painter, body.adjusted(1, 1, -1, -1), brighter(home.theme) if hover else home.theme, home.theme_line, 18)
            ink, quiet = home.theme_ink, home.theme_ink
        else:
            cell = mix(home.calm.cell, home.ink, 0.05) if hover else home.calm.cell
            paint_plate(painter, body.adjusted(1, 1, -1, -1), cell, home.calm.line, 18)
            ink, quiet = home.ink, home.calm.cell_soft
        pad = px(8)
        shown = min(px(146 if now else 126), self.width() * 0.5)
        room = self.width() - shown - 3 * pad
        if room < px(84):                          # a narrow window keeps the words, not the picture
            shown, room = 0, self.width() - 2 * px(16)
        if shown:
            frame = QRectF(pad, body.top() + pad, shown, body.height() - 2 * pad)
            draw_picture(painter, frame, self.picture, 12, self.devicePixelRatioF())
            if done:
                side = px(30)
                badge = QRectF(frame.right() - side - px(6), frame.top() + px(6), side, side)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(home.main.face))
                painter.drawEllipse(badge)
                draw_glyph(painter, 'fa5s.check', home.main.ink, badge.center(), px(14))
        left = (shown + 2 * pad + px(4)) if shown else px(16)
        self._words(painter, QRectF(left, body.top() + pad, self.width() - left - px(10), body.height() - 2 * pad), ink, quiet, now)
        if self.hasFocus():
            paint_focus(painter, body.adjusted(px(3), px(3), -px(3), -px(3)), ink, 15)
        painter.end()

    def _words(self, painter, rect: QRectF, ink: str, quiet: str, now: bool) -> None:
        size = 23.0 if now else 17.5
        font = body_font(size, heavy=not now, playful=now)
        words = balanced(font, rect.width(), self.text())
        while '\n' not in words and size > (16 if now else 15.5) and QFontMetricsF(font).horizontalAdvance(words) > rect.width():
            size -= 0.5                                       # better a little smaller than one character on a line of its own
            font = body_font(size, heavy=not now, playful=now)
        while size > 14 and text_height(font, rect.width(), words) > QFontMetricsF(font).lineSpacing() * 2.2:
            size -= 1
            font = body_font(size, heavy=not now, playful=now)
            words = balanced(font, rect.width(), self.text())
        note_font = body_font(14.5)
        title = text_height(font, rect.width(), words)
        note = min(text_height(note_font, rect.width(), self.note), rect.height() - title - px(4))
        gap = px(5) if note > 0 else 0
        top = rect.top() + max(0.0, (rect.height() - title - gap - note) / 2)
        painter.setPen(QColor(ink))
        painter.setFont(font)
        painter.drawText(QRectF(rect.left(), top, rect.width(), title + 2), WRAP, words)
        if note > 0:
            painter.setPen(QColor(quiet))
            painter.setFont(note_font)
            painter.drawText(QRectF(rect.left(), top + title + gap, rect.width(), note + 2), WRAP, together(note_font, rect.width(), self.note))


# ---------------------------------------------------------------- the kinds
class KindCard(AnimatedButton):
    """A kind of film as a poster; the chosen one stands on the accent."""

    def __init__(self, title: str, picture: QPixmap, parent=None):
        super().__init__(title, parent)
        self.picture = picture
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        for name in ('uiZoomOwnSize', 'flexibleWidth'):
            self.setProperty(name, True)
        self.setProperty('pressMotion', False)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return QSize(px(230), px(198))

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return QSize(px(120), px(198))

    def apply_ui_zoom(self, _factor) -> None:
        self.updateGeometry()
        self.update()

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        home, painter = home_colours(), QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        whole = QRectF(self.rect())
        if self.isChecked():
            paint_chosen(painter, whole, home.main, 20, 6)
            ink = home.main.ink
        else:
            hover = self.underMouse()
            paint_plate(painter, whole.adjusted(1, 1, -1, -1 - px(5)), mix(home.calm.ground, home.ink, 0.06) if hover else home.calm.ground,
                        home.calm.line, 20)
            ink = home.ink
        pad = px(8)
        words = px(40)
        frame = QRectF(pad, pad, whole.width() - 2 * pad, whole.height() - px(6) - words - pad - px(2))
        draw_picture(painter, frame, self.picture, 14, self.devicePixelRatioF())
        size = 20.0
        while size > 14 and QFontMetricsF(body_font(size, playful=True)).horizontalAdvance(self.text()) > whole.width() - 2 * pad:
            size -= 1
        painter.setFont(body_font(size, playful=True))
        painter.setPen(QColor(ink))
        painter.drawText(QRectF(pad, frame.bottom(), whole.width() - 2 * pad, words + px(2)), Qt.AlignmentFlag.AlignCenter, self.text())
        if self.hasFocus():
            paint_focus(painter, whole.adjusted(px(3), px(3), -px(3), -px(9)), ink, 17)
        painter.end()


class RecipeCell(AnimatedButton):
    """One step of a kind before a film is there: the picture, what to do, one line."""

    def __init__(self, title: str, line: str, picture: QPixmap, parent=None):
        super().__init__(title, parent)
        self.line, self.picture = line, picture
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        for name in ('uiZoomOwnSize', 'flexibleWidth'):
            self.setProperty(name, True)
        self.setProperty('pressMotion', False)
        policy = QSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)

    def _inside(self, width: int) -> tuple[float, float, float]:
        pad = px(9)
        room = width - 2 * pad - px(8)
        return (width - 2 * pad) * 0.62, text_height(body_font(18, heavy=True), room, self.text()), text_height(body_font(15), room, self.line)

    def hasHeightForWidth(self) -> bool:  # noqa: N802 - Qt override
        return True

    def heightForWidth(self, width: int) -> int:  # noqa: N802 - Qt override
        picture, title, line = self._inside(width)
        return round(px(9) + picture + px(10) + max(title, QFontMetricsF(body_font(18, heavy=True)).height()) + px(4)
                     + max(line, QFontMetricsF(body_font(15)).lineSpacing()) + px(13))

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt override
        width = self.width() if self.width() > px(80) else px(290)
        return QSize(px(290), self.heightForWidth(width))

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return QSize(px(130), px(120))

    def apply_ui_zoom(self, _factor) -> None:
        self.updateGeometry()
        self.update()

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        home, painter = home_colours(), QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        whole = QRectF(self.rect())
        cell = mix(home.calm.cell, home.ink, 0.06) if self.underMouse() else home.calm.cell
        paint_plate(painter, whole.adjusted(1, 1, -1, -1), cell, home.calm.line, 18)
        pad, (picture, title, line) = px(9), self._inside(self.width())
        frame = QRectF(pad, pad, whole.width() - 2 * pad, picture)
        draw_picture(painter, frame, self.picture, 12, self.devicePixelRatioF())
        words = QRectF(pad + px(4), frame.bottom() + px(10), whole.width() - 2 * pad - px(8), title + 2)
        painter.setPen(QColor(home.ink))
        painter.setFont(body_font(18, heavy=True))
        painter.drawText(words, WRAP, self.text())
        painter.setPen(QColor(home.calm.cell_soft))
        painter.setFont(body_font(15))
        painter.drawText(QRectF(words.left(), words.bottom() + px(4), words.width(), line + 4), WRAP, together(body_font(15), words.width(), self.line))
        if self.hasFocus():
            paint_focus(painter, whole.adjusted(px(3), px(3), -px(3), -px(3)), home.ink, 15)
        painter.end()


class AskCard(AnimatedButton):
    """A thing people want to do, and the demonstration that shows it."""

    def __init__(self, icon: str, question: str, line: str, *, seen: bool = False, parent=None):
        super().__init__(question, parent)
        self.icon_name, self.line, self.seen = icon, line, seen
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        for name in ('uiZoomOwnSize', 'flexibleWidth'):
            self.setProperty(name, True)
        self.setProperty('pressMotion', False)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return QSize(px(300), px(86))

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return QSize(px(180), px(86))

    def apply_ui_zoom(self, _factor) -> None:
        self.updateGeometry()
        self.update()

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        home, painter = home_colours(), QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        whole, hover = QRectF(self.rect()), self.underMouse()
        paint_plate(painter, whole.adjusted(1, 1, -1, -1), mix(home.calm.cell, home.ink, 0.06) if hover else home.calm.cell, home.calm.line, 18)
        side = px(56)
        badge = QRectF(px(18), (whole.height() - side) / 2, side, side)
        paint_plate(painter, badge, brighter(home.theme) if hover else home.theme, home.theme_line, 16)
        draw_glyph(painter, self.icon_name, home.theme_ink, badge.center(), px(24))
        words = QRectF(badge.right() + px(16), 0, whole.width() - badge.right() - px(32) - (px(26) if self.seen else 0), whole.height())
        if self.seen:
            draw_glyph(painter, 'fa5s.check', home.calm.link, QPointF(whole.right() - px(26), whole.center().y()), px(16))
        size, room = 18.0, words.width()
        while size > 14 and QFontMetricsF(body_font(size, heavy=True)).horizontalAdvance(self.text()) > room:
            size -= 0.5
        title, note = body_font(size, heavy=True), body_font(15)
        tall, small = QFontMetricsF(title).height(), QFontMetricsF(note).height()
        top = (whole.height() - tall - small - px(5)) / 2
        painter.setPen(QColor(home.ink))
        painter.setFont(title)
        painter.drawText(QRectF(words.left(), top, room, tall), Qt.AlignmentFlag.AlignVCenter,
                         QFontMetricsF(title).elidedText(self.text(), Qt.TextElideMode.ElideRight, room + 1))
        painter.setPen(QColor(home.calm.cell_soft))
        painter.setFont(note)
        painter.drawText(QRectF(words.left(), top + tall + px(5), room, small), Qt.AlignmentFlag.AlignVCenter,
                         QFontMetricsF(note).elidedText(self.line, Qt.TextElideMode.ElideRight, room + 1))
        if self.hasFocus():
            paint_focus(painter, whole.adjusted(px(3), px(3), -px(3), -px(3)), home.ink, 15)
        painter.end()


# ---------------------------------------------------------------- the lines of the film
def clock(ms: int) -> str:
    seconds = max(0, int(ms) // 1000)
    return f'{seconds // 3600}:{seconds % 3600 // 60:02d}:{seconds % 60:02d}' if seconds >= 3600 else f'{seconds // 60}:{seconds % 60:02d}'


class LineRow(AnimatedButton):
    """A caption of the film: when, what; a wrong word struck out with the right one behind it."""

    def __init__(self, start_ms: int, text: str, swap=('', ''), *, colour: str = '', parent=None):
        super().__init__(text, parent)
        self.start_ms, self.swap, self.colour = start_ms, swap, colour
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        for name in ('uiZoomOwnSize', 'flexibleWidth'):
            self.setProperty(name, True)
        self.setProperty('pressMotion', False)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return QSize(px(300), px(44))

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return QSize(px(120), px(44))

    def apply_ui_zoom(self, _factor) -> None:
        self.updateGeometry()
        self.update()

    def _parts(self, width: float, metrics) -> list[tuple[str, str]]:
        """[(plain | wrong | right, words)] that fit ``width``, kept round the first wrong word."""
        text, (wrong, right) = ' '.join(self.text().split()), self.swap
        at = text.find(wrong) if wrong else -1
        if at < 0:
            return [('plain', metrics.elidedText(text, Qt.TextElideMode.ElideRight, width))]
        before, after = text[:at], text[at + len(wrong):]
        used = metrics.horizontalAdvance(wrong) + metrics.horizontalAdvance(right) + 2 * px(8)
        room = max(0.0, width - used)
        head = metrics.elidedText(before, Qt.TextElideMode.ElideLeft, min(metrics.horizontalAdvance(before) + 1, max(room * 0.6, room - metrics.horizontalAdvance(after))))
        tail = metrics.elidedText(after, Qt.TextElideMode.ElideRight, max(0.0, room - metrics.horizontalAdvance(head)))
        return [part for part in (('plain', head), ('wrong', wrong), ('right', right), ('plain', tail)) if part[1]]

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        home, painter = home_colours(), QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        hover = self.underMouse()
        paint_plate(painter, QRectF(self.rect()).adjusted(1, 1, -1, -1), mix(home.calm.cell, home.ink, 0.07) if hover else home.calm.cell,
                    home.calm.line, 13)
        middle, left = self.height() / 2, float(px(14))
        painter.setFont(body_font(14))
        painter.setPen(QColor(home.calm.cell_soft))
        if hover:
            draw_glyph(painter, 'fa5s.play', home.ink, QPointF(left + px(8), middle), px(12))
        else:
            painter.drawText(QRectF(left, 0, px(58), self.height()), Qt.AlignmentFlag.AlignVCenter, clock(self.start_ms))
        left += px(52) if self.start_ms < 3_600_000 else px(64)
        if self.colour:
            painter.setPen(QPen(QColor(home.calm.line), 1))
            painter.setBrush(QColor(self.colour))
            painter.drawEllipse(QPointF(left + px(6), middle), px(6), px(6))
            left += px(20)
        font = body_font(16.5, heavy=True)
        metrics = QFontMetricsF(font)
        painter.setFont(font)
        for kind, words in self._parts(self.width() - left - px(12), metrics):
            wide = metrics.horizontalAdvance(words)
            if kind == 'right':
                mark = QRectF(left + px(4), middle - metrics.height() / 2 + px(1), wide + px(8), metrics.height() - px(2))
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor('#ffe27a' if home.light else '#f7cf4a'))
                painter.drawRoundedRect(mark, px(6), px(6))
                painter.setPen(QColor('#4a3300' if home.light else '#2a1c00'))
                painter.drawText(QRectF(left + px(8), 0, wide + 4, self.height()), Qt.AlignmentFlag.AlignVCenter, words)
                left += wide + px(16)
                continue
            painter.setPen(QColor(home.calm.cell_soft if kind == 'wrong' else home.ink))
            painter.drawText(QRectF(left, 0, wide + 4, self.height()), Qt.AlignmentFlag.AlignVCenter, words)
            if kind == 'wrong':
                painter.setPen(QPen(QColor(home.main.face), max(2, px(2))))
                painter.drawLine(QPointF(left, middle + px(1)), QPointF(left + wide, middle + px(1)))
            left += wide
        if self.hasFocus():
            paint_focus(painter, QRectF(self.rect()).adjusted(px(3), px(3), -px(3), -px(3)), home.ink, 10)
        painter.end()


class HowRow(QWidget):
    """What to press, in order: a real sequence, so it has its number."""

    def __init__(self, number: int, text: str, parent=None):
        super().__init__(parent)
        self.number, self.words = number, text
        policy = QSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)

    def hasHeightForWidth(self) -> bool:  # noqa: N802 - Qt override
        return True

    def heightForWidth(self, width: int) -> int:  # noqa: N802 - Qt override
        return round(max(px(56), text_height(body_font(17), width - px(68), self.words) + px(28)))

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return QSize(px(300), self.heightForWidth(self.width() if self.width() > px(120) else px(420)))

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return QSize(px(120), px(48))

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        home, painter = home_colours(), QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        paint_plate(painter, QRectF(self.rect()).adjusted(1, 1, -1, -1), home.calm.cell, home.calm.line, 13)
        badge = QRectF(px(14), self.height() / 2 - px(13), px(26), px(26))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(home.theme))
        painter.drawEllipse(badge)
        painter.setPen(QColor(home.theme_ink))
        painter.setFont(body_font(15, heavy=True))
        painter.drawText(badge, Qt.AlignmentFlag.AlignCenter, str(self.number))
        painter.setPen(QColor(home.ink))
        painter.setFont(body_font(17))
        room = QRectF(px(52), 0, self.width() - px(66), self.height())
        painter.drawText(room, WRAP | int(Qt.AlignmentFlag.AlignVCenter), together(painter.font(), room.width(), self.words))
        painter.end()


class Says(QWidget):
    """兔白 and what she says about it."""

    def __init__(self, text: str, *, pose: str = 'peer', height: int = 104, parent=None):
        super().__init__(parent)
        from ..design.bunny_mascot import BunnyMascot
        self.words, self.tall = text, height
        self.mascot = BunnyMascot(self, height=px(height), motion='bob')
        self.pose = pose
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)

    def showEvent(self, event):  # noqa: N802 - Qt override
        super().showEvent(event)
        self.mascot.play(self.pose)

    def _bubble(self) -> QRectF:
        left = self.mascot.width() + px(10)
        width = min(self.width() - left, round(QFontMetricsF(body_font(16)).horizontalAdvance(self.words)) + px(38))
        height = max(px(48), text_height(body_font(16), width - px(32), self.words) + px(24))
        return QRectF(left, (self.height() - height) / 2, width, height)

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return QSize(px(300), max(self.mascot.height(), px(self.tall)))

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return QSize(px(160), self.sizeHint().height())

    def resizeEvent(self, event):  # noqa: N802 - Qt override
        super().resizeEvent(event)
        self.mascot.move(0, self.height() - self.mascot.height())

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        if not self.words:
            return
        home, painter, body = home_colours(), QPainter(self), self._bubble()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        shape, tail = QPainterPath(), QPainterPath()
        shape.addRoundedRect(body.adjusted(1, 1, -1, -1), px(15), px(15))
        middle = body.center().y()
        tail.moveTo(body.left() + 2, middle - px(8))
        tail.lineTo(body.left() - px(8), middle)
        tail.lineTo(body.left() + 2, middle + px(8))
        tail.closeSubpath()
        painter.setPen(QPen(QColor(home.calm.line), 1.5))
        painter.setBrush(QColor(home.calm.cell))
        painter.drawPath(shape.united(tail))
        painter.setPen(QColor(home.ink))
        painter.setFont(body_font(16))
        painter.drawText(body.adjusted(px(16), 0, -px(14), 0), WRAP | int(Qt.AlignmentFlag.AlignVCenter), self.words)
        painter.end()


class ChipLine(QWidget):
    """What a button sets up first: an icon and words each, on one line; what does not fit is left out."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.head, self.items = '', ()
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)

    def set_items(self, head: str, items) -> None:
        self.head, self.items = head, tuple(items)
        self.update()

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return QSize(px(300), px(36))

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return QSize(px(100), px(36))

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        home, painter = home_colours(), QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        font, left = body_font(15), 0.0
        head = body_font(15, heavy=True)
        painter.setPen(QColor(home.ink))
        painter.setFont(head)
        painter.drawText(QRectF(0, 0, self.width(), self.height()), Qt.AlignmentFlag.AlignVCenter, self.head)
        left = QFontMetricsF(head).horizontalAdvance(self.head) + px(12)
        metrics = QFontMetricsF(font)
        for icon, words in self.items:
            width = metrics.horizontalAdvance(words) + px(44)
            if left + width > self.width():
                break
            chip = QRectF(left, px(2), width, px(32))
            paint_plate(painter, chip.adjusted(1, 1, -1, -1), home.calm.cell, home.calm.line, 11)
            draw_glyph(painter, icon, home.calm.link, QPointF(chip.left() + px(18), chip.center().y()), px(14))
            painter.setPen(QColor(home.ink))
            painter.setFont(font)
            painter.drawText(QRectF(chip.left() + px(32), chip.top(), width, chip.height()), Qt.AlignmentFlag.AlignVCenter, words)
            left += width + px(8)
        painter.end()


class PictureButton(AnimatedButton):
    """A small picture and words on a thick button: this film, this kind."""

    def __init__(self, parent=None, *, menu: bool = False):
        super().__init__('', parent)
        self.picture, self.menu, self.most = QPixmap(), menu, 300
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        for name in ('uiZoomOwnSize', 'flexibleWidth'):
            self.setProperty(name, True)
        self.setProperty('pressMotion', False)
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)

    def set(self, picture: QPixmap, text: str) -> None:
        self.picture = picture
        self.setText(text)
        self.setToolTip(text)
        self.updateGeometry()
        self.update()

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt override
        words = QFontMetricsF(body_font(16, heavy=True)).horizontalAdvance(self.text())
        return QSize(min(px(self.most), round(words) + px(6 + 56 + 12 + 14 + (20 if self.menu else 0))), px(48))

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return QSize(px(110), px(48))

    def apply_ui_zoom(self, _factor) -> None:
        self.updateGeometry()
        self.update()

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        home, painter = home_colours(), QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        down = px(3) if self.isDown() else 0
        face = home.pill
        if self.underMouse():
            from dataclasses import replace
            face = replace(face, face=brighter(face.face))
        paint_chosen(painter, QRectF(0, down, self.width(), self.height() - down), face, 14, 4 - (3 if down else 0))
        middle = down + (self.height() - px(4)) / 2
        frame = QRectF(px(7), middle - px(16), px(56), px(32))
        if self.picture.isNull():
            draw_glyph(painter, 'fa5s.film', face.ink, frame.center(), px(18))
        else:
            draw_picture(painter, frame, self.picture, 8, self.devicePixelRatioF())
        font = body_font(16, heavy=True)
        right = self.width() - px(12)
        if self.menu:
            draw_glyph(painter, 'fa5s.caret-down', face.ink, QPointF(right - px(6), middle), px(14))
            right -= px(20)
        words = QRectF(frame.right() + px(11), middle - px(22), right - frame.right() - px(11), px(44))
        painter.setFont(font)
        painter.setPen(QColor(face.ink))
        painter.drawText(words, Qt.AlignmentFlag.AlignVCenter,
                         QFontMetricsF(font).elidedText(self.text(), Qt.TextElideMode.ElideRight, words.width() + 2))
        if self.hasFocus():
            paint_focus(painter, QRectF(px(3), down + px(3), self.width() - px(6), self.height() - px(10)), face.ink, 11)
        painter.end()


__all__ = ['AskCard', 'ChipLine', 'FilmPicture', 'HowRow', 'InkText', 'KindCard', 'LineRow', 'PictureButton', 'RecipeCell', 'Says',
           'Sheet', 'StepCard', 'Still', 'balanced', 'clock', 'draw_picture', 'recipe_picture', 'text_height']
