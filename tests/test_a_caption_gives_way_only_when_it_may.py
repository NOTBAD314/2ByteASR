"""兩人字幕短暫重疊時誰讓位：只有「停留太久的尾巴」可以縮短；真的同時說話、使用者鎖定、太短讀不完，都不准動。"""
import copy
import math

import pytest

import subtitle_core  # noqa: F401  載入順序
from twobyteasr.projects.studio_project import MediaAsset, StudioCue, StudioMedia, StudioSpeaker, SubtitleProject
from twobyteasr.recognition.transcript_data import SubtitleCue
from twobyteasr.subtitle_rules import display_timing as timing


@pytest.mark.parametrize("left, right, kind", [
    ([(0, 1000)], [(1000, 2000)], "display_compensation"), ([(0, 1000)], [(999, 2000)], "acoustic"), ([(1500, 2500)], [(0, 1500)], "display_compensation"), ([], [(0, 1)], "uncertain"), ([(0, 1)], [], "uncertain"),
    ([(0, 100), (900, 1000)], [(300, 500)], "uncertain"), ([(0, 100), (400, 1000)], [(300, 500)], "acoustic"), ([(0, 100), (200, 300)], [(300, 500), (600, 700)], "display_compensation")])
def test_when_two_voices_really_overlap(left, right, kind):
    assert timing.classify_overlap(left, right) == kind and timing.classify_overlap(right, left) == kind


def said(identity, start, end, text="這是一句足夠長的字幕", speaker="S1", **more):
    return dict(id=identity, start_ms=start, end_ms=end, text=text, speaker=speaker, **more)


FIRST, SECOND = said("a", 0, 3000), said("b", 2900, 6000, speaker="S2")


@pytest.mark.parametrize("left, right, reason", [
    ({}, {}, "bounded_tail_handoff"), ({}, {"speaker": "S1"}, ""), ({"timing_locked": True}, {}, "manual_overlap_preserved"), ({}, {"preserve_overlap": True}, "manual_overlap_preserved"),
    ({}, {"start_ms": 2800}, "bounded_tail_handoff"), ({}, {"start_ms": 2799}, "sustained_or_contained_overlap"), ({}, {"start_ms": 3000}, "sustained_or_contained_overlap"), ({}, {"end_ms": 3000}, "sustained_or_contained_overlap"), ({}, {"end_ms": 3001}, "substantial_fraction_overlap"),
    ({"text": "嗯嗯嗯"}, {}, "independent_response_or_unknown_text"), ({}, {"text": "，，好的！"}, "independent_response_or_unknown_text"), ({}, {"text": ""}, "independent_response_or_unknown_text"), ({}, {"text": "四個字了"}, "bounded_tail_handoff"),
    ({}, {"end_ms": 3400}, "bounded_tail_handoff"), ({}, {"end_ms": 3399}, "substantial_fraction_overlap"), ({"text": "一二三四五六七八九十" * 3 + "一二三四"}, {}, "bounded_tail_handoff"), ({"text": "一二三四五六七八九十" * 3 + "一二三四五"}, {}, "insufficient_outgoing_reading_time"),
    ({"start_ms": 2300, "text": "四個字了"}, {}, "bounded_tail_handoff"), ({"start_ms": 2301, "text": "四個字了"}, {}, "insufficient_outgoing_reading_time"), ({"start_ms": 2000}, {"start_ms": 2850}, "bounded_tail_handoff"), ({"start_ms": 2000}, {"start_ms": 2849}, "insufficient_outgoing_reading_time")])
def test_every_limit_of_giving_way(left, right, reason):
    assert timing.editorial_handoff_reason({**FIRST, **left}, {**SECOND, **right}) == reason


def test_with_three_captions_nobody_is_shortened():
    assert timing.editorial_handoff_reason(FIRST, SECOND, third=True) == "third_caption_overlap" and timing.editorial_handoff_reason(FIRST, {**SECOND, "speaker": "S1"}, third=True) == ""


# ---------------------------------------------------------------- 一整排字幕

def plan(rows, acoustic=None, **more):
    before = copy.deepcopy(rows)
    ends, audit = timing.protect_intervals(rows, acoustic or {}, **more)
    assert rows == before
    return ends, audit


def test_a_lingering_tail_ends_where_the_next_person_begins():
    ends, audit = plan([FIRST, SECOND], {"a": [(100, 2500)], "b": [(2950, 5000)]})
    assert ends == {"a": 2900} and audit[0]["classification"] == "editorial_handoff" and audit[0]["overlap_ms"] == 100 and audit[0]["display_adjustment_ms"] == -100 and (audit[0]["left"], audit[0]["right"]) == ("a", "b")
    assert plan([SECOND, FIRST], {"a": [(100, 2500)], "b": [(2950, 5000)]})[0] == {"a": 2900}                    # 順序不影響
    assert plan([FIRST, SECOND], {})[0] == {} and plan([FIRST, SECOND], {})[1][0]["classification"] == "uncertain"    # 不知道就不動


def test_words_that_are_still_being_said_are_not_cut():
    measured = {"a": (100, 2950), "b": (2960, 5000)}
    long = [said("a", 0, 3400), said("b", 2900, 6000, speaker="S2")]
    assert plan(long, word_boundaries=measured)[0] == {"a": 2950}                                 # 最後一個字說到 2950
    assert plan(long, word_boundaries={"a": (100, 2700), "b": (2960, 5000)})[0] == {"a": 2900}
    both = plan(long, word_boundaries={"a": (100, 3100), "b": (2960, 5000)})
    assert both[0] == {"a": 3100} and both[1][0]["classification"] == "acoustic"                   # 真的同時說話，只去掉多留的尾巴
    assert plan(long, word_boundaries={"a": (100, 3100), "b": (2960, 5000)}, verified_pairs={("b", "a")})[0] == {}     # 已證實同時說話，保留
    assert plan([{**long[0], "timing_locked": True}, long[1]], word_boundaries=measured) == ({}, [])


def test_nested_and_third_captions_are_still_listed():
    rows = [said("a", 0, 5000), said("b", 1000, 2000, speaker="S2"), said("c", 4900, 8000, speaker="S3")]
    ends, audit = plan(rows, {"a": [(0, 4500)], "b": [(1100, 1900)], "c": [(5000, 7000)]})
    assert [(pair["left"], pair["right"], pair["classification"]) for pair in audit] == [("a", "b", "acoustic"), ("a", "c", "editorial_handoff")] and ends == {"a": 4900}
    crowded = [said("a", 0, 5000), said("b", 4890, 8000, speaker="S2"), said("c", 4900, 8000, speaker="S3")]
    ends, audit = plan(crowded, {"a": [(0, 4500)], "b": [(5000, 7000)], "c": [(5000, 7000)]})
    assert {pair["display_decision"] for pair in audit if pair["left"] == "a"} == {"third_caption_overlap"}


def test_a_deliberate_hold_for_the_same_speaker_is_kept():
    from twobyteasr.subtitle_rules.display_continuity import VERSION
    held = said("a", 0, 3100, display_handoff=dict(version=VERSION, base_display_interval_ms=[0, 2900], display_interval_ms=[0, 3100]))
    rows = [held, said("b", 3000, 6000, speaker="S2"), said("c", 3100, 6000)]
    ends, audit = plan(rows, {"a": [(0, 2800)], "b": [(3050, 5000)], "c": [(3150, 5000)]})
    assert ends == {} and audit[0]["classification"] == "bounded_display_hold" and audit[0]["hold_only_overlap"]
    moved = [{**held, "end_ms": 3101}, *rows[1:]]                                                # 時間後來改過，就不再是當初的安排
    assert plan(moved, {"a": [(0, 2800)], "b": [(3050, 5000)], "c": [(3150, 5000)]})[0]["a"] == 3000


# ---------------------------------------------------------------- 工程裡的字幕

def words(text, *times):
    return [dict(text=piece, start_ms=start, end_ms=end) for piece, (start, end) in zip(text, times)]


def film(**receipt):
    project = SubtitleProject(media=StudioMedia("片.mp4", duration_ms=9000), cues=[StudioCue("a", 0, 3000, "今天天氣真好", speaker_id="S1", evidence_refs=["e"]), StudioCue("b", 2900, 6000, "我們出門去玩吧", speaker_id="S2")],
                              speakers=[StudioSpeaker("S1", "甲"), StudioSpeaker("S2", "乙")])
    project.validate()
    project.asr_evidence = {"e": dict(start_ms=0, end_ms=3000, speaker_id="S1")}
    project.studio_state["caption_timeline"] = dict(version=1, instances={"a": dict(text="今天天氣真好", words=words(["今天", "天氣", "真好"], (100, 700), (800, 1500), (1600, 2400)), word_alignment="exact_token_text", acoustic_word_observation=True, **receipt)})
    return project


def test_measured_words_survive_a_spelling_fix_in_the_middle():
    project = film()
    first = project.cues[0]
    assert timing.project_word_boundaries(project, first) == (100, 2400)
    for text, expected in (("今天，天汽真好。", (100, 2400)), ("今兒天氣真好", (None, 2400)), ("今天天氣真棒", (100, None)), ("完全改寫", (None, None))):
        first.text = text
        assert timing.project_word_boundaries(project, first) == expected, text
    first.text = "今天天氣真好"
    row = project.studio_state["caption_timeline"]["instances"]["a"]
    first.text = "今天，天汽真好。"
    row["word_alignment"] = "estimated"
    assert timing.project_word_boundaries(project, first) == (None, None)
    row["word_alignment"], row["text"] = "exact_token_text", "別的句子"
    assert timing.project_word_boundaries(project, first) == (None, None)
    row["words"] = []
    assert timing.project_word_boundaries(project, first) == (None, None)


def test_overlap_is_only_proven_by_separate_recordings():
    project = film()
    a, b = project.cues
    b.evidence_refs = ["f"]
    project.asr_evidence = {"e": dict(speaker_id="S1", speaker_independent=True, independent_speech_intervals=[dict(start_ms=100, end_ms=2950)]), "f": dict(speaker_id="S2", speaker_independent=True, independent_speech_intervals=[dict(start=2.92, end=5.0)])}
    assert timing.independent_overlap_verified(project, a, b) and timing._verified_overlap_pairs(project) == {("a", "b")}
    project.asr_evidence["f"]["speaker_independent"] = "yes"
    assert not timing.independent_overlap_verified(project, a, b) and timing._verified_overlap_pairs(project) == set()
    project.asr_evidence["f"].update(speaker_independent=True, speaker_id="S1")                    # 是別人的錄音
    assert not timing.independent_overlap_verified(project, a, b)
    project.asr_evidence["f"].update(speaker_id="S2", independent_speech_intervals=[dict(start_ms=2950, end_ms=5000)])
    assert not timing.independent_overlap_verified(project, a, b)
    project.asr_evidence["e"]["verified_overlap_with"] = ["b"]
    assert timing.independent_overlap_verified(project, a, b) and timing.independent_overlap_verified(project, b, a)


def test_broken_times_in_the_evidence_are_skipped():
    project = film()
    project.asr_evidence["e"]["spans"] = [dict(start_ms=5, end_ms=9), dict(start=.001, end=.004), dict(start_ms=9, end_ms=9), dict(start_ms=8, end_ms=2), dict(start_ms=math.nan, end_ms=4), dict(end_ms=4), "x", dict(start_ms="z", end_ms=4), dict(start_ms=5, end_ms=9)]
    project.asr_evidence["e"]["other"] = "not a list"
    assert timing._evidence_points(project, project.cues[0], ("spans", "other", "none")) == [(1, 4), (5, 9)]


@pytest.mark.parametrize("rates, setting, frame", [([0, 25], 60, 40), ([], 50, 20), ([], None, 1000 / 30), ([500], 20, 50), ([None], 0, 1000 / 30), ([240], 0, 1000 / 240)])
def test_the_length_of_one_picture(rates, setting, frame):
    project = film()
    project.media_pool = [MediaAsset(asset_id=str(number), canonical_source="x", video_metadata={"fps": rate}) for number, rate in enumerate(rates)]
    project.render_settings["fps"] = setting
    assert timing.project_frame_ms(project) == pytest.approx(frame)


def test_the_whole_project_is_shortened_once_and_the_reason_is_kept():
    project = film()
    project.studio_state["caption_timeline"]["instances"]["b"] = dict(text="我們出門去玩吧", words=words(["我們", "出門去玩吧"], (2950, 3500), (3500, 5000)), word_alignment="exact_token_text", acoustic_word_observation=True)
    pairs = timing.protect_project_display_tails(project)
    a = project.cues[0]
    assert (a.start_ms, a.end_ms) == (0, 2900) and pairs[0]["display_labels"] == ["甲", "乙"] and pairs[0]["raw_labels"] == ["S1", "S2"] and pairs[0]["cue_before"] == [[0, 3000], [2900, 6000]] and pairs[0]["boundary_ms"] == 2900
    note = a.transform["display_handoff"]
    assert (note["base_display_interval_ms"], note["display_interval_ms"], note["adjustment_ms"], note["successor_id"]) == ([0, 3000], [0, 2900], -100, "b")
    report = project.generation_metadata["display_overlap_audit"]
    assert report["counts"]["editorial_handoff"] == 1 and report["changed_ends"] == {"a": 2900} and sum(report["counts"].values()) == 1
    assert timing.protect_project_display_tails(project) == [] and a.end_ms == 2900
    free = film()
    free.cues[1].start_ms = 3000
    assert timing.protect_project_display_tails(free) == [] and free.cues[0].end_ms == 3000 and "display_handoff" not in free.cues[0].transform
    for lock in ({"position_locked": True}, {"preserve_overlap": True}, {"protected_start": 1}):
        kept = film()
        kept.studio_state["caption_timeline"]["instances"]["b"] = copy.deepcopy(project.studio_state["caption_timeline"]["instances"]["b"])
        kept.cues[1].transform.update(lock)
        assert "display_handoff" not in (timing.protect_project_display_tails(kept) and kept.cues[0].transform), lock


# ---------------------------------------------------------------- 辨識流程裡的時間收據

def cue(number, start, end, text="字", speaker="S1", **more):
    result = SubtitleCue(number, start, end, text, False, speaker)
    for name, value in more.items():
        setattr(result, name, value)
    return result


def test_every_change_of_time_is_written_down():
    before = [cue(1, 1.0, 2.0, start_timing_basis="provider_word", end_timing_basis="provider_word"), cue(2, 2.2, 3.0, start_timing_basis="forced_aligner_word", end_timing_basis="guess"), cue(3, 2.1, 4.0, speaker="S2", start_timing_basis="provider_word")]
    shown = copy.deepcopy(before)
    timing.begin_display_receipts(shown, before)
    assert [row.display_timing_receipt["acoustic_ms"] for row in shown] == [[1000, 2000], [2200, None], [2100, None]]
    assert shown[0].display_timing_receipt["measured_pause_after_ms"] == 200 and "measured_pause_after_ms" not in shown[1].display_timing_receipt
    shown[0].end = 2.15
    timing.record_display_receipts(shown, "停留")
    shown[0].start = .9
    timing.record_display_receipts(shown, "提前")
    timing.record_display_receipts(shown, "沒變")
    receipt = shown[0].display_timing_receipt
    assert receipt["adjustments"] == [dict(phase="停留", before_ms=[1000, 2000], after_ms=[1000, 2150]), dict(phase="提前", before_ms=[1000, 2150], after_ms=[900, 2150])]
    assert receipt["net_adjustment_ms"] == [-100, 150] and receipt["pre_display_ms"] == [1000, 2000] and shown[1].display_timing_receipt["adjustments"] == [] and shown[1].display_timing_receipt["net_adjustment_ms"] == [0, 0]
    other = [cue(1, 0, 1)]
    timing.begin_display_receipts(other, before)
    timing.begin_display_receipts([cue(1, 0, 1, "別的字"), *copy.deepcopy(before[1:])], before)
    assert not hasattr(other[0], "display_timing_receipt")


def test_overlaps_at_the_end_are_counted_by_what_is_known():
    rows = [cue(1, 0, 2.0), cue(2, 1.5, 3.0, speaker="S2"), cue(3, 2.0, 4.0), cue(4, 3.5, 3.6)]
    for row, acoustic in zip(rows, ([0, 1600], [1550, 2900], [2100, 3400], [None, None])):
        row.display_timing_receipt = dict(acoustic_ms=acoustic)
    report = timing.final_display_overlaps(list(reversed(rows)))
    assert [(pair["left"], pair["right"], pair["scope"], pair["evidence"], pair["overlap_ms"], pair["review_required"]) for pair in report["pairs"]] == [
        (1, 2, "different_speaker", "acoustic_overlap", 500, False), (2, 3, "different_speaker", "acoustic_overlap", 1000, False), (3, 4, "same_speaker", "unknown", 100, True)]
    assert report["counts"] == {"different_speaker:acoustic_overlap": 2, "same_speaker:unknown": 1}
    rows[0].display_timing_receipt["acoustic_ms"] = [0, 1550]
    assert timing.final_display_overlaps(rows)["counts"]["different_speaker:display_only"] == 1


@pytest.mark.parametrize("row, padded", [
    (dict(moss_start=1.0, moss_end=2.0, firered_start=.92, firered_end=2.08), True), (dict(moss_start=.05, moss_end=2.0, firered_start=0, firered_end=2.08), True), (dict(moss_start=1.0, moss_end=2.0, firered_start=.95, firered_end=2.08), False),
    (dict(moss_start=1.0, moss_end=2.0, firered_start=.92, firered_end=2.0), False), (dict(moss_start=2.0, moss_end=2.0, firered_start=1.92, firered_end=2.08), False), (dict(caption_arbitration=dict(timing_evidence=dict(kind="bounded_search_window"))), True), ({}, False), (dict(moss_start="x"), False)])
def test_a_search_window_is_not_a_measurement(row, padded):
    assert timing.bounded_search_window(row) is padded


def test_which_times_of_the_evidence_count():
    project = film()
    first = project.cues[0]
    project.studio_state.pop("caption_timeline")
    spans = lambda **row: (project.asr_evidence.update(e=dict(speaker_id="S1", **row)), timing.project_acoustics(project, first, boundaries=(None, None)))[1]
    assert timing.project_acoustics(project, first, boundaries=(5, 9)) == [(5, 9)] and spans() == []
    assert spans(acoustic_start_ms=10, acoustic_end_ms=20, moss_start=1, moss_end=2) == [(10, 20)] and spans(acoustic_start_ms=20, acoustic_end_ms=10) == []
    good = dict(firered_start=1.1, firered_end=1.9, firered_alignment_confidence=.65, moss_start=1.0, moss_end=2.0)
    assert spans(**good) == [(1100, 1900)] and spans(**{**good, "firered_alignment_confidence": .64}) == [(1000, 2000)] and spans(**good, final_timing_owner="Degraded-x") == [(1000, 2000)]
    assert spans(**{**good, "firered_start": .92, "firered_end": 2.08}) == [(1000, 2000)] and spans(moss_start=2, moss_end=2) == []
    project.asr_evidence["e"] = dict(speaker_id="S2", moss_start=1, moss_end=2)
    assert timing.project_acoustics(project, first, boundaries=(None, None)) == []
    project.render_settings["_cue_domain"] = "timeline"
    receipt = dict(source_spans=[dict(source_start_ms=1000, source_end_ms=1800)], word_base_interval=[5000, 5800], word_clock_offset_ms=30)
    project.studio_state["caption_timeline"] = dict(instances={"a": receipt})
    assert spans(moss_start=.5, moss_end=1.5) == [(5030, 5530)] and spans(moss_start=1.8, moss_end=2.5) == []       # 換算成剪輯後的時間
    receipt["source_spans"] *= 2
    assert spans(moss_start=.5, moss_end=1.5) == []
