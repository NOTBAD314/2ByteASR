"""One broken value in a recognizer's reply costs at most the time of one sentence.

The same recording is read as each service writes it, once whole and once with
one broken value (``recognizer_replies``). The two results may differ only in the
sentence that holds the value: its words stay, its range stays between its
neighbours and is marked as a range, and nobody else's words, times or speaker
move. Up to 1.3.3 such a sentence was missing from the project without a word,
or the words after it moved to their neighbour's time.
"""
import math

import pytest

import subtitle_core  # noqa: F401  (loads the modules in the app's order)
from tests import recognizer_replies as replies
from twobyteasr.recognition import asr, asr_schema

NAN, INF = float("nan"), float("inf")
BROKEN = {
    "no start": dict(start=None), "no end": dict(end=None), "no time": dict(start=None, end=None),
    "NaN start": dict(start=NAN), "NaN end": dict(end=NAN), "endless": dict(end=INF),
    "true as a time": dict(start=True), "false as a time": dict(end=False), "a word as a time": dict(start="soon"),
    "before the audio": dict(start=-3.0, end=-1.0), "end before start": "swap",
}
SERVICES = tuple(replies.ENDPOINTS)


def break_time(row, value):
    if value == "swap":
        row["start"], row["end"] = row["end"], row["start"]
    else:
        row.update(value)


def read(service, sentences):
    rows, requests = replies.read_reply(service, replies.ENDPOINTS[service][0](sentences))
    assert requests == 1, "a paid request is not sent again because of one value"
    return replies.characters(rows)


def assert_only_this_sentence_differs(good, got, index, *, whole=False):
    slices = replies.sentence_slices()
    assert "".join(row[0] for row in got) == "".join(row[0] for row in good), "no word is lost, doubled or moved"
    for number, part in enumerate(slices):
        if whole or number != index:
            assert got[part] == good[part], f"sentence {number} was not broken"
    broken, start, end = got[slices[index]], replies.CHUNK["start"], replies.CHUNK["end"]
    before = [row[2] for row in good[:slices[index].start]]
    after = [row[1] for row in good[slices[index].stop:]]
    assert all(math.isfinite(row[1]) and math.isfinite(row[2]) and row[1] < row[2] for row in broken)
    assert min(row[1] for row in broken) >= max([start, *before]) - .001
    assert max(row[2] for row in broken) <= min([end, *after]) + .001
    assert {row[3] for row in broken} == {row[3] for row in good[slices[index]]}, "who said it is still known"
    return broken


@pytest.mark.parametrize("damage", BROKEN)
@pytest.mark.parametrize("service", SERVICES)
def test_a_sentence_without_a_usable_time_stays_between_its_neighbours(service, damage):
    good = read(service, replies.said())
    for index in range(len(replies.PEOPLE_SAID)):
        got = read(service, replies.damaged(index, lambda row: break_time(row, BROKEN[damage]), words=False))
        broken = assert_only_this_sentence_differs(good, got, index)
        assert {row[4] for row in broken} == {"request"}, "the range is marked: nobody measured these words"
        rows, _ = replies.read_reply(service, replies.ENDPOINTS[service][0](
            replies.damaged(index, lambda row: break_time(row, BROKEN[damage]), words=False)))
        assert [bool(row["provider_source"].get("time_missing")) for row in rows] == [number == index for number in range(5)]


@pytest.mark.parametrize("damage", BROKEN)
@pytest.mark.parametrize("service", SERVICES)
def test_its_characters_still_say_when_a_broken_sentence_was_said(service, damage):
    good = read(service, replies.said())
    for index in range(len(replies.PEOPLE_SAID)):
        got = read(service, replies.damaged(index, lambda row: break_time(row, BROKEN[damage])))
        assert_only_this_sentence_differs(good, got, index)


@pytest.mark.parametrize("damage", [key for key in BROKEN if key != "before the audio"])
@pytest.mark.parametrize("service", SERVICES)
def test_one_character_without_a_time_changes_no_other_sentence(service, damage):
    good = read(service, replies.said())
    for index in range(len(replies.PEOPLE_SAID)):
        for place in (0, 1, -1):
            got = read(service, replies.damaged(index, lambda row: break_time(row["words"][place], BROKEN[damage])))
            assert_only_this_sentence_differs(good, got, index)


@pytest.mark.parametrize("service", SERVICES)
def test_sentences_in_a_row_without_a_time_all_stay(service):
    good = read(service, replies.said())
    sentences = replies.said()
    for index in (1, 2):
        sentences[index].update(start=None, end=None, words=[])
    got = read(service, sentences)
    slices = replies.sentence_slices()
    assert "".join(row[0] for row in got) == "".join(row[0] for row in good)
    for index in (0, 3, 4):
        assert got[slices[index]] == good[slices[index]]
    # Two repeated sentences: the one that is said twice is not taken for its copy.
    assert {(row[1], row[2]) for row in (*got[slices[1]], *got[slices[2]])} == {(102.6, 108.0)}


@pytest.mark.parametrize("service", SERVICES)
def test_a_reply_without_any_time_is_one_range_and_loses_nothing(service):
    sentences = replies.said()
    for row in sentences:
        row.update(start=None, end=None, words=[])
    got = read(service, sentences)
    assert "".join(row[0] for row in got) == "".join(text for text, *_ in replies.PEOPLE_SAID)
    assert {(row[1], row[2]) for row in got} == {(replies.CHUNK["start"], replies.CHUNK["end"])}
    assert {row[4] for row in got} == {"request"}


def test_a_reply_kept_by_an_older_version_is_read_the_same_way():
    """Paid replies are kept; one stored with NaN gave a sentence to nobody each time it was used again."""
    stored = dict(text="甲乙丙丁", segments=[dict(start=NAN, end=2.0, text="甲乙"), dict(start=3.0, end=4.0, text="丙丁")], words=[])
    rows = asr._api_transcription_rows(stored, replies.CHUNK)
    assert [row["text"] for row in rows] == ["甲乙", "丙丁"]
    assert 100.0 <= rows[0]["start"] < rows[0]["end"] <= rows[1]["start"] == 103.0


@pytest.mark.parametrize("body", ["[1]", '"text"', "7", "null", '{"text": 5.5e999, "segments": "x"}', '{"segments": {"0": {}}, "text": ["a"]}'])
def test_a_reply_that_cannot_be_read_is_not_paid_for_twice(body):
    from twobyteasr.recognition.asr_request_budget import SubmissionUncertain
    import requests
    sent = []

    def post(*args, **kwargs):
        sent.append(args)
        return replies.http_answer(body)
    import numpy as np
    from types import SimpleNamespace
    with pytest.raises(SubmissionUncertain):
        asr.call_qwen_asr_api(np.zeros(16000, dtype=np.float32), "", endpoint={**replies.ENDPOINTS["openai"][1], "api_key": "synthetic"},
                              requests_module=SimpleNamespace(**{**vars(requests), "post": post}))
    assert len(sent) == 1


def test_silence_is_still_an_answer():
    for body in ('{"text": ""}', "{}", '{"text": "", "segments": [], "words": []}', '{"text": null, "segments": null}'):
        assert replies.read_reply("openai", body)[0] == []


def test_two_people_with_a_name_and_a_number_stay_two():
    sentences = replies.said()
    names = ("Guest-1", "Host-1", "Guest-1", "spk_1_2", "Host-1")
    for row, name in zip(sentences, names):
        row["speaker"] = name
    got = read("openai", sentences)
    assert [got[part][0][3] for part in replies.sentence_slices()] == list(names)
    # The forms the services number their speakers with are still one person each.
    assert {asr._normalize_speaker_id(value) for value in (1, "1", 1.0, "1.0", "S01", "spk_1", "SPEAKER_01", "speaker 1")} == {"S01"}
    assert asr._normalize_speaker_id(0) == "S00"
    assert [asr._normalize_speaker_id(value) for value in (None, "", True, -1, "-1", NAN, {}, [])] == [None] * 8


@pytest.mark.parametrize("stamp", [None, [None, 200], [100, None], [100, NAN], [True, 200], [200, 100], [-200, -100], "x", []])
def test_a_character_without_a_stamp_does_not_move_the_ones_after_it(stamp):
    """FunASR sends the characters and their times as two lists."""
    whole = asr.funasr_timestamp_tokens(dict(text="甲乙丙丁", timestamp=[[0, 100], [100, 200], [200, 300], [300, 400]]))
    got = asr.funasr_timestamp_tokens(dict(text="甲乙丙丁", timestamp=[[0, 100], stamp, [200, 300], [300, 400]]))
    assert "".join(row["text"] for row in got) == "甲乙丙丁"
    assert [(row["text"], row["start"], row["end"]) for row in got[-2:]] == [(row["text"], row["start"], row["end"]) for row in whole[-2:]]
    assert got[0]["start"] == 0 and got[-3]["end"] <= got[-2]["start"]


@pytest.mark.parametrize("stamp", [("乙", .5, NAN), ("乙", None, 1.0), ("乙", True, 1.0), ("乙", 1.0, .5)])
def test_a_firered_character_without_a_time_is_not_left_out(stamp):
    reply = dict(results=[dict(segment_id=1, text="甲乙丙", timestamp=[["甲", 0, .5], list(stamp), ["丙", 1.0, 1.5]])])
    segments = asr_schema.normalize_firered_worker_result(reply, [dict(offset=10, duration=5)])["segments"]
    tokens = [token for row in segments for token in row["tokens"]]
    assert "".join(row["text"] for row in segments) == "甲乙丙" == "".join(token["text"] for token in tokens)
    assert (tokens[-1]["start"], tokens[-1]["end"]) == (11.0, 11.5)
    assert all(10 <= token["start"] < token["end"] <= 15 for token in tokens)


@pytest.mark.parametrize("row", [dict(start=1, end=NAN, text="甲"), dict(start=1, end=INF, text="甲"), dict(start=True, end=2, text="甲"),
                                 dict(start=1, end=2, text={"a": "甲"}), dict(start=1, end=2, text=["甲"])])
def test_the_shared_row_check_refuses_what_is_no_time_or_no_text(row):
    with pytest.raises(asr_schema.SchemaContractError):
        asr_schema.validate_flat_segments([row], producer="synthetic", consumer="test")
