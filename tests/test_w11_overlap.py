"""Real mono speech, existing Studio serialization, independent workers and ASR dispatch."""
import json
from pathlib import Path
import sys
import wave

import numpy as np
import pytest

from twobyteasr.recognition.overlap_separation import (
    Activity, PrimaryASR, Sources, SpectralSeparator, WorkerSeparator, detect_overlaps, resolve_episode,
)
from twobyteasr.recognition.transcript_data import SpeechSegment, WordUnit

RATE = 16000
ROOT = Path(__file__).resolve().parents[1]
FLAG = "TWOBYTEASR_ASR_NEXTGEN"


@pytest.fixture(autouse=True)
def enabled(monkeypatch):
    monkeypatch.setenv(FLAG, "1")


def _voice(lang, band):
    with wave.open(str(ROOT / "assets" / "diagnostics" / f"speech_{lang}.wav"), "rb") as wav:
        assert wav.getframerate() == RATE and wav.getnchannels() == 1
        pcm = np.frombuffer(wav.readframes(3 * RATE), dtype="<i2").astype(np.float32)
    spectrum = np.fft.rfft(pcm)
    spectrum[~band(np.fft.rfftfreq(len(pcm), 1. / RATE))] = 0.
    filtered = np.fft.irfft(spectrum)
    return (filtered * (.06 / filtered.std())).astype(np.float32)


@pytest.fixture
def duet():
    # Controlled disjoint bands permit an objective oracle for the CPU masks.
    a = _voice("zh", lambda f: f < 720)
    b = _voice("en", lambda f: f > 1450)
    return np.concatenate([a, b, a + b]), a, b


def _segment(i, lo, hi, text, speaker="A"):
    return SpeechSegment(i, lo, hi, text, .95, [WordUnit(lo, hi, text, .95)], speaker=speaker)


def _activities():
    return [Activity(0, 3, "A"), Activity(3, 6, "B"), Activity(6, 9, "A"), Activity(6, 9, "B")]


def test_detect_distinct_confident_pairs_energy_half_open():
    pcm = np.ones(5 * RATE, dtype="float32") * .2
    pcm[4 * RATE:] = 0.
    rows = [Activity(0, 5, "A"), Activity(0, 1, "A"), Activity(1, 1.5, "B", .8),
            Activity(1.5, 2, "B", .9), Activity(2, 3, "B", .32),
            Activity(3, 4, "B"), Activity(3, 4, "C"), Activity(4, 5, "D")]
    (hit,) = detect_overlaps(pcm, RATE, reversed(rows))
    assert (hit.start, hit.end, hit.speakers, hit.confidence) == (1., 2., ("A", "B"), .8)
    assert hit.rms == pytest.approx(.2)


def test_mixed_speech_primary_dispatch_to_studio_and_reopen(duet, tmp_path, monkeypatch):
    from twobyteasr.projects.studio_project import load_project, save_project
    from twobyteasr.recognition import asr
    from twobyteasr.recognition.run_context import get_runtime_context

    pcm, a, b = duet
    originals = [_segment(0, 0, 3, "A solo"), _segment(1, 3, 6, "B solo", "B"),
                 _segment(2, 6, 9, "你号")]
    calls = []
    outer = get_runtime_context()

    def replay(backend, path, regions, shared_audio, duration):
        assert backend == "sensevoice" and get_runtime_context() is not outer
        assert regions == [{"start": 0., "end": 3.}] and duration == 3
        with wave.open(path, "rb") as wav:
            assert wav.getframerate() == RATE and wav.getnframes() == len(a)
        score_a, score_b = np.corrcoef([shared_audio, a, b])[0, 1:]
        assert max(score_a, score_b) > .98
        calls.append((Path(path), float(score_a), float(score_b)))
        word = "你好" if score_a > score_b else "Hello"
        return [dict(start=.05, end=2.95, text=word, confidence=.94,
                     tokens=[dict(start=.1, end=2.8, text=word, confidence=.97)])]

    monkeypatch.setattr(asr, "transcribe_primary_reference", replay)
    result = resolve_episode(pcm, RATE, originals, backend=SpectralSeparator(), activities=_activities(),
                             transcribe=PrimaryASR("sensevoice"), evidence_dir=tmp_path / "archive")
    assert len(calls) == 2 and not any(path.exists() for path, *_ in calls)
    assert get_runtime_context() is outer
    assert [(r.speaker, r.text, r.start, r.end) for r in result.segments[-2:]] == [
        ("A", "你好", 6.05, 8.95), ("B", "Hello", 6.05, 8.95)]
    assert originals[-1].text == "你号"
    (evidence,) = result.evidence
    assert evidence.status == "merged"
    mixture, left, right = evidence.audio()
    assert np.array_equal(mixture, pcm[-len(a):])
    assert np.max(np.abs(mixture - left - right)) < 1e-7
    receipt = json.loads((Path(evidence.path) / "receipt.json").read_text(encoding="utf8"))
    assert receipt["original"][0]["words"][0]["text"] == "你号"
    assert receipt["candidates"][1]["words"][0]["start"] == pytest.approx(6.1)
    with wave.open(str(tmp_path / "speech.wav"), "wb") as wav:
        wav.setparams((1, 2, RATE, 0, "NONE", ""))
        wav.writeframes((pcm * 32767).astype("<i2").tobytes())
    project = result.to_project(tmp_path / "speech.wav")
    path = save_project(project, tmp_path / "duet.2byteproj")
    reopened = load_project(path)
    assert [c.speaker_id for c in reopened.cues] == ["A", "B", "A", "B"]
    assert reopened.cues[0].evidence_refs == ["segment:0"]
    for cue in reopened.cues[2:]:
        row = reopened.asr_evidence[cue.evidence_refs[0]]
        assert (cue.text, cue.speaker_id) == (row["text"], row["speaker_id"])
        assert row["words"][0]["start_ms"] == 6100
        assert row["caption_arbitration"]["overlap"]["archive"] == evidence.path
        assert (cue.start_ms, cue.end_ms) == (6050, 8950)
    from twobyteasr.caption_style.collision_layout import project_layout_schedule
    layout = project_layout_schedule(reopened)
    assert len({layout[cue.id][0][2] for cue in reopened.cues[2:]}) == 2
    print("W11 overlap lane correlations", [round(max(x, y), 5) for _, x, y in calls])


@pytest.mark.parametrize("protection", ["id", "locked", "owner", "final", "boundary"])
def test_protected_voice_does_not_consume_the_missing_one(duet, protection):
    pcm, *_ = duet
    kept = _segment(7, 5.9 if protection == "boundary" else 6, 9, "kept")
    if protection == "locked":
        kept.timing_locked = True
    elif protection == "owner":
        kept.final_text_owner = "manual"
    elif protection == "final":
        kept.final_text = "adjusted"
    result = resolve_episode(pcm, RATE, [kept], backend=SpectralSeparator(), activities=_activities(),
                             transcribe=lambda *_: [_segment(1, 0, 3, "new")],
                             protected_ids=[7] if protection == "id" else [])
    assert result.evidence[0].status == "partial"
    assert result.segments[0] is kept and kept.text == "kept"
    assert [(s.speaker, s.text) for s in result.segments] == [("A", "kept"), ("B", "new")]


def test_permuted_sources_and_same_words(duet):
    pcm, a, b = duet

    class Swapped:
        def separate(self, *args, **kwargs):
            return Sources((b, a))

    result = resolve_episode(pcm, RATE, [], backend=Swapped(), activities=_activities(),
                             transcribe=lambda *_: [_segment(1, 0, 3, "yes")])
    assert result.evidence[0].speakers == ("B", "A")
    assert [(s.speaker, s.text) for s in result.segments] == [("A", "yes"), ("B", "yes")]


@pytest.mark.parametrize("case", ["empty", "duplicate", "missing", "time", "ambiguous", "error", "timeout"])
def test_incomplete_window_retains_first_pass(duet, case):
    pcm, a, b = duet
    rows = [_segment(1, 6, 9, "first pass"), _segment(2, 6, 9, "second pass", "B")]

    class Incomplete:
        def separate(self, *args, **kwargs):
            if case == "timeout":
                raise TimeoutError()
            if case == "duplicate":
                return Sources((a, -a))
            if case == "empty":
                return Sources((a, np.zeros_like(b)))
            return Sources((a, b), None if case == "ambiguous" else ("A", "B"))

    def transcribe(track, rate):
        if case == "error":
            raise RuntimeError("sensitive provider detail")
        if case == "missing" and np.array_equal(track, b):
            return []
        return [_segment(1, 0, 3.1 if case == "time" else 3, "suggestion")]

    result = resolve_episode(pcm, RATE, rows, backend=Incomplete(), transcribe=transcribe)
    assert result.segments == tuple(rows)
    assert result.evidence[0].status == "review"
    assert "sensitive" not in result.evidence[0].reason


def test_worker_contract_explicitly_reordered(duet, tmp_path, monkeypatch):
    script = tmp_path / "offline_worker.py"
    script.write_text("""
import json, os, sys
from pathlib import Path
import numpy as np
root = Path(sys.argv[-1]).parent
request = json.loads(Path(sys.argv[-1]).read_text(encoding="utf8"))
assert "ANOTHER_SERVICE_API_KEY" not in os.environ
assert request["sample_rate"] == 16000 and request["anchors"] == [0, 1]
audio = np.load(root / "mixture.npy")
b, a = [np.load(root / f"anchor_{i}.npy") for i in (1, 0)]
assert np.array_equal(audio, a + b)
np.save(root / "tracks.npy", np.stack([b, a]))
(root / "response.json").write_text(json.dumps({"speakers": ["B", "A"]}), encoding="utf8")
""", encoding="utf8")
    monkeypatch.setenv("ANOTHER_SERVICE_API_KEY", "test-only")
    worker = WorkerSeparator((sys.executable, "-I", str(script)), timeout=20)
    result = resolve_episode(duet[0], RATE, [], activities=_activities(), backend=worker,
                             transcribe=lambda *_: [_segment(1, 0, 3, "ok")])
    assert result.evidence[0].status == "merged"
    assert result.evidence[0].speakers == ("B", "A")
    np.testing.assert_array_equal(result.evidence[0].audio()[1], duet[-1])


@pytest.mark.parametrize("flag", [None, "0", "yes", " 1"])
def test_off_switch_does_not_touch_audio_or_workers(tmp_path, monkeypatch, flag):
    if flag is None:
        monkeypatch.delenv(FLAG)
    else:
        monkeypatch.setenv(FLAG, flag)
    original = _segment(1, 0, 1, "safe")
    result = resolve_episode(None, None, [original], backend=None, transcribe=None, evidence_dir=tmp_path)
    assert result.segments == (original,) and not result.evidence
    assert not list(tmp_path.iterdir())
    with pytest.raises(RuntimeError):
        PrimaryASR()(None, None)


def test_remote_primary_refused():
    with pytest.raises(ValueError):
        PrimaryASR("api")


def test_short_answer_does_not_erase_either_base_lane(duet):
    rows = [_segment(1, 6, 9, "entire first sentence"), _segment(2, 6, 9, "also here", "B")]
    result = resolve_episode(duet[0], RATE, rows, backend=SpectralSeparator(low_speaker="A"),
                             transcribe=lambda *_: [_segment(1, 1.45, 1.55, "yes")])
    assert result.segments == tuple(rows)
    assert result.evidence[0].reason == "insufficient_coverage"
    assert len(result.evidence[0].candidates) == 2


def test_two_overlaps_do_not_cut_or_repeat_a_long_utterance(duet):
    rows = [_segment(1, 0, 9, "one unsplittable thought")]
    timeline = [Activity(0, 9, "A"), Activity(6, 7, "B"), Activity(8, 9, "B")]
    result = resolve_episode(duet[0], RATE, rows, activities=timeline,
                             backend=SpectralSeparator(low_speaker="A"),
                             transcribe=lambda *_: [_segment(1, 0, 1, "yes")])
    assert [(s.start, s.end, s.speaker) for s in result.segments] == [(0, 9, "A"), (6, 7, "B"), (8, 9, "B")]
    assert result.segments[0] is rows[0]
    assert [e.status for e in result.evidence] == ["partial", "partial"]


def test_worker_cancel_reaps_child(duet, tmp_path, monkeypatch):
    from twobyteasr.recognition.service import CancelledError, CancellationToken
    from twobyteasr.system import processes

    marker = tmp_path / "worker-ready.txt"
    script = tmp_path / "blocked.py"
    script.write_text("""
import sys, time
from pathlib import Path
Path(sys.argv[1]).write_text("ready")
time.sleep(25)
""", encoding="utf8")
    observer = []
    original = processes.popen_hidden_subprocess

    def capture(*args, **kwargs):
        child = original(*args, **kwargs)
        observer.append(child)
        return child

    monkeypatch.setattr(processes, "popen_hidden_subprocess", capture)

    class AfterStart(CancellationToken):
        def raise_if_cancelled(self):
            if marker.exists():
                self.cancel()
            super().raise_if_cancelled()

    token = AfterStart()
    worker = WorkerSeparator((sys.executable, "-I", str(script), str(marker)), timeout=12,
                             cancellation_token=token)
    with pytest.raises(CancelledError):
        resolve_episode(duet[0], RATE, [], activities=_activities(), backend=worker,
                        transcribe=lambda *_: pytest.fail("ASR after cancellation"))
    assert len(observer) == 1 and observer[0].poll() is not None
    with pytest.raises(CancelledError):
        PrimaryASR("sensevoice", cancellation_token=token)(duet[0], RATE)


@pytest.mark.parametrize("lo, hi, score, answer", [
    (1.4, 1.6, .01, "哎"),             # all three defects on wordless speech
    (1.4, 1.6, .95, "这是一整句原话"),  # midpoint alone cannot prove coverage
    (0., 3., .95, "哎"),               # unchanged bounds but lost sentence
    (0., 3., .01, "这是一整句原话"),   # real, low posterior
])
def test_no_words_insufficient_replacement_kept_for_listening(duet, lo, hi, score, answer):
    rows = [SpeechSegment(i, 0., 3., "这是一整句原话", .95, [], speaker=label)
            for i, label in enumerate(("A", "B"), 1)]
    result = resolve_episode(duet[0][-3*RATE:], RATE, rows, backend=SpectralSeparator(low_speaker="A"),
                             transcribe=lambda *_: [SpeechSegment(1, lo, hi, answer, score, [])])
    assert result.segments == tuple(rows)
    assert result.evidence[0].reason == "insufficient_coverage"
    assert len(result.evidence[0].candidates) == 2
    assert len(result.evidence[0].audio()) == 3


def test_undeclared_posterior_is_not_a_low_score(duet):
    rows = [SpeechSegment(i, 0., 3., "这是一整句原话", .95, [], speaker=label)
            for i, label in enumerate(("A", "B"), 1)]
    result = resolve_episode(duet[0][-3*RATE:], RATE, rows, backend=SpectralSeparator(low_speaker="A"),
                             transcribe=lambda *_: [SpeechSegment(1, 0., 3., "这是一整句原文", 0., [])])
    assert result.evidence[0].status == "merged"
    assert [row.text for row in result.segments] == ["这是一整句原文"] * 2


def test_human_text_and_timing_survive_studio_round_trip(duet, tmp_path):
    from twobyteasr.projects.studio_project import load_project, save_project
    from twobyteasr.studio.studio_reasr import protected_reasr_ids

    manual = _segment(5, 6., 9., "heard")
    manual.final_text = "written"
    manual.final_text_owner = "USER"
    manual.final_start, manual.final_end = 6.25, 8.75
    manual.final_timing_owner = "manual"
    timed = _segment(6, 6., 9., "locked", "B")
    timed.timing_locked = True
    previous = _segment(0, 1., 2., "adopted")
    result = resolve_episode(duet[0], RATE, [manual, timed, previous], protected_ids=[0],
                             backend=SpectralSeparator(), activities=_activities(),
                             transcribe=lambda *_: [_segment(1, 0, 3, "rewrite")])
    assert [(c.text, c.timing_locked) for c in result.cues] == [
        ("adopted", False), ("locked", True), ("written", True)]
    project = result.to_project(tmp_path / "speech.wav")
    saved = load_project(save_project(project, tmp_path / "protected.2byteproj"))
    by_id = {c.id: c for c in saved.cues}
    assert (by_id["5"].text, by_id["5"].start_ms, by_id["5"].end_ms) == ("written", 6250, 8750)
    assert by_id["5"].original_text == "heard"
    assert saved.asr_evidence["segment:5"]["text"] == "heard"
    assert saved.asr_evidence["segment:5"]["words"][0]["start_ms"] == 6000
    assert saved.studio_state["manual_caption_text"] == {"0": "adopted", "5": "written"}
    assert by_id["6"].transform["timing_locked"]
    assert protected_reasr_ids(saved, saved.cues, []) == {"0", "5", "6"}
