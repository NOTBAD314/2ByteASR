"""A long recording is heard in windows that overlap. A word or sentence whose time only one window got wrong is
in the other one, too: it comes out once, and it is not reported as missing. One that nobody else has is reported.

Invented sentences and times only: no model, audio, account or network.
"""
import contextlib
import io
import random
from collections import Counter
from unittest.mock import patch

import pytest

import subtitle_core as core
from tests import long_seam_lab as lab

NAN = float("nan")
NO_TIMES = {"none": (None, None), "nan": (NAN, NAN), "zero": (0., 0.), "backwards": (3.4, 3.1)}


# --- FireRed: words, 2 seconds of overlap ---------------------------------------------------------

WORDS = "先把左邊的門關上再去拿鑰匙"
STEP = 2.6 / len(WORDS)
SAID = [(word, 35.7 + STEP * number, 35.7 + STEP * (number + 1)) for number, word in enumerate(WORDS)]


def firered(left_without=(), right_without=(), broken=(None, None)):
    """``WORDS`` lie across the 2 s two windows share; ``left_without``: which of them have no time in the left one."""
    from twobyteasr.recognition.asr_schema import normalize_firered_worker_result, owned_window_tokens
    jobs = [dict(offset=0., duration=38., owned_start=0., owned_end=37.), dict(offset=36., duration=38., owned_start=37., owned_end=74.)]
    windows = []
    for job, without in zip(jobs, (left_without, right_without)):
        begin = job["offset"]
        rows = [[word, *(broken if number in without else (start - begin, end - begin))]
                for number, (word, start, end) in enumerate(SAID) if begin <= (start + end) / 2 <= begin + 38]
        rows = rows + [["走", 9., 9.3]] if begin else [["好", 30., 30.3]] + rows
        windows.append(dict(text="".join(row[0] for row in rows), timestamp=rows))
    result = normalize_firered_worker_result(dict(results=windows), jobs)
    tokens = [token for row in result["segments"] for token in row["tokens"]]
    alike = owned_window_tokens(list(zip(jobs, windows)))
    assert [(token["text"], token["start"], token["end"]) for token in alike] == [
        (token["text"], token["start"], token["end"]) for token in tokens], "both FireRed routes answer the same"
    return tokens, result


@pytest.mark.parametrize("broken", NO_TIMES.values(), ids=NO_TIMES)
@pytest.mark.parametrize("side", ["left", "right", "both"])
def test_a_word_without_a_time_beside_the_join_comes_out_once(side, broken):
    for number in range(2, len(WORDS)):                       # the words both windows wrote
        tokens, result = firered((number,) if side != "right" else (), (number,) if side != "left" else (), broken)
        assert "".join(token["text"] for token in tokens) == f"好{WORDS}走", (side, number, tokens)
        assert "".join(row["text"] for row in result["segments"]) == f"好{WORDS}走", (side, number)
        times = [(token["start"], token["end"]) for token in tokens]
        assert all(start < end for start, end in times) and times == sorted(times)
        # Every word that has a time keeps it.
        exact = {word: (start, end) for word, start, end in SAID}
        for token in tokens:
            if token["text"] in exact and side != "both":
                assert token["start"] == pytest.approx(exact[token["text"]][0], abs=2 * STEP)


@pytest.mark.parametrize("broken", NO_TIMES.values(), ids=NO_TIMES)
def test_several_words_without_a_time_beside_the_join_come_out_once(broken):
    for low in range(2, len(WORDS) - 2):
        for high in range(low + 2, min(len(WORDS), low + 6)):
            for sides in ((range(low, high), ()), ((), range(low, high)), (range(low, high), range(high, len(WORDS)))):
                tokens, _result = firered(*sides, broken)
                assert "".join(token["text"] for token in tokens) == f"好{WORDS}走", (low, high, sides)


@pytest.mark.parametrize("name", ["dev-zh-raid", "dev-ja-horror", "dev-mix-party"])
def test_a_long_recording_with_words_without_a_time_neither_loses_nor_doubles_them(name):
    recording = lab.load("dev")[name]
    payload, jobs = lab.firered_payload(recording, 1, incomplete=0)
    units = lab.spoken(recording)
    alike = {lab._fold(unit.other): lab._fold(unit.core) for unit in units if unit.other}

    def letters(texts):
        return Counter("".join(alike.get(word, word) for text in texts for word in map(lab._fold, lab.UNIT.findall(text))))
    said = letters(units[index].core for index in {index for row in payload["results"] for index in row["said"]})
    untouched = letters(token["text"] for token in lab.join_firered(payload, jobs))
    chance, broken = random.Random(name), 0
    for row, job in zip(payload["results"], jobs):
        for stamp in row["timestamp"]:
            if (stamp[1] < 2.6 or stamp[2] > job["duration"] - 2.6) and chance.random() < .1:
                stamp[1:], broken = [NAN, NAN], broken + 1
    now = letters(token["text"] for token in lab.join_firered(payload, jobs))
    faults = sum((said - now).values()) + sum((now - said).values())
    before = sum((said - untouched).values()) + sum((untouched - said).values())
    assert broken > 30 and faults <= before + 3, (broken, before, said - now, now - said)


# --- MOSS: lines, 20 seconds of overlap -----------------------------------------------------------

OFFSET, LENGTH = 160., 180.
LEFT = [(120., 126., "前面這一段只有第一個分段聽到", "S01")]
RIGHT = [(230., 236., "後面這一段只有第二個分段聽到", "S01")]


def moss(left, right, *, prints=None):
    """Two windows, 0-180 s and 160-340 s, of rows (start, end, text, speaker[, where the model put it]), joined by the
    application; and what of them is held. A row with a fifth value is broken: that is the time the model wrote."""
    import moss_firered_pipeline as pipeline
    from twobyteasr.recognition import held_sentences as held
    chunks = []
    for number, (begin, rows) in enumerate(((0., LEFT + left), (OFFSET, right + RIGHT))):
        rows = sorted(rows, key=lambda row: row[0])
        chunks.append(dict(
            chunk_id=number + 1, offset=begin, duration=LENGTH,
            raw_text=" ".join("[{}][{}]{}[{}]".format(*(lambda low, high: (low, row[3], row[2], high))(
                *(row[4] if len(row) > 4 else (round(row[0] - begin, 2), round(row[1] - begin, 2))))) for row in rows),
            segments=[dict(start=round(row[0] - begin, 2), end=round(row[1] - begin, 2), text=row[2], speaker=row[3])
                      for row in rows if len(row) == 4]))
    payload = dict(result_type="MOSSResult", schema_version="1.0", chunks=chunks, execution=dict(window_mode="context_windows", complete=True))
    with patch.object(pipeline, "_compute_chunk_speaker_embeddings", lambda *a, **k: prints or {}), \
            core.capture_review_items(), contextlib.redirect_stdout(io.StringIO()):
        value = pipeline._normalize_moss_windows(payload, None, core, OFFSET + LENGTH)
    return held.from_native_windows(value["chunks"], value), value["segments"]


OUTSIDE, BACKWARDS = (400., 402.), (12., 11.)


@pytest.mark.parametrize("wrote", [OUTSIDE, BACKWARDS], ids=["outside", "backwards"])
@pytest.mark.parametrize("broken_side", ["left", "right"])
@pytest.mark.parametrize("one, other", [
    ("先不要開大招", "先不要開大招"),
    ("右邊的門開了", "右边的门开了"),                         # the same line in the other script
    ("我的盾牌還有一万二千点", "我的盾牌還有12,000點"),
    ("他的傷害怎麼那麼高", "他得傷害怎麼那麼高"),               # one sound, two characters
    ("the bridge is open", "The bridge is open!"),
], ids=["same", "script", "amount", "spelling", "english"])
def test_a_sentence_the_other_window_has_is_in_the_captions_and_not_reported(one, other, broken_side, wrote):
    good, bad = (168., 171., one, "S01"), (168., 171., other, "S01", wrote)
    held, rows = moss([good], [bad]) if broken_side == "right" else moss([bad], [good])
    assert [row["text"] for row in rows].count(one) == 1
    assert held == []


@pytest.mark.parametrize("wrote", [OUTSIDE, BACKWARDS], ids=["outside", "backwards"])
@pytest.mark.parametrize("broken_side", ["left", "right"])
def test_a_sentence_nobody_else_has_is_reported(broken_side, wrote):
    bad, good = (168., 171., "先不要開大招", "S01", wrote), (163., 165., "右邊的門開了", "S01")
    held, rows = moss([good], [good, bad]) if broken_side == "right" else moss([good, bad], [good])
    assert "先不要開大招" not in "".join(row["text"] for row in rows)
    (row,) = held
    low = OFFSET if broken_side == "right" else 0.
    assert row["text"] == "先不要開大招" and row["request"] == [low, low + LENGTH] and row["sent"] == [list(wrote)]
    assert 163 <= row["start"] <= 168 and 171 <= row["end"], "between the sentences around it"


@pytest.mark.parametrize("broken_side", ["left", "right"])
def test_a_sentence_said_twice_is_reported_when_only_one_of_them_is_there(broken_side):
    """The other window has it once; this one wrote it twice and one of the two has no place."""
    good, bad = (164., 166., "右邊的門開了", "S01"), (170., 172., "右邊的門開了", "S01", OUTSIDE)
    held, rows = moss([good], [good, bad]) if broken_side == "right" else moss([good, bad], [good])
    assert [row["text"] for row in rows] == [LEFT[0][2], "右邊的門開了", RIGHT[0][2]]
    assert [row["text"] for row in held] == ["右邊的門開了"]
    # Both are in the other window: both are in the recording.
    whole = [good, bad[:4]]
    held, rows = moss(whole, [good, bad]) if broken_side == "right" else moss([good, bad], whole)
    assert [row["text"] for row in rows].count("右邊的門開了") == 2 and held == []


def test_the_other_time_it_was_said_does_not_settle_it_in_another_script_either():
    """The caption beside it has the same words, but they are the other time it was said."""
    good, bad = (164., 166., "右邊的門開了", "S01"), (170., 172., "右边的门开了", "S01", OUTSIDE)
    (row,), _rows = moss([good], [good, bad])
    assert row["text"] == "右边的门开了" and row["repeated"]


def test_a_sentence_both_windows_got_wrong_is_reported_once():
    around = [(163., 165., "右邊的門開了", "S01"), (175., 177., "左邊的門開了", "S01")]
    bad = (168., 171., "先不要開大招", "S01", OUTSIDE)
    held, _rows = moss([*around, bad], [*around, (168., 171., "先不要开大招", "S01", BACKWARDS)])
    assert [(row["text"], row["request"]) for row in held] == [("先不要開大招", [0., LENGTH])]
    # Said twice, and twice wrong in both: two sentences.
    again = (172., 174., "先不要開大招", "S01", OUTSIDE)
    held, _rows = moss([*around, bad, again], [*around, bad, again])
    assert [row["text"] for row in held] == ["先不要開大招"] * 2
    # Two different sentences that only sound alike in part stay two.
    held, _rows = moss([*around, bad], [*around, (168., 171., "先不要開大門", "S01", OUTSIDE), again])
    assert sorted(row["text"] for row in held) == ["先不要開大招", "先不要開大門"]


def test_the_same_words_somewhere_else_do_not_hide_a_sentence():
    """Said again half a minute later, or as part of a longer sentence of this window: still not this one."""
    held, _rows = moss([(168., 170., "再給我一次機會", "S01", OUTSIDE), (173., 175., "右邊的門開了", "S01")],
                       [(173., 175., "右邊的門開了", "S01"), (200., 202., "再給我一次機會", "S01")])
    assert [row["text"] for row in held] == ["再給我一次機會"]
    held, _rows = moss([], [(200., 202., "開門", "S01", OUTSIDE), (210., 214., "他說等一下再開門好不好", "S01")])
    assert [row["text"] for row in held] == ["開門"]


def test_a_short_word_inside_another_sentence_is_not_that_word():
    held, _rows = moss([(166., 169., "你說好我就開門", "S01")], [(166., 169., "你說好我就開門", "S01"), (171., 171.4, "好", "S01", OUTSIDE)])
    assert [row["text"] for row in held] == ["好"]
    held, _rows = moss([(166., 169., "你說好我就開門", "S01"), (171., 171.4, "好", "S01")],
                       [(166., 169., "你說好我就開門", "S01"), (171., 171.4, "好", "S01", OUTSIDE)])
    assert held == []

    # Only the other window has that sentence: still another one.
    held, _rows = moss([(166., 169., "你說好我就開門", "S01")], [(171., 171.4, "好", "S01", OUTSIDE)])
    assert [row["text"] for row in held] == ["好"]
    # The end of the first window cut through a sentence the second one has whole.
    held, _rows = moss([(163., 165., "右邊的門開了", "S01"), (179.6, 180., "好", "S01", OUTSIDE)],
                       [(163., 165., "右邊的門開了", "S01"), (179.6, 181., "好我們走吧", "S01")])
    assert held == []


def test_another_number_is_another_sentence():
    held, _rows = moss([(168., 171., "距離終點只剩3公里", "S01")], [(168., 171., "距離終點只剩8公里", "S01", OUTSIDE)])
    assert [row["text"] for row in held] == ["距離終點只剩8公里"]


def test_the_speaker_of_a_reported_sentence_is_the_one_of_the_whole_recording():
    """Each window counts its people anew: S01 of the second window is S02 of the recording."""
    import numpy
    one, two = numpy.eye(2, dtype=numpy.float32)
    bad = (200., 203., "先不要開大招", "S01", OUTSIDE)
    held, rows = moss([(100., 104., "這是另一個人說的話", "S02")],
                      [(210., 214., "右邊的門開了", "S01"), bad, (220., 223., "這句是誰說的", "S07", OUTSIDE)],
                      prints={(0, "S01"): one, (0, "S02"): two, (1, "S01"): two})
    person = {row["text"]: row["speaker"] for row in rows}
    assert person["右邊的門開了"] == person["這是另一個人說的話"] != person[LEFT[0][2]]
    found = {row["text"]: row.get("speaker") for row in held}
    # Nobody knows who S07 is outside that window: no guess.
    assert found == {"先不要開大招": person["右邊的門開了"], "這句是誰說的": None}


@pytest.mark.parametrize("name", ["dev-zh-raid", "dev-mix-party"])
def test_a_long_recording_reports_what_is_missing_and_not_what_is_there(name):
    from twobyteasr.recognition import held_sentences as held
    recording = lab.load("dev")[name]
    payload = lab.moss_payload(recording, lab.window_bounds(recording, 90, "speech"), 1)
    chance, broken = random.Random(name), []
    for number, chunk in enumerate(payload["chunks"]):
        kept, wrote = [], []
        for row in chunk["segments"]:
            start, end = row["start"], row["end"]
            if (number and start < 20 or number + 1 < len(payload["chunks"]) and end > chunk["duration"] - 20) and chance.random() < .15:
                start, end = start + chunk["duration"] + 5, end + chunk["duration"] + 5
                broken.append(row)
            else:
                kept.append(row)
            wrote.append(f"[{start}][{row['speaker']}]{row['text']}[{end}]")
        chunk.update(segments=kept, raw_text=" ".join(wrote))
    rows, reviews, joined = lab.join_moss(payload, recording["seconds"])
    units = lab.spoken(recording)
    everything = lab.audible(payload) | {index for row in broken for index in row["said"]}
    missing = {round(when, 2) for when, *_ in lab.score(recording, rows, everything, reviews)["missing_at"]}
    wrong = [(held.content(row["text"]), {index for index in row["said"] if round(units[index].start, 2) in missing}) for row in broken]
    reported = Counter(held.content(row["text"]) for row in held.from_native_windows(payload["chunks"], joined))
    there, named, silent = 0, set(), []
    for text, words in wrong:
        if not words:
            there += 1
        elif reported[text] > 0:
            reported[text] -= 1
            named |= words
        else:
            silent.append((text, words))
    assert there > 5 and len(named) > 20
    # What both windows got wrong is named by one of them; the same phrase over and over, side by side, may count once too few.
    assert sum(not words <= named for _text, words in silent) <= 1, silent
    assert sum(reported.values()) <= 2, +reported


# --- and in a project ------------------------------------------------------------------------------

def test_a_caption_in_another_spelling_settles_a_reported_sentence():
    """The captions of a project are cleaned after recognition: 萬 may be 万 there, and 一万二千 12,000."""
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject
    from twobyteasr.recognition import held_sentences as held
    from twobyteasr.recognition.run_context import RuntimeContext, activate_runtime_context
    ledger = held.Ledger(provider="moss")
    for text in ("我的盾牌還有一万二千點", "開門", "右邊的門開了"):
        ledger.hold(text, held.OUTSIDE, 10., 20., request=(0., 60.), sent=[[400., 402.]])
    project = SubtitleProject(media=StudioMedia(path="/x.mp4", duration_ms=60000, width=160, height=90))
    project.speakers = [StudioSpeaker("S01", name="S01")]
    project.cues = [StudioCue("c1", 12000, 15000, "我的盾牌还有12,000点", "S01", original_text="我的盾牌还有12,000点"),
                    StudioCue("c2", 16000, 18000, "左边的门开了", "S01", original_text="左边的门开了"),
                    StudioCue("c3", 18500, 19000, "开门", "S01", original_text="开门")]
    context = RuntimeContext(recognition_snapshot=None)
    with activate_runtime_context(context):
        held.note(ledger.rows())
    project.generation_metadata.update(held.project_state(context, 60))
    assert {row["text"]: row["status"] for row in held.view(project)} == {
        "我的盾牌還有一万二千點": held.CAPTIONED, "開門": held.CAPTIONED, "右邊的門開了": held.OPEN}
