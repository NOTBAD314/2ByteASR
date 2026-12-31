"""How dialogs and in-window cards come and go on Windows: played by the compositor (2026-12-18).

User (2026-12-18): every popup still stutters, and opening AI 識別 from Home first shows a black frame in
the popup's place. "The motion has to be smooth whatever happens; loading can come after."

One path for all of them (``compositor`` plays it, so a busy GUI thread costs no frame):

1. The real window is cloaked the moment it is shown: active, laid out and painting as usual, but not on
   the screen. That was the black frame: the full-size window waiting around the panel that still grew.
2. It paints itself once, still unseen, and its panel (its own colour and corners, with what it shows on it:
   the window's own pixels, 0.3 ms, instead of drawing the whole tree a second time) starts to grow, its dim
   in the same frame. 2026-12-23 (user: the first frame must have the right corners, size and layout): the
   panel used to start empty and got its content 30-150 ms later.
3. What comes later (a list that is read from the disk) blends in on the moving panel and holds nothing up.
4. At rest the real window takes over from the picture in the same frame.

2026-12-23: a card inside the main window (the model pickers, the term library's selector) has no window of
its own to dim behind, so its stage carries the whole scene: the window as it was, the same dim the dialogs
have (``SCRIM_IN``, ``SCRIM_ALPHA``), then the panel. Nothing in it waits for the main window to paint.
A card whose content is not built yet (the first opening) starts with its frame and dim, and its content comes
onto the moving panel when it is made (``ModalHost.open_ahead``, ``PanelFlight.fill``).

Closing runs the other way round, and the dialog's result is delivered at once instead of after the motion.
Where the compositor cannot be used (``usable()``), the painted motions of ``transitions`` remain.
"""
from __future__ import annotations

import logging
import time

from PySide6.QtCore import QEvent, QObject, QPoint, QRect, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPen, QRegion
from PySide6.QtWidgets import QApplication, QWidget

from . import compositor
from . import motion_tokens as tokens

log = logging.getLogger(__name__)

CONTENT_FADE = tokens.Tween(90, tokens.FADE_EASE)       # the content on the moving panel
LANDED_MS = 50                  # the picture stays over the real thing until that has been presented
CONTENT_LATEST_MS = 400         # a window that never reports a paint is drawn once for its picture
SAFETY_MS = 4000                # nothing stays cloaked longer than this, whatever went wrong
WINDOW_RADIUS = 8               # logical px; what Windows 11 rounds a window with
REFRESHES = 2                   # later looks at a window that went on filling while it grew


def usable() -> bool:
    from .transitions import enabled
    return enabled() and compositor.available()


# ------------------------------------------------------------------ pictures
def pixels(widget: QWidget, rect: QRect | None = None) -> QImage:
    """What ``widget``'s window has painted (``rect``: logical, in ``widget``), copied from its backing
    store; drawn anew only where there is none."""
    window = QWidget.window(widget)
    ratio = window.devicePixelRatioF() or 1.0
    area = QRect(QPoint(), widget.size()) if rect is None else rect
    if widget is not window:
        area = QRect(widget.mapTo(window, area.topLeft()), area.size())
    device_area = QRect(round(area.x() * ratio), round(area.y() * ratio),
                        round(area.width() * ratio), round(area.height() * ratio))
    store = window.backingStore()
    # 2026-12-23 (the advanced settings, opened soon after the start, ended the program): until a window has
    # painted once its store has no image, and Qt reads through a null pointer when asked for it.
    painted = store is not None and not store.size().isEmpty()
    device = store.paintDevice() if painted else None
    if isinstance(device, QImage) and not device.isNull() and device.rect().contains(device_area):
        return device.copy(device_area)
    picture = window.grab(area).toImage()
    picture.setDevicePixelRatio(1.0)
    return picture


def rounded(image: QImage, radius: float, border: QColor | None = None) -> QImage:
    """``image`` with round corners (and a one-pixel edge), as Windows shows an opaque window."""
    if radius <= 0 and border is None:
        return image
    image = image.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
    box = QRectF(image.rect())
    inside = QPainterPath()
    inside.addRoundedRect(box, radius, radius)
    outside = QPainterPath()
    outside.addRect(box)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    if border is not None:
        painter.setPen(QPen(border, 1))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(box.adjusted(.5, .5, -.5, -.5), radius, radius)
    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Clear)
    painter.fillPath(outside.subtracted(inside), Qt.GlobalColor.black)
    painter.end()
    return image


def shell(width: int, height: int, radius: float, color, border=None) -> QImage:
    image = QImage(max(1, width), max(1, height), QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(QColor(color))
    return rounded(image, radius, border)


def native_rect(rect: QRect, screen) -> tuple:
    """A global logical rect in desktop pixels (the screens' origins are the same in both)."""
    ratio, origin = screen.devicePixelRatio(), screen.geometry().topLeft()
    return (origin.x() + (rect.x() - origin.x()) * ratio, origin.y() + (rect.y() - origin.y()) * ratio,
            rect.width() * ratio, rect.height() * ratio)


def _screen_rect(widget) -> tuple:
    screen = widget.screen()
    area, ratio = screen.geometry(), screen.devicePixelRatio()
    return area.x(), area.y(), round(area.width() * ratio), round(area.height() * ratio)


def _away(full, origin) -> tuple:
    """Where a panel starts and ends: a little smaller, leaning toward what it came from."""
    x, y, width, height = full
    scale, lean = tokens.DIALOG_START_SCALE, tokens.DIALOG_START_LEAN
    cx, cy = x + width / 2, y + height / 2
    if origin is not None:
        cx += (origin[0] + origin[2] / 2 - cx) * lean
        cy += (origin[1] + origin[3] / 2 - cy) * lean
    else:
        cy += 8
    return cx - width * scale / 2, cy - height * scale / 2, scale


# ------------------------------------------------------------------ what flies
class WindowPanel:
    """A top-level dialog."""

    def __init__(self, dialog):
        self.dialog = dialog
        self.hwnd = int(dialog.winId())
        parent = dialog.parentWidget()
        self.owner = int(QWidget.window(parent).winId()) if parent is not None else 0
        self.above = None                                       # on top of everything of its owner
        self.framed = not bool(dialog.windowFlags() & Qt.WindowType.FramelessWindowHint)

    def alive(self) -> bool:
        from shiboken6 import isValid
        return isValid(self.dialog) and not getattr(self.dialog, '_motion_delete_pending', False)

    def visible(self) -> bool:
        return self.alive() and self.dialog.isVisible()

    def watched(self):
        return self.dialog

    def screen_rect(self):
        return _screen_rect(self.dialog)

    def rect(self) -> tuple:
        return compositor.window_rect(self.hwnd, visible=True) if self.framed \
            else compositor.window_rect(self.hwnd, inside=True)

    def shape(self):
        """``(x, y, width, height, radius, colour, border)`` of the panel inside ``rect()``, or None."""
        dialog, ratio = self.dialog, self.dialog.devicePixelRatioF() or 1.0
        fill = QColor(getattr(dialog, '_theme_fill', '') or dialog.palette().color(dialog.backgroundRole()))
        _x, _y, width, height = self.rect()
        chrome = self._chrome()
        if chrome is not None:
            from ..app.ui_zoom import px
            inner = chrome.content_rect()
            return (round(inner.x() * ratio), round(inner.y() * ratio), round(inner.width() * ratio),
                    round(inner.height() * ratio), px(chrome.radius) * ratio if chrome.margin() else 0, fill, None)
        if dialog.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground):
            return None                                         # it draws its own outline: only it knows
        return 0, 0, width, height, self._radius() * ratio, fill, self._border()

    def _chrome(self):
        from ..app.rounded_window import RoundedWindow
        return next((child for child in self.dialog.children() if isinstance(child, RoundedWindow)), None)

    def _radius(self) -> int:
        from .popup_corners import REGION_RADIUS, _windows_supports_rounding
        if not _windows_supports_rounding():
            return 0 if self.framed else REGION_RADIUS
        return WINDOW_RADIUS if self.framed or getattr(self.dialog, '_native_rounding_applied', False) else 0

    def _border(self):
        if not getattr(self.dialog, '_native_rounding_applied', False):
            return None
        from .main_ui_dialogs import _active_theme
        return QColor(_active_theme().border)

    def picture(self) -> QImage:
        if self.framed:
            image = compositor.window_image(self.hwnd)
            if image is not None:
                return rounded(image, self._radius() * (self.dialog.devicePixelRatioF() or 1.0))
        image = pixels(self.dialog)
        if self.dialog.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground):
            return image
        return rounded(image, self._radius() * (self.dialog.devicePixelRatioF() or 1.0), self._border())

    def paint(self):
        """Its first paint, before it is seen."""
        self.dialog.repaint()

    def conceal(self):
        compositor.cloak(self.hwnd, True)

    def reveal(self):
        compositor.cloak(self.hwnd, False)


class CardPanel:
    """A card inside the main window (``ModalHost``)."""

    framed = False

    def __init__(self, card):
        self.dialog = card
        self.window = QWidget.window(card)
        self.hwnd = int(self.window.winId())
        self.owner = self.above = self.hwnd                     # right over the main window, under its dialogs

    def alive(self) -> bool:
        from shiboken6 import isValid
        return isValid(self.dialog)

    def visible(self) -> bool:
        return self.alive() and self.dialog.isVisible()

    def watched(self):
        return self.dialog

    def screen_rect(self):
        return _screen_rect(self.window)

    def rect(self) -> tuple:
        x, y, _w, _h = compositor.window_rect(self.hwnd, inside=True)
        ratio = self.window.devicePixelRatioF() or 1.0
        at = self.dialog.mapTo(self.window, QPoint())
        left, top = round(at.x() * ratio), round(at.y() * ratio)
        return (x + left, y + top, round(self.dialog.width() * ratio), round(self.dialog.height() * ratio))

    def radius(self) -> float:
        from .tokens import RADIUS_SCALE                        # as surface_qss draws the card
        corner = 28 if self.dialog.property('chrome') == 'bare' else RADIUS_SCALE['modal']
        return corner * (self.window.devicePixelRatioF() or 1.0)

    def shape(self):
        from .main_ui_dialogs import _active_theme
        theme = _active_theme()
        _x, _y, width, height = self.rect()
        return 0, 0, width, height, self.radius(), QColor(theme.surface), QColor(theme.border)

    def picture(self) -> QImage:
        # Masked away in the window: drawn for this. 2026-12-23 (user: the picker's four corners are square for
        # about a second): ``grab()`` first fills the whole rectangle with the palette's window colour, so
        # cream corners stuck out around the round card until the real one took over. Nothing is under it here.
        card, ratio = self.dialog, self.window.devicePixelRatioF() or 1.0
        image = QImage(max(1, round(card.width() * ratio)), max(1, round(card.height() * ratio)),
                       QImage.Format.Format_ARGB32_Premultiplied)
        image.setDevicePixelRatio(ratio)
        image.fill(Qt.GlobalColor.transparent)
        flags = QWidget.RenderFlag.DrawChildren | QWidget.RenderFlag.IgnoreMask
        card.render(image, QPoint(), QRegion(), flags)
        image.setDevicePixelRatio(1.0)
        return rounded(image, self.radius())                    # a child that paints into a corner, too

    def paint(self):
        from .ui_motion import flush_layout_requests
        flush_layout_requests()                                 # laid out for good; ``picture`` draws it

    def conceal(self):
        # Shown, laid out and answering to the program as always, but painting nothing.
        self.dialog.setMask(QRegion(-9, -9, 1, 1))

    def reveal(self):
        self.dialog.clearMask()
        self.dialog.repaint()


# ------------------------------------------------------------------ the flight
class PanelFlight(QObject):
    """One panel growing in, or shrinking out. ``retired`` is called when nothing of it is left."""

    def __init__(self, panel, retired=None):
        super().__init__(QApplication.instance())
        self.setObjectName('panelFlight')
        self.panel = panel
        self.retired = retired
        self.stage = None
        self.group = None
        self.scene = None                   # the window under a card as it was, held until the card has landed
        self.dim = None
        self.dim_alpha = 0.0
        self.starts = []                    # what begins in the same frame (a dialog's dim)
        self.replaces = None                # the motion of the same panel that still runs the other way
        panel.dialog.__dict__['_panel_flight'] = self
        self.opening = True
        self.full = panel.rect()
        self.away = None
        self.content = False
        self._dirty = False
        self._painted = False
        self._looks = 0
        self._ends = 0.0                    # perf_counter when everything on it is at rest
        self._over = False
        self._land_timer = QTimer(self, singleShot=True, timerType=Qt.TimerType.PreciseTimer)
        self._land_timer.timeout.connect(self._land)
        self._safety = QTimer(self, singleShot=True)
        self._safety.timeout.connect(self.finish)

    # ------------------------------------------------ opening
    def _mine(self) -> bool:
        """No later motion has taken this panel over: a late timer of an older one must not show or hide it."""
        from shiboken6 import isValid
        dialog = self.panel.dialog
        return isValid(dialog) and dialog.__dict__.get('_panel_flight') is self

    def place(self):
        """Where its picture is now: ``(x, y, scale, opacity)`` in desktop pixels, or None."""
        if self.stage is None or self.group is None:
            return None
        left, top = self.stage.rect[:2]
        now = self.group.now
        return now('x') + left, now('y') + top, now('sx'), now('opacity')

    def dimmed(self) -> float:
        return 0.0 if self.dim is None or self.stage is None else self.dim.now('opacity')

    def _begin_together(self):
        starts, self.starts = self.starts, []
        for start in starts:
            start()

    def guard(self):
        """From here on the window comes back by itself, whatever fails."""
        self._safety.start(SAFETY_MS)

    def open(self, origin=None, *, under=None, dim=None) -> bool:
        """Start growing now. ``origin``: the pressed control in desktop pixels. ``under``: a picture of the
        window below as it was, and where; ``dim``: ``(colour, opacity)`` over it. Both stay until the card has
        landed in the window, which paints the same dim by then."""
        before, self.replaces = self.replaces, None
        begun = before.place() if before is not None else None
        self.guard()                                # before it is hidden: whatever fails below, it comes back
        try:
            self.panel.conceal()
            self.stage = compositor.Stage.acquire(self.panel.owner, self.panel.screen_rect(), above=self.panel.above)
            if self.stage is None:
                raise OSError('no stage')
            image = None
            if self.panel.visible():
                self.panel.paint()
                image = self.panel.picture()
            self.full = self.panel.rect()
            if image is not None and (image.width(), image.height()) != tuple(self.full[2:]) and not self.panel.framed:
                image = None                                    # its first paint gave it another size: look again
            self.away = _away(self.full, origin)
            if under is not None:
                behind, (x, y) = under
                x, y = x - self.stage.rect[0], y - self.stage.rect[1]
                self.scene = self.stage.picture(behind).put(x=x, y=y)
                if dim is not None:
                    color, self.dim_alpha = QColor(dim[0]), float(dim[1])
                    color.setAlpha(255)
                    level = before.dimmed() if before is not None else 0.0
                    self.dim = self.stage.fill(color, behind.width(), behind.height()).put(x=x, y=y)
                    self.dim.play(tokens.SCRIM_IN, opacity=(level, self.dim_alpha))
                    self._ends = time.perf_counter() + tokens.SCRIM_IN.ms / 1000
            shape = self.panel.shape()
            if shape is not None or image is not None:
                if begun is None:
                    self._grow(shape)
                else:                                           # it was still leaving: turn around where it is
                    left, top = self.stage.rect[:2]
                    self._grow(shape, (begun[0] - left, begun[1] - top, begun[2]))
                    self.group.play(tokens.DIALOG_FADE_IN, opacity=(begun[3], 1.0))
            if image is not None:
                self.group.picture(image)
                self.content = True
            self._begin_together()
            self.stage.show()
            if before is not None:
                before.finish()
        except Exception:                           # its whole first paint runs in here, with every widget's own code
            log.exception('a panel opens without its motion')
            if before is not None:
                before.finish()
            self.finish()
            return False
        watched = self.panel.watched()
        watched.installEventFilter(self)
        if self.content:
            pass
        elif isinstance(self.panel, CardPanel):
            QTimer.singleShot(0, self, self._look)
        else:
            QTimer.singleShot(CONTENT_LATEST_MS, self, self._look)
        self._schedule()
        return True

    def fill(self) -> bool:
        """The content of a card whose frame went ahead of it (``ModalHost.open_ahead``) onto the moving panel."""
        if self._over or self.stage is None:
            return False
        if not self.content:
            self.panel.paint()
            self._look()
        return not self._over

    def _grow(self, shape, start=None, tween=None):
        x, y, width, height = self.full
        left, top = self.stage.rect[:2]
        self.group = self.stage.group(width, height)
        if start is None:
            ax, ay, scale = self.away
            start = (ax - left, ay - top, scale)
            self.group.play(tokens.DIALOG_FADE_IN, opacity=(0.0, 1.0))
        tween = tween or tokens.DIALOG_OPEN
        self.group.play(tween, x=(start[0], x - left), y=(start[1], y - top), scale=(start[2], 1.0))
        if shape is not None:
            sx, sy, sw, sh, radius, color, border = shape
            self.group.picture(shell(sw, sh, radius, color, border)).put(x=sx, y=sy)
        self._ends = max(self._ends, time.perf_counter() + tween.ms / 1000)

    def eventFilter(self, watched, event):  # noqa: N802 - Qt override
        if self._over or not self.opening:
            return False
        kind = event.type()
        if kind in (QEvent.Type.Paint, QEvent.Type.UpdateRequest):
            self._dirty = True
            if not self._painted and not self.content and kind == QEvent.Type.Paint:
                self._painted = True
                QTimer.singleShot(0, self, self._look)          # once this paint is complete
        elif kind in (QEvent.Type.Resize, QEvent.Type.Move):
            QTimer.singleShot(0, self, self._follow)            # some windows settle their size after showing
        return False

    def _look(self):
        """The window's own pixels onto the moving panel."""
        if self._over or not self.opening or not self.panel.visible() or (self.content and not self._looks):
            return
        try:
            self._follow()
            image = self.panel.picture()
            self._dirty = False
            fade = CONTENT_FADE
            if self.group is None:                              # no panel of its own to start with
                self._grow(None)
                fade = None
            layer = self.group.picture(image)
            if fade is not None:
                layer.play(fade, opacity=(0.0, 1.0))
                self._ends = max(self._ends, time.perf_counter() + fade.ms / 1000)
            self.content = True
            self.stage.commit()
        except Exception:                                       # the real window is hidden until this ends
            log.exception('a panel lands without its picture')
            self.finish()
            return
        self._schedule()

    def _follow(self):
        """The window changed its size or place while it grew: go to the new one from here."""
        if self._over or not self.opening or not self.panel.visible():
            return
        new = self.panel.rect()
        if new == self.full or self.stage is None:
            return
        old, self.full = self.full, new
        if self.group is None:
            return
        try:
            group, left = self.group, max(0.0, self._ends - time.perf_counter()) * 1000
            width, height = old[2] * group.now('sx'), old[3] * group.now('sy')
            cx, cy = group.now('x') + width / 2, group.now('y') + height / 2
            scale = min(width / max(1, new[2]), height / max(1, new[3]))
            opacity = group.now('opacity')
            shape = self.panel.shape()
            self._grow(shape, (cx - new[2] * scale / 2, cy - new[3] * scale / 2, scale),
                       tokens.Tween(max(120, round(left)), tokens.DIALOG_OPEN.ease))
            if opacity < 1.0:
                self.group.play(tokens.DIALOG_FADE_IN, opacity=(opacity, 1.0))
            self.stage.drop(group)
            self.stage.commit()
        except OSError:
            self.finish()
            return
        if self.content:
            self.content, self._looks = False, 0
            QTimer.singleShot(0, self, self._look)
        self._schedule()

    def _schedule(self):
        self._land_timer.start(max(1, round((self._ends - time.perf_counter()) * 1000) + 8))

    def _land(self):
        if self._over:
            return
        if not self.opening:
            self.finish()
            return
        if not self.panel.visible():
            self.finish()
            return
        if not self.content:                                    # still building: the panel waits for it
            if self._painted or isinstance(self.panel, CardPanel):
                self._look()
            else:
                self._land_timer.start(16)
            return
        if self._dirty and self._looks < REFRESHES:             # it went on filling: blend, do not cut
            self._looks += 1
            self._look()
            return
        self._reveal()

    def _reveal(self):
        """The real thing is on the screen again, in the same frame as the picture goes."""
        self._unwatch()
        stage, self.stage = self.stage, None
        self._over = True
        self._safety.stop()
        try:
            if self._mine():
                self.panel.reveal()
        finally:
            # Same pixels: the picture stays on top until the window has surely been presented. Only a window
            # with its own soft shadow changes over at once (two shadows on each other would show).
            if isinstance(self.panel, CardPanel) or not self.panel.dialog.testAttribute(
                    Qt.WidgetAttribute.WA_TranslucentBackground):
                QTimer.singleShot(LANDED_MS, self, lambda: (stage.release(), self._gone()))
            else:
                try:
                    self.group.put(opacity=0.0)
                    stage.commit()
                except OSError:
                    pass
                QTimer.singleShot(LANDED_MS, self, lambda: (stage.release(), self._gone()))

    # ------------------------------------------------ closing
    def close(self, origin=None) -> bool:
        """The panel shrinks away; call while the window is still on the screen. It may hide right after."""
        self.opening = False
        self.away = _away(self.full, origin)
        left = None
        try:
            if self.stage is None:
                self.full = self.panel.rect()
                self.away = _away(self.full, origin)
                image = self.panel.picture()
                self.stage = compositor.Stage.acquire(self.panel.owner, self.panel.screen_rect(),
                                                      above=self.panel.above)
                if self.stage is None:
                    raise OSError('no stage')
                left = self.stage.rect
                self.group = self.stage.group(self.full[2], self.full[3])
                self.group.picture(image)
                self.group.put(x=self.full[0] - left[0], y=self.full[1] - left[1], opacity=0.0)
                self.stage.show()
                self.stage.device.wait()                        # its picture is ready before the window goes
                self.group.put(opacity=1.0)
            left = self.stage.rect
            if self.group is None:                              # closed before anything was to be seen
                self.finish()
                return True
            ax, ay, scale = self.away
            self.group.play(tokens.DIALOG_OUT, x=ax - left[0], y=ay - left[1], scale=scale, opacity=0.0)
            if self.dim is not None:
                self.dim.play(tokens.SCRIM_OUT, opacity=0.0)
            self.stage.commit()
            self.panel.conceal()
        except OSError:
            log.exception('a panel closes without its motion')
            self.finish()
            return False
        self._unwatch()
        self._ends = time.perf_counter() + tokens.DIALOG_OUT.ms / 1000
        self._safety.start(SAFETY_MS)
        self._land_timer.start(tokens.DIALOG_OUT.ms + 24)
        return True

    # ------------------------------------------------ the end
    def _unwatch(self):
        from shiboken6 import isValid
        watched = self.panel.watched()
        if isValid(watched):
            watched.removeEventFilter(self)

    def finish(self):
        """Nothing of the motion is left, and the real thing is where it belongs."""
        if self._over:
            return
        self._over = True
        self._land_timer.stop()
        self._safety.stop()
        self._unwatch()
        before, self.replaces = self.replaces, None
        if before is not None:
            before.finish()
        try:
            self._begin_together()                              # a dim never waits for a motion that is not coming
        except Exception:
            log.exception('the dim did not start with its panel')
        if self.panel.alive() and self._mine():
            try:
                self.panel.reveal()
            except (OSError, RuntimeError):
                pass
        stage, self.stage = self.stage, None
        if stage is not None:
            stage.release()
        self._gone()

    def _gone(self):
        if self._mine():
            del self.panel.dialog.__dict__['_panel_flight']
        retired, self.retired = self.retired, None
        if retired is not None:
            retired(self)
        self.deleteLater()

    def flying(self) -> bool:
        return not self._over


# ------------------------------------------------------------------ the card inside the main window
def window_picture(window, *, video=False):
    """The window's inside as painted, and where that is on the desktop. ``video``: with a surface Qt does not
    draw (the film) in it, only the desktop has the whole picture; None when that cannot be had."""
    x, y, _w, _h = compositor.window_rect(int(window.winId()), inside=True)
    if video:
        from .transitions import _desktop_pixels
        seen = _desktop_pixels(window)
        if seen is None or seen.isNull():
            return None
        image = seen.toImage()
        image.setDevicePixelRatio(1.0)
        return image, (x, y)
    return pixels(window), (x, y)


class CardLeaving(QObject):
    """An in-window card goes: the window is held as a picture while Qt removes the card and its dim under
    it; then the card shrinks and the dim lifts over the window as it is now.

    A card closed while it still opens does not come here: ``PanelFlight.close`` turns its motion around."""

    def __init__(self, card, color, alpha: float):
        super().__init__(QApplication.instance())
        self.panel = CardPanel(card)
        self.color = QColor(color)
        self.alpha = alpha
        window = QWidget.window(card)
        self.full = self.panel.rect()
        self.client = compositor.window_rect(int(window.winId()), inside=True)
        self.image = rounded(pixels(card), self.panel.radius())
        self.stage = compositor.Stage.acquire(self.panel.owner, self.client, above=self.panel.above)
        if self.stage is None:
            raise OSError('no stage')
        self.held = self.stage.picture(pixels(window))
        self.group = self.dim = self.retired = None
        self.stage.show()
        self.stage.device.wait()

    def go(self, *, dim: bool):
        stage, (left, top, width, height) = self.stage, self.client
        try:
            if dim:
                fill = QColor(self.color)
                fill.setAlpha(255)
                self.dim = stage.fill(fill, width, height)
                self.dim.play(tokens.SCRIM_OUT, opacity=(self.alpha, 0.0))
            x, y, _w, _h = self.full
            ax, ay, scale = _away(self.full, None)
            self.group = stage.picture(self.image)
            self.group.play(tokens.DIALOG_OUT, x=(x - left, ax - left), y=(y - top, ay - top),
                            scale=(1.0, scale), opacity=(1.0, 0.0))
            stage.drop(self.held)
            stage.commit()
        except OSError:
            self.finish()
            return
        QTimer.singleShot(max(tokens.SCRIM_OUT.ms, tokens.DIALOG_OUT.ms) + 24, self, self.finish)

    place, dimmed = PanelFlight.place, PanelFlight.dimmed       # a card opened again starts from here

    def finish(self):
        stage, self.stage = self.stage, None
        if stage is not None:
            stage.release()
            retired, self.retired = self.retired, None
            if retired is not None:
                retired(self)
            self.deleteLater()


__all__ = ['CardLeaving', 'CardPanel', 'PanelFlight', 'WindowPanel', 'native_rect', 'pixels', 'rounded', 'usable',
           'window_picture']
