"""The project opening, played by Windows' compositor (2026-12-18, the user's pick: draft A 「直接落位」).

``loading_workbench`` says what the parts look like; here they move. A click-through stage lies over the
main window from the click until the workbench has taken over:

* the library fades out under the clicked cover, which flies to where the preview monitor is;
* the toolbar, the list, the tool panel and the timeline slide in from their four sides;
* a part that is ready lights up on it, and the playhead goes over the timeline as far as the opening is;
* at the end all of it fades off the real workbench while the playhead goes to the real one.

The GUI thread only says what should happen. Reading the project, building its timeline and starting the
player keep it busy for hundreds of milliseconds and cost the motion nothing, so the opening no longer
waits for the entrance either. Without the compositor the loading view shows the same picture at rest.
"""
from __future__ import annotations

import logging
import time

from PySide6.QtCore import QEvent, QObject, QPoint, QPointF, QRect, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QImage, QPainter

from ..design import compositor
from ..design.motion_tokens import FADE_EASE, Tween
from .loading_workbench import Playhead

log = logging.getLogger(__name__)

LAND = (.22, 1.0, .36, 1.0)                     # quick off the mark, long soft arrival
EVEN = (.65, 0.0, .2, 1.0)
COVER = Tween(560, LAND)
OLD_OUT = Tween(260, EVEN)
PART = Tween(460, LAND)
PART_FADE = Tween(300, FADE_EASE)
LIGHT = Tween(320, EVEN)
MOVE = Tween(340, EVEN)
HEAD_IN = Tween(200, FADE_EASE)
HEAD_STEP = Tween(900, (.2, .7, .2, 1.0))       # to the stage that has been reached ...
HEAD_CREEP = Tween(5000, (.1, .6, .3, 1.0))     # ... and on through the one that runs
HEAD_HOME = Tween(420, LAND)
OUT = Tween(300, EVEN)
# When each part starts, and from where (logical px).
FROM = dict(top=(90, 0, -52), list=(160, -70, 0), tools=(200, 70, 0), bar=(240, 0, 70), timeline=(280, 0, 90))
HEAD_AT = 420
ARRIVED_MS = max(at for at, _x, _y in FROM.values()) + PART.ms + 10
SAFETY_MS = 120_000


def usable(view) -> bool:
    """A visible, active window and a compositor to play on."""
    from ..design.panel_flight import usable as motion
    window = view.window()
    return bool(window is not None and window.isVisible() and not window.isMinimized() and window.isActiveWindow()
                and motion())


class OpeningMotion(QObject):
    """One opening, from the click to the workbench. ``view`` is the loading view under it."""

    def __init__(self, view):
        super().__init__(view)
        self.view = view
        self.window = view.window()
        self.stage = None
        self.groups = {}
        self.under = []                 # the ground and the window as it was
        self.head_label = None
        self.leaving = False
        self.began = time.perf_counter()
        self._text = None
        self._fraction = -1.0
        self._top = QTimer(self, singleShot=True)       # the toolbar is the real, clickable one once it is there
        self._top.timeout.connect(self._hand_over_top)
        self._end = QTimer(self, singleShot=True)
        self._end.timeout.connect(self.finish)

    # ------------------------------------------------ helpers
    def _px(self, value) -> float:
        return value * self.ratio

    def _since(self) -> float:
        return (time.perf_counter() - self.began) * 1000

    def left_ms(self) -> int:
        """How long the entrance still takes."""
        return 0 if self.stage is None or self.leaving else max(0, round(ARRIVED_MS - self._since()))

    def running(self) -> bool:
        return self.stage is not None

    def _image(self, pixmap) -> QImage:
        image = pixmap.toImage() if not isinstance(pixmap, QImage) else pixmap
        return image

    # ------------------------------------------------ in
    def enter(self, before, origin: QRect | None) -> bool:
        """``before``: the window's inside as it was; ``origin``: the clicked cover or button on the desktop."""
        view, window = self.view, self.window
        hwnd = int(window.winId())
        self.ratio = window.devicePixelRatioF() or 1.0
        try:
            rect = compositor.window_rect(hwnd, inside=True)
            self.stage = stage = compositor.Stage.acquire(hwnd, rect, above=hwnd)
            if stage is None:
                return False
            self.under = [stage.fill(QColor(view._surface_background), rect[2], rect[3])]
            if before is not None and not before.isNull():
                self.under.append(stage.picture(self._image(before)).play(OLD_OUT, opacity=(1.0, 0.0)))
            for name in ('monitor', 'top', 'list', 'tools', 'bar', 'timeline', 'cover', 'head'):
                self.groups[name] = stage.group()
            self._fly_cover(origin)
            stage.show()                                # it is moving before anything else is drawn
            stage.device.wait()                         # and on the screen before the view under it is
            self._bring_parts()
            self._bring_head()
            stage.commit()
        except OSError:
            log.exception('the workbench comes in without its motion')
            self.finish()
            return False
        window.installEventFilter(self)
        view.bar.carried = True
        self._top.start(ARRIVED_MS + 30)
        self._end.start(SAFETY_MS)
        return True

    def _fly_cover(self, origin):
        view = self.view
        box, place = view.cover.picture_rect(), view.cover.geometry().topLeft()
        goal = QRectF(box.topLeft() + QPointF(place), box.size())
        picture = self._image(view.cover.picture())
        self._cover_layer, self._cover_size = self.groups['cover'].picture(picture), goal.size()
        if origin is not None and not origin.isEmpty():
            at = QRectF(QPointF(self.window.mapFromGlobal(origin.topLeft())), origin.size())
        else:
            at = QRectF(goal.center().x() - goal.width() * .42, goal.center().y() - goal.height() * .42,
                        goal.width() * .84, goal.height() * .84)
        scale = max(at.width() / goal.width(), at.height() / goal.height())
        x = at.center().x() - goal.width() * scale / 2
        y = at.center().y() - goal.height() * scale / 2
        group = self.groups['cover']
        group.play(COVER, x=(self._px(x), self._px(goal.x())), y=(self._px(y), self._px(goal.y())), scale=(scale, 1.0))
        group.play(Tween(90, FADE_EASE), opacity=(0.0, 1.0))

    def _bring_parts(self):
        steps = self.view.steps_view
        monitor = steps.rect_of('monitor')
        self._screen = self.groups['monitor'].fill(QColor(0, 0, 0), round(self._px(monitor.width())),
                                                   round(self._px(monitor.height())))
        self.groups['monitor'].put(x=self._px(monitor.x()), y=self._px(monitor.y()))
        late = self._since()
        self.groups['monitor'].play(PART_FADE, max(0.0, 120 - late), opacity=(0.0, 1.0))
        for name, (at, dx, dy) in FROM.items():
            rect = steps.rect_of(name)
            if rect.isEmpty():
                continue
            group = self.groups[name]
            image = self._top_picture() if name == 'top' else steps.part_picture(name, self.ratio)
            group.picture(image)
            x, y, delay = self._px(rect.x()), self._px(rect.y()), max(0.0, at - self._since())
            group.play(PART, delay, x=(x + self._px(dx), x), y=(y + self._px(dy), y))
            group.play(PART_FADE, delay, opacity=(0.0, 1.0))

    def _top_picture(self) -> QImage:
        area = self.view.steps_view.rect_of('top').toAlignedRect()
        picture = self.view.grab(area).toImage()
        picture.setDevicePixelRatio(1.0)
        return picture

    def _track(self) -> QRect:
        bar = self.view.bar
        return QRect(bar.mapTo(self.view, QPoint()), bar.size())

    def _bring_head(self):
        bar, track, group = self.view.bar, self._track(), self.groups['head']
        self._line = group.fill(bar.line_color(), max(2, round(self._px(2))), round(self._px(track.height())))
        group.put(x=self._px(track.x() + bar.x_at(0) - 1), y=self._px(track.y()))
        group.play(HEAD_IN, max(0.0, HEAD_AT - self._since()), opacity=(0.0, 1.0))
        self.progress()

    def _hand_over_top(self):
        if self.stage is not None and not self.leaving:
            self._drop_ground()
            self.groups['top'].clear()
            self._commit()

    def _drop_ground(self):
        """The loading view under it has the same ground, and its buttons can be seen again."""
        for layer in self.under:
            self.stage.drop(layer)
        self.under = []

    # ------------------------------------------------ while it opens
    def _commit(self):
        try:
            self.stage.commit()
        except OSError:
            self.finish()

    def progress(self):
        """The playhead follows the loading view's: to the stage reached, and slowly on through the running one."""
        if self.stage is None or self.leaving:
            return
        bar, group = self.view.bar, self.groups['head']
        span = max(1, bar.maximum() - bar.minimum())
        done = bar.value() >= bar.maximum()
        reached = (bar.value() + (0 if done else .82)) / span
        try:
            if reached != self._fraction:
                self._fraction = reached
                group.play(HEAD_STEP if done else HEAD_CREEP, x=self._px(self._track().x() + bar.x_at(reached) - 1))
            if bar.line != self._text:
                self._text = bar.line
                if self.head_label is not None:
                    group.drop(self.head_label)
                self.head_label = group.picture(self._label(bar.line)).put(y=self._px(4))
            self.stage.commit()
        except OSError:
            self.finish()

    def _label(self, text) -> QImage:
        ratio, font = self.ratio, self.view.bar.font()
        from PySide6.QtGui import QFontMetricsF
        width = QFontMetricsF(Playhead.label_font(font)).horizontalAdvance(text) + 20
        image = QImage(max(1, round(width * ratio) + 1), round(Playhead.LABEL * ratio),
                       QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(Qt.GlobalColor.transparent)
        painter = QPainter(image)
        painter.scale(ratio, ratio)
        Playhead.paint_label(painter, text, font, self.view.bar.failed)
        painter.end()
        return image

    def light(self, name):
        """A part shows what the real one shows, over its bare shape (also while that still slides in)."""
        if self.stage is None or self.leaving or name not in self.groups:
            return
        try:
            self.groups[name].picture(self.view.steps_view.part_picture(name, self.ratio)).play(
                LIGHT, max(0.0, self.left_ms() - 260), opacity=(0.0, 1.0))
            self.stage.commit()
        except OSError:
            self.finish()

    def reshape(self):
        """The workbench turned out to be laid out otherwise than the last time: its parts go there."""
        if self.stage is None or self.leaving:
            return
        view, steps = self.view, self.view.steps_view
        try:
            for name in FROM:
                rect, group = steps.rect_of(name), self.groups[name]
                if name == 'top' or rect.isEmpty():
                    continue
                for layer in group.layers:
                    layer.play(LIGHT, LIGHT.ms, opacity=0.0)
                group.picture(steps.part_picture(name, self.ratio)).play(LIGHT, opacity=(0.0, 1.0))
                group.play(MOVE, x=self._px(rect.x()), y=self._px(rect.y()))
            monitor = steps.rect_of('monitor')
            self.groups['monitor'].play(MOVE, x=self._px(monitor.x()), y=self._px(monitor.y()))
            self._screen.play(MOVE, sx=round(self._px(monitor.width())), sy=round(self._px(monitor.height())))
            box, place = view.cover.picture_rect(), QPointF(view.cover.geometry().topLeft())
            self.groups['cover'].play(MOVE, x=self._px(box.x() + place.x()), y=self._px(box.y() + place.y()),
                                      scale=box.width() / max(1.0, self._cover_size.width()))
            track = self._track()
            self.groups['head'].play(MOVE, y=self._px(track.y()))
            self._line.put(sy=round(self._px(track.height())))
            self._fraction = -1.0
        except OSError:
            self.finish()
            return
        self.progress()

    def cover(self):
        """A cover that was still being read."""
        if self.stage is None or self.leaving:
            return
        view, group = self.view, self.groups['cover']
        try:
            picture = self._image(view.cover.picture())
            old = self._cover_layer
            # The group is as large as the first picture; a cover of another shape is placed around its middle.
            width, height = self._px(self._cover_size.width()), self._px(self._cover_size.height())
            self._cover_layer = group.picture(picture).put(x=(width - picture.width()) / 2,
                                                           y=(height - picture.height()) / 2)
            self._cover_layer.play(LIGHT, opacity=(0.0, 1.0))
            old.play(Tween(120, FADE_EASE), LIGHT.ms, opacity=(1.0, 0.0))
            self.stage.commit()
        except OSError:
            self.finish()

    # ------------------------------------------------ out
    def leave(self, playhead=None) -> bool:
        """Call while the loading view is still shown. The stage holds its picture until the window under it
        has been drawn, then fades. ``playhead``: ``(x, text)`` of the real one, in the window."""
        if self.stage is None:
            return False
        if self.leaving:
            return True
        self.leaving = True
        self._top.stop()
        try:
            group = self.groups['top']
            rect = self.view.steps_view.rect_of('top')
            group.clear()
            group.picture(self._top_picture()).put(opacity=1.0)
            group.put(x=self._px(rect.x()), y=self._px(rect.y()), opacity=1.0)
            self.stage.commit()
            self.stage.device.wait()
        except OSError:
            self.finish()
            return False
        QTimer.singleShot(0, self, lambda: self._fade_away(playhead))
        return True

    def _fade_away(self, playhead):
        if self.stage is None:
            return
        try:
            for name, group in self.groups.items():
                if name != 'head':
                    group.play(OUT, 30, opacity=(group.now('opacity'), 0.0))
            self._drop_ground()
            head, last = self.groups['head'], OUT.ms
            if playhead is not None:
                x, text = playhead
                if self.head_label is not None:
                    head.drop(self.head_label)
                self.head_label = head.picture(self._label(text)).put(y=self._px(4))
                self.head_label.put(x=-self.head_label.width / 2)
                head.play(HEAD_HOME, x=self._px(x - 1))
                head.play(Tween(120, FADE_EASE), HEAD_HOME.ms - 60, opacity=(head.now('opacity'), 0.0))
                last = HEAD_HOME.ms + 60
            else:
                head.play(Tween(140, FADE_EASE), opacity=(head.now('opacity'), 0.0))
            self.stage.commit()
        except OSError:
            self.finish()
            return
        self._end.start(last + 60)

    def give_way(self):
        """The opening failed: the loading view under it, with its message, shows through."""
        if self.stage is None or self.leaving:
            return
        self.leaving = True
        self._fade_away(None)

    def finish(self):
        self._top.stop()
        self._end.stop()
        stage, self.stage = self.stage, None
        if stage is None:
            return
        from shiboken6 import isValid
        if isValid(self.window):
            self.window.removeEventFilter(self)
        stage.release()
        self.groups = {}
        self.head_label = None
        if isValid(self.view):
            self.view.bar.carried = False
            self.view.bar.update()

    def eventFilter(self, watched, event):  # noqa: N802 - Qt override
        kind = event.type()
        if watched is self.window and self.stage is not None:
            if kind == QEvent.Type.Move:
                try:
                    self.stage.place(compositor.window_rect(int(self.window.winId()), inside=True), keep=True)
                except OSError:
                    self.finish()
            elif kind in (QEvent.Type.Resize, QEvent.Type.Hide, QEvent.Type.WindowStateChange):
                self.finish()                           # the view under it has the right size
        return False


__all__ = ['ARRIVED_MS', 'OpeningMotion', 'usable']
