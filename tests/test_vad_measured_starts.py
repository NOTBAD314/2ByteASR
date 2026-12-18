"""Stage 10 must preserve acoustic starts even with a verified VAD region."""
import pytest
import subtitle_core  # initialize the shared timing configuration
from twobyteasr.recognition.transcript_data import SubtitleCue
from twobyteasr.subtitle_rules.timing import pull_late_starts_to_vad_onsets


@pytest.mark.parametrize("basis", [
    "firered_ctc_measured", "firered_word", "firered_source_span", "provider_word",
    "provider_words", "source_word", "aligner_words", "forced_aligner_word", "estimate", None,
])
def test_only_sentence_starts_may_move(basis):
    cue = SubtitleCue(84, 490.140, 493.321, "弑神兵器降临")
    if basis:
        cue.start_timing_basis = basis
    previous = SubtitleCue(83, 488, 490.14, "上一句")
    region = dict(start=489.767, end=493.5, detector="firered_vad", speech_verified=True)
    pull_late_starts_to_vad_onsets([previous, cue], [region], 60)
    assert cue.start == previous.end == 490.140


@pytest.mark.parametrize("evidence", [
    {"confidence": .99},
    {"kind": "music", "speech_verified": True},
    {"kind": "effect", "speech_corroborated": True},
])
def test_detector_alone_or_background_cannot_move_sentence_start(evidence):
    cue = SubtitleCue(1, 1.3, 2.2, "测试")
    cue.start_timing_basis = "source_segment"
    region = dict(start=1., end=2.3, detector="firered_vad", **evidence)
    pull_late_starts_to_vad_onsets([cue], [region], 60)
    assert cue.start == 1.3


def test_padded_onset_is_not_evidence_of_a_late_sentence():
    cue = SubtitleCue(126, 666.561, 668.18, "因为是一个终端嘛")
    cue.start_timing_basis = "source_segment"
    region = dict(start=666.43, end=671.92, detector="firered_vad", speech_verified=True)
    pull_late_starts_to_vad_onsets([cue], [region], 60)
    assert cue.start == 666.561
