"""按儲存、繼續改、復原、磁碟偶爾寫不進去——任意順序之後：檔案是最後一次存成功的版本，畫面說「已保存」時檔案就一定和現在一樣，每次儲存都有回音。"""
import json
import os
import random
import threading
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QApplication

from tests.test_studio_manual_save import _Page, drain
from twobyteasr.projects import persistence_queue, studio_project
from twobyteasr.projects.persistence_queue import SaveRequest, queue_for
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, load_project, recoverable_autosave, save_project
from twobyteasr.projects.studio_runtime_state import state_for
from twobyteasr.projects.studio_save import capture_manual_save
from twobyteasr.timeline.studio_commands import SetCueFieldsCommand

APP = QApplication.instance() or QApplication([])


def Text(page, number, text):
    return SetCueFieldsCommand(page.project, f"c{number}", {"text": text}, text)


@pytest.fixture
def page(tmp_path):
    project = SubtitleProject(StudioMedia("", duration_ms=9000), cues=[StudioCue(f"c{number}", number * 1000, number * 1000 + 900, f"第{number}句") for number in range(3)])
    state_for(project)
    made = _Page(project, save_project(project, tmp_path / "片.2byteproj"))
    yield made
    drain(made)
    made.deleteLater()
    APP.processEvents()


def texts(project):
    return [cue.text for cue in project.cues]


def saved(page):
    return texts(load_project(page.session.project_path))


@pytest.mark.parametrize("seed", range(12))
def test_whatever_order_the_file_is_the_last_saved_version(page, monkeypatch, seed):
    rng = random.Random(seed)
    write, trouble = studio_project._atomic_json_blob_write, []

    def sometimes(path, content):
        if trouble and str(path) == str(page.session.project_path):
            trouble.pop()
            raise OSError("磁碟已滿")
        return write(path, content)
    monkeypatch.setattr(studio_project, "_atomic_json_blob_write", sometimes)
    on_disk, asked, answers = saved(page), {}, []
    for step in range(60):
        action = rng.choice(["edit", "edit", "edit", "undo", "redo", "save", "save", "wait", "trouble", "recovery"])
        if action == "edit":
            page.undo_stack.push(Text(page, rng.randrange(3), f"改{step}"))
        elif action in ("undo", "redo"):
            getattr(page.undo_stack, action)()
        elif action == "save":
            asked[step] = texts(page.project)
            page.project_controller.save(on_finished=lambda path, error, step=step: answers.append((step, path, error)), message_box_fn=lambda *_: None)
        elif action == "recovery":
            revision = capture_manual_save(page, page.project, step)
            from twobyteasr.diagnostics.save_trace import SaveTrace
            queue_for(page).submit(SaveRequest("recovery", revision, page.session.project_path, SaveTrace(), session_id=f"s{seed}"), lambda outcome: None)
        elif action == "trouble" and not queue_for(page).busy:
            trouble[:] = [1]
        else:
            drain(page)
            done = [step for step, _, error in answers if error is None]
            on_disk = asked[done[-1]] if done else on_disk
            assert saved(page) == on_disk
            if page.undo_stack.isClean() and page.save_state.text() == "已保存":
                assert on_disk == texts(page.project)
        if rng.random() < 0.3:
            APP.processEvents()
    trouble.clear()
    drain(page)
    page.save()
    drain(page)
    assert saved(page) == texts(page.project) and page.undo_stack.isClean() and page.save_state.text() == "已保存"
    assert sorted(step for step, _, _ in answers) == sorted(asked)                          # 每一次都有一個回音，不多也不少
    assert all((path is None) == (error is not None) or error is None for _, path, error in answers)
    assert recoverable_autosave(page.session.project_path) is None                          # 較舊的自動備份不會跑出來取代它
    assert not queue_for(page).busy and not page._manual_save_in_progress


def test_a_save_that_failed_is_said_and_can_be_tried_again(page, monkeypatch):
    before = saved(page)
    page.undo_stack.push(Text(page, 0, "新的"))
    write = studio_project._atomic_json_blob_write
    monkeypatch.setattr(studio_project, "_atomic_json_blob_write", lambda *_: (_ for _ in ()).throw(OSError("磁碟已滿")))
    page.save()
    drain(page)
    assert "保存失败" in page.save_state.text() and not page.undo_stack.isClean() and page.scheduled and saved(page) == before
    monkeypatch.setattr(studio_project, "_atomic_json_blob_write", write)
    page.save()
    drain(page)
    assert saved(page)[0] == "新的" and page.undo_stack.isClean()


def test_the_window_knows_a_real_save_is_running(page, monkeypatch):
    """關閉視窗、開別的工程前會看這個狀態；自動備份不算。"""
    go, started = threading.Event(), threading.Event()
    write = studio_project._atomic_json_blob_write

    def held(path, content):
        started.set()
        go.wait(5)
        return write(path, content)
    monkeypatch.setattr(studio_project, "_atomic_json_blob_write", held)
    queue = queue_for(page)
    assert not queue.busy and not queue.saving_formal
    page.save()
    assert started.wait(3) and queue.busy and queue.saving_formal and page._manual_save_in_progress
    go.set()
    drain(page)
    assert not queue.busy and not queue.saving_formal and not page._manual_save_in_progress
    from twobyteasr.diagnostics.save_trace import SaveTrace
    monkeypatch.setattr(persistence_queue, "save_autosave_revision", lambda *a, **k: (go.wait(5), started.set(), (page.session.project_path, {}))[2])
    go.clear()
    page.undo_stack.push(Text(page, 1, "備份"))
    queue.submit(SaveRequest("recovery", capture_manual_save(page, page.project, 1), page.session.project_path, SaveTrace(), session_id="s"), lambda outcome: None)
    assert queue.busy and not queue.saving_formal and not page._manual_save_in_progress
    page.save()                                                                             # 備份還在寫，正式儲存排在後面
    assert queue.saving_formal and page._manual_save_in_progress
    go.set()
    drain(page)
    assert saved(page)[1] == "備份"


# ---------------------------------------------------------------- AI 整理過的句子有沒有真的進到檔案

def refined(page, ids, status="applied"):
    traces = []
    page._studio_trace = lambda name, **values: traces.append((name, values))
    page._refine_task = SimpleNamespace(task_id="任務", saved_output_ids=set())
    page.project.studio_state["ai_sentence_refine"] = {"task_id": "任務", "range_results": [{"status": status, "output_ids": ids}, {"status": "failed", "output_ids": ["c2"]}]}
    page.project.studio_state["zzz_later"] = {"x": 1}
    return page._refine_task, traces


def test_refined_lines_are_reported_as_saved_once_they_are_in_the_file(page):
    task, traces = refined(page, ["c0", "c1"])
    page.undo_stack.push(Text(page, 0, "AI 整理後"))
    page.save()
    drain(page)
    assert task.saved_output_ids == {"c0", "c1"} and saved(page)[0] == "AI 整理後"
    assert [(name, values["verified"], values["output_ids"]) for name, values in traces] == [("SentenceRefineSaved", True, ["c0", "c1"])]
    page.undo_stack.push(Text(page, 1, "之後又改"))
    page.save()
    drain(page)
    assert traces[-1][1]["verified"] is True and task.saved_output_ids == {"c0", "c1"}


@pytest.mark.parametrize("harm", ["other words", "other time", "line lost", "note lost"])
def test_lines_missing_from_the_file_are_not_called_saved(page, harm):
    task, traces = refined(page, ["c0", "c1"])
    task.saved_output_ids = {"c0", "c1"}

    def writer(project, path):
        if harm == "other words":
            project.cues[0].text = "舊的"
        elif harm == "other time":
            project.cues[1].end_ms -= 10
        elif harm == "line lost":
            del project.cues[1]
        else:
            project.studio_state.pop("ai_sentence_refine")
        return save_project(project, path)
    page.project_controller.save(save_project_fn=writer, message_box_fn=lambda *_: None)
    drain(page)
    assert traces and traces[-1][1]["verified"] is False and traces[-1][1]["output_ids"] == [] and task.saved_output_ids == set()


@pytest.mark.parametrize("ids, status", [([], "applied"), (["c0"], "failed")])
def test_nothing_is_claimed_when_nothing_was_applied(page, ids, status):
    task, traces = refined(page, ids, status)
    page.save()
    drain(page)
    assert traces == [] and task.saved_output_ids == set()


def test_only_a_newer_backup_forces_the_file_to_be_written_again(page):
    page.undo_stack.push(Text(page, 0, "一"))
    page.save()
    drain(page)
    path, identity = page.session.project_path, persistence_queue.file_identity(page.session.project_path)
    revision = capture_manual_save(page, page.project, 5)
    backup, _ = studio_project.save_autosave_revision(revision, path, session_id="other")
    for shift, expected in ((5_000_000_000, True), (-5_000_000_000, False)):
        os.utime(backup, ns=(identity[1] + shift, identity[1] + shift))
        for note in backup.parent.glob(backup.name + "*"):
            os.utime(note, ns=(identity[1] + shift, identity[1] + shift))
        assert persistence_queue.newer_recovery_exists(page.project.project_id, path, identity[1]) is expected, shift
    assert json.loads(path.read_bytes())["cues"][0]["text"] == "一"
