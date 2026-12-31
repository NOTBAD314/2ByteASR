"""Serial-correlated DXGI probe shared by source and isolated candidate."""
from __future__ import annotations
import bisect
import csv
import ctypes
import json
import math
import os
import subprocess
import time
from pathlib import Path
from .studio_acceptance_audit import require

now = time.perf_counter


def stats(xs):
    if not xs:
        return {"n": 0}
    ys = sorted(xs)
    return {"n": len(xs), **{label: round(ys[math.ceil(len(xs)*q)-1], 3)
                             for label, q in (("p50", .5), ("p95", .95), ("max", 1))}}


def fixture(movie, path):
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject, save_project
    from twobyteasr.timeline.studio_media_pool import create_video_track, add_video_clip

    cues = [StudioCue(f"c{i}", i*500, i*500+420, f"第{i}句对白", "S") for i in range(24)]
    p = SubtitleProject(StudioMedia(str(movie.resolve()), duration_ms=12000),
                        speakers=[StudioSpeaker("S", "主播")], cues=cues)
    p.generation_metadata["translations"] = {cue.id: f"Line {i}" for i, cue in enumerate(cues)}
    p.validate()
    source = p.video_tracks[0].clips[0].asset_id
    for name, offset in (("V2", 3800), ("V3", 5600)):
        track = create_video_track(p, name)
        add_video_clip(p, track.id, source, timeline_in_ms=offset, source_out_ms=2000, audio_enabled=False)
    save_project(p, path)


def desktop_position(widget):
    from PySide6.QtCore import QPoint
    origin = widget.mapToGlobal(QPoint())
    screen = widget.screen()
    top = screen.geometry().topLeft()
    dpr = widget.devicePixelRatioF()
    return top + (origin-top)*dpr


def desktop_summary(folder, frames, inputs, start, duration):
    def rows(name):
        with (folder/name).open() as handle:
            return list(csv.DictReader(handle))
    surface = rows("serial-desktop.csv")
    content = rows("content-desktop.csv")
    require(len(surface) == len(content))
    timing = {frame[0]: frame for frame in frames}
    serial, previous, heard = 0, None, []
    for row, region in zip(surface, content):
        require(region["desktop_qpc_s"] == row["desktop_qpc_s"])
        stamp = float(row["desktop_qpc_s"])
        code = int(row["frame_code"])
        if stamp > start + duration:
            break
        changed = previous is not None and previous != region["roi_hash"]
        previous = region["roi_hash"]
        if code not in timing or code <= serial or stamp < timing[code][1]:
            continue
        serial = code
        if changed:
            heard.append([code, stamp, 1000*(stamp-inputs[code-1]), 1000*(stamp-timing[code][1])])
    gaps = [1000*(b[1]-a[1]) for a, b in zip(heard, heard[1:])]
    visible = [row[2] for row in heard]
    return dict(desktop_fps=round(len(heard)/duration, 2), desktop_ms=stats(visible),
                gaps_ms=stats(gaps), gaps_over_100=sum(g > 100 for g in gaps),
                visible_over_100=sum(v > 100 for v in visible), desktop=heard,
                paint_to_desktop_ms=stats([row[3] for row in heard]),
                probe_ms=stats([float(row["copy_decode_ms"]) for row in surface]),
                accumulated_max=max(int(row["accumulated_frames"]) for row in surface))


def exercise(page, case, folder, probe, duration):
    from PySide6.QtCore import QEvent, QEventLoop, QPoint, QPointF, QRect, Qt, QTimer
    from PySide6.QtGui import QMouseEvent, QPainter, QRegion, QWheelEvent
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QWidget
    from twobyteasr.timeline.studio_selection import ClipSelection
    folder.mkdir()
    t = page.timeline
    clips = {track.id: track.clips[0] for track in page.project.video_tracks if track.clips}
    t.set_bilingual(True)
    t._publish_clip_selection(ClipSelection(video_ids={clips[k].id for k in ("V2", "V3")}
                                           if case == "group" else set()))
    t.set_visible_window(500, 11000)
    QTest.qWait(220)
    require(t.bilingual and t._row_layout()[1] is not None)
    mid = round(t._time_to_x(5300))
    x, y = mid, t.RULER_HEIGHT//2
    target = y
    if case in ("video", "group", "marquee"):
        x = round(t._time_to_x(2900 if case == "marquee" else 4750))
        y = round(t._video_track_rect("V2").center().y())
        target = y
    if case == "caption":
        cue = next(c for c in page.project.cues if c.id == "c10")
        x = round(t._time_to_x((cue.start_ms+cue.end_ms)//2))
        y = round(t._cue_band(cue, t._track_layout()[0][cue.speaker_id]).center().y())
        target = y
    if case == "scrub":
        target = t.RULER_HEIGHT + 10
    require(0 < y < t.height(), (case, y, t.height()))
    if "zoom" not in case:
        QTest.mousePress(t, Qt.LeftButton, pos=QPoint(x, y))
        mode = dict(video=t._clip_drag, group=t._group_drag, caption=t._drag,
                    marquee=t._marquee_origin, scrub=t._scrub_drag)
        require(mode[case], (case, mode))
    QTest.qWait(50)

    def state():
        if case == "video":
            return t._clip_drag["preview_in"]
        if case == "group":
            return t._group_drag["delta"]
        if case == "marquee":
            return t._marquee_rect.right()
        if case == "caption":
            return tuple(t._drag_preview or ())
        if case == "scrub":
            return t.playhead_ms
        return t.visible_start_ms, t.visible_duration_ms

    # Include one narrow marker strip in the cursor-only dirty region. Other
    # gestures already request the entire viewport. Preserve the production blit.
    original_region = t._transport_cursor_region
    layer = t._transport_overlay if case == "scrub" else t
    cls = type(layer)
    original = cls.paintEvent
    width = 180
    strip = QRect(0, 0, width, 8)
    if case == "scrub":
        t._transport_cursor_region = lambda ms: original_region(ms) | QRegion(strip)

    pos, scale = desktop_position(t), t.devicePixelRatioF()
    # A wide Studio can span monitors. The gesture and marker must both be
    # fully on this output. Do not ask DXGI to read another desktop's area.
    available = t.screen().geometry().right() - t.mapToGlobal(QPoint()).x()
    viewport = min(available, t.width())
    physical = round(viewport*scale), round(t.height()*scale)
    # Windows Python versions differ in QPC epoch.
    counter = ctypes.c_longlong()
    frequency = ctypes.c_longlong()
    ctypes.windll.kernel32.QueryPerformanceFrequency(ctypes.byref(frequency))
    ctypes.windll.kernel32.QueryPerformanceCounter(ctypes.byref(counter))
    offset = counter.value/frequency.value-now()
    if case == "marquee":
        target -= 12
    ratio = max(.0, min(.93, target/t.height()-.02))
    center = t._time_to_x(3800) if case in ("group", "video") else mid
    if case == "marquee":
        center = x + 185
    require(width < center < viewport - 100)
    cx = max(.0, min(.57, center/viewport-.21))
    regions = f"content,{cx:.5f},{ratio:.5f},0.42,0.06,-1"
    mark = f"serial,0,0,{width/viewport:.7f},0.1,{round(4/t.height()*10800)}"
    cmd = [str(probe), str(pos.x()), str(pos.y()), *map(str, physical), str(duration+1),
           "0", str(folder/"primary.csv")]
    print(case, cmd, mark, regions, t.screen().name(), flush=True)
    with (folder/"capture.log").open("wb") as capture_log:
        process = subprocess.Popen(cmd, env=dict(os.environ, TWOBYTEASR_CAPTURE_REGIONS=mark+";"+regions),
                                   stderr=capture_log, creationflags=subprocess.CREATE_NO_WINDOW)
    inputs, handlers, frames, errors = [], [], [], []
    last = state()
    full = [0]
    original_render = t._render_static

    def render(*args, **kwargs):
        full[0] += 1
        return original_render(*args, **kwargs)

    def paint(widget, event):
        nonlocal last
        if widget is not layer or not inputs:
            return original(widget, event)
        key = state()
        serial = len(inputs)
        if case == "caption" and getattr(t, "_timing_paint_input", None):
            serial = bisect.bisect_right(inputs, t._timing_paint_input[0] + offset)
        before = now()
        original(widget, event)
        end = now()
        if (key == last or serial <= (frames[-1][0] if frames else 0)
                or not event.region().contains(strip)):
            return
        last = key
        frames.append([serial, end+offset, 1000*(end-before), key])
        painter = QPainter(widget)
        try:
            bits = serial | 0xa000
            for i in range(16):
                xbit = round((128+64*i)/1920*width)
                painter.fillRect(xbit-3, 0, 6, 8, Qt.white if bits & (1 << i) else Qt.black)
        finally:
            painter.end()

    loop = QEventLoop()
    timer = QTimer()
    timer.setTimerType(Qt.PreciseTimer)

    def tick():
        try:
            elapsed = now()-start
            if elapsed >= duration:
                loop.quit()
                return
            if "zoom" in case:
                pt = QPointF(x, y)
                step = 120 if (len(inputs)//4) % 2 == 0 else -120
                event = QWheelEvent(pt, t.mapToGlobal(pt), QPoint(), QPoint(0, step),
                                    Qt.NoButton, Qt.ControlModifier, Qt.ScrollUpdate, False)
            else:
                delta = round(92*math.sin(elapsed*5))
                pt = QPointF(x + delta + (185 if case == "marquee" else 0),
                             y - (34 if case == "marquee" else 0))
                event = QMouseEvent(QEvent.MouseMove, pt, t.mapToGlobal(pt), Qt.NoButton, Qt.LeftButton, Qt.NoModifier)
            began = now()
            inputs.append(began+offset)
            QApplication.sendEvent(t, event)
            handlers.append(1000*(now()-began))
            if case == "marquee":
                QWidget.update(t, strip)
        except Exception as exc:
            errors.append(exc)
            loop.quit()

    try:
        timer.timeout.connect(tick)
        deadline = now()+.8
        while not (folder/"primary.csv.ready").exists() and now() < deadline and process.poll() is None:
            QTest.qWait(5)
        require((folder/"primary.csv.ready").exists(), (process.poll(), (folder/"capture.log").read_bytes()))
        cls.paintEvent = paint
        t._render_static = render
        initial = t.playhead_ms
        start = now()
        timer.start(8)
        loop.exec()
        elapsed = now()-start
        final = t.playhead_ms
        timer.stop()
        if errors:
            raise errors[0]
        if process.wait(timeout=2):
            raise RuntimeError("DXGI did not finish successfully")
    finally:
        timer.stop()
        cls.paintEvent = original
        if "_render_static" in vars(t):
            del t._render_static
        if case == "scrub":
            del t._transport_cursor_region
        if process.poll() is None:
            process.terminate()
            process.wait(timeout=2)
        if frames:
            t.grab().save(str(folder/"timeline.png"))
        if "zoom" not in case:
            QTest.keyClick(t, Qt.Key_Escape)
            QTest.mouseRelease(t, Qt.LeftButton, pos=QPoint(x, y))
    require(frames, (case, t.size(), len(inputs)))
    report = desktop_summary(folder, frames, inputs, start+offset, elapsed)
    report.update(case=case, elapsed=elapsed, dpr=scale, physical=physical, refresh=t.screen().refreshRate(),
                  playhead=[initial, final], inputs=inputs, frames=frames, handlers=handlers,
                  full=full[0], event_ms=stats(handlers), paint_ms=stats([r[2] for r in frames]),
                  event_to_paint_ms=stats([1000*(r[1]-inputs[r[0]-1]) for r in frames]),
                  painted_fps=round(len(frames)/elapsed, 2))
    (folder/"results.json").write_text(json.dumps(report))
    print({k:v for k, v in report.items() if k not in ("inputs","frames","handlers","desktop")}, flush=True)
    require(report["desktop"], case)
    if case == "play_zoom":
        require(final > initial)
