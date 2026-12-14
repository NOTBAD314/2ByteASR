"""Text, identity and measured time through the cloud-to-reference conversion."""
import pytest
import subtitle_core  # initialize the legacy core before its stage modules

from twobyteasr.providers.cloud_asr_jobs import validate_filetrans_result
from twobyteasr.recognition.asr import _api_transcription_rows, _filetrans_task_rows


def _filetrans(sentences):
    payload = {"transcripts": [{"channel_id": 0, "sentences": sentences}]}
    validate_filetrans_result(payload, 1.0)
    result = _filetrans_task_rows(payload, 1.0)
    result["timestamp_source"] = "qwen31_native"
    return _api_transcription_rows(result, {"start": 295.0, "end": 296.0})


def test_last_word_before_request_boundary_keeps_text_time_and_speaker():
    rows = _filetrans([dict(begin_time=350, end_time=1000, text="等等好", speaker_id=0, words=[
        dict(begin_time=350, end_time=980, text="等等"),
        dict(begin_time=980, end_time=1000, text="好", speaker_id=1)])])
    assert [(row["speaker"], row["text"]) for row in rows] == [("S00", "等等"), ("S01", "好")]
    assert (rows[-1]["start"], rows[-1]["end"]) == pytest.approx((295.98, 296.0))


def test_token_in_last_ten_ms_cannot_extend_into_the_next_request():
    rows = _filetrans([dict(begin_time=100, end_time=1000, text="走吧", speaker_id=0, words=[
        dict(begin_time=100, end_time=980, text="走"), dict(begin_time=990, end_time=1000, text="吧")])])
    assert rows[0]["tokens"][-1]["end"] == 296.0
    assert rows[0]["end"] == 296.0


def test_short_measured_turn_does_not_overlap_the_following_speaker():
    rows = _filetrans([dict(begin_time=500, end_time=900, text="嗯走", speaker_id=0, words=[
        dict(begin_time=500, end_time=510, text="嗯"),
        dict(begin_time=510, end_time=900, text="走", speaker_id=1)])])
    assert rows[0]["end"] == rows[1]["start"] == 295.51
    assert rows[0]["tokens"][0]["end"] == 295.51


def test_missing_speaker_on_a_different_channel_is_not_a_vote_for_channel_zero():
    payload = {"transcripts": [
        {"channel_id": channel, "sentences": [
            dict(begin_time=0, end_time=1000, sentence_id=1, speaker_id=speaker, text=text,
                 words=[dict(begin_time=100, end_time=900, text=text)])]}
        for channel, speaker, text in ((0, 1, "收到"), (1, None, "好"))]}
    rows = _api_transcription_rows(_filetrans_task_rows(payload, 1.0), dict(start=0, end=1))
    assert [row.get("speaker") for row in rows] == ["S01", None]


def test_overlapping_sentence_with_no_speaker_does_not_take_its_neighbours_label():
    rows = _filetrans([
        dict(begin_time=100, end_time=900, text="甲的話", speaker_id=0,
             words=[dict(begin_time=100, end_time=900, text="甲的話")]),
        dict(begin_time=200, end_time=600, text="回應",
             words=[dict(begin_time=200, end_time=600, text="回應")])])
    assert [(row["text"], row.get("speaker")) for row in rows] == [("甲的話", "S00"), ("回應", None)]


@pytest.mark.parametrize("pieces", [["再", "來"], ["再", "再", "來", "一次"]])
def test_words_without_segments_cannot_truncate_or_duplicate_the_transcript(pieces):
    result = dict(text="再來一次", segments=[], words=[
        dict(start=i / 4, end=(i + 1) / 4, word=piece, speaker=0) for i, piece in enumerate(pieces)])
    rows = _api_transcription_rows(result, dict(start=30, end=31))
    assert [r["text"] for r in rows] == ["再來一次"]
    assert not rows[0].get("tokens")
    assert rows[0]["timing_precision"] == "request"


def test_words_without_segments_keep_two_speakers_and_original_spelling():
    result = dict(text="Hi, Alex. Hi!", segments=[], words=[
        dict(start=0, end=.2, word="Hi", speaker=0),
        dict(start=.3, end=.6, word="Alex", speaker=0),
        dict(start=.7, end=.9, word="Hi", speaker=1)])
    rows = _api_transcription_rows(result, dict(start=30, end=31))
    assert [(r["text"], r["speaker"]) for r in rows] == [("Hi, Alex.", "S00"), ("Hi!", "S01")]
    assert rows[1]["tokens"][0]["start"] == 30.7
