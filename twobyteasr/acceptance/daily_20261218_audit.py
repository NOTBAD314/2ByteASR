"""Real-window check of the 12-18 daily: everything changed since the 12-17 nightly loads, and 1080p60 films come out.

Runs only for ``TWOBYTEASR_ACCEPTANCE_SCENARIO=daily-20261218`` (isolated data, offline, from
``scripts/verify_daily_20261218_headed.py``; source or frozen). The user's pointer and keyboard are never used.

* imports: every module changed since the 12-17 nightly daily (de8f853c) imports.
* V: the Vocal Studio program ships with the app, and each of its ways lists what it would download.
* S: a project opens in the workbench (the cover-flies-in opening); a message box wears the app's own frame.
* E: 1080p60 films from the export page with NVENC: a whole film with captions, and the film cut in two with a
  half-second transition on the seam (ordinary frames on the card, the transition drawn on its own).
"""
from __future__ import annotations

import importlib
import json
import os
import sys
import threading
import time
import traceback
from pathlib import Path

CHANGED = ('app.busy_dialog', 'app.link_download_controller', 'app.link_download_dialog', 'app.link_download_widgets',
           'app.link_quick_card', 'app.modal_host_widgets', 'app.ui', 'design.compositor', 'design.dialog_dress',
           'design.main_ui_dialogs', 'design.panel_flight', 'design.soft_widgets', 'design.studio_qss',
           'design.transitions', 'design.vocal_split_qss', 'design.window_scrim', 'exports.effect_frames',
           'exports.effect_stream', 'exports.export_filtergraph', 'exports.export_issues', 'exports.export_timeline',
           'exports.gpu_caption_layers', 'exports.parallel_video_export', 'exports.smart_gop',
           'exports.static_caption_cuda', 'exports.static_caption_export', 'exports.static_caption_ffmpeg',
           'exports.studio_render', 'exports.subtitle_rescue_ui', 'exports.timeline_media', 'exports.transition_cuda',
           'exports.video_seek_window', 'local_models.model_removal_jobs', 'media.htdemucs_recording',
           'media.vocal_enhancement', 'media.vocal_model_download', 'media.vocal_separation_service',
           'media.vocal_studio_bridge', 'media.vocal_studio_install', 'playback.stem_audition', 'playback.studio_mpv',
           'playback.video_effects_engine', 'projects.link_import', 'projects.studio_project_controller',
           'projects.studio_revisions', 'projects.studio_save', 'rendering.advanced_renderer',
           'studio.canvas_media_binding', 'studio.canvas_overlays', 'studio.canvas_rulers_guides',
           'studio.effects_library_ui', 'studio.loading_faces', 'studio.loading_motion', 'studio.loading_workbench',
           'studio.media_clip_folder', 'studio.source_view_size', 'studio.studio_advanced_flow', 'studio.studio_ass_flow',
           'studio.studio_batch_timing', 'studio.studio_cue_controller', 'studio.studio_exact_timing',
           'studio.studio_find_replace', 'studio.studio_hub', 'studio.studio_loading', 'studio.studio_playback_flow',
           'studio.studio_project_flow', 'studio.studio_readiness', 'studio.studio_source_monitor',
           'studio.studio_timeline', 'studio.studio_transition_ui', 'studio.studio_ui', 'studio.studio_video_flow',
           'studio.studio_video_track', 'studio.studio_workspace', 'studio.timeline_feedback', 'studio.timeline_geometry',
           'studio.timeline_media_lanes', 'studio.timeline_paint', 'studio.timeline_pointer_motion',
           'studio.timeline_pointer_press', 'studio.timeline_puppet_rows', 'studio.timeline_selection',
           'studio.timeline_track_gain', 'studio.timeline_track_height', 'studio.timeline_viewport',
           'studio.timeline_waveform_lanes', 'studio.timing_parts', 'studio.transition_length',
           'studio.transition_seam_strip', 'studio.video_filmstrip', 'studio.vocal_separation_ui',
           'studio.vocal_split_lanes', 'studio.waveform_tiles', 'system.runtime_package_download',
           'timeline.audio_clip_trim', 'timeline.studio_track_delete', 'timeline.studio_transitions')
FPS = 60


def start(window, output: Path):
    from PySide6.QtCore import QEventLoop, QTimer
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance()
    output.mkdir(parents=True, exist_ok=True)
    result = dict(checks=[], metrics={}, errors=[], shots=[], passed=False, pid=os.getpid(),
                  frozen=bool(getattr(sys, 'frozen', False)), executable=sys.executable)
    hook, opened = sys.excepthook, []

    def unhandled(kind, value, trace):
        result['errors'].append('unhandled: ' + ''.join(traceback.format_exception(kind, value, trace))[-1500:])
        hook(kind, value, trace)

    sys.excepthook = unhandled

    def save_result():
        (output / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str), 'utf-8')

    def check(name, ok, detail=None):
        result['checks'].append(dict(name=name, passed=bool(ok), detail=detail))
        save_result()
        return bool(ok)

    def wait(ms, until=lambda: False):
        """In the application's own loop: threads that import and draw need the interpreter too."""
        if until():
            return True
        loop, timer, end = QEventLoop(), QTimer(), time.monotonic() + ms / 1000
        timer.setInterval(15)
        timer.timeout.connect(lambda: (until() or time.monotonic() > end) and loop.quit())
        timer.start()
        loop.exec()
        timer.stop()
        return bool(until())

    def in_thread(work, seconds):
        failed, done = [], threading.Event()

        def run():
            try:
                work()
            except Exception:  # noqa: BLE001
                failed.append(traceback.format_exc()[-1500:])
            done.set()
        threading.Thread(target=run, name='acceptance-work', daemon=True).start()
        if not wait(seconds * 1000, done.is_set):
            failed.append(f'not done after {seconds} s')
        return failed or None

    def shot(name):
        window.grab().save(str(output / f'{name}.png'))
        result['shots'].append(f'{name}.png')

    def imports():
        failed = {}
        for name in CHANGED:
            try:
                importlib.import_module('twobyteasr.' + name)
            except Exception as error:  # noqa: BLE001
                failed[name] = f'{type(error).__name__}: {error}'[:300]
        check(f'imports: 上一版日常之后改动 / 新增的 {len(CHANGED)} 个模块都能导入', not failed, failed or None)

    def vocal():
        from ..media import vocal_studio_bridge, vocal_studio_install as install
        code = install.CODE
        settings, _catalog = install._catalog()
        ways = {}
        for mode in vocal_studio_bridge.mode_tags(settings):
            parts = install.parts(mode, output / 'vocal-home')
            ways[mode] = dict(files=len(parts), mb=round(sum(p.size for p in parts) / 1e6, 1))
        licences = sorted(p.relative_to(code).as_posix() for p in code.rglob('LICENSE*'))
        models = {mode: way for mode, way in ways.items() if mode != 'extract'}   # extracting a track needs no model
        check('V: 人声分离程序随应用附带，每种方式都列得出要下载的文件，窗口会提供安装',
              (code / 'vocal_avg_fft.py').is_file() and len(models) >= 5 and all(w['files'] for w in models.values())
              and ways.get('extract', {}).get('files') == 0
              and len(licences) >= 3 and (install.offered() or install.needs_runtime()),
              dict(code=str(code), ways=ways, licences=licences, offered=install.offered(),
                   needs_runtime=install.needs_runtime()))

    def studio(path=None):
        window.showMaximized()
        path, page = path or os.environ['TWOBYTEASR_STARTUP_PROJECT'], lambda: window.built_page('studio')
        before = page().project if opened else None

        def loading():
            session = getattr(window, '_studio_loading_session', None)
            return bool(session is not None and getattr(session, 'active', False))

        def ready():
            readiness = page().__dict__.get('_readiness') if page() is not None else None
            return (page() is not None and page().project not in (None, before) and page().isVisible()
                    and not loading() and getattr(readiness, 'ready', True))

        began = time.monotonic()
        window.open_studio_project(path)
        done = wait(120000, ready)
        seconds = round(time.monotonic() - began, 2)
        result['metrics'][f'open_{Path(path).stem}_s'] = seconds
        if check(f'S: 工程在工作台里打开：{Path(path).stem}', done, dict(seconds=seconds)):
            opened.append(page())
            page().volume_slider.setValue(0)
            wait(2000)
            shot(f'{Path(path).stem}')
        return done

    def dressed():
        from PySide6.QtWidgets import QMessageBox
        from ..design import dialog_dress
        page = opened[-1]
        box = QMessageBox(QMessageBox.Information, '验收', '这是验收用的提示窗口，会自己关掉。', QMessageBox.Ok, page)
        box.open()
        shown = wait(5000, lambda: box.isVisible() and dialog_dress.dressed(box))
        wait(700)
        shot('message-box')
        box.done(0)
        gone = wait(5000, lambda: not box.isVisible())
        check('S: 提示窗口换成应用自己的外框，关得掉', shown and gone,
              dict(active=dialog_dress.active(), dressed=dialog_dress.dressed(box), visible=box.isVisible()))
        box.deleteLater()

    def export(name, length, card, transition=False):
        from ..exports import gpu_caption_layers, studio_render
        from ..system.platform_media import ffmpeg_tool
        page, folder = opened[-1], output / f'export-{name}'
        folder.mkdir()
        ffmpeg, scan = ffmpeg_tool(), None
        if studio_render.load_encoder_capabilities(ffmpeg) is None:   # a fresh profile: the page reads this once, as it opens
            scan = in_thread(lambda: studio_render.scan_encoder_capabilities(ffmpeg), 150)
        page._open_render_dialog(skip_preflight=True)
        if not check(f'E: {name}：导出页打开', wait(30000, lambda: page.export_workspace is not None and page.export_workspace.isVisible()), scan):
            return
        ui = page.export_workspace
        nvenc = wait(20000, lambda: ui.encoder.findData('h264_nvenc') >= 0)
        if not check(f'E: {name}：可以选 H.264 NVENC', nvenc, [str(ui.encoder.itemData(i)) for i in range(ui.encoder.count())]):
            return
        ui.directory.setText(str(folder))
        ui.filename.setText('result')
        ui.filename_prefix.setText('')
        ui.filename_suffix.setText('')
        ui.extension.setCurrentIndex(ui.extension.findData('mp4'))
        ui.encoder.setCurrentIndex(ui.encoder.findData('h264_nvenc'))
        wait(600)
        began = time.monotonic()
        ui._start()
        finished = wait(240000, lambda: not ui._running)
        seconds = time.monotonic() - began
        wait(800)
        shot(f'{name}-exported')
        job, film = ui._last_job, next(iter(folder.glob('*.mp4')), None)
        facts = dict(job.completion_metadata or {}) if job is not None else {}
        route = facts.get('caption_route')
        check(f'E: {name}：成片写出来了，用的是显卡编码' + ('，字幕在显卡上叠加' if card else ''), finished and film is not None
              and facts.get('actual_encoder') == 'h264_nvenc' and (not card or (route or {}).get('route') == 'card'),
              dict(seconds=round(seconds, 1), route=route, said=gpu_caption_layers.route_text(route) if route else '',
                   parallel=facts.get('parallel_selection'), segments=facts.get('parallel_segments'),
                   warnings=facts.get('completion_warnings'), encoder=facts.get('actual_encoder'),
                   keys=sorted(facts), failure=str(getattr(ui, '_last_failure', '') or '')[:800]))
        if film is None:
            return
        import av
        import numpy as np
        rows, frames, stamps, seam = {}, 0, [], {}
        caption_on, caption_off = (round(.5 * FPS), round(6.5 * FPS)), (round(.93 * FPS), round(6.93 * FPS))
        with av.open(str(film)) as container:
            stream = container.streams.video[0]
            size, rate, sound = [stream.width, stream.height], str(stream.average_rate), len(container.streams.audio)
            for picture in container.decode(stream):
                stamps.append(picture.pts)
                if frames in caption_on + caption_off:
                    luma = picture.to_ndarray(format='gray')
                    rows[frames] = int((luma[int(luma.shape[0] * .6):] > 225).sum())
                if transition and frames in (round(5.5 * FPS), round(6 * FPS), round(6.5 * FPS)):
                    luma = picture.to_ndarray(format='gray')[:int(picture.height * .55)]
                    seam[frames] = float(np.asarray(luma, dtype=np.float32).mean())
                frames += 1
        steady = len(stamps) > 1 and len({b - a for a, b in zip(stamps, stamps[1:])}) == 1
        result['metrics'][name] = dict(seconds=round(seconds, 1), film_seconds=length, times=round(length / seconds, 2))
        check(f'E: {name}：成片 1080p60、帧数、时间戳和声音都对，字幕该有时有、该空时空',
              size == [1920, 1080] and frames == length * FPS and steady and sound == 1
              and min(rows.get(i, 0) for i in caption_on) > 2500 and max(rows.get(i, 1 << 30) for i in caption_off) < 200,
              dict(frames=frames, size=size, rate=rate, audio=sound, bright=rows, steady_timestamps=steady,
                   seam_luma=seam or None))
        page._close_export_workspace()
        wait(800)

    def whole():
        export('whole', 16, True)

    def cut():
        path = Path(os.environ['TWOBYTEASR_STARTUP_PROJECT'])
        opened[-1].undo_stack.setClean()
        if studio(str(path.with_name('cut.2byteproj'))):
            from ..timeline.studio_transitions import transition_records
            seams = transition_records(opened[-1].project, 'video')
            check('E: cut：两段之间有半秒转场', len(seams) == 1 and seams[0].get('duration_ms') == 500, seams)
            export('cut', 12, False, transition=True)

    def run_all():
        try:
            window.showNormal()
            window.resize(1500, 980)
            wait(2000)
            for step in (imports, vocal, studio, dressed, whole, cut):
                if step in (dressed, whole, cut) and not opened:
                    break
                began = time.monotonic()
                try:
                    step()
                except Exception:  # noqa: BLE001
                    result['errors'].append(f'{step.__name__}: ' + traceback.format_exc())
                result['metrics'][f'{step.__name__}_s'] = round(time.monotonic() - began, 1)
                save_result()
        except Exception:  # noqa: BLE001
            result['errors'].append(traceback.format_exc())
        for page in opened:
            page.undo_stack.setClean()                              # a generated project: nothing to keep
        result['passed'] = bool(result['checks']) and all(c['passed'] for c in result['checks']) and not result['errors']
        save_result()
        window.close()
        QTimer.singleShot(800, app.quit)

    def shutdown():
        result['gui_shutdown'] = True
        save_result()

    app.aboutToQuit.connect(shutdown)
    QTimer.singleShot(3000, run_all)
