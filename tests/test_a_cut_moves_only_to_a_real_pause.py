"""沒有量到時間的切點，只會往前移到一個真的停頓的結尾；停頓不清楚、會太短、已經量過、別人的句子都不動。用合成的聲音檢查實際時間。"""
from types import SimpleNamespace

import numpy as np
import pytest

from twobyteasr.recognition.cue_boundary_refine import (MIN_LINE_MS, apply_to_runtime_cues, find_pause, refine_cuts, speech_band_db)

RATE = 16000


def sound(total_ms, *pauses, seed=0, noise=1e-3, voice=.3, rate=RATE):
    """全程 300–3000 Hz 的「說話聲」，`pauses` 的 (開始, 結束) 毫秒之間只剩底噪。"""
    pick = np.random.default_rng(seed)
    t = np.arange(total_ms * rate // 1000) / rate
    speech = sum(np.sin(2 * np.pi * f * t + p) for f, p in zip((420, 900, 1600, 2600), pick.uniform(0, 6, 4))) * voice / 4
    for start, end in pauses:
        speech[start * rate // 1000:end * rate // 1000] = 0
    return (speech + pick.normal(0, noise, t.size)).astype(np.float32)


def cue(name, start, end, who="S00"):
    return SimpleNamespace(id=name, start_ms=start, end_ms=end, speaker=who)


def pair(cut, start=1000, end=5000):
    return [cue("a", start, cut), cue("b", cut, end)]


def moved(cues, pcm, **options):
    return [(change.left_id, change.right_id, change.old_ms, change.new_ms) for change in refine_cuts(cues, pcm, RATE, **options)]


@pytest.mark.parametrize("pause, cut", [((2700, 2900), 3080), ((2500, 2720), 3000), ((2850, 3050), 3200), ((2300, 2700), 3070)])
def test_the_cut_goes_to_where_speaking_starts_again(pause, cut):
    (left, right, old, new), = moved(pair(cut), sound(6000, pause))
    assert (left, right, old) == ("a", "b", cut) and abs(new - pause[1]) <= 25


def test_the_pause_closest_to_the_cut_wins():
    (_a, _b, _old, new), = moved(pair(3200), sound(6000, (2500, 2700), (2900, 3050)))
    assert abs(new - 3050) <= 25


@pytest.mark.parametrize("why, pauses, cut, noise", [
    ("沒有停頓", [], 3000, 1e-3), ("停頓太短", [(2850, 2880)], 3000, 1e-3), ("音樂蓋住了停頓", [(2700, 2900)], 3080, .12), ("切點已經在停頓裡", [(2900, 3100)], 3000, 1e-3),
    ("切點剛好在停頓結尾之前", [(2900, 3100)], 3060, 1e-3), ("要移得太遠", [(2350, 2500)], 3100, 1e-3), ("停頓後沒有再說話", [(2800, 6000)], 3050, 1e-3),
])
def test_an_unclear_place_is_left_as_it_was(why, pauses, cut, noise):
    assert moved(pair(cut), sound(6000, *pauses, noise=noise)) == [], why


def test_neither_line_may_become_too_short():
    pcm = sound(6000, (2700, 2900))
    assert moved(pair(3080, start=2900 - MIN_LINE_MS + 60), pcm) == [] and len(moved(pair(3080, start=2900 - MIN_LINE_MS - 120), pcm)) == 1
    assert len(moved(pair(3080, end=2900 + MIN_LINE_MS + 60), pcm)) == 1 and moved([cue("a", 1000, 3080), cue("b", 3080, 3150)], pcm) == []


def test_only_neighbours_of_one_person_without_a_measured_start_are_looked_at():
    pcm = sound(6000, (2700, 2900))
    a, b = pair(3080)
    assert len(moved([b, a], pcm)) == 1                                                                       # 傳進來的順序不重要
    assert moved([a, cue("b", 3080, 5000, "S01")], pcm) == [] and moved([a, cue("b", 3082, 5000)], pcm) == []
    assert moved([a, b], pcm, measured_start=lambda row: 3080 if row.id == "b" else None) == []
    assert len(moved([a, b], pcm, measured_start=lambda row: 1000 if row.id == "a" else None)) == 1
    assert moved([a, b], pcm, measured_end=lambda row: 2950 if row.id == "a" else None) == []            # 前一句的字量到 2950 才說完
    assert len(moved([a, b], pcm, measured_end=lambda row: 2600)) == 1


def test_each_cut_of_a_long_talk_is_judged_by_itself():
    pcm = sound(12000, (2720, 2950), (7980, 8200), seed=3)
    rows = [cue("a", 500, 3100), cue("b", 3100, 5600), cue("c", 5600, 8350), cue("d", 8350, 11000)]
    result = moved(rows, pcm)
    assert [(left, right) for left, right, _old, _new in result] == [("a", "b"), ("c", "d")]
    assert abs(result[0][3] - 2950) <= 25 and abs(result[1][3] - 8200) <= 25


def test_the_ends_of_the_recording_are_no_problem():
    assert find_pause(np.zeros(0, np.float32), RATE, 1000, 0) is None and speech_band_db(np.zeros(100, np.float32), RATE, 0, 1000)[1].size == 0
    pcm = sound(1200, (500, 620))
    (_a, _b, _old, new), = moved([cue("a", 0, 700), cue("b", 700, 1200)], pcm)
    assert abs(new - 620) <= 25
    origin, level = speech_band_db(pcm, RATE, 1100, 5000)
    assert origin == 1100 and level.size <= 10                                                                # 超出檔尾的不算
    origin, level = speech_band_db(pcm, RATE, -500, 300)
    assert origin == 0 and 28 <= level.size <= 31


@pytest.mark.parametrize("rate", [16000, 48000, 22050])
def test_the_loudness_curve_follows_the_time_at_every_rate(rate):
    origin, level = speech_band_db(sound(2000, (800, 1200), rate=rate), rate, 200, 1800)
    # 每一格 10 毫秒（取樣率不能整除時會略短），安靜的那段要落在 800–1200。
    hop = rate * 10 // 1000 * 1000 / rate
    quiet = np.flatnonzero(level < level.max() - 20)
    assert abs(origin - 200) <= 1 and abs(origin + quiet[0] * hop - 800) <= 25 and abs(origin + quiet[-1] * hop - 1190) <= 25


# --- 寫回辨識結果 -----------------------------------------------------------

def spoken(start, end, basis=None, who="S00"):
    row = SimpleNamespace(start=start, end=end, speaker=who)
    if basis:
        row.forced_alignment = {"segments": [dict(start_ms=round(start * 1000), end_ms=round(start * 1000) + 300, start_basis=basis, end_basis="model"),
                                             dict(start_ms=round(end * 1000) - 300, end_ms=round(end * 1000), start_basis="model", end_basis=basis)]}
    return row


def applied(rows, pcm, **options):
    told = []
    receipts = apply_to_runtime_cues(rows, pcm, SimpleNamespace(record_run_event=lambda name, **row: told.append(row)), **options)
    assert told[0]["moved"] == len(receipts)
    return receipts


@pytest.mark.parametrize("fps", [None, 23.976, 25, 60])
def test_both_lines_meet_at_the_new_place(fps):
    rows = [spoken(1.0, 3.08, "cue_edge"), spoken(3.08, 5.0, "cue_edge")]
    receipt, = applied(rows, sound(6000, (2700, 2900)), fps=fps)
    assert rows[0].end == rows[1].start and abs(rows[0].end - 2.9) <= .025 + (.5 / fps if fps else 0) and (rows[0].start, rows[1].end) == (1.0, 5.0)
    assert receipt["old_ms"] == 3080 and abs(receipt["new_ms"] - rows[0].end * 1000) <= .5
    if fps:
        assert abs(rows[0].end * fps - round(rows[0].end * fps)) < 1e-6
    assert rows[0].forced_alignment["segments"][-1]["end_ms"] == rows[1].forced_alignment["segments"][0]["start_ms"] == receipt["new_ms"]


def test_a_measured_word_is_never_cut_or_moved():
    pcm = sound(6000, (2700, 2900))
    rows = [spoken(1.0, 3.08, "cue_edge"), spoken(3.08, 5.0, "model")]
    assert applied(rows, pcm) == [] and rows[1].start == 3.08
    rows = [spoken(1.0, 3.08, "cue_edge"), spoken(3.08, 5.0, "cue_edge")]
    rows[0].forced_alignment["segments"][-1]["start_ms"] = 2950                                              # 這個字量到 2950 才開始
    assert applied(rows, pcm) == [] and rows[0].end == 3.08
    plain = [spoken(1.0, 3.08), spoken(3.08, 5.0)]
    assert len(applied(plain, pcm)) == 1
