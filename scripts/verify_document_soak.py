"""Windows, isolated Rust DocumentWindow and external mpv.

python -B scripts/verify_document_soak.py trial --smoke
python -B scripts/verify_document_soak.py nightly --minutes 30

Use a fresh run name each time. Full runs have three equal blocks with
the same edit sequence, selection, playback and reopen in each block.
"""
from __future__ import annotations

import argparse
import gc
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import threading
from time import perf_counter as clock, sleep
import traceback
import weakref

import psutil

from verify_rust_studio_latency import stats

REPO = Path(__file__).resolve().parents[1]
BASE = REPO.parents[1] / "tmp/rust4"
MPV = REPO.parents[1] / "tools/mpv/mpv.exe"
EXE = "twobyte-document.exe"
LIMITS = (50, 100, 500, 1000)


def distribution(values):
    values = list(values)
    if not values:
        return {"n": 0}
    return dict(stats(values), **{f"over_{n}ms": sum(v > n for v in values) for n in LIMITS})


def summary(rows):
    ops = [r for r in rows if r["event"] == "operation"]
    return dict(
        operations=distribution(r["elapsed_ms"] for r in ops),
        by_name={name: distribution(r["elapsed_ms"] for r in ops if r["name"] == name)
                 for name in sorted({r["name"] for r in ops})},
        gui_gaps_over_50=distribution(r["gap_ms"] for r in rows if r["event"] == "gap"),
        gc=distribution(r["pause_ms"] for r in rows if r["event"] == "gc"),
        saves={kind: distribution(r["duration_ms"] for r in rows
                                  if r["event"] == "saved" and r["kind"] == kind)
               for kind in ("auto", "manual", "save_as")})


def supervise(root, duration):
    """Only our child enters this kill-on-close Job, before spawning any workers."""
    import win32api
    import win32con
    import win32job as job

    root.mkdir(parents=True, exist_ok=False)
    if shutil.disk_usage(root).free < 4 * 1024**3:
        raise RuntimeError("Insufficient disk space")
    shutil.copyfile(BASE / "target/release" / EXE, root / EXE)
    env = os.environ.copy()
    for key, folder in (("LOCALAPPDATA", "local"), ("APPDATA", "roaming"), ("TEMP", "temp"),
                        ("TMP", "temp"), ("2BYTEASR_USER_DATA_ROOT", "data"), ("HOME", "home"),
                        ("USERPROFILE", "home"), ("XDG_CACHE_HOME", "cache")):
        env[key] = str(root / folder)
        (root / folder).mkdir(exist_ok=True)
    env.update(TWOBYTEASR_MPV=str(MPV.resolve(strict=True)), QT_QPA_PLATFORM="windows",
               OMP_NUM_THREADS="2", OPENBLAS_NUM_THREADS="1", RAYON_NUM_THREADS="2")
    handle = job.CreateJobObject(None, "")
    key = job.JobObjectExtendedLimitInformation
    limits = job.QueryInformationJobObject(handle, key)
    limits["BasicLimitInformation"]["LimitFlags"] |= job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    job.SetInformationJobObject(handle, key, limits)
    cmd = [sys.executable, "-B", "-X", "utf8", str(Path(__file__).resolve()), *sys.argv[1:], "--child"]
    events = root / "events.jsonl"
    budget = 85 if duration < 60 else duration + 120
    deadline = clock() + budget
    with (root / "process.log").open("wb") as log, subprocess.Popen(
            cmd, env=env, cwd=root, stdin=subprocess.PIPE, stdout=log, stderr=subprocess.STDOUT,
            creationflags=subprocess.CREATE_NO_WINDOW) as proc:
        try:
            access = win32con.PROCESS_SET_QUOTA | win32con.PROCESS_TERMINATE
            child = win32api.OpenProcess(access, False, proc.pid)
            try:
                job.AssignProcessToJobObject(handle, child)
            finally:
                child.Close()
            proc.stdin.write(b"start\n")
            proc.stdin.close()
            size, updated = -1, clock()
            while proc.poll() is None:
                if events.exists() and events.stat().st_size != size:
                    size, updated = events.stat().st_size, clock()
                if clock() > deadline or clock() - updated > 40:
                    raise TimeoutError("Budget expired or GUI heartbeat stopped")
                try:
                    proc.wait(timeout=1)
                except subprocess.TimeoutExpired:
                    pass
            # Windows can signal the process handle before accounting for its console host.
            for _ in range(40):
                accounting = job.QueryInformationJobObject(handle, job.JobObjectBasicAccountingInformation)
                if not accounting["ActiveProcesses"]:
                    break
                sleep(.05)
            if proc.returncode or accounting["ActiveProcesses"]:
                raise RuntimeError(f"child exit {proc.returncode}, job {accounting}, see {root}/process.log")
        finally:
            handle.Close()
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=4)
    rows = [json.loads(line) for line in events.read_text("utf8").splitlines()]
    result = dict(job=accounting, total=summary(rows),
                  blocks=[
                      summary([r for r in rows if r["block"] == b]) for b in (1, 2, 3)],
                  slowest=sorted((r for r in rows if r["event"] == "operation"),
                                 key=lambda r: -r["elapsed_ms"])[:20])
    (root / "summary.json").write_text(json.dumps(result, indent=2, default=str), "utf8")
    print("PASS", root, result["total"]["operations"], flush=True)


def external_sample(root, gui_pid):
    # psutil.open_files can hold the GIL on Windows. Use a separate process.
    # A Windows venv inserts a launcher between Python and the parent.
    gui = psutil.Process(os.getppid())
    if gui.pid != gui_pid:
        gui = gui.parent()
    assert gui.pid == gui_pid
    children = [p for p in gui.children() if p.name().lower() in {EXE, "mpv.exe"}]
    players = [p.pid for p in children if p.name().lower() == "mpv.exe"]
    procs = []
    for p in [gui, *children]:
        with p.oneshot():
            mem = p.memory_info()
            cpu = p.cpu_times()
            procs.append(dict(pid=p.pid, name=p.name(), rss=mem.rss, private=mem.private,
                              cpu_s=cpu.user + cpu.system, handles=p.num_handles(),
                              threads=p.num_threads(), open_files=len(p.open_files())))
    gpu = subprocess.run(["nvidia-smi", "--query-gpu=utilization.gpu,utilization.decoder,memory.used",
                          "--format=csv,noheader,nounits"], capture_output=True, timeout=5, check=True,
                         creationflags=subprocess.CREATE_NO_WINDOW, text=True)
    sizes = []
    for path in root.rglob("*"):
        try:
            if path.is_file():
                sizes.append((path.relative_to(root), path.stat().st_size))
        except FileNotFoundError:
            pass
    return dict(processes=procs, player_pids=players, player_count=len(players),
                gpu_device_util_decoder_pct_used_mib=gpu.stdout.strip().splitlines(),
                cache_bytes=sum(v for k, v in sizes if "cache" in str(k).lower()),
                profile_bytes=sum(v for k, v in sizes if k.parts[0] in {"data", "local", "roaming", "temp", "cache", "home"}),
                run_bytes=sum(v for _, v in sizes), disk_free=shutil.disk_usage(root).free)


def run(root, duration, stream):
    sys.path.insert(0, str(REPO))
    from PySide6.QtCore import Qt, QPoint, QEventLoop, QEvent, QSettings, QTimer, QThreadPool
    from PySide6.QtGui import QImage, QWheelEvent
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QLineEdit, QToolBar
    from verify_document_gui import fixture
    from rust_trace_studio import barcode, decode_frame

    QSettings.setDefaultFormat(QSettings.IniFormat)
    QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, str(root / "data"))
    from twobyteasr.studio.document_client import DocumentClient
    from twobyteasr.studio.document_window import DocumentWindow

    app = QApplication([])
    assert app.platformName() == "windows" and __debug__
    app.setQuitOnLastWindowClosed(False)
    worker = root / EXE
    source = root / "fixture.2byteproj"
    dest = root / "working.2byteproj"
    movie = root / "movie.mp4"
    origin = clock()
    block = minute = 0
    activity = None
    w = c = None
    errors, rows, gc_events = [], [], []
    ctrl = Qt.ControlModifier

    def record(event, **fields):
        item = dict(event=event, block=block, minute=minute, at_s=round(clock()-origin, 4), **fields)
        rows.append(item)
        stream.write(json.dumps(item, ensure_ascii=False) + "\n")

    record("setup", duration_s=duration, sha256=hashlib.sha256(worker.read_bytes()).hexdigest(),
           pid=os.getpid(), fixture="D", gui="DocumentWindow", tool_panels_available=False,
           operation_metric="dispatch + two Qt turns", gap_metric="10 ms GUI timer intervals above 50 ms")
    subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc2=s=320x180:r=25:d=100",
                    "-f", "lavfi", "-i", "anullsrc=d=100:r=48000", "-filter_threads", "1",
                    "-vf", barcode(), "-c:v", "libx264", "-threads", "2", "-preset", "ultrafast",
                    "-g", "25", "-c:a", "aac", str(movie)], timeout=25, check=True,
                   creationflags=subprocess.CREATE_NO_WINDOW)
    source.write_text(json.dumps(fixture(movie, 2500, 1000)), "utf8")
    initial = hashlib.sha256(source.read_bytes()).digest()
    last = heartbeat = clock()
    gc_start = {}
    rpc = {}

    def on_gc(phase, info):
        g = info["generation"]
        if phase == "start":
            gc_start[g] = clock()
        elif g in gc_start:
            gc_events.append(dict(**info, pause_ms=round((clock()-gc_start.pop(g))*1000, 3), op=activity))

    def beat():
        nonlocal last, heartbeat
        now = clock()
        gap, last = (now-last)*1000, now
        if gap > 50:
            record("gap", gap_ms=round(gap, 3), op=activity)
        if now-heartbeat >= 2:
            heartbeat = now
            record("heartbeat", position=w.position_ms if w else None, paused=w.paused if w else None)
        if not gc_events:
            return
        pending, gc_events[:] = gc_events[:], []
        for event in pending:
            record("gc", **event)

    def pump(ms):
        loop = QEventLoop()
        QTimer.singleShot(ms, loop.quit)
        loop.exec()
        if errors:
            raise RuntimeError(errors)

    def wait(test, timeout=6):
        end = clock()+timeout
        while not test():
            if clock() >= end:
                raise TimeoutError((activity, w.statusBar().currentMessage(), errors))
            pump(10)

    class Client(DocumentClient):
        def request(self, op, **fields):
            start = clock()
            try:
                return super().request(op, **fields)
            finally:
                rpc[op] = rpc.get(op, 0.) + (clock()-start)*1000

        def start_save(self, path=None):
            self.started = clock()
            self.kind = "save_as" if path else ("manual" if activity == "save" else "auto")
            super().start_save(path)

        def poll_save(self):
            result = super().poll_save()
            if result is not None:
                record("saved", kind=self.kind, duration_ms=round((clock()-self.started)*1000, 3),
                       revision=self.saved_revision, project_bytes=self.path.stat().st_size)
            return result

    def action(name, fn, change=False):
        nonlocal activity
        before = c.revision
        activity = name
        rpc.clear()
        start = clock()
        fn()
        dispatch = clock()
        app.processEvents()
        app.processEvents()
        end = clock()
        record("operation", name=name, revision=c.revision, elapsed_ms=round((end-start)*1000, 3),
               dispatch_ms=round((dispatch-start)*1000, 3), qt_ms=round((end-dispatch)*1000, 3),
               timeline_offset=w.timeline.offset, position=w.position_ms, selected=sorted(w.selected),
               rpc_ms={k: round(v, 3) for k, v in rpc.items()})
        activity = None
        assert c.revision == before+int(change), (name, w.statusBar().currentMessage(), errors)

    def key(name, k, mod=Qt.NoModifier, change=True):
        action(name, lambda: QTest.keyClick(w.timeline, k, mod), change)

    def check_frame(target):
        shot = root / "frame.png"
        start = clock()
        actual = None
        while clock()-start < 4:
            pump(40)
            try:
                w.player.controller.screenshot_to_file(shot, mode="video", fast=True)
                actual = decode_frame(QImage(str(shot)))
            except (RuntimeError, TimeoutError, OSError):
                continue
            if actual == target:
                break
        # Store only decoded numbers. An obscured desktop is not video-output evidence.
        player = w.player
        width = min(player.width(), round(player.height()*16/9))
        pos = player.mapToGlobal(QPoint((player.width()-width)//2, player.height()//2))
        screen = player.screen()
        pt = pos - screen.geometry().topLeft()
        line = screen.grabWindow(0, pt.x(), pt.y(), width, 2).toImage()
        record("mpv_frame", expected=target, actual=actual, desktop=decode_frame(line),
               wait_ms=round((clock()-start)*1000, 3))
        assert target == actual, (target, actual)

    def open_window(path):
        nonlocal c, w, activity
        activity = "open" if path == source else "reload"
        start = clock()
        c = Client(path, exe=worker)
        loaded = clock()
        w = DocumentWindow(c)
        w.player.error.connect(errors.append)
        w.show()
        wait(lambda: w.isVisible() and w.player.controller and w.player.controller.running, 15)
        check_frame(0)
        assert w.model.rowCount() == 2500 and c.info["counts"]["video"] == 1000
        record(activity, worker_pid=c.proc.pid, mpv_pid=w.player.controller._process.pid,
               worker_ms=(loaded-start)*1000, ready_frame_ms=(clock()-start)*1000,
               rss=psutil.Process().memory_info().rss, objects=len(gc.get_objects()))
        activity = None

    def close_window():
        nonlocal c, w, activity
        activity = "close"
        assert not w.saving and c.saved_revision == c.revision
        player, worker_proc = w.player.controller._process, c.proc
        refs = [weakref.ref(obj) for obj in (w, w.player, c)]
        start = clock()
        assert w.close() and w.closed
        w.deleteLater()
        w = c = None
        app.sendPostedEvents(None, QEvent.DeferredDelete)
        pump(150)
        gc.collect()
        wait(lambda: player.poll() is not None and worker_proc.poll() is not None)
        record("close", elapsed_ms=(clock()-start)*1000, player_exit=player.returncode,
               worker_exit=worker_proc.returncode, retained=[ref() is not None for ref in refs],
               rss=psutil.Process().memory_info().rss, objects=len(gc.get_objects()),
               remaining=[p.name() for p in psutil.Process().children(recursive=True)])
        assert worker_proc.returncode == 0 and not any(ref() is not None for ref in refs)
        assert not psutil.Process().children(recursive=True)
        activity = None

    def edit(n):
        assert not w.isMinimized() and w.windowHandle().isExposed()
        t = w.timeline
        bar = w.findChild(QToolBar)
        for expected in (False, True):
            action("toolbar", bar.toggleViewAction().trigger)
            assert bar.isVisible() == expected
        t.scroll.setValue(0)
        t.setFocus()
        y = t.rect_for(next(r for r in t.rows if r["kind"] == "video")).center().y()
        p, q = [QPoint(t.x_at(x), y) for x in (2000, 6000)]
        scale = t.scale
        for sign in (-1, 1):
            ev = QWheelEvent(p, t.mapToGlobal(p), QPoint(), QPoint(0, sign*120), Qt.NoButton,
                             ctrl, Qt.ScrollUpdate, False)
            action("zoom", lambda: app.sendEvent(t, ev))
            assert abs(t.scale - (scale if sign == 1 else scale/1.25)) < 1e-6
        t.scroll.setValue(0)

        def marquee():
            QTest.mousePress(t, Qt.LeftButton, Qt.NoModifier, p)
            QTest.mouseMove(t, q)
            QTest.mouseRelease(t, Qt.LeftButton, Qt.NoModifier, q)

        def geometry():
            return [c.request("range", kind=k, start=0, end=12000) for k in ("video", "audio", "cue")]

        for op, k, mod in (("batch_delete", Qt.Key_Delete, Qt.NoModifier), ("q", Qt.Key_Q, Qt.NoModifier),
                           ("w", Qt.Key_W, Qt.NoModifier), ("split", Qt.Key_K, ctrl)):
            if t.offset:
                record("unexpected_scroll", before=op, offset=t.offset, selected=sorted(w.selected),
                       revision=c.revision, position=w.position_ms)
                raise AssertionError(f"Unexpected timeline scroll to {t.offset} before {op}")
            if op == "batch_delete":
                action("marquee", marquee)
                assert w.selected == {"video:v0", "video:v1"}
            else:
                action("select", lambda: QTest.mouseClick(t, Qt.LeftButton, Qt.NoModifier, p))
                assert w.selected == {"video:v0"} and w.position_ms == 2000, (w.selected, w.position_ms, t.offset)
            before = geometry()
            key(op, k, mod)
            after = geometry()
            assert before != after
            if op == "batch_delete":
                assert not any(r["start"] < 8000 for r in after[0])
            for name, shortcut, state in (("undo", Qt.Key_Z, before), ("redo", Qt.Key_Y, after),
                                          ("undo", Qt.Key_Z, before)):
                key(name, shortcut, ctrl)
                assert geometry() == state
        idx = w.model.index(n, 2)
        w.table.scrollTo(idx)
        view = w.table.viewport()
        pt = w.table.visualRect(idx).center()
        action("cue_select", lambda: QTest.mouseClick(view, Qt.LeftButton, Qt.NoModifier, pt))
        assert w.selected == {idx.data(Qt.UserRole)}
        QTest.mouseDClick(view, Qt.LeftButton, Qt.NoModifier, pt)
        app.processEvents()
        editor = next(e for e in view.findChildren(QLineEdit) if e.isVisible())
        text = f"字幕 {minute} / {n}"
        editor.setText(text)
        action("text", lambda: QTest.keyClick(editor, Qt.Key_Return), True)
        assert idx.data() == text
        t.scroll.setValue(0)
        t.setFocus()
        action("seek", lambda: QTest.mouseClick(t, Qt.LeftButton, Qt.NoModifier, q))
        assert w.position_ms == 6000
        check_frame(150)
        return text

    def play_until(end, speed, monitor=False):
        action("speed", lambda: w.player.set_speed(speed))
        wait(lambda: abs(float(w.player.controller.get_property("speed", 0))-speed) < .01)
        start = clock()
        at = w.position_ms
        key("play", Qt.Key_Space, change=False)
        wait(lambda: not w.paused and w.position_ms > at)
        if monitor:
            probe = subprocess.Popen([sys.executable, "-B", str(Path(__file__).resolve()), "--sample", str(os.getpid())],
                                     stdout=subprocess.PIPE, creationflags=subprocess.CREATE_NO_WINDOW)
            sampled = clock()
        last_pos, last_time = w.position_ms, clock()
        while clock() < end:
            pump(100)
            if last_pos != w.position_ms:
                last_pos, last_time = w.position_ms, clock()
            if clock()-last_time > 3:
                raise TimeoutError(("playback stalled", w.position_ms, w.paused))
        key("pause", Qt.Key_Space, change=False)
        wait(lambda: w.paused)
        record("playback", start_ms=at, end_ms=w.position_ms, speed=speed, wall_s=clock()-start)
        assert w.position_ms > at
        if monitor:
            wait(lambda: probe.poll() is not None, 8)
            output, _ = probe.communicate(timeout=1)
            assert not probe.returncode
            return dict(json.loads(output), sample_start_s=sampled-origin)

    gc.callbacks.append(on_gc)
    timer = QTimer()
    timer.setTimerType(Qt.PreciseTimer)
    timer.timeout.connect(beat)
    timer.start(10)
    old_hook = sys.excepthook
    sys.excepthook = lambda *args: errors.append("".join(traceback.format_exception(*args)))
    try:
        open_window(source)
        action("save_as", lambda: w.save(dest))
        wait(lambda: not w.saving and c.path == dest)
        assert c.info["native"]
        w.screen().grabWindow(int(w.winId())).save(str(root / "window.png"))
        count = duration//60 if duration >= 60 else 3
        period = duration/count
        start = clock()
        for i in range(count):
            rows.clear()
            minute = i+1
            block, offset = divmod(i, count//3)
            block += 1
            end = start + period*minute
            n = (0, 1250, 2499)[(i if count == 3 else offset)%3]
            edit(n)
            result = play_until(end-period*.55, 2., monitor=True)
            wait(lambda: c.revision == c.saved_revision and not w.saving)
            assert c.kind == "auto"
            assert result["player_pids"] == [w.player.controller._process.pid]
            assert c.proc.pid in {p["pid"] for p in result["processes"]}
            assert result["disk_free"] > 4*1024**3 and result["run_bytes"] < 1024**3
            n = (n+3) % 2500
            text = edit(n)
            key("save", Qt.Key_S, ctrl, False)
            wait(lambda: c.revision == c.saved_revision and not w.saving)
            assert c.kind == "manual"
            play_until(end, 1.)
            record("resources", **result, rust=c.request("stats"), python_objects=len(gc.get_objects()),
                   gc_stats=gc.get_stats(), project_bytes=c.path.stat().st_size,
                   qt_tasks=QThreadPool.globalInstance().activeThreadCount(), saving=w.saving,
                   python_threads=threading.active_count(), cue_cache_pages=len(w.model.pages),
                   timeline_rows=len(w.timeline.rows), exposed=w.windowHandle().isExposed())
            if offset+1 == count//3:
                close_window()
                open_window(dest)
                assert w.model.index(n, 2).data() == text
                key("reload_undo", Qt.Key_Z, ctrl)
                assert w.model.index(n, 2).data() != text
                key("reload_redo", Qt.Key_Y, ctrl)
                assert w.model.index(n, 2).data() == text
                key("save", Qt.Key_S, ctrl, False)
                wait(lambda: c.revision == c.saved_revision and not w.saving)
            record("minute", **summary(rows))
            print(minute, rows[-1]["operations"], flush=True)
        close_window()
        assert hashlib.sha256(source.read_bytes()).digest() == initial and not errors
        record("completed", wall_s=clock()-start)
    finally:
        timer.stop()
        gc.callbacks.remove(on_gc)
        sys.excepthook = old_hook
        if w and not w.closed:
            w.player.close_player()
        if c:
            c.close()


def main():
    if len(sys.argv) == 3 and sys.argv[1] == "--sample":
        print(json.dumps(external_sample(Path.cwd(), int(sys.argv[2]))))
        return
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=str)
    parser.add_argument("--child", action="store_true", help=argparse.SUPPRESS)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--smoke", action="store_true")
    mode.add_argument("--minutes", type=int, choices=[30])
    args = parser.parse_args()
    if not __debug__ or not re.fullmatch("[A-Za-z0-9_-]{1,48}", args.run):
        parser.error("Use a simple run name and enable assertions")
    root = BASE / "soak-dev" / args.run
    duration = 27 if args.smoke else args.minutes*60
    if not args.child:
        supervise(root, duration)
    else:
        if sys.stdin.buffer.readline() != b"start\n" or Path.cwd() != root:
            raise RuntimeError("No supervisor")
        with (root / "events.jsonl").open("x", encoding="utf8", buffering=1) as stream:
            run(root, duration, stream)


if __name__ == "__main__":
    main()
