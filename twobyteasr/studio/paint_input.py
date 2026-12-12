"""Pen and mouse events on their way to a stroke (2026-12-11, motion workbench M3).

``reading`` turns a ``QTabletEvent`` or a ``QMouseEvent`` into one ``Reading`` in widget pixels, sub-pixel
positions kept. ``PenBuffer`` takes every reading the moment it comes and gives them out at most once per
display frame: a tablet sends 130 to 300 events a second, the screen shows 60 to 144 pictures, and drawing
(or asking the player to show something) once per event would fall behind the pen. Nothing is dropped: the
buffer only decides when the readings are drawn, the stroke gets every one of them.

Windows stamps input in steps of about 16 ms, so several readings share one time. Their speed would come out
as "standing still, then a jump", which the smoothing and the simulated pressure of a mouse see; readings with
one stamp are spread evenly over the time since the stamp before.
"""
from __future__ import annotations

from collections import namedtuple
from time import perf_counter

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtGui import QGuiApplication, QPointingDevice, QTabletEvent

# x, y in widget pixels; pressure 0..1; tilt and rotation in degrees; time in ms on the event's own clock
Reading = namedtuple('Reading', 'x y pressure tilt_x tilt_y rotation time')
MOUSE_PRESSURE = .5                 # a mouse has none; the kernel works one out from the speed ('simulate')
CONTINUED_MS = 1.                   # between readings of one stamp that came after the stamp was already drawn


def is_pen(event) -> bool:
    return isinstance(event, QTabletEvent)


def is_eraser(event) -> bool:
    """The other end of the pen."""
    return is_pen(event) and event.pointerType() == QPointingDevice.PointerType.Eraser


def is_barrel(event) -> bool:
    """A button on the side of the pen, pressed together with the tip or alone."""
    side = Qt.MouseButton.RightButton | Qt.MouseButton.MiddleButton
    return is_pen(event) and bool((event.buttons() | event.button()) & side)


def stamp(event) -> float:
    """When the event happened, in ms; 0 for one made by a program or a driver that gives no time (``put`` sees to it)."""
    return float(event.timestamp())


def reading(event) -> Reading:
    spot = event.position()
    if not is_pen(event):
        return Reading(spot.x(), spot.y(), MOUSE_PRESSURE, 0., 0., 0., stamp(event))
    return Reading(spot.x(), spot.y(), min(1., max(0., float(event.pressure()))), float(event.xTilt()), float(event.yTilt()),
                   float(event.rotation()) % 360., stamp(event))


def spread(readings, last=None):
    """``readings`` with their shared stamps spread out; ``last`` is the time of the reading before them."""
    result, at = [], 0
    while at < len(readings):
        time, end = readings[at].time, at
        while end < len(readings) and readings[end].time == time:
            end += 1
        count = end - at
        if last is None:                        # the first stamp: nothing to spread over, it ends where it says
            times = [time - CONTINUED_MS * (count - 1 - number) for number in range(count)]
        elif time > last:
            times = [last + (time - last) * (number + 1) / count for number in range(count)]
        else:                                   # the rest of a stamp drawn already, or a clock that went back
            times = [last + CONTINUED_MS * (number + 1) for number in range(count)]
        result += [item._replace(time=when) for item, when in zip(readings[at:end], times)]
        last, at = times[-1], end
    return result


def frame_ms(widget=None) -> float:
    """How long one picture of the widget's screen shows."""
    screen = widget.screen() if widget is not None else QGuiApplication.primaryScreen()
    rate = float(screen.refreshRate()) if screen is not None else 60.
    return 1000. / min(240., max(30., rate or 60.))


class PenBuffer(QObject):
    """Readings wait here for the next display frame; ``ready`` gives them out, oldest first."""

    ready = Signal(object)              # a list of Readings, times spread

    def __init__(self, widget=None, parent=None):
        super().__init__(parent)
        self.widget = widget
        self.waiting = []
        self.taken = 0                  # readings of this stroke given out so far
        self.frames = 0                 # in how many batches
        self._last = None
        self._clock = self._put = None  # (stamped?, ms to add); (time, when it came) of the newest reading
        self._drawn_at = 0.
        self._interval = 1000. / 60.
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.timeout.connect(self.flush)

    def begin(self):
        self.timer.stop()
        self.waiting, self.taken, self.frames, self._last, self._drawn_at = [], 0, 0, None, 0.
        self._clock = self._put = None
        self._interval = frame_ms(self.widget)

    def put(self, item: Reading):
        # An event without a time among others that have one (a lift, say) must not seem hours away from them:
        # where the two kinds meet, the time between them is how long it took to come.
        now = perf_counter() * 1000.
        stamped, time = item.time > 0, item.time or now
        if self._clock is None or self._clock[0] != stamped:
            self._clock = stamped, 0. if self._put is None else self._put[0] + now - self._put[1] - time
        item = item._replace(time=time + self._clock[1])
        self._put = item.time, now
        self.waiting.append(item)
        if not self.timer.isActive():   # at once after a rest, else when the next display frame is due
            since = perf_counter() * 1000. - self._drawn_at
            self.timer.start(max(0, round(self._interval - since)))

    def flush(self):
        """Give out what waits now (the timer does; the end of a stroke does, so its last readings count)."""
        self.timer.stop()
        waiting, self.waiting = self.waiting, []
        if not waiting:
            return
        self._drawn_at = perf_counter() * 1000.
        waiting = spread(waiting, self._last)
        self._last = waiting[-1].time
        self.taken += len(waiting)
        self.frames += 1
        self.ready.emit(waiting)

    def rest(self, ms):
        """The next batch not before ``ms`` from now plus a display frame."""
        self._drawn_at = perf_counter() * 1000. + ms
