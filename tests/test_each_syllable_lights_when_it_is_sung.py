"""逐字高亮、停頓空格和字幕格線：每個字亮起的時刻要和唱的時刻一致，壞掉的時間資料不能硬用。"""
import json
import random
from fractions import Fraction
from types import SimpleNamespace

import pytest
import subtitle_core as core
from twobyteasr.projects.studio_project import StudioCue
from twobyteasr.providers.asr_provider_snapshot import TimeoutPolicy
from twobyteasr.recognition.run_context import RuntimeContext, activate_runtime_context
from twobyteasr.recognition.transcript_data import SpeechSegment
from twobyteasr.subtitle_rules import karaoke_timing as kt
from twobyteasr.subtitle_rules import pause_marks as pm
from twobyteasr.subtitle_rules.language_rules import language_scope
from twobyteasr.timeline import caption_frame_time as frames


def word(a, b, start, end):
    return kt.WordTime(a, b, start, end)


def test_every_character_starts_exactly_when_its_word_was_heard():
    text = "春天花會開"
    heard = [word(0, 1, 120, 300), word(1, 2, 410, 600), word(2, 3, 600, 910), word(3, 4, 1000, 1180), word(4, 5, 1500, 1900)]
    assert kt.measure(text, kt.split_units(text), 2000, heard) == ([120, 410, 600, 1000, 1500, 1900], "words")
    assert kt.measure(text, kt.split_units(text), 2000, heard[::-1])[0] == [120, 410, 600, 1000, 1500, 1900]       # 順序打亂也一樣


def test_a_word_without_length_or_without_letters_is_not_used():
    text = "春天花會開"
    spans = kt.split_units(text)
    good = [word(0, 2, 200, 1000), word(2, 5, 1000, 1900)]
    expected = kt.measure(text, spans, 2000, good)
    for broken in (word(2, 2, 40, 90), word(3, 3, 1700, 1900), word(0, 2, 700, 700), word(0, 5, 900, 300)):
        assert kt.measure(text, spans, 2000, [broken, *good]) == expected
        assert kt.measure(text, spans, 2000, [broken])[1] == "even"


def test_without_any_heard_word_the_line_is_shared_by_letters_and_says_so():
    assert kt.measure("春天 love 開", kt.split_units("春天 love 開"), 700) == ([0, 100, 200, 600, 700], "even")
    assert kt.measure("", [], 700) == ([0], "even")
    assert kt.measure("春天", kt.split_units("春天"), 700, [word(5, 9, 100, 300)]) == ([0, 350, 700], "even")       # 時間屬於別的字


@pytest.mark.parametrize("heard, expected", [
    ([(0, 1, 100, 200), (4, 5, 800, 1000)], [100, 200, 400, 600, 800, 1000]),                                # 中間三個字沒聽到：平分中間的空檔
    ([(2, 3, 600, 700)], [0, 300, 600, 700, 1050, 1400]),                                                       # 前後各自平分
    ([(1, 3, 400, 800)], [0, 400, 600, 800, 1100, 1400]),
], ids=["middle", "only-one", "pair"])
def test_characters_nobody_heard_share_the_time_between_their_neighbours(heard, expected):
    text = "春天花會開"
    assert kt.measure(text, kt.split_units(text), 1400, [word(*row) for row in heard]) == (expected, "words")


@pytest.mark.parametrize("seed", range(6))
def test_whatever_was_heard_units_never_overlap_or_leave_the_line(seed):
    pick = random.Random(seed)
    for _ in range(60):
        text = "".join(pick.choice("春天花會開,, 。love12きゃ") for _ in range(pick.randint(1, 14)))
        spans = kt.split_units(text, pick.choice(kt.SPLIT_MODES))
        assert "".join(text[a:b] for a, b in spans) == text
        length = pick.randint(len(spans) * 10, 3000)
        heard = []
        for _word in range(pick.randint(0, 6)):
            a, start = pick.randrange(len(text)), pick.randint(-200, length)
            heard.append(word(a, pick.randint(a, len(text)), start, start + pick.randint(-50, 900)))
        marks, _source = kt.measure(text, spans, length, heard)
        assert len(marks) == len(spans) + 1 and marks[0] >= 0 and marks[-1] <= length
        assert all(b - a >= kt.MIN_UNIT_MS for a, b in zip(marks, marks[1:]))
        stored = kt.make_timing(text, length, "char", spans, marks, "words")
        cue = StudioCue("k1", 1000, 1000 + length, text, "S00", transform={"karaoke": stored})
        assert kt.timing_of(cue)["marks"] == marks and kt.status(cue) == "ok"


def saved(**changes):
    row = kt.make_timing("春天花", 900, "char", [(0, 1), (1, 2), (2, 3)], [0, 300, 600, 900], "manual")
    return StudioCue("k1", 0, 900, "春天花", "S00", transform={"karaoke": {**row, **changes}})


def test_a_sound_saved_timing_is_used_as_it_is():
    assert kt.status(saved()) == "ok" and kt.timing_of(saved())["spans"] == [[0, 1], [1, 2], [2, 3]]


@pytest.mark.parametrize("changes", [
    dict(spans=[[0, 1], [2, 3], [2, 3]]), dict(spans=[[0, 2], [1, 2], [2, 3]]), dict(spans=[[1, 1], [1, 2], [2, 3]]), dict(spans=[[0, 1], [1, 2], [2, 2]]),
    dict(spans=[[0, 1], [1, 3]]), dict(marks=[0, 300, 600]), dict(marks=[0, 600, 300, 900]), dict(marks=[-5, 300, 600, 900]), dict(marks=[0, 300, 305, 900]),
    dict(spans=[], marks=[0]), dict(spans=None), dict(version=2),
], ids=["hole", "overlap", "late-start", "early-end", "too-few-units", "too-few-times", "backwards", "before-the-line", "too-short", "empty", "missing", "other-version"])
def test_a_damaged_saved_timing_is_never_drawn(changes):
    cue = saved(**changes)
    assert kt.timing_of(cue) is None and kt.status(cue) == "none" and kt.timed_cues([cue]) == []


def test_the_silence_before_the_first_word_is_written_and_nothing_is_lost():
    timing = kt.make_timing("春天花", 1200, "char", [(0, 1), (1, 2), (2, 3)], [250, 500, 900, 1200], "words")
    pieces = kt.karaoke_pieces(timing)
    assert pieces == [("", 25), ("春", 25), ("天", 40), ("花", 30)] and sum(length for _text, length in pieces) == 120
    assert kt.karaoke_pieces({**timing, "marks": [0, 500, 900, 1200]}) == [("春", 50), ("天", 40), ("花", 30)]
    assert kt.karaoke_ass_text(timing) == "{\\k25}{\\kf25}春{\\kf40}天{\\kf30}花"


def test_a_stretched_line_stretches_every_unit_in_proportion():
    timing = kt.make_timing("春天花", 900, "char", [(0, 1), (1, 2), (2, 3)], [90, 300, 600, 900], "manual")
    assert kt.rescale(timing, 1800) == {**timing, "duration_ms": 1800, "marks": [180, 600, 1200, 1800]}
    assert kt.rescale(timing, 30)["marks"] == [0, 10, 20, 30]                                      # 縮到極限時每個字仍有最短時間


# --- 停頓空格 ---------------------------------------------------------------

@pytest.fixture
def chinese():
    with language_scope("zh"), activate_runtime_context(RuntimeContext(task_language="zh", enable_domain_terms=False), legacy=core):
        yield


def segments(*texts):
    return [SpeechSegment(index, float(index * 5), index * 5 + 4.0, text, 0.9, []) for index, text in enumerate(texts)]


SNAPSHOT = SimpleNamespace(timeout_policy=TimeoutPolicy(), thinking_protocol="auto")


def answering(answer):
    return SimpleNamespace(complete=lambda messages, **_kw: json.dumps(dict(lines=answer(json.loads(messages[1]["content"])["lines"])), ensure_ascii=False))


def test_a_pause_never_splits_a_word_a_number_or_an_existing_space(chinese):
    text = "今天我们去公园 看了3场电影然后回家"
    everywhere = pm.apply_pauses(text, range(0, 40))[0]
    assert everywhere.replace(" ", "") == text.replace(" ", "") and "  " not in everywhere
    for whole in ("今天", "公园", "电影", "然后", "回家", "3场"):
        assert whole in everywhere
    assert not everywhere.startswith(" ") and not everywhere.endswith(" ")


def test_only_offered_places_are_accepted(chinese):
    text = "估計這把不能靠阿布了得靠那個迪莫了"
    offered = pm.candidate_marks(text)
    spaced, chosen = pm.apply_pauses(text, range(-5, 60))
    assert chosen == offered and len(spaced) == len(text) + len(offered)
    assert pm.apply_pauses(text, [], offered) == (text, [])
    assert pm.apply_pauses(text, [str(offered[0]), "x", None, 2.5], offered)[1] == [offered[0]]
    assert pm.apply_pauses(text, [3], [3])[0] == text[:3] + " " + text[3:]


def test_stopping_really_stops_and_nothing_is_half_marked(chinese):
    rows, asked = segments("估計這把不能靠阿布了得靠那個迪莫了"), []

    def answer(lines):
        asked.append(lines)
        return [dict(id=row["id"], text=row["text"]) for row in lines]

    from twobyteasr.recognition.service import CancelledError
    with pytest.raises(CancelledError):
        pm.mark_pause_spaces(rows, SNAPSHOT, provider=answering(answer), cancel_check=lambda: True)
    assert asked == []
    with pytest.raises(CancelledError):                                                                    # 送出之後才按取消
        pm.mark_pause_spaces(rows, SNAPSHOT, provider=answering(answer), cancel_check=lambda: bool(asked))
    assert len(asked) == 1 and rows[0].text == "估計這把不能靠阿布了得靠那個迪莫了"


def test_answers_go_to_the_line_that_was_asked(chinese):
    texts = ("估計這把不能靠阿布了得靠那個迪莫了", "好的", "啊點了個篩管出來我們來對比一下")
    marked = {texts[0]: "估計這把不能靠阿布了，得靠那個迪莫了。", texts[2]: "啊點了個篩管出來，我們來對比一下"}
    rows = segments(*texts)
    out = pm.mark_pause_spaces(rows, SNAPSHOT, provider=answering(lambda lines: [dict(id=r["id"], text=marked.get(r["text"], r["text"])) for r in reversed(lines)]))
    assert [row.text for row in out] == ["估計這把不能靠阿布了 得靠那個迪莫了", "好的", "啊點了個篩管出來 我們來對比一下"]
    assert [row.text for row in rows] == list(texts) and [(row.start, row.end) for row in out] == [(row.start, row.end) for row in rows]
    swapped = pm.mark_pause_spaces(rows, SNAPSHOT, provider=answering(lambda lines: [dict(id=a["id"], text=marked.get(b["text"], b["text"])) for a, b in zip(lines, reversed(lines))]))
    assert [row.text for row in swapped] == list(texts)                                               # 答到別句去的一律不採用


# --- 字幕對準影格 -----------------------------------------------------------

def film(fps=None, setting=None, path="C:/片/a.mp4", source="C:/片/a.mp4"):
    pool = [SimpleNamespace(canonical_source="C:/片/別的.mp4", video_metadata={"fps": 50.0}),
            SimpleNamespace(canonical_source=source, video_metadata={} if fps is None else {"fps": fps})]
    return SimpleNamespace(media=SimpleNamespace(path=path), media_pool=pool, render_settings={} if setting is None else {"fps": setting})


def test_the_frame_rate_is_that_of_the_film_being_captioned():
    assert frames.project_frame_rate(film(59.94)) == Fraction("59.94") and frames.project_frame_rate(film(25.0, 60.0)) == 25
    assert frames.project_frame_rate(film(24, path="c:\\片\\A.MP4")) == 24                               # 同一個檔，寫法不同
    assert frames.project_frame_rate(film(0.5)) == Fraction(1, 2)


@pytest.mark.parametrize("useless", [None, 0, 0.0, -30.0, float("nan"), float("inf"), "30"])
def test_a_useless_frame_rate_falls_back_and_then_gives_up(useless):
    assert frames.project_frame_rate(film(useless, 30.0)) == 30 and frames.project_frame_rate(film(useless, 0.5)) == Fraction(1, 2)
    assert frames.project_frame_rate(film(useless, useless)) is None


@pytest.mark.parametrize("rate", [Fraction(24000, 1001), 25, 30, Fraction(60000, 1001), 120])
def test_a_caption_appears_with_the_first_picture_that_is_not_too_early(rate):
    period = Fraction(1000) / Fraction(rate)
    for time_ms in (*range(0, 200), 3_600_000, 3_600_007, 7_199_993):
        shown = frames.first_frame_ms(time_ms, rate)
        assert shown >= time_ms and shown - time_ms < period and (shown / period).denominator == 1
    assert frames.first_frame_ms(1234, None) == 1234 == frames.ass_frame_ms(1234, None) == frames.observed_frame_ms(1234, None)


def test_one_update_of_the_screen_uses_one_moment_only():
    class Screen:
        def __init__(self):
            self.clock = iter(range(1000, 2000, 33))

        def _caption_sample_ms(self):
            return next(self.clock)

        @frames.caption_sample_transaction
        def shown(self):
            return self._caption_tick_time_ms

        @frames.caption_sample_transaction
        def refresh(self, fail=False):
            first = self._caption_tick_time_ms
            inner = self.shown()
            if fail:
                raise RuntimeError("畫到一半出錯")
            return first, inner, self._caption_tick_time_ms

    screen = Screen()
    assert screen.refresh() == (1000, 1000, 1000) and screen.refresh() == (1033, 1033, 1033)
    with pytest.raises(RuntimeError):
        screen.refresh(fail=True)
    assert screen.refresh() == (1099, 1099, 1099)                                                        # 出錯之後不會停在舊的時刻

    class Plain:
        _caption_sample_ms = None

        @frames.caption_sample_transaction
        def shown(self):
            return getattr(self, "_caption_tick_time_ms", "沒有時鐘")
    assert Plain().shown() == "沒有時鐘"
