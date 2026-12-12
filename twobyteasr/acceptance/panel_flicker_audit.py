"""Real-window check: black frames over the tool panel and the subtitle list (2026-12-10).

Runs only for ``TWOBYTEASR_ACCEPTANCE_SCENARIO=panel-flicker`` (isolated data, started by
``scripts/verify_panel_flicker_headed.py``). User: opening or closing windows and options, the
whole tool panel (and the subtitle list) flashed a black frame and came back at once.

While each action runs, a thread of its own reads every few milliseconds what the window manager
holds for the main window (a copy of its surface, no repaint asked for: what the screen would show,
video excepted) and for every other window of the app (a window up before it painted reads black);
the GUI thread meanwhile lays the window's kept cover (``StageCover``, where the transition
pictures are drawn) over the latest copy. A frame counts when a region (the tool panel, the
subtitle list) has 25 % more near-black pixels, or is 25 % darker, than both before the action and
after it settled. ``composite_frames`` reads ``PrintWindow`` renders instead (a fresh paint each
time). Every picture a transition took of the screen is measured where it was made; a private
desktop copies black, so ``transitions._desktop_pixels`` is emulated from the window's own copy.
Interface-zoom passes (``ui_zoom._apply_sheet`` / ``apply_to``) and whole-window
``setStyleSheet`` calls are timed per action.

What this cannot see: the desktop composer itself (a private desktop is never composed), so a
black frame made only there (layered windows, the video's own swap chain) does not show here.

The pointer is not moved: buttons are clicked by calling them, panels are toggled by their commands.
"""
from __future__ import annotations

import ctypes
import json
import os
import sys
import time
import traceback
from ctypes import wintypes
from pathlib import Path

DARK = 24              # max(R, G, B) below this is "near black"
BLACK_RISE = .25       # a region this much darker (share of its pixels) than before the action


def _gdi():
    user, gdi = ctypes.WinDLL('user32'), ctypes.WinDLL('gdi32')
    user.GetDC.restype = ctypes.c_void_p
    user.GetDC.argtypes = [wintypes.HWND]
    user.ReleaseDC.argtypes = [wintypes.HWND, ctypes.c_void_p]
    user.PrintWindow.argtypes = [wintypes.HWND, ctypes.c_void_p, wintypes.UINT]
    gdi.CreateCompatibleDC.restype = ctypes.c_void_p
    gdi.CreateCompatibleDC.argtypes = [ctypes.c_void_p]
    gdi.CreateCompatibleBitmap.restype = ctypes.c_void_p
    gdi.CreateCompatibleBitmap.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int]
    gdi.SelectObject.restype = ctypes.c_void_p
    gdi.SelectObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    gdi.DeleteObject.argtypes = [ctypes.c_void_p]
    gdi.DeleteDC.argtypes = [ctypes.c_void_p]
    gdi.GetDIBits.argtypes = [ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT, wintypes.UINT, ctypes.c_void_p,
                              ctypes.c_void_p, wintypes.UINT]
    return user, gdi


class _Header(ctypes.Structure):
    _fields_ = [('biSize', ctypes.c_uint32), ('biWidth', ctypes.c_long), ('biHeight', ctypes.c_long),
                ('biPlanes', ctypes.c_ushort), ('biBitCount', ctypes.c_ushort), ('biCompression', ctypes.c_uint32),
                ('biSizeImage', ctypes.c_uint32), ('biXPelsPerMeter', ctypes.c_long), ('biYPelsPerMeter', ctypes.c_long),
                ('biClrUsed', ctypes.c_uint32), ('biClrImportant', ctypes.c_uint32)]


def print_client(hwnd: int, width: int, height: int):
    """The window's client area as the composer has it (BGRA uint8 array), or None."""
    import numpy as np
    user, gdi = _gdi()
    source = user.GetDC(hwnd)
    memory = gdi.CreateCompatibleDC(source)
    bitmap = gdi.CreateCompatibleBitmap(source, width, height)
    previous = gdi.SelectObject(memory, bitmap)
    try:
        if not user.PrintWindow(hwnd, memory, 3):          # PW_CLIENTONLY | PW_RENDERFULLCONTENT
            return None
        header = _Header()
        header.biSize = ctypes.sizeof(_Header)
        header.biWidth, header.biHeight, header.biPlanes, header.biBitCount = width, -height, 1, 32
        buffer = np.empty((height, width, 4), np.uint8)
        if gdi.GetDIBits(memory, bitmap, 0, height, buffer.ctypes.data, ctypes.byref(header), 0) != height:
            return None
        return buffer
    finally:
        gdi.SelectObject(memory, previous)
        gdi.DeleteObject(bitmap)
        gdi.DeleteDC(memory)
        user.ReleaseDC(hwnd, source)


def copy_client(hwnd: int, width: int, height: int):
    """The window's client pixels as the window manager holds them now (BitBlt of its surface,
    no repaint asked for: a window shown before it painted reads black, as on the screen)."""
    import numpy as np
    user, gdi = _gdi()
    gdi.BitBlt.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                           ctypes.c_void_p, ctypes.c_int, ctypes.c_int, wintypes.DWORD]
    source = user.GetDC(hwnd)
    if not source:
        return None
    memory = gdi.CreateCompatibleDC(source)
    bitmap = gdi.CreateCompatibleBitmap(source, width, height)
    previous = gdi.SelectObject(memory, bitmap)
    try:
        if not gdi.BitBlt(memory, 0, 0, width, height, source, 0, 0, 0x00CC0020):
            return None
        header = _Header()
        header.biSize = ctypes.sizeof(_Header)
        header.biWidth, header.biHeight, header.biPlanes, header.biBitCount = width, -height, 1, 32
        buffer = np.empty((height, width, 4), np.uint8)
        if gdi.GetDIBits(memory, bitmap, 0, height, buffer.ctypes.data, ctypes.byref(header), 0) != height:
            return None
        return buffer
    finally:
        gdi.SelectObject(memory, previous)
        gdi.DeleteObject(bitmap)
        gdi.DeleteDC(memory)
        user.ReleaseDC(hwnd, source)


def process_windows(pid: int) -> list:
    """Visible top-level windows of ``pid``: (handle, class, (x, y, w, h), layered alpha or None)."""
    user = ctypes.WinDLL('user32')
    user.GetWindowLongW.restype = ctypes.c_long
    found = []
    callback = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)

    def visit(handle, _lparam):
        owner = wintypes.DWORD()
        user.GetWindowThreadProcessId(handle, ctypes.byref(owner))
        if owner.value == pid and user.IsWindowVisible(handle):
            name = ctypes.create_unicode_buffer(128)
            user.GetClassNameW(handle, name, 128)
            rect = wintypes.RECT()
            user.GetWindowRect(handle, ctypes.byref(rect))
            alpha = None
            if user.GetWindowLongW(handle, -20) & 0x80000:          # WS_EX_LAYERED
                key, value, flags = wintypes.DWORD(), ctypes.c_ubyte(), wintypes.DWORD()
                if user.GetLayeredWindowAttributes(handle, ctypes.byref(key), ctypes.byref(value), ctypes.byref(flags)):
                    alpha = value.value if flags.value & 2 else 255
                else:
                    alpha = -1                                       # UpdateLayeredWindow: not readable
            found.append((int(handle), name.value, (rect.left, rect.top, rect.right - rect.left,
                                                     rect.bottom - rect.top), alpha))
        return True

    user.EnumWindows(callback(visit), 0)
    return found


class Sampler:
    """Reads, on its own thread, the main window's pixels and every other window of the process
    as the window manager holds them, every few milliseconds, while an action runs (the GUI
    thread is not asked to paint, so a frame the user would see is what is read)."""

    def __init__(self, hwnd: int, size, regions_px: dict, started: float, baseline: dict):
        import threading
        self.hwnd, self.size, self.regions, self.started = hwnd, size, regions_px, started
        self.baseline = baseline
        self.frames, self.pictures, self.windows = [], {}, []
        self.lums, self.latest = [], None
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name='panel-flicker-sampler', daemon=True)

    def start(self):
        self._thread.start()
        return self

    def stop(self):
        self._stop.set()
        self._thread.join(5)

    def _run(self):
        width, height = self.size
        while not self._stop.is_set():
            at = round((time.perf_counter() - self.started) * 1000)
            picture = copy_client(self.hwnd, width, height)
            if picture is not None:
                shares = {name: round(dark_share(picture[y0:y1, x0:x1]), 3)
                          for name, (x0, y0, x1, y1) in self.regions.items()}
                self.frames.append((at, shares))
                self.lums.append((at, {name: round(luminance(picture[y0:y1, x0:x1]), 1)
                                       for name, (x0, y0, x1, y1) in self.regions.items()}))
                self.latest = picture
                darker = max((v - self.baseline.get(k, 0) for k, v in shares.items() if k != 'video_column'), default=0)
                if darker >= BLACK_RISE and len(self.pictures) < 12:
                    self.pictures[at] = picture[::2, ::2].copy()
            for handle, cls, rect, alpha in process_windows(os.getpid()):
                if handle == self.hwnd or alpha == 0 or rect[2] < 40 or rect[3] < 40:
                    continue
                own = copy_client(handle, rect[2], rect[3]) if alpha != -1 else None
                self.windows.append((at, handle, cls, rect, alpha,
                                     None if own is None else round(dark_share(own), 3)))
            time.sleep(.003)


def _pixmap_array(pixmap):
    """A QPixmap as an (h, w, 4) BGRA array (premultiplied alpha)."""
    import numpy as np
    from PySide6.QtGui import QImage
    image = pixmap.toImage().convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
    rows = np.frombuffer(image.constBits(), np.uint8, count=image.sizeInBytes()).reshape(image.height(), image.bytesPerLine())
    return rows[:, :image.width() * 4].reshape(image.height(), image.width(), 4).copy()


def luminance(array) -> float:
    """Mean brightness (0-255) of a BGRA array, sampled every 4th pixel."""
    if array is None or array.size == 0:
        return 0.0
    sample = array[::4, ::4, :3].astype('float32')
    return float((sample[:, :, 2] * .299 + sample[:, :, 1] * .587 + sample[:, :, 0] * .114).mean())


def dark_share(array) -> float:
    if array is None or array.size == 0:
        return 0.0
    sample = array[::2, ::2, :3]
    return float((sample.max(axis=2) < DARK).mean())


def native_children(hwnd: int) -> list:
    """Visible native child windows of ``hwnd``: (handle, class name, rect)."""
    user = ctypes.WinDLL('user32')
    found = []
    callback = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)

    def visit(child, _lparam):
        if user.IsWindowVisible(child):
            name = ctypes.create_unicode_buffer(128)
            user.GetClassNameW(child, name, 128)
            rect = wintypes.RECT()
            user.GetWindowRect(child, ctypes.byref(rect))
            found.append((int(child), name.value, (rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top)))
        return True

    user.EnumChildWindows(wintypes.HWND(hwnd), callback(visit), 0)
    return found


def start(window, output: Path):
    from PySide6.QtCore import QPoint, QRect, QTimer
    from PySide6.QtWidgets import QApplication, QDialog, QWidget
    import numpy as np
    app = QApplication.instance()
    output.mkdir(parents=True, exist_ok=True)
    spec = json.loads((output / 'cases.json').read_text('utf-8'))
    result = dict(checks=[], metrics={}, actions=[], errors=[], passed=False, pid=os.getpid(),
                  frozen=bool(getattr(sys, 'frozen', False)))
    page = None
    zoom_log = []          # (kind, ms, detail) of interface-zoom work during the current action
    made = []              # transition pictures made during the current action
    sheets = []            # setStyleSheet calls on widgets with many children during the current action
    overlay_frames = []    # (ms, class, step, BGRA array, global top-left) painted by a panel motion
    act_started = [time.perf_counter()]

    def settle(ms=300, until=None):
        end = time.monotonic() + ms / 1000
        while time.monotonic() < end:
            app.processEvents()
            if until is not None and until():
                return True
            time.sleep(.003)
        return until() if until is not None else True

    def check(name, ok, detail=None):
        result['checks'].append(dict(name=name, passed=bool(ok), detail=detail))

    # ---------------------------------------------------------------- instrumentation
    def instrument():
        from ..app import ui_zoom
        from ..design import transitions
        original_sheet, original_apply = ui_zoom._apply_sheet, ui_zoom.apply_to

        def timed_sheet(widget, factor):
            before = widget.styleSheet()
            started = time.perf_counter()
            original_sheet(widget, factor)
            spent = (time.perf_counter() - started) * 1000
            if widget.styleSheet() != before:
                zoom_log.append(('_apply_sheet', round(spent, 2), f'{type(widget).__name__}#{widget.objectName()} '
                                 f'children={len(widget.findChildren(QWidget))}'))

        def timed_apply(root, factor=None):
            started = time.perf_counter()
            visited = original_apply(root, factor)
            zoom_log.append(('apply_to', round((time.perf_counter() - started) * 1000, 2),
                             f'{type(root).__name__}#{root.objectName()} visited={visited}'))
            return visited

        ui_zoom._apply_sheet, ui_zoom.apply_to = timed_sheet, timed_apply
        if spec.get('emulate_desktop', True):
            transitions._desktop_pixels = emulated_desktop
        for name in ('_screen_pixels', '_desktop_pixels', '_panel_desktop_snapshot'):
            original = getattr(transitions, name)

            def wrapped(widget, _original=original, _name=name):
                picture = _original(widget)
                if picture is not None and not picture.isNull():
                    made.append(dict(by=_name, widget=f'{type(widget).__name__}#{widget.objectName()}',
                                     dark=round(dark_share(_pixmap_array(picture)), 3),
                                     size=[picture.width(), picture.height()]))
                return picture
            setattr(transitions, name, wrapped)
        # Every frame a panel motion paints (it is what the screen shows while it runs).
        for kind, names in ((transitions.PanelMorph, ('show_old', 'begin', '_step')),
                            (transitions.PanelSlide, ('start', '_step'))):
            for method in names:
                original = getattr(kind, method)

                def painted(self, *args, _original=original, _method=method):
                    out = _original(self, *args)
                    try:
                        if spec.get('motion_frames', False) and self.isVisible():
                            overlay_frames.append((round((time.perf_counter() - act_started[0]) * 1000), type(self).__name__,
                                                   _method, _pixmap_array(self.grab()), self.mapToGlobal(QPoint())))
                    except RuntimeError:
                        pass
                    return out
                setattr(kind, method, painted)
        original_set = QWidget.setStyleSheet

        def counted(widget, sheet):
            children = len(widget.findChildren(QWidget))
            if children >= 40 and sheet != widget.styleSheet():
                started = time.perf_counter()
                original_set(widget, sheet)
                sheets.append([f'{type(widget).__name__}#{widget.objectName()}', children,
                               round((time.perf_counter() - started) * 1000, 2)])
                return None
            return original_set(widget, sheet)
        try:
            QWidget.setStyleSheet = counted
        except (TypeError, AttributeError):
            result['errors'].append('could not count setStyleSheet calls')

    # ---------------------------------------------------------------- frames
    def regions():
        origin = window.mapToGlobal(QPoint())
        found = {}
        for name, widget in (('tool_panel', page.context_panel), ('subtitle_list', page.source_tabs),
                             ('video_column', page.center_splitter)):
            if widget is not None and widget.isVisible() and widget.width() > 40:
                found[name] = QRect(widget.mapToGlobal(QPoint()) - origin, widget.size())
        return found

    def composite():
        """The window as it would be on the screen: the composer's copy of it with the kept cover
        (and any picture window of a transition) laid over it; (BGRA array, layer names) or None."""
        from ..design import transitions
        ratio = window.devicePixelRatioF() or 1.0
        width, height = round(window.width() * ratio), round(window.height() * ratio)
        picture = print_client(int(window.winId()), width, height)
        if picture is None:
            return None
        layers = []
        cover = transitions._COVERS.get(transitions._key(window))
        tops = [w for w in QApplication.topLevelWidgets() if w.isVisible()
                and w.objectName() in ('panelSlide', 'pageCrossfade', 'dialogGhost')]
        if cover is not None and cover.isVisible():
            tops.insert(0, cover)
        origin = window.mapToGlobal(QPoint())
        for top in tops:
            children = [c.objectName() for c in top.findChildren(QWidget) if c.isVisible()]
            if top is cover and not children:
                continue
            layers.append(top.objectName() + (f'[{",".join(children)}]' if children else ''))
            over = _pixmap_array(top.grab()).astype(np.float32)
            at = top.mapToGlobal(QPoint()) - origin
            x, y = round(at.x() * ratio), round(at.y() * ratio)
            x0, y0 = max(0, x), max(0, y)
            x1, y1 = min(width, x + over.shape[1]), min(height, y + over.shape[0])
            if x1 <= x0 or y1 <= y0:
                continue
            part = over[y0 - y:y1 - y, x0 - x:x1 - x]
            alpha = part[:, :, 3:4] / 255.0
            under = picture[y0:y1, x0:x1, :3].astype(np.float32)
            picture[y0:y1, x0:x1, :3] = np.clip(part[:, :, :3] + under * (1 - alpha), 0, 255).astype(np.uint8)
        return picture, layers

    def emulated_desktop(widget):
        """``transitions._desktop_pixels`` as on the user's desktop. A private desktop copies
        black, so the transitions that need a desktop copy (the panel morph) would never run here."""
        from PySide6.QtGui import QImage, QPixmap
        if widget.window() is not window or not window.isActiveWindow():
            return None
        made_now = composite()
        if made_now is None:
            return None
        ratio = window.devicePixelRatioF() or 1.0
        at = widget.mapToGlobal(QPoint()) - window.mapToGlobal(QPoint())
        x0, y0 = round(at.x() * ratio), round(at.y() * ratio)
        part = np.ascontiguousarray(made_now[0][y0:y0 + round(widget.height() * ratio),
                                                x0:x0 + round(widget.width() * ratio)])
        image = QImage(part.data, part.shape[1], part.shape[0], part.shape[1] * 4, QImage.Format.Format_RGB32).copy()
        pixmap = QPixmap.fromImage(image)
        pixmap.setDevicePixelRatio(ratio)
        return pixmap

    def frame(areas):
        ratio = window.devicePixelRatioF() or 1.0
        made_now = composite()
        if made_now is None:
            return None
        picture, layers = made_now
        shares = {}
        for name, rect in areas.items():
            x0, y0 = round(rect.x() * ratio), round(rect.y() * ratio)
            x1, y1 = round((rect.x() + rect.width()) * ratio), round((rect.y() + rect.height()) * ratio)
            shares[name] = round(dark_share(picture[max(0, y0):y1, max(0, x0):x1]), 3)
        return picture, shares, layers

    def save(picture, name):
        from PySide6.QtGui import QImage
        buffer = np.ascontiguousarray(picture)
        height, width = buffer.shape[:2]
        image = QImage(buffer.data, width, height, width * 4, QImage.Format.Format_RGB32)
        image.copy().save(str(output / f'{name}.png'))

    def act(name, action, *, watch_ms=700, prepare=None):
        """Run ``action`` and read the window every few ms for ``watch_ms``; the record of it."""
        settle(500)
        if prepare is not None:
            prepare()
            settle(400)
        areas = regions()
        before = frame(areas)
        if before is None:
            result['errors'].append(f'{name}: no picture of the window')
            return None
        zoom_log.clear()
        made.clear()
        sheets.clear()
        overlay_frames.clear()
        natives_before = {h for h, _c, _r in native_children(int(window.winId()))}
        ratio = window.devicePixelRatioF() or 1.0
        size = (round(window.width() * ratio), round(window.height() * ratio))
        boxes = {k: (max(0, round(r.x() * ratio)), max(0, round(r.y() * ratio)),
                     round((r.x() + r.width()) * ratio), round((r.y() + r.height()) * ratio)) for k, r in areas.items()}

        def copied_shares():
            picture = copy_client(int(window.winId()), *size)
            if picture is None:
                return None, {}
            return picture, {k: round(dark_share(picture[y0:y1, x0:x1]), 3) for k, (x0, y0, x1, y1) in boxes.items()}
        copy_before, copy_base = copied_shares()
        sampler = None
        started = act_started[0] = time.perf_counter()
        if spec.get('sampler', True) and copy_before is not None:
            sampler = Sampler(int(window.winId()), size, boxes, started, copy_base).start()
        error = None
        try:
            action()
        except Exception:  # noqa: BLE001
            error = traceback.format_exc()
        call_ms = (time.perf_counter() - started) * 1000
        frames, worst, candidates, new_natives = [], None, {}, []
        cover_frames, cover_pictures = [], {}
        from ..design import transitions
        end = time.perf_counter() + watch_ms / 1000
        while time.perf_counter() < end:
            app.processEvents()
            if not spec.get('composite_frames', False):
                cover = transitions._COVERS.get(transitions._key(window))
                drawn = cover is not None and cover.isVisible() and [
                    c.objectName() or type(c).__name__ for c in cover.findChildren(QWidget) if c.isVisible()]
                if drawn:
                    over = _pixmap_array(cover.grab())
                    base = sampler.latest if sampler is not None and sampler.latest is not None else copy_before
                    shift = cover.mapToGlobal(QPoint()) - window.mapToGlobal(QPoint())
                    dx, dy = round(shift.x() * ratio), round(shift.y() * ratio)
                    lums = {}
                    for key, (x0, y0, x1, y1) in boxes.items():
                        top = over[max(0, y0 - dy):max(0, y1 - dy), max(0, x0 - dx):max(0, x1 - dx)].astype(np.float32)
                        under = base[y0:y1, x0:x1].astype(np.float32)
                        h, w = min(top.shape[0], under.shape[0]), min(top.shape[1], under.shape[1])
                        if h < 8 or w < 8:
                            continue
                        mixed = top[:h, :w, :3] + under[:h, :w, :3] * (1 - top[:h, :w, 3:4] / 255.0)
                        lums[key] = round(luminance(np.concatenate([mixed, under[:h, :w, 3:4]], axis=2)), 1)
                    at = round((time.perf_counter() - started) * 1000)
                    cover_frames.append((at, lums, sorted(set(drawn))[:6]))
                    if len(cover_pictures) < 8:
                        cover_pictures[at] = (over, base)
                for handle, cls, rect in native_children(int(window.winId())):
                    if handle not in natives_before and handle not in [n[0] for n in new_natives]:
                        new_natives.append((handle, cls, rect, round((time.perf_counter() - started) * 1000)))
                time.sleep(.003)
                continue
            current = frame(areas)
            if current is None:
                continue
            picture, shares, layers = current
            at = round((time.perf_counter() - started) * 1000)
            rise = {k: round(v - before[1].get(k, 0), 3) for k, v in shares.items()}
            frames.append(dict(ms=at, dark=shares, rise=rise, layers=layers))
            if max(rise.values(), default=0) >= BLACK_RISE and len(candidates) < 40:
                candidates[at] = picture
            if any(name.startswith(prefix) for prefix in spec.get('film', ())):
                save(picture[::2, ::2], f'film-{name.replace(" ", "_")}-{len(frames):02d}-{at:04d}ms')
            for handle, cls, rect in native_children(int(window.winId())):
                if handle not in natives_before and handle not in [n[0] for n in new_natives]:
                    new_natives.append((handle, cls, rect, at))
            time.sleep(.002)
        settle(600)
        if sampler is not None:
            sampler.stop()
        after = frame(areas)
        copy_after, copy_end = copied_shares()
        if spec.get('save_copies') and copy_after is not None:
            save(copy_after[::2, ::2], f'copied-after-{name.replace(" ", "_").replace("/", "-")}')
            if after is not None:
                save(after[0][::2, ::2], f'printed-after-{name.replace(" ", "_").replace("/", "-")}')
        copied = dict(frames=0, black_frames=0, black_at=[], worst=None, windows=[])
        if sampler is not None:
            copy_floor = {k: max(copy_base.get(k, 0), copy_end.get(k, 0)) for k in copy_base}
            rows = [(at, {k: round(v - copy_floor.get(k, 0), 3) for k, v in shares.items()}) for at, shares in sampler.frames]
            side_rise = lambda rise: max((v for k, v in rise.items() if k != 'video_column'), default=0)  # noqa: E731
            dark_rows = [(at, rise) for at, rise in rows if side_rise(rise) >= BLACK_RISE]
            copied.update(frames=len(rows), black_frames=len(dark_rows), black_at=dark_rows[:8],
                          base=copy_base, end=copy_end,
                          worst=max(((side_rise(r), at) for at, r in rows), default=None))
            if dark_rows:
                tag = name.replace(' ', '_').replace('/', '-')
                first = next((at for at, _r in dark_rows if at in sampler.pictures), None)
                if first is not None:
                    save(sampler.pictures[first], f'copied-black-{tag}-{first:04d}ms')
                    save(copy_before[::2, ::2], f'copied-black-{tag}-before')
            lum_of = lambda picture: {k: luminance(picture[y0:y1, x0:x1]) for k, (x0, y0, x1, y1) in boxes.items()}  # noqa: E731
            reference = {k: min(v, lum_of(copy_after).get(k, v)) if copy_after is not None else v
                         for k, v in lum_of(copy_before).items()}

            def drops(lums):
                return {k: round((reference[k] - v) / reference[k], 3) for k, v in lums.items()
                        if k != 'video_column' and reference.get(k, 0) > 40}
            dim_rows = [(at, d, 'window') for at, lums in sampler.lums
                        for d in [drops(lums)] if max(d.values(), default=0) >= BLACK_RISE]
            dim_rows += [(at, d, '+'.join(names)) for at, lums, names in cover_frames
                         for d in [drops(lums)] if max(d.values(), default=0) >= BLACK_RISE]
            dim_rows.sort(key=lambda row: row[0])
            copied.update(cover_frames=len(cover_frames), dim_frames=len(dim_rows), dim_at=dim_rows[:10],
                          reference_lum={k: round(v, 1) for k, v in reference.items()},
                          deepest_dim=max((max(d.values(), default=0), at, by) for at, d, by in dim_rows) if dim_rows else None)
            darkest = [(max(drops(l).values(), default=0), at) for at, l, _n in cover_frames if at in cover_pictures]
            if darkest and max(darkest)[0] >= BLACK_RISE:
                at = max(darkest)[1]
                over, base = cover_pictures[at]
                h, w = min(over.shape[0], base.shape[0]), min(over.shape[1], base.shape[1])
                mixed = over[:h, :w, :3].astype(np.float32) + base[:h, :w, :3] * (1 - over[:h, :w, 3:4] / 255.0)
                picture = np.concatenate([np.clip(mixed, 0, 255).astype(np.uint8), base[:h, :w, 3:4]], axis=2)
                save(picture[::2, ::2], f'dim-{name.replace(" ", "_").replace("/", "-")}-{at:04d}ms')
            seen = {}
            for at, handle, cls, rect, alpha, dark in sampler.windows:
                entry = seen.setdefault(handle, dict(cls=cls, rect=rect, first=at, last=at, alphas=set(), darks=[]))
                entry['last'] = at
                entry['alphas'].add(alpha)
                entry['darks'].append((at, dark))
            for handle, entry in seen.items():
                darks = [(at, d) for at, d in entry['darks'] if d is not None]
                black_spans = [at for at, d in darks if d >= .6]
                final = darks[-1][1] if darks else None
                copied['windows'].append(dict(cls=entry['cls'], rect=entry['rect'], first=entry['first'],
                                              last=entry['last'], alphas=sorted(a for a in entry['alphas'] if a is not None),
                                              black_ms=black_spans[:2] + black_spans[-1:] if black_spans else [],
                                              black_reads=len(black_spans), final_dark=final))
        origin = window.mapToGlobal(QPoint())
        ratio = window.devicePixelRatioF() or 1.0
        motion = []
        for index, (at, kind, step, picture, corner) in enumerate(overlay_frames):
            shares = {}
            for region, rect in areas.items():
                local = QRect(rect.translated(origin - corner))
                x0, y0 = max(0, round(local.x() * ratio)), max(0, round(local.y() * ratio))
                x1 = min(picture.shape[1], round((local.x() + local.width()) * ratio))
                y1 = min(picture.shape[0], round((local.y() + local.height()) * ratio))
                if x1 - x0 > 8 and y1 - y0 > 8:
                    covered = picture[y0:y1, x0:x1]
                    opaque = covered[:, :, 3] > 200
                    if opaque.mean() > .5:
                        shares[region] = round(dark_share(covered), 3)
            motion.append(dict(ms=at, kind=kind, step=step, dark=shares))
            if any(name.startswith(prefix) for prefix in spec.get('film', ())):
                save(picture[::2, ::2], f'motion-{name.replace(" ", "_")}-{index:02d}-{at:04d}ms-{step}')
        for item in motion:
            item['rise'] = {k: round(v - max(before[1].get(k, 0), after[1].get(k, 0) if after else 0), 3)
                            for k, v in item['dark'].items()}
        motion_black = [m for m in motion if max((v for k, v in m['rise'].items() if k != 'video_column'),
                                                  default=0) >= BLACK_RISE]
        # Darker than both the picture before and the settled picture after (a hidden panel's
        # place legitimately becomes the dark video stage).
        floor = {k: max(before[1].get(k, 0), after[1].get(k, 0) if after else 0) for k in before[1]}
        for f in frames:
            f['rise'] = {k: round(v - floor.get(k, 0), 3) for k, v in f['dark'].items()}
        black = [f for f in frames if max((v for k, v in f['rise'].items() if k != 'video_column'), default=0) >= BLACK_RISE]
        if frames:
            side = lambda f: max((v for k, v in f['rise'].items() if k != 'video_column'), default=0)  # noqa: E731
            peak = max(frames, key=side)
            worst = (side(peak), peak['ms'])
        record = dict(name=name, call_ms=round(call_ms, 1), frames=len(frames), black_frames=len(black),
                      black_at=[(f['ms'], f['rise'], f['layers']) for f in black][:8],
                      worst_rise=worst[0] if worst else None, worst_ms=worst[1] if worst else None,
                      before=before[1], after=after[1] if after else None, layers=sorted(
                          {layer for f in frames for layer in f['layers']}),
                      zoom=list(zoom_log), pictures=list(made), big_sheets=list(sheets),
                      new_native_windows=[(c, r, at) for _h, c, r, at in new_natives], error=error,
                      motion_frames=len(motion), motion_black=len(motion_black),
                      motion_black_at=[(m['ms'], m['kind'], m['step'], m['rise']) for m in motion_black][:8],
                      motion=[(m['ms'], m['kind'], m['step'], m['dark']) for m in motion][:40],
                      copied=copied)
        result['actions'].append(record)
        tag = name.replace(' ', '_').replace('/', '-')
        if spec.get('save_dialogs') and name.endswith(' open'):
            for top in QApplication.topLevelWidgets():
                if isinstance(top, QDialog) and top.isVisible() and top.width() > 100:
                    top.grab().save(str(output / f'dialog-{tag}-{top.objectName() or type(top).__name__}.png'))
                    record.setdefault('dialog_sheets', []).append(
                        [top.objectName(), len(top.styleSheet()), top.property('_uiZoomSheetLast') == top.styleSheet()])
        if black and worst[1] in candidates:
            save(candidates[worst[1]], f'black-{tag}')
            save(before[0], f'black-{tag}-before')
        elif spec.get('save_all'):
            save(before[0], f'before-{tag}')
        return record

    # ---------------------------------------------------------------- actions
    def fold_headers(root):
        from PySide6.QtWidgets import QPushButton
        return [b for b in root.findChildren(QPushButton) if b.objectName() == 'softFoldHeader' and b.isVisible()]

    def run_all():
        nonlocal page
        try:
            from ..design.theme_manager import apply_theme
            from ..studio.tool_panel_pages import show_tool_panel
            from ..design import transitions, ui_motion
            system_reduced = ui_motion.system_reduced_motion()
            if spec.get('motion', True):
                # This VM reports Windows animations off; the user has them on (the transitions run).
                app.setProperty('reduceMotion', False)
            window.showNormal()
            window.resize(*spec.get('window', (1600, 900)))
            window.raise_()
            window.activateWindow()
            settle(1500)
            apply_theme(spec.get('theme', 'warm'), app)
            studio = lambda: window.built_page('studio')  # noqa: E731
            window.open_studio_project(str(spec['project']))
            opened = settle(150000, until=lambda: studio() is not None and studio().project is not None
                            and studio().isVisible() and not window._studio_loading_session.active
                            and studio()._readiness.ready)
            if not opened:
                raise RuntimeError('the project did not open')
            page = studio()
            page.volume_slider.setValue(0)
            settle(2500)
            page._seek(1.5)
            settle(1200)
            track = page.project.video_tracks[0]
            track.locked = False
            page._video_clip_selected(track.id, track.clips[0].id)
            show_tool_panel(page, 'video')
            settle(2500)
            window.activateWindow()
            settle(300)
            from ..app import ui_zoom
            result['metrics']['environment'] = dict(
                active=window.isActiveWindow(), ratio=window.devicePixelRatioF(), zoom=ui_zoom.zoom_percent(),
                system_reduced_motion=system_reduced, transitions=transitions.enabled(),
                cover=bool(__import__('twobyteasr.design.transitions', fromlist=['x'])._COVERS),
                natives=[(c, r) for _h, c, r in native_children(int(window.winId()))],
                window=[window.width(), window.height()])
            frame_now = frame(regions())
            if frame_now is not None:
                save(frame_now[0], 'start-composited')
            instrument()
            if spec.get('round_region'):
                os.environ['TWOBYTEASR_ROUND_REGION'] = '1'      # dialogs and popups cut round as on Windows 10
            rounds = int(spec.get('rounds', 2))
            only = set(spec.get('only') or [])

            def wanted(group):
                return not only or group in only

            # 1. Tool panel tabs (each switch is a stacked page change).
            if wanted('tabs'):
                drawer = page.context_drawer
                for _ in range(rounds):
                    for tab in spec.get('tabs', ('style', 'motion', 'video', 'media', 'color', 'library', 'ai')):
                        from ..studio.studio_context_tabs import CONTEXT_TAB_IDS
                        from ..studio.tool_panel_pages import page_index
                        index = page_index(tab)
                        act(f'tab {tab}', lambda i=index: drawer.setCurrentIndex(i))
            # 2. Cards folding on the 视频 page.
            if wanted('cards'):
                show_tool_panel(page, 'video')
                settle(1200)
                headers = fold_headers(page.context_drawer.currentWidget())
                result['metrics']['fold_cards'] = [h.parentWidget().objectName() for h in headers]
                for _ in range(rounds):
                    for header in headers[:int(spec.get('cards', 8))]:
                        card = header.parentWidget()
                        label = card.objectName() or type(card).__name__
                        act(f'card {label} toggle', header.click)
                        act(f'card {label} toggle back', header.click)
            # 3. The two side panels (their own toggles: animated).
            if wanted('panels'):
                for _ in range(rounds):
                    act('tool panel hide', page._toggle_context_panel)
                    act('tool panel show', page._toggle_context_panel)
                    act('subtitle list hide', page._toggle_cue_list)
                    act('subtitle list show', page._toggle_cue_list)
            # 4. Windows opened from the tool panel.
            if wanted('dialogs'):
                from ..studio.chapter_wizard import open_chapter_wizard
                for _ in range(rounds):
                    chapter = []                     # whatever window it opens (it became a wizard on 2026-12-10)
                    act('chapter bar open', lambda: chapter.append(open_chapter_wizard(page)), watch_ms=900)
                    act('chapter bar close', lambda: [w.close() for w in chapter if w is not None], watch_ms=700)
                show_tool_panel(page, 'color')
                settle(1500)
                from ..studio import looks_studio_dialog
                for _ in range(rounds):
                    act('looks studio open', lambda: looks_studio_dialog.open_looks_studio(page), watch_ms=1200)
                    act('looks studio close',
                        lambda: page._looks_studio is not None and page._looks_studio.reject(), watch_ms=900)
            # 5. The subtitle list's option menus (opened by their buttons, closed after a while).
            if wanted('menus'):
                from PySide6.QtWidgets import QAbstractButton
                buttons = [b for b in page.source_tabs.findChildren(QAbstractButton)
                           if b.isVisible() and callable(getattr(b, 'menu', None)) and b.menu() is not None]
                result['metrics']['menu_buttons'] = [b.objectName() or b.text() for b in buttons]
                for _ in range(rounds):
                    for button in buttons[:4]:
                        label = button.objectName() or button.text() or type(button).__name__

                        def open_menu(b=button):
                            QTimer.singleShot(700, b.menu().close)
                            b.showMenu()
                        act(f'menu {label}', open_menu, watch_ms=400)
            # 6. The problem report window (a dialog with its own frame and sheet).
            if wanted('support'):
                from ..diagnostics.support_dialog import open_support_dialog
                for _ in range(rounds):
                    opened = []
                    act('support open', lambda: opened.append(open_support_dialog(page, page)), watch_ms=1200)
                    dialogs = [w for w in QApplication.topLevelWidgets()
                               if w.isVisible() and type(w).__name__ == 'SupportDialog']
                    act('support close', lambda: [d.reject() for d in dialogs], watch_ms=900)
            # 7. Play / pause.
            if wanted('play'):
                for _ in range(rounds):
                    act('play', page._toggle_playback, watch_ms=700)
                    act('pause', page._toggle_playback, watch_ms=700)
            actions = result['actions']
            result['metrics']['black_actions'] = [a['name'] for a in actions if a['black_frames']]
            result['metrics']['zoom_sheet_ms'] = {a['name']: round(sum(z[1] for z in a['zoom'] if z[0] == 'apply_to'), 1)
                                                  for a in actions if a['zoom']}
            reads = lambda a: a['copied']['frames'] if not spec.get('composite_frames', False) else a['frames']  # noqa: E731
            check('every action read the window', all(reads(a) > 3 for a in actions) and bool(actions),
                  {a['name']: reads(a) for a in actions})
            check('no black frame over the tool panel or the subtitle list',
                  not any(a['black_frames'] for a in actions), result['metrics']['black_actions'])
            check('no frame dimmed the tool panel or the subtitle list by a quarter (window copy + kept cover)',
                  not any(a['copied'].get('dim_frames') for a in actions),
                  {a['name']: [a['copied']['deepest_dim'], a['copied']['dim_at'][:3]]
                   for a in actions if a['copied'].get('dim_frames')})
            check('the window manager never held a black tool panel or subtitle list',
                  not any(a['copied']['black_frames'] for a in actions),
                  {a['name']: a['copied']['black_at'][:3] for a in actions if a['copied']['black_frames']})
            check('no window of the app was on the screen black before it painted',
                  not any(w['black_reads'] and (w['final_dark'] or 0) < .3
                          for a in actions for w in a['copied']['windows']),
                  {a['name']: [w for w in a['copied']['windows'] if w['black_reads'] and (w['final_dark'] or 0) < .3]
                   for a in actions if any(w['black_reads'] for w in a['copied']['windows'])})
            check('no panel-motion frame painted the tool panel or the subtitle list black',
                  not any(a['motion_black'] for a in actions),
                  {a['name']: a['motion_black_at'] for a in actions if a['motion_black']})
            check('no new native child window appeared', not any(a['new_native_windows'] for a in actions),
                  {a['name']: a['new_native_windows'] for a in actions if a['new_native_windows']})
            check('no transition picture was mostly black',
                  not any(p['dark'] > .5 for a in actions for p in a['pictures']),
                  [(a['name'], p) for a in actions for p in a['pictures'] if p['dark'] > .5][:12])
        except Exception:  # noqa: BLE001
            result['errors'].append(traceback.format_exc())
        if page is not None:
            page.undo_stack.setClean()          # a generated project: nothing to keep
        result['passed'] = bool(result['checks']) and not result['errors'] and all(c['passed'] for c in result['checks'])
        (output / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=1, default=str), 'utf-8')
        window.close()
        QTimer.singleShot(500, app.quit)

    def shutdown():
        result['gui_shutdown'] = True
        (output / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=1, default=str), 'utf-8')

    app.aboutToQuit.connect(shutdown)
    QTimer.singleShot(3000, run_all)
