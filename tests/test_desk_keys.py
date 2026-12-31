import json
import os
from pathlib import Path

import pytest
from PySide6.QtGui import QInputMethodEvent
from PySide6.QtWidgets import QApplication, QInputDialog

from twobyteasr.studio import shortcut_registry as reg
from twobyteasr.studio.studio_shortcuts import ShortcutSettingsPanel


@pytest.mark.parametrize("embedded", [False, True])
def test_save_preview_switch_restore_and_ime(tmp_path, monkeypatch, embedded):
    app = QApplication.instance() or QApplication([])
    settings = tmp_path / "settings.json"
    monkeypatch.setattr(reg, "settings_path", lambda: settings)
    data = {"other": 12, "shortcuts": {"future": "F12", "trim_start": "Ctrl+Alt+F11"}}
    settings.write_text(json.dumps(data), "utf8")
    before = settings.read_bytes()
    opts = dict(embedded=True, scopes=tuple(reg.SCOPE_LABELS), incremental=True) if embedded else {}
    panel = ShortcutSettingsPanel(reg.current_values(), **opts)
    original = panel.values()
    assert original["trim_start"] == "Ctrl+Alt+F11"
    bar = panel.profiles
    panel._apply_bindings({"trim_start": "Ctrl+Alt+F10"})
    monkeypatch.setattr(QInputDialog, "getText", lambda *args: ("我的剪辑", True))
    bar.save_as.click()
    assert not bar.store("我的剪辑")
    panel._apply_bindings(original)
    bar.choice.setCurrentText("我的剪辑")
    assert "F10" in bar.preview.toPlainText() and "F11" in bar.preview.toPlainText()
    assert panel.values() == original
    bar.apply.click()
    assert panel.values()["trim_start"] == "Ctrl+Alt+F10"
    assert settings.read_bytes() == before
    assert {k:v for k,v in original.items() if v in ("Ctrl+C","Ctrl+V")} == {
        k:v for k,v in panel.values().items() if v in ("Ctrl+C","Ctrl+V")}
    if embedded:
        from types import SimpleNamespace
        from twobyteasr.app.application_settings_ui import ApplicationSettingsDialog
        owner = SimpleNamespace(shortcut_panel=panel, _shortcut_saved=original)
        assert ApplicationSettingsDialog._save_shortcuts(owner)
    else:
        bar.before_save()
        reg.save_values(panel.values())
    assert reg.current_values()["trim_start"] == "Ctrl+Alt+F10"
    assert reg.read_stored()["future"] == "F12"
    assert json.loads(settings.read_text("utf8"))["other"] == 12
    next_panel = ShortcutSettingsPanel(reg.current_values(), **opts)
    next_panel.profiles.choice.setCurrentIndex(1)
    next_panel.profiles.apply.click()
    assert next_panel.values() == original
    app.sendEvent(next_panel.search, QInputMethodEvent("tu", []))
    event = QInputMethodEvent()
    event.setCommitString("兔")
    app.sendEvent(next_panel.search, event)
    assert next_panel.search.text() == "兔" and next_panel.values() == original
    next_panel._apply_bindings(dict(trim_start=original["trim_end"]))
    assert not next_panel.profiles.store("冲突")
    assert next_panel.has_blocking_conflicts()
    if root := os.getenv("DESK_PROBE"):
        (Path(root) / "keys.json").write_text(json.dumps(dict(original=original["trim_start"],
            applied=reg.current_values()["trim_start"], restored=original["trim_start"], ime=next_panel.search.text())), "utf8")
    panel.deleteLater()
    next_panel.deleteLater()


def test_corrupt_or_changed_profile_never_replaces_keys(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(reg, "settings_path", lambda: tmp_path / "settings.json")
    panel = ShortcutSettingsPanel(reg.current_values())
    bar = panel.profiles
    original = panel.values()
    assert bar.store("A")
    panel._apply_bindings(dict(trim_start="Ctrl+Alt+F10"))
    bar.choice.setCurrentText("A")
    assert bar.apply.isEnabled()
    path = tmp_path / "shortcut-profiles.json"
    data = json.loads(path.read_text("utf8"))
    data["named"]["A"]["bindings"]["trim_start"] = original["trim_end"]
    path.write_text(json.dumps(data), "utf8")
    bar.apply.click()
    assert panel.values()["trim_start"] == "Ctrl+Alt+F10"
    assert not bar.apply.isEnabled()
    path.write_text("{", "utf8")
    assert not bar.store("B")
    assert path.read_text("utf8") == "{"
    panel.deleteLater()

def test_drawer_owner_installs_and_can_restore_saved_keys(tmp_path, monkeypatch):
    from twobyteasr.studio.studio_ui import SubtitleStudioPage

    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(reg, "settings_path", lambda: tmp_path / "keys.json")
    # Keep unrelated background QC and its child processes out of this UI test.
    monkeypatch.setattr(SubtitleStudioPage, "_refresh_review_risks", lambda *args, **kwargs: None)
    sink = tmp_path / "private-sink"
    sink.touch()
    monkeypatch.setattr(os, "devnull", str(sink))
    page = SubtitleStudioPage()
    try:
        page._show_shortcut_settings()
        editor = page._shortcut_settings_panel
        old = editor.values()
        editor._apply_bindings(dict(trim_start="Ctrl+Alt+F10"))
        assert editor.profiles.store("剪片")
        editor._apply_bindings(old)
        editor.profiles.choice.setCurrentText("剪片")
        editor.profiles.apply.click()
        editor._save_button.click()
        assert page._shortcut_values["trim_start"] == "Ctrl+Alt+F10"
        page._show_shortcut_settings()
        editor = page._shortcut_settings_panel
        editor.profiles.choice.setCurrentIndex(1)
        editor.profiles.apply.click()
        editor._save_button.click()
        assert page._shortcut_values["trim_start"] == old["trim_start"]
    finally:
        page.close_page()
        page.close()
        page.deleteLater()
