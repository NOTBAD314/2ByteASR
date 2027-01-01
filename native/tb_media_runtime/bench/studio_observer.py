"""Bounded, independent reader of the parent Studio window's frame code.

Run only as a child of studio.py's private host. Do not capture pixels when
any higher top-level window overlaps Studio, or if its geometry changes.
"""
from __future__ import annotations

import ctypes
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time


def client(hwnd, pid):
    import win32gui
    import win32process

    if (not win32gui.IsWindowVisible(hwnd) or win32gui.IsIconic(hwnd)
            or win32process.GetWindowThreadProcessId(hwnd)[1] != pid):
        return None
    x, y = win32gui.ClientToScreen(hwnd, (0, 0))
    _, _, w, h = win32gui.GetClientRect(hwnd)
    return x, y, w, h


def clear_client(hwnd, pid):
    import win32api
    import win32con
    import win32gui

    rect = client(hwnd, pid)
    if not rect:
        return None
    x, y, w, h = rect
    left, top, width, height = [win32api.GetSystemMetrics(i) for i in (76, 77, 78, 79)]
    if x < left or y < top or x+w > left+width or y+h > top+height:
        return None
    above = win32gui.GetWindow(hwnd, win32con.GW_HWNDPREV)
    while above:
        if win32gui.IsWindowVisible(above) and not win32gui.IsIconic(above):
            a,b,c,d = win32gui.GetWindowRect(above)
            if max(x,a) < min(x+w,c) and max(y,b) < min(y+h,d):
                return None
        above = win32gui.GetWindow(above, win32con.GW_HWNDPREV)
    return rect


def screenshot(hwnd, pid):
    from PySide6.QtGui import QImage
    from twobyteasr.acceptance.visible_playback_audit import ScreenPixels

    box = clear_client(hwnd, pid)
    if not box:
        return None
    x, y, w, h = box
    screen = ScreenPixels(x,y,w,h)
    try:
        data = screen.grab()
        if clear_client(hwnd, pid) != box:
            return None
        return QImage(data.data, w, h, 4*w, QImage.Format_RGB32).copy()
    finally:
        screen.close()


def observe(out, hwnd, video):
    if os.environ.get("TWOBYTEASR_TEST_ROOT") != str(out/"isolated"):
        raise RuntimeError("Missing isolated Studio profile")
    pid = os.getppid()
    ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
    import pywin32_bootstrap  # noqa: F401
    from PySide6.QtGui import QImage  # noqa: F401
    from twobyteasr.acceptance.visible_playback_audit import ScreenPixels

    page_box, video_box = clear_client(hwnd, pid), client(video, pid)
    if not page_box or not video_box:
        raise RuntimeError("Parent Studio is covered or invisible")
    a, b, page_w, page_h = page_box
    x, y, w, h = video_box
    if not (a <= x and b <= y and x+w <= a+page_w and y+h <= b+page_h):
        raise RuntimeError("Video outside the Studio client rectangle")
    scale = min(w/16, h/9)
    centers = [round((w-16*scale)/2+(2*i+1)*16*scale/24) for i in range(12)]
    screen = ScreenPixels(x, y+round((h-9*scale)/2+9*scale/16)-1, w, 3)
    stop, shot = threading.Event(), threading.Event()

    def control():
        for line in sys.stdin.buffer:
            if line.strip() == b"shot":
                shot.set()
            else:
                break
        stop.set()

    threading.Thread(target=control, daemon=True).start()
    samples = []
    blocked = 0
    image = shot_time = None
    deadline = time.perf_counter()+50
    ctypes.windll.winmm.timeBeginPeriod(1)
    print("READY", flush=True)
    try:
        while not stop.is_set() and time.perf_counter() < deadline:
            if clear_client(hwnd, pid) != page_box or client(video, pid) != video_box:
                blocked += 1
                time.sleep(.02)
                continue
            start = time.perf_counter()
            strip = screen.grab()
            end = time.perf_counter()
            if clear_client(hwnd, pid) != page_box or client(video, pid) != video_box:
                blocked += 1
                continue
            luma = strip[1, centers, :3].mean(axis=1)
            code = -1 if any(60 < v < 185 for v in luma) else sum(
                int(v > 128) << i for i,v in enumerate(luma))
            samples.append((start, end, code))
            if shot.is_set() and image is None:
                at = time.perf_counter()
                image = screenshot(hwnd, pid)
                shot_time = [at, time.perf_counter()]
                if image is None:
                    blocked += 1
            time.sleep(.001)
    finally:
        screen.close()
        ctypes.windll.winmm.timeEndPeriod(1)
    saved = image is not None and image.save(str(out/"playing.png"))
    (out/"observer.json").write_text(json.dumps(dict(
        pid=os.getpid(), owner=pid, page_rect=page_box, video_rect=video_box,
        occlusions=blocked, playing_image=saved, capture_qpc=shot_time,
        samples=samples), indent=1), encoding="utf8")


class Observer:
    def __init__(self, out, hwnd, video):
        self.out = out
        self.p = subprocess.Popen([sys.executable, "-X", "utf8", Path(__file__).resolve(), out,
                                   str(hwnd), str(video)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  creationflags=subprocess.CREATE_NO_WINDOW)
        ready = threading.Event()

        def wait():
            if self.p.stdout.readline().strip() == b"READY":
                ready.set()

        thread = threading.Thread(target=wait, daemon=True)
        thread.start()
        if not ready.wait(8):
            if self.p.poll() is None:
                self.p.kill()
            self.p.wait(timeout=3)
            raise RuntimeError("Studio observer failed to start")
        thread.join(timeout=1)

    def shot(self):
        self.p.stdin.write(b"shot\n")
        self.p.stdin.flush()

    def close(self):
        if self.p.poll() is None:
            try:
                self.p.communicate(b"stop\n", timeout=8)
            except subprocess.TimeoutExpired:
                self.p.kill()
                self.p.wait(timeout=3)
                raise
        if self.p.returncode:
            raise RuntimeError(f"Studio observer exited with {self.p.returncode}")
        return json.loads((self.out/"observer.json").read_text(encoding="utf8"))


if __name__ == "__main__":
    observe(Path(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3]))
