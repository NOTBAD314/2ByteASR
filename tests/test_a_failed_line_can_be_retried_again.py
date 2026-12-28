"""「只重試沒成功的」有一句又失敗時：成功的留下，失敗的那一句之後還能再試，不會被當成「已被編輯」。"""
from types import SimpleNamespace

import pytest
from PySide6.QtGui import QUndoStack
from PySide6.QtWidgets import QApplication

from twobyteasr.app.stage_retry_commit import commit_unit_result
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, load_project, save_project
from twobyteasr.recognition.processing_recovery import KEY, capture_unit


@pytest.fixture(scope="module", autouse=True)
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def studio(tmp_path):
    project = SubtitleProject(StudioMedia("source.mp4", duration_ms=9000), cues=[
        StudioCue(name, index * 3000, index * 3000 + 3000, f"{name}上半句{name}下半句") for index, name in enumerate("abc")],
        generation_metadata={"job_id": "task-1"}, studio_state={"ai_sentence_refine": {"failed_cue_ids": ["a", "b", "c"]}})
    project.validate()
    path = save_project(project, tmp_path / "live.2byteproj")
    return SimpleNamespace(session=SimpleNamespace(project=project, undo_stack=QUndoStack()), project_path=path,
                           _changed=lambda: None)


def halves(project, name):
    """斷句重試成功時送回來的兩句。"""
    cue = next(cue for cue in project.cues if cue.id == name)
    middle = (cue.start_ms + cue.end_ms) // 2
    return [dict(id=f"{name}-1", start_ms=cue.start_ms, end_ms=middle, text=f"{name}上半句"),
            dict(id=f"{name}-2", start_ms=middle, end_ms=cue.end_ms, text=f"{name}下半句")]


def answer(project, unit, *, done, failed):
    """這一輪做完的樣子：`done` 的句子有新斷句，`failed` 的沒有。"""
    result = {**unit, "status": "failed" if failed else "completed", "failed_cue_ids": failed, "retryable": True,
              "replacements": {name: halves(project, name) for name in done}}
    return result


def test_the_rest_can_be_retried_until_all_are_done(studio):
    project, report = studio.session.project, {"job_id": "task-1"}
    unit = dict(key="grouping:1", stage="grouping", project_id=project.project_id, cue_ids=["a", "b", "c"], capture_by_id=True)
    unit["input"] = capture_unit(project, unit)
    first = commit_unit_result(studio, report, answer(project, unit, done=["a"], failed=["b", "c"]))
    assert [cue.text for cue in project.cues] == ["a上半句", "a下半句", "b上半句b下半句", "c上半句c下半句"]
    assert first["cue_ids"] == ["b", "c"] and first["completed_cue_ids"] == ["a"]
    assert project.studio_state["ai_sentence_refine"] == {"failed_cue_ids": ["b", "c"], "last_status": "partial"}
    # 關掉再開：剩下的兩句照樣能送出，而且只送這兩句。
    saved = load_project(studio.project_path)
    remaining = saved.generation_metadata[KEY]["units"]["grouping:1"]
    assert [part["cue_id"] for part in remaining["input"]["parts"]] == ["b", "c"]
    second = commit_unit_result(studio, report, answer(project, remaining, done=["b"], failed=["c"]))
    third = commit_unit_result(studio, report, answer(project, second, done=["c"], failed=[]))
    assert third["completed_cue_ids"] == ["a", "b", "c"]
    assert [cue.text for cue in project.cues] == [f"{name}{half}半句" for name in "abc" for half in "上下"]
    assert project.studio_state["ai_sentence_refine"] == {"failed_cue_ids": [], "last_status": "completed"}
    for _ in range(3):
        studio.session.undo_stack.undo()
    assert [cue.id for cue in project.cues] == ["a", "b", "c"]


def test_a_line_edited_meanwhile_is_left_alone(studio):
    project = studio.session.project
    unit = dict(key="grouping:1", stage="grouping", project_id=project.project_id, cue_ids=["a", "b", "c"], capture_by_id=True)
    unit["input"] = capture_unit(project, unit)
    remaining = commit_unit_result(studio, {"job_id": "task-1"}, answer(project, unit, done=["a"], failed=["b", "c"]))
    late = answer(project, remaining, done=["b"], failed=["c"])
    next(cue for cue in project.cues if cue.id == "b").text = "人工改過"
    with pytest.raises(ValueError, match="编辑"):
        commit_unit_result(studio, {"job_id": "task-1"}, late)
    assert [cue.text for cue in project.cues][2:] == ["人工改過", "c上半句c下半句"]
