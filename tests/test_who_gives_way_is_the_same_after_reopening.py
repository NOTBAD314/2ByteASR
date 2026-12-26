"""前一句提早讓位的結果只看目前的字幕：大工程、一般工程、存檔重開都一樣；復原後字幕、讓位和逐字時間都回到原樣。"""
import copy
import json
import re

import pytest

from tests.test_a_quick_edit_equals_the_ordinary_one import app, differences, written  # noqa: F401
from tests.test_managed_recognition_project_20261207 import opened
from tests.test_overlapping_lines_are_handled_the_same_in_a_large_project import changed, edit, film, shortened
from twobyteasr.projects.document_read import read_cue_by_id
from twobyteasr.projects.studio_project import save_project
from twobyteasr.timeline import studio_commands as commands


def step(project, kind, key):
    cue, number = read_cue_by_id(project, key), int(key[1:])
    if kind == "split":
        half = len(cue.text) // 2
        return commands.split_cue_command(project, key, (cue.start_ms + cue.end_ms) // 2, cue.text[:half], cue.text[half:])
    if kind == "several moved":
        return commands.set_cues_timing_offset_command(project, [f"c{n}" for n in range(number, number + 3)], 70)
    if kind == "time typed in":
        return commands.SetCueFieldsCommand(project, key, {"start_ms": cue.start_ms + 70, "end_ms": cue.end_ms + 70}, "時間")
    if kind == "same person":
        other = "S00" if cue.speaker_id == "S01" else "S01"
        return commands.SetCuesFieldsCommand(project, [key, f"c{number + 1}"], {"speaker_id": other})
    if kind == "whole list":
        rows = copy.deepcopy(list(project.cues))
        row = next(row for row in rows if row.id == key)
        row.start_ms, row.end_ms = row.start_ms + 70, row.end_ms + 70
        return commands.ReplaceCuesCommand(project, rows, "整份替換")
    return edit(project, kind, key, 70)


def content(project):
    """切開後的新編號每次不同，依出現順序改成一樣的名字。"""
    names = {}
    text = json.dumps(written(project), ensure_ascii=False, sort_keys=True)
    return json.loads(re.sub(r"(c\d+)-split-[0-9a-f]+", lambda found: names.setdefault(found[0], f"{found[1]} 後半 {len(names)}"), text))


KINDS = ("text", "move", "tail", "track", "delete", "add", "split", "several moved", "time typed in", "same person", "whole list")


@pytest.mark.parametrize("from_studio", [True, False], ids=["studio", "home page"])
@pytest.mark.parametrize("part", ["giving", "taking"])
@pytest.mark.parametrize("kind", KINDS)
def test_an_edit_leaves_what_reopening_would_give(tmp_path, kind, part, from_studio):
    path = save_project(film(from_studio=from_studio), tmp_path / "work.2byteproj")
    quick, plain = opened(path), opened(path, managed=False)
    key = dict(zip(("giving", "taking"), sorted(shortened(quick).items(), key=lambda row: int(row[0][1:]))[3]))[part]
    start, pairs = written(plain), [(project, step(project, kind, key)) for project in (quick, plain)]
    for _again in range(2):
        for _project, command in pairs:
            command.redo()
        assert not differences(content(quick), content(plain))
        again = opened(save_project(plain, tmp_path / "again.2byteproj"), managed=False)
        assert shortened(again) == shortened(plain)
        assert [(cue.id, cue.start_ms, cue.end_ms) for cue in again.cues] == [(cue.id, cue.start_ms, cue.end_ms) for cue in plain.cues]
        for project, command in pairs:
            command.undo()
            assert not changed(project, start)


@pytest.mark.parametrize("managed", [True, False], ids=["quick", "ordinary"])
def test_words_measured_later_than_the_rough_interval_still_decide(tmp_path, managed):
    """粗略的辨識區間多出一截、逐字時間沒有：開檔時依逐字時間讓位，改字之後也要一樣。"""
    project = film()
    giving = sorted(shortened(opened(save_project(project, tmp_path / "first.2byteproj"))), key=lambda key: int(key[1:]))[3]
    row = project.asr_evidence[f"segment:{giving[1:]}"]
    row["moss_end"] = row["firered_end"] = row["moss_end"] + .25
    project = opened(save_project(project, tmp_path / "work.2byteproj"), managed=managed)
    before = shortened(project)
    assert giving in before
    command = step(project, "text", giving)
    command.redo()
    assert shortened(project) == before
    command.undo()
    assert shortened(project) == before
