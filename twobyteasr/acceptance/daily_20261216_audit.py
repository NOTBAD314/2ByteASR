"""Real-window check of the 12-16 daily: everything changed since 12-15b loads, and a 4K film with captions comes out.

Runs only for ``TWOBYTEASR_ACCEPTANCE_SCENARIO=daily-20261216`` (isolated data, offline, from
``scripts/verify_daily_20261216_headed.py``; source or frozen). The user's pointer and keyboard are never used. The
workbench's own changes have scenarios of their own: ``canvas-fixes``, ``panel-layout``, ``candidate-workbench`` and
``quick-palette``.

* imports: every module changed since the 12-15b daily (87d67119) imports.
* G: 《白银之城》 is among the games, by its English name too, with its word lists beside the program.
* E: 4K films with ordinary captions exported from the export page with NVENC: a whole film, whose captions are
  laid on the card, and the same film cut into two pieces.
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

CHANGED = ('app.bunny_fx_tools', 'app.bunny_howto', 'app.bunny_manual', 'app.bunny_tips', 'app.bunny_tools',
           'app.studio_module_preload', 'app.tutorial_chapters', 'app.ui', 'caption_design.authored_generation',
           'caption_design.authored_preview', 'caption_design.authored_prompt', 'caption_design.authored_repair',
           'caption_design.authored_visual_revision', 'caption_design.candidate_advice',
           'caption_design.candidate_controls', 'caption_design.candidate_rail', 'caption_design.candidate_scene',
           'caption_design.candidate_stage', 'caption_design.candidate_viewer', 'caption_design.candidate_words',
           'caption_design.caption_creative_pipeline', 'caption_design.caption_material_direction',
           'caption_design.caption_reference_search', 'caption_design.caption_templates',
           'caption_design.composed_text_probe', 'caption_design.design_effort', 'caption_design.design_guidance',
           'caption_design.design_progress', 'caption_design.design_recovery', 'caption_design.design_task_budget',
           'caption_design.lettering_check', 'caption_design.picture_check', 'caption_design.pixel_motion',
           'caption_design.source_artifact', 'caption_design.studio_ai', 'caption_design.studio_theme_draft',
           'caption_design.subject_references', 'caption_design.theme_concept_dialog', 'caption_design.theme_draft',
           'caption_design.theme_generation_policy', 'caption_design.web_theme', 'caption_style.caption_attributes',
           'caption_style.caption_keyframe_editor', 'caption_style.caption_motion_list',
           'caption_style.caption_transform_panel', 'caption_style.collision_layout',
           'caption_style.motion_controls_ui', 'caption_style.motion_inspector_ui',
           'caption_style.studio_style_controller', 'design.studio_qss', 'design.ui_motion',
           'diagnostics.build_identity', 'diagnostics.process_diagnostics', 'exports.av_validation',
           'exports.cuda_effect_route', 'exports.gpu_caption_layers', 'exports.parallel_video_export',
           'exports.render_chunks', 'exports.studio_render', 'glossary.catalog_metadata', 'media.animated_gif',
           'media.link_manifest', 'media.media_ingest', 'media.media_service', 'playback.chapter_bar_placement',
           'playback.chapter_progress_bar', 'playback.studio_mpv', 'playback.video_compositor',
           'projects.project_snapshot', 'projects.studio_project', 'projects.studio_project_controller',
           'projects.studio_revisions', 'providers.agent_cli_providers', 'providers.ai_providers',
           'providers.codex_cli_provider', 'providers.provider_input_budget', 'storage.storage_service',
           'studio.ai_palette_ui', 'studio.caption_clipboard', 'studio.chapter_actions', 'studio.chapter_bar_ai',
           'studio.chapter_bar_art', 'studio.chapter_bar_tuning', 'studio.chapter_wizard',
           'studio.chapter_wizard_look', 'studio.clip_attributes_ui', 'studio.clip_gain_popup',
           'studio.color_grading_ui', 'studio.design_effort_ui', 'studio.edit_journal_capture',
           'studio.effects_library_ui', 'studio.effects_list_card', 'studio.effects_list_data',
           'studio.effects_list_rows', 'studio.effects_list_view', 'studio.effects_stage_frames',
           'studio.frame_hold_menu', 'studio.highlight_evidence', 'studio.looks_studio_dialog',
           'studio.object_mask_ui', 'studio.palette_aliases', 'studio.palette_effects', 'studio.palette_key',
           'studio.palette_match', 'studio.palette_place', 'studio.palette_places', 'studio.panel_layout',
           'studio.panel_layout_ui', 'studio.project_canvas', 'studio.quick_command_palette',
           'studio.shortcut_registry', 'studio.studio_advanced_flow', 'studio.studio_ai_flow',
           'studio.studio_cue_controller', 'studio.studio_highlight_ui', 'studio.studio_media_drop',
           'studio.studio_media_flow', 'studio.studio_media_pool_ui', 'studio.studio_shortcuts',
           'studio.studio_timeline', 'studio.studio_ui', 'studio.studio_video_flow', 'studio.studio_video_track',
           'studio.studio_workspace', 'studio.timeline_file_drop', 'studio.timeline_hit_testing',
           'studio.timeline_media_lanes', 'studio.timeline_paint', 'studio.timeline_pointer_press',
           'studio.timeline_selection', 'studio.timeline_track_gain', 'studio.timeline_waveform_lanes',
           'studio.tool_panel_pages', 'studio.video_filmstrip', 'studio.video_motion_list',
           'studio.workspace_store', 'timeline.clip_attributes', 'timeline.clip_gain', 'timeline.frame_hold',
           'timeline.held_pictures', 'timeline.source_selection', 'timeline.studio_clip_edit',
           'timeline.studio_media_commands', 'timeline.studio_media_pool', 'timeline.studio_track_delete')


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

    def glossary():
        import subtitle_core
        from ..glossary.catalog_metadata import BUILTIN_GAME_PROFILES, canonicalize_runtime_game_name
        profiles = Path(subtitle_core.GAME_PROFILES_PATH)
        terms = {row['canonical'] for row in json.loads(profiles.read_text('utf-8-sig'))['profiles'].get('白银之城', {}).get('terms', ())}
        lists = [profiles.parent / 'lexicons' / f'silver_palace_{name}.json' for name in ('characters', 'terms')]
        check('G: 内置《白银之城》，英文名也认得，词条和词表都在', '白银之城' in BUILTIN_GAME_PROFILES
              and canonicalize_runtime_game_name('Silver Palace') == '白银之城' and {'灰姑娘', '潮汐骑士团', '反应釜'} <= terms
              and all(path.is_file() for path in lists), dict(terms=len(terms), lists=[str(path) for path in lists]))

    def studio(path=None):
        window.showMaximized()
        path, page = path or os.environ['TWOBYTEASR_STARTUP_PROJECT'], lambda: window.built_page('studio')
        before = page().project if opened else None
        window.open_studio_project(path)
        ready = wait(120000, lambda: page() is not None and page().project not in (None, before) and page().isVisible()
                     and not window._studio_loading_session.active and page()._readiness.ready)
        if check(f'工程在工作台里打开：{Path(path).stem}', ready):
            opened.append(page())
            page().volume_slider.setValue(0)
            wait(2000)
            shot(f'{Path(path).stem}')
        return ready

    def export(name, length, card):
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
        check(f'E: {name}：4K 成片写出来了，用的是显卡编码' + ('，字幕在显卡上叠加' if card else ''), finished and film is not None
              and facts.get('actual_encoder') == 'h264_nvenc' and (not card or (route or {}).get('route') == 'card'),
              dict(seconds=round(seconds, 1), route=route, said=gpu_caption_layers.route_text(route) if route else '',
                   parallel=facts.get('parallel_selection'), segments=facts.get('parallel_segments'),
                   warnings=facts.get('completion_warnings'), encoder=facts.get('actual_encoder'),
                   failure=str(getattr(ui, '_last_failure', '') or '')[:800]))
        if film is None:
            return
        import av
        rows, frames = {}, 0
        with av.open(str(film)) as container:
            stream = container.streams.video[0]
            size, rate, sound = [stream.width, stream.height], str(stream.average_rate), len(container.streams.audio)
            for picture in container.decode(stream):
                if frames in (15, 28, 195, 208):        # 0.5 and 6.5 s have a caption, 0.93 and 6.93 s have none
                    luma = picture.to_ndarray(format='gray')
                    rows[frames] = int((luma[int(luma.shape[0] * .6):] > 225).sum())
                frames += 1
        result['metrics'][name] = dict(seconds=round(seconds, 1), film_seconds=length, times=round(length / seconds, 2))
        check(f'E: {name}：成片是 4K、帧数和声音都对，字幕该有时有、该空时空',
              size == [3840, 2160] and frames == length * 30 and sound == 1 and min(rows.get(15, 0), rows.get(195, 0)) > 10000
              and max(rows.get(28, 1 << 30), rows.get(208, 1 << 30)) < 200, dict(frames=frames, size=size, rate=rate, audio=sound, bright=rows))
        page._close_export_workspace()
        wait(800)

    def whole():
        export('whole', 16, True)

    def cut():
        path = Path(os.environ['TWOBYTEASR_STARTUP_PROJECT'])
        opened[-1].undo_stack.setClean()
        if studio(str(path.with_name('cut.2byteproj'))):
            export('cut', 12, False)

    def run_all():
        try:
            window.showNormal()
            window.resize(1500, 980)
            wait(2000)
            for step in (imports, glossary, studio, whole, cut):
                if step in (whole, cut) and not opened:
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
