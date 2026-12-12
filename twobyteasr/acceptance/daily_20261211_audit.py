"""Real-window check of the 12-11 daily: the branch since the 12-10 04:15 daily (f983449b).

Runs only for ``TWOBYTEASR_ACCEPTANCE_SCENARIO=daily-20261211`` (isolated data, offline, from
``scripts/verify_daily_20261211_headed.py``; source or frozen) on the 3D demo scene of
``daily-20261210`` (five cards in depth, a flat title, a camera, 方向卡 and a parent/child picture
pair after the film). Pointer and keyboard are never used.

* Z: nothing of the puppet engine is loaded and no optional component is offered (zero burden).
* imports: every ``twobyteasr`` module changed or added since the daily imports (puppet and
  acceptance modules aside).
* engine: the 3D engine loads (from inside the package when frozen) and opens an adapter.
* S: the media pool's 新建 menu has no 形状图层 (left out of this daily) and the type filter no
  shape entry.
* P1: background pre-rendering is off by default: paused for 4 s on a multi-track project, no
  render starts; 渲染工作区 stays offered.
* P2: the settings page shows 暂停时自动预渲染, off.
* P3: 渲染工作区 over 0–2 s finishes, its blocks are on disk, the window keeps answering; after it,
  moving the playhead starts nothing.
* P4: playing 2 s with automatic rendering off moves the picture and starts no render.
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
    'app.application_settings', 'app.application_settings_ui', 'app.ask_bunny_button', 'app.bunny_loop_player',
    'app.bunny_resident', 'app.candy_message', 'app.candy_prompt', 'app.community_links', 'app.home_tour',
    'app.idle_prepare', 'app.modal_host_widgets', 'app.newbie_tasks', 'app.render_cache_preferences',
    'app.support_entry', 'app.support_letter', 'app.ui', 'app.ui_zoom', 'app.update_dialog',
    'app.window_constraints', 'design.app_events', 'design.bunny_mascot', 'design.candy_prompt_qss',
    'design.combo_popup', 'design.control_qss', 'design.dialog_surface_motion', 'design.frame_clock',
    'design.gui_heartbeat', 'design.main_ui_dialogs', 'design.main_ui_popup', 'design.popup_corners',
    'design.press_motion', 'design.smooth_scroll', 'design.soft_dialog_qss', 'design.soft_qss',
    'design.studio_qss', 'design.theme_scopes', 'design.transitions', 'design.window_scrim',
    'diagnostics.build_identity', 'diagnostics.gui_performance', 'diagnostics.gui_stall_watchdog',
    'diagnostics.support_dialog', 'diagnostics.window_lifecycle', 'exports.cuda_driver', 'exports.cuda_effect_ptx',
    'exports.cuda_effect_route', 'exports.effect_frames', 'exports.effect_stream', 'exports.export_filtergraph',
    'exports.export_index_cache', 'exports.export_media', 'exports.native_frame_windows', 'exports.nested_render',
    'exports.parallel_export_policy', 'exports.parallel_video_export', 'exports.render_cache_codec',
    'exports.render_cache_worker', 'exports.render_chunks', 'exports.studio_export_ui', 'exports.studio_render',
    'exports.video_export', 'glossary.ai_term_distiller', 'glossary.ai_term_text', 'glossary.glossary_harvest_ui',
    'glossary.glossary_proofread', 'glossary.main_ui_glossary', 'glossary.proofread_caption_list',
    'glossary.proofread_term_list', 'glossary.scheme_glossary', 'glossary.term_batch', 'glossary.term_editing',
    'glossary.term_import_ui', 'local_models.model_runtime_cleanup', 'local_models.model_storage',
    'local_models.model_workshop', 'local_models.optional_components', 'local_models.optional_components_ui',
    'local_models.removal_prompts', 'local_models.storage_cleanup_dialog', 'local_models.storage_leftovers',
    'media.animated_gif', 'playback.blend_modes', 'playback.chapter_bar_placement',
    'playback.chapter_progress_bar', 'playback.color_grading_engine', 'playback.content_layer',
    'playback.crop_shape', 'playback.decoded_slots', 'playback.effect_gpu', 'playback.effect_shaders',
    'playback.frame_replay', 'playback.gpu_engine', 'playback.gpu_scene', 'playback.layer_crop',
    'playback.live_effects', 'playback.looks_engine', 'playback.looks_shaders', 'playback.playback_clock',
    'playback.playback_gc_budget', 'playback.playback_plan', 'playback.render_cache_demand',
    'playback.render_cache_handoff', 'playback.render_cache_settings', 'playback.render_cache_transport',
    'playback.render_cache_verify', 'playback.space_composer', 'playback.space_gizmo', 'playback.transition_looks',
    'playback.video_composition_worker', 'playback.video_compositor', 'playback.video_decode_pipe',
    'playback.video_decode_worker', 'projects.auto_pipeline', 'projects.color_names', 'projects.edit_journal',
    'projects.persistence_queue', 'projects.project_read_cache', 'projects.save_changes_dialog',
    'projects.series_guess', 'projects.series_store', 'projects.studio_project', 'projects.studio_runtime_state',
    'projects.studio_save', 'providers.provider_stream', 'providers.reasoning_adapter',
    'recognition.recognition_history', 'rendering.ass_compile_actor', 'repository_download',
    'storage.render_cache_space', 'storage.settings', 'storage.storage_service', 'studio.asset_vault_grid',
    'studio.asset_vault_ui', 'studio.canvas_overlays', 'studio.canvas_transport',
    'studio.caption_seek_preparation', 'studio.chapter_bar_ai', 'studio.chapter_bar_tuning',
    'studio.chapter_bar_ui', 'studio.chapter_manuscript', 'studio.chapter_plan_ai', 'studio.chapter_wizard',
    'studio.chapter_wizard_look', 'studio.chapter_wizard_place', 'studio.chapter_wizard_split',
    'studio.color_grading_ui', 'studio.crop_frame', 'studio.crop_shape_editor', 'studio.effects_library_ui',
    'studio.history_drawer_ui', 'studio.keyframe_panel_page', 'studio.layer_cards', 'studio.looks_studio_dialog',
    'studio.media_pool_view', 'studio.mission_strip_ui', 'studio.nested_sequence_ui', 'studio.object_mask_tool',
    'studio.object_mask_ui', 'studio.parenting_ui', 'studio.series_episode_prompt', 'studio.series_folder_card',
    'studio.series_folder_flow', 'studio.shortcut_registry', 'studio.source_timeline_drop',
    'studio.source_view_size', 'studio.space_rows', 'studio.splitter_drag', 'studio.studio_cue_controller',
    'studio.studio_find_replace', 'studio.studio_finish_flow', 'studio.studio_helpers', 'studio.studio_loading',
    'studio.studio_media_drop', 'studio.studio_media_pool_ui', 'studio.studio_playback_flow',
    'studio.studio_prerender', 'studio.studio_project_flow', 'studio.studio_qc_worker', 'studio.studio_readiness',
    'studio.studio_review_ui', 'studio.studio_shortcut_actions', 'studio.studio_source_monitor',
    'studio.studio_timeline', 'studio.studio_ui', 'studio.studio_video_flow', 'studio.studio_video_track',
    'studio.studio_workspace', 'studio.term_harvest_window', 'studio.timeline_add_track',
    'studio.timeline_file_drop', 'studio.timeline_geometry', 'studio.timeline_lane_target',
    'studio.timeline_media_lanes', 'studio.timeline_paint', 'studio.timeline_pointer_motion',
    'studio.timeline_pointer_press', 'studio.timeline_track_height', 'studio.timeline_viewport',
    'studio.transport_cursor_overlay', 'studio.video_inspector_widgets', 'studio.video_keyframe_editor',
    'studio.video_motion_list', 'studio.video_property_keys', 'subtitle_rules.qc_process', 'system.idle_pool',
    'system.resident_worker', 'timeline.camera3d', 'timeline.clip_composition_edit',
    'timeline.clip_effect_command', 'timeline.content_shapes', 'timeline.media_generators',
    'timeline.media_lane_index', 'timeline.parenting', 'timeline.source_selection', 'timeline.space_commands',
    'timeline.studio_media_pool',
)


def start(window, output: Path):
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance()
    output.mkdir(parents=True, exist_ok=True)
    result = dict(checks=[], metrics={}, errors=[], shots=[], passed=False, pid=os.getpid(),
                  frozen=bool(getattr(sys, 'frozen', False)), executable=sys.executable)
    project_path = Path(os.environ['TWOBYTEASR_STARTUP_PROJECT'])
    hook = sys.excepthook
    began_all = time.monotonic()
    puppet_at_start = sorted(name for name in sys.modules if name.startswith('twobyteasr.puppet'))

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

    def shot(name, widget=None):
        settle(250)
        window.grab().save(str(output / f'{name}.png'))
        result['shots'].append(f'{name}.png')
        if widget is not None:
            widget.grab().save(str(output / f'{name}-detail.png'))
            result['shots'].append(f'{name}-detail.png')

    def seek(page, ms):
        page.video.set_paused(True)
        page._seek(ms / 1000)
        settle(8000, until=lambda: not page.video._playback_clock.exact_seek_pending)
        if abs(int(page.timeline.playhead_ms) - ms) > 40:
            page.timeline.set_playhead(ms)
        settle(300)

    def render_threads():
        return [t.name for t in threading.enumerate() if t.name == 'studio-prerender' and t.is_alive()]

    class Heartbeat:
        """The longest gap between 4 ms timer ticks of the window thread while it runs."""
        def __init__(self):
            self.last, self.gaps = None, []
            self.timer = QTimer(interval=4)
            self.timer.timeout.connect(self.tick)

        def tick(self):
            now = time.perf_counter()
            if self.last is not None:
                self.gaps.append((now - self.last) * 1000)
            self.last = now

        def __enter__(self):
            self.timer.start()
            return self

        def __exit__(self, *_):
            self.timer.stop()

        def summary(self):
            gaps = sorted(self.gaps)
            if not gaps:
                return {}
            return dict(ticks=len(gaps), max_ms=round(gaps[-1], 1), p99_ms=round(gaps[int(len(gaps) * .99) - 1], 1),
                        over_50=sum(1 for g in gaps if g > 50), over_100=sum(1 for g in gaps if g > 100))

    # ------------------------------------------------------------------ Z: zero burden
    def z_zero_burden(_page):
        from ..local_models import optional_components
        offered = list(optional_components.downloadable())
        loaded = sorted(name for name in sys.modules if name.startswith('twobyteasr.puppet'))
        check('Z: 木偶引擎模块没有载入，也没有可下载的扩展组件（木偶入口不出现）',
              not puppet_at_start and not loaded and not offered,
              dict(at_start=puppet_at_start, now=loaded, offered=[str(item) for item in offered][:5]))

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
        check(f'imports: 日常之后改动 / 新增的 {len(CHANGED)} 个模块都能导入', not failed, failed or None)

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
        check('engine: 3D 内核能载入（冻结时从包内）并打开图形适配器',
              status.get('loaded') and status.get('engine') and inside and status.get('adapter'),
              dict(module=module, adapter=status.get('adapter'), error=status.get('error')))

    # ------------------------------------------------------------------ S: no shape layer entry
    def s_shape_entry(page):
        from PySide6.QtWidgets import QMenu
        pool = getattr(page, 'media_pool_panel', None)
        if pool is None:
            check('S: 素材池「新建」里没有「形状图层」', False, 'no media pool panel')
            return
        menu = QMenu()
        pool._add_new_actions(menu)
        labels = [action.text() for action in menu.actions()]
        kinds = [key for key, _label in type(pool)._KINDS]
        menu.deleteLater()
        check('S: 素材池「新建」里没有「形状图层」，类型筛选也没有',
              not any('形状' in text or 'Shape' in text for text in labels) and 'shape' not in kinds,
              dict(menu=labels, kinds=kinds))

    # ------------------------------------------------------------------ P1: automatic rendering is off
    def p1_automatic_off(page):
        from ..playback.render_cache_settings import automatic, options
        area = page._render_work_area
        seek(page, 2000)
        tracks = len(page.project.video_tracks)
        settle(4000)
        detail = dict(automatic=automatic(), enabled=options()[0], tracks=tracks, running=area.running,
                      threads=render_threads(), rows=len(area.rows),
                      ready=sum(1 for row in area.rows.values() if row.get('path')),
                      action=area.action.isEnabled())
        result['metrics']['p1'] = detail
        check('P1: 默认不在暂停时自动预渲染（多轨工程暂停 4 秒没有开始渲染），「渲染工作区」仍可用',
              not automatic() and options()[0] and tracks > 1 and not area.running and not render_threads()
              and not detail['ready'] and area.action.isEnabled(), detail)

    # ------------------------------------------------------------------ P2: the setting
    def p2_setting(_page):
        from ..app.application_settings_ui import ApplicationSettingsDialog
        folder = output / 'settings-root'
        folder.mkdir(exist_ok=True)
        dialog = ApplicationSettingsDialog(window, {}, folder, browse=lambda *a: None,
                                           clear_recent=lambda: None, reset_layout=lambda: None)
        try:
            dialog.resize(980, 760)
            dialog.show()
            opened = dialog.ensure_section('高级设置')
            settle(900)
            usage = getattr(dialog, 'render_cache_usage', None)
            switch = getattr(usage, 'auto', None)
            if switch is not None:
                area = usage.parentWidget()
                from PySide6.QtWidgets import QScrollArea
                while area is not None and not isinstance(area, QScrollArea):
                    area = area.parentWidget()
                if area is not None:
                    area.ensureWidgetVisible(usage, 0, 160)
                settle(700)
                dialog.grab().save(str(output / 'p2-settings.png'))
                result['shots'].append('p2-settings.png')
            check('P2: 设置 → 高级设置有「暂停时自动预渲染」开关，默认关',
                  opened and switch is not None and not switch.isChecked(),
                  dict(opened=opened, present=switch is not None,
                       checked=None if switch is None else switch.isChecked(),
                       name=None if switch is None else switch.accessibleName()))
        finally:
            dialog.hide()
            dialog.deleteLater()
            settle(400)

    # ------------------------------------------------------------------ P3: manual render work area
    def p3_manual(page):
        from ..projects.project_range import set_range
        area = page._render_work_area
        stack = page.undo_stack
        index = stack.index()
        seek(page, 500)
        set_range(page.project, 0, 2000, stack)
        settle(600)
        began = time.monotonic()
        with Heartbeat() as beat:
            area.action.trigger()
            started = settle(15000, until=lambda: area.running)
            finished = settle(240000, until=lambda: (not area.running and area.complete) or bool(area.error))
        seconds = round(time.monotonic() - began, 1)
        rows = {n: dict(frames=row.get('frames'), path=row.get('path'), wanted=row.get('wanted'))
                for n, row in area.rows.items()}
        ready = [row for row in rows.values() if row['path']]
        on_disk = [row for row in ready if Path(str(row['path'])).is_file()]
        frames = sum(int(row['frames'] or 0) for row in ready)
        wanted = int(float(getattr(area, 'fps', 30) or 30) * 1.9)    # 0–2 s at the project's rate
        detail = dict(started=started, finished=finished, seconds=seconds, error=area.error, rows=len(rows),
                      ready=len(ready), on_disk=len(on_disk), frames=frames, wanted_frames=wanted,
                      sample=[Path(str(row['path'])).name[-40:] for row in ready[:3]], heartbeat=beat.summary())
        result['metrics']['p3'] = detail
        shot('p3-rendered-bar', page.timeline)
        check('P3: 「渲染工作区」渲染 0–2 秒完成，各块的文件都在磁盘上',
              started and finished and not area.error and ready and len(on_disk) == len(ready) and frames >= wanted,
              detail)
        # After a finished manual render, moving the playhead does not start an automatic one.
        seek(page, 9000)
        settle(3000)
        after = dict(running=area.running, threads=render_threads())
        check('P3: 手动渲染完成后移动播放头，不会自动开始新的渲染', not area.running and not render_threads(), after)
        while stack.index() > index:
            stack.undo()
        settle(500)

    # ------------------------------------------------------------------ P4: playback with automatic off
    def p4_playback(page):
        canvas = page.video
        if hasattr(page, 'volume_slider'):
            page.volume_slider.setValue(0)
        seek(page, 3000)
        clock = lambda: float(canvas._playback_clock.presentation_position_ms())  # noqa: E731
        before = clock()
        with Heartbeat() as beat:
            page._toggle_playback()
            started = settle(8000, until=lambda: not canvas._paused and clock() > before + 100)
            settle(2000)
            after = clock()
            threads = render_threads()
            if not canvas._paused:
                page._toggle_playback()
            settle(800)
        detail = dict(started=started, played_ms=round(after - before), threads=threads,
                      running=page._render_work_area.running, heartbeat=beat.summary(),
                      status=str(getattr(getattr(page, 'save_state', None), 'text', lambda: '')())[:200],
                      title=window.windowTitle()[:200])
        result['metrics']['p4'] = detail
        check('P4: 自动预渲染关着时播放 2 秒画面照常前进，没有启动渲染',
              started and detail['played_ms'] >= 1500 and not threads and not detail['running'], detail)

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
            result['metrics']['opened_s'] = round(time.monotonic() - began_all, 1)
            check('工程在工作台里打开', opened)
            if opened:
                page = studio()
                settle(3000)
                for step in (z_zero_burden, p1_automatic_off, imports, engine, s_shape_entry, p2_setting,
                             p3_manual, p4_playback):
                    step_began = time.monotonic()
                    try:
                        step(page)
                    except Exception:  # noqa: BLE001
                        result['errors'].append(f'{step.__name__}: ' + traceback.format_exc())
                    result['metrics'][f'{step.__name__}_s'] = round(time.monotonic() - step_began, 1)
                    save()
                shot('studio')
        except Exception:  # noqa: BLE001
            result['errors'].append(traceback.format_exc())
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
