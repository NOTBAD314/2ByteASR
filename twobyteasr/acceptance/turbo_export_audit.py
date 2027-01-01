"""Real Studio export of an isolated, edited test film on a Windows desktop."""
import json
import os
from pathlib import Path
import sys
import time
import traceback


def start(window, output):
    from PySide6.QtCore import QTimer
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    from .studio_acceptance_audit import require

    result = dict(passed=False, frozen=bool(getattr(sys, 'frozen', False)), pid=os.getpid(), executable=sys.executable)

    def write():
        (output / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str), 'utf8')

    def wait(condition, stage, timeout=60):
        result['stage'] = stage
        write()
        deadline = time.monotonic() + timeout
        while not condition():
            if time.monotonic() > deadline:
                raise TimeoutError(stage)
            QTest.qWait(30)

    def choose(control, value):
        index = control.findData(value)
        require(index >= 0, f'{value} unavailable')
        control.setCurrentIndex(index)

    def run():
        try:
            require(Path(os.environ['TWOBYTEASR_TEST_ROOT']).resolve() == output, 'test root')
            require(Path(os.environ['2BYTEASR_USER_DATA_ROOT']).resolve().is_relative_to(output), 'profile')
            wait(lambda: window.built_page('studio') and window.studio_page.project and window.studio_page._readiness.ready,
                 'project ready')
            page = window.studio_page
            page.video.set_paused(True)
            clips = page.project.video_tracks[0].clips
            result['clips'] = len(clips)
            require(len(clips) > 4 and any(c.transform.scale_x > 1 for c in clips), 'edited footage with zoom')
            page.studio_render_button.click()
            wait(lambda: page.export_workspace is not None, 'export workspace')
            w = page.export_workspace
            wait(lambda: w._capabilities is not None, 'encoders')
            w.directory.setText(str(output))
            w.filename.setText('turbo')
            choose(w.extension, 'mp4')
            choose(w.codec, 'h264')
            choose(w.encoder, 'h264_nvenc')
            choose(w.encoder_preset, 'turbo')
            choose(w.parallel_segments, 4)
            choose(w.fps, 60.)
            QTest.qWait(300)
            destination = Path(w.export_target().full_path).resolve()
            require(destination.parent == output and not destination.exists(), 'fresh destination')
            require(w.isVisible() and w.export_button.isEnabled(), 'export controls')
            require(w.grab().save(str(output / 'settings.png')), 'settings screenshot')
            result['destination'] = str(destination)
            w.export_button.click()
            wait(lambda: not w._running, 'export', 180)
            QTest.qWait(350)
            require(w.grab().save(str(output / 'finished.png')), 'completion screenshot')
            require(destination.is_file() and w.pages.currentWidget() is w.success_page, str(w._last_failure))
            job = w._last_job
            result.update(encoder=job.settings.encoder, preset=job.settings.preset)
            require(job.settings.encoder == 'h264_nvenc' and job.settings.preset == 'p2', 'turbo preset')
            log = (Path(job.export_context['diagnostics_path']) / 'processes.jsonl').resolve(strict=True)
            require(log.is_relative_to(output), 'expected diagnostics within this private profile')
            result['log'] = str(log)
            events = [json.loads(line) for line in log.read_text('utf8').splitlines()]
            stats = [event['payload'] for event in events if event.get('event') == 'static_cuda']
            require(len(stats) == 1 and stats[0].get('lanes') == 4 and stats[0].get('processes') == 2,
                    'expected one completed four-lane, two-process encode')
            result['stats'] = stats[0]
            result['passed'] = True
            page._close_export_workspace()
        except Exception:
            result['error'] = traceback.format_exc()
        write()
        window.close()
        QTimer.singleShot(500, QApplication.instance().quit)

    def shutdown():
        result['gui_shutdown'] = True
        write()

    QApplication.instance().aboutToQuit.connect(shutdown)
    write()
    QTimer.singleShot(250, run)
