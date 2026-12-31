"""Run one archive at a time from sources/rust-document-core, using a fresh output directory.

python -B scripts/verify_document_matched.py --tree ../../tmp/rust4/c8e2ed040 --mode python \
    --output ../../tmp/rust4/pair-claude --size A D E --repeat 2

For stage 3 add --dll ../../artifacts/rust-studio-stage3/twobyte_timeline.dll.
For Document use --mode document --worker <matching release EXE>. No other Studio
tree or benchmark modules are imported. Each size runs in a new Windows process.
Elapsed = QTest dispatch plus two Qt turns. Separate ruler seeks measure video.
"""
import argparse
import gc
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
from time import perf_counter as clock
import traceback


SCRIPT = Path(__file__).resolve()
ROOT = SCRIPT.parents[3]
TEMP = (ROOT / "tmp/rust7").resolve()
CASES = {"A": (50, 3), "B": (100, 50), "C": (500, 250), "D": (2500, 1000), "E": (10000, 5000), "M":(10000,5000)}
OPS = ("split", "Q", "W", "delete", "ripple")


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def media():
    """Generate once, pin the path and bytes across every project copy."""
    folder = TEMP / "matched-barcode-v1"
    movie = folder / "movie.mp4"
    receipt = folder / "sha256"
    if not folder.exists():
        folder.mkdir()
        bands = ["drawbox=0:70:320:40:black:fill"]
        for i in (0, *range(2, 14), 15):
            test = "" if i in (0, 15) else f":enable='bitand(n,{1 << (i-2)})'"
            bands.append(f"drawbox={20*i}:70:20:40:white:fill{test}")
        subprocess.run(["ffmpeg", "-nostdin", "-n", "-loglevel", "error", "-f", "lavfi", "-i",
                        "testsrc2=s=320x180:r=25:d=100", "-f", "lavfi", "-i", "anullsrc=d=100:r=48000",
                        "-vf", ",".join(bands), "-c:v", "libx264", "-preset", "ultrafast",
                        "-g", "25", "-c:a", "aac", str(movie)], check=True, timeout=30,
                       creationflags=subprocess.CREATE_NO_WINDOW)
        receipt.write_text(sha(movie), encoding="ascii")
    if sha(movie) != receipt.read_text(encoding="ascii"):
        raise RuntimeError(f"Changed benchmark media in {folder}")
    return movie


def fixture(movie, count, clips):
    # Both the legacy sequence and media graph must have the same unlocked V1.
    video, audio, segments = [], [], []
    for i in range(clips):
        start = 4000*i
        end = 100000 if clips == 3 and i == 2 else start+4000
        source = start % 100000
        times = dict(timeline_in_ms=start, timeline_out_ms=end, source_in_ms=source,
                     source_out_ms=source+end-start)
        video.append(dict(id=f"v{i}", asset_id="src", **times))
        audio.append(dict(id=f"a{i}", asset_id="src", linked_video_clip_id=f"v{i}",
                          link_group_id="av1", **times))
        segments.append(dict(id=f"v{i}", source_path=str(movie), **times))
    base = 60000 if clips == 3 else 0
    step = (end-base)//count
    cues = [dict(id=f"c{i}", speaker_id="S00", start_ms=base+i*step,
                 end_ms=base+i*step+step//2, text=f"Line {i}") for i in range(count)]
    return dict(schema_version=1, project_id=f"matched-{count}", cues=cues,
                media=dict(path=str(movie), width=320, height=180, duration_ms=100000),
                media_pool=[dict(asset_id="src", canonical_source=str(movie), duration_ms=100000,
                                 video_metadata=dict(width=320, height=180, fps=25, vfr=False),
                                 audio_metadata=dict(has_audio=True, sample_rate=48000, channels=2))],
                render_settings={"_cue_domain": "timeline"}, speakers=[dict(id="S00", name="Narrator")],
                studio_state=dict(primary_video_track_id="V1"),
                edit_sequence=dict(version=1, source_path=str(movie), source_duration_ms=100000,
                                   video_track_locked=False, segments=segments),
                av_track_groups=[dict(id="av1", video_track_id="V1", audio_track_id="A1", linked=True)],
                video_tracks=[dict(id="V1", name="V1", locked=False, clips=video)],
                audio_tracks=[dict(id="A1", name="A1", linked_video_track_id="V1", locked=False, clips=audio)])


def decode(image):
    if image.width() < 16:
        return None
    levels = [image.pixelColor(int((i+.5)*image.width()/16), image.height()//2).green() for i in range(16)]
    bits = [int(v > 128) for v in levels]
    if bits[:2]+bits[-2:] != [1, 0, 0, 1] or any(65 < v < 190 for v in levels):
        return None
    return sum(bit << i for i, bit in enumerate(bits[2:14]))


def summary(rows):
    result = {}
    for name in sorted({r["name"] for r in rows}):
        samples = [r for r in rows if r["name"] == name]
        group = result[name] = dict(n=len(samples), without_paint=sum(not r.get("paints") for r in samples))
        for key in ("dispatch", "first_turn", "elapsed", "ready_ms", "paint_begin_ms", "gc_ms",
                    "transaction_ack_ms","timeline_paint_ms","list_paint_ms","razor_paint_ms",
                    "desktop_ms", "mpv_video_ms", "dispatch_mcycles", "ui_mcycles", "settled_mcycles"):
            values = sorted(r[key] for r in samples if key in r)
            if values:
                n = len(values)
                bucket = group[key] = dict(n=n, maximum=values[-1])
                for p in (50, 95, 99):
                    if n >= {50: 2, 95: 20, 99: 100}[p]:
                        bucket[f"p{p}"] = values[math.ceil(p*n/100)-1]
    return result


def expected(op, clips):
    """Independent 1x reference, first eight seconds, including the entire overlapping clip."""
    end = 100000 if clips == 3 else 12000
    return {
        None: [(0, 4000, 0), (4000, 8000, 4000)],
        "split": [(0, 2000, 0), (2000, 4000, 2000), (4000, 8000, 4000)],
        "Q": [(0, 2000, 2000), (2000, 6000, 4000), (6000, end-2000, 8000)],
        "W": [(0, 2000, 0), (2000, 6000, 4000), (6000, end-2000, 8000)],
        "delete": [(0, 4000, 0)],
        "ripple": [(0, 4000, 0), (4000, end-4000, 8000)],
    }[op]


def run(args, size):
    launched = clock()
    lab = os.getenv('STUDIO_LAB')
    rec = None
    if lab and os.getenv('TWOBYTE_BENCH_LEDGER'):
        raise ValueError('Choose one Qt event profiler per comparison')
    if lab:
        import faulthandler
        faulthandler.enable()
    out = args.output / size
    project = out / "fixture/test.2byteproj"
    sys.path.insert(0,str(SCRIPT.parent))
    import unified_sandbox
    unified_sandbox.TREE=args.tree
    unified_sandbox.install(out/"profile")
    project=Path(shutil.copyfile(project,out/"profile/test.2byteproj"))
    if args.mode=="unified":
        os.environ.update(TWOBYTE_DOCUMENT_EXE=str(args.worker),TWOBYTE_UNIFIED_STUDIO="1")
    count, clips = CASES[size]
    sys.path.insert(0, str(args.tree))
    import PySide6.QtCore as core
    from PySide6.QtCore import QSettings, Qt, QPoint, QTimer
    from PySide6.QtGui import QImage
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QMainWindow

    class Settings(QSettings):
        def __init__(self, *a, **kw):
            super().__init__(str(out/"profile/preferences.ini"), QSettings.IniFormat)

    QSettings.setDefaultFormat(QSettings.IniFormat)
    QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, str(out/"profile"))
    core.QSettings = Settings
    document = args.mode == "document"
    if document:
        from twobyteasr.studio.document_client import DocumentClient
        from twobyteasr.studio.document_window import DocumentWindow
    else:
        from twobyteasr.studio.studio_ui import SubtitleStudioPage
        from twobyteasr.projects.document_read import read_cues
        from twobyteasr.timeline.studio_edit_sequence import sequence_of
        from twobyteasr.timeline.studio_selection import ClipSelection
    from twobyteasr.playback.studio_mpv import MpvController

    def origins():
        files = {k: Path(m.__file__).resolve() for k, m in tuple(sys.modules.items())
                 if (k == "twobyteasr" or k.startswith("twobyteasr.")) and getattr(m, "__file__", None)}
        foreign = [str(p) for p in files.values() if not p.is_relative_to(args.tree)]
        if foreign:
            raise RuntimeError(f"Cross-tree imports {foreign}")
        return len(files)

    origins()
    def pump(delay):
        loop = core.QEventLoop()
        core.QTimer.singleShot(delay, loop.quit)
        loop.exec()

    detailed=os.getenv('TWOBYTE_INPUT_SPANS')=='1'
    settle=int(os.getenv('TWOBYTE_SETTLE_MS','0'))
    current=None
    class DiagnosticWindow(QMainWindow):
        def event(self, event):
            if current is None or event.type() not in (
                    core.QEvent.LayoutRequest,core.QEvent.UpdateRequest,core.QEvent.Paint):
                return super().event(event)
            row=current
            name='QMainWindow.'+event.type().name
            area=event.region().boundingRect().getRect() if event.type()==core.QEvent.Paint else None
            before=sys.getallocatedblocks()
            ts=clock()
            try:
                return super().event(event)
            finally:
                row.setdefault('qt_spans',[]).append((name,round((ts-start)*1e6),
                    round((clock()-ts)*1e6),sys.getallocatedblocks()-before,area))
    ledger = os.getenv('TWOBYTE_BENCH_LEDGER')
    if lab in ('light','detail','native'):
        from performance_lab.recorder import Recorder, export
        rec = Recorder(out/'gaps', detailed=lab!='light', journal=True, adaptive=lab=='light')
        if rec.detailed:
            from performance_lab.hooks import install
            restore = install(rec, native=lab=='native')
        app = QApplication([])
    elif ledger:
        # Exclusive cycles per event receiver: the only partition that also holds Qt's own share.
        sys.path.insert(0, str(Path(ledger).parent))
        import importlib
        ledger = importlib.import_module(Path(ledger).stem)
        app = ledger.application(QApplication)([])
    else:
        app = QApplication([])
    if not document:
        from twobyteasr.playback.playback_gc_budget import install_gui_thread_collector
        install_gui_thread_collector(app)
    gaps=[]
    tick=core.QTimer()
    last=clock()
    def on_tick():
        nonlocal last
        now=clock()
        if now-last>.05:
            gaps.append([round((now-last)*1000,3),current.get('name') if current else 'outside'])
        last=now
    tick.timeout.connect(on_tick)
    tick.start(10)
    assert app.platformName() == "windows"
    app.setQuitOnLastWindowClosed(False)
    rows, errors = [], []
    entry = args.tree / "twobyteasr/studio" / ("document_window.py" if document else "studio_ui.py")
    report = dict(mode=args.mode, tree=str(args.tree), size=size, cues=count, clips=clips,
                  repeat=args.repeat, fixture_sha256=sha(project), media_sha256=sha(media()),
                  script_sha256=sha(SCRIPT), entry_sha256=sha(entry), qt=core.qVersion(), python=sys.version, rows=rows,
                  errors=errors, completed=False, method="QTest + 2 Qt turns, separate ruler readback",
                  binaries={str(p): sha(p) for p in (args.worker, args.dll, args.mpv) if p})
    metrics = out / "metrics.json"

    def save():
        report["summary"] = summary(rows)
        metrics.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

    current = None
    probe = None
    gc_ms = gc_start = 0

    def collect(phase, info):
        nonlocal gc_ms, gc_start
        if phase == "start":
            gc_start = clock()
        else:
            gc_ms += (clock()-gc_start)*1000
            if detailed and current is not None:
                current.setdefault('gc_spans',[]).append((info['generation'],round((gc_start-start)*1e6),
                    round((clock()-gc_start)*1e6),info.get('collected')))

    class Census(core.QObject):
        """Every widget that was painted, laid out or resized during one operation."""
        kinds = {core.QEvent.Paint, core.QEvent.LayoutRequest, core.QEvent.UpdateRequest, core.QEvent.Resize,
                 core.QEvent.StyleChange, core.QEvent.FontChange, core.QEvent.PaletteChange,
                 core.QEvent.EnabledChange, core.QEvent.Show, core.QEvent.Hide, core.QEvent.Move,
                 core.QEvent.MetaCall, core.QEvent.Timer, core.QEvent.DeferredDelete}

        def eventFilter(self, obj, event):
            kind = event.type()
            if current is not None and kind in self.kinds and type(obj).__name__ != 'QWidgetWindow':
                area = 0
                if kind == core.QEvent.Paint:
                    area = sum(r.width()*r.height() for r in event.region())
                bag = current.setdefault('census', {})
                key = f"{kind.name} {type(obj).__name__}#{obj.objectName()}"
                row = bag.setdefault(key, [0, 0])
                row[0] += 1
                row[1] += area
                if kind != core.QEvent.Timer:
                    current.setdefault('census_log', []).append((ms(), key, area))
            return False

    class Observer(core.QObject):
        def eventFilter(self, obj, event):
            if current is not None and current.get('layer') and event.type() in (
                    core.QEvent.LayoutRequest, core.QEvent.UpdateRequest, core.QEvent.Paint):
                key=type(obj).__name__+'.'+event.type().name
                bag=current.setdefault('qt_events',{})
                bag[key]=bag.get(key,0)+1
                if event.type()==core.QEvent.Paint:
                    area=sum(r.width()*r.height() for r in event.region())
                    areas=current.setdefault('paint_by_widget',{})
                    areas[key]=areas.get(key,0)+area
                    if obj is t:
                        current['paint_area']=current.get('paint_area',0)+area
            if obj is not t:
                return False
            if current is not None and event.type() == core.QEvent.Paint:
                current["paints"] += 1
                current.setdefault("paint_begin_ms", ms())
            return False

    def ms():
        return round(1000*(clock()-start), 3)

    watch = os.getenv("TWOBYTE_STALL_TRACE") == "1"
    if watch:
        from studio_stall_probe import gui_sampler
        gui_sampler(out, lambda: current, ms)

    # Wall time on a shared machine includes whatever other programs took. The
    # cycles this thread really ran are the comparable half of the reading.
    import ctypes
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.GetCurrentThread.restype = ctypes.c_void_p
    kernel.QueryThreadCycleTime.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulonglong)]
    ui_thread = kernel.GetCurrentThread()
    spent = ctypes.c_ulonglong()

    def cycles():
        if not kernel.QueryThreadCycleTime(ui_thread, ctypes.byref(spent)):
            raise ctypes.WinError(ctypes.get_last_error())
        return spent.value

    import threading
    kernel.OpenThread.restype = ctypes.c_void_p
    kernel.CloseHandle.argtypes = [ctypes.c_void_p]

    def others():
        """Cycles of every other Python thread. Each one competes with the window for the interpreter."""
        found = {}
        for thread in threading.enumerate():
            if thread is threading.current_thread() or not thread.native_id:
                continue
            handle = kernel.OpenThread(0x0800, False, thread.native_id)
            if handle:
                if kernel.QueryThreadCycleTime(handle, ctypes.byref(spent)):
                    found[thread.name, thread.native_id] = spent.value
                kernel.CloseHandle(handle)
        return found

    def index():
        return client.revision if document else page.undo_stack.index()

    def measure(name, action, diff=0):
        nonlocal current, start
        if window.isMinimized() or not window.windowHandle().isExposed() or not t.isVisible():
            raise RuntimeError("Lost window exposure")
        before = index()
        row = current = dict(name=name, operation=op, iteration=iteration, index=before, paints=0)
        rows.append(row)
        gc_before = gc_ms
        if layer:
            row["layer"] = layer
        if probe:
            probe.begin()
        profiler = None
        # '1': the first pass, until the window is quiet. 'warm': the later passes, until the first complete picture.
        warm = os.getenv('TWOBYTE_PROFILE_EDIT') == 'warm'
        if (warm and iteration) or os.getenv('TWOBYTE_PROFILE_EDIT') == '1' and iteration == 0 and layer in (0,11):
            import cProfile
            profiler = cProfile.Profile()
            profiler.enable()
        threads = others() if settle else {}
        if ledger:
            ledger.book = row['ledger'] = {}
            if hasattr(ledger, 'begin'):
                envelope = ledger.begin('other')
                ledger.book['origin_ns'] = envelope[2]
        if rec:
            scope = rec.span('operation',authority.client.revision if args.mode=='unified' else before)
            row['trace'] = scope.__enter__()
        work = cycles()
        start = clock()
        if watch or lab:
            row['start_ns'] = round(start*1e9)
        if probe:
            probe.began = start
        try:
            action()
        except BaseException:
            if rec:
                scope.__exit__(*sys.exc_info())
            raise
        row["dispatch"] = ms()
        row["dispatch_mcycles"] = round((cycles()-work)/1e6, 3)
        tick = start
        QTimer.singleShot(0, lambda: row.update(ready_ms=round((clock()-tick)*1000, 3)))
        app.processEvents()
        row["first_turn"] = ms()
        app.processEvents()
        row["elapsed"] = ms()
        if rec:
            rec.emit('dispatch',row['start_ns'],row['start_ns']+round(row['dispatch']*1e6))
            scope.__exit__(None,None,None)
        row["ui_mcycles"] = round((cycles()-work)/1e6, 3)
        if profiler and warm:
            profiler.disable()
        if ledger:
            if hasattr(ledger, 'begin'):
                ledger.finish(envelope)
            ledger.book = row['ledger_settled'] = {}
        if settle:
            # Two turns catch deferred work only when its timer happens to be
            # due. The whole edit is what ran until the window was quiet.
            pump(settle)
            row["settled_mcycles"] = round((cycles()-work)/1e6, 3)
            row["settled_paints"] = row["paints"]
            busy = row["thread_mcycles"] = {}
            for key, value in others().items():
                used = (value-threads.get(key, 0))/1e6
                if used >= .1:
                    busy[key[0]] = round(busy.get(key[0], 0)+used, 1)
        if name == 'razor-hover':
            cut = t._media_cut
            assert cut is not None and cut.kind=='video' and not cut.blocked
            assert cut.pointer_ms==t._x_to_time(pos.x())
            expected_clip = cut.pointer_ms//4000
            assert cut.clip_id==f'v{expected_clip}'
            assert {item[2] for item in cut.targets}=={f'v{expected_clip}',f'a{expected_clip}'}
            if size=='M' and i==0:
                assert cut.snap and 'A2' in cut.snap, (cut,t.snap_enabled)
            painted = getattr(t, '_last_media_cut_paint', None)
            assert painted and painted[0]==cut.split_ms and painted[1]>=start
            row.update(razor_paint_ms=1000*(painted[1]-start),split_ms=cut.split_ms,clip=cut.clip_id)
        if profiler:
            profiler.disable()
            profiler.dump_stats(str(args.output / size / f"{len(rows)}-{name}.prof"))
        current = None
        if ledger:
            ledger.book = None
        if probe:
            probe.end(row)
            for cost,metric in (('input_to_receipt_us','transaction_ack_ms'),
                                ('_timeline_paint_finished_us','timeline_paint_ms'),
                                ('_list_paint_finished_us','list_paint_ms')):
                if cost in row['costs']:
                    row[metric]=row['costs'][cost]/1000
        row["gc_ms"] = round(gc_ms-gc_before, 3)
        row["index_after"] = index()
        if row["index_after"] != before+(abs(diff) if document else diff):
            detail = window.statusBar().currentMessage() if document else page.save_state.text()
            raise RuntimeError((row, detail))
        if diff and not document:
            cmd = page.undo_stack.command(before if diff > 0 else before-1)
            row["command"] = type(cmd).__name__
            row["rust_edit"] = bool(getattr(cmd, "_rust_edit", None))
        return row

    def snapshot(row, edit):
        # Outside timing. Do not inflate the Rust side into a full Python project.
        if document:
            def lane(kind):
                return sorted((c["start"], c["end"], c["source"], c["id"], c["link"])
                              for c in client.request("range", kind=kind, start=0, end=8000))
            video, audio = lane("video"), lane("audio")
            cue = client.request("get", id=f"cue:c{count-1}")
            tail = (cue["start"], cue["end"], cue["text"])
            tracks = [(q["id"], q["locked"], q["enabled"]) for q in client.info["tracks"]
                      if q["kind"] in ("video", "audio")]
        else:
            def lane(track):
                return sorted((c.timeline_in_ms, c.timeline_out_ms, c.source_in_ms, c.id,
                               getattr(c, "linked_video_clip_id", "")) for c in track.clips[:5]
                              if c.timeline_in_ms < 8000)
            p = page.project
            video, audio = lane(p.video_tracks[0]), lane(p.audio_tracks[0])
            cue = read_cues(p)[-1]
            tail = (cue.start_ms, cue.end_ms, cue.text)
            tracks = [(q.id, q.locked, q.enabled) for q in (*p.video_tracks, *p.audio_tracks)]
        row.update(video=video, audio=audio, tail=tail, tracks=sorted(tracks))
        shifted = {"Q": 2000, "W": 2000, "ripple": 4000}.get(edit, 0)
        end = (100000 if clips == 3 else clips*4000)-shifted
        step = (40000 if clips == 3 else clips*4000)//count
        target = expected(edit, clips)
        checks = dict(video=[v[:3] for v in video] == target, audio=[a[:3] for a in audio] == target,
                      links=[a[4] for a in audio] == [v[3] for v in video],
                      tail=tail == (end-step, end-step+step//2, f"Line {count-1}"),
                      tracks=sorted(tracks) == ([("A1", False, True)] +
                            ([("A2",False,True)] if size=='M' else []) + [("V1", False, True)]))
        row["mismatch"] = [key for key, valid in checks.items() if not valid]
        if row["mismatch"]:
            errors.append(f"Row {len(rows)-1} {edit} mismatch {row['mismatch']}")
        return video, audio, tail, sorted(tracks)

    def frame(row, at):
        # Capture a strip on the actual desktop first. A decoder capture cannot
        # establish presentation latency, so never pool the two measurements.
        expected_frame = at//40
        row.update(expected_frame=expected_frame, observed_frame=None)
        stop = clock()+2
        while clock() < stop:
            width = min(player.width(), round(player.height()*16/9))
            origin = player.mapToGlobal(QPoint((player.width()-width)//2, player.height()//2))
            screen = player.screen()
            origin -= screen.geometry().topLeft()
            actual = decode(screen.grabWindow(0, origin.x(), origin.y(), width, 2).toImage())
            method = "desktop"
            if actual is None and player.controller and player.controller.running:
                shot = out/"profile/decoder.png"
                try:
                    player.controller.screenshot_to_file(shot, mode="video", fast=True)
                    actual = decode(QImage(str(shot)))
                    method = "mpv_video"
                except (OSError, RuntimeError, TimeoutError) as exc:
                    row["capture_error"] = str(exc)
            row.update(observed_frame=actual, readback=method)
            if actual == expected_frame:
                row[method+"_ms"] = ms()
                if rec:
                    rec.emit(method,context=(row['trace'],authority.client.revision,0))
                return
            pump(10)
        row["frame_timeout"] = True
        errors.append(f"Frame timeout for {at} ms")

    def view():
        # Exact mapping at 100 logical pixels per second, even with different gutters.
        if document:
            t.offset, t.scale = 0, .1
            t.refresh()
        else:
            t.set_tool_mode("selection")
            t.set_visible_window(0, (t._content_right()-t.TRACK_HEADER_WIDTH)*10)
        t.setFocus()
        app.processEvents()

    def point(at, ruler=False):
        if document:
            x = t.x_at(at)
            y = 8 if ruler else t.rect_for(next(r for r in t.rows if r["kind"] == "video")).center().y()
        else:
            x = round(t._time_to_x(at))
            y = 8 if ruler else round(t._video_track_rect("V1").center().y())
            assert t._x_to_time(x) == at
        pt = QPoint(x, y)
        assert t.rect().contains(pt), (pt, t.rect())
        return lambda: QTest.mouseClick(t, Qt.LeftButton, Qt.NoModifier, pt)

    def paused():
        ctl = player.controller
        return isinstance(ctl, MpvController) and ctl.running and ctl.get_property("pause")

    def prepare(at):
        if document:
            window.select(None, at)
        else:
            t._publish_clip_selection(ClipSelection())
            page._seek(at/1000)
        pump(160)
        view()
        assert paused(), "No paused mpv at selection"
        assert (window.position_ms if document else t.playhead_ms) == at

    ctrl = Qt.ControlModifier
    keys = {"split": (Qt.Key_K, ctrl), "Q": (Qt.Key_Q,), "W": (Qt.Key_W,),
            "delete": (Qt.Key_Delete,), "ripple": (Qt.Key_Delete, Qt.ShiftModifier),
            "undo": (Qt.Key_Z, ctrl), "redo": (Qt.Key_Y, ctrl)}
    page = window = client = None
    observer = Observer()
    census = Census() if os.getenv('TWOBYTE_EVENT_CENSUS') == '1' else None
    gc.callbacks.append(collect)
    start = clock()
    try:
        if document:
            client = DocumentClient(project, exe=args.worker)
            window = DocumentWindow(client)
            player = window.player
            assert window.model.rowCount() == count and client.info["counts"]["video"] == clips
        else:
            window = DiagnosticWindow() if detailed else QMainWindow()
            page = SubtitleStudioPage()
            window.setCentralWidget(page)
            player = page.video
            page.open_project(project)
        report["open_dispatch_ms"] = ms()
        report["startup_warnings"] = []
        def player_error(message):
            # A pre-attach transition is recorded separately. Fail all
            # measurements if the decoder fails after readiness.
            (errors if report.get("mpv_ready") else report["startup_warnings"]).append(message)
        player.error.connect(player_error)
        t = window.timeline if document else page.timeline
        t.installEventFilter(observer)
        if census:
            app.installEventFilter(census)
        window.setWindowFlag(Qt.WindowStaysOnTopHint, True)
        scale=float(os.getenv('TWOBYTE_BENCH_DPR','0'))
        if document or scale:
            screen = next(s for s in app.screens() if s.devicePixelRatio() == (1.25 if document else scale))
            window.setScreen(screen)
            window.move(screen.availableGeometry().topLeft() + QPoint(10, 32))
        window.resize(1440, 925)
        window.show()
        if document:
            pump(100)
            window.resize(1440, 925)
            assert window.devicePixelRatioF() == 1.25
        window.activateWindow()
        pump(1100)
        if scale:
            assert window.devicePixelRatioF()==scale
        deadline = clock()+16
        while not (player.controller and player.controller.running):
            if clock() > deadline:
                raise TimeoutError("mpv did not start")
            pump(25)
        player.set_paused(True)
        player.controller.set_paused(True)
        pump(300)
        assert paused()
        report["mpv_executable"] = str(player.controller.executable)
        report["mpv_ready"] = True
        if lab:
            report.update(lab=lab, startup_ready_ms=1000*(clock()-launched),
                          depth=int(os.getenv('STUDIO_HISTORY','0')))
            if rec:
                rec.start(app)
        assert Path(player.controller.executable).samefile(args.mpv), report["mpv_executable"]
        if not document:
            assert page.project and len(read_cues(page.project)) == count
            if args.mode=='unified':
                from twobyteasr.projects.unified_document import attached
                authority=attached(page.project)
                assert authority
                report['rust_open']=authority.client.request('studio_status')
                if os.getenv('TWOBYTE_STUDIO_TRACE')=='1':
                    from studio_architecture_probe import ArchitectureProbe
                    probe=ArchitectureProbe(page,authority)
            assert len(page.project.video_tracks[0].clips) == len(sequence_of(page.project).segments) == clips
        if lab and report['depth']:
            from performance_lab.actions import seed
            seed(page,report['depth'],pump)
        plugin = os.getenv('TWOBYTE_BENCH_PLUGIN')
        if plugin:
            # One question about one edit rarely deserves a permanent counter.
            exec(compile(Path(plugin).read_text('utf8'), plugin, 'exec'),
                 dict(page=page, window=window, app=app, active=lambda: current, ms=ms))
        view()
        report.update(controller=type(player.controller).__name__, dpr=window.devicePixelRatioF(),
                      window=[window.width(), window.height()], timeline=[t.width(), t.height()],
                      player=[player.width(), player.height()], initial={})
        assert report["window"] == [1440, 925], report["window"]
        initial = snapshot(report["initial"], None)
        window.screen().grabWindow(int(window.winId())).save(str(out/"window.png"))
        save()
        layer = 0
        if os.getenv('TWOBYTE_LOCAL_INTERACTIONS')=='1' and args.mode == 'unified':
            from PySide6.QtGui import QWheelEvent, QMouseEvent
            from twobyteasr.projects.document_read import read_cue_by_id
            model,table=page.cue_model,page.cue_table
            report['local_interactions']=True
            head=authority.head
            def wheel(modifier,delta):
                pos=QPoint(t.TRACK_HEADER_WIDTH+120,8)
                event=QWheelEvent(pos,t.mapToGlobal(pos),QPoint(),QPoint(0,delta),
                    Qt.NoButton,modifier,Qt.ScrollUpdate,False)
                app.sendEvent(t,event)
                assert event.isAccepted()
            for iteration in range(args.repeat):
                op='local'
                key='c'+str((1+iteration//3*7+iteration%3*(count//2-1))%count)
                qindex=model.index(model.row_for_cue_id(key),3)
                table.scrollTo(qindex)
                pump(100)
                rect=table.visualRect(qindex).intersected(table.viewport().rect())
                assert table.isVisible() and rect.isValid()
                measure('caption-select',lambda:QTest.mouseClick(table.viewport(),Qt.LeftButton,pos=rect.center()))
                assert page.selected_cue_id==key,(key,page.selected_cue_id)
                text=read_cue_by_id(page.project,key).text
                measure('caption-write',lambda:page.cue_controller.set_text(key,text+'。'),1)
                assert read_cue_by_id(page.project,key).text==authority.client.request('get',id='cue:'+key)['text']==text+'。'
                assert model.record_at(model.row_for_cue_id(key)).text==text+'。'
                measure('caption-undo',page.undo_stack.undo,-1)
                assert authority.head==head and read_cue_by_id(page.project,key).text==text
                page.cue_controller.cancel_selection()
                t.set_tool_mode('razor')
                t.setFocus()
                if size=='M':
                    t.snap_enabled=True
                left=(clips-6)*4000 if size in ('B','M','E') else 0
                t.set_visible_window(left,(t._content_right()-t.TRACK_HEADER_WIDTH)*10)
                left=t.visible_start_ms
                pump(80)
                for i in range(4):
                    offset=(1300,1470,2430,4480)[i]
                    pos=QPoint(round(t._time_to_x(left+offset)),round(t._video_track_rect('V1').center().y()))
                    event=QMouseEvent(core.QEvent.MouseMove,pos,t.mapToGlobal(pos),Qt.NoButton,Qt.NoButton,Qt.NoModifier)
                    measure('razor-hover',lambda:app.sendEvent(t,event))
                t.set_tool_mode('selection')
                before_start=t.visible_start_ms
                measure('timeline-scroll',lambda:wheel(Qt.NoModifier,-120))
                assert t.visible_start_ms!=before_start
                before_duration=t.visible_duration_ms
                measure('timeline-zoom',lambda:wheel(Qt.ControlModifier,120))
                assert t.visible_duration_ms!=before_duration
                pump(100)
                save()
            if errors:
                raise RuntimeError(errors[:5])
            report['completed']=True
            return
        if os.getenv('TWOBYTE_LAYER_DIAGNOSTIC') and args.mode == 'unified':
            from studio_layers_probe import layers
            levels = [int(x) for x in os.environ['TWOBYTE_LAYER_DIAGNOSTIC'].split(',')]
            for widget in (window, page, page.video, page.context_drawer, page.cue_table.viewport()):
                widget.installEventFilter(observer)
            def mark_reset():
                if current is not None:
                    current['model_resets']=current.get('model_resets',0)+1
            page.cue_model.modelReset.connect(mark_reset)
            def listener(signal):
                def observe(*_):
                    if current is not None:
                        current[signal]=current.get(signal,0)+1
                return observe
            for signal in ('dataChanged','layoutChanged','rowsInserted','rowsRemoved'):
                getattr(page.cue_model,signal).connect(listener(signal))
            report['diagnostic_only'] = levels
            for iteration in range(args.repeat):
                for layer in levels if iteration % 2 == 0 else reversed(levels):
                    for op in OPS:
                        at = 6000 if op in ('delete','ripple') else 2000
                        prepare(at)
                        with layers(page,layer):
                            measure('select',point(at))
                            for name in (op,'undo','redo','undo'):
                                row = measure(name,lambda:QTest.keyClick(t,*keys[name]),-1 if name=='undo' else 1)
                                assert row['command']=='NativeCursor' and not row.get('architecture_errors')
                                state = snapshot(row,None if name=='undo' else op)
                                if name=='undo':
                                    assert state==initial
                        if layer < 5:
                            t.refresh_media_graph()
                    print('layer',layer,iteration,len(rows),'errors',len(errors),flush=True)
                    save()
            assert not errors, errors[:3]
            report['completed']=True
            return
        for iteration in range(args.repeat):
            for op in OPS:
                at = 6000 if op in ("delete", "ripple") else 2000
                prepare(at)
                selected = measure("select", point(at))
                selected["at"] = window.position_ms if document else t.playhead_ms
                ids = window.selected if document else t.clip_selection().video_ids
                selected["selection"] = sorted(ids)
                key = ("video:" if document else "") + ("v1" if at == 6000 else "v0")
                assert set(ids) == {key} and selected["at"] == at, selected
                after = None
                for name in (op, "undo", "redo", "undo"):
                    row = measure(name, lambda: QTest.keyClick(t, *keys[name]), -1 if name == "undo" else 1)
                    if name==op and os.environ.get('TWOBYTE_POST_CUT_FRAME')=='1' and op!='delete':
                        # Q and a split preserve the source frame. W and
                        # ripple must move to the following source interval.
                        # A plain delete leaves a gap with no barcode.
                        frame(row,{'split':2000,'Q':2000,'W':4000,'ripple':8000}[op])
                    state = snapshot(row, None if name == "undo" else op)
                    if name == op:
                        after = state
                    elif state != (initial if name == "undo" else after):
                        errors.append(f"Row {len(rows)-1} {name} identity mismatch")
                save()
            if settle:
                op = "idle"
                pump(400)
                measure("idle", lambda: None)
            op = "seek"
            for at in (1000, 6000, 2000):
                view()
                row = measure("seek", point(at, ruler=True))
                frame(row, at)
                row["at"] = window.position_ms if document else t.playhead_ms
                if row["at"] != at:
                    errors.append(f"Ruler at {row['at']} instead of {at}")
            save()
            print(size, iteration+1, len(rows), "errors", len(errors), flush=True)
        report["module_count"] = origins()
        if args.dll:
            import psutil
            report["dll_loaded"] = any(Path(mapping.path) == args.dll for mapping in psutil.Process().memory_maps())
            if not report["dll_loaded"]:
                errors.append("Selected timeline DLL was not mapped")
        if args.mode=='unified':
            if os.getenv('TWOBYTE_MEASURE_INDEX') == '1':
                report['lookup'] = authority.client.request('studio_indexes')
                assert report['lookup']['enabled'] == (os.getenv('TWOBYTE_SUBTITLE_INDEX') == '1')
            report['rust_final']=authority.client.request('studio_status')
            assert report['rust_final']['revision']>=15*args.repeat and not authority.broken
            if os.getenv('TWOBYTE_FOLLOW_EDIT')=='1':
                from twobyteasr.projects.studio_project import load_project
                from twobyteasr.projects.save_ownership import bind_studio_reader
                from twobyteasr.projects.unified_document import bind,release
                from twobyteasr.exports.export_timeline import export_project_snapshot
                op='Q'
                prepare(2000)
                measure("pick_for_followup",point(2000))
                follow=report["followup"]={}
                row=measure("edit_for_followup",lambda:QTest.keyClick(t,Qt.Key_Q),1)
                assert row['command']=='NativeCursor'
                saved_head=authority.head
                snapshot(row,'Q')
                from twobyteasr.projects.save_ownership import access
                from dataclasses import asdict
                with access(page.project):
                    live=asdict(page.project.media)
                    own=vars(page.project)['_formal_owner']
                    held=own.snapshot.media.to_dict() if own.snapshot else None
                rust_media=authority.client.request('info')['media']
                follow['source_check']=dict(live=live,held=held,rust=rust_media)
                save()
                measure("scroll_after",lambda:t.set_visible_window(12000,12000))
                view()
                row=measure("seek_after",point(6000,ruler=True))
                # [0,2000) was removed. The source clock ahead of the cut
                # advances two seconds relative to the project.
                frame(row,8000)
                outcomes=[]
                started=clock()
                from contextlib import nullcontext
                with rec.span('save',authority.client.revision) if rec else nullcontext() as save_trace:
                    follow.update(save_trace=save_trace, save_ns=round(started*1e9))
                    page.project_controller.save(on_finished=lambda path,error:outcomes.append((path,error)))
                follow['save_dispatch_ms']=round((clock()-started)*1000,3)
                while not outcomes and clock()-started<45:
                    pump(10)
                if not outcomes or outcomes[0][1]:
                    from twobyteasr.projects.document_read import read_fields
                    from twobyteasr.projects.unified_projection import _VIEW
                    from twobyteasr.projects.studio_revisions import EDIT_JOURNAL_KEY
                    check=authority.client.request('studio_snapshot')
                    for bank in ('studio_state','generation_metadata'):
                        actual=read_fields(page.project,bank)
                        remote=check[bank]
                        other=(set(actual)|set(remote))-{EDIT_JOURNAL_KEY}
                        if bank=='studio_state':
                            other-=_VIEW
                        print('uncommitted fields',bank,[k for k in sorted(other) if
                              k not in actual or k not in remote or actual[k]!=remote[k]],flush=True)
                    raise RuntimeError(str(outcomes))
                follow['durable_ms']=round((clock()-started)*1000,3)
                follow['save_phases']=getattr(page,'_last_save_timeline',{}).get('phases',{})
                with Path(outcomes[0][0]).open('rb') as f:
                    follow['incremental']=f.read(8)==b'2BYTES01'
                started=clock()
                exported=export_project_snapshot(page.project,render_only=True)
                follow['export_snapshot_ms']=round((clock()-started)*1000,3)
                assert exported.video_tracks[0].clips[0].source_in_ms==2000
                row=measure("undo_after",lambda:QTest.keyClick(t,Qt.Key_Z,ctrl),-1)
                snapshot(row,None)
                started=clock()
                follow['reopen_ns']=round(started*1e9)
                copy=load_project(project,apply_annotations=False)
                bind_studio_reader(copy)
                try:
                    reloaded=bind(copy)
                    assert reloaded.head==saved_head
                    assert reloaded.client.request('get',id='video:v0')['source']==2000
                    follow['reopen_ms']=round((clock()-started)*1000,3)
                    follow['bytes']=project.stat().st_size
                    reloaded.checkout(report['rust_open']['head'])
                    assert reloaded.client.request('get',id='video:v0')['source']==0
                finally:
                    release(copy)
                follow["history_verified"]=True
            if lab and os.getenv('STUDIO_EXTENDED')=='1':
                from performance_lab.actions import extra
                op = 'extended'
                save()
                extra(page,measure,pump,view,player,media(),report,rec,app)
        report["completed"] = True
    except BaseException:
        report["exception"] = traceback.format_exc()
        raise
    finally:
        gc.callbacks.remove(collect)
        if probe:
            probe.close()
        tick.stop()
        report['gaps']=gaps
        save()
        if window:
            window.hide()
        if document:
            try:
                if window:
                    window.player.close_player()
            finally:
                if client:
                    client.close()
        elif page:
            page.close_page()
            if args.mode=='unified' and 'authority' in locals():
                authority.close()
                assert authority.client.proc.poll() == 0
        if window:
            window.deleteLater()
            pump(120)
        save()
        if rec:
            if rec.detailed:
                restore()
            rec.close()
            export(rec.ring,out/'diagnostic.zip')
        if errors and report.get('completed'):
            report['completed']=False
            save()
            raise RuntimeError(errors[:5])
    if errors:
        raise RuntimeError(errors[:5])


def supervise(args, size, movie):
    """Run serially, with a private profile, project copy and kill-on-close Job."""
    import win32api
    import win32con
    import win32job as job

    out = args.output / size
    if shutil.disk_usage(args.output).free < 4*1024**3:
        raise RuntimeError("Insufficient disk space")
    (out/"fixture").mkdir(parents=True)
    project=fixture(movie,*CASES[size])
    if size=='M':
        project['audio_tracks'].append(dict(id='A2',name='BGM',clips=[
            dict(id='bed',asset_id='src',source_in_ms=0,source_out_ms=10000,
                 timeline_in_ms=19977310,timeline_out_ms=19987310)]))
    (out/"fixture/test.2byteproj").write_text(json.dumps(project), encoding="utf-8")
    env = os.environ.copy()
    for key in ("TWOBYTE_TIMELINE_DLL", "TWOBYTE_TIMELINE_SHADOW", "TWOBYTE_DOCUMENT_EXE", "PYTHONPATH"):
        env.pop(key, None)
    for key, folder in (("LOCALAPPDATA", "local"), ("APPDATA", "roaming"), ("TEMP", "temp"),
                        ("TMP", "temp"), ("2BYTEASR_USER_DATA_ROOT", "data"), ("HOME", "home"),
                        ("USERPROFILE", "home"), ("XDG_CACHE_HOME", "cache")):
        location = out/"profile"/folder
        location.mkdir(parents=True, exist_ok=True)
        env[key] = str(location)
    env.update(QT_QPA_PLATFORM="windows", TWOBYTEASR_MPV=str(args.mpv), PYTHONDONTWRITEBYTECODE="1",
               **{"2BYTEASR_DISABLE_DRIVE_SCAN": "1", "2BYTEASR_INSTALL_ROOT": str(args.tree)})
    cmd = [sys.executable, "-I", "-B", "-X", "utf8", str(SCRIPT), "--tree", str(args.tree),
           "--mode", args.mode, "--output", str(args.output), "--size", size, "--child",
           "--repeat", str(args.repeat), "--mpv", str(args.mpv)]
    if args.dll:
        env["TWOBYTE_TIMELINE_DLL"] = str(args.dll)
        cmd.extend(["--dll", str(args.dll)])
    if args.worker:
        cmd.extend(["--worker", str(args.worker)])
    print(size, out, flush=True)
    handle = job.CreateJobObject(None, "")
    key = job.JobObjectExtendedLimitInformation
    limits = job.QueryInformationJobObject(handle, key)
    limits["BasicLimitInformation"]["LimitFlags"] |= job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    job.SetInformationJobObject(handle, key, limits)
    with (out/"process.log").open("wb") as log, subprocess.Popen(
            cmd, cwd=out, env=env, stdin=subprocess.PIPE, stdout=log, stderr=subprocess.STDOUT,
            creationflags=subprocess.CREATE_NO_WINDOW) as proc:
        try:
            child = win32api.OpenProcess(win32con.PROCESS_SET_QUOTA | win32con.PROCESS_TERMINATE, False, proc.pid)
            try:
                job.AssignProcessToJobObject(handle, child)
            finally:
                child.Close()
            proc.stdin.write(b"start\n")
            proc.stdin.close()
            if os.getenv("TWOBYTE_STALL_TRACE") == "1":
                from studio_stall_probe import wait_with_samples
                code = wait_with_samples(proc, out, 300)
            else:
                code = proc.wait(timeout=300)
            if code:
                raise RuntimeError(f"Exit {proc.returncode}, see {out/'process.log'}")
        finally:
            handle.Close()
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=5)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tree", type=Path, required=True)
    parser.add_argument("--mode", choices=("python", "document","unified"), required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--worker", type=Path)
    parser.add_argument("--dll", type=Path)
    parser.add_argument("--mpv", type=Path, default=ROOT/"tools/mpv/mpv.exe")
    parser.add_argument("--size", nargs="+", choices=CASES, default=["A"])
    parser.add_argument("--repeat", type=int, choices=range(1, 101), default=2)
    parser.add_argument("--child", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.child and sys.stdin.buffer.readline() != b"start\n":
        raise RuntimeError("Supervisor did not assign a Job")
    if (args.mode != "python") != bool(args.worker) or (args.dll and args.worker):
        parser.error("Use --worker only and always for document, --dll only for Python Studio")
    if len(set(args.size)) != len(args.size):
        parser.error("Pass each size once")
    for key in ("tree", "worker", "dll", "mpv"):
        if value := getattr(args, key):
            setattr(args, key, value.resolve(strict=True))
    args.output = args.output.resolve()
    if TEMP not in args.output.parents or args.output.is_relative_to(args.tree) or TEMP.is_relative_to(args.tree):
        parser.error("Use a new directory under tmp/rust4 outside the archive")
    if not (args.tree/"twobyteasr/__init__.py").is_file():
        parser.error("Point --tree at the archive root containing twobyteasr")
    if args.child:
        run(args, args.size[0])
        return
    args.output.mkdir(parents=True, exist_ok=False)
    movie = media()
    failed = []
    for size in args.size:
        try:
            supervise(args, size, movie)
        except (RuntimeError, subprocess.TimeoutExpired) as exc:
            print(str(exc), flush=True)
            failed.append(size)
    if failed:
        raise SystemExit(f"Failed sizes {failed}")
    print("PASS")


if __name__ == "__main__":
    main()
