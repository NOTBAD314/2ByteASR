"""Joins between the recognized pieces of a long recording: nothing lost, nothing twice, nothing moved.

Every small case below is a failure that replays of synthetic recordings (``long_seam_lab``)
showed, or its counterpart, which must stay as it was. They use the application's own entry
points. Invented lines and times only: no model, audio, account or network.
"""
import contextlib
import copy
import hashlib
import io
import json
import random
from types import SimpleNamespace as NS
from unittest.mock import patch

import pytest

import subtitle_core as core
from tests import long_seam_corpus, long_seam_lab as lab


# ---- two windows of whole lines (MOSS) -----------------------------------------------------------

def join(left, right, *, offset=160., length=180., seconds=340.):
    """Rows are (start, end, text[, speaker]) in seconds of the recording."""
    import moss_firered_pipeline as pipeline
    windows = [(0., left), (offset, right)]
    payload = dict(result_type="MOSSResult", schema_version="1.0", chunks=[
        dict(chunk_id=number + 1, offset=at, duration=length, segments=[
            dict(start=round(row[0] - at, 3), end=round(row[1] - at, 3), text=row[2], speaker=row[3] if len(row) > 3 else "S01")
            for row in rows]) for number, (at, rows) in enumerate(windows)])
    import numpy
    names = sorted({row["speaker"] for chunk in payload["chunks"] for row in chunk["segments"]})
    prints = {(number, name): numpy.eye(len(names), dtype=numpy.float32)[names.index(name)]
              for number, chunk in enumerate(payload["chunks"]) for name in {row["speaker"] for row in chunk["segments"]}}
    with patch.object(pipeline, "_compute_chunk_speaker_embeddings", lambda *a, **k: prints), \
            core.capture_review_items() as reviews, contextlib.redirect_stdout(io.StringIO()):
        result = pipeline._merge_moss_chunks(payload, seconds, core)
    rows = [(row["start"], row["end"], row["text"]) for row in result["segments"]]
    return rows, [item for item in reviews if item["category"] == "分段接合待复核"], result


def text_of(rows):
    return "".join(row[2] for row in sorted(rows))


BEFORE = [(150., 158., "前面這一段只有第一個分段聽到")]
AFTER = [(182., 190., "後面這一段只有第二個分段聽到")]


def test_a_line_whose_two_copies_are_cut_differently_is_not_lost():
    # Left: one long line whose centre is past 170 s. Right: the same words in two lines, whose
    # centres are before it. Each window left the line to the other one.
    rows, reviews, _ = join(BEFORE + [(166., 175.4, "先不要開大招等我把小怪清完再說")],
                            [(166.1, 169.6, "先不要開大招"), (163., 164.4, "好"), (175.9, 181., "左邊的門開了")] + AFTER)
    assert text_of(rows).count("先不要開大招") == 1
    assert "等我把小怪清完再說" in text_of(rows)
    assert "左邊的門開了" in text_of(rows)


def test_a_line_whose_two_copies_are_cut_differently_is_not_kept_twice():
    rows, _, _ = join(BEFORE + [(165., 172., "先不要開大招"), (172.2, 176., "等我把小怪清完再說")],
                      [(168.4, 176.1, "先不要開大招等我把小怪清完再說"), (177., 181., "左邊的門開了")] + AFTER)
    text = text_of(rows)
    assert text.count("先不要開大招") == 1 and text.count("等我把小怪清完再說") == 1 and text.count("左邊的門開了") == 1


def test_a_line_said_three_times_across_the_seam_stays_three_times():
    said = [(166., 167.2, "快跑"), (168.4, 169.6, "快跑"), (170.8, 172., "快跑")]
    rows, reviews, _ = join(BEFORE + said + [(174., 177., "往左邊走")],
                            [(a + .12, b + .1, text) for a, b, text in said] + [(174.1, 177.1, "往左邊走")] + AFTER)
    assert [text for *_, text in rows].count("快跑") == 3
    assert not reviews


def test_the_same_words_in_one_window_as_one_line_and_in_the_other_as_three():
    rows, _, _ = join(BEFORE + [(166., 172., "快跑快跑快跑"), (174., 177., "往左邊走")],
                      [(166.1, 167.3, "快跑"), (168.5, 169.7, "快跑"), (170.9, 172.1, "快跑"), (174.1, 177.1, "往左邊走")] + AFTER)
    assert text_of(rows).count("快跑") == 3


def test_an_ending_a_window_repeats_to_itself_is_left_out_and_reported():
    # The recognizer ran out of speech at 180 s and wrote its last line again; the next window heard silence.
    rows, reviews, _ = join(BEFORE + [(171., 174., "這關我打了三個小時"), (177., 179.9, "這關我打了三個小時")],
                            [(171.1, 174.1, "這關我打了三個小時")] + [(186., 190., "終於過了")])
    assert text_of(rows).count("這關我打了三個小時") == 1
    assert len(reviews) == 1 and reviews[0]["ranges"][0][2:] == ["這關我打了三個小時", False]


def test_an_ending_really_said_twice_stays_twice():
    said = [(171., 174., "這關我打了三個小時"), (176.8, 179.4, "這關我打了三個小時")]
    rows, _, _ = join(BEFORE + said, [(a + .1, b + .1, text) for a, b, text in said] + [(186., 190., "終於過了")])
    assert text_of(rows).count("這關我打了三個小時") == 2


def test_a_line_only_one_window_heard_is_kept_with_its_measured_time_and_reported():
    rows, reviews, _ = join(BEFORE + [(165., 168., "左邊的門開了"), (172., 175., "小心後面有人")],
                            [(165.1, 168.1, "左邊的門開了")] + AFTER)
    assert (172., 175., "小心後面有人") in rows
    assert [entry[2:] for item in reviews for entry in item["ranges"]] == [["小心後面有人", True]]


def test_a_shortened_line_ends_where_the_other_window_measured_it():
    # 170 s falls into the left window's long line. The right window measured a line edge there.
    # Sharing the 12 s out by characters would put the border at 168.4 s: nobody measured that.
    rows, _, _ = join(BEFORE + [(162., 174., "先等一下嗯我覺得可以走左邊那條路了")],
                      [(162.1, 171.2, "先等一下嗯"), (171.6, 174.1, "我覺得可以走左邊那條路了"), (175., 181., "左邊的門開了")] + AFTER)
    borders = {edge for start, end, _ in rows for edge in (start, end) if 163. < edge < 173.9}
    assert borders <= {171.2, 171.6}
    assert text_of(rows).count("我覺得可以走左邊那條路了") == 1 and text_of(rows).count("先等一下嗯") == 1


def test_a_word_cut_off_by_the_end_of_a_window_is_not_kept_beside_its_whole_line():
    # 180 s falls into "one more time". The left window wrote its first word at the end of a long line.
    rows, reviews, _ = join(BEFORE + [(174., 180., "我的坐骑差一点就冲过来打我地图右下角有三个宝箱没开one ")],
                            [(174.1, 176.6, "我的坐骑差一点就冲过来打我"), (179.5, 181.3, "one more time one more time")] + AFTER)
    text = text_of(rows)
    assert text.count("one") == 2 and text.count("地图右下角有三个宝箱没开") == 1 and text.count("我的坐骑") == 1


def test_a_single_character_only_one_window_heard_is_reported():
    rows, reviews, _ = join(BEFORE + [(165., 168., "左邊的門開了"), (171.8, 174.9, "小心後面有人好")],
                            [(165.1, 168.1, "左邊的門開了"), (171.9, 174.5, "小心後面有人")] + AFTER)
    told = [entry[2] for item in reviews for entry in item["ranges"]]
    assert "好" in text_of(rows) or "好" in told


def test_two_people_talking_at_once_keep_their_own_lines():
    left = BEFORE + [(167., 172., "我先去拿那把武器", "S01"), (167.5, 173., "不要過去那邊有毒圈", "S02")]
    right = [(167.1, 172.1, "我先去拿那把武器", "S01"), (167.6, 173.1, "不要過去那邊有毒圈", "S02")] + AFTER
    text = text_of(join(left, right)[0])
    assert text.count("我先去拿那把武器") == 1 and text.count("不要過去那邊有毒圈") == 1


def test_every_word_near_a_seam_has_a_source_and_is_used_once():
    recording = lab.load("dev")["dev-mix-party"]
    payload = lab.moss_payload(recording, lab.window_bounds(recording, 90, "speech"), 5)
    _, _, result = lab.join_moss(payload, recording["seconds"])
    seams = result["metadata"]["window_seams"]
    assert len(seams) == len(payload["chunks"]) - 1
    for seam in seams:
        rows = {}
        for window, row, words, used in seam["ledger"]:
            assert window in (seam["left"], seam["right"]) or window < seam["left"]
            assert payload["chunks"][window]["segments"][row]["text"]
            spans = sorted(map(tuple, used))
            assert all(0 <= low < high <= words for low, high in spans)
            assert all(before[1] <= after[0] for before, after in zip(spans, spans[1:])), "a word was used twice"
            rows[window, row] = spans
        for doubt in seam["doubts"]:
            if doubt["kind"] in {"one_window", "cut_off"}:
                assert rows.get((doubt["window"], doubt["row"])), "a reported line was said to be adopted but is not in use"


# ---- the same, with windows that each missed or cut something else ---------------------------------

def join_two(left, right):
    """Two windows that share 80 to 100 s: (rows, what a person is asked to check)."""
    rows, _, result = join(left, right, offset=80., length=100., seconds=180.)
    return sorted(rows), [doubt for seam in result["metadata"].get("window_seams", ()) for doubt in seam["doubts"]]


def test_the_last_character_of_a_line_that_ended_before_the_overlap_is_not_kept_again():
    rows, doubts = join_two([(78.7, 79.98, "敲三下再敲三下")], [(80.05, 80.11, "下"), (120., 122., "收帆")])
    assert [text for _, _, text in rows] == ["敲三下再敲三下", "收帆"] and not doubts


def test_the_first_character_of_a_line_that_begins_after_the_overlap_is_not_kept_again():
    rows, doubts = join_two([(60., 62., "收帆"), (99.98, 100., "把")], [(100.03, 101.9, "把这条绳子系到木桩上面")])
    assert [text for _, _, text in rows] == ["收帆", "把这条绳子系到木桩上面"] and not doubts


def test_a_line_next_to_one_that_only_the_other_window_heard_keeps_its_length():
    """It was squeezed into 0.3 s, because the edge before it belongs to the line this window missed."""
    rows, doubts = join_two([(84.44, 86.27, "把这条绳子系到木桩上面"), (88.3, 92.78, "你们谁动过抽屉里面那封信这一箭打了37点伤害")],
                        [(84.44, 88.01, "把这条绳子系到木桩上面我想先去仓库搬两袋面粉"), (90.22, 92.56, "这一箭打了37点伤害")])
    text = "".join(text for _, _, text in rows)
    assert text.count("你们谁动过抽屉里面那封信") == text.count("我想先去仓库搬两袋面粉") == text.count("这一箭打了37点伤害") == 1
    start, end = next((start, end) for start, end, text in rows if text.startswith("你们谁动过"))
    assert start == 88.3 and end >= 90.2


def test_the_same_words_of_two_people_at_an_edge_are_still_asked_about():
    """Whose words the piece holds cannot be told from the text, so the seam stays on the review list."""
    from twobyteasr.recognition.window_seams import join_windows
    from twobyteasr.subtitle_rules.chinese_script import fold
    row = lambda start, end, speaker, text: dict(start=start, end=end, speaker=speaker, text=text)
    windows = [(0., 100., [row(81., 83.2, "S04", "队长说他千万不要换成冰属性")]),
               (82.6, 180., [row(82.65, 83.15, "S01", "冰属性"), row(120., 122., "S01", "收帆")])]
    joined = join_windows(windows, content=core.content_only, fold=lambda text: fold(text).casefold())
    assert any(doubt["start"] <= 82.9 <= doubt["end"] for seam in joined.seams for doubt in seam["doubts"])


def test_a_line_said_twice_stays_twice_when_each_window_missed_another_copy():
    rows, doubts = join_two([(82., 84.2, "刚才翻墙的那个家伙又回来了"), (87.1, 91., "她把整锅汤都倒进河里了往北边游过去就能看见沙滩")],
                        [(82., 86.2, "刚才翻墙的那个家伙又回来了她把整锅汤都倒进河里了"), (89.05, 91., "往北边游过去就能看见沙滩")])
    assert "".join(text for _, _, text in rows).count("她把整锅汤都倒进河里了") == 2
    assert (84.2, 86.2, "她把整锅汤都倒进河里了") in rows
    assert [(doubt["text"], doubt["adopted"]) for doubt in doubts] == [("她把整锅汤都倒进河里了", True)]


@pytest.mark.parametrize("one,two", [("九百三十四万四千二百六十", "9,344,260"), ("12,984", "一万二千九百八十四"), ("兩萬五千", "25,000")])
def test_an_amount_the_windows_spell_differently_is_one_amount(one, two):
    rows, _ = join_two([(86., 90., f"修这艘船要花{one}块钱"), (90.2, 92., "她把整锅汤倒掉")],
                   [(86., 92., f"修这艘船要花{two}块钱她把整锅汤倒掉")])
    text = "".join(text for _, _, text in rows)
    assert text.count("修这艘船要花") == text.count("块钱") == text.count("她把整锅汤倒掉") == 1


def test_a_line_before_a_differently_spelled_amount_is_not_lost():
    rows, _ = join_two([(90.3, 95.1, "修这艘船要花九千块钱修这艘船要花9,344,260块钱"), (97.05, 99., "她把整锅汤都倒进河里了")],
                   [(92.21, 95.1, "修这艘船要花九百三十四万四千二百六块钱")])
    assert "九千" in "".join(text for _, _, text in rows)


def test_a_line_after_a_differently_spelled_amount_is_not_kept_twice():
    rows, _ = join_two([(76.92, 84.55, "这一箭打了八十七点伤害温度降到12,984度会结冰温度降到一万二千九百八十四度会结冰")],
                   [(80., 84.61, "一万二千九百八十四度会结冰温度降到12984度会结冰")])
    assert "".join(text for _, _, text in rows).count("会结冰") == 2


def test_two_different_amounts_stay_two():
    rows, _ = join_two([(86., 88., "要花三千块"), (88.2, 90.2, "要花四千块")], [(86., 88., "要花三千块"), (88.2, 90.2, "要花四千块")])
    assert [text for _, _, text in rows] == ["要花三千块", "要花四千块"]


# ---- windows of timed words (FireRed) ------------------------------------------------------------

def words(first, texts, step=.2, length=.18):
    return [[text, round(first + number * step, 3), round(first + number * step + length, 3)] for number, text in enumerate(texts)]


def firered(*windows, jobs=None):
    from twobyteasr.recognition.asr_schema import flatten_segment_tokens, normalize_firered_worker_result
    jobs = jobs or [dict(segment_id=number, offset=36. * number, duration=38.) for number in range(len(windows))]
    results = [dict(segment_id=number, text="".join(word[0] for word in stamps), timestamp=stamps) for number, stamps in enumerate(windows)]
    raw = copy.deepcopy(results)
    tokens = flatten_segment_tokens(normalize_firered_worker_result(dict(results=results), jobs))
    assert results == raw, "the recognizer's own answer was changed"
    return tokens


SENTENCE = "現在往左邊那條路走過去"


@pytest.mark.parametrize("drift", [-.12, -.06, -.02, 0., .02, .06, .12])
def test_a_word_on_the_middle_of_two_firered_windows_counts_once(drift):
    # The word 那 is spoken right on 37.0 s; the second window hears everything a little earlier or later.
    tokens = firered(words(35.92, SENTENCE), words(35.92 - 36 + drift, SENTENCE)[1:])
    assert "".join(token["text"] for token in tokens) == SENTENCE
    assert [token["start"] for token in tokens] == sorted(token["start"] for token in tokens)


def test_a_word_said_twice_on_the_middle_of_two_firered_windows_counts_twice():
    line = "快快快跑跑"
    tokens = firered(words(36.5, line), words(.5 + .09, line))
    assert "".join(token["text"] for token in tokens) == line


def test_firered_windows_that_heard_different_words_keep_their_halves():
    tokens = firered(words(36.2, "甲乙丙丁戊己庚辛"), words(.2, "子丑寅卯辰巳午未"))
    assert "".join(token["text"] for token in tokens) == "甲乙丙丁巳午未" or "".join(token["text"] for token in tokens) == "甲乙丙丁辰巳午未"


def test_a_firered_window_whose_neighbour_is_not_there_yet_keeps_its_half():
    from twobyteasr.recognition.asr_schema import flatten_segment_tokens, normalize_firered_worker_result
    jobs = [dict(segment_id=number, offset=36. * number, duration=38.) for number in range(3)]
    results = [dict(segment_id=0, text=SENTENCE, timestamp=words(35.92, SENTENCE)),
               dict(segment_id=1, text=SENTENCE, timestamp=words(-.02, SENTENCE)[1:]),
               dict(segment_id=2, text="結尾", timestamp=words(20., "結尾"))]
    full = flatten_segment_tokens(normalize_firered_worker_result(dict(results=results), jobs))
    early = flatten_segment_tokens(normalize_firered_worker_result(dict(results=results[:2]), jobs))
    assert early == full[:len(early)] and len(full) == len(early) + 2


def test_both_firered_paths_keep_the_same_words():
    asr_schema = pytest.importorskip("twobyteasr.recognition.asr_schema")
    recording = lab.load("dev")["dev-zh-raid"]
    payload, jobs = lab.firered_payload(recording, 3)
    tokens = lab.join_firered(payload, jobs)
    last = len(jobs) - 1
    windows = [(dict(job, owned_start=0. if not number else job["offset"] + 1.,
                     owned_end=float("inf") if number == last else job["offset"] + 37.), dict(row))
               for number, (job, row) in enumerate(zip(jobs, payload["results"]))]
    in_process = asr_schema.owned_window_tokens(windows)
    assert [(row["text"], round(row["start"], 3)) for row in in_process] == [(row["text"], round(row["start"], 3)) for row in tokens]


# ---- a line inside a longer line: copy or said again? ---------------------------------------------

def without_copies(rows):
    import moss_firered_pipeline as pipeline
    with contextlib.redirect_stdout(io.StringIO()):
        kept = pipeline._drop_redundant_cover_segments(
            [dict(start=start, end=end, text=text, speaker="S01") for start, end, text in rows], core)
    return [(row["start"], row["end"], row["text"]) for row in kept]


@pytest.mark.parametrize("rows", [
    [(100., 104., "我真的會被你氣死我真的會被你氣死"), (103.7, 105.7, "我真的會被你氣死")],
    [(10., 12., "這關我打了三個小時"), (11.7, 13.7, "這關我打了三個小時")],
    [(10., 16., "等一下先不要開大招這關我打了三個小時"), (15.7, 17.7, "這關我打了三個小時")],
    [(10., 13., "前面的弓箭手應該會換成冰屬性"), (12.7, 15.7, "前面的弓箭手應該會衝過來打我")],
])
def test_a_line_said_again_is_not_taken_for_a_copy(rows):
    # The two rows share .3 s: nobody says the repeated words in that time, so they were said again.
    assert without_copies(rows) == rows


@pytest.mark.parametrize("rows, left_over", [
    ([(10., 16., "等一下先不要開大招這關我打了三個小時"), (13., 16.1, "這關我打了三個小時")], "等一下先不要開大招"),
    ([(10., 14., "let me finish this fight and then we can read the letters"), (12.6, 14.1, "then we can read the letters")],
     "let me finish this fight and"),
])
def test_a_copy_inside_a_longer_line_is_still_taken_out(rows, left_over):
    kept = without_copies(rows)
    assert len(kept) == 2 and kept[0][2].strip() == left_over and kept[1] == rows[1]


# ---- the times of the lines cut from a row ---------------------------------------------------------

def measured(units, start=0.):
    """(text, seconds) one after another; None as text is silence, a text in a tuple has no time."""
    tokens, spoken, at = [], [], start
    for text, seconds in units:
        if isinstance(text, tuple):
            spoken.append((text[0], at))
        elif text is not None:
            tokens.append(dict(text=text, start=round(at, 3), end=round(at + seconds, 3), timing_basis="firered_ctc_measured"))
            spoken.append((text, at))
        at += seconds
    return tokens, spoken, at


@pytest.mark.parametrize("line, untimed", [("往左" * 9, 1), ("往左" * 6, 3), ("もう一回" * 6, 8)])
def test_a_repeated_phrase_with_one_untimed_word_does_not_move_by_a_repetition(line, untimed):
    from twobyteasr.recognition.transcript_data import SpeechSegment
    from twobyteasr.subtitle_rules.segmentation_alignment import segment_content_timeline
    language = "ja" if "も" in line else "zh"
    tokens, spoken, end = measured([((char,) if number == untimed else char, .2) for number, char in enumerate(line)], 10.)
    with lab.task(language):
        units = segment_content_timeline(SpeechSegment(1, 10., end, line, .9, [], speaker="S01"), tokens)
    assert "".join(unit.text for unit in units) == line
    assert max(abs(unit.start - at) for unit, (_, at) in zip(units, spoken)) < .05


def test_a_repeated_english_phrase_with_two_untimed_words_does_not_move_by_a_repetition():
    from twobyteasr.subtitle_rules.english_segmentation import _word_times
    line = "push the second gate " * 3
    tokens, spoken, end = measured([((word,) if number in (4, 5) else word, .3) for number, word in enumerate(line.split())])
    times = _word_times(NS(start=0., end=end), line.split(), tokens)
    assert [number for number, time in enumerate(times) if time is None] == [4, 5]
    assert all(time is None or abs(time[0] - at) < .01 for time, (_, at) in zip(times, spoken))


def test_the_pause_a_model_is_told_about_is_not_moved_by_a_repetition():
    from twobyteasr.recognition.transcript_data import SpeechSegment
    from twobyteasr.subtitle_rules.grouping_acoustics import grouping_acoustic_evidence
    line = "往左" * 9
    units = [((char,) if number == 1 else char, .2) for number, char in enumerate(line)]
    tokens, spoken, end = measured(units[:8] + [(None, .5)] + units[8:], 10.)
    with lab.task("zh"):
        sources, pauses = grouping_acoustic_evidence([SpeechSegment(1, 10., end, line, .9, [], speaker="S01")], tokens)
    times = [at for text, at in spoken if text is not None]
    assert [offset for offset, pause in pauses.items() if pause["gap_ms"] >= 300] == [8]
    assert all(abs(word["start_ms"] / 1000 - times[word["start"]]) < .01 for word in sources[0][1])


def test_a_batch_without_a_model_answer_is_cut_at_the_times_of_its_words():
    # Mixed languages: English takes far longer per letter than Chinese per character. Cut by the
    # number of characters, the Chinese half began 1.2 s after it was said.
    from twobyteasr.recognition.transcript_data import SpeechSegment
    from twobyteasr.subtitle_rules.grouping import conservative_ai_fallback
    units = [(word, .24) for word in "I need like 3 more gems for the upgrade".split()]
    units += [(None, .1), *((char, .24) for char in "左路的敌人差一点就挡住这一击")]
    tokens, spoken, end = measured(units, 100.)
    text = "I need like 3 more gems for the upgrade左路的敌人差一点就挡住这一击"
    with lab.task("zh"):
        cues = conservative_ai_fallback([SpeechSegment(1, 100., end, text, .9, [], speaker="S01")], tokens, [])
    assert "".join(cue.text for cue in cues).replace(" ", "") == text.replace(" ", "")
    at = next(time for word, time in spoken if word == "左")
    assert min(abs(cue.start - at) for cue in cues) < .15
    assert all(cue.grouping_origin == "source_retained_after_local_rejection" for cue in cues), "the batch still waits for a retry"


def test_two_people_saying_almost_the_same_do_not_lend_each_other_their_times():
    # Timed words carry no speaker. The first person's 我的坐骑千万不要 is the longer run, and the
    # second person's line took it: 不要挡住这一击 began 1.1 s before it was said.
    from twobyteasr.recognition.transcript_data import SpeechSegment
    from twobyteasr.subtitle_rules.segmentation_alignment import segment_content_timeline
    first, second = "我的坐骑千万不要打开第二道铁门", "我的坐骑千万不要挡住这一击"
    one, _, _ = measured([(char, .19) for char in first], 201.41)
    two, spoken, end = measured([(char, .19) for char in second], 202.32)
    for index in (5, 6, 7):                                 # the second person's 万不要 has no time of its own
        two[index] = None
    tokens = sorted(filter(None, one + two), key=lambda token: token["start"])
    with lab.task("zh"):
        units = segment_content_timeline(SpeechSegment(1, 202.32, end, second, .9, [], speaker="S02"), tokens)
    assert "".join(unit.text for unit in units) == second
    assert max(abs(unit.start - at) for unit, (_, at) in zip(units, spoken)) < .4


def test_letters_of_another_persons_words_do_not_move_an_english_line():
    """Two people talk at once; t, h and e of "thousand" and "seventy" were taken for an untimed "they"."""
    from twobyteasr.recognition.transcript_data import SpeechSegment
    from twobyteasr.subtitle_rules.segmentation_alignment import segment_content_timeline
    heard = [("tonight", 98.02, 98.38), ("want", 98.76, 99.07), ("seven", 99.09, 99.38), ("thousand", 99.38, 99.67),
             ("seventy", 99.67, 99.96), ("swim", 99.77, 100.09), ("five", 99.96, 100.25), ("north", 100.1, 100.38),
             ("for", 100.25, 100.55), ("until", 100.39, 100.79), ("one", 100.54, 100.89), ("you", 100.76, 101.06),
             ("umbrella", 100.86, 101.43), ("can", 101.05, 101.36), ("see", 101.39, 101.61)]
    tokens = [dict(text=text, start=start, end=end, confidence=.8) for text, start, end in heard]
    segment = SpeechSegment(1, 98., 101.4, "tonight they want $7075 for one umbrella", .8, [], speaker="S01")
    line = segment_content_timeline(segment, tokens)
    text = "".join(unit.text for unit in line)
    assert round(line[text.index("want")].start, 2) == 98.76
    assert round(line[text.index("umbrella")].start, 2) == 100.86


# ---- batches and shards: sizes, order, failures ----------------------------------------------------

@pytest.fixture(scope="module")
def primary():
    """Some minutes of the mixed recording after the join, as the grouping step receives them."""
    rows, tokens, speech, _, _ = lab.primary(lab.load("dev")["dev-mix-party"], limit=360.)
    return rows, tokens, speech


def grouped(rows, tokens, speech, **batch):
    return lab.grouped(rows, tokens, speech, "zh", **batch)


@pytest.mark.parametrize("batch", [
    dict(characters=1000, lines=40, workers=1), dict(characters=200, lines=8, workers=4), dict(characters=60, lines=3, workers=4),
    dict(characters=400, lines=20, workers=6, fails=True, seed=2), dict(characters=150, lines=6, workers=6, fails=True, seed=3),
    dict(characters=1000, lines=40, workers=1, use_ai=False)])
def test_every_source_character_is_used_once_whatever_the_batches_do(primary, batch):
    rows, tokens, speech = primary
    before = json.dumps(core.serialize_segments(rows), ensure_ascii=False)
    cues = grouped(rows, tokens, speech, **batch)
    used = {}
    for cue in cues:
        for part in cue.source_spans:
            for place in range(part["char_start"], part["char_end"]):
                assert used.setdefault((part["source_id"], place), cue.cue_id) == cue.cue_id, "a source character is in two captions"
    ids = {row.segment_id: row for row in rows}
    if not any(row.text != row.text.strip() for row in rows):
        assert len(used) == sum(len(row.text) for row in rows), "a source character is in no caption"
    for speaker in {row.speaker for row in rows}:
        assert ("".join(core.content_exact(cue.text) for cue in cues if cue.speaker == speaker)
                == "".join(core.content_exact(row.text) for row in rows if row.speaker == speaker))
    for cue in cues:
        first, last = ids[cue.source_spans[0]["source_id"]], ids[cue.source_spans[-1]["source_id"]]
        assert first.start - .5 <= cue.start < cue.end <= last.end + .5
    assert json.dumps(core.serialize_segments(rows), ensure_ascii=False) == before, "the source rows were changed"


def test_the_order_of_the_answers_does_not_change_the_captions(primary):
    first = grouped(*primary, characters=200, lines=8, workers=1)
    second = grouped(*primary, characters=200, lines=8, workers=6)
    reverse = grouped(primary[0][::-1], *primary[1:], characters=200, lines=8, workers=6)
    look = lambda cues: [(cue.start, cue.end, cue.text, cue.speaker) for cue in cues]
    assert look(first) == look(second) == look(reverse)


@pytest.mark.parametrize("seed", range(6))
def test_shards_take_every_row_once_in_any_order_of_arrival(tmp_path, seed):
    from tests.test_ready_shard_pipeline import Legacy, create
    from twobyteasr.recognition.firered_api_review import sparse_result
    from twobyteasr.recognition.run_context import RuntimeContext, activate_runtime_context
    from twobyteasr.recognition.streaming_recognition import STRIDE, ShardResult, _digest, recording_slices
    rng = random.Random(seed)
    recording = lab.load("dev")["dev-zh-marathon"]
    rows = [dict(start=row["start"], end=row["end"], text=row["text"], speaker=row["speaker"])
            for row in lab.heard(recording, 0., recording["seconds"], seed, False)]
    rows.sort(key=lambda row: (row["start"], row["end"]))

    def process(self, index, version, primary_rows, local):
        base = (index + 1) * STRIDE
        if index in broken:
            broken.discard(index)
            raise RuntimeError("offline: this shard failed")
        return ShardResult(index, version, primary_rows, [NS(segment_id=base + n, start=row["start"], end=row["end"])
                           for n, row in enumerate(primary_rows, 1)], [NS(cue_id=base + n, **row) for n, row in enumerate(primary_rows, 1)], {}, [])

    size, parts = rng.choice([120, 300, 480]), {}
    for row in rows:
        parts.setdefault(int(row["start"] // size), []).append(row)
    total = max(parts) + 1
    order = rng.sample(range(total), total)
    order += [rng.randrange(total) for _ in range(4)]                       # a part that is sent again
    broken = {1} if seed % 2 else set()
    with activate_runtime_context(RuntimeContext(requested_language="zh")) as context:
        def start():
            graph = create(tmp_path, context, Legacy(), process)
            graph.recording_mode, graph.seconds = True, recording["seconds"]
            graph.finish_timeline(sparse_result({"results": []}, []))
            return graph
        graph = start()
        try:
            for count, index in enumerate(order):
                part = copy.deepcopy(parts.get(index, []))
                if part and count < total and rng.random() < .3:
                    part[-1]["text"] += "（舊）"                             # an answer that a retry replaces
                graph.native_recording_ready(dict(request_index=index, request_total=total, rows=part))
            graph.submit_recording(rows)
            if graph.recording_identity != _digest(recording_slices(rows)):
                graph.reconcile_recording(rows)
            try:
                cues, _ = graph.collect()
            except RuntimeError:
                graph.close()
                graph = start()                                             # the task is started again
                graph.submit_recording(rows)
                cues, _ = graph.collect()
        finally:
            graph.close()
    look = lambda items: sorted((item["start"], item["end"], item["speaker"], item["text"]) for item in items)
    assert look([vars(cue) for cue in cues]) == look(rows)


# ---- the whole corpus --------------------------------------------------------------------------------

@pytest.mark.parametrize("part", ["dev", "held_out"])
def test_the_corpus_is_the_one_the_limits_below_were_measured_on(part):
    """Fails when the texts or the application's table of simplified characters change; then measure again."""
    assert hashlib.sha256(long_seam_corpus.corpus_bytes(long_seam_corpus.corpus(part))).hexdigest() == long_seam_corpus.SHA256[part]


@pytest.mark.parametrize("part", ["dev", "held_out"])
@pytest.mark.parametrize("name", range(6))
def test_long_recordings_lose_and_repeat_nothing_without_saying_so(part, name):
    recording = list(lab.load(part).values())[name]
    for window, cut in ((180, "speech"), (420, "speech"), (180, "quiet")):
        payload = lab.moss_payload(recording, lab.window_bounds(recording, window, cut), 1)
        raw = json.dumps(payload, ensure_ascii=False)
        rows, reviews, _ = lab.join_moss(payload, recording["seconds"])
        score = lab.score(recording, rows, lab.audible(payload), reviews)
        assert score["silent_missing"] <= 1 and score["silent_repeated"] == 0, (window, cut, score["missing_at"], score["repeated_at"])
        assert lab.percentile([abs(edge[1]) for edge in score["edges"]], .99) <= .35
        assert json.dumps(payload, ensure_ascii=False) == raw


@pytest.mark.parametrize("part", ["dev", "held_out"])
def test_long_recordings_use_every_timed_word_of_exactly_one_window(part):
    said = lost = twice = 0
    for recording in lab.load(part).values():
        payload, jobs = lab.firered_payload(recording, 1)
        tokens = lab.join_firered(payload, jobs)
        sources = {}
        for job, row in zip(jobs, payload["results"]):
            for text, start, end in row["timestamp"]:
                key = text, round(job["offset"] + start, 3), round(job["offset"] + end, 3)
                sources[key] = sources.get(key, 0) + 1
        for token in tokens:
            key = token["text"], round(token["start"], 3), round(token["end"], 3)
            sources[key] = sources.get(key, 0) - 1
            assert sources[key] >= 0, "a word has no source, or its source was used twice"
        score = lab.score_words(recording, payload, tokens)
        said, lost, twice = said + score["said"], lost + score["missing"], twice + score["repeated"]
    assert lost <= said * .0008 and twice <= said * .0002
