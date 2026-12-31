"""Bounded read-only observer of the trial canvas, independent of the Qt event loop."""

import ctypes as C
import threading
import time
from collections import deque

import numpy as np


class Observer:
    def __init__(self, video):
        import win32gui

        left, top, right, bottom = win32gui.GetWindowRect(int(video.winId()))
        width = min(right - left, round((bottom - top) * 16 / 9))
        self.rect = left + (right - left - width) // 2, top, width, bottom - top
        self.samples = deque(maxlen=240)
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self.read, daemon=True)
        self.thread.start()

    def read(self):
        g = C.WinDLL("gdi32")
        u = C.WinDLL("user32")
        # Use real device coordinates, never the wallpaper or another screen.
        for fn in (u.GetDC, g.CreateCompatibleDC, g.CreateDIBSection, g.SelectObject):
            fn.restype = C.c_void_p
        src = C.c_void_p(u.GetDC(None))
        dst = C.c_void_p(g.CreateCompatibleDC(src))
        info = (C.c_int32 * 11)(40, 128, -72, 1 + 32 * 65536)
        bits = C.c_void_p()
        bitmap = C.c_void_p(
            g.CreateDIBSection(src, C.byref(info), 0, C.byref(bits), None, 0)
        )
        old = C.c_void_p(g.SelectObject(dst, bitmap))
        try:
            if not bits:
                raise OSError("no bitmap")
            pixels = np.ctypeslib.as_array(
                (C.c_ubyte * (128 * 72 * 4)).from_address(bits.value)
            ).reshape(72, 128, 4)
            g.SetStretchBltMode(dst, 3)
            while not self.stop.is_set():
                start = time.perf_counter()
                if g.StretchBlt(dst, 0, 0, 128, 72, src, *self.rect, 0x00CC0020):
                    g.GdiFlush()
                    data = pixels[:, :, 2::-1].copy()
                    frame = data.reshape(36, 2, 64, 2, 3).mean(axis=(1, 3))
                    self.samples.append((start, time.perf_counter(), frame))
                self.stop.wait(0.003)
        finally:
            g.SelectObject(dst, old)
            g.DeleteObject(bitmap)
            g.DeleteDC(dst)
            u.ReleaseDC(None, src)

    def close(self):
        self.stop.set()
        self.thread.join(1)

    def after(self, t):
        return [(end, img) for begin, end, img in self.samples.copy() if begin >= t]

    def match(self, t, ref):
        return next(
            (end for end, img in self.after(t) if np.abs(img - ref).mean() < 11), None
        )
