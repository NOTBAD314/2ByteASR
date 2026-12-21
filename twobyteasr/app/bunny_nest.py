"""兔白 and her column (2026-12-21, user: 「讓這兔白不用卡在這卡片上吧 可以自由移動 不過這卡片可以當成小窩給她睡覺」).

While the column is open she is out on the page as she is when it is folded: she walks about, plays, is carried and
thrown. The column only takes its own part of the window from her (``Nest.outside``), so she never stands on the words
or the composer. Its upper left corner is her nest: a pillow behind the page, the page is her blanket. She goes there by
herself when she is tired, when she is put down on the card, or when the pillow is clicked; a click on her, a question
or a while of sleep brings her out again.
"""
from __future__ import annotations

import math
import random
import time

from PySide6.QtCore import QEasingCurve, QPoint, QPointF, QRectF, Qt, QVariantAnimation
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QRadialGradient
from PySide6.QtWidgets import QAbstractButton, QApplication

from ..design.chat_colours import chat_colours
from ..design.home_colours import mix
from ..i18n import tr
from .ui_zoom import px

HEAD_HEIGHT = 124                    # her height in the nest: the pillow shows on both sides of her
MIDDLE = 82                          # the middle of her place, from the frame's left edge
ABOVE = 24                           # sitting there, her head is this much over the frame and her eyes over the page
BED = (-10, 9)                       # asleep she lies this much further left and lower
GAP = 8                              # between her and the column
FIRST_NAP_S = (55.0, 95.0)           # the column open this long, she goes to bed for the first time
AWAKE_S = (130.0, 240.0)             # and this long after a nap
NAP_S = (35.0, 65.0)
UP_S = 2.2                           # awake with nothing to do, she sits in the nest this long before she goes out
SINK_MS = 380


class Nest:
    """Where she is while the column is open, and when she sleeps. ``BunnyChat`` asks it once a second."""

    def __init__(self, chat):
        self.chat = chat
        self.asleep = False
        self.depth = 0.0             # 0 sitting up, 1 under the blanket
        self.tired_at = self.wakes_at = math.inf
        self.idle_since = 0.0
        self.came_from = None        # where she stood before she went to bed
        self._sinking = QVariantAnimation(chat)
        self._sinking.setDuration(SINK_MS)
        self._sinking.setEasingCurve(QEasingCurve.Type.InOutQuad)
        self._sinking.valueChanged.connect(self._lie)

    # ------------------------------------------------------------ where
    @property
    def open(self) -> bool:
        """The column is on the screen, so she has a nest and less of the page."""
        chat = self.chat
        return (chat.mode == 'thread' and not chat.collapsed and chat.puck is not None and chat.isVisible()
                and not chat._owner_suspended)

    @property
    def out(self) -> bool:
        """The column is open and she is not in it: what she mutters goes over her head."""
        return self.open and not self.chat.puck.docked

    def holds(self, point: QPointF) -> bool:
        """The column is at this point of the window."""
        return self.open and QRectF(self.chat._side_frame()).contains(QPointF(point))

    def hides(self, widget) -> bool:
        """``widget`` lies under the column, all of it or a part."""
        if not self.open:
            return False
        try:
            at = widget.mapTo(self.chat.window_, QPoint(0, 0))
        except RuntimeError:
            return True
        return QRectF(self.chat._side_frame()).intersects(QRectF(QPointF(at), widget.size().toSizeF()))

    def outside(self, limits: QRectF) -> QRectF:
        """``limits`` (``BunnyPuck.limits``) without the column's part; as it is where nothing would be left."""
        if not self.open:
            return limits
        frame, mascot = QRectF(self.chat._side_frame()), self.chat.mascot
        size, gap = mascot.docked_size(), px(GAP)
        left, right = limits.left(), limits.right()
        if self.chat.flipped:
            left = max(left, frame.right() + gap - mascot.pad_x)
        else:
            right = min(right, frame.left() - gap - size.width() + mascot.pad_x)
        return QRectF(left, limits.top(), right - left, limits.height()) if right - left >= 1 else limits

    def room(self) -> bool:
        puck = self.chat.puck
        limits = puck.limits()
        return not self.open or not QRectF(self.chat._side_frame()).intersects(self._body(QPointF(limits.left(), limits.top()))) \
            or not QRectF(self.chat._side_frame()).intersects(self._body(QPointF(limits.right(), limits.bottom())))

    def _body(self, spot: QPointF) -> QRectF:
        mascot = self.chat.mascot
        size = mascot.docked_size()
        return QRectF(spot.x() + mascot.pad_x, spot.y() + mascot.pad_top, size.width() - 2 * mascot.pad_x,
                      size.height() - mascot.pad_top)

    def slot(self, edge: int, over: int) -> QPoint:
        """Her place in the column's own coordinates (``BunnyChat.mascot_slot``)."""
        mascot = self.chat.mascot
        return QPoint(edge + px(MIDDLE) - mascot.docked_size().width() // 2 + round(px(BED[0]) * self.depth),
                      over - px(ABOVE) - mascot.pad_top + round(px(BED[1]) * self.depth))

    def _way_out(self) -> QPointF | None:
        """Where she goes when she gets up: where she was, else beside the column; None without a free place."""
        chat = self.chat
        if not self.room():
            return None
        errands = chat.errands
        if errands is not None and errands.context() == 'editor':
            spots = errands._safe_spots()                       # never over the timeline, the picture or a button
            return random.choice(spots[:3]) if spots else None
        return chat.puck._clamp(self.came_from if self.came_from is not None else chat.rest_point())

    # ------------------------------------------------------------ the column opened, moved or closed
    def opened(self):
        now = time.monotonic()
        self.tired_at = now + random.uniform(*FIRST_NAP_S)
        self.idle_since = now
        self.came_from = None
        self.keep_clear()

    def keep_clear(self):
        """The column came over her (it opened, grew, changed sides, or she landed on it): she steps aside."""
        puck = self.chat.puck
        if not self.open or puck.docked or puck.press is not None:
            return
        if not self.room():
            self.go_to_bed(sleep=False)
            return
        errands = self.chat.errands
        if (puck.mode == 'rest' and self.chat.mascot.mascot_height == px(HEAD_HEIGHT)
                and not (errands is not None and errands.busy())):
            self.chat._resize_bunny(self.page_height())         # carried out of the nest: her size on the page again
        if puck.mode == 'glide' and puck._glide_then is None and puck._glide_path is not None:
            here = puck._glide_path[1]                          # on her way to a place the column now takes
        elif puck.mode == 'rest':
            here = puck.pos
        else:
            return
        there = puck._clamp(here)
        aside = math.hypot(there.x() - here.x(), there.y() - here.y())
        if aside < 1.5:
            return
        if errands is not None and errands.busy():
            errands.interrupt()
        if puck.mode == 'rest' and aside < px(24):              # pushed along as the column's edge is dragged
            puck._sync_body(there, 0.0)
            puck._place(there)
            puck.carrier.rest()
        else:
            puck.glide_to(there)

    def left(self):
        """She is taken out of the nest, or the column goes: no longer asleep, without a fright."""
        self._sinking.stop()
        self.depth = 0.0
        self.wakes_at = math.inf
        if self.asleep:
            self.asleep = self.chat._dozing = False
            self.tired_at = time.monotonic() + random.uniform(*AWAKE_S)
            self._open_eyes()

    # ------------------------------------------------------------ going to bed and getting up
    def go_to_bed(self, sleep: bool = True) -> bool:
        """She hops over to the nest and lies down (``sleep``), or only sits there: no room for her elsewhere."""
        chat, puck = self.chat, self.chat.puck
        if not self.open or puck.press is not None:
            return False
        if puck.docked:
            return sleep and self.fall_asleep()
        if puck.mode != 'rest':
            return False
        errands = chat.errands
        if errands is not None and errands.busy():
            errands.interrupt()
        self.came_from = QPointF(puck.pos) if self.room() else None
        if errands is None or chat.mascot.reduced_motion or not errands.start('to_bed', sleep):
            chat._resize_bunny(px(HEAD_HEIGHT))
            puck.glide_to(puck.home_point(), then=lambda: self.arrived(sleep), clamp=False)
        return True

    def arrived(self, sleep: bool):
        """At the nest: behind the page, and under the blanket when she came to sleep."""
        if not self.open or self.chat.puck.press is not None:
            return
        self.chat.puck.dock()
        self.idle_since = time.monotonic()
        if sleep:
            self.fall_asleep()

    def fall_asleep(self) -> bool:
        chat = self.chat
        if self.asleep or not self.open or not chat.puck.docked or chat.busy:
            return False
        self.asleep = chat._dozing = True
        self.wakes_at = time.monotonic() + random.uniform(*NAP_S)
        chat._stop_waiting_moves()
        chat.mascot.set_mood('idle')
        chat.mascot.play('curl_nap')
        chat.mascot.stick('zzz')
        self._sink(1.0)
        return True

    def wake(self, startled: bool = False):
        """Slept enough, or something happened (``startled``). She sits up; ``watch`` lets her out after a moment."""
        if not self.asleep:
            return
        self.asleep = self.chat._dozing = False
        now = time.monotonic()
        self.wakes_at, self.idle_since = math.inf, now
        self.tired_at = now + random.uniform(*AWAKE_S)
        self._open_eyes()
        self._sink(0.0)
        mascot = self.chat.mascot
        mascot.play('wake' if startled else 'stretch')
        if startled:
            mascot.stick('exclaim')

    def _open_eyes(self):
        mascot = self.chat.mascot
        mascot.stop_move('curl_nap')
        mascot.unstick('zzz')

    def _sink(self, depth: float):
        self._sinking.stop()
        if self.chat.mascot.reduced_motion or not self.chat.isVisible():
            self._lie(depth)
            return
        self._sinking.setStartValue(float(self.depth))
        self._sinking.setEndValue(float(depth))
        self._sinking.start()

    def _lie(self, depth):
        chat = self.chat
        self.depth = float(depth)
        if chat.puck is not None and chat.puck.docked and chat.mode == 'thread':
            chat.mascot_slot = self.slot(*chat._side_margins())
            chat.mascot.move(chat.mascot_slot)

    def get_up(self) -> bool:
        """Out of the nest and onto the page."""
        chat, puck = self.chat, self.chat.puck
        if not self.open or not puck.docked or puck.press is not None:
            return False
        spot = self._way_out()
        if spot is None:
            return False
        puck.undock()
        puck.mode = 'rest'
        puck.carrier.rest()
        errands = chat.errands
        if errands is None or chat.mascot.reduced_motion or not errands.start('out_of_bed', spot):
            chat._resize_bunny(self.page_height())
            puck.glide_to(spot)
        return True

    def page_height(self) -> int:
        """Her height out on the page she is on."""
        errands = self.chat.errands
        return errands._height_for(errands.context()) if errands is not None else px(self.chat.MASCOT_HEIGHT)

    # ------------------------------------------------------------ once a second
    def watch(self, now: float):
        chat = self.chat
        if not self.open or chat.puck.press is not None:
            return
        if not chat.puck.docked:
            self.keep_clear()
            return
        still = chat.mascot.reduced_motion
        app = QApplication.instance()
        if (app.applicationState() != Qt.ApplicationState.ApplicationActive or app.activeModalWidget() is not None
                or app.activePopupWidget() is not None):
            return
        if self.asleep:
            if now >= self.wakes_at and not still:              # without motion she sleeps until something happens
                self.wake()
            return
        if chat.busy or chat._pending or chat.typer.running or chat.mascot.current_move or chat.touch.tug is not None:
            self.idle_since = now
        elif now - self.idle_since >= UP_S and not self.get_up() and now >= self.tired_at:
            self.fall_asleep()

    def pillow_clicked(self):
        """Calls her to bed; asleep in it, wakes her."""
        if self.asleep:
            self.wake(startled=True)
            return
        errands, puck = self.chat.errands, self.chat.puck
        if puck is None:
            return
        if errands is not None and errands.busy():
            errands.interrupt()
        self.go_to_bed()


class NestErrands:
    """Mixed into ``BunnyErrands``: the two walks between the page and the nest."""

    def _to_bed(self, sleep):
        nest, puck, mascot = self.chat.nest, self.puck, self.mascot
        if mascot.mascot_height != px(HEAD_HEIGHT):
            yield from self._resize(px(HEAD_HEIGHT))
        if sleep and time.monotonic() - puck.placed_at > 3.0:   # put down on the card she only drops off
            mascot.play('yawn')
            yield 1.5
        from .bunny_errands import Hop
        yield Hop(self, puck.home_point())                      # up beside the card first, so she never crosses the words
        yield Hop(self, puck.home_point(), clamp=False, hops=1)
        mascot.mirrored = False
        nest.arrived(sleep)

    def _out_of_bed(self, spot):
        from .bunny_errands import Hop
        yield Hop(self, self.puck.pos, hops=1)
        height = self.chat.nest.page_height()
        if self.mascot.mascot_height != height:
            yield from self._resize(height)
        yield Hop(self, spot)
        self.home = QPointF(self.puck.pos)


class Pillow(QAbstractButton):
    """The nest while she is out: a pillow, the page over its lower edge."""

    SIZE = (126, 60)                                 # as much of it as shows above the page
    UNDER = 14                                       # and what the page covers

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('bunnyPillow')
        self.setProperty('uiZoomOwnSize', True)
        self.setProperty('pressMotion', False)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setToolTip(str(tr('兔白的小窝：点一下叫她回来睡觉；她困了也会自己回来')))
        self.setAccessibleName(str(tr('叫兔白回小窝睡觉')))

    def arrange(self, x: int, page_top: int):
        width, height = px(self.SIZE[0]), px(self.SIZE[1])
        self.setGeometry(x + px(MIDDLE + BED[0]) - width // 2, page_top - height, width, height + px(self.UNDER))

    def enterEvent(self, event):  # noqa: N802 - Qt override
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):  # noqa: N802 - Qt override
        self.update()
        super().leaveEvent(event)

    def _shape(self, rect: QRectF) -> QPainterPath:
        """Four soft corners that stick out, the sides drawn in between them."""
        x, y, w, h = rect.getRect()
        ear, waist = w * 0.075, h * 0.1
        path = QPainterPath(QPointF(x + ear, y + waist * 0.35))
        path.cubicTo(x + w * 0.3, y + waist * 1.5, x + w * 0.7, y + waist * 1.5, x + w - ear, y + waist * 0.35)
        path.cubicTo(x + w + ear * 0.1, y - waist * 0.3, x + w + ear * 0.25, y + waist * 1.2, x + w - ear * 0.35, y + h * 0.24)
        path.cubicTo(x + w - ear * 1.1, y + h * 0.42, x + w - ear * 1.1, y + h * 0.58, x + w - ear * 0.35, y + h * 0.76)
        path.cubicTo(x + w + ear * 0.25, y + h - waist * 1.2, x + w + ear * 0.1, y + h + waist * 0.3, x + w - ear, y + h - waist * 0.35)
        path.cubicTo(x + w * 0.7, y + h - waist * 1.5, x + w * 0.3, y + h - waist * 1.5, x + ear, y + h - waist * 0.35)
        path.cubicTo(x - ear * 0.1, y + h + waist * 0.3, x - ear * 0.25, y + h - waist * 1.2, x + ear * 0.35, y + h * 0.76)
        path.cubicTo(x + ear * 1.1, y + h * 0.58, x + ear * 1.1, y + h * 0.42, x + ear * 0.35, y + h * 0.24)
        path.cubicTo(x - ear * 0.25, y + waist * 1.2, x - ear * 0.1, y - waist * 0.3, x + ear, y + waist * 0.35)
        path.closeSubpath()
        return path

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        colours = chat_colours()
        cloth = colours.pill.face
        if self.underMouse() or self.isDown():
            cloth = mix(cloth, colours.pill.icon, 0.08)
        shade = mix(cloth, colours.frame_side, 0.3)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        rect = QRectF(self.rect()).adjusted(px(4), px(4), -px(4), -px(2))
        shape = self._shape(rect)
        painter.setBrush(QColor(0, 0, 0, 34))
        painter.drawPath(shape.translated(0, px(3)))
        painter.setBrush(QColor(cloth))
        painter.drawPath(shape)
        painter.save()
        painter.setClipPath(shape)
        dent = QRadialGradient(QPointF(0, 0), 1.0)                # where her head lies
        inner, outer = QColor(shade), QColor(shade)
        outer.setAlpha(0)
        dent.setColorAt(0.0, inner)
        dent.setColorAt(1.0, outer)
        painter.translate(rect.center().x(), rect.top() + rect.height() * 0.6)
        painter.scale(rect.width() * 0.36, rect.height() * 0.4)
        painter.setBrush(dent)
        painter.drawEllipse(QPointF(0, 0), 1.0, 1.0)
        painter.restore()
        painter.setPen(QPen(QColor(shade), max(1.2, px(2)), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        for side in (-1, 1):                                     # the folds that run in from its upper corners
            edge = rect.left() if side < 0 else rect.right()
            for drop, length in ((0.2, 0.15), (0.33, 0.1)):
                start = QPointF(edge - side * rect.width() * 0.085, rect.top() + rect.height() * drop)
                fold = QPainterPath(start)
                end = QPointF(start.x() - side * rect.width() * length, start.y() + rect.height() * 0.12)
                fold.quadTo(QPointF((start.x() + end.x()) / 2, start.y() + rect.height() * 0.02), end)
                painter.drawPath(fold)
        if self.hasFocus():
            painter.setPen(QPen(QColor(colours.frame_ink), max(2, px(2))))
            painter.drawPath(shape)
        painter.end()


__all__ = ['HEAD_HEIGHT', 'Nest', 'NestErrands', 'Pillow']
