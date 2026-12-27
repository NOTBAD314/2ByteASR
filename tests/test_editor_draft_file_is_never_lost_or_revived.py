"""打字草稿檔：新的一份寫好之後才刪舊的；使用者已經放棄的草稿不能又冒出來。"""
import json
import os
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QDialog, QPlainTextEdit, QPushButton, QWidget

from twobyteasr.projects import editor_recovery
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
from twobyteasr.studio.caption_editor import CaptionEditTarget
from twobyteasr.subtitle_rules.subtitle_translation import container_target, set_manual


def snapshot(folder, text="打到一半", previous=None):
    valid = threading.Event()
    valid.set()
    return dict(valid=valid, path=str(folder / "now.json"), previous_file=previous and str(previous), revision=1,
                payload=dict(version=1, project_id="p", cue_id="c", base_text="", text=text, saved_at=1.0))


def test_a_draft_is_written_and_replaces_the_previous_one(tmp_path):
    old = tmp_path / "old.json"
    old.write_text("{}", "utf-8")
    assert editor_recovery.persist_snapshot(snapshot(tmp_path, previous=old), tmp_path / "auto.2byteproj")
    kept = json.loads((tmp_path / "now.json").read_text("utf-8"))
    assert kept["text"] == "打到一半" and kept["autosave"] == str(tmp_path / "auto.2byteproj")
    assert not old.exists()


def test_a_given_up_draft_is_not_written(tmp_path):
    draft = snapshot(tmp_path)
    draft["valid"].clear()
    assert not editor_recovery.persist_snapshot(draft, "")
    assert not list(tmp_path.iterdir())


def test_a_draft_given_up_while_it_was_being_written_does_not_come_back(tmp_path, monkeypatch):
    draft, write = snapshot(tmp_path), editor_recovery.write_draft

    def slow_write(path, payload):
        write(path, payload)
        draft["valid"].clear()
    monkeypatch.setattr(editor_recovery, "write_draft", slow_write)
    assert not editor_recovery.persist_snapshot(draft, "")
    assert not (tmp_path / "now.json").exists()


def test_when_the_new_draft_cannot_be_written_the_old_one_stays(tmp_path, monkeypatch):
    old = tmp_path / "old.json"
    old.write_text("{}", "utf-8")

    def full_disk(*_args):
        raise OSError("disk full")
    monkeypatch.setattr(editor_recovery, "write_draft", full_disk)
    try:
        editor_recovery.persist_snapshot(snapshot(tmp_path, previous=old), "")
    except OSError:
        pass
    assert old.exists()


# ---- 重新打開工程後：找到草稿、給使用者看、放回編輯框 ---------------------------------

@pytest.fixture
def drafts(tmp_path, monkeypatch):
    root = tmp_path / "editor-drafts"
    monkeypatch.setattr(editor_recovery, "draft_root", lambda: root)
    return root


def saved(root, name, **fields):
    row = dict(version=1, project_id="p", project_path="/工程/a.2byteproj", cue_id="c", base_text="原句", text="改到一半的句子", position=4,
               anchor=2, target=None, saved_at=1.0, autosave="")
    editor_recovery.write_draft(root / f"{name}.json", {**row, **fields})


def test_only_usable_drafts_of_this_project_are_found_newest_first(drafts):
    assert editor_recovery.candidates("p") == []
    for number, name in enumerate(("old", "newest", "middle")):
        saved(drafts, name, saved_at=[1, 30, 20][number], text=name)
    saved(drafts, "other", project_id="another", saved_at=99)
    saved(drafts, "future", version=2, saved_at=99)
    (drafts / "broken.json").write_bytes(b"{ half")
    (drafts / "huge.json").write_text(json.dumps(dict(version=1, project_id="p", text="長" * 600_000, saved_at=99)), "utf-8")
    assert [row["text"] for row in editor_recovery.candidates("p")] == ["newest", "middle", "old"]
    assert len(editor_recovery.candidates()) == 4 and all(Path(row["_file"]).is_file() for row in editor_recovery.candidates())


def test_old_drafts_are_cleaned_up_but_the_recent_ones_stay(drafts):
    for number in range(70):
        saved(drafts, f"d{number}", saved_at=number)
        os.utime(drafts / f"d{number}.json", (1000 + number, 1000 + number))
    saved(drafts, "now", saved_at=999)
    left = {path.stem for path in drafts.glob("*.json")}
    assert "now" in left and len(left) == 64 and {f"d{n}" for n in range(8, 70)} <= left and "d0" not in left


class Editing(QWidget):
    """工作室頁面裡和草稿有關的部分；編輯框與字幕是真的。"""

    def __init__(self, project, path="/工程/a.2byteproj"):
        super().__init__()
        self.project, self.project_path = project, path
        self._cue_lookup = {cue.id: cue for cue in project.cues}
        self.subtitle_edit_input, self._canvas_editor, self._caption_draft = QPlainTextEdit(self), None, None
        self._draft_recovery = self.selected_cue_id = None
        self._project_view_state, self.shown = "open", []

    def select_cue(self, key):
        self.selected_cue_id = key

    def _open_caption_editor(self, key, layer):
        self._canvas_editor = self.subtitle_edit_input
        self._caption_draft = SimpleNamespace(target=target(key, layer))
        self.subtitle_edit_input.setPlainText(self._caption_draft.target.read(self.project))


def target(key, layer):
    return CaptionEditTarget("p", key, "S00", layer, "zh-Hans", "original")


@pytest.fixture
def page():
    app = QApplication.instance() or QApplication([])
    project = SubtitleProject(StudioMedia("a.mp4", duration_ms=9000), cues=[StudioCue("c", 0, 1000, "原句"), StudioCue("d", 2000, 3000, "別句")])
    project.project_id = "p"
    project.validate()
    yield Editing(project)
    app.processEvents()


def test_a_draft_goes_back_into_the_editor_with_its_cursor_and_not_into_the_project(drafts, page):
    saved(drafts, "one")
    row, = editor_recovery.candidates("p")
    assert editor_recovery.restore_into_editor(page, row)
    cursor = page.subtitle_edit_input.textCursor()
    assert page.selected_cue_id == "c" and page.subtitle_edit_input.toPlainText() == "改到一半的句子"
    assert (cursor.anchor(), cursor.position()) == (2, 4)
    assert page.project.cues[0].text == "原句", "使用者確認之前不可以寫進工程"
    assert Path(row["_file"]).is_file(), "新的草稿寫好之前，舊的要留著"


def test_a_translation_draft_returns_to_the_translation(drafts, page):
    set_manual(page.project, "c", "舊的譯文")
    assert container_target(page.project) == "zh-Hans"
    saved(drafts, "one", base_text="舊的譯文", text="譯到一半", target=vars(target("c", "translation")))
    row, = editor_recovery.candidates("p")
    assert editor_recovery.restore_into_editor(page, row)
    assert page._caption_draft.target.layer == "translation" and page.subtitle_edit_input.toPlainText() == "譯到一半"
    page._canvas_editor = page._caption_draft = None
    page.subtitle_edit_input.clear()
    set_manual(page.project, "c", "已經換了別的譯文")
    assert not editor_recovery.restore_into_editor(page, row) and page.subtitle_edit_input.toPlainText() == ""


@pytest.mark.parametrize("problem", ["another project", "caption gone", "caption changed since"])
def test_a_draft_that_no_longer_fits_is_not_put_anywhere(drafts, page, problem):
    saved(drafts, "one")
    row, = editor_recovery.candidates("p")
    if problem == "another project":
        page.project.project_id = "q"
    elif problem == "caption gone":
        page._cue_lookup.pop("c")
    else:
        page.project.cues[0].text = "後來改成這樣"
    assert not editor_recovery.restore_into_editor(page, row)
    assert page._canvas_editor is None and page.selected_cue_id is None and Path(row["_file"]).is_file()


@pytest.mark.parametrize("anchor, position, expected", [(0, 999, (0, 7)), (-5, 3, (0, 3))])
def test_a_cursor_outside_the_text_is_moved_inside(drafts, page, anchor, position, expected):
    saved(drafts, "one", anchor=anchor, position=position)
    assert editor_recovery.restore_into_editor(page, editor_recovery.candidates("p")[0])
    cursor = page.subtitle_edit_input.textCursor()
    assert (cursor.anchor(), cursor.position()) == expected


def test_each_draft_is_offered_once_and_only_when_the_project_is_ready(drafts, page, monkeypatch):
    monkeypatch.setattr(editor_recovery, "show_draft", lambda _page, row: page.shown.append(row["text"]))
    saved(drafts, "mine", text="這個工程的", saved_at=5)
    saved(drafts, "older", text="更早的", saved_at=4)
    saved(drafts, "copy", text="同一工程的另一個檔案", project_path="/工程/副本.2byteproj", saved_at=9)
    recovery = editor_recovery.DraftRecovery(page)
    page._readiness = SimpleNamespace(ready=False)
    recovery.offer()
    assert page.shown == [] and recovery.offer_timer.isActive(), "還在載入：等一下再問"
    page._readiness.ready, page._project_view_state = True, "opening"
    recovery.offer()
    assert page.shown == []
    page._project_view_state = "open"
    for _ in range(4):
        recovery.offer()
    assert page.shown == ["這個工程的", "更早的"]
    page._close_requested = True
    editor_recovery.DraftRecovery(page).offer()
    assert len(page.shown) == 2


@pytest.mark.parametrize("button, kept, text", [("恢复到编辑框", True, "改到一半的句子"), ("删除这份草稿", False, "")])
def test_the_question_does_what_its_buttons_say(drafts, page, button, kept, text):
    saved(drafts, "one")
    row, = editor_recovery.candidates("p")

    def press():
        dialog = page.findChild(QDialog)
        assert dialog.findChild(QPlainTextEdit).toPlainText() == "改到一半的句子"
        next(b for b in dialog.findChildren(QPushButton) if b.text() == button).click()
        QTimer.singleShot(0, dialog.reject)
    QTimer.singleShot(0, press)
    editor_recovery.show_draft(page, row)
    assert Path(row["_file"]).is_file() is kept and page.subtitle_edit_input.toPlainText() == text
