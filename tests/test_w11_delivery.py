"""Use the original recognition hand-off, including its on-disk project."""
from __future__ import annotations

import wave

import numpy as np
import pytest

from twobyteasr.projects.studio_project import PROJECT_SUFFIX, create_studio_outputs, load_project
from twobyteasr.recognition import nextgen_delivery as delivery
from twobyteasr.recognition.speaker_vault import SpeakerVault, VoiceProfile, EcapaEmbedder
from twobyteasr.recognition.transcript_data import SubtitleCue
from twobyteasr.recognition.recognition_result import media_identity_for_task


def soundtrack(root):
    path = root / "talk.wav"
    t = np.arange(16000 * 4) / 16000
    pcm = .24 * np.sin(2 * np.pi * t * np.where(t < 2, 210, 155))
    with wave.open(str(path), "wb") as wav:
        wav.setparams((1, 2, 16000, len(t), "NONE", ""))
        wav.writeframes((pcm * 32767).astype("<i2").tobytes())
    return path


def deliver(root, path):
    output = root / "studio" / ("episode" + PROJECT_SUFFIX)
    result = create_studio_outputs(path, [
        SubtitleCue(1, .15, 1.65, "怎么走", speaker="S01"),
        SubtitleCue(2, 1.35, 1.85, "这边", speaker="S00"),
        SubtitleCue(3, 2.1, 3.87, "先停下", speaker="S00"),
    ], txt_path="", target_project_path=output, decoded_audio_seconds=4.,
        generation_metadata={"job_id": "w11-offline-delivery", "media_identity": media_identity_for_task(path)})
    assert result["project"], result.get("project_error")
    return load_project(output)


@pytest.mark.parametrize("value", [None, "true", "yes", "01", "0"])
def test_exact_opt_in_only_never_enters_hook(tmp_path, monkeypatch, value):
    if value is None:
        monkeypatch.delenv("TWOBYTEASR_ASR_NEXTGEN", raising=False)
    else:
        monkeypatch.setenv("TWOBYTEASR_ASR_NEXTGEN", value)
    monkeypatch.setattr(delivery, "enrich_new_project", lambda *_: pytest.fail("entered W11"))
    project = deliver(tmp_path, soundtrack(tmp_path))
    assert "asr_nextgen" not in project.generation_metadata
    assert [c.text for c in project.cues] == ["怎么走", "这边", "先停下"]


def test_voice_bank_is_matched_during_fresh_delivery_and_reopen_does_not_relearn(tmp_path, monkeypatch):
    monkeypatch.setenv("TWOBYTEASR_ASR_NEXTGEN", "1")
    db = SpeakerVault(tmp_path / "bank.sqlite", model="ecapa-v1", candidate_threshold=.45)
    db.enroll(VoiceProfile("known", "夏天", color="#AADD99"), [[1, 0], [1, 0]])
    db.enroll(VoiceProfile("other", "小满"), [[0, 1]])
    monkeypatch.setattr(delivery, "voice_bank", lambda: db)
    heard = []

    def classify(pcm, rate):
        peak = np.argmax(abs(np.fft.rfft(pcm))) * rate / len(pcm)
        heard.append(round(peak))
        return [1., 0.] if peak > 190 else [-.6, .8]

    monkeypatch.setattr(EcapaEmbedder, "local", lambda: classify)
    path = soundtrack(tmp_path)
    before = db.path.read_bytes()
    project = deliver(tmp_path, path)
    info = project.generation_metadata["asr_nextgen"]
    assert set(heard) == {155, 210}, info
    assert info["voices"]["S01"]["status"] == "auto"
    assert info["voices"]["S00"]["status"] == "candidate"
    assert info["overlap_ranges"] == [[1350, 1650, "S00", "S01"]]
    by_id = {s.id: s for s in project.speakers}
    assert by_id["S01"].name == "夏天" and by_id["S01"].color == "#AADD99"
    assert by_id["S00"].name != "小满" and not by_id["S00"].color
    assert "_sample" not in repr(info)
    assert project.cues[0].appearance_override["primary_color"] == "#AADD99"
    assert db.path.read_bytes() == before
    again = deliver(tmp_path, path)
    assert again.project_id == project.project_id and len(heard) == 2


def test_unavailable_optional_model_keeps_every_word(tmp_path, monkeypatch):
    monkeypatch.setenv("TWOBYTEASR_ASR_NEXTGEN", "1")

    def broken():
        raise OSError("private path or log")

    monkeypatch.setattr(delivery, "voice_bank", broken)
    project = deliver(tmp_path, soundtrack(tmp_path))
    info = project.generation_metadata["asr_nextgen"]
    assert info["voice_error"] == "OSError" and "private path" not in repr(info)
    assert len(project.cues) == 3

def test_home_choice_uses_second_stream_not_the_first_track(tmp_path, monkeypatch):
    import shutil
    import subprocess
    from twobyteasr.recognition.live_media import read_window

    monkeypatch.setenv("TWOBYTEASR_ASR_NEXTGEN", "1")
    path = tmp_path / "two-tracks.mkv"
    subprocess.run([shutil.which("ffmpeg"), "-nostdin", "-hide_banner", "-loglevel", "error",
                    "-f", "lavfi", "-i", "sine=220:sample_rate=16000:duration=4", "-itsoffset", "0.5",
                    "-f", "lavfi", "-i", "sine=620:sample_rate=16000:duration=3.5", "-map", "0:a",
                    "-map", "1:a", "-c:a", "pcm_s16le", str(path)], check=True, timeout=25)
    selection = {"audio_stream": 1, "audio_stream_index": 1}
    heard = read_window(path, path.stat().st_size, 0, 16000, audio_index=1, home_selection=selection)
    assert not heard.pcm[:7900].any() and np.max(abs(heard.pcm[8500:])) > .05
    db = SpeakerVault(tmp_path / "voices.sqlite", model="ecapa-v1")
    db.enroll(VoiceProfile("host", "甲"), [[1, 0]])
    db.enroll(VoiceProfile("guest", "乙"), [[0, 1]])
    monkeypatch.setattr(delivery, "voice_bank", lambda: db)

    def classify(pcm, rate):
        peak = np.argmax(abs(np.fft.rfft(pcm))) * rate / len(pcm)
        return [1., 0.] if peak < 400 else [0., 1.]

    monkeypatch.setattr(EcapaEmbedder, "local", lambda: classify)
    result = create_studio_outputs(path, [SubtitleCue(1, .7, 3.5, "第二条")], txt_path="",
        target_project_path=tmp_path / "studio" / ("selected" + PROJECT_SUFFIX), decoded_audio_seconds=4.,
        generation_metadata={"job_id": "w11-selected", "media_identity": media_identity_for_task(
            path, selection=selection)})
    project = load_project(result["project"])
    assert project.speakers[0].name == "乙", project.generation_metadata.get("asr_nextgen")

def test_raw_activity_prevents_a_lost_reply_from_polluting_solo_enrollment(tmp_path, monkeypatch):
    from twobyteasr.recognition.transcript_data import SpeechSegment
    monkeypatch.setenv("TWOBYTEASR_ASR_NEXTGEN", "1")
    source = soundtrack(tmp_path)
    output = tmp_path / "new" / ("recording" + PROJECT_SUFFIX)
    result = create_studio_outputs(source, [
        SubtitleCue(1, 0, 1.5, "介绍", speaker="S00"),
        SubtitleCue(2, 1.5, 3.2, "甲说", speaker="S00"),
    ], txt_path="", target_project_path=output, decoded_audio_seconds=4.,
        generation_metadata={"job_id": "w11-hidden-activity", "media_identity": media_identity_for_task(source)},
        segments=[SpeechSegment(1, 0, 1.5, "介绍", .91, [], "S00"),
                  SpeechSegment(2, 1.5, 3.2, "甲说", .91, [], "S00"),
                  SpeechSegment(3, 1.5, 3.2, "乙也说", .95, [], "S01", primary_source="sensevoice")])
    project = load_project(result["project"])
    assert project.generation_metadata["asr_nextgen"]["overlap_ranges"] == [[1500, 3200, "S00", "S01"]]
    samples, pairs, uncertain = delivery._regions(project)
    assert not uncertain and len(pairs) == 1 and all(s["end"] <= 1.5 for s in samples)
    assert [c.text for c in project.cues] == ["介绍", "甲说"]
