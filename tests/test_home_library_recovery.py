import json
import os
import time
from types import SimpleNamespace

import pytest

from twobyteasr.projects import studio_project as sp
from twobyteasr.storage.studio_settings import protect_studio_settings, update_settings


def test_backup_survives_directory_loss(tmp_path):
    path = tmp_path / "SubtitleStudioPreview" / "settings.json"
    path.parent.mkdir()
    path.write_text('{"studio_preferences":{"reduce_motion":false},"unknown":42}')
    protect_studio_settings(path)
    assert (tmp_path / "settings-backup/studio.json").read_bytes() == path.read_bytes()
    update_settings(path, lambda p: p.update(recent_projects=["one"]))
    before = path.read_bytes()
    path.parent.rename(tmp_path / "old")
    protect_studio_settings(path)
    assert path.read_bytes() == before
    path.parent.rename(tmp_path / "old2")
    update_settings(path, lambda p: p.update(extra=123))
    assert json.loads(path.read_bytes()) == dict(json.loads(before), extra=123)
    before = path.read_bytes()
    path.write_bytes(b"broken")
    protect_studio_settings(path)
    assert path.read_bytes() == b"broken"
    assert (tmp_path / "settings-backup/studio.json").read_bytes() == before


def test_index_and_snapshot_filter(tmp_path, monkeypatch):
    from twobyteasr.app.recent_project_checks import library_recents
    monkeypatch.setattr(sp, "project_library_root", lambda: tmp_path / "Projects")
    monkeypatch.setattr(sp, "studio_settings_path", lambda: tmp_path / "settings.json")
    path = tmp_path / "elsewhere.2byteproj"
    path.write_text("{}")
    sp.save_library_index({str(path): {}, str(tmp_path / "missing.2byteproj"): {}})
    for name in ("backups/a.2byteproj", "a.previous.2byteproj"):
        copy = sp.project_library_root() / name
        copy.parent.mkdir(parents=True, exist_ok=True)
        copy.write_text("{}")
    for number, data in enumerate((b"invalid", b"[]", b"{", b"{}broken")):
        (sp.project_library_root() / f"bad-{number}.2byteproj").write_bytes(data)
    assert [r["path"] for r in library_recents()] == [str(path)]


@pytest.mark.parametrize("built", [False, True])
def test_home_recovery(tmp_path, monkeypatch, built):
    from PySide6.QtWidgets import QApplication, QWidget, QLabel, QVBoxLayout
    from PySide6.QtTest import QTest
    from twobyteasr.app import application_settings
    from twobyteasr.app.ui import MainWindow
    from twobyteasr.app.home_studio_entry import RecentProjectHero, RecentProjectList, StudioEntryCard
    app = QApplication.instance() or QApplication([])
    root = tmp_path / "Projects"
    settings = tmp_path / "SubtitleStudioPreview/settings.json"
    monkeypatch.setattr(sp, "studio_settings_path", lambda: settings)
    monkeypatch.setattr(application_settings, "studio_settings_path", lambda: settings)
    monkeypatch.setattr(sp, "project_library_root", lambda: root)
    if built:
        update_settings(settings, lambda p: p.update(recent_projects=[]))
    for i in range(169):
        path = root / str(169-i) / "project.2byteproj"
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps({"studio_state": {"project_name": f"工程 {i}"}}))
        os.utime(path, (1700000000+i,)*2)

    class Window(QWidget):
        _refresh_studio_entry_card = MainWindow._refresh_studio_entry_card
        _loading_recent_entries = MainWindow._loading_recent_entries

        def built_page(self, name):
            return SimpleNamespace(_recent_records_unchecked=lambda: []) if built else None

        def _request_missing_home_covers(self, records, studio):
            pass

    win = Window()
    card = win.studio_entry_card = StudioEntryCard(win)
    QVBoxLayout(win).addWidget(card)
    layout = QVBoxLayout(card)
    win.studio_entry_recent = QLabel()
    win.studio_recent_hero = RecentProjectHero()
    win.studio_recent_list = RecentProjectList()
    for w in (win.studio_entry_recent, win.studio_recent_hero, win.studio_recent_list):
        layout.addWidget(w)
    win.resize(440, 580)
    win.show()
    try:
        win._refresh_studio_entry_card()
        deadline = time.monotonic() + 5
        while not win.studio_recent_hero.entry and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(.01)
        QTest.qWait(160)
        assert win.studio_recent_hero.entry["name"] == "工程 168"
        # The row starts with the one the cover shows (it has the ring), then the ones before it.
        assert [entry["name"] for entry in win.studio_recent_list.entries[:2]] == ["工程 168", "工程 167"]
        assert len(win._loading_recent_entries()) == 12
        assert settings.exists() == built
        if os.environ.get("RECOVERY_SCREEN"):
            assert app.platformName() == "windows" and win.windowHandle().isExposed()
            assert win.grab().save(os.environ["RECOVERY_SCREEN"])
        application_settings.clear_recent_project_metadata()
        win._refresh_studio_entry_card()
        QTest.qWait(100)
        assert not win.studio_recent_hero.entry
    finally:
        win.close()
        win.deleteLater()
        app.processEvents()
