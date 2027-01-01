"""Draft snapshots must neither stall the GUI nor let an old write win."""
import json
import threading
import time

from PySide6.QtWidgets import QApplication, QWidget

from twobyteasr.caption_design import draft_state_writer as storage
from twobyteasr.caption_design.studio_theme_draft import StudioThemeDraftController
from twobyteasr.caption_design.theme_draft import ThemeDraft


def test_save_state_is_nonblocking_and_coalesces_while_disk_is_busy(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    page = QWidget()
    ctrl = StudioThemeDraftController(page)
    writer = ctrl._state_writer = storage.DraftStateWriter(delay=.08)
    ctrl.current = ThemeDraft('test', 1, 'cue', '蓝色天马')
    ctrl.root = tmp_path / 'draft'
    ctrl.design = dict(concepts=[dict(name='first', cueCss='蓝'*1_000_000)])
    ctrl.compiler_phases = {'phase': dict(output_chars=32, raw_tail='omit', preview={}, previews=[])}
    original = storage.write_text_atomic
    started, release = threading.Event(), threading.Event()
    captured = []

    def slow_disk(path, text):
        assert threading.current_thread() != threading.main_thread()
        started.set()
        assert release.wait(5)
        captured.append(json.loads(text))
        return original(path, text)

    monkeypatch.setattr(storage, 'write_text_atomic', slow_disk)
    try:
        ctrl.phase = 'PROVIDER'
        ctrl._save_state()
        assert started.wait(2)
        times = []
        for i in range(8):
            ctrl.design['concepts'][0]['name'] = str(i)
            ctrl.events.append({'sequence': i})
            ctrl.phase = 'CANCELLED' if i == 7 else 'PROVIDER'
            then = time.perf_counter()
            ctrl._save_state()
            times.append((time.perf_counter()-then)*1000)
        assert max(times) < 15, times
        ctrl.events[-1]['sequence'] = -1
        ctrl.design['concepts'][0]['name'] = 'later'
        assert not writer.flush(.01)
    finally:
        release.set()
        assert writer.flush(5)
        page.close()
        app.processEvents()
    assert len(captured) == 2
    assert captured[0]['design']['concepts'][0]['name'] == 'first'
    saved = json.loads((ctrl.root/'request.json').read_bytes())
    assert saved['phase'] == 'CANCELLED'
    assert saved['design']['concepts'][0]['name'] == '7'
    assert saved['events'][-1] == {'sequence': 7}
    assert saved['compiler_phases'] == [dict(output_chars=32)]
    assert not list(ctrl.root.glob('*.tmp'))


def test_shutdown_drains_every_path_and_reports_io_failure(tmp_path, monkeypatch):
    writer = storage.DraftStateWriter(delay=10)
    first, second = (tmp_path/name/'request.json' for name in ('one', 'two'))
    for path, phase in ((first, 'READY'), (second, 'CANCELLED'), (first, 'DISMISSED')):
        writer.submit(path, dict(compiler_phases=[], phase=phase))
    writer.shutdown()
    assert json.loads(first.read_bytes())['phase'] == 'DISMISSED'
    assert json.loads(second.read_bytes())['phase'] == 'CANCELLED'
    original = storage.write_text_atomic

    def fail(*args):
        raise OSError('fixture: read-only disk')

    monkeypatch.setattr(storage, 'write_text_atomic', fail)
    writer.submit(second, dict(compiler_phases=[], phase='NEW'))
    assert not writer.flush(2)
    assert json.loads(second.read_bytes())['phase'] == 'CANCELLED'
    monkeypatch.setattr(storage, 'write_text_atomic', original)
    writer.submit(second, dict(compiler_phases=[], phase='RECOVERED'))
    assert writer.flush(2)
    assert json.loads(second.read_bytes())['phase'] == 'RECOVERED'
