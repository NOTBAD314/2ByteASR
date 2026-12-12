"""Pen pressure from a WinTab driver (2026-12-11, motion workbench M4).

Qt reads pens through Windows Ink. With "Use Windows Ink" off in the tablet's own settings, or with an older
driver, a pen reaches the app as plain mouse clicks without pressure. Such drivers install ``wintab32.dll``; this
module asks it, over ctypes, what the pen did while the mouse events came:

* ``down(widget, event)``: was this mouse press made by a pen? Then its first ``Reading``, else None;
* ``take(widget, event)``: the readings since the last call, for every move and for the release.

A pen that Qt sees itself (``QTabletEvent``) never comes here, so there is nothing to choose: WinTab counts only for
strokes that would otherwise be a mouse's. The library is loaded when a brush is first taken up (``start``), never
when it is not installed; ``stop`` switches the context off while no brush is in use.

Places come from the tablet's own grid, finer than the screen's pixels. Where they do not agree with the mouse (a
tablet in "mouse" mode, a driver that reports the screens wrongly) the mouse says where and the pen how hard.

References: the WinTab 1.4 interface specification (structures, flags) and Wacom's public sample code notes. Tried with
a stand-in driver only; nobody has tried it with a real tablet yet.
"""
from __future__ import annotations

import ctypes
import math
import os
import sys
from pathlib import Path
from time import perf_counter, sleep

from PySide6.QtCore import QObject, QPointF, Qt, QTimer
from PySide6.QtGui import QGuiApplication

from .paint_input import Reading

# WTInfo: categories and what is asked of them
WTI_INTERFACE, WTI_DEFSYSCTX, WTI_DEVICES = 1, 4, 100
IFC_NDEVICES, DVC_NPRESSURE = 4, 15
# what a packet holds (bit order is the order of its fields)
PK_STATUS, PK_TIME, PK_CURSOR, PK_BUTTONS, PK_X, PK_Y, PK_PRESSURE, PK_ORIENTATION = 2, 4, 0x20, 0x40, 0x80, 0x100, 0x400, 0x1000
PACKET_DATA = PK_STATUS | PK_TIME | PK_CURSOR | PK_BUTTONS | PK_X | PK_Y | PK_PRESSURE | PK_ORIENTATION
TPS_PROXIMITY, TPS_INVERT = 1, 0x10         # the pen left the context; it is held by its other end
QUEUE, BATCH = 128, 64
DRAIN_MS = 80                               # a full queue loses the newest packets: it is emptied while the pen hovers
NEAR_MS, WAIT_MS = 250., 12.                # a pen seen this recently may have made a press; its packet may come this much later
FAR = 24.                                   # screen pixels between the pen's place and the mouse's: not the same thing


class LogContext(ctypes.Structure):
    _fields_ = [('name', ctypes.c_wchar * 40), ('options', ctypes.c_uint), ('status', ctypes.c_uint), ('locks', ctypes.c_uint),
                ('msg_base', ctypes.c_uint), ('device', ctypes.c_uint), ('rate', ctypes.c_uint),
                ('data', ctypes.c_uint32), ('mode', ctypes.c_uint32), ('move_mask', ctypes.c_uint32),
                ('button_down', ctypes.c_uint32), ('button_up', ctypes.c_uint32),
                *((f'{part}_{axis}', ctypes.c_int32) for part in ('in_org', 'in_ext', 'out_org', 'out_ext') for axis in 'xyz'),
                *((f'sens_{axis}', ctypes.c_uint32) for axis in 'xyz'),
                ('sys_mode', ctypes.c_int32), ('sys_org_x', ctypes.c_int32), ('sys_org_y', ctypes.c_int32),
                ('sys_ext_x', ctypes.c_int32), ('sys_ext_y', ctypes.c_int32),
                ('sys_sens_x', ctypes.c_uint32), ('sys_sens_y', ctypes.c_uint32)]


class Axis(ctypes.Structure):
    _fields_ = [('low', ctypes.c_int32), ('high', ctypes.c_int32), ('units', ctypes.c_uint32), ('resolution', ctypes.c_uint32)]


class Packet(ctypes.Structure):
    _fields_ = [('status', ctypes.c_uint), ('time', ctypes.c_uint32), ('cursor', ctypes.c_uint), ('buttons', ctypes.c_uint32),
                ('x', ctypes.c_int32), ('y', ctypes.c_int32), ('pressure', ctypes.c_uint),
                ('azimuth', ctypes.c_int32), ('altitude', ctypes.c_int32), ('twist', ctypes.c_int32)]


def tilt_of(azimuth, altitude):
    """Tenths of degrees round the compass and above the tablet, as Qt's x and y tilt in degrees."""
    up = math.radians(abs(altitude) / 10.)
    if up >= math.radians(89.95) or not altitude:           # upright, or a pen that does not say
        return 0., 0.
    round_ = math.radians(azimuth / 10.)
    return math.degrees(math.atan(math.sin(round_) / math.tan(up))), -math.degrees(math.atan(math.cos(round_) / math.tan(up)))


def installed() -> Path | None:
    """The driver's library, only from the system folder."""
    if sys.platform != 'win32':
        return None
    found = Path(os.environ.get('SystemRoot', r'C:\Windows')) / 'System32' / 'wintab32.dll'
    return found if found.is_file() else None


def _load():
    """The library with its functions typed, or None."""
    path = installed()
    if path is None:
        return None
    try:
        library = ctypes.WinDLL(str(path))
        handle = ctypes.c_void_p
        for name, result, arguments in (
                ('WTInfoW', ctypes.c_uint, (ctypes.c_uint, ctypes.c_uint, ctypes.c_void_p)),
                ('WTOpenW', handle, (handle, ctypes.c_void_p, ctypes.c_int)),
                ('WTClose', ctypes.c_int, (handle,)),
                ('WTEnable', ctypes.c_int, (handle, ctypes.c_int)),
                ('WTOverlap', ctypes.c_int, (handle, ctypes.c_int)),
                ('WTQueueSizeSet', ctypes.c_int, (handle, ctypes.c_int)),
                ('WTPacketsGet', ctypes.c_int, (handle, ctypes.c_int, ctypes.c_void_p))):
            function = getattr(library, name)
            function.restype, function.argtypes = result, arguments
        return library
    except (OSError, AttributeError):
        return None


def _client_origin(window):
    """Where the window's inside begins, in the screen's own pixels."""
    point = (ctypes.c_long * 2)(0, 0)
    ctypes.windll.user32.ClientToScreen(ctypes.c_void_p(int(window.winId())), point)
    return point[0], point[1]


class WinTabPen(QObject):
    """The pen of a WinTab driver beside the mouse events it makes."""

    def __init__(self, parent=None, *, library=None, origin=_client_origin):
        super().__init__(parent)
        self._library, self._origin = library, origin
        self._asked = library is not None           # the library is looked for once
        self.context, self._window, self._place = None, None, None
        self._pressure = 0, 1023
        self.seen, self.last = -1e9, None           # when the newest packet came, and the packet
        self.eraser = False                         # of the stroke ``down`` began
        self._touching, self._by_mouse, self._mouse, self._felt = False, False, None, 0.
        self._packets = (Packet * BATCH)()
        self._waiting = []                          # taken off the queue, not given out yet
        self._drain = QTimer(self, interval=DRAIN_MS)
        self._drain.timeout.connect(self._hover)
        QGuiApplication.instance().applicationStateChanged.connect(self._front)

    # ---- the driver
    def start(self, widget) -> bool:
        """A brush is in use over ``widget``: listen. False without a WinTab driver or tablet."""
        if not self._asked:
            self._asked, self._library = True, _load()
        if self._library is None:
            return False
        window = widget.window()
        try:
            if self.context is not None and self._window is not window:
                self._close()
            if self.context is None and not self._open(window):
                return False
            self._library.WTEnable(self.context, 1)
            self._library.WTOverlap(self.context, 1)
        except OSError:                             # a broken driver: the mouse still draws
            self._fail()
            return False
        self._drain.start()
        return True

    def stop(self):
        """No brush in use: the driver is left alone."""
        self._drain.stop()
        self._waiting, self._touching = [], False
        if self.context is not None:
            try:
                self._library.WTEnable(self.context, 0)
            except OSError:
                self._fail()

    def close(self):
        self._drain.stop()
        self._close()

    def _open(self, window):
        library, wish = self._library, LogContext()
        tablets = ctypes.c_uint(0)
        if not library.WTInfoW(0, 0, None) or not library.WTInfoW(WTI_INTERFACE, IFC_NDEVICES, ctypes.byref(tablets)) or not tablets.value:
            return False                            # installed, but its service is off or no tablet is there
        if not library.WTInfoW(WTI_DEFSYSCTX, 0, ctypes.byref(wish)) or not wish.in_ext_x or not wish.in_ext_y:
            return False
        wish.name = '2ByteASR'
        wish.data, wish.mode, wish.move_mask, wish.button_up = PACKET_DATA, 0, PACKET_DATA, wish.button_down
        wish.out_org_x = wish.out_org_y = 0         # the tablet's own grid, counted from its top left
        wish.out_ext_x, wish.out_ext_y = abs(wish.in_ext_x), -abs(wish.in_ext_y)
        context = library.WTOpenW(int(window.winId()), ctypes.byref(wish), 1)
        if not context:
            return False
        self.context, self._window = context, window
        self._place = (wish.sys_org_x, wish.sys_org_y, wish.sys_ext_x / abs(wish.out_ext_x), wish.sys_ext_y / abs(wish.out_ext_y))
        axis = Axis()
        device = wish.device if wish.device < 64 else 0
        if library.WTInfoW(WTI_DEVICES + device, DVC_NPRESSURE, ctypes.byref(axis)) and axis.high > axis.low:
            self._pressure = axis.low, axis.high
        library.WTQueueSizeSet(context, QUEUE)      # refused: the driver's own size stays, the queue is emptied often
        return True

    def _close(self):
        context, self.context = self.context, None
        self._waiting, self._touching = [], False
        if context is not None:
            try:
                self._library.WTClose(context)
            except OSError:
                pass

    def _fail(self):
        self._drain.stop()
        self.context = self._library = None
        self._waiting, self._touching = [], False

    def _front(self, state):
        """Back in front of the other programs: so is the context, or the tablet keeps talking to them."""
        if state == Qt.ApplicationState.ApplicationActive and self.context is not None and self._drain.isActive():
            try:
                self._library.WTOverlap(self.context, 1)
            except OSError:
                self._fail()

    def _read(self):
        """Everything off the driver's queue into ``_waiting``."""
        if self.context is None:
            return
        try:
            for _round in range(2 * QUEUE // BATCH + 1):
                count = self._library.WTPacketsGet(self.context, BATCH, ctypes.byref(self._packets))
                for number in range(min(count, BATCH)):
                    packet = Packet.from_buffer_copy(self._packets[number])
                    self._waiting.append(packet)
                    self.last, self.seen = packet, perf_counter() * 1000.
                if count < BATCH:
                    return
        except OSError:
            self._fail()

    def _hover(self):
        self._read()
        if not self._touching:
            del self._waiting[:-1]

    # ---- a stroke
    def _contact(self, packet):
        return not packet.status & TPS_PROXIMITY and (packet.pressure > self._pressure[0] or bool(packet.buttons & 1))

    def _begun(self):
        """The packet a new stroke begins with, None while it is not there."""
        self._read()
        if self._touching:                          # the last stroke's button went up first: up to its lift it is all its
            lift = next((number for number, packet in enumerate(self._waiting) if not self._contact(packet)), None)
            if lift is None:
                self._waiting = []
                return None
            del self._waiting[:lift + 1]
            self._touching = False
        return next((packet for packet in self._waiting if self._contact(packet)), None)

    def down(self, widget, event) -> Reading | None:
        """The first reading of a stroke when a pen made this mouse press, None when a mouse did."""
        if self.context is None:
            self._touching = False
            return None
        now = perf_counter() * 1000.
        touched = self._begun()
        while touched is None and now - self.seen < NEAR_MS and perf_counter() * 1000. - now < WAIT_MS:
            sleep(.001)                             # the pen is there: its packet is a moment behind the click
            touched = self._begun()
        if touched is None or now - self.seen >= NEAR_MS:
            self._waiting, self._touching = [], False
            return None
        del self._waiting[:self._waiting.index(touched) + 1]
        here = event.position()
        place = self._spot(widget, touched)
        self._by_mouse = math.hypot(place.x() - here.x(), place.y() - here.y()) > FAR / max(1., widget.devicePixelRatioF())
        self._mouse, self._touching = here, True
        self.eraser = bool(touched.status & TPS_INVERT)
        return self._reading(touched, here if self._by_mouse else place)

    def take(self, widget, event) -> list:
        """The readings of the stroke since the last call, oldest first; ``event``: the mouse event that came with them."""
        if not self._touching:
            return []
        self._read()
        packets, self._waiting = self._waiting, []
        lifted = next((number for number, packet in enumerate(packets) if not self._contact(packet)), None)
        if lifted is not None:                      # a lifted pen's place counts, its weight is that of just before
            packets = packets[:lifted + 1]
            self._touching = False
        before, here, result = self._mouse, event.position(), []
        for number, packet in enumerate(packets, 1):
            place = before + (here - before) * (number / len(packets)) if self._by_mouse else self._spot(widget, packet)
            result.append(self._reading(packet, place))
        if packets:
            self._mouse = here
        return result

    def _spot(self, widget, packet):
        """Where the packet is, in ``widget``'s pixels with their fractions."""
        left, top, per_x, per_y = self._place
        x0, y0 = self._origin(self._window)
        ratio = widget.devicePixelRatioF()
        spot = QPointF((left + packet.x * per_x - x0) / ratio, (top + packet.y * per_y - y0) / ratio)
        return spot if widget is self._window else widget.mapFrom(self._window, spot)

    def _reading(self, packet, place):
        low, high = self._pressure
        if self._contact(packet):
            self._felt = min(1., max(0., (packet.pressure - low) / (high - low)))
        twist = (360. - packet.twist / 10.) % 360.
        return Reading(place.x(), place.y(), self._felt, *tilt_of(packet.azimuth, packet.altitude), twist, float(packet.time))
