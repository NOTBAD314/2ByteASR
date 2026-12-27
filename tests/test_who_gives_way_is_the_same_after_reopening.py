"""前一句提早讓位的結果只看目前的字幕：大工程、一般工程、存檔重開都一樣；復原後字幕、讓位和逐字時間都回到原樣。"""
import copy
import json
import re

import pytest

from tests.test_a_quick_edit_equals_the_ordinary_one import app, differences, written  # noqa: F401
from tests.test_managed_recognition_project_20261207 import giving_way, opened
from tests.test_overlapping_lines_are_handled_the_same_in_a_large_project import changed, edit, film, shortened
from twobyteasr.projects.document_read import read_cue_by_id
from twobyteasr.projects.studio_project import save_project
from twobyteasr.timeline import studio_commands as commands
from twobyteasr.timeline.caption_revision import current
from twobyteasr.timeline.studio_clip_edit import ripple_ranges_command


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
    path = giving_way(save_project(film(from_studio=from_studio), tmp_path / "work.2byteproj"))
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
    giving = sorted(shortened(opened(giving_way(save_project(project, tmp_path / "first.2byteproj")))), key=lambda key: int(key[1:]))[3]
    row = project.asr_evidence[f"segment:{giving[1:]}"]
    row["moss_end"] = row["firered_end"] = row["moss_end"] + .25
    project = opened(giving_way(save_project(project, tmp_path / "work.2byteproj")), managed=managed)
    before = shortened(project)
    assert giving in before
    command = step(project, "text", giving)
    command.redo()
    assert shortened(project) == before
    command.undo()
    assert shortened(project) == before


@pytest.mark.parametrize("kind", ["ripple beside a line that gives way", "ripple", "move", "split"])
def test_a_large_project_stays_quick_after_an_edit(tmp_path, kind):
    """只是查讓位規則，不能把整份工程展開；否則大工程之後每一步都會變慢。"""
    path = giving_way(save_project(film(), tmp_path / "work.2byteproj"))
    giving = sorted(shortened(opened(path)), key=lambda key: int(key[1:]))
    project = opened(path)                              # 讀過內容的那份已經展開過，另開一份
    for number in (3, 6):
        place = read_cue_by_id(project, f"c{int(giving[number][1:]) + (1 if 'beside' in kind else 2)}")
        command = (ripple_ranges_command(project, [(place.start_ms + 300, place.start_ms + 500)]) if "ripple" in kind
                   else step(project, kind, place.id))
        assert hasattr(command, "caption_roots") and current(project) is not None
        for turn in (command.redo, command.undo, command.redo):
            turn()
            assert current(project) is not None


@pytest.mark.parametrize("managed", [True, False], ids=["quick", "ordinary"])
@pytest.mark.parametrize("kind", ["undo", "delete"])
def test_a_note_about_a_filled_pause_survives_giving_way(tmp_path, kind, managed):
    """結尾曾延長來填補短空隙的句子，讓位時不能弄丟那筆記錄；不再讓位時，長度和記錄都要回到原樣。"""
    project = film()
    rows = {cue.id: cue for cue in project.cues}
    giving, taking = next((rows[key], rows[f"c{int(key[1:]) + 1}"])
                          for key in sorted(shortened(opened(giving_way(save_project(project, tmp_path / "first.2byteproj")))), key=lambda key: int(key[1:]))[3:])
    late = giving.end_ms - taking.start_ms
    note = {"version": "display-half-open-gap500-v3", "base_display_interval_ms": [giving.start_ms, giving.end_ms - 60],
            "display_interval_ms": [giving.start_ms, giving.end_ms], "successor_id": taking.id, "reason": "bounded_display_continuity"}
    giving.transform = {**giving.transform, "display_handoff": note}
    full = giving.end_ms
    project = opened(giving_way(save_project(project, tmp_path / "work.2byteproj")), managed=managed)
    taking.start_ms += late                                 # 後一句先往後移到剛好接上，前一句就不用讓位
    commands.SetCueFieldsCommand(project, taking.id, {"start_ms": taking.start_ms}, "時間").redo()
    shown = lambda: (lambda cue: (cue.end_ms, cue.transform.get("display_handoff")))(read_cue_by_id(project, giving.id))
    assert shown() == (full, note)
    earlier = commands.SetCueFieldsCommand(project, taking.id, {"start_ms": taking.start_ms - late}, "時間")
    earlier.redo()
    assert shown()[0] == full - late
    if kind == "undo":
        earlier.undo()
    else:
        commands.delete_cues_command(project, [taking.id]).redo()
    assert shown() == (full, note)
