"""Headed Rust Document benchmark. One isolated fixture per fresh process.

Example: python scripts/verify_document_gui.py D output-dir --exe worker.exe
Timing ends after two Qt turns. Paint, input readiness and video readback
are separate observations. No user project or settings are required.
"""
import argparse
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path
from time import perf_counter as clock

CASES = {"A": (50, 3), "D": (2500, 1000), "E": (10000, 5000)}


def fixture(source, cues, clips):
    duration = 100000
    media = dict(path=str(source), duration_ms=duration, width=320, height=180)
    pool = [dict(asset_id="src", canonical_source=str(source), video_metadata=dict(
        width=320, height=180, fps=25, vfr=False))]
    seq = []
    audio = []
    for i in range(clips):
        start = i * 4000
        source_in = start % duration
        end = duration if clips == 3 and i == 2 else start + 4000
        props = dict(asset_id="src", source_in_ms=source_in, source_out_ms=source_in + end - start,
                     timeline_in_ms=start, timeline_out_ms=end)
        seq.append(dict(id=f"v{i}", **props))
        audio.append(dict(id=f"a{i}", linked_video_clip_id=f"v{i}", **props))
    base = 60000 if clips == 3 else 0
    step = (end - base) // cues
    return dict(schema_version=1, media=media, media_pool=pool, project_id="document-test",
                cues=[dict(id=f"c{i}", start_ms=base+i*step, end_ms=base+i*step+step//2,
                           text=f"Line {i}") for i in range(cues)],
                av_track_groups=[dict(id="av1", video_track_id="V1", audio_track_id="A1")],
                video_tracks=[dict(id="V1", clips=seq)], audio_tracks=[dict(id="A1", clips=audio)])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", choices=CASES)
    parser.add_argument("output", type=Path)
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--repeat", type=int, choices=range(1, 51), default=20)
    args = parser.parse_args()
    root = args.output.resolve()
    root.mkdir(parents=True, exist_ok=False)
    repo = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(repo))
    os.environ.setdefault("TWOBYTEASR_MPV", str(repo.parents[1]/"tools/mpv/mpv.exe"))
    os.environ.update(LOCALAPPDATA=str(root/"local"), APPDATA=str(root/"roaming"),
                      TEMP=str(root), TMP=str(root), **{"2BYTEASR_USER_DATA_ROOT": str(root/"data")})
    from PySide6.QtCore import Qt, QPoint, QEventLoop, QSettings, QTimer
    from PySide6.QtGui import QImage, QWheelEvent
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QLineEdit
    from rust_trace_studio import barcode, decode_frame
    from verify_rust_studio_latency import stats
    QSettings.setDefaultFormat(QSettings.IniFormat)
    QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, str(root))
    from twobyteasr.studio.document_client import DocumentClient
    from twobyteasr.studio import document_window

    movie = root/"movie.mp4"
    subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i",
                    "testsrc2=s=320x180:r=25:d=100", "-f", "lavfi", "-i", "anullsrc=d=100:r=48000",
                    "-vf", barcode(), "-c:v", "libx264", "-preset", "ultrafast", "-g", "25",
                    "-c:a", "aac", str(movie)], check=True, timeout=30, creationflags=subprocess.CREATE_NO_WINDOW)
    path = root/"fixture.2byteproj"
    cues, clips = CASES[args.case]
    path.write_text(json.dumps(fixture(movie, cues, clips)), encoding="utf-8")
    worker = args.exe.resolve(strict=True)
    rows = []
    current = None
    timeline = viewport = None

    class Table(document_window.CueTable):
        def paintEvent(self, event):
            super().paintEvent(event)
            if current is not None:
                current.setdefault("list_ms", ms())

    class Timeline(document_window.DocumentTimeline):
        def paintEvent(self, event):
            super().paintEvent(event)
            if current is not None:
                current.setdefault("timeline_ms", ms())

    document_window.CueTable = Table
    document_window.DocumentTimeline = Timeline

    class Client(DocumentClient):
        def _change(self, *args, **kwargs):
            result = super()._change(*args, **kwargs)
            if current is not None:
                current["commit_ms"] = ms()
            return result

    app = QApplication([])
    assert app.platformName() == "windows"
    app.setQuitOnLastWindowClosed(False)
    deadline = clock()+230
    errors = []

    def ms():
        return round((clock()-start)*1000, 3)

    def pump(delay):
        loop = QEventLoop()
        QTimer.singleShot(delay, loop.quit)
        loop.exec()

    def wait(test, seconds=6):
        limit = min(deadline, clock()+seconds)
        while not test():
            if clock() > limit:
                raise TimeoutError((w.statusBar().currentMessage(), w.source, w.player.controller, errors))
            pump(4)

    def frame(row, target):
        limit = clock()+2
        while True:
            player = w.player
            width = min(player.width(), round(player.height()*16/9))
            pos = player.mapToGlobal(QPoint((player.width()-width)//2, player.height()//2))
            origin = pos - player.screen().geometry().topLeft()
            actual = decode_frame(player.screen().grabWindow(0, origin.x(), origin.y(), width, 2).toImage())
            method = "desktop"
            if actual is None:
                shot = root/"preview.png"
                try:
                    w.player.controller.screenshot_to_file(shot, mode="video", fast=True)
                    actual = decode_frame(QImage(str(shot)))
                    method = "mpv-video"
                except (OSError, RuntimeError, TimeoutError) as exc:
                    row["readback_error"] = str(exc)
            row.update(expected_frame=target, observed_frame=actual, readback=method)
            if actual == target:
                row["correct_frame_ms"] = ms()
                return
            if clock() > limit:
                row["frame_timeout"] = True
                return
            pump(8)

    def measure(name, action, change=False):
        nonlocal current, start
        if clock() > deadline:
            raise TimeoutError("window benchmark budget")
        if w.isMinimized() or not w.windowHandle().isExposed():
            raise RuntimeError(f"Window lost exposure at {name}, minimized={w.isMinimized()}")
        before = c.revision
        row = current = dict(name=name, revision=before)
        rows.append(row)
        start = clock()
        action()
        row["dispatch"] = ms()
        QTimer.singleShot(0, lambda: row.update(ready_ms=ms()))
        app.processEvents()
        row["first_turn"] = ms()
        app.processEvents()
        row["elapsed"] = ms()
        current = None
        assert c.revision == before+int(change), (row, w.statusBar().currentMessage())
        if name not in ("play", "pause", "save") and "timeline_ms" not in row:
            raise RuntimeError(f"No timeline paint for {row}, minimized={w.isMinimized()}, "
                               f"exposed={w.windowHandle().isExposed()}")
        return row

    def click(at):
        return lambda: QTest.mouseClick(timeline, Qt.LeftButton, Qt.NoModifier, at)

    def key(k, mod=Qt.NoModifier):
        return lambda: QTest.keyClick(timeline, k, mod)

    def marquee():
        QTest.mousePress(timeline, Qt.LeftButton, Qt.NoModifier, p1)
        QTest.mouseMove(timeline, p2)
        QTest.mouseRelease(timeline, Qt.LeftButton, Qt.NoModifier, p2)

    def wheel(mod, direction):
        event = QWheelEvent(p1, timeline.mapToGlobal(p1), QPoint(), QPoint(0, direction*120),
                            Qt.NoButton, mod, Qt.ScrollUpdate, False)
        app.sendEvent(timeline, event)

    def geometry():
        return [c.request("range", kind=k, start=0, end=10000) for k in ("video", "audio", "cue")]

    def open_window(file, label):
        nonlocal c, w, start, timeline, viewport, current
        row = current = dict(name=label)
        rows.append(row)
        start = clock()
        c = Client(file, exe=worker)
        row["worker_ms"] = ms()
        w = document_window.DocumentWindow(c)
        timeline, viewport = w.timeline, w.table.viewport()
        w.player.error.connect(errors.append)
        w.setWindowFlag(Qt.WindowStaysOnTopHint, True)
        w.show()
        wait(lambda: "timeline_ms" in row and "list_ms" in row)
        row["shown_ms"] = ms()
        current = None
        wait(lambda: w.player.controller and w.player.controller.running, 16)
        frame(row, 0)
        row["controller"] = type(w.player.controller).__name__
        assert w.model.rowCount() == cues and c.info["counts"]["video"] == clips
        print(row, flush=True)

    c = w = None
    start = clock()
    ctrl = Qt.ControlModifier
    try:
        open_window(path, "open")
        for n in range(args.repeat):
            y = timeline.rect_for(next(r for r in timeline.rows if r["kind"] == "video")).center().y()
            p1, p2 = [QPoint(timeline.x_at(t), y) for t in (2000, 6000)]
            for op, mod in (("scroll", Qt.NoModifier), ("zoom", ctrl)):
                for direction in (-1, 1):
                    measure(op, lambda: wheel(mod, direction))
            timeline.scroll.setValue(0)
            app.processEvents()
            measure("marquee", marquee)
            assert {"video:v0", "video:v1"} <= w.selected
            for op, shortcut in (("split", key(Qt.Key_K, ctrl)), ("delete", key(Qt.Key_Delete)),
                                 ("ripple", key(Qt.Key_Delete, Qt.ShiftModifier)),
                                 ("q", key(Qt.Key_Q)), ("w", key(Qt.Key_W))):
                second = op in ("delete", "ripple")
                measure("select", click(p2 if second else p1))
                assert w.selected == {"video:v1" if second else "video:v0"}
                before = geometry()
                measure(op, shortcut, True)
                after = geometry()
                assert before != after
                for name, k, state in (("undo", Qt.Key_Z, before), ("redo", Qt.Key_Y, after),
                                       ("undo", Qt.Key_Z, before)):
                    measure(name, key(k, ctrl), True)
                    assert geometry() == state
            index = w.model.index(n % 5, 2)
            point = w.table.visualRect(index).center()
            measure("cue_select", lambda: QTest.mouseClick(viewport, Qt.LeftButton, Qt.NoModifier, point))
            assert w.selected == {index.data(Qt.UserRole)}
            QTest.mouseDClick(viewport, Qt.LeftButton, Qt.NoModifier, point)
            app.processEvents()
            editor = next(e for e in viewport.findChildren(QLineEdit) if e.isVisible())
            text = f"字幕 {n}"
            editor.setText(text)
            measure("text", lambda: QTest.keyClick(editor, Qt.Key_Return), True)
            assert index.data() == text
            style = f"test{n}"
            measure("style_commit", lambda: w.commit("style", id=index.data(Qt.UserRole), style_id=style), True)
            assert c.request("get", id=index.data(Qt.UserRole))["style_id"] == style
            timeline.scroll.setValue(0)
            for pt, target in ((p2, 6000), (p1, 2000)):
                row = measure("seek", click(pt))
                assert w.position_ms == target
                frame(row, target//40)
            if n == 0:
                w.screen().grabWindow(int(w.winId())).save(str(root/"window.png"))
            print(n, c.revision, row, flush=True)
        for op, paused in (("play", False), ("pause", True)):
            row = measure(op, key(Qt.Key_Space))
            wait(lambda: w.paused == paused)
            row["state_ms"] = ms()
            if not paused:
                at = w.position_ms
                wait(lambda: w.position_ms > at)
                row["advance_ms"] = ms()
        dest = root/"saved.2byteproj"
        row = measure("save", lambda: w.save(dest))
        wait(lambda: not w.saving, 20)
        assert c.saved_revision == c.revision
        row["saved_ms"] = ms()
        row = measure("autosave", lambda: w.commit("text", id="cue:c0", text="自动保存"), True)
        wait(lambda: c.saved_revision == c.revision, 12)
        row["saved_ms"] = ms()
        assert w.close()
        open_window(dest, "reload")
        assert w.model.index(0, 2).data() == "自动保存"
        measure("reload_undo", key(Qt.Key_Z, ctrl), True)
        assert w.model.index(0, 2).data() != "自动保存"
        measure("reload_redo", key(Qt.Key_Y, ctrl), True)
        assert w.model.index(0, 2).data() == "自动保存"
        assert w.save()
        wait(lambda: not w.saving)
        assert c.saved_revision == c.revision and w.close()
    finally:
        if w and not w.closed:
            w.player.close_player()
        if c:
            c.close()
        summary = {}
        for name in sorted({r["name"] for r in rows}):
            group = [r for r in rows if r["name"] == name]
            summary[name] = {}
            for k in sorted(set().union(*group)):
                if k.endswith("_ms") or k in ("elapsed", "dispatch"):
                    values = [r[k] for r in group if k in r]
                    summary[name][k] = (stats(values) if len(values) >= 20 else
                                        dict(n=len(values), maximum=max(values)))
        data = dict(cues=cues, clips=clips, sha256=hashlib.sha256(worker.read_bytes()).hexdigest(),
                    summary=summary, errors=errors, rows=rows)
        (root/"metrics.json").write_text(json.dumps(data, indent=2), encoding="utf-8")
    assert not errors and not any(r.get("frame_timeout") for r in rows)
    print("PASS")


if __name__ == "__main__":
    main()
