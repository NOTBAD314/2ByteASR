"""Real-window check of the 2026-12-09 requests (后台导出, 加入队列, smooth keyframes, boxes).

Runs only for ``TWOBYTEASR_ACCEPTANCE_SCENARIO=background-export`` (isolated data, started by
``scripts/verify_background_export_headed.py``). With a 40 s 720p project whose main clip has
position and scale keyframes, it checks in the real window:

* the 主力转写 card on Home says ``MAI 2.5`` with ``OpenRouter`` under it;
* the video's selection handles show while paused, are gone while playing, and come back on pause;
  the same for the caption position box;
* while playing, mpv moves the picture itself on every frame (the motion table), the GUI posts no
  geometry, and the pan read back from mpv follows the keyframe line at the frame's own time;
* 后台导出 on the export page queues the export and returns to the editor; the next project opens
  while it renders; it finishes and the toolbar button and panel say so;
* 转到后台 on a running export hands it to the queue; it finishes; Home's header shows the button.
"""
from __future__ import annotations

import json
import os
import statistics
import time
import traceback
from pathlib import Path


def start(window, output: Path):
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance()
    if (output / 'restarted/background-export.json').is_file():
        output = output / 'restarted'
    output.mkdir(parents=True, exist_ok=True)
    spec = json.loads((output / 'background-export.json').read_text('utf-8'))
    result = dict(checks=[], metrics={}, errors=[], passed=False, pid=os.getpid(),
                  executable=os.path.realpath(__import__('sys').executable),
                  frozen=bool(getattr(__import__('sys'), 'frozen', False)))

    def check(name, ok, detail=None):
        result['checks'].append(dict(name=name, passed=bool(ok), detail=detail))
        (output / 'partial.json').write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str), 'utf-8')

    def settle(ms=300, until=None):
        end = time.monotonic() + ms / 1000
        while time.monotonic() < end:
            app.processEvents()
            if until is not None and until():
                return True
            time.sleep(.005)
        return until() if until is not None else True

    def shot(page, name):
        try:
            window.grab().save(str(output / f'{name}.png'))
            if page is not None:
                page.video.controller.screenshot_to_file(str(output / f'{name}-mpv.png'), mode='window', fast=True)
        except Exception:  # noqa: BLE001 - a picture is evidence, not a check
            pass

    studio = lambda: window.built_page('studio')  # noqa: E731

    def open_project(path):
        began = time.monotonic()
        window.open_studio_project(str(path))
        opened = settle(60000, until=lambda: studio() is not None and studio().project is not None
                        and Path(studio().session.project_path or '').resolve() == path.resolve()
                        and studio().isVisible() and not window._studio_loading_session.active)
        result['metrics'][path.stem + '_ready_ms'] = round(1000 * (time.monotonic() - began), 2)
        return opened

    def home_card():
        import subtitle_core as legacy
        card = window.recognition_plan.cards['primary']
        settle(1500)
        loaded = dict(title=card.model_label.text(), primary=window.primary_asr_backend.currentData(),
                      saved=legacy.RUNTIME_SETTINGS.get('models', {}).get('primary_asr_backend'))
        if card.model_label.text() != 'MAI 2.5':
            # Pick 在线 ASR API with OpenRouter's MAI the way 设置 does (asr_language_audit does the same).
            legacy.RUNTIME_SETTINGS['models'].update(
                primary_asr_backend='api', qwen_asr_api_provider='openrouter_word',
                qwen_asr_api_protocol='openrouter_verbose_json', qwen_asr_api_model='microsoft/mai-transcribe-2.5',
                qwen_asr_api_url='https://openrouter.ai/api/v1/audio/transcriptions')
            index = window.qwen_asr_api_provider.findData('openrouter_word')
            if index >= 0:
                window.qwen_asr_api_provider.setCurrentIndex(index)
            window.qwen_asr_api_model.setText('microsoft/mai-transcribe-2.5')
            window.qwen_asr_api_url.setText('https://openrouter.ai/api/v1/audio/transcriptions')
            window.primary_asr_backend.setCurrentIndex(max(0, window.primary_asr_backend.findData('api')))
            window._apply_asr_backend_mode()
            settle(1500)
        result['metrics']['home_card'] = dict(title=card.model_label.text(), under=card.model_sub_label.text(),
                                              as_loaded=loaded)
        check('主力转写 card: the model is the title, the service under it',
              card.model_label.text() == 'MAI 2.5' and card.model_sub_label.text() == 'OpenRouter',
              result['metrics']['home_card'])
        shot(None, 'home-card')

    def boxes_and_motion(page):
        track = next(track for track in page.project.video_tracks if track.clips)
        clip = track.clips[0]
        clip.effects = dict(clip.effects, video_keyframes={
            'position_x': [[0, .25, 'linear'], [12000, .75, 'linear']],
            'scale_x': [[0, 1.0, 'linear'], [12000, 1.4, 'linear']],
            'scale_y': [[0, 1.0, 'linear'], [12000, 1.4, 'linear']]})
        page._video_clip_selected(track.id, clip.id)
        page._seek(2.0)
        settle(6000, until=lambda: not page.video._playback_clock.exact_seek_pending)
        page._sync_video_compositor(int(page.timeline.playhead_ms))
        compositor, controller = page.video_compositor, page.video.controller
        check('paused: the selected clip has its handles',
              settle(5000, until=lambda: compositor._published_handles_signature is not None))
        shot(page, 'video-paused-handles')
        posts, tables = [], []
        original, original_table = controller._post, controller.post_motion_table

        def counting(job, *args, **kwargs):
            if kwargs.get('coalesce_key') == 'video-geometry':
                posts.append(time.perf_counter())
            return original(job, *args, **kwargs)

        def keeping(payload):
            if payload is not None:
                tables.append(json.loads(payload))
            return original_table(payload)

        def measure(label, through_mpv):
            """Play 4 s from 2 s; sample mpv's own time and pan in one atomic read."""
            if not through_mpv and getattr(controller, 'motion_table_active', False):
                controller.motion_script_loaded = True
                original_table(None)                         # stop the script before the old path runs
            controller.motion_script_loaded = through_mpv
            page._seek(2.0)
            settle(6000, until=lambda: not page.video._playback_clock.exact_seek_pending)
            settle(800)
            controller._post, controller.post_motion_table = counting, keeping
            page._toggle_playback()
            playing = settle(8000, until=lambda: not page.video._paused)
            settle(1000)
            posts.clear()
            samples = []
            began = stalled = time.perf_counter()
            while time.perf_counter() - began < 4.0:
                stall = time.perf_counter() - stalled > .8
                if stall:            # the editor busy for 150 ms (a timeline repaint, a save, a list rebuild)
                    time.sleep(.15)
                    stalled = time.perf_counter()
                try:
                    text = controller._send(['expand-text', '${=time-pos} ${=video-pan-x}']).get('data') or ''
                    at, pan = (float(v) for v in str(text).split())
                    samples.append((at, pan, stall))
                except (ValueError, TypeError, RuntimeError):
                    pass
                settle(8)
            row = dict(playing=playing, geometry_posts=len(posts), samples=len(samples),
                       distinct_pans=len({round(v, 7) for _a, v, _s in samples}),
                       table=bool(getattr(controller, 'motion_table_active', False)),
                       handles_hidden=compositor._published_handles_signature is None)
            if through_mpv:
                shot(page, 'video-playing')
            page._toggle_playback()
            settle(4000, until=lambda: page.video._paused)
            controller._post, controller.post_motion_table = original, original_table
            result['metrics'][label] = row
            return row, samples

        def frames_off(samples, tables):
            """How many frames the pan at mpv's own time is off the keyframe value for that time.

            Scale changes with position here, so the pan is not a straight line in time: the
            reference is the per-frame table baked from the same keys (pan x is value 3 of 4),
            whichever of the tables sent while playing covers the sample.
            """
            errors, stalls = [], []
            for at, pan, stall in samples:
                for table in reversed(tables):
                    t0, dt, n, values = table['t0'], table['dt'], table['n'], table['s']
                    i = (at * 1000 - t0) / dt
                    a = int(i)
                    if 0 <= a and a + 1 < n:
                        break
                else:
                    continue
                x, y = values[a * 4 + 2], values[(a + 1) * 4 + 2]
                if abs(y - x) < 1e-9:
                    continue
                error = abs(x + (y - x) * (i - a) - pan) / abs(y - x)
                errors.append(error)
                if stall:
                    stalls.append(error)
            if len(errors) < 20:
                return dict(compared=len(errors))
            errors.sort()
            k = len(errors)
            return dict(compared=k, frames_off_p50=round(statistics.median(errors), 3),
                        frames_off_p90=round(errors[int(.9 * (k - 1))], 3), frames_off_max=round(errors[-1], 3),
                        a_frame_or_more=round(sum(e >= 1 for e in errors) / k, 3),
                        right_after_a_150ms_stall=[round(e, 2) for e in stalls])

        loaded = bool(getattr(controller, 'motion_script_loaded', False))
        before, old_samples = measure('motion_old_path', False)   # the daily build: one post per GUI tick
        after, new_samples = measure('motion_through_mpv', loaded)
        if tables:
            before.update(frames_off(old_samples, tables))
            after.update(frames_off(new_samples, tables))
        check('playing: the picture moves through the motion table in mpv', after['playing'] and after['table'], after)
        check('playing: the GUI posts no geometry while the table covers the time', after['geometry_posts'] == 0,
              dict(before=before.get('geometry_posts'), after=after['geometry_posts']))
        check('playing: the selection handles are hidden', after['handles_hidden'])
        keys = ('compared', 'frames_off_p50', 'frames_off_p90', 'frames_off_max', 'a_frame_or_more',
                'right_after_a_150ms_stall')
        stalls = after.get('right_after_a_150ms_stall') or [99]
        # mpv sets each frame's value itself; with its GPU output a value can land one frame late
        # (mpv_motion docstring), never more, and a busy editor no longer freezes the picture.
        check('playing: the pan is at most a frame off its keyframe value, also right after the editor was busy',
              after.get('frames_off_max', 99) <= 1.5 and max(stalls) <= 1.5,
              dict(before={k: before.get(k) for k in keys}, after={k: after.get(k) for k in keys}))
        check('paused again: the handles come back',
              settle(5000, until=lambda: compositor._published_handles_signature is not None))
        shot(page, 'video-paused-again')

        # The caption position box.
        cue = next(cue for cue in page.project.cues if cue.start_ms > 2500)
        page._seek(cue.start_ms / 1000 + .2)
        settle(4000, until=lambda: not page.video._playback_clock.exact_seek_pending)
        page.select_cue(cue.id)
        page.position_edit_button.setChecked(True)
        overlay = page.position_overlay
        shown = settle(4000, until=overlay.isVisible)
        shot(page, 'caption-box-paused')
        page._toggle_playback()
        settle(6000, until=lambda: not page.video._paused)
        settle(600)
        hidden = not overlay.isVisible()
        shot(page, 'caption-box-playing')
        page._toggle_playback()
        settle(4000, until=lambda: page.video._paused)
        back = settle(3000, until=overlay.isVisible)
        shot(page, 'caption-box-paused-again')
        check('caption box: shown paused, hidden playing, back on pause', shown and hidden and back,
              dict(shown=shown, hidden=hidden, back=back))
        page.position_edit_button.setChecked(False)
        page.undo_stack.setClean()

    def open_export(page, name):
        from PySide6.QtTest import QTest
        from PySide6.QtCore import Qt
        QTest.mouseClick(page.studio_render_button, Qt.MouseButton.LeftButton)
        ws_ready = settle(15000, until=lambda: page.export_workspace is not None and page.export_workspace.isVisible())
        workspace = page.export_workspace
        if ws_ready:
            workspace.directory.setText(spec['exports'])
            workspace.filename.setText(name)
            settle(800)
            if spec.get('queue_only'):
                index = workspace.encoder.findData('libx264')
                if index >= 0:
                    workspace.encoder.setCurrentIndex(index)
        return workspace if ws_ready else None

    def queue_rows():
        from ..exports.studio_render_queue import existing_render_queue
        queue = existing_render_queue()
        return queue.summaries() if queue is not None else []

    def measure_panel(button, probe, metric):
        from PySide6.QtTest import QTest
        from PySide6.QtCore import Qt
        if probe:
            probe.start_panel()
        began = time.perf_counter()
        QTest.mouseClick(button, Qt.MouseButton.LeftButton)
        if probe:
            probe.mark('handler')
        panel = button._panel
        shown = panel is not None and settle(3000, until=lambda: panel.isVisible() and panel.windowHandle().isExposed())
        elapsed = lambda: round((time.perf_counter() - began) * 1000, 2)
        timings = dict(exposed=elapsed())
        from PySide6.QtWidgets import QPushButton
        ready = shown and settle(3000, until=lambda: any(b.isVisible() and b.isEnabled()
                                  and b.text() == '详情' for b in panel.findChildren(QPushButton)))
        timings['interactive'] = elapsed()
        if probe:
            probe.end_panel()
        full = ready and settle(3000, until=lambda: len(panel._row_widgets) == len(queue_rows())
                                and all(w['status'].text() for w in panel._row_widgets.values()))
        timings['details'] = elapsed()
        result['metrics'][metric] = timings
        return panel, shown, full

    def background_export(page):
        from PySide6.QtTest import QTest
        from PySide6.QtCore import Qt
        workspace = open_export(page, 'bg-one')
        check('the export page opens', workspace is not None)
        if workspace is None:
            return None
        shot(page, 'export-setup-three-buttons')
        check('setup page: 后台导出 sits between 加入队列 and 开始导出',
              workspace.queue_button.geometry().right() < workspace.background_button.geometry().left()
              < workspace.export_button.geometry().left() and workspace.background_button.isEnabled())
        probe = None
        if spec.get('profile'):
            from .background_load_probe import LoadProbe
            probe = LoadProbe(result['metrics'])
            app.aboutToQuit.connect(probe.finish)
        QTest.mouseClick(workspace.background_button, Qt.MouseButton.LeftButton)
        returned = settle(10000, until=lambda: page.export_workspace is None)
        button = page.background_export_button
        visible = settle(5000, until=lambda: button.isVisible() and '%' in button.text())
        result['metrics']['after_background_click'] = dict(button=button.text(), rows=queue_rows())
        shot(page, 'studio-background-running')
        check('后台导出: back in the editor, the toolbar button shows the percent', returned and visible,
              result['metrics']['after_background_click'])
        if not returned or not visible:
            return page
        if spec.get('interact'):
            settle(650)
        else:
            old_project = page.project
            QTest.mouseClick(page.studio_home_button, Qt.MouseButton.LeftButton)
            at_home = settle(5000, until=lambda: window.settings_scroll.isVisible()
                             and window.background_export_button.isVisible())
            check('Home shows the active background export', at_home and any(
                row['status'] == 'Rendering' for row in queue_rows()), queue_rows())
            shot(None, 'home-export-running')
            # Replacing the one live project closes its old session.
            opened = open_project(Path(spec['second_project']))
            page = studio()
            rendering = any(row['status'] == 'Rendering' for row in queue_rows())
            check('the next project opens while the export keeps rendering', opened and rendering
                  and page.project is not old_project,
                  dict(opened=opened, rows=queue_rows()))
            del old_project
            button = page.background_export_button
        panel, shown, full = measure_panel(button, probe, 'panel_ms')
        check('the queue shows actionable rows while the original export runs', full and any(
            row['status'] == 'Rendering' for row in queue_rows()), queue_rows())
        if shown:
            panel.grab().save(str(output / 'panel-running.png'))
            panel.close()
        if spec.get('interact'):
            probe.interaction(page, settle, queue_rows)
            check('ruler movement, play and pause during export',
                  all(row[-1] for row in probe.data['ruler']) and
                  all(probe.data[name] for name in ('play_ack', 'pause_ack', 'advanced', 'overlap')))
        else:
            shot(page, 'next-project-while-exporting')
        settle(180000, until=lambda: queue_rows() and all(row['status'] in {
            'Completed', 'Failed', 'Cancelled', 'Interrupted'} for row in queue_rows()))
        if probe:
            probe.finish()
        done = queue_rows() and all(row['status'] == 'Completed' for row in queue_rows())
        output_file = Path(spec['exports']) / 'bg-one.mp4'
        button = page.background_export_button
        settle(1500)
        check('the background export finishes and the file is there',
              done and output_file.is_file() and output_file.stat().st_size > 100_000,
              dict(rows=queue_rows(), size=output_file.stat().st_size if output_file.is_file() else None))
        check('the toolbar button says it finished', button.text() == '后台导出完成 · 1 个', button.text())
        idle = None
        if done and spec.get('compare'):
            page._seek(0.0)
            settle(1200, until=lambda: not page.video._playback_clock.exact_seek_pending)
            idle = LoadProbe(result['metrics'], label='idle')
            app.aboutToQuit.connect(idle.finish)
            panel, shown, full = measure_panel(button, idle, 'idle_panel_ms')
            check('the queue shows actionable rows after export', shown and full)
        else:
            button.click()
            settle(800)
            panel = button._panel
        if panel is not None:
            panel.grab().save(str(output / 'panel-finished.png'))
            if not idle:
                shot(page, 'panel-finished-window')
            panel.close()
        if idle:
            try:
                idle.interaction(page, settle, queue_rows)
            finally:
                idle.finish()
            check('same ruler movement, play and pause after export',
                  not idle.data['overlap'] and all(row[-1] for row in idle.data['ruler']) and
                  all(idle.data[name] for name in ('play_ack', 'pause_ack', 'advanced')))
        return page

    def move_to_background(page):
        from PySide6.QtTest import QTest
        from PySide6.QtCore import Qt
        workspace = open_export(page, 'bg-two')
        if workspace is None:
            check('the export page opens again', False)
            return
        QTest.mouseClick(workspace.export_button, Qt.MouseButton.LeftButton)
        running = settle(30000, until=lambda: workspace._running and workspace._progress_display > 1)
        settle(1000)
        shot(page, 'export-running-with-move-button')
        check('the running page has 转到后台 next to 安全取消',
              running and workspace.exporting_page.background_button.isVisible())
        QTest.mouseClick(workspace.exporting_page.background_button, Qt.MouseButton.LeftButton)
        returned = settle(10000, until=lambda: page.export_workspace is None)
        rows = queue_rows()
        adopted = [row for row in rows if row['adopted']]
        shot(page, 'studio-after-move')
        check('转到后台: back in the editor, the queue holds the running export', returned and adopted,
              dict(rows=rows))
        done = settle(180000, until=lambda: all(row['status'] == 'Completed' for row in queue_rows()))
        output_file = Path(spec['exports']) / 'bg-two.mp4'
        check('the moved export finishes and the file is there',
              done and output_file.is_file() and output_file.stat().st_size > 100_000,
              dict(rows=queue_rows(), size=output_file.stat().st_size if output_file.is_file() else None))
        settle(1500)
        check('the toolbar button counts both', page.background_export_button.text() == '后台导出完成 · 2 个',
              page.background_export_button.text())
        page.undo_stack.setClean()
        window._return_to_settings()
        settle(3000)
        header = window.background_export_button
        shot(None, 'home-header-button')
        check('Home: the header button shows the finished exports',
              header.isVisible() and header.text() == '后台导出完成 · 2 个', header.text())

    def run_all():
        page = None
        try:
            window.showMaximized()
            window.raise_()
            window.activateWindow()
            if spec.get('restart'):
                loaded = settle(15000, until=lambda: bool(queue_rows()))
                settle(800)
                rows = queue_rows()
                target = Path(spec['exports']) / 'bg-one.mp4'
                check('restart keeps the completed export without running it again',
                      loaded and len(rows) == 1 and rows[0]['id'] == spec['restart']['id']
                      and rows[0]['status'] == 'Completed' and target.is_file()
                      and target.stat().st_mtime_ns == spec['restart']['mtime_ns']
                      and not window.background_export_button.isVisible(), rows)
                shot(None, 'home-restarted')
                finish()
                return
            settle(2500)
            if not spec.get('queue_only'):
                home_card()
            opened = open_project(Path(spec['project']))
            check('the keyframed project opens in the editor', opened)
            if opened:
                page = studio()
                settle(2500)
                if not spec.get('queue_only'):
                    boxes_and_motion(page)
                page = background_export(page) or page
                if not spec.get('queue_only'):
                    move_to_background(studio())
        except Exception:  # noqa: BLE001
            result['errors'].append(traceback.format_exc())
        finish()

    def finish():
        try:
            if studio() is not None:
                studio().undo_stack.setClean()
        except Exception:  # noqa: BLE001
            pass
        result['passed'] = bool(result['checks']) and all(c['passed'] for c in result['checks']) and not result['errors']
        (output / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str), 'utf-8')
        window.close()
        QTimer.singleShot(500, app.quit)

    def shutdown():
        result['gui_shutdown'] = True
        (output / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str), 'utf-8')

    app.aboutToQuit.connect(shutdown)
    QTimer.singleShot(3000, run_all)
