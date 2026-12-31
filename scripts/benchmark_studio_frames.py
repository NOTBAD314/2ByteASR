"""Short real-window input bursts. Counts changed paint completions, not screen scanout."""
from __future__ import annotations
import argparse
import json
import math
import os
from pathlib import Path
import shutil
import sys
import time
from contextlib import contextmanager

now = time.perf_counter


def stats(xs):
    if not xs:
        return {"n": 0}
    ys = sorted(xs)
    return {"n": len(xs), **{label: round(ys[math.ceil(len(xs)*q)-1], 3)
                             for label, q in (("p50", .5), ("p95", .95), ("max", 1))}}


@contextmanager
def studio(source, output, *, prepare=None, timings=None, diagnostics=True):
    if "tmp" not in output.parts:
        raise ValueError("new directory under tmp required")
    output.mkdir(parents=True, exist_ok=False)
    os.environ.update(TWOBYTEASR_TEST_ROOT=str(output), LOCALAPPDATA=str(output),
                      **{"2BYTEASR_USER_DATA_ROOT": str(output)})
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    path = output / "case.2byteproj"
    if prepare is None:
        shutil.copyfile(source, path)
        for f in source.parent.glob("recognition_evidence.*.json.gz"):
            shutil.copyfile(f, output / f.name)
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    from twobyteasr.app.ui import apply_application_theme
    from twobyteasr.diagnostics.editor_diagnostics import install_gui
    from twobyteasr.glossary.adaptive_service import engine
    from twobyteasr.glossary.adaptive_memory import path_for_memory
    from twobyteasr.playback.playback_gc_budget import install_gui_thread_collector
    from twobyteasr.projects.project_read_cache import stats as read_stats
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    app = QApplication([])
    assert app.platformName() == "windows"
    if prepare is not None:
        prepare(source, path)
    if diagnostics:
        install_gui(app)
    collector = install_gui_thread_collector(app)
    apply_application_theme(app)
    assert path_for_memory().resolve().is_relative_to(output)
    engine().submit("configure", dict(mode="observe", learn=True)).result(timeout=3)
    if timings is not None:
        class TracedPage(SubtitleStudioPage):
            # Register the virtual before the first show, so a probe can
            # bracket UpdateRequest and return from the backing-store flush.
            def event(self, event):
                return super().event(event)
        page = TracedPage()
    else:
        page = SubtitleStudioPage()
    if prepare is not None or timings is not None:
        page._start_ai_provider_probe = lambda *args, **kwargs: None
    if prepare is not None:
        page.timeline.setMinimumHeight(470)
    page.resize(1450, 900)
    page.ass_failed_signal.connect(lambda generation, reason: print("ass_failed", generation, str(reason)[:220], flush=True))
    page.show()
    QTest.qWait(120)

    def wait(check, seconds=10):
        deadline = now()+seconds
        while not check():
            if now() > deadline:
                raise TimeoutError(check)
            app.processEvents()
            time.sleep(.004)

    try:
        ready = []
        start = now()
        page.open_project(path, on_ready=lambda: ready.append(now()))
        wait(lambda: ready and page.cue_model.rowCount(), 20)
        if timings is not None:
            timings.update(open_ms=round(1000*(ready[0]-start), 3), cues=page.cue_model.rowCount(),
                           reader=read_stats().get("last_large_read"), diagnostics=diagnostics)
            print(timings, flush=True)
        QTest.qWait(450)
        if prepare is None:
            info = read_stats()["last_large_read"]
            assert info["journal"]["backend"] == "rust" and info["detached_nodes"]
            assert page.cue_model.rowCount() == 1350
        assert page.video.controller
        yield app, page, wait
    finally:
        page.begin_close_page()
        closer = getattr(page, "_close_thread", None)
        if closer:
            wait(lambda: not closer.is_alive(), 18)
        collector.stop()
        page.hide()
        app.processEvents()


def burst(page, case, rows, duration):
    from PySide6.QtCore import Qt, QEvent, QPoint, QPointF, QEventLoop, QTimer, QObject
    from PySide6.QtGui import QMouseEvent, QWheelEvent
    from PySide6.QtWidgets import QApplication
    from PySide6.QtTest import QTest
    tl = page.timeline
    target = rows[len(rows)//3]
    page.select_cue(target.id)
    tl.set_visible_window(target.start_ms-2500, 11000)
    QTest.qWait(250)
    x = (tl._content_right()+tl.TRACK_HEADER_WIDTH)//2
    y = tl.RULER_HEIGHT//2
    if case == "drag":
        x = round(tl._time_to_x((target.start_ms+target.end_ms)//2))
        y = round(tl._cue_band(target, tl._track_layout()[0][target.speaker_id]).center().y())
        hit, mode = tl._cue_at(QPoint(x, y))
        assert hit and hit.id == target.id, (x, y, mode)
    if case in ("drag", "scrub"):
        QTest.mousePress(tl, Qt.LeftButton, pos=QPoint(x, y))
        assert tl._drag if case == "drag" else tl._scrub_drag
    choices = [c.id for c in tl.visible_cues() if c.start_ms >= tl.visible_start_ms][:4]
    if case == "select":
        assert len(choices) >= 2
    layer = tl._transport_overlay if case == "scrub" else tl
    events, frames, errors = [], [], []
    counts = {"paint": 0, "python_updates": 0, "top_level_update_requests": 0,
              "max_unpainted": 0}

    class Requests(QObject):
        def eventFilter(self, obj, event):
            if event.type() == QEvent.UpdateRequest:
                counts["top_level_update_requests"] += 1
            return False

    requests = Requests()
    window = tl.window()

    def state():
        if case == "scrub":
            return round(tl._time_to_x(tl.playhead_ms))
        if case == "drag":
            return tuple(round(tl._time_to_x(v)) for v in (tl._drag_preview or ()))
        if case == "select":
            return tl.selected_id
        return tl.visible_start_ms, tl.visible_duration_ms

    from collections import Counter
    paths = Counter()
    initial = [tl.visible_start_ms, tl.visible_duration_ms, len(tl.visible_cues())]
    hits = getattr(tl, "_text_layout_hits", 0)
    misses = getattr(tl, "_text_layout_misses", 0)
    last = state()
    cls = type(layer)
    original = cls.paintEvent
    old_update = cls.update
    own_update = "update" in vars(cls)
    served = 0

    def update(widget, *a):
        if widget is layer:
            counts["python_updates"] += 1
        return old_update(widget, *a)

    def paint(widget, event):
        nonlocal last, served
        if widget is not layer:
            return original(widget, event)
        s = now()
        key = state()
        original(widget, event)
        end = now()
        counts["paint"] += 1
        flags = getattr(tl, "_last_paint_stats", {}) or {}
        if layer is tl:
            paths.update(k for k, v in flags.items() if v is True)
            if not any(flags.get(k) for k in ("static_pan_patch", "static_cache_hit", "static_zoom_preview", "static_damage_patch")):
                paths["other_or_full"] += 1
        if events and key != last and len(events) > served:
            # Never count a cursor outside the clip region as a visible update.
            if case == "scrub" and not event.region().intersects(tl._transport_cursor_region(tl.playhead_ms)):
                return
            frames.append([round((end-start)*1000, 3), len(events),
                           round((end-events[-1])*1000, 3), round((end-s)*1000, 3),
                           round((end-events[served])*1000, 3)])
            last, served = key, len(events)

    loop = QEventLoop()
    timer = QTimer()
    timer.setTimerType(Qt.PreciseTimer)

    def tick():
        try:
            stamp = now()
            if stamp-start >= duration:
                loop.quit()
                return
            i = len(events)
            events.append(stamp)
            counts["max_unpainted"] = max(counts["max_unpainted"], len(events)-served)
            if case == "select":
                page.select_cue(choices[(i+1) % len(choices)])
            elif case in ("drag", "scrub"):
                point = QPointF(x + round((65 if case == "drag" else 185)*math.sin((stamp-start)*5)), y)
                QApplication.sendEvent(tl, QMouseEvent(QEvent.MouseMove, point, tl.mapToGlobal(point),
                                                        Qt.NoButton, Qt.LeftButton, Qt.NoModifier))
            else:
                zoom = "zoom" in case
                point = QPointF(x, y)
                step = (30 if zoom else -18) * (-1 if (i//12) % 2 else 1)
                QApplication.sendEvent(tl, QWheelEvent(point, tl.mapToGlobal(point), QPoint(), QPoint(0, step),
                                      Qt.NoButton, Qt.ControlModifier if zoom else Qt.NoModifier,
                                      Qt.ScrollUpdate, False))
        except Exception as exc:
            errors.append(exc)
            loop.quit()

    timer.timeout.connect(tick)
    window.installEventFilter(requests)
    cls.paintEvent, cls.update = paint, update
    try:
        first_position = tl.playhead_ms
        start = now()
        timer.start(8)
        loop.exec()
        elapsed = now()-start
        final_position = tl.playhead_ms
    finally:
        timer.stop()
        window.removeEventFilter(requests)
        cls.paintEvent = original
        if own_update:
            cls.update = old_update
        else:
            del cls.update
        if case in ("drag", "scrub"):
            QTest.mouseRelease(tl, Qt.LeftButton, pos=QPoint(x, y))
    if errors:
        raise errors[0]
    intervals = [b[0]-a[0] for a, b in zip(frames, frames[1:])]
    assert intervals, (case, counts)
    if case.startswith("play"):
        assert not page.video._paused and final_position != first_position
    return dict(case=case, initial=initial, paths=paths,
                text_hits=getattr(tl, "_text_layout_hits", 0)-hits,
                text_misses=getattr(tl, "_text_layout_misses", 0)-misses, elapsed=round(elapsed, 4), fps=round(len(frames)/elapsed, 2),
                playhead=[first_position, final_position], inputs=len(events), **counts,
                tail_unpainted=len(events)-served, gaps=stats(intervals),
                above={str(q): sum(v > q for v in intervals) for q in (16.7, 33.3, 100)},
                latency=stats([v[2] for v in frames]), paint_ms=stats([v[3] for v in frames]),
                input_ms=[round(1000*(s-start), 3) for s in events], frames=frames)


def main(args):
    output = args.output.resolve()
    report = {"frame_fields": ["end_ms", "input_serial", "latest_to_end_ms", "paint_ms", "oldest_to_end_ms"],
              "scenes": []}
    with studio(args.project, output) as (app, page, wait):
        from twobyteasr.projects.document_read import read_cues
        rows = read_cues(page.project)
        report["dpr"] = page.devicePixelRatioF()
        for case in args.cases.split(","):
            playing = case.startswith("play")
            if args.align:
                if not page.video._paused:
                    page._toggle_playback()
                    wait(lambda: page.video._paused)
                anchor = rows[len(rows)//3].start_ms
                page._seek(anchor/1000)
                wait(lambda: abs(page.timeline.playhead_ms-anchor) < 120, 4)
            if playing == page.video._paused:
                page._toggle_playback()
                wait(lambda: page.video._paused != playing)
            result = burst(page, case, rows, args.seconds)
            print(case, result["fps"], result["gaps"], result["playhead"], flush=True)
            report["scenes"].append(result)
            (output/"frames.json").write_text(json.dumps(report))
        if not page.video._paused:
            page._toggle_playback()
    report["closed"] = True
    (output/"frames.json").write_text(json.dumps(report))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("project", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--align", action="store_true", help="use the same seek anchor for every burst")
    parser.add_argument("--cases", default="scroll,zoom,scrub,drag,select,play_scroll,play_zoom")
    parser.add_argument("--seconds", type=float, default=3.1)
    main(parser.parse_args())
