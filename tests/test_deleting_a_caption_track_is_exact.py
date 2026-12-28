"""刪掉一位說話人的整條字幕軌：只少掉他的句子；他原本填滿的短空隙補上；其他句子的開始時間與內容不動；復原後完全一樣。"""
import json
import random

import pytest

from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject
from twobyteasr.projects.studio_runtime_state import state_for
from twobyteasr.timeline.studio_caption_timeline import ensure_independent_captions
from twobyteasr.timeline.studio_track_delete import DeleteSubtitleTracksCommand


def project(*rows, order=("A", "B", "C")):
    """``rows``：(軌道, 開始, 結束)。"""
    p = SubtitleProject(StudioMedia("a.mp4", duration_ms=600_000), speakers=[StudioSpeaker(key, key) for key in order],
                        cues=[StudioCue(f"{lane}{n}", start, end, f"{lane}的第{n}句話", speaker_id=lane) for n, (lane, start, end) in enumerate(rows)])
    p.studio_state["speaker_track_order"] = list(order)
    p.generation_metadata["translations"] = {f"{lane}{n}": f"譯{n}" for n, (lane, *_rest) in enumerate(rows)}
    p.validate()
    ensure_independent_captions(p)
    return p


def everything(p):
    payload = json.loads(json.dumps(p.to_dict(), ensure_ascii=False))
    payload.pop("updated_at", None)
    payload["generation_metadata"].pop("speaker_names", None)
    return payload


def rows(p):
    return {cue.text: (cue.start_ms, cue.end_ms, cue.speaker_id) for cue in p.cues}


def test_a_short_blank_the_removed_line_used_to_fill_is_closed():
    p = project(("A", 0, 1000), ("B", 1000, 1400), ("A", 1400, 2400))
    DeleteSubtitleTracksCommand(p, ["B"]).redo()
    assert rows(p) == {"A的第0句話": (0, 1400, "A"), "A的第2句話": (1400, 2400, "A")}


@pytest.mark.parametrize("scene, name", [
    ([("A", 0, 1000), ("B", 1000, 1600), ("A", 1600, 2400)], "longer than half a second"),
    ([("A", 0, 1000), ("A", 1300, 2400), ("B", 3000, 4000)], "a blank he never filled"),
    ([("A", 0, 1000), ("B", 100, 900), ("A", 1300, 2400)], "he ended before the blank"),
])
def test_other_blanks_stay_as_they_were(scene, name):
    p = project(*scene)
    kept = {text: row for text, row in rows(p).items() if row[2] != "B"}
    DeleteSubtitleTracksCommand(p, ["B"]).redo()
    assert rows(p) == kept, name


def test_a_line_that_starts_with_the_next_one_did_not_fill_the_blank():
    p = project(("A", 0, 1000), ("A", 1300, 2400), ("B", 1300, 2000))
    kept = {text: row for text, row in rows(p).items() if row[2] != "B"}
    DeleteSubtitleTracksCommand(p, ["B"]).redo()
    assert rows(p) == kept


def test_a_long_line_under_several_blanks_counts_for_all_of_them():
    p = project(("B", 0, 9000), ("A", 100, 1000), ("B", 200, 300), ("A", 1300, 2000), ("A", 2400, 3000))
    DeleteSubtitleTracksCommand(p, ["B"]).redo()
    assert [row[:2] for row in rows(p).values()] == [(100, 1300), (1300, 2400), (2400, 3000)]


def test_random_deletions_change_only_what_they_should_and_come_back_exactly():
    pick = random.Random(12)
    closed = 0
    for _ in range(60):
        at, scene = 0, []
        for _line in range(14):
            # 短句夾在兩句之間，刪掉後就會留下需要補上的短空隙。
            at += pick.choice([0, 0, 0, 120, 700])
            length = pick.choice([pick.randint(150, 450), pick.randint(600, 2000)])
            scene.append((pick.choice("AAB") if _line % 3 else pick.choice("BC"), at, at + length))
            at += length
        p = project(*scene)
        before, old = everything(p), rows(p)
        gone = pick.sample("ABC", pick.randint(1, 2))
        state = state_for(p)
        state.selected_cue_id = pick.choice([cue.id for cue in p.cues])
        chosen = state.selected_cue_id
        command = DeleteSubtitleTracksCommand(p, gone)
        command.redo()
        new = rows(p)
        assert set(new) == {text for text, row in old.items() if row[2] not in gone}
        starts = sorted(row[0] for row in new.values())
        for text, (start, end, lane) in new.items():
            assert (start, lane) == (old[text][0], old[text][2]) and end >= old[text][1]
            if end != old[text][1]:
                closed += 1
                assert end in starts and end - old[text][1] <= 500
        assert [speaker.id for speaker in p.speakers] == [key for key in "ABC" if key not in gone] == p.studio_state["speaker_track_order"]
        assert set(p.generation_metadata["translations"]) == {cue.id for cue in p.cues}
        assert state.selected_cue_id in ({cue.id for cue in p.cues} or {""})
        after = everything(p)
        command.undo()
        assert everything(p) == before and state.selected_cue_id == chosen
        command.redo()
        assert everything(p) == after
    assert closed > 20


def test_the_selection_moves_to_a_line_that_still_exists():
    p = project(("B", 0, 1000), ("A", 1000, 2000), ("A", 2000, 3000))
    state = state_for(p)
    state.selected_cue_id = p.cues[2].id
    command = DeleteSubtitleTracksCommand(p, ["B"])
    command.redo()
    assert state.selected_cue_id == p.cues[1].id, "選的句子還在就不換"
    command.undo()
    state.selected_cue_id = p.cues[0].id
    DeleteSubtitleTracksCommand(p, ["B"]).redo()
    assert state.selected_cue_id == p.cues[0].id


@pytest.mark.parametrize("wanted", [[], ["沒有這條"], ["A", "沒有這條"]])
def test_an_unknown_track_changes_nothing(wanted):
    p = project(("A", 0, 1000), ("B", 1000, 2000))
    before = everything(p)
    with pytest.raises(KeyError):
        DeleteSubtitleTracksCommand(p, wanted)
    assert everything(p) == before


def test_a_locked_track_cannot_be_deleted():
    from types import SimpleNamespace
    p = project(("A", 0, 1000), ("B", 1000, 2000))
    before = everything(p)
    with pytest.raises(ValueError, match="锁定"):
        DeleteSubtitleTracksCommand(p, ["A", "B"], SimpleNamespace(timeline=SimpleNamespace(locked_speakers={"B"})))
    assert everything(p) == before
