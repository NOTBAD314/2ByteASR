"""大工程被某個功能改成一般模式之後，等使用者停手就要自動換回快速模式；內容、復原和正在做的事都不能受影響。"""
import copy
import os
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication

from tests.test_a_quick_edit_equals_the_ordinary_one import written
from tests.test_managed_recognition_project_20261207 import recognised
from twobyteasr.projects import save_changes_dialog
from twobyteasr.projects.document_read import read_cue_by_id
from twobyteasr.projects.studio_project import save_project
from twobyteasr.studio import caption_ownership, studio_video_canvas
from twobyteasr.studio.studio_ui import SubtitleStudioPage
from twobyteasr.timeline.studio_commands import SetCueFieldsCommand
from twobyteasr.timeline.timeline_cue_gesture import CueInterval


@pytest.fixture(scope="module")
def studio(tmp_path_factory):
    app = QApplication.instance() or QApplication([])
    patch = pytest.MonkeyPatch()
    patch.setattr(studio_video_canvas.MpvCanvas, "load", lambda self, *_a, **_k: None)
    patch.setattr(SubtitleStudioPage, "_generate_waveform", lambda *_a, **_k: None)
    patch.setattr(caption_ownership, "REST_MS", 60)
    page = SubtitleStudioPage()
    page.resize(1400, 900)
    page.show()
    page.open_project(save_project(recognised(5, 90), tmp_path_factory.mktemp("large") / "large.2byteproj"))
    app.processEvents()
    yield page
    patch.setattr(save_changes_dialog, "ask_save_changes", lambda *_a, **_k: "discard")
    page.close_page()
    page.deleteLater()
    app.processEvents()
    patch.undo()


def owner(page):
    return vars(page.project)["_formal_owner"]


def wait(until, seconds=20.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end and not until():
        QApplication.processEvents()
        time.sleep(0.005)
    return until()


def rest(seconds):
    wait(lambda: False, seconds)


def borrow(page):
    """舊功能會直接讀整份字幕清單，工程就退回一般模式。"""
    rows = page.project.cues
    assert owner(page).legacy
    return len(rows)


@pytest.fixture
def page(studio):
    page = studio
    page._caption_ownership.bind(page.project)                                                          # 重新計算「太頻繁」的次數
    if owner(page).legacy:
        assert wait(lambda: not owner(page).legacy)
    page._caption_ownership.quick_losses, page._caption_ownership.taken_at = 0, 0.0
    return page


def table(page):
    model = page.cue_model
    return [model.index(row, 0).data(0x0100) for row in range(model.rowCount())]


def test_the_quick_mode_comes_back_by_itself_and_nothing_changed(page):
    before, rows = written(page.project), table(page)
    borrow(page)
    assert wait(lambda: not owner(page).legacy)
    assert written(page.project) == before and table(page) == rows and len(rows) == 90


def test_edits_and_undo_go_on_across_the_change(page):
    def texts():
        return [read_cue_by_id(page.project, key).text for key in ("c20", "c21", "c22")]

    def shown():
        return {row["id"]: row["text"] for row in written(page.project)["cues"]}

    seen, start = [texts()], shown()
    for number, key in enumerate(("c20", "c21", "c22")):
        page.undo_stack.push(SetCueFieldsCommand(page.project, key, {"text": f"第{number}次修改"}, "編輯字幕"))
        seen.append(texts())
        borrow(page)
        assert wait(lambda: not owner(page).legacy)
        assert texts() == seen[-1] and seen[-1][number] == f"第{number}次修改"
    for expected in reversed(seen[:-1]):
        page.undo_stack.undo()
        assert texts() == expected
    assert shown() == start
    for expected in seen[1:]:
        page.undo_stack.redo()
        assert texts() == expected
    for _ in range(3):
        page.undo_stack.undo()
    assert shown() == start


@pytest.mark.parametrize("name", ["_caption_draft", "_canvas_editor", "_caption_split_session", "_text_input_in_progress", "_style_application_busy", "_presentation_hidden"])
def test_it_waits_while_the_user_is_in_the_middle_of_something(page, name, monkeypatch):
    assert not page._caption_ownership._busy()
    before = written(page.project)
    kept = getattr(page, name, None)
    setattr(page, name, object())
    try:
        borrow(page)
        rest(0.5)
        assert owner(page).legacy                                                                        # 還在打字或拖曳，不能換
    finally:
        setattr(page, name, kept)
    assert wait(lambda: not owner(page).legacy)
    assert written(page.project) == before


def test_it_waits_while_a_caption_is_dragged_on_the_timeline(page):
    cue = read_cue_by_id(page.project, "c20")
    page.timeline._timing_preview = {"c20": CueInterval(cue.start_ms + 100, cue.end_ms + 100, cue.speaker_id)}
    borrow(page)
    rest(0.4)
    assert owner(page).legacy
    page.timeline._timing_preview = {}
    assert wait(lambda: not owner(page).legacy)


def test_every_new_edit_starts_the_wait_again(page, monkeypatch):
    monkeypatch.setattr(caption_ownership, "REST_MS", 500)
    borrow(page)
    for number in range(4):
        rest(0.25)
        assert owner(page).legacy
        page.undo_stack.push(SetCueFieldsCommand(page.project, "c30", {"text": f"連續修改{number}"}, "編輯字幕"))
    rest(0.25)
    assert owner(page).legacy and wait(lambda: not owner(page).legacy)
    assert read_cue_by_id(page.project, "c30").text == "連續修改3"


def test_a_feature_that_keeps_taking_it_does_not_cause_endless_switching(page):
    changes = 0
    for _ in range(caption_ownership.THRASH_LIMIT + 3):
        borrow(page)
        if not wait(lambda: not owner(page).legacy, 1.5):
            break
        changes += 1
    assert 2 <= changes <= caption_ownership.THRASH_LIMIT and owner(page).legacy                       # 停在一般模式，不再來回切換
    before = copy.deepcopy(written(page.project))
    page.undo_stack.push(SetCueFieldsCommand(page.project, "c40", {"text": "一般模式也能改"}, "編輯字幕"))
    page.undo_stack.undo()
    after = written(page.project)
    assert [row["text"] for row in after["cues"]] == [row["text"] for row in before["cues"]]


def test_a_project_that_was_closed_is_left_alone(page, tmp_path, monkeypatch):
    monkeypatch.setattr(save_changes_dialog, "ask_save_changes", lambda *_a, **_k: "discard")                 # 使用者選「不儲存」
    first = page.project
    borrow(page)
    page.open_project(save_project(recognised(6, 80), tmp_path / "other.2byteproj"))
    QApplication.processEvents()
    rest(0.4)
    assert page.project is not first and vars(first)["_formal_owner"].legacy                             # 換工程之後不再動舊的那份
    assert len(table(page)) == 80 and not owner(page).legacy
    borrow(page)
    assert wait(lambda: not owner(page).legacy)
