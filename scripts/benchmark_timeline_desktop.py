"""Windows only. Use a 12 second MP4 and capture_desktop_cadence.cpp built with /O2.

Every changed timeline paint carries the input serial in its top left corner.
DXGI observes this marker and, separately, a content strip through the moving
edge. Count only serials with a changed strip. This samples desktop updates,
not scanout, and may miss frames (including subpixel changes or occlusion).
Input is synchronous Qt injection. No system mouse or user project is used.
"""
from __future__ import annotations

import argparse
import ctypes
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from benchmark_studio_frames import studio
from twobyteasr.acceptance.rc_frames import fixture, exercise


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("movie", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("probe", type=Path)
    p.add_argument("--cases", default="marquee,zoom,video,group,caption,scrub,play_zoom,bilingual_zoom")
    p.add_argument("--window-width", type=int)
    p.add_argument("--seconds", type=float, default=3.1)
    args = p.parse_args()
    assert 3 <= args.seconds <= 8
    with studio(args.movie, args.output.resolve(), prepare=fixture) as (app, page, wait):
        page.video.controller.set_volume(0)
        page.setScreen(app.primaryScreen())
        page.move(50, 30)
        if args.window_width:
            page.resize(args.window_width, page.height())
        page.raise_()
        page.activateWindow()
        # Only our disposable window. Leave the mouse and foreground policy
        # alone. Without this the OS can place it behind an existing window.
        hwnd = ctypes.c_void_p(int(page.winId()))
        if not ctypes.windll.user32.SetWindowPos(hwnd, ctypes.c_void_p(-1), 0, 0, 0, 0, 0x0013):
            raise ctypes.WinError()
        failures = []
        for action in args.cases.split(","):
            if action == "bilingual_zoom":
                page.timeline.setMinimumHeight(485)
            if action == "play_zoom":
                page._toggle_playback()
                wait(lambda: not page.video._paused)
            try:
                exercise(page, action, args.output.resolve()/action, args.probe.resolve(), args.seconds)
            except AssertionError as exc:
                print("Failed", action, repr(exc), flush=True)
                failures.append(action)
            if action == "play_zoom":
                page._toggle_playback()
                wait(lambda: page.video._paused)
        # A compact Studio can clip the second line even in bilingual mode.
        from PySide6.QtTest import QTest
        page.timeline.setMinimumHeight(485)
        page.timeline.set_bilingual(True)
        QTest.qWait(200)
        page.timeline.grab().save(str(args.output/"bilingual.png"))
        assert not failures, failures
