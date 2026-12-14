"""A provider may return several minutes of one speaker as a single "sentence".

2026-12-12, MAI 2.5 on a 35-minute recording: one turn lasted 11 min 21 s and
another 4 min 50 s.  The second became one subtitle, and comparing such a line
with the independent transcript kept the CPU busy for minutes.
"""
import difflib
import time

import pytest
import subtitle_core as core
import moss_firered_pipeline as pipeline

from twobyteasr.recognition.asr import _api_transcription_rows
from twobyteasr.recognition.provider_turns import PIECE_CHARACTERS, PIECE_SECONDS
from twobyteasr.recognition.run_context import RuntimeContext, activate_runtime_context
from twobyteasr.subtitle_rules.language_rules import language_scope
from twobyteasr.subtitle_rules.text_rules import content_exact

SENTENCES = ["這個小螳螂進化以後會是旁邊這一隻嗎？", "我覺得他們兩個應該不是同一個精靈吧。",
             "然後我們再看一下後面的那張封面，", "這個翅膀看起來有一點像蜻蜓啊！", "對。"]


@pytest.fixture(autouse=True)
def _task():
    with language_scope("zh"), activate_runtime_context(RuntimeContext(task_language="zh"), legacy=core):
        yield


def turn(sentences, start=0., speaker="1", step=.2, pause=.4):
    """One provider segment whose characters all carry measured times."""
    words, clock, text = [], start, "".join(sentences)
    for sentence in sentences:
        for char in sentence:
            if char.isalnum():
                words.append(dict(word=char, start=round(clock, 3), end=round(clock + step, 3), speaker=speaker))
                clock += step
        clock += pause
    return dict(start=start, end=words[-1]["end"], text=text, speaker=speaker), words


def rows_of(*turns, end=3000.):
    segments = [segment for segment, _ in turns]
    words = sorted((word for _, values in turns for word in values), key=lambda w: w["start"])
    return _api_transcription_rows(dict(text="", segments=segments, words=words), dict(start=100., end=100. + end))


def exact(rows):
    return "".join(content_exact(row["text"]) for row in rows)


def test_minutes_of_one_speaker_become_sentence_sized_rows_with_their_own_word_times():
    segment, words = turn(SENTENCES * 40)
    rows = rows_of((segment, words))
    assert segment["end"] > 500
    assert len(rows) > 40
    assert all(row["end"] - row["start"] <= PIECE_SECONDS + .01 for row in rows)
    assert all(len(content_exact(row["text"])) <= PIECE_CHARACTERS for row in rows)
    assert exact(rows) == content_exact(segment["text"])
    # Every row ends where a sentence ends, never inside one.
    assert all(row["text"][-1] in "？！吧，。封面啊对對" for row in rows)
    # The provider's measured times are kept as they are.
    kept = [(round(t["start"] - 100, 3), round(t["end"] - 100, 3), t["text"]) for row in rows for t in row["tokens"]]
    assert kept == [(w["start"], w["end"], w["word"]) for w in words]
    assert rows[0]["start"] == 100 + segment["start"] and rows[-1]["end"] == pytest.approx(100 + segment["end"])
    assert {row["speaker"] for row in rows} == {rows[0]["speaker"]}
    edges = [(r["provider_source"]["content_start"], r["provider_source"]["content_end"]) for r in rows]
    assert edges[0][0] == 0 and all(a[1] == b[0] for a, b in zip(edges, edges[1:]))
    assert all(len(r["provider_source"]["valid_word_times"]) == len(r["tokens"]) for r in rows)


def test_an_ordinary_sentence_keeps_its_single_row():
    segment, words = turn(SENTENCES[:3])
    row, = rows_of((segment, words))
    assert exact([row]) == content_exact(segment["text"])


def test_without_punctuation_the_cut_goes_to_the_longest_pause():
    sentences = ["這是一段完全沒有標點的話而且說得很快"] * 30
    rows = rows_of(turn(sentences, pause=.9))
    assert len(rows) > 5
    assert all(len(content_exact(row["text"])) % len(sentences[0]) == 0 for row in rows)


def test_one_word_the_provider_spelled_differently_does_not_keep_the_whole_turn_together():
    segment, words = turn(SENTENCES * 40)
    words[500]["word"] = "囧"
    rows = rows_of((segment, words))
    assert exact(rows) == content_exact(segment["text"])     # the sentence text is authoritative
    assert max(row["end"] - row["start"] for row in rows) <= PIECE_SECONDS + .01
    untimed = [row for row in rows if not row.get("tokens")]
    assert len(untimed) == 1                                 # only the differing piece loses word times


def test_a_turn_without_word_times_is_not_given_invented_ones():
    segment, _ = turn(SENTENCES * 40)
    row, = rows_of((segment, []))
    assert not row.get("tokens") and exact([row]) == content_exact(segment["text"])


def test_english_words_are_never_cut_and_keep_their_spaces():
    text = " ".join(["We walked to the harbour before the sun came up."] * 40)
    words = [dict(word=w, start=i * .4, end=i * .4 + .35, speaker="1") for i, w in enumerate(text.split())]
    with language_scope("en"):
        rows = rows_of((dict(start=0., end=words[-1]["end"], text=text, speaker="1"), words))
    assert len(rows) > 5
    assert " ".join(row["text"] for row in rows) == text
    assert all(row["text"].endswith(".") for row in rows)


def test_another_speakers_reply_inside_the_turn_falls_between_its_rows():
    long_segment, long_words = turn(SENTENCES * 30)
    gap = next(w for w in long_words if w["start"] > 100)
    reply = dict(start=gap["start"], end=gap["start"] + .3, text="好啊", speaker="2")
    reply_words = [dict(word="好", start=gap["start"], end=gap["start"] + .15, speaker="2"),
                   dict(word="啊", start=gap["start"] + .15, end=gap["start"] + .3, speaker="2")]
    rows = sorted(rows_of((long_segment, long_words), (reply, reply_words)), key=lambda r: r["start"])
    speakers = [row["speaker"] for row in rows]
    place = next(i for i, row in enumerate(rows) if row["text"] == "好啊")
    assert 0 < place < len(rows) - 1 and speakers.count(speakers[place]) == 1


def test_comparing_a_long_line_with_the_second_transcript_stays_cheap(monkeypatch):
    """The window search compared the whole text at every offset: about length³."""
    calls = []
    matcher = difflib.SequenceMatcher

    def counted(*args, **kwargs):
        calls.append(1)
        return matcher(*args, **kwargs)

    monkeypatch.setattr(core, "SequenceMatcher", counted)
    primary = "".join(f"第{n}次看見這隻精靈的時候牠在山上" for n in range(60))
    other = "前面還有別人說的話" + primary.replace("精靈", "精零") + "後面也有別人說的話"
    started = time.perf_counter()
    window, similarity = core.best_alternate_window(primary, other)
    assert len(calls) <= 4 and time.perf_counter() - started < 10
    assert similarity > .9
    assert window == core.content_only(primary).replace("精靈", "精零")


def test_a_short_line_still_uses_the_exact_window_search():
    assert core.best_alternate_window("今天天气很好", "他说今天天汽很好吗") == ("今天天汽很好", pytest.approx(1, abs=.2))


def test_local_fallback_never_leaves_minutes_in_one_subtitle():
    """41 lines of which one is slightly too long are better than one of 619 characters."""
    from twobyteasr.subtitle_rules.grouping import _retain_grouping_range
    clause, long_name = "然后我们再看一下后面的这个精灵", "我觉得他们应该就是那个霹雳旋风鼠的一阶"
    text = " ".join([clause] * 20 + [long_name] + [clause] * 20)
    row = core.SpeechSegment(1, 0., 190., text, .9, [], speaker="S00")
    cues = _retain_grouping_range([row], "来源字幕超出模型请求预算，保留原文与时间。", 1)
    assert len(cues) > 40
    assert max(cue.end - cue.start for cue in cues) < 8
    assert "".join(content_exact(cue.text) for cue in cues) == content_exact(text)


def test_punctuation_sent_as_its_own_token_still_marks_the_sentence_end():
    segment, words = turn(SENTENCES * 40)
    marked = []
    for word, char in zip(words, (c for c in segment["text"] if c.isalnum())):
        assert word["word"] == char
    position = iter(words)
    for char in segment["text"]:
        marked.append(next(position) if char.isalnum() else
                      dict(word=char, start=marked[-1]["end"], end=marked[-1]["end"] + .01, speaker="1"))
    rows = rows_of((segment, marked))
    assert len(rows) > 40 and exact(rows) == content_exact(segment["text"])
    assert all(row["text"][-1] in "？！吧，。封面啊对對" for row in rows)


def test_building_the_main_transcript_from_a_long_turn_is_fast():
    rows = rows_of(turn(SENTENCES * 40))
    tokens = [dict(start=t["start"], end=t["end"], text=t["text"], confidence=.8) for row in rows for t in row["tokens"]]
    extra = [dict(token, text="哦") for token in tokens[::12]]
    started = time.perf_counter()
    segments = pipeline.build_alternate_primary_segments(rows, sorted(tokens + extra, key=lambda t: t["start"]), core, "api")
    assert time.perf_counter() - started < 20
    assert len(segments) == len(rows)
    assert all(s.final_timing_owner == "API word timestamps" for s in segments)
