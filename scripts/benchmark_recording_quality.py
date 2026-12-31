"""Run inside a new, isolated directory. Supply copies of the project and report."""
import argparse
import json
import os
from pathlib import Path
import shutil
import sys
import time
import gc
from collections import Counter, defaultdict


def _trace_attachments(metrics):
    import traceback
    from twobyteasr.projects import recognition_evidence_store as evidence
    original = evidence.read_field
    def read(folder, ref):
        frames = traceback.extract_stack(limit=14)
        metrics["attachment_reads"].append({
            "file": ref["file"],
            "stack": [f"{Path(f.filename).name}:{f.lineno}" for f in frames[:-1]],
        })
        return original(folder, ref)
    evidence.read_field = read


def _memory_probe(observer):
    """Accumulate complete synchronous observer calls, including the off path."""
    samples = []
    def timed(call):
        def wrap(*args, **kwargs):
            before = time.perf_counter_ns()
            try:
                return call(*args, **kwargs)
            finally:
                samples.append((time.perf_counter_ns()-before)/1e6)
        return wrap
    for name in ("prepare", "commit", "move"):
        setattr(observer, name, timed(getattr(observer, name)))
    return samples


def _stages(page, app, metrics, wait, count, do_edit, do_split, *, do_delete=None, routes=None):
    """Measure native Qt clicks, the IPC actor and endpoint observations separately."""
    from unittest.mock import patch
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from twobyteasr.playback.studio_mpv import _MpvCommandActor
    clock = time.perf_counter
    controller = page.video.controller
    actor = controller._actor
    original = _MpvCommandActor._exchange_on_pipe
    observe = _MpvCommandActor._remember_property
    current = None

    def mark(row, name, stamp=None):
        row.setdefault(name, round(((stamp or clock()) - start)*1000, 2))

    def send(self, command, **kwargs):
        row = current if self is actor else None
        playing = row is not None and list(command) == ["set_property", "pause", False]
        if playing:
            mark(row, "command")
            request = getattr(self,"_active_request",None)
            if request is not None and request.submitted_at>=start:
                mark(row,"enqueued",request.submitted_at)
                row["queue_ms"]=round((clock()-request.submitted_at)*1000,2)
        if row is not None and command[0] in ("loadfile", "seek", "sub-add", "vf"):
            row["commands"].append(command[0])
        result = original(self, command, **kwargs)
        if playing:
            mark(row, "ack")
        return result

    def remember(self, name, value, **kwargs):
        observe(self, name, value, **kwargs)
        row = current if self is actor else None
        if row is None or "command" not in row or not isinstance(value, (int, float)):
            return
        if name == "time-pos":
            state = self.properties()
            if not state.get("seeking") and not state.get("pause") and state.get("video-frame-info"):
                # The first load can change from source time to project time.
                # Require advancing observations in the new domain.
                if "loadfile" in row["commands"]:
                    initial = row.setdefault("_initial", value)
                else:
                    initial = pos
                if initial is not None and value > initial:
                    mark(row, "vo_clock")

    def pressed():
        if current is not None:
            mark(current, "gui")

    def progress():
        row = current
        if "command" in row and not page.video._paused and page.timeline.playhead_ms > head:
            mark(row, "playhead")
        state = page.audio_engine.telemetry_snapshot()
        stamp = state.get("clock_perf_counter_ts", 0)
        if (stamp and stamp >= start and not state.get("paused", True)
                and (state.get("ring_generation") != ring or state.get("processed_us", 0) > processed)
                and state.get("sink_consumed_bytes", 0) > 0 and state.get("processed_us", 0) > 0):
            mark(row, "endpoint", stamp)
        return all(k in row for k in ("playhead", "endpoint", "vo_clock", "ack"))

    def submitted(payload):
        if current is not None and isinstance(payload, dict):
            current["audio_submit"].append({
                "ms":round((clock()-start)*1000,2),
                "paused":bool(payload.get("paused")), "project_pcm":bool(payload.get("project_pcm")),
                "edl_pause_id":payload.get("edl_pause_id")})
    page.audio_engine._sync_call.connect(submitted)
    page.play_button.pressed.connect(pressed)
    try:
        with patch.object(_MpvCommandActor, "_exchange_on_pipe", send), patch.object(
                _MpvCommandActor, "_remember_property", remember):
            paths = routes or (["first_after_seek", "resume", "edit", "split", "seek"] + ["warm"]*count)
            for route in paths:
                if route == "edit":
                    do_edit()
                elif route == "split":
                    do_split()
                elif route == "delete":
                    do_delete()
                elif route == "restore":
                    page.showMinimized()
                    QTest.qWait(80)
                    page.showNormal()
                    app.processEvents()
                elif route == "seek":
                    page._seek(page.timeline.playhead_ms/1000 + 1)
                pos = controller.observed_property("time-pos")
                head = page.timeline.playhead_ms
                prior = page.audio_engine.telemetry_snapshot()
                ring, processed = prior.get("ring_generation"), prior.get("processed_us", 0)
                row = dict(route=route, commands=[], audio_submit=[], prior_state=prior.get("state"),
                           prior_ack=prior.get("edl_pause_id"))
                metrics["transport"].append(row)
                assert page.play_button.isEnabled() and page.video._paused
                start = clock()
                current = row
                QTest.mouseClick(page.play_button, Qt.LeftButton)
                wait(lambda: not page.video._paused, 3)
                app.processEvents()
                mark(row, "local")
                try:
                    wait(progress, .75)
                except TimeoutError:
                    row["partial"] = True
                current = None
                row.pop("_initial", None)
                print(row, flush=True)
                QTest.mouseClick(page.play_button, Qt.LeftButton)
                wait(lambda: page.video._paused, 3)
                QTest.qWait(155)
                if route in ("edit", "split", "delete"):
                    page.undo_stack.undo()
                    app.processEvents()
    finally:
        page.play_button.pressed.disconnect(pressed)
        page.audio_engine._sync_call.disconnect(submitted)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path)
    parser.add_argument("report", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--samples", type=int, default=10)
    parser.add_argument("--profile", action="store_true", help="extra profiling round, separate from timings")
    parser.add_argument("--stages", type=int, default=0, help="extra warm clicks plus five distinct transport routes")
    parser.add_argument("--journal-mode",choices=("native","legacy","python"))
    parser.add_argument("--extra-transport",action="store_true",help="also sample cold, after delete and restore")
    parser.add_argument("--memory-mode", choices=("off", "observe", "suggest", "auto"))
    parser.add_argument("--panels", action="store_true", help="time inspector style/motion page paints")
    parser.add_argument("--structural", type=int, default=3, help="structural operations, up to --samples")
    parser.add_argument("--evidence-probe", action="store_true", help="exercise a real range journal on the isolated copy")
    parser.add_argument("--synthetic-runs", action="store_true", help="add a sentinel attachment to the probe copy only")
    parser.add_argument("--interaction-only", action="store_true", help="skip full save and structural round")
    parser.add_argument("--baseline", type=Path, help="measurements.json from the same project and setup")
    parser.add_argument("--legacy-checks", action="store_true",
                        help="replay phase 5's retained reload and full editable-row walks")
    parser.add_argument("--trace-heap", action="store_true", help="separate GC and callback CPU/wall costs")
    parser.add_argument("--trace-ass", action="store_true", help="include ASS actor telemetry when available")
    args = parser.parse_args()
    if not 2 <= args.samples <= 40:
        parser.error("choose 2 to 40 samples")
    if not 0 <= args.stages <= 40 or not 1 <= args.structural <= 40:
        parser.error("choose up to 40 stage / structural samples")
    if args.synthetic_runs and not args.evidence_probe:
        parser.error("--synthetic-runs requires --evidence-probe")
    if args.journal_mode:
        os.environ["TUBAI_JOURNAL_MODE"]=args.journal_mode
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    os.environ.update(TWOBYTEASR_TEST_ROOT=str(out), LOCALAPPDATA=str(out),
                      **{"2BYTEASR_USER_DATA_ROOT": str(out)})
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    path = out / "test.2byteproj"
    shutil.copyfile(args.project, path)
    for file in args.project.parent.glob("recognition_evidence.*.json.gz"):
        shutil.copyfile(file, out / file.name)
    shutil.copyfile(args.report, out / "sample_字幕任务报告.json")
    import psutil
    from PySide6.QtWidgets import QApplication
    from PySide6.QtCore import QObject, QEvent, QTimer
    from PySide6.QtTest import QTest
    from twobyteasr.recognition.recognition_history import RecognitionHistoryPage
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    from twobyteasr.projects.document_read import read_cues, read_cue_by_id, read_records_only
    from twobyteasr.projects.studio_save import capture_manual_save
    from twobyteasr.projects.studio_project import load_project
    from twobyteasr.projects.persistence_queue import queue_for
    app = QApplication.instance() or QApplication([])
    assert app.platformName() == "windows"
    from twobyteasr.diagnostics.editor_diagnostics import install_gui
    from twobyteasr.playback.playback_gc_budget import install_gui_thread_collector
    from twobyteasr.app.ui import apply_application_theme
    install_gui(app)
    collector = install_gui_thread_collector(app)
    assert collector is not None and collector.active
    apply_application_theme(app)
    metrics = defaultdict(list)
    clock = time.perf_counter
    if args.memory_mode:
        from twobyteasr.glossary.adaptive_memory import path_for_memory
        from twobyteasr.glossary.adaptive_service import engine
        if not path_for_memory().resolve().is_relative_to(out):
            raise ValueError("memory data root is not isolated")
        service = engine()
        service.submit("configure", dict(mode=args.memory_mode, learn=True)).result(timeout=3)
        assert service.config['mode'] == args.memory_mode
        metrics["memory_mode"] = service.config['mode']
    if args.evidence_probe:
        from twobyteasr.projects import recognition_evidence_store as evidence
        payload = json.loads(path.read_bytes())
        refs = payload[evidence.KEY]['fields']
        if args.synthetic_runs:
            assert 'independent_asr_runs' not in refs and 'independent_asr_runs' not in payload['generation_metadata']
            refs['independent_asr_runs'] = evidence.write_blob(out, [{'test': 'probe'*25000}])
            path.write_bytes(json.dumps(payload, ensure_ascii=False, separators=(',', ':')).encode())
            metrics['synthetic_runs'] = True
        metrics['fields'] = {v['file']: k for k, v in refs.items()}
        del payload
        _trace_attachments(metrics)
    current = None
    def collect(phase, info):
        if phase == "start":
            collect.since = clock()
        elif hasattr(collect, "since") and current is not None:
            current["gc"].append([info["generation"],round((clock()-collect.since)*1000,3)])
        if info['generation'] != 2:
            return
        if phase == 'start':
            collect.started = clock()
        elif hasattr(collect, 'started'):
            metrics["gc_full"].append(dict(ms=round((clock()-collect.started)*1000, 2),
                                          collected=info["collected"], uncollectable=info["uncollectable"]))
    gc.callbacks.append(collect)
    gaps = []
    last = clock()

    def beat():
        nonlocal last
        current = clock()
        gaps.append(round(1000*(current-last), 2))
        last = current

    timer = QTimer()
    timer.timeout.connect(beat)
    timer.start(10)
    actions = []  # Keep out of repeated measurements.json writes until the end.
    heap = None

    def phase(name):
        if heap is not None:
            heap.action(name, page)

    def wait(condition, seconds=30):
        until = clock()+seconds
        while not condition():
            if clock() > until:
                raise TimeoutError(condition)
            app.processEvents()
            time.sleep(.004)

    def record(key, start):
        ended = clock()
        metrics[key].append(round((ended-start)*1000, 2))
        actions.append(dict(action=key, start=start, end=ended))
        phase("idle")
        print(key, metrics[key][-1], flush=True)
        (out/"measurements.json").write_text(json.dumps(metrics))

    s = clock()
    history = RecognitionHistoryPage(out, async_scan=True, index_path=out/"index.json")
    history.resize(1100, 700)
    history.show()
    wait(lambda: history._cards and history._cards[0].isVisible())
    app.processEvents()
    record("history_first_card", s)
    history.hide()
    page = SubtitleStudioPage()
    if args.trace_ass:
        page.ass_failed_signal.connect(lambda generation, message:
            print("ASS_FAILED", generation, str(message)[:220], flush=True))
    page.resize(1450, 900)
    page.show()
    QTest.qWait(120)
    if args.trace_heap:
        from scripts.probe_stage6_gc import GcTrace
        heap = GcTrace().start()
    phase("open")
    ready = []
    s_cpu = time.thread_time()
    s = clock()
    page.open_project(path, on_ready=lambda: ready.append(True))
    try:
        wait(lambda: ready and page.cue_model.rowCount(), 60)
        app.processEvents()
        metrics["ready_cpu"].append(round((time.thread_time()-s_cpu)*1000, 2))
        record("ready", s)
        from twobyteasr.projects.project_read_cache import stats
        metrics["reader"]=stats().get("last_large_read",{})
        if args.journal_mode:
            backend={"native":"rust","python":"python","legacy":"legacy"}[args.journal_mode]
            assert metrics["reader"].get("journal",{}).get("backend")==backend,metrics["reader"]
            if backend!="legacy":
                assert metrics["reader"]["detached_nodes"]>0
        if args.extra_transport:
            wait(lambda: page.video.controller and page.play_button.isEnabled(), 5)
            _stages(page,app,metrics,wait,0,None,None,routes=["cold"])
        QTest.qWait(450)
        p = page.project
        rows = read_cues(p)
        count = len(rows)
        targets = [(rows[j].id, rows[j].text, rows[j].start_ms)
                   for j in range(count//3, count//3+args.samples)]
        print("cues", count, "legacy", vars(p)["_formal_owner"].legacy, flush=True)
        metrics['cue_count'] = count
        paints = []

        class Probe(QObject):
            def eventFilter(self, receiver, event):
                if event.type() == QEvent.Paint:
                    paints.append(receiver)
                    if current is not None:
                        current["paints"].append(["timeline" if receiver is page.timeline else "table",
                                                  round((clock()-current["t"])*1000, 3)])
                return False

        probe = Probe(page)
        page.timeline.installEventFilter(probe)
        page.cue_table.viewport().installEventFilter(probe)
        if args.memory_mode:
            observer = page.undo_stack.memory_observer
            assert observer is not None and observer.service is service
            observer_samples = _memory_probe(observer)

        model_signals = Counter()
        for signal in ("dataChanged", "modelReset", "rowsInserted", "rowsRemoved"):
            def changed_rows(*_args, _signal=signal):
                model_signals[_signal] += 1
            getattr(page.cue_model,signal).connect(changed_rows)

        def measure(key, action):
            nonlocal current
            phase(key)
            paints.clear()
            prior = model_signals.copy()
            old_revision = page.session.runtime.revision
            old_video = getattr(page, "_video_composition_generation", 0)
            old_maps = getattr(page.session.runtime, "playback_plan_builds", 0)
            if args.memory_mode:
                observer_samples.clear()
            current = dict(action=key, gc=[], paints=[], t=clock())
            start = clock()
            cpu = time.thread_time()
            action()
            current["command_ms"] = round((clock()-start)*1000, 3)
            app.processEvents()
            current["pump1_ms"] = round((clock()-start)*1000, 3)
            target = page.timeline if key in ("scroll", "zoom", "seek_ui") else page.cue_table.viewport()
            if target not in paints:
                wait(lambda: target in paints, .7)
            app.processEvents()
            current["end_ms"] = round((clock()-start)*1000,3)
            current.pop("t")
            metrics["phases"].append(current)
            current = None
            metrics[key+"_cpu"].append(round((time.thread_time()-cpu)*1000, 2))
            metrics["signals_"+key].append(dict(model_signals-prior,
                  revision=page.session.runtime.revision-old_revision,
                  media=getattr(page,"_video_composition_generation",0)-old_video,
                  maps=getattr(page.session.runtime,"playback_plan_builds",0)-old_maps,
                  paints=len(paints)))
            if args.memory_mode:
                metrics[key+"_memory_ms"].append(round(sum(observer_samples), 5))
                metrics[key+"_memory_calls"].append(len(observer_samples))
            record(key, start)

        page.select_cue(targets[0][0])
        QTest.qWait(250)
        page.screen().grabWindow(int(page.winId())).save(str(out/"studio.png"))
        if args.evidence_probe:
            from twobyteasr.recognition.range_recognition import RangePayload, splice_range, history_entry
            from twobyteasr.timeline.range_replace import ReplaceRangeCuesCommand
            from twobyteasr.projects.studio_project import StudioCue
            original = rows[count//3]
            start, end = original.start_ms, original.end_ms
            replacement = StudioCue("probe-id", start, end, "局部写回验证", original.speaker_id)
            metrics['reads_at_ready'] = len(metrics["attachment_reads"])
            s = clock()
            plan = splice_range(p, (start, end), RangePayload(start, end, cues=[replacement]),
                                foreign_speakers=False)
            page.undo_stack.push(ReplaceRangeCuesCommand(p, plan, history_entry(plan)))
            app.processEvents()
            assert any(row.text == replacement.text for row in read_cues(p))
            record("range_apply", s)
            page.undo_stack.undo()
            app.processEvents()
            assert read_cue_by_id(p, original.id).text == original.text
            page.undo_stack.redo()
            app.processEvents()
            assert any(row.text == replacement.text for row in read_cues(p))
            record("range_roundtrip", s)
            if 'independent_asr_runs' in refs:
                assert all(r['file'] != refs['independent_asr_runs']['file'] for r in metrics['attachment_reads'])
            return
        gaps.clear()
        for i, (key, text, pos) in enumerate(targets):
            if i:
                measure("select", lambda: page.select_cue(key))
            assert page.selected_cue_id == key
            measure("edit", lambda: page.cue_controller.set_text(key, text+"改"))
            assert read_cue_by_id(p, key).text == text+"改"
            measure("undo", page.undo_stack.undo)
            assert read_cue_by_id(p, key).text == text
            measure("redo", page.undo_stack.redo)
            assert read_cue_by_id(p, key).text == text+"改"
            measure("zoom", lambda: page._zoom_timeline(1.25 if i%2 else .8))
            measure("scroll", lambda: page.timeline.set_visible_window(
                page.timeline.visible_start_ms+250, page.timeline.visible_duration_ms))
            phase("capture")
            s = clock()
            capture_manual_save(page, p, i)
            record("capture", s)
            metrics["rss"].append(psutil.Process().memory_info().rss)
            QTest.qWait(25)
        metrics["collections"] = list(collector.collections)
        metrics["edit_timer_gaps"] = list(gaps)
        if args.memory_mode:
            summary = service.submit("summary").result(timeout=3)
            metrics["memory_counts"] = {k: v for k, v in summary.items() if isinstance(v, int)}
            metrics["memory_observer_errors"] = observer.errors
            metrics["memory_failures"] = service.failures
            metrics["memory_dropped"] = service.dropped
        for key, text, pos in targets[:3]:
            start = clock()
            measure("seek_ui", lambda: page._seek(pos/1000))
            def observed():
                frame = page.video.controller.observed_frame()
                return frame.get("status") == "ready" and (frame.get("command_ack_at") or 0) >= start
            try:
                wait(observed, 2)
                frame = page.video.controller.observed_frame()
                metrics["mpv_ready"].append(round((frame["queried_at"]-start)*1000, 2))
            except TimeoutError:
                metrics["mpv_missing"].append(pos)
        from twobyteasr.timeline.studio_commands import split_cue_command, delete_cues_command, merge_cues_command
        changed = page.cue_controller.model_changed
        if args.stages:
            row = read_cue_by_id(p, key)
            mid = (row.start_ms+row.end_ms)//2
            _stages(page, app, metrics, wait, args.stages,
                    lambda: page.cue_controller.set_text(key, row.text+"测"),
                    lambda: page.undo_stack.push(split_cue_command(p, key, mid, text, "改", changed)))
        for _ in range(3):
            for paused in (False, True):
                phase("pause" if paused else "play")
                before = clock()
                page._toggle_playback()
                wait(lambda: page.video._paused == paused, 3)
                app.processEvents()
                record("pause" if paused else "play", before)
                QTest.qWait(260)
        if args.extra_transport:
            _stages(page,app,metrics,wait,0,None,None,
                    do_delete=lambda:page.undo_stack.push(delete_cues_command(p,[key],changed)),
                    routes=["delete","restore"])
        if args.profile:
            import cProfile
            # The stack top may still be a mergeable edit for the last
            # command. Profile a separate row without merging into it.
            key, text, pos = targets[0]
            before_profile = read_cue_by_id(p, key).text
            for name, action in (
                ("select", lambda: page.select_cue(targets[0][0])),
                ("zoom", lambda: page._zoom_timeline(.8)),
                ("scroll", lambda: page.timeline.set_visible_window(
                    page.timeline.visible_start_ms+250, page.timeline.visible_duration_ms)),
                ("edit", lambda: page.cue_controller.set_text(key, text+"临")),
                ("undo", page.undo_stack.undo),
            ):
                profiler = cProfile.Profile()
                profiler.enable()
                for _ in range(3):
                    action()
                    app.processEvents()
                    app.processEvents()
                    if name == "edit":
                        page.undo_stack.undo()
                    elif name == "undo":
                        page.undo_stack.redo()
                    elif name == "select":
                        page.select_cue(targets[1][0])
                    app.processEvents()
                profiler.disable()
                profiler.dump_stats(out/f"{name}.prof")
            assert read_cue_by_id(p, key).text == before_profile
            objects = gc.get_objects()
            metrics["gc_types"] = Counter(type(obj).__name__ for obj in objects).most_common(20)
            metrics["gc_large_lists"] = sorted((len(obj) for obj in objects if type(obj) is list
                                              and len(obj) >= 1000), reverse=True)[:20]
            del objects
        if args.panels:
            for i in range(args.samples):
                tab = 2 if page.context_drawer.currentIndex() == 1 else 1
                target = page.context_drawer.widget(tab)
                target.installEventFilter(probe)
                paints.clear()
                phase("inspector")
                cpu = time.thread_time()
                s = clock()
                page._toggle_drawer(tab)
                metrics["panel_calls"].append([tab, round((clock()-s)*1000,3)])
                wait(lambda: target.isVisible() and target in paints, 2)
                app.processEvents()
                metrics["inspector_cpu"].append(round((time.thread_time()-cpu)*1000, 2))
                record("inspector", s)
                target.removeEventFilter(probe)
            page.screen().grabWindow(int(page.winId())).save(str(out/"inspector.png"))
        if args.interaction_only:
            return
        phase("save_complete")
        s = clock()
        page.save()
        wait(lambda: not queue_for(page).busy, 40)
        record("save_complete", s)
        receipt = queue_for(page).last_formal
        if receipt:
            metrics["writer"] = receipt.phases
        phase("reload")
        reload_start = clock()
        saved = load_project(path)
        assert len(saved.cues) == count
        by_id = {row.id: row.text for row in saved.cues}
        assert all(by_id[key] == text+"改" for key, text, _ in targets)
        metrics["peak_bytes"] = [psutil.Process().memory_info().peak_wset]
        record("save_and_reload", s)
        actions.append(dict(action="reload", start=reload_start, end=actions[-1]["end"]))
        if not args.legacy_checks:
            del saved, by_id
        # The four asserted fields are already present in immutable records.
        # Materialising style and per-word proof for each comparison was
        # perturbing subsequent operations well outside their timed regions.
        verify_rows = read_cues if args.legacy_checks else read_records_only
        for key, text, pos in targets[:args.structural]:
            phase("verify_before")
            check_start = clock()
            structural_cue = read_cue_by_id(p, key)
            before = [(c.id, c.text, c.start_ms, c.end_ms) for c in verify_rows(p)]
            ix = next(i for i, c in enumerate(before) if c[0] == key)
            mid = (structural_cue.start_ms+structural_cue.end_ms)//2
            actions.append(dict(action="verify_before", start=check_start, end=clock()))
            def push(command):
                page.undo_stack.push(command)
            for action, make, delta in (
                ("split", lambda: split_cue_command(p, key, mid, text, "改", changed), 1),
                ("merge", lambda: merge_cues_command(p, [key, before[ix+1][0]], changed), -1),
                ("delete", lambda: delete_cues_command(p, [key], changed), -1),
            ):
                measure(action, lambda: push(make()))
                phase("verify_undo")
                check_start = clock()
                assert len(read_cues(p)) == count + delta
                page.undo_stack.undo()
                app.processEvents()
                assert [(c.id, c.text, c.start_ms, c.end_ms) for c in verify_rows(p)] == before
                actions.append(dict(action="verify_undo", start=check_start, end=clock()))
        record("roundtrip_verified", s)
        if args.baseline:
            import math
            old = json.loads(args.baseline.read_text("utf8"))
            def p95(values):
                return sorted(values)[math.ceil(.95*len(values))-1]
            slow = []
            for key in ("edit", "select", "undo", "redo", "split", "delete", "merge", "scroll",
                        "zoom", "seek_ui", "play", "pause", "capture", "save_complete", "ready"):
                if len(old[key]) != len(metrics[key]):
                    raise ValueError("different sample count for " + key)
                if p95(metrics[key]) > 1.25*p95(old[key]) + 5:
                    slow.append(key)
            if slow:
                raise SystemExit("review p95 regressions: " + ", ".join(slow))
    finally:
        timer.stop()
        if heap is not None:
            metrics["gc6"] = heap.stop()
        if args.trace_ass:
            telemetry = getattr(getattr(page, "_ass_actor", None), "telemetry", None)
            if callable(telemetry):
                metrics["ass6"] = telemetry()
        metrics["actions6"] = actions
        metrics["legacy_checks"] = args.legacy_checks
        gc.callbacks.remove(collect)
        metrics["peak_bytes"] = [psutil.Process().memory_info().peak_wset]
        (out/"measurements.json").write_text(json.dumps(metrics))
        page.begin_close_page()
        closing = getattr(page, '_close_thread', None)
        if closing is not None:
            wait(lambda: not closing.is_alive(), 18)
        metrics['closed'] = True
        (out/"measurements.json").write_text(json.dumps(metrics))
        collector.stop()
        page.hide()
        app.processEvents()


if __name__ == "__main__":
    main()
