"""W9 Windows Studio A/B on synthetic media, one session per private desktop.

Use the same script from different source trees by changing cwd. Only the
workspace's tmp/rust7 contains disposable user data. Output is measurements,
logs and real PrintWindow captures, never projects or editor configuration.
"""

from __future__ import annotations

import argparse
import faulthandler
import gc
import hashlib
import json
import math
import os
import re
import shutil
import statistics
import subprocess
import sys
import traceback
from collections import defaultdict
from itertools import pairwise
from pathlib import Path
from time import perf_counter
from uuid import uuid4

TREE = Path.cwd().resolve()
TMP = TREE.parent
TOOLS = TMP.parent / "tools"
EVIDENCE = TMP / "opt-w9-evidence"
sys.path[:0] = [str(TREE), str(TREE / "scripts")]


def launch(args):
    from isolated_windows_desktop import run_on_desktop

    result = EVIDENCE / "studio" / args.label
    result.mkdir(parents=True)
    scratch = TMP / "rust7" / ("w9-studio-" + uuid4().hex)
    scratch.mkdir(parents=True)
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("TWOBYTE", "2BYTEASR_"))}
    env.update(
        TWOBYTEASR_TEST_ROOT=str(scratch),
        TWOBYTE_UNIFIED_HOME=str(scratch),
        TWOBYTE_DOCUMENT_EXE=str(args.worker.resolve()),
        TWOBYTE_UNIFIED_STUDIO="1",
        TWOBYTEASR_NATIVE_STYLE=str(int(args.arm in ("B", "style"))),
        TWOBYTEASR_NATIVE_TIMELINE=str(int(args.arm in ("B", "timeline"))),
        TUBAI_JOURNAL_MODE="native",
        TWOBYTEASR_MPV=str(TOOLS / "mpv/mpv.exe"),
        TWOBYTEASR_SKIP_FIRST_RUN_WIZARD="1",
        TWOBYTEASR_DISABLE_UPDATE_CHECK="1",
        LOCALAPPDATA=str(scratch / "local"),
        QT_QPA_PLATFORM="windows",
        PYTHONPATH=str(TREE),
        QT_SCALE_FACTOR=str(args.scale),
        PYTHONDONTWRITEBYTECODE="1",
        PATH=str(TOOLS / "ffmpeg/bin") + os.pathsep + env["PATH"],
        **{"2BYTEASR_USER_DATA_ROOT": str(scratch / "local"), "2BYTEASR_DISABLE_DRIVE_SCAN": "1"},
    )
    compositor = EVIDENCE / "rust/twobyte_gpu.cp310-win_amd64.pyd"
    if compositor.is_file():
        env["TWOBYTEASR_GPU_ENGINE"] = str(compositor)
    cmd = [sys.executable, "-B", "-X", "utf8", "-u", str(Path(__file__).resolve()), *sys.argv[1:], "--child"]
    print(args.label, "isolated", scratch.name, flush=True)
    try:
        return run_on_desktop(cmd, cwd=TREE, env=env, output=result, timeout=args.timeout)
    finally:
        for item in (
            *scratch.glob("*.png"),
            scratch / "bench.json",
            scratch / "denied.log",
            scratch / "rust-transactions.jsonl",
            scratch / "local/2ByteASR/logs/studio-open.log",
        ):
            if item.is_file():
                shutil.copyfile(item, result / item.name)
        for name in ("stdout.log", "stderr.log"):
            if (result / name).is_file():
                print((result / name).read_text("utf8", errors="replace")[-1800:])
        # These UUID directories are created above and can never be supplied on the CLI.
        if (
            scratch.resolve() == scratch
            and scratch.parent == TMP / "rust7"
            and re.fullmatch("w9-studio-[0-9a-f]{32}", scratch.name)
        ):
            shutil.rmtree(scratch)


def stats(samples):
    if not samples:
        return dict(n=0)
    return dict(
        n=len(samples),
        p50=statistics.median(samples),
        p95=sorted(samples)[math.ceil(len(samples) * 0.95) - 1],
        maximum=max(samples),
    )


def fixture(home, n, full, bilingual):
    from verify_document_matched import fixture as matched

    from twobyteasr.subtitle_rules.subtitle_translation import source_sha

    movie = home / "grid.mp4"
    # Six hours of edit time reuse 100 s of actual test video and a varying
    # synthetic waveform. This keeps random seeks and the second A/V pair real.
    subprocess.run(
        [
            str(TOOLS / "ffmpeg/bin/ffmpeg.exe"),
            "-nostdin",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=320x180:rate=25:duration=100",
            "-f",
            "lavfi",
            "-i",
            "aevalsrc=sin(2764*t)*(0.05+0.04*sin(8*t)):s=48000:d=100",
            "-c:a",
            "aac",
            "-ac",
            "2",
            "-c:v",
            "libx264",
            "-g",
            "25",
            "-pix_fmt",
            "yuv420p",
            "-threads",
            "2",
            "-preset",
            "ultrafast",
            str(movie),
        ],
        timeout=60,
        check=True,
    )
    clips = 5400 if full else 100
    data = matched(movie, n, clips)
    video, audio = [], []
    for i in range(8, clips - 1, 18):
        times = dict(
            timeline_in_ms=i * 4000, timeline_out_ms=(i + 1) * 4000, source_in_ms=2000, source_out_ms=6000
        )
        video.append(dict(id=f"overlay-{i}", asset_id="src", **times))
        audio.append(
            dict(
                id=f"overlay-a-{i}",
                linked_video_clip_id=f"overlay-{i}",
                link_group_id="av2",
                asset_id="src",
                **times,
            )
        )
    data["video_tracks"].append(dict(id="V2", name="V2", locked=False, clips=video))
    data["audio_tracks"].append(dict(id="A2", name="A2", linked_video_track_id="V2", locked=False, clips=audio))
    data["av_track_groups"].append(dict(id="av2", video_track_id="V2", audio_track_id="A2", linked=True))
    data["edit_sequence"]["markers"] = [dict(id="note1", time_ms=34000, label="第二机位", kind="note")]
    data["studio_state"].update(
        audio_keyframes={"A1": {"manual": [[32000, -12, "linear"], [34000, 0, "linear"], [36000, -8, "linear"]]}},
        chapter_bar={"chapters": [dict(start_ms=35000, end_ms=38000, title="雨后")]},
    )
    translations, records = {}, {}
    for i, c in enumerate(data["cues"]):
        c["text"] = c["original_text"] = f"出发去山顶 {i}" if i < n - 1 else "最后一句终点"
        translations[c["id"]] = f"To the summit {i}"
        records[c["id"]] = dict(
            text=translations[c["id"]],
            source_text=c["text"],
            source_sha=source_sha(c["text"]),
            status="manual",
            origin="manual",
        )
    data["generation_metadata"] = dict(translations=translations, translation_records={"records": records})
    if bilingual:
        data["studio_state"]["bilingual"] = dict(mode="bilingual", order="translation_first")
    body = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    path = home / "sample.2byteproj"
    path.write_bytes(body.encode())
    return path, dict(
        cues=n,
        translations=len(translations),
        display_bilingual=bilingual,
        duration_ms=4000 * clips,
        tracks=[len(track["clips"]) for k in ("video_tracks", "audio_tracks") for track in data[k]],
        media_sha256=hashlib.sha256(movie.read_bytes()).hexdigest(),
        normalized_sha256=hashlib.sha256(
            body.replace(str(movie).replace("\\", "\\\\"), "<movie>").encode()
        ).hexdigest(),
    )


def measure(args):
    faulthandler.enable()
    home = Path(os.environ["TWOBYTEASR_TEST_ROOT"])
    if (
        home.resolve() != home
        or home.parent != TMP / "rust7"
        or not re.fullmatch("w9-studio-[0-9a-f]{32}", home.name)
        or os.environ.get("TWOBYTE_UNIFIED_HOME") != str(home)
    ):
        raise RuntimeError("Expected the private W9 synthetic workspace")
    import unified_sandbox

    unified_sandbox.install(home)
    import numpy as np
    import psutil
    from PySide6 import __version__ as qt
    from PySide6.QtCore import QCoreApplication, QEvent, QPoint, QPointF, QSettings, Qt
    from PySide6.QtGui import QImage, QMouseEvent, QWheelEvent
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QAbstractItemView, QApplication, QMainWindow, QWidget

    from twobyteasr.acceptance.blank_project_audit import _capture
    from twobyteasr.app import ui
    from twobyteasr.design import theme_manager
    from twobyteasr.projects.document_read import read_cue_by_id
    from twobyteasr.projects.unified_document import attached, wait_for_closed_writers
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    from twobyteasr.test_isolation import require_isolated_paths
    from twobyteasr.timeline.studio_selection import ClipSelection

    require_isolated_paths("W9 benchmark")
    failures = []

    def exception(kind, value, tb):
        failures.append("".join(traceback.format_exception(kind, value, tb)))
        sys.__excepthook__(kind, value, tb)

    sys.excepthook = exception
    now = perf_counter
    app = QApplication([])
    if args.bilingual:
        from twobyteasr.playback.playback_gc_budget import install_gui_thread_collector

        install_gui_thread_collector(app)
    assert app.platformName() == "windows"
    assert Path(QSettings("2ByteASR", "2ByteASR").fileName()).resolve().is_relative_to(home)
    from twobyteasr.app import ui_zoom
    from twobyteasr.design.icon_fonts import install as install_icons
    from twobyteasr.design.typography import install_application_fonts

    install_icons()
    theme_manager.apply_theme("grape", app)
    ui._register_bundled_fonts()
    install_application_fonts(app)
    has_proxy = "_native_style" in app.__dict__
    assert has_proxy == (args.arm in ("B", "style"))
    n = 100000 if args.full else 2000
    path, case = fixture(home, n, args.full, args.bilingual)
    gc.collect()
    proc = psutil.Process()
    sources = [
        Path(__file__).resolve(),
        TREE / "twobyteasr/design/theme_manager.py",
        TREE / "twobyteasr/studio/studio_workspace.py",
        TREE / "twobyteasr/studio/parenting_ui.py",
        TREE / "twobyteasr/caption_style/scope_faces.py",
    ]
    if has_proxy:
        sources.append(TREE / "twobyteasr/design/native_style.py")
    if args.arm in ("B", "timeline"):
        sources.extend(sorted((TREE / "twobyteasr/studio").glob("native_timeline_*.py")))
        sources.append(TREE / "twobyteasr/studio/virtual_caption_list.py")
        import sysconfig

        suffix = sysconfig.get_config_var("EXT_SUFFIX")
        sources.append(TREE / "native/tb_timeline_canvas/artifacts" / ("tb_timeline_canvas" + suffix))
    report = dict(
        label=args.label,
        native_style=has_proxy,
        source_sha256={f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in sources},
        arm=args.arm,
        case=case,
        os=sys.getwindowsversion()[:3],
        qt=qt,
        python=sys.version,
        worker_sha256=hashlib.sha256(args.worker.read_bytes()).hexdigest(),
        measurements={},
        screenshots={},
        rss={},
        errors=failures,
        steps=[],
    )

    def save(step, **data):
        report["steps"].append(step)
        report.update(data)
        (home / "bench.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), "utf8")
        print(step, str(data)[:460], flush=True)

    def rss(stage):
        report["rss"][stage] = dict(
            gui=proc.memory_info().rss,
            children=[dict(name=p.name(), rss=p.memory_info().rss) for p in proc.children() if p.is_running()],
            cpu=psutil.cpu_percent(interval=None),
            memory=psutil.virtual_memory().percent,
        )

    def wait(fn, limit=20):
        stop = now() + limit
        while not fn():
            if now() >= stop:
                raise TimeoutError(
                    [widget.windowTitle() for widget in app.topLevelWidgets() if widget.isVisible()]
                )
            QTest.qWait(4)

    save("fixture")
    rss("before")
    w = QMainWindow()
    w.setWindowTitle("兔白字幕 · 时间轴验证")
    page = SubtitleStudioPage()
    w.setCentralWidget(page)
    zoom_controller = ui_zoom.install(app, w)
    w.resize(1450, 985)
    t, table, model = page.timeline, page.cue_table, page.cue_model
    native = args.arm in ("B", "timeline")
    assert (type(model).__name__ == "VirtualCueTableModel") == native
    paints = defaultdict(int)
    first_painted = {}
    stamps = []

    def stamp(key):
        ended = now()
        if model.rowCount() == n and page.project is not None:
            first_painted.setdefault(key, ended)
        stamps.append((key, ended, t.visible_start_ms, t.visible_duration_ms, t.playhead_ms))

    def observe(obj, key):
        original = obj.paintEvent

        def painted(event):
            original(event)
            paints[key] += 1
            stamp(key)

        obj.paintEvent = painted

    observe(t, "timeline")
    observe(t._transport_overlay, "cursor")
    observe(table, "list")
    if native:
        present = t._present

        def measured_present():
            frame = t.native_frames
            present()
            if t.native_frames > frame:
                t.canvas.wait()
                stamp("gpu")

        t._present = measured_present

    def shot(name):
        QTest.qWait(120)
        out = home / (name + ".png")
        _capture(w, out)
        image = QImage(str(out))
        assert not image.isNull() and w.isVisible()
        record = report["screenshots"][name] = dict(
            method="Win32 PrintWindow",
            width=image.width(),
            height=image.height(),
            sha256=hashlib.sha256(out.read_bytes()).hexdigest(),
        )
        if native and t.native_active:
            t.canvas.wait()
            width, height, dpr = t.native_frame_size
            pixels = t.canvas.snapshot()
            assert len(pixels) == width * height * 4
            gpu = QImage(pixels, width, height, width * 4, QImage.Format_RGBA8888)
            assert gpu.save(str(home / f"{name}-gpu.png"))
            _capture(t.surface, home / f"{name}-child.png")
            direct = QImage(str(home / f"{name}-child.png")).convertToFormat(QImage.Format_RGBA8888)
            assert (direct.width(), direct.height()) == (width, height)
            a = np.frombuffer(direct.constBits(), np.uint8).reshape(-1, 4)[:, :3]
            b = np.frombuffer(pixels, np.uint8).reshape(-1, 4)[:, :3]
            record.update(
                native_frames=t.native_frames,
                counters=t.canvas.counters(),
                child_rgb_match=float(np.mean(np.all(a == b, axis=1))),
                child_rgb_std=float(a.std()),
                framebuffer=[width, height, dpr],
            )
            assert record["child_rgb_match"] > 0.985 and record["child_rgb_std"] > 4, record

    def flush():
        QCoreApplication.sendPostedEvents(None, QEvent.Type.UpdateRequest)
        app.processEvents()
        if native and t.native_active:
            t.canvas.wait()

    def record(name, rows, elapsed):
        continuous = name in ("zoom", "pan", "drag")
        summary = dict(
            total_ms=elapsed, fps=len(rows) * 1000 / elapsed if rows and continuous else None, samples=rows
        )
        for key in ("input_ms", "dispatch_ms", "cycle_ms"):
            samples = [r[key] for r in rows if key in r]
            summary[key] = stats(samples)
        report["measurements"][name] = summary
        print(name, summary["input_ms"], summary["fps"], flush=True)

    def check_native():
        if args.bilingual:
            assert t.bilingual and model.bilingual_cards
        if native:
            if not getattr(t, "native_active", False):
                info = {
                    key: str(getattr(t, key, None))[:120]
                    for key in (
                        "native_failure",
                        "tool_mode",
                        "_inline_editor",
                        "_shot_layer",
                        "_group_members",
                        "_track_resize_hint",
                        "_clip_drag",
                        "_segment_drag",
                        "_range_preview",
                        "_rough_ranges",
                        "_render_work_area",
                    )
                }
                raise AssertionError((type(t).__name__, info))
            assert t.surface.lease.hwnd and t.canvas.counters()[2]

    def wheel(delta, modifier):
        point = QPoint(t.TRACK_HEADER_WIDTH + (t._content_right() - t.TRACK_HEADER_WIDTH) // 2, 30)
        event = QWheelEvent(
            QPointF(point),
            QPointF(t.mapToGlobal(point)),
            QPoint(),
            QPoint(0, delta),
            Qt.NoButton,
            modifier,
            Qt.NoScrollPhase,
            False,
        )
        app.sendEvent(t, event)
        assert event.isAccepted()

    def move(point):
        event = QMouseEvent(
            QEvent.MouseMove,
            QPointF(point),
            QPointF(t.mapToGlobal(point)),
            Qt.NoButton,
            Qt.LeftButton,
            Qt.NoModifier,
        )
        app.sendEvent(t, event)

    def stream(name, count, send, stamp, paint_key="timeline"):
        rows = []
        start = now()
        for i in range(count):
            before = stamp()
            frame = t.native_frames if native else paints[paint_key]
            stamps.clear()
            begin = now()
            send(i)
            dispatched = now()
            flush()

            # Native present and Qt painted callbacks both have to advance.
            def advanced(previous=frame):
                return (t.native_frames if native else paints[paint_key]) > previous

            if not advanced():
                wait(advanced, 3)
                flush()
            check_native()
            after = stamp()
            assert before != after, (name, i, before, after)
            sample_key = "gpu" if native else paint_key
            column = dict(zoom=3, pan=2, drag=4)[name]
            completed = next((row[1] for row in stamps if row[0] == sample_key and row[column] == after), None)
            assert completed is not None, (name, i, after, stamps)
            rows.append(
                dict(
                    i=i,
                    before=before,
                    after=after,
                    dispatch_ms=(dispatched - begin) * 1000,
                    input_ms=(completed - begin) * 1000,
                    cycle_ms=(now() - begin) * 1000,
                )
            )
        record(name, rows, (now() - start) * 1000)

    def frame_stamp():
        return [t.visible_start_ms, t.visible_duration_ms, t.playhead_ms]

    def locate(at, left, duration):
        # A real seek also updates the monitor, clock readout and selected
        # cue. Set the viewport last because navigation can recenter it.
        page._seek(at / 1000.0)
        wait(lambda: abs(t.playhead_ms - at) <= 50 and not page.video._seek_hold_active, 25)
        QTest.qWait(150)
        t.set_visible_window(left, duration)
        QTest.qWait(180)
        assert abs(t.playhead_ms - at) <= 50, (at, t.playhead_ms)

    def appearance():
        for name, values in (("theme", ("warm", "grape")), ("scale", (110, 100))):
            rows = []
            for value in values:
                QTest.qWait(220)
                start = now()
                if name == "theme":
                    theme_manager.request_theme(value, app)
                    wait(lambda wanted=value: app._applied_theme_key == wanted and not app._theme_update_pending)
                else:
                    zoom_controller.request(value)
                    wait(
                        lambda wanted=value: (
                            ui_zoom.zoom_percent() == wanted and w.property("_uiZoomApplied") == wanted
                        )
                    )
                dispatched = now()
                w.repaint()
                flush()
                end = now()
                rows.append(
                    dict(value=value, input_ms=(end - start) * 1000, dispatch_ms=(dispatched - start) * 1000)
                )
                check_native()
                shot(f"{name}-{value}")
            record("shell_zoom" if name == "scale" else name, rows, sum(r["input_ms"] for r in rows))
            save("checked " + name)

    def play_segments(doc):
        # Use Studio's own clock and mute only this test project's preview.
        before = doc.head
        page.volume_slider.setValue(0)
        playback = {}
        for name, point in (
            ("first", 0),
            ("middle", case["duration_ms"] // 2),
            ("dense", 29000),
            ("last", case["duration_ms"] - 12500),
        ):
            page._seek(point / 1000)
            t.set_visible_window(max(0, point - 500), 15000)
            QTest.qWait(400)
            t.setFocus()
            page._toggle_playback()
            played = []
            begin = now()
            try:
                while now() - begin < 10.2:
                    QTest.qWait(16)
                    snapshot = page.video.playback_position_snapshot()
                    played.append(
                        [
                            round((now() - begin) * 1000, 2),
                            int(t.playhead_ms),
                            bool(snapshot.paused),
                            getattr(t, "native_frames", paints["timeline"]),
                        ]
                    )
            finally:
                page.video.set_paused(True)
                page._sync_play_button(True)
                QTest.qWait(250)
            delta = played[-1][1] - point
            playback[name] = dict(
                start=point,
                advance_ms=delta,
                samples=played,
                max_backstep_ms=max(0, max(a[1] - b[1] for a, b in pairwise(played))),
                stayed_in_project=all(0 <= p[1] <= case["duration_ms"] for p in played),
            )
            save("playback " + name, playback=playback)
            assert (
                max(p[1] for p in played) > point + 5000
                and doc.head == before
                and playback[name]["stayed_in_project"]
            )
            check_native()
            shot("play-" + name)

    def pointer_edit(doc):
        """Exercise the real grip, live snap, drag transaction, undo and redo."""
        t._publish_clip_selection(ClipSelection())
        locate(0, 0, 1250)
        t.setFocus()
        t.set_snap_enabled(True)
        row = t._track_layout()[0]["S00"]
        cy = int(row.intersected(t._track_viewport()).center().y())
        first, following = (read_cue_by_id(page.project, key) for key in ("c1", "c2"))
        old, goal = first.end_ms, following.start_ms
        press = QPoint(round(t._time_to_x(old)), cy)
        end = QPoint(round(t._time_to_x(goal)) - 2, cy)
        check_native()
        picked, zone = t._cue_at(press)
        assert picked.id == first.id and zone == "right"
        before, head = page.undo_stack.index(), doc.head
        QTest.mousePress(t, Qt.LeftButton, Qt.NoModifier, press)
        try:
            move(end)
            wait(lambda: bool(t._timing_preview), 3)
            flush()
            assert t._timing_preview[first.id].end_ms == goal
            assert t._snap_target and t._snap_target["time"] == goal
            assert doc.head == head and read_cue_by_id(page.project, first.id).end_ms == old
            check_native()
            shot("snap")
        finally:
            QTest.mouseRelease(t, Qt.LeftButton, Qt.NoModifier, end)
        flush()
        assert page.undo_stack.index() == before + 1 and doc.head != head and not doc.broken
        assert read_cue_by_id(page.project, first.id).end_ms == goal
        page.undo_stack.undo()
        flush()
        assert read_cue_by_id(page.project, first.id).end_ms == old and doc.head == head
        page.undo_stack.redo()
        flush()
        assert read_cue_by_id(page.project, first.id).end_ms == goal
        page.undo_stack.undo()
        flush()
        assert doc.head == head and page.undo_stack.index() == before
        save("pointer edit", pointer=dict(cue=first.id, old=old, snapped=goal, restored=doc.head))

    def test_fallback(doc):
        # A recoverable fault in this synthetic window only. No driver reset.
        t.set_tool_mode("razor")
        QTest.qWait(100)
        assert not t.native_active and not t.native_failure
        shot("razor-qt")
        t.set_tool_mode("selection")
        wait(lambda: t.native_active)
        check_native()
        shot("returned")
        identity = doc.head, t.selected_id, t.playhead_ms, page.undo_stack.index()
        t.canvas.detach()
        t.update()
        wait(lambda: bool(t.native_failure))
        assert not t.native_active and not t.surface.lease.hwnd and not t._transport_overlay.isHidden()
        assert (doc.head, t.selected_id, t.playhead_ms, page.undo_stack.index()) == identity
        shot("device-fallback")
        before = t.visible_duration_ms
        wheel(120, Qt.ControlModifier)
        flush()
        assert before != t.visible_duration_ms and not t.native_active
        save("controlled failure and fallback", fallback=t.native_failure)

    def edits(doc):
        for name, key, modifier in (
            ("Q", Qt.Key_Q, Qt.NoModifier),
            ("W", Qt.Key_W, Qt.NoModifier),
            ("split", Qt.Key_K, Qt.ControlModifier),
        ):
            if name not in args.operations:
                continue
            rows = []
            report["pending_samples"] = {"name": name, "rows": rows}
            for i in range(args.edits):
                # Select through the actual V1 pointer path. The 10 ms/pixel
                # grid avoids a rounded click on the wrong side of a cut.
                at = 2000
                t._publish_clip_selection(ClipSelection())
                page._seek(at / 1000)
                QTest.qWait(100)
                t.set_visible_window(0, (t._content_right() - t.TRACK_HEADER_WIDTH) * 10)
                t.setFocus()
                flush()
                point = QPoint(round(t._time_to_x(at)), round(t._video_track_rect("V1").center().y()))
                QTest.mouseClick(t, Qt.LeftButton, Qt.NoModifier, point)
                QTest.qWait(90)
                assert t.playhead_ms == at and t.clip_selection().video_ids == {"v0"}, (
                    t.playhead_ms,
                    t.clip_selection(),
                )
                before, head, revision = page.undo_stack.index(), doc.head, doc.client.revision
                check_native()
                painted = t.native_frames if native else paints["timeline"]
                stamps.clear()
                start = now()
                QTest.keyClick(t, key, modifier)
                dispatch = now()
                flush()
                ready = now()
                assert page.undo_stack.index() == before + 1 and doc.head != head and not doc.broken, (
                    name,
                    page.undo_stack.index(),
                    before,
                    doc.head,
                    page.save_state.text(),
                )
                assert (t.native_frames if native else paints["timeline"]) > painted, (name, "no paint")
                check_native()
                render = next((r[1] for r in reversed(stamps) if r[0] == ("gpu" if native else "timeline")), None)
                assert render is not None
                first = page.project.video_tracks[0].clips[0]
                linked = page.project.audio_tracks[0].clips[0]
                for source in (first, linked):
                    assert (source.timeline_in_ms, source.timeline_out_ms, source.source_in_ms) == (
                        0,
                        2000,
                        2000 if name == "Q" else 0,
                    ), (name, source)
                expect = 2000 if name == "split" else 4000
                assert page.project.video_tracks[0].clips[1].source_in_ms == expect
                record_head = doc.head
                cursor = type(page.undo_stack.command(before)).__name__
                print(name, i, cursor, "rendered ms", round((render - start) * 1000, 2), flush=True)
                if i == 0:
                    shot(name)
                t.setFocus()
                QTest.keyClick(t, Qt.Key_Z, Qt.ControlModifier)
                flush()
                assert page.undo_stack.index() == before and doc.head == head and not doc.broken
                if i == 0 and args.redo:
                    QTest.keyClick(t, Qt.Key_Y, Qt.ControlModifier)
                    flush()
                    assert doc.head == record_head and page.undo_stack.index() == before + 1
                    QTest.keyClick(t, Qt.Key_Z, Qt.ControlModifier)
                    flush()
                    assert doc.head == head and page.undo_stack.index() == before
                rows.append(
                    dict(
                        input_ms=(render - start) * 1000,
                        dispatch_ms=(dispatch - start) * 1000,
                        cycle_ms=(ready - start) * 1000,
                        revision=revision,
                        after_undo=doc.client.revision,
                        head=record_head,
                        cursor=cursor,
                        original=head,
                        restored=doc.head,
                    )
                )
                if (i + 1) % 5 == 0:
                    save(f"{name} {i + 1} undoable samples")
            del report["pending_samples"]
            record(name, rows, sum(r["input_ms"] for r in rows))
            save("checked " + name)

        if "edit" not in args.operations:
            return
        rows = []
        pos = n // 2
        report["pending_samples"] = {"name": "edit", "rows": rows}
        for i in range(args.edits):
            cue_id = f"c{pos}"
            index = model.index(model.row_for_cue_id(cue_id), 3)
            table.scrollTo(index, QAbstractItemView.PositionAtCenter)
            table.setFocus()
            QTest.qWait(50)
            point = table.visualRect(index).center()
            QTest.mouseClick(table.viewport(), Qt.LeftButton, pos=point)
            QTest.mouseDClick(table.viewport(), Qt.LeftButton, pos=point)
            wait(lambda: page._list_inline_editor.is_open)
            editor = page._list_inline_editor
            assert editor.cue_id == cue_id
            old = editor.fields["original"].toPlainText()
            new = f"更正后的第 {i + 1} 句"
            editor.fields["original"].setPlainText(new)
            flush()
            before, head = page.undo_stack.index(), doc.head
            count = paints["list"]
            stamps.clear()
            start = now()
            QTest.keyClick(editor.fields["original"], Qt.Key_Return)
            dispatch = now()
            flush()
            if paints["list"] == count:
                wait(lambda previous=count: paints["list"] > previous, 3)
            ready = now()
            render = next(r[1] for r in reversed(stamps) if r[0] == "list")
            assert not editor.is_open and doc.head != head and not doc.broken
            assert model.index(pos, 3).data(model.OriginalTextRole) == new
            assert read_cue_by_id(page.project, cue_id).text == new
            assert page.undo_stack.index() == before + 1
            edit = doc.head
            if not i:
                shot("edited")
            page.undo_stack.undo()
            flush()
            assert read_cue_by_id(page.project, cue_id).text == old and head == doc.head
            assert model.index(pos, 3).data(model.OriginalTextRole) == old and page.undo_stack.index() == before
            if not i:
                page.undo_stack.redo()
                flush()
                assert edit == doc.head and read_cue_by_id(page.project, cue_id).text == new
                page.undo_stack.undo()
                flush()
                assert head == doc.head
            rows.append(
                dict(
                    input_ms=(render - start) * 1000,
                    dispatch_ms=(dispatch - start) * 1000,
                    cycle_ms=(ready - start) * 1000,
                    original=head,
                    edited=edit,
                    restored=doc.head,
                )
            )
            if (i + 1) % 5 == 0:
                save(f"edit {i + 1} undoable samples")
        del report["pending_samples"]
        record("edit", rows, sum(r["input_ms"] for r in rows))
        save("checked edit")

    try:
        start = now()
        page.open_project(path)
        w.show()
        w.activateWindow()
        wait(
            lambda: (
                page.project is not None
                and model.rowCount() == n
                and (page._readiness is None or page._readiness.ready)
                and table.isEnabled()
            ),
            260,
        )
        page._set_cue_list_view("reading", remember=False)
        if not table.isVisible():
            page._toggle_cue_list()
        wait(
            lambda: (
                table.isVisible()
                and t.isVisible()
                and "list" in first_painted
                and ("gpu" if native else "timeline") in first_painted
            )
        )
        flush()
        opened = (now() - start) * 1000
        assert model.bilingual_cards and len(page.project.video_tracks) == len(page.project.audio_tracks) == 2
        assert t._duration_ms() == case["duration_ms"], (t._duration_ms(), case)
        doc = attached(page.project)
        assert doc and not doc.broken
        if args.bilingual:
            assert t.bilingual
        elif not t.bilingual:
            t.set_bilingual(True)
        QTest.qWait(350)
        rss("ready")
        save(
            "open",
            open_ms=opened,
            first_model_paint_ms={k: (v - start) * 1000 for k, v in first_painted.items()},
            shell_zoom_scope="Studio retains its fixed internal scale. Only the outer shell follows global zoom.",
            timeline=type(t).__name__,
            list_model=type(model).__name__,
            delegate=type(page.cue_reading_delegate).__name__,
            list_widgets=len(table.findChildren(QWidget)),
            dpr=w.devicePixelRatioF(),
            window=[w.width(), w.height()],
            canvas=[t.width(), t.height()],
            worker_pid=doc.client.proc.pid,
            widgets=len(w.findChildren(QWidget)),
            head=doc.head,
        )
        shot("open")
        check_native()
        if native:
            save("attached", adapter=t.surface.lease.adapter)
        if page.video.controller and page.video.controller.running:
            page.video.set_paused(True)
        t.setFocus()
        locate(34100, 31200, 6400)
        QTest.qWait(900)
        shot("detailed")
        wait(lambda: t.waveform_state in ("READY", "ERROR"), 30)
        save(
            "ready to measure",
            waveform=t.waveform_state,
            wave_caches=len(t.waveform_caches),
            wave_message=t.waveform_message,
        )
        assert t.waveform_caches and t.waveform_state == "READY", t.waveform_message
        for pos in (36000, case["duration_ms"] // 2, case["duration_ms"] - 36000):
            locate(pos, pos - 4000, 8000)
            check_native()
            tag = "head" if pos == 36000 else ("mid" if pos == case["duration_ms"] // 2 else "tail")
            shot(tag)
            if tag == "mid":
                stream(
                    "zoom",
                    args.frames,
                    lambda i: wheel(120 if (i // 4) % 2 == 0 else -120, Qt.ControlModifier),
                    lambda: t.visible_duration_ms,
                )
                t.set_visible_window(pos - 4000, 8000)
                QTest.qWait(80)
                stream(
                    "pan",
                    args.frames,
                    lambda i: wheel(120 if (i // 8) % 2 == 0 else -120, Qt.NoModifier),
                    lambda: t.visible_start_ms,
                )
                t.set_visible_window(pos - 4000, 8000)
                t.setFocus()
                QTest.qWait(90)
                x0 = t.TRACK_HEADER_WIDTH + 44
                end = t._content_right() - 35
                QTest.mousePress(t, Qt.LeftButton, Qt.NoModifier, QPoint(x0, 19))
                flush()
                expected_release = t._bounded_time_ms(t._x_to_time(end))
                try:
                    stream(
                        "drag",
                        args.frames,
                        lambda i, begin=x0, stop=end: move(
                            QPoint(begin + round((i + 1) * (stop - begin) / args.frames), 19)
                        ),
                        lambda: t.playhead_ms,
                        "cursor",
                    )
                finally:
                    QTest.mouseRelease(t, Qt.LeftButton, Qt.NoModifier, QPoint(end, 19))
                assert t.playhead_ms == expected_release, (t.playhead_ms, expected_release)
                assert page._timeline_scrub.samples[-1]["event"] == "precise"
                assert round(page._timeline_scrub.samples[-1]["target"] * 1000) == expected_release
                report["scrub"] = list(page._timeline_scrub.samples)
                shot("drag")
                save("stream")
        rss("after_stream")
        if args.full and args.bilingual:
            # Include the actual complete 100k overview in addition to the
            # working zoom. The first projection and settled paint are separate.
            start = now()
            t.fit_all_time()
            flush()
            fitted_ms = (now() - start) * 1000
            check_native()
            if native:
                assert t.canvas.counters()[0] == n + sum(case["tracks"]), t.canvas.counters()
            shot("overview")
            save("fitted overview", fitted_ms=fitted_ms)
            locate(34100, 30500, 8500)
            shot("after-overview")
        if args.appearance:
            appearance()
        if args.edits:
            edits(doc)
        if args.pointer:
            if args.full:
                # Beyond the first hour every subsecond label must remain
                # distinct. Keep this extra inspection outside timed samples.
                locate(10_800_440, 10_800_000, 1250)
                check_native()
                shot("hour-detail")
            pointer_edit(doc)
        if args.play:
            play_segments(doc)
        if native and args.fallback:
            test_fallback(doc)
        rss("end")
        open_log = home / "local/2ByteASR/logs/studio-open.log"
        stages = {}
        if open_log.is_file():
            for name, value in re.findall(
                r"event=STARTUP_OPERATION name=(\w+) [^\n]*?duration_ms=([\d.]+)",
                open_log.read_text("utf8", errors="replace"),
            ):
                stages[name] = float(value)
        assert not failures, failures[:1]
        assert doc.client.proc.pid == report["worker_pid"] and doc.head == report["head"]
        save(
            "complete",
            stages=stages,
            completed=True,
            final_head=doc.head,
            final_worker_pid=doc.client.proc.pid,
            native_frames=getattr(t, "native_frames", None),
            end=frame_stamp(),
        )
    except BaseException:
        save("failed", failure=traceback.format_exc(), snapshot=frame_stamp())
        raise
    finally:
        page.close_page()
        w.close()
        QTest.qWait(100)
        wait_for_closed_writers()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("label", type=str)
    parser.add_argument("--arm", choices=["A", "B", "timeline", "style"], required=True)
    parser.add_argument("--full", action="store_true", help="6 h, 100000 captions, two video and two audio tracks")
    parser.add_argument("--frames", type=int, default=48)
    parser.add_argument("--edits", type=int, default=5)
    parser.add_argument(
        "--operations", nargs="+", choices=["Q", "W", "split", "edit"], default=["Q", "W", "split", "edit"]
    )
    parser.add_argument("--redo", action="store_true")
    parser.add_argument("--appearance", action="store_true")
    parser.add_argument(
        "--bilingual",
        action="store_true",
        help="Persist bilingual display in the fixture and use production GUI-thread GC",
    )
    parser.add_argument("--play", action="store_true")
    parser.add_argument("--pointer", action="store_true")
    parser.add_argument("--fallback", action="store_true")
    parser.add_argument("--worker", type=Path, default=EVIDENCE / "rust/twobyte-document.exe")
    parser.add_argument("--scale", type=float, default=1.0)
    parser.add_argument("--timeout", type=int, default=560)
    parser.add_argument("--child", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if (
        TMP.name != "tmp"
        or not re.fullmatch("[A-Za-z0-9_-]+", args.label)
        or not (0 < args.timeout <= 600)
        or not args.worker.is_file()
        or not 1 <= args.frames <= 360
        or not 0 <= args.edits <= 40
    ):
        parser.error("invalid benchmark parameters or missing matching document worker")
    if args.child:
        measure(args)
        return 0
    return launch(args)


if __name__ == "__main__":
    raise SystemExit(main())
