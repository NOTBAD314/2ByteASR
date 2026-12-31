"""Jump back in the history panel, change words, undo it all with the keyboard, save, open again: no caption is lost or doubled.

Started by ``scripts/verify_history_jump.py`` on its own project and isolated settings. Leaves ``result.json`` and pictures.
"""
import json
import os
import sys
import time
import traceback
from pathlib import Path


def start(window, output):
    from PySide6.QtCore import QEventLoop, Qt, QTimer
    from PySide6.QtTest import QTest
    from .blank_project_audit import _capture
    out, clock = Path(output), time.perf_counter
    film = os.environ['TWOBYTEASR_STARTUP_PROJECT']
    result = dict(passed=False, checks=[], frozen=bool(getattr(sys, 'frozen', False)), executable=sys.executable)

    def pause(ms):
        loop = QEventLoop()
        QTimer.singleShot(ms, loop.quit)
        loop.exec()

    def wait(ready, seconds=60):
        end = clock() + seconds
        while not ready():
            if clock() > end:
                return False
            pause(30)
        return True

    def check(name, ok, **more):
        result['checks'].append(dict(action=name, ok=bool(ok), **more))

    def words(project):
        return [[cue.id, cue.start_ms, cue.end_ms, cue.text] for cue in project.cues]

    def execute():
        try:
            from ..projects.studio_project import load_project
            from ..studio.history_drawer_ui import ROOT, HistoryDrawer
            from ..timeline.studio_commands import SetCueFieldsCommand, delete_cues_command
            window.open_studio_project(film, mode='edit')
            check('project open', wait(lambda: (page := window.built_page('studio')) is not None and page.project is not None and page._readiness.ready))
            page = window.built_page('studio')
            pause(1000)
            first = words(page.project)
            page.undo_stack.push(delete_cues_command(page.project, [first[1][0]]))
            gone = words(page.project)
            check('one caption deleted', len(gone) == len(first) - 1)
            through_the_panel(page, HistoryDrawer, ROOT)
            check('the jump brought it back', words(page.project) == first)
            page.undo_stack.push(SetCueFieldsCommand(page.project, first[1][0], {'text': '改過的字'}, '改字'))
            pause(500)
            _capture(window, out / 'before-undo.png')
            wanted = [first, gone, first]
            for number, expected in enumerate(wanted, 1):
                index = page.undo_stack.index()
                window.activateWindow()
                page.setFocus()
                QTest.keyClick(page, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
                if not wait(lambda: page.undo_stack.index() != index, 5):
                    check(f'Ctrl+Z {number} moved the history', False)
                pause(400)
                seen = words(page.project)
                check(f'Ctrl+Z {number} shows the right captions', seen == expected, captions=seen)
            ids = [row[0] for row in words(page.project)]
            check('no caption twice', len(ids) == len(set(ids)))
            _capture(window, out / 'after-undo.png')
            page.undo_stack.push(SetCueFieldsCommand(page.project, first[0][0], {'text': '存檔前的字'}, '改字'))
            done = []
            page.project_controller.save(on_finished=lambda path, error: done.append(error))
            check('saved', wait(lambda: done, 40) and done[0] is None, error=str(done))
            kept = words(load_project(film))
            check('the file has every caption once', kept == [[*first[0][:3], '存檔前的字'], *first[1:]], captions=kept)
            result['passed'] = all(row['ok'] for row in result['checks'])
        except BaseException:
            result['error'] = traceback.format_exc()
        finally:
            (out / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=1, default=str), 'utf-8')
            page = window.built_page('studio')
            if page is not None:
                page.undo_stack.setClean()
            window.result_exit_code = 0 if result['passed'] else 1
            window.close()

    def through_the_panel(page, kind, target):
        drawer = kind(page)
        drawer.show()
        if not wait(lambda: any(row[0] == target for row in getattr(drawer, 'entries', None) or ()), 20):
            check('the panel lists the first state', False)
        slot = next(i for i, row in enumerate(drawer.entries) if row[0] == target)
        drawer.rows.setCurrentRow(slot)
        pause(300)
        _capture(drawer, out / 'panel.png')
        drawer.jump()
        pause(300)
        drawer.close()
        pause(300)
    QTimer.singleShot(50, execute)
