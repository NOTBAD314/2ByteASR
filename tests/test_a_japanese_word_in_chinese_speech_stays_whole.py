"""Chinese speech with a Japanese word in it: no caption ends inside ありがとう or ラーメン."""
import pytest

import subtitle_core as core
from twobyteasr.recognition.run_context import RuntimeContext, activate_runtime_context
from twobyteasr.recognition.transcript_data import SpeechSegment
from twobyteasr.subtitle_rules import grouping
from twobyteasr.subtitle_rules.grouping_quality import quality_for_segments
from twobyteasr.subtitle_rules.language_rules import language_scope


def inside(text, word):
    at = text.index(word)
    return set(range(at + 1, at + len(word)))


@pytest.mark.parametrize("text, word", [("他说ありがとう的时候特别认真", "ありがとう"), ("那家ラーメン真的很好吃", "ラーメン"), ("我想买那个カメラ给他", "カメラ")])
def test_no_break_is_offered_inside_the_word(text, word):
    with language_scope("zh"):
        assert inside(text, word) <= quality_for_segments([SpeechSegment(1, 0., 4., text, 1., [])]).forbidden


def test_a_long_run_of_kana_can_still_be_broken():
    text = "他说そうじゃなくてこれからどうするの然后走了"
    with language_scope("zh"):
        assert not inside(text, "そうじゃなくてこれからどうするの") <= quality_for_segments([SpeechSegment(1, 0., 6., text, 1., [])]).forbidden


@pytest.mark.parametrize("first, word", [("他说ありがとう的时候特别认真", "ありがとう"), ("我们说好了明天去吃那家ラーメン", "ラーメン")])
def test_the_captions_keep_it_without_ai(first, word):
    rows = [SpeechSegment(1, 1., 1. + .17 * len(first), first, 1., [])]
    rows.append(SpeechSegment(2, rows[0].end, rows[0].end + 2., "把帽子摘下来他就认不出你", 1., []))
    context = RuntimeContext(task_language="zh", requested_language="zh")
    with language_scope("zh"), activate_runtime_context(context, legacy=core):
        cues = [cue.text for cue in grouping.group_subtitles(rows, use_ai=False)]
    assert "".join(cues) == "".join(row.text for row in rows)
    assert any(word in text for text in cues)
