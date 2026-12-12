"""2026-12-11 (motion workbench M4): pen pressure from a WinTab driver, with a stand-in for the driver.

The stand-in answers the calls of ``wintab32.dll`` the module makes and keeps a queue as the real one does (full:
the newest packets are lost). No test machine has a tablet; with a real one nothing is proven here.
"""
import ctypes

import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication, QWidget

from twobyteasr.studio import wintab_input as wt

GRID = 44704, 27940                             # a tablet 8.8 x 5.5 inches at 5080 lines
SCREEN = 2560, 1440
ORIGIN = 100, 50                                # where the window's inside is on the screen


class Driver:
    """What the module uses of wintab32.dll."""

    def __init__(self, tablets=1, top=8191):
        self.tablets, self.top, self.queue, self.size, self.calls, self.lost = tablets, top, [], 8, [], 0
        self.asked = None

    def WTInfoW(self, category, index, out):
        if category == 0:
            return 1
        target = out._obj
        if category == wt.WTI_INTERFACE:
            target.value = self.tablets
        elif category == wt.WTI_DEFSYSCTX:
            target.in_ext_x, target.in_ext_y, target.options, target.button_down = *GRID, 1, 0xffffffff
            target.sys_ext_x, target.sys_ext_y, target.device = *SCREEN, 0xffffffff
        elif category == wt.WTI_DEVICES and index == wt.DVC_NPRESSURE:
            target.low, target.high = 0, self.top
        else:
            return 0
        return ctypes.sizeof(target)

    def WTOpenW(self, window, wish, on):
        self.asked = wt.LogContext.from_buffer_copy(wish._obj)
        self.calls.append('open')
        return 0x7fff12345678                   # a handle is 64 bits wide

    def _called(self, name, context):
        assert context == 0x7fff12345678
        self.calls.append(name)
        return 1

    def WTClose(self, context):
        return self._called('close', context)

    def WTEnable(self, context, on):
        return self._called('on' if on else 'off', context)

    def WTOverlap(self, context, on):
        return self._called('front', context)

    def WTQueueSizeSet(self, context, size):
        self.size = size
        return 1

    def WTPacketsGet(self, context, most, out):
        taken, self.queue = self.queue[:most], self.queue[most:]
        for number, packet in enumerate(taken):
            out._obj[number] = packet
        return len(taken)

    def send(self, x, y, pressure, *, time=0, status=0, azimuth=0, altitude=900, twist=0):
        """A packet at screen pixel (x, y)."""
        if len(self.queue) >= self.size:
            self.lost += 1
            return
        self.queue.append(wt.Packet(status=status, time=time, cursor=1, buttons=int(pressure > 0), x=round(x*GRID[0]/SCREEN[0]),
                                    y=round(y*GRID[1]/SCREEN[1]), pressure=pressure, azimuth=azimuth, altitude=altitude, twist=twist))


@pytest.fixture
def pad():
    QApplication.instance() or QApplication([])
    window = QWidget()
    window.resize(900, 600)
    canvas = QWidget(window)
    canvas.setGeometry(40, 30, 800, 500)
    driver = Driver()
    pen = wt.WinTabPen(library=driver, origin=lambda _window: ORIGIN)
    yield pen, driver, canvas
    pen.close()


def _screen(x, y):
    """The screen pixel of a place on the canvas."""
    return x+ORIGIN[0]+40, y+ORIGIN[1]+30


def _mouse(x, y, kind=QEvent.Type.MouseMove):
    spot = QPointF(x, y)
    return QMouseEvent(kind, spot, spot, Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)


def test_the_structures_have_the_sizes_of_the_interface():
    assert ctypes.sizeof(wt.LogContext) == 212 and ctypes.sizeof(wt.Axis) == 16 and ctypes.sizeof(wt.Packet) == 40


def test_a_press_by_a_pen_has_its_weight_tilt_and_fine_place(pad):
    pen, driver, canvas = pad
    assert pen.start(canvas) and driver.calls[:3] == ['open', 'on', 'front'] and driver.size == wt.QUEUE
    assert driver.asked.data == wt.PACKET_DATA and (driver.asked.out_ext_x, driver.asked.out_ext_y) == (GRID[0], -GRID[1])
    assert driver.asked.options & 1, 'the context still moves the cursor'
    driver.send(*_screen(200, 100), 0, time=1000)
    driver.send(*_screen(200.4, 100.3), 4096, time=1005, azimuth=900, altitude=600, twist=300)
    first = pen.down(canvas, _mouse(200, 100, QEvent.Type.MouseButtonPress))
    assert first is not None and first.pressure == pytest.approx(.5, abs=.001) and not pen.eraser
    assert (first.x, first.y) == pytest.approx((200.4, 100.3), abs=.06), 'finer than a pixel'
    assert (first.tilt_x, first.tilt_y) == pytest.approx((30., 0.), abs=.01) and first.rotation == pytest.approx(330.)
    # every packet counts, however few mouse events there are
    for number in range(1, 21):
        driver.send(*_screen(200+number, 100), 4096+number*100, time=1005+number*5)
    taken = pen.take(canvas, _mouse(220, 100))
    assert len(taken) == 20 and [round(item.x) for item in taken] == list(range(201, 221))
    assert [item.time for item in taken] == [1005.+5*number for number in range(1, 21)]
    assert all(before.pressure < after.pressure for before, after in zip(taken, taken[1:]))
    # the lift: its place counts, the line does not thin out to nothing, and what hovers after it is not drawn
    driver.send(*_screen(225, 100), 0, time=1110)
    driver.send(*_screen(260, 140), 0, time=1115)
    end = pen.take(canvas, _mouse(225, 100, QEvent.Type.MouseButtonRelease))
    assert len(end) == 1 and end[0].pressure == pytest.approx(taken[-1].pressure) and end[0].x == pytest.approx(225, abs=.1)
    assert pen.take(canvas, _mouse(260, 140)) == []


def test_a_mouse_press_stays_a_mouses(pad, monkeypatch):
    pen, driver, canvas = pad
    assert pen.down(canvas, _mouse(10, 10)) is None, 'not started'
    pen.start(canvas)
    assert pen.down(canvas, _mouse(10, 10)) is None, 'no pen near the tablet'
    driver.send(*_screen(10, 10), 0, time=1)
    waited = []
    monkeypatch.setattr(wt, 'sleep', lambda seconds: waited.append(seconds))
    pen._hover()
    assert pen.down(canvas, _mouse(10, 10)) is None and waited, 'a pen that only hovers: waited a moment for it to touch'
    waited.clear()
    pen.seen -= 1000
    assert pen.down(canvas, _mouse(10, 10)) is None and not waited, 'a pen put away a second ago is not waited for'


def test_a_packet_a_moment_behind_its_click_is_waited_for(pad, monkeypatch):
    pen, driver, canvas = pad
    pen.start(canvas)
    driver.send(*_screen(50, 50), 0, time=1)
    pen._hover()
    monkeypatch.setattr(wt, 'sleep', lambda _seconds: driver.send(*_screen(50, 50), 8191, time=6))
    first = pen.down(canvas, _mouse(50, 50))
    assert first is not None and first.pressure == 1.


def test_a_stroke_begins_where_the_pen_is_though_the_last_lift_came_late(pad):
    """The mouse button went up before the driver's lift packet: the next stroke starts at its own first packet."""
    pen, driver, canvas = pad
    pen.start(canvas)
    driver.send(*_screen(100, 100), 4000)
    pen.down(canvas, _mouse(100, 100, QEvent.Type.MouseButtonPress))
    driver.send(*_screen(120, 100), 4000)
    pen.take(canvas, _mouse(120, 100, QEvent.Type.MouseButtonRelease))
    driver.send(*_screen(124, 100), 3000)               # still the old stroke
    driver.send(*_screen(126, 100), 0)                  # its lift, after the release
    driver.send(*_screen(300, 250), 0)                  # on the way
    driver.send(*_screen(400, 300), 5000)               # the next one
    driver.send(*_screen(402, 300), 5200)
    first = pen.down(canvas, _mouse(400, 300, QEvent.Type.MouseButtonPress))
    assert (first.x, first.y) == pytest.approx((400., 300.), abs=.06) and first.pressure == pytest.approx(5000/8191)
    assert not pen._by_mouse, 'its own places count, not those of the mouse'
    rest = pen.take(canvas, _mouse(402, 300))
    assert [(round(one.x), one.pressure) for one in rest] == [(402, pytest.approx(5200/8191))]
    driver.send(*_screen(405, 300), 5300)
    assert len(pen.take(canvas, _mouse(405, 300))) == 1, 'and it goes on'


def test_the_eraser_end_and_a_tablet_in_mouse_mode(pad):
    pen, driver, canvas = pad
    pen.start(canvas)
    driver.send(2000, 1200, 2000, time=1, status=wt.TPS_INVERT)         # nowhere near the pointer
    first = pen.down(canvas, _mouse(300, 200))
    assert pen.eraser and (first.x, first.y) == (300., 200.), 'the mouse says where'
    for number in range(4):
        driver.send(2010+number, 1200, 3000, time=10+number)
    taken = pen.take(canvas, _mouse(340, 220))
    assert [(item.x, item.y) for item in taken] == [(310., 205.), (320., 210.), (330., 215.), (340., 220.)]
    assert all(item.pressure == pytest.approx(3000/8191) for item in taken), 'and the pen how hard'


def test_a_hovering_pen_never_fills_the_queue(pad):
    pen, driver, canvas = pad
    pen.start(canvas)
    for burst in range(20):
        for number in range(40):
            driver.send(*_screen(burst, number), 0, time=burst*200+number*5)
        pen._hover()
    assert driver.lost == 0 and len(pen._waiting) == 1
    driver.send(*_screen(60, 60), 100, time=9000)
    assert pen.down(canvas, _mouse(60, 60)) is not None


def test_stop_close_and_a_broken_driver(pad):
    pen, driver, canvas = pad
    pen.start(canvas)
    pen.stop()
    assert driver.calls[-1] == 'off' and not pen._drain.isActive()
    assert pen.start(canvas) and driver.calls.count('open') == 1, 'the context is kept while no brush is in use'
    pen._front(Qt.ApplicationState.ApplicationActive)
    assert driver.calls[-1] == 'front'

    def broken(*_arguments):
        raise OSError('access violation')
    driver.WTPacketsGet = broken
    assert pen.down(canvas, _mouse(5, 5)) is None and pen.context is None and not pen.start(canvas), 'the mouse draws on'


def test_no_tablet_and_no_driver(monkeypatch):
    QApplication.instance() or QApplication([])
    canvas = QWidget()
    assert not wt.WinTabPen(library=Driver(tablets=0)).start(canvas)
    monkeypatch.setattr(wt, 'installed', lambda: None)
    pen = wt.WinTabPen()
    assert not pen.start(canvas) and pen.down(canvas, _mouse(1, 1)) is None
    pen.stop()
    pen.close()


def test_the_place_follows_the_screens_scale(monkeypatch):
    QApplication.instance() or QApplication([])
    canvas, driver = QWidget(), Driver()
    canvas.resize(400, 300)
    monkeypatch.setattr(canvas, 'devicePixelRatioF', lambda: 1.5, raising=False)
    pen = wt.WinTabPen(library=driver, origin=lambda _window: (300, 150))
    pen.start(canvas)
    driver.send(300+1.5*80, 150+1.5*40, 500, time=1)
    first = pen.down(canvas, _mouse(80, 40))
    assert (first.x, first.y) == pytest.approx((80., 40.), abs=.1)
    assert canvas.mapFrom(canvas, QPoint(0, 0)) == QPoint(0, 0)
    pen.close()
