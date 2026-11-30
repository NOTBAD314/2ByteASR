import pytest

import subtitle_core
from twobyteasr.recognition.transcript_data import SpeechSegment, SubtitleCue
from twobyteasr.subtitle_rules.grouping_acoustics import grouping_acoustic_evidence
from twobyteasr.subtitle_rules.language_rules import language_scope
from twobyteasr.subtitle_rules.timing import relock_display_timing


def segment(i, text, start, end, speaker="A"):
    return SpeechSegment(i, start, end, text, .9, [], speaker=speaker)


def ctc(text, start, end):
    return dict(text=text, start=start, end=end,
                timing_basis="firered_ctc_measured", source_window_id=1)


def test_numeric_and_phonetic_spans_keep_the_measured_gaps():
    a, b = segment(1, "她买20只", 0., 1.5), segment(2, "还有五只", 1.8, 2.8)
    words = [ctc("他", .1, .2), ctc("买", .2, .3), ctc("二", .3, .45),
             ctc("十", .45, .65), ctc("只", .65, 1.25),
             ctc("还", 1.84, 2), ctc("有", 2, 2.15), ctc("五", 2.16, 2.3), ctc("只", 2.3, 2.5)]
    source, pauses = grouping_acoustic_evidence([a, b], words)
    spans = source[0][1]
    assert [w["text"] for w in spans] == ["她", "买", "20", "只"]
    assert (spans[2]["start_ms"], spans[2]["end_ms"]) == (300, 650)
    assert spans[0]["basis"] == spans[2]["basis"] == "firered_source_span"
    assert pauses[5]["gap_ms"] == 590
    assert 3 not in pauses
    assert not grouping_acoustic_evidence([a, b], [dict(w, timing_basis="estimate") for w in words])[1]


def test_unmapped_middle_keeps_surrounding_evidence_without_inventing_a_pause():
    a = segment(1, "我们更换方案", 0., 2.)
    raw = [ctc(char, start, start+.08)
           for char, start in zip("我们找出方案", [.1, .2, .3, .4, 1.3, 1.4])]
    [(source, words)], pauses = grouping_acoustic_evidence([a], raw)
    assert source is a
    assert [(w["start"], w["text"]) for w in words] == [(0,"我"), (1,"们"), (4,"方"), (5,"案")]
    assert 4 not in pauses


@pytest.mark.parametrize(("left", "right", "bad", "reason"), [
    ("这段演出", "松弛感十足", "这段演出松弛", "productive_nominal_suffix_split"),
    ("这段演出", "松弛感十足", "这段演出松弛感", "nominal_description_predicate_split"),
    ("第一个目标", "三轮不会完成", "第一个目标三轮不", "negation_without_predicate"),
    ("存档的位置对不对", "下一关还要保存", "存档的位置对不对下一关", "question_tail_then_new_topic"),
    ("这就是一个队友了", "只要大家配合好", "这就是一个队友了只要", "conditional_clause_attached_to_previous_line"),
])
def test_retry_rejects_new_semantic_damage_across_the_whole_window(left, right, bad, reason):
    from twobyteasr.subtitle_rules.ai_boundary_policy import (commercial_phrase_split, inspect,
                                                               select_model_boundary_domain)
    from twobyteasr.subtitle_rules.grouping_quality import quality_for_segments
    from twobyteasr.subtitle_rules.grouping_quality_request import correction_regression

    rows = [segment(1, left, 0., 2.), segment(2, right, 2., 4.)]
    with language_scope("zh"):
        quality = quality_for_segments(rows, acoustic_evidence=((), {}))
        select_model_boundary_domain(quality)
        good = [len(left), quality.total]
        worse = [len(bad), quality.total]
        reasons = {issue.get("reason") for issue in inspect(quality, worse, advisory=True)}
        assert reason in reasons or commercial_phrase_split(quality, len(bad)) == reason
        assert correction_regression(quality, good, worse, 0, quality.total)


def test_conditional_restart_is_an_offered_boundary_after_aspect_particle():
    from twobyteasr.subtitle_rules.ai_boundary_policy import break_candidates, select_model_boundary_domain
    from twobyteasr.subtitle_rules.grouping_quality import quality_for_segments

    left = "这个机会已经错过了"
    rows = [segment(1, left, 0., 2.), segment(2, "只要下次能赶上就行", 2., 4.)]
    with language_scope("zh"):
        quality = quality_for_segments(rows, acoustic_evidence=((), {}))
        select_model_boundary_domain(quality)
        assert len(left) in break_candidates(quality)


@pytest.mark.parametrize("fps", [24, 25, 30, 50, 60, 30000/1001, 60000/1001])
def test_final_display_uses_frame_union_and_preserves_acoustic_pause(fps):
    rows = [SubtitleCue(1, 0., 1., "前一条", speaker="A"),
            SubtitleCue(2, .2, .8, "包含的字幕", speaker="B"),
            SubtitleCue(3, 1.35, 2., "下一条", speaker="B")]
    receipt = {"acoustic_ms": [0, 950], "measured_pause_after_ms": 400}
    rows[0].display_timing_receipt = receipt.copy()
    with language_scope("zh"):
        relock_display_timing(rows, 8., fps, stage="final_display")
    assert rows[0].end == rows[2].start
    assert rows[0].display_timing_receipt == receipt
    assert rows[1].end < rows[2].start
    saved = subtitle_core.deserialize_cues(subtitle_core.serialize_cues(rows))
    assert saved[0].display_timing_receipt == receipt
    assert saved[0].end == saved[2].start


@pytest.mark.parametrize(("milliseconds", "should_bridge"),
                         [(16.667, True), (33.333, True), (100, True),
                          (200, True), (350, True), (499, True), (500, True), (501, False)])
def test_final_display_threshold_includes_exactly_500ms(milliseconds, should_bridge):
    rows = [SubtitleCue(1, 0., 1., "前一句"),
            SubtitleCue(2, 1.+milliseconds/1000, 3., "后一句")]
    with language_scope("zh"):
        relock_display_timing(rows, 8., 60, stage="final_display")
    assert (rows[0].end == rows[1].start) is should_bridge


def test_single_frame_hidden_cue_and_manual_boundary():
    a = SubtitleCue(1, 0., 1., "显示")
    hidden = SubtitleCue(2, 1., 1.1, "隐藏")
    hidden.hidden = True
    b = SubtitleCue(3, 61/60, 2., "仍可见")
    c = SubtitleCue(4, 2.18, 3., "锁定", timing_locked=True)
    with language_scope("zh"):
        relock_display_timing([a, hidden, b, c], 8., 60, stage="final_display")
    assert a.end == b.start
    assert hidden.end == 1.1
    assert b.end == 2. and c.start == 2.18


def test_partial_acoustic_word_spans_survive_project_and_json_export(tmp_path):
    from twobyteasr.exports.studio_subtitle_export import _json_word_timing
    from twobyteasr.projects.studio_project import (
        StudioCue, StudioMedia, SubtitleProject, load_project, save_project,
    )
    from twobyteasr.subtitle_rules.grouping_acoustics import cue_acoustic_word_spans

    text = "她换了 20 个"
    sources = {
        0: (1, dict(text="她", start_ms=100, end_ms=240, basis="firered_source_span")),
        3: (5, dict(text="20", start_ms=450, end_ms=670, basis="firered_source_span")),
    }
    pieces = cue_acoustic_word_spans(text, 0, 6, sources)
    cue = StudioCue("original", 0, 1000, text)
    cue.transform["display_timing_receipt"] = {
        "acoustic_word_spans": {"text": text, "pieces": pieces},
    }
    project = SubtitleProject(media=StudioMedia(path="x.wav", duration_ms=1500), cues=[cue])
    reopened = load_project(save_project(project, tmp_path/"candidate.2byteproj"))
    row = reopened.cues[0]
    timing = _json_word_timing(reopened, row)
    assert timing["source"] == "mapped_source"
    assert [(p["text"], p["char_start"], p["char_end"]) for p in timing["pieces"]] == [
        ("她", 0, 1), ("20", 4, 6)]
    assert [(p["start_ms"], p["end_ms"]) for p in timing["pieces"]] == [(100, 240), (450, 670)]
    row.text = "我换了 20 个"
    assert _json_word_timing(reopened, row)["pieces"] == []
