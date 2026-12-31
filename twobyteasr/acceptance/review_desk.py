"""Opt-in walk through 「看片、圈着说」: the picture lent to the desk, a ring and its sentence, a lock and ways round it, the
picture before, home again, and a theme made from a light picture.

Called by ``rc_studio`` on its disposable copy (case ``review-desk``) of a project an AI has already edited. No AI is asked.
"""
from __future__ import annotations

import importlib
import json
import math
import time

from .studio_acceptance_audit import require

CHANGED = ('studio.review_desk_ui', 'studio.review_parts', 'studio.review_player', 'studio.ai_cut_ui', 'studio.ai_edit_list',
           'studio.object_mask_ui', 'studio.studio_redaction', 'studio.video_filmstrip', 'timeline.ai_review',
           'timeline.ai_review_commands', 'exports.frame_export', 'local_mcp.production_edits', 'local_mcp.production_edit_tools',
           'playback.studio_mpv', 'app.bunny_mcp', 'app.bunny_huazi', 'app.idle_prepare', 'media.smart_object_mask', 'studio.cut_stretches')
WORDS = '这里的字卡晚一点再出来'


def exercise(window, p, out, app, wait, pump, log, step, shot):
    from PIL import ImageStat
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtGui import QEnterEvent, QImage, QInputMethodEvent
    from PySide6.QtTest import QTest
    from ..projects.studio_project import load_project
    from ..studio.ai_cut_ui import open_ai_cut
    from ..studio.ai_edit_list import instead
    from ..timeline import ai_review as ar, edit_ledger as el
    from .p64_runtime_audit import _print_window

    def table():
        return ar.read(p.project)

    def locks(of):
        return {lock['edit'] for lock in of['locks']}

    def look(widget, name, picture):
        """The window as the desktop shows it, the player's picture included; ``picture`` must not be one flat colour in it."""
        image = _print_window(int(widget.winId()))
        image.save(out/(name+'.png'))
        corner, wide, high = picture.mapTo(widget, QPoint(0, 0)), picture.width(), picture.height()
        scale = widget.devicePixelRatioF()
        middle = image.crop([round(edge*scale) for edge in (corner.x()+wide*.35, corner.y()+high*.3, corner.x()+wide*.65, corner.y()+high*.7)])
        spread = max(ImageStat.Stat(middle).stddev)
        log('picture', name=name, spread=round(spread, 1))
        require(spread > 12, f'{name}: no picture')

    with step('imports'):
        for name in CHANGED:
            importlib.import_module('twobyteasr.'+name)
    began = time.perf_counter()
    dialog = open_ai_cut(p)
    require(dialog is not None, 'the window did not open')
    desk = dialog.desk
    with step('lent'):
        pump(.3)
        dialog.edits_tab.click()
        wait(lambda: desk.loan.lent)
        pump(.7)
        log('desk', ms=round((time.perf_counter()-began)*1000), edits=len(desk.rows), notes=len(desk.notes))
        require(len(desk.rows) > 3 and desk.canvas is not None)
    # an edit that can be left out of the picture, with some of it to play
    row = next(row for row in desk.rows if row['end_ms']-row['start_ms'] > 900 and not instead(row))
    middle = (row['start_ms']+row['end_ms'])//2
    with step('play'):
        desk._seek(row['start_ms'])
        pump(.4)
        first = desk._ms()
        QTest.mouseClick(desk.go, Qt.MouseButton.LeftButton)
        wait(lambda: desk._playing() and desk._ms() > first+700)
        require(desk.now_pile.cards, 'no card beside a playing edit')
        look(dialog, 'desk-playing', desk.stage)
    with step('ring-and-write'):
        canvas, film = desk.canvas, desk.canvas.picture_rect()
        points = [QPointF(film.left()+(.5+.12*math.cos(n/12*math.tau))*film.width(),
                          film.top()+(.45+.16*math.sin(n/12*math.tau))*film.height()).toPoint() for n in range(13)]
        QTest.mousePress(canvas, Qt.MouseButton.LeftButton, pos=points[0])
        for point in points[1:]:
            QTest.mouseMove(canvas, point)
            pump(.01)
        QTest.mouseRelease(canvas, Qt.MouseButton.LeftButton, pos=points[-1])
        wait(lambda: desk.box.isVisible())
        require(not desk._playing(), 'the film ran on under the box')
        def kept():
            return [note for note in table()['notes'] if note['text'] == WORDS]
        app.sendEvent(desk.box.edit, QInputMethodEvent(WORDS, []))              # still underlined, as pinyin is
        pump(.2)
        QTest.keyClick(desk.box.edit, Qt.Key.Key_Return)                        # chooses the words and stores nothing
        pump(.2)
        require(desk.box.isVisible() and desk.box.text() == WORDS and not kept(), desk.box.text())
        look(dialog, 'desk-ring', desk.stage)
        QTest.keyClick(desk.box.edit, Qt.Key.Key_Return)
        pump(.4)
        require(len(kept()) == 1 and kept()[0]['ring'] and kept()[0]['state'] == 'open', str(table()['notes']))
        look(dialog, 'desk-kept', desk.stage)
    desk._pause()
    with step('before'):
        desk._seek(middle)
        pump(.5)
        spot = QPointF(5, 5)
        at = time.perf_counter()
        app.sendEvent(desk.hold, QEnterEvent(spot, spot, spot))
        QTest.mousePress(desk.hold, Qt.MouseButton.LeftButton)
        wait(lambda: desk.before.image is not None or desk.before.why, 20)
        log('drawn', ms=round((time.perf_counter()-at)*1000), why=desk.before.why)
        pump(.2)
        look(dialog, 'desk-before', desk.stage)
        QTest.mouseRelease(desk.hold, Qt.MouseButton.LeftButton)
        require(desk.before.image is not None and not desk.held)
        QTest.mousePress(desk.hold, Qt.MouseButton.LeftButton)
        pump(.1)
        require(desk.held)
        QTest.mouseRelease(desk.hold, Qt.MouseButton.LeftButton, pos=QPoint(-90, -60))      # let go of somewhere else
        pump(.1)
        require(not desk.held, 'the old picture stayed')
    with step('lock-and-undo'):
        steps, locked = p.undo_stack.index(), locks(table())
        desk.lock(row['id'])
        pump()
        require(locks(table()) ^ locked == {row['id']})
        desk.setFocus()
        QTest.keyClick(desk, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
        pump()
        require(p.undo_stack.index() == steps and locks(table()) == locked)
        desk.lock(row['id'])
        pump()
    with step('hand-over-without-an-ai'):
        for _ in range(2):
            QTest.mouseClick(desk.hand, Qt.MouseButton.LeftButton)
        pump(.6)
        require(desk.hand.isEnabled() and all(note['state'] == 'open' for note in table()['notes']), str(table()['notes']))
    with step('ways-round-the-lock'):
        from ..app.bunny_mcp import _bridge, late, late_refused, late_waiting
        from ..local_mcp.mcp_bridge import BridgeError
        from ..timeline.studio_edit_sequence import timeline_duration_ms
        from ..timeline.studio_media_commands import media_graph_command
        bridge, steps, rows = _bridge(window), p.undo_stack.index(), el.capture(p.project).rows
        bridge._page()

        def ask(tool, **values):
            return bridge._production_call(tool, dict(project_id=p.project.project_id, revision=bridge.revision, **values))

        def turn(project):
            next(clip for clip in project.video_tracks[0].clips if clip.timeline_in_ms <= middle < clip.timeline_out_ms).transform.rotation = 180.
        try:
            ask('add_effect', effect='saturation', start_s=row['start_ms']/1000, end_s=row['end_ms']/1000, asked=True)
        except BridgeError as error:
            require(error.code == 'locked_by_user', error.code)
        else:
            raise AssertionError('the AI wrote over the lock')
        late(window, lambda: p.undo_stack.push(media_graph_command(p.project, 'x', turn)), 'x')     # as a button she presses
        pump(.1)
        wait(lambda: not late_waiting(window), 5)
        told = late_refused(window, [])
        log('locked', told=told)
        require(told and p.undo_stack.index() == steps and el.capture(p.project).rows == rows, 'her press got past the lock')
        free = next(at for at in range(0, round(timeline_duration_ms(p.project))-700, 500) if not any(
            other['start_ms']-900 < at < other['end_ms']+900 for other in ar.stretches(p.project)))
        written = ask('add_effect', effect='saturation', start_s=free/1000, end_s=free/1000+.5)
        require(written.get('undoable') and p.undo_stack.index() > steps, str(written))             # elsewhere it may
        while p.undo_stack.index() > steps:
            p.undo_stack.undo()
        require(el.capture(p.project).rows == rows)
    with step('home'):
        QTest.mouseClick(dialog.shots_tab, Qt.MouseButton.LeftButton)
        wait(lambda: p.video.parentWidget() is p.video_overlay_host and p.video.isVisible())
        dialog.close()
        pump(.4)
        p._seek(row['start_ms']/1000)
        pump(.3)
        first = p.timeline.playhead_ms
        p._toggle_playback()
        wait(lambda: p.timeline.playhead_ms > first+900)
        p._toggle_playback()
        wait(lambda: p.video._paused)
        pump(.3)
        look(window, 'home-again', p.video)
    with step('light-picture-theme'):
        from dataclasses import replace
        from ..design import picture_theme, theme_manager
        from ..design.ui_theme import THEMES, THEME_TRAITS, theme_definition
        was, image = theme_manager.theme_key(), QImage(640, 400, QImage.Format.Format_RGB32)
        image.fill(0xc8a0d2)
        image.save(str(out/'mine.png'))
        choice = picture_theme.measured(replace(picture_theme.take_picture(out/'mine.png'), brightness=90))
        picture_theme.save(choice)
        key = picture_theme.register(choice)
        chosen = THEMES.pop(key)
        THEME_TRAITS.pop(key), picture_theme._choices.clear()           # as the next start finds it
        require(theme_definition(key) == chosen and chosen.is_light, key)
        theme_manager.apply_theme(key, app)
        pump(.6)
        shot('light-picture-theme')
        theme_manager.apply_theme(was, app)
        pump(.3)
    with step('save-reopen'):
        saved, now = [], table()
        p.save(on_finished=lambda target, error: saved.append((target, error)))
        wait(lambda: bool(saved), 25)
        require(saved[0][0] and not saved[0][1], str(saved))
        again = ar.read(load_project(out/'case.2byteproj'))
        require(json.dumps(again, sort_keys=True, default=str) == json.dumps(now, sort_keys=True, default=str))
        require(row['id'] in locks(again) and any(note['text'] == WORDS for note in again['notes']))
