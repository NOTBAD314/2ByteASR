"""The main window's page switches played by the compositor (2026-12-23).

User (2026-12-23): opening the recognition history or the model workshop sometimes shows a black edge, the
picture does not follow the animation, and content is filled in only after it; the AI proofreading page has no
opening motion at all, it just flashes in.

``PageHold`` drew every frame of the push in the main window: whatever the GUI thread did next (the page's
own checks, a scan, garbage) cost frames, and the strip the page stack gains when Home's start bar goes was
bare window until the first of those frames. Out of the workbench there was no push, because no widget can lie
over the video.

``Curtain``: the window as it is on the screen, held over it *before* anything in it changes, video included.
``PagePush``: the two finished pages pushed past each other over it; ``PageHold`` still owns the state (when the
new page is ready, clicks, ``finished``), only its frames come from here. Without the compositor it draws them.
"""
from __future__ import annotations

import logging
import time

from PySide6.QtCore import QObject, QPoint, QPointF, QRect, Qt, QTimer
from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter
from PySide6.QtWidgets import QApplication, QWidget

from . import compositor
from . import motion_tokens as tokens

log = logging.getLogger(__name__)

SAFETY_MS = 3000
turning = None                  # (picture, what shows it) of a switch that is being redirected; see ``turn``
UNCOVER = tokens.Tween(90, tokens.FADE_EASE)    # the last picture gives way to the live page


class Curtain(QObject):
    """A still picture of ``window`` over it, until ``release``."""

    def __init__(self, window, picture, at):
        super().__init__(QApplication.instance())
        self.setObjectName('pageCurtain')
        hwnd = int(window.winId())
        rect = compositor.window_rect(hwnd, inside=True)
        self.stage = compositor.Stage.acquire(hwnd, rect, above=hwnd)
        if self.stage is None:
            raise OSError('no stage')
        QTimer.singleShot(SAFETY_MS, self, self.release)
        try:
            self.stage.picture(picture).put(x=at[0] - rect[0], y=at[1] - rect[1])
            self.stage.show()
            self.stage.device.wait()                # on the screen before the window under it changes
        except OSError:
            self.release()                          # nobody else knows of it yet
            raise

    def release(self):
        stage, self.stage = self.stage, None
        if stage is not None:
            stage.release()
            self.deleteLater()


def turn(picture, shown):
    """Another page was asked for while this switch still ran: what ``shown`` (a ``Curtain`` or a ``PagePush``)
    has on the screen stays until ``lower`` hangs the next curtain, which starts from ``picture``. Where no
    curtain follows (into the workbench) it goes by itself: an old picture must never turn up in a later switch."""
    global turning
    turning = picture, shown

    def let_go():
        global turning
        if turning is not None and turning[1] is shown:
            turning = None
        shown.release()

    QTimer.singleShot(0, shown, let_go)


def lower(stack: QWidget, *, video=False) -> Curtain | None:
    """Hold the window of ``stack`` as it is now; None where the compositor cannot be used."""
    global turning
    from .panel_flight import usable, window_picture
    window, (moving, turning) = stack.window(), (turning, None)
    if not usable() or not window.isVisible() or window.isMinimized():
        return None
    try:
        seen = window_picture(window, video=video)
        if seen is not None and moving is not None and not video:
            place = QPointF(stack.mapTo(window, QPoint())) * (window.devicePixelRatioF() or 1.0)
            image = moving[0].toImage()
            image.setDevicePixelRatio(1.0)
            painter = QPainter(seen[0])
            painter.drawImage(place.toPoint(), image)
            painter.end()
        return None if seen is None else Curtain(window, *seen)
    except (OSError, RuntimeError):
        log.exception('the pages change without a curtain')
        return None
    finally:
        if moving is not None:
            moving[1].release()


def _page(picture, area: QRect, ratio: float, ground) -> QImage:
    """The part of a page's picture in ``area`` (logical, of the stack); where it has none, ``ground``."""
    from .transitions import _pixel_rect
    part = _pixel_rect(area, ratio)
    image = QImage(part.size(), QImage.Format.Format_RGB32)
    image.fill(QColor(ground))
    painter = QPainter(image)
    source = picture.toImage()
    source.setDevicePixelRatio(1.0)
    painter.drawImage(-part.topLeft(), source)
    painter.end()
    return image


def _edge(width: int, height: int) -> QImage:
    """The soft shadow on the leading edge of the page on top."""
    image = QImage(width, height, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    gradient = QLinearGradient(0, 0, width, 0)
    gradient.setColorAt(0.0, QColor(0, 0, 0, 0))
    gradient.setColorAt(1.0, QColor(0, 0, 0, round(255 * tokens.PAGE_PUSH_SHADOW_ALPHA)))
    painter = QPainter(image)
    painter.fillRect(image.rect(), gradient)
    painter.end()
    return image


class PagePush(QObject):
    """``hold``'s two pictures on ``hold.choreo``'s path. ``done`` is called when they have arrived."""

    def __init__(self, hold, done):
        super().__init__(QApplication.instance())
        self.setObjectName('pagePush')
        self.done = done
        choreo, stack = hold.choreo, hold.target
        window = stack.window()
        ratio = window.devicePixelRatioF() or 1.0
        hwnd = int(window.winId())
        x, y = compositor.window_rect(hwnd, inside=True)[:2]
        from .transitions import _pixel_rect
        place = _pixel_rect(QRect(stack.mapTo(window, choreo.area.topLeft()), choreo.area.size()), ratio)
        width, height = place.width(), place.height()
        ground = choreo.ground or choreo.background or hold.palette().window().color()
        curtain = hold.curtain
        over = curtain.stage.hwnd if curtain is not None and curtain.stage is not None else hwnd
        pages = {'old': _page(hold.old, choreo.area, ratio, ground), 'new': _page(hold.new, choreo.area, ratio, ground)}
        self.stage = stage = compositor.Stage.acquire(hwnd, (x + place.x(), y + place.y(), width, height), above=over)
        if stage is None:
            raise OSError('no stage')
        self.under = []
        self.page = None                            # the arriving page, where a finished picture may follow
        self.place = choreo.area, ratio, ground
        if choreo.axis == 'y':
            tween, way = tokens.WORKSPACE_SLIDE, choreo.sign * height
            old, new = stage.picture(pages['old']), stage.picture(pages['new'])
            old.play(tween, y=(0, -way))
            new.play(tween, y=(way, 0))
            self.last = new
            self.under = [old]
        else:
            tween = tokens.PAGE_PUSH
            shadow = max(1, round(tokens.PAGE_PUSH_SHADOW_PX * ratio))
            away, forward = -width * tokens.PAGE_PUSH_PARALLAX, choreo.sign > 0
            below = stage.picture(pages['old' if forward else 'new'])
            dim = stage.fill(QColor(0, 0, 0), width, height)
            top = stage.group(width, height)
            top.picture(_edge(shadow, height)).put(x=-shadow)
            top.picture(pages['new' if forward else 'old'])
            below.play(tween, x=(0, away) if forward else (away, 0))
            dim.play(tween, opacity=(0, tokens.PAGE_PUSH_DIM) if forward else (tokens.PAGE_PUSH_DIM, 0))
            top.play(tween, x=(width, 0) if forward else (0, width))
            self.last = top if forward else below
            self.page = top if forward else None
            self.under = [below, dim] if forward else [dim, top]
        self.began, self.total_ms = time.perf_counter(), tween.ms
        try:
            stage.show()
            if curtain is not None:
                stage.device.wait()                 # the pages lie over the curtain before it goes
                curtain.release()
        except OSError:
            self.release()
            raise
        timer = QTimer(self)
        timer.setTimerType(Qt.TimerType.PreciseTimer)
        timer.setSingleShot(True)
        timer.timeout.connect(self._arrived)
        timer.start(tween.ms + 8)

    def elapsed_ms(self) -> float:
        return (time.perf_counter() - self.began) * 1000

    def takes_more(self) -> bool:
        return self.stage is not None and self.page is not None and self.elapsed_ms() < self.total_ms - UNCOVER.ms

    def renew(self, hold):
        """``hold.new`` was finished on the way (the workshop's rows): it blends in on the moving page."""
        try:
            self.page.picture(_page(hold.new, *self.place)).play(UNCOVER, opacity=(0.0, 1.0))
            self.stage.commit()
        except OSError:
            log.exception('the page arrives as it left')

    def _arrived(self):
        if self.stage is None:
            return
        done, self.done = self.done, None
        if done is not None:
            done()                                  # the live page paints itself under the last picture
        if self.stage is None:
            return
        try:
            for layer in self.under:
                layer.put(opacity=0.0)
            self.last.play(UNCOVER, delay_ms=24, opacity=(1.0, 0.0))
            self.stage.commit()
        except OSError:
            self.release()
            return
        QTimer.singleShot(UNCOVER.ms + 40, self, self.release)

    def release(self):
        stage, self.stage = self.stage, None
        if stage is not None:
            stage.release()
            self.deleteLater()


__all__ = ['Curtain', 'PagePush', 'lower']
