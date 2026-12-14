"""Real-window check of the fifth 12-12 daily: the puppet's new card, MAI's long turns cut, static captions on the card.

Runs only for ``TWOBYTEASR_ACCEPTANCE_SCENARIO=daily-20261212e`` (isolated data, offline, from
``scripts/verify_daily_20261212e_headed.py``; source or frozen). The user's pointer and keyboard are never used.

* imports: every module changed since the fourth 12-12 daily (998eae5b) imports.
* M: MAI's answer with one speaker talking for ten minutes becomes sentences, with not a character lost.
* P: the puppet pack this build registers installs, a layered character comes in and speaks, a face from the card is a
  timed act with its row on the timeline, and the exported frame is the one on the monitor.
* S: captions with a soft shadow are exported by the card's own route, from the export page.
* N: a recognition started in the workbench raises the completion card once its captions are there.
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

CHANGED = ('app.studio_recognition_notice', 'app.ui', 'exports.cuda_effect_ptx', 'exports.cuda_effect_route',
           'exports.gpu_caption_layers', 'exports.native_frame_windows', 'exports.parallel_video_export',
           'exports.static_caption_cuda', 'exports.static_caption_export', 'exports.static_caption_timeline',
           'local_mcp.production_puppet', 'local_mcp.puppet_steps', 'local_mcp.puppet_tools', 'playback.video_compositor',
           'puppet.acts', 'puppet.anatomy', 'puppet.parameters', 'puppet.pose', 'puppet.skeleton', 'recognition.asr',
           'recognition.pipeline_runtime', 'recognition.provider_turns', 'rendering.advanced_renderer',
           'studio.puppet_canvas', 'studio.puppet_canvas_face', 'studio.puppet_canvas_tools', 'studio.puppet_card',
           'studio.puppet_card_widgets', 'studio.puppet_pictures', 'studio.puppet_rig_card', 'studio.puppet_session',
           'studio.puppet_speech', 'studio.puppet_stage_card', 'studio.puppet_stage_widgets',
           'studio.studio_range_recognition', 'studio.timeline_puppet_acts', 'studio.timeline_puppet_rows',
           'subtitle_rules.grouping_quality')
CORE = 'puppet-core-pack'
SENTENCES = ('這個小螳螂進化以後會是旁邊這一隻嗎？', '我覺得他們兩個應該不是同一個精靈吧。', '然後我們再看一下後面的那張封面，',
             '這個翅膀看起來有一點像蜻蜓啊！', '對。')


def start(window, output: Path):
    from PySide6.QtCore import QEventLoop, QTimer
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance()
    output.mkdir(parents=True, exist_ok=True)
    result = dict(checks=[], metrics={}, errors=[], shots=[], passed=False, pid=os.getpid(),
                  frozen=bool(getattr(sys, 'frozen', False)), executable=sys.executable)
    hook, opened_studio = sys.excepthook, []
    began_all = time.monotonic()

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

    settle = wait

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

    def shot(name, widget=None):
        (widget or window).grab().save(str(output / f'{name}.png'))
        result['shots'].append(f'{name}.png')

    def imports():
        failed = {}
        for name in CHANGED:
            try:
                importlib.import_module('twobyteasr.' + name)
            except Exception as error:  # noqa: BLE001
                failed[name] = f'{type(error).__name__}: {error}'[:300]
        check(f'imports: 上一版日常之后改动 / 新增的 {len(CHANGED)} 个模块都能导入', not failed, failed or None)

    def mai():
        import subtitle_core as core
        from ..recognition.asr import _api_transcription_rows
        from ..recognition.run_context import RuntimeContext, activate_runtime_context
        from ..subtitle_rules.language_rules import language_scope
        from ..subtitle_rules.text_rules import content_exact
        words, clock, text = [], 0., ''.join(SENTENCES * 48)
        for sentence in SENTENCES * 48:
            for char in sentence:
                if char.isalnum():
                    words.append(dict(word=char, start=round(clock, 3), end=round(clock + .2, 3), speaker='1'))
                    clock += .2
            clock += .4
        turn = dict(start=0., end=words[-1]['end'], text=text, speaker='1')
        began = time.monotonic()
        with language_scope('zh'), activate_runtime_context(RuntimeContext(task_language='zh'), legacy=core):
            rows = _api_transcription_rows(dict(text='', segments=[turn], words=words), dict(start=0., end=3000.))
            kept = ''.join(content_exact(row['text']) for row in rows) == content_exact(text)
        longest = max(row['end'] - row['start'] for row in rows)
        check('M: 一个人连讲十分钟的一句按句切开，最长不过 20 秒，文字一个不少',
              turn['end'] > 600 and len(rows) > 40 and longest <= 20 and kept,
              dict(turn_s=round(turn['end'], 1), rows=len(rows), longest_s=round(longest, 2), same_text=kept,
                   took_s=round(time.monotonic() - began, 2)))

    def studio():
        window.showMaximized()
        window.open_studio_project(os.environ['TWOBYTEASR_STARTUP_PROJECT'])
        page = lambda: window.built_page('studio')  # noqa: E731
        ready = wait(120000, lambda: page() is not None and page().project is not None and page().isVisible()
                     and not window._studio_loading_session.active and page()._readiness.ready)
        if check('工程在工作台里打开', ready):
            opened_studio.append(page())
            page().volume_slider.setValue(0)
            app.setActiveWindow(window)
            settle(2000)

    def seek(page, ms):
        page.video.set_paused(True)
        page._seek(ms / 1000)
        wait(8000, lambda: not page.video._playback_clock.exact_seek_pending)
        settle(900)

    def puppet():
        import numpy as np
        from PySide6.QtCore import QEvent, QPointF, Qt
        from PySide6.QtGui import QImage, QMouseEvent
        from ..exports.studio_render import RenderJob, RenderSettings, run_render_job
        from ..exports.video_export import capture_video_graph
        from ..local_models import optional_components as packs
        from ..puppet import clip_binding, parameters
        from ..studio import puppet_entry, puppet_import
        from ..system.platform_media import ffmpeg_tool
        from ..system.processes import run_hidden_subprocess
        from ..timeline.studio_selection import ClipSelection
        page = opened_studio[-1]
        pack = packs.component(CORE)
        offered = CORE in packs.downloadable() and packs.status(CORE) == 'missing'
        shown = puppet_entry.entry_visible()
        failed = in_thread(lambda: packs.install(CORE), 120)
        puppet_entry.forget_entry_visibility()
        if not check('P: 这一版登记了木偶核心包，点安装就装好，不联网', offered and shown and not failed and packs.status(CORE) == 'ready'
                     and packs.entry_path(CORE) is not None, dict(version=pack.version, sources=pack.archive and pack.archive.sources,
                                                                  entry=shown, before=offered, status=packs.status(CORE), failed=failed)):
            return
        first = page.undo_stack.index()
        seek(page, 0)
        placed = []
        puppet_import.import_file(page, Path(os.environ['TWOBYTEASR_STARTUP_PROJECT']).parent / 'bunny.psd', done=placed.append)
        came = wait(120000, lambda: bool(placed)) and placed[0] is not None
        if not check('P: 分层 PSD 导进来，自动绑好骨骼和表情', came, page.save_state.text()):
            return
        find = lambda: next((t, c) for t in page.project.video_tracks for c in t.clips if c.id == placed[0])  # noqa: E731
        track, clip = find()
        page.timeline._publish_clip_selection(ClipSelection(video_ids={clip.id}))
        page._video_clip_selected(track.id, clip.id)
        card = page.puppet_card
        drawn = wait(40000, lambda: card.ready and card.stage.widget.isVisible() and card.stage.portrait.picture is not None
                     and all(tile.image is not None for tile in card.stage.tiles if tile.isVisible()))
        check('P: 选中她，「木偶」卡片画出她的样子和表情小图', drawn and len([t for t in card.stage.tiles if t.isVisible()]) >= 5,
              dict(tiles=len(card.stage.tiles)))
        record = lambda: clip_binding.binding(find()[1].effects)  # noqa: E731

        def press(widget, point=None):
            at = point or QPointF(widget.rect().center())
            for kind, buttons in ((QEvent.Type.MouseButtonPress, Qt.MouseButton.LeftButton),
                                  (QEvent.Type.MouseButtonRelease, Qt.MouseButton.NoButton)):
                app.sendEvent(widget, QMouseEvent(kind, at, QPointF(widget.mapToGlobal(at)), Qt.MouseButton.LeftButton, buttons,
                                                  Qt.KeyboardModifier.NoModifier))
                settle(40)
        seek(page, 1500)
        before = page.undo_stack.index()
        press(card.stage.tiles[1])
        acted = wait(15000, lambda: bool((record() or {}).get('acts')))
        settle(800)
        acts = (record() or {}).get('acts') or []
        check('P: 点一张表情小图，记成一段有开始和结束的表演，只算一步', acted and len(acts) == 1
              and 1500 < acts[0]['end_ms'] - acts[0]['start_ms'] < 2500 and page.undo_stack.index() == before + 1, acts)
        press(card.stage.speech.switch)
        spoke = wait(60000, lambda: (record() or {}).get('speech') is not None)
        settle(1500)
        mouth = [parameters.value_at(card.session.document(), record(), 'mouth_open', ms) for ms in range(1000, 1900, 20)]
        check('P: 打开「跟着说话」，字幕有字时嘴会张开', spoke and max(mouth) > .25, dict(widest=max(mouth)))
        seek(page, 2400)
        shot('p-puppet')
        shot('p-card', card.holder)
        rows = [type(row).__name__ for row in getattr(page.timeline, 'puppet_rows', None).rows(track.id)] if getattr(
            page.timeline, 'puppet_rows', None) is not None else None
        result['metrics']['puppet rows'] = rows

        page.video_compositor.set_selected_clip('')
        settle(1200)
        seen = output / 'p-monitor.png'
        page.video.controller.screenshot_to_file(str(seen), mode='window', fast=True)
        wait(4000, seen.is_file)
        settle(200)

        def pixels(image):
            image = image.convertToFormat(QImage.Format.Format_RGB888)
            row = image.bytesPerLine()
            data = np.frombuffer(image.constBits(), np.uint8)[:row * image.height()].reshape(image.height(), row)
            return data[:, :image.width() * 3].reshape(image.height(), image.width(), 3).astype(int)
        ratio = page.video.devicePixelRatioF()
        x, y, w, h = (round(v * ratio) for v in page.video_compositor.geometry().getRect())
        monitor = pixels(QImage(str(seen)).copy(x, y, w, h))
        ffmpeg = str(ffmpeg_tool())
        film, frame, ass = output / 'p-export.mkv', output / 'p-export.png', output / 'p.ass'
        from ..rendering.ass_compiler import compile_ass
        ass.write_text(compile_ass(page.project), encoding='utf-8-sig')
        job = RenderJob(page.project.media.path, str(ass), str(film), RenderSettings(
            container='mkv', encoder='libx264', preset='ultrafast', audio_codec='none', fps=60, quality=0, pixel_format='yuv444p'),
            start_seconds=2.4, duration_seconds=.2, video_graph=capture_video_graph(page.project))

        def export():
            run_render_job(ffmpeg, job)
            run_hidden_subprocess([ffmpeg, '-v', 'error', '-y', '-i', str(film), '-frames:v', '1', str(frame)],
                                  purpose='acceptance frame', check=True, timeout=60)
        failed, gap = in_thread(export, 180), None
        if frame.is_file():
            made = pixels(QImage(str(frame)).scaled(monitor.shape[1], monitor.shape[0], Qt.AspectRatioMode.IgnoreAspectRatio,
                                                    Qt.TransformationMode.SmoothTransformation))
            # The middle of the picture, where she stands; captions have an export route of their own.
            top, bottom, left, right = (round(v) for v in (h * .1, h * .7, w * .3, w * .7))
            away = np.abs(made - monitor)[top:bottom, left:right]
            gap = dict(mean=round(float(away.mean()), 2), share_over_40=round(float((away.max(axis=2) > 40).mean()), 4))
        check('P: 导出的那一帧里有她，和播放器里看到的一样', gap is not None and gap['mean'] < 4 and gap['share_over_40'] < .035,
              dict(gap=gap, failed=failed))
        steps = page.undo_stack.index() - first
        while page.undo_stack.index() > first:
            page.undo_stack.undo()
        settle(800)
        check('P: 一步步撤销，工程回到没有她的时候', not any(c.id == placed[0] for t in page.project.video_tracks for c in t.clips),
              dict(steps=steps))

    def captions():
        from ..exports import gpu_caption_layers, studio_render
        from ..system.platform_media import ffmpeg_tool
        page, folder = opened_studio[-1], output / 'export'
        folder.mkdir()
        ffmpeg = ffmpeg_tool()
        scan = None
        if studio_render.load_encoder_capabilities(ffmpeg) is None:   # a fresh profile: the page reads this once, as it opens
            scan = in_thread(lambda: studio_render.scan_encoder_capabilities(ffmpeg), 150)
        page._open_render_dialog(skip_preflight=True)
        if not check('S: 导出页打开', wait(30000, lambda: page.export_workspace is not None and page.export_workspace.isVisible()), scan):
            return
        ui = page.export_workspace
        nvenc = wait(20000, lambda: ui.encoder.findData('h264_nvenc') >= 0)
        if not check('S: 可以选 H.264 NVENC', nvenc, [str(ui.encoder.itemData(i)) for i in range(ui.encoder.count())]):
            return
        ui.directory.setText(str(folder))
        ui.filename.setText('result')
        ui.filename_prefix.setText('')
        ui.filename_suffix.setText('')
        ui.extension.setCurrentIndex(ui.extension.findData('mp4'))
        ui.encoder.setCurrentIndex(ui.encoder.findData('h264_nvenc'))
        settle(600)
        began, pictures = time.monotonic(), set()
        ui._start()

        def look():
            picture = ui.render_preview.pixmap()
            if picture is not None and not picture.isNull():
                pictures.add(ui.render_preview_time.text())
            return not ui._running
        finished = wait(240000, look)
        settle(800)
        job, film = ui._last_job, next(iter(folder.glob('*.mp4')), None)
        route = (job.completion_metadata or {}).get('caption_route') if job is not None else None
        shot('s-exported')
        check('S: 柔和阴影的字幕在显卡上合成，成片写出来', finished and film is not None and bool(route)
              and route.get('route') == 'card' and route.get('static') is True,
              dict(route=route, said=gpu_caption_layers.route_text(route), seconds=round(time.monotonic() - began, 1),
                   pictures=len(pictures), failure=str(getattr(ui, '_last_failure', '') or '')[:800]))
        if film is None:
            return
        import av
        with av.open(str(film)) as container:
            stream = container.streams.video[0]
            frames, bright = 0, {}
            for picture in container.decode(stream):
                if frames in (30, 57):                            # 0.5 s has a caption, 0.95 s has none
                    luma = picture.to_ndarray(format='gray')
                    bright[frames] = int((luma[int(luma.shape[0] * .6):] > 225).sum())
                frames += 1
            facts = dict(frames=frames, size=[stream.width, stream.height], rate=str(stream.average_rate), audio=len(container.streams.audio),
                         bright=bright)
        check('S: 成片帧数、大小、声音都对，字幕该有时有、该空时空', frames == 1200 and facts['size'] == [1920, 1080] and facts['audio'] == 1
              and bright.get(30, 0) > 3000 and bright.get(57, 1) < 100, facts)
        page._close_export_workspace()
        settle(800)

    def notice():
        from PySide6.QtWidgets import QMessageBox
        from ..app.studio_recognition_notice import loaded, remember
        page = opened_studio[-1]
        remember(window, ('字幕已生成', '完成 1 个', QMessageBox.Icon.Information, ''), 456.4)
        window.showMinimized()
        settle(800)
        from ..app.studio_recognition_notice import come_back
        come_back(window)
        loaded(window)
        up = wait(8000, lambda: getattr(window, '_completion_dialog', None) is not None and window._completion_dialog.isVisible())
        dialog = window._completion_dialog
        words = ' '.join(label.text() for label in dialog.findChildren(type(window.active_tasks_label))) if up else ''
        if up:
            settle(500)
            shot('n-notice', dialog)
            dialog.close()
        settle(500)
        check('N: 工作台识别完弹出完成卡片，最小化时也叫得回来', up and not window.isMinimized() and str(len(page.project.cues)) in words
              and '7:36' in words, words[:300])

    def run_all():
        try:
            window.showNormal()
            window.resize(1500, 980)
            settle(2000)
            for step in (imports, mai, studio, puppet, captions, notice):
                if step in (puppet, captions, notice) and not opened_studio:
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
        page = opened_studio[-1] if opened_studio else None
        if page is not None:
            page.undo_stack.setClean()                              # a generated project: nothing to keep
        result['metrics']['total_s'] = round(time.monotonic() - began_all, 1)
        result['passed'] = bool(result['checks']) and all(c['passed'] for c in result['checks']) and not result['errors']
        save_result()
        window.close()
        QTimer.singleShot(800, app.quit)

    def shutdown():
        result['gui_shutdown'] = True
        save_result()

    app.aboutToQuit.connect(shutdown)
    QTimer.singleShot(3000, run_all)
