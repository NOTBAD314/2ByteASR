"""復原回到操作前、重做回到操作後，每一個值都一樣。

連續拖動會合併成一步：復原要回到拖動之前，重做要到**最後**放開的位置，
而且改別句字幕時不可以併進同一步。
"""
import copy
import dataclasses

import pytest
from PySide6.QtGui import QUndoStack
from PySide6.QtWidgets import QApplication

from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, SubtitleStyle
from twobyteasr.timeline import studio_commands as commands


@pytest.fixture(scope="module", autouse=True)
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def project():
    project = SubtitleProject(
        media=StudioMedia("fixture.mp4", duration_ms=60000),
        cues=[StudioCue(f"cue-{n}", n * 3000, n * 3000 + 2000, f"第{n}句的内容文字") for n in range(4)],
        styles=[SubtitleStyle("default", "Default"), SubtitleStyle("big", "大字", font_size=90)],
        effects={"none": {"name": "none"}},
        generation_metadata={"translations": {"cue-0": "first"}})
    project.validate()
    return project


def content(project):
    # 外觀代數只給畫面判斷要不要重畫，不是使用者的資料。
    cues = [{key: value for key, value in dataclasses.asdict(cue).items() if key != "appearance_generation"}
            for cue in project.cues]
    return copy.deepcopy((cues, [dataclasses.asdict(style) for style in project.styles], project.effects,
                          project.style_recipes, project.generation_metadata.get("translations"),
                          project.studio_state.get("manual_caption_text")))


def drag(project, cue_ids, size):
    """樣式面板拖動一次字號：樣式、特效、配方與每句的設定一起換。"""
    styles = copy.deepcopy(project.styles)
    styles[1].font_size = float(size)
    return commands.SetCuesPresentationCommand(
        project, cue_ids, style_id="big", effect_id=f"effect-{size}", styles=styles,
        effects={**copy.deepcopy(project.effects), f"effect-{size}": {"name": str(size)}},
        style_recipes={"big": {"name": f"配方 {size}"}}, appearance_override={"font_size": float(size)},
        transform_overrides={cue_id: {"position_x": float(size)} for cue_id in cue_ids}, text="字号")


def type_text(project, cue_id, text):
    return commands.SetCueFieldsCommand(project, cue_id, {"text": text}, "编辑字幕")


def translate(project, cue_id, text):
    return commands.SetCueTranslationCommand(project, cue_id, text)


SERIES = {
    "style drag": (drag, ["cue-0", "cue-1"], (91, 95, 104)),
    "typing": (type_text, "cue-1", ("新", "新的", "新的字")),
    "translation": (translate, "cue-0", ("a", "ab", "abc")),
}


@pytest.mark.parametrize("name", SERIES)
def test_one_continuous_change_is_one_step_with_the_last_value(project, name):
    stack, before = QUndoStack(), content(project)
    make, target, values = SERIES[name]
    states = []
    for value in values:
        stack.push(make(project, target, value))
        states.append(content(project))
    assert len({repr(state) for state in states}) == 3
    assert stack.count() == 1
    stack.undo()
    assert content(project) == before
    stack.redo()
    assert content(project) == states[-1]


ANOTHER = {
    "style of other captions": (lambda p: drag(p, ["cue-0"], 91), lambda p: drag(p, ["cue-2"], 97)),
    "style of more captions": (lambda p: drag(p, ["cue-0"], 91), lambda p: drag(p, ["cue-0", "cue-2"], 97)),
    "text of another caption": (lambda p: type_text(p, "cue-1", "新"), lambda p: type_text(p, "cue-2", "新的")),
    "translation of another caption": (lambda p: translate(p, "cue-0", "a"), lambda p: translate(p, "cue-1", "b")),
}


@pytest.mark.parametrize("name", ANOTHER)
def test_a_change_elsewhere_is_its_own_step(project, name):
    stack, states = QUndoStack(), [content(project)]
    for make in ANOTHER[name]:
        stack.push(make(project))
        states.append(content(project))
    assert stack.count() == 2
    stack.undo()
    assert content(project) == states[1]
    stack.undo()
    assert content(project) == states[0]
    stack.redo()
    stack.redo()
    assert content(project) == states[2]


SINGLE = {
    "split": lambda p: commands.split_cue_command(p, "cue-1", 4000, "第1句", "的内容文字"),
    "delete": lambda p: commands.delete_cues_command(p, {"cue-1", "cue-2"}),
    "merge": lambda p: commands.merge_cues_command(p, ["cue-1", "cue-2"]),
    "timing": lambda p: commands.SetCueFieldsCommand(p, "cue-1", {"start_ms": 3200, "end_ms": 4700}, "时间"),
    "start only": lambda p: commands.SetCueFieldsCommand(p, "cue-1", {"start_ms": 3200}, "时间"),
    "end only": lambda p: commands.SetCueFieldsCommand(p, "cue-1", {"end_ms": 4700}, "时间"),
}


@pytest.mark.parametrize("name", SINGLE)
def test_undo_and_redo_return_every_value(project, name):
    stack, before = QUndoStack(), content(project)
    stack.push(SINGLE[name](project))
    after = content(project)
    assert after != before
    stack.undo()
    assert content(project) == before
    stack.redo()
    assert content(project) == after


@pytest.mark.parametrize("change, expected", [
    ({"start_ms": 3200}, (3200, 5000)), ({"end_ms": 4700}, (3000, 4700)),
    ({"start_ms": 3200, "end_ms": 4700}, (3200, 4700))])
def test_moving_one_edge_leaves_the_other(project, change, expected):
    commands.SetCueFieldsCommand(project, "cue-1", change, "时间").redo()
    assert (project.cues[1].start_ms, project.cues[1].end_ms) == expected
    assert [(cue.start_ms, cue.end_ms) for cue in project.cues if cue.id != "cue-1"] == [
        (0, 2000), (6000, 8000), (9000, 11000)]
