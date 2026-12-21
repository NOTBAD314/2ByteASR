"""The library coming in from its loading page, played by Windows' compositor.

2026-12-20 (user): when 「正在打开工程库」 is done, the fan of recent projects is dealt out, each card to where
that project stands on the shelf, and the rest of the page comes in smoothly around them.

* a click-through stage shows the loading page as it is, its five cards as pictures of their own;
* the real page is revealed and drawn under it; pictures of its parts are laid on the stage: the left column,
  the shelf's floor and the details slide in, the other cards rise one after another;
* a dealt card turns upright, shrinks to its place and becomes the shelf's card on the way;
* a project's picture that is read meanwhile comes up on its card;
* then the stage goes, in one step. What is under it looks the same, and could be clicked all along.

2026-12-21 (user): the whole window went dark for a moment and was bright again at once. The stage covers the
window, its title bar too, with the page's own picture from the first frame to the last, and is never faded
off the real window; the shelf's floor comes together with the cards on it.

The GUI thread only says what should happen, so the covers still being read cost the motion nothing. Without
the compositor the loading page fades off the library, as before.
"""
from __future__ import annotations

import logging

from PySide6.QtCore import QCoreApplication, QEvent, QObject, QPoint, QPointF, QRect, QTimer
from PySide6.QtGui import QColor, QImage, QPainter, QRegion
from PySide6.QtWidgets import QWidget

from ..design import compositor
from ..design.motion_tokens import FADE_EASE, Tween
from .hub_shelf import CARD_RADIUS, GAP
from .loading_faces import RecentFan

log = logging.getLogger(__name__)

LAND = (.22, 1.0, .36, 1.0)             # quick off the mark, long soft arrival
EVEN = (.65, 0.0, .2, 1.0)
STILL_OUT = Tween(260, EVEN)            # the loading page itself
DEAL = Tween(640, LAND)                 # one card of the fan to its place
DEAL_STEP = 36                          # the next one leaves this much later, the top one first
TURN = Tween(420, LAND)                 # upright before it has arrived
BECOME = Tween(240, FADE_EASE)          # the fan's card into the shelf's
PART = Tween(460, LAND)
PART_FADE = Tween(280, FADE_EASE)
RISE = Tween(400, LAND)
RISE_STEP, RISE_LATEST = 30, 12         # the other cards, one after another; the last ones together
AWAY = Tween(220, FADE_EASE)            # a card whose project is not in sight on the shelf
SETTLE = Tween(140, FADE_EASE)          # the page as it is now over the page as it came in
# When each part of the page starts, and from where (logical px).
FROM = dict(side=(50, -34, 0), tray=(70, 0, 14), detail=(110, 34, 0))
CARDS_AT = 100                          # the first of the other cards
SAFETY_MS = 4_000


class LibraryArrival(QObject):
    """One arrival. ``view`` is the loading view, ``page()`` the library page once it is on the screen."""

    def __init__(self, view: QWidget, page):
        super().__init__(view)
        self.view, self.page = view, page
        self.window = view.window()
        self.stage = None
        self._shown = None              # the library page while its cards are being watched
        self.layers = {}
        self.cards = []                 # the fan's, bottom to top: (entry, layer, turning layer, its picture)
        self.others = {}                # path: (its layer, its place) for the other cards
        self.stale = set()              # those that look different now
        self.watched = []
        self._redraw = QTimer(self, singleShot=True)
        self._redraw.timeout.connect(self._draw_stale)
        self._end = QTimer(self, singleShot=True)
        self._end.timeout.connect(self._settle)

    def running(self) -> bool:
        return self.stage is not None

    # ------------------------------------------------ the loading page, taken over as it is
    def leave(self) -> bool:
        """Call while the loading view is still shown; it may be hidden once this returns True."""
        view, fan = self.view, self.view.fan
        hwnd = int(self.window.winId())
        self.ratio = self.window.devicePixelRatioF() or 1.0
        try:
            self.stage = stage = compositor.Stage.acquire(hwnd, compositor.window_rect(hwnd, inside=True), above=hwnd)
            if stage is None:
                return False
            fan.dealt = True
            try:
                still = view.grab().toImage()
            finally:
                fan.dealt = False
            # Bottom to top: the page's parts are put under the loading page while that still covers them.
            for name in ('ground', 'tray', 'side', 'detail', 'others'):
                self.layers[name] = stage.group()
            corner = QPointF(view.mapToGlobal(QPoint()) - self.window.mapToGlobal(QPoint()))
            self.layers['still'] = stage.picture(still).put(x=corner.x() * self.ratio, y=corner.y() * self.ratio)
            self.layers['fan'] = stage.group()
            place = corner + QPointF(fan.mapTo(view, QPoint()))
            for card in fan.cards() if fan.isVisibleTo(view) else ():
                picture = fan.card_picture(card['index'], self.ratio)
                holder = self.layers['fan'].group(picture.width(), picture.height())
                turning = holder.turntable(picture.width(), picture.height())
                turning.put(angle=card['angle'])
                middle = (card['centre'] + place) * self.ratio
                holder.put(x=middle.x() - picture.width() / 2, y=middle.y() - picture.height() / 2)
                self.cards.append((card['entry'], holder, turning, turning.picture(picture)))
            stage.show()
            stage.device.wait()         # on the screen before the view under it goes
        except OSError:
            log.exception('the library comes in without its motion')
            self.finish()
            return False
        self._watch(self.window)
        self._end.start(SAFETY_MS)
        QTimer.singleShot(0, self, self._arrive)
        return True

    # ------------------------------------------------ the page's parts
    def _arrive(self):
        if self.stage is None:
            return
        page = self.page() if callable(self.page) else None
        try:
            if page is None or not page.isVisible():
                last = self._leave_only()
            else:
                last = self._deal(page)
            self.stage.commit()
        except OSError:
            log.exception('the library comes in without its motion')
            self.finish()
            return
        self._end.start(round(last) + 20)

    def _leave_only(self) -> float:
        """No library under it (cancelled, or something else is shown): the loading page just fades."""
        self.layers['still'].play(STILL_OUT, opacity=(1.0, 0.0))
        self.layers['fan'].play(STILL_OUT, opacity=(1.0, 0.0))
        return STILL_OUT.ms

    def _deal(self, page) -> float:
        ratio, shelf = self.ratio, page.view
        wanted = {str(entry.get('path') or ''): entry for entry, *_rest in self.cards}
        for path, entry in wanted.items():
            shelf.shelf.lend_cover(path, entry.get('cover_image'), shelf)
        for _nested in range(3):        # the details were filled a moment ago and are not laid out yet
            QCoreApplication.sendPostedEvents(None, QEvent.Type.LayoutRequest)
        whole = page.grab().toImage()
        whole.setDevicePixelRatio(1.0)
        at = page.mapTo(self.window, QPoint())
        origin = QPointF(at) * ratio

        def area(rect: QRect) -> QRect:
            return QRect(round(rect.x() * ratio), round(rect.y() * ratio),
                         round(rect.width() * ratio), round(rect.height() * ratio)).intersected(whole.rect())

        bare = QImage(whole.size(), QImage.Format.Format_RGB32)
        bare.fill(whole.pixelColor(1, 1))
        bare.setDevicePixelRatio(ratio)
        page.render(bare, QPoint(), QRegion(), QWidget.RenderFlag.DrawWindowBackground)
        bare.setDevicePixelRatio(1.0)
        self.layers['ground'].picture(bare).put(x=origin.x(), y=origin.y())
        if at.y() > 0:                      # the window's own title bar over the page
            bar = self.window.grab(QRect(0, 0, self.window.width(), at.y())).toImage()
            self.layers['ground'].picture(bar)

        # The shelf's floor without its cards: those come by themselves.
        port = shelf.viewport()
        window_area = QRect(port.mapTo(page, QPoint()), port.size())
        floor = QImage(whole)
        painter = QPainter(floor)
        from ..design.tray_colours import tray_colours
        painter.fillRect(area(window_area), QColor(tray_colours().ground))
        painter.end()
        last = PART.ms
        for name, part in self._parts(page).items():
            box = area(part)
            late, dx, dy = FROM[name]
            group = self.layers[name]
            group.picture((floor if name == 'tray' else whole).copy(box))
            x, y = origin.x() + box.x(), origin.y() + box.y()
            group.play(PART, late, x=(x + dx * ratio, x), y=(y + dy * ratio, y))
            group.play(PART_FADE, late, opacity=(0.0, 1.0))
            last = max(last, late + PART.ms)

        places = self._places(shelf, window_area.topLeft())
        self.layers['still'].play(STILL_OUT, opacity=(1.0, 0.0))
        for turn, (entry, holder, turning, picture) in enumerate(reversed(self.cards)):
            place = places.get(str(entry.get('path') or ''))
            last = max(last, self._deal_card(turn * DEAL_STEP, place, whole, area, origin, holder, turning, picture,
                                             listed=shelf.mode == 'list'))
        dealt = () if shelf.mode == 'list' else set(wanted)
        order = 0
        for path, place in places.items():
            if path in dealt:
                continue
            box = area(place['card'])
            if box.isEmpty():
                continue
            late = CARDS_AT + RISE_STEP * min(order, RISE_LATEST)
            order += 1
            card = self.layers['others'].group(box.width(), box.height())
            card.picture(self._cut(whole, box, place))
            self.others[path] = (card, place)
            x, y = origin.x() + box.x(), origin.y() + box.y()
            card.put(x=x).play(RISE, late, y=(y + 22 * ratio, y))
            card.play(PART_FADE, late, opacity=(0.0, 1.0))
            last = max(last, late + RISE.ms)
        self._watch(port)
        self._shown = page
        shelf.shelf.card_changed.connect(self._card_changed)
        return last

    def _deal_card(self, late, place, whole, area, origin, holder, turning, picture, *, listed) -> float:
        ratio = self.ratio
        if place is None or place['cover'].isEmpty():
            holder.play(AWAY, late, opacity=(1.0, 0.0), y=(holder.now('y'), holder.now('y') + 20 * ratio))
            return late + AWAY.ms
        # The two pictures lie on each other by their covers.
        fan_cover = RecentFan.cover_in_picture(self.view.fan.card_width())
        cover = place['cover']
        scale = cover.width() / fan_cover.width()
        box = area(place['card'])
        corner = QPointF(cover.x() - place['card'].x(), cover.y() - place['card'].y()) * ratio
        inside = fan_cover.topLeft() * ratio - corner / scale
        goal = origin + QPointF(box.topLeft()) - inside * scale
        holder.play(DEAL, late, x=(holder.now('x'), goal.x()), y=(holder.now('y'), goal.y()), scale=(1.0, scale))
        turning.play(TURN, late, angle=(turning.now('angle'), 0.0))
        if listed:                          # a row is no card: the picture lands on its little cover and goes
            picture.play(BECOME, late + DEAL.ms - 120, opacity=(1.0, 0.0))
            return late + DEAL.ms + BECOME.ms - 120
        card = turning.picture(self._cut(whole, box, place)).put(x=inside.x(), y=inside.y(), scale=1 / scale)
        card.play(BECOME, late + 60, opacity=(0.0, 1.0))
        picture.play(BECOME, late + 60 + BECOME.ms, opacity=(1.0, 0.0))
        return late + DEAL.ms

    def _card_changed(self, row: int):
        shelf = self._shown.view.shelf
        self.stale.update(path for path in ([shelf.path(row)] if row >= 0 else self.others) if path in self.others)
        if self.stale:
            self._redraw.start(0)

    def _draw_stale(self):
        """Their pictures arrived: the cards light up where they are, on the way or already there."""
        stale, self.stale = self.stale, set()
        if self.stage is None:
            return
        try:
            for path in stale:
                card, place = self.others[path]
                picture = self._shown.grab(place['card']).toImage()
                picture.setDevicePixelRatio(1.0)
                card.picture(self._cut(picture, picture.rect(), place)).play(BECOME, opacity=(0.0, 1.0))
            self.stage.commit()
        except OSError:
            self.finish()

    @staticmethod
    def _parts(page) -> dict:
        """The left column, the shelf with its controls, and the details when there is room for them."""
        row, found = page.layout(), []
        for index in range(row.count()):
            widget = row.itemAt(index).widget()
            if widget is not None and not widget.isHidden() and not widget.geometry().isEmpty():
                found.append(widget)
        names = {}
        for widget in found:
            name = 'tray' if widget.isAncestorOf(page.view) else 'side' if 'tray' not in names else 'detail'
            names[name] = widget.geometry()
        return names

    @staticmethod
    def _places(shelf, offset: QPoint) -> dict:
        """Where the shelf shows each project in sight: its card and its cover, in the page."""
        port, places = shelf.viewport().rect(), {}
        for row in range(shelf.shelf.rowCount()):
            cell = shelf.visualRect(shelf.shelf.index(row))
            if cell.top() > port.bottom():
                break
            if not cell.intersects(port):
                continue
            if shelf.mode == 'list':
                card = QRect(cell.x() + GAP // 2, cell.y(), cell.width() - GAP, cell.height())
            else:
                card = QRect(cell.x() + GAP // 2, cell.y() + GAP // 2, cell.width() - GAP, cell.height() - GAP)
            seen, path = card.intersected(port), shelf.shelf.path(row)
            cover = QRect(shelf.viewport().mapFromGlobal(shelf.cover_rect(path).topLeft()), shelf.cover_rect(path).size())
            places[path] = dict(card=seen.translated(offset), cover=cover.translated(offset) if cover.isValid() else QRect(),
                                whole=seen == card and shelf.mode != 'list')
        return places

    def _cut(self, whole: QImage, box: QRect, place) -> QImage:
        """One card out of the page; its round corners show what it passes over."""
        from ..design.panel_flight import rounded
        picture = whole.copy(box)
        return rounded(picture, (CARD_RADIUS + .5) * self.ratio) if place['whole'] else picture

    # ------------------------------------------------ the end
    def _settle(self):
        """A cover read meanwhile comes in softly, on the stage: what lies under it then is the same picture."""
        if self.stage is None:
            return
        page = self._shown
        if page is None or not page.isVisible():
            self.finish()
            return
        try:
            at = QPointF(page.mapTo(self.window, QPoint())) * self.ratio
            self.stage.picture(page.grab().toImage()).put(x=at.x(), y=at.y()).play(SETTLE, opacity=(0.0, 1.0))
            self.stage.commit()
        except OSError:
            self.finish()
            return
        self._end.timeout.disconnect()
        self._end.timeout.connect(self.finish)
        self._end.start(SETTLE.ms + 20)

    def finish(self):
        self._end.stop()
        self._redraw.stop()
        stage, self.stage = self.stage, None
        if stage is None:
            return
        from shiboken6 import isValid
        if self._shown is not None and isValid(self._shown.view):
            self._shown.view.shelf.card_changed.disconnect(self._card_changed)
        for widget in self.watched:
            if isValid(widget):
                widget.removeEventFilter(self)
        self.watched, self.cards, self.layers, self.others, self._shown = [], [], {}, {}, None
        stage.release()

    def _watch(self, widget):
        widget.installEventFilter(self)
        self.watched.append(widget)

    def eventFilter(self, watched, event):  # noqa: N802 - Qt override
        if self.stage is None:
            return False
        kind = event.type()
        if watched is self.window and kind == QEvent.Type.Move:
            try:
                self.stage.place(compositor.window_rect(int(self.window.winId()), inside=True), keep=True)
            except OSError:
                self.finish()
        elif kind in (QEvent.Type.Resize, QEvent.Type.Hide, QEvent.Type.WindowStateChange, QEvent.Type.Wheel,
                      QEvent.Type.MouseButtonPress, QEvent.Type.KeyPress):
            self.finish()               # the page under it is ready, and is what the user is using
        return False


__all__ = ['LibraryArrival']
