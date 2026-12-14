"""Real window: what a user sees when something went wrong (2026-12-12).

Runs only for ``TWOBYTEASR_ACCEPTANCE_SCENARIO=self-healing`` (isolated data, offline, started by
``scripts/verify_self_healing_headed.py``). It clicks the real buttons and checks that

* a settings file that was cut short is put back at start, and one line in the window says so;
* a project that cannot be opened offers the newest save that can, and one click opens it;
* a result with unfinished steps is usable and lists them on the unchanged completion page;
* an export whose encoder hangs stops by itself, the next one runs, and 重试 uses the processor.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import socket
import time
import traceback


def start(window, output: Path):
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication, QDialog, QMessageBox, QPushButton
    app = QApplication.instance()
    spec = json.loads((output / 'self-healing.json').read_text('utf-8'))
    result = dict(checks=[], metrics={}, errors=[], passed=False, pid=os.getpid())

    def write(name='result.json'):
        (output / name).write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str), 'utf-8')

    def check(name, ok, detail=None):
        result['checks'].append(dict(name=name, passed=bool(ok), detail=detail))
        write('partial.json')

    def settle(ms=300, until=None):
        end = time.monotonic() + ms / 1000
        while time.monotonic() < end:
            app.processEvents()
            if until is not None and until():
                return True
            time.sleep(.005)
        return until() if until is not None else True

    def shot(name, widget=None):
        (widget or window).grab().save(str(output / f'{name}.png'))

    studio = lambda: window.built_page('studio')  # noqa: E731

    def opened(path):
        page = studio()
        return (page is not None and page.project is not None and page.isVisible()
                and str(getattr(page.session, 'project_path', '') or '') == str(path)
                and not window._studio_loading_session.active)

    def on_dialog(wanted, act):
        """``act(dialog)`` from inside the modal loop of the first visible dialog ``wanted`` accepts."""
        found = []

        def look():
            for widget in app.topLevelWidgets():
                if widget.isVisible() and wanted(widget):
                    found.append(widget)
                    act(widget)
                    return
            if time.monotonic() < end:
                QTimer.singleShot(100, look)
        end = time.monotonic() + 60
        QTimer.singleShot(100, look)
        return found

    def settings():
        seen = settle(8000, until=lambda: '坏' in str(getattr(getattr(window, '_startup_notice_toast', None), 'text', str)()))
        toast = getattr(window, '_startup_notice_toast', None)
        file = Path(spec['settings'])
        try:
            models = json.loads(file.read_text('utf-8'))['models']
        except Exception as exc:  # noqa: BLE001 - that is the finding
            models = repr(exc)
        aside = list(file.parent.glob(file.name + '.damaged-*'))
        shot('1-settings-put-back')
        check('a cut settings file is put back and the window says so',
              seen and isinstance(models, dict) and models.get('qwen_asr_api_model') == spec['model'] and len(aside) == 1,
              dict(text=toast.text() if toast else None, models=models, aside=[p.name for p in aside]))

    def damaged_project():
        path = Path(spec['damaged'])
        broken = path.read_bytes()
        texts = []

        def use(box):
            texts.extend([box.text(), box.informativeText(), [b.text() for b in box.buttons()]])
            shot('2-damaged-project', box)
            box.findChild(QPushButton, 'damagedProjectUse').click()
        on_dialog(lambda w: isinstance(w, QMessageBox) and w.objectName() == 'subtitleConsistencyFailure', use)
        window.open_studio_project(str(path))
        ok = settle(60000, until=lambda: opened(path))
        page = studio()
        settle(1500)
        shot('2-damaged-project-opened')
        kept = [p for p in path.parent.iterdir() if p != path and p.is_file() and p.read_bytes() == broken]
        check('the damaged project opens from its previous save after one click',
              ok and len(page.project.cues) == spec['cues'] and len(kept) == 1,
              dict(dialog=texts, cues=len(page.project.cues) if page and page.project else None, kept=[p.name for p in kept]))

    def unfinished():
        from ..app.completion_review import open_current_review
        from ..recognition.service import MediaResult, QueueResult, RunOptions
        studio().undo_stack.setClean()
        window._last_run_options = RunOptions()
        media = MediaResult(spec['busy_media'], 'success', project_path=spec['busy'], report_json_path=spec['busy_report'],
                            elapsed_seconds=302.0)
        window._handle_result(QueueResult((media,), 302.0))
        window._switch_page(2)

        def notices():
            return [w for w in app.topLevelWidgets() if type(w).__name__ == 'CompletionDialog' and w.isVisible()]
        settle(5000, until=notices)
        for widget in notices():
            shot('3-completion-notice', widget)
            widget.accept()
        settle(1500)
        shot('3-completion-page')
        bubble = window.result_ai_repair_bubble
        rows = []

        def read(dialog):
            tree = dialog._review_tabs.widget(0)
            for index in range(tree.topLevelItemCount()):
                item = tree.topLevelItem(index)
                rows.append([item.text(0), item.text(1), item.text(2)])
            shot('3-review-list', dialog)
            dialog.reject()
        on_dialog(lambda w: isinstance(w, QDialog) and hasattr(w, '_review_tabs'), read)
        open_current_review(window)
        whole = [row for row in rows if row[0] == '整段任务']
        check('unfinished steps are in the list in plain words',
              {row[1] for row in whole} == {'断句没有做完', '逐字时间没有对齐'}, rows)
        check('兔白修 stays where it was and can be used', bubble.isVisible(), bubble.isVisible())
        check('the result can still be opened and exported',
              window.open_studio_result_button.isEnabled() and window.export_result_button.isEnabled())

    def export():
        from ..exports import stuck_watch
        from ..exports.background_exports_ui import _alive
        from ..exports.studio_render import RenderJob, RenderSettings, run_render_job
        from ..exports.studio_render_queue import existing_render_queue, get_render_queue
        from ..rendering.advanced_renderer import _run_streaming_process
        window.open_studio_project(str(spec['damaged']))
        settle(60000, until=lambda: opened(spec['damaged']))
        page = studio()
        stuck_watch.SAMPLE_SECONDS, stuck_watch.IDLE_SECONDS = .25, 3.
        ran = []

        def runner(ffmpeg, job, **kwargs):
            ran.append((Path(job.output_path).name, job.settings.encoder))
            if job.settings.encoder == 'h264_nvenc':
                # A card that takes the job and never answers: FFmpeg waits for frames that never come.
                with socket.socket() as probe:
                    probe.bind(('127.0.0.1', 0))
                    port = probe.getsockname()[1]
                try:
                    _run_streaming_process([ffmpeg, '-y', '-nostdin', '-f', 'rawvideo', '-pix_fmt', 'bgra', '-s', '64x64',
                                            '-i', f'tcp://127.0.0.1:{port}?listen=1', '-c:v', 'h264_nvenc',
                                            '-progress', 'pipe:1', job.output_path], cancelled=kwargs.get('cancelled'))
                except Exception as exc:
                    if getattr(exc, 'evidence', None):
                        job.export_context['failure'] = exc.evidence
                    raise
            return run_render_job(ffmpeg, job, **kwargs)
        queue = get_render_queue(spec['ffmpeg'])
        queue.runner = runner
        folder = Path(spec['exports'])
        jobs = [RenderJob(spec['media'], spec['ass'], str(folder / f'{name}.mp4'), RenderSettings(encoder=encoder),
                          start_seconds=0.0, duration_seconds=4.0)
                for name, encoder in (('stuck', 'h264_nvenc'), ('next', 'libx264'))]
        for job in jobs:
            queue.enqueue(job)
        rows = lambda: existing_render_queue().summaries()  # noqa: E731
        done = settle(60000, until=lambda: [row['status'] for row in rows()] == ['Failed', 'Completed'])
        check('the hung export stops by itself and the next one is finished',
              done and (folder / 'next.mp4').is_file(), dict(rows=rows(), ran=ran))
        window.raise_()
        window.activateWindow()
        settle(500)

        def open_panel():
            # A popup closes by itself when the private desktop hands the focus elsewhere.
            page.background_export_button.open_panel()
            settle(150)
            return page.background_export_button._panel
        panel = open_panel()
        shot('4-export-queue', panel)
        retry = next(b for b in panel.findChildren(QPushButton) if b.text() == '重试' and b.isVisible())
        retry.click()
        done = settle(60000, until=lambda: [row['status'] for row in rows()] == ['Completed', 'Completed'])
        settle(1000)
        panel = page.background_export_button._panel
        shot('4-export-after-retry', panel if _alive(panel) and panel.isVisible() else open_panel())
        check('重试 finishes it with the processor', done and ran[-1] == ('stuck.mp4', 'libx264')
              and (folder / 'stuck.mp4').stat().st_size > 1000, dict(rows=rows(), ran=ran))

    def run_all():
        window.showNormal()
        window.resize(1460, 940)
        for step in (settings, damaged_project, unfinished, export):
            try:
                step()
            except Exception:  # noqa: BLE001
                result['errors'].append(traceback.format_exc())
        try:
            if studio() is not None:
                studio().undo_stack.setClean()
        except Exception:  # noqa: BLE001
            pass
        result['passed'] = len(result['checks']) == 7 and all(c['passed'] for c in result['checks']) and not result['errors']
        write()
        window.close()
        QTimer.singleShot(500, app.quit)

    def shutdown():
        result['gui_shutdown'] = True
        write()

    app.aboutToQuit.connect(shutdown)
    QTimer.singleShot(2500, run_all)
