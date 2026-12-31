"""Explicit local sound marks and bounded recording evidence. No model or API calls."""
from types import SimpleNamespace as NS
import subprocess
import wave

import numpy as np
import pytest

from tests.test_recording_foreground import bed, song, words
from tests.test_recording_phase_two import _tail_case
from twobyteasr.glossary import adaptive_acoustics as acoustic, adaptive_policy as policy
from twobyteasr.glossary.adaptive_memory import Store
from twobyteasr.recognition import recording_foreground as fg


@pytest.fixture
def store(tmp_path, monkeypatch):
    with Store(tmp_path / "memory.sqlite3") as db:
        monkeypatch.setattr(policy, "path_for_memory", lambda: db.path)
        db.configure(dict(mode="auto", streamer="兔同学"))
        yield db


def event(n, **fields):
    defaults = dict(media=policy.audio_key({"sha256": str(n)}), project=f"proj-{n}", cue="c", node=f"n-{n}",
                    origin="explicit", action="text", kind="speech", before="珍惜彼此", after="",
                    start_ms=4000, end_ms=6000, language="zh", streamer="兔同学")
    return {**defaults, **fields}


def runtime(n=0, stream=0):
    return NS(task_language="zh", speech_coverage={}, recognition_purpose="final",
              media_identity={"sha256": str(n), "selection": {"audio_stream": stream}})


def legacy():
    return NS(record_run_event=lambda *a, **kw: None, add_review_item=lambda *a, **kw: None,
              FIRERED_ASR_BACKEND="local", USE_FIRERED_BOUNDARY_REFINEMENT=True)


def test_real_sample_is_local_and_measurements_are_scalar(tmp_path):
    from twobyteasr.system.platform_media import ffmpeg_tool
    if not ffmpeg_tool().is_file():
        pytest.skip("requires bundled ffmpeg")
    path = tmp_path / "mark.wav"
    t = np.arange(5*16000)/16000
    mark = (t >= 2) & (t < 4)
    pcm = np.where(mark, .2, .4) * np.sin(2*np.pi*np.where(t < 3, 125, 250)*t)
    with wave.open(str(path), "wb") as out:
        out.setparams((1, 2, 16000, 0, "NONE", ""))
        out.writeframes((pcm*32767).astype("<i2").tobytes())
    original = path.read_bytes()
    item = event(0, start_ms=2000, end_ms=4000)
    stats = acoustic.enrich(item, path)
    assert set(stats)-set(item) == {"level_db", "pitch_change", "contrast_db"}
    assert stats["level_db"] == pytest.approx(-17, abs=.3)
    assert stats["pitch_change"] == pytest.approx(12, abs=.5)
    assert stats["contrast_db"] == pytest.approx(6, abs=.5)
    assert list(tmp_path.iterdir()) == [path] and path.read_bytes() == original


def test_budget_and_missing_audio_keep_the_human_label(monkeypatch, tmp_path):
    path = tmp_path / "sample.wav"
    path.touch()
    calls = []
    def timeout(path, low, duration, stream):
        calls.append((low, duration, stream))
        raise subprocess.TimeoutExpired("decode", 1.2)
    monkeypatch.setattr(acoustic, "_decode", timeout)
    for case in (event(0, kind="exclude"), event(0, origin="history"), event(0, end_ms=4010),
                 event(0, end_ms=104000, lead_ms=100, audio_stream=2)):
        assert acoustic.enrich(case, path) == case
    assert calls == [(51100, 6000, 2)]


def classification(ctx):
    payload = {"segments": [song()]}
    fg.audit_recording(payload, words(), bed(), ctx, legacy(), single_lane=True, cancel=lambda: None)
    assert payload["segments"] == [song()]
    finding, = ctx.speech_coverage["foreground_evidence"]
    return finding["action"]


@pytest.mark.parametrize("kind", ["speech", "game_voice", "singalong"])
def test_same_words_require_same_recording_track_and_interval(store, kind):
    store.record([event(0, kind=kind, audio_stream=1, start_ms=5000, end_ms=5300)])
    assert classification(runtime(0, 1)) == "review"
    assert classification(runtime(1, 1)) == "lyrics_lane"
    assert classification(runtime(0, 0)) == "lyrics_lane"
    store.record([event(0, kind=kind, node="replace", audio_stream=1, start_ms=6000, end_ms=8000)])
    assert classification(runtime(0, 1)) == "lyrics_lane"


def test_speaker_statistics_can_only_veto_existing_music_candidates(store):
    pcm = bed()
    pitch = acoustic._pitch_change(fg._frames(pcm, 4, 6))
    peak = fg._evidence(pcm, 4, 6)["peak_db"]
    store.record([event(n, level_db=peak, pitch_change=pitch) for n in range(3)])
    assert classification(runtime(8)) == "review"
    store.configure({"streamer": "另一位"})
    assert classification(runtime(8)) == "lyrics_lane"
    store.configure({"streamer": "兔同学", "adapt": False})
    assert classification(runtime(0)) == "lyrics_lane"


def _exercise_tails(monkeypatch, db, case):
    from twobyteasr.recognition import asr
    primary, _, measured = _tail_case()
    later, _, _ = _tail_case("忘")
    for row in later["segments"]:
        for timed in [row, *row.get("tokens", [])]:
            timed["start"] += 30
            timed["end"] += 30
    payload = {k: primary[k] + later[k] for k in primary}
    calls = []
    def recognize(audio, seconds, model, **options):
        calls.append((audio[0], seconds))
        if case == "clear":
            db.clear()
        return dict(segments=measured if case != "no_words" else [])
    monkeypatch.setattr(asr, "_transcribe_firered_worker", recognize)
    monkeypatch.setattr(fg, "_evidence", lambda pcm, start, end, **kw: {"contrast_db": 26 if start < 10 else 34})
    ctx = runtime(9)
    pcm = np.arange(60*16000, dtype=np.float32)/16000
    for _ in range(2):
        fg.audit_recording(payload, [], pcm, ctx, legacy(), single_lane=True, cancel=lambda: None)
    assert payload["segments"] == payload["references"]
    return calls, payload["segments"][0]["text"]


@pytest.mark.parametrize("case", ["rank", "clear", "no_words", "shadow", "weak", "strict", "wrong_phrase"])
def test_history_only_ranks_one_recheck_and_never_proves_a_removal(store, monkeypatch, case):
    text = "另一个词组落" if case == "wrong_phrase" else "活动到此结束落"
    store.record([event(n, kind="tail", before=text, after=text[:-1]) for n in range(2 if case == "weak" else 3)])
    if case == "shadow":
        store.configure({"shadow": True})
    if case == "strict":
        store.configure({"strength": "strict"})
    calls, result = _exercise_tails(monkeypatch, store, case)
    assert calls == [(0 if case in {"rank", "clear", "no_words"} else 25, 22)]
    assert result == ("活动到此结束" if case == "rank" else "活动到此结束落")


@pytest.mark.parametrize("kind", ["speech", "singalong", "habit"])
def test_personal_voice_veto_keeps_original_even_with_a_grid_hole(store, monkeypatch, kind):
    payload, _, measured = _tail_case()
    if kind == "habit":
        store.record([event(n, before="常说的落") for n in range(3)])
    else:
        store.record([event(9, kind=kind, start_ms=1800, end_ms=2500)])
    monkeypatch.setattr(fg, "_evidence", lambda *a, **kw: {"contrast_db": 28})
    fg.audit_recording(payload, measured, bed(), runtime(9), legacy(), single_lane=True, cancel=lambda: None)
    assert payload["segments"][0]["text"] == "活动到此结束落"


@pytest.mark.parametrize("case", ["嗎", "啊", "欸", "conflict", "next", "shard", "term", "present"])
def test_even_high_trust_cannot_spend_a_window_or_override_speech(store, case):
    from twobyteasr.recognition.recording_corrections import correct_tails, local_tail_check
    suffix = case if len(case) == 1 else "落"
    payload, tail, grid = _tail_case(suffix)
    text = tail["text"]
    store.record([event(n, kind="tail", before=text, after=text[:-1]) for n in range(3)])
    ctx = runtime(9)
    if case == "next":
        payload["segments"][1]["text"] = "落下来"
    if case == "shard":
        ctx.shard_id = 1
        assert acoustic.for_recording(ctx) is None
    if case == "present":
        grid.append(dict(start=2.1, end=2.3, text=suffix, timing_basis="firered_ctc_measured", source_window_id=2))
    conflicts = [dict(start=1., end=1.5)] if case == "conflict" else []
    protected = ["结束落"] if case == "term" else []
    calls = []
    assert not local_tail_check(payload["segments"], [tail], grid if case == "present" else [],
                                bed(), ctx, legacy(), lambda: None, recognize=lambda samples: calls.append(samples),
                                preferences=acoustic.for_recording(ctx), protected=protected, conflicts=conflicts)
    assert not calls
    if case != "shard":
        correct_tails(payload, [tail], grid, conflicts, protected=protected)
        assert payload["segments"][0]["text"] == text
