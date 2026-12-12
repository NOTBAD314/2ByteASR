"""Real-window check of the fourth 12-11 daily: review progress, 联网补充核验 and everything else since 17:30.

Runs only for ``TWOBYTEASR_ACCEPTANCE_SCENARIO=daily-20261211d`` (isolated data, offline, from
``scripts/verify_daily_20261211d_headed.py``; source or frozen). Pointer and keyboard are never used; the text AI and
the web search are stand-ins. The studio part runs on the 3D demo scene of ``daily-20261210``.

* imports: every module changed since the 17:30 daily (2abcf808) imports.
* K: the 3D engine this build runs has the text, paint and shape kernels.
* C: the Cohere worker file this build runs reports small batches on a CPU.
* P: a window of a long review shows on the progress page.
* H: the home switch is open with DeepSeek's own endpoint, and says why it is not with a service that cannot search.
* M: 新建 → 文字图层 / 画笔图层 (one stroke), a star that cuts the film below it, and a Lottie file: mpv draws each of
  them, they play, and the film export draws the same frame the monitor shows.
* R: a picture held longer than five seconds keeps its clips when it is relinked.
* S: the DeepSeek check searches only the doubted word, changes it from a page that names it, keeps the other cues.
"""
from __future__ import annotations

import importlib
import json
import os
import sys
import time
import traceback
from pathlib import Path
from types import SimpleNamespace

CHANGED = ('app.application_settings', 'app.browser_profiles', 'app.dialog_workers', 'app.home_studio_entry',
           'app.link_download_controller', 'app.modal_host_widgets', 'app.recent_project_checks',
           'app.settings_recovery_notice', 'app.ui', 'exports.background_exports_ui', 'exports.cuda_effect_route',
           'exports.effect_frames', 'exports.effect_stream', 'exports.export_media', 'exports.export_scratch',
           'exports.export_validation', 'exports.foreground_export_leave', 'exports.gpu_window_command',
           'exports.hdr_notice', 'exports.mp4_source_ranges', 'exports.native_frame_windows',
           'exports.nested_render', 'exports.parallel_video_export', 'exports.picture_notices',
           'exports.render_cache_codec', 'exports.render_cache_worker', 'exports.roughcut_windows',
           'exports.static_caption_export', 'exports.studio_export_ui', 'exports.studio_render',
           'exports.studio_render_queue', 'exports.video_export', 'glossary.deepseek_term_check',
           'glossary.domain_terms', 'glossary.glossary_skill_ui', 'glossary.main_ui_smart_glossary',
           'glossary.official_dictionary', 'glossary.query_index', 'local_models.alignment_readiness',
           'local_models.model_removal', 'local_models.model_removal_jobs', 'local_models.model_status_cache',
           'local_models.model_storage', 'local_models.model_workshop', 'media.animated_gif',
           'media.indexed_media', 'media.media_ingest', 'media.media_service', 'media.transport_clock',
           'playback.audio_engine', 'playback.audio_graph', 'playback.audio_readiness', 'playback.content_kinds',
           'playback.content_layer', 'playback.frame_readiness', 'playback.matte_paint', 'playback.mpv_graphics',
           'playback.paint_sources', 'playback.paint_store', 'playback.playback_clock', 'playback.playback_plan',
           'playback.puppet_layer', 'playback.puppet_size', 'playback.render_cache_demand',
           'playback.rolling_preview', 'playback.space_composer', 'playback.studio_mpv', 'playback.text_fonts',
           'playback.video_composition_worker', 'playback.video_compositor', 'playback.video_decode_worker',
           'projects.persistence_queue', 'projects.project_cover', 'projects.project_dirty_guard',
           'projects.studio_project', 'projects.studio_project_controller', 'providers.api_setup_dialog',
           'providers.cloud_api_worker', 'providers.cloud_asr_jobs', 'providers.cloud_http_post',
           'providers.mosi_asr', 'providers.poll_backoff', 'providers.usage_ledger', 'puppet.clip_binding',
           'puppet.document', 'puppet.engine_process', 'puppet.engine_renderer', 'puppet.physics',
           'puppet.picture', 'recognition.asr', 'recognition.asr_request_budget',
           'recognition.audio_lane_results', 'recognition.cloud_gap_fill', 'recognition.cohere_backend',
           'recognition.haas_backend', 'recognition.incremental_asr', 'recognition.paid_asr_cache',
           'recognition.pipeline_activity', 'recognition.quiet_cut', 'recognition.streaming_recognition',
           'storage.atomic_files', 'storage.project_stage_history', 'storage.sqlite_paths',
           'storage.storage_service', 'storage.storage_ui', 'storage.studio_settings', 'studio.canvas_clock',
           'studio.canvas_media_binding', 'studio.canvas_native_region', 'studio.canvas_reconcile',
           'studio.canvas_seek', 'studio.color_grading_ui', 'studio.dubbing_ui', 'studio.highlight_summary_ui',
           'studio.knowledge_extract_ui', 'studio.loading_faces', 'studio.lottie_actions', 'studio.matte_card',
           'studio.media_pool_view', 'studio.nested_sequence_ui', 'studio.object_mask_ui',
           'studio.onscreen_text_ui', 'studio.paint_brushes', 'studio.paint_canvas', 'studio.paint_card',
           'studio.paint_card_build', 'studio.paint_card_widgets', 'studio.paint_clone', 'studio.paint_input',
           'studio.paint_live', 'studio.paint_sheet', 'studio.paint_sheet_model', 'studio.paint_tools',
           'studio.parenting_ui', 'studio.picture_editor_keys', 'studio.shape_canvas_tools', 'studio.shape_card',
           'studio.shape_card_parts', 'studio.shape_card_widgets', 'studio.shape_diagram',
           'studio.shape_feather_tool', 'studio.shape_key_tracks', 'studio.shape_operator_widgets',
           'studio.shape_pen_editor', 'studio.shape_preset_widgets', 'studio.shape_style_popover',
           'studio.shortcut_registry', 'studio.studio_batch_timing', 'studio.studio_hub', 'studio.studio_loading',
           'studio.studio_media_availability', 'studio.studio_media_flow', 'studio.studio_media_pool_ui',
           'studio.studio_playback_flow', 'studio.studio_prerender', 'studio.studio_project_flow',
           'studio.studio_readiness', 'studio.studio_ui', 'studio.studio_video_canvas',
           'studio.studio_video_flow', 'studio.studio_video_track', 'studio.studio_workspace',
           'studio.subtitle_navigation', 'studio.subtitle_sync_ui', 'studio.text_canvas_editor',
           'studio.text_card', 'studio.text_card_widgets', 'studio.text_editing', 'studio.text_font_picker',
           'studio.text_layout_map', 'studio.text_paths', 'studio.text_popover', 'studio.timeline_file_drop',
           'studio.timeline_media_lanes', 'studio.wintab_input', 'system.qt_threads',
           'timeline.clip_composition_edit', 'timeline.clip_matte', 'timeline.content_paint',
           'timeline.content_shapes', 'timeline.content_text', 'timeline.lottie_export', 'timeline.lottie_import',
           'timeline.media_generators', 'timeline.nested_sequences', 'timeline.picture_padding',
           'timeline.shape_groups', 'timeline.shape_operators', 'timeline.shape_presets',
           'timeline.source_selection', 'timeline.studio_media_commands', 'timeline.studio_media_pool',
           'timeline.studio_selection', 'timeline.studio_transitions', 'timeline.text_presets',
           'timeline.text_to_shape')

KERNEL = ('render_shapes', 'shape_outlines', 'layout_text', 'outline_text', 'render_text', 'register_font',
          'PaintSession', 'render_paint', 'render_onion', 'register_picture', 'forget_pictures')
LOTTIE = dict(v='5.7.0', fr=30, ip=0, op=240, w=1280, h=720, nm='验收动画', layers=[dict(
    ty=4, nm='方块', ind=1, ip=0, op=240, st=0, sr=1, ks=dict(
        o=dict(a=0, k=100), r=dict(a=0, k=0), a=dict(a=0, k=[0, 0, 0]), s=dict(a=0, k=[100, 100, 100]),
        p=dict(a=1, k=[dict(t=0, s=[200, 600, 0], i=dict(x=[1], y=[1]), o=dict(x=[0], y=[0])), dict(t=240, s=[1080, 600, 0])])),
    shapes=[dict(ty='gr', it=[dict(ty='rc', d=1, p=dict(a=0, k=[0, 0]), s=dict(a=0, k=[160, 160]), r=dict(a=0, k=0)),
                              dict(ty='fl', c=dict(a=0, k=[0, 1, 0, 1]), o=dict(a=0, k=100), r=1),
                              dict(ty='tr', p=dict(a=0, k=[0, 0]), a=dict(a=0, k=[0, 0]), s=dict(a=0, k=[100, 100]),
                                   r=dict(a=0, k=0), o=dict(a=0, k=100))])])])


def start(window, output: Path):
    from PySide6.QtCore import QTimer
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

    def save():
        (output / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str), 'utf-8')

    def check(name, ok, detail=None):
        result['checks'].append(dict(name=name, passed=bool(ok), detail=detail))
        save()

    def settle(ms):
        end = time.monotonic() + ms / 1000
        while time.monotonic() < end:
            app.processEvents()
            time.sleep(.002)

    def wait(ms, until):
        end = time.monotonic() + ms / 1000
        while time.monotonic() < end and not until():
            app.processEvents()
            time.sleep(.002)
        return bool(until())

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

    def kernel():
        from ..playback import gpu_engine
        engine = gpu_engine.module()
        file = getattr(engine, '__file__', None)
        bundle = str(getattr(sys, '_MEIPASS', '') or '')
        inside = not result['frozen'] or bool(file and bundle) and Path(file).resolve().is_relative_to(Path(bundle).resolve())
        missing = [name for name in KERNEL if not hasattr(engine, name)]
        check('K: 这一版的 3D 内核（冻结时在包内）带形状、文字和画笔', engine is not None and inside and not missing,
              dict(file=file, missing=missing))

    def cohere():
        root = Path(getattr(sys, '_MEIPASS', '') or Path(__file__).resolve().parents[2])
        workers = [path for folder in (root, Path(sys.executable).parent) for path in
                   (folder / 'cohere_asr_worker.py', folder / 'workers' / 'cohere_asr_worker.py') if path.is_file()]
        check('C: 这一版带的 Cohere 工作程序在 CPU 上会分小批报进度',
              bool(workers) and all('CPU_BATCH_WINDOWS' in path.read_text('utf-8') for path in workers),
              [str(path) for path in workers])

    def home():
        from ..providers import ai_connection_record, llm_config
        gate, identity = ai_connection_record.service_gate, llm_config.effective_ai_identity
        ai_connection_record.service_gate = lambda *_a, **_k: 'ready'
        shown = {}
        try:
            for name, base in (('deepseek', 'https://api.deepseek.com/v1'), ('openai', 'https://api.openai.com/v1')):
                llm_config.effective_ai_identity = lambda *_a, _n=name, _b=base, **_k: dict(
                    provider=_n, transport='openai_compatible', base_url=_b)
                window.term_search.setChecked(True)
                window._apply_ai_feature_gate()
                window.settings_scroll.ensureWidgetVisible(window.term_search_note)
                settle(700)
                shown[name] = (window.term_search.isEnabled(), window.term_search_note.text())
                shot('home-' + name)
        finally:
            ai_connection_record.service_gate, llm_config.effective_ai_identity = gate, identity
            window._apply_ai_feature_gate()
        check('H: 用 DeepSeek 官方接口时联网补充核验可以打开，并写明上限和费用',
              shown['deepseek'][0] and '30' in shown['deepseek'][1], shown['deepseek'])
        check('H: 不能联网的服务，开关变灰并写明哪些可以用',
              not shown['openai'][0] and 'DeepSeek' in shown['openai'][1], shown['openai'])

    def search():
        import subtitle_core as core
        from ..glossary import domain_terms
        from ..providers import ai_providers, deepseek_tools, llm_config
        from ..providers.asr_provider_snapshot import resolve_provider_snapshot
        from ..recognition.run_context import RuntimeContext, activate_runtime_context
        from ..recognition.transcript_data import SpeechSegment
        queries = []

        def complete(messages, **_kwargs):
            body = json.loads(messages[1]['content'])
            if 'candidates' in body:
                return json.dumps(dict(terms=[dict(term='無感者', guess='無冠者')]))
            ids = [row['id'] for row in body['asr_disputes']]
            return json.dumps(dict(checked_ids=ids, unchecked_ids=[], mappings=[{
                'from': '無感者', 'to': '無冠者', 'source_ids': ids, 'confidence': 'high', 'verification': 'web_official',
                'sources': ['https://wiki.example/a'], 'reason': ''}]))

        def found(_key, query, **_kwargs):
            queries.append(query)
            return [dict(title='無冠者', url='https://wiki.example/a', summary='無冠者というボス', snippet='')]

        saved = (llm_config.read_scoped_api_key, ai_providers.provider_for_stage, deepseek_tools.search)
        llm_config.read_scoped_api_key = lambda *_a: ('stand-in', 'test')
        ai_providers.provider_for_stage = lambda *_a, **_k: SimpleNamespace(complete=complete)
        deepseek_tools.search = found
        try:
            role = dict(provider='deepseek', model='deepseek-v4-flash', transport='openai_compatible',
                        base_url='https://api.deepseek.com/v1', protocol='auto')
            snapshot = resolve_provider_snapshot(dict(
                models={f'{stage}_{key}': value for stage in ('polish', 'group') for key, value in role.items()},
                switches=dict(unified_glm_processing=True)))
            context = RuntimeContext(provider_snapshot=snapshot, event_log_path=str(output / 'search-events.jsonl'))
            context.enable_term_search, context.game_name = True, '鳴潮'
            texts = ['無感者っていうボス', 'はい、残像っていう敵', '残像っていう敵', '無感者っていうのが強い']
            rows = [SpeechSegment(segment_id=i, start=i, end=i + .9, text=text, confidence=.9, words=[], speaker='S01',
                                  moss_text=text, firered_text=text, qwen_asr_text=text) for i, text in enumerate(texts, 1)]
            with activate_runtime_context(context, legacy=core):
                after = [row.text for row in domain_terms.run_optional_term_verification(rows, '验收')]
        finally:
            llm_config.read_scoped_api_key, ai_providers.provider_for_stage, deepseek_tools.search = saved
        check('S: 只搜可疑的词，有出处才改，别的句子一个字不动',
              queries == ['鳴潮 無冠者 日本語 wiki'] and after == [texts[0].replace('無感者', '無冠者'), *texts[1:3],
                                                              texts[3].replace('無感者', '無冠者')],
              dict(queries=queries, after=after))

    def progress():
        from ..recognition.service import PipelineEvent
        window._reset_progress_presentation()
        window._active_job_id, window._recognition_terminal = 'audit', ''
        window._completed_stages, window._skipped_stages, window._failed_stages = {1, 2, 3, 4, 5}, set(), set()
        window._active_stages = {6: dict(label='Cohere Transcribe 2 文字复核', resource='GPU/CPU', started=time.perf_counter() - 300)}
        window._stage_total, window._current_media_total, window._current_media_index = 11, 1, 1
        window.started_at = time.perf_counter() - 400
        window.pages.setCurrentIndex(1)
        window._handle_event(PipelineEvent(kind='pipeline_work_progress', timestamp='', job_id='audit', payload=dict(
            work_id='media:windows:cohere_transcribe', label='Cohere Transcribe 2', state='running', done=312, total=748,
            phase='windows:cohere_transcribe')))
        window._refresh_progress_cards()
        settle(800)
        text = window.active_tasks_label.text()
        shot('progress')
        window._recognition_terminal, window._active_job_id = 'success', ''
        check('P: 长素材复核时进度页写出完成了几段', '312/748' in text, text)

    def motion():
        import shutil
        import threading
        import numpy as np
        from PySide6.QtCore import QEvent, QPointF, Qt
        from PySide6.QtGui import QImage, QMouseEvent
        from ..exports.studio_render import RenderJob, RenderSettings, run_render_job
        from ..exports.video_export import capture_video_graph
        from ..i18n import tr
        from ..rendering.ass_compiler import compile_ass
        from ..studio.lottie_actions import import_files
        from ..system.processes import run_hidden_subprocess
        from ..timeline import clip_matte
        from ..timeline.media_generators import CreateGeneratorCommand, GeneratorSpec
        from PySide6.QtWidgets import QSplitter
        studio = lambda: window.built_page('studio')  # noqa: E731
        window.showMaximized()
        window.open_studio_project(os.environ['TWOBYTEASR_STARTUP_PROJECT'])
        opened = wait(120000, lambda: studio() is not None and studio().project is not None and studio().isVisible()
                      and not window._studio_loading_session.active and studio()._readiness.ready)
        check('M: 工程在工作台里打开', opened)
        if not opened:
            return
        page = studio()
        page.volume_slider.setValue(0)
        settle(3000)
        opened_studio.append(page)                                  # run_all leaves nothing to save when a step fails
        for splitter in page.findChildren(QSplitter):               # the small screen of a private desktop: a larger monitor
            if splitter.orientation() == Qt.Orientation.Vertical and splitter.isAncestorOf(page.video) and splitter.isAncestorOf(page.timeline):
                splitter.setSizes([700, 250])
        settle(1200)
        clips = lambda: {clip.id: (track, clip) for track in page.project.video_tracks for clip in track.clips}  # noqa: E731

        def seek(ms):
            page.video.set_paused(True)
            page._seek(ms / 1000)
            wait(8000, lambda: not page.video._playback_clock.exact_seek_pending)
            settle(900)

        def pixels(path):
            image = QImage(str(path)).convertToFormat(QImage.Format.Format_RGB888)
            row = image.bytesPerLine()
            data = np.frombuffer(image.constBits(), np.uint8)[:row * image.height()].reshape(image.height(), row)
            return data[:, :image.width() * 3].reshape(image.height(), image.width(), 3).astype(int)

        def canvas():
            """mpv's picture of the film alone (nothing selected)."""
            page.video_compositor.set_selected_clip('')
            settle(700)
            canvas.count += 1
            path = output / f'm-{canvas.count}.png'
            page.video.controller.screenshot_to_file(str(path), mode='window', fast=True)
            wait(4000, path.is_file)
            settle(200)
            result['shots'].append(path.name)
            ratio = page.video.devicePixelRatioF()
            x, y, w, h = (round(v * ratio) for v in page.video_compositor.geometry().getRect())
            found = pixels(path)[y:y + h, x:x + w]
            if canvas.size is None:
                canvas.size = found.shape[1], found.shape[0]
            elif canvas.size != (found.shape[1], found.shape[0]):   # a panel moved the monitor's edge by some pixels
                fitted = QImage(found.astype(np.uint8).tobytes(), found.shape[1], found.shape[0], found.shape[1] * 3,
                                QImage.Format.Format_RGB888).scaled(*canvas.size, Qt.AspectRatioMode.IgnoreAspectRatio,
                                                                    Qt.TransformationMode.SmoothTransformation)
                fitted.save(str(output / 'm-fitted.png'))
                found = pixels(output / 'm-fitted.png')
            return found
        canvas.count, canvas.size = 0, None

        def changed(a, b):
            return round(float((np.abs(a - b).max(axis=2) > 40).mean()), 5)

        def yellow(picture):
            red, green, blue = picture[..., 0], picture[..., 1], picture[..., 2]
            return int(((red > 210) & (green > 170) & (blue < 140)).sum())

        def new(label):
            before = set(clips())
            menu = page.media_pool_panel.build_context_menu()
            made = next(a.menu() for a in menu.actions() if a.menu() is not None and a.menu().title() == tr('新建'))
            next(a for a in made.actions() if a.text() == tr(label)).trigger()
            menu.deleteLater()
            settle(1500)
            return [key for key in clips() if key not in before]

        first = page.undo_stack.index()
        seek(2000)
        plain = canvas()
        text = new('文字图层')
        seek(2000)
        shown = canvas()
        check('M: 「新建 → 文字图层」加一层，播放器里画出文字', len(text) == 1 and changed(plain, shown) > .002,
              dict(added=len(text), changed=changed(plain, shown)))

        seek(1000)
        paint = new('画笔图层')
        card, scene = page.paint_card, page.video_compositor
        card.choose_brush('marker')
        card.set_size(40.)
        card.set_colour('#ffd25a')
        settle(400)
        space = card.editor._space()
        for step in range(31):
            kind = (QEvent.Type.MouseButtonPress if step == 0 else QEvent.Type.MouseMove)
            point = QPointF(space.point(150 + step * 30, 330 + (step % 10) * 8))
            app.sendEvent(scene, QMouseEvent(kind, point, QPointF(scene.mapToGlobal(point)), Qt.MouseButton.LeftButton if step == 0
                                             else Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))
            settle(15)
        app.sendEvent(scene, QMouseEvent(QEvent.Type.MouseButtonRelease, point, QPointF(scene.mapToGlobal(point)),
                                         Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier))
        settle(1200)
        strokes = len(card.strokes_here())
        window.grab().save(str(output / 'm-paint-window.png'))
        card.editor.stop()
        seek(2000)
        before, shown = shown, canvas()
        check('M: 「新建 → 画笔图层」画一笔，播放器里看得到这一笔', len(paint) == 1 and strokes == 1 and changed(before, shown) > .005,
              dict(added=len(paint), strokes=strokes, changed=changed(before, shown)))

        lottie = output / '验收动画.json'
        lottie.write_text(json.dumps(LOTTIE, ensure_ascii=False), 'utf-8')
        had = set(clips())
        import_files(page, [lottie], 0)
        wait(20000, lambda: set(clips()) != had)
        seek(2000)
        before, shown = shown, canvas()
        moved = np.abs(before - shown).max(axis=2) > 40
        colour = [round(float(v)) for v in shown[moved].mean(axis=0)] if moved.any() else None
        check('M: 导入 Lottie 文件变成图层，播放器里画出绿色方块', len(set(clips()) - had) >= 1 and moved.mean() > .005
              and colour is not None and colour[1] > colour[0] + 40 and colour[1] > colour[2] + 40,
              dict(added=len(set(clips()) - had), changed=round(float(moved.mean()), 5), colour=colour, message=page.save_state.text()))

        had = set(clips())
        page.undo_stack.push(CreateGeneratorCommand(page.project, GeneratorSpec(
            'shape', shape='star', width=1280, height=720, duration_ms=6000), 0, ''))
        page.timeline.refresh_media_graph()
        star = next(key for key in clips() if key not in had)
        chosen = next(key for key in clips() if key in set(paint))
        from ..timeline.studio_media_commands import media_graph_command
        refused = clip_matte.refusal(page.project, chosen, star)
        if not refused:
            page.undo_stack.push(media_graph_command(page.project, '轨道遮罩', lambda working: clip_matte.put(working, chosen, star)))
        seek(2000)
        before, shown = shown, canvas()
        check('M: 轨道遮罩：星形只让画笔那一层露出星形里的部分', not refused and clip_matte.use_of(clips()[chosen][1].effects) is not None
              and .1 * yellow(before) < yellow(shown) < .9 * yellow(before),
              dict(refused=refused, stroke=[yellow(before), yellow(shown)]))

        clock = lambda: float(page.video._playback_clock.presentation_position_ms())  # noqa: E731
        seek(1000)
        began = clock()
        page._toggle_playback()
        going = wait(8000, lambda: not page.video._paused and clock() > began + 100)
        settle(3000)
        played = clock() - began
        if not page.video._paused:
            page._toggle_playback()
        settle(800)
        check('M: 这些图层叠在一起播放 3 秒照常前进', going and played > 2400, dict(started=going, played_ms=round(played)))

        seek(2000)
        monitor = canvas()
        ffmpeg = shutil.which('ffmpeg')
        ass, film, frame = output / 'm.ass', output / 'm-export.mkv', output / 'm-export.png'
        ass.write_text(compile_ass(page.project), encoding='utf-8-sig')
        job = RenderJob(page.project.media.path, str(ass), str(film), RenderSettings(
            container='mkv', encoder='libx264', preset='ultrafast', audio_codec='none', fps=30, quality=0, pixel_format='yuv444p'),
            start_seconds=2., duration_seconds=.2, video_graph=capture_video_graph(page.project))
        failed, done = [], threading.Event()

        def export():
            try:
                run_render_job(ffmpeg, job)
                run_hidden_subprocess([ffmpeg, '-v', 'error', '-y', '-i', str(film), '-frames:v', '1', str(frame)],
                                      purpose='acceptance frame', check=True, timeout=60)
            except Exception:  # noqa: BLE001
                failed.append(traceback.format_exc())
            done.set()
        threading.Thread(target=export, name='acceptance-export', daemon=True).start()
        wait(120000, done.is_set)
        gap = None
        if frame.is_file():
            image = QImage(str(frame)).scaled(monitor.shape[1], monitor.shape[0], Qt.AspectRatioMode.IgnoreAspectRatio,
                                              Qt.TransformationMode.SmoothTransformation)
            image.save(str(output / 'm-export-fit.png'))
            away = np.abs(pixels(output / 'm-export-fit.png') - monitor)
            gap = dict(mean=round(float(away.mean()), 2), share_over_40=round(float((away.max(axis=2) > 40).mean()), 4))
        check('M: 导出的那一帧和播放器里看到的一样', gap is not None and gap['mean'] < 4 and gap['share_over_40'] < .035,
              dict(gap=gap, failed=failed or None))
        while page.undo_stack.index() > first:
            page.undo_stack.undo()
        settle(500)

    def relink():
        """A picture held 12 s, cut at 7 s, then relinked: both clips stay as they are."""
        from PySide6.QtGui import QColor, QImage
        from ..projects.studio_project import MediaAsset, StudioMedia, SubtitleProject, VideoClip, VideoTrack
        from ..studio.studio_helpers import probe_media_identity
        from ..timeline.studio_media_pool import relink_media_asset
        paths = []
        for name, colour in (('old', '#aa2222'), ('new', '#22aa22')):
            image = QImage(64, 48, QImage.Format.Format_RGB888)
            image.fill(QColor(colour))
            paths.append(output / f'relink-{name}.png')
            image.save(str(paths[-1]))
        identity = probe_media_identity(paths[0])
        project = SubtitleProject(StudioMedia('film.mp4', duration_ms=30_000, width=64, height=48))
        project.validate()
        project.media_pool.append(MediaAsset('still', str(paths[0]), paths[0].name, 'first', identity['duration_ms'],
                                             {'has_video': True, 'width': 64, 'height': 48}, {'has_audio': False}))
        project.video_tracks.append(VideoTrack('V2', 'V2', [
            VideoClip('a', 'still', 0, 7000, 1000, 8000, audio_enabled=False),
            VideoClip('b', 'still', 7000, 12000, 8000, 13000, audio_enabled=False)], z_index=1))
        project.validate()
        spans = lambda: [(c.id, c.source_in_ms, c.source_out_ms, c.timeline_in_ms, c.timeline_out_ms)  # noqa: E731
                         for c in project.video_tracks[-1].clips]
        before = spans()
        replaced = probe_media_identity(paths[1])
        relink_media_asset(project, 'still', paths[1], fingerprint=str(replaced['fingerprint']), identity=replaced)
        project.validate()
        check('R: 拉长过 5 秒的图片重新链接后，片段不被截短也不被删掉', spans() == before and len(before) == 2,
              dict(before=before, after=spans()))

    def run_all():
        try:
            window.showNormal()
            window.resize(1500, 980)
            if window.pages.currentWidget() is not window.__dict__.get('settings_scroll'):
                window._return_to_settings()
            settle(2000)
            for step in (imports, kernel, cohere, home, search, progress, relink, motion):
                began = time.monotonic()
                try:
                    step()
                except Exception:  # noqa: BLE001
                    result['errors'].append(f'{step.__name__}: ' + traceback.format_exc())
                result['metrics'][f'{step.__name__}_s'] = round(time.monotonic() - began, 1)
                save()
        except Exception:  # noqa: BLE001
            result['errors'].append(traceback.format_exc())
        page = opened_studio[-1] if opened_studio else None
        if page is not None:
            page.undo_stack.setClean()                              # a generated project: nothing to keep
        result['metrics']['total_s'] = round(time.monotonic() - began_all, 1)
        result['passed'] = bool(result['checks']) and all(c['passed'] for c in result['checks']) and not result['errors']
        save()
        window.close()
        QTimer.singleShot(800, app.quit)

    def shutdown():
        result['gui_shutdown'] = True
        save()

    app.aboutToQuit.connect(shutdown)
    QTimer.singleShot(3000, run_all)
