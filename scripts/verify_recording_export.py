"""Short offline export, handoff and cancellation check on a private Windows desktop."""
import argparse
import faulthandler
import json
import os
import shutil
import threading
from pathlib import Path
import subprocess
import sys
import time
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def run(out, *, adopted_only=False, original_poll=False):
    from twobyteasr.test_isolation import install
    install()
    import psutil
    from PySide6.QtWidgets import QApplication, QWidget
    from PySide6.QtCore import QEventLoop, QTimer
    from PySide6.QtTest import QTest
    from shiboken6 import isValid
    from twobyteasr.diagnostics.export_activity import stalled_exports
    from twobyteasr.exports.studio_export_ui import StudioExportWorkspace
    from twobyteasr.exports.studio_render_queue import existing_render_queue
    from twobyteasr.projects.studio_project import project_from_runtime_cues, save_autosave, load_project
    from twobyteasr.system.platform_media import ffmpeg_tool
    app = QApplication([])
    app.setQuitOnLastWindowClosed(False)
    media = out/'sample.mp4'
    ff = str(ffmpeg_tool())

    def command(args):
        return subprocess.check_output([str(v) for v in args], timeout=60, creationflags=subprocess.CREATE_NO_WINDOW)

    command([ff,'-v','error','-f','lavfi','-i','testsrc2=s=1280x720:r=30:d=12','-f','lavfi','-i',
             'sine=frequency=440:sample_rate=48000:duration=12','-c:v','libx264','-preset','ultrafast',
             '-c:a','aac','-shortest',media])
    # Break a single non-key NAL in a private copy. The first FFmpeg exits
    # on a real decoder error, allowing us to fault the fallback separately.
    import av
    damaged = out/'damaged.mp4'
    shutil.copyfile(media, damaged)
    with av.open(str(damaged)) as container:
        video = container.streams.video[0]
        offset = next(p.pos for p in container.demux(video)
                      if p.size and not p.is_keyframe and p.pts*video.time_base > 7)
    with damaged.open('r+b') as file:
        file.seek(offset)
        file.write((0x7FFFFFF0).to_bytes(4, 'big'))
    other = QWidget()
    other.setWindowTitle('Other window')
    other.show()
    beats = []
    timer = QTimer()
    timer.timeout.connect(lambda: beats.append(time.perf_counter()))
    timer.start(20)
    results = {}
    process = psutil.Process()

    def wait(check, timeout=20, *, original_poll=False):
        deadline = time.monotonic()+timeout
        # Let the native event loop schedule worker threads. Keep the old
        # repeated QTest.qWait loop available for direct timing comparisons.
        loop = QEventLoop()
        poll = QTimer()
        poll.setSingleShot(True)
        poll.timeout.connect(loop.quit)
        while not check():
            if time.monotonic()>deadline:
                faulthandler.dump_traceback()
                raise TimeoutError((case, results, stalled_exports()))
            if original_poll:
                QTest.qWait(10)
            else:
                poll.start(10)
                loop.exec()

    def encoding():
        for child in process.children(recursive=True):
            try:
                if child.name().lower() == 'ffmpeg.exe' and '-progress' in child.cmdline():
                    return child
            except psutil.Error:
                continue

    def verify_drained(job, owner, attempts):
        folder = Path(job.export_context['diagnostics_path'])
        lines = [json.loads(line) for line in (folder/'processes.jsonl').read_text('utf8').splitlines()]
        children = [r['payload'] for r in lines if r['event']=='process_started']
        pids = [child['pid'] for child in children if '-progress' in child['argv']]
        assert len(pids) == attempts, (pids, lines[-1])
        assert not any(psutil.pid_exists(child['pid']) for child in children), children
        assert not list(out.glob('.*.partial.*')) and not list(out.glob('.video-composition-*'))
        assert not owner.worker.is_alive() and not encoding() and not stalled_exports()
        prefixes = ('studio-export', 'export-frame-preview', 'advanced-render-', 'streaming-process-',
                    'studio-compose-', 'export-log', 'studio-render-queue')
        leftovers = [t.name for t in threading.enumerate() if t.name.startswith(prefixes)]
        assert not leftovers, leftovers
        return pids

    def registered(job, child):
        # The OS can report the PID before AssignProcessToJobObject. Inject
        # faults only into owned encoders once the process log confirms it.
        log = Path(job.export_context["diagnostics_path"])/"processes.jsonl"
        for line in log.read_text("utf8").splitlines():
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                continue  # A concurrent append has not yet finished.
            if record["event"] == "process_started" and record["payload"]["pid"] == child.pid:
                return True
        return False

    def observe_edits(project):
        # Exercise the production Qt command, journal and storage worker,
        # without starting a second media decoder in this export probe.
        from twobyteasr.glossary.adaptive_service import engine
        from twobyteasr.glossary.adaptive_memory import path_for_memory
        from twobyteasr.studio.history_drawer_ui import HistoryStack
        from twobyteasr.timeline.studio_commands import SetCueFieldsCommand
        expected = path_for_memory()
        assert expected.resolve().is_relative_to(out), (expected.resolve(), out)
        service=engine()
        assert service.path == expected
        # Wait for SQLite creation before resolving the open file on Windows.
        wait(service.ready.done, 3)
        service.ready.result()
        actual = service.path.resolve(strict=True)
        assert actual.is_relative_to(out), (actual, out)
        page=QWidget()
        page.project=project
        stack=HistoryStack(page)
        def lookup(name,*args):
            future=service.submit(name,*args)
            wait(future.done,3)
            return future.result()
        assert lookup("configure",{"learn":True,"mode":"observe"})["mode"]=="observe"
        ids=[c.id for c in project.cues[:2]]
        for key, text in zip(ids,["后续编辑","兔白字幕"]):
            stack.push(SetCueFieldsCommand(project,key,{"text":text},"编辑原文",None))
        assert lookup("summary")["observed"]==2
        rewrite,correction=[lookup("latest",project.project_id,key) for key in ids]
        assert rewrite["vote"]==0 and not rewrite["rule"]
        assert correction["vote"]==1 and correction["target"]=="兔白字幕"
        stack.undo()
        assert lookup("summary")["evidence"]==0
        stack.redo()
        assert lookup("summary")["evidence"]==1 and not stack.memory_observer.errors
        page.close()
        return [rewrite["vote"],correction["vote"]]

    adopted = ('cancel', 'error', 'fallback_error', 'fallback_cancel', 'shutdown')
    cases = ('error',) if original_poll else (adopted if adopted_only else ('handoff', 'front_cancel', 'front_error', *adopted))
    for case in cases:
        fallback = case.startswith('fallback')
        project = project_from_runtime_cues(damaged if fallback else media, [
            SimpleNamespace(cue_id=str(i),start=i+.1,end=i+1.8,text=f'后台压制 {i}',speaker='S00')
            for i in range(0,12,2)])
        if case == 'shutdown':
            project.cues[1].text = '兔白字母'
            from twobyteasr.recognition.recognition_result import media_identity_for_task
            project.generation_metadata["media_identity"]=media_identity_for_task(media)
            project.generation_metadata["language"]={"code":"zh"}
        w = StudioExportWorkspace(project,str(out/'sample.ass'))
        w.resize(1200,850)
        w.show()
        QTest.qWait(300)
        w.directory.setText(str(out))
        w.filename_prefix.setText('')
        w.filename_suffix.setText('')
        w.filename.setText(case)
        for box, value in [(w.extension,'mp4'),(w.codec,'h264'),(w.encoder,'libx264'),
                           (w.rate_control,'crf'),(w.audio,'copy')]:
            box.setCurrentIndex(box.findData(value))
        w._target_changed()
        target = w.export_target().full_path
        w.export_button.click()
        assert w._running, (w._last_failure,w.status.text(),ff)
        wait(lambda: encoding() or not w._running)
        child = encoding()
        assert child, (w._last_failure,w.status.text(),w._progress_payload)
        job = w._last_job
        wait(lambda: registered(job, child), 2)
        owner = w._run_route['owner']
        assert owner.state == 'Running'
        beats.clear()
        if case in adopted:
            worker = w._worker
            original = [c.text for c in project.cues]
            assert w._adopt_foreground()
            queue = existing_render_queue()
            item = queue.summaries()[-1]
            assert item["adopted"] and item["status"] == "Rendering"
            w.release_preview()
            w.close()
            w.deleteLater()
            QTest.qWait(100)
            assert not isValid(w) and owner.state == 'Background'
            if case == "shutdown":
                results["memory_votes"]=observe_edits(project)
            else:
                project.cues[0].text = "后续编辑"
            point = save_autosave(project,base=out/'recovery')
            assert [c.text for c in load_project(point).cues] == [c.text for c in project.cues]
            persisted = queue.store.load(recover=False)[-1].job.export_project_data
            assert [c["text"] for c in persisted["cues"]] == original
            if fallback:
                wait(lambda: (encoding() and not child.is_running()) or not worker.is_alive(), 6)
                retry = encoding()
                assert retry and retry.pid != child.pid and 'pipe:0' in retry.cmdline(), queue.summaries()[-1]
                child = retry
                wait(lambda: registered(job, child), 2)
            assert child.is_running(), queue.summaries()[-1]
            start = time.perf_counter()
            if case == "shutdown":
                QTimer.singleShot(0, app.quit)
                app.exec()
                assert not worker.is_alive()
            elif case.endswith("cancel"):
                assert queue.cancel(item["id"])
            else:
                child.kill()  # Only this probe's own isolated encoder.
            def drained():
                # Retain the original, GIL-heavy fault loop for the reported
                # regression. A newly spawned alternate encoder fails the test.
                if case == 'error':
                    running = encoding()
                    assert not running or running.pid == child.pid
                return not child.is_running() and not worker.is_alive()
            limit = 20 if original_poll else 5
            wait(drained, limit, original_poll=original_poll)
            elapsed = time.perf_counter()-start
            assert elapsed < limit
            row = queue.summaries()[-1]
            expected = "Failed" if case.endswith('error') else "Cancelled"
            assert owner.state == expected, row
            queued = "Interrupted" if case == "shutdown" else expected
            assert row["status"] == row['state'] == queued, row
            assert queue.store.load(recover=False)[-1].status == queued
            assert bool(row["error"]) == (queued in {"Failed", "Interrupted"})
            if case == "shutdown":
                restart = queue.store.load()[-1]
                assert restart.status == "Interrupted" and not restart.restart_error, restart.error
            assert not target.exists()
            pids = verify_drained(job, owner, 2 if fallback else 1)
            assert pids[-1] == child.pid
            assert len(beats)>1
            results[case] = dict(status=row["status"], attempt=owner.state, beats=len(beats), pids=pids, drain_ms=round(elapsed*1000,2),
                max_gap_ms=round(1000*max(b-a for a,b in zip(beats,beats[1:])),2))
            print(case, results[case],flush=True)
            if case == "error":
                # The export page has already been destroyed. The Studio
                # queue button must still open the failed job's actions.
                from PySide6.QtWidgets import QPushButton
                from twobyteasr.exports.background_exports_ui import BackgroundExportButton
                button = BackgroundExportButton(other)
                button.watch.refresh()
                button.adjustSize()
                assert button.isVisible()
                button.click()
                panel = button._panel
                QTest.qWait(100)
                assert panel.isVisible() and item["id"] in panel._row_widgets
                actions = {b.text() for b in panel.findChildren(QPushButton) if b.isVisible()}
                assert {"详情", "重新导出", "移除"} <= actions, actions
                assert panel.grab().save(str(out/"queue.png"))
                panel.close()
            continue
        if case == 'handoff':
            switches = []
            for _ in range(2):
                other.raise_()
                other.activateWindow()
                QTest.qWait(60)
                switches.append(other.isActiveWindow())
                w.showMinimized()
                QTest.qWait(60)
                assert w.isMinimized()
                w.showNormal()
                w.activateWindow()
                QTest.qWait(60)
                assert not w.isMinimized()
                switches.append(w.isActiveWindow())
            results['window_activations'] = switches
            assert all(switches), switches
            wait(lambda: not w.render_preview.pixmap().isNull() or not w._running)
            assert not w.render_preview.pixmap().isNull() and w._running
            # PNG compression is test-only work. Capture the actual pixels
            # here, write them once all UI heartbeat measurements are over.
            restored = w.grab()
            assert not restored.isNull()
            point = save_autosave(project,base=out/'recovery')
            assert child.is_running()
            assert w._adopt_foreground()
            active = stalled_exports()
            assert active["exports"][-1]["recent"][-1] == "background", active
            assert any(p["pid"] == child.pid for p in active["children"]), active
            queue = existing_render_queue()
            progress = []
            def finished():
                row = queue.summaries()[-1]
                progress.append(row['percent'])
                return row['status'] != 'Rendering'
            wait(finished)
            row = queue.summaries()[-1]
            assert row['status']=='Completed' and progress[-1]==100 and len(set(progress))>=2, row
            assert [c.text for c in load_project(point).cues] == [c.text for c in project.cues]
            streams = json.loads(command([ffmpeg_tool('ffprobe'),'-v','error','-show_streams','-of','json',target]))['streams']
            durations = {s['codec_type']:float(s['duration']) for s in streams}
            assert abs(durations['video']-12)<.08 and abs(durations['audio']-durations['video'])<.08
            assert abs(float(streams[0]['start_time'])-float(streams[1]['start_time']))<.08
            command([ff,'-v','error','-xerror','-i',target,'-f','null','-'])
            results['streams'] = durations
            results['distinct_progress'] = len(set(progress))
        else:
            if case=='front_cancel':
                w._cancel_export()
            else:
                child.kill()  # the isolated test's own encoder
            wait(lambda: not w._running)
            assert not target.exists()
            assert w.pages.currentWidget() is (w.setup_page if case=='front_cancel' else w.failure_page)
        wait(lambda: not child.is_running() and not w._worker.is_alive())
        assert len(beats)>1
        assert owner.state == {'handoff':'Completed','front_error':'Failed','front_cancel':'Cancelled'}[case]
        results[case] = {'beats':len(beats),'pids':verify_drained(job,owner,1),'status':owner.state,
                         'max_gap_ms':round(1000*max(b-a for a,b in zip(beats,beats[1:])),2)}
        print(results,flush=True)
        w.release_preview()
        w.close()
        w.deleteLater()
        QTest.qWait(100)
    if 'handoff' in cases:
        assert restored.save(str(out/'restored.png'))
    assert all(results[k]['max_gap_ms']<500 for k in cases), results
    (out/'result.json').write_text(json.dumps(results,indent=2),'utf-8')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--child',action='store_true')
    parser.add_argument('--adopted-only',action='store_true')
    parser.add_argument('--original-poll',action='store_true',
                        help='Diagnose the original QTest poll loop on the reported fault only')
    args=parser.parse_args()
    out=args.output.resolve()
    if 'tmp' not in out.parts:
        parser.error('use a fresh directory below tmp')
    if args.child:
        if os.environ.get('TWOBYTEASR_TEST_ROOT') != str(out):
            parser.error('isolated test root required')
        run(out, adopted_only=args.adopted_only, original_poll=args.original_poll)
    else:
        from isolated_windows_desktop import run_on_desktop
        out.mkdir(parents=True)
        env=dict(os.environ,TWOBYTEASR_TEST_ROOT=str(out),QT_QPA_PLATFORM='windows',PYTHONUTF8='1')
        if "2BYTEASR_INSTALL_ROOT" not in env and ROOT.parent.name == "sources":
            env["2BYTEASR_INSTALL_ROOT"] = str(ROOT.parents[1])
        extra = (['--adopted-only'] if args.adopted_only else []) + (['--original-poll'] if args.original_poll else [])
        code=run_on_desktop([sys.executable,str(Path(__file__).resolve()),'--output',str(out),'--child',*extra],
                            cwd=ROOT,env=env,output=out/'process',timeout=165)
        print((out/'result.json').read_text() if (out/'result.json').exists() else str(out))
        sys.exit(code or int(not (out/'result.json').exists()))
