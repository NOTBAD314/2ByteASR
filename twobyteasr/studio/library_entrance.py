"""「正在打开工程库」 coming in over the page that was left, played by Windows' compositor.

2026-12-21 (user): entering the library was one solid block that grew together with the projects on it. Now
each thing on the page comes by itself:

* the page that was left fades; the ground under it is the loading page's own from the first frame;
* the recent projects leave the picture on Home's card as one deck, fly to the fan and open there (from
  anywhere else the deck simply opens in its place);
* the panel behind them rises, the column with the steps comes from the left;
* then the stage goes in one step. What lies under it is the same picture.

The GUI thread only says what should happen, so building the library behind it costs the motion nothing.
``library_arrival`` takes over from here. Without the compositor the painted entrance of ``transitions`` stays.
"""
from __future__ import annotations

import logging
import time

from PySide6.QtCore import QEvent, QObject, QPoint, QPointF, QRect, QRectF, QTimer
from PySide6.QtGui import QColor, QImage

from ..design import compositor
from ..design.motion_tokens import FADE_EASE, Tween
from ..design.panel_flight import rounded
from .loading_faces import RecentFan

log = logging.getLogger(__name__)

LAND = (.22, 1.0, .36, 1.0)             # quick off the mark, long soft arrival
EVEN = (.65, 0.0, .2, 1.0)
OLD_OUT = Tween(240, EVEN)              # the page that was left
FLY = Tween(620, LAND)                  # one card from the deck to its place in the fan
FLY_STEP = 34                           # the next one leaves this much later, the top one first
TURN = Tween(560, LAND)                 # the fan opens on the way
CARD_IN = Tween(110, FADE_EASE)
PART = Tween(480, LAND)
PART_FADE = Tween(280, FADE_EASE)
# When each part starts, and from where (logical px).
FROM = dict(panel=(50, 0, 34), left=(110, -44, 0))
DECK_HEIGHT = 80                        # logical px: what was clicked is a picture, not a button
PANEL_RADIUS = 32                       # as the loading view's style sheet has it
SAFETY_MS = 4_000


class LibraryEntrance(QObject):
    """One entrance. ``view`` is the loading view that is being shown under it."""

    leaving = False                     # ``OpeningMotion`` says so while it fades off the workbench; this one never does

    def __init__(self, view):
        super().__init__(view)
        self.view, self.window = view, view.window()
        self.stage = None
        self.groups = {}
        self.watched = []
        self.arrived_ms = 0.0
        self.began = time.perf_counter()
        self._end = QTimer(self, singleShot=True)
        self._end.timeout.connect(self.finish)

    def running(self) -> bool:
        return self.stage is not None

    def left_ms(self) -> int:
        """How long the entrance still takes."""
        return 0 if self.stage is None else max(0, round(self.arrived_ms - (time.perf_counter() - self.began) * 1000))

    # ------------------------------------------------ in
    def enter(self, before, origin: QRect | None) -> bool:
        """``before``: the window's inside as it was; ``origin``: the picture or button clicked, on the desktop."""
        view, window = self.view, self.window
        hwnd = int(window.winId())
        self.ratio = window.devicePixelRatioF() or 1.0
        try:
            rect = compositor.window_rect(hwnd, inside=True)
            self.stage = stage = compositor.Stage.acquire(hwnd, rect, above=hwnd)
            if stage is None:
                return False
            stage.fill(QColor(view._surface_background), rect[2], rect[3])
            for name in ('title', 'old', 'panel', 'left', 'fan'):
                self.groups[name] = stage.group()
            if before is not None and not before.isNull():
                picture = before if isinstance(before, QImage) else before.toImage()
                self.groups['old'].picture(picture)
            stage.show()
            stage.device.wait()         # on the screen before the view under it is
            self.corner = QPointF(view.mapToGlobal(QPoint()) - window.mapToGlobal(QPoint()))
            self._bring_parts()
            last = self._open_fan(origin)
            self.groups['old'].play(OLD_OUT, opacity=(1.0, 0.0))
            stage.commit()
        except OSError:
            log.exception('the library opens without its motion')
            self.finish()
            return False
        self.began = time.perf_counter()
        self.arrived_ms = max(last, *(at + PART.ms for at, _x, _y in FROM.values()))
        self.watched = [window, view.fan, view.pick_toggle, view.back]
        for widget in self.watched:
            widget.installEventFilter(self)
        self._end.start(min(SAFETY_MS, round(self.arrived_ms) + 30))
        return True

    def _bring_parts(self):
        """The panel without its cards, the column at its left, and the window's own buttons."""
        from ..app.ui_zoom import px
        view, ratio = self.view, self.ratio
        fan = view.fan
        fan.dealt = True
        try:
            panel = view.recent_panel.grab().toImage()
        finally:
            fan.dealt = False
        panel.setDevicePixelRatio(1.0)
        panel = rounded(panel, px(PANEL_RADIUS) * ratio)
        for name, widget, picture in (('panel', view.recent_panel, panel), ('left', view.left_host, self._left())):
            late, dx, dy = FROM[name]
            place = (self.corner + QPointF(widget.mapTo(view, QPoint()))) * ratio
            group = self.groups[name]
            group.picture(picture)
            group.play(PART, late, x=(place.x() + dx * ratio, place.x()), y=(place.y() + dy * ratio, place.y()))
            group.play(PART_FADE, late, opacity=(0.0, 1.0))
        bar = view.window_title_bar
        if bar is not None and not bar.isHidden():
            place = (self.corner + QPointF(bar.mapTo(view, QPoint()))) * ratio
            self.groups['title'].picture(bar.grab().toImage())
            self.groups['title'].put(x=place.x(), y=place.y())

    def _left(self) -> QImage:
        return self.view.left_host.grab().toImage()

    def _open_fan(self, origin) -> float:
        fan, ratio, last = self.view.fan, self.ratio, 0.0
        if not fan.isVisibleTo(self.view):
            return last
        place = self.corner + QPointF(fan.mapTo(self.view, QPoint()))
        cover = RecentFan.cover_in_picture(fan.card_width())
        deck, scale, rise = None, .9, 26.0
        if origin is not None and origin.height() >= DECK_HEIGHT:
            deck = QRectF(self.window.mapFromGlobal(origin.topLeft()), origin.size())
            scale = max(deck.width() / cover.width(), deck.height() / cover.height())
        cards = fan.cards()
        for order, card in enumerate(cards):                    # bottom to top
            late = (len(cards) - 1 - order) * FLY_STEP
            picture = fan.card_picture(card['index'], ratio)
            width, height = picture.width(), picture.height()
            holder = self.groups['fan'].group(width, height)
            turning = holder.turntable(width, height)
            turning.picture(picture)
            goal = (card['centre'] + place) * ratio - QPointF(width / 2, height / 2)
            if deck is not None:                                # the card's picture lies on the one on Home
                start = deck.center() * ratio - cover.center() * ratio * scale
            else:
                middle = (place + QPointF(fan.width() / 2, fan.height() / 2 + rise)) * ratio
                start = middle - QPointF(width / 2, height / 2) * scale
            holder.play(FLY, late, x=(start.x(), goal.x()), y=(start.y(), goal.y()), scale=(scale, 1.0))
            holder.play(CARD_IN, 0 if deck is not None else late, opacity=(0.0, 1.0))
            turning.play(TURN, late + 40, angle=(0.0, card['angle']))
            last = max(last, late + FLY.ms)
        return last

    # ------------------------------------------------ while it opens
    def progress(self):
        """The steps went on: the column shows them where it is."""
        if self.stage is None:
            return
        group = self.groups['left']
        old = list(group.layers)
        try:
            group.picture(self._left())
            for layer in old:
                group.drop(layer)
            self.stage.commit()
        except OSError:
            self.finish()

    def cover(self):
        """Only a project's opening has one picture that may still be read."""

    def give_way(self):
        """It failed: the view under it says so."""
        self.finish()

    # ------------------------------------------------ out
    def finish(self):
        self._end.stop()
        stage, self.stage, self.groups = self.stage, None, {}
        if stage is None:
            return
        for widget in self.watched:
            widget.removeEventFilter(self)
        self.watched = []
        stage.release()

    def eventFilter(self, watched, event):  # noqa: N802 - Qt override
        if self.stage is None:
            return False
        kind = event.type()
        if kind == QEvent.Type.Move and watched is self.window:
            try:
                self.stage.place(compositor.window_rect(int(self.window.winId()), inside=True), keep=True)
            except OSError:
                self.finish()
        elif kind in (QEvent.Type.MouseButtonPress, QEvent.Type.KeyPress) or (watched is self.window and kind in (
                QEvent.Type.Resize, QEvent.Type.Hide, QEvent.Type.WindowStateChange)):
            self.finish()               # the page under it is there, and is what the user is using
        return False


__all__ = ['LibraryEntrance']
