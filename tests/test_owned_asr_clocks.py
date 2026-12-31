"""Receipt and speaker ownership at the primary → group → project boundary."""
from copy import deepcopy
import hashlib

import pytest
import subtitle_core as core
import moss_firered_pipeline as pipeline
from twobyteasr.recognition import word_timing_provenance as clocks
from twobyteasr.recognition.cue_word_alignment import evidence_tokens
from twobyteasr.subtitle_rules.grouping_acoustics import grouping_acoustic_evidence
from twobyteasr.subtitle_rules.grouping_quality import boundary_timing_basis


def row(text, speaker="S00", **kw):
    return dict(text=text, speaker=speaker, start=0., end=10., **kw)


def primary(rows, tokens):
    return pipeline.build_alternate_primary_segments(rows, tokens, core, "api")


def alignment(text, start, job="S00@0-10000"):
    return dict(text=text, start=start, end=start+1, source="qwen-forced-aligner",
                alignment_key=job.split("#")[0], alignment_job=job,
                alignment_text_sha256=hashlib.sha256(text.encode("utf8")).hexdigest())


def test_same_speaker_and_time_can_have_two_real_alignment_jobs():
    tokens = [alignment("开门", 1.), alignment("后退", 8., "S00@0-10000#2")]
    before = deepcopy(tokens)
    first, second = primary([row("开门"), row("后退")], tokens[::-1])
    for s, t in zip((first, second), tokens):
        arb = s.caption_arbitration
        window = arb["forced_alignment_window"]
        assert (window["start"], window["end"], window["token_count"]) == (t["start"], t["end"], 1)
        assert arb["word_timing"]["basis"] == "aligner_words"
        assert arb["word_timing"]["measured_words"] == [
            dict(text=t["text"], start_ms=t["start"]*1000, end_ms=t["end"]*1000)]
        assert not s.firered_text
    assert tokens == before


@pytest.mark.parametrize("legacy", [False, True])
def test_unrelated_text_or_ambiguous_old_job_does_not_time_the_current_text(legacy):
    tokens = [alignment("开门", 1.)]
    if legacy:
        tokens.append(alignment("后退", 8., "S00@0-10000#2"))
        for token in tokens:
            del token["alignment_text_sha256"]
    s, = primary([row("后退")], tokens)
    assert not s.caption_arbitration.get("forced_alignment_window")
    assert s.caption_arbitration["word_timing"]["basis"] == "uniform_display_estimate"


def test_duplicate_lines_with_overlap_cannot_both_borrow_an_unlabelled_clock():
    axis = [dict(text="走", start=1., end=1.2, timing_basis="firered_ctc_measured")]
    first, second = primary([row("走"), row("走", "S01")], axis)
    for segment in (first, second):
        assert segment.overlapping_speaker_conflict
        assert segment.caption_arbitration["word_timing"]["basis"] == "uniform_display_estimate"
        assert boundary_timing_basis([segment], axis, 1., "start", "走") == "estimate"
    sources, _ = grouping_acoustic_evidence([first, second], axis)
    assert not any(words for segment, words in sources)


@pytest.mark.parametrize("source", ["whisper-timeline", "paraformer-distributed"])
def test_coinciding_distributed_edge_is_not_a_measured_firered_boundary(source):
    token = dict(text="走", start=1., end=1.2, source=source)
    segment, = primary([row("走", tokens=[token])], [])
    assert boundary_timing_basis([segment], [token], 1., "start", "走") == "estimate"


@pytest.mark.parametrize("basis,label", [("aligner_words", clocks.ALIGNED_TIME), ("provider_words", clocks.MODEL_TIME)])
def test_saved_native_or_aligned_word_wins_over_an_independent_overlapping_hypothesis(basis, label):
    item = dict(text="走", primary_source="api-primary",
                words=[dict(text="走", start_ms=3000, end_ms=3200)],
                caption_arbitration=dict(word_timing={"basis": basis, "measured_word_count": 1},
                    acoustic_words=[dict(text="走", start_ms=1000, end_ms=1200, model="firered")]))
    old = deepcopy(item)
    assert clocks.word_clock(item) == (label, label)
    evidence, pending, _ = evidence_tokens(None, [], rows=[("segment:1", item)])
    assert not pending and evidence == [(3000, 3200, "走", "segment:1")]
    assert item == old


def test_distinct_voices_keep_their_own_time_and_no_false_guess_when_uncontested():
    a = dict(text="走", start=3., end=3.2)
    b = dict(text="走", start=1., end=1.2, timing_basis="firered_ctc_measured")
    first, second = primary([row("走", tokens=[a]), row("走", "S01", tokens=[b])], [b])
    assert [s.caption_arbitration["word_timing"]["measured_words"][0]["start_ms"] for s in (first, second)] == [3000, 1000]
    single, = primary([row("走")], [b])
    assert not single.overlapping_speaker_conflict
    assert grouping_acoustic_evidence([single], [b])[0][0][1][0]["start_ms"] == 1000


@pytest.mark.parametrize("bounds", [(1., 1.), (1., 0.), (-2., 0.), (True, 2.), (1., float("nan"))])
def test_marker_compatibility_cannot_turn_a_bad_asr_interval_into_a_real_reference(bounds):
    start, end = bounds
    for extra in ({"text": "出发"}, {}):
        with pytest.raises(ValueError):
            primary([dict(start=start, end=end, **extra)], [])


def test_recognition_and_streaming_share_the_same_acoustic_ownership_rules():
    from twobyteasr.recognition.word_ownership import acoustic_observations
    tokens = [alignment("开门", 1.), alignment("后退", 8., "S00@0-10000#2")]
    first, second = primary([row("开门"), row("后退")], tokens)
    for segment in (first, second):
        obs = acoustic_observations(segment, tokens, "test")
        assert len(obs) == 1 and obs[0]["text"] == segment.text
    two = primary([row("走"), row("走", "S01")], [])
    assert all(acoustic_observations(s, [dict(start=1., end=1.2, text="走")], "firered") == [] for s in two)


def test_speaker_with_hash_and_duplicate_job_number():
    from twobyteasr.recognition.asr import aligner_tokens
    raw = {"id": "Host#3@0-10000#2", "text": "走",
           "segments": [dict(start_ms=8000, end_ms=8300, char_start=0, char_end=1)]}
    tokens = aligner_tokens({"results": [raw]})
    assert tokens[0]["alignment_key"] == "Host#3@0-10000"
    s, = primary([row("走", "Host#3")], tokens)
    assert s.caption_arbitration["word_timing"]["basis"] == "aligner_words"


def test_locked_utterance_keeps_both_bounds_when_a_model_offers_a_shorter_window():
    from twobyteasr.subtitle_rules import grouping
    from twobyteasr.subtitle_rules.language_rules import language_scope
    from twobyteasr.recognition.run_context import RuntimeContext, activate_runtime_context

    source=dict(text="马上打开地图", speaker="S00", start=0., end=2.8,
                tokens=[dict(text="马上打开地图",start=.12,end=1.48)])
    with language_scope("zh"), activate_runtime_context(RuntimeContext(task_language="zh"),legacy=core):
        segment,=primary([source],[])
        segment.timing_locked=True
        grouped=grouping.group_subtitles([segment],use_ai=False,protect_all_source_boundaries=True,max_workers=1)
    assert [(s.text,s.start,s.end,s.timing_locked) for s in grouped]==[(source['text'],0.,2.8,True)]
