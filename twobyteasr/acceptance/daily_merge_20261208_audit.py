"""Real-window check of the daily that merges the work finished on 2026-12-08.

Runs only for ``TWOBYTEASR_ACCEPTANCE_SCENARIO=daily-merge-20261208`` (isolated data, offline,
from ``scripts/verify_daily_merge_20261208_headed.py``; source or frozen). The project has 5,000
bilingual captions. One pass over what the merged branches brought: Find and Replace on the quick
path, split / edit / ripple with undo, the translation tone window, the picture text window, the
object mask tool, a freeze frame, save and read back, playback, and the files the Cohere and
RapidOCR downloads start from.
"""
from __future__ import annotations

import json
import os
import sys
import time
import traceback
from pathlib import Path


def start(window, output: Path):
    from PySide6.QtCore import QPointF, QTimer, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance()
    output.mkdir(parents=True, exist_ok=True)
    result = dict(checks=[], metrics={}, errors=[], passed=False, pid=os.getpid(),
                  frozen=bool(getattr(sys, 'frozen', False)), executable=sys.executable)
    project_path = Path(os.environ['TWOBYTEASR_STARTUP_PROJECT'])
    beat = dict(last=time.perf_counter(), worst=0.)

    def tick():
        now = time.perf_counter()
        beat['worst'] = max(beat['worst'], now - beat['last'])
        beat['last'] = now

    heart = QTimer(window)
    heart.setTimerType(Qt.TimerType.PreciseTimer)
    heart.timeout.connect(tick)
    heart.start(4)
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

    def timed(name, action, after=900, until=None):
        settle(200)
        beat.update(last=time.perf_counter(), worst=0.)
        began = time.perf_counter()
        action()
        call = (time.perf_counter() - began) * 1000
        done = settle(after, until=until)
        total = (time.perf_counter() - began) * 1000
        tick()
        result['metrics'][name] = dict(call_ms=round(call, 1), stall_ms=round(beat['worst'] * 1000, 1),
                                       total_ms=round(total, 1) if until else None)
        return done

    def content(project):
        from ..projects.document_read import read_cues
        from ..subtitle_rules.subtitle_translation import translation_view
        return ([(c.id, c.start_ms, c.end_ms, c.text) for c in read_cues(project)],
                json.loads(json.dumps(translation_view(project, include_status=False), default=str)))

    def quick(page):
        owner = vars(page.project).get('_formal_owner')
        return owner is not None and not owner.legacy

    def shot(widget, name):
        widget.grab().save(str(output / name))

    def files(page):
        from ..recognition import cohere_backend, visual_ocr_runtime
        worker = Path(cohere_backend.worker_path())
        check('Cohere: its worker is in the program folder', worker.is_file(), str(worker))
        check('picture text: RapidOCR can be downloaded by this build', visual_ocr_runtime.status() in {'missing', 'ready'},
              visual_ocr_runtime.status())

    def edits(page):
        from ..projects.document_read import read_cue_by_id
        from ..timeline.studio_clip_edit import ripple_ranges_command
        before, stack = content(page.project), page.undo_stack
        index = stack.index()
        cue = read_cue_by_id(page.project, 'c100')
        timed('split a caption', lambda: page._split_at(cue.id, (cue.start_ms + cue.end_ms) // 2))
        check('split: one step', stack.index() == index + 1 and len(content(page.project)[0]) == len(before[0]) + 1)
        timed('undo the split', stack.undo)
        check('split undone: content is back', content(page.project) == before)
        timed('edit a caption', lambda: page.timeline.text_edit_committed.emit('c120', False, '合并日常改过的一条'))
        timed('undo the edit', stack.undo)
        check('edit undone: content is back', content(page.project) == before)
        timed('ripple delete', lambda: stack.push(ripple_ranges_command(page.project, [(200_000, 202_100)])))
        moved = content(page.project)
        check('ripple: the last caption moved 2100 ms earlier', before[0][-1][1] - moved[0][-1][1] == 2100)
        timed('undo the ripple', stack.undo)
        check('ripple undone: content is back', content(page.project) == before)
        timed('redo the ripple', stack.redo)
        check('ripple redone: same content', content(page.project) == moved)
        check('edits stay on the quick path', quick(page))

    def find(page):
        stack = page.undo_stack
        shown = timed('open Find and Replace', page._open_find_replace, after=20000,
                      until=lambda: getattr(page, '_find_dialog', None) is not None and page._find_dialog.isVisible())
        check('find: the window opens', shown)
        check('find: the project stays on the quick path', quick(page))
        dialog = page._find_dialog
        done = lambda: not dialog._search_timer.isActive() and not dialog._search_pending  # noqa: E731
        settle(5000, until=done)
        translated = dialog.text_targets.segment_group.button(1)        # 译文: enabled once its tracks are read
        check('find: the translation can be searched', settle(8000, until=translated.isEnabled))
        translated.click()
        settle(300)
        settle(8000, until=done)
        before = content(page.project)
        timed('find: type', lambda: dialog.find_edit.setText('number 49'), after=30000, until=done)
        hits = len(dialog._preview_hits)
        check('find: every match is listed', hits == 111, hits)
        shot(dialog, 'find.png')
        dialog.replace_edit.setText('number NN')
        dialog._do_preview()
        settle(30000, until=done)
        index = stack.index()
        timed('replace all', dialog._do_replace_all, after=30000, until=lambda: stack.index() > index and done())
        after = content(page.project)
        changed = [k for k, v in after[1].items() if before[1].get(k) != v]
        check('replace all: one step, only the matches', stack.index() == index + 1 and len(changed) == 111
              and after[0] == before[0], len(changed))
        timed('undo replace all', stack.undo, after=2500)
        check('replace all undone: content is back', content(page.project) == before)
        dialog.reject()
        settle(400)

    def tone(page):
        from ..studio.translation_style_dialog import TranslationStyleDialog
        page._open_translation_dialog()
        check('translation: the window opens', settle(8000, until=lambda: getattr(page, '_translation_dialog', None) is not None
                                                      and page._translation_dialog.isVisible()))
        dialog = page._translation_dialog
        settle(500)
        shot(dialog, 'translation.png')
        seen = []

        def look():
            styles = next((w for w in app.topLevelWidgets() if isinstance(w, TranslationStyleDialog) and w.isVisible()), None)
            if styles is not None:
                settle(500)
                shot(styles, 'translation-tone.png')
                seen.append(True)
                styles.reject()

        QTimer.singleShot(1200, look)
        dialog._open_styles()
        check('translation: the tone window opens', bool(seen))
        dialog.close()
        settle(400)

    def picture_text(page):
        from ..studio.visual_context_ui import open_visual_panel
        panel = open_visual_panel(page)
        check('picture text: the window opens', settle(8000, until=panel.isVisible))
        settle(700)
        shot(panel, 'picture-text.png')
        panel.close()
        settle(400)

    def masks(page):
        from ..studio.tool_panel_pages import show_mask_section
        page._seek(20.0)
        settle(1500)
        track = next(t for t in page.project.video_tracks if t.clips)
        page._video_clip_selected(track.id, track.clips[0].id)
        settle(500)
        control = page.video.object_masks
        page.video.set_paused(True)
        page.timeline.setFocus()
        settle(200)
        QTest.keyClick(page.timeline, Qt.Key.Key_P)
        opened = settle(10000, until=lambda: control.opened and control.frame is not None and control.canvas.isVisible())
        check('mask: P opens the tool over the picture', opened)
        if not opened:
            return
        control.set_tool('rect')
        local, matrix = control.mapping()

        def at(fx, fy):
            return matrix.map(QPointF(local.left() + fx * local.width(), local.top() + fy * local.height())).toPoint()
        QTest.mousePress(control.canvas, Qt.MouseButton.LeftButton, pos=at(.3, .3))
        QTest.mouseMove(control.canvas, at(.6, .65))
        QTest.mouseRelease(control.canvas, Qt.MouseButton.LeftButton, pos=at(.6, .65))
        check('mask: a rectangle drag makes a mask', settle(6000, until=lambda: control.selected is not None))
        show_mask_section(page)
        settle(1200)
        shot(window, 'mask.png')
        QTest.keyClick(control.canvas, Qt.Key.Key_Escape)
        QTest.keyClick(control.canvas, Qt.Key.Key_Escape)
        check('mask: Esc twice leaves the tool', settle(3000, until=lambda: not control.opened))

    def freeze(page):
        stack = page.undo_stack
        index = stack.index()
        clips = sum(len(t.clips) for t in page.project.video_tracks)
        made = page._freeze_frame_at_playhead()
        settle(2000)
        check('freeze frame: one step, one clip more', made and stack.index() == index + 1
              and sum(len(t.clips) for t in page.project.video_tracks) == clips + 1, str(page.save_state.text()))
        shot(window, 'freeze-frame.png')
        stack.undo()
        settle(1000)
        check('freeze frame undone', sum(len(t.clips) for t in page.project.video_tracks) == clips)

    def saving(page):
        from ..projects.studio_project import load_project
        finished, shown = [], content(page.project)
        timed('save', lambda: page.save(on_finished=lambda *a: finished.append(a)), after=60000, until=lambda: bool(finished))
        check('save finishes without an error', bool(finished) and finished[0][1] is None, str(finished)[:300])
        stored = content(load_project(page.project_path))
        check('the saved file has what is on screen', stored == shown)

    def playing(page):
        page.volume_slider.setValue(0)
        page._seek(300.0)
        settle(1500)
        page._toggle_playback()
        check('playback starts', settle(10000, until=lambda: not page.video._paused))
        settle(1500)
        marks = []
        for _ in range(20):
            settle(100)
            marks.append(page.timeline.playhead_ms)
        check('the playhead only goes forward', marks == sorted(marks) and marks[-1] > marks[0] + 1000, marks)
        page._split_video_at_playhead()
        settle(700)
        first = page.timeline.playhead_ms
        settle(1200)
        check('a cut while playing: playback goes on', not page.video._paused and page.timeline.playhead_ms > first,
              (first, page.timeline.playhead_ms))
        page._toggle_playback()
        settle(600)
        page.undo_stack.undo()
        settle(600)

    def run_all():
        page = None
        try:
            window.showMaximized()
            window.raise_()
            window.activateWindow()
            settle(1500)
            shot(window, 'home.png')
            studio = lambda: window.built_page('studio')  # noqa: E731
            window.open_studio_project(str(project_path))
            opened = settle(120000, until=lambda: studio() is not None and studio().project is not None
                            and studio().isVisible() and not window._studio_loading_session.active)
            check('the project opens in the editor', opened)
            if opened:
                page = studio()
                settle(5000)
                for step in (files, edits, tone, picture_text, masks, freeze, saving, playing, find):
                    try:
                        step(page)
                    except Exception:  # noqa: BLE001
                        result['errors'].append(f'{step.__name__}: ' + traceback.format_exc())
                    save()
                shot(window, 'studio.png')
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
