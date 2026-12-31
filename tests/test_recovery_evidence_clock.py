"""The cached recovery row and its original timestamps stay local to the submitted PCM."""
from copy import deepcopy
from types import SimpleNamespace

import numpy as np
import pytest
import subtitle_core as core
from twobyteasr.recognition.speech_coverage import transcribe_recovery_window
from twobyteasr.recognition.timing_review import unmatched_windows
from twobyteasr.studio.caption_trace import _timing_stages


def recover(tmp_path, backend, row):
    pcm = np.zeros(4 * 16000, dtype=np.float32)
    # One extra sample makes a round-trip through integer milliseconds incorrect.
    left = 32001
    start = left / 16000
    calls = []
    original = deepcopy(row)

    def recognize(which, path, regions, audio, seconds):
        assert which == backend and len(audio) == 16000 and seconds == 1.
        calls.append(which)
        core.add_review_item(.125, "局部字时复核", "局部原音范围")
        return [row]

    legacy = SimpleNamespace(transcribe_primary_reference=recognize,
                             capture_review_items=core.capture_review_items,
                             extend_review_items=core.extend_review_items,
                             record_run_event=lambda *a, **k: None)
    owner = SimpleNamespace(media_identity={"fingerprint":"media"}, asr_endpoint_snapshot={},
                            requested_language="zh", asr_settings_snapshot={"isolated":True})
    results, messages = [], []
    for _ in range(2):
        with core.capture_review_items() as items:
            results.append(transcribe_recovery_window(backend, "story.wav", pcm, start, start+1.,
                {"cache_dir":str(tmp_path)}, owner, legacy))
        messages.append(items)
    assert not results[0].cache_hit and results[1].cache_hit and len(calls) == 1
    assert results[0] == results[1] and row == original
    return results[1][0], messages, left


def test_paraformer_receipts_shift_once_including_the_single_missing_reading(tmp_path):
    token = dict(text="好", start=.2, end=.4, source="paraformer-distributed",
                 cif_projection=dict(base_start_s=.15, slots_ms=[[50,250]]))
    extra = dict(active_samples=[9600,12000], sample_range=[8000,12800],
                 local_text="再试", local_cif=[dict(text="再试", start=.6, end=.75)])
    window = dict(original_cif=[token], local_cif=[token], words_usable=False,
                  active_samples=[3200,6400], sample_range=[0,8000], unmatched_windows=[extra])
    row, _, left = recover(tmp_path, "paraformer", dict(text="好", start=.2, end=.4, tokens=[token],
                          paraformer_pause=window))
    pause = row["paraformer_pause"]
    for words in (row["tokens"], pause["original_cif"], pause["local_cif"]):
        w, = words
        assert w["start"] == pytest.approx(left/16000+.2)
        assert w["cif_projection"]["base_start_s"] == pytest.approx(left/16000+.15)
        assert w["cif_projection"]["slots_ms"] == [[50,250]]
    assert pause["active_samples"] == [35201,38401] and pause["sample_range"] == [32001,40001]
    missed, = pause["unmatched_windows"]
    assert missed["active_samples"] == [41601,44001] and missed["sample_range"] == [40001,44801]
    assert missed["local_cif"][0]["start"] == pytest.approx(left/16000+.6)
    assert list(unmatched_windows(row)) == [(2600, 2750, "再试")]


def test_firered_uses_the_same_source_clock_for_measured_and_unplaced_words(tmp_path):
    word = dict(text="门", start=.12, end=.81, source_window_id=7, timing_basis="firered_ctc_measured")
    missed = dict(text="再试", start=.6, end=.75, conflicting_words=[word])
    pause = dict(original_ctc=[word], unverified_words=[word], estimated_window=missed,
                 unmatched_windows=[missed])
    row, _, left = recover(tmp_path, "firered", dict(text="门", start=.12, end=.3,
                           tokens=[dict(word, end=.3)], firered_pause=pause))
    evidence = row["firered_pause"]
    for w in (evidence["original_ctc"][0], evidence["unverified_words"][0],
              evidence["unmatched_windows"][0]["conflicting_words"][0],
              evidence["estimated_window"]["conflicting_words"][0]):
        assert w["start"] == pytest.approx(left/16000+.12)
        assert w["end"] == pytest.approx(left/16000+.81)
        assert w["source_window_id"] == 7
    assert evidence["estimated_window"]["end"] == pytest.approx(left/16000+.75)
    assert list(unmatched_windows(row)) == [(2600, 2750, "再试")]
    stages = list(_timing_stages(dict(caption_arbitration=row), "segment:7", 2120))
    assert next(s for s in stages if "原始 CTC" in s.detail).word_starts == (2120,)


@pytest.mark.parametrize("backend", ["qwen_local", "whisper_turbo", "sensevoice", "funasr_nano"])
def test_decoder_padding_and_review_times_follow_the_subrange_on_cache_hits(tmp_path, backend):
    row, messages, left = recover(tmp_path, backend, dict(start=.2, end=.4, text="开门",
                                  timestamp_source="vad_window", decoder_window=[0., .8]))
    assert row["decoder_window"] == pytest.approx([left/16000, left/16000+.8])
    assert messages[0] == messages[1] and len(messages[0]) == 1
    assert messages[0][0]["timestamp"] == pytest.approx(left/16000+.125)


@pytest.mark.parametrize("backend", ["firered", "paraformer", "qwen_local", "whisper_turbo", "api"])
@pytest.mark.parametrize("empty", [True, False])
def test_recovery_revises_only_affected_local_cache_keys(tmp_path, backend, empty):
    import hashlib
    import json
    from twobyteasr.recognition.alignment_audio import pcm_digest
    audio = np.zeros(48000, dtype=np.float32)
    metadata = dict(version=1, backend=backend, pcm_sha256=pcm_digest(audio[16000:32000]), samples=16000,
                    start_sample=16000, end_sample=32000, language="zh", media="id")
    settings = {"models":{"primary_asr_backend":backend}}
    owner = SimpleNamespace(media_identity={"fingerprint":"id"}, asr_endpoint_snapshot={},
                            requested_language="zh", asr_settings_snapshot=settings)
    key = hashlib.sha256(json.dumps([metadata, settings, {}, ""], ensure_ascii=False,
                                    sort_keys=True, default=str).encode()).hexdigest()
    folder = tmp_path / "speech-recovery"
    folder.mkdir()
    old = folder / (key + ".json")
    stale = dict(text="旧", start=.12, end=.5)
    legacy_rows = [] if empty else [dict(stale, tokens=[stale])]
    old.write_text(json.dumps(dict(key=key, rows=legacy_rows,
                        outcome="empty_success" if empty else "transcribed")), "utf8")
    kept = old.read_bytes()
    requests = []

    def once(*args):
        assert backend != "api"
        requests.append(backend)
        return [dict(text="开门", start=.15, end=.65)]

    service = SimpleNamespace(build_qwen_asr_context=lambda *_: "", transcribe_primary_reference=once,
                              record_run_event=lambda *a, **k: None)
    args = (backend, "file", audio, 1., 2., {"cache_dir":str(tmp_path)}, owner, service)
    first = transcribe_recovery_window(*args)
    second = transcribe_recovery_window(*args)
    assert second.cache_hit and second == first and old.read_bytes() == kept
    if backend == "api":
        assert first.cache_hit and requests == []
        assert [r["text"] for r in first] == ([] if empty else ["旧"])
    else:
        assert not first.cache_hit and requests == [backend] and first[0]["text"] == "开门"
        assert first[0]["start"] == 1.15
