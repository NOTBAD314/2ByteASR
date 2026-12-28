"""逐句精修會把連在一起的幾句合成一段交給 AI。只有真正同一段話才能合併，否則會改到別人的、鎖定的或另一段素材的字幕。"""
import copy

import pytest

from tests.test_studio_clip_edit import project as film
from twobyteasr.projects.studio_project import StudioCue, StudioSpeaker
from twobyteasr.subtitle_rules.sentence_refine_ranges import make_ranges
from twobyteasr.timeline.studio_clip_edit import playhead_edit_command
from twobyteasr.timeline.studio_caption_timeline import ensure_independent_captions

TEXTS = ("我們先走到前面", "然後看一下情況", "再決定怎麼打", "最後一起過去")


def work(*, gap=200, length=1000, count=4, texts=TEXTS, start=10_000):
    project = film()
    project.speakers = [StudioSpeaker("S1", "甲"), StudioSpeaker("S2", "乙")]
    project.cues = [StudioCue(f"c{i}", start + i * (length + gap), start + i * (length + gap) + length, texts[i % len(texts)], "S1", evidence_refs=[f"e{i}", "shared"]) for i in range(count)]
    for asset in project.media_pool:
        asset.offline = False                                                                             # 離線的素材沒有聲音可比對
    project.validate()
    ensure_independent_captions(project)
    return project


def groups(project, cues=None, language="zh", combine=True):
    return [[cue.id for cue in unit.originals] for unit in make_ranges(project.cues if cues is None else cues, project, language, combine=combine)]


def receipt(project, key):
    return project.studio_state["caption_timeline"]["instances"].setdefault(key, {})


TOGETHER, APART = [["c0", "c1", "c2", "c3"]], [["c0", "c1"], ["c2", "c3"]]


def test_one_stretch_of_speech_is_one_range_and_keeps_every_source():
    project = work()
    before = copy.deepcopy(project.cues)
    unit, = make_ranges(project.cues, project, "zh", combine=True)
    assert [cue.id for cue in unit.originals] == ["c0", "c1", "c2", "c3"]
    assert unit.cue.text == "".join(TEXTS) and (unit.cue.start_ms, unit.cue.end_ms) == (10_000, project.cues[-1].end_ms)
    assert unit.cue.evidence_refs == ["e0", "shared", "e1", "e2", "e3"] and unit.cue.id not in {cue.id for cue in project.cues}
    assert project.cues == before
    assert groups(project, combine=False) == [["c0"], ["c1"], ["c2"], ["c3"]]
    assert groups(project, [project.cues[0], project.cues[2], project.cues[3]]) == [["c0"], ["c2", "c3"]]          # 中間那句沒選就不能跨過去


@pytest.mark.parametrize("change", [
    lambda p: [setattr(cue, "speaker_id", "S2") for cue in p.cues[2:]],
    lambda p: receipt(p, "c1").update(protected_end=True),
    lambda p: receipt(p, "c2").update(protected_start=True),
    lambda p: p.studio_state.update(ai_sentence_refine={"protected_after_cue_ids": ["c1"]}),
    lambda p: [receipt(p, key).update(source_clip_id="另一段") for key in ("c2", "c3")],
    lambda p: [receipt(p, key).update(source_path="另一個檔.mp4") for key in ("c2", "c3")],
    lambda p: [receipt(p, key).update(track_id="另一軌") for key in ("c2", "c3")],
    lambda p: [receipt(p, key).update(translation_parent_ids=["父"]) for key in ("c2", "c3")],
    lambda p: [setattr(cue, "raw_ass_override", "{\\b1}") for cue in p.cues[2:]],
    lambda p: [setattr(cue, "effect_id", "fade") for cue in p.cues[2:]],
    lambda p: [setattr(cue, "appearance_override", {"font_size": 80}) for cue in p.cues[2:]],
    lambda p: [cue.transform.update(position=[0.5, 0.2]) for cue in p.cues[2:]],
], ids=["speaker", "end-protected", "start-protected", "kept-by-the-user", "clip", "file", "track", "translation", "ass", "effect", "look", "position"])
def test_a_real_boundary_is_never_crossed(change):
    project = work()
    assert groups(project) == TOGETHER
    change(project)
    assert groups(project) == APART


@pytest.mark.parametrize("key, expected", [("c1", [["c0"], ["c1"], ["c2", "c3"]]), ("c0", [["c0"], ["c1", "c2", "c3"]])])
def test_a_locked_line_stays_alone(key, expected):
    project = work()
    receipt(project, key)["locked"] = True
    assert groups(project) == expected


def test_a_locked_person_stays_alone():
    project = work()
    project.studio_state["locked_speakers"] = ["S2"]
    assert groups(project) == TOGETHER
    project.studio_state["locked_speakers"] = ["S1"]
    assert groups(project) == [["c0"], ["c1"], ["c2"], ["c3"]]


@pytest.mark.parametrize("gap, together", [(0, True), (-50, True), (-60, False), (540, True), (550, False), (1200, False)])
def test_only_a_short_breath_joins_two_lines(gap, together):
    project = work(count=2, gap=gap)
    assert groups(project) == ([["c0", "c1"]] if together else [["c0"], ["c1"]])


@pytest.mark.parametrize("texts, language, together", [
    (("去打 boss", "game over"), "zh", False), (("去打 boss ", "game over"), "zh", True), (("去打 boss", " game over"), "zh", True),
    (("去打 boss", "然後走"), "zh", True), (("去打boss。", "game"), "zh", False), (("得了 10", "20 分"), "zh", False),
], ids=["two-words", "space-after", "space-before", "mixed", "through-a-mark", "digits"])
def test_words_that_need_a_space_are_not_glued_together(texts, language, together):
    project = work(count=2, texts=texts)
    assert groups(project, language=language) == ([["c0", "c1"]] if together else [["c0"], ["c1"]])


@pytest.mark.parametrize("length, count, first", [(4800, 7, 6), (4850, 7, 5)])
def test_a_range_is_never_longer_than_thirty_seconds(length, count, first):
    project = work(length=length, count=count)
    found = groups(project)
    assert [cue for group in found for cue in group] == [cue.id for cue in project.cues]
    assert len(found[0]) == first
    for unit in make_ranges(project.cues, project, "zh", combine=True):
        assert unit.cue.end_ms - unit.cue.start_ms <= 30_000


def test_a_range_is_never_longer_than_a_thousand_letters():
    project = work(count=4, length=2000, gap=100, texts=("我" * 400, "你" * 400, "他" * 200, "她"))
    assert groups(project) == [["c0", "c1", "c2"], ["c3"]]


@pytest.mark.parametrize("cut, expected", [(12_300, APART), (12_200, APART), (12_199, [["c0"], ["c1"], ["c2", "c3"]]), (11_100, [["c0"], ["c1", "c2", "c3"]])])
def test_lines_over_different_clips_are_not_joined(cut, expected):
    project = work()
    command = playhead_edit_command(project, "split", cut)
    command.redo()
    assert len(project.audio_tracks[0].clips) == 2
    assert groups(project) == expected
    command.undo()
    assert groups(project) == TOGETHER
