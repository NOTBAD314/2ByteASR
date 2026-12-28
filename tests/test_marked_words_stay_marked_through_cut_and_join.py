"""譯文裡標了粗體、顏色的字：字幕合併、切開、再合回去之後，標的還是同一批字；譯文一個字都不丟；復原後工程和原來完全一樣。"""
import copy
import itertools

import pytest

import subtitle_core  # noqa: F401
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
from twobyteasr.subtitle_rules.subtitle_translation import records_of, set_manual
from twobyteasr.timeline.studio_commands import merge_cues_command, split_cue_command

LINES = [("今天", "Today", [(0, 2)], [(0, 1)]), ("我们去", "we go", [(3, 5)], [(1, 3)]), ("打怪吧", "fighting", [(0, 8)], []), ("別的", "other", [(1, 3)], [(0, 2)])]


def make(order=range(4), lines=LINES):
    cues = [StudioCue(f"c{index}", index * 1000, index * 1000 + 900, lines[index][0]) for index in order]
    project = SubtitleProject(media=StudioMedia("", duration_ms=9000), cues=cues)
    project.validate()
    for cue in project.cues:
        _text, translated, marks, own = lines[int(cue.id[1:])]
        if translated:
            set_manual(project, cue.id, translated)
        cue.appearance_override = {"text_marks": [dict(start=a, end=b, color="#ff0000") for a, b in own], "translation": {"text_marks": [dict(start=a, end=b, bold=True) for a, b in marks]}}
    project.validate()
    return project


def everything(project):
    return copy.deepcopy(([vars(cue) for cue in project.cues], project.generation_metadata, project.studio_state))


def marked(text, marks):
    return "".join(char if any(row["start"] <= at < row["end"] for row in marks) else "_" for at, char in enumerate(text))


def shown(project, cue_id):
    cue = next(cue for cue in project.cues if cue.id == cue_id)
    return marked(cue.text, cue.appearance_override.get("text_marks", [])), marked((records_of(project).get(cue_id) or {}).get("text", ""), cue.appearance_override.get("translation", {}).get("text_marks", []))


def test_joining_keeps_every_mark_on_its_own_word():
    project = make()
    before = everything(project)
    command = merge_cues_command(project, ["c2", "c0", "c1"])
    command.redo()
    assert [(cue.id, cue.text) for cue in project.cues] == [("c0", "今天我们去打怪吧"), ("c3", "別的")]
    text = records_of(project)["c0"]["text"]
    assert text.split() == ["Today", "we", "go", "fighting"] and set(records_of(project)) == {"c0", "c3"}
    own, translated = shown(project, "c0")
    assert own == "今__们去___" and translated.replace(" ", "_") == marked(text, [dict(start=0, end=2), dict(start=9, end=11), dict(start=12, end=20)]).replace(" ", "_")
    assert shown(project, "c3") == ("別的", "_th__")
    after = everything(project)
    command.undo()
    assert everything(project) == before
    command.redo()
    assert everything(project) == after


@pytest.mark.parametrize("missing", [{0}, {1}, {2}, {0, 1}, {0, 1, 2}])
def test_joining_lines_of_which_some_have_no_translation(missing):
    lines = [(text, "" if index in missing else translated, [] if index in missing else marks, own) for index, (text, translated, marks, own) in enumerate(LINES)]
    project = make(lines=lines)
    before = everything(project)
    command = merge_cues_command(project, ["c0", "c1", "c2"])
    command.redo()
    record = records_of(project).get("c0") or {}
    assert str(record.get("text") or "").split() == " ".join(lines[index][1] for index in range(3)).split()
    assert [letter for letter in shown(project, "c0")[1] if letter not in "_ "] == [letter for index in range(3) for letter in marked(lines[index][1], [dict(start=a, end=b) for a, b in lines[index][2]]) if letter not in "_ "]
    command.undo()
    assert everything(project) == before


@pytest.mark.parametrize("cue_id, at, left, right", [("c1", 1500, "我们", "去"), ("c1", 1300, "我", "们去"), ("c0", 500, "今", "天")])
def test_cutting_and_joining_again_gives_the_line_back(cue_id, at, left, right):
    project = make()
    before, look = everything(project), shown(project, cue_id)
    whole = records_of(project)[cue_id]["text"]
    cut = split_cue_command(project, cue_id, at, left, right)
    cut.redo()
    parts = [cue for cue in project.cues if cue.text in (left, right)]
    assert [part.text for part in parts] == [left, right] and parts[0].end_ms <= parts[1].start_ms
    texts = [(records_of(project).get(part.id) or {}).get("text", "") for part in parts]
    assert "".join(texts).replace(" ", "") == whole.replace(" ", "") or whole in texts                             # 分得開就分，分不開就整句留著，不會少字
    assert "".join(shown(project, part.id)[0] for part in parts) == look[0]
    others = [everything(project)[0][index] for index, cue in enumerate(project.cues) if cue not in parts]
    assert others == [row for row in before[0] if row["id"] != cue_id]
    join = merge_cues_command(project, [part.id for part in parts])
    join.redo()
    assert shown(project, cue_id) == look and records_of(project)[cue_id]["text"] == whole
    line = next(cue for cue in project.cues if cue.id == cue_id)
    assert (line.start_ms, line.end_ms) == (before[0][int(cue_id[1])]["start_ms"], before[0][int(cue_id[1])]["end_ms"]) and "translation_group" not in line.appearance_override
    join.undo()
    cut.undo()
    assert everything(project) == before


def test_the_translations_follow_the_time_of_the_lines_not_the_order_they_were_picked():
    for picked in itertools.permutations(["c0", "c1", "c2"]):
        project = make()
        merge_cues_command(project, picked).redo()
        assert records_of(project)["c0"]["text"].split() == ["Today", "we", "go", "fighting"]
