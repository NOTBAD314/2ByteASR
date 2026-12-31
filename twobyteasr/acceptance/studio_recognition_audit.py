"""Real-window check: a recognition started inside Studio always reaches its end (2026-12-31).

Runs only for ``TWOBYTEASR_ACCEPTANCE_SCENARIO=studio-recognition`` (isolated data;
``scripts/verify_studio_recognition_headed.py``, which plays the cloud service on this computer).
In the real window this scenario:

1. makes a new project, imports the film, cuts it, starts a recognition, presses 查看详细进度 (something
   opens) and cuts once more while it runs: the captions arrive in the open project, the task ends, and
   the saved and reopened project has both;
2. recognizes again with captions there: they are replaced;
3. lets the service fail: the wait ends with the reason and the captions stay;
4. cancels while the service is still working: the wait ends within seconds.

Nothing contacts the network or a paid service.
"""
from __future__ import annotations

import json
import os
import sys
import time
import traceback
from pathlib import Path


def start(window, output: Path):
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication, QDialog, QMessageBox
    from ..system.studio_mode import daily
    from ..timeline.studio_edit_sequence import timeline_duration_ms
    app = QApplication.instance()
    config = json.loads(os.environ['TWOBYTEASR_STUDIO_RECOGNITION'])
    result = dict(checks=[], metrics={}, errors=[], dialogs=[], passed=False, daily=daily(), executable=sys.executable)

    def save_result():
        (output / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str), 'utf-8')

    def check(name, ok, detail=None):
        result['checks'].append(dict(name=name, passed=bool(ok), detail=detail))
        save_result()
        return bool(ok)

    def settle(ms=300):
        end = time.monotonic() + ms / 1000
        while time.monotonic() < end:
            app.processEvents()
            time.sleep(.01)

    def wait_for(predicate, timeout):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            app.processEvents()
            if predicate():
                return True
            time.sleep(.03)
        return False

    def grab(name, widget=None):
        (widget or window).grab().save(str(output / f'{name}.png'))

    def service(mode):
        from urllib.request import urlopen
        urlopen(config['url'] + '/control/' + mode, timeout=5).read()

    def boxes():
        for box in app.topLevelWidgets():
            if isinstance(box, QMessageBox) and box.isVisible():
                accept = next((b for b in box.buttons() if box.buttonRole(b) == QMessageBox.ButtonRole.AcceptRole), None)
                upload = accept is not None and '上传' in box.windowTitle() + box.text()
                result['dialogs'].append(dict(title=box.windowTitle(), text=box.text(), more=box.informativeText(),
                                              accepted=upload))
                accept.click() if upload else box.done(0)

    watchdog = QTimer(window)
    watchdog.timeout.connect(boxes)
    watchdog.start(200)

    def page():
        return window.built_page('studio')

    def choose_service():
        window._return_to_settings()
        window.qwen_asr_api_provider.setCurrentIndex(window.qwen_asr_api_provider.findData('mosi_moss_pro'))
        window.qwen_asr_api_model.setText('moss-transcribe-diarize-pro')
        window.qwen_asr_api_url.setText(config['url'] + '/v1')
        window.qwen_asr_api_key.setText('sk-loopback-test')
        for name, value in dict(primary_asr_backend='api', firered_asr_backend='off', qwen_asr_backend='off').items():
            combo = getattr(window, name)
            combo.setCurrentIndex(combo.findData(value))
        window.ai_polish.setChecked(False)
        window.ai_grouping.setChecked(False)
        window.legacy.RUNTIME_SETTINGS['models']['speaker_source'] = 'single'
        check('the stand-in service is configured', window._save_asr_configuration(show_feedback=False))

    def recognize():
        studio = page()
        studio._open_recognition_sheet()
        settle(700)
        controls = studio._recognition_controls
        for name, value in dict(primary='api', timeline='off', review='off').items():
            controls[name].setCurrentIndex(controls[name].findData(value))
        settle(200)
        controls['start'].click()
        settle(300)
        if not controls['confirm'].isHidden():             # it asks before captions are replaced
            controls['confirm_replace'].click()
        return wait_for(lambda: studio._recognition_running, 5)

    def ended(name, timeout):
        started = time.monotonic()
        done = wait_for(lambda: not page()._recognition_running and not window._run_in_progress, timeout)
        seconds = round(time.monotonic() - started, 1)
        settle(1500)
        studio = page()
        status = studio._recognition_status_sticky
        result['metrics'][name] = dict(seconds=seconds, status=status, captions=len(studio.project.cues))
        check(f'{name}: the task ended', done, result['metrics'][name])
        check(f'{name}: no cancel button is left', studio.recognition_zero_cancel.isHidden())
        grab(name)
        return status

    def texts():
        return [cue.text for cue in page().project.cues]

    def cut(at, save=True):
        """Q on the film: another sound, so an earlier paid result is not simply used again."""
        studio = page()
        before = timeline_duration_ms(studio.project)
        studio.timeline.set_playhead(at)
        studio._ripple_video_to_playhead('start')
        settle(600)
        check(f'the film is cut at {at}', timeline_duration_ms(studio.project) < before)
        if save:
            studio.save()
            settle(600)
        return texts()

    def reopen():
        path, ready = str(page().project_path), []
        page().save()
        settle(800)
        window.open_studio_project(path, mode='edit', source='startup_audit', on_ready=lambda *a, **k: ready.append(1))
        wait_for(lambda: ready, 90)
        settle(1500)
        return texts()

    def run():
        choose_service()
        window._switch_page(window.pages.indexOf(window.studio_page))
        wait_for(lambda: page() is not None, 60)
        studio = page()
        studio._create_blank_studio()
        check('a new project is open', wait_for(lambda: page().project is not None, 60))
        settle(1500)
        path = str(studio.project_path)
        studio._begin_media_drop([config['media']], 0)
        check('the film is on the timeline',
              wait_for(lambda: studio.project.media.path and timeline_duration_ms(studio.project) > 1000, 90))
        settle(2500)
        length = timeline_duration_ms(studio.project)
        for part in (.8, .9):
            studio.timeline.set_playhead(int(length * part))
            studio._split_video_at_playhead()
            settle(300)
        check('the film is cut', sum(len(t.clips) for t in studio.project.video_tracks) == 3)
        studio.save()
        settle(800)
        check('the project on disk is a 2.0 one', Path(path).read_bytes()[:8] == b'2BYTES01')

        service('slow')
        check('recognition started', recognize())
        settle(2500)
        grab('running')
        tops = {w for w in app.topLevelWidgets() if w.isVisible()}
        before = window.pages.currentIndex()
        studio.recognition_zero_detail.click()
        settle(900)
        opened = [w for w in app.topLevelWidgets() if w.isVisible() and w not in tops]
        check('查看详细进度 opens something', opened or window.pages.currentIndex() != before,
              [type(w).__name__ for w in opened] or window.pages.currentIndex())
        grab('detail', opened[0] if opened else None)
        for extra in opened:
            extra.close()
        window._switch_page(window.pages.indexOf(studio))
        cut(4000, save=False)
        length = timeline_duration_ms(studio.project)
        service('normal')
        status = ended('recognized', 240)
        kept, heard = texts(), ''.join(texts())
        check('the captions are in the open project', str(page().project_path) == path and config['word'] in heard,
              dict(path=str(page().project_path), status=status, text=heard[:120]))
        check('saved and reopened: the captions and the cut are still there', kept and reopen() == kept
              and timeline_duration_ms(page().project) == length, len(texts()))

        cut(3000)
        service('other-words')
        check('recognition started again', recognize())
        status = ended('recognized again', 180)
        kept = texts()
        check('recognized again: the captions were replaced', '已合入' in status
              and config['other'] in ''.join(kept) and config['word'] not in ''.join(kept), status)
        check('recognized again: saved and reopened', reopen() == kept, len(texts()))

        kept = cut(2000)
        service('fail')
        check('third recognition started', recognize())
        status = ended('failed', 180)
        check('failed: Studio says so', '识别未完成' in status and len(status) > 8, status)
        check('failed: the captions stay', kept and texts() == kept)

        kept = cut(1500)
        service('slow')
        check('fourth recognition started', recognize())
        wait_for(lambda: '识别中' in page()._recognition_status_text() and window._active_recognition_job(), 30)
        settle(6000)
        page().show_subtitle_tasks()
        settle(600)
        panel = page()._subtitle_tasks_dialog
        grab('cancelling', panel)
        panel.cancel_button.click()
        status = ended('cancelled', 60)
        check('cancelled within 25 seconds', result['metrics']['cancelled']['seconds'] < 25)
        check('cancelled: Studio says so', '识别已取消' in status or '已取消' in status, status)
        check('cancelled: the captions stay', kept and texts() == kept)

    def run_all():
        try:
            for dialog in [w for w in app.topLevelWidgets() if isinstance(w, QDialog) and w.isVisible()]:
                dialog.done(0)
            window.showNormal()
            window.resize(1500, 940)
            settle(800)
            run()
        except Exception:  # noqa: BLE001 - recorded as evidence
            result['errors'].append(traceback.format_exc())
            grab('error')
        watchdog.stop()
        result['passed'] = bool(result['checks']) and all(c['passed'] for c in result['checks']) and not result['errors']
        save_result()
        window.close()
        QTimer.singleShot(500, app.quit)

    def shutdown():
        result['gui_shutdown'] = True
        save_result()

    app.aboutToQuit.connect(shutdown)
    QTimer.singleShot(2500, run_all)
