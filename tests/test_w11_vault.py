"""Persistent voice prototypes across episodes, explicit learning and Studio styling."""
from dataclasses import replace
from pathlib import Path
import wave

import numpy as np
import pytest

from twobyteasr.caption_style.style_resolution import resolve_cue_visual
from twobyteasr.projects.studio_project import (SubtitleStyle, load_project, project_from_runtime_cues,
                                               save_project)
from twobyteasr.recognition.speaker_vault import (
    EcapaEmbedder, SpeakerVault, VoiceProfile, apply_speaker_matches, extract_voices, spectral_embedding,
)
from twobyteasr.recognition.transcript_data import SpeechSegment, SubtitleCue


HOST = VoiceProfile("id-host", "Robin", role="host", color="#00ACFF", style_id="bold", series="podcast",
                    notes="Starts with a question")
PARTNER = VoiceProfile("id-partner", "Sam", role="partner", color="#EE9922", series="podcast")


def _load(lang):
    path = Path(__file__).resolve().parents[1] / "assets" / "diagnostics" / f"speech_{lang}.wav"
    with wave.open(str(path), "rb") as wav:
        assert wav.getframerate() == 16000
        return np.frombuffer(wav.readframes(48000), "<i2").astype("float32") / 32768


def _project(tmp_path):
    cues = [SubtitleCue(1, 0., 3., "Hello", speaker="S00"),
            SubtitleCue(2, 3., 6., "你好", speaker="S01")]
    return project_from_runtime_cues(tmp_path / "episode2.wav", cues, initialize_layout=False)


def test_two_episode_identification_reversed_ids_new_studio_project(tmp_path):
    path = tmp_path / "voices.sqlite"
    vault = SpeakerVault(path)
    assert vault.profiles() == () and not path.exists()
    host, partner = _load("zh"), _load("en")
    # Second episode has changed levels and a new noise floor, and reverses S00/S01.
    for profile, signal in [(HOST, host), (PARTNER, partner)]:
        assert vault.enroll(profile, [spectral_embedding(signal, 16000),
                                      spectral_embedding(.8 * signal, 16000)]) == 2
    audio = np.concatenate([.65 * partner, .88 * host])
    audio += np.random.default_rng(3).normal(0, .0002, len(audio))
    project = _project(tmp_path)
    project.styles.append(SubtitleStyle("bold", "Bold", bold=True))
    before = path.read_bytes()
    reopened = SpeakerVault(path)
    assert reopened.profiles() == (HOST, PARTNER)
    match = reopened.identify(audio, 16000, project.cues, series="podcast")
    assert match["S00"].profile == PARTNER and match["S01"].profile == HOST
    assert [m.status for m in match.values()] == ["auto", "auto"]
    assert [m.samples for m in match.values()] == [2, 2]
    assert path.read_bytes() == before
    assert set(apply_speaker_matches(project, match)) == {"S00", "S01"}
    saved = load_project(save_project(project, tmp_path / "episode2.2byteproj"))
    assert [(s.id, s.name, s.color) for s in saved.speakers] == [
        ("S00", PARTNER.name, PARTNER.color), ("S01", HOST.name, HOST.color)]
    assert not any(s.is_host for s in saved.speakers)
    assert [(cue.speaker_id, cue.text) for cue in saved.cues] == [("S00", "Hello"), ("S01", "你好")]
    rendered = [resolve_cue_visual(saved, cue).style for cue in saved.cues]
    assert [s.primary_color for s in rendered] == [PARTNER.color, HOST.color]
    assert saved.cues[1].style_id == "bold" and rendered[1].bold
    print("W11 two episode scores", [round(m.score, 5) for m in match.values()])


def test_confirmation_is_explicit_atomic_once(tmp_path):
    vault = SpeakerVault(tmp_path / "voices.sqlite")
    vault.enroll(HOST, [[1, 0], [1, 0]])
    probe = [.8, .6]
    assert vault.match(probe, series="other").status == "unknown"
    assert vault.match([0, 1], series="podcast").profile is None
    assert vault.match([1, 0, 0], series="podcast").status == "unknown"
    candidate = vault.match(probe, series="podcast")
    assert candidate.status == "candidate" and candidate.samples == 2
    assert "_sample" not in repr(candidate)
    project = _project(tmp_path)
    assert not apply_speaker_matches(project, {"S00": candidate})
    assert project.speakers[0].name == "S00"
    accepted = SpeakerVault(vault.path).confirm(candidate)
    assert accepted.status == "confirmed" and accepted.samples == 3
    assert apply_speaker_matches(project, {"S00": accepted}) == ("S00",)
    assert project.speakers[0].name == HOST.name
    with pytest.raises(ValueError, match="expired"):
        vault.confirm(candidate)
    updated = vault.match(probe, series="podcast")
    assert updated.score == pytest.approx(np.dot([2.8, .6], probe) / np.linalg.norm([2.8, .6]))
    assert vault.delete(HOST.key) and not vault.delete(HOST.key)
    with pytest.raises(ValueError, match="expired"):
        vault.confirm(candidate)
    assert vault.profiles() == ()


def test_model_namespaces_and_ambiguous_candidates(tmp_path):
    path = tmp_path / "voices.sqlite"
    vault = SpeakerVault(path)
    vault.enroll(HOST, [[1, 0]])
    other = SpeakerVault(path, model="ecapa-v1")
    assert not other.profiles()
    other.enroll(HOST, [[0, 1]])
    assert other.match([1, 0], series="podcast").status == "unknown"
    duplicates = vault.identify_vectors({"S00": [1, 0], "S01": [.99, .01]}, series="podcast")
    assert all(v.status == "candidate" for v in duplicates.values())
    vault.enroll(PARTNER, [[.999, .01]])
    assert vault.match([1, 0], series="podcast").status == "candidate"
    assert vault.delete(HOST.key)
    assert other.profiles() == (HOST,)
    with pytest.raises(ValueError, match="wrong embedding"):
        other.identify(None, 16000, [], embedder=spectral_embedding)


def test_anonymous_only_respects_existing_style_and_locks(tmp_path):
    vault = SpeakerVault(tmp_path / "voices.sqlite")
    vault.enroll(HOST, [[1, 0]])
    matches = {"S00": vault.match([1, 0], series="podcast")}
    project = _project(tmp_path)
    project.speakers[0].name = "My label"
    assert not apply_speaker_matches(project, matches)
    assert project.speakers[0].name == "My label"
    project.speakers[0].name = "S00"
    for key in ("subtitle_track_locks", "locked_speakers"):
        project.studio_state[key] = ["S00"]
        assert not apply_speaker_matches(project, matches)
        project.studio_state.pop(key)
    project.cues[0].appearance_override = {"primary_color": "#111111"}
    apply_speaker_matches(project, matches)
    assert project.cues[0].appearance_override == {"primary_color": "#111111"}
    assert project.speakers[0].style_id == "default"  # requested preset missing here


def test_extract_excludes_duet_silence_and_short_speaker():
    clean_a = _load("zh")
    clean_b = _load("en")
    audio = np.concatenate([clean_a, clean_b + clean_a, clean_b, np.zeros_like(clean_a)])
    rows = [SpeechSegment(i, start, end, "speech", .99, [], speaker)
            for i, (start, end, speaker) in enumerate([(0, 6, "A"), (3, 9, "B"), (9, 10, "C"),
                                                       (10, 10.1, "D")])]
    probes = extract_voices(audio, 16000, rows)
    assert set(probes) == {"A", "B"}
    np.testing.assert_allclose(probes["A"], spectral_embedding(clean_a, 16000))
    np.testing.assert_allclose(probes["B"], spectral_embedding(clean_b, 16000))


@pytest.mark.parametrize("bad", [[0, 0], [1, float("nan")], [1, float("inf")], [1], [1, 0, 0]])
def test_invalid_embedding_leaves_confirmed_samples_intact(tmp_path, bad):
    vault = SpeakerVault(tmp_path / "bank.sqlite")
    vault.enroll(HOST, [[1, 0]])
    with pytest.raises(ValueError):
        vault.enroll(replace(HOST, name="error"), [bad])
    assert vault.profiles() == (HOST,)
    assert vault.match([1, 0], series="podcast").samples == 1


def test_ecapa_private_batch_handoff(tmp_path, monkeypatch):
    from twobyteasr import model_integrity
    from twobyteasr.system import processes

    called = []

    def run(*, manifest, **kwargs):
        path = Path(manifest["audio_npy"])
        assert np.load(path).shape == (96000,)
        assert [s["speaker"] for s in manifest["chunks"][0]["segments"]] == ["0", "1"]
        called.append(path)
        return {"0|0": [3, 0], "0|1": [0, 7]}

    monkeypatch.setattr(model_integrity, "verify_model_files", lambda key, path: path)
    monkeypatch.setattr(processes, "run_speaker_embed_worker", run)
    model = EcapaEmbedder("main", "worker", str(tmp_path))
    np.testing.assert_array_equal(model.batch([_load("en"), _load("zh")], 16000), np.eye(2))
    assert len(called) == 1 and not called[0].exists()

def test_voice_typography_survives_a_new_project_without_the_source_preset(tmp_path):
    from twobyteasr.recognition.speaker_vault import portable_style
    style = SubtitleStyle("show-special", "Special", font_size=82, bold=True, outline_width=5,
                          position_y=300, font_file="private-local-font.ttf")
    vault = SpeakerVault(tmp_path / "vault.sqlite")
    profile = VoiceProfile("cast", "Sam", color="#3344FF", style_id=style.id, preset=portable_style(style))
    vault.enroll(profile, [[1, 0]])
    assert "font_file" not in vault.profiles()[0].preset
    assert "position_y" not in vault.profiles()[0].preset
    project = _project(tmp_path)
    apply_speaker_matches(project, {"S00": vault.match([1, 0])})
    new = load_project(save_project(project, tmp_path / "episode.2byteproj"))
    rendered = resolve_cue_visual(new, new.cues[0]).style
    assert rendered.bold and rendered.font_size == 82 and rendered.outline_width == 5
    assert rendered.primary_color == "#3344FF" and rendered.position_y != 300
    assert not new.cues[1].appearance_override
    with pytest.raises(ValueError):
        VoiceProfile("bad", "bad", preset={"font_file": "not-portable"})
