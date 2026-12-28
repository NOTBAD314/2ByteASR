"""重開工程、改旁邊的字幕，都不會自己縮短字幕。只有使用者按下按鈕（或識別時已經縮短）的句子才會提早讓位。"""
import pytest

from tests.test_a_quick_edit_equals_the_ordinary_one import app, written  # noqa: F401
from tests.test_history_returns_to_every_step import STEPS, content, head, recording, there_and_back, workspace
from tests.test_managed_recognition_project_20261207 import giving_way, opened
from tests.test_overlapping_lines_are_handled_the_same_in_a_large_project import changed, film, first_word, shortened
from tests.test_who_gives_way_is_the_same_after_reopening import KINDS, step
from twobyteasr.projects.document_read import read_cue_by_id
from twobyteasr.projects.studio_project import StudioCue, save_project
from twobyteasr.projects.studio_runtime_state import DirtyDomain, state_for
from twobyteasr.subtitle_rules.display_timing import apply_project_editorial_handoffs, project_display_tail_plan
from twobyteasr.timeline import studio_commands as commands

BOTH = pytest.mark.parametrize("managed", [True, False], ids=["quick", "ordinary"])
SOURCE = pytest.mark.parametrize("from_studio", [True, False], ids=["studio", "home page"])


def times(project):
    return {cue["id"]: (cue["start_ms"], cue["end_ms"]) for cue in written(project)["cues"]}


def over_the_next_speaker(project):
    """尾巴稍微伸進下一個人的句子、但沒有縮短過的字幕：{前一句: 後一句}。"""
    rows = sorted(written(project)["cues"], key=lambda cue: cue["start_ms"])
    return {cue["id"]: after["id"] for cue, after in zip(rows, rows[1:])
            if cue["speaker_id"] != after["speaker_id"] and 0 < cue["end_ms"] - after["start_ms"] <= 200}


@BOTH
@SOURCE
def test_opening_changes_no_time(tmp_path, from_studio, managed):
    project = film(from_studio=from_studio)
    before = {cue.id: (cue.start_ms, cue.end_ms) for cue in project.cues}
    path = save_project(project, tmp_path / "work.2byteproj")
    for _again in range(2):
        project = opened(path, managed=managed)
        assert times(project) == before and not shortened(project)
        assert len(over_the_next_speaker(project)) >= 5
        path = save_project(project, path)


@BOTH
def test_a_tail_drawn_over_the_next_speaker_by_hand_stays(tmp_path, managed):
    project = opened(save_project(film(), tmp_path / "work.2byteproj"), managed=managed)
    cue, after = read_cue_by_id(project, "c44"), read_cue_by_id(project, "c45")
    assert cue.speaker_id != after.speaker_id and cue.end_ms < after.start_ms
    commands.SetCueFieldsCommand(project, "c44", {"end_ms": after.start_ms + 159}, "時間").redo()
    wanted = times(project)
    assert wanted["c44"][1] == after.start_ms + 159
    project = opened(save_project(project, tmp_path / "work.2byteproj"), managed=managed)
    assert times(project) == wanted
    commands.SetCueFieldsCommand(project, "c45", {"start_ms": after.start_ms - 20}, "時間").redo()
    assert times(project) == {**wanted, "c45": (after.start_ms - 20, after.end_ms)}


@SOURCE
@pytest.mark.parametrize("part", ["giving", "taking", "before", "after"])
@pytest.mark.parametrize("kind", KINDS)
def test_an_edit_shortens_no_caption_beside_it(tmp_path, kind, part, from_studio):
    path = save_project(film(from_studio=from_studio), tmp_path / "work.2byteproj")
    for managed in (True, False):
        project = opened(path, managed=managed)
        over = sorted(int(key[1:]) for key in over_the_next_speaker(project))[3]
        number = over + {"giving": 0, "taking": 1, "before": -1, "after": 2}[part]
        start, was = written(project), times(project)
        command = step(project, kind, f"c{number}")
        edited = {f"c{number + more}" for more in range({"several moved": 3, "same person": 2}.get(kind, 1))}
        for _again in range(2):
            command.redo()
            now = times(project)
            assert {key: now[key] for key in was if key not in edited} == {key: was[key] for key in was if key not in edited}
            assert not shortened(project)
            assert times(opened(save_project(project, tmp_path / "again.2byteproj"))) == now
            command.undo()
            assert not changed(project, start)


@BOTH
def test_hiding_and_showing_a_speaker_shortens_nothing(tmp_path, managed):
    project = opened(save_project(film(), tmp_path / "work.2byteproj"), managed=managed)
    was = times(project)
    command = commands.SetSpeakersVisibilityCommand(project, {"S00"})
    for turn in (command.redo, command.undo, command.redo, command.undo):
        turn()
        assert times(project) == was


@BOTH
def test_only_the_button_shortens_and_undo_takes_it_back(tmp_path, managed):
    project = opened(save_project(film(), tmp_path / "work.2byteproj"), managed=managed)
    was, over = times(project), over_the_next_speaker(project)
    ends, audit = project_display_tail_plan(project)
    command = commands.RepairDisplayHandoffsCommand(project, ends, audit)
    command.redo()
    now, giving = times(project), shortened(project)
    assert len(giving) >= 5 and all(over[key] == after and now[key][1] == was[after][0] for key, after in giving.items())
    again = opened(save_project(project, tmp_path / "again.2byteproj"), managed=managed)
    assert times(again) == now and shortened(again) == giving
    command.undo()
    assert times(project) == was and not shortened(project)


@BOTH
def test_a_shortened_line_gets_its_length_back_and_undo_shortens_it_again(tmp_path, managed):
    """讓位的句子，接手的那句走了就恢復完整長度；復原後要再讓位，復原以外的新修改則不會再縮短它。"""
    raw = film()
    full = times(raw)
    project = opened(giving_way(save_project(raw, tmp_path / "work.2byteproj")), managed=managed)
    start, was = written(project), times(project)
    giving, taking = sorted(shortened(project).items(), key=lambda row: int(row[0][1:]))[3]
    assert was[giving][1] == was[taking][0] < full[giving][1]
    away = commands.SetCueFieldsCommand(project, taking, {"start_ms": full[giving][1] + 40}, "時間")
    for _again in range(2):
        away.redo()
        assert times(project)[giving] == full[giving] and giving not in shortened(project)
        away.undo()
        assert not changed(project, start)
    away.redo()
    commands.SetCueFieldsCommand(project, taking, {"start_ms": full[giving][1] - 60}, "時間").redo()
    assert times(project)[giving] == full[giving]


@BOTH
def test_the_history_returns_to_a_shortened_line_also_after_reopening(tmp_path, managed):
    project = opened(giving_way(save_project(film(), tmp_path / "work.2byteproj")), managed=managed)
    giving, taking = sorted(shortened(project).items(), key=lambda row: int(row[0][1:]))[3]
    _page, stack = workspace(project)
    start, before = head(project), content(project)
    stack.push(commands.delete_cues_command(project, {taking}))
    end, after = head(project), content(project)
    assert giving not in shortened(project)
    again = opened(save_project(project, tmp_path / "again.2byteproj"), managed=managed)
    for project in (project, again):
        _page, stack = workspace(project)
        assert content(project) == after
        assert stack.checkout(start) and content(project) == before
        assert stack.checkout(end) and content(project) == after


@pytest.mark.parametrize("name", list(STEPS))
def test_history_moves_over_shortened_lines_of_a_project_that_was_never_saved(name):
    project = recording(overlaps=True)
    apply_project_editorial_handoffs(project)
    assert sum(bool(cue.transform.get("display_handoff")) for cue in project.cues) >= 5
    there_and_back(project, workspace(project)[1], name, first_undo=False)


@BOTH
def test_the_words_stay_on_the_voice_when_a_shortened_line_is_put_back_by_hand(tmp_path, managed):
    """讓位的句子移開、接手的句子離開又回來，再親手放回原處：會像原本那樣讓位，復原時文字時間也要跟著走。"""
    raw = film()
    full = times(raw)
    project = opened(giving_way(save_project(raw, tmp_path / "work.2byteproj")), managed=managed)
    was = times(project)
    giving, taking = sorted(shortened(project).items(), key=lambda row: int(row[0][1:]))[3]
    word = first_word(project, giving)

    def put(key, start, end):
        commands.SetCueFieldsCommand(project, key, {"start_ms": start, "end_ms": end}, "時間").redo()

    put(taking, full[giving][1] + 40, was[taking][1])
    assert times(project)[giving] == full[giving]
    put(giving, full[giving][0] - 70, full[giving][1] - 70)
    put(taking, *was[taking])
    away = times(project)
    assert away[giving] == (full[giving][0] - 70, full[giving][1] - 70) and first_word(project, giving) == word - 70
    back = commands.SetCueFieldsCommand(project, giving, {"start_ms": full[giving][0], "end_ms": full[giving][1]}, "時間")
    for _again in range(2):
        back.redo()
        assert times(project) == was and first_word(project, giving) == word
        back.undo()
        assert times(project) == away and first_word(project, giving) == word - 70


@BOTH
@pytest.mark.parametrize("kind", ["move", "delete"])
def test_the_button_keeps_the_note_about_a_filled_pause(tmp_path, kind, managed):
    """結尾曾延長來填補短空隙的句子，按下按鈕縮短之後，接手的那句走了，長度和那筆記錄都要回來。"""
    project = film()
    giving = next(cue for cue in project.cues if cue.id == sorted(over_the_next_speaker(opened(
        save_project(project, tmp_path / "first.2byteproj"))), key=lambda key: int(key[1:]))[3])
    taking = next(cue for cue in project.cues if cue.id == f"c{int(giving.id[1:]) + 1}")
    full = giving.end_ms
    note = {"version": "display-half-open-gap500-v3", "base_display_interval_ms": [giving.start_ms, full - 60],
            "display_interval_ms": [giving.start_ms, full], "successor_id": taking.id, "reason": "bounded_display_continuity"}
    giving.transform = {**giving.transform, "display_handoff": note}
    project = opened(save_project(project, tmp_path / "work.2byteproj"), managed=managed)

    def shown():
        cue = read_cue_by_id(project, giving.id)
        return cue.end_ms, cue.transform.get("display_handoff")

    assert shown() == (full, note)
    button = commands.RepairDisplayHandoffsCommand(project, *project_display_tail_plan(project))
    button.redo()
    shorter = shown()
    assert shorter[0] == taking.start_ms < full
    command = (commands.delete_cues_command(project, [taking.id]) if kind == "delete"
               else commands.SetCueFieldsCommand(project, taking.id, {"start_ms": full + 50}, "時間"))
    for _again in range(2):
        command.redo()
        assert shown() == (full, note)
        command.undo()
        assert shown() == shorter
    button.undo()
    assert shown() == (full, note)


@pytest.mark.parametrize("place", ["same start", "just before the end", "elsewhere"])
@pytest.mark.parametrize("part", ["not shortened", "giving", "taking"])
def test_an_id_used_twice_is_named_as_the_reason_and_nothing_changes(tmp_path, part, place):
    """一步編輯帶進重複的編號：整步拒絕，並說出是編號重複，不是讓位的內部錯誤。"""
    project = opened(giving_way(save_project(film(), tmp_path / "work.2byteproj")), managed=False)
    start, pairs = written(project), shortened(project)
    giving, taking = sorted(pairs.items(), key=lambda row: int(row[0][1:]))[3]
    plain = next(cue.id for cue in project.cues if cue.id not in {*pairs, *pairs.values()})
    cue = read_cue_by_id(project, {"not shortened": plain, "giving": giving, "taking": taking}[part])
    begin = {"same start": cue.start_ms, "just before the end": cue.end_ms - 30, "elsewhere": 5}[place]
    with pytest.raises(ValueError, match="duplicate cue id in state transaction"):
        with state_for(project).transaction(
                project, action_id="twice", dirty=DirtyDomain.CUE_MODEL | DirtyDomain.CUE_CONTENT | DirtyDomain.CUE_TIMING):
            project.cues.append(StudioCue(cue.id, begin, begin + 90, "同一個編號", speaker_id=cue.speaker_id))
    assert not changed(project, start) and shortened(project) == pairs
