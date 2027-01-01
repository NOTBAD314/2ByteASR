"""The painted parts of the plate look: flat frames, buttons with a side, the chosen one (2026-12-20).

User (design rounds 7 - 10): the big frames lie flat with a fine line round them; only what can be pressed,
and what is chosen, has a side. A pressed button goes down at once until its side is gone, stays down long
enough to be seen and comes back. A style sheet knows no shadow under a button and no 1.5 px line, so these
are painted. The colours come from ``design/home_colours`` (one set per theme, and a quiet one for
主题装饰「无」).

Sizes are plain px. The home page follows the interface zoom: ``app/home_paint`` gives the same classes its
own ``px``. The export page lives in the Studio, which the zoom leaves alone.
"""
from __future__ import annotations

import time
from functools import lru_cache

from PySide6.QtCore import QEasingCurve, QEvent, QPointF, QRectF, QSize, Qt, QTimer, QVariantAnimation
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QApplication, QFrame, QSizePolicy

from ..i18n import current_language
from .home_colours import Face, HomeColours, Plate, home_colours, mix
from .ui_motion import reduced_motion
from .ui_widgets import AnimatedButton

FRAME_RADIUS, CARD_RADIUS, FRAME_LINE = 24, 13, 1.5
DOWN_MS, HOLD_MS, UP_MS = 30, 120, 100      # pressing: down at once, seen, back


def own_size(value: float) -> int:
    return max(1, round(float(value)))


# ---- small helpers ------------------------------------------------------------
def brighter(colour: str, amount: float = 1.05) -> str:
    """The hover colour: a little brighter, its hue kept."""
    return "#" + "".join(f"{min(255, round(int(colour[i:i + 2], 16) * amount)):02x}" for i in (1, 3, 5))


def plain_font(size: int, *, heavy: bool = False, playful: bool = False) -> QFont:
    """The interface face at ``size`` real px; heavy = the bundled 思源黑体 Heavy."""
    app = QApplication.instance()
    if app is not None and '_native_style' in app.__dict__:
        # A card can measure and draw the same face hundreds of times during
        # layout. Clients mutate their returned font (e.g. model name hinting).
        return QFont(_native_font(size, heavy, playful, current_language() if heavy else ''))
    return _make_font(size, heavy, playful)


@lru_cache(maxsize=256)
def _native_font(size, heavy, playful, language):
    return _make_font(size, heavy, playful)


def _make_font(size, heavy, playful):
    from .typography import application_font, heavy_font, playful_font
    font = application_font()
    if playful:
        font = playful_font(font)
    elif heavy:
        heavy_font(font)
        if current_language() not in ("zh", "zh-Hant", "ja"):
            font.setHintingPreference(QFont.HintingPreference.PreferNoHinting)      # it closes the dot of an i
    font.setPixelSize(max(8, size))
    return font


@lru_cache(maxsize=512)
def _glyph(name: str, colour: str, device_px: int) -> QPixmap:
    # The plate uses monochrome, solid-colour font icons. Keep one coverage
    # mask per physical size and colour it without shaping the same glyph
    # again. Other fonts, transparent ink and the classic path still use QTA.
    if (isinstance(name, str) and name.startswith(('fa5s.', 'mdi6.')) and device_px <= 256
            and colour != '#ffffff' and '_native_style' in QApplication.instance().__dict__):
        ink = QColor(colour)
        if ink.isValid() and ink.alpha() == 255:
            picture = QPixmap(_glyph(name, '#ffffff', device_px))
            if not picture.isNull():
                with QPainter(picture) as paint:
                    paint.setCompositionMode(QPainter.CompositionMode_SourceIn)
                    paint.fillRect(picture.rect(), ink)
                return picture
    import qtawesome as qta
    return qta.icon(name, color=colour).pixmap(QSize(device_px, device_px), 1.0)


def glyph(name: str, colour: str, size: float, ratio: float = 1.0) -> QPixmap:
    """An icon of ``size`` real px in ``colour``, sharp on this screen."""
    picture = QPixmap(_glyph(name, colour, max(1, round(size * ratio))))
    picture.setDevicePixelRatio(ratio)
    return picture


def draw_glyph(painter: QPainter, name: str, colour: str, centre: QPointF, size: float) -> None:
    picture = glyph(name, colour, size, painter.device().devicePixelRatioF())
    side = picture.deviceIndependentSize()
    painter.drawPixmap(QPointF(centre.x() - side.width() / 2, centre.y() - side.height() / 2), picture)


def seen_through(colour: str, ink: str) -> QColor:
    """``colour`` as a frame's ground: see-through on the user's own picture, solid on every other theme."""
    from .picture_theme import card_alpha, choice_of
    from .theme_manager import theme_key
    ground, choice = QColor(colour), choice_of(theme_key())
    if choice is not None:
        ground.setAlphaF(card_alpha(choice, colour, ink))
    return ground


def paint_plate(painter: QPainter, rect: QRectF, ground: QColor | str, line: str, radius: float = FRAME_RADIUS,
                width: float = FRAME_LINE) -> None:
    """A flat frame: one ground, one fine line. ``radius`` and ``width`` are real px."""
    half = width / 2
    painter.setPen(QPen(QColor(line), width))
    painter.setBrush(QColor(ground))
    painter.drawRoundedRect(rect.adjusted(half, half, -half, -half), radius - half, radius - half)


def paint_chosen(painter: QPainter, rect: QRectF, face: Face, radius: float, depth: float = 3) -> None:
    """The chosen one of a row: its face with a side of ``depth`` real px inside the same rectangle."""
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(face.side))
    painter.drawRoundedRect(rect, radius, radius)
    painter.setBrush(QColor(face.face))
    painter.drawRoundedRect(rect.adjusted(0, 0, 0, -depth), radius, radius)


def paint_focus(painter: QPainter, rect: QRectF, colour: str, radius: float, inset: float = 3) -> None:
    painter.setPen(QPen(QColor(colour), 2))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawRoundedRect(rect.adjusted(inset, inset, -inset, -inset), max(2, radius - inset), max(2, radius - inset))


# ---- frames --------------------------------------------------------------------
class PlateMixin:
    """Paints the widget's own rectangle as a plate. ``plate_kind``: work, calm or theme."""

    plate_kind = "calm"
    px = staticmethod(own_size)

    def plate_colours(self) -> tuple[str, str, str]:
        """(ground, line, ink on it)"""
        home = home_colours()
        if self.plate_kind == "theme":
            return home.theme, home.theme_line, home.theme_ink
        plate: Plate = home.work if self.plate_kind == "work" else home.calm
        return plate.ground, plate.line, home.ink

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        ground, line, ink = self.plate_colours()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        paint_plate(painter, QRectF(self.rect()), seen_through(ground, ink), line, self.px(FRAME_RADIUS),
                    FRAME_LINE * self.px(100) / 100)
        painter.end()


class PlateFrame(PlateMixin, QFrame):
    def __init__(self, kind: str = "calm", parent=None):
        super().__init__(parent)
        self.plate_kind = kind


# ---- buttons --------------------------------------------------------------------
class ThickButton(AnimatedButton):
    """A button with a side, on one of the faces of ``home_colours``.

    ``role`` names a ``Face`` of ``HomeColours``. The icon is whatever ``install_themed_icon`` gave the
    button, drawn in the face's icon colour. It keeps its place and its size while it goes down.
    """

    px = staticmethod(own_size)      # a page that follows the interface zoom scales its sizes here

    def __init__(self, text: str = "", parent=None, *, role: str = "main", height: int = 46, depth: int = 5,
                 radius: float = CARD_RADIUS, size: float = 16, pad: int = 18, width: int = 0, playful: bool = False,
                 ground: str = "calm"):
        super().__init__(text, parent)
        self.role, self.face_height, self.side_height, self.radius = role, height, depth, radius
        self.text_size, self.pad, self.least_width, self.playful, self.ground = size, pad, width, playful, ground
        self.ring = ""
        self._travel = 0.0           # 0 up, 1 down until the side is gone
        self._pressed_at = 0.0
        self.setProperty("thick", True)
        self.setProperty("pressMotion", False)      # it has its own way of going down
        self.setProperty("uiZoomOwnSize", True)
        self.setProperty("flexibleWidth", True)
        self.setSizePolicy(QSizePolicy.Policy.Fixed if not width else QSizePolicy.Policy.Preferred,
                           QSizePolicy.Policy.Fixed)
        self._move = QVariantAnimation(self)
        self._move.valueChanged.connect(self._set_travel)
        self._hold = QTimer(self)
        self._hold.setSingleShot(True)
        self._hold.timeout.connect(self._rise)
        self.pressed.connect(self._go_down)
        self.released.connect(self._come_back)

    # -- sizes
    def icon_name(self) -> str:
        spec = self.property("_themed_icon")
        return str(spec[0]) if spec else ""

    def text_font(self) -> QFont:
        return plain_font(self.px(self.text_size), heavy=True, playful=self.playful)

    def _content_width(self, text: str) -> float:
        width = QFontMetricsF(self.text_font()).horizontalAdvance(text) if text else 0
        if self.icon_name():
            width += self.px(self.text_size + 1) + (self.px(8) if text else 0)
        return width

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt override
        width = max(self.px(self.least_width), round(self._content_width(self.text()) + 2 * self.px(self.pad)) + 1)
        return QSize(width, self.px(self.face_height) + self.px(self.side_height))

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt override
        if self.sizePolicy().horizontalPolicy() == QSizePolicy.Policy.Fixed:
            return self.sizeHint()
        # A wide button gives up its spare room first, never its words.
        hint = self.sizeHint()
        return QSize(min(hint.width(), round(self._content_width(self.text())) + 2 * self.px(12) + 2), hint.height())

    def apply_ui_zoom(self, _factor) -> None:
        self.updateGeometry()
        self.update()

    # -- going down and coming back
    def _set_travel(self, value) -> None:
        self._travel = float(value)
        self.update()

    def _glide(self, end: float, ms: int) -> None:
        self._move.stop()
        if reduced_motion() or not self.isVisible():
            self._set_travel(end)
            return
        self._move.setDuration(ms)
        self._move.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._move.setStartValue(self._travel)
        self._move.setEndValue(end)
        self._move.start()

    def _go_down(self) -> None:
        self._pressed_at = time.perf_counter()
        self._hold.stop()
        self._travel = max(self._travel, 0.6)
        self._glide(1.0, DOWN_MS)
        self.repaint()      # what the click does may keep the window busy: show the press first

    def _come_back(self) -> None:
        left = HOLD_MS - (time.perf_counter() - self._pressed_at) * 1000
        if left > 0 and not reduced_motion():
            self._hold.start(round(left))
        else:
            self._rise()

    def _rise(self) -> None:
        if not self.isDown():
            self._glide(0.0, UP_MS)

    def hideEvent(self, event):  # noqa: N802 - Qt override
        self._hold.stop()
        self._move.stop()
        self._travel = 0.0
        super().hideEvent(event)

    # -- painting
    def enterEvent(self, event):  # noqa: N802 - Qt override
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):  # noqa: N802 - Qt override
        self.update()
        super().leaveEvent(event)

    def changeEvent(self, event):  # noqa: N802 - Qt override
        super().changeEvent(event)
        if event.type() in (QEvent.Type.EnabledChange, QEvent.Type.StyleChange):
            self.update()

    def setText(self, text: str) -> None:  # noqa: N802 - Qt override
        super().setText(text)
        self.updateGeometry()

    def _ground(self, home: HomeColours) -> str:
        return {"theme": home.theme, "window": home.window, "header": home.header, "work": home.work.ground,
                }.get(self.ground, home.calm.ground)

    def base_face(self, home: HomeColours) -> Face:
        return getattr(home, self.role)

    def _face(self, home: HomeColours) -> Face:
        face = self.base_face(home)
        if not self.isEnabled():
            # Nothing to press yet: paler, but as thick and as heavy as before. Without its side and with
            # faint words it read as a thin strip (user, 2026-12-21).
            behind = self._ground(home)
            ground = mix(face.face, behind, 0.3)
            ink = mix(face.ink, ground, 0.1)
            return Face(ground, ink, mix(face.side, behind, 0.34) if face.side else "", ink)
        if self.isDown():
            return face
        return Face(brighter(face.face), face.ink, face.side, face.icon) if self.underMouse() else face

    def face_rect(self) -> QRectF:
        return QRectF(0, self._travel * self.px(self.side_height), self.width(), self.height() - self.px(self.side_height))

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        home = home_colours()
        face = self._face(home)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        rect = self.face_rect()
        radius = min(self.px(self.radius), rect.height() / 2)
        if face.side and self._travel < 1:
            painter.setBrush(QColor(face.side))
            painter.drawRoundedRect(rect.translated(0, (1 - self._travel) * self.px(self.side_height)), radius, radius)
        painter.setBrush(QColor(face.face))
        painter.drawRoundedRect(rect, radius, radius)
        if self.ring and self.isEnabled():
            painter.setPen(QPen(QColor(self.ring), self.px(2.5)))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            inset = self.px(2.5) / 2
            painter.drawRoundedRect(rect.adjusted(inset, inset, -inset, -inset), radius - inset, radius - inset)
        if self.hasFocus():
            paint_focus(painter, rect, face.ink, radius, self.px(3))
        self._paint_words(painter, rect, face)
        painter.end()

    def _places(self, rect: QRectF) -> tuple:
        """(words that fit, left edge, icon side, gap) of the centred content."""
        return self._measure_content(rect, QFontMetricsF(self.text_font()), self.icon_name())[:4]

    def _measure_content(self, rect, metrics, name):
        text = self.text().replace("&", "")
        side = self.px(self.text_size + 1) if name else 0
        gap = self.px(8) if name and text else 0
        room = rect.width() - 2 * min(self.px(self.pad), self.px(12)) - side - gap
        text = metrics.elidedText(text, Qt.TextElideMode.ElideRight, room) if text else ""
        advance = metrics.horizontalAdvance(text)
        return text, rect.center().x() - (side + gap + advance) / 2, side, gap, advance

    # 兔白 turns a gear and borrows a book (``design/bunny_button_fx.py``): the icon is drawn here, so
    # she asks where it is and how far it is turned; without an icon of its own the place stays empty.
    icon_turn = 0.0

    def turn_icon(self, degrees: float) -> None:
        self.icon_turn = float(degrees)
        self.update()

    def icon_spot(self) -> QPointF:
        rect = self.face_rect()
        _text, left, side, _gap = self._places(rect)
        return QPointF(left + side / 2, rect.center().y())

    def _paint_words(self, painter: QPainter, rect: QRectF, face: Face) -> None:
        font = self.text_font()
        painter.setFont(font)
        metrics = QFontMetricsF(font)
        name = self.icon_name()
        text, left, side, gap, advance = self._measure_content(rect, metrics, name)
        if name and not self.icon().isNull():
            painter.save()
            painter.translate(left + side / 2, rect.center().y())
            painter.rotate(self.icon_turn)
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, bool(self.icon_turn))
            draw_glyph(painter, name, face.icon or face.ink, QPointF(0, 0), side)
            painter.restore()
        if text:
            painter.setPen(QColor(face.ink))
            painter.drawText(QRectF(left + side + gap, rect.top(), advance + 4, rect.height()),
                             Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, text)


__all__ = ["CARD_RADIUS", "FRAME_LINE", "FRAME_RADIUS", "PlateFrame", "PlateMixin", "ThickButton", "brighter", "draw_glyph",
           "glyph", "own_size", "paint_chosen", "paint_focus", "paint_plate", "plain_font", "seen_through"]
