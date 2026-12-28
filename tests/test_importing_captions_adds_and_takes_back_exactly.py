"""匯入字幕檔、拖動多句字幕：加進來的東西完整，原本的內容一個都不少；復原後每一句、順序和選取都和原來一樣。"""
import copy
import random
from dataclasses import asdict

import pytest
from PySide6.QtGui import QUndoStack
from PySide6.QtWidgets import QApplication

from tests.test_subtitle_import_tracks import contents, srt
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject
from twobyteasr.projects.studio_runtime_state import state_for
from twobyteasr.projects.subtitle_import import IMPORT_KEY, prepare_import
from twobyteasr.timeline.subtitle_import_command import ImportSubtitlesCommand
from twobyteasr.timeline.timeline_cue_gesture import CueInterval, preview_intervals


@pytest.fixture(scope="module", autouse=True)
def app():
    yield QApplication.instance() or QApplication([])


def film():
    """甲乙交錯的八句，已有自訂的軌道順序和選取。"""
    project = SubtitleProject(StudioMedia(""), render_settings={"_cue_domain": "timeline"}, edit_sequence={"empty_timeline": True},
                              speakers=[StudioSpeaker("A", "甲"), StudioSpeaker("B", "乙")],
                              cues=[StudioCue(f"c{i}", i * 1000, i * 1000 + 800, f"第{i}句", "AB"[i % 2]) for i in range(8)])
    project.studio_state["speaker_track_order"] = ["B", "A"]
    state_for(project).selected_cue_id = "c5"
    return project


def whole(project):
    return copy.deepcopy(dict(cues=[asdict(cue) for cue in project.cues], people=[asdict(row) for row in project.speakers], order=project.studio_state.get("speaker_track_order"),
                              imported=project.generation_metadata.get(IMPORT_KEY), selected=state_for(project).selected_cue_id))


def test_an_import_adds_every_line_and_undo_takes_back_only_those(tmp_path):
    project, stack = film(), QUndoStack()
    before = whole(project)
    plan = prepare_import(project, [srt(tmp_path, "S00zh", "第一份"), srt(tmp_path, "S01it", "seconda")])
    assert len(plan.cues) == 2 and not plan.failures
    stack.push(ImportSubtitlesCommand(project, plan))
    after = whole(project)
    assert [row for row in after["cues"] if row["id"].startswith("c") and row["id"] in {f"c{i}" for i in range(8)}] == before["cues"] and len(after["cues"]) == 10
    assert {row["text"] for row in after["cues"][8:]} == {"第一份", "seconda"}
    assert after["order"][:2] == ["B", "A"] and set(after["order"]) == {row["id"] for row in after["people"]} and len(after["order"]) == 4
    assert after["selected"] == plan.cues[0].id
    stack.undo()
    assert whole(project) == before
    stack.redo()
    assert whole(project) == after


def test_replacing_a_track_gives_every_line_back_in_its_place(tmp_path):
    project, stack = film(), QUndoStack()
    first = prepare_import(project, [srt(tmp_path, "S00zh", "原本匯入的")])
    stack.push(ImportSubtitlesCommand(project, first))
    track = first.speakers[0].id
    mine = StudioCue("mine", 2500, 2900, "手動加在這一軌", track)
    mine.validate()
    project.cues.insert(3, mine)                                                                              # 不在最後一句，才看得出位置有沒有還原
    before = whole(project)
    second = prepare_import(project, [srt(tmp_path, "S00zh", "新的一份")], replace_track_id=track)
    stack.push(ImportSubtitlesCommand(project, second))
    now = [cue.text for cue in project.cues]
    assert "新的一份" in now and "原本匯入的" not in now and "手動加在這一軌" not in now
    assert [cue.id for cue in project.cues if cue.speaker_id in "AB"] == [f"c{i}" for i in range(8)]
    stack.undo()
    assert {**whole(project), "selected": None} == {**before, "selected": None}
    assert [cue.id for cue in project.cues][3] == "mine"


@pytest.mark.parametrize("damage", [
    lambda project, plan: setattr(plan.cues[0], "id", "c3"), lambda project, plan: setattr(plan.cues[1], "id", plan.cues[0].id),
    lambda project, plan: setattr(plan.speakers[0], "id", "A"), lambda project, plan: plan.cues.clear(),
], ids=["same-as-ours", "same-twice", "same-person", "nothing"])
def test_an_import_that_would_mix_things_up_is_refused(tmp_path, damage):
    project = film()
    before = whole(project)
    plan = prepare_import(project, [srt(tmp_path, "S00zh", "第一份"), srt(tmp_path, "S01it", "seconda")])
    damage(project, plan)
    with pytest.raises(ValueError):
        ImportSubtitlesCommand(project, plan)
    assert whole(project) == before


def test_a_failed_import_leaves_the_project_as_it_was(tmp_path):
    project = film()
    before = whole(project)
    plan = prepare_import(project, [srt(tmp_path, "S00zh", "第一份")])
    command = ImportSubtitlesCommand(project, plan)
    command.plan.cues[0].end_ms = command.plan.cues[0].start_ms - 500                                       # 壞的時間要到寫入時才發現
    with pytest.raises(ValueError):
        command.redo()
    assert whole(project) == before and contents(project)


# --- 一起拖動多句 -----------------------------------------------------------

def rows(*items):
    return {f"k{i}": CueInterval(start, end, who) for i, (start, end, who) in enumerate(items)}


GROUP = rows((300, 900, "A"), (1000, 1200, "B"), (1500, 1900, "A"))


@pytest.mark.parametrize("mode, delta, expected", [
    ("move", 250, [(550, 1150), (1250, 1450), (1750, 2150)]), ("move", -900, [(0, 600), (700, 900), (1200, 1600)]),
    ("left", 100, [(400, 900), (1100, 1200), (1600, 1900)]), ("left", 900, [(450, 900), (1150, 1200), (1650, 1900)]), ("left", -900, [(0, 900), (700, 1200), (1200, 1900)]),
    ("right", 100, [(300, 1000), (1000, 1300), (1500, 2000)]), ("right", -900, [(300, 750), (1000, 1050), (1500, 1750)]),
])
def test_every_chosen_line_moves_by_the_same_amount_as_far_as_all_can(mode, delta, expected):
    shown = preview_intervals(GROUP, "k1", mode, delta)
    assert [(row.start_ms, row.end_ms) for row in shown.values()] == expected
    assert [row.speaker_id for row in shown.values()] == ["A", "B", "A"]


@pytest.mark.parametrize("seed", range(4))
def test_no_line_ever_leaves_the_film_or_becomes_too_short(seed):
    pick = random.Random(seed)
    for _ in range(300):
        group = {}
        for number in range(pick.randint(1, 6)):
            start = pick.randint(0, 3000)
            group[f"k{number}"] = CueInterval(start, start + pick.randint(50, 900), pick.choice("AB"))
        mode, delta = pick.choice(["move", "left", "right"]), pick.randint(-3000, 3000)
        shown = preview_intervals(group, "k0", mode, delta)
        used = {(new.start_ms - old.start_ms, new.end_ms - old.end_ms) for old, new in zip(group.values(), shown.values())}
        assert list(shown) == list(group) and len(used) == 1                                             # 相對間隔不變
        assert all(row.start_ms >= 0 and row.end_ms - row.start_ms >= 50 for row in shown.values())
        (left, right), = used
        assert (mode == "move" and left == right) or (mode == "left" and right == 0) or (mode == "right" and left == 0)
        asked = left if mode != "right" else right
        assert asked == delta or abs(asked) < abs(delta) or asked * delta <= 0


def test_a_line_nobody_chose_or_that_is_gone_moves_nothing():
    assert preview_intervals({}, "k0", "move", 100) == {} == preview_intervals(GROUP, "不存在", "move", 100)


def test_dragging_to_another_track():
    one = rows((300, 900, "A"))
    assert preview_intervals(one, "k0", "move", 10, target_speaker="B")["k0"] == CueInterval(310, 910, "B")
    assert preview_intervals(one, "k0", "left", 10, target_speaker="B")["k0"].speaker_id == "A"                 # 拉邊緣不會換軌
    several = preview_intervals(GROUP, "k0", "move", 10, target_speaker="B", speaker_rows=("A", "B", "C"))
    assert [row.speaker_id for row in several.values()] == ["B", "C", "B"] and [row.start_ms for row in several.values()] == [310, 1010, 1510]
    for blocked in (dict(speaker_rows=("A", "B")), dict(speaker_rows=("A", "B", "C"), locked_speakers=("C",)), dict(speaker_rows=())):
        kept = preview_intervals(GROUP, "k0", "move", 10, target_speaker="B", **blocked)
        assert [row.speaker_id for row in kept.values()] == ["A", "B", "A"] and [row.start_ms for row in kept.values()] == [310, 1010, 1510]
