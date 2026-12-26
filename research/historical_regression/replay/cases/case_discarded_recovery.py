"""R13: 「不保存」 after two crashes brings back the older crash the next time the project is opened.

Each editor session writes its own recovery file. The one of the first crash stays on disk when the project is
recovered from it; the second session then writes another. 「不保存」 removes the newest only, so the next start finds the
older one, sees that it is newer than the project file, and restores it without asking.

Runs the real page; a crash is imitated by putting the recovery folder back as it was before the page was closed.
"""
import os
import time

import pytest

try:
    from twobyteasr.projects.project_dirty_guard import DirtyGuardChoice, ProjectDirtyGuard
    from twobyteasr.projects.studio_project import (StudioCue, StudioMedia, SubtitleProject, recoverable_autosave,
                                                    save_project)
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
except ImportError:
    pytest.skip("HRM: 此版沒有自動還原", allow_module_level=True)

from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication


@pytest.fixture
def studio(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    project = SubtitleProject(media=StudioMedia("", duration_ms=9000), cues=[StudioCue("a", 0, 1000, "正式檔")])
    project.validate()
    path = save_project(project, tmp_path / "work.2byteproj")
    os.utime(path, (time.time() - 3600,) * 2)

    def opened():
        page = SubtitleStudioPage()
        for name in ("_generate_waveform", "_generate_project_waveforms"):
            if hasattr(page, name):
                monkeypatch.setattr(page, name, lambda *_a, **_k: None)
        ready = []
        try:
            page.open_project(path, on_ready=lambda *_a: ready.append(True))
        except TypeError:
            page.open_project(path)
        for _ in range(400):
            app.processEvents()
            if page.project is not None and page.project.cues:
                break
            QTest.qWait(10)
        return page

    def closed(page):
        page.close_page()
        page.deleteLater()
        app.processEvents()

    def crash(page, text, age):
        """Edit, let the recovery file be written, and lose the process."""
        assert page.cue_controller.set_text("a", text)
        target = page.flush_autosave()
        assert target is not None and target.is_file()
        kept = {f: (f.read_bytes(), f.stat().st_mtime) for f in target.parent.iterdir() if f.is_file()}
        closed(page)
        for f in target.parent.iterdir():
            if f.is_file() and f not in kept:
                f.unlink()
        for f, (data, written) in kept.items():
            f.write_bytes(data)
            stamp = time.time() - age if written > time.time() - 30 else written
            os.utime(f, (stamp, stamp))
    return path, opened, closed, crash


def discard(page):
    assert ProjectDirtyGuard(page).confirm("離開", choice_provider=lambda _action: DirtyGuardChoice.DISCARD)


def text(page):
    return page.project.cues[0].text


def test_discard_after_one_crash(studio):
    path, opened, closed, crash = studio
    crash(opened(), "第一次當掉前", 600)
    page = opened()
    if text(page) != "第一次當掉前":
        closed(page)
        pytest.skip("HRM: 此版不會自動還原")
    discard(page)
    closed(page)
    page = opened()
    shown = text(page)
    closed(page)
    assert shown == "正式檔"


def test_discard_after_two_crashes(studio):
    path, opened, closed, crash = studio
    crash(opened(), "第一次當掉前", 600)
    page = opened()
    if text(page) != "第一次當掉前":
        closed(page)
        pytest.skip("HRM: 此版不會自動還原")
    crash(page, "第二次當掉前", 60)
    page = opened()
    assert text(page) == "第二次當掉前"
    discard(page)
    closed(page)
    left = recoverable_autosave(path)
    page = opened()
    shown = text(page)
    closed(page)
    assert shown == "正式檔", f"選了不保存，下次開啟卻還原成：{shown}（{left.name if left else ''}）"
