"""「智能修軸」與刀片吸附：以量到的語音為準，不製造重疊，不改到沒選的句子，也不切在字的中間。"""
import os
import random
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication

from tests.test_a_copied_caption_is_complete_and_separate import source
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject
from twobyteasr.recognition.cue_word_alignment import cue_words
from twobyteasr.studio import timeline_razor
from twobyteasr.timeline.studio_timing import describe_split, recommend_cue_alignment, recommend_many, snap_candidates, word_boundary_times


def spoken(*cues, **evidence):
    """``cues``：(編號, 開始, 結束, 軌道)；``evidence``：編號 → 辨識紀錄。"""
    p = SubtitleProject(StudioMedia("a.mp4", duration_ms=60_000), speakers=[StudioSpeaker("S0", "甲"), StudioSpeaker("S1", "乙")],
                        cues=[StudioCue(key, start, end, "一句話", speaker_id=lane, evidence_refs=[key]) for key, start, end, lane in cues])
    p.asr_evidence = {key: row for key, row in evidence.items()}
    return p


def suggested(p, *args, **options):
    report = recommend_many(p, *args, **options)
    return {row.cue_id: (row.recommended_start, row.recommended_end) for row in report.recommendations}, report.skipped


# ---- 智能修軸 --------------------------------------------------------------------

def test_a_caption_moves_onto_its_measured_words():
    p = source()
    cue = p.cues[4]
    first, last = (lambda words: (words[0].start_ms, words[-1].end_ms))(cue_words(p, cue)[0])
    cue.start_ms, cue.end_ms = first - 700, last + 60
    row = recommend_cue_alignment(p, cue)
    assert (row.recommended_start, row.recommended_end) == (first, last + 120), "從第一個字開始；最後一個字之後留 0.12 秒閱讀時間"
    cue.start_ms, cue.end_ms = first, last + 120
    row = recommend_cue_alignment(p, cue)
    assert (row.recommended_start, row.recommended_end) == (None, None) and not row.changed


@pytest.mark.parametrize("key", ["word_timestamps", "words", "tokens", "alignment"])
def test_older_projects_use_their_stored_words_and_speech(key):
    p = spoken(("a", 1000, 3000, "S0"), a={key: [[1.2, 1.5], [1.5, 2.8]], "vad": [[1300, 2700]]})
    assert suggested(p) == ({"a": (1300, 2700)}, [])
    p.asr_evidence["a"].pop("vad")
    assert suggested(p) == ({"a": (1200, 2800)}, [])
    p.asr_evidence["a"] = {"speech_regions": [{"start_ms": 1100, "end_ms": 1500}, {"start_ms": 2000, "end_ms": 3200}]}
    assert suggested(p) == ({"a": (1100, 3200)}, [])


def test_only_a_near_edge_moves():
    """量到的位置離目前太遠，多半是認錯句子：那一邊不動，另一邊照樣修。"""
    p = spoken(("a", 1000, 3000, "S0"), a={"words": [[1.401, 3.4]]})
    assert suggested(p) == ({"a": (None, 3400)}, [])
    assert suggested(p, max_adjust_ms=401) == ({"a": (1401, 3400)}, [])
    p.asr_evidence["a"] = {"words": [[0.6, 2.599]]}
    assert suggested(p) == ({"a": (600, None)}, [])


def test_lines_without_sound_or_with_too_little_are_skipped():
    p = spoken(("a", 1000, 3000, "S0"), ("b", 4000, 5000, "S0"), ("c", 6000, 7000, "S0"), b={"words": [[4.0, 4.079]]}, c={"words": [[6.1, 6.9]]})
    assert suggested(p) == ({"c": (6100, 6900)}, ["a", "b"])
    p.asr_evidence["b"] = {"words": [[4.0, 4.08]]}
    assert "b" in suggested(p, max_adjust_ms=2000)[0]


def test_neighbours_on_one_track_never_overlap_but_other_tracks_do_not_matter():
    heard = dict(a={"words": [[1.0, 3.3]]}, b={"words": [[2.8, 5.0]]}, x={"words": [[2.7, 3.4]]})
    p = spoken(("a", 1000, 3000, "S0"), ("b", 3100, 5000, "S0"), ("x", 2900, 3200, "S1"), **heard)
    rows, _ = suggested(p)
    assert rows == {"a": (None, 3100), "b": (None, None), "x": (2700, 3400)}
    assert suggested(p, ["b"])[0] == {"b": (3000, None)}, "沒選前一句時，以前一句目前的結尾為界"
    assert suggested(p, [])[0] == {}


def test_random_captions_never_end_up_overlapping_or_empty():
    pick = random.Random(8)
    changed = 0
    for _ in range(150):
        cues, evidence, at = [], {}, 0
        for number in range(8):
            at += pick.randint(0, 400)
            end = at + pick.randint(100, 1500)
            key = f"k{number}"
            cues.append((key, at, end, pick.choice(["S0", "S1"])))
            left = max(0, at + pick.randint(-450, 450))
            evidence[key] = {"words": [[left / 1000, max(left + 20, end + pick.randint(-450, 450)) / 1000]]}
            at = end if pick.random() < .7 else at + 50
        lanes = {}
        cues = [row for row in cues if lanes.get(row[3], 0) <= row[1] and not lanes.update({row[3]: row[2]})]  # 同一軌本來就不重疊
        p = spoken(*cues, **evidence)
        rows, skipped = suggested(p)
        assert set(rows) | set(skipped) == {row[0] for row in cues} and not set(rows) & set(skipped)
        for lane in ("S0", "S1"):
            previous = 0
            for key, start, end, where in cues:
                if where != lane:
                    continue
                new_start, new_end = rows.get(key, (None, None))
                new_start, new_end = start if new_start is None else new_start, end if new_end is None else new_end
                assert previous <= new_start and new_end - new_start >= 80 or key in skipped and previous <= new_start
                previous = new_end
                changed += (new_start, new_end) != (start, end)
    assert changed > 300


def test_edges_offer_the_nearest_useful_place():
    p = spoken(("a", 1000, 2000, "S0"), ("b", 2050, 4000, "S0"), a={"words": [[1.1, 1.93]], "vad": [[1.02, 1.8]]})
    a = p.cues[0]
    assert snap_candidates(p, a, 1000) == [(1020, "语音起点/终点")]
    assert snap_candidates(p, a, 1090) == [(1100, "首字/末字时间")]
    assert snap_candidates(p, a, 1950, edge="end") == [(1930, "首字/末字时间")]
    assert snap_candidates(p, a, 1955, edge="end", playhead_ms=1960) == [(1960, "播放头")]
    assert snap_candidates(p, a, 2060) == [(2050, "相邻字幕边界")] and snap_candidates(p, a, 3920, edge="end") == [(4000, "相邻字幕边界")]
    assert snap_candidates(p, a, 1500) == [] and snap_candidates(p, p.cues[1], 2050, edge="start") == [], "自己目前的位置不算吸附點"


# ---- 刀片 -----------------------------------------------------------------------

def word(text, start, end, at):
    return SimpleNamespace(text=text, start_ms=start, end_ms=end, char_start=at, char_end=at + len(text))


WORDS = (word("今天", 1000, 1300, 0), word("我们", 1300, 1700, 2), word("开始", 2100, 2500, 4))


def test_every_measured_boundary_is_offered():
    """緊接著的兩個字只有一個邊界；中間有停頓時，停頓的兩端都是邊界。"""
    assert word_boundary_times(WORDS) == [(1300, 1), (2100, 2), (1700, 2)]
    assert word_boundary_times(WORDS[:1]) == word_boundary_times(()) == []


@pytest.fixture
def timeline():
    app = QApplication.instance() or QApplication([])
    from twobyteasr.studio.studio_ui import WaveformTimeline
    view = WaveformTimeline()
    view.resize(1400, 560)
    p = SubtitleProject(StudioMedia("a.mp4", duration_ms=6000), speakers=[StudioSpeaker("S0", "甲")],
                        cues=[StudioCue("a", 900, 2600, "今天我们开始", speaker_id="S0"), StudioCue("b", 3000, 4000, "下一句", speaker_id="S0")])
    view.set_project(p)
    view.set_visible_window(0, 6000)
    view._razor_alignment = lambda cue: (WORDS, "exact_token_text") if cue.id == "a" else ((), "missing_word_timestamps")
    yield view
    app.processEvents()


@pytest.mark.parametrize("pointer, cut, snap, left", [
    (1310, 1300, "word", "今天"), (1320, 1300, "word", "今天"), (1720, 1700, "word", "今天我们"), (2090, 2100, "word", "今天我们"),
    (1900, 1900, "", "今天我们"), (1500, 1900, "word", "今天我们"), (1100, 1300, "word", "今天"),
])
def test_the_razor_never_cuts_through_a_word(timeline, pointer, cut, snap, left):
    found = timeline_razor.resolve(timeline, timeline.project.cues[0], pointer)
    assert (found.split_ms, found.snap, found.preview.left_text) == (cut, snap, left)
    assert found.preview.left_text + found.preview.right_text == "今天我们开始" and found.pointer_ms == pointer


def test_the_playhead_wins_only_when_it_is_closer(timeline):
    cue = timeline.project.cues[0]
    timeline.playhead_ms = 1730
    assert [(r.split_ms, r.snap) for r in (timeline_razor.resolve(timeline, cue, at) for at in (1725, 1705))] == [(1730, "playhead"), (1700, "word")]


def test_without_snapping_a_cut_in_a_pause_is_exactly_where_it_was_put(timeline):
    cue = timeline.project.cues[0]
    assert [timeline_razor.resolve(timeline, cue, at, bypass_snap=True).split_ms for at in (1710, 2090)] == [1710, 2090]
    timeline.snap_enabled = False
    assert timeline_razor.resolve(timeline, cue, 1710).split_ms == 1710
    timeline.locked_speakers = {"S0"}
    assert timeline_razor.resolve(timeline, cue, 1710).preview is None, "鎖定的字幕不能切"


def test_a_cut_puts_every_word_on_the_side_where_it_is_heard():
    cue = StudioCue("a", 900, 2600, "今天我们开始")
    for at in range(900, 2601, 7):
        found = describe_split(cue, at, alignment=(WORDS, "exact_token_text"))
        if not hasattr(found, "left_text"):
            assert found.reason in ("before_first_word", "after_last_word_onset") and (at <= 1000 or at > 2100)
            continue
        left = "".join(w.text for w in WORDS if w.start_ms < found.split_ms)
        assert found.left_text == left and found.left_end_ms == found.right_start_ms == found.split_ms
        assert not any(w.start_ms < found.split_ms < w.end_ms for w in WORDS), at


@pytest.mark.parametrize("text, at, expected", [
    ("hello big world", 2, 5), ("hello big world", 7, 5), ("hello big world", 8, 9), ("hello big world", 13, 9), ("hello big world", 5, 5),
    ("今天我们开始", 3, 3), ("unbreakable", 4, 4), ("hello world", 0, 0), ("hello world", 11, 11), (" hello world", 3, 6), ("今天hello world", 4, 7),
])
def test_an_estimated_cut_never_breaks_a_spaced_word(text, at, expected):
    from twobyteasr.timeline.studio_timing import word_safe_position
    assert word_safe_position(text, at) == expected
