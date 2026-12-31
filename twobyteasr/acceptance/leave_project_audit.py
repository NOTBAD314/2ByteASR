"""Real-window check: leaving an edited project through Home and 「进入工程库」 (2026-12-31).

Runs only for ``TWOBYTEASR_ACCEPTANCE_SCENARIO=leave-project`` (isolated data, daily mode;
``scripts/verify_leave_project_headed.py``). In the real window, for a project made here, for one a
recognition wrote (JSON) and for one of an older version (JSON this Studio may not replace):

1. it is edited, Home is opened, 「进入工程库」 pressed and 「保存」 answered: the library must appear and
   the file must hold the edit, or a window must say why it could not be saved, with the edit still there;
2. it is edited, left through 「不保存」, and brought back from 版本历史与恢复中心.
"""
from __future__ import annotations

import json
import logging
import os
import sys
import time
import traceback
from pathlib import Path


def start(window, output: Path):
    from PySide6.QtCore import QTimer, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QDialog
    from ..system.studio_mode import daily
    from ..timeline.studio_edit_sequence import timeline_duration_ms
    app = QApplication.instance()
    config = json.loads(os.environ['TWOBYTEASR_LEAVE_PROJECT'])
    result = dict(checks=[], info={}, errors=[], dialogs=[], passed=False, daily=daily(), executable=sys.executable)
    answers = []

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
            time.sleep(.01)

    def wait_for(predicate, timeout):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            app.processEvents()
            if predicate():
                return True
            time.sleep(.03)
        return False

    def grab(name, widget=None):
        (widget or window).grab().save(str(output / f'{name}.png'))

    def page():
        return window.built_page('studio')

    def boxes():
        """Answer the save question as told; note every other window and close it."""
        for box in app.topLevelWidgets():
            if not isinstance(box, QDialog) or not box.isVisible() or box.property('auditKept'):
                continue
            kind = type(box).__name__
            if kind == 'SaveChangesDialog':
                choice = answers.pop(0) if answers else 'cancel'
                result['dialogs'].append(dict(kind=kind, text=box.text(), more=box.informativeText(), answer=choice))
                grab(f'question-{len(result["dialogs"])}', box)
                QTest.mouseClick(dict(save=box.save_button, discard=box.discard_button,
                                      cancel=box.cancel_button)[choice], Qt.MouseButton.LeftButton)
            elif box.isModal() or box.objectName() == 'saveRefused':     # that one lets the workbench go on
                from PySide6.QtWidgets import QLabel
                words = [w.text() for w in box.findChildren(QLabel) if w.isVisible() and w.text()]
                result['dialogs'].append(dict(kind=kind, title=box.windowTitle(), text=words[:12]))
                grab(f'dialog-{len(result["dialogs"])}', box)
                if box.objectName() == 'saveRefused':          # 「另存一份」, with the mouse
                    from PySide6.QtWidgets import QPushButton
                    QTest.mouseClick(next(b for b in box.findChildren(QPushButton) if b.text() == '另存一份'),
                                     Qt.MouseButton.LeftButton)
                else:
                    box.reject()

    class Backups(logging.Handler):
        def emit(self, record):
            result.setdefault('backup_trouble', []).append(record.getMessage()[:400])

    logging.getLogger('twobyteasr.projects.version_service').addHandler(Backups())
    watchdog = QTimer(window)
    watchdog.timeout.connect(boxes)
    watchdog.start(150)

    def length():
        return timeline_duration_ms(page().project)

    def open_project(path):
        """Through the program's own entry; an older project opens as a copy with a name of its own."""
        studio = page()
        if studio.project is not None and Path(studio.project_path) == Path(path):
            return True
        window.open_studio_project(str(path), mode='edit', source='startup_audit')
        folder = Path(path).stem
        ok = wait_for(lambda: page().project is not None and Path(page().project_path).stem.startswith(folder)
                      and page()._readiness.ready and window.pages.currentWidget() is page()
                      and not getattr(window.__dict__.get('_studio_loading_session'), 'active', False), config.get('open_wait', 30))
        settle(1500)
        if not ok:
            loading, gate = window.__dict__.get('_studio_loading_session'), page()._readiness
            steps = loading.view.steps_view
            bound = getattr(gate, '_ready_project', None)
            result['info'][f'not-open-{folder}'] = dict(
                loading=[loading.state, loading.active, loading.generation, loading.path, sorted(loading.completed),
                         loading.deliveries, loading._completion_generation],
                gate=[gate.ready, gate.active, gate.generation, str(gate.path), sorted(gate.completed), gate.painted,
                      gate.timer.isActive(), gate._owns_request(gate.generation, allow_ready=True)],
                same=bound is not None and bound() is page().project, steps=[steps._finishing, steps._finish_started],
                steps_visible=steps.isVisible(), cover_visible=loading.view.isVisible(), shown=window.isVisible(),
                left=loading.view.entrance_left_ms(), path=str(page().project_path),
                finish=(gate._finish(), loading.state, loading.active)[1:])
            settle(1500)
            result['info'][f'after-{folder}'] = [loading.state, loading.active]
            grab(f'not-open-{folder}')
        return ok

    def cut(at):
        studio = page()
        before = length()
        studio.timeline.set_playhead(at)
        studio._ripple_video_to_playhead('start')
        settle(700)
        return length() < before

    def to_library(answer):
        """Home, then its own button, with the mouse."""
        window._return_to_settings()
        settle(900)
        asked = len(result['dialogs'])
        answers[:] = [answer]
        button, queue = window.studio_entry_open, getattr(page(), '_persistence_queue', None)
        loading = window.__dict__.get('_studio_loading_session')
        before = dict(enabled=button.isEnabled(), visible=button.isVisible(), size=[button.width(), button.height()],
                      busy=bool(queue and queue.busy), active=str(getattr(getattr(queue, 'active', None), 'kind', '')),
                      loading=str(getattr(loading, 'state', '')), loading_active=bool(getattr(loading, 'active', False)),
                      recognising=bool(getattr(page(), '_recognition_running', False)))
        grab(f'home-{len(result["checks"])}')
        clicks = []
        button.clicked.connect(lambda *_: clicks.append(time.monotonic()))
        QTest.mouseClick(button, Qt.MouseButton.LeftButton)
        arrived = wait_for(lambda: window.pages.currentWidget() is page() and page().project is None
                           and page().studio_empty.isVisible(), 20)
        settle(700)
        answers.clear()
        studio = page()
        return arrived, dict(before=before, clicks=len(clicks), asked=result['dialogs'][asked:], state=studio.save_state.text(),
                             why=studio.save_state.toolTip()[:300], project=str(studio.project_path),
                             current=type(window.pages.currentWidget()).__name__)

    def saved_length(path):
        from ..projects.studio_project import load_project
        return timeline_duration_ms(load_project(path))

    def leave_and_save(name, path, may_replace=True):
        if not check(f'{name}: opens', open_project(path)):
            return
        shown = str(page().project_path)
        check(f'{name}: is edited', cut(3000))
        want = length()
        settle(400)
        arrived, detail = to_library('save')
        grab(f'{name}-after-save')
        detail.update(opened=shown, want=want)
        result['info'][name] = detail
        if may_replace:
            check(f'{name}: 保存 leads to the library', arrived, detail)
            check(f'{name}: the file holds the edit', saved_length(shown) == want, [shown, saved_length(shown), want])
        else:
            told = [d for d in detail['asked'] if d['kind'] != 'SaveChangesDialog']
            check(f'{name}: 保存 leads to the library or says why not', arrived or told, detail)
            check(f'{name}: the edit is not lost', arrived or length() == want, detail)
        if page().project is not None:
            page().show_project_hub(skip_dirty_guard=True)
            settle(600)

    def leave_and_discard(path):
        from ..projects.studio_project import recovery_points
        check('discard: opens', open_project(path))
        project_id, before = page().project.project_id, length()
        check('discard: is edited', cut(2500))
        page()._autosave()
        wait_for(lambda: not page()._persistence_queue.busy, 20)
        settle(1500)
        check('discard: is edited again', cut(2000))
        want = length()
        points = recovery_points(project_id, path)
        arrived, detail = to_library('discard')
        check('discard: 不保存 leads to the library', arrived, detail)
        left = recovery_points(project_id, path)
        settle(1500)
        found = versions(project_id)
        result['info']['discard'] = dict(before=before, want=want, points=len(points), left=len(left), versions=found)
        check('discard: the file is as it was', saved_length(path) == before)
        check('discard: the last edit can be brought back', any(row[2] == want for row in found), found)

        bring_back(path, want)

    def bring_back(path, want):
        """What the user does afterwards: the clock in the library's bar, the project, the time, a new file."""
        from PySide6.QtWidgets import QFileDialog, QPushButton
        button = getattr(page(), 'studio_versions_button', None)
        if not check('bring back: 版本历史 is in the bar of the library', button is not None and button.isVisible()):
            return
        grab('library-bar')
        QTest.mouseClick(button, Qt.MouseButton.LeftButton)
        found = wait_for(lambda: any(type(w).__name__ == 'Center' and w.isVisible() for w in app.topLevelWidgets()), 10)
        if not check('bring back: the centre opens', found):
            return
        centre = next(w for w in app.topLevelWidgets() if type(w).__name__ == 'Center' and w.isVisible())
        names = [centre.projects.itemText(n) for n in range(centre.projects.count())]
        at = next((n for n, text in enumerate(names) if str(Path(path)).lower() in text.lower()), -1)
        centre.projects.setCurrentIndex(at)
        centre.populate()
        rows = [centre.table.topLevelItem(n) for n in range(centre.table.topLevelItemCount())]
        row = next((r for r in rows if r.text(2) == '按「不保存」时的修改'), None)
        check('bring back: the discarded edits are in the list', row is not None, [names, [r.text(2) for r in rows]])
        if row is None:
            centre.close()
            return
        centre.table.setCurrentItem(row)
        settle(1500)
        grab('version-centre', centre)
        target = Path(path).with_name('brought back.2byteproj')
        asked = QFileDialog.getSaveFileName
        QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: (str(target), ''))
        try:
            QTest.mouseClick(next(b for b in centre.findChildren(QPushButton) if b.text() == '恢复并打开副本…'),
                             Qt.MouseButton.LeftButton)
            opened = wait_for(lambda: page().project is not None and Path(page().project_path) == target
                              and page()._readiness.ready, 60)
        finally:
            QFileDialog.getSaveFileName = asked
        settle(1500)
        grab('brought-back')
        check('bring back: the copy opens with the last edit', opened and length() == want,
              [str(page().project_path), length() if page().project is not None else None, want])

    def versions(project_id):
        from ..projects.studio_project import SubtitleProject
        from ..projects.version_vault import Vault
        return [(row['kind'], row['title'], timeline_duration_ms(SubtitleProject.from_dict(Vault().recover(row['id'])[1])))
                for row in Vault().available() if row['pid'] == project_id]

    def refused(path):
        """The file may not be written: 「保存」 must say so, and 「不保存」 must not lose the work."""
        check('refused: opens', open_project(path) and Path(page().project_path) == Path(path), str(page().project_path))
        Path(config['own']).write_text('', 'ascii')
        project_id = page().project.project_id
        check('refused: is edited', cut(3000))
        page()._autosave()
        settle(2500)
        check('refused: is edited again', cut(2500))
        want = length()
        arrived, detail = to_library('save')
        grab('refused-after-save')
        told = [d for d in detail['asked'] if d['kind'] != 'SaveChangesDialog']
        result['info']['refused'] = detail
        check('refused: 保存 leads to the library or says why not', arrived or told, detail)
        check('refused: the edit is still in the workbench', arrived or length() == want, detail)
        check('refused: the file that may not be replaced is as it was', saved_length(path) == want + 5500, saved_length(path))
        copies = [p for p in Path(path).parent.glob('*.2byteproj') if p != Path(path)]
        result['info']['copies'] = [(p.name, saved_length(p)) for p in copies]
        check('refused: a new file holds the edits', arrived and [saved_length(p) for p in copies] == [want],
              result['info']['copies'])
        if not arrived:
            arrived, detail = to_library('discard')
            result['info']['refused-discard'] = detail
            check('refused: 不保存 leads to the library', arrived, detail)
        settle(2500)
        found = versions(project_id)
        result['info']['refused-versions'] = found
        check('refused: the last edit can be brought back', any(row[2] == want for row in found), found)

    def run():
        # The program makes its one loading screen while it warms up; without it the workbench would get its own.
        window._ensure_studio_loading_surface()
        window._switch_page(window.pages.indexOf(window.studio_page))
        wait_for(lambda: page() is not None, 60)
        studio = page()
        studio._create_blank_studio()
        check('a new project is open', wait_for(lambda: page().project is not None, 60))
        settle(1200)
        path = str(studio.project_path)
        result['info']['path'] = path
        studio._begin_media_drop([config['media']], 0)
        check('the film is on the timeline',
              wait_for(lambda: studio.project.media.path and length() > 1000, 90))
        settle(2000)
        studio.save()
        settle(1200)
        check('the project on disk is a 2.0 one', Path(path).read_bytes()[:8] == b'2BYTES01')
        only = config.get('only')
        if not only or 'own' in only:
            leave_and_save('own', path)
        if not only or 'recognised' in only:
            leave_and_save('recognised', config['recognised'])
        if not only or 'older' in only:
            leave_and_save('older', config['older'])
        if not only or 'refused' in only:
            refused(config['refused'])
        if not only or 'discard' in only:
            leave_and_discard(path)

    def run_all():
        try:
            for dialog in [w for w in app.topLevelWidgets() if isinstance(w, QDialog) and w.isVisible()]:
                dialog.done(0)
            window.showNormal()
            window.resize(1500, 940)
            settle(800)
            run()
        except Exception:  # noqa: BLE001 - recorded as evidence
            result['errors'].append(traceback.format_exc())
            grab('error')
        watchdog.stop()
        result['passed'] = bool(result['checks']) and all(c['passed'] for c in result['checks']) and not result['errors']
        save_result()
        if page() is not None and page().project is not None:
            page().show_project_hub(skip_dirty_guard=True)
        window.close()
        QTimer.singleShot(500, app.quit)

    def shutdown():
        result['gui_shutdown'] = True
        save_result()

    app.aboutToQuit.connect(shutdown)
    QTimer.singleShot(2500, run_all)
