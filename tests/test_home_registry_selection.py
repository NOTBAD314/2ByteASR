"""Qt Home must never treat a progressive model scan as an uninstall."""
import os
from pathlib import Path
import threading
import time
from types import SimpleNamespace

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

import subtitle_core as legacy
from twobyteasr.app import home_audio_tracks, ui
from twobyteasr.local_models import model_registry, model_status_cache as cache


def wait_for(predicate):
    deadline = time.monotonic() + 5
    while not predicate() and time.monotonic() < deadline:
        QApplication.processEvents()
        time.sleep(.01)
    assert predicate()


def test_cold_home_and_forced_rescan_keep_local_selection(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(ui, "APP_ROOT", tmp_path)
    monkeypatch.setattr(ui.MainWindow, "_schedule_next_step_probe", lambda self: None)
    models = dict(legacy.RUNTIME_SETTINGS["models"], primary_asr_backend="qwen_local",
                  qwen_asr_backend="local", firered_asr_backend="local")
    monkeypatch.setitem(legacy.RUNTIME_SETTINGS, "models", models)
    keys = {"qwen_asr", "firered_aed"}
    gate = threading.Event()
    scans = []

    def scan(*, install_root, on_progress, workers):
        assert threading.current_thread() is not threading.main_thread()
        scans.append(install_root)
        on_progress(SimpleNamespace(pending_keys=keys, installed_keys=set))
        assert gate.wait(30)
        return SimpleNamespace(pending_keys=(), installed_keys=lambda: keys.copy())

    monkeypatch.setattr(model_registry, "scan_model_registry", scan)
    window = ui.MainWindow([], legacy, object(), None)
    primary = window.primary_asr_backend

    def enabled():
        return bool(primary.model().flags(primary.model().index(primary.currentIndex(), 0))
                    & Qt.ItemFlag.ItemIsEnabled)

    def selection():
        return tuple(combo.currentData() for combo in
                     (primary, window.qwen_asr_backend, window.firered_asr_backend))

    def observe(stage):
        app.processEvents()
        card = window.recognition_plan.cards["primary"]
        print(app.platformName(), stage, selection(), primary.currentText(), card.status_badge.text())
        if folder := os.environ.get("HOME_REGISTRY_SCREENSHOTS"):
            assert window.grab().save(str(Path(folder) / f"{stage}.png"))

    try:
        window.show()
        assert QTest.qWaitForWindowExposed(window, 3000)
        app.processEvents()
        wait_for(lambda: cache.cached_registry(tmp_path) is not None)
        assert selection() == ("qwen_local", "local", "local")
        assert not enabled() and "检查中" in primary.currentText()
        assert window._preloaded_installed_model_keys == set()
        assert not window._missing_saved_asr_backends
        assert window.recognition_plan.cards["primary"].status_badge.text() == "检查中"
        observe("checking")
        gate.set()
        wait_for(enabled)
        assert selection() == ("qwen_local", "local", "local")
        assert "检查中" not in primary.currentText()
        assert not window._asr_config_dirty
        observe("ready")
        assert scans == [tmp_path]

        # Reach audio-track selection through the real start and local-model checks.
        launched = []
        monkeypatch.setattr(ui, "installed_model_keys", lambda root: keys.copy())
        monkeypatch.setattr(home_audio_tracks, "begin",
                            lambda owner, resume: launched.append(selection()) or True)
        window.media_paths = [tmp_path / "sample.wav"]
        window._start_run(noninteractive=True)
        assert launched == [("qwen_local", "local", "local")], window._run_block_reason
        window.media_paths = []

        gate.clear()
        cache.request_registry(tmp_path, force=True)
        wait_for(lambda: cache.cached_registry(tmp_path).pending_keys)
        page = SimpleNamespace(_registry=cache.cached_registry(tmp_path), _installed=set())
        original = window.built_page
        monkeypatch.setattr(window, "built_page", lambda name: page if name == "workshop" else original(name))
        window._on_model_inventory_refreshed()
        window._refresh_available_asr_choices()
        assert selection() == ("qwen_local", "local", "local")
        assert enabled() and window._home_installed_model_keys == keys
        observe("rescan")
        primary.setCurrentIndex(primary.findData("api"))
        keys.add("whisper_turbo")
        gate.set()
        wait_for(lambda: primary.findData("whisper_turbo") >= 0)
        assert selection() == ("api", "local", "local")
        assert scans == [tmp_path, tmp_path]
        observe("manual")
    finally:
        gate.set()
        window.hide()
        window.deleteLater()
        app.processEvents()


def test_failed_cold_scan_keeps_choice_until_confirmed_missing(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(ui, "APP_ROOT", tmp_path)
    monkeypatch.setattr(ui.MainWindow, "_background_preload", lambda self: None)
    monkeypatch.setattr(ui.MainWindow, "_schedule_next_step_probe", lambda self: None)
    models = dict(legacy.RUNTIME_SETTINGS["models"], primary_asr_backend="qwen_local",
                  qwen_asr_backend="off", firered_asr_backend="off")
    monkeypatch.setitem(legacy.RUNTIME_SETTINGS, "models", models)
    gate = threading.Event()

    def scan(*, install_root):
        assert gate.wait(30)
        return SimpleNamespace(error="unreadable", installed_keys=set)

    monkeypatch.setattr(model_registry, "scan_model_registry", scan)
    window = ui.MainWindow([], legacy, object(), None)
    primary = window.primary_asr_backend
    try:
        gate.set()
        wait_for(lambda: "检查失败" in primary.currentText())
        assert primary.currentData() == "qwen_local"
        assert window.recognition_plan.cards["primary"].status_badge.text() == "检查失败"
        monkeypatch.setattr(model_registry, "scan_model_registry",
                            lambda install_root: SimpleNamespace(installed_keys=set))
        cache.request_registry(tmp_path, window._home_registry_ready.emit, force=True)
        wait_for(lambda: primary.currentData() == "none")
        assert window._missing_saved_asr_backends == (("primary_asr_backend", "qwen_local"),)
        assert models["primary_asr_backend"] == "qwen_local"
    finally:
        gate.set()
        window.deleteLater()
        app.processEvents()
