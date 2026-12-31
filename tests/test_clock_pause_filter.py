"""Only complete, adjacent acoustic endpoints can require a pause in the text."""
import pytest
import subtitle_core as core
from twobyteasr.subtitle_rules import segmentation_alignment as alignment
from twobyteasr.subtitle_rules.grouping_quality import boundary_timing_basis
from tests.test_owned_asr_clocks import primary, row, alignment as align


def sample():
    segment = core.SpeechSegment(1,0.,6.,"再见你好",.95,[],"S00")
    tokens=[dict(text="再见",start=0.,end=.5),dict(text="你",start=3.7,end=5.8),
            dict(text="好",start=5.8,end=6.)]
    return segment,tokens


@pytest.mark.parametrize("problem",["voice","whisper-timeline","paraformer-distributed",
                                    "foreign","interpolated","nearest","input_edge_fallback"])
def test_false_evidence_cannot_force_a_split(problem):
    segment,tokens = sample()
    if problem=="voice":
        segment.overlapping_speaker_conflict=True
    elif problem in ("whisper-timeline","paraformer-distributed"):
        for t in tokens:
            t["source"]=problem
    elif problem=="foreign":
        for t in tokens:
            t.update(source="qwen-forced-aligner",alignment_key="S09@0-6000")
    else:
        tokens[1]["start_basis"]=problem
    assert not alignment.firered_pause_character_boundaries([segment],tokens)
    assert 2 not in alignment.hard_break_character_offsets([segment],tokens)


def test_only_two_edges_of_a_pause_have_to_be_measured():
    s,tokens=sample()
    tokens[0]["start_basis"]="nearest"
    tokens[1]["end_basis"]="nearest"
    assert alignment.firered_pause_character_boundaries([s],tokens)[2]["gap"]==pytest.approx(3.2)


def test_absent_endpoint_does_not_turn_neighboring_words_into_one_pause():
    s,tokens=sample()
    tokens.insert(1,dict(text="啊",start=.5,end=3.7,source="paraformer-distributed"))
    assert not alignment.firered_pause_character_boundaries([s],tokens)


def test_actual_alignment_can_replace_an_estimate_without_becoming_a_second_voice():
    old=[dict(text="出",start=0.,end=5.,source="paraformer-distributed"),
         dict(text="发",start=5.,end=10.,source="paraformer-distributed")]
    clock=align("出发",4.)
    s,=primary([row("出发",tokens=old)], [clock])
    assert s.caption_arbitration["word_timing"]["basis"]=="aligner_words"
    assert not s.firered_text and not s.qwen_asr_text
    assert s.caption_arbitration["prior_display_tokens"]==old
    assert s.caption_arbitration["word_timing"]["measured_words"]==[
        dict(text="出发",start_ms=4000,end_ms=5000)]
    assert boundary_timing_basis([s],[clock],4.,"start","出")=="forced_aligner_word"


def test_mixed_timeline_keeps_only_the_owners_real_alignment():
    clock = align("出发",4.)
    wrong = align("出发",7.,"S09@0-10000")
    outside = dict(text="别走",start=11.,end=12.,source="firered")
    s,=primary([row("出发")],[clock,wrong,outside])
    assert s.caption_arbitration["word_timing"]["basis"]=="aligner_words"
    assert not s.firered_text
    assert s.caption_arbitration["forced_alignment_window"]["start"]==4.


def test_previously_paid_boundaries_survive_a_clock_upgrade_without_another_request():
    from copy import deepcopy
    from twobyteasr.recognition.run_context import RuntimeContext, activate_runtime_context
    from twobyteasr.subtitle_rules.grouping import _read_grouped_cache
    from twobyteasr.subtitle_rules.grouping_quality import CLOCK_RULE
    from twobyteasr.subtitle_rules.language_rules import language_scope
    segment, _ = sample()
    segment.timing_locked = True
    prior = core.SubtitleCue(1, .32, 5.81, segment.text, speaker="S00", timing_locked=True)
    prior.grouping_origin = "ai_accepted"
    prior.grouping_boundary_receipt = dict(check="paid-answer")
    prior.timing_basis = "quality=grouping-quality-v19-whole-lines;domain=acoustic_before_display;start=estimate;end=estimate"
    prior.acoustic_word_spans = {"text":"old-owner", "pieces":[{}]}
    saved = core.serialize_cues([prior])
    before = deepcopy(saved)
    with language_scope("zh"), activate_runtime_context(RuntimeContext(task_language="zh"), legacy=core):
        after, = _read_grouped_cache(saved, [segment])
        again, = _read_grouped_cache(core.serialize_cues([after]), [segment])
    assert saved == before
    assert after.text == prior.text and (after.start, after.end) == (0., 6.)
    assert after.grouping_boundary_receipt == prior.grouping_boundary_receipt
    assert after.grouping_origin == prior.grouping_origin
    assert not getattr(after, "acoustic_word_spans", None) and f"clock={CLOCK_RULE};" in after.timing_basis
    assert core.serialize_cues([again]) == core.serialize_cues([after])


def test_upgrading_local_clocks_does_not_invalidate_cloud_transcripts_or_paid_group_answers(monkeypatch):
    from twobyteasr.recognition.cache import cache_stage_signature
    from twobyteasr.subtitle_rules import grouping_quality
    from tests.test_ready_shard_grouping_rules import pipeline
    from twobyteasr.recognition.streaming_recognition import grouping_rule_identity
    helper = pipeline()
    local = cache_stage_signature("grouped_local")
    raw = cache_stage_signature("primary_api")
    ready = grouping_rule_identity(helper.legacy, helper.context)
    monkeypatch.setattr(grouping_quality, "CLOCK_RULE", "simulate-next-generation")
    assert cache_stage_signature("grouped_local") != local
    assert cache_stage_signature("primary_api") == raw
    assert grouping_rule_identity(helper.legacy, helper.context) != ready


def test_full_paid_cache_hit_obeys_the_current_clock_without_a_second_post(tmp_path, monkeypatch):
    from tests.test_stage9_cache_and_budget import config
    from twobyteasr.providers import llm_config
    from twobyteasr.providers.asr_provider_snapshot import resolve_provider_snapshot, GroupedBatchResult
    from twobyteasr.recognition.cache import run_cached_stage
    from twobyteasr.recognition.run_context import RuntimeContext, activate_runtime_context
    from twobyteasr.subtitle_rules.language_rules import language_scope
    monkeypatch.setattr(llm_config, "read_scoped_api_key", lambda *args: ("", "fixture"))
    context = RuntimeContext(provider_snapshot=resolve_provider_snapshot(config()), task_language="zh")
    first, _ = sample()
    first.timing_locked = True
    second = core.SpeechSegment(2, 1., 4., "等等别急", .94, [], "S01", timing_locked=True)
    source = [first, second]
    old = [core.SubtitleCue(i, s.start+.32, s.end-.19, s.text, speaker=s.speaker, timing_locked=True)
           for i, s in enumerate(source, 1)]
    for item in old:
        item.grouping_origin = "ai_accepted"
        item.timing_basis = "quality=grouping-quality-v19-whole-lines;domain=acoustic_before_display;start=estimate;end=estimate"
    charged = []
    def cached():
        def once():
            charged.append(1)
            return GroupedBatchResult(old, origin='ai', validated=True)
        return run_cached_stage("grouped", {"identity":{}, "cache_dir":str(tmp_path)}, once,
            encoder=core.serialize_cues, decoder=core.deserialize_cues,
            extra_signature={"segments":core.serialize_segments(source), "firered_tokens":[],
                             "speech_regions":[], "use_ai":True})
    with language_scope("zh"), activate_runtime_context(context, legacy=core):
        assert cached()[0].start == .32
        checked = cached()
    assert checked.cache_hit and checked.validated and charged == [1]
    assert [(c.start, c.end, c.speaker, c.text) for c in checked] == [
        (s.start, s.end, s.speaker, s.text) for s in source]
