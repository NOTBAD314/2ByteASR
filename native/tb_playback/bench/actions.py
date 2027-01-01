"""User-visible workloads. Keep slow results, misses, requested and actual PTS."""

import random
import time

from desktop import Loopback, dump, now, snapshot
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest


def play(a):
    if a.video._paused and not a.video.playback_intended:
        a.page._toggle_playback()
    return a.pump(5, lambda: not a.video._paused)


def pause(a):
    if not a.video._paused or a.video.playback_intended:
        a.video.set_paused(True)
    a.pump(0.15)


def samples(a, seconds):
    start = now()
    seen = None
    trace = []
    deadline = start + seconds
    while now() < deadline:
        a.app.processEvents()
        n = a.pixels.frame()
        t = now()
        if n != seen or not trace or t - trace[-1][0] > 0.05:
            s = a.state()
            trace.append(
                (t, n, a.timeline.playhead_ms, s.get("pts_ms"), s.get("epoch"), s.get("presented_frame"))
            )
            seen = n
        time.sleep(0.002)
    return trace


def first_play(a):
    first = a.pixels.frame()
    started = now()
    a.page._toggle_playback()
    requested = now()

    def moved():
        code = a.pixels.frame()
        return first >= 0 and first < code < first + 75

    ok = a.pump(6, moved)
    a.report["first_play"] = {
        "start": started,
        "first": first,
        "code": a.pixels.frame(),
        "advanced_ms": (now() - started) * 1000 if ok else None,
        "dispatch_ms": (requested - started) * 1000,
    }
    a.record("first-advance")
    a.pump(0.37)
    a.report["resources"]["playing"] = snapshot()
    a.record("playing")
    a.pixels.save(a.out / "playing.png")


def cuts(a, count):
    a.rec = Loopback(a.out)
    # Open the target render session and prove an active signal before scoring.
    first_play(a)
    a.pump(0.9)
    pause(a)
    a.page._seek(0.0)
    a.pump(0.65)
    a.page.activateWindow()
    a.timeline.setFocus()
    a.pump(0.13)
    if not play(a):
        raise RuntimeError("could not start the W series")
    operations = a.report["cuts"] = []
    for i in range(count):
        clips = a.page.project.video_tracks[0].clips
        start = clips[i].timeline_in_ms
        aim = start + 230
        if a.video._paused:
            play(a)
        if not a.pump(2.5, lambda aim=aim: a.timeline.playhead_ms >= aim):
            a.record("stalled-before-W")
            break
        before = a.timeline.playhead_ms
        index = a.page.undo_stack.index()
        state = a.state()
        old = clips[i]
        old_end, source_in, src_end = old.timeline_out_ms, old.source_in_ms, old.source_out_ms
        t = now()
        a.key(Qt.Key_W)
        after = now()
        clips = a.page.project.video_tracks[0].clips
        change = a.page.undo_stack.index() - index
        row = {
            "n": i,
            "begin": t,
            "returned": after,
            "dispatch_ms": (after - t) * 1000,
            "point": before,
            "old": [start, old_end, source_in, src_end],
            "count": change,
            "playing": state["playing"],
            "was_paused": a.video._paused,
            "prior": state,
            "after": a.state(),
            "cut": clips[i].timeline_out_ms,
            "next_source": clips[i + 1].source_in_ms,
        }
        operations.append(row)
        print(
            "W",
            i,
            "delta",
            change,
            "cursor",
            before,
            "cut",
            row["cut"],
            "next",
            row["next_source"],
            "paused",
            row["was_paused"],
            round(row["dispatch_ms"], 1),
            a.page.save_state.text()[:60],
            flush=True,
        )
        if change != 1 or row["cut"] >= old_end:
            a.record("refused-W")
            break
        if a.video._paused and not a.video.playback_intended:
            row["explicit_resume"] = now()
            play(a)
        moved = a.pump(2.0, lambda edge=row["cut"]: a.timeline.playhead_ms >= edge + 50)
        row.update(resumed_ms=(now() - t) * 1000 if moved else None, resumed=a.state())
    a.pump(0.2)
    pause(a)
    # The old buffer carries the current block's 997/1601 Hz tone. Q must
    # start inside the distinct 2203 Hz marker at the end of that block.
    clips = a.page.project.video_tracks[0].clips
    current = clips[min(count, len(operations))]
    target = current.timeline_in_ms + 800
    a.page._seek(target / 1000)
    a.pump(0.4)
    a.timeline.setFocus()
    old_index = a.page.undo_stack.index()
    before = a.timeline.playhead_ms
    q = now()
    a.key(Qt.Key_Q)
    qrow = a.report["paused_Q"] = {
        "begin": q,
        "returned": now(),
        "point": before,
        "count": a.page.undo_stack.index() - old_index,
        "paused": a.video._paused,
        "after": a.timeline.playhead_ms,
        "target": target,
    }
    qrow["play"] = now()
    play(a)
    a.pump(0.46)
    a.record("Q-resume")
    pause(a)
    a.pump(0.3)
    a.rec.close()
    a.rec = None
    from twobyteasr.playback.native_plan import project_edl

    dump(a.out / "edits.json", project_edl(a.page.project))
    a.flush()


def keys(a):
    a.rec = Loopback(a.out)
    first_play(a)
    a.pump(0.95)
    pause(a)
    a.page.activateWindow()
    a.timeline.setFocus()
    a.pump(0.08)
    for value in (0.25, 0.5, 2.0, 4.0):
        a.page._seek(1.75)
        a.pump(0.44)
        a.page._set_speed(value)
        a.pump(0.1)
        play(a)
        a.pump(0.21)
        a.record("rate-start", wanted=value)
        trace = samples(a, 0.56)
        a.record("rate-stop", wanted=value, trace=trace)
        meter = getattr(a.page.audio_engine, "_level_widget", None)
        if meter and value == 0.5:
            meter.grab().save(str(a.out / "levels.png"))
        pause(a)
    a.page._set_speed(1.0)
    a.page._seek(5.50)
    a.pump(0.48)
    for key in [Qt.Key_J, Qt.Key_J, Qt.Key_K, Qt.Key_L, Qt.Key_L, Qt.Key_K]:
        a.key(key)
        a.pump(0.15)
        a.record("shuttle-start", key=key.name)
        trace = samples(a, 0.56)
        a.record("shuttle-stop", key=key.name, trace=trace)
    pause(a)
    a.record("step-before")
    a.page._frame_step(True)
    a.pump(0.24)
    a.record("step-left")
    a.page._frame_step(False)
    a.pump(0.24)
    a.record("step-right")
    from PySide6.QtCore import QPoint

    t = a.timeline
    t.set_visible_window(0, 8500)
    a.pump(0.1)

    def point(ms):
        return QPoint(round(t._time_to_x(ms)), 8)

    QTest.mousePress(t, Qt.LeftButton, Qt.NoModifier, point(3000))
    try:
        for dest in (3300, 3450, 3550, 3780):
            at = now()
            QTest.mouseMove(t, point(dest), delay=3)
            a.pump(0.052)
            a.record("scrub", requested=dest, requested_at=at, dragging=a.page._timeline_scrub_active)
            a.pump(0.103)
    finally:
        QTest.mouseRelease(t, Qt.LeftButton, Qt.NoModifier, point(3780))
    a.pump(0.32)
    a.record("after-scrub", dragging=a.page._timeline_scrub_active)
    a.page._seek(0.42)
    a.pump(0.4)
    play(a)
    a.pump(0.18)
    a.page._seek(3.21)
    a.pump(0.4)
    a.record("caption-seek", hold=a.video._seek_hold_active)
    a.page._toggle_playback()
    a.pump(0.24)
    a.record("caption-pause", hold=a.video._seek_hold_active)
    a.page._toggle_playback()
    a.pump(0.29)
    a.record("caption-play", hold=a.video._seek_hold_active)
    pause(a)
    a.rec.close()
    a.rec = None
    a.flush()


def seams(a):
    if a.kind == "trim":
        a.page._seek(4.48)
        a.pump(0.65)
        a.record("tail")
        play(a)
        a.pump(1.5)
        a.record("end")
        a.pixels.save(a.out / "last.png")
        a.page._toggle_playback()
        a.pump(0.58)
        a.record("restart")
        pause(a)
        a.page._seek(5.0)
        a.pump(0.65)
        a.record("explicit-end")
        a.page._toggle_playback()
        a.pump(0.62)
        a.record("explicit-restart")
        pause(a)
        return
    start = now()
    a.page._toggle_playback()
    trace = samples(a, 5.9)
    a.report.update(trace=trace, started=start)
    a.record("seams")
    pause(a)
    for ms in (
        1150,
        1183,
        1200,
        1217,
        2183,
        2200,
        2500,
        2783,
        2800,
        2817,
        3783,
        3800,
        4150,
        4783,
        4800,
        5350,
    ):
        a.page._seek(ms / 1000)
        a.pump(0.32)
        a.record("seam-seek", ms=ms)
        if ms in (1200, 2500, 2800, 4150):
            a.pixels.save(a.out / f"seam-{ms}.png")
    a.flush()


def seeks(a, count):
    first_play(a)
    pause(a)
    end = {"h264": 10000, "vfr": 7000, "hevc": 6000}[a.kind]
    # A 50 ms grid avoids testing mpv's rounding of a requested position
    # between adjacent source pictures. The VFR clips retain those instants.
    targets = random.Random(10010).sample(range(150, end - 160, 50), count)
    import os

    from observe import GuiWatch, Observer

    probe = Observer(a) if os.environ.get("W10_SCANOUT_PROBE") == "1" else None
    watch = GuiWatch() if os.environ.get("W10_TRACE_GUI") == "1" else None
    frame = (probe or a.pixels).frame
    results = a.report["seeks"] = []
    for ms in targets:
        goal = round(ms * 0.06)
        prior = frame()
        t = now()
        a.page._seek(ms / 1000)
        dispatch = (now() - t) * 1000
        match = None
        changes = []
        last = prior
        while now() - t < 1.5:
            a.app.processEvents()
            code = frame()
            elapsed = (now() - t) * 1000
            if code != last:
                last = code
                changes.append([round(elapsed, 3), code])
            if code == goal and prior != goal:
                match = elapsed
                break
            time.sleep(0.001)
        results.append(
            {
                "input_qpc": t,
                "request_ms": ms,
                "expected": goal,
                "prior": prior,
                "actual": last,
                "match_ms": match,
                "dispatch_ms": dispatch,
                "changes": changes,
                "state": a.state(),
            }
        )
        a.pump(0.018)
        if len(results) % 10 == 0:
            print("seeks", len(results), "exact", sum(r["match_ms"] is not None for r in results), flush=True)
            a.flush()
    if watch:
        watch.finish(a.out)
    if probe:
        probe.finish(results)
    a.record("after-seeks")
    a.report["resources"]["after_seeks"] = snapshot()
    a.flush()


def layers(a):
    import threading

    import numpy as np
    from PIL import Image

    a.page._seek(1.05)
    a.pump(0.7)
    a.record("layers-paused")
    a.pixels.save(a.out / "layers-paused.png")
    if not play(a):
        raise RuntimeError("layered project failed to play")
    a.pump(0.94)
    a.record("layers-live")
    a.pixels.save(a.out / "layers-live.png")
    scene = a.page.video_compositor
    a.report["scene"] = {
        "players": len(scene._players),
        "asynchronous": scene._async_video_active,
        "threads": [t.name for t in threading.enumerate() if "video" in t.name or "caption" in t.name],
    }
    a.report["resources"]["playing"] = snapshot()
    a.pump(0.33)
    a.record("layers-steady")
    a.pixels.save(a.out / "layers-steady.png")
    pause(a)
    img = np.array(Image.open(a.out / "layers-live.png").convert("RGB"))
    h, w, _ = img.shape
    sample = img[round(h * 0.41), round(w * 0.18)]
    a.report["mask_rgb"] = sample.tolist()
    a.report["mask_correct"] = bool(np.max(np.abs(sample.astype(int) - [32, 48, 64])) <= 3)
    a.flush()


def lifecycle(a):
    from desktop import graph

    from twobyteasr.playback.native_engine import InProcessCaptions

    if not a.video.native_playback:
        raise ValueError("lifecycle is for the new owner")
    # Check the real silent-preview and retry commands, not just device gain.
    a.page._select_silent_preview()
    a.pump(0.42)
    assert a.record("silent")["state"]["audio"]["volume"] == 0
    a.page._retry_audio_output()
    a.pump(0.45)
    retry = a.record("recovered")
    assert retry["state"]["audio"]["volume"] > 0 and retry["state"]["playing"]
    pause(a)
    for seq, kind in enumerate(["trim", "hevc", "vfr", "h264", "trim"]):
        previous = a.video.controller
        if not play(a):
            raise RuntimeError("prior transport stalled")
        a.pump(0.16)
        src = graph(a.out.parent / "media", kind)
        src["project_id"] = f"lifetime-{seq}"
        dest = a.out / f"project-{seq}.2byteproj"
        dump(dest, src)
        begin = now()
        a.page.open_project(str(dest), skip_dirty_guard=True)

        def switched(src=src):
            return (
                a.page.project
                and a.page.project.project_id == src["project_id"]
                and a.video.controller
                and a.video.controller.started
                and not a.page._readiness.active
                and a.video._startup_state == "READY"
            )

        if not a.pump(20.0, switched):
            raise RuntimeError(f"project did not switch {kind} {a.page.save_state.text()}")
        a.pump(0.18)
        a.pixels.close()
        from desktop import Capture

        a.pixels = Capture(a.video)
        record = a.record(
            "switch",
            source=kind,
            switch_ms=(now() - begin) * 1000,
            previous_closed=previous.engine.poll_state()["closed"],
            same_controller=previous is a.video.controller,
        )
        assert record["paused"] and record["state"]["ready"]
        assert record["code"] == (300 if kind == "trim" else 0)
        assert record["previous_closed"] or record["same_controller"]
        assert InProcessCaptions.users == 1
        a.report["resources"][f"switch{seq}"] = snapshot()
        a.flush()
    # Prove that the playback surface can be resized and repainted after reuse.
    for size in [(1440, 910), (1260, 760)]:
        a.page.resize(*size)
        a.pump(0.24)
    a.page._seek(1.0)
    a.pump(0.4)
    a.pixels.close()
    a.pixels = Capture(a.video)
    test = a.record("resized")
    assert test["code"] == 360
    a.pixels.save(a.out / "resized.png")
    a.flush()


def immediate_q(a):
    """No wait, seek or event pump between Pause, Q and Play."""
    a.rec = Loopback(a.out)
    first_play(a)
    a.pump(0.8)
    pause(a)
    a.page.activateWindow()
    a.timeline.setFocus()
    a.pump(0.12)
    result = a.report["immediate"] = []
    for n, lead in enumerate((285, 470, 610, 790)):
        clip = a.page.project.video_tracks[0].clips[2 * n]
        start = clip.timeline_in_ms
        a.page._seek(start / 1000)
        a.pump(0.5)
        if not play(a):
            raise RuntimeError("prior playback unavailable")
        if not a.pump(2.0, lambda at=start + lead: a.timeline.playhead_ms >= at):
            raise RuntimeError("pause target not reached")
        before = a.page.undo_stack.index()
        point = a.timeline.playhead_ms
        state = a.state()
        begin = now()
        a.page._toggle_playback()
        paused = now()
        stopped = a.video._paused
        a.key(Qt.Key_Q)
        returned = now()
        accepted = a.page.undo_stack.index() - before
        a.page._toggle_playback()
        resumed = now()
        src = a.page.project.video_tracks[0].clips[2 * n].source_in_ms
        a.pump(0.4)
        obs = a.record("immediate-Q", n=n)
        result.append(
            {
                "n": n,
                "point": point,
                "was_playing": state["playing"],
                "paused": stopped,
                "command_count": accepted,
                "begin": begin,
                "paused_at": paused,
                "q_return": returned,
                "resumed_at": resumed,
                "source_ms": src,
                "playing": obs["state"]["playing"],
            }
        )
        pause(a)
        a.flush()
    a.pump(0.25)
    a.rec.close()
    a.rec = None
