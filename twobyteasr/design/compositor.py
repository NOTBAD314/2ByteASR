"""Pictures moved by Windows' own compositor (DirectComposition) instead of the GUI thread (2026-12-18).

User (2026-12-18, after five rounds of work on the dialog motion): every dialog still stutters; the
motion has to be smooth whatever happens, loading may take its time. Until now each frame was a paint
of a dialog-sized picture on the GUI thread (28-42 ms each), in between everything else that thread
does when a window opens: building it, its first layout, its first paint. Any of that was a hole.

Here the GUI thread says once what should happen ("this picture goes from here to there in 220 ms, on
this curve") and commits it. The desktop compositor then plays it at the display's refresh rate in its
own process: a GUI thread that is busy for half a second does not cost a single frame.

A ``Stage`` is a click-through window without a surface of its own; its ``Layer``s are pictures or flat
colours, in physical pixels. Nothing here knows about dialogs or pages. ``available()`` is False off
Windows, offscreen, with ``TWOBYTEASR_COMPOSITOR=0`` and where no Direct3D device can be made; callers
then keep the painted motion they had. Plain COM through ctypes: nothing to install or to bundle.
"""
from __future__ import annotations

import ctypes
import logging
import os
import sys
import threading
import time
import uuid
from ctypes import POINTER, byref, c_byte, c_double, c_float, c_int, c_long, c_uint, c_void_p

log = logging.getLogger(__name__)


def _guid(text: str):
    return (c_byte * 16).from_buffer_copy(uuid.UUID(text).bytes_le)


DXGI_DEVICE = _guid('54ec77fa-1377-44e6-8c32-88fd5f44c84c')
DCOMP_DEVICE = _guid('c37ea93a-e7aa-450d-b16f-9746cb0407f3')
TEXTURE = _guid('6f15aaf2-d208-4e89-9ab4-489535d34f9c')
BGRA8, PREMULTIPLIED, IGNORED = 87, 1, 3
CURVE_STEPS = 12                # cubic pieces an easing curve is cut into
_PROTOTYPES: dict = {}


class _Box(ctypes.Structure):
    _fields_ = [(n, c_uint) for n in ('left', 'top', 'front', 'right', 'bottom', 'back')]


class _Point(ctypes.Structure):
    _fields_ = [('x', c_long), ('y', c_long)]


def _call(thing, index: int, kinds=(), *values, result=c_long):
    """Method ``index`` of a COM object's table."""
    key = (result, kinds)
    prototype = _PROTOTYPES.get(key)
    if prototype is None:
        prototype = _PROTOTYPES[key] = ctypes.WINFUNCTYPE(result, c_void_p, *kinds)
    table = ctypes.cast(thing, POINTER(POINTER(c_void_p))).contents
    answer = prototype(table[index])(thing, *values)
    if result is c_long and answer < 0:
        raise OSError(f'compositor call {index} failed: {answer & 0xffffffff:#010x}')
    return answer


class _Object:
    """Owns one reference."""

    def __init__(self, pointer):
        self.pointer = pointer

    def call(self, index, kinds=(), *values):
        return _call(self.pointer, index, kinds, *values)

    def make(self, index, kinds=(), *values) -> '_Object':
        made = c_void_p()
        self.call(index, (*kinds, c_void_p), *values, byref(made))
        return _Object(made)

    def release(self):
        pointer, self.pointer = self.pointer, None
        if pointer:
            _call(pointer, 2, result=c_uint)

    def __del__(self):
        if self.pointer and not sys.is_finalizing():
            try:
                self.release()
            except Exception:  # noqa: BLE001
                pass


class Device:
    """The Direct3D device pictures are uploaded with, and the composition device that plays them."""

    def __init__(self, *, software=False):
        create = ctypes.WinDLL('d3d11.dll').D3D11CreateDevice
        create.argtypes = [c_void_p, c_uint, c_void_p, c_uint, c_void_p, c_uint, c_uint, c_void_p, c_void_p, c_void_p]
        create.restype = c_long
        device, context = c_void_p(), c_void_p()
        # 1 = the graphics card, 5 = Windows' own software renderer; 0x20 = BGRA surfaces.
        answer = create(None, 5 if software else 1, None, 0x20, None, 0, 7, byref(device), None, byref(context))
        if answer < 0:
            raise OSError(f'no Direct3D device: {answer & 0xffffffff:#010x}')
        self.software = software
        self.direct3d, self.context = _Object(device), _Object(context)
        dxgi = c_void_p()
        self.direct3d.call(0, (c_void_p, c_void_p), byref(DXGI_DEVICE), byref(dxgi))
        dxgi = _Object(dxgi)
        make = ctypes.WinDLL('dcomp.dll').DCompositionCreateDevice
        make.argtypes, make.restype = [c_void_p, c_void_p, c_void_p], c_long
        composition = c_void_p()
        answer = make(dxgi.pointer, byref(DCOMP_DEVICE), byref(composition))
        if answer < 0:
            raise OSError(f'no composition device: {answer & 0xffffffff:#010x}')
        self.composition = _Object(composition)

    def lost(self) -> bool:
        valid = c_int()
        try:
            self.composition.call(26, (c_void_p,), byref(valid))
        except OSError:
            return True
        return not valid.value

    def commit(self):
        self.composition.call(3)

    def wait(self):
        """Until the compositor has taken the last commit (at most about a frame)."""
        self.composition.call(4)

    def surface(self, image) -> _Object:
        """``image`` (a QImage) uploaded; the compositor keeps its own copy."""
        from PySide6.QtGui import QImage
        from shiboken6 import VoidPtr
        solid = image.format() == QImage.Format.Format_RGB32     # what an opaque pixmap gives: no conversion
        picture = image if solid or image.format() == QImage.Format.Format_ARGB32_Premultiplied \
            else image.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
        width, height = picture.width(), picture.height()
        surface = self.composition.make(8, (c_uint, c_uint, c_uint, c_uint), width, height, BGRA8, IGNORED if solid else PREMULTIPLIED)
        texture, at = c_void_p(), _Point()
        surface.call(3, (c_void_p, c_void_p, c_void_p, c_void_p), None, byref(TEXTURE), byref(texture), byref(at))
        texture = _Object(texture)
        try:
            place = int(VoidPtr(picture.constBits()))
            box = _Box(at.x, at.y, 0, at.x + width, at.y + height, 1)
            _call(self.context.pointer, 48, (c_void_p, c_uint, c_void_p, c_void_p, c_uint, c_uint),
                  texture.pointer, 0, byref(box), place, picture.bytesPerLine(), 0, result=None)
        finally:
            surface.call(4)
        return surface

    def animation(self, pieces) -> _Object:
        """``pieces``: (at seconds, constant, linear, quadratic, cubic)...; the last is (end, value)."""
        made = self.composition.make(25)
        for at, a, b, c, d in pieces[:-1]:
            made.call(5, (c_double, c_float, c_float, c_float, c_float), at, a, b, c, d)
        made.call(8, (c_double, c_float), *pieces[-1])
        return made


# ---------------------------------------------------------------------- the one device
_lock = threading.Lock()
_device: Device | None = None
_failed_until = 0.0


def _wanted() -> bool:
    if sys.platform != 'win32' or os.environ.get('TWOBYTEASR_COMPOSITOR') == '0':
        return False
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() is not None and QApplication.platformName() == 'windows'


def device() -> Device | None:
    """The device, made on first use. A failure is not asked about again for a minute."""
    global _device, _failed_until
    if not _wanted():
        return None
    with _lock:
        if _device is not None and _device.lost():
            log.warning('the compositor device was lost; making a new one')
            _device = None
        if _device is None and time.monotonic() >= _failed_until:
            # Windows' software renderer first: it only carries the pictures to the compositor, which draws
            # them with the display's card either way. Measured here: 1770x1170 in 1-4 ms against 13-31 ms
            # through the graphics driver; no driver memory, and a driver that died cannot stop it.
            for software in (True, False):
                try:
                    _device = Device(software=software)
                    break
                except (OSError, AttributeError, ValueError) as error:
                    log.warning('compositor device (software=%s): %s', software, error)
            else:
                _failed_until = time.monotonic() + 60
        return _device


def available() -> bool:
    return device() is not None


def prepare() -> None:
    """Make the device ahead of the first motion, off the GUI thread (20-150 ms)."""
    if _wanted() and _device is None:
        threading.Thread(target=device, name='compositor-device', daemon=True).start()


# ---------------------------------------------------------------------- curves
_CURVES: dict = {}


def _eased(tween):
    """``(k, slope)`` at evenly spaced times of ``tween``'s curve."""
    found = _CURVES.get(tween)
    if found is None:
        from .motion_tokens import easing_curve
        curve, tiny = easing_curve(tween), 1e-3
        found = []
        for step in range(CURVE_STEPS + 1):
            t = step / CURVE_STEPS
            low, high = max(0.0, t - tiny), min(1.0, t + tiny)
            found.append((curve.valueForProgress(t),
                          (curve.valueForProgress(high) - curve.valueForProgress(low)) / (high - low)))
        _CURVES[tween] = found
    return found


def pieces(start: float, end: float, tween, delay_ms: float = 0.0) -> list:
    """The cubic pieces of a value going from ``start`` to ``end`` on ``tween``."""
    span, wait, width = end - start, delay_ms / 1000.0, tween.ms / 1000.0 / CURVE_STEPS
    rows = [(0.0, start, 0.0, 0.0, 0.0)] if wait > 0 else []
    eased = _eased(tween)
    for index in range(CURVE_STEPS):
        (k0, s0), (k1, s1) = eased[index], eased[index + 1]
        v0, v1 = start + span * k0, start + span * k1
        m0, m1 = span * s0 / (tween.ms / 1000.0), span * s1 / (tween.ms / 1000.0)
        rows.append((wait + index * width, v0, m0, (3 * (v1 - v0) / width - 2 * m0 - m1) / width,
                     (2 * (v0 - v1) / width + m0 + m1) / (width * width)))
    rows.append((wait + tween.ms / 1000.0, end))
    return rows


# ---------------------------------------------------------------------- windows and layers
class _Holder:
    """What can carry layers: a stage, or a layer (its children move, scale and fade with it)."""

    visual: _Object
    device: Device

    def _hold(self, layer, surface=None):
        if surface is not None:
            layer.visual.call(15, (c_void_p,), surface.pointer)
        self.visual.call(16, (c_void_p, c_int, c_void_p), layer.visual.pointer, 0, None)  # on top of the others
        self.layers.append(layer)
        return layer

    def group(self, width=0, height=0) -> 'Layer':
        """Nothing of its own to show: moves what is put into it as one piece."""
        return self._hold(Layer(self.device, width, height))

    def picture(self, image) -> 'Layer':
        """``image`` (a QImage) 1:1 in desktop pixels."""
        return self._hold(Layer(self.device, image.width(), image.height()), self.device.surface(image))

    def fill(self, color, width: int, height: int) -> 'Layer':
        """A flat colour: one pixel, stretched."""
        from PySide6.QtGui import QImage
        dot = QImage(1, 1, QImage.Format.Format_ARGB32_Premultiplied)
        dot.fill(color)
        layer = self._hold(Layer(self.device, width, height), self.device.surface(dot))
        layer.visual.call(11, (c_int,), 0)
        return layer.put(sx=width, sy=height)

    def turntable(self, width, height) -> 'Turntable':
        """A group that turns around its middle: ``angle=`` in degrees, clockwise (it has no ``scale``)."""
        return self._hold(Turntable(self.device, width, height))

    def drop(self, layer):
        if layer in self.layers:
            self.visual.call(17, (c_void_p,), layer.visual.pointer)
            self.layers.remove(layer)

    def clear(self):
        self.visual.call(18)
        self.layers.clear()


class Layer(_Holder):
    """One picture, flat colour or group. ``play`` animates, ``put`` sets at once; both with the next commit."""

    def __init__(self, made: Device, width, height):
        self.device, self.width, self.height = made, width, height
        composition = made.composition
        self.layers: list[Layer] = []
        self.visual = composition.make(7)
        self.visual.call(11, (c_int,), 1)                       # linear interpolation while it is scaled
        self.scale = composition.make(13)
        self.effect = composition.make(23)
        self.visual.call(7, (c_void_p,), self.scale.pointer)
        self.visual.call(10, (c_void_p,), self.effect.pointer)
        self._parts = dict(x=(self.visual, 3, 4), y=(self.visual, 5, 6), sx=(self.scale, 3, 4), sy=(self.scale, 5, 6),
                           opacity=(self.effect, 3, 4))
        self._plays = {name: (value, value, None, 0.0, 0.0) for name, value in
                       dict(x=0.0, y=0.0, sx=1.0, sy=1.0, opacity=1.0).items()}

    def put(self, **values):
        if 'scale' in values:
            values['sx'] = values['sy'] = values.pop('scale')
        for name, value in values.items():
            part, _animated, fixed = self._parts[name]
            part.call(fixed, (c_float,), float(value))
            self._plays[name] = (float(value), float(value), None, 0.0, 0.0)
        return self

    def play(self, tween, delay_ms: float = 0.0, **spans):
        """``x=(from, to)``, ``y=``, ``scale=`` (or ``sx=`` / ``sy=``), ``opacity=`` on ``tween``; a plain value
        goes there from where the layer is now."""
        if 'scale' in spans:
            spans['sx'] = spans['sy'] = spans.pop('scale')
        now = time.perf_counter()
        for name, span in spans.items():
            start, end = span if isinstance(span, tuple) else (self.now(name), span)
            part, animated, _fixed = self._parts[name]
            made = self.device.animation(pieces(float(start), float(end), tween, delay_ms))
            part.call(animated, (c_void_p,), made.pointer)
            self._plays[name] = (float(start), float(end), tween, now + delay_ms / 1000, tween.ms / 1000)
        return self

    def now(self, name: str) -> float:
        """Where the compositor has ``name`` at this moment (the same curve, the same clock)."""
        start, end, tween, began, seconds = self._plays[name]
        if tween is None:
            return end
        from .motion_tokens import easing_curve
        k = min(1.0, max(0.0, (time.perf_counter() - began) / seconds)) if seconds else 1.0
        return start + (end - start) * easing_curve(tween).valueForProgress(k)


class Turntable(Layer):
    """A layer with an angle instead of a scale: a visual carries one transform."""

    def __init__(self, made: Device, width, height):
        super().__init__(made, width, height)
        self.turn = made.composition.make(14)
        self.visual.call(7, (c_void_p,), self.turn.pointer)
        self.turn.call(6, (c_float,), width / 2)
        self.turn.call(8, (c_float,), height / 2)
        self._parts = dict(x=self._parts['x'], y=self._parts['y'], angle=(self.turn, 3, 4),
                           opacity=self._parts['opacity'])
        self._plays['angle'] = (0.0, 0.0, None, 0.0, 0.0)


class Stage(_Holder):
    """A click-through window over another one, drawn by the compositor only. Reused (``acquire``)."""

    _idle: list = []
    _class = None

    def __init__(self, made: Device):
        self.device = made
        self.hwnd = self._window()
        self.target = made.composition.make(6, (c_void_p, c_int), self.hwnd, 1)
        self.visual = made.composition.make(7)
        self.target.call(3, (c_void_p,), self.visual.pointer)
        self.layers: list[Layer] = []
        self.rect = (0, 0, 0, 0)
        self.shown = False

    # ------------------------------------------------ the window
    @classmethod
    def _api(cls):
        from ctypes import wintypes as w
        user = ctypes.WinDLL('user32', use_last_error=True)
        user.CreateWindowExW.argtypes = [w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD, c_int, c_int, c_int, c_int,
                                         w.HWND, w.HMENU, w.HINSTANCE, c_void_p]
        user.CreateWindowExW.restype = w.HWND
        user.SetWindowPos.argtypes = [w.HWND, w.HWND, c_int, c_int, c_int, c_int, w.UINT]
        user.SetWindowLongPtrW.argtypes = [w.HWND, c_int, c_void_p]
        user.SetWindowLongPtrW.restype = c_void_p
        user.ShowWindow.argtypes = [w.HWND, c_int]
        user.DestroyWindow.argtypes = [w.HWND]
        user.GetWindow.argtypes, user.GetWindow.restype = [w.HWND, w.UINT], w.HWND
        user.SetLayeredWindowAttributes.argtypes = [w.HWND, w.COLORREF, w.BYTE, w.DWORD]
        user.DefWindowProcW.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM]
        user.DefWindowProcW.restype = c_void_p
        cls._api = classmethod(lambda _cls: user)
        return user

    @classmethod
    def _window(cls):
        from ctypes import wintypes as w
        user = cls._api()
        if cls._class is None:
            procedure = ctypes.WINFUNCTYPE(c_void_p, w.HWND, w.UINT, w.WPARAM, w.LPARAM)

            class WindowClass(ctypes.Structure):
                _fields_ = [('size', w.UINT), ('style', w.UINT), ('proc', procedure), ('extra', c_int), ('more', c_int),
                            ('instance', w.HINSTANCE), ('icon', w.HICON), ('cursor', w.HANDLE), ('brush', w.HBRUSH),
                            ('menu', w.LPCWSTR), ('name', w.LPCWSTR), ('small', w.HICON)]
            kernel = ctypes.WinDLL('kernel32')
            kernel.GetModuleHandleW.argtypes, kernel.GetModuleHandleW.restype = [w.LPCWSTR], w.HMODULE
            handler = procedure(lambda h, m, a, b: user.DefWindowProcW(h, m, a, b))
            made = WindowClass(ctypes.sizeof(WindowClass), 0, handler, 0, 0, kernel.GetModuleHandleW(None),
                               None, None, None, None, '2ByteASRMotionStage', None)
            user.RegisterClassExW.argtypes = [c_void_p]
            if not user.RegisterClassExW(byref(made)):
                raise ctypes.WinError(ctypes.get_last_error())
            cls._class = made                                    # keeps the handler alive
        # No redirection surface, layered + transparent (clicks go through), never active, no taskbar entry.
        hwnd = user.CreateWindowExW(0x00200000 | 0x00080000 | 0x20 | 0x08000000 | 0x80, '2ByteASRMotionStage', '',
                                    0x80000000, 0, 0, 1, 1, None, None, cls._class.instance, None)
        if not hwnd:
            raise ctypes.WinError(ctypes.get_last_error())
        user.SetLayeredWindowAttributes(hwnd, 0, 255, 2)
        try:
            off = c_int(1)
            ctypes.WinDLL('dwmapi').DwmSetWindowAttribute(w.HWND(hwnd), 3, byref(off), 4)
        except OSError:
            pass
        return hwnd

    @classmethod
    def acquire(cls, owner: int, rect, *, above: int | None = None) -> 'Stage | None':
        """A stage over ``rect`` (x, y, width, height in desktop pixels), owned by the window ``owner`` so it
        stays with it, directly above ``above`` (default: above everything ``owner`` has open)."""
        made = device()
        if made is None:
            return None
        try:
            while cls._idle:
                stage = cls._idle.pop()
                if stage.device is made:
                    break
                stage.destroy()
            else:
                stage = cls(made)
            stage.place(rect, owner=owner, above=above)
        except OSError:
            log.exception('no motion stage')
            return None
        return stage

    def place(self, rect, *, owner=None, above=None, keep=False):
        """``keep``: only move and size it, in its place among the windows."""
        user = self._api()
        if owner is not None:
            user.SetWindowLongPtrW(self.hwnd, -8, owner)
        self.rect = tuple(int(v) for v in rect)
        after = 0
        if above:
            after = user.GetWindow(above, 3) or 0               # the window just over ``above``
            if after == self.hwnd:
                after = user.GetWindow(self.hwnd, 3) or 0
        user.SetWindowPos(self.hwnd, after, *self.rect, 0x10 | 0x200 | (0x4 if keep else 0))  # never activated

    # ------------------------------------------------ on and off the screen
    def show(self):
        """Commit what was put and played, and put the window on the screen."""
        self.device.commit()
        if not self.shown:
            self.shown = True
            self._api().SetWindowPos(self.hwnd, None, 0, 0, 0, 0, 0x1 | 0x2 | 0x4 | 0x10 | 0x40 | 0x200)

    def commit(self):
        self.device.commit()

    def release(self):
        """Off the screen, its pictures let go; the window is kept for the next motion."""
        if self.hwnd is None:
            return
        user = self._api()
        self.shown = False
        user.ShowWindow(self.hwnd, 0)
        user.SetWindowLongPtrW(self.hwnd, -8, None)
        try:
            self.clear()
            self.device.commit()
        except OSError:
            self.destroy()
            return
        if len(self._idle) < 3 and self not in self._idle:
            self._idle.append(self)
        elif self not in self._idle:
            self.destroy()

    def destroy(self):
        hwnd, self.hwnd = self.hwnd, None
        if hwnd:
            self._api().DestroyWindow(hwnd)


def window_rect(hwnd: int, *, inside=False, visible=False):
    """A window's place on the desktop in pixels ``(x, y, width, height)``; ``inside``: its client area;
    ``visible``: without the invisible edges Windows adds to a framed window."""
    from ctypes import wintypes as w
    user = ctypes.WinDLL('user32')
    rect, at = w.RECT(), w.POINT(0, 0)
    if visible and ctypes.WinDLL('dwmapi').DwmGetWindowAttribute(w.HWND(hwnd), 9, byref(rect), 16) == 0:
        return rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top
    if inside:
        user.GetClientRect(w.HWND(hwnd), byref(rect))
        user.ClientToScreen(w.HWND(hwnd), byref(at))
        return at.x, at.y, rect.right, rect.bottom
    user.GetWindowRect(w.HWND(hwnd), byref(rect))
    return rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top


def window_image(hwnd: int):
    """A framed window with its title bar, as a QImage of its ``visible`` rect (None when Windows gives none)."""
    from ctypes import wintypes as w
    from PySide6.QtGui import QImage
    x, y, width, height = window_rect(hwnd)
    if width <= 0 or height <= 0:
        return None
    user, gdi = ctypes.WinDLL('user32'), ctypes.WinDLL('gdi32')
    user.GetDC.argtypes, user.GetDC.restype = [w.HWND], w.HDC
    user.ReleaseDC.argtypes = [w.HWND, w.HDC]
    user.PrintWindow.argtypes = [w.HWND, w.HDC, w.UINT]
    gdi.CreateCompatibleDC.argtypes, gdi.CreateCompatibleDC.restype = [w.HDC], w.HDC
    gdi.CreateDIBSection.argtypes = [w.HDC, c_void_p, w.UINT, c_void_p, w.HANDLE, w.DWORD]
    gdi.CreateDIBSection.restype = w.HBITMAP
    gdi.SelectObject.argtypes, gdi.SelectObject.restype = [w.HDC, w.HANDLE], w.HANDLE
    gdi.DeleteObject.argtypes, gdi.DeleteDC.argtypes = [w.HANDLE], [w.HDC]
    screen = user.GetDC(None)
    memory = gdi.CreateCompatibleDC(screen)
    head, bits = (c_long * 10)(40, width, -height, 1 | 32 << 16), c_void_p()
    bitmap = gdi.CreateDIBSection(memory, head, 0, byref(bits), None, 0)
    image = None
    if bitmap:
        before = gdi.SelectObject(memory, bitmap)
        if user.PrintWindow(hwnd, memory, 2):                   # 2: what the compositor has of it
            whole = QImage(ctypes.string_at(bits, width * height * 4), width, height, width * 4,
                           QImage.Format.Format_RGB32)
            left, top, w_, h_ = window_rect(hwnd, visible=True)
            image = whole.copy(left - x, top - y, w_, h_)
        gdi.SelectObject(memory, before)
        gdi.DeleteObject(bitmap)
    gdi.DeleteDC(memory)
    user.ReleaseDC(None, screen)
    return image


def cloak(hwnd: int, hidden: bool) -> bool:
    """Keep a window off the screen while it is shown, active and painting (the compositor skips it)."""
    from ctypes import wintypes as w
    value = c_int(1 if hidden else 0)
    try:
        return ctypes.WinDLL('dwmapi').DwmSetWindowAttribute(w.HWND(hwnd), 13, byref(value), 4) == 0
    except (OSError, AttributeError):
        return False


__all__ = ['Layer', 'Stage', 'Turntable', 'available', 'cloak', 'device', 'pieces', 'prepare', 'window_image', 'window_rect']
