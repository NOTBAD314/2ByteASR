"""Real Windows full Studio interaction checks. Run with scripts/unified_sandbox.py."""
import json
import os
from pathlib import Path
import sys
import threading
import time
import traceback

import win32api
import win32job
from unified_sandbox import ROOT
from verify_document_matched import fixture, decode, sha

home = Path(os.environ["TWOBYTE_UNIFIED_HOME"])
assert (home / f"roots-{os.getpid()}.json").is_file()
job = win32job.CreateJobObject(None, "")
info = win32job.JobObjectExtendedLimitInformation
limits = win32job.QueryInformationJobObject(job, info)
limits["BasicLimitInformation"]["LimitFlags"] |= win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
win32job.SetInformationJobObject(job, info, limits)
win32job.AssignProcessToJobObject(job, win32api.GetCurrentProcess())
timeout = threading.Timer(120, lambda: os._exit(124))
timeout.daemon = True
timeout.start()
os.environ.update(TWOBYTE_UNIFIED_STUDIO="1", TWOBYTEASR_SKIP_FIRST_RUN_WIZARD="1",
                  TWOBYTEASR_MPV=str(ROOT / "tools/mpv/mpv.exe"), TUBAI_JOURNAL_MODE="native")
from twobyteasr.app.settings_profile import configure_gui_settings_profile
assert configure_gui_settings_profile()
from PySide6.QtWidgets import QApplication, QMainWindow
from PySide6.QtCore import QEventLoop, QTimer, Qt, QPoint
from PySide6.QtTest import QTest
from PySide6.QtGui import QInputMethodEvent
from twobyteasr.studio.studio_ui import SubtitleStudioPage
from twobyteasr.projects.unified_document import attached
from twobyteasr.timeline.studio_selection import ClipSelection
from twobyteasr.playback.playback_gc_budget import install_gui_thread_collector

out = ROOT / "tmp/rust8/b" / home.name
out.mkdir(parents=True)
movie = ROOT / "tmp/rust7/matched-barcode-v1/movie.mp4"
assert sha(movie) == movie.with_name("sha256").read_text(encoding="ascii")
project = home / "live.2byteproj"
data = fixture(movie, 50, 3)
for i, cue in enumerate(data["cues"][:4]):
    cue.update(start_ms=i*1000, end_ms=i*1000+950)
project.write_text(json.dumps(data), encoding="utf8")
app = QApplication([])
assert app.platformName() == "windows"
install_gui_thread_collector(app)
window = QMainWindow()
page = SubtitleStudioPage()
window.setCentralWidget(page)
t = page.timeline
player = page.video
clock = time.perf_counter
errors = []


def pump(ms):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def wait(test, seconds=4):
    end = clock()+seconds
    while not test():
        if clock() >= end:
            raise TimeoutError(test)
        pump(10)


def log(name, **kw):
    rec = dict(name=name, **kw)
    with (out / "events.jsonl").open("a", encoding="utf8") as f:
        f.write(json.dumps(rec, ensure_ascii=False, default=str)+"\n")
    print(rec, flush=True)


def check(ok, label):
    if not ok:
        errors.append(label)
        log("mismatch", detail=label)


def lanes():
    return [[(c.timeline_in_ms, c.timeline_out_ms, c.source_in_ms)
             for c in lane.clips] for lane in (page.project.video_tracks[0], page.project.audio_tracks[0])]


def prepare():
    t._publish_clip_selection(ClipSelection())
    page.cue_controller.cancel_selection()
    t.set_tool_mode("selection")
    t.set_visible_window(0, (t._content_right()-t.TRACK_HEADER_WIDTH)*10)
    page._seek(2.0)
    t.setFocus()
    pump(170)
    assert not page.selected_cue_id and not t.clip_selection().count and t.playhead_ms == 2000, (
        page.selected_cue_id, t.clip_selection(), t.playhead_ms)


def key(code, modifier=Qt.NoModifier):
    QTest.keyClick(t, code, modifier)


def frame():
    w = min(player.width(), round(player.height()*16/9))
    origin = player.mapToGlobal(QPoint((player.width()-w)//2, player.height()//2))
    screen = player.screen()
    origin -= screen.geometry().topLeft()
    return decode(screen.grabWindow(0, origin.x(), origin.y(), w, 2).toImage())


def transport(paused):
    start = clock()
    key(Qt.Key_Space)
    wait(lambda: player._paused == paused and player.controller.get_property("pause") == paused)
    log("transport", paused=paused, ms=(clock()-start)*1000, pos=t.playhead_ms)


def capture(name):
    screen = window.screen()
    pos = window.mapToGlobal(QPoint(0, 0)) - screen.geometry().topLeft()
    image = screen.grabWindow(0, pos.x(), pos.y(), window.width(), window.height())
    assert image.save(str(out / (name + ".png")))


def audio_status():
    result = {}
    for name in ("aid", "audio-pts", "avsync", "time-pos", "audio-out-params"):
        try:
            result[name] = player.controller.get_property(name)
        except (RuntimeError, OSError, TimeoutError) as exc:
            result[name] = str(exc)
    return result


def burst(authority, initial):
    import gc
    import psutil
    proc = psutil.Process()
    worker = psutil.Process(authority.client.proc.pid)
    index = page.undo_stack.index
    begin = index()
    head = authority.head
    revision = authority.client.revision
    results = []
    for i in range(11):
        if i in (0, 5, 10):
            log("resources", cycles=i, rss=proc.memory_info().rss, worker_rss=worker.memory_info().rss,
                threads=proc.num_threads(), handles=proc.num_handles(), gc=gc.get_stats())
        if i == 10:
            break
        t.set_visible_window(0, (t._content_right()-t.TRACK_HEADER_WIDTH)*10)
        t.setFocus()
        for code in (Qt.Key_Q, Qt.Key_W, Qt.Key_Delete):
            at = 6000 if code == Qt.Key_Delete else 2000
            x = round(t._time_to_x(at))
            y = round(t._video_track_rect("V1").center().y())
            QTest.mouseClick(t, Qt.LeftButton, Qt.NoModifier, QPoint(x, y))
            assert t.playhead_ms == at, (i, code, t.playhead_ms)
            expected = ([(0, 4000, 0), (8000, 100000, 8000)] if code == Qt.Key_Delete else
                        [(0, 2000, 2000 if code == Qt.Key_Q else 0), (2000, 6000, 4000), (6000, 98000, 8000)])
            start = clock()
            key(code)
            dispatch = clock()-start
            app.processEvents()
            assert index() == begin+1 and lanes() == [expected, expected], (
                i, code, lanes(), index(), page.save_state.text(), t.clip_selection(), type(app.focusWidget()))
            start = clock()
            key(Qt.Key_Z, Qt.ControlModifier)
            undo = clock()-start
            app.processEvents()
            assert index() == begin and lanes() == initial and authority.head == head, (i, code, lanes())
            results.append([i, code.name, dispatch*1000, undo*1000])
        app.processEvents()
        log("cycle", iteration=i+1, commands=results[-3:], revisions=authority.client.revision-revision)
    log("burst", keys=len(results)*2, dispatch_ms=results, revisions=authority.client.revision-revision)
    assert authority.client.revision-revision == len(results)*2 and not authority.broken


def run():
    page.open_project(project)
    window.setWindowFlag(Qt.WindowStaysOnTopHint, True)
    window.resize(1440, 925)
    window.show()
    window.activateWindow()
    pump(1300)
    wait(lambda: player.controller and player.controller.running, 12)
    player.set_paused(True)
    player.controller.set_paused(True)
    pump(300)
    assert player.controller.get_property("pause")
    authority = attached(page.project)
    assert authority and window.windowHandle().isExposed()
    index = page.undo_stack.index
    initial = lanes()
    log("ready", window=window.size(), dpr=window.devicePixelRatioF(), media=sha(movie),
        worker=sha(Path(os.environ["TWOBYTE_DOCUMENT_EXE"])), state=authority.client.request("studio_status"))
    if "--burst-only" in sys.argv:
        prepare()
        burst(authority, initial)
        return
    for code in (Qt.Key_Q, Qt.Key_W):
        prepare()
        before = index()
        key(code)
        changed = lanes()
        expected = [(0, 2000, 2000 if code == Qt.Key_Q else 0), (2000, 6000, 4000), (6000, 98000, 8000)]
        log("empty", key=code.name, lanes=changed)
        assert index() == before+1 and changed == [expected, expected]
        start = clock()
        page._seek(6.0)
        try:
            wait(lambda: frame() == 200, 2)
        except TimeoutError:
            check(False, ("mapped_frame", code.name, frame()))
        log("mapped_frame", key=code.name, actual=frame(), expected=200, ms=(clock()-start)*1000)
        capture(code.name)
        key(Qt.Key_Z, Qt.ControlModifier)
        assert index() == before and lanes() == initial
    page._seek(.3)
    pump(180)
    page.select_cue("c0")
    page._open_caption_editor("c0", "original")
    pump(120)
    e = page.subtitle_edit_input
    assert e.isVisible()
    e.setFocus()
    e.selectAll()
    before = index()
    QTest.keyClicks(e, "qw")
    app.sendEvent(e, QInputMethodEvent("zhong", []))
    QTest.keyClick(e, Qt.Key_Q)
    QTest.keyClick(e, Qt.Key_W)
    event = QInputMethodEvent()
    event.setCommitString("中")
    app.sendEvent(e, event)
    pump(50)
    text = e.toPlainText()
    assert index() == before and lanes() == initial and "中" in text and "qw" in text
    QTest.keyClick(e, Qt.Key_R, Qt.ShiftModifier)
    pump(200)
    log("ime", text=text, selected=page.selected_cue_id, delta=index()-before, status=page.save_state.text(), rust=authority.client.request("get", id="cue:c0")["text"])
    assert authority.client.request("get", id="cue:c0")["text"] == text
    t.setFocus()
    page._seek(.5)
    pump(300)
    panel = page.caption_transform_panel
    drawer = page.context_drawer
    for i in range(drawer.count()):
        if drawer.widget(i).isAncestorOf(panel):
            drawer.setCurrentIndex(i)
            break
    t.setFocus()
    pump(150)
    geometry = []
    def sample_panel():
        current = (panel.isVisible(), panel.mapToGlobal(QPoint(0, 0)).toTuple(), panel.size().toTuple())
        if not geometry or geometry[-1] != current:
            geometry.append(current)
    timer = QTimer()
    timer.timeout.connect(sample_panel)
    sample_panel()
    timer.start(16)
    tabs = []
    page.context_drawer.currentChanged.connect(tabs.append)
    transport(False)
    wait(lambda: "c2" in page.cue_model.active_cue_ids)
    pump(120)
    timer.stop()
    log("playing", pos=t.playhead_ms, selected=page.selected_cue_id,
        active=list(page.cue_model.active_cue_ids), tabs=tabs[:], pixel=frame(), geometry=geometry)
    check(len(geometry) == 1 and geometry[0][0], "transform panel moved or not visible")
    check(page.selected_cue_id == "c0" and not tabs, "selection or panel changed")
    capture("playing")
    before = index()
    traced = []
    original_trace = page._studio_trace
    def record_trace(event, *args, **kwargs):
        if event in ('VIDEO_PREVIEW_REBIND','SeekTrace','SEEK_HOLD_BEGIN','AUDIO_SYNC_FORWARD'):
            frames = traceback.extract_stack(limit=17)
            traced.append([event, kwargs.get('project_ms'), kwargs.get('source_ms'),
                           [f'{f.name}:{f.lineno}' for f in frames[:-1]]])
        return original_trace(event, *args, **kwargs)
    if '--trace-live' in sys.argv:
        page._studio_trace = record_trace
    press = clock()
    key(Qt.Key_W)
    dispatch = clock()-press
    if '--trace-live' in sys.argv:
        page._studio_trace = original_trace
        log('route_trace', calls=traced)
    after = lanes()
    log("live_W", delta=index()-before, lanes=after, pos=t.playhead_ms, dispatch_ms=dispatch*1000)
    assert index() == before+1 and after[0] == after[1] and after[0][1][2] == 4000
    start = clock()
    frames = []
    while clock()-start < .8:
        actual = frame()
        frames.append([round((clock()-start)*1000), t.playhead_ms, actual,
                       (t.playhead_ms-after[0][1][0]+4000)//40])
        pump(20)
    log("presentation", frames=frames)
    capture("played")
    check(any(a is not None and abs(a-b) <= 2 for _, _, a, b in frames[-5:]), "live W pixel stale")
    log("after", paused=player._paused, pos=t.playhead_ms, pixel=frame(), mpv=audio_status(), audio=page.audio_engine.playback_readiness(), suppressed=getattr(page, "_silent_preview_selected", False))
    check(page.audio_engine.playback_readiness().ready and not getattr(page, "_silent_preview_selected", False),
          "PCM output not ready")
    if not player._paused:
        transport(True)
    else:
        check(False, "playback stopped")
    key(Qt.Key_Z, Qt.ControlModifier)
    assert index() == before and lanes() == initial
    if '--trace-live' in sys.argv:
        return
    prepare()
    burst(authority, initial)
    assert authority.client.request("get", id="cue:c0")["text"] == text
    prepare()
    before = index()
    t.video_lock_toggled.emit()
    pump(120)
    locked_head = authority.head
    assert index() == before+1
    key(Qt.Key_Q)
    key(Qt.Key_W)
    log("video_lock", delta=index()-before, lanes=lanes(), status=page.save_state.text())
    assert authority.head == locked_head and index() == before+1 and lanes() == initial
    key(Qt.Key_Z, Qt.ControlModifier)
    assert index() == before
    log("complete", errors=errors)
    assert not errors


def qt_failure(kind, value, tb):
    errors.append("Qt callback exception")
    log("qt_failure", error="".join(traceback.format_exception(kind, value, tb)))
    sys.__excepthook__(kind, value, tb)


sys.excepthook = qt_failure
try:
    run()
except BaseException:
    log("failure", error=traceback.format_exc())
    if window.isVisible():
        capture("failure")
    raise
finally:
    window.hide()
    authority = attached(page.project) if page.project else None
    page.close_page()
    if authority:
        authority.close()
    window.deleteLater()
    pump(120)
    timeout.cancel()
