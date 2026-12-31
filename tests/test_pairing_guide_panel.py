from copy import deepcopy
import pytest

from tests.test_home_pairings import window
from twobyteasr.app.pairing_book import PairingBook
from twobyteasr.storage.settings import load_runtime_settings


@pytest.mark.parametrize("ready", [True, False])
def test_book_click_and_restore(window, monkeypatch, ready):
    keys = {"moss", "firered_vad", "speaker_embedding", "paraformer", "sensevoice", "qwen_asr", "firered_aed"}
    monkeypatch.setattr(window, "_cached_home_model_keys", lambda: keys if ready else set())
    window._home_scan_status = ""
    book = PairingBook(window.pairing)
    book.resize(800, 460)
    book.show()
    book.guide_link.clicked.emit()
    panel = book.guide
    assert panel.isVisible()
    for key in ("fast", "quality", "local", "stream"):
        before = deepcopy(window.legacy.RUNTIME_SETTINGS)
        panel.buttons[key].click()
        assert before == window.legacy.RUNTIME_SETTINGS
        print(key, panel.detail.text(), flush=True)
        assert panel.apply.isEnabled()
        panel.apply.click()
        print(panel.status.text(), flush=True)
        assert panel.restore.isEnabled()
        saved = load_runtime_settings()[0]
        from twobyteasr.app.pairing_guide import commit, preview
        assert saved == window.legacy.RUNTIME_SETTINGS == commit(before, preview(before, key))
        if key in ("fast", "local"):
            assert saved["models"]["speaker_source"] == "native"
        assert not window.ai_polish.isChecked() and not window.ai_grouping.isChecked()
        assert saved["models"]["primary_asr_backend"] == window._shown_asr_backends()[0]
        if ready:
            assert saved["models"]["primary_asr_backend"] == window._asr_values()["primary_asr_backend"]
        else:
            assert window._missing_saved_asr_backends and "尚未就绪" in panel.status.text()
        assert saved["models"]["qwen_asr_backend"] != "api"
        panel.restore.click()
        assert load_runtime_settings()[0] == before == window.legacy.RUNTIME_SETTINGS
    book.guide_link.clicked.emit()
    assert book.area.isVisible() and book.questions is not None
    book.close()


def test_busy_and_failed_save_leave_no_undo(window, monkeypatch):
    book = PairingBook(window.pairing)
    book.toggle_guide()
    panel = book.guide
    before = deepcopy(window.legacy.RUNTIME_SETTINGS)
    monkeypatch.setattr(window, "_run_in_progress", True)
    panel.apply.click()
    assert "任务结束" in panel.status.text()
    panel.run.click()
    assert panel.process is None and "当前识别" in panel.result.toPlainText()
    monkeypatch.setattr(window, "_run_in_progress", False)
    monkeypatch.setattr(window, "_asr_config_dirty", True)
    panel.apply.click()
    assert "尚未保存" in panel.status.text()
    monkeypatch.setattr(window, "_asr_config_dirty", False)
    def fail(_):
        raise OSError("unwritable")
    monkeypatch.setattr("twobyteasr.storage.settings.save_runtime_settings", fail)
    panel.apply.click()
    assert "磁盘" in panel.status.text()
    assert not panel.restore.isEnabled()
    assert before == window.legacy.RUNTIME_SETTINGS
    book.close()


def test_trial_process_failure_and_recovery(window, monkeypatch, tmp_path):
    import time
    from PySide6.QtWidgets import QApplication
    from twobyteasr.app import pairing_guide_panel
    before = deepcopy(window.legacy.RUNTIME_SETTINGS)
    book = PairingBook(window.pairing)
    book.toggle_guide()
    panel = book.guide
    monkeypatch.setattr(pairing_guide_panel, "probe_command",
                        lambda *_: ([str(tmp_path / "missing-runtime.exe")], {}))
    panel.run.click()
    deadline = time.monotonic()+5
    while panel.process is not None and time.monotonic()<deadline:
        QApplication.processEvents()
    assert panel.process is None and not panel.rows
    assert "未完成" in panel.result.toPlainText()
    assert all(box.isEnabled() for box in panel.checks.values())
    assert window.legacy.RUNTIME_SETTINGS == before
    book.close()


def test_modal_host_destroys_one_shot_book_even_when_referenced(window):
    from PySide6.QtCore import QCoreApplication, QEvent
    from PySide6.QtTest import QTest
    from shiboken6 import isValid
    window.pairing.open_book()
    book = window.findChild(PairingBook)
    assert book is not None
    book.toggle_guide()
    panel = book.guide
    book.close_button.clicked.emit()
    for _ in range(50):
        QTest.qWait(30)
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        if not isValid(book):
            break
    assert not isValid(book) and not isValid(panel)
