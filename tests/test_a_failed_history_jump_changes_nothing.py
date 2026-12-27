"""在操作歷史裡跳轉、復原或重做一次跳轉失敗時：字幕、目前步驟、復原清單都要留在原地，並說出原因。

Qt 會吞掉 ``redo()`` 和 ``undo()`` 裡的錯誤，照樣把這一步算進復原清單。以前歷史因此移到了目標那一步，
字幕卻沒有跟著變，存檔再打開後仍然對不上。
"""
import copy
import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication, QLabel

from tests.test_history_returns_to_every_step import content as whole_content
from tests.test_history_returns_to_every_step import head, recording, workspace
from twobyteasr.projects.studio_project import load_project, save_project
from twobyteasr.studio import history_drawer_ui as history
from twobyteasr.timeline import studio_commands as commands


@pytest.fixture(scope="module", autouse=True)
def app():
    return QApplication.instance() or QApplication([])


def content(project):
    return whole_content(copy.deepcopy(project))


def edit(stack, project, key, text):
    stack.push(commands.SetCueFieldsCommand(project, key, {"text": text}, "字幕"))
    return head(project)


@pytest.fixture
def edited():
    """三步都做過，其中最後一步復原了，所以還可以重做。"""
    project = recording()
    page, stack = workspace(project)
    page.undo_stack = stack
    steps = [edit(stack, project, f"c{n}", f"改過的第{n}句") for n in (3, 4, 5)]
    stack.undo()
    assert head(project) == steps[1] and stack.canRedo()
    return page, stack, project, steps


class Unreadable(list):
    def __iter__(self):
        raise RuntimeError("寫到一半失敗")


@pytest.fixture
def broken(monkeypatch):
    """跳轉已經開始寫進工程，途中才失敗。"""
    real = history._prepare

    def prepare(*args):
        data = real(*args)
        return {**data, "cues": Unreadable(data["cues"])}
    monkeypatch.setattr(history, "_prepare", prepare)


def state(stack, project):
    return head(project), content(project), stack.index(), stack.count(), stack.canRedo(), list(stack.route)


def test_the_project_and_the_history_stay_where_they_were(edited, broken):
    _page, stack, project, steps = edited
    before, journal = state(stack, project), copy.deepcopy(history.journal(project))
    told = []
    stack.travelled.connect(told.append)
    with pytest.raises(RuntimeError, match="寫到一半失敗"):
        stack.checkout(history.ROOT)
    assert state(stack, project) == before and not told
    assert history.same_graph(history.journal(project), journal)

    stack.redo()                                          # 復原掉的那一步還在
    assert head(project) == steps[2] and project.cues[5].text == "改過的第5句"


def test_the_same_jump_works_once_the_cause_is_gone(edited, broken, monkeypatch):
    _page, stack, project, steps = edited
    here = content(project)
    with pytest.raises(RuntimeError):
        stack.checkout(history.ROOT)
    monkeypatch.undo()
    told = []
    stack.travelled.connect(told.append)
    assert stack.checkout(history.ROOT) and len(told) == 1
    start = content(project)
    assert head(project) == history.ROOT and start != here
    for _ in range(2):
        stack.undo()
        assert head(project) == steps[1] and content(project) == here
        stack.redo()
        assert head(project) == history.ROOT and content(project) == start


def test_the_next_edit_after_a_failed_jump_follows_the_step_shown(edited, broken, monkeypatch):
    _page, stack, project, steps = edited
    with pytest.raises(RuntimeError):
        stack.checkout(history.ROOT)
    monkeypatch.undo()
    here = content(project)
    new = edit(stack, project, "c8", "之後再改一句")
    assert history.journal(project)["nodes"][new]["parent"] == steps[1]
    assert stack.checkout(steps[1]) and content(project) == here


def test_a_project_saved_after_a_failed_jump_still_matches_its_history(edited, broken, monkeypatch, tmp_path):
    _page, stack, project, steps = edited
    with pytest.raises(RuntimeError):
        stack.checkout(history.ROOT)
    monkeypatch.undo()
    again = load_project(save_project(project, tmp_path / "work.2byteproj"))
    assert head(again) == steps[1] and again.cues[4].text == "改過的第4句"
    _page, stack = workspace(again)
    assert stack.checkout(history.ROOT) and again.cues[4].text != "改過的第4句"


@pytest.mark.parametrize("error", [ValueError("识别证据附件损坏"), PermissionError("附件被另一個程式占用"), TypeError("無法備份")])
def test_the_history_window_says_why_and_keeps_the_mark_on_the_current_step(edited, monkeypatch, error):
    page, stack, project, steps = edited

    def refuse(*_args):
        raise error
    monkeypatch.setattr(history, "_apply", refuse)
    drawer = history.HistoryDrawer(page)
    row = next(i for i, (key, _delta) in enumerate(drawer.entries) if key == history.ROOT)
    drawer.rows.setCurrentRow(row)
    drawer.jump()
    assert str(error) in drawer.info.text()
    marked = [key for i, (key, _delta) in enumerate(drawer.entries) if drawer.rows.item(i).text().startswith("●")]
    assert marked == [steps[1]] == [head(project)]


# ---- 跳轉之後的復原與重做 ---------------------------------------------------------

@pytest.fixture(params=["undo", "redo"])
def after_a_jump(edited, request):
    """跳到開頭以後要復原，或復原以後要重做；傳回 (page, stack, project, 要做的動作, 做完應該在哪一步)。"""
    page, stack, project, steps = edited
    page.save_state = QLabel("已保存")
    stack.checkout(history.ROOT)
    if request.param == "redo":
        stack.undo()
    return page, stack, project, getattr(stack, request.param), steps[1] if request.param == "undo" else history.ROOT


def test_a_jump_that_cannot_be_undone_or_redone_stays_where_it_is(after_a_jump, monkeypatch):
    page, stack, project, move, goal = after_a_jump
    before, told = state(stack, project), []
    stack.travelled.connect(told.append)
    real = history._prepare
    monkeypatch.setattr(history, "_prepare", lambda *args: {**real(*args), "cues": Unreadable()})
    for _ in range(2):                                    # 再按一次也一樣，不會跳過這一步
        with pytest.raises(RuntimeError, match="寫到一半失敗"):
            move()
        assert state(stack, project) == before and not told
    assert "寫到一半失敗" in page.save_state.text()

    monkeypatch.undo()
    move()
    assert head(project) == goal and len(told) == 1


def test_a_caption_changed_outside_the_history_is_not_overwritten(after_a_jump):
    """最常見的原因：字幕在歷史之外變了，歷史拒絕蓋掉它。"""
    page, stack, project, move, goal = after_a_jump
    recorded, project.cues[3].text = project.cues[3].text, "歷史不知道的改動"
    before = state(stack, project)
    with pytest.raises(ValueError, match="已在历史之外改变"):
        move()
    assert state(stack, project) == before and project.cues[3].text == "歷史不知道的改動"
    assert "已在历史之外改变" in page.save_state.text() and "已在历史之外改变" in page.save_state.toolTip()

    project.cues[3].text = recorded
    move()
    assert head(project) == goal


def test_each_undo_and_redo_of_a_jump_replays_it_once(edited, monkeypatch):
    page, stack, project, steps = edited
    stack.checkout(history.ROOT)
    start, calls, real = content(project), [], history._apply
    monkeypatch.setattr(history, "_apply", lambda *args: (calls.append(1), real(*args)))
    for turn in range(1, 4):
        stack.undo()
        assert head(project) == steps[1] and len(calls) == turn * 2 - 1
        stack.redo()
        assert head(project) == history.ROOT and content(project) == start and len(calls) == turn * 2
