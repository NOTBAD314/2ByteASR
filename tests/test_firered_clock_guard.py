"""Tail evidence must survive grouping and remain distinguishable from the raw AED word."""
from copy import deepcopy
import numpy as np
import pytest
import subtitle_core as core
import moss_firered_pipeline as pipeline
from twobyteasr.recognition import asr, asr_schema, word_timing_provenance as clocks
from twobyteasr.studio.caption_trace import _timing_stages
from twobyteasr.subtitle_rules.grouping_quality import boundary_timing_basis, cues_from_quality

RATE = 16000


def recognized(monkeypatch, pcm, *, spans=None, text="开门开门", regions=(), state="measured",
               extra=None):
    spans = spans or [["开", .1, .3], ["门", .3, 1.8], ["开", 3., 3.2], ["门", 3.2, 3.4]]
    raw = dict(segment_id=1, text=text, timestamp=spans, timestamp_geometry="validated",
               timestamp_source="ctc_forced_alignment", transcription_status="success")
    if state:
        raw["timestamp_reliability"] = state
    jobs = [dict(segment_id=1, offset=0., duration=4.)]
    answers = [raw]
    if extra is not None:
        jobs.append(dict(segment_id=2, offset=extra, duration=2.))
        answers.append(dict(segment_id=2, text="回头", timestamp_reliability="estimated",
                            alignment_status="failed", transcription_status="success"))
    original = asr_schema.normalize_firered_worker_result(dict(results=answers), jobs)
    saved = deepcopy(original)
    monkeypatch.setattr(asr, "transcribe_firered_reference", lambda *a, **kw: original)
    rows = asr.transcribe_primary_reference("firered", "unused", regions, pcm, 6.)
    assert original == saved
    return rows


def speech():
    x = np.zeros(6*RATE, dtype=np.float32)
    x[1600:8000] = .25
    x[48000:54400] = -.1
    return x


@pytest.mark.parametrize("regions", [[], [{"start":0, "end":.55}, {"start":3., "end":3.6}],
                                     [{"start":.25, "end":.35}, {"start":0, "end":4.}]])
def test_split_before_vad_assignment_without_changing_repeated_speech(regions, monkeypatch):
    rows = recognized(monkeypatch, speech(), regions=regions)
    assert [(r["text"], r["start"], r["end"]) for r in rows] == [("开门", .1, .5), ("开门", 3., 3.4)]
    assert sum(len(r["tokens"]) for r in rows) == 4
    assert rows[0]["firered_pause"]["original_ctc"][-1]["end"] == 1.8
    assert rows[0]["tokens"][-1]["end_basis"] == clocks.ACOUSTIC_TIME
    assert "firered_pause" not in rows[1]


@pytest.mark.parametrize("condition", ["voice", "low", "absent", "nan", "short", "unproven", "truncated"])
def test_insufficient_evidence_keeps_original_bounds(monkeypatch, condition):
    pcm = speech()
    if condition == "voice":
        pcm[8000:28800] = .4
    elif condition == "low":
        pcm[8000:28800] = .00015
    elif condition == "absent":
        pcm[:] = 0.
    elif condition == "nan":
        pcm[12200] = np.nan
    elif condition == "short":
        pcm[8000:23000] = .08
    elif condition == "truncated":
        pcm = pcm[:18000]
    rows = recognized(monkeypatch, pcm, state="" if condition == "unproven" else "measured")
    words = [w for r in rows for w in r["tokens"]]
    assert words[1]["end"] == 1.8
    if condition == "unproven":
        s = pipeline.build_alternate_primary_segments(rows, [], core, "firered")[0]
        saved = dict(primary_source=s.primary_source, caption_arbitration=s.caption_arbitration)
        assert clocks.word_clock(saved) == (clocks.UNVERIFIED_TIME,)*2
        assert boundary_timing_basis([s], [], .3, "end", "开") == "estimate"
        assert all(not stage.word_starts for stage in _timing_stages(saved, "segment:1", 0))
    else:
        assert all("firered_pause" not in r for r in rows)


def test_mixed_clock_is_preserved_for_grouping_and_clickable_raw_evidence(monkeypatch):
    rows = recognized(monkeypatch, speech())
    segment = pipeline.build_alternate_primary_segments(rows, [], core, "firered")[0]
    arb = segment.caption_arbitration
    tokens = arb["word_timing"]["measured_words"]
    assert tokens[1]["end_ms"] == 500 and tokens[1]["end_basis"] == clocks.ACOUSTIC_TIME
    row = dict(primary_source=segment.primary_source, caption_arbitration=arb, words=tokens)
    assert clocks.word_clock(row) == (clocks.MODEL_TIME, clocks.ACOUSTIC_TIME)
    assert clocks.word_clock(row, word=tokens[0]) == (clocks.MODEL_TIME, clocks.MODEL_TIME)
    assert boundary_timing_basis([segment], [], .5, "end", "门") == clocks.ACOUSTIC_TIME
    (cue,), _, _ = cues_from_quality([segment], [2])
    assert cue.end_timing_basis == clocks.ACOUSTIC_TIME and cue.end == .5
    saved = deepcopy(row)
    del saved["caption_arbitration"]["word_timing"]["measured_words"]
    saved["words"] = [{k: t[k] for k in ("text", "start_ms", "end_ms")} for t in tokens]
    assert clocks.word_clock(saved) == (clocks.MODEL_TIME, clocks.ACOUSTIC_TIME)
    stages = list(_timing_stages(saved, "segment:1", 100))
    assert "静音" in stages[0].detail and "500 ms" in stages[0].detail
    raw = next(s for s in stages if s.name.startswith("原始词时"))
    assert raw.word_starts == (100, 300) and "1.800" in raw.detail and raw.value is None


@pytest.mark.parametrize(("transcript", "expected"), [
    ("open open door42", "open open door42"), ("openopen door 42", "openopen door 42"),
    ("open missing door42", "open missing door42")])
def test_only_literal_separators_of_a_fully_matched_window_are_restored(monkeypatch, transcript, expected):
    spans = [["open", .1, .2], ["open", .2, .3], ["door", .3, .4], ["42", .4, .5]]
    row, = recognized(monkeypatch, speech(), spans=spans, text=transcript)
    assert row["text"] == expected
    if "missing" in transcript:
        assert not row["tokens"]
        assert len(row["firered_pause"]["estimated_window"]["conflicting_words"]) == 4


def test_unplaced_primary_transcript_cannot_be_relabelled_or_silently_dropped(monkeypatch):
    rows = recognized(monkeypatch, speech(), state="estimated")
    assert [r["text"] for r in rows] == ["开门开门"]
    assert not rows[0]["tokens"]
    segment, = pipeline.build_alternate_primary_segments(rows, [], core, "firered")
    assert segment.caption_arbitration["word_timing"]["basis"] == "uniform_display_estimate"
    assert "推算" in next(_timing_stages(dict(caption_arbitration=segment.caption_arbitration),
                                      "segment:1", 0)).detail


def test_overlapping_failed_window_goes_to_review_not_the_main_text(monkeypatch):
    rows = recognized(monkeypatch, speech(), extra=3.3)
    assert "".join(r["text"] for r in rows) == "开门开门"
    segments = pipeline.build_alternate_primary_segments(rows, [], core, "firered")
    stages = [s for seg in segments for s in _timing_stages(
        dict(caption_arbitration=seg.caption_arbitration), "segment:1", 0) if "回头" in s.detail]
    assert len(stages) == 1 and stages[0].value is None and stages[0].audio_ms == 3300


def test_failed_window_with_clear_ownership_is_a_separate_estimate(monkeypatch):
    rows = recognized(monkeypatch, speech(), extra=4.)
    assert rows[-1]["text"] == "回头" and not rows[-1]["tokens"]
    assert [rows[-1][k] for k in ("start", "end")] == [4., 6.]


def test_window_ownership_clips_overlap_without_gluing_english(monkeypatch):
    jobs = [dict(offset=0., duration=38., segment_id=1), dict(offset=36., duration=38., segment_id=2)]
    data = [dict(segment_id=1, text="open the door", timestamp=[["open", 36.2, 36.7],
                  ["the", 37.1, 37.3], ["door", 37.3, 37.9]]),
            dict(segment_id=2, text="open the door", timestamp=[["open", .2, .7],
                  ["the", 1.1, 1.3], ["door", 1.3, 1.9]])]
    result = asr_schema.normalize_firered_worker_result(dict(results=data), jobs)
    assert [r["text"] for r in result["segments"]] == ["open", "the door"]
    monkeypatch.setattr(asr, "transcribe_firered_reference", lambda *a, **kw: result)
    rows = asr.transcribe_primary_reference("firered", "unused", [], None, 74.)
    assert [r["text"] for r in rows] == ["open the door"]


def test_small_overlap_cannot_hide_a_long_unplaced_window_from_completion(monkeypatch):
    from twobyteasr.recognition.run_context import RuntimeContext
    from twobyteasr.recognition import speech_coverage, transcript_delivery
    jobs = [dict(offset=0., duration=38., segment_id=1), dict(offset=36., duration=38., segment_id=2)]
    data = [dict(segment_id=1, text="回头", timestamp=[["回", 35.7, 35.9], ["头", 35.9, 36.1]],
                 timestamp_reliability="measured", timestamp_geometry="validated",
                 timestamp_source="ctc_forced_alignment"),
            dict(segment_id=2, text="接着拿地图", timestamp_reliability="estimated",
                 alignment_status="failed", transcription_status="success")]
    result = asr_schema.normalize_firered_worker_result(dict(results=data), jobs)
    monkeypatch.setattr(asr, "transcribe_firered_reference", lambda *a, **kw: result)
    rows = asr.transcribe_primary_reference("firered", "unused", [], None, 74.)
    assert [r["text"] for r in rows] == ["回头"]
    assert rows[0]["firered_pause"]["unmatched_windows"][0]["text"] == "接着拿地图"
    events = []
    monkeypatch.setattr(core, "record_run_event", lambda *a, **kw: events.append(a))
    context = RuntimeContext(job_id="fire-ownership", task_language="zh")
    state = speech_coverage.audit_primary(dict(segments=rows), [], context, duration=74., legacy=core,
            source="firered", runner=lambda *_: pytest.fail("ambiguous overlap should not be replayed"))
    gap, = speech_coverage.pending(state)
    assert 36.1 <= gap["start"] < 36.5 and gap["end"] == 74.
    assert "FireRed" in str(speech_coverage.gap_reason(gap))
    assert transcript_delivery.terminal_status(speech_coverage.counts(state), 1) == "partial_recovery"


def test_acoustic_endpoint_is_not_upgraded_by_a_fallback_clock(monkeypatch):
    from twobyteasr.subtitle_rules.grouping_acoustics import grouping_acoustic_evidence
    from twobyteasr.recognition.word_ownership import acoustic_observations
    tokens = recognized(monkeypatch, speech())[0]["tokens"]
    segment = core.SpeechSegment(1, .1, .5, "开门", .85, [], "S00")
    (_, observations), = grouping_acoustic_evidence([segment], tokens)[0]
    assert observations[-1]["end_basis"] == clocks.ACOUSTIC_TIME
    assert acoustic_observations(segment, tokens, "firered")[-1]["end_basis"] == clocks.ACOUSTIC_TIME
    assert boundary_timing_basis([segment], tokens, .5, "end", "门") == clocks.ACOUSTIC_TIME
    assert boundary_timing_basis([segment], tokens, .3, "start", "门") == "firered_word"


def test_unaligned_window_review_opens_at_the_origin_and_cannot_restore_text():
    from tests.test_listen_candidates import project
    from tests.test_clock_review_route import findings
    from twobyteasr.studio.caption_trace import inspect_caption
    p = project(["开门"])
    row = p.asr_evidence["segment:1"]
    row["caption_arbitration"]["firered_pause"] = dict(unmatched_windows=[
        dict(text="回头拿地图", start=.95, end=2.)])
    record = next(v for v in findings(p, "c0") if v["reason"]["code"] == "overlapping_window")
    assert record["suggestion"]["action"] == "none" and record["evidence"]["unmatched_ms"] == [950, 2000]
    stage = next(s for s in inspect_caption(p, "c0").stages if "回头拿地图" in s.detail)
    assert stage.reference == "segment:1" and stage.value is None and stage.audio_ms == 950


@pytest.mark.parametrize("all_dropped", [True, False])
def test_clipped_unmapped_window_retains_the_reading_as_review_evidence(monkeypatch, all_dropped):
    jobs = [dict(offset=0., duration=38., segment_id=1), dict(offset=36., duration=38., segment_id=2)]
    words = [["open", .2, .7]]
    if not all_dropped:
        words += [["door", 1.3, 1.9]]
    data = [dict(segment_id=1, text="open", timestamp=[["open", 36.2, 36.7]]),
            dict(segment_id=2, text="open missing door", timestamp=words)]
    result = asr_schema.normalize_firered_worker_result(dict(results=data), jobs)
    monkeypatch.setattr(asr, "transcribe_firered_reference", lambda *a, **kw: result)
    r, = asr.transcribe_primary_reference("firered", "unused", [], None, 74.)
    assert r["text"] == "open"
    pending, = r["firered_pause"]["unmatched_windows"]
    assert (pending["text"], pending["start"], pending["end"]) == ("open missing door", 36., 74.)


def test_unverified_time_appears_in_review_without_a_write_action():
    from tests.test_listen_candidates import project
    from tests.test_clock_review_route import findings
    p = project(["开门"])
    row = p.asr_evidence["segment:1"]
    row.update(primary_source="firered-primary", caption_arbitration=dict(
        firered_pause=dict(estimated_window=dict(text="开门", start=0., end=1.2)),
        word_timing=dict(basis="uniform_display_estimate")))
    warning = next(v for v in findings(p, "c0") if v["reason"]["code"] == "unverified_window")
    assert warning["suggestion"]["action"] == "none" and warning["evidence"]["range_basis"] == "estimated"


def measured_row(key, text, pieces):
    return dict(segment_id=key, text=text, timestamp=pieces, timestamp_source="ctc_forced_alignment",
                timestamp_reliability="measured", timestamp_geometry="validated", transcription_status="success")


def seam(monkeypatch, left, right):
    jobs = [dict(offset=0., duration=38., segment_id=1), dict(offset=36., duration=38., segment_id=2)]
    result = asr_schema.normalize_firered_worker_result(dict(results=[left, right]), jobs)
    original = deepcopy(result)
    monkeypatch.setattr(asr, "transcribe_firered_reference", lambda *a, **kw: result)
    rows = asr.transcribe_primary_reference("firered", "unused", [], None, 74.)
    assert original == result
    return rows


@pytest.mark.parametrize("earlier", [True, False])
def test_silent_neighbour_does_not_suppress_the_only_measured_reading(monkeypatch, earlier):
    prefix = [["请", 35.2, 35.5]] if earlier else []
    left = measured_row(1, ("请" if earlier else "")+"开门", [*prefix, ["开", 37.1, 37.3], ["门", 37.3, 37.6]])
    rows = seam(monkeypatch, left, measured_row(2, "<sil>", []))
    assert "".join(r["text"] for r in rows) == left["text"]
    assert [w["start"] for r in rows for w in r["tokens"]][-2:] == [37.1, 37.3]


def test_only_observed_duplicate_is_suppressed_and_actual_repeat_is_retained(monkeypatch):
    left = measured_row(1, "走走", [["走", 37.1, 37.35], ["走", 37.5, 37.8]])
    right = measured_row(2, "走", [["走", 1.12, 1.34]])
    rows = seam(monkeypatch, left, right)
    assert [w["start"] for r in rows for w in r["tokens"]] == [37.12, 37.5]
    assert "".join(r["text"] for r in rows) == "走走"


def test_unresolved_simultaneous_edge_remains_read_only(monkeypatch):
    left = measured_row(1, "回头", [["回头", 37.1, 37.6]])
    right = measured_row(2, "开门", [["开门", 1.15, 1.65]])
    row, = seam(monkeypatch, left, right)
    assert row["text"] == "开门"
    saved, = row["firered_pause"]["unmatched_windows"]
    assert (saved["text"], saved["start"], saved["end"]) == ("回头", 37.1, 37.6)


def test_actual_voice_remains_available_when_the_other_direction_is_estimated(monkeypatch):
    left = measured_row(1, "开门", [["开门", 37.1, 37.6]])
    right = dict(segment_id=2, text="准备战斗", timestamp_reliability="estimated", transcription_status="success")
    row, = seam(monkeypatch, left, right)
    assert row["text"] == "开门" and row["tokens"][0]["start"] == 37.1
    assert row["firered_pause"]["unmatched_windows"][0]["text"] == "准备战斗"


def test_ungraded_legacy_clock_cannot_reenter_via_the_same_model_timeline(monkeypatch):
    from twobyteasr.recognition.word_ownership import acoustic_observations
    rows = recognized(monkeypatch, speech(), state="")
    axis = [t for r in rows for t in r["tokens"]]
    segment = pipeline.build_alternate_primary_segments(rows, axis, core, "firered")[0]
    from twobyteasr.recognition.firered_pause import primary_clock
    assert not primary_clock(rows)
    assert not acoustic_observations(segment, axis, "firered")
    assert boundary_timing_basis([segment], axis, .3, "end", "开") == "estimate"


@pytest.mark.parametrize("alternative", ["走", "停"])
def test_crossing_both_midpoints_does_not_restore_two_simultaneous_voices(monkeypatch, alternative):
    # Each window shifts the same turn onto the other side of the 37 s cut.
    left = measured_row(1, "走", [["走", 36.85, 37.2]])
    right = measured_row(2, alternative, [[alternative, .8, 1.15]])
    row, = seam(monkeypatch, left, right)
    assert row["text"] == "走" and len(row["tokens"]) == 1
    conflict = (row.get("firered_pause") or {}).get("unmatched_windows", [])
    assert [v["text"] for v in conflict] == ([] if alternative == "走" else ["停"])


def test_reusing_primary_model_clock_is_not_a_second_vote(monkeypatch):
    from twobyteasr.recognition.firered_pause import primary_clock
    from twobyteasr.recognition.word_ownership import acoustic_observations
    rows = recognized(monkeypatch, speech())
    copy = deepcopy(rows)
    axis = primary_clock(rows)
    assert rows == copy and len(axis) == 4
    segments = pipeline.build_alternate_primary_segments(rows, axis, core, "firered")
    assert all(not s.firered_text and not s.alternate_text and not s.reference_consensus for s in segments)
    assert all(not acoustic_observations(s, axis, "firered") for s in segments)
    assert segments[0].caption_arbitration["word_timing"]["measured_words"][-1]["end_ms"] == 500
