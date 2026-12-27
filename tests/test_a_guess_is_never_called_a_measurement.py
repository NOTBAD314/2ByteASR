"""對齊時間：每句開頭和結尾要嘛是真的量到、而且落在該落的範圍，要嘛就說沒量到；重試的結果只有在和原本量到的部分對得上時才採用；補零、音量調整後換算回原本的時間不能差一格。"""
import copy

import numpy as np
import pytest

from twobyteasr.recognition import alignment_measurements as am

STEP = 80


def unit(first, last, start, end, *, starts="model", ends="model", **more):
    return dict(char_start=first, char_end=last, start_ms=start, end_ms=end, start_basis=starts, end_basis=ends, raw_start_ms=start, raw_end_ms=end, **more)


def ends(row):
    return row["start"]["value_ms"], row["end"]["value_ms"]


TEXT = "，今天去打怪。"
WORDS = [unit(1, 3, 1000, 1400), unit(3, 4, 1400, 1600), unit(4, 6, 1600, 2200)]


def test_the_first_and_last_letter_give_the_ends():
    found = am.sentence_measurement(TEXT, WORDS, [], (0, 5000))
    assert ends(found) == (1000, 2200) and found["start"]["source_pass"] == "word" and (found["start"]["unit_id"], found["end"]["unit_id"]) == (0, 2) and found["end"]["original_span"] == [4, 6] and found["start"]["unit_duration_reliable"] is True
    assert ends(am.sentence_measurement("。。", WORDS, [], (0, 5000))) == (None, None)


@pytest.mark.parametrize("words, valid, expected, reason", [
    ([dict(WORDS[0], start_basis="interpolated"), *WORDS[1:]], (0, 5000), (None, 2200), "guard_rejected"), (WORDS, (1001, 5000), (None, 2200), "guard_rejected"), (WORDS, (1000, 2200), (1000, 2200), None), (WORDS, (0, 2199), (1000, None), None),
    (WORDS[1:], (0, 5000), (None, 2200), "original_span_not_found"), ([dict(WORDS[0], start_ms=None), *WORDS[1:]], (0, 5000), (None, 2200), "guard_rejected"), ([], (0, 5000), (None, None), "original_span_not_found"), (None, (0, 5000), (None, None), "original_span_not_found")])
def test_what_was_not_measured_is_said_to_be_missing(words, valid, expected, reason):
    found = am.sentence_measurement(TEXT, words, None, valid)
    assert ends(found) == expected
    if expected[0] is None:
        assert found["start"]["reason"] == reason and (reason != "guard_rejected" or [(row["unit_id"], row["source_pass"]) for row in found["start"]["rejected"]] == [(0, "word")])


def test_single_letters_fill_in_where_words_could_not():
    letters = [unit(1, 2, 1040, 1200), unit(5, 6, 1900, 2240)]
    found = am.sentence_measurement(TEXT, [dict(WORDS[0], start_basis="interpolated"), *WORDS[1:]], letters, (0, 5000))
    assert ends(found) == (1040, 2200) and found["start"]["source_pass"] == "char" and found["end"]["source_pass"] == "word"


def test_ends_in_the_wrong_order_are_both_refused():
    found = am.sentence_measurement("今天", [unit(0, 1, 2000, 2100), unit(1, 2, 1500, 2000)], [], (0, 5000))
    assert ends(found) == (None, None) and found["start"]["reason"] == "sentence_endpoint_order_conflict" and found["start"]["candidate"]["value_ms"] == 2000


@pytest.mark.parametrize("start, end, conflict", [(1000, 2000, False), (None, None, False), (1999, 2500, False), (2000, 2500, True), (0, 1000, True), (0, 1001, False), (2000, None, True), (None, 1000, True), (500, 900, True), (1500, 1500, True)])
def test_a_measurement_outside_the_original_sentence_is_a_conflict(start, end, conflict):
    row = dict(start=dict(value_ms=start), end=dict(value_ms=end))
    assert am.ownership_conflict(row, (1000, 2000)) is conflict and am.ownership_conflict(row, None) is False


# --- 重試 -------------------------------------------------------------------

def measured(start, end):
    return dict(start=dict(value_ms=start), end=dict(value_ms=end))


@pytest.mark.parametrize("primary, retry, anchors, expected", [
    ((None, 2000), (1000, 2000), 0, (1000, 2000)), ((None, 2000), (1000, 2000 + STEP), 0, (1000, 2000)), ((None, 2000), (1000, 2001 + STEP), 0, (None, 2000)),                # 另一端差超過一格：不是同一句
    ((None, 2000), (1000, 3000), 2, (1000, 2000)), ((None, 2000), (1000, 3000), 1, (None, 2000)), ((None, 2000), (1000, None), 2, (1000, 2000)),                                # 句子裡有兩處對得上也行
    ((None, 2000), (2000, 2000), 0, (None, 2000)), ((1000, None), (1000, 1000), 0, (1000, None)), ((1000, None), (1000, 1800), 0, (1000, 1800)), ((None, 2000), (499, 2000), 0, (None, 2000)), ((None, 2000), (500, 2000), 0, (500, 2000)),
    ((1000, None), (1000, 4001), 0, (1000, None)), ((None, None), (1000, 2000), 2, (None, None)), ((1000, 2000), (900, 2100), 2, (1000, 2000))])
def test_a_second_try_fills_only_what_is_missing_and_agrees(primary, retry, anchors, expected):
    before = measured(*primary)
    kept = copy.deepcopy(before)
    accepted, used = am.accept_retry(before, measured(*retry), source_range=(500, 4000), anchors=[dict(span=[index, index + 1]) for index in range(anchors)])
    assert ends(accepted) == expected and before == kept and used == [side for side, old, new in zip(("start", "end"), primary, expected) if old != new]
    for side in used:
        assert accepted[side]["source"] == "source_continuous_context_retry"


def test_places_where_both_tries_agree():
    retry = [unit(1, 3, 1000 + STEP, 1400 + STEP + 1), unit(3, 4, 1400, 1600, ends="interpolated"), unit(4, 6, 1500, 1500), unit(9, 10, 1, 2)]
    found = am.matching_anchors(WORDS, retry)
    assert [(row["span"], row["side"], row["primary_ms"], row["retry_ms"], row["delta_ms"]) for row in found] == [([1, 3], "start", 1000, 1080, 80), ([3, 4], "start", 1400, 1400, 0)]


# --- 換算回原本的時間 -------------------------------------------------------

@pytest.mark.parametrize("left, right", [(0, 0), (320, 0), (0, 160), (1600, 800)])
@pytest.mark.parametrize("enabled", [True, False])
def test_a_moment_in_the_prepared_sound_is_the_same_moment_in_the_original(left, right, enabled):
    sound = np.zeros(16000, np.float32)
    sound[left + 5000] = .25
    before = sound.copy()
    prepared, shift, details = am.model_audio(sound, (left, right), enabled=enabled)
    at = int(np.argmax(np.abs(prepared)))
    assert at / 16 + shift == (left + 5000) / 16 and prepared[at] == (1. if enabled else .25) and np.array_equal(sound, before)
    assert details["valid_original_samples"] == [left, 16000 - right] and details["valid_samples"] == 16000 - left - right and len(prepared) == details["valid_samples"] + sum(details["added_model_padding_samples"])
    assert details["feature_origin_original_samples"] == shift * 16 and details["level_scale"] == (4. if enabled else 1.)


def test_silence_stays_silence_and_declared_padding_must_be_empty():
    prepared, _shift, details = am.model_audio(np.zeros(1600, np.float32))
    assert not prepared.any() and details["level_scale"] == 1. and len(prepared) == 1600 + 2560
    long = np.zeros(300 * 16000 - 2560, np.float32)
    assert len(am.model_audio(long)[0]) == 300 * 16000 and len(am.model_audio(np.zeros(len(long) + 1, np.float32))[0]) == len(long) + 1                    # 太長就不加
    sound = np.ones(1000, np.float32)
    for padding in ((1, 0), (0, 1), (-1, 0), (500, 500)):
        with pytest.raises(ValueError):
            am.model_audio(sound, padding)


def test_the_window_for_another_try_stays_around_the_original_sentence():
    job = dict(parent_pcm_range_ms=(10000, 12000), source_clock_verified=False, text="今天")
    assert am.retry_window(job, 160000, 200000, (0, 10**6)) == (144000, 216000, "source_continuous_context") and am.retry_window(job, 160000, 200000, (150000, 201000))[:2] == (150000, 201000)


# --- 給畫面用的 -------------------------------------------------------------

def test_text_is_never_lost_and_a_fallback_is_marked_as_one():
    pieces = [dict(char_start=0, char_end=2, start_ms=100, end_ms=500, start_basis="x", end_basis="x", word_indices=[0]), dict(char_start=2, char_end=4, start_ms=500, end_ms=900, start_basis="x", end_basis="x", word_indices=[1]), dict(char_start=4, char_end=6, start_ms=900, end_ms=1500, start_basis="x", end_basis="x", word_indices=[2])]
    kept = copy.deepcopy(pieces)
    parts, fallback = am.display_segments(pieces, measured(500, 850), valid_range=(0, 2000))
    assert [(part["char_start"], part["char_end"], part["start_ms"], part["end_ms"], part["start_basis"], part["end_basis"], part["word_indices"]) for part in parts] == [(0, 6, 500, 850, "model", "model", [0, 1, 2])] and fallback == [] and pieces == kept
    parts, fallback = am.display_segments(pieces, measured(None, None), valid_range=(200, 1400))
    assert (parts[0]["start_ms"], parts[0]["start_basis"], parts[-1]["end_ms"], parts[-1]["end_basis"]) == (200, "input_edge_fallback", 1400, "input_edge_fallback")
    assert [(row["side"], row["display_ms"], row["measured"]) for row in fallback] == [("start", 200, False), ("end", 1400, False)]
    parts, fallback = am.display_segments(pieces, measured(None, 1450), valid_range=(0, 2000))
    assert parts[-1]["end_ms"] == 1450 and [(row["side"], row["display_ms"], row["basis"], row["measured"]) for row in fallback] == [("start", 100, "x", False)] and am.display_segments([], measured(1, 2), valid_range=(0, 1)) == ([], [])
