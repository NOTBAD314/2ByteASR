"""Two names that were used without being there: the preload's last step and 复制草稿诊断 (2026-12-11)."""
import json
import threading
import time
from types import SimpleNamespace

from PySide6.QtWidgets import QApplication

from .studio_layers import studio


def test_the_preload_reports_ready_with_and_without_an_encoder_scan(monkeypatch):
    from twobyteasr.app import ui
    from twobyteasr.local_models import model_status_cache
    app = QApplication.instance() or QApplication([])
    marks = []
    monkeypatch.setattr(ui, '_startup_mark', lambda name, **_rest: marks.append(name))
    monkeypatch.setattr(model_status_cache, 'request_registry', lambda *_args: None)
    monkeypatch.setattr(model_status_cache, 'cached_registry', lambda *_args: None)
    scan = threading.Thread(target=time.sleep, args=(.05,), daemon=True)
    scan.start()
    for worker in (None, scan):
        marks.clear()
        window = SimpleNamespace(_qwen_upgrade_scheduled=True, built_page=lambda _name: None, legacy=None,
                                 _encoder_capability_worker=worker)
        ui.MainWindow._background_preload(window)
        end = time.monotonic() + 5
        while not marks and time.monotonic() < end:
            app.processEvents()
            time.sleep(.01)
        assert marks == ['BACKGROUND_READY']


def test_the_draft_diagnostics_button_copies_them(tmp_path, monkeypatch):
    with studio(tmp_path, monkeypatch, seconds=60) as page:
        monkeypatch.setattr(page, '_theme_drafts', lambda: SimpleNamespace(diagnostics=lambda: {'草稿': 3}))
        page.ai_draft_diagnostics_button.click()
        assert json.loads(QApplication.clipboard().text()) == {'草稿': 3}
