from pathlib import Path
from time import perf_counter, sleep
from types import SimpleNamespace

from twobyteasr.app.home_studio_entry import recent_studio_entries
from twobyteasr.local_models.alignment_readiness import qwen_task_snapshot


def test_recent_names_do_not_wait_for_offline_paths(monkeypatch):
    records = [dict(path=r'\\offline-host\video\p.2byteproj', name='shared')] + [
        dict(path=f'C:/local/{i}.2byteproj', name=str(i)) for i in range(49)]
    def delayed(*args):
        sleep(.025)
        return False
    monkeypatch.setattr(Path, 'is_file', delayed)
    started = perf_counter()
    entries = recent_studio_entries(records, limit=50)
    elapsed = perf_counter() - started
    assert len(entries) == 50 and entries[0]['name'] == 'shared'
    assert elapsed < .016, elapsed


def test_status_uses_background_model_scan(monkeypatch):
    from twobyteasr.recognition import alignment_backend as backend
    def scan(*args):
        raise AssertionError('UI thread touched model directory')
    monkeypatch.setattr(backend, '_official_weights_replaced_by_ultra', scan)
    reg = SimpleNamespace(official_weights_replaced=True, alignment_readiness={
        'qwen_aligner': dict(state='ready', ready=True)})
    assert qwen_task_snapshot(reg, {}, 'qwen_aligner')['ready']


def test_home_and_open_refresh_do_not_wait_for_file_probe(monkeypatch):
    import threading
    from PySide6.QtWidgets import QApplication, QWidget, QLabel
    from PySide6.QtGui import QImage
    from twobyteasr.app.ui import MainWindow
    from twobyteasr.app import recent_project_checks as checks
    app = QApplication.instance() or QApplication([])
    calls = []
    gate = threading.Event()
    def slow(path, cover):
        assert threading.current_thread() is not threading.main_thread()
        calls.append(path)
        gate.wait(2)
        return 'offline-host' not in path, '', QImage()
    monkeypatch.setattr(checks, 'inspect_entry', slow)
    records = [{'path':r'\\offline-host\shared\unknown.2byteproj'}] + [
        {'path':f'C:/projects/{i}.2byteproj','name':str(i)} for i in range(49)]
    class Window(QWidget):
        _refresh_studio_entry_card = MainWindow._refresh_studio_entry_card
        _loading_recent_entries = MainWindow._loading_recent_entries
        def built_page(self, name):
            return SimpleNamespace(_recent_records_unchecked=lambda:records)
        def _request_missing_home_covers(self, records, studio):
            pass
    window = Window()
    window.studio_entry_recent = QLabel()
    try:
        elapsed = []
        for call in (window._refresh_studio_entry_card, window._loading_recent_entries):
            start = perf_counter()
            call()
            elapsed.append((perf_counter()-start)*1000)
        print('home/open (ms)', elapsed)
        assert max(elapsed) < 16
        assert len(window._loading_recent_entries()) == 50
        gate.set()
        deadline = perf_counter()+3
        while window._recent_file_checks.busy and perf_counter()<deadline:
            app.processEvents()
            sleep(.001)
        assert len(window._loading_recent_entries()) == 49
        assert len(calls) == 50 and not window._recent_file_checks.busy
    finally:
        gate.set()
        window.close()
