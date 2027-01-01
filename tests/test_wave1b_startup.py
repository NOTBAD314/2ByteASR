import json
from types import SimpleNamespace

import pytest

from twobyteasr.app import recognition_entry


def test_startup_catalog_and_failed_role_retry_share_settings(tmp_path, monkeypatch):
    from twobyteasr.storage import settings
    from twobyteasr.app.ui import MainWindow

    config = {"glossary": {"enabled_glossary_ids": ["game:1"]}}
    monkeypatch.setattr(settings, "load_runtime_settings", lambda: (config, "settings.json", []))
    monkeypatch.setattr(recognition_entry, "_initial_settings", None)
    monkeypatch.delitem(recognition_entry.sys.modules, "subtitle_core", raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    (tmp_path / "game_profiles.json").write_text(json.dumps({"profiles": {"内置": {"identity": "builtin"}}}), "utf8")
    local = tmp_path / "2ByteASR"
    local.mkdir()
    terms = {"games": {"game:1": {"game": "第一库", "revision": 3}}, "hidden_profile_ids": ["builtin"]}
    (local / "learned_game_terms.json").write_text(json.dumps(terms), "utf8")
    markers = []
    entry = recognition_entry.RecognitionEntry(tmp_path, "launcher", "build-id", on_verified=lambda: markers.append(True))
    assert entry.legacy.glossary_catalog() == [{"name": "第一库", "id": "game:1", "content_type": "game", "revision": "3"}]
    assert entry.legacy.resolve_glossary_identity("第一库") == "game:1"
    assert entry.legacy.load_learned_term_payload() == terms
    assert entry.modules is None

    available = {}
    calls = []
    def imported(name):
        if name not in available:
            raise ImportError("missing role fixture")
        return available[name]

    monkeypatch.setattr(recognition_entry, "importlib", SimpleNamespace(import_module=imported))
    from PySide6.QtWidgets import QApplication, QPushButton

    class Host(SimpleNamespace):
        _prepare_recognition_run = MainWindow._prepare_recognition_run

    app = QApplication.instance() or QApplication([])
    host = Host(legacy=entry.legacy, media_paths=["sample.wav"], _run_in_progress=False,
                start_button=QPushButton("Start"))
    MainWindow._start_run(host, noninteractive=True)
    assert host.start_button.text() == "Start" and host.start_button.isEnabled()
    assert not host._run_in_progress
    assert host._run_block_code == "configuration_required"
    assert "subtitle_core" in host._run_block_reason and "missing role fixture" in host._run_block_reason
    assert entry.modules is None and not markers
    assert recognition_entry.settings_for_runtime(lambda: pytest.fail("extra settings read"))[0] is config

    core = available["subtitle_core"] = SimpleNamespace(RUNTIME_SETTINGS=config)
    with pytest.raises(recognition_entry.RecognitionUnavailable, match="moss_firered_pipeline"):
        entry.require()
    pipeline = available["moss_firered_pipeline"] = SimpleNamespace(
        verify_pipeline_contract=lambda *args: calls.append(args))
    assert entry.require() == (core, pipeline)
    assert entry.require() == (core, pipeline)
    assert calls == [(core, "launcher", "build-id")] and markers == [True]
    assert entry.legacy.RUNTIME_SETTINGS is config and entry.summary is None


def test_layout_epoch_only_warms_the_invalidated_branch():
    from PySide6.QtCore import QEvent, QSize
    from PySide6.QtWidgets import QApplication, QVBoxLayout, QWidget
    from twobyteasr.design.theme_scopes import prepare_steps

    app = QApplication.instance() or QApplication([])
    class Branch(QWidget):
        def __init__(self, root):
            super().__init__(root)
            QVBoxLayout(self)
            self.measured = 0

        def sizeHint(self):
            self.measured += 1
            return QSize(100, 40)

    root = QWidget()
    left, right = Branch(root), Branch(root)
    list(prepare_steps(root, deferred_layout=right))
    assert left.measured and not right.measured
    list(prepare_steps(root, branch=right))
    assert right.measured
    counts = left.measured, right.measured
    list(prepare_steps(root))
    assert (left.measured, right.measured) == counts
    app.sendEvent(left, QEvent(QEvent.Type.LayoutRequest))
    list(prepare_steps(root))
    assert left.measured > counts[0] and right.measured == counts[1]
    root.deleteLater()
