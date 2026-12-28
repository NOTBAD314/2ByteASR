"""最後交付的字幕：該請人看的地方剛好提醒、壞掉的時間不能存、用原稿重建時不掉字不換人。"""
import math
import random

import pytest

from subtitle_core import SpeechSegment, SubtitleCue, build_local_source_cues, relock_display_timing
from twobyteasr.recognition.run_context import RuntimeContext, local_runtime_context
from twobyteasr.subtitle_rules.language_rules import language_scope
from twobyteasr.subtitle_rules.text_rules import content_exact
from twobyteasr.subtitle_rules.timing import finish_display_handoffs, refresh_final_cue_reviews


def notices(cues, segments=(), audio=None, earlier=()):
    context = RuntimeContext()
    with local_runtime_context(context):
        context.review_items[:] = list(earlier)
        refresh_final_cue_reviews(cues, segments, audio_seconds=audio)
        return [dict(item) for item in context.review_items]


def kinds(items):
    return [(item["category"], item.get("cue_id")) for item in items]


# ---------------------------------------------------------------- 提醒

@pytest.mark.parametrize("length, short", [(0.44, True), (0.449, True), (0.45, False), (0.46, False)])
def test_a_caption_nobody_can_read_in_time_is_pointed_out(length, short):
    found = notices([SubtitleCue(7, 10.0, 10.0 + length, "好", speaker="S02")])
    assert kinds(found) == ([("显示过短", 7)] if short else [])
    if short:
        item = found[0]
        assert (item["start_ms"], item["end_ms"], item["actual_duration_ms"], item["speaker"], item["text"]) == (10_000, round(10_000 + length * 1000), round(length * 1000), "S02", "好")


@pytest.mark.parametrize("spoken_at, speaker, own", [(10.0, "S01", True), (10.04, "S01", True), (9.96, "S01", True), (10.06, "S01", False), (9.94, "S01", False), (10.0, "S02", False)])
def test_a_short_reply_that_was_really_said_alone_is_told_apart(spoken_at, speaker, own):
    others = [SpeechSegment(1, 2.0, 2.3, "好", 0.9, [], speaker="S01"), SpeechSegment(3, 30.0, 30.3, "好", 0.9, [], speaker="S01")]
    found = notices([SubtitleCue(1, 10.0, 10.3, "好", speaker="S01")], [others[1], SpeechSegment(2, spoken_at, spoken_at + 0.3, "好", 0.9, [], speaker=speaker), others[0]])
    assert [item["short_reason"] for item in found] == ["independent_source_utterance" if own else "limited_final_time"]


@pytest.mark.parametrize("text, seconds, fast", [("一二三四五六七八九", 1.0, False), ("一二三四五六七八九十", 1.0, True), ("一二三四五六七", 0.5, False), ("一二三四五六七八", 0.5, True)])
def test_a_line_too_fast_to_read_is_pointed_out(text, seconds, fast):
    assert kinds(notices([SubtitleCue(3, 5.0, 5.0 + seconds, text)])) == ([("阅读较快", 3)] if fast else [])


@pytest.mark.parametrize("start, end, outside", [(58.0, 60.0, False), (58.0, 60.05, False), (58.0, 60.06, True), (60.5, 61.5, True)])
def test_a_caption_after_the_end_of_the_video_is_pointed_out(start, end, outside):
    found = notices([SubtitleCue(4, start, end, "好")], audio=60.0)
    assert kinds(found) == ([("字幕时间异常", 4)] if outside else [])


def test_old_notices_about_captions_are_replaced_and_the_rest_stay():
    kept = {"category": "低置信度", "text": "別的提醒"}
    found = notices([SubtitleCue(1, 1.0, 3.0, "好")], earlier=[{"category": "显示过短", "cue_id": 1}, kept, {"category": "阅读较快"}, {"category": "字幕时间异常"}])
    assert found == [kept]


@pytest.mark.parametrize("start, end", [(1.0, 1.0), (2.0, 1.0), (-0.1, 1.0), (math.nan, 1.0), (1.0, math.inf), (1.0, math.nan)])
def test_an_impossible_time_can_never_be_saved(start, end):
    with pytest.raises(ValueError):
        notices([SubtitleCue(1, 5.0, 6.0, "好"), SubtitleCue(2, start, end, "壞")])


# ---------------------------------------------------------------- 用原稿重建

@pytest.mark.parametrize("seed", range(6))
def test_rebuilding_from_what_was_heard_keeps_every_word_speaker_and_order(seed):
    rng, at, segments = random.Random(seed), 1.0, []
    for number in range(1, 13):
        length = rng.choice([1, 5, 13, 14, 15, 30])
        seconds = rng.choice([0.6, 2.0, 5.0, 5.04, 5.2, 9.0])
        text = "".join(rng.choice("春夏秋冬山水花鳥風月天地人和") for _ in range(length))
        segments.append(SpeechSegment(number, at, at + seconds, text, 0.9, [], speaker=rng.choice(["S01", "S02"]), timing_locked=rng.random() < 0.3))
        at += seconds + rng.choice([0.0, 0.3])
    order = list(segments)
    rng.shuffle(order)
    with language_scope("zh"):
        cues = build_local_source_cues(order)
    assert [cue.cue_id for cue in cues] == list(range(1, len(cues) + 1))
    assert "".join(content_exact(cue.text) for cue in cues) == "".join(content_exact(segment.text) for segment in segments)
    for cue in cues:
        owner = next(segment for segment in segments if segment.start - 1e-6 <= cue.start < segment.end - 1e-6)
        assert (cue.speaker, bool(cue.timing_locked)) == (owner.speaker, bool(owner.timing_locked))
        assert cue.start < cue.end <= owner.end + 1e-6 and cue.end - cue.start <= 5.05 + 1e-6 and len(cue.text) <= 14
    for segment in segments:
        if len(segment.text) <= 14 and segment.end - segment.start <= 5.05:
            assert [(cue.start, cue.end) for cue in cues if cue.start == segment.start] == [(segment.start, segment.end)]


# ---------------------------------------------------------------- 對齊畫格與補空隙

@pytest.mark.parametrize("fps", [24.0, 25.0, 29.97, 30.0, 59.94, 60.0])
@pytest.mark.parametrize("seed", range(3))
def test_final_times_are_on_the_picture_grid_and_inside_the_video(fps, seed):
    rng, at, cues = random.Random(seed), 0.5, []
    for number in range(1, 41):
        length = rng.uniform(0.4, 3.0)
        cues.append(SubtitleCue(number, at, at + length, "字" * 4, speaker=rng.choice(["S01", "S02"])))
        at += length + rng.choice([0.0, 0.01, 0.05, 0.2, 0.9])
    audio = round(at + 0.5, 3)
    before = [(cue.start, cue.end) for cue in cues]
    relock_display_timing(cues, audio, fps)
    for cue, (start, end) in zip(cues, before):
        assert abs(cue.start * fps - round(cue.start * fps)) < 1e-4 and -1e-6 <= cue.start - start <= 1 / fps + 1e-6
        assert cue.start < cue.end <= audio and cue.end >= end - 1e-6
    for left, right in zip(cues, cues[1:]):
        assert left.end <= right.start + 1e-6                          # 補空隙不能蓋到下一句


def test_a_hidden_caption_does_not_hold_the_one_before_it():
    def line(number, start, end, **more):
        cue = SubtitleCue(number, start, end, "一句話")
        for name, value in more.items():
            setattr(cue, name, value)
        return cue
    for hidden in ({"hidden": True}, {"transform": {"hidden": True}}, {"transform": {"visible": False}}):
        cues = [line(1, 1.0, 2.0), line(2, 2.05, 3.0, **hidden), line(3, 5.0, 6.0)]
        finish_display_handoffs(cues)
        assert cues[0].end == 2.0, hidden
    cues = [line(1, 1.0, 2.0), line(2, 2.05, 3.0), line(3, 5.0, 6.0)]
    finish_display_handoffs(cues)
    assert cues[0].end == 2.05 and cues[1].end == 3.0


@pytest.mark.parametrize("fps", [24.0, 29.97, 30.0, 60.0])
@pytest.mark.parametrize("audio", [10.0, 10.0004, 10.0166, 10.033, 9.999])
def test_a_reply_in_the_very_last_picture_is_still_shown(fps, audio):
    """影片抽到最後一格的時間是無條件捨去的毫秒；那一刻最後一句一定要在畫面上。"""
    last = (math.ceil(min(audio, round(audio * 1000) / 1000) * fps - 1e-7) - 1) / fps
    cues = [SubtitleCue(1, 8.0, last, "前一句"), SubtitleCue(2, last, audio, "好")]
    relock_display_timing(cues, audio, fps)
    seen_at = math.floor(last * 1000 + 1e-7) / 1000
    assert cues[1].start <= seen_at < cues[1].end <= audio + 1e-9
    assert cues[0].end <= cues[1].start
