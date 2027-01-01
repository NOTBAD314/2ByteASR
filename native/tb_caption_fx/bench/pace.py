"""Check 600 real 60 Hz deadlines without PNGs, checksums or sampling in the frame loop.

Use after compare.py and pass its 2160-1 folder. The two tests measure
delivery of the raw overlay and of Studio's full premultiplied QImage. The
desktop player can choose a smaller proxy, and video decode is separate.
"""
from __future__ import annotations

import ctypes as ct
import json
import os
from pathlib import Path
import statistics
import sys
from time import perf_counter, sleep

from compare import make_project


class Clock:
    """A local waitable timer. No change to the system's timer resolution."""
    def __init__(self):
        self.win = ct.WinDLL("kernel32", use_last_error=True) if os.name == "nt" else None
        self.handle = None
        if self.win:
            self.win.CreateWaitableTimerExW.restype = ct.c_void_p
            h = self.win.CreateWaitableTimerExW(None, None, 2, 0x1F0003)
            if h:
                self.handle = ct.c_void_p(h)

    def wait(self, at):
        delay = at-perf_counter()
        if delay <= 0:
            return
        if self.handle:
            due = ct.c_int64(-max(1, int(10_000_000*delay)))
            if not self.win.SetWaitableTimer(self.handle, ct.byref(due), 0, None, None, 0):
                raise ct.WinError(ct.get_last_error())
            if self.win.WaitForSingleObject(self.handle, 1000):
                raise TimeoutError("caption sampling clock")
        else:
            sleep(delay)

    def close(self):
        if self.handle:
            self.win.CloseHandle(self.handle)


def stats(values):
    return dict(p50=statistics.median(values), p95=sorted(values)[569], maximum=max(values),
                over_budget=sum(v > 1000/60 for v in values))


def measure(clock, render):
    frame = render(0)
    del frame
    calls, delivered = [], []
    start = perf_counter()
    for n in range(600):
        at = start+n/60
        clock.wait(at)
        tic = perf_counter()
        frame = render(n)
        toc = perf_counter()
        calls.append((toc-tic)*1000)
        delivered.append((toc-at)*1000)
        del frame
    return dict(call_ms=stats(calls), deadline_ms=stats(delivered), frames=len(calls),
                duration_s=perf_counter()-start, samples_ms=calls, delivered_ms=delivered)


def studio_frames(mapped=False):
    from twobyteasr.caption_style.bilingual_layout import materialize_display_project
    from twobyteasr.caption_style.style_recipe import route_recipe
    from twobyteasr.caption_style.visual_snapshot import build_visual_cue_snapshot
    from twobyteasr.rendering.caption_playback_cache import PreparedCaption
    from twobyteasr.rendering.caption_scene import SceneRasterizer, scene_raster_geometry
    from twobyteasr.rendering.caption_motion_process import _Painter, MAX_PIXELS
    from types import SimpleNamespace
    from PySide6.QtCore import QRect
    from twobyteasr.rendering.native_caption_fx import prepare_playback_caption
    from twobyteasr.caption_style.collision_layout import project_layout_schedule
    project = materialize_display_project(make_project(3840, 2160))
    for c in project.cues:
        c.effect_id = "spring"
    schedule = project_layout_schedule(project)
    prepared = []
    for c in project.cues:
        s = build_visual_cue_snapshot(project, c.id, resolved_cue=c, width=3840, height=2160, fps=60)
        for a, b, offset in schedule.get(c.id, [(c.start_ms, c.end_ms, 0.)]):
            stamp = s.stable_hash()
            item = PreparedCaption(s, stamp, route_recipe(project.style_recipes[c.style_id]),
                                   layout_offset=offset, native_fx_ready=prepare_playback_caption(s, stamp))
            prepared.append((a, b, c.id, item))
    scene = SceneRasterizer()
    page = SimpleNamespace(video=SimpleNamespace(devicePixelRatioF=lambda:2.))
    viewport = QRect(0, 0, 1920, 1080)
    if mapped:
        worker = _Painter(None, None, None)
        buffer = bytearray(MAX_PIXELS*4)

    def frame(n):
        t = 250+n*1000/60
        visible = [(cid, item) for a, b, cid, item in prepared if a <= t < b]
        size = scene_raster_geometry(page, viewport, visible)[:2]
        assert size == (3840, 2160)
        if mapped:
            x, y, w, h, count = worker._paint(buffer, visible, t, size, True)
            assert 0 <= x <= 3840-w and 0 <= y <= 2160-h and w*h <= MAX_PIXELS
            return count
        image, rows = scene.frame(visible, t, *size, measure_cue_geometry=False)
        assert len(rows) == 2 and all(r["route"] == "native-caption-fx" for r in rows)
        assert image.sizeInBytes() == 3840*2160*4
        return image
    return frame


def verify_pixels(out, scene):
    """Untimed. Compare both raw requests and the actual Studio image after
    the documented premultiplication, including starts, gaps and all handoffs.
    """
    from PySide6.QtGui import QImage
    from twobyteasr.rendering.native_caption_fx import NativeCaptionFxRenderer
    preview, export = NativeCaptionFxRenderer(scene), NativeCaptionFxRenderer(scene)
    studio = studio_frames()
    results = dict(frames=0, raw_bytes=0, premultiplied_bytes=0, different=0)
    for i, rgba in enumerate(export.frames()):
        single = preview.preview_ms(i*1000/60)
        if rgba != single:
            raise AssertionError(f"preview versus export at frame {i}")
        image = studio(i)
        expected = QImage(rgba, 3840, 2160, 3840*4, QImage.Format_RGBA8888).convertToFormat(
            QImage.Format_ARGB32_Premultiplied)
        if bytes(image.constBits()) != bytes(expected.constBits()):
            raise AssertionError(f"Studio versus converted stream at frame {i}")
        results["frames"] += 1
        results["raw_bytes"] += len(rgba)
        results["premultiplied_bytes"] += image.sizeInBytes()
        del rgba, single, image, expected
    assert results["frames"] == 600
    print(results)
    (out/"studio-pixels.json").write_text(json.dumps(results, indent=2), encoding="utf8")


def main():
    out = Path(sys.argv[1]).resolve()
    if "tmp" not in out.parts:
        raise SystemExit("Use a paired 2160 folder under tmp")
    os.environ.update(TWOBYTEASR_TEST_ROOT=str(out/"pace-data"),
                      TWOBYTEASR_NATIVE_CAPTION_FX="1", QT_QPA_PLATFORM="offscreen")
    from PySide6.QtGui import QGuiApplication
    from twobyteasr.rendering.native_caption_fx import NativeCaptionFxRenderer, CaptionFxSceneIR
    app = QGuiApplication([])
    clock = Clock()
    scene = CaptionFxSceneIR(**json.loads((out/"scene.json").read_text(encoding="utf8")))
    assert (scene.width, scene.height) == (3840, 2160)
    try:
        if "--verify" in sys.argv:
            verify_pixels(out, scene)
            return
        raw = NativeCaptionFxRenderer(scene)
        samples = {"raw": measure(clock, raw.preview_frame), "adapter": raw.adapter}
        shared = bytearray(3840*2160*4)
        def into(n):
            raw.preview_into(shared, scene.frame_time_us(n))
            return shared
        samples["into"] = measure(clock, into)
        del raw, shared
        before = perf_counter()
        studio = studio_frames()
        samples["prepare_all_seconds"] = perf_counter()-before
        samples["studio"] = measure(clock, studio)
        # The production child painter, including exact bounds and copying
        # the crop into a slot of the real size (not IPC or player latency).
        samples["slot"] = measure(clock, studio_frames(mapped=True))
    finally:
        clock.close()
        app.quit()
    (out/"pace.json").write_text(json.dumps(samples, indent=2), encoding="utf8")
    for name in ("raw", "into", "studio", "slot"):
        print(name, samples[name]["call_ms"], samples[name]["deadline_ms"])


if __name__ == "__main__":
    main()
