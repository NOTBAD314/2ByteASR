"""Windows diagnostic only. Run in a disposable process with COPY.2byteproj NEW_TMP_DIR.

Replay benchmark_recording_quality's edit loop with nested GUI spans. Nothing
in production imports this module. Never treat instrumented runs as speed tests.
"""
import argparse
from collections import Counter
from contextlib import contextmanager
import faulthandler
import gc
import json
import multiprocessing
import os
from pathlib import Path
import shutil
import sys
import threading
import time

from trace_studio_phase4 import Trace, clock


def ms(ns):
    return round(ns / 1e6, 6)


def _cycles(pipe, pid, tid):
    """Read only our parent and its GUI thread, independently of Python's GIL."""
    import ctypes as c
    from ctypes import wintypes as w

    kernel = c.WinDLL("kernel32", use_last_error=True)
    kernel.OpenThread.restype = kernel.OpenProcess.restype = w.HANDLE
    kernel.CloseHandle.argtypes = [w.HANDLE]
    for fn in (kernel.QueryThreadCycleTime, kernel.QueryProcessCycleTime):
        fn.argtypes = [w.HANDLE, c.POINTER(c.c_uint64)]
    # THREAD_QUERY_LIMITED_INFORMATION and PROCESS_QUERY_LIMITED_INFORMATION.
    thread = kernel.OpenThread(0x0800, False, tid)
    process = kernel.OpenProcess(0x1000, False, pid)
    cycles = []
    gui, proc = c.c_uint64(), c.c_uint64()
    timer = c.WinDLL("winmm")
    precise = timer.timeBeginPeriod(1) == 0
    try:
        if not thread or not process:
            raise c.WinError(c.get_last_error())
        deadline = time.monotonic()+45
        while time.monotonic() < deadline:
            if not kernel.QueryThreadCycleTime(thread, c.byref(gui)):
                raise c.WinError(c.get_last_error())
            if not kernel.QueryProcessCycleTime(process, c.byref(proc)):
                raise c.WinError(c.get_last_error())
            cycles.append((clock(), gui.value, proc.value))
            if pipe.poll(.002):
                pipe.recv()
                break
        pipe.send(cycles)
    except EOFError:
        return  # the parent exited; its fault log owns the original failure
    except OSError as exc:
        if not isinstance(exc, BrokenPipeError):
            pipe.send(str(exc))
    finally:
        if precise:
            timer.timeEndPeriod(1)
        if thread:
            kernel.CloseHandle(thread)
        if process:
            kernel.CloseHandle(process)
        pipe.close()


def _finish_cycles(pipe, monitor, result):
    try:
        if not pipe.poll():
            pipe.send("stop")
        if not pipe.poll(2):
            result["cycle_error"] = "no response"
            return
        data = pipe.recv()
        if isinstance(data, str):
            result["cycle_error"] = data
            return
        from bisect import bisect_left
        result["cycles"] = "sample_end_ms,interval_ms,gui_cycles,process_cycles; may bracket action"
        stamps = [p[0] for p in data]
        for row in result["operations"]:
            start = row["qpc_ns"]
            lo = max(1, bisect_left(stamps, start))
            hi = min(len(data), bisect_left(stamps, start + row["wall_ms"]*1e6)+1)
            row["cycles"] = [[ms(stamps[i]-start), ms(stamps[i]-stamps[i-1]),
                              data[i][1]-data[i-1][1], data[i][2]-data[i-1][2]]
                             for i in range(lo, hi)]
    except (EOFError, OSError) as exc:
        result["cycle_error"] = str(exc)
    finally:
        pipe.close()
        monitor.join(1)
        if monitor.is_alive():
            monitor.terminate()
            monitor.join(1)


class EventTrace(Trace):
    """One row per action. Span entry and exit switch the exclusive owner."""

    def start(self, key, seq):
        self.group = "driver"
        self.depth = 0
        self.events = []
        self.samples = []
        self.exclusive = Counter()
        self.cpu = time.thread_time_ns()
        self.process = time.process_time_ns()
        self.begin = self.at = clock()
        self.row = dict(id=seq, action=key, qpc_ns=self.begin, calls=Counter(), signals=Counter(),
                        first_ms={}, spans=[], qt_counts=Counter(), marks=[])

    def tick(self, group):
        now = clock()
        self.exclusive[self.group] += now - self.at
        self.at = now
        self.group = group

    def mark(self, name, *data):
        if self.row is not None and threading.get_ident() == self.main:
            self.row["marks"].append([ms(clock()-self.begin), name, *data])

    @contextmanager
    def part(self, group, name):
        if self.row is None or threading.get_ident() != self.main:
            yield
            return
        old = self.group
        self.tick(group)
        start = self.at
        cpu = time.thread_time_ns()
        self.row["calls"][name] += 1
        self.row["first_ms"].setdefault(name, ms(start-self.begin))
        depth = self.depth
        self.depth += 1
        try:
            yield
        finally:
            self.tick(old)
            self.depth -= 1
            self.row["spans"].append([ms(start-self.begin), ms(self.at-self.begin), depth,
                                      group, name, ms(time.thread_time_ns()-cpu)])

    def finish(self):
        self.tick(None)
        row, self.row = self.row, None
        row.update(wall_ms=ms(self.at-self.begin), gui_cpu_ms=ms(time.thread_time_ns()-self.cpu),
                   process_cpu_ms=ms(time.process_time_ns()-self.process),
                   exclusive_ms={k: ms(v) for k, v in self.exclusive.most_common()},
                   samples=self.samples)
        assert self.depth == 0 and sum(self.exclusive.values()) == self.at-self.begin
        row["spans"].sort()
        # A filter sees delivery starts only. Gaps between them are clues, not
        # handler durations. Keep long gaps plus all timer and queued entries.
        row["events"] = []
        for i, (stamp, kind, owner, group) in enumerate(self.events):
            end = self.events[i+1][0] if i+1 < len(self.events) else self.at
            if end-stamp >= 500_000 or kind in ("Timer", "MetaCall", "UpdateRequest"):
                row["events"].append([ms(stamp-self.begin), kind, owner, group, ms(end-stamp)])
        return row

    def sample(self, stop):
        # Concurrent read-only Python stack sampling. GIL availability biases
        # this evidence. Never add sample counts to the exclusive wall budget.
        while not stop.wait(.003):
            row = self.row
            if row is None:
                continue
            stamp = clock()
            frame = sys._current_frames().get(self.main)
            stack = []
            while frame and len(stack) < 7:
                code = frame.f_code
                stack.append(f"{os.path.basename(code.co_filename)}:{frame.f_lineno}:{code.co_name}")
                frame = frame.f_back
            del frame
            if row is self.row:
                self.samples.append([ms(stamp-self.begin), self.group, stack])


def main(args):
    faulthandler.enable()
    out = args.output.resolve()
    if "tmp" not in out.parts:
        raise ValueError("use a new folder under tmp")
    out.mkdir(parents=True, exist_ok=False)
    os.environ.update(TWOBYTEASR_TEST_ROOT=str(out), LOCALAPPDATA=str(out),
                      **{"2BYTEASR_USER_DATA_ROOT": str(out)})
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    path = out / "case.2byteproj"
    shutil.copyfile(args.project, path)
    for f in args.project.parent.glob("recognition_evidence.*.json.gz"):
        shutil.copyfile(f, out / f.name)

    from PySide6.QtCore import QEvent, QTimer, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    from twobyteasr.app.ui import apply_application_theme
    from twobyteasr.design import app_events
    from twobyteasr.diagnostics.editor_diagnostics import install_gui
    from twobyteasr.glossary.adaptive_memory import path_for_memory
    from twobyteasr.glossary.adaptive_service import engine
    from twobyteasr.playback.playback_gc_budget import install_gui_thread_collector
    from twobyteasr.projects.document_read import read_cues, read_cue_by_id
    from twobyteasr.projects.project_read_cache import stats
    from twobyteasr.projects.studio_save import capture_manual_save
    from twobyteasr.studio.cue_list_inline_edit import InlineListField, CueListInlineEditor
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    from twobyteasr.studio.studio_workspace import ResponsiveCueTableView
    from twobyteasr.studio.studio_timeline import WaveformTimeline
    from twobyteasr.studio.studio_timing_preview import CueTimingPreview

    trace = EventTrace()
    app = QApplication([])
    assert app.platformName() == "windows"
    install_gui(app)
    collector = install_gui_thread_collector(app)
    apply_application_theme(app)
    if not path_for_memory().resolve().is_relative_to(out):
        raise ValueError("memory data root is not isolated")
    service = engine()
    service.submit("configure", dict(mode="observe", learn=True)).result(timeout=3)

    class Studio(SubtitleStudioPage):
        def event(self, event):
            if trace.row is not None and event.type() in (QEvent.UpdateRequest, QEvent.LayoutRequest):
                with trace.part("backing" if event.type() == QEvent.UpdateRequest else "layout",
                                event.type().name):
                    return super().event(event)
            return super().event(event)

    for cls, name, group in (
        (ResponsiveCueTableView, "paintEvent", "table_paint"),
        (WaveformTimeline, "paintEvent", "timeline_paint"),
        (InlineListField, "paintEvent", "field_paint"),
        (InlineListField, "keyPressEvent", "field_key"),
        (CueListInlineEditor, "commit", "field_submit"),
        (CueTimingPreview, "_warm", "preview_warm"),
        (CueTimingPreview, "_warm_next", "preview_warm"),
    ):
        trace.hook(cls, name, group)
    page = Studio()
    page.resize(1450, 900)
    page.show()
    QTest.qWait(120)
    result = dict(operations=[], closed=False,
                  spans="start_ms,end_ms,depth,group,call,inclusive_gui_cpu_ms",
                  events="start_ms,type,receiver,group,gap_to_next_observed_event_ms",
                  samples="at_ms,group,GUI Python stack leaf first",
                  note="Only exclusive_ms is additive. Windows CPU is quantized. "
                       "Paint return does not attest DWM presentation. QTest injects Qt input.")

    def wait(check, timeout):
        deadline = time.monotonic()+timeout
        while not check():
            if time.monotonic() > deadline:
                raise TimeoutError("Studio did not settle")
            app.processEvents()
            time.sleep(.004)

    def save():
        (out/"events.json").write_text(json.dumps(result, ensure_ascii=False), encoding="utf8")

    def collect(phase, info):
        trace.mark("gc."+phase, info["generation"])

    def event_seen(obj, event):
        row = trace.row
        if row is None or threading.get_ident() != trace.main:
            return False
        kind = event.type().name
        label = names.get(id(obj), type(obj).__name__)
        trace.events.append((clock(), kind, label, trace.group))
        row["qt_counts"][kind] += 1
        if kind == "Paint" and obj in trace.regions:
            trace.mark("paint."+label)
            painted.add(id(obj))
        if obj is page and kind in ("LayoutRequest", "UpdateRequest"):
            trace.mark("filter."+kind)
        if kind in ("KeyPress", "MouseButtonDblClick", "MouseButtonPress", "KeyRelease"):
            trace.mark(kind, label, event.timestamp())
        return False

    def drive(action, fn, target=None):
        painted.clear()
        trace.start(action, len(result["operations"])+1)
        with trace.part("input", action):
            fn()
        row = trace.row
        # A queue marker identifies the next dispatch independently of the
        # old benchmark's two drains. Never block the benchmark on this marker.
        def marker():
            if row is trace.row:
                trace.mark("queue_marker")
        QTimer.singleShot(0, marker)
        with trace.part("dispatch", "processEvents.1"):
            app.processEvents()
        if target is not None:
            until = time.monotonic()+.7
            while id(target) not in painted:
                if time.monotonic() > until:
                    raise TimeoutError(action+" paint")
                with trace.part("dispatch", "processEvents.poll"):
                    app.processEvents()
                with trace.part("sleep", "driver.sleep4"):
                    time.sleep(.004)
        with trace.part("dispatch", "processEvents.2"):
            app.processEvents()
        item = trace.finish()
        result["operations"].append(item)
        if action == "edit":
            print(item["id"], item["wall_ms"], list(item["exclusive_ms"].items())[:6], flush=True)

    stop = threading.Event()
    sampler = threading.Thread(target=trace.sample, args=(stop,), daemon=True)
    probe = QTimer(page)
    ctx = multiprocessing.get_context("spawn")
    pipe, child = ctx.Pipe()
    monitor = ctx.Process(target=_cycles, args=(child, os.getpid(), threading.get_native_id()), daemon=True)
    monitor.start()
    child.close()
    try:
        ready = []
        start = clock()
        page.open_project(path, on_ready=lambda: ready.append(True))
        wait(lambda: ready and page.cue_model.rowCount(), 18)
        result.update(open_ms=ms(clock()-start), reader=stats().get("last_large_read"),
                      memory_mode=service.config["mode"])
        QTest.qWait(450)
        project = page.project
        rows = read_cues(project)
        result["cues"] = len(rows)
        targets = [(r.id, r.text) for r in rows[len(rows)//3:len(rows)//3+args.samples]]
        page.select_cue(targets[0][0])
        QTest.qWait(250)
        trace.observe(page)
        for name in ("_caption_window_ready", "_present_caption_scene", "_sync_canvas_selection"):
            trace.hook(page, name, "preview")
        table = page.cue_table.viewport()
        trace.regions[page] = "page"
        trace.regions[table] = "viewport"
        names = {id(obj): label for obj, label in trace.regions.items()}
        for obj in (page, page.timeline, page.video):
            names.update({id(v): k for k, v in vars(obj).items() if isinstance(v, QTimer)})
        painted = set()
        app_events.listen(probe, (QEvent.Paint, QEvent.UpdateRequest, QEvent.LayoutRequest,
                                  QEvent.Timer, QEvent.MetaCall, QEvent.StyleChange,
                                  QEvent.KeyPress, QEvent.KeyRelease, QEvent.MouseButtonDblClick,
                                  QEvent.MouseButtonPress, QEvent.Resize), event_seen)
        app.eventDispatcher().awake.connect(lambda: trace.mark("awake"))
        app.eventDispatcher().aboutToBlock.connect(lambda: trace.mark("aboutToBlock"))
        for signal in ("dataChanged", "modelReset", "rowsRemoved", "rowsInserted"):
            getattr(page.cue_model, signal).connect(lambda *_, s=signal: trace.mark(s))
        gc.callbacks.append(collect)
        sampler.start()
        stack = page.undo_stack
        for i, (key, text) in enumerate(targets):
            if i:
                drive("select", lambda: page.select_cue(key), table)
            assert page.selected_cue_id == key
            drive("edit", lambda: page.cue_controller.set_text(key, text+"改"), table)
            assert read_cue_by_id(project, key).text == text+"改"
            drive("undo", stack.undo, table)
            assert read_cue_by_id(project, key).text == text
            drive("redo", stack.redo, table)
            assert read_cue_by_id(project, key).text == text+"改"
            drive("zoom", lambda: page._zoom_timeline(1.25 if i%2 else .8), page.timeline)
            drive("scroll", lambda: page.timeline.set_visible_window(
                page.timeline.visible_start_ms+250, page.timeline.visible_duration_ms), page.timeline)
            capture_manual_save(page, project, i)
            QTest.qWait(25)
        save()
        index = page.cue_model.index(page.cue_model.row_for_cue_id(key), 3)
        page.cue_table.scrollTo(index)
        app.processEvents()
        point = page.cue_table.visualRect(index).center()
        QTest.mouseClick(table, Qt.LeftButton, pos=point)
        drive("double_click", lambda: QTest.mouseDClick(table, Qt.LeftButton, pos=point))
        editor = page._list_inline_editor
        assert editor.is_open and editor.cue_id == key
        field = editor.fields["original"]
        assert field.isVisible()
        trace.regions[field.viewport()] = "field"
        names[id(field.viewport())] = "field"
        QTest.keyClick(field, Qt.Key_End, Qt.ControlModifier)
        app.processEvents()
        before = read_cue_by_id(project, key).text
        drive("typing", lambda: QTest.keyClick(field, Qt.Key_X), field.viewport())
        assert field.toPlainText().endswith("x") and read_cue_by_id(project, key).text == before
        drive("enter", lambda: QTest.keyClick(field, Qt.Key_Return), table)
        assert not editor.is_open and read_cue_by_id(project, key).text == before+"x"
        result["inline_verified"] = True
    finally:
        trace.row = None
        stop.set()
        if sampler.is_alive():
            sampler.join(1)
        if collect in gc.callbacks:
            gc.callbacks.remove(collect)
        app_events.unlisten(probe)
        _finish_cycles(pipe, monitor, result)
        save()
        start = clock()
        page.begin_close_page()
        worker = getattr(page, "_close_thread", None)
        if worker:
            def closed():
                if not worker.is_alive():
                    return True
                elapsed = ms(clock()-start)
                if elapsed > 1000*(1+len(result.get("cleanup_samples", []))):
                    frame = sys._current_frames().get(worker.ident)
                    stack = []
                    while frame:
                        code = frame.f_code
                        stack.append(f"{os.path.basename(code.co_filename)}:{frame.f_lineno}:{code.co_name}")
                        frame = frame.f_back
                    result.setdefault("cleanup_samples", []).append([elapsed, stack])
                return False
            try:
                wait(closed, 18)
            finally:
                result["close_ms"] = ms(clock()-start)
                result["close_profile"] = dict(page.last_close_profile)
                save()
        collector.stop()
        page.hide()
        app.processEvents()
        result["closed"] = True
        save()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--samples", type=int, default=6, choices=range(1, 22))
    main(parser.parse_args())
