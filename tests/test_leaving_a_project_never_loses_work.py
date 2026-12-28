"""關視窗、開別的工程之前的「保存／不保存／取消」：保存了才走、取消就原封不動、不保存才丟掉，而且只丟這個視窗自己的備份。"""
import threading
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QApplication

from tests.test_studio_manual_save import _Page, drain
from twobyteasr.diagnostics.save_trace import SaveTrace
from twobyteasr.projects import project_read_cache, studio_project
from twobyteasr.projects.autosave_deadline import AutosaveDeadline
from twobyteasr.projects.persistence_queue import SaveRequest, queue_for
from twobyteasr.projects.project_dirty_guard import DirtyGuardChoice, ProjectDirtyGuard, nested_navigation_pending
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, load_project, save_autosave_revision, save_project, session_autosave_path
from twobyteasr.projects.studio_runtime_state import state_for
from twobyteasr.projects.studio_save import capture_manual_save
from twobyteasr.timeline.studio_commands import SetCueFieldsCommand

APP = QApplication.instance() or QApplication([])
SAVE, DISCARD, CANCEL = DirtyGuardChoice.SAVE, DirtyGuardChoice.DISCARD, DirtyGuardChoice.CANCEL


class Desk:
    """一個開著工程的視窗，加上會記下問了什麼的對話框。"""
    def __init__(self, folder):
        project = SubtitleProject(StudioMedia("", duration_ms=9000, display_name="我的片"), cues=[StudioCue(f"c{number}", number * 1000, number * 1000 + 900, f"第{number}句") for number in range(3)])
        path = save_project(project, folder / "片.2byteproj")
        self.page = _Page(load_project(path), path)
        self.page._autosave_session_id = "this"
        self.page._autosave_generation = 1
        self.page.project_path = path
        state_for(self.page.project)
        self.guard, self.asked, self.left = ProjectDirtyGuard(self.page), [], []

    def edit(self, text="改過", number=0):
        self.page.undo_stack.push(SetCueFieldsCommand(self.page.project, f"c{number}", {"text": text}, text))

    def leave(self, *answers):
        """和正式流程一樣：存完之後再走一次同樣的關卡。"""
        answers = list(answers)

        def ask(action):
            self.asked.append(action)
            return answers.pop(0)

        def go():
            if self.guard.confirm("打开其他工程", choice_provider=ask, on_saved=go):
                self.left.append(True)
        go()
        return self

    def backup(self, session, text):
        revision = capture_manual_save(self.page, self.page.project, 9)
        path, _ = save_autosave_revision(revision, self.page.project_path, session_id=session)
        return path

    @property
    def file(self):
        return [cue.text for cue in load_project(self.page.project_path).cues]


@pytest.fixture
def desk(tmp_path):
    made = Desk(tmp_path)
    yield made
    drain(made.page)
    made.page.deleteLater()
    APP.processEvents()


def test_nothing_is_asked_when_nothing_changed(desk):
    assert desk.leave().left == [True] and desk.asked == []
    desk.edit()
    desk.page.undo_stack.undo()
    assert desk.leave().left == [True, True] and desk.asked == []
    assert ProjectDirtyGuard(SimpleNamespace(project=None)).confirm("退出应用")


def test_saving_first_and_only_then_leaving(desk, monkeypatch):
    go, write = threading.Event(), studio_project._atomic_json_blob_write
    monkeypatch.setattr(studio_project, "_atomic_json_blob_write", lambda path, content: (go.wait(5), write(path, content))[1])
    desk.edit("要留下")
    desk.leave(SAVE)
    assert desk.left == [] and desk.asked == ["打开其他工程"]                              # 還沒寫完，不能走
    go.set()
    drain(desk.page)
    APP.processEvents()
    assert desk.left == [True] and len(desk.asked) == 1 and desk.file[0] == "要留下"


def test_a_change_made_while_saving_is_asked_about_too(desk, monkeypatch):
    go, write = threading.Event(), studio_project._atomic_json_blob_write
    monkeypatch.setattr(studio_project, "_atomic_json_blob_write", lambda path, content: (go.wait(5), write(path, content))[1])
    desk.edit("第一次")
    desk.leave(SAVE, CANCEL)
    desk.edit("存檔途中又改")
    go.set()
    drain(desk.page)
    APP.processEvents()
    assert desk.left == [] and len(desk.asked) == 2 and desk.file[0] == "第一次" and desk.page.project.cues[0].text == "存檔途中又改"


def test_when_saving_fails_the_window_stays(desk, monkeypatch):
    monkeypatch.setattr(studio_project, "_atomic_json_blob_write", lambda *_: (_ for _ in ()).throw(OSError("磁碟已滿")))
    desk.edit("還在記憶體")
    desk.leave(SAVE)
    drain(desk.page)
    APP.processEvents()
    assert desk.left == [] and desk.guard.is_dirty() and desk.page.project.cues[0].text == "還在記憶體"


def test_cancel_changes_nothing(desk):
    desk.edit("留著")
    backup = desk.backup("this", "留著")
    before = backup.read_bytes()
    desk.page._autosave_deadline.mark_dirty(1.0)
    desk.page._autosave_timer.start(60_000)
    desk.leave(CANCEL)
    assert desk.left == [] and backup.read_bytes() == before and desk.guard.is_dirty() and desk.page.undo_stack.count() == 1
    assert desk.page._autosave_deadline.dirty_since == 1.0 and desk.page._autosave_timer.isActive() and desk.file[0] == "第0句"


def test_not_saving_throws_away_only_this_windows_backup(desk):
    desk.edit("不要了")
    mine, other = desk.backup("this", "不要了"), desk.backup("another", "別的視窗")
    assert mine != other and mine == session_autosave_path(desk.page.project.project_id, desk.page.project_path, "this")
    desk.page._autosave_deadline.mark_dirty(1.0)
    desk.page._autosave_timer.start(60_000)
    desk.leave(DISCARD)
    assert desk.left == [True] and not mine.exists() and other.exists() and desk.file[0] == "第0句"
    assert desk.page._autosave_deadline.dirty_since is None and not desk.page._autosave_timer.isActive()


@pytest.mark.parametrize("case", ["the one that was opened", "changed since", "already confirmed", "gone"])
def test_the_backup_this_window_was_opened_from(desk, case):
    """開啟時自動還原了較新的備份；說「不保存」就把那一份也丟掉，但別的程式後來寫的不能丟。"""
    desk.edit("還原的")
    source = desk.backup("older", "還原的")
    stamp = studio_project.autosave_effective_mtime_ns(source)
    desk.page.project._loaded_recovery_source = (source, project_read_cache.identity(source), stamp)
    desk.page._recovered_autosave_pending = case != "already confirmed"
    if case == "changed since":
        source.write_bytes(source.read_bytes() + b" ")
    if case == "gone":
        source.unlink()
    desk.leave(DISCARD)
    assert desk.left == [True] and source.exists() is (case in ("changed since", "already confirmed"))


def test_a_restored_backup_counts_as_unsaved(desk):
    desk.page._recovered_autosave_pending = True
    assert desk.leave(SAVE).asked and desk.left == []
    drain(desk.page)
    APP.processEvents()
    assert desk.left == [True] and not desk.page._recovered_autosave_pending


@pytest.mark.parametrize("session, thrown", [("this", True), ("another", False)])
def test_a_backup_being_written_does_not_come_back(desk, monkeypatch, session, thrown):
    """按「不保存」的那一刻，備份正好在寫。"""
    desk.edit("不要了")
    request = SaveRequest("recovery", capture_manual_save(desk.page, desk.page.project, 1), desk.page.project_path, SaveTrace(), session_id=session)
    queue = queue_for(desk.page)
    queue.active = request
    monkeypatch.setattr(type(queue), "busy", property(lambda self: False))
    desk.leave(DISCARD)
    assert request.discarded.is_set() is thrown
    queue.active = None


def test_leaving_waits_for_a_save_that_is_running(desk, monkeypatch):
    go, write = threading.Event(), studio_project._atomic_json_blob_write
    monkeypatch.setattr(studio_project, "_atomic_json_blob_write", lambda path, content: (go.wait(5), write(path, content))[1])
    desk.edit("正在存")
    desk.page.save()
    desk.leave()
    assert desk.left == [] and desk.asked == []
    go.set()
    drain(desk.page)
    APP.processEvents()
    assert desk.left == [True] and desk.asked == [] and desk.file[0] == "正在存"


class Editor:
    def __init__(self, pending):
        self.pending, self.cancelled, self.cue_id = pending, 0, ""

    def has_pending_changes(self):
        return self.pending

    def cancel(self):
        self.pending, self.cancelled = False, self.cancelled + 1


def test_words_still_being_typed_count_as_unsaved(desk):
    assert not desk.guard.is_dirty()
    desk.page._list_inline_editor = Editor(True)
    assert desk.guard.is_dirty() and desk.leave(CANCEL).left == [] and desk.page._list_inline_editor.pending
    assert desk.leave(DISCARD).left == [True] and desk.page._list_inline_editor.cancelled == 1
    assert not desk.guard.is_dirty()
    desk.page._draft_recovery = SimpleNamespace(snapshot=lambda: {"text": "半句"})
    assert desk.guard.is_dirty()
    desk.page._draft_recovery = SimpleNamespace(snapshot=lambda: None)
    closed = []
    desk.page._canvas_editor, desk.page._cancel_canvas_inline_edit = object(), lambda: closed.append(True)
    desk.edit("畫面上打的字")
    assert desk.leave(DISCARD).left[-1] is True and closed == [True]
    desk.page._canvas_editor = None


# ---------------------------------------------------------------- 開著的巢狀片段

class Nest:
    def __init__(self, desk, *, writes, closes=True):
        self.desk, self.writes, self.closes, self.finished = desk, writes, closes, False

    def close(self):
        if self.closes:
            if self.writes:
                self.desk.edit("巢狀裡改的")
            self.finished = True
        return self.closes


def test_an_open_nested_clip_is_put_back_first(desk):
    done, plain, busy = Nest(desk, writes=True), Nest(desk, writes=False), Nest(desk, writes=False, closes=False)
    done.finished = True
    desk.page._nested_editors = {"done": done, "plain": plain}
    assert nested_navigation_pending(desk.page) and desk.leave().left == [True] and plain.finished and desk.asked == []
    assert not nested_navigation_pending(desk.page) and desk.page.project.cues[0].text == "第0句"
    desk.page._nested_editors = {"busy": busy}
    assert desk.leave().left == [True] and desk.asked == [] and nested_navigation_pending(desk.page)
    desk.page._nested_editors = {"new": Nest(desk, writes=True)}
    desk.leave(CANCEL)
    assert desk.left == [True] and len(desk.asked) == 1 and nested_navigation_pending(desk.page)       # 改動還沒決定，下一次仍要問
    desk.leave(SAVE)
    drain(desk.page)
    APP.processEvents()
    assert desk.left == [True, True] and desk.file[0] == "巢狀裡改的" and not nested_navigation_pending(desk.page)


# ---------------------------------------------------------------- 自動備份什麼時候寫

def test_a_backup_is_written_soon_after_a_pause_and_never_later_than_the_limit():
    deadline = AutosaveDeadline()
    assert not deadline.due(1e9) and deadline.mark_dirty(100.0) == 3.0
    assert not deadline.due(102.9) and deadline.due(103.0)
    for second in range(101, 130):
        assert deadline.mark_dirty(float(second)) == min(3.0, 130.0 - second) and not deadline.due(second)
    assert deadline.due(130.0)
    deadline.mark_succeeded()
    assert not deadline.due(1e9) and deadline.dirty_since is None


def test_a_failed_backup_is_tried_again_soon():
    deadline = AutosaveDeadline()
    deadline.mark_dirty(100.0)
    deadline.mark_started()
    assert deadline.mark_failed(104.0) == 5.0 and not deadline.saving and deadline.dirty_since == 100.0 and deadline.due(107.0)
    fresh = AutosaveDeadline()
    assert fresh.mark_failed(50.0) == 5.0 and fresh.due(53.0)


@pytest.mark.parametrize("interval, idle, expected", [(60, None, (60.0, 3.0)), (1, None, (5.0, 3.0)), (10, 20, (10.0, 10.0)), (30, 0, (30.0, 0.1)), (30, 2, (30.0, 2.0))])
def test_the_chosen_time_between_backups(interval, idle, expected):
    deadline = AutosaveDeadline()
    deadline.configure(interval, idle)
    assert (deadline.interval_seconds, deadline.idle_seconds) == expected
