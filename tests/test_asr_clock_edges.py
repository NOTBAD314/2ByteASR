"""Cross-check source ownership after a range re-run, edits and asymmetrical alignment."""
from copy import deepcopy

import pytest
import subtitle_core as core
import moss_firered_pipeline as pipeline
from tests.test_listen_candidates import project
from tests.test_owned_asr_clocks import primary, alignment
from twobyteasr.recognition import word_timing_provenance as clocks
from twobyteasr.recognition.cue_word_alignment import evidence_tokens
from twobyteasr.studio.caption_trace import inspect_caption
from twobyteasr.studio.caption_trace_ui import audio_position
from twobyteasr.subtitle_rules.grouping_acoustics import _measured_source_words
from twobyteasr.subtitle_rules.grouping_quality import boundary_timing_basis
from twobyteasr.timeline.studio_edit_sequence import sequence_of


@pytest.mark.parametrize("mode", ["provider", "alignment", "recovery"])
def test_dropped_words_cannot_make_fallback_look_measured(mode):
    line = dict(text="走", start=1., end=2., speaker="S00")
    token = dict(text="走",start=2.05,end=2.15)
    axis = []
    if mode == "provider":
        line["tokens"] = [token]
    else:
        axis = [dict(alignment("走",.88,"S00@1000-2000"),end=.99)]
        if mode == "recovery":
            line["source"] = "qwen_local_language_recovery"
    s, = primary([line], axis)
    assert (s.start,s.end) == (1.,2.)
    assert s.caption_arbitration["word_timing"]["basis"] == "uniform_display_estimate"
    assert not _measured_source_words(s)
    assert not s.caption_arbitration.get("forced_alignment_window")
    assert s.caption_arbitration["unassigned_word_times"] == (axis or [token])


@pytest.mark.parametrize("a,b", [("model","nearest"),("unanchored","model"),("interpolated","input_edge_fallback")])
def test_fallback_is_not_a_model_boundary_or_clickable_onset(a,b):
    token = dict(alignment("走", 1.),start_basis=a,end_basis=b)
    s, = primary([dict(text="走",start=0.,end=10.)],[token])
    arb = s.caption_arbitration
    assert not _measured_source_words(s)
    assert boundary_timing_basis([s], [token], 1., "start", "走") == (
        "forced_aligner_word" if a == "model" else "estimate")
    assert boundary_timing_basis([s], [token], 2., "end", "走") == (
        "forced_aligner_word" if b == "model" else "estimate")
    p=project(["走"])
    row = dict(text="走", start_ms=0,end_ms=10000,primary_source="qwen_local",
               caption_arbitration=deepcopy(arb),words=[dict(text="走",start_ms=1000,end_ms=2000)])
    row["caption_arbitration"]["word_timing"].pop("measured_words")
    p.asr_evidence["segment:1"]=row
    assert not evidence_tokens(p,["segment:1"])[0]
    stage=next(s for s in inspect_caption(p,"c0").stages if s.name.startswith("逐字来源"))
    assert "推算" in stage.detail
    assert bool(stage.word_starts)==(a=="model")
    assert clocks.word_clock(row)==tuple(clocks.ALIGNED_TIME if v=="model" else clocks.ESTIMATED_TIME for v in (a,b))


def test_range_alignment_is_not_source_time_and_bad_span_is_refused():
    p=project(["开门","再试"])
    ref='cue-align:range-42-c1'
    p.cues[1].evidence_refs=[ref]
    instance=dict(evidence_clock_offset_ms=4000,evidence_refs=[ref])
    p.studio_state["caption_timeline"]={"instances":{"c1":instance}}
    assert audio_position(p,200,4000,key="c1",ref=ref)==4200
    instance["evidence_refs"]=["range-other:segment:2"]
    assert audio_position(p,200,4000,key="c1",ref=ref) is None


def test_captured_timeline_is_mapped_once_through_source_and_lineage():
    p=project(["开门"]*7)
    seq=sequence_of(p)
    part=seq.segments[0]
    part.source_path=seq.source_path=p.media.path='video.wav'
    part.source_in_ms,part.source_out_ms=10000,28000
    part.timeline_in_ms,part.timeline_out_ms=0,18000
    p.generation_metadata["timeline_recognition"]={"sequence":deepcopy(seq.to_dict()),"fingerprint":"frozen"}
    assert audio_position(p,12000,12000,key="c3",ref="segment:4")==12000
    # Captured 12 s = source 22 s. A later trim and 2× rate put it at new time 5 s.
    part.source_in_ms=12000
    part.timeline_out_ms=8000
    assert audio_position(p,12000,5000,key="c3",ref="segment:4")==5000
    old=part.id
    part.id="other-use-of-same-file"
    assert audio_position(p,12000,5000,key="c3",ref="segment:4") is None
    seq.segment_lineage[part.id]=[old]
    assert audio_position(p,12000,5000,key="c3",ref="segment:4")==5000
    part.source_out_ms=21000
    assert audio_position(p,12000,5000,key="c3",ref="segment:4") is None
    assert audio_position(p,18000,5000,key="c3",ref="segment:4") is None


def test_mismatched_receipt_does_not_let_a_different_timeline_supply_the_clock():
    p=project(["开门"])
    p.generation_metadata["timeline_recognition"]={"sequence":sequence_of(p).to_dict(),"fingerprint":"other"}
    p.studio_state['caption_timeline']={'instances':{'c0':{'source_spans':[{
        'task_fingerprint':'original','evidence_refs':['segment:1']}]}}}
    assert audio_position(p,200,0,key="c0",ref="segment:1") is None


def test_marks_grade_each_owned_word_at_its_own_edges_even_after_a_shift(monkeypatch):
    from twobyteasr.recognition import cue_word_alignment as units
    p = project(["出发"])
    row = p.asr_evidence["segment:1"]
    row["words"] = [{"text": "出", "start_ms": 0, "end_ms": 300},
                    {"text": "发", "start_ms": 300, "end_ms": 500}]
    row["caption_arbitration"] = {"word_timing": {
        "basis":"aligner_words", "aligned_edges":[["nearest","model"],["model","input_edge_fallback"]]}}
    p.studio_state["caption_timeline"] = {"instances":{"c0":{"evidence_clock_offset_ms":1000}}}
    words = [units.AlignedWord("出",0,1,1000,1300,"segment:1"),
             units.AlignedWord("发",1,2,1300,1500,"segment:1")]
    monkeypatch.setattr(units,"cue_words",lambda *a,**kw: (words,"exact_token_text"))
    assert [label for word,label in clocks.caption_word_clocks(p,p.cues[0])] == [
        (clocks.ESTIMATED_TIME,clocks.ALIGNED_TIME), (clocks.ALIGNED_TIME,clocks.ESTIMATED_TIME)]


@pytest.mark.parametrize('ref', ['range-again:segment:1', 'cue-align:range-again-c1'])
def test_a_pasted_caption_does_not_move_the_original_range_audio(ref):
    from twobyteasr.timeline.caption_copy_command import capture_captions, PasteCaptionsCommand
    from twobyteasr.timeline.caption_source_receipts import source_span
    p = project(["开门"] * 6)
    seq = sequence_of(p)
    part = seq.segments[0]
    part.source_path = seq.source_path = p.media.path = "test.wav"
    cue = p.cues[1]
    p.asr_evidence[ref] = p.asr_evidence.pop("segment:2")
    cue.evidence_refs = [ref]
    task = p.generation_metadata["timeline_recognition"] = dict(
        sequence=deepcopy(seq.to_dict()), fingerprint="original",
        range=dict(window_ms=[4000,8000], cue_ids=[cue.id]))
    span = source_span(cue, p)
    receipt = dict(span, source_spans=[deepcopy(span)], evidence_clock_offset_ms=4000)
    instances = {cue.id: receipt}
    p.studio_state['caption_timeline'] = dict(version=1, instances=instances)
    cmd = PasteCaptionsCommand(p, capture_captions(p, [cue.id]), 12000)
    key, = cmd.ids
    instances.update(cmd.receipts)
    assert instances[key]['evidence_clock_offset_ms'] == 12000
    def position(at=200):
        return audio_position(p, at, 12000, key=key, ref=ref)
    assert position() == 4200 and position(4000) is None
    history = p.generation_metadata["range_recognitions"] = [dict(task['range'], fingerprint="original")]
    del p.generation_metadata["timeline_recognition"]
    assert position() == 4200
    history.append(dict(history[0], window_ms=[4100,8100]))
    assert position() is None
    history.pop()
    part.source_in_ms, part.timeline_out_ms = 2000, 11000
    assert position() is None
    p.generation_metadata["timeline_recognition"] = task
    assert position() == 1100
    task['fingerprint'] = 'replacement'
    assert position() is None
