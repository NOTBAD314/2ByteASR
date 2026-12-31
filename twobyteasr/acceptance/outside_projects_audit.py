"""The library keeps projects from outside its folder: the real window opens them, is restarted, and looks again.

Started once per phase (``OUTSIDE_PROJECTS_PHASE``) by ``scripts/verify_outside_projects.py``, which made the projects,
the isolated settings and ``plan.json``. Each phase leaves ``result-<phase>.json`` and pictures in the output folder.
"""
import json
import os
import sys
import threading
import time
import traceback
from pathlib import Path


def start(window, output):
    from PySide6.QtCore import QEventLoop, QTimer
    from ..studio.studio_ui import SubtitleStudioPage
    from .blank_project_audit import _capture
    out, phase, clock = Path(output), os.environ['OUTSIDE_PROJECTS_PHASE'], time.perf_counter
    plan = json.loads((out / 'plan.json').read_text('utf-8'))
    result = dict(phase=phase, passed=False, checks=[], longest_stop_ms=0, stopped_in=[], pid=os.getpid(),
                  frozen=bool(getattr(sys, 'frozen', False)), executable=sys.executable)
    beat, first = [clock()], []

    def tick():
        now = clock()
        result['longest_stop_ms'] = max(result['longest_stop_ms'], round((now - beat[0]) * 1000))
        beat[0] = now
    pulse = QTimer(window)
    pulse.setInterval(10)
    pulse.timeout.connect(tick)
    pulse.start()
    gui = threading.get_ident()

    def watch():
        told = None
        while True:
            time.sleep(.2)
            if clock() - beat[0] > 2 and told != beat[0]:
                told = beat[0]
                result['stopped_in'].append({('window' if ident == gui else str(ident)): [
                    f'{Path(f.filename).name}:{f.lineno} {f.name}' for f in traceback.extract_stack(frame)[-6:]]
                    for ident, frame in sys._current_frames().items()})
    threading.Thread(target=watch, daemon=True).start()

    def save():
        (out / f'result-{phase}.json').write_text(json.dumps(result, ensure_ascii=False, indent=1, default=str), 'utf-8')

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

    def check(name, ok):
        result['checks'].append(dict(action=name, ok=bool(ok)))
        save()

    def names(rows):
        return {Path(row['path']).stem for row in rows or ()}

    original = SubtitleStudioPage._library_records_from_index

    def first_paint(self):
        rows = original(self)
        first.append(names(rows))
        return rows
    SubtitleStudioPage._library_records_from_index = first_paint

    def open_projects():
        for path in plan['open']:
            window.open_studio_project(path, mode='edit')
            wanted = {path.casefold(), str(Path(path).resolve()).casefold()}

            def opened():
                page = window.built_page('studio')
                return (page is not None and page.project is not None and str(page.project_path).casefold() in wanted
                        and page._readiness.ready)
            if not wait(opened):
                check('opened ' + Path(path).stem, False)
            pause(150)

    def execute():
        try:
            if phase == 'open':
                open_projects()
                window.built_page('studio').show_project_hub(skip_dirty_guard=True)
            else:
                window.open_studio_project(None, mode='hub')
            check('library shown', wait(lambda: (page := window.built_page('studio')) is not None
                                        and page._hub_library_records and page.studio_empty.isVisible()))
            page = window.built_page('studio')
            check('scan finished', wait(lambda: not page._hub_scan_pending, 170))
            pause(1500)
            listed = names(page._hub_display_records)
            result['listed'] = sorted(listed)
            check('every project has a card', page.project_shelf.shelf.rowCount() == len(listed))
            for name in plan['must']:
                check('listed: ' + name, name in listed)
                if phase != 'open':
                    check('listed at once: ' + name, bool(first) and name in first[0])
            for name in plan['never']:
                check('hidden: ' + name, name not in listed and not any(name in rows for rows in first))
            _capture(window, out / f'{phase}.png')
            page.project_search.setText('外部')
            pause(500)
            _capture(window, out / f'{phase}-search.png')
            page.project_search.clear()
            pause(200)
            if phase == 'offline':
                offline = [row for row in page._hub_display_records if 'offline' in row['path']]
                check('offline records are kept', len(offline) == 5)
                check('offline records say so', wait(lambda: all(page._project_status(row)[1] == 'missing' for row in offline), 60))
                gone = offline[0]['path']
                page._remove_recent_project_metadata_batch({gone})
                page._rebuild_project_library()
                pause(1500)
                check('a removed one stays away', gone not in {row['path'] for row in page._hub_display_records})
            if phase == 'clear':
                page._clear_recent_project_metadata()
                page._request_library_scan()
                pause(1500)
                check('scan finished after clearing', wait(lambda: not page._hub_scan_pending, 170))
                pause(500)
                left = names(page._hub_display_records)
                check('cleared: none from outside', left and not any(name.startswith('外部') for name in left))
                _capture(window, out / 'cleared.png')
            if phase != 'open':
                check('the window never stopped for 5 seconds', result['longest_stop_ms'] < 5000)
            result['passed'] = all(row['ok'] for row in result['checks'])
        except BaseException:
            result['error'] = traceback.format_exc()
        finally:
            SubtitleStudioPage._library_records_from_index = original
            save()
            window.result_exit_code = 0 if result['passed'] else 1
            window.close()
    QTimer.singleShot(50, execute)
