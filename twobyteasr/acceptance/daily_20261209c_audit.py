"""Real-window check of the third 2026-12-09 daily: what it adds on top of the daily of 17:13.

Runs only for ``TWOBYTEASR_ACCEPTANCE_SCENARIO=daily-20261209c`` (isolated data, offline, from
``scripts/verify_daily_20261209c_headed.py``; source or frozen). The project is the 3D demo scene
(``layer3d_demo``: five cards fanned out in depth, a flat title, a camera on a turning null).

* Every module the branch changed since the last daily imports in this program (a frozen package
  that misses a dependency shows up here first).
* The 3D engine loads, from inside the package when frozen, and opens a graphics adapter.
* The paused monitor is drawn through it: the frame's scene holds the five cards, seen through the
  demo camera, with a turned card's corners at different depths.
* The transform card shows its 3D switch and rows for a 3D card; 新建摄像机 and the 3D switch are
  one undo step each.
* A film export draws a main-track picture turning in space (foreshortened half way, filling the
  canvas when it faces the viewer).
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

CHANGED = (
    'app.application_settings', 'app.application_settings_ui', 'app.busy_dialog',
    'exports.completion_export', 'exports.effect_frames', 'exports.effect_stream',
    'exports.export_filtergraph', 'exports.gpu_caption_layers', 'exports.native_frame_windows',
    'exports.nested_render', 'exports.parallel_export_policy', 'exports.studio_export_ui',
    'exports.studio_render', 'exports.studio_subtitle_export', 'exports.subtitle_export_process',
    'exports.subtitle_export_task', 'exports.subtitle_export_widgets', 'exports.subtitle_formats_extra',
    'exports.subtitle_text_options', 'exports.video_export', 'glossary.ai_term_distiller',
    'glossary.glossary_harvest_ui', 'glossary.glossary_learning', 'glossary.knowledge_base',
    'glossary.knowledge_base_ui', 'glossary.main_ui_glossary', 'glossary.silent_term_harvester',
    'media.animated_gif', 'media.dubbing', 'playback.adjustment_transform', 'playback.gpu_engine',
    'playback.gpu_scene', 'playback.looks_variations', 'playback.space_composer', 'playback.space_gizmo',
    'playback.video_composition_worker', 'playback.video_compositor', 'projects.auto_pipeline',
    'projects.series_store', 'projects.studio_project', 'projects.studio_save',
    'providers.agent_cli_providers', 'providers.ai_providers', 'providers.api_setup_catalog',
    'providers.asr_provider_snapshot', 'providers.endpoint_editor_ui', 'providers.llm_config',
    'providers.provider_service', 'providers.tts_providers', 'recognition.lama_inpaint',
    'recognition.onscreen_text', 'recognition.visual_context', 'recognition.visual_ocr',
    'rendering.ass_compiler', 'storage.settings', 'studio.ai_actions', 'studio.asset_vault_ui',
    'studio.auto_pipeline_ui', 'studio.camera_card', 'studio.color_grading_ui', 'studio.crop_frame',
    'studio.drag_ghost', 'studio.dubbing_ui', 'studio.gpu_viewport', 'studio.highlight_summary',
    'studio.highlight_summary_ui', 'studio.karaoke_editor_ui', 'studio.keyframe_tools',
    'studio.knowledge_extract_ui', 'studio.layer_cards', 'studio.lively_marks', 'studio.looks_drawer',
    'studio.looks_icons', 'studio.looks_pictograms', 'studio.looks_stage', 'studio.looks_studio_dialog',
    'studio.looks_tools_ui', 'studio.media_pool_view', 'studio.mission_strip_ui',
    'studio.nested_sequence_ui', 'studio.onscreen_text_ui', 'studio.sam2_setup', 'studio.space_rows',
    'studio.space_ui', 'studio.space_views', 'studio.studio_audio_setup', 'studio.studio_finish_flow',
    'studio.studio_lyrics_alignment', 'studio.studio_media_pool_ui', 'studio.studio_review_ui',
    'studio.studio_translation_dialog', 'studio.studio_translation_edit', 'studio.studio_ui',
    'studio.studio_video_flow', 'studio.studio_video_track', 'studio.studio_workspace',
    'studio.subtitle_diff_ui', 'studio.subtitle_sync_ui', 'studio.timeline_add_track',
    'studio.timeline_media_lanes', 'studio.timeline_pointer_motion', 'studio.video_keyframe_editor',
    'studio.video_motion_list', 'studio.visual_context_ui', 'subtitle_rules.karaoke_timing',
    'subtitle_rules.polishing', 'subtitle_rules.refined_translation', 'subtitle_rules.subtitle_diff',
    'subtitle_rules.subtitle_sync', 'subtitle_rules.subtitle_translation', 'timeline.camera3d',
    'timeline.layer3d', 'timeline.parenting', 'timeline.space_commands', 'timeline.space_math',
    'timeline.studio_clip_edit', 'timeline.studio_track_delete', 'timeline.video_keyframes',
)


def start(window, output: Path):
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance()
    output.mkdir(parents=True, exist_ok=True)
    result = dict(checks=[], metrics={}, errors=[], passed=False, pid=os.getpid(),
                  frozen=bool(getattr(sys, 'frozen', False)), executable=sys.executable)
    project_path = Path(os.environ['TWOBYTEASR_STARTUP_PROJECT'])
    hook = sys.excepthook

    def unhandled(kind, value, trace):
        result['errors'].append('unhandled: ' + ''.join(traceback.format_exception(kind, value, trace))[-1500:])
        hook(kind, value, trace)

    sys.excepthook = unhandled

    def save():
        (output / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str), 'utf-8')

    def check(name, ok, detail=None):
        result['checks'].append(dict(name=name, passed=bool(ok), detail=detail))
        save()

    def settle(ms=300, until=None):
        end = time.monotonic() + ms / 1000
        while time.monotonic() < end:
            app.processEvents()
            if until is not None and until():
                return True
            time.sleep(.002)
        return until() if until is not None else True

    def find(page, name):
        return next(((track, clip) for track in page.project.video_tracks for clip in track.clips
                     if track.name == name), (None, None))

    def select(page, track, clip):
        page.timeline.selected_segment_ids = {clip.id}
        page.timeline.video_clip_selected.emit(track.id, clip.id)
        settle(400)

    # ------------------------------------------------------------------ imports
    def imports(_page):
        failed = {}
        began = time.monotonic()
        for name in CHANGED:
            try:
                importlib.import_module('twobyteasr.' + name)
            except Exception as error:  # noqa: BLE001
                failed[name] = f'{type(error).__name__}: {error}'[:300]
        result['metrics']['imports_s'] = round(time.monotonic() - began, 2)
        check(f'imports: the {len(CHANGED)} changed modules import', not failed, failed or None)

    # ------------------------------------------------------------------ engine
    def engine(_page):
        from ..playback import gpu_engine
        done = threading.Event()
        threading.Thread(target=lambda: (gpu_engine.shared(), done.set()), name='acceptance-engine', daemon=True).start()
        settle(30000, until=done.is_set)
        status = gpu_engine.status()
        result['metrics']['engine'] = status
        module = str(status.get('module') or '')
        inside = True
        if result['frozen']:
            bundle = str(getattr(sys, '_MEIPASS', '') or '')
            inside = bool(bundle) and Path(module).resolve().is_relative_to(Path(bundle).resolve())
        check('engine: the 3D engine loads (from the package when frozen) and opens an adapter',
              status.get('loaded') and status.get('engine') and inside and status.get('adapter'),
              dict(module=module, adapter=status.get('adapter'), error=status.get('error')))

    # ------------------------------------------------------------------ the paused monitor
    def monitor(page):
        from ..playback import space_composer
        space_composer.watch(True)
        try:
            before = space_composer.latest()
            page._seek(6.0)
            settle(8000, until=lambda: not page.video._playback_clock.exact_seek_pending)
            fresh = lambda: (space_composer.latest() is not None and space_composer.latest() is not before  # noqa: E731
                             and len(space_composer.latest()[1]['cards']) >= 5)
            if not settle(6000, until=fresh):
                page._seek(6.2)                                     # a second paint once the engine is open
                settle(15000, until=fresh)
            found = space_composer.latest()
            scene = found[1] if found else {}
            cards = scene.get('cards') or []
            depths = [max(c[2] for c in corners) - min(c[2] for c in corners) for _id, corners, *_rest in cards]
            result['metrics']['monitor'] = dict(cards=len(cards), camera=scene.get('camera'),
                                                depth_spread=[round(d, 1) for d in depths], size=scene.get('size'))
            check('monitor: the paused frame is drawn by the engine with the five cards and the demo camera',
                  len(cards) >= 5 and scene.get('camera') and scene.get('view_projection'),
                  result['metrics']['monitor'])
            check('monitor: a turned card stands at different depths (perspective, not a flat picture)',
                  depths and max(depths) > 5, [round(d, 1) for d in depths])
            window.grab().save(str(output / 'monitor-3d.png'))
        finally:
            space_composer.watch(False)

    # ------------------------------------------------------------------ transform card, camera, 3D switch
    def editing(page):
        from ..studio import space_ui
        from ..timeline import camera3d, layer3d
        track, card = find(page, '中')
        rows = getattr(page, 'space_rows', None)
        if track is not None:
            select(page, track, card)
            if rows is not None:
                rows.refresh()
                settle(300)
        check('transform card: a 3D card shows the 3D switch on, with its depth and turn rows',
              rows is not None and rows.switch.isChecked() and rows.keys,
              dict(rows=rows is not None, checked=rows.switch.isChecked() if rows else None,
                   keys=len(rows.keys) if rows else None))
        stack = page.undo_stack
        cameras = lambda: sum(camera3d.enabled(c.effects) for t in page.project.video_tracks for c in t.clips)  # noqa: E731
        count, index = cameras(), stack.index()
        made = space_ui.new_camera(page)
        settle(500)
        one_step = bool(made) and cameras() == count + 1 and stack.index() == index + 1
        stack.undo()
        settle(500)
        check('新建摄像机: one undo step adds a camera, undo takes it away', one_step and cameras() == count,
              dict(made=made, cameras_before=count, after_undo=cameras()))
        track, title = find(page, '标题')
        if title is None:
            check('3D switch: the flat title turns into a 3D layer and back', False, 'no title layer')
            return
        index = stack.index()
        turned = space_ui.set_layer_3d(page, True, title.id)
        settle(400)
        _track, now = find(page, '标题')
        on = turned and layer3d.enabled(now.effects) and stack.index() == index + 1
        stack.undo()
        settle(400)
        _track, now = find(page, '标题')
        check('3D switch: the flat title turns into a 3D layer in one undo step, undo makes it flat',
              on and not layer3d.enabled(now.effects), dict(turned=turned, on=on))

    # ------------------------------------------------------------------ export
    def export(_page):
        from PySide6.QtGui import QImage
        from ..exports.studio_render import RenderJob, RenderSettings, run_render_job
        from ..exports.video_export import capture_video_graph
        from ..projects.studio_project import StudioMedia, SubtitleProject, VideoClip
        from ..rendering.ass_compiler import compile_ass
        from ..system.platform_media import ffmpeg_tool
        from ..system.processes import run_hidden_subprocess
        from ..timeline import layer3d
        from ..timeline.studio_edit_sequence import sequence_of
        from ..timeline.studio_media_pool import sync_linked_av_contract
        folder = output / 'export-3d'
        folder.mkdir(exist_ok=True)
        ffmpeg = ffmpeg_tool()
        source = folder / 'red.mkv'
        run_hidden_subprocess([str(ffmpeg), '-v', 'error', '-y', '-f', 'lavfi', '-i', 'color=red:s=160x90:r=10:d=2',
                               '-c:v', 'ffv1', str(source)], purpose='3d export fixture', check=True, timeout=30)
        film = SubtitleProject(media=StudioMedia(path=str(source), duration_ms=2000, width=160, height=90))
        film.validate()
        asset = film.media_pool[0]
        asset.offline = False
        asset.video_metadata = dict(asset.video_metadata or {}, width=160, height=90, has_video=True, fps=10)
        space = layer3d.cleaned(dict(enabled=True, keys=dict(rotation_y=[(0, 90.), (1000, 0.)])))
        film.video_tracks[0].clips = [VideoClip('card', asset.asset_id, 0, 2000, 0, 2000, effects={layer3d.KEY: space})]
        film.video_tracks[0].locked = False
        sequence_of(film).video_track_locked = False
        sync_linked_av_contract(film)
        ass = folder / 'empty.ass'
        ass.write_text(compile_ass(film), encoding='utf-8-sig')

        def frame_at(seconds):
            movie = folder / f'out{seconds}.mkv'
            job = RenderJob(str(source), str(ass), str(movie),
                            RenderSettings(container='mkv', encoder='libx264', preset='ultrafast', audio_codec='none',
                                           fps=10, quality=0, pixel_format='yuv444p'),
                            start_seconds=seconds, duration_seconds=.3, video_graph=capture_video_graph(film))
            run_render_job(ffmpeg, job)
            picture = folder / f'frame{seconds}.png'
            run_hidden_subprocess([str(ffmpeg), '-v', 'error', '-y', '-i', str(movie), '-frames:v', '1', str(picture)],
                                  purpose='3d export frame', check=True, timeout=30)
            return QImage(str(picture))

        def red_columns(image):
            return sum(image.pixelColor(x, 45).red() > 150 for x in range(image.width()))

        began = time.monotonic()
        half, facing = frame_at(.5), frame_at(1.5)
        result['metrics']['export_s'] = round(time.monotonic() - began, 2)
        columns = dict(half=red_columns(half), facing=red_columns(facing))
        check('export: a main-track picture turning in space is foreshortened half way and fills the canvas facing',
              columns['facing'] == 160 and 70 < columns['half'] < 135, columns)

    def run_all():
        page = None
        try:
            window.showMaximized()
            window.raise_()
            window.activateWindow()
            settle(1500)
            studio = lambda: window.built_page('studio')  # noqa: E731
            window.open_studio_project(str(project_path))
            opened = settle(120000, until=lambda: studio() is not None and studio().project is not None
                            and studio().isVisible() and not window._studio_loading_session.active)
            check('the project opens in the editor', opened)
            if opened:
                page = studio()
                settle(3000)
                for step in (imports, engine, monitor, editing, export):
                    try:
                        step(page)
                    except Exception:  # noqa: BLE001
                        result['errors'].append(f'{step.__name__}: ' + traceback.format_exc())
                    save()
                window.grab().save(str(output / 'studio.png'))
        except Exception:  # noqa: BLE001
            result['errors'].append(traceback.format_exc())
        if page is not None:
            page.undo_stack.setClean()                              # a generated project: nothing to keep
        result['passed'] = bool(result['checks']) and all(c['passed'] for c in result['checks']) and not result['errors']
        save()
        window.close()
        QTimer.singleShot(800, app.quit)

    def shutdown():
        result['gui_shutdown'] = True
        save()

    app.aboutToQuit.connect(shutdown)
    QTimer.singleShot(3000, run_all)
