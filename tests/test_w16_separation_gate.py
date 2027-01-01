"""Paired quality checks, W11 lane arbitration and archived auditions."""
from dataclasses import replace
import json
from pathlib import Path
import wave

import numpy as np
import pytest

from twobyteasr.projects.studio_project import save_project, load_project
from twobyteasr.recognition.evidence_graph import build_graph
from twobyteasr.recognition.overlap_separation import (
    Activity, Sources, WindowEvidence, OverlapWindow, resolve_episode,
)
from twobyteasr.recognition.separation_gate import assess_separation, audition, lane_decisions
from twobyteasr.recognition.transcript_data import SpeechSegment


RATE = 16000


@pytest.fixture
def audio():
    path = Path(__file__).resolve().parents[1] / "assets/diagnostics/speech_zh.wav"
    with wave.open(str(path), "rb") as wav:
        voice = np.frombuffer(wav.readframes(3 * RATE), "<i2").astype("float32")
    voice *= .05 / voice.std()
    noise = np.random.default_rng(19).normal(0, .05, len(voice)).astype("float32")
    return voice + noise, voice, noise


def test_blind_gate_requires_compared_confidences_and_real_gain(audio):
    mix, voice, noise = audio
    originals = [x.copy() for x in audio]
    vote = assess_separation(mix, -voice * 5, RATE, mix_confidence=.64, separated_confidence=.97, peer=noise)
    assert vote.accepted and not vote.reasons
    assert vote.separated.clarity > vote.mixture.clarity and vote.separated.snr_db > vote.mixture.snr_db
    assert vote.separated.correlation is None
    for x, original in zip(audio, originals):
        np.testing.assert_array_equal(x, original)
    assert "missing_confidence" in assess_separation(mix, voice, RATE).reasons
    assert not assess_separation(mix, voice, RATE, mix_confidence=.95, separated_confidence=.97).accepted
    assert "peer" in assess_separation(mix, voice, RATE, peer=-voice).reasons
    assert "duplicate_mix" in assess_separation(mix, -mix, RATE).reasons
    assert not assess_separation(mix, noise, RATE, mix_confidence=.1, separated_confidence=1.).accepted
    silence = np.zeros_like(voice)
    assert "insufficient_signal" in assess_separation(silence, silence, RATE).reasons


def test_reference_snr_uses_same_utterance_regardless_of_phase(audio):
    mix, voice, noise = audio
    good = assess_separation(mix, -voice, RATE, reference=voice)
    bad = assess_separation(mix, noise, RATE, reference=voice, mix_confidence=.51, separated_confidence=.99)
    assert good.accepted and good.separated.correlation == pytest.approx(1.)
    assert .69 < good.mixture.correlation < .72
    assert bad.mixture.snr_db > bad.separated.snr_db and "reference" in bad.reasons
    assert not assess_separation(mix, voice, RATE, reference=voice, separated_confidence=.1).accepted


@pytest.mark.parametrize("bad", ["length", "rate", "nan", "range", "long"])
def test_reject_malformed_clock_or_measurement(bad):
    samples = np.ones((20 if bad == "long" else 1) * RATE + 1, "float32")
    separated = samples.copy()
    if bad == "nan":
        separated[-1] = np.nan
    with pytest.raises(ValueError):
        assess_separation(samples, separated[1:] if bad == "length" else separated,
                          0 if bad == "rate" else RATE, mix_confidence=1.1 if bad == "range" else None)


def speech(key, label, score=.65):
    return SpeechSegment(key, 0., 3., "原稿" + label, score, [], speaker=label, primary_source="sensevoice")


def episode(monkeypatch, audio, root, *, protected=(), measured=True):
    monkeypatch.setenv("TWOBYTEASR_ASR_NEXTGEN", "1")
    monkeypatch.setenv("TWOBYTEASR_EVIDENCE_PROOFREAD", "1")
    mix, voice, noise = audio

    class Swapped:
        def separate(self, *args, **kwargs):
            return Sources((noise, voice), ("B", "A"))

    def asr(track, rate):
        assert rate == RATE
        return [replace(speech(1, "?", .96 if measured else 0.), text="分离后候选")]

    return resolve_episode(mix, RATE, [speech(7, "A"), speech(8, "B")],
                           activities=[Activity(0, 3, "A"), Activity(0, 3, "B")],
                           backend=Swapped(), transcribe=asr, evidence_dir=root, protected_ids=protected)


def test_measured_gain_is_local_only_and_human_text_wins(monkeypatch, audio, tmp_path):
    approved = episode(monkeypatch, audio, tmp_path)
    record, = approved.evidence
    assert record.status == "partial" and record.reason == "prefer_mixture"
    assert record.quality["A"].accepted and not record.quality["B"].accepted
    assert [(s.speaker, s.text) for s in approved.segments] == [("A", "分离后候选"), ("B", "原稿B")]
    held = episode(monkeypatch, audio, tmp_path, protected=(7,))
    assert held.evidence[0].status == "review"
    assert [s.text for s in held.segments] == ["原稿A", "原稿B"]
    assert len(held.evidence[0].audio()) == 3


def test_missing_posterior_and_studio_placeholder_are_not_acoustic_scores(audio):
    first, second = [speech(1, "A"), speech(2, "B")]
    for item in (replace(first, primary_source="studio", confidence=1.), replace(first, confidence=0.)):
        results = lane_decisions(audio, RATE, ("A", "B"), [item, second], [speech(1, "A", .95), second])
        assert "missing_confidence" in results["A"].reasons


def test_open_after_review_missing_audio_and_immutable_archive(monkeypatch, audio, tmp_path):
    result = episode(monkeypatch, audio, tmp_path, measured=False)
    assert result.evidence[0].status == "review"
    assert [s.text for s in result.segments] == ["原稿A", "原稿B"]
    path = tmp_path / "episode.wav"
    with wave.open(str(path), "wb") as out:
        out.setparams((1, 2, RATE, 0, "NONE", ""))
        out.writeframes((audio[0] * 32767).astype("<i2").tobytes())
    project = load_project(save_project(result.to_project(path), tmp_path / "episode.2byteproj"))
    assert [c.text for c in project.cues] == ["原稿A", "原稿B"]
    graph = build_graph(project, memory=False)
    a, b = graph.for_cue("7")[0], graph.for_cue("8")[0]
    assert a.separated.channel == 2 and b.separated.channel == 1
    assert not a.prefer_separated and not b.prefer_separated
    np.testing.assert_array_equal(a.mix.pcm(), audio[0])
    np.testing.assert_array_equal(a.separated.pcm(), audio[1])
    np.testing.assert_array_equal(b.separated.pcm(), audio[2])
    root = Path(result.evidence[0].path)
    data = project.asr_evidence["segment:7"]["caption_arbitration"]["overlap_review"][0]
    for key, value in (("start", 2.), ("media_path", "other.wav"), ("channel", 0)):
        previous = data[key]
        data[key] = value
        assert not build_graph(project, memory=False).for_cue("7")[0].separated
        data[key] = previous
    (root / "audio.npy").rename(root / "removed.npy")
    with pytest.raises(OSError):
        a.separated.pcm()
    missing = build_graph(project, memory=False).for_cue("7")[0]
    assert not missing.separated and missing.original.path == str(path)


def test_in_memory_review_preserves_original_and_crops_shared_window(audio, tmp_path):
    from twobyteasr.projects.studio_project import project_from_runtime_cues
    from twobyteasr.recognition.transcript_data import SubtitleCue

    record = WindowEvidence(OverlapWindow(0, 3, ("A", "B"), 1., .1), (), speakers=("A", "B"), _samples=audio)
    project = project_from_runtime_cues(tmp_path / "wave.wav", [
        SubtitleCue(1, 5., 6., "你好", speaker="A"), SubtitleCue(2, 4., 7., "hello", speaker="B")])
    graph = build_graph(project, windows=((4000, record),), memory=False, cue_ids=["1"])
    card = graph.for_cue("1")[0]
    assert card.overlap == (5000, 6000, "B")
    assert (card.original.start_ms, card.original.end_ms) == (5000, 6000)
    assert (card.separated.start_ms, card.separated.end_ms) == (1000, 2000)
    np.testing.assert_array_equal(card.separated.pcm(), audio[1][RATE:2*RATE])
    assert not card.prefer_separated and "mix" in card.reasons
    assert not build_graph(project, windows=((4000, record),), memory=False,
                           source_path="unrelated.wav").for_cue("1")[0].separated


def test_never_load_unexpected_array_or_clock(monkeypatch, audio, tmp_path):
    result = episode(monkeypatch, audio, tmp_path)
    root = Path(result.evidence[0].path)
    assert audition(root).rate == RATE
    receipt = json.loads((root / "receipt.json").read_text(encoding="utf-8"))
    receipt["window"]["end"] = 2
    (root / "receipt.json").write_text(json.dumps(receipt), encoding="utf-8")
    with pytest.raises(ValueError):
        audition(root)
    np.save(root / "audio.npy", np.zeros((3, RATE * 2), dtype=object))
    with pytest.raises(ValueError):
        audition(root)


def test_no_comparison_between_unrelated_models_or_legacy_defaults(audio):
    for original in (replace(speech(1, "A"), primary_source="another-asr"),
                     replace(speech(1, "A"), caption_arbitration={"confidence_kind": "not_reported"}),
                     replace(speech(1, "A"), caption_arbitration={"provider_source": {"confidence_available": False}})):
        vote = lane_decisions(audio, RATE, ("A", "B"), [original], [speech(2, "A", .95)])["A"]
        assert not vote.accepted and "missing_confidence" in vote.reasons
