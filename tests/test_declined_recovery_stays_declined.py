"""當機後選了「不保存」，下次打開就是正式存檔的內容，不會跳出更早一次當機留下的版本。

只刪使用者剛拒絕的那一份。更早的檔案留在磁碟上，只是不再自動帶回來；別的視窗後來又寫過的，照舊會帶回來。
當機用「把復原資料夾放回關閉前的樣子」模擬，頁面、存檔、開檔都是真的。
"""
import gc
import json
import os
import time
import uuid
from pathlib import Path

import pytest
from PySide6.QtCore import QEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from twobyteasr.projects import studio_project as sp
from twobyteasr.projects.project_dirty_guard import DirtyGuardChoice, ProjectDirtyGuard
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, recoverable_autosave, save_project
from twobyteasr.projects.studio_revisions import StudioRevisionStore
from twobyteasr.studio.studio_ui import SubtitleStudioPage

HOUR = 3600


class Desk:
    """One project on disk, opened, edited, crashed and closed again and again."""

    def __init__(self, folder, monkeypatch, archive):
        for name in ("_generate_waveform", "_generate_project_waveforms"):
            monkeypatch.setattr(SubtitleStudioPage, name, lambda *_a, **_k: None, raising=False)
        self.app = QApplication.instance() or QApplication([])
        project = SubtitleProject(media=StudioMedia("", duration_ms=9000), cues=[StudioCue("a", 0, 1000, "正式存檔")])
        project.validate()
        self.path = save_project(project, folder / "work.2byteproj")
        if archive:
            (folder / "autosave").mkdir()
        os.utime(self.path, (time.time() - HOUR,) * 2)
        self.age = 1000

    def open(self):
        page = SubtitleStudioPage()
        page.open_project(self.path)
        for _ in range(400):
            self.app.processEvents()
            if page.project is not None and page.project.cues:
                return page
            QTest.qWait(10)
        raise AssertionError("the project did not open")

    def close(self, page):
        page.close_page()
        page.deleteLater()
        self.app.processEvents()
        QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        gc.collect()

    def text(self, page):
        return page.project.cues[0].text

    def shown(self):
        """What the next start shows, left by a clean close without an edit."""
        page = self.open()
        text = self.text(page)
        self.close(page)
        return text

    def write(self, page, text):
        assert page.cue_controller.set_text("a", text)
        written = page.flush_autosave()
        assert written is not None and written.is_file()
        return written

    def crash(self, page, text):
        """Edit, let the recovery file be written, and lose the process."""
        written = self.write(page, text)
        kept = {file: (file.read_bytes(), file.stat().st_mtime_ns) for file in written.parent.iterdir()}
        self.close(page)
        for file in set(written.parent.iterdir()) - set(kept):
            file.unlink()
        self.left_behind(written, kept)
        return written

    def left_behind(self, written, kept):
        """Put the files back that a crash leaves; each crash is 100 seconds younger than the one before."""
        self.age -= 100
        now = time.time_ns() - self.age * 10 ** 9
        for file, (data, at) in kept.items():
            file.write_bytes(data)
            at = now if file.name.startswith(written.stem + ".") else at
            os.utime(file, ns=(at, at))

    def earlier(self, text):
        """The first crash of all, written by what a window writes with, but without building the window.

        Only for the first: a later window starts from the file before it and notes that.
        """
        project = sp.load_project(self.path)
        project.cues[0].text = text
        written, _phases = sp.save_autosave_revision(StudioRevisionStore(project).refresh_persistence(1), self.path, session_id=uuid.uuid4().hex)
        self.left_behind(written, {file: (file.read_bytes(), file.stat().st_mtime_ns) for file in written.parent.iterdir()})
        return written

    def decline(self, page):
        assert ProjectDirtyGuard(page).confirm("離開", choice_provider=lambda _action: DirtyGuardChoice.DISCARD)
        self.close(page)


@pytest.fixture
def desk(request, tmp_path, monkeypatch):
    return Desk(tmp_path, monkeypatch, getattr(request, "param", False))


# Recovery files are in the program's own folder, or next to the project when it has an "autosave" folder.
# Each window takes seconds to build, so the cases are shared out between the two places.
NEXT_TO_THE_PROJECT = pytest.mark.parametrize("desk", [True], indirect=True, ids=["project folder"])


@pytest.mark.parametrize("desk, crashes", [(False, 1), (False, 2), (True, 2), (True, 3), (False, 4)], indirect=["desk"])
def test_the_saved_project_opens_after_declining(desk, crashes):
    files = []
    for number in range(crashes):
        text = f"第{number}次當機前"
        files.append(desk.earlier(text) if number == 0 and crashes > 1 else desk.crash(desk.open(), text))
    page = desk.open()
    assert desk.text(page) == f"第{crashes - 1}次當機前"
    desk.decline(page)
    assert desk.shown() == "正式存檔" and recoverable_autosave(desk.path) is None
    # Only the one that was declined is gone.
    assert [file.is_file() for file in files] == [True] * (crashes - 1) + [False]


def test_declining_after_more_edits_does_the_same(desk):
    first = desk.earlier("第一次")
    second = desk.crash(desk.open(), "第二次")
    page = desk.open()
    own = desk.write(page, "又改了一點")
    desk.decline(page)
    assert desk.shown() == "正式存檔"
    assert (first.is_file(), second.is_file(), own.is_file()) == (True, False, False)


@NEXT_TO_THE_PROJECT
def test_work_after_declining_is_recovered_as_ever(desk):
    desk.crash(desk.open(), "第一次")
    desk.crash(desk.open(), "第二次")
    desk.decline(desk.open())
    desk.crash(desk.open(), "重新開始後")
    assert desk.shown() == "重新開始後"
    desk.decline(desk.open())
    assert desk.shown() == "正式存檔"


def test_without_declining_the_newest_comes_back_every_time(desk):
    desk.earlier("第一次")
    desk.crash(desk.open(), "第二次")
    assert desk.shown() == "第二次"
    page = desk.open()
    assert not ProjectDirtyGuard(page).confirm("離開", choice_provider=lambda _action: DirtyGuardChoice.CANCEL)
    desk.close(page)
    assert desk.shown() == "第二次"


@NEXT_TO_THE_PROJECT
def test_what_another_window_writes_afterwards_still_comes_back(desk):
    first = desk.earlier("第一次")
    desk.crash(desk.open(), "第二次")
    desk.decline(desk.open())
    assert desk.shown() == "正式存檔"
    data = json.loads(first.read_text("utf8"))
    data["cues"][0]["text"] = "另一個視窗後來寫的"
    first.write_text(json.dumps(data, ensure_ascii=False), "utf8")
    assert desk.shown() == "另一個視窗後來寫的"


def test_the_file_of_a_window_that_crashed_on_its_own_is_left_alone(desk):
    """Two windows of the same project: declining the one leaves the other to be recovered."""
    page, other = desk.open(), desk.open()
    stranger = desk.write(other, "另一個視窗")
    held = {file: (file.read_bytes(), time.time_ns() - 950 * 10 ** 9) for file in stranger.parent.iterdir()}
    desk.close(other)
    # A clean close can write a newer overlay. A crash would not have left
    # that extra file on top of the older, independently saved session.
    overlay = sp._autosave_overlay_path(stranger)
    if overlay not in held:
        overlay.unlink(missing_ok=True)
    for file, (data, at) in held.items():
        file.write_bytes(data)
        os.utime(file, ns=(at, at))
    newer = desk.crash(page, "這個視窗")
    assert sp.autosave_effective_mtime_ns(newer) > sp.autosave_effective_mtime_ns(stranger)
    opened = desk.open()
    assert desk.text(opened) == "這個視窗"
    assert opened.project._loaded_recovery_source[0] == newer
    desk.decline(opened)
    assert not newer.exists()
    assert stranger.is_file() and desk.shown() == "另一個視窗"


@NEXT_TO_THE_PROJECT
def test_a_file_that_cannot_be_deleted_does_not_come_back_either(desk, monkeypatch):
    desk.earlier("第一次")
    second = desk.crash(desk.open(), "第二次")
    page = desk.open()
    desk.write(page, "又改了一點")
    unlink = Path.unlink

    def held(self, *args, **kwargs):
        if self == second:
            raise PermissionError(13, "in use", str(self))
        return unlink(self, *args, **kwargs)
    monkeypatch.setattr(Path, "unlink", held)
    desk.decline(page)
    assert second.is_file() and desk.shown() == "正式存檔"


def test_the_answer_ignore_in_the_recovery_window_counts_as_declining(desk, monkeypatch):
    first = desk.earlier("第一次")
    second = desk.crash(desk.open(), "第二次")
    asked = []
    monkeypatch.setattr("twobyteasr.app.application_settings.effective_recovery_policy", lambda _preferences: "ask")
    monkeypatch.setattr(SubtitleStudioPage, "_recovery_choice", lambda _page, file: asked.append(file) or "ignore")
    assert desk.shown() == "正式存檔" and asked == [second]
    assert desk.shown() == "正式存檔" and asked == [second]
    assert first.is_file() and not second.is_file()


def test_the_library_does_not_show_what_was_declined(tmp_path, monkeypatch):
    desk = Desk(tmp_path, monkeypatch, True)
    desk.earlier("第一次")
    desk.crash(desk.open(), "第二次")
    desk.decline(desk.open())
    assert sp._project_autosave_snapshots(desk.path, newer_than_ns=desk.path.stat().st_mtime_ns) == []


def test_a_damaged_note_changes_nothing(desk):
    """Without a readable note about the older file it is offered, as before."""
    first = desk.earlier("第一次")
    first.with_name(first.stem + ".declined.json").write_text("{", "utf8")
    assert desk.shown() == "第一次"
