"""Real-window check of the third 12-12 daily: saving, conflicts, nested editing and quick edits in the workbench.

Runs only for ``TWOBYTEASR_ACCEPTANCE_SCENARIO=daily-20261212c`` (isolated data, offline, from
``scripts/verify_daily_20261212c_headed.py``; source or frozen). Pointer and keyboard are never used.

* imports: every module changed since the 12-12 01:27 daily (afdedbff) imports.
* S: text typed in the caption list and not yet committed is in the file after a save; undo and redo follow.
* N: a nested edit comes back, adding captions there is off, and it is in the file after a save.
* R: the project reopened from the disk is the one that was saved, with the version before it as its backup.
* C: a file another writer replaced is not overwritten; reloading asks, then shows the version on the disk.
* Q: selecting and committing captions stay responsive and every text can be undone.
"""
from __future__ import annotations

import importlib
import json
import os
import sys
import time
import traceback
from pathlib import Path

CHANGED = ('app.home_studio_entry', 'app.stage_retry_commit', 'app.stage_retry_ui', 'app.ui', 'caption_style.caption_parents',
           'caption_style.motion_inspector_ui', 'caption_style.studio_style_controller', 'design.studio_qss',
           'design.transitions', 'exports.effect_frames', 'exports.effect_stream', 'exports.export_filtergraph',
           'exports.export_media', 'exports.frame_export', 'exports.studio_render_ui',
           'exports.studio_subtitle_export', 'exports.subtitle_formats_extra', 'exports.subtitle_metadata',
           'exports.video_export', 'glossary.glossary_learning', 'glossary.glossary_proofread',
           'glossary.multilingual_terms', 'glossary.multilingual_terms_ui', 'glossary.term_usage',
           'glossary.term_window', 'glossary.translation_terms_import', 'glossary.translation_terms_ui',
           'i18n_widgets', 'local_mcp.mcp_stdio', 'local_mcp.production', 'local_mcp.production_puppet',
           'local_mcp.puppet_observer', 'local_mcp.puppet_steps', 'local_mcp.puppet_tools', 'media.redaction',
           'media.smart_object_mask', 'playback.audio_engine', 'playback.audio_graph', 'playback.canvas_background',
           'playback.frame_replay', 'playback.playback_gc_budget', 'playback.puppet_layer', 'playback.puppet_size',
           'playback.studio_mpv', 'playback.video_composition_worker', 'playback.video_compositor',
           'projects.document_read', 'projects.persistence_queue', 'projects.project_dirty_guard',
           'projects.project_disk', 'projects.project_read_cache', 'projects.recognition_evidence_store',
           'projects.studio_project', 'projects.studio_project_controller', 'projects.studio_save',
           'projects.studio_session', 'providers.cloud_asr_jobs', 'puppet.ai_layers', 'puppet.ai_pose',
           'puppet.atlas', 'puppet.auto_rig', 'puppet.clip_binding', 'puppet.document', 'puppet.dragonbones_import',
           'puppet.engine_process', 'puppet.engine_renderer', 'puppet.held_mesh', 'puppet.layers',
           'puppet.parameters', 'puppet.physics', 'puppet.picture', 'puppet.pose', 'puppet.psd', 'puppet.rig',
           'puppet.skeleton', 'puppet.speech_motion', 'puppet.spine_binary', 'puppet.spine_export',
           'puppet.spine_import', 'puppet.spine_pose', 'puppet.still', 'puppet.weights', 'recognition.asr',
           'recognition.incremental_asr', 'recognition.lama_inpaint', 'recognition.pipeline_runtime',
           'recognition.processing_recovery', 'rendering.ass_compiler', 'rendering.caption_scene',
           'studio.canvas_background_ui', 'studio.caption_clipboard', 'studio.caption_editor',
           'studio.cue_list_inline_edit', 'studio.media_clip_folder', 'studio.mission_strip_ui',
           'studio.nested_sequence_ui', 'studio.object_mask_ui', 'studio.onscreen_text_ui', 'studio.parenting_ui',
           'studio.published_caption_edit', 'studio.puppet_bake', 'studio.puppet_canvas',
           'studio.puppet_canvas_bones', 'studio.puppet_canvas_tools', 'studio.puppet_card',
           'studio.puppet_card_widgets', 'studio.puppet_commands', 'studio.puppet_decompose', 'studio.puppet_entry',
           'studio.puppet_export', 'studio.puppet_import', 'studio.puppet_make', 'studio.puppet_rig_card',
           'studio.puppet_session', 'studio.puppet_speech', 'studio.series_folder_flow', 'studio.shape_card',
           'studio.studio_advanced_flow', 'studio.studio_analysis_request', 'studio.studio_cue_controller',
           'studio.studio_find_replace', 'studio.studio_finish_flow', 'studio.studio_hub',
           'studio.studio_lyrics_alignment', 'studio.studio_media_flow', 'studio.studio_media_pool_ui',
           'studio.studio_project_flow', 'studio.studio_qc_worker', 'studio.studio_readiness',
           'studio.studio_rough_cut_marks', 'studio.studio_script_match', 'studio.studio_sentence_refine_ui',
           'studio.studio_timeline', 'studio.studio_timing_preview', 'studio.studio_toolbar_layout',
           'studio.studio_translation_dialog', 'studio.studio_ui', 'studio.studio_video_flow',
           'studio.studio_video_track', 'studio.studio_workspace', 'studio.subtitle_navigation',
           'studio.timeline_add_track', 'studio.timeline_caption_index', 'studio.timeline_feedback',
           'studio.timeline_geometry', 'studio.timeline_hit_testing', 'studio.timeline_lane_target',
           'studio.timeline_media_lanes', 'studio.timeline_new_layer', 'studio.timeline_overview',
           'studio.timeline_paint', 'studio.timeline_pointer_motion', 'studio.timeline_pointer_press',
           'studio.timeline_puppet_rows', 'studio.timeline_scrub', 'studio.timeline_static_damage',
           'studio.timeline_static_pan', 'studio.timeline_static_ripple', 'studio.timeline_viewport',
           'studio.translation_sentence_refine', 'studio.video_property_keys', 'subtitle_rules.current_issues',
           'subtitle_rules.display_timing', 'subtitle_rules.karaoke_timing', 'subtitle_rules.punctuation_style',
           'subtitle_rules.qc_process', 'subtitle_rules.studio_qc', 'subtitle_rules.subtitle_translation',
           'subtitle_rules.timing', 'system.qt_threads', 'timeline.caption_revision', 'timeline.freeze_frame',
           'timeline.managed_caption_fields', 'timeline.nested_sequences', 'timeline.object_masks',
           'timeline.picture_padding', 'timeline.studio_edit_commands', 'timeline.studio_track_delete')
COUNT = 400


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

    def save_result():
        (output / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str), 'utf-8')

    def check(name, ok, detail=None):
        result['checks'].append(dict(name=name, passed=bool(ok), detail=detail))
        save_result()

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

    def imports():
        failed = {}
        for name in CHANGED:
            try:
                importlib.import_module('twobyteasr.' + name)
            except Exception as error:  # noqa: BLE001
                failed[name] = f'{type(error).__name__}: {error}'[:300]
        check(f'imports: 上一版日常之后改动 / 新增的 {len(CHANGED)} 个模块都能导入', not failed, failed or None)

    def studio():
        from PySide6.QtWidgets import QPushButton
        from ..design.soft_message import SoftMessage
        from ..i18n import tr
        from ..projects import studio_project as sp
        from ..projects.persistence_queue import queue_for
        from ..studio.nested_sequence_ui import nest_selection
        from ..timeline.nested_sequences import record_of
        path = Path(os.environ['TWOBYTEASR_STARTUP_PROJECT'])
        built = lambda: window.built_page('studio')  # noqa: E731

        def ready():
            page = built()
            return (page is not None and page.project is not None and page.isVisible()
                    and not window._studio_loading_session.active and page._readiness.ready)
        window.showMaximized()
        window.open_studio_project(str(path))
        opened = wait(120000, ready)
        check('工程在工作台里打开', opened)
        if not opened:
            return
        page = built()
        opened_studio.append(page)
        page.volume_slider.setValue(0)
        page._set_cue_list_view('reading', remember=False)
        settle(2500)

        def shot(name, widget=None):
            widget = widget or window
            widget.grab().save(str(output / f'{name}.png'))
            result['shots'].append(f'{name}.png')

        def text(project, number=0):
            return project.cues[number].text

        def disk(number=0):
            return text(sp.load_project(path), number)

        def store():
            queue = queue_for(page)
            before = queue.jobs_started
            page.studio_save_button.click()
            return wait(30000, lambda: queue.jobs_started > before and not queue.busy) and (settle(200) or True)

        # ---- S: a draft in the list, saved without Enter
        original = text(page.project)
        index = page.cue_model.index(page.cue_model.row_for_cue_id('c0'), 3)
        page.cue_table.scrollTo(index)
        settle(150)
        page.cue_table.doubleClicked.emit(index)
        if not wait(5000, lambda: page._list_inline_editor is not None and page._list_inline_editor.is_open):
            from PySide6.QtCore import Qt
            from PySide6.QtTest import QTest
            spot = page.cue_table.visualRect(index).center()
            QTest.mouseClick(page.cue_table.viewport(), Qt.MouseButton.LeftButton, pos=spot)
            QTest.mouseDClick(page.cue_table.viewport(), Qt.MouseButton.LeftButton, pos=spot)
            wait(5000, lambda: page._list_inline_editor.is_open)
        field = page._list_inline_editor.fields['original']
        field.selectAll()
        field.insertPlainText('列表里直接改的字')
        saved = store()
        check('S: 列表里改字不按回车直接保存，文件里就是新字', saved and text(page.project) == disk() == '列表里直接改的字'
              and page.undo_stack.isClean(), dict(shown=text(page.project), disk=disk(), state=page.save_state.text()))
        page.studio_undo_button.click()
        settle(500)
        undone = text(page.project)
        page.studio_redo_button.click()
        settle(500)
        check('S: 撤销回到原文，重做回到新字', undone == original and text(page.project) == '列表里直接改的字',
              dict(undone=undone, redone=text(page.project)))
        shot('s-saved')

        # ---- N: a nested sequence
        info = nest_selection(page, {'overlay'})
        sid = info['sequence_id'] if info else ''
        check('N: 上层片段收成嵌套序列', bool(sid), page.save_state.text())

        def place(project):
            return next(c for row in record_of(project, sid)['video_tracks'] for c in row['clips']
                        if c['id'] == 'overlay')['transform']['position_x']
        page.timeline.nested_sequence_requested.emit(info['track_id'], info['clip_id'])
        nested = page._nested_editors[sid]
        wait(60000, lambda: nested.ready)
        inner = nested.page
        count = len(inner.project.cues)
        inner._add_subtitle_at_playhead()
        settle(300)
        check('N: 嵌套窗口里不能新增字幕（以前会在关窗后消失）', len(inner.project.cues) == count
              and not inner.add_subtitle_button.isEnabled(), inner.save_state.text())
        track = next(t.id for t in inner.project.video_tracks if any(c.id == 'overlay' for c in t.clips))
        inner._video_transform_committed(track, 'overlay', dict(position_x=.75))
        settle(300)
        shot('n-nested', nested)
        nested.done.click()
        closed = wait(60000, lambda: sid not in page._nested_editors)
        wait(60000, lambda: Path((record_of(page.project, sid).get('render') or {}).get('path') or 'none').is_file())
        stored = store()
        check('N: 嵌套里的改动写回并存进文件', closed and stored and place(page.project) == place(sp.load_project(path)) == .75,
              dict(closed=closed, shown=place(page.project)))

        # ---- R: leave for the library, open again
        page.studio_back_button.click()
        left = wait(30000, lambda: page.project is None)
        settle(800)
        window.open_studio_project(str(path))
        again = wait(120000, ready)
        page = built()
        opened_studio.append(page)
        settle(1500)
        backup = sp.project_backup_path(path)
        check('R: 返回工程库再打开，内容和保存时一样', left and again and text(page.project) == '列表里直接改的字'
              and place(page.project) == .75 and len(page.project.cues) == COUNT, dict(left=left, again=again))
        check('R: 上一版备份在，也能读', backup.is_file() and len(sp.load_project(backup).cues) == COUNT, str(backup))
        check('R: 工程文件夹里没有留下临时文件', not list(path.parent.glob('.2byte-*')), [p.name for p in path.parent.iterdir()])

        # ---- C: another writer
        page.cue_controller.set_text('c0', '本窗口的修改')
        other = sp.load_project(path)
        other.cues[0].text = '外面写进来的版本'
        sp.save_project(other, path)
        page.studio_save_button.click()
        conflict = wait(30000, lambda: bool(page._save_conflict) and not queue_for(page).busy)
        check('C: 文件被别处改过时不覆盖，本窗口的修改还在', conflict and disk() == '外面写进来的版本'
              and text(page.project) == '本窗口的修改', page.save_state.text())

        def answer(confirm):
            seen = []

            def press():
                box = next((w for w in app.topLevelWidgets() if isinstance(w, SoftMessage) and w.isVisible() and w not in seen), None)
                if box is None:
                    return
                seen.append(box)
                if box.objectName() == 'studioSaveConflict':
                    shot(f'c-choices-{int(confirm)}', box)
                    next(b for b in box.findChildren(QPushButton) if b.text() == tr('重新加载磁盘版本')).click()
                else:
                    shot(f'c-confirm-{int(confirm)}', box)
                    (box.accept_button if confirm else box.reject_button).click()
            poll = QTimer(page)
            poll.timeout.connect(press)
            poll.start(300)

            def give_up():
                for w in app.topLevelWidgets():
                    if isinstance(w, SoftMessage) and w.isVisible():
                        w.reject()
            guard = QTimer(page)
            guard.setSingleShot(True)
            guard.timeout.connect(give_up)
            guard.start(15000)
            page.studio_save_button.click()
            poll.stop()
            guard.stop()
            return len(seen)
        asked = answer(False)
        settle(500)
        check('C: 选重新加载后在确认框取消，什么都没丢', asked == 2 and text(page.project) == '本窗口的修改'
              and page.undo_stack.canUndo(), asked)
        generation = page.session.generation
        asked = answer(True)
        wait(60000, lambda: page.session.generation > generation and ready())
        settle(1500)
        check('C: 确认后读到磁盘上的版本，撤销清空', asked == 2 and text(page.project) == '外面写进来的版本'
              and not page.undo_stack.canUndo() and not page._save_conflict, dict(asked=asked, shown=text(page.project)))
        page.cue_controller.set_text('c0', '重新加载后再改')
        check('C: 之后照常保存，不再误报冲突', store() and disk() == '重新加载后再改' and not page._save_conflict, page.save_state.text())

        # ---- Q: quick edits
        def timed(action):
            began = time.perf_counter()
            action()
            for _ in range(3):
                app.processEvents()
            spent = (time.perf_counter() - began) * 1000
            settle(60)
            return spent
        first = page.undo_stack.index()
        before = [c.text for c in page.project.cues]
        select = sorted(timed(lambda n=n: page.select_cue(f'c{n}')) for n in range(20, 40))
        commit = sorted(timed(lambda n=n: page.cue_controller.set_text(f'c{n}', f'连续修改 {n}')) for n in range(40, 52))
        result['metrics'].update(select_ms=[round(v, 1) for v in select], commit_ms=[round(v, 1) for v in commit])
        changed = [text(page.project, n) for n in range(40, 52)] == [f'连续修改 {n}' for n in range(40, 52)]
        while page.undo_stack.index() > first:
            page.undo_stack.undo()
            app.processEvents()
        settle(800)
        check('Q: 连续选句和改 12 句，逐条撤销后和改之前一样', changed and [c.text for c in page.project.cues] == before,
              dict(select_median=round(select[10], 1), commit_median=round(commit[6], 1)))
        shot('q-end')

    def run_all():
        try:
            window.showNormal()
            window.resize(1500, 980)
            settle(2000)
            for step in (imports, studio):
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
