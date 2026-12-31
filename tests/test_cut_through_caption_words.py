"""Word times of a caption whose every word a ripple cut touched (2026-12-26).

Such a caption lost its words and its evidence clock. Opening the project then
moved the whole caption by one neighbour's clock, so the words before the cut
started before their own caption.
"""
from __future__ import annotations

import copy
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtGui import QUndoStack
from PySide6.QtWidgets import QApplication

from twobyteasr.projects.project_open_preparation import prepare
from twobyteasr.projects.studio_project import (
    StudioCue, StudioMedia, StudioSpeaker, SubtitleProject, load_project, save_project,
)
from twobyteasr.recognition.cue_word_alignment import cue_words
from twobyteasr.subtitle_rules.display_timing import apply_project_editorial_handoffs
from twobyteasr.timeline.studio_caption_timeline import (
    CLOCK, KEY, ensure_independent_captions, recover_caption_words,
)
from twobyteasr.timeline.studio_clip_edit import ripple_ranges_command

APP = QApplication.instance() or QApplication([])

BEFORE = [(char, 118900 + i * 170, 119070 + i * 170) for i, char in enumerate("前面这个人说了一句很长很长的话")]
TWO_WORDS = [("哈哈哈哈", 121610, 122160), ("嘿嘿嘿嘿", 122160, 122710)]
AFTER = [(char, 123000 + i * 200, 123200 + i * 200) for i, char in enumerate("后面的话")]
# The two shapes of a receipt, and a project below and above the size that keeps an interval tree.
SHAPES = [pytest.param(spans, extra, id=f"{'spans' if spans else 'plain'}-{'long' if extra else 'short'}")
          for spans in (False, True) for extra in (0, 64)]


def make_project(spans=False, extra=0, words=TWO_WORDS, end=122860):
    cues, evidence = [], {}

    def add(identity, start, stop, speaker, heard):
        cues.append(StudioCue(identity, start, stop, "".join(row[0] for row in heard), speaker_id=speaker,
                              evidence_refs=["segment:" + identity]))
        evidence["segment:" + identity] = dict(
            speaker_id=speaker, moss_start=heard[0][1] / 1000, moss_end=heard[-1][2] / 1000,
            words=[dict(text=text, start_ms=a, end_ms=b) for text, a, b in heard])

    add("c73", 118900, 121700, "S01", BEFORE)
    add("c74", words[0][1], end, "S02", words)
    add("c75", 123000, 124000, "S02", AFTER)
    cues += [StudioCue(f"x{i}", 130000 + i * 1000, 130800 + i * 1000, "填充", speaker_id="S02") for i in range(extra)]
    project = SubtitleProject(media=StudioMedia(path="same.mp4", duration_ms=300000), cues=cues, asr_evidence=evidence,
                              speakers=[StudioSpeaker(id="S01", name="甲"), StudioSpeaker(id="S02", name="乙")])
    project.validate()
    ensure_independent_captions(project)
    if spans:
        for cue in project.cues:
            receipt(project, cue.id)["source_spans"] = [dict(
                source_cue_id=cue.id, source_start_ms=cue.start_ms, source_end_ms=cue.end_ms, source_text=cue.text,
                evidence_refs=list(cue.evidence_refs), instances=[])]
    return project


def receipt(project, identity="c74"):
    return project.studio_state[KEY]["instances"][identity]


def caption(project, identity="c74"):
    return next(cue for cue in project.cues if cue.id == identity)


def times(project, identity="c74"):
    return [(word.text, word.start_ms, word.end_ms) for word in cue_words(project, caption(project, identity))[0]]


def cut(project, *ranges):
    for a, b in ranges:
        ripple_ranges_command(project, [(a, b)]).redo()


def reopen(project, tmp_path, name="cut"):
    return prepare(load_project(save_project(project, tmp_path / f"{name}.2byteproj")))


@pytest.mark.parametrize("spans, extra", SHAPES)
def test_words_stay_on_the_voice_on_both_sides_of_the_cut(tmp_path, spans, extra):
    project = make_project(spans, extra)
    apply_project_editorial_handoffs(project)       # opening no longer shortens c73 by itself
    project = prepare(project)
    assert caption(project, "c73").end_ms == 121610     # it ends early for c74
    cut(project, (122010, 122310))
    expected = [("哈哈哈哈", 121610, 122010), ("嘿嘿嘿嘿", 122010, 122410)]
    assert (caption(project).start_ms, caption(project).end_ms) == (121610, 122560)
    assert times(project) == expected
    # No single clock fits both sides, and a person still has to check the text.
    assert CLOCK not in receipt(project) and receipt(project)["needs_review"]
    assert project.studio_state["cue_statuses"]["c74"] == "issue"
    reopened = reopen(project, tmp_path)
    assert times(reopened) == times(reopen(reopened, tmp_path, "again")) == expected
    # The words no longer claim that both people speak at once: c73 still ends early.
    assert caption(reopened, "c73").end_ms == 121610
    assert caption(reopened, "c73").transform["display_handoff"]["successor_id"] == "c74"


@pytest.mark.parametrize("between", [False, True], ids=["one-session", "reopened-between"])
@pytest.mark.parametrize("spans, extra", SHAPES)
def test_a_second_cut_through_the_same_caption(tmp_path, spans, extra, between):
    project = prepare(make_project(spans, extra))
    cut(project, (122010, 122310))
    if between:
        project = reopen(project, tmp_path, "between")
    cut(project, (121950, 122050))
    expected = [("哈哈哈哈", 121610, 121950), ("嘿嘿嘿嘿", 121950, 122310)]
    assert (caption(project).start_ms, caption(project).end_ms) == (121610, 122460)
    assert times(project) == times(reopen(project, tmp_path)) == expected


@pytest.mark.parametrize("cuts, interval, expected", [
    # The start: the first word is gone, only the end of the second is left.
    ([(121500, 122260)], (121500, 122100), [("哈哈哈哈嘿嘿嘿嘿", 121500, 121950)]),
    # The end: only the beginning of the first word is left.
    ([(121900, 122900)], (121610, 121900), [("哈哈哈哈嘿嘿嘿嘿", 121610, 121900)]),
    # The start, then the end of what is left.
    ([(121500, 122260), (121800, 122200)], (121500, 121800), [("哈哈哈哈嘿嘿嘿嘿", 121500, 121800)]),
    # The start and the end of an earlier cut meet inside the caption.
    ([(122010, 122310), (121500, 122110)], (121500, 121950), [("哈哈哈哈嘿嘿嘿嘿", 121500, 121800)]),
])
@pytest.mark.parametrize("spans, extra", SHAPES)
def test_a_cut_at_one_edge_ends_the_words_there(tmp_path, spans, extra, cuts, interval, expected):
    project = prepare(make_project(spans, extra))
    cut(project, *cuts)
    assert (caption(project).start_ms, caption(project).end_ms) == interval
    # Text whose sound is gone shares its neighbour's span: no boundary is claimed inside.
    assert times(project) == expected
    assert cue_words(project, caption(project))[1] == "derived_term_source_span"
    assert times(reopen(project, tmp_path)) == expected


@pytest.mark.parametrize("edge, moved", [((121600, 121800), [(121600, 122500)]), ((122500, 122900), [(121610, 122500)])])
@pytest.mark.parametrize("spans, extra", SHAPES)
def test_a_caption_of_one_word_cut_at_one_edge(tmp_path, spans, extra, edge, moved):
    project = prepare(make_project(spans, extra, words=[("哈哈哈哈", 121610, 122700)], end=122700))
    cut(project, edge)
    assert (caption(project).start_ms, caption(project).end_ms) == moved[0]
    assert [row[1:] for row in times(project)] == [row[1:] for row in times(reopen(project, tmp_path))] == moved


@pytest.mark.parametrize("cuts", [
    [(121700, 122650)], [(121000, 121700), (121500, 122000)], [(122100, 122200), (122000, 122150), (121900, 122050)],
    [(121640, 121660), (122100, 122200)], [(122690, 123100)], [(121650, 122500), (121400, 121630)],
    [(121000, 122170), (121000, 121100)], [(120000, 121650), (120050, 120400), (100, 700)],
])
@pytest.mark.parametrize("spans", [False, True], ids=["plain", "spans"])
def test_every_word_lies_in_its_caption_and_on_its_own_sound(tmp_path, spans, cuts):
    """Compared with where each word's sound ends up, worked out apart from the product."""
    project = prepare(make_project(spans))
    cut(project, *cuts)

    def close(ms):
        for a, b in cuts:
            ms = ms if ms <= a else max(a, ms - (b - a))
        return ms
    sound = {text: (close(a), close(b)) for text, a, b in TWO_WORDS}
    reopened = reopen(project, tmp_path)
    captions = [cue for cue in project.cues if cue.id.startswith("c74")]
    assert captions
    for cue in captions:
        words = times(project, cue.id)
        assert words and words == times(reopened, cue.id)
        for text, start, end in words:
            heard = [span for part, span in sound.items() if part in text and span[0] < span[1]]
            assert (start, end) == (min(a for a, _ in heard), max(b for _, b in heard))
            assert cue.start_ms <= start < end <= cue.end_ms


@pytest.mark.parametrize("spans, extra", SHAPES)
def test_too_little_sound_leaves_the_caption_without_words(tmp_path, spans, extra):
    """Two of five words are still heard, in part: no times, and none from a neighbour's clock on opening."""
    project = prepare(make_project(spans, extra, words=[(char, 121610 + i * 200, 121810 + i * 200)
                                                         for i, char in enumerate("今天我们去")], end=122700))
    cut(project, (121700, 122500))
    assert caption(project).text == "今天我们去" and times(project) == []
    assert times(reopen(project, tmp_path)) == []


@pytest.mark.parametrize("spans, extra", SHAPES)
def test_undo_and_redo_give_back_the_same_words(spans, extra):
    project = prepare(make_project(spans, extra))

    def state():
        return copy.deepcopy((vars(caption(project)), project.studio_state[KEY], project.studio_state.get("cue_statuses")))
    before = state()
    stack = QUndoStack()
    stack.push(ripple_ranges_command(project, [(122010, 122310)]))
    after = state()
    stack.undo()
    assert state() == before and times(project) == TWO_WORDS
    stack.redo()
    assert state() == after != before


@pytest.mark.parametrize("ranges, expected", [
    ((121500, 121600), [("哈哈哈哈", 121510, 122060), ("嘿嘿嘿嘿", 122060, 122610)]),    # only before the caption's first word
    ((121500, 121605), [("哈哈哈哈", 121505, 122055), ("嘿嘿嘿嘿", 122055, 122605)]),    # into its silent start
    ((122010, 122310), [("哈哈哈哈", 121610, 122010), ("嘿嘿嘿嘿", 122010, 122410)]),
])
@pytest.mark.parametrize("extra", [0, 64], ids=["short", "long"])
def test_a_replaced_spelling_takes_the_same_cut(tmp_path, extra, ranges, expected):
    """``term_word_overrides`` outranks the receipt, so its times must follow the cut as well."""
    project = make_project(extra=extra)
    caption(project).start_ms = 121600
    project.studio_state["term_word_overrides"] = {"c74": dict(
        text=caption(project).text, alignment_provenance="case_only", source_alignment="exact_token_text", time_domain="cue",
        words=[dict(text=text, start_ms=a, end_ms=b) for text, a, b in TWO_WORDS])}
    cut(project, ranges)
    assert times(project) == times(reopen(project, tmp_path)) == expected
    assert [row["start_ms"] for row in project.studio_state["term_word_overrides"]["c74"]["words"]] == [
        row[1] for row in expected]


def test_splitting_such_a_caption_keeps_the_words_of_each_half(tmp_path):
    from twobyteasr.timeline.studio_commands import merge_cues_command, split_cue_command
    project = make_project(True)
    cut(project, (122010, 122310))
    split_cue_command(project, "c74", 122010, "哈哈哈哈", "嘿嘿嘿嘿").redo()
    halves = [cue.id for cue in project.cues if cue.text in ("哈哈哈哈", "嘿嘿嘿嘿")]
    expected = [[("哈哈哈哈", 121610, 122010)], [("嘿嘿嘿嘿", 122010, 122410)]]
    reopened = reopen(project, tmp_path)
    assert [times(project, key) for key in halves] == [times(reopened, key) for key in halves] == expected
    merge_cues_command(reopened, halves).redo()
    assert times(reopened) == times(reopen(reopened, tmp_path, "merged")) == expected[0] + expected[1]


def test_captions_on_two_clocks_joined_into_one_are_not_put_on_either(tmp_path):
    """One spoken word shown as two captions, a gap between them cut out, then joined again."""
    from twobyteasr.timeline.studio_commands import SetCueFieldsCommand, merge_cues_command, split_cue_command
    project = make_project(words=[("哈哈哈哈嘿嘿嘿嘿", 121610, 122700)], end=122700)
    split_cue_command(project, "c74", 122100, "哈哈哈哈", "嘿嘿嘿嘿").redo()
    left, right = halves = [cue.id for cue in project.cues if cue.text in ("哈哈哈哈", "嘿嘿嘿嘿")]
    SetCueFieldsCommand(project, left, {"end_ms": 122000}, "").redo()
    SetCueFieldsCommand(project, right, {"start_ms": 122200}, "").redo()
    cut(project, (122000, 122200))
    assert [receipt(project, key)[CLOCK] for key in halves] == [0, -200]
    merge_cues_command(project, halves).redo()
    assert caption(project).text == "哈哈哈哈嘿嘿嘿嘿" and times(project) == []
    assert times(reopen(project, tmp_path)) == []


def test_a_half_without_words_joined_to_the_other_half_leaves_the_caption_without(tmp_path):
    """Too little of the second half can still be heard, and no clock fits the whole."""
    from twobyteasr.timeline.studio_commands import merge_cues_command, split_cue_command
    project = make_project(words=[(char, 122000 + i * 100, 122100 + i * 100) for i, char in enumerate("今天我们去看电影")])
    caption(project).start_ms = 121610
    split_cue_command(project, "c74", 122300, "今天我", "们去看电影").redo()
    halves = [cue.id for cue in project.cues if cue.text in ("今天我", "们去看电影")]
    cut(project, (122350, 122750))
    assert len(times(project, halves[0])) == 3 and times(project, halves[1]) == []
    merge_cues_command(project, halves).redo()
    assert caption(project).text == "今天我们去看电影" and times(project) == []
    assert times(reopen(project, tmp_path)) == []


def old_build(project, **fields):
    """What a cut wrote into the receipt before 2026-12-26."""
    row = receipt(project)
    row.pop("evidence_clock_spliced", None)
    row.update(words=[], word_base_words=[], word_alignment="no_complete_surviving_token",
               word_base_alignment="no_complete_surviving_token", **fields)
    return row


@pytest.mark.parametrize("recovered", [False, True], ids=["never-reopened", "saved-with-the-wrong-times"])
@pytest.mark.parametrize("spans", [False, True], ids=["plain", "spans"])
def test_a_file_from_an_older_build_is_not_moved_to_one_clock(tmp_path, spans, recovered):
    project = make_project(spans)
    cut(project, (122010, 122310))
    row = old_build(project)
    if recovered:
        words = [dict(text=text, start_ms=a - 300, end_ms=b - 300, char_start=i * 4, char_end=i * 4 + 4,
                      evidence_ref="segment:c74") for i, (text, a, b) in enumerate(TWO_WORDS)]
        row.update({CLOCK: -300}, words=words, word_base_words=copy.deepcopy(words), word_alignment="exact_token_text",
                   word_base_alignment="exact_token_text", word_recovery=dict(
                       source="project_asr_evidence", clock_offset_ms=-300, previous_alignment="no_complete_surviving_token"))
    reopened = reopen(project, tmp_path)
    assert times(reopened) == [] and CLOCK not in receipt(reopened)
    assert caption(reopened).text == "哈哈哈哈嘿嘿嘿嘿" and receipt(reopened)["needs_review"]
    assert times(reopened, "c75") == [(text, a - 300, b - 300) for text, a, b in AFTER]


@pytest.mark.parametrize("stored", [False, True], ids=["no-words", "whole-words-stored"])
@pytest.mark.parametrize("edge, clock, expected", [
    ((121500, 121900), -400, (121500, 122300)), ((122300, 122900), 0, (121610, 122300))], ids=["start", "end"])
def test_an_older_cut_at_one_edge_is_recovered_inside_the_caption(tmp_path, edge, clock, expected, stored):
    """The caption kept its own clock, so its words are known; they begin or end at the cut."""
    project = make_project(True, words=[("哈哈哈哈", 121610, 122700)], end=122700)
    cut(project, edge)
    row = old_build(project)
    assert row[CLOCK] == clock
    if stored:      # a later move of the caption wrote the whole word down
        words = [dict(text="哈哈哈哈", start_ms=121610 + clock, end_ms=122700 + clock, char_start=0, char_end=4,
                      evidence_ref="segment:c74")]
        row.update(words=words, word_base_words=copy.deepcopy(words), word_alignment="exact_token_text")
    reopened = reopen(project, tmp_path)
    assert times(reopened) == times(reopen(reopened, tmp_path, "again")) == [("哈哈哈哈", *expected)]


def test_words_measured_again_after_an_old_cut_are_kept(tmp_path):
    project = make_project()
    cut(project, (122010, 122310))
    words = [dict(text="哈哈哈哈", start_ms=121620, end_ms=122000, char_start=0, char_end=4, evidence_ref="realign:c74"),
             dict(text="嘿嘿嘿嘿", start_ms=122000, end_ms=122400, char_start=4, char_end=8, evidence_ref="realign:c74")]
    old_build(project).update({CLOCK: -300}, words=words, word_base_words=copy.deepcopy(words), acoustic_word_observation=True,
                              word_alignment="exact_token_text", word_base_alignment="exact_token_text", word_recovery=dict(
                                  source="project_asr_evidence", clock_offset_ms=-300,
                                  previous_alignment="no_complete_surviving_token"))
    expected = [(word["text"], word["start_ms"], word["end_ms"]) for word in words]
    assert times(reopen(project, tmp_path)) == expected


def test_a_result_fitted_to_a_timeline_cut_meanwhile_stays_without_words():
    """Recognition finished after the cut: its caption is left for review, also when the project is opened."""
    from twobyteasr.studio.studio_full_recognition import _fit_sequence
    from twobyteasr.timeline.studio_edit_sequence import sequence_of
    target, result = make_project(), make_project()
    target.cues = []
    target.studio_state.pop(KEY)
    target.video_tracks[0].locked = sequence_of(target).video_track_locked = False
    result.generation_metadata["timeline_recognition"] = {"sequence": copy.deepcopy(sequence_of(target).to_dict())}
    cut(target, (122010, 122310))
    fitted, changed = _fit_sequence(result, target)
    assert changed and (caption(fitted).start_ms, caption(fitted).end_ms) == (121610, 122560)
    assert receipt(fitted)["evidence_clock_spliced"] is True
    recover_caption_words(fitted, allow_realign=False)
    assert times(fitted) == []
    assert times(fitted, "c75") == [(text, a - 300, b - 300) for text, a, b in AFTER]
