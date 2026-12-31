"""Real-window check: any subject goes from the AI panel to the video as its author drew it (2026-12-31).

Runs only for ``TWOBYTEASR_ACCEPTANCE_SCENARIO=caption-subjects`` (isolated data;
``scripts/verify_caption_subjects_headed.py``). The text AI is a stand-in on this computer that gives the answers
written by hand in ``tests/caption_subjects.py``: no provider is called, and nothing here says how good a real
model's design is. For each subject the request is typed, 「生成字幕设计」 pressed, the first candidate adopted, and
the caption looked at while it comes in, stays and leaves. Then the project is saved, opened again and played, and
captions with designs made before that date are looked at too.
"""
from __future__ import annotations

import json
import os
import sys
import time
import traceback
from pathlib import Path

COLOURS = ('light', 'metal', 'deep', 'energy', 'accent')


def start(window, output: Path):
    from PySide6.QtCore import QTimer, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QDialog
    app = QApplication.instance()
    config = json.loads((output / 'subjects.json').read_text('utf-8'))
    result = dict(checks=[], subjects={}, errors=[], dialogs=[], passed=False, executable=sys.executable)
    page = None

    def save_result():
        (output / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str), 'utf-8')

    def check(name, ok, detail=None):
        result['checks'].append(dict(name=name, passed=bool(ok), detail=detail))
        save_result()
        return bool(ok)

    def settle(ms=300):
        end = time.monotonic() + ms / 1000
        while time.monotonic() < end:
            app.processEvents()
            time.sleep(.008)

    def wait_for(predicate, seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            app.processEvents()
            if predicate():
                return True
            time.sleep(.02)
        return False

    def boxes():
        """Write down every question the app asks and answer it with its first button."""
        for box in app.topLevelWidgets():
            if isinstance(box, QDialog) and box.isVisible() and box.isModal() and type(box).__name__ != 'ThemeConceptDialog':
                from PySide6.QtWidgets import QLabel
                words = [w.text() for w in box.findChildren(QLabel) if w.isVisible() and w.text()]
                result['dialogs'].append(dict(kind=type(box).__name__, title=box.windowTitle(), text=words[:10]))
                box.accept()

    watchdog = QTimer(window)
    watchdog.timeout.connect(boxes)
    watchdog.start(200)

    def cue(ident):
        return next(c for c in page.project.cues if c.id == ident)

    def theme_of(ident):
        return page.project.style_recipes.get(cue(ident).style_id, {}).get('webTheme', {})

    def picture(name):
        """The composed picture of the player, captions included."""
        path = output / f'{name}.png'
        page.video.controller.screenshot_to_file(path, mode='window')
        wait_for(lambda: path.is_file() and path.stat().st_size > 0, 5)
        return path.name

    def drawn(ident):
        """The scene of the moment the playhead stands at holds this caption, drawn and not a stand-in."""
        scene = getattr(page, '_caption_scene', None)
        trace = scene.trace() if scene is not None else {}
        return bool(trace.get('visible')) and ident in trace['rendered_cue_ids']

    def look(ident, name, moments):
        """Stop at each moment of the caption, in ms after it begins, until its own picture is on the video."""
        shown, one = {}, cue(ident)
        page.select_cue(ident)
        for label, ms in moments.items():
            page.video.set_paused(True)
            page._seek((one.start_ms + ms) / 1000)
            settle(250)                                        # the request for this moment is on its way
            there = wait_for(lambda: drawn(ident), 25)
            settle(180)
            shown[label] = dict(ms=ms, own_picture=there, file=picture(f'{name}-{label}'))
            if not there:
                shown[label]['state'] = dict(scene=getattr(page, '_caption_scene', None) and page._caption_scene.trace(),
                                             begins=one.start_ms, playhead=page.timeline.playhead_ms)
        return shown

    def moments(ident):
        length = cue(ident).end_ms - cue(ident).start_ms
        return dict(entering=round(min(length * .16, 420)), reading=round(length * .55), leaving=round(length - min(length * .09, 200)))

    def design(ident, case):
        page.select_cue(ident)
        page.context_drawer.setCurrentIndex(0)
        page._show_context_panel()
        settle(250)
        page.ai_design_detail.setCurrentIndex(page.ai_design_detail.findData('precision'))
        page.ai_candidate_mode.setCurrentIndex(page.ai_candidate_mode.findData('single'))
        page.ai_look_up_subject.setChecked(False)
        page.ai_prompt.setPlainText(case['subject'])
        page._scroll_ai_panel_into_view(page.ai_generate)
        settle(200)
        drafts, begun = page._theme_drafts(), time.monotonic()
        before = drafts.operation
        if not check(f'{ident}: 「生成字幕设计」 can be pressed', page.ai_generate.isEnabled()):
            return False
        QTest.mouseClick(page.ai_generate, Qt.MouseButton.LeftButton)
        ended = wait_for(lambda: drafts.operation != before and drafts.phase in {'VISUAL_REVIEW', 'CHOOSING', 'FAILED', 'CANCELLED'}
                         and not drafts.generation_running, 150)
        note = result['subjects'].setdefault(ident, dict(subject=case['subject'], text=case['text']))
        note.update(phase=drafts.phase, seconds=round(time.monotonic() - begun, 1), error=drafts.error)
        concepts = drafts.design.get('concepts', []) if drafts.design else []
        if not check(f'{ident}: a finished candidate comes back', ended and drafts.phase not in {'FAILED', 'CANCELLED'} and concepts
                     and concepts[0].get('technical_status') != 'failed', drafts.error or drafts.phase):
            return False
        dialog = getattr(drafts, '_concept_dialog', None)
        wait_for(lambda: dialog is not None and dialog.isVisible() and dialog.primary.isEnabled(), 20)
        settle(1500)
        dialog.grab().save(str(output / f'{ident}-candidate.png'))
        QTest.mouseClick(dialog.primary, Qt.MouseButton.LeftButton)
        check(f'{ident}: adopting puts it on the caption', wait_for(lambda: drafts.phase == 'APPLIED' and theme_of(ident), 60), drafts.error or drafts.phase)
        page_text = json.dumps(theme_of(ident), ensure_ascii=False).upper()
        missing = [k for k in COLOURS if case['style'][k].upper() not in page_text]
        check(f'{ident}: the author\'s five colours are in the caption', not missing, missing)
        return bool(theme_of(ident))

    def played():
        """The pictures of the 0.8 s caption that really reached the player, by either way of drawing it."""
        one, scene, seen = cue('fast'), page._caption_scene, []
        live, applied = page._publish_web_live_frame, scene._motion_applied
        page._publish_web_live_frame = lambda data, cue_ms, *rest: (seen.append(('live', cue_ms)), live(data, cue_ms, *rest))[1]
        scene._motion_applied = lambda moving, frame, *rest: (seen.append(('process', frame.ms - one.start_ms)), applied(moving, frame, *rest))[1]
        try:
            for _ in range(2):                                     # the first pass prepares, the second is what a person sees
                seen.clear()
                before = len(scene.metrics)
                page._seek(max(0, one.start_ms - 400) / 1000)
                settle(1200)
                page.video.set_paused(False)
                settle(1600)
                page.video.set_paused(True)
                settle(300)
        finally:
            page._publish_web_live_frame, scene._motion_applied = live, applied
        seen += [('scene', r['sample_ms'] - one.start_ms) for r in scene.metrics[before:] if r.get('request_kind') != 'process' and r.get('posted')]
        times = sorted({round(at) for _way, at in seen if 0 <= at < one.end_ms - one.start_ms})
        result['played'] = dict(times=times, ways=sorted({way for way, _ in seen}), rate=round(page.video.fps or 0, 2) if hasattr(page.video, 'fps') else None)
        # It comes in, stands and leaves; how many pictures lie between depends on what else the machine does.
        check('the 0.8 s caption moves while it plays', sum(t < 240 for t in times) >= 3 and sum(t > 640 for t in times) >= 2, result['played'])

    def run():
        nonlocal page
        try:
            check('the studio is built', wait_for(lambda: window.built_page('studio') is not None, 60))
            page = window.built_page('studio')
            check('the studio is ready', wait_for(lambda: page.project is not None and page.video.controller is not None
                                                  and page.video.controller.running and page._readiness.ready, 60))
            page.volume_slider.setValue(0)
            page._set_review_mode(False)
            for ident, name in config['older'].items():
                result['subjects'][ident] = dict(older=name, shown=look(ident, ident, dict(reading=moments(ident)['reading'])))
                check(f'{ident}: an older design is shown', result['subjects'][ident]['shown']['reading']['own_picture'],
                      result['subjects'][ident]['shown'])
            for ident, case in config['subjects'].items():
                if design(ident, case):
                    shown = look(ident, ident, moments(ident))
                    result['subjects'][ident]['shown'] = shown
                    check(f'{ident}: its own picture at every moment', all(s['own_picture'] for s in shown.values()), shown)
            window.grab().save(str(output / 'workbench.png'))
            kept = {c.id: json.dumps(theme_of(c.id), sort_keys=True) for c in page.project.cues}
            QTest.mouseClick(page.save_button, Qt.MouseButton.LeftButton)
            check('the project is saved', wait_for(lambda: page.undo_stack.isClean(), 25))
            from ..projects.studio_project import load_project
            saved = load_project(page.project_path)
            again = {c.id: json.dumps(saved.style_recipes.get(c.style_id, {}).get('webTheme', {}), sort_keys=True) for c in saved.cues}
            check('the file holds the same designs', again == kept, [k for k in kept if again.get(k) != kept[k]])
            if 'fast' in config['subjects']:                       # 0.8 s: played, not stopped
                played()
            result['passed'] = not result['errors'] and all(c['passed'] for c in result['checks'])
        except Exception:
            result['errors'].append(traceback.format_exc())
        finally:
            watchdog.stop()
            result['completed'] = True
            save_result()
            if page is not None:
                if page.video.controller:
                    page.video.set_paused(True)
                page.undo_stack.setClean()
            app.aboutToQuit.connect(lambda: (result.update(gui_shutdown=True), save_result()))
            QTimer.singleShot(200, window.close)

    QTimer.singleShot(600, run)
