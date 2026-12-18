"""Real-window check: a clip moves to the track above or below, and Alt+click deletes only its picture or its sound.

Runs only for ``TWOBYTEASR_ACCEPTANCE_SCENARIO=timeline-alone-20261218`` (isolated data, offline, from
``scripts/verify_timeline_alone_20261218_headed.py``; source or frozen). Mouse and key events go to the workbench's own
timeline as Qt events; the user's pointer and keyboard are never used. 2026-12-18 user reports: a clip on V2 (with its
sound on A2) could not be moved to V3 or V1; Alt+click should take only the picture, and Delete should then keep the sound.
"""
from __future__ import annotations

import json
import os
import sys
import time
import traceback
from pathlib import Path


def start(window, output: Path):
    from PySide6.QtCore import QEventLoop, QPoint, Qt, QTimer
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance()
    output.mkdir(parents=True, exist_ok=True)
    result = dict(checks=[], errors=[], states={}, passed=False, pid=os.getpid(),
                  frozen=bool(getattr(sys, 'frozen', False)), executable=sys.executable)

    def save_result():
        (output / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str), 'utf-8')

    def check(name, ok, detail=None):
        result['checks'].append(dict(name=name, passed=bool(ok), detail=detail))
        save_result()
        return bool(ok)

    def wait(ms, until=lambda: False):
        if until():
            return True
        loop, timer, end = QEventLoop(), QTimer(), time.monotonic() + ms / 1000
        timer.setInterval(5)
        timer.timeout.connect(lambda: (until() or time.monotonic() > end) and loop.quit())
        timer.start()
        loop.exec()
        timer.stop()
        return bool(until())

    def studio(path):
        page = lambda: window.built_page('studio')

        def ready():
            session = getattr(window, '_studio_loading_session', None)
            readiness = page().__dict__.get('_readiness') if page() is not None else None
            return (page() is not None and page().project is not None and page().isVisible()
                    and not (session is not None and getattr(session, 'active', False)) and getattr(readiness, 'ready', True))

        window.open_studio_project(path)
        if not check('工程在工作台里打开', wait(120000, ready)):
            return None
        wait(2000)
        page().volume_slider.setValue(0)
        return page()

    def state(page):
        project = page.project
        video = {c.id: t.id for t in project.video_tracks for c in t.clips}
        audio = {c.id: (t.id, c.linked_video_clip_id or '', c.timeline_in_ms) for t in project.audio_tracks for c in t.clips}
        return video, audio

    def shot(page, name):
        window.grab().save(str(output / f'{name}.png'))
        page.timeline.grab().save(str(output / f'{name}-timeline.png'))

    def place(page, track, ms):
        timeline = page.timeline
        if track.startswith('V'):
            rect = timeline._video_track_rect(track)
        else:
            rect = timeline._audio_track_rects()[track]
        return QPoint(round(timeline._time_to_x(ms)), round(rect.center().y()))

    def drag(page, start, end):
        timeline = page.timeline
        QTest.mousePress(timeline, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, start)
        for step in range(1, 9):
            QTest.mouseMove(timeline, QPoint(start.x(), start.y() + (end.y() - start.y()) * step // 8), 15)
            wait(15)
        QTest.mouseRelease(timeline, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, end)
        wait(600)

    def delete(page):
        """The Delete key on the timeline, as a person presses it; the menu action if no shortcut answered."""
        before = state(page)
        page.timeline.setFocus()
        QTest.keyClick(page.timeline, Qt.Key.Key_Delete)
        wait(600)
        if state(page) != before:
            return 'Delete 键'
        page._delete_current()
        wait(600)
        return '删除命令（Delete 键没有送到）'

    def run(page):
        timeline = page.timeline
        project = page.project
        clip = min((c for t in project.video_tracks if t.id == 'V2' for c in t.clips), key=lambda c: c.timeline_in_ms)
        sound = next(c for t in project.audio_tracks for c in t.clips if c.linked_video_clip_id == clip.id)
        sound_track = next(t.id for t in project.audio_tracks if sound in t.clips)
        middle = (clip.timeline_in_ms + clip.timeline_out_ms) // 2
        window_ms = (max(0, clip.timeline_in_ms - 4000), 14000)

        def view():
            moved = (timeline.visible_start_ms, timeline.visible_duration_ms) != window_ms
            result.setdefault('view_moved_after', []).append(moved)
            timeline.set_visible_window(*window_ms)
            wait(300)

        timeline.set_playhead(middle)
        timeline.seek_requested.emit(middle / 1000)
        wait(800)
        timeline.set_visible_window(*window_ms)
        wait(500)
        result['states']['start'] = state(page)
        shot(page, '01-start')

        drag(page, place(page, 'V2', middle), place(page, 'V3', middle))
        view()
        video, audio = state(page)
        result['states']['after_up'] = (video, audio)
        shot(page, '02-moved-up-to-V3')
        check('V2 的片段拖到上面的 V3', video.get(clip.id) == 'V3', dict(track=video.get(clip.id)))
        check('拖动后它的声音仍跟着它', audio.get(sound.id, ('', ''))[1] == clip.id, dict(sound=audio.get(sound.id)))

        drag(page, place(page, 'V3', middle), place(page, 'V2', middle))
        view()
        video, _ = state(page)
        shot(page, '03-moved-down-to-V2')
        check('再拖回下面的 V2', video.get(clip.id) == 'V2', dict(track=video.get(clip.id)))

        QTest.mouseClick(timeline, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.AltModifier, place(page, 'V2', middle))
        wait(400)
        chosen = timeline.clip_selection()
        shot(page, '04-alt-click-picture')
        check('Alt+单击画面只选中画面', chosen.alone and chosen.video_ids == {clip.id} and not chosen.audio_ids,
              dict(video=sorted(chosen.video_ids), audio=sorted(chosen.audio_ids), alone=chosen.alone))
        how = delete(page)
        view()
        video, audio = state(page)
        kept = [key for key, row in audio.items() if row == (sound_track, '', sound.timeline_in_ms)]
        shot(page, '05-picture-deleted')
        check(f'按删除后画面没了、声音留在原处（{how}）', clip.id not in video and len(kept) == 1,
              dict(video=video, audio=audio))

        page.undo_stack.undo()
        wait(600)
        view()
        video, audio = state(page)
        shot(page, '06-undone')
        check('撤销后画面和声音都回来、仍然相连', video.get(clip.id) == 'V2' and audio.get(sound.id, ('', ''))[1] == clip.id,
              dict(video=video, audio=audio))

        QTest.mouseClick(timeline, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.AltModifier,
                         place(page, sound_track, middle))
        wait(400)
        chosen = timeline.clip_selection()
        check('Alt+单击声音只选中声音', chosen.alone and chosen.audio_ids == {sound.id} and not chosen.video_ids,
              dict(video=sorted(chosen.video_ids), audio=sorted(chosen.audio_ids)))
        how = delete(page)
        view()
        video, audio = state(page)
        picture = next((c for t in page.project.video_tracks for c in t.clips if c.id == clip.id), None)
        shot(page, '07-sound-deleted')
        check(f'按删除后声音没了、画面留下且不再出声（{how}）', picture is not None and picture.audio_enabled is False
              and sound.id not in audio, dict(video=video, audio=audio))
        page.undo_stack.undo()
        wait(600)
        view()
        QTest.mouseClick(timeline, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, place(page, 'V2', middle))
        wait(400)
        check('普通单击仍然同时选中画面和声音', not timeline.clip_selection().alone
              and sound.id in timeline.clip_selection().audio_ids,
              dict(audio=sorted(timeline.clip_selection().audio_ids)))

    def run_all():
        try:
            window.showNormal()
            window.resize(1500, 980)
            wait(1500)
            page = studio(os.environ['TWOBYTEASR_STARTUP_PROJECT'])
            if page is not None:
                run(page)
                page.undo_stack.setClean()
        except Exception:  # noqa: BLE001
            result['errors'].append(traceback.format_exc())
        result['passed'] = bool(result['checks']) and all(c['passed'] for c in result['checks']) and not result['errors']
        save_result()
        window.close()
        QTimer.singleShot(800, app.quit)

    app.aboutToQuit.connect(lambda: (result.__setitem__('gui_shutdown', True), save_result()))
    QTimer.singleShot(1000, run_all)
