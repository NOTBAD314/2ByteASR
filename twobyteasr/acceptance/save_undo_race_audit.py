"""Real-window check of the two save races fixed on 2026-12-09 (``verify-studio-save`` findings).

Runs only for ``TWOBYTEASR_ACCEPTANCE_SCENARIO=save-undo-race`` (isolated data, offline, from
``scripts/verify_save_undo_race_headed.py``). The background writer is held inside its file write
in this process, so an undo can land while the file is written; edits, Ctrl+S and Ctrl+Z are real
key presses in the window, closing goes through the real save question (the project library
entry), reopening through the real recovery choice.

* A: edit, Ctrl+S, Ctrl+Z before the write finishes. The file holds the undone edit, so leaving
  must ask; after a Ctrl+S, leaving asks nothing and reopening shows the screen.
* B1: edit, the recovery autosave starts, Ctrl+Z before it is written. Leaving asks nothing and
  reopening shows the screen (the recovery file just written is dropped).
* B2: edit, the recovery autosave is written, Ctrl+Z. Same promise (dropped at the undo).
"""
from __future__ import annotations

import json
import os
import sys
import threading
import time
import traceback
from pathlib import Path


def start(window, output: Path):
    from PySide6.QtCore import QTimer, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    from ..projects import studio_project as persistence
    from ..projects.project_dirty_guard import ProjectDirtyGuard
    from ..projects.save_changes_dialog import SaveChangesDialog
    app = QApplication.instance()
    output.mkdir(parents=True, exist_ok=True)
    result = dict(checks=[], metrics={}, errors=[], passed=False, pid=os.getpid(),
                  frozen=bool(getattr(sys, 'frozen', False)), executable=sys.executable)
    project_path = Path(os.environ['TWOBYTEASR_STARTUP_PROJECT']).resolve()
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
        return bool(ok)

    def settle(ms=300, until=None):
        end = time.monotonic() + ms / 1000
        while time.monotonic() < end:
            app.processEvents()
            if until is not None and until():
                return True
            time.sleep(.002)
        return until() if until is not None else True

    def shot(widget, name):
        widget.grab().save(str(output / name))

    studio = lambda: window.built_page('studio')  # noqa: E731

    # ------------------------------------------------------------------ the held writer
    class Hold:
        """Holds the first matching _atomic_json_blob_write on the writer thread until release()."""

        def __init__(self):
            self.original = persistence._atomic_json_blob_write
            self.want = None
            self.started = threading.Event()
            self.released = threading.Event()
            persistence._atomic_json_blob_write = self.write

        def arm(self, want):
            self.want, self.started, self.released = want, threading.Event(), threading.Event()

        def write(self, target, *args, **kwargs):
            want = self.want
            if want is not None and want(Path(target)) and threading.current_thread() is not threading.main_thread():
                self.want = None
                self.started.set()
                self.released.wait(30)
            return self.original(target, *args, **kwargs)

        def release(self):
            self.released.set()

    hold = Hold()
    formal_file = lambda target: target.resolve() == project_path  # noqa: E731
    recovery_file = lambda target: target.resolve() != project_path  # noqa: E731 - a checkpoint or its overlay

    # ------------------------------------------------------------------ helpers on the real page
    def cue_text(page, row=0):
        return page.project.cues[row].text

    def cell_text(page, row=0):
        index = page.cue_model.index(row, 3)
        return str(index.data() or '')

    def edit_in_list(page, text, row=0):
        page._set_cue_list_view('reading', remember=False)
        page.timeline.set_subtitle_layer('original')
        cue = page.project.cues[row]
        index = page.cue_model.index(page.cue_model.row_for_cue_id(cue.id), 3)
        page.cue_table.scrollTo(index)
        settle(200)
        point = page.cue_table.visualRect(index).center()
        steps = page.undo_stack.index()
        QTest.mouseClick(page.cue_table.viewport(), Qt.MouseButton.LeftButton, pos=point)
        QTest.mouseDClick(page.cue_table.viewport(), Qt.MouseButton.LeftButton, pos=point)
        settle(300)
        editor = getattr(page, '_list_inline_editor', None)
        if editor is None or not editor.is_open:
            raise RuntimeError('the list did not open its in-row editor')
        field = editor.fields['original']
        field.selectAll()
        field.insertPlainText(text)          # QTest.keyClicks takes ASCII only
        QTest.keyClick(field, Qt.Key.Key_Return)
        settle(300)
        if cue_text(page, row) != text or page.undo_stack.index() != steps + 1:
            raise RuntimeError(f'the edit did not land as one undo step: {cue_text(page, row)!r}')

    def press(page, key, name):
        page.cue_table.setFocus(Qt.FocusReason.OtherFocusReason)
        settle(100)
        target = QApplication.focusWidget() or page.cue_table
        QTest.keyClick(target, key, Qt.KeyboardModifier.ControlModifier)
        settle(200)
        result['metrics'].setdefault('keys', []).append(dict(key=name, widget=type(target).__name__))

    def queue_idle(page):
        queue = getattr(page, '_persistence_queue', None)
        return queue is None or not queue.busy

    def leave_project(page, shot_name):
        """The real「关闭当前工程」path; returns (asked, left). A save question is answered 取消."""
        asked = []

        def answer_prompt():
            dialog = QApplication.activeModalWidget()
            if isinstance(dialog, SaveChangesDialog) and not asked:
                asked.append(True)
                shot(dialog, shot_name)
                dialog.reject()

        poll = QTimer()
        poll.timeout.connect(answer_prompt)
        poll.start(100)
        try:
            window.open_studio_project(library=True)
            settle(1500, until=lambda: bool(asked) or studio().project is None)
        finally:
            poll.stop()
        settle(300)
        return bool(asked), studio().project is None

    def reopen():
        window.open_studio_project(str(project_path))
        opened = settle(120000, until=lambda: studio() is not None and studio().project is not None
                        and studio().isVisible() and not window._studio_loading_session.active)
        settle(1500)
        if not opened:
            raise RuntimeError('the project did not reopen')
        return studio()

    def recovery_newer():
        try:
            return persistence.recoverable_autosave(project_path) is not None
        except Exception:  # noqa: BLE001
            return None

    # ------------------------------------------------------------------ A: Ctrl+S, then undo while writing
    def race_a(page):
        before = cue_text(page)
        edit_in_list(page, 'A 改过的字')
        hold.arm(formal_file)
        press(page, Qt.Key.Key_S, 'Ctrl+S')
        check('A: Ctrl+S starts writing the formal file (held)', settle(5000, until=hold.started.is_set))
        press(page, Qt.Key.Key_Z, 'Ctrl+Z')
        check('A: Ctrl+Z puts the screen back to the saved text', cue_text(page) == before and cell_text(page) == before,
              dict(model=cue_text(page), cell=cell_text(page)))
        hold.release()
        settle(10000, until=lambda: queue_idle(page))
        shot(window, 'a-after-write.png')
        on_disk = persistence.load_project(project_path).cues[0].text
        check('A: the file holds the undone edit and the project counts as unsaved',
              on_disk == 'A 改过的字' and ProjectDirtyGuard(page).is_dirty(),
              dict(on_disk=on_disk, status=page.save_state.text()))
        asked, left = leave_project(page, 'a-close-question.png')
        check('A: leaving the project asks to save (answered 取消, the project stays)', asked and not left)
        press(page, Qt.Key.Key_S, 'Ctrl+S')
        settle(10000, until=lambda: queue_idle(page) and not ProjectDirtyGuard(page).is_dirty())
        asked, left = leave_project(page, 'a-close-question-after-save.png')
        check('A: after Ctrl+S, leaving asks nothing', not asked and left)
        page = reopen()
        check('A: reopening shows what the screen showed', cue_text(page) == before
              and not page._recovered_autosave_pending, dict(text=cue_text(page)))
        shot(window, 'a-reopened.png')
        return page

    # ------------------------------------------------------------------ B: undo around the recovery autosave
    def fast_autosave(page):
        preferences = dict(page._studio_preferences())
        preferences.update(autosave_enabled=True, autosave_interval_seconds=5, autosave_idle_seconds=0.5)
        page._studio_preferences = lambda: dict(preferences)

    def race_b1(page):
        fast_autosave(page)
        before = cue_text(page)
        hold.arm(recovery_file)
        edit_in_list(page, 'B1 改过的字')
        check('B1: the recovery autosave starts writing (held)', settle(15000, until=hold.started.is_set))
        press(page, Qt.Key.Key_Z, 'Ctrl+Z')
        check('B1: Ctrl+Z puts the screen back to the saved text', cue_text(page) == before, cue_text(page))
        hold.release()
        settle(10000, until=lambda: queue_idle(page))
        settle(800)
        shot(window, 'b1-after-write.png')
        check('B1: no recovery file newer than the project file is left',
              recovery_newer() is False, dict(status=page.save_state.text()))
        asked, left = leave_project(page, 'b1-unexpected-question.png')
        check('B1: leaving asks nothing', not asked and left)
        page = reopen()
        check('B1: reopening shows what the screen showed, not the recovery file', cue_text(page) == before
              and not page._recovered_autosave_pending, dict(text=cue_text(page)))
        shot(window, 'b1-reopened.png')
        return page

    def race_b2(page):
        fast_autosave(page)
        before = cue_text(page)
        edit_in_list(page, 'B2 改过的字')
        written = settle(20000, until=lambda: queue_idle(page) and recovery_newer() is True)
        check('B2: the recovery autosave of the edit is written', written)
        shot(window, 'b2-recovery-written.png')
        press(page, Qt.Key.Key_Z, 'Ctrl+Z')
        check('B2: Ctrl+Z puts the screen back and drops the recovery file at once',
              cue_text(page) == before and recovery_newer() is False, cue_text(page))
        asked, left = leave_project(page, 'b2-unexpected-question.png')
        check('B2: leaving asks nothing', not asked and left)
        page = reopen()
        check('B2: reopening shows what the screen showed, not the recovery file', cue_text(page) == before
              and not page._recovered_autosave_pending, dict(text=cue_text(page)))
        shot(window, 'b2-reopened.png')
        return page

    def run_all():
        page = None
        try:
            window.showMaximized()
            window.raise_()
            window.activateWindow()
            settle(1500)
            window.open_studio_project(str(project_path))
            opened = settle(120000, until=lambda: studio() is not None and studio().project is not None
                            and studio().isVisible() and not window._studio_loading_session.active)
            check('the project opens in the editor', opened)
            if opened:
                page = studio()
                settle(3000)
                for step in (race_a, race_b1, race_b2):
                    try:
                        page = step(page)
                    except Exception:  # noqa: BLE001
                        result['errors'].append(f'{step.__name__}: ' + traceback.format_exc())
                        break
                    finally:
                        hold.release()
                        save()
        except Exception:  # noqa: BLE001
            result['errors'].append(traceback.format_exc())
        page = studio()
        if page is not None and page.project is not None:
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
