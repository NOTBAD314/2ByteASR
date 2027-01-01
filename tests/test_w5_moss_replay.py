"""Replay a real MOSS final window. The original words are replaced, not the native framing."""
import importlib.util
from pathlib import Path
import sys

import pytest

import moss_worker as worker


# 73.30 s, window offset 118.70 s, EOS after 311 tokens. The missing speaker
# at the beginning used to make the streaming parser lose all eleven successors.
MISSING_FIRST = (
    "[1.63]X[4.73][6.93][S01] X[9.63][10.33][S02] X, X X X X X X X.[13.63]"
    "[14.23][S02] X X X X X.[15.63][24.33][S02] X, X X X X X X X.[27.53]"
    "[28.23][S02] X X X X X.[29.63][31.83][S03] X[34.93][37.13][S01] X[39.83]"
    "[49.33][S01] X[51.93][52.83][S02] X, X X X X X X X.[56.03]"
    "[56.63][S02] X X X X X.[58.03][60.23][S03] X[63.33]"
)


@pytest.fixture
def native(monkeypatch):
    # Use the actual parser without installing the GPU runtime in a test job.
    path = (Path(worker.__file__).parent / "third_party" / "MOSS-Transcribe-Diarize"
            / "moss_transcribe_diarize" / "transcript_parser.py")
    spec = importlib.util.spec_from_file_location("_w5_native_moss_parser", path)
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, module)
    spec.loader.exec_module(module)
    return module.parse_transcript


def test_real_last_window_resyncs_without_inventing_a_speaker(native):
    record = dict(complete=True, generated_tokens=311, end_reason="eos")
    rows = worker.parse_window_segments(MISSING_FIRST, 73.3, 3, record, native)
    assert len(rows) == 11
    assert [(r["start"], r["end"], r["speaker"], r["text"]) for r in rows] == [
        (r.start, r.end, r.speaker, r.text) for r in native(MISSING_FIRST[MISSING_FIRST.index("[6.93]"):])]
    assert 118.70 + rows[-1]["end"] == pytest.approx(182.03)
    assert record["end_reason"] == "eos" and not record["complete"]
    assert record["truncation_reasons"] == ["missing_speaker"]
    assert record["missing_speaker_ranges"] == [[1.63, 4.73]]
    # A damaged label is not a truncated tail. Never re-hear ten seconds of
    # trailing quiet and claim the missing speaker was fixed.
    worker.recover_moss_window({"segments": rows}, record, None, None, None, [], None, None,
                               None, native, {})


def test_missing_label_does_not_remove_valid_prefix_or_suffix(native):
    record = dict(complete=True)
    raw = "[0][S00]A[1]\n[1.1]B[2][2.1]C[3][3.1][S02]D[4]"
    rows = worker.parse_window_segments(raw, 5, 1, record, native)
    assert [(r["text"], r["speaker"]) for r in rows] == [("A", "S00"), ("D", "S02")]
    assert not record["complete"] and record["missing_speaker_ranges"] == [[1.1, 2.0], [2.1, 3.0]]


@pytest.mark.parametrize("raw", ["", "  \n"])
def test_true_empty_window_is_silent_not_a_parse_failure(native, raw):
    record = dict(complete=True)
    assert worker.parse_window_segments(raw, 3, 1, record, native) == []
    assert record == {"complete": True}
    worker.recover_moss_window({}, record, None, None, None, [], None, None, None, native, {})


def test_nonempty_unparsed_eos_is_not_a_successful_silent_window(native):
    record = dict(complete=True)
    assert worker.parse_window_segments("[0][?]X[2]", 3, 1, record, native) == []
    assert not record["complete"] and record["truncation_reasons"] == ["unparsed_transcript"]


def test_resync_does_not_let_invalid_clocks_or_old_token_limits_through(native):
    record = dict(complete=False, truncation_reasons=["token_limit"])
    rows = worker.parse_window_segments("[0]X[1][1][S02]A[2][3][S03]B[16]", 5, 1, record, native)
    assert [r["text"] for r in rows] == ["A"]
    assert not record["complete"]
    assert set(record["truncation_reasons"]) == {"missing_speaker", "invalid_timestamp", "token_limit"}


def test_ordinary_text_brackets_are_not_a_speaker_or_time_boundary(native):
    record = dict(complete=True)
    raw = "[0.8][S02]A[12] B[1.3][1.4][S02]C[2]"
    rows = worker.parse_window_segments(raw, 3, 1, record, native)
    assert [r["text"] for r in rows] == ["A[12] B", "C"]
    assert record == {"complete": True}


BRACKETS = "[0][S01]A[1][1]B[2][2][S02]C[12] D[3]"


@pytest.mark.parametrize("raw", [BRACKETS, BRACKETS + "[4][S01]unfinished"])
def test_brackets_or_a_damaged_tail_cannot_hide_an_earlier_missing_speaker(native, raw):
    record = dict(complete=True)
    rows = worker.parse_window_segments(raw, 6, 1, record, native)
    assert [(r["text"], r["speaker"]) for r in rows] == [("A", "S01"), ("C[12] D", "S02")]
    assert not record["complete"] and record["missing_speaker_ranges"] == [[1.0, 2.0]]
    assert "missing_speaker" in record["truncation_reasons"]


def test_pre_fix_checkpoint_replays_only_uncovered_rows_without_regeneration(native):
    original = dict(start=0, end=1, speaker="S01", text="A")
    recovered = dict(start=2, end=3, speaker="UNCONFIRMED_R1", text="kept")
    raw = BRACKETS + "[3][S03]E[4]"
    chunk = dict(raw_text=raw, complete=True, segments=[original, recovered],
                 recovery=dict(attempts=[{"complete": True}], remaining_ranges=[]))
    record = dict(complete=True, truncation_reasons=[])
    state = dict(chunk=chunk, record=record)
    for _ in range(2):
        assert worker._validated_checkpoint(state, 6, native) is state
        assert not record["complete"] and not chunk["complete"]
        assert record["truncation_reasons"] == ["missing_speaker"]
        assert chunk["segments"] == [original, recovered, dict(start=3, end=4, speaker="S03", text="E")]
        assert chunk["raw_text"] == raw and chunk["recovery"]["attempts"] == [{"complete": True}]
        worker.recover_moss_window(chunk, record, None, None, None, [], None, None, None, native, {})


def test_retained_empty_window_can_recover_from_native_evidence_alone(native, tmp_path):
    import json
    receipt = dict(task_audio_fingerprint="same", sample_count=1172800, sample_rate=16000)
    payload = dict(model="local")
    prior = dict(**payload, inference_mode=worker.INFERENCE_MODE, cache_version=worker.CACHE_VERSION,
                 execution=dict(**receipt, windows=[dict(complete=True, truncation_reasons=[])]),
                 chunks=[dict(offset=0, duration=73.3, raw_text=MISSING_FIRST, segments=[], complete=True)])
    source = tmp_path / "retained.json"
    source.write_text(json.dumps(prior), encoding="utf8")
    receipt["window_checkpoint_dir"] = str(tmp_path)
    worker.seed_window_checkpoints(source, payload, receipt, parse_transcript=native)
    path = worker.window_checkpoint_path(payload, receipt, 0, 1172800)
    replay = worker._validated_checkpoint(json.loads(path.read_text("utf8")), 73.3, native)
    assert len(replay["chunk"]["segments"]) == 11
    assert not replay["record"]["complete"]
    assert json.loads(source.read_text("utf8")) == prior


@pytest.mark.parametrize("broken", [[{}], [None, ["nested"]], "limit", None])
def test_invalid_checkpoint_reasons_preserve_valid_rows_for_review(native, broken):
    record = dict(complete=True, truncation_reasons=broken)
    row = dict(start=0, end=1, speaker="S01", text="A")
    chunk = dict(raw_text="[0][S01]A[1]", complete=True, segments=[row])
    state = dict(chunk=chunk, record=record)
    assert worker._validated_checkpoint(state, 3, native) is state
    assert not record["complete"] and record["truncation_reasons"] == ["invalid_checkpoint_reasons"]
    assert chunk["segments"] == [row]
    worker.recover_moss_window(chunk, record, None, None, None, [], None, None, None, native, {})
