"""哪些位置可以單獨切開：第二個對齊器同意、或那裡真的有停頓才算；時間從哪裡來也要說清楚，估算的不能說成量到的。"""
import numpy as np
import pytest

import subtitle_core  # noqa: F401  載入順序
from twobyteasr.recognition import boundary_grades as grades
from twobyteasr.recognition import word_timing_provenance as clocks

RATE = 16000


def pieces(*rows, basis="model"):
    return [dict(char_start=a, char_end=b, start_ms=start, end_ms=end, start_basis=basis, end_basis=basis) for a, b, start, end in rows]


FIRST = pieces((0, 2, 100, 500), (2, 4, 520, 900), (4, 5, 900, 1200))


def graded(second=None, pause=None, first=FIRST, text="今天天氣好"):
    return [(row["pos"], row["grade"], row["reason"]) for row in grades.grade_caption(text, first, second, pause)]


def test_a_second_measurement_confirms_only_what_it_agrees_with():
    close = pieces((0, 2, 50, 540), (2, 4, 570, 900), (4, 5, 951, 1251))
    assert graded(close) == [(0, "independent", "second_aligner"), (1, "whole", "inside_unit"), (2, "independent", "second_aligner"), (3, "whole", "inside_unit"), (4, "independent", "second_aligner"), (5, "unreliable", "aligners_disagree")]
    far = pieces((0, 2, 49, 540), (2, 4, 700, 900), (4, 5, 960, 1250))
    rows = grades.grade_caption("今天天氣好", FIRST, far)
    assert [row["delta_ms"] for row in rows if "delta_ms" in row] == [51, 20, 0, 50] and [row["grade"] for row in rows if "delta_ms" in row] == ["unreliable", "independent", "independent", "independent"]
    guessed = pieces((0, 2, 100, 500), (2, 5, 520, 1200), basis="interpolated")
    assert {reason for _pos, grade, reason in graded(guessed) if grade == "unreliable"} == {"unconfirmed"}
    assert {reason for _pos, _grade, reason in graded(None, None, guessed)} == {"unmeasured:interpolated", "unmeasured:interpolated/interpolated", "inside_unit"}
    assert graded(first=[]) == [] and graded(text="，。") == []


def test_silence_confirms_a_place_that_nobody_else_measured():
    asked = []

    def pause(start, end, side):
        asked.append((start, end, side))
        return (460, 530) if side == "gap" and start == 500 else None
    assert [grade for _pos, grade, _reason in graded(None, pause)] == ["unreliable", "whole", "independent", "whole", "unreliable", "unreliable"]
    assert asked == [(100, 100, "start"), (500, 520, "gap"), (900, 900, "gap"), (1200, 1200, "end")]
    apart = pieces((0, 2, 100, 300), (2, 4, 310, 900), (4, 5, 900, 1200))
    row, = [row for row in grades.grade_caption("今天天氣好", FIRST, apart, pause) if row["pos"] == 2]
    assert row["reason"] == "pause" and row["pause_ms"] == [460, 530] and row["delta_ms"] == 190 and row["at_ms"] == [500, 520]
    assert grades.counts(grades.grade_caption("今天天氣好", FIRST, None, pause)) == dict(independent=1, whole=2, unreliable=3) and grades.counts([]) == dict.fromkeys(grades.GRADES, 0) == grades.counts(None)


def test_a_piece_of_a_line_reads_its_own_places():
    rows = [dict(pos=pos, grade="independent", at=pos * 100) for pos in (0, 2, 4, 6, 9)]
    text = "今天 天氣很好。"
    assert grades.slice_rows(rows, text, "天氣很好") == [dict(pos=0 + pos, grade="independent", at=at) for pos, at in ((1, 400), (3, 600), (4, 900))]
    assert grades.slice_rows(list(reversed(rows)), text, "今天") == [dict(pos=2, grade="independent", at=200), dict(pos=0, grade="independent", at=0)]
    assert grades.slice_rows(rows, text, "今") == [dict(pos=0, grade="independent", at=0), dict(pos=1, grade="independent", at=200)]
    assert grades.slice_rows(list(reversed(rows)), text, "今")[1]["at"] == 200                     # 後面最近的那個位置
    assert grades.slice_rows(rows, text, "天") is None and grades.slice_rows(rows, text, "沒有") is None and grades.slice_rows(rows, text, "  ") is None
    assert rows[1] == dict(pos=2, grade="independent", at=200)


def track(length_ms, *silent):
    clock = np.arange(length_ms * 16) / RATE
    sound = .3 * np.sin(2 * np.pi * 1000 * clock) + .1 * np.sin(2 * np.pi * 1700 * clock)
    for start, end in silent:
        sound[start * 16:end * 16] = 1e-4 * np.sin(2 * np.pi * 900 * clock[start * 16:end * 16])
    return sound.astype(np.float32)


def test_a_pause_is_found_where_it_is_also_after_the_first_minute():
    silent = [(2000, 2200), (59_900, 60_150), (70_000, 70_300), (75_000, 75_040)]
    band = grades.SpeechBand(track(80_000, *silent), RATE)
    for start, end in silent[:3]:
        for side, at in (("end", start), ("start", end), ("gap", (start + end) // 2)):
            found = band.pause(at, at, side)
            assert found is not None and abs(found[0] - start) <= 40 and abs(found[1] - end) <= 40, (start, side)
        for side, at in (("end", end), ("start", start), ("gap", end + 150), ("gap", start - 150)):
            assert band.pause(at, at, side) is None, (start, side)
    assert band.pause(75_020, 75_020) is None                                                     # 太短，不是停頓
    assert band.pause(40_000, 40_000) is None                                                     # 一直在說話
    assert band.pause(1500, 2010, "end") is not None and band.pause(2190, 2500, "start") is not None
    assert grades.SpeechBand(np.zeros(0, np.float32), RATE).pause(0, 0) is None and grades.SpeechBand(track(150), RATE).pause(50, 50) is None


def test_a_pause_at_the_very_end_counts():
    band = grades.SpeechBand(track(3000, (2700, 3000)), RATE)
    start, end = band.pause(2700, 2700, "end")
    assert abs(start - 2700) <= 40 and 2940 <= end <= 3000


def test_which_row_a_line_reads():
    from types import SimpleNamespace
    row = lambda text, **more: dict(text=text, caption_arbitration=dict(forced_alignment=dict(boundaries=[dict(pos=0, grade="independent"), dict(pos=2, grade="whole"), dict(pos=4, grade="independent")], **more)))
    project = SimpleNamespace(asr_evidence={"cue-align:a": row("今天天氣", boundary_policy="v9"), "cue-align:empty": dict(text="今天", caption_arbitration={}), "cue-align:bad": "x"})
    line = lambda identity, text, refs=(): SimpleNamespace(id=identity, text=text, evidence_refs=list(refs))
    rows, reason = grades.caption_boundaries(project, line("a", "今天天氣"))
    assert reason == "v9" and [item["pos"] for item in rows] == [0, 2, 4]
    rows[0]["pos"] = 99
    assert grades.caption_boundaries(project, line("a", "今天天氣"))[0][0]["pos"] == 0
    assert grades.caption_boundaries(project, line("b", "天氣", ["cue-align:a"])) == ([dict(pos=0, grade="whole"), dict(pos=2, grade="independent")], "evidence_slice")
    assert grades.caption_boundaries(project, line("b", "天氣", ["other:a"])) == ([], "no_caption_alignment") and grades.caption_boundaries(project, line("bad", "天氣")) == ([], "no_caption_alignment")
    assert grades.caption_boundaries(project, line("a", "改過了")) == ([], "text_changed") and grades.caption_boundaries(project, line("empty", "今天")) == ([], "not_graded")
    assert grades.caption_boundaries(project, line("empty", "天氣", ["cue-align:a"]))[1] == "evidence_slice"


# ---------------------------------------------------------------- 每個字的時間從哪裡來

def even(count=5, shift=0., unit="s", bump=0.):
    rows = [[1. + index * .2, 1. + (index + 1) * .2] for index in range(count)]
    rows[count // 2][0] += bump
    rows[-2][1] += shift
    return [dict(start=a, end=b) for a, b in rows] if unit == "s" else [dict(start_ms=a * 1000, end_ms=b * 1000) for a, b in rows]


def moss(words, **arbitration):
    return dict(primary_source="moss-v2", words=words, caption_arbitration=dict(timing_evidence=dict(independent_acoustic=False), **arbitration))


@pytest.mark.parametrize("unit", ["s", "ms"])
def test_letters_spread_evenly_over_a_sentence_are_an_estimate(unit):
    assert clocks.estimated_word_timing(moss(even(unit=unit))) and clocks.estimated_word_timing(moss(even(4, unit=unit))) and clocks.estimated_word_timing(moss(even(unit=unit, bump=.0019)))
    for words in (even(3, unit=unit), even(unit=unit, bump=.0025), even(unit=unit, bump=-.0025), even(unit=unit, shift=.0025), even(unit=unit, shift=-.0025), [], [*even(unit=unit), {}]):
        assert not clocks.estimated_word_timing(moss(words))


def test_only_the_old_program_is_suspected():
    assert not clocks.estimated_word_timing({**moss(even()), "primary_source": "firered"})
    row = moss(even())
    row["caption_arbitration"]["timing_evidence"]["independent_acoustic"] = True
    assert not clocks.estimated_word_timing(row) and not clocks.estimated_word_timing({}) and not clocks.estimated_word_timing(dict(caption_arbitration=None))
    for basis, estimated in (("uniform_display_estimate", True), ("unavailable", True), ("model", False)):
        assert clocks.estimated_word_timing(dict(caption_arbitration=dict(word_timing=dict(basis=basis)))) is estimated
    assert clocks.estimated_word_timing(dict(caption_arbitration=dict(timing_degradation=dict(display_estimates=[1])))) and not clocks.estimated_word_timing(dict(caption_arbitration=dict(timing_degradation=dict(display_estimates=[]))))


@pytest.mark.parametrize("row, options, expected", [
    (dict(link_source="x", acoustic_word_observation=True), dict(manual=True), ("manual_locked", "manual_locked")), (dict(link_source="youtube"), {}, ("website_onset", "estimated")), (dict(link_source="youtube"), dict(site_end=True), ("website_onset", "website_end")), ({}, dict(site_start=True), ("website_onset", "estimated")),
    (dict(acoustic_word_observation=True), dict(forced=True), ("acoustic_refinement", "acoustic_refinement")), (dict(caption_arbitration=dict(acoustic_boundary_refinement=dict(x=1))), {}, ("acoustic_refinement", "acoustic_refinement")),
    ({}, dict(forced=True), ("forced_alignment", "forced_alignment")), (dict(cue_alignment=dict(x=1)), {}, ("forced_alignment", "forced_alignment")), (dict(primary_source="m", words=[1], caption_arbitration=dict(word_timing=dict(basis="unavailable"))), {}, ("unverified", "unverified")),
    (dict(primary_source="m", words=[1], caption_arbitration=dict(word_timing=dict(basis="uniform_display_estimate"))), {}, ("estimated", "estimated")), (dict(primary_source="m", words=[1]), {}, ("asr_model", "asr_model")), (dict(primary_source="m", caption_arbitration=dict(acoustic_words=[1])), {}, ("asr_model", "asr_model")),
    (dict(primary_source="m"), {}, ("unverified", "unverified")), (dict(words=[1]), {}, ("unverified", "unverified")), ({}, {}, ("unverified", "unverified"))])
def test_every_time_says_where_it_comes_from(row, options, expected):
    assert tuple(clocks.word_clock(row, **options)) == expected


@pytest.mark.parametrize("text, seconds, odd", [("1,234", 3.1, True), (" 三百五 ", 3.1, True), ("１２", 3.1, True), ("2024", 3., False), ("第3", 5, False), ("你好", 5, False), ("", 5, False)])
def test_a_number_that_lasts_too_long_is_suspicious(text, seconds, odd):
    assert clocks.suspicious_numeric_word(text, 1., 1. + seconds) is odd
