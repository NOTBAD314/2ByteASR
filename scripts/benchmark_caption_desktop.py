"""Posted controller actions on a copied project, paired by serial with DXGI.

The independent content region must change in the same desktop frame as
the serial marker. A lost or obscured frame is a miss, not a timing sample.
The probe records Windows LastPresentTime, not physical scanout.
"""
from __future__ import annotations

import csv
from collections import deque
import ctypes
import json
import os
import subprocess
from unittest.mock import patch

from benchmark_studio_frames import now, stats


def show_above(window, above):
    """Keep only the disposable benchmark window visible during its burst."""
    from ctypes import wintypes
    api = ctypes.WinDLL('user32', use_last_error=True)
    position = api.SetWindowPos
    position.argtypes = [wintypes.HWND, wintypes.HWND, *([ctypes.c_int]*4), wintypes.UINT]
    if not position(int(window.winId()), -1 if above else -2, 0, 0, 0, 0, 0x43):
        raise ctypes.WinError(ctypes.get_last_error())


def desktop(app, page, output, probe):
    from PySide6.QtCore import QPoint, QRect, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QWidget, QAbstractItemView
    from twobyteasr.projects.document_read import read_records_only

    page.move(40, 40)
    show_above(page, True)
    page.raise_()
    page.activateWindow()
    table = page.cue_table
    rows = read_records_only(page.project)
    keys = [rows[i].id for i in (450, 451)]
    page.select_cue(keys[0])
    table.scrollTo(page.cue_model.index(450, 3), QAbstractItemView.PositionAtCenter)
    QTest.qWait(270)
    view = table.viewport()
    origin = view.mapTo(page, QPoint())
    frame = QRect(origin, view.size())
    print('probe geometry', page.geometry(), frame, page.screen().geometry(), flush=True)
    try:
        studio_report = observe(app, page, table, view, keys, output/'full', probe)
    finally:
        show_above(page, False)

    class Reference(QWidget):
        def event(self, event):
            return super().event(event)

    class Square(QWidget):
        def paintEvent(self, event):
            super().paintEvent(event)

    window = Reference()
    window.setGeometry(page.geometry())
    square = Square(window)
    square.setGeometry(frame)
    window.show()
    show_above(window, True)
    window.raise_()
    window.activateWindow()
    try:
        QTest.qWait(150)
        reference = observe(app, window, square, square, None, output/'minimal', probe)
    finally:
        window.close()
    assert studio_report['viewport'] == reference['viewport']
    assert studio_report['desktop']['n'] and reference['desktop']['n']


def observe(app, window, target, view, keys, folder, probe):
    from PySide6.QtCore import QEvent, QObject, QEventLoop, QPoint, QRect, QTimer, Qt
    from PySide6.QtGui import QPainter
    from PySide6.QtTest import QTest
    from twobyteasr.projects.document_read import read_cue_by_id
    from twobyteasr.studio.ai_rough_cut import is_linked_video_cut_enabled

    folder.mkdir()
    screen = window.screen()
    dpr = window.devicePixelRatioF()
    top = screen.geometry().topLeft()
    start = view.mapToGlobal(QPoint())
    pos = top + (start-top)*dpr
    width = min(view.width(), screen.geometry().right()-start.x()-2)
    height = min(view.height(), screen.geometry().bottom()-start.y()-2)
    assert width > 100 and height > 80
    viewport = [pos.x(), pos.y(), round(width*dpr), round(height*dpr)]
    strip = QRect(0, 0, width, 8)
    counter, frequency = ctypes.c_longlong(), ctypes.c_longlong()
    ctypes.windll.kernel32.QueryPerformanceFrequency(ctypes.byref(frequency))
    ctypes.windll.kernel32.QueryPerformanceCounter(ctypes.byref(counter))
    offset = counter.value/frequency.value - now()

    def qpc():
        return now() + offset

    rows, errors = [], []
    pending = deque()
    active = None
    loop = QEventLoop()
    timer = QTimer()
    timer.setTimerType(Qt.PreciseTimer)
    actions = ('select', 'edit', 'delete', 'undo', 'undo_edit')
    if keys:
        assert not is_linked_video_cut_enabled(window.project)

    def action(row):
        if not keys:
            view.update()
            return
        key = keys[((row['serial']-1)//len(actions)+1) % 2]
        if row['action'] == 'select':
            window.select_cue(key)
        elif row['action'] == 'edit':
            text = read_cue_by_id(window.project, key).text
            assert window.cue_controller.set_text(key, '改'+text)
        elif row['action'] == 'delete':
            window.cue_controller.delete_current()
            assert window.cue_model.rowCount() == 1349
        else:
            window.undo_stack.undo()
            assert window.cue_model.rowCount() == 1350

    event_type = QEvent.Type(QEvent.registerEventType())

    class Input(QObject):
        def event(self, e):
            nonlocal active
            if e.type() != event_type:
                return super().event(e)
            row = pending.popleft()
            active = row
            row['received'] = qpc()
            try:
                row['begin'] = qpc()
                action(row)
                row['committed'] = qpc()
                # Only the small serial strip is additional damage. The list
                # must independently paint changed pixels outside this strip.
                row['update'] = qpc()
                view.update(strip)
                row['returned'] = qpc()
            except Exception as error:
                errors.append(error)
                loop.quit()
            return True

    receiver = Input()
    original_event = type(window).event
    original_paint = type(target).paintEvent

    def event(widget, e):
        if not active or widget is not window or e.type() != QEvent.UpdateRequest:
            return original_event(widget, e)
        row = active
        interval = [qpc()]
        row['backing'].append(interval)
        try:
            return original_event(widget, e)
        finally:
            interval.append(qpc())

    def paint(widget, e):
        if not active or widget is not target or not e.region().contains(strip):
            return original_paint(widget, e)
        row = active
        row.setdefault('paint_start', qpc())
        if keys:
            original_paint(widget, e)
        painter = QPainter(view)
        try:
            if not keys:
                painter.fillRect(view.rect(), Qt.white if row['serial'] % 2 else Qt.black)
            code = 0xa000 | row['serial']
            for i in range(16):
                x = round(width*(128+64*i)/1920)
                painter.fillRect(x-3, 0, 6, 8, Qt.white if code & (1 << i) else Qt.black)
        finally:
            painter.end()
        row.setdefault('paint_end', qpc())

    def tick():
        if qpc()-began >= 3.3:
            loop.quit()
            return
        row = dict(serial=len(rows)+1, action=actions[len(rows)%len(actions)] if keys else 'minimal',
                   produced=qpc(), backing=[])
        e = QEvent(event_type)
        pending.append(row)
        rows.append(row)
        row['posted'] = qpc()
        app.postEvent(receiver, e)

    cmd = [str(probe), *map(str, viewport), '4.2', str(round(4/height*1080)), str(folder/'marker.csv')]
    process = subprocess.Popen(cmd, creationflags=subprocess.CREATE_NO_WINDOW, stderr=subprocess.PIPE,
                               env=dict(os.environ, TWOBYTEASR_CAPTURE_REGIONS='content,0,0.14,1,0.86,-1'))
    try:
        deadline = now()+.7
        ready = folder/'marker.csv.ready'
        while not ready.exists() and now() < deadline and process.poll() is None:
            QTest.qWait(5)
        if not ready.exists():
            raise RuntimeError(process.communicate(timeout=5)[1])
        with patch.object(type(window), 'event', event), patch.object(type(target), 'paintEvent', paint):
            timer.timeout.connect(tick)
            began = qpc()
            timer.start(100)
            loop.exec()
            timer.stop()
            QTest.qWait(120)
        if errors:
            raise errors[0]
        stderr = process.communicate(timeout=2)[1]
        if process.returncode:
            raise RuntimeError(stderr)
    finally:
        timer.stop()
        if process.poll() is None:
            process.terminate()
            process.wait(timeout=2)

    with (folder/'marker.csv').open() as markers, (folder/'content-desktop.csv').open() as image:
        previous = None
        for line, content in zip(csv.DictReader(markers), csv.DictReader(image), strict=True):
            assert content['desktop_qpc_s'] == line['desktop_qpc_s']
            code = int(line['frame_code'])
            changed = previous is not None and previous != content['roi_hash']
            previous = content['roi_hash']
            if not 1 <= code <= len(rows):
                continue
            row = rows[code-1]
            presented = float(line['desktop_qpc_s'])
            if 'seen' not in row and 'paint_end' in row and presented >= row['paint_end']:
                row['seen'] = presented
                if changed:
                    row['visible'] = presented
                    row['readback'] = float(content['acquired_qpc_s'])
                    row['copy_ms'] = float(content['copy_decode_ms'])
    good = [r for r in rows if 'visible' in r]
    report = dict(viewport=viewport, dpr=dpr, hz=screen.refreshRate(), sent=len(rows),
                  desktop=stats([(r['visible']-r['produced'])*1000 for r in good]),
                  copy=stats([r['copy_ms'] for r in good]))
    print(folder.name, report, flush=True)
    (folder/'timing.json').write_text(json.dumps(dict(report, rows=rows)))
    return report
