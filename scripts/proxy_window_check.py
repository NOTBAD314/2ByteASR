"""Headed checks on the trial's own desktop and private temporary project only."""

import json
import math
import time

from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from rust_trace_studio import decode_frame


def pixels(video, full=False):
    w = min(video.width(), round(video.height() * 16 / 9))
    pt = video.mapToGlobal(
        QPoint((video.width() - w) // 2, 0 if full else video.height() // 2)
    )
    return (
        video.screen()
        .grabWindow(0, pt.x(), pt.y(), w, video.height() if full else 3)
        .toImage()
    )


def read_frame(video):
    return decode_frame(pixels(video))


import itertools

from twobyteasr.timeline.studio_selection import ClipSelection

now = time.perf_counter


def run(page, args, pump, wait, home):
    preview = page.proxy_preview
    video = page.video
    t = page.timeline
    engine = preview.engine

    def record(*parts):
        print(*parts, flush=True)
        with (home / "summary.txt").open("a", encoding="utf8") as f:
            print(*parts, file=f)

    def p95(seq):
        return round(sorted(seq)[math.ceil(0.95 * len(seq)) - 1], 2) if seq else None

    record("initial", video.size(), read_frame(video), video._paused, engine.mode)
    points = (
        [122, 1572, 3684, 5736, 6448, 9032, 11462, 12556]
        if args.movie
        else [0, 2, 4, 6, 8, 10]
    )

    def launch(ms):
        page._seek(ms / 1000)

    if args.mode == "fast" and not args.movie:
        for a in points:
            launch(a * 1000 + 480)
            asset = page.project.media_pool[1 if args.multi and 4 <= a < 8 else 0]
            if not wait(
                lambda asset=asset, a=a: (
                    (str(asset.canonical_source), a // 2) in engine.ready
                ),
                4,
            ):
                record("build pending", a, preview.last_note, engine.ready)
                break
    if args.movie:
        pump(400)
    record("ready", len(engine.ready), preview.last_note, len(preview.stats))
    rows = []
    if args.movie:
        import os
        from pathlib import Path

        import numpy as np

        refs = np.load(Path(os.environ["TUBAI_PROXY_TEST_OUTPUT"]) / "refs.npz")
        from proxy_pixels import Observer

        observer = Observer(video)
        page.destroyed.connect(lambda *_: observer.close())
    engine.metrics.clear()
    preview.stats.clear()
    pump(300)
    for repeat in range(2 if args.movie or args.multi else 4):
        for index, a in enumerate(points):
            ms = a * 1000 + 400 + repeat * 200
            last = len(preview.stats)
            start = now()
            launch(ms)
            sent = now()
            seen = None
            if args.movie:
                ok = wait(
                    lambda start=start, ms=ms: (
                        observer.match(start, refs[str(ms)]) is not None
                    ),
                    1.8,
                )
            else:
                ok = wait(lambda ms=ms: read_frame(video) == ms // 40, 0.48)
            first = observer.match(start, refs[str(ms)]) if args.movie and ok else now()
            got = len(preview.stats) > last
            if args.multi:
                img = pixels(video, True)
                colors = [
                    img.pixelColor(int(img.width() * i / 20), img.height() // 4)
                    for i in range(1, 20)
                ]
                gray = max(c.saturation() for c in colors) < 32
                record(
                    "asset check",
                    ms,
                    gray == (4 <= a < 8),
                    len(page.project.audio_tracks),
                )
            if not rows or args.movie and len(rows) == 3:
                pixels(video, True).save(str(home / "seek.png"))
            settled = wait(
                lambda: (
                    not video._playback_clock.exact_seek_pending
                    and not video._seek_hold_active
                ),
                3,
            )
            pump(35)
            seen = read_frame(video)
            rows.append(
                {
                    "ms": ms,
                    "dispatch": round((sent - start) * 1000, 2),
                    "first": round((first - start) * 1000, 2),
                    "observed": ok,
                    "proxy": got,
                    "settled": settled,
                    "final": seen,
                }
            )
            if len(rows) <= 2:
                record(rows[-1], preview.last_note, preview.current)
    record("observer", list(preview.events))
    record(
        "trace", list(engine.metrics)[-3:], preview.last_note, list(preview.stats)[-3:]
    )
    record(
        "seek",
        len(rows),
        "proxy",
        sum(x["proxy"] for x in rows),
        "observed",
        sum(x["observed"] for x in rows),
        "P95",
        p95([x["first"] for x in rows if x["observed"]]),
        "proxy_decode",
        p95([x[-1] for x in engine.metrics]),
        "final_mismatch",
        None if args.movie else sum(r["final"] != r["ms"] // 40 for r in rows),
    )
    (home / "seek.json").write_text(json.dumps(rows))
    if args.movie:
        record("source matches", sum(x["observed"] for x in rows))
    t._scrub_drag = True
    start = now()
    before = len(preview.stats)
    frames = []
    for i in range(44):
        ms = points[0] * 1000 + 80 + (i % 42) * 40
        page._timeline_scrub.request(ms / 1000)
        pump(14)
        frames.append(None if args.movie else read_frame(video))
        if not args.movie and i in (10, 20, 30):
            cover = preview.cover
            record(
                "drag probe",
                i,
                frames[-1],
                preview.current,
                len(preview.stats),
                list(preview.stats)[-1:],
                cover and cover.isVisible(),
                cover and cover.geometry(),
            )
            if cover is not None and cover.isVisible():
                cover.grab().save(str(home / f"qt{i}.png"))
            pixels(video, True).save(str(home / f"screen{i}.png"))
    if not args.movie:
        pixels(video, True).save(str(home / "drag.png"))
    elapsed = now() - start
    if args.movie:
        shots = observer.after(start)
        record(
            "observer",
            len(shots),
            "changes",
            sum(
                np.abs(x[1] - y[1]).mean() > 0.25 for x, y in itertools.pairwise(shots)
            ),
        )
        observer.close()
    t._scrub_drag = False
    page._timeline_scrub.finish(ms / 1000)
    record(
        "drag",
        elapsed,
        len(preview.stats) - before,
        "updates/s",
        (len(preview.stats) - before) / elapsed,
        "visible changes",
        sum(a != b and b is not None for a, b in itertools.pairwise(frames)),
        frames[:10],
    )
    pump(700)
    for back in (False, True):
        old = video.controller.observed_position().get("position")
        start = now()
        ok = video.frame_step(back)
        wait(lambda: not video._frame_step_pending, 2)
        record(
            "step",
            back,
            ok,
            old,
            video.controller.observed_position().get("position"),
            round((now() - start) * 1000, 2),
        )
    page._set_speed(1.5)
    video.set_paused(False)
    pump(400)
    old = video.controller.observed_position().get("position")
    pump(600)
    record(
        "play", old, video.controller.observed_position().get("position"), video._paused
    )
    video.set_paused(True)
    pump(300)
    if args.movie:
        return

    def geom():
        return [
            (c.id, c.timeline_in_ms, c.timeline_out_ms, c.source_in_ms, c.source_out_ms)
            for tr in (*page.project.video_tracks, *page.project.audio_tracks)
            for c in tr.clips
        ]

    def point(ms):
        return QPoint(
            round(t._time_to_x(ms)), round(t._video_track_rect("V1").center().y())
        )

    for op in ("Q", "W", "split", "ripple"):
        t.set_tool_mode("selection")
        t._publish_clip_selection(ClipSelection())
        t.set_visible_window(0, 14000)
        t.setFocus()
        pump(100)
        before = geom()
        if op == "split":
            t.set_tool_mode("razor")
            QTest.mouseClick(t, Qt.LeftButton, Qt.NoModifier, point(2000))
            t.set_tool_mode("selection")
        elif op == "ripple":
            QTest.mouseClick(t, Qt.LeftButton, Qt.NoModifier, point(6000))
            QTest.keyClick(t, Qt.Key_Delete, Qt.ShiftModifier)
        else:
            t.set_playhead(2000)
            QTest.keyClick(t, Qt.Key_Q if op == "Q" else Qt.Key_W)
        after = geom()
        pump(150)
        checks = [before != after]
        if op in ("Q", "W", "ripple"):
            # Check the first retained frame, using the edit result not a guessed offset.
            at = {"Q": 0, "W": 2000, "ripple": 4000}[op]
            clip = next(
                c
                for c in page.project.video_tracks[0].clips
                if c.timeline_in_ms <= at < c.timeline_out_ms
            )
            expected = (clip.source_in_ms + at - clip.timeline_in_ms) // 40
            launch(at)
            match = wait(lambda expected=expected: read_frame(video) == expected, 1)
            record("retained", op, at, expected, match, read_frame(video))
            pump(200)
            t.setFocus()
        for key, expected in [
            (Qt.Key_Z, before),
            (Qt.Key_Y, after),
            (Qt.Key_Z, before),
        ]:
            QTest.keyClick(t, key, Qt.ControlModifier)
            pump(85)
            checks.append(geom() == expected)
        record(op, checks)
        if not all(checks):
            break
    t._publish_clip_selection(ClipSelection())
    t.setFocus()
    original = geom()
    depth = page.undo_stack.index()
    for i in range(4):
        clip = page.project.video_tracks[0].clips[0]
        t.set_playhead(
            clip.timeline_in_ms + 160 if i % 2 == 0 else clip.timeline_out_ms - 160
        )
        QTest.keyClick(t, Qt.Key_Q if i % 2 == 0 else Qt.Key_W)
        pump(50)
    delta = page.undo_stack.index() - depth
    for _ in range(delta):
        QTest.keyClick(t, Qt.Key_Z, Qt.ControlModifier)
        pump(50)
    record("continuous QW", delta, geom() == original)
    record("source", page.project.media_pool[0].canonical_source)
