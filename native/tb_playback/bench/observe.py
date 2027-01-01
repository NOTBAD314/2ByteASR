"""Independent desktop barcode sampler so Qt stalls cannot hide a completed present.

Use W10_SCANOUT_PROBE=1 to enable it for seek trials. The probe is outside the
measured player; take process snapshots before it starts and after it joins.
"""

import ctypes
import itertools
import json
import time
from multiprocessing import get_context


def sample(rect, ready, stop, latest, path):
    ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    import numpy as np

    from twobyteasr.acceptance.visible_playback_audit import ScreenPixels

    x, y, w, h = rect
    scale = min(w / 16, h / 9)
    positions = np.array([round((w - 16 * scale) / 2 + (2 * i + 1) * 16 * scale / 24) for i in range(12)])
    screen = ScreenPixels(x, y + round((h - 9 * scale) / 2 + 9 * scale / 16) - 1, w, 3)
    rows = []
    limit = time.perf_counter() + 135
    ctypes.windll.winmm.timeBeginPeriod(1)
    try:
        while not stop.is_set() and time.perf_counter() < limit:
            start = time.perf_counter()
            bits = screen.grab()[1, positions, :3].mean(axis=1)
            code = (
                -1 if any(60 < x < 185 for x in bits) else sum(int(v > 128) << i for i, v in enumerate(bits))
            )
            when = time.perf_counter()
            rows.append([start, when, code])
            latest.value = code
            if len(rows) == 1:
                ready.set()
            time.sleep(0.001)
    finally:
        screen.close()
        ctypes.windll.winmm.timeEndPeriod(1)
        path.write_text(json.dumps(rows), encoding="utf8")


class Observer:
    def __init__(self, audit):
        ctx = get_context("spawn")
        self.stop = ctx.Event()
        ready = ctx.Event()
        self.path = audit.out / "screen.json"
        self.latest = ctx.RawValue("i", -1)
        self.process = ctx.Process(
            target=sample,
            args=(audit.pixels.rect, ready, self.stop, self.latest, self.path),
            name="w10-measure-only",
            daemon=True,
        )
        self.process.start()
        if not ready.wait(8.0):
            self.process.kill()
            self.process.join(3.0)
            raise RuntimeError("desktop sampler unavailable")
        self.audit = audit

    def frame(self):
        return self.latest.value

    def finish(self, results):
        self.stop.set()
        self.process.join(4.0)
        if self.process.is_alive():
            self.process.kill()
            self.process.join(3.0)
            raise TimeoutError("sampler did not stop")
        if self.process.exitcode:
            raise RuntimeError("sampler failed")
        rows = json.loads(self.path.read_text(encoding="utf8"))
        for i, r in enumerate(results):
            t = r["input_qpc"]
            stop = results[i + 1]["input_qpc"] if i + 1 < len(results) else t + 1.5
            seen = next((b for a, b, n in rows if t <= a < stop and n == r["expected"]), None)
            r["observer_ms"] = (seen - t) * 1000 if seen else None
            r["gui_after_ms"] = (
                r["match_ms"] - r["observer_ms"] if seen and r["match_ms"] is not None else None
            )
        self.audit.report["probe"] = {
            "samples": len(rows),
            "max_interval_ms": max(1000 * (b[1] - a[1]) for a, b in itertools.pairwise(rows)),
            "pid": self.process.pid,
        }


class GuiWatch:
    """Optional diagnostic only. Sample file/function names, no argument values."""

    def __init__(self):
        import threading

        self.samples = []
        self.main = threading.get_ident()
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self._run, name="w10-measure-qt", daemon=True)
        self.thread.start()

    def _run(self):
        import sys
        from pathlib import Path

        while not self.stop.wait(0.005):
            frame = sys._current_frames().get(self.main)
            row = []
            while frame and len(row) < 14:
                row.append((Path(frame.f_code.co_filename).name, frame.f_lineno, frame.f_code.co_name))
                frame = frame.f_back
            self.samples.append([time.perf_counter(), row])

    def finish(self, folder):
        self.stop.set()
        self.thread.join(1.0)
        (folder / "gui-samples.json").write_text(json.dumps(self.samples), encoding="utf8")
